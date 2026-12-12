"""Private, resumable enrollment work consumed by the email service."""

import json
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, available_timezones

from .trace_log import active, emit

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import SQL

PAGE = 500


class AdmissionPage(models.Model):
    _name = "oducustomer.admission.page"
    _description = "Frozen audience page"
    _log_access = False

    campaign_id = fields.Many2one(
        "oducustomer.campaign", required=True, ondelete="cascade"
    )
    request_id = fields.Many2one("oducustomer.send.request", ondelete="cascade")
    ab_group = fields.Selection([("A", "A"), ("B", "B"), ("rest", "Waiting for winner")])
    members = fields.Json(required=True)
    dispatch_rank = fields.Integer(default=2, required=True)
    _priority = models.Index("(dispatch_rank,id)")
    due = fields.Datetime(required=True)


class ChangedProfile(models.Model):
    _name = "oducustomer.changed.profile"
    _description = "Pending segment membership check"
    _log_access = False

    profile_id = fields.Many2one(
        "oducustomer.profile", required=True, ondelete="cascade"
    )
    after_campaign = fields.Integer(default=0)
    _unique_profile = models.Constraint("UNIQUE(profile_id)", "Already queued.")


class Profile(models.Model):
    _inherit = "oducustomer.profile"

    _consenting_attributes = models.Index(
        "USING gin (attributes jsonb_path_ops) WHERE subscribed"
    )

    def _mark_segment_changes(self, changed_fields=None):
        if self:
            self.env.cr.execute(
                """
                INSERT INTO oducustomer_changed_profile(profile_id,after_campaign)
                SELECT p,0 FROM unnest(%s::int[]) p
                WHERE EXISTS(SELECT 1 FROM oducustomer_campaign WHERE state='running' AND trigger='segment' AND segment_frequency='once' AND NOT coalesce(exit_on_segment_leave,false))
                ON CONFLICT(profile_id) DO UPDATE SET after_campaign=0
            """,
                [self.ids],
            )

            self.env["oducustomer.campaign"]._observe_segment_changes(
                self, changed_fields
            )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._mark_segment_changes()
        return records

    def write(self, values):
        result = super().write(values)
        if values.keys() - {"trace_enabled", "trace_until"}:
            self._mark_segment_changes(set(values))
        return result


class Segment(models.Model):
    _inherit = "oducustomer.segment"

    def write(self, values):
        result = super().write(values)
        campaigns = self.env["oducustomer.campaign"]
        if "profile_ids" in values:
            commands = values["profile_ids"] or []
            profiles = None
            if commands and all(
                isinstance(cmd, (list, tuple)) and cmd[0] in (3, 4) for cmd in commands
            ):
                profiles = self.env["oducustomer.profile"].browse(
                    [cmd[1] for cmd in commands]
                )
            campaigns._observe_segment_changes(profiles, {"segment_ids"}, self)
        if values.keys() - {"name", "profile_ids"}:
            campaigns._observe_segment_changes(edited_segments=self)
        if values.keys() - {"name"}:
            self.env.cr.execute(
                """
                UPDATE oducustomer_campaign SET scan_after=0,scan_due=NULL
                WHERE segment_id=ANY(%s) AND trigger='segment' AND state='running'
            """,
                [self.ids],
            )
        return result


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    scan_after = fields.Integer(readonly=True, copy=False)
    scan_due = fields.Datetime(readonly=True, copy=False)

    date_attribute = fields.Char(string="Date attribute")
    date_frequency = fields.Selection(
        [("once", "Once per contact"), ("each_date", "Once per attribute date")],
        string="Entry frequency",
        default="once",
        required=True,
    )
    date_relation = fields.Selection(
        [
            ("on", "On the date"),
            ("before", "Before the date"),
            ("after", "After the date"),
        ],
        string="Enroll",
        default="on",
    )
    date_days = fields.Integer(string="Calendar days", default=1)
    date_zone = fields.Selection(
        lambda self: [(z, z) for z in sorted(available_timezones())],
        string="Time zone",
        default=lambda self: self.env.user.tz or "UTC",
    )
    scan_day = fields.Date(readonly=True, copy=False)
    _date_scans = models.Index(
        "(scan_due NULLS FIRST, id) WHERE state='running' AND trigger='date'"
    )

    def _validate_date_trigger(self):
        if (
            not (self.date_attribute or "").strip()
            or not self.date_zone
            or not self.date_relation
        ):
            raise ValidationError(
                self.env._("Choose a date attribute, timing and time zone.")
            )
        if self.date_relation != "on" and not 1 <= self.date_days <= 36500:
            raise ValidationError(
                self.env._("Enter a calendar offset between 1 and 36500 days.")
            )

    def _enroll_date_page(self, now):
        """Called under the campaign lock; the page and cursor commit together."""
        zone = ZoneInfo(self.date_zone)
        today = now.replace(tzinfo=UTC).astimezone(zone).date()
        offset = {"before": self.date_days, "after": -self.date_days, "on": 0}[
            self.date_relation
        ]
        target = (today + timedelta(days=offset)).isoformat()
        entry_date = target if self.date_frequency == "each_date" else None
        prior_date = (
            SQL("AND j.entry_date = %s::date", entry_date) if entry_date else SQL("")
        )
        domain = self.segment_id._audience_domain()
        if self.topic_id:
            domain &= fields.Domain("topic_ids", "in", self.topic_id.ids)
        profiles = self.env["oducustomer.profile"]
        profiles.flush_model(["attributes", "subscribed"])
        after = self.scan_after if self.scan_day == today else 0
        matches = self.env.execute_query(
            SQL(
                """
            SELECT p.id FROM oducustomer_profile p
             WHERE p.subscribed AND p.attributes @> %s::jsonb AND p.id > %s
               AND p.id IN (%s)
               AND NOT EXISTS (SELECT 1 FROM oducustomer_journey j
                        WHERE j.campaign_id=%s AND j.profile_id=p.id AND j.request_id IS NULL %s)
             ORDER BY p.id LIMIT %s
            """,
                json.dumps({self.date_attribute.strip(): target}),
                after,
                profiles._search(domain).select(),
                self.id,
                prior_date,
                PAGE + 1,
            )
        )
        ids = [row[0] for row in matches[:PAGE]]
        if ids:
            self._insert_members(
                SQL("SELECT unnest(%s::int[]) AS id", ids), now, entry_date=entry_date
            )
        more = len(matches) > PAGE
        midnight = datetime.combine(today + timedelta(days=1), time.min, tzinfo=zone)
        retry = min(
            now + timedelta(minutes=15), midnight.astimezone(UTC).replace(tzinfo=None)
        )
        self.env.cr.execute(
            "UPDATE oducustomer_campaign SET scan_after=%s,scan_day=%s,scan_due=%s WHERE id=%s",
            [ids[-1] if more else 0, today, now if more else retry, self.id],
        )
        self.invalidate_recordset(["scan_after", "scan_day", "scan_due"], flush=False)

    def _insert_members(
        self,
        members,
        due,
        request_id=None,
        entry_event_id=None,
        *,
        entry_date=None,
        segment_entries=False,
        signup_entry=None,
        ab_variant=None,
    ):
        self.env["oducustomer.profile"].flush_model(["trace_enabled", "trace_until"])
        [(count, traced)] = self.env.execute_query(
            SQL(
                """
                WITH added AS (
                    INSERT INTO oducustomer_journey (campaign_id,profile_id,position,due,state,request_id,entry_event_id,entry_date,repeat_event_id,segment_entry_id,segment_single,signup_entry,ab_variant,dispatch_rank,create_date)
                    SELECT %s,id,0,%s,'waiting',%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,statement_timestamp() AT TIME ZONE 'UTC' FROM (%s) members
                    ON CONFLICT DO NOTHING RETURNING id,profile_id
                )
                SELECT count(*), json_agg(json_build_array(id,profile_id)) FILTER (
                    WHERE %s OR profile_id IN (SELECT id FROM oducustomer_profile WHERE trace_enabled OR trace_until > %s)
                ) FROM added
            """,
                self.id,
                due,
                request_id,
                entry_event_id,
                entry_date,
                entry_event_id
                if entry_event_id and self.event_frequency == "each_event"
                else None,
                SQL("members.segment_entry_id") if segment_entries else SQL("NULL"),
                segment_entries and self.segment_frequency == "once",
                json.dumps(signup_entry) if signup_entry is not None else None,
                ab_variant,
                self._dispatch_rank(),
                members,
                active(self),
                fields.Datetime.now(),
            )
        )
        for journey_id, profile_id in traced or ():
            emit(
                self.env,
                "journey.enrolled",
                journey_id=journey_id,
                profile_id=profile_id,
                campaign_id=self.id,
                trigger=self.trigger,
                request_id=request_id,
                event_id=entry_event_id,
                entry_date=entry_date,
            )
        if count:
            self.invalidate_recordset(["journey_ids", "participant_count"], flush=False)
        return count

    def _enroll(self, profile=None, request_id=None, entry_event_id=None):
        domain = self.segment_id._audience_domain()
        if profile is not None:
            domain &= fields.Domain("id", "in", profile.ids)
        members = self.env["oducustomer.profile"]._search(domain).select()
        return self._insert_members(
            members,
            max(self.starts_at, fields.Datetime.now()),
            request_id,
            entry_event_id,
        )

    def _freeze_audience(self, request_id=None, *, domain=None):
        profiles = self.env["oducustomer.profile"]
        if domain is None:
            domain = self.segment_id._audience_domain()
        due = max(self.starts_at, fields.Datetime.now())
        sample = profiles.search(domain, order="id", limit=PAGE + 1)
        if len(sample) <= PAGE:
            return self._insert_members(
                SQL("SELECT unnest(%s::int[]) AS id", sample.ids), due, request_id
            )
        # One database snapshot at publication, without materializing the audience in Odoo.
        return self._freeze_pages(
            SQL("SELECT id, %s::timestamp AS due FROM (%s) eligible",
                due, profiles._search(domain).select()),
            request_id,
        )

    def _freeze_pages(self, member_times, request_id=None):
        rows = self.env.execute_query(
            SQL(
                """
            INSERT INTO oducustomer_admission_page(campaign_id,request_id,due,members,dispatch_rank)
            SELECT %s,%s,due,jsonb_agg(id ORDER BY id),%s
            FROM (SELECT id,due,(row_number() OVER (PARTITION BY due ORDER BY id)-1)/%s AS page
                    FROM (%s) eligible) numbered
            GROUP BY due,page ORDER BY due,page RETURNING jsonb_array_length(members)
        """,
                self.id, request_id, self._dispatch_rank(), PAGE, member_times,
            )
        )
        return sum(n for (n,) in rows)


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    def _admission_tick(self):
        cr = self.env.cr
        cr.execute(
            """SELECT p.id,p.campaign_id,p.request_id,p.due,p.members,
                      CASE WHEN p.ab_group='rest' THEN b.ab_winner ELSE p.ab_group END
                 FROM oducustomer_admission_page p
                 LEFT JOIN oducustomer_broadcast b ON b.campaign_id=p.campaign_id
                WHERE b.state IS DISTINCT FROM 'paused'
                  AND NOT EXISTS (SELECT FROM oducustomer_campaign c WHERE c.id=p.campaign_id
                                  AND (c.state IN ('paused','stopping','stopped','archived')
                                    OR (c.stop_policy='exit' AND c.stop_at<=statement_timestamp() AT TIME ZONE 'UTC')))
                  AND (p.ab_group IS DISTINCT FROM 'rest' OR b.ab_winner IS NOT NULL)
                ORDER BY p.dispatch_rank,p.id LIMIT 1 FOR UPDATE OF p SKIP LOCKED"""
        )
        page = cr.fetchone()
        campaigns = self.env["oducustomer.campaign"].sudo()
        if page:
            page_id, cid, request_id, due, members, variant = page
            campaigns.browse(cid)._insert_members(
                SQL("SELECT id FROM oducustomer_profile WHERE id=ANY(%s)", members),
                due,
                request_id,
                ab_variant=variant,
            )
            cr.execute("DELETE FROM oducustomer_admission_page WHERE id=%s", [page_id])
        segment_entries = self.env["oducustomer.segment.entry"]._consume_page()
        dirty = self._refresh_changed_profiles(campaigns)
        scan = self._reconcile_segment_page(campaigns)
        now = fields.Datetime.now()
        cr.execute(
            """SELECT id FROM oducustomer_campaign WHERE state='running' AND trigger='date'
                   AND (stop_at IS NULL OR stop_at > %s) AND starts_at<=%s AND (scan_due IS NULL OR scan_due<=%s)
                 ORDER BY scan_due NULLS FIRST,id LIMIT 1 FOR UPDATE SKIP LOCKED""",
            [now, now, now],
        )
        date_campaign = cr.fetchone()
        if date_campaign:
            campaigns.browse(date_campaign[0])._enroll_date_page(now)
        return bool(page or segment_entries or dirty or scan or date_campaign)

    def _refresh_changed_profiles(self, campaigns):
        cr = self.env.cr
        cr.execute("""
            SELECT id,profile_id,after_campaign FROM oducustomer_changed_profile
            WHERE after_campaign=(SELECT after_campaign FROM oducustomer_changed_profile ORDER BY id LIMIT 1)
            ORDER BY id LIMIT 128 FOR UPDATE SKIP LOCKED
        """)
        rows = cr.fetchall()
        if not rows:
            return False
        active = campaigns.search(
            [
                ("state", "=", "running"),
                "|", ("stop_at", "=", False), ("stop_at", ">", fields.Datetime.now()),
                ("trigger", "=", "segment"),
                ("segment_frequency", "=", "once"),
                ("exit_on_segment_leave", "=", False),
                ("id", ">", rows[0][2]),
            ],
            order="id",
            limit=4,
        )
        profiles = (
            self.env["oducustomer.profile"].sudo().browse([p for _, p, _ in rows])
        )
        for campaign in active:
            campaign._enroll(profiles)
        ids = [i for i, _, _ in rows]
        if len(active) == 4:
            cr.execute(
                "UPDATE oducustomer_changed_profile SET after_campaign=%s WHERE id=ANY(%s)",
                [active[-1].id, ids],
            )
        else:
            cr.execute(
                "DELETE FROM oducustomer_changed_profile WHERE id=ANY(%s)", [ids]
            )
        return True

    def _reconcile_segment_page(self, campaigns):
        now = fields.Datetime.now()
        cr = self.env.cr
        cr.execute(
            """
            SELECT id,coalesce(scan_after,0) FROM oducustomer_campaign
            WHERE state='running' AND trigger='segment' AND (stop_at IS NULL OR stop_at>%s) AND (scan_due IS NULL OR scan_due<=%s)
            ORDER BY scan_due NULLS FIRST,id LIMIT 1 FOR UPDATE SKIP LOCKED
        """,
            [now, now],
        )
        row = cr.fetchone()
        if not row:
            return False
        cid, after = row
        profiles = (
            self.env["oducustomer.profile"]
            .sudo()
            .search([("id", ">", after)], order="id", limit=PAGE)
        )
        if profiles:
            campaign = campaigns.browse(cid)
            if (
                campaign.segment_frequency == "each_entry"
                or campaign.exit_on_segment_leave
            ):
                campaign._record_segment_edges(profiles)
            else:
                campaign._enroll(profiles)
        more = len(profiles) == PAGE
        cr.execute(
            "UPDATE oducustomer_campaign SET scan_after=%s,scan_due=%s WHERE id=%s",
            [
                profiles[-1].id if more else 0,
                now if more else now + timedelta(minutes=15),
                cid,
            ],
        )
        return True

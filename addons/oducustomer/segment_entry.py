"""Record segment edges in the changing transaction; consume admissions in the service."""

from ast import literal_eval
from datetime import timedelta

from odoo import api, fields, models
from odoo.tools import SQL

from .admission import PAGE
from .trace_log import scoped


class SegmentEntry(models.Model):
    _name = "oducustomer.segment.entry"
    _description = "Segment campaign membership interval"
    _log_access = False

    campaign_id = fields.Many2one(
        "oducustomer.campaign", required=True, ondelete="cascade"
    )
    profile_id = fields.Many2one(
        "oducustomer.profile", required=True, ondelete="cascade"
    )
    number = fields.Integer(required=True)
    entered_at = fields.Datetime(required=True)
    left_at = fields.Datetime()
    pending = fields.Boolean()
    exit_pending = fields.Boolean()
    skipped_interval_days = fields.Integer(readonly=True)
    next_entry_at = fields.Datetime(readonly=True)
    _skipped_history = models.Index(
        "(profile_id,entered_at DESC) WHERE skipped_interval_days > 0"
    )
    source_journey_id = fields.Many2one("oducustomer.journey", ondelete="restrict")
    _number = models.Constraint(
        "UNIQUE(campaign_id,profile_id,number)", "Already recorded."
    )
    _current = models.UniqueIndex("(campaign_id,profile_id) WHERE left_at IS NULL")
    _pending = models.Index("(id) WHERE pending OR exit_pending")

    _pending_by_contact = models.Index("(campaign_id,profile_id,number) WHERE pending")

    def _spaced_entries(self, campaign, ids, eligible):
        """Use membership time even if the worker has accumulated a backlog.

        An older pending interval outside this locked page can be owned by a
        concurrent consumer. Leave this contact's later rows pending until that
        decision commits. All selected rows for other contacts can proceed.
        """
        rows = self.env.execute_query(
            SQL(
                """
            SELECT e.id,e.profile_id,e.entered_at,e.pending AND e.profile_id IN (%s),prior.entered_at
              FROM oducustomer_segment_entry e
              LEFT JOIN LATERAL (
                  SELECT j.segment_entry_id FROM oducustomer_journey j
                   WHERE j.campaign_id=e.campaign_id AND j.profile_id=e.profile_id
                     AND j.segment_entry_id IS NOT NULL
                   ORDER BY j.segment_entry_id DESC LIMIT 1
              ) last_journey ON e.pending
              LEFT JOIN oducustomer_segment_entry prior ON prior.id=last_journey.segment_entry_id
             WHERE e.id=ANY(%s) AND NOT EXISTS (
                 SELECT FROM oducustomer_segment_entry earlier
                  WHERE earlier.campaign_id=e.campaign_id AND earlier.profile_id=e.profile_id
                    AND earlier.pending AND earlier.number<e.number AND earlier.id<>ALL(%s)
             )
             ORDER BY e.profile_id,e.number
        """,
                eligible,
                ids,
                ids,
            )
        )
        processed = []
        admitted = []
        last_entry = {}
        skipped = {}
        days = campaign.segment_reentry_days
        for entry_id, profile_id, entered, can_enter, previous in rows:
            processed.append(entry_id)
            last = last_entry.get(profile_id, previous)
            if not can_enter:
                continue
            if last and (entered - last).days < days:
                try:
                    skipped[entry_id] = last + timedelta(days=days)
                except OverflowError:
                    # An unrestricted day count can exceed the representable calendar.
                    skipped[entry_id] = None
            else:
                admitted.append(entry_id)
                last_entry[profile_id] = entered
        if skipped:
            self.env.cr.execute(
                """UPDATE oducustomer_segment_entry e
                      SET skipped_interval_days=%s, next_entry_at=s.deadline
                     FROM unnest(%s::int[], %s::timestamp[]) s(id, deadline)
                    WHERE e.id=s.id""",
                [days, list(skipped), list(skipped.values())],
            )
            self.browse(list(skipped)).invalidate_recordset(
                ["skipped_interval_days", "next_entry_at"], flush=False
            )
        return processed, admitted

    @api.model
    def _consume_page(self):
        rows = self.env.execute_query(
            SQL(
                """SELECT id,campaign_id FROM oducustomer_segment_entry
                WHERE (pending OR exit_pending)
                  AND NOT EXISTS (SELECT FROM oducustomer_campaign c WHERE c.id=oducustomer_segment_entry.campaign_id
                                  AND (c.state IN ('paused','stopping','stopped','archived')
                                    OR (c.stop_policy='exit' AND c.stop_at<=statement_timestamp() AT TIME ZONE 'UTC'))) ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED""",
                PAGE,
            )
        )
        grouped = {}
        for entry_id, cid in rows:
            grouped.setdefault(cid, []).append(entry_id)
        processed = []
        for cid, ids in grouped.items():
            campaign = self.env["oducustomer.campaign"].sudo().browse(cid)
            eligible = (
                self.env["oducustomer.profile"]
                .sudo()
                ._search(campaign._segment_consent_domain())
                .select()
            )
            if (
                campaign.segment_frequency == "each_entry"
                and campaign.segment_reentry_days
            ):
                ids, admitted = self._spaced_entries(campaign, ids, eligible)
                members = SQL(
                    """SELECT profile_id AS id,id AS segment_entry_id FROM oducustomer_segment_entry
                                WHERE id=ANY(%s)""",
                    admitted,
                )
            else:
                members = SQL(
                    """SELECT profile_id AS id,id AS segment_entry_id FROM oducustomer_segment_entry
                                WHERE id=ANY(%s) AND pending AND profile_id IN (%s) %s""",
                    ids,
                    eligible,
                    SQL("""AND NOT EXISTS (SELECT FROM oducustomer_segment_entry earlier
                              WHERE earlier.campaign_id=oducustomer_segment_entry.campaign_id
                              AND earlier.profile_id=oducustomer_segment_entry.profile_id AND earlier.pending
                              AND earlier.number<oducustomer_segment_entry.number)""")
                    if campaign.segment_frequency == "once"
                    else SQL(""),
                )
            processed.extend(ids)
            campaign._insert_members(
                members,
                max(campaign.starts_at, fields.Datetime.now()),
                segment_entries=True,
            )
            if campaign.exit_on_segment_leave:
                journeys = (
                    self.env["oducustomer.journey"]
                    .sudo()
                    .search(
                        [
                            ("segment_entry_id", "in", ids),
                            ("segment_entry_id.left_at", "!=", False),
                            ("state", "not in", ["done", "exit"]),
                        ]
                    )
                )
                journeys._exit_left_segment()
        if processed:
            self.env.cr.execute(
                "UPDATE oducustomer_segment_entry SET pending=false,exit_pending=false WHERE id=ANY(%s)",
                [processed],
            )
        return bool(processed)


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    segment_frequency = fields.Selection(
        [("once", "Once per contact"), ("each_entry", "On every segment entry")],
        string="Entry frequency",
        default="once",
        required=True,
    )

    segment_reentry_days = fields.Integer(
        string="Minimum re-entry interval",
        help="Whole days from the last segment entry that started a journey. Zero allows every return.",
    )
    _nonnegative_reentry_days = models.Constraint(
        "CHECK(segment_reentry_days >= 0)",
        "The minimum re-entry interval cannot be negative.",
    )

    exit_on_segment_leave = fields.Boolean(
        string="Exit on leaving segment",
        help="End the active journey when the contact leaves this campaign’s segment.",
    )

    _recurring_segments = models.Index(
        "(segment_id,id) WHERE state='running' AND trigger='segment' AND (segment_frequency='each_entry' OR exit_on_segment_leave)"
    )

    def _segment_consent_domain(self):
        domain = fields.Domain("subscribed", "=", True)
        if self.topic_id:
            domain &= fields.Domain("topic_ids", "in", self.topic_id.ids)
        return domain

    @api.model
    def _observe_segment_changes(
        self, profiles=None, changed_fields=None, edited_segments=None
    ):
        """Restrict edge capture to opted-in campaigns and relevant membership inputs."""
        campaigns = self.sudo().search(
            [
                ("state", "in", ["running", "paused", "finishing"]),
                ("trigger", "=", "segment"),
                "|",
                ("segment_frequency", "=", "each_entry"),
                ("exit_on_segment_leave", "=", True),
            ]
        )
        source = self.env.context.get("oducustomer_source_journey")
        if not isinstance(source, type(self.env["oducustomer.journey"])):
            source = None
        ancestors = (
            self.env["oducustomer.event"]._source_campaign_ids(source)
            if source and campaigns
            else set()
        )
        for campaign in campaigns:
            segment = campaign.segment_id
            definition_changed = (
                edited_segments is not None
                and segment in edited_segments
                and changed_fields is None
            )
            if edited_segments is not None and not definition_changed:
                if not changed_fields or (
                    segment.kind == "manual" and segment not in edited_segments
                ):
                    continue
            if (
                changed_fields is not None
                and not segment._membership_fields().intersection(changed_fields)
            ):
                continue
            campaign._record_segment_edges(
                profiles, source, campaign.id not in ancestors
            )

    def _record_segment_edges(self, profiles=None, source=None, allow_entry=True):
        domain = self.segment_id._membership_domain()
        scope = SQL("")
        if profiles is not None:
            if not profiles:
                return
            domain &= fields.Domain("id", "in", profiles.ids)
            scope = SQL("AND e.profile_id=ANY(%s)", profiles.ids)
        profile_model = self.env["oducustomer.profile"]
        members = profile_model._search(domain).select()
        # No admissions during a pause or drain, but membership losses still
        # close earlier intervals, even when the profile returns before resume.
        if self.state != "running" or (self.stop_at and self.stop_at <= fields.Datetime.now()):
            self.env.execute_query(SQL("""
                UPDATE oducustomer_segment_entry e
                   SET left_at=statement_timestamp() AT TIME ZONE 'UTC', exit_pending=%s
                 WHERE e.campaign_id=%s AND e.left_at IS NULL %s
                   AND e.profile_id NOT IN (%s)
            """, self.exit_on_segment_leave, self.id, scope, members))
            self.env["oducustomer.segment.entry"].invalidate_model(["left_at"], flush=False)
            return
        consent = profile_model._search(self._segment_consent_domain()).select()
        self.env.execute_query(
            SQL(
                """
            WITH members AS MATERIALIZED (%s), closed AS (
                UPDATE oducustomer_segment_entry e SET left_at=statement_timestamp() AT TIME ZONE 'UTC', exit_pending=%s
                 WHERE e.campaign_id=%s AND e.left_at IS NULL %s
                   AND NOT EXISTS (SELECT FROM members m WHERE m.id=e.profile_id)
            )
            INSERT INTO oducustomer_segment_entry(campaign_id,profile_id,number,entered_at,pending,source_journey_id)
            SELECT %s,m.id,1+coalesce((SELECT max(e.number) FROM oducustomer_segment_entry e
                                        WHERE e.campaign_id=%s AND e.profile_id=m.id),0),
                   statement_timestamp() AT TIME ZONE 'UTC', %s AND m.id IN (%s), %s
              FROM members m WHERE NOT EXISTS (SELECT FROM oducustomer_segment_entry e
                               WHERE e.campaign_id=%s AND e.profile_id=m.id AND e.left_at IS NULL)
             ORDER BY m.id ON CONFLICT DO NOTHING
            """,
                members,
                self.exit_on_segment_leave,
                self.id,
                scope,
                self.id,
                self.id,
                allow_entry,
                consent,
                source.id if source else None,
                self.id,
            )
        )

        self.env["oducustomer.segment.entry"].invalidate_model(["left_at"], flush=False)


class Segment(models.Model):
    _inherit = "oducustomer.segment"

    def _membership_fields(self):
        if self.kind == "manual":
            return {"segment_ids"}
        watched = {
            term[0].split(".", 1)[0]
            for term in literal_eval(self.rule or "[]")
            if isinstance(term, (tuple, list))
        }
        if self.attribute_key:
            watched.add("attributes")
        if self.event_name:
            watched.add("event_ids")
        if self.email_suffix:
            watched.add("email")
        return watched


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    segment_entry_id = fields.Many2one(
        "oducustomer.segment.entry", readonly=True, copy=False, ondelete="restrict"
    )
    segment_single = fields.Boolean(readonly=True, copy=False)
    _single_segment_journey = models.UniqueIndex(
        "(campaign_id,profile_id) WHERE segment_single"
    )
    _last_segment_admission = models.Index(
        "(campaign_id,profile_id,segment_entry_id DESC) WHERE segment_entry_id IS NOT NULL"
    )
    _journey_interval = models.Index(
        "(segment_entry_id) WHERE segment_entry_id IS NOT NULL"
    )
    segment_entry_number = fields.Integer(
        related="segment_entry_id.number", string="Entry no."
    )
    segment_entered_at = fields.Datetime(
        related="segment_entry_id.entered_at", string="Entered at"
    )

    def _skip_open_deliveries(self, detail):
        if not self:
            return
        deliveries = (
            self.env["oducustomer.delivery"]
            .sudo()
            .search(
                [
                    ("journey_id", "in", self.ids),
                    ("state", "in", ["draft", "pending", "claimed"]),
                ]
            )
        )
        if deliveries:
            deliveries.write(
                dict(
                    state="skipped",
                    detail=detail,
                    finished_at=fields.Datetime.now(),
                )
            )
            for position, items in deliveries.grouped("step_sequence").items():
                items.journey_id.visit_ids.filtered(
                    lambda v: v.position == position
                ).write({"outcome": "skipped"})

    def _exit_left_segment(self, step_number=None):
        self._skip_open_deliveries(self.env._("Contact left the campaign segment."))
        for left_at, journeys in self.grouped(
            lambda j: j.segment_entry_id.left_at
        ).items():
            journeys.write(
                dict(
                    state="exit",
                    exit_reason="segment",
                    **({"exit_step": step_number} if step_number is not None else {}),
                    ended_at=left_at,
                    wait_deadline=False,
                )
            )
            for journey in journeys:
                scoped(
                    "journey.exit",
                    journey=journey,
                    reason="left_segment",
                    segment_id=journey.campaign_id.segment_id.id,
                )

    def _stop_for_segment_exit(self, *, lock=False, step_number=None):
        if (
            not self
            or not self.campaign_id.exit_on_segment_leave
            or not self.segment_entry_id
        ):
            return False
        if self.state == "exit":
            return True
        if lock:
            # Serialize the authorization boundary with the membership transaction.
            self.env.cr.execute(
                "SELECT id FROM oducustomer_segment_entry WHERE id=%s FOR SHARE",
                [self.segment_entry_id.id],
            )
        if self.state != "done" and self.segment_entry_id.left_at:
            self._exit_left_segment(step_number)
            return True
        return False


class Event(models.Model):
    _inherit = "oducustomer.event"

    @api.model_create_multi
    def create(self, vals_list):
        events = super().create(vals_list)
        events.profile_id._mark_segment_changes({"event_ids"})
        return events

    def write(self, values):
        if not {"name", "profile_id"}.intersection(values):
            return super().write(values)
        previous = self.profile_id
        result = super().write(values)
        (previous | self.profile_id)._mark_segment_changes({"event_ids"})
        return result

    def unlink(self):
        profiles = self.profile_id
        result = super().unlink()
        profiles._mark_segment_changes({"event_ids"})
        return result

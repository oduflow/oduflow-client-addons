from datetime import UTC, datetime, time, timedelta

from lxml import html

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import SQL

from .conditions import minute_of_day, window_zones
from .deploy.oducustomer_service.personalization import render_email
from .tracking import _trackable


class Broadcast(models.Model):
    _name = "oducustomer.broadcast"
    _description = "One-time email broadcast"
    _order = "id desc"

    name = fields.Char(required=True)
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("scheduled", "Scheduled"),
            ("sending", "Sending"),
            ("paused", "Paused"),
            ("complete", "Complete"),
        ],
        default="draft",
        required=True,
        readonly=True,
        copy=False,
    )
    template_id = fields.Many2one(
        "oducustomer.template", string="Email template", ondelete="restrict"
    )
    preview_profile_id = fields.Many2one(
        "oducustomer.profile", string="Preview contact"
    )
    preview_subject = fields.Char(compute="_preview", string="Subject")
    preview_body = fields.Html(compute="_preview", string="Email preview")
    segment_id = fields.Many2one(
        "oducustomer.segment", string="Audience segment", ondelete="restrict"
    )
    topic_id = fields.Many2one(
        "oducustomer.topic", string="Required subscription topic", ondelete="restrict"
    )
    frequency_count = fields.Integer(string="Maximum emails")
    frequency_hours = fields.Integer(string="Rolling period (hours)", default=24)
    track_engagement = fields.Boolean(string="Track opens and clicks", default=True)
    emails_per_minute = fields.Integer(string="Emails per minute", default=0)
    daily_ramp = fields.Boolean(string="Gradually increase daily volume")
    ramp_start = fields.Integer(string="Starting daily limit", default=500)
    ramp_target = fields.Integer(string="Target daily limit", default=2000)
    ramp_days = fields.Integer(string="Growth days", default=4)
    ramp_threshold = fields.Integer(string="4xx hold threshold (%)", default=5)
    ramp_preview = fields.Char(string="Planned daily limits", compute="_compute_ramp_preview")
    ramp_day = fields.Date(string="Sending day (UTC)", readonly=True, copy=False)
    ramp_stage = fields.Integer(readonly=True, copy=False)
    ramp_limit = fields.Integer(string="Active daily limit", readonly=True, copy=False)
    ramp_used = fields.Integer(string="New emails authorized", readonly=True, copy=False)
    ramp_note = fields.Char(string="Daily limit decision", compute="_compute_ramp_note")
    ramp_sample = fields.Json(readonly=True, copy=False)
    ramp_history_ids = fields.One2many(
        "oducustomer.broadcast.ramp.day", "broadcast_id", string="Daily limit history", readonly=True, copy=False,
    )
    _valid_daily_ramp = models.Constraint(
        "CHECK (NOT daily_ramp OR (ramp_start > 0 AND ramp_target > ramp_start "
        "AND ramp_days BETWEEN 2 AND 365 AND ramp_threshold BETWEEN 0 AND 100))",
        "Choose a positive starting limit, a higher target, 2–365 growth days and a threshold from 0 to 100%.",
    )
    pace_buckets = fields.Json(readonly=True, copy=False, groups="base.group_system")
    pace_resume_at = fields.Datetime(readonly=True, copy=False)
    _positive_send_rate = models.Constraint(
        "CHECK(emails_per_minute >= 0)", "Emails per minute must be zero or greater."
    )
    timing = fields.Selection(
        [("now", "Send now"), ("later", "Schedule for later"),
         ("local", "Schedule in each recipient’s time zone")],
        default="now",
        required=True,
    )
    scheduled_at = fields.Datetime(string="Send at")
    local_date = fields.Date(string="Recipient local date")
    local_clock = fields.Char(string="Recipient local time", default="09:00")
    fallback_zone = fields.Selection(
        lambda self: [(z, z) for z in sorted(window_zones())],
        string="Fallback time zone", default="UTC",
    )
    conversion_event = fields.Char(string="Conversion event")
    conversion_days = fields.Integer(string="Conversion window (days)", default=3)
    campaign_id = fields.Many2one(
        "oducustomer.campaign", readonly=True, copy=False, ondelete="restrict"
    )
    captured_at = fields.Datetime(
        string="Audience selected at", readonly=True, copy=False
    )
    audience_size = fields.Integer(
        string="Selected recipients", readonly=True, copy=False
    )
    estimate = fields.Integer(string="Estimated recipients", compute="_estimate")
    setup_issue = fields.Char(compute="_review_issue")
    review_timezone = fields.Char(string="Time zone", compute="_review_timezone")
    results_at = fields.Datetime(string="Statistics updated", compute="_results")
    pending = fields.Integer(compute="_results")
    accepted = fields.Integer(string="SMTP accepted", compute="_results")
    skipped = fields.Integer(compute="_results")
    failed = fields.Integer(compute="_results")
    unconfirmed = fields.Integer(compute="_results")
    preview_link_stats = fields.Json(compute="_results")
    preview_stats_ready = fields.Boolean(compute="_results")
    ranked_links = fields.Json(string="Most-clicked links", compute="_results")
    daily_volume = fields.Json(string="Daily send volume (UTC)", compute="_results")
    opened = fields.Integer(compute="_results")
    clicked = fields.Integer(compute="_results")
    converted = fields.Integer(compute="_results")

    _campaign_once = models.Constraint(
        "UNIQUE(campaign_id)", "A campaign belongs to one broadcast."
    )
    _due = models.Index("(scheduled_at, id) WHERE state='scheduled'")
    _sending = models.Index("(campaign_id) WHERE state='sending'")
    _managed = {"ab_checks", "ab_sample", "ab_deadline", "ab_winner", "ab_scores", "ab_reason",
                "state", "campaign_id", "captured_at", "audience_size", "pace_buckets", "pace_resume_at",
                "ramp_day", "ramp_stage", "ramp_limit", "ramp_used", "ramp_sample", "ramp_history_ids"}

    @api.model_create_multi
    def create(self, vals_list):
        return super().create(
            [
                dict(
                    {k: v for k, v in vals.items() if k not in self._managed},
                    state="draft",
                    campaign_id=False,
                    captured_at=False,
                    audience_size=0,
                    ab_checks=False, ab_sample=0, ab_deadline=False, ab_winner=False, ab_scores=False, ab_reason=False,
                )
                for vals in vals_list
            ]
        )

    def _lock(self):
        self.check_access("write")
        self.env.execute_query(
            SQL(
                "SELECT id FROM oducustomer_broadcast WHERE id IN %s ORDER BY id FOR UPDATE",
                tuple(self.ids),
            )
        )
        self.invalidate_recordset()

    def write(self, vals):
        if self:
            self._lock()
        if self._managed.intersection(vals) or any(b.state != "draft" for b in self):
            raise UserError(self.env._("Only draft broadcasts can be edited."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_drafts(self):
        if self:
            self._lock()
        if any(b.state != "draft" for b in self):
            raise UserError(self.env._("Only draft broadcasts can be deleted."))

    @api.depends(
        "campaign_id.revision",
        "template_id.subject",
        "template_id.body",
        "template_id.block_ids.sequence",
        "template_id.block_ids.placement",
        "template_id.block_ids.block_id.body",
        "preview_profile_id.name",
        "preview_link_stats",
        "track_engagement",
    )
    @api.depends_context("lang")
    def _preview(self):
        for broadcast in self:
            if broadcast.campaign_id:
                step = broadcast.campaign_id.revision[0]
                subject, body = step["subject"], step["body"]
                if broadcast.track_engagement and broadcast.preview_link_stats:
                    body = broadcast._annotate_preview_links(body)
            else:
                template = broadcast.template_id
                subject = template.subject or ""
                body = template._composed_body() if template else ""
            broadcast.preview_subject, broadcast.preview_body = render_email(
                subject, body, broadcast.preview_profile_id.name or "", {}
            )

    def _annotate_preview_links(self, body):
        # Match the frozen href before personalization, just as SMTP tracking does.
        counts = {row["destination"]: row for row in self.preview_link_stats["rows"]}
        root = html.fragment_fromstring(body or "", create_parent="div")
        for link in root.iter("a"):
            destination = (link.get("href") or "").strip()
            if not _trackable(destination):
                continue
            row = counts.get(destination, {})
            badge = html.Element("span", {"class": "badge rounded-pill text-bg-light border ms-1"})
            badge.text = self.env._(
                "Recipients %(recipients)s · Clicks %(clicks)s",
                recipients=row.get("recipients", 0), clicks=row.get("clicks", 0),
            )
            badge.tail, link.tail = link.tail, None
            link.addnext(badge)
        return html.tostring(root, encoding="unicode", method="html")

    def _audience(self):
        if not self.segment_id and not self.previous_broadcast_id:
            return fields.Domain.FALSE
        domain = (self.segment_id._audience_domain() if self.segment_id
                  else fields.Domain("subscribed", "=", True))
        if self.previous_broadcast_id:
            domain &= self._previous_audience()
        if self.topic_id:
            domain &= fields.Domain("topic_ids", "in", self.topic_id.ids)
        return domain

    @api.depends("segment_id", "topic_id", "previous_broadcast_id", "previous_metric",
                 "click_destination", "captured_at", "audience_size")
    def _estimate(self):
        for b in self:
            b.estimate = (
                b.audience_size if b.captured_at
                else self.env["oducustomer.profile"].search_count(b._audience())
            )

    def _local_datetime(self):
        minute = minute_of_day(self.local_clock)
        return datetime.combine(self.local_date, time(minute // 60, minute % 60))

    def _setup_issue(self):
        if not (self.segment_id or self.previous_broadcast_id) or not self.template_id:
            return self.env._("Choose an email template and a segment or previous broadcast.")
        if self.previous_broadcast_id and (issue := self._previous_issue()):
            return issue
        if self.timing == "later" and (
            not self.scheduled_at or self.scheduled_at <= fields.Datetime.now()
        ):
            return self.env._("Choose a future send time.")
        if self.timing == "local":
            if not self.local_date or not self.fallback_zone:
                return self.env._("Choose a local date and a fallback time zone.")
            try:
                local = self._local_datetime()
            except ValueError:
                return self.env._("Enter a local time in HH:MM format.")
            if local + timedelta(hours=12) <= fields.Datetime.now():
                return self.env._("This local send time has passed in every time zone.")
        if self.frequency_count < 0 or (
            self.frequency_count and not 1 <= self.frequency_hours <= 8760
        ):
            return self.env._("Check the email limit and rolling period.")
        if self.conversion_event and not (
            self.conversion_event.strip() and 1 <= self.conversion_days <= 365
        ):
            return self.env._(
                "Choose a conversion event and a window from 1 to 365 days."
            )

        return False

    @api.depends(
        "segment_id",
        "previous_broadcast_id",
        "previous_metric",
        "click_destination",
        "template_id",
        "timing",
        "scheduled_at",
        "local_date",
        "local_clock",
        "fallback_zone",
        "frequency_count",
        "frequency_hours",
        "conversion_event",
        "conversion_days",
    )
    def _review_issue(self):
        for broadcast in self:
            broadcast.setup_issue = broadcast._setup_issue()

    @api.depends_context("tz", "uid")
    def _review_timezone(self):
        for broadcast in self:
            broadcast.review_timezone = (
                self.env.context.get("tz") or self.env.user.tz or "UTC"
            )

    def action_test_email(self):
        self.ensure_one()
        self.check_access("write")
        if self.state != "draft" or not self.template_id:
            raise UserError(
                self.env._("Choose an email template in a draft broadcast.")
            )
        return self.template_id._test_for_profile(self.preview_profile_id)

    def action_csv_recipients(self):
        self.ensure_one()
        self.check_access("write")
        if self.state != "draft":
            raise UserError(self.env._("Only draft broadcasts can be edited."))
        return dict(type="ir.actions.act_window", res_model="oducustomer.broadcast.csv",
                    name=self.env._("Select CSV recipients"), views=[(False, "form")], target="new",
                    context={"default_broadcast_id": self.id})

    def action_review(self):
        self.ensure_one()
        self.check_access("write")
        return dict(
            type="ir.actions.act_window",
            name=self.env._("Review broadcast"),
            res_model=self._name,
            res_id=self.id,
            target="new",
            views=[(self.env.ref("oducustomer.view_broadcast_review").id, "form")],
        )

    def action_confirm(self):
        self.ensure_one()
        self._lock()
        if self.state == "draft":
            if issue := self._setup_issue():
                raise ValidationError(issue)
            due = self.scheduled_at if self.timing == "later" else fields.Datetime.now()
            if self.timing == "local":
                # UTC+14 is the first zone to reach a given wall-clock time.
                due = self._local_datetime() - timedelta(hours=14)
            campaign = self.env["oducustomer.campaign"].create(
                dict(
                    name=self.name,
                    # The backing campaign requires a segment. Capture uses _audience()
                    # so a changed source segment cannot erase prior recipients.
                    segment_id=self.segment_id.id or self.previous_broadcast_id.campaign_id.segment_id.id,
                    starts_at=due,
                    topic_id=self.topic_id.id,
                    track_engagement=self.track_engagement,
                    step_ids=[
                        Command.create(
                            dict(
                                kind="email",
                                template_id=self.template_id.id,
                                alternate_id=self.ab_template_id.id if self.ab_enabled else False,
                                frequency_count=self.frequency_count,
                                frequency_hours=self.frequency_hours,
                                conversion_event=self.conversion_event,
                                conversion_window=self.conversion_days,
                                conversion_unit="days",
                            )
                        )
                    ],
                )
            )
            campaign._schedule(defer_audience=True)
            super().write(
                dict(state="scheduled", campaign_id=campaign.id, scheduled_at=due)
            )
        return dict(type="ir.actions.act_window_close")

    def _stage_limit(self, stage):
        return self.ramp_start + (self.ramp_target - self.ramp_start) * (stage - 1) // (self.ramp_days - 1)

    @api.depends("ramp_start", "ramp_target", "ramp_days")
    def _compute_ramp_preview(self):
        for b in self:
            b.ramp_preview = " → ".join(str(b._stage_limit(i)) for i in range(1, b.ramp_days + 1)) if (
                2 <= b.ramp_days <= 365 and 0 < b.ramp_start < b.ramp_target
            ) else False

    @api.depends("ramp_sample", "ramp_day")
    @api.depends_context("lang")
    def _compute_ramp_note(self):
        for b in self:
            sample = b.ramp_sample
            if not sample:
                b.ramp_note = self.env._("Starting daily limit.") if b.ramp_day else False
                continue
            status = sample["decision"]
            if status == "refusals":
                decision = self.env._("Growth paused because the 4xx rate exceeded the threshold.")
            elif status == "incomplete":
                decision = self.env._("Limit held pending confirmed SMTP results.")
            elif status == "target":
                decision = self.env._("Target daily limit reached.")
            else:
                decision = self.env._("Daily limit advanced.")
            b.ramp_note = self.env._(
                "%(decision)s %(day)s UTC: %(refused)s of %(total)s emails received a 4xx (%(rate)s%%).",
                decision=decision, day=sample["day"], refused=sample["refused"], total=sample["total"],
                rate=round(100 * sample["refused"] / sample["total"], 2) if sample["total"] else 0,
            )

    def _ramp_day_counts(self):
        self.env["oducustomer.delivery.attempt"].flush_model()
        self.env.cr.execute("""
            SELECT count(DISTINCT a.delivery_id),
                   count(DISTINCT a.delivery_id) FILTER (WHERE a.smtp_code BETWEEN 400 AND 499),
                   count(*) FILTER (WHERE a.outcome IN ('sending','unknown'))
              FROM oducustomer_delivery_attempt a
              JOIN oducustomer_delivery d ON d.id=a.delivery_id
             WHERE d.campaign_id=%s AND a.started_at >= %s AND a.started_at < %s
        """, [self.campaign_id.id, self.ramp_day, self.ramp_day + timedelta(days=1)])
        return self.env.cr.fetchone()

    def _save_ramp_day(self, day, limit, **values):
        # The worker holds the broadcast lock at rollover and completion.
        history = self.env["oducustomer.broadcast.ramp.day"].sudo()
        entry = history.search([("broadcast_id", "=", self.id), ("day", "=", day)], limit=1)
        if entry:
            entry.write(values)
        else:
            history.create(dict(broadcast_id=self.id, day=day, daily_limit=limit, **values))

    def _finish_ramp_history(self):
        total, refused, _ = self._ramp_day_counts()
        self._save_ramp_day(self.ramp_day, self.ramp_limit, total=total, refused=refused, decision="complete")

    def _start_ramp_day(self, today):
        stage = self.ramp_stage or 1
        sample = False
        if self.ramp_day:
            total, refused, incomplete = self._ramp_day_counts()
            if stage >= self.ramp_days:
                decision = "target"
            elif refused * 100 > total * self.ramp_threshold:
                decision = "refusals"
            elif not total or incomplete:
                decision = "incomplete"
            else:
                stage += 1
                decision = "advance"
            sample = dict(day=self.ramp_day.isoformat(), decision=decision, total=total, refused=refused)
            self._save_ramp_day(self.ramp_day, self.ramp_limit, total=total, refused=refused,
                                next_limit=self._stage_limit(stage), decision=decision)
        self._save_ramp_day(today, self._stage_limit(stage), decision="open")
        super().write(dict(ramp_day=today, ramp_stage=stage, ramp_limit=self._stage_limit(stage),
                           ramp_used=0, ramp_sample=sample))

    def _reserve_send_slot(self, now, *, retry=False):
        """The caller holds the broadcast row lock through authorization and reservation."""
        if self.pace_resume_at and self.pace_resume_at > now:
            return False
        if self.daily_ramp:
            if self.ramp_day != now.date():
                self._start_ramp_day(now.date())
            if not retry:
                if self.ramp_used >= self.ramp_limit:
                    return False
                super().write({"ramp_used": self.ramp_used + 1})
        if not self.emails_per_minute:
            return True
        second = int(now.replace(tzinfo=UTC).timestamp())
        # UTC seconds round down. Keep the last bucket until every reservation
        # in it is at least 60 seconds old, including one made near its end.
        buckets = {int(k): n for k, n in (self.pace_buckets or {}).items()
                   if int(k) + 61 > second}
        buckets[second] = buckets.get(second, 0) + 1
        resume = False
        if sum(buckets.values()) >= self.emails_per_minute:
            resume = datetime.fromtimestamp(min(buckets) + 61, UTC).replace(tzinfo=None)
        super().write({"pace_buckets": {str(k): n for k, n in buckets.items()},
                       "pace_resume_at": resume})
        return True

    def action_pause(self):
        self.ensure_one()
        self._lock()
        if self.state in ("scheduled", "sending"):
            super().write({"state": "paused"})
            self.flush_recordset(["state"])

    def action_resume(self):
        self.ensure_one()
        self._lock()
        if self.state == "paused":
            super().write({"state": "sending" if self.captured_at else "scheduled"})
            self.flush_recordset(["state"])
            self.env["oducustomer.delivery"]._wake()

    def _capture_due(self):
        self.flush_model(["state", "scheduled_at", "campaign_id"])
        rows = self.env.execute_query(
            SQL(
                """
            SELECT id FROM oducustomer_broadcast WHERE state='scheduled' AND scheduled_at <= %s
            ORDER BY scheduled_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
        """,
                fields.Datetime.now(),
            )
        )
        if not rows:
            return False
        broadcast = self.browse(rows[0][0])
        if broadcast.timing == "local":
            count = broadcast._freeze_local_audience()
        elif broadcast.ab_enabled:
            members = self.env["oducustomer.profile"]._search(broadcast._audience()).select()
            count = broadcast._freeze_test(SQL("SELECT id, %s::timestamp AS due FROM (%s) eligible",
                                               fields.Datetime.now(), members))
        else:
            count = broadcast.campaign_id._freeze_audience(domain=broadcast._audience())
        super(Broadcast, broadcast).write(
            dict(
                state="sending" if count else "complete",
                captured_at=fields.Datetime.now(),
                audience_size=count,
            )
        )
        self.env["oducustomer.workflow.summary"]._request(broadcast.campaign_id)
        return True

    def _freeze_local_audience(self):
        profiles = self.env["oducustomer.profile"]
        profiles.flush_model(["attributes"])
        members = profiles._search(self._audience()).select()
        # Resolve against PostgreSQL's installed zones before using profile input.
        member_times = SQL(
            """
            SELECT p.id, (%s::timestamp AT TIME ZONE COALESCE(z.name, %s))
                             AT TIME ZONE 'UTC' AS due
              FROM (%s) member JOIN oducustomer_profile p ON p.id=member.id
              LEFT JOIN pg_timezone_names z ON z.name=btrim(p.attributes->>'timezone')
                                          AND z.name=ANY(%s)
            """,
            self._local_datetime(), self.fallback_zone, members, sorted(window_zones()),
        )
        if self.ab_enabled:
            return self._freeze_test(member_times)
        return self.campaign_id._freeze_pages(member_times)

    @api.depends("state", "campaign_id", "audience_size")
    def _results(self):
        for b in self:
            updated, payload = (
                self.env["oducustomer.workflow.summary"]._request(b.campaign_id)
                if b.captured_at
                else (False, {})
            )
            metrics = payload.get("emails", {}).get("1", {})
            b.results_at = updated
            b.accepted = metrics.get("accepted", 0)
            b.skipped = metrics.get("skipped", 0) + payload.get("broadcast_exits", 0)
            b.failed = metrics.get("failed", 0)
            b.unconfirmed = metrics.get("unknown", 0)
            b.pending = (
                b.audience_size - b.accepted - b.skipped - b.failed - b.unconfirmed
            )
            b.opened = metrics.get("open", 0)
            b.clicked = metrics.get("click", 0)
            # Legacy snapshots only cover the top 20, so cannot establish zeros elsewhere.
            rows = payload.get("broadcast_links")
            ranking = rows[:20] if rows is not None else payload.get("ranked_links")
            b.ranked_links = {"rows": ranking} if ranking is not None else False
            b.daily_volume = {"rows": payload["broadcast_volume"]} if "broadcast_volume" in payload else False
            b.preview_stats_ready = rows is not None
            b.preview_link_stats = {"rows": rows} if rows is not None else False
            b.converted = metrics.get("converted", 0)

    def action_recipients(self):
        self.ensure_one()
        self.check_access("read")
        return dict(
            type="ir.actions.act_window",
            name=self.env._("Broadcast recipients"),
            res_model="oducustomer.journey",
            views=[(self.env.ref("oducustomer.view_broadcast_recipients").id, "list")],
            domain=[("campaign_id", "=", self.campaign_id.id)],
        )

    def action_deliveries(self):
        self.ensure_one()
        self.check_access("read")
        action = self.env["ir.actions.actions"]._for_xml_id(
            "oducustomer.action_delivery"
        )
        action["domain"] = [("campaign_id", "=", self.campaign_id.id)]
        return action


class BroadcastRampDay(models.Model):
    _name = "oducustomer.broadcast.ramp.day"
    _description = "Broadcast daily limit history"
    _rec_name = "day"
    _order = "day desc"
    _log_access = False

    broadcast_id = fields.Many2one("oducustomer.broadcast", required=True, ondelete="cascade")
    day = fields.Date(string="Sending day (UTC)", required=True)
    daily_limit = fields.Integer(string="Daily limit", required=True)
    total = fields.Integer(string="Emails attempted")
    refused = fields.Integer(string="Emails with 4xx")
    rate = fields.Float(string="4xx rate (%)", digits=(5, 2), compute="_compute_rate")
    next_limit = fields.Integer(string="Next daily limit")
    decision = fields.Selection([
        ("open", "Day in progress"), ("advance", "Growth approved"),
        ("refusals", "Growth paused: 4xx threshold exceeded"),
        ("incomplete", "Growth paused: insufficient confirmed results"),
        ("target", "Target limit maintained"), ("complete", "Broadcast complete"),
    ], string="Growth decision", required=True)
    _unique_day = models.Constraint("UNIQUE(broadcast_id, day)", "Each broadcast has one limit per sending day.")

    @api.depends("total", "refused")
    def _compute_rate(self):
        for row in self:
            row.rate = 100 * row.refused / row.total if row.total else 0


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    broadcast_ids = fields.One2many("oducustomer.broadcast", "campaign_id")


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    delivery_ids = fields.One2many("oducustomer.delivery", "journey_id")
    broadcast_outcome = fields.Selection(
        selection="_broadcast_outcomes",
        compute="_broadcast_outcome",
        string="Email outcome",
    )

    @api.model
    def _broadcast_outcomes(self):
        return (
            self.env["oducustomer.delivery"]
            ._fields["state"]
            ._description_selection(self.env)
        )

    @api.depends("delivery_ids.state", "state")
    def _broadcast_outcome(self):
        for journey in self:
            delivery = journey.delivery_ids[:1]
            journey.broadcast_outcome = (
                delivery.state
                if delivery
                else ("skipped" if journey.state == "exit" else "pending")
            )


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    def _admission_tick(self):
        captured = self.env["oducustomer.broadcast"].sudo()._capture_due()
        return super()._admission_tick() or captured


class WorkflowSummary(models.Model):
    _inherit = "oducustomer.workflow.summary"

    def _refresh(self):
        super()._refresh()
        b = self.campaign_id.broadcast_ids
        if not b:
            return
        exits = self.env["oducustomer.journey"].search_count(
            [
                ("campaign_id", "=", self.campaign_id.id),
                ("state", "=", "exit"),
                ("delivery_ids", "=", False),
            ]
        )
        links = []
        if b.track_engagement:
            self.env["oducustomer.tracker"].flush_model(["destination"])
            self.env.cr.execute(
                """
                SELECT t.destination, count(DISTINCT d.profile_id) AS recipients,
                       sum(t.hits) AS clicks
                  FROM oducustomer_tracker t
                  JOIN oducustomer_delivery d ON d.id=t.delivery_id
                 WHERE t.campaign_id=%s AND d.campaign_id=t.campaign_id
                   AND t.kind='click' AND t.hits>0 AND t.destination IS NOT NULL
                   AND d.journey_id IS NOT NULL AND d.step_sequence=1 AND d.state='accepted'
                 GROUP BY t.destination
                 ORDER BY recipients DESC, clicks DESC, t.destination
                """,
                [b.campaign_id.id],
            )
            links = self.env.cr.dictfetchall()
        self.payload = dict(self.payload, broadcast_exits=exits, broadcast_links=links)
        metrics = self.payload.get("emails", {}).get("1", {})
        finished = exits + sum(
            metrics.get(k, 0) for k in ("accepted", "failed", "skipped", "unknown")
        )
        if b.state == "sending" and b.ab_enabled and not b.ab_winner:
            b._refresh_test(finished)
        if b.state == "sending" and finished == b.audience_size:
            super(Broadcast, b).write({"state": "complete"})
            if b.daily_ramp and b.ramp_day:
                b._finish_ramp_history()

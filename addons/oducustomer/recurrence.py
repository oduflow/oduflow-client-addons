"""Calendar schedules that publish independent one-time newsletter broadcasts."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL

from .conditions import minute_of_day, window_zones
from .frequency import PRIORITIES


WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
BATCH_SIZE = 10
GRACE_PERIOD = timedelta(hours=1)


class Newsletter(models.Model):
    _name = "oducustomer.recurrence"
    _description = "Recurring newsletter"
    _order = "next_run, id desc"

    name = fields.Char(required=True)
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("running", "Running"),
            ("paused", "Paused"),
            ("done", "Complete"),
        ],
        default="draft",
        required=True,
        readonly=True,
        copy=False,
    )
    template_id = fields.Many2one(
        "oducustomer.template",
        string="Email template",
        required=True,
        ondelete="restrict",
    )
    segment_id = fields.Many2one(
        "oducustomer.segment",
        string="Audience segment",
        required=True,
        ondelete="restrict",
    )
    topic_id = fields.Many2one(
        "oducustomer.topic", string="Required subscription topic", ondelete="restrict"
    )
    track_engagement = fields.Boolean(string="Track opens and clicks", default=True)
    emails_per_minute = fields.Integer(string="Emails per minute")
    send_priority = fields.Selection(PRIORITIES, default="normal", required=True)
    frequency_count = fields.Integer(string="Maximum emails")
    frequency_hours = fields.Integer(string="Rolling period (hours)", default=24)
    preview_subject = fields.Char(
        related="template_id.preview_subject", string="Subject"
    )
    preview_body = fields.Html(
        related="template_id.preview_body", string="Email preview"
    )
    estimate = fields.Integer(string="Estimated recipients", compute="_estimate")

    cadence = fields.Selection(
        [("daily", "Daily"), ("weekly", "Weekly"), ("monthly", "Monthly")],
        required=True,
        default="weekly",
        string="Repeat",
    )
    interval = fields.Integer(string="Repeat every", default=1, required=True)
    monday = fields.Boolean(default=True)
    tuesday = fields.Boolean()
    wednesday = fields.Boolean()
    thursday = fields.Boolean()
    friday = fields.Boolean()
    saturday = fields.Boolean()
    sunday = fields.Boolean()
    month_day = fields.Integer(string="Day of month", default=1)
    start_date = fields.Date(required=True, default=fields.Date.context_today)
    end_date = fields.Date()
    timezone = fields.Selection(
        lambda self: [(z, z) for z in sorted(window_zones())],
        required=True,
        string="Time zone",
        default=lambda self: self.env.user.tz or "UTC",
    )
    local_time = fields.Char(required=True, string="Local send time", default="09:00")
    upcoming = fields.Text(string="Upcoming issues", compute="_compute_upcoming")
    next_run = fields.Datetime(string="Next issue", readonly=True, copy=False)
    last_date = fields.Date(readonly=True, copy=False)
    last_broadcast_id = fields.Many2one(
        "oducustomer.broadcast",
        string="Last broadcast",
        readonly=True,
        copy=False,
        ondelete="restrict",
    )
    publisher_id = fields.Many2one(
        "res.users",
        string="Activated by",
        readonly=True,
        copy=False,
        ondelete="restrict",
    )
    company_id = fields.Many2one(
        "res.company", readonly=True, copy=False, ondelete="restrict"
    )
    problem = fields.Text(readonly=True, copy=False)
    run_ids = fields.One2many(
        "oducustomer.recurrence.run",
        "recurrence_id",
        string="Issue history",
        readonly=True,
        copy=False,
    )
    _due = models.Index("(next_run, id) WHERE state='running'")
    _managed = {
        "state": "draft",
        "publisher_id": False,
        "company_id": False,
        "last_broadcast_id": False,
        "next_run": False,
        "last_date": False,
        "problem": False,
        "run_ids": False,
    }
    _rule_fields = (
        "cadence",
        "interval",
        "month_day",
        "start_date",
        "end_date",
        "timezone",
        "local_time",
        *WEEKDAYS,
    )

    @api.model_create_multi
    def create(self, vals_list):
        # Also override context defaults that could otherwise start a schedule.
        return super().create([dict(values, **self._managed) for values in vals_list])

    def _lock(self):
        if not self:
            return
        self.check_access("write")
        self.flush_recordset()
        self.env.execute_query(
            SQL(
                "SELECT id FROM oducustomer_recurrence WHERE id IN %s ORDER BY id FOR UPDATE",
                tuple(self.ids),
            )
        )
        self.invalidate_recordset()

    def write(self, values):
        self._lock()
        if self._managed.keys() & values.keys() or any(
            r.state not in ("draft", "paused") for r in self
        ):
            raise UserError(
                self.env._("Edit a draft or pause the newsletter before changing it.")
            )
        return super().write(values)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_drafts(self):
        self._lock()
        if any(r.state != "draft" for r in self):
            raise UserError(self.env._("Only draft newsletters can be deleted."))

    def _rule_error(self):
        if not self.start_date or (self.end_date and self.end_date < self.start_date):
            return self.env._("Choose a start date and an end date on or after it.")
        if not 1 <= self.interval <= 365:
            return self.env._("Choose a repeat interval from 1 to 365.")
        if self.cadence == "monthly" and not 1 <= self.month_day <= 31:
            return self.env._("Choose a day of the month from 1 to 31.")
        if self.cadence == "weekly" and not any(self[key] for key in WEEKDAYS):
            return self.env._("Select at least one weekday.")
        if self.timezone not in window_zones():
            return self.env._("Choose a time zone.")
        try:
            minute_of_day(self.local_time)
        except ValueError:
            return self.env._("Enter a local time in HH:MM format.")

    @api.constrains(*_rule_fields, "emails_per_minute")
    def _validate_rule(self):
        for schedule in self:
            if issue := schedule._rule_error():
                raise ValidationError(issue)
            if schedule.emails_per_minute < 0:
                raise ValidationError(
                    self.env._("Emails per minute must be zero or greater.")
                )

    def _on_or_after(self, day):
        """Jump directly to the applicable cycle even for a very old anchor."""
        start = self.start_date
        day = max(day, start)
        if self.cadence == "daily":
            return day + timedelta(days=(start - day).days % self.interval)
        if self.cadence == "monthly":
            months = (day.year - start.year) * 12 + day.month - start.month
            target = day + relativedelta(
                months=(-months) % self.interval, day=self.month_day
            )
            if target < day:
                target += relativedelta(months=self.interval, day=self.month_day)
            return target
        anchor = start - timedelta(days=start.weekday())
        monday = day - timedelta(days=day.weekday())
        monday += timedelta(weeks=((anchor - monday).days // 7) % self.interval)
        weekdays = [n for n, key in enumerate(WEEKDAYS) if self[key]]
        for number in weekdays:
            target = monday + timedelta(days=number)
            if target >= day:
                return target
        return monday + timedelta(weeks=self.interval, days=weekdays[0])

    def _local(self, utc):
        return utc.replace(tzinfo=UTC).astimezone(ZoneInfo(self.timezone))

    def _next_after(self, after, *, issued=None):
        """UTC naive instant. One issue per local day, using the first fold."""
        minute = minute_of_day(self.local_time)
        clock = time(minute // 60, minute % 60)
        try:
            day = self._local(after).date()
            if issued:
                day = max(day, issued + timedelta(days=1))
            while True:
                day = self._on_or_after(day)
                if self.end_date and day > self.end_date:
                    return False
                local = datetime.combine(day, clock, ZoneInfo(self.timezone))
                instant = local.astimezone(UTC).replace(tzinfo=None)
                # Round-tripping a spring gap shifts by the gap. A whole missing
                # calendar date must never create two issues the following day.
                if instant > after and self._local(instant).date() == day:
                    return instant
                day += timedelta(days=1)
        except (OverflowError, ValueError):
            return False  # no later representable calendar date

    @api.depends(*_rule_fields, "state", "next_run", "last_date")
    @api.depends_context("lang")
    def _compute_upcoming(self):
        for schedule in self:
            if schedule.state == "done":
                schedule.upcoming = False
                continue
            if issue := schedule._rule_error():
                schedule.upcoming = issue
                continue
            slot = schedule.next_run or schedule._next_after(
                fields.Datetime.now(), issued=schedule.last_date
            )
            upcoming = []
            while slot and len(upcoming) < 3:
                local = schedule._local(slot)
                upcoming.append(local.strftime("%Y-%m-%d · %H:%M %Z"))
                slot = schedule._next_after(slot, issued=local.date())
            schedule.upcoming = "\n".join(upcoming) or self.env._(
                "No future dates in this schedule."
            )

    @api.depends("segment_id", "topic_id")
    def _estimate(self):
        for schedule in self:
            draft = self.env["oducustomer.broadcast"].new(
                dict(
                    segment_id=schedule.segment_id.id,
                    topic_id=schedule.topic_id.id,
                )
            )
            schedule.estimate = self.env["oducustomer.profile"].search_count(
                draft._audience()
            )

    def _broadcast_values(self, slot):
        return dict(
            name=f"{self.name} · {self._local(slot).date().isoformat()}",
            template_id=self.template_id.id,
            segment_id=self.segment_id.id,
            topic_id=self.topic_id.id,
            emails_per_minute=self.emails_per_minute,
            send_priority=self.send_priority,
            track_engagement=self.track_engagement,
            frequency_count=self.frequency_count,
            frequency_hours=self.frequency_hours,
            timing="now",
        )

    def _as_publisher(self, publisher, company):
        if not (
            publisher.active
            and not publisher.share
            and company in publisher.company_ids
            and publisher.has_group("oducustomer.group_marketer")
        ):
            raise AccessError(
                self.env._(
                    "An active marketer with access to this company must start the newsletter."
                )
            )
        schedule = (
            self.with_user(publisher)
            .sudo(False)
            .with_context(
                {},
                allowed_company_ids=[company.id],
                lang=publisher.lang,
            )
        )
        schedule.check_access("write")
        schedule.template_id.check_access("read")
        schedule.segment_id.check_access("read")
        schedule.topic_id.check_access("read")
        schedule.env["oducustomer.broadcast"].check_access("create")
        return schedule

    def _activate(self, expected):
        self.ensure_one()
        self._lock()
        if self.state != expected:
            return False
        publisher, company = self.env.user, self.env.company
        schedule = self._as_publisher(publisher, company)
        slot = schedule._next_after(fields.Datetime.now(), issued=self.last_date)
        if not slot:
            raise ValidationError(self.env._("No future dates in this schedule."))
        draft = schedule.env["oducustomer.broadcast"].new(
            schedule._broadcast_values(slot)
        )
        if issue := draft._setup_issue():
            raise ValidationError(issue)
        schedule.template_id._email_snapshot()
        return super().write(
            dict(
                state="running",
                next_run=slot,
                publisher_id=publisher.id,
                company_id=company.id,
                problem=False,
            )
        )

    def action_start(self):
        return self._activate("draft")

    def action_resume(self):
        return self._activate("paused")

    def action_pause(self):
        self.ensure_one()
        self._lock()
        if self.state == "running":
            return super().write(dict(state="paused", next_run=False))
        return False

    def action_finish(self):
        self.ensure_one()
        self._lock()
        if self.state in ("running", "paused"):
            return super().write(dict(state="done", next_run=False))
        return False

    @api.model
    def _run_due(self, now):
        self.flush_model(["state", "next_run"])
        rows = self.env.execute_query(
            SQL(
                """
            SELECT id FROM oducustomer_recurrence
             WHERE state='running' AND next_run <= %s
             ORDER BY next_run, id LIMIT %s FOR NO KEY UPDATE SKIP LOCKED
        """,
                now,
                BATCH_SIZE,
            )
        )
        schedules = self.browse([row[0] for row in rows])
        schedules.invalidate_recordset()
        for schedule in schedules:
            schedule._run_locked(now)
        return len(schedules)

    def _run_locked(self, now):
        slot = self.next_run
        day = self._local(slot).date()
        update = dict(last_date=day)
        history = dict(
            recurrence_id=self.id,
            planned_at=slot,
            local_date=day,
            publisher_id=self.publisher_id.id,
        )
        if now - slot > GRACE_PERIOD:
            history.update(outcome="late")
        elif self.last_broadcast_id and self.last_broadcast_id.state != "complete":
            history.update(outcome="overlap")
        else:
            try:
                # A rejected template must not leave a draft or block other schedules.
                with self.env.cr.savepoint():
                    schedule = self._as_publisher(self.publisher_id, self.company_id)
                    broadcast = schedule.env["oducustomer.broadcast"].create(
                        schedule._broadcast_values(slot)
                    )
                    broadcast.action_confirm()
            except UserError as exc:
                history.update(outcome="error", note=str(exc))
                update.update(state="paused", problem=str(exc), next_run=False)
            else:
                history.update(outcome="published", broadcast_id=broadcast.id)
                update.update(last_broadcast_id=broadcast.id)
        if "state" not in update:
            following = self._next_after(now, issued=day)
            update.update(next_run=following, state="running" if following else "done")
        self.env["oducustomer.recurrence.run"].create(history)
        super().write(update)


class NewsletterRun(models.Model):
    _name = "oducustomer.recurrence.run"
    _description = "Newsletter issue"
    _rec_name = "planned_at"
    _order = "planned_at desc, id desc"

    recurrence_id = fields.Many2one(
        "oducustomer.recurrence", required=True, ondelete="restrict"
    )
    planned_at = fields.Datetime(string="Planned send", required=True)
    local_date = fields.Date(string="Local date", required=True)
    publisher_id = fields.Many2one(
        "res.users", string="Activated by", required=True, ondelete="restrict"
    )
    outcome = fields.Selection(
        [
            ("published", "Published"),
            ("late", "Skipped · over an hour late"),
            ("overlap", "Skipped · previous issue unfinished"),
            ("error", "Publication failed"),
        ],
        required=True,
    )
    broadcast_id = fields.Many2one("oducustomer.broadcast", ondelete="restrict")
    broadcast_state = fields.Selection(
        related="broadcast_id.state", string="Broadcast status"
    )
    audience_size = fields.Integer(
        related="broadcast_id.audience_size", string="Selected recipients"
    )
    note = fields.Text()
    _one_per_day = models.Constraint(
        "UNIQUE(recurrence_id, local_date)",
        "Each newsletter can publish once per local date.",
    )
    _broadcast_once = models.Constraint(
        "UNIQUE(broadcast_id)", "A broadcast belongs to one newsletter issue."
    )

    def action_open_broadcast(self):
        self.ensure_one()
        self.check_access("read")
        if not self.broadcast_id:
            return False
        self.broadcast_id.check_access("read")
        return dict(
            type="ir.actions.act_window",
            res_model="oducustomer.broadcast",
            res_id=self.broadcast_id.id,
            views=[(False, "form")],
        )


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    @api.model
    def refresh_segments(self):
        # Use the minute heartbeat, outside the hot delivery and tracking loops.
        self._worker()
        self.env["oducustomer.recurrence"].sudo()._run_due(fields.Datetime.now())
        return super().refresh_segments()

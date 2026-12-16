from collections import Counter
from datetime import timezone
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .conditions import profile_window_zone, window_passage, window_zones


MIN_MESSAGES = 3
HISTORY_SIZE = 32
TRACKER_BATCH = 128
SOURCES = [("clicks", "Click history"), ("fallback", "Fallback hour")]


def local_time(instant, zone):
    return instant.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone))


def best_hour(samples, zone):
    # Samples arrive newest first. Counter preserves that order for ties.
    hours = Counter(
        local_time(fields.Datetime.to_datetime(sample), zone).hour for sample in samples
    )
    return hours.most_common(1)[0][0]


class Tracker(models.Model):
    _inherit = "oducustomer.tracker"

    sampled_click_at = fields.Datetime(readonly=True, copy=False)
    _unsampled_click = models.Index(
        "(id) WHERE kind = 'click' AND first_at IS NOT NULL AND first_at IS DISTINCT FROM sampled_click_at"
    )


class Profile(models.Model):
    _inherit = "oducustomer.profile"

    click_time_cache = fields.Json(
        readonly=True, copy=False, groups="base.group_system"
    )

    def _send_zone(self):
        zone = profile_window_zone(self)
        return zone if zone in window_zones() else "UTC"

    def _send_time(self, fallback, arrival, window=None):
        self.ensure_one()
        return self._recommended_time(fallback, arrival, window, profile_window_zone(self))

    def _recommended_time(self, fallback, arrival, window, contact_zone):
        zone = contact_zone if contact_zone in window_zones() else "UTC"
        cache = self.sudo().click_time_cache or {}
        samples = cache.get("samples", [])
        hour, source = fallback, "fallback"
        if len(samples) >= MIN_MESSAGES:
            hour = cache["hour"] if cache["zone"] == zone else best_hour(samples, zone)
            source = "clicks"
        daily = dict(zone=zone, days=range(7), start=hour * 60, end=(hour + 1) * 60)
        _, due = window_passage(daily, arrival, zone)
        if window:
            _, due = window_passage(window, due, contact_zone)
        return dict(
            due=due,
            send_time_source=source,
            send_time_hour=hour,
            send_time_zone=zone,
            send_time_count=len(samples),
        )


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    first_sample_click = fields.Datetime(readonly=True, copy=False)
    _recent_profile_clicks = models.Index(
        "(profile_id, first_sample_click DESC, id DESC) WHERE first_sample_click IS NOT NULL"
    )
    send_time_source = fields.Selection(
        SOURCES, string="Time selected from", readonly=True
    )
    send_time_hour = fields.Integer(string="Preferred local hour", readonly=True)
    send_time_zone = fields.Char(string="Scheduling time zone", readonly=True)
    send_time_count = fields.Integer(string="Clicked emails sampled", readonly=True)

    @api.model
    def refresh_workflow_summary(self):
        delay = (
            super().refresh_workflow_summary()
        )  # Includes the private worker access check.
        processed = self._refresh_click_times()
        return min(delay, 1) if processed == TRACKER_BATCH else delay

    def _refresh_click_times(self):
        cr = self.env.cr
        self.env["oducustomer.tracker"].flush_model(
            ["kind", "first_at", "sampled_click_at", "delivery_id"]
        )
        self.flush_model(["first_sample_click", "profile_id"])
        cr.execute(
            """
            WITH page AS (
                SELECT id FROM oducustomer_tracker
                 WHERE kind = 'click' AND first_at IS NOT NULL AND first_at IS DISTINCT FROM sampled_click_at
                 ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED
            ), sampled AS (
                UPDATE oducustomer_tracker t SET sampled_click_at = t.first_at
                  FROM page WHERE page.id = t.id RETURNING t.delivery_id, t.first_at
            ), per_message AS (
                SELECT delivery_id, min(first_at) AS first_at FROM sampled GROUP BY delivery_id
            ), changed AS (
                UPDATE oducustomer_delivery d SET first_sample_click = m.first_at FROM per_message m
                 WHERE d.id = m.delivery_id AND (d.first_sample_click IS NULL OR d.first_sample_click > m.first_at)
             RETURNING d.profile_id
            )
            SELECT (SELECT count(*) FROM sampled), ARRAY(SELECT DISTINCT profile_id FROM changed ORDER BY profile_id)
        """,
            [TRACKER_BATCH],
        )
        count, profiles = cr.fetchone()
        if profiles:
            # One indexed, bounded read per affected contact, including historical messages on upgrade.
            cr.execute(
                """
                SELECT p.id, ARRAY(SELECT d.first_sample_click FROM oducustomer_delivery d
                                    WHERE d.profile_id = p.id AND d.first_sample_click IS NOT NULL
                                    ORDER BY d.first_sample_click DESC, d.id DESC LIMIT %s)
                  FROM oducustomer_profile p WHERE p.id = ANY(%s) ORDER BY p.id FOR UPDATE
            """,
                [HISTORY_SIZE, profiles],
            )
            rows = dict(cr.fetchall())
            for profile in self.env["oducustomer.profile"].sudo().browse(profiles):
                samples = [fields.Datetime.to_string(t) for t in rows[profile.id]]
                zone = profile._send_zone()
                profile.click_time_cache = dict(
                    zone=zone, hour=best_hour(samples, zone), samples=samples
                )
        return count


class Step(models.Model):
    _inherit = "oducustomer.step"

    recommended_send_time = fields.Boolean(string="Use recommended send time")
    fallback_send_hour = fields.Integer(
        string="Fallback local hour", default=9, required=True
    )
    _valid_send_hour = models.Constraint(
        "CHECK(fallback_send_hour BETWEEN 0 AND 23)", "Choose an hour from 0 to 23."
    )

    def _publish(self, position):
        spec = super()._publish(position)
        if (
            self.kind == "email"
            and self.send_mode == "auto"
            and self.recommended_send_time
        ):
            spec["fallback_send_hour"] = self.fallback_send_hour
        return spec

    def _incoming_windows(self):
        steps = self.campaign_id.step_ids
        windows = self.env["oducustomer.step"]
        for index, step in enumerate(steps):
            if (
                step.kind == "window"
                and step._outputs(steps[index + 1 : index + 2])[0][1] == self
            ):
                windows |= step
        return windows

    def action_preview_send_time(self):
        self.ensure_one()
        self.check_access("read")
        if (
            self.kind != "email"
            or self.send_mode != "auto"
            or not self.recommended_send_time
        ):
            raise ValidationError(
                self.env._("Enable recommended send time on an automatic Email step.")
            )
        windows = self._incoming_windows()
        return dict(
            type="ir.actions.act_window",
            name=self.env._("Preview send time"),
            res_model="oducustomer.send.time.preview",
            views=[(False, "form")],
            target="new",
            context=dict(
                default_step_id=self.id,
                default_window_id=windows.id if len(windows) == 1 else False,
            ),
        )


class SendTimePreview(models.TransientModel):
    _name = "oducustomer.send.time.preview"
    _description = "Email send time preview"

    step_id = fields.Many2one("oducustomer.step", required=True, readonly=True)
    profile_id = fields.Many2one("oducustomer.profile", string="Contact", required=True)
    arrival = fields.Datetime(
        string="Arrival at step", required=True, default=fields.Datetime.now
    )
    window_ids = fields.Many2many("oducustomer.step", compute="_compute_windows")
    window_id = fields.Many2one("oducustomer.step", string="Incoming Time Window")
    source = fields.Selection(
        SOURCES, compute="_compute_result", string="Time selected from"
    )
    sample_count = fields.Integer(
        compute="_compute_result", string="Clicked emails sampled"
    )
    hour = fields.Integer(compute="_compute_result", string="Preferred local hour")
    zone = fields.Char(compute="_compute_result", string="Scheduling time zone")
    local_due = fields.Char(compute="_compute_result", string="Scheduled local time")

    @api.depends("step_id")
    def _compute_windows(self):
        for preview in self:
            preview.window_ids = preview.step_id._incoming_windows()

    @api.depends(
        "step_id.fallback_send_hour", "profile_id.attributes", "arrival", "window_id"
    )
    def _compute_result(self):
        for preview in self:
            preview.source = preview.zone = preview.local_due = False
            preview.hour = preview.sample_count = 0
            if preview.profile_id and preview.step_id and preview.arrival:
                window = (
                    preview.window_id._window_config() if preview.window_id else None
                )
                plan = preview.profile_id._send_time(
                    preview.step_id.fallback_send_hour, preview.arrival, window
                )
                preview.source = plan["send_time_source"]
                preview.hour = plan["send_time_hour"]
                preview.zone = plan["send_time_zone"]
                preview.sample_count = plan["send_time_count"]
                preview.local_due = local_time(plan["due"], preview.zone).strftime(
                    "%Y-%m-%d %H:%M %z"
                )

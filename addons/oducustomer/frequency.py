"""Cross-campaign marketing limits at the existing serialized send boundary."""
from datetime import timedelta

from odoo import fields, models

from .trace_log import scoped


PRIORITIES = [("high", "High"), ("normal", "Normal"), ("low", "Low")]


class ServiceConfig(models.Model):
    _inherit = "oducustomer.service.config"

    marketing_day = fields.Integer(string="Emails in 24 hours")
    marketing_week = fields.Integer(string="Emails in 7 days")
    marketing_gap = fields.Integer(string="Minimum gap (minutes)")
    marketing_overflow = fields.Selection(
        [("skip", "Skip this email"), ("defer", "Wait for a free slot")],
        string="When a limit is reached", required=True, default="skip",
    )
    marketing_wait = fields.Integer(string="Maximum wait (hours)", default=48, required=True)
    _marketing_bounds = models.Constraint(
        "CHECK (marketing_day BETWEEN 0 AND 1000 AND marketing_week BETWEEN 0 AND 1000"
        " AND marketing_gap BETWEEN 0 AND 10080 AND marketing_wait BETWEEN 1 AND 744)",
        "Use 0–1000 emails, a gap of 0–10080 minutes and a wait of 1–744 hours.",
    )

    def _marketing_windows(self):
        return [(count, duration) for count, duration in (
            (self.marketing_day, timedelta(days=1)),
            (self.marketing_week, timedelta(days=7)),
            (1, timedelta(minutes=self.marketing_gap)),
        ) if count and duration]

    def _marketing_slot(self, delivery, now):
        """Return the first permissible time under all active rolling limits."""
        windows = self._marketing_windows()
        if not windows:
            return now
        # The Nth most recent reservation determines the N-message window.
        self.env.cr.execute("""
            SELECT COALESCE(claimed_at,due) AS reserved
              FROM oducustomer_delivery
             WHERE profile_id=%s AND dispatch_rank <> 0
               AND state IN ('sending','accepted','unknown')
               AND COALESCE(claimed_at,due) > %s
             ORDER BY reserved DESC LIMIT %s
        """, [delivery.profile_id.id, now - max(d for _, d in windows), max(n for n, _ in windows)])
        history = self.env.cr.fetchall()
        return max([now] + [history[n-1][0] + d for n, d in windows if len(history) >= n])


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    send_priority = fields.Selection(PRIORITIES, default="normal", required=True)

    def _dispatch_rank(self):
        return 0 if self.is_transactional else {"high": 1, "normal": 2, "low": 3}[self.send_priority]


class Broadcast(models.Model):
    _inherit = "oducustomer.broadcast"

    send_priority = fields.Selection(PRIORITIES, default="normal", required=True)


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    dispatch_rank = fields.Integer(default=2, required=True, readonly=True)
    _priority_wait = models.Index("(dispatch_rank,due,id) WHERE state='waiting'")


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    dispatch_rank = fields.Integer(default=2, required=True, readonly=True)
    _priority_pending = models.Index("(dispatch_rank,due,id) WHERE state='pending'")
    frequency_deadline = fields.Datetime(string="Frequency wait deadline", readonly=True, copy=False)

    def _authorize_policy(self, now):
        if not super()._authorize_policy(now):
            return False
        if not self.dispatch_rank:
            return True
        config = self.env.ref("oducustomer.service_config").sudo()
        next_slot = config._marketing_slot(self, now)
        deadline = self.frequency_deadline
        if deadline and now > deadline:
            self._skip_step(self.env._("The frequency wait expired."))
            return False
        if next_slot <= now:
            if deadline:
                self.frequency_deadline = False
            return True
        if config.marketing_overflow == "skip":
            self._skip_step(self.env._("Global marketing limit reached."))
            return False
        deadline = deadline or (now + timedelta(hours=config.marketing_wait))
        if next_slot > deadline:
            self._skip_step(self.env._("No marketing slot within the maximum wait."))
            return False
        self.write(dict(
            state="pending", due=next_slot, claim=False, claimed_at=False,
            frequency_deadline=deadline, detail=self.env._("Waiting for a marketing slot."),
        ))
        scoped("delivery.frequency_deferred", delivery=self, due=str(next_slot), deadline=str(deadline))
        return False

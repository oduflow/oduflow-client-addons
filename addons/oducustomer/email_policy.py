from datetime import timedelta

from .trace_log import scoped

from odoo import fields, models
from odoo.exceptions import AccessError


class Step(models.Model):
    _inherit = "oducustomer.step"

    send_mode = fields.Selection(
        [
            ("auto", "Send automatically"),
            ("draft", "Queue for review"),
            ("suppress", "Suppress email"),
        ],
        string="Sending behavior",
        required=True,
        default="auto",
    )
    email_topic_id = fields.Many2one(
        "oducustomer.topic",
        string="Additional required topic",
        ondelete="restrict",
        help="An empty value uses campaign consent alone.",
    )
    frequency_count = fields.Integer(
        string="Maximum emails", help="Zero disables the limit for this step."
    )
    frequency_hours = fields.Integer(string="Rolling period (hours)", default=24)
    _valid_frequency = models.Constraint(
        "CHECK(frequency_count >= 0 AND (frequency_count = 0 OR frequency_hours BETWEEN 1 AND 8760))",
        "Use a nonnegative email limit and a period of 1 to 8760 hours.",
    )

    def _publish(self, position):
        spec = super()._publish(position)
        if self.kind == "email" and (
            self.send_mode != "auto" or self.email_topic_id or self.frequency_count
        ):
            spec["policy"] = dict(
                mode=self.send_mode,
                topic=self.email_topic_id.id,
                count=self.frequency_count,
                hours=self.frequency_hours,
            )
        return spec


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    reviewed_by = fields.Many2one("res.users", string="Reviewed by", readonly=True)
    reviewed_at = fields.Datetime(readonly=True)
    _frequency_history = models.Index(
        "(profile_id, COALESCE(claimed_at,due)) WHERE state IN ('sending','accepted','unknown')"
    )

    def _policy(self):
        return self._published_step().get("policy", {})

    def _skip_step(self, reason, *, exit_reason=False):
        scoped(
            "delivery.skipped",
            delivery=self,
            exit_journey=bool(exit_reason),
            reason=reason,
        )
        self.write(
            dict(state="skipped", detail=reason, finished_at=fields.Datetime.now())
        )
        j = self.journey_id
        if j:
            j.visit_ids.filtered(lambda v: v.position == self.step_sequence).write(
                dict(outcome="skipped")
            )
            j.write(
                dict(
                    state="exit" if exit_reason else "waiting",
                    exit_reason=exit_reason,
                    due=fields.Datetime.now(),
                )
            )
        self._wake()

    def _review_draft(self, approve):
        self.ensure_one()
        self.check_access("read")
        if not self.env.user.has_group("oducustomer.group_marketer"):
            raise AccessError(self.env._("Customer Marketing access required."))
        self.flush_recordset(["state"])
        self.env.cr.execute(
            "SELECT id FROM oducustomer_delivery WHERE id=%s AND state='draft' FOR UPDATE",
            [self.id],
        )
        if self.env.cr.fetchone():
            delivery = self.sudo()
            if delivery.journey_id._stop_for_segment_exit():
                return True
            delivery.write(
                dict(reviewed_by=self.env.uid, reviewed_at=fields.Datetime.now())
            )
            if approve:
                delivery.state = "pending"
                delivery.journey_id.state = "sending"
                delivery._wake()
            else:
                delivery._skip_step(self.env._("Skipped during review."))
        return True

    def action_approve_email(self):
        return self._review_draft(True)

    def action_skip_email(self):
        return self._review_draft(False)

    def _authorize_policy(self, now):
        # Version the same row for every send, including uncapped sends. Concurrent
        # authorizations for a profile then serialize or retry under repeatable read.
        self.env.cr.execute(
            "UPDATE oducustomer_profile SET email=email WHERE id=%s",
            [self.profile_id.id],
        )
        policy = self._policy()
        if policy.get("topic") and policy["topic"] not in self.profile_id.topic_ids.ids:
            self._skip_step(self.env._("Required email topic is not subscribed."))
            return False
        if policy.get("count"):
            cutoff = now - timedelta(hours=policy["hours"])
            self.env.cr.execute(
                """
                SELECT count(*) FROM (
                    SELECT 1 FROM oducustomer_delivery
                    WHERE profile_id=%s AND state IN ('sending','accepted','unknown')
                      AND COALESCE(claimed_at,due) > %s
                    LIMIT %s
                ) recent
            """,
                [self.profile_id.id, cutoff, policy["count"]],
            )
            if self.env.cr.fetchone()[0] >= policy["count"]:
                self._skip_step(self.env._("Email frequency limit reached."))
                return False
        return True

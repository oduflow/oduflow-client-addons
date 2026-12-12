from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL

from .admission import PAGE
from .broadcast import Broadcast
from .deploy.oducustomer_service.personalization import render_email
from .tracking import _email_parts


VARIANTS = [("A", "A"), ("B", "B")]


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    ab_variant = fields.Selection(VARIANTS, readonly=True, copy=False)


class BroadcastTest(models.Model):
    _inherit = "oducustomer.broadcast"

    ab_enabled = fields.Boolean(string="A/B test")
    ab_template_id = fields.Many2one("oducustomer.template", string="Template B", ondelete="restrict")
    ab_percent = fields.Integer(string="Test audience (%)", default=20)
    ab_minutes = fields.Integer(string="Observation time (minutes)", default=60)
    ab_metric = fields.Selection([
        ("click", "Click rate"), ("open", "Open rate"), ("conversion", "Conversion rate"),
    ], string="Winner metric", required=True, default="click")
    ab_subject = fields.Char(string="Subject B", compute="_preview_b")
    ab_body = fields.Html(string="Variant B preview", compute="_preview_b")
    ab_sample = fields.Integer(string="Test recipients", readonly=True, copy=False)
    ab_deadline = fields.Datetime(string="Observation ends", readonly=True, copy=False)
    ab_winner = fields.Selection(VARIANTS, string="Winning variant", readonly=True, copy=False)
    ab_reason = fields.Selection([
        ("rate", "Higher success rate"), ("tie", "Equal rates, A selected"),
        ("one", "Only one variant had SMTP acceptances"),
        ("none", "No SMTP acceptances, A selected"),
        ("small", "Fewer than three recipients, A selected"),
    ], string="Decision", readonly=True, copy=False)
    ab_scores = fields.Json(readonly=True, copy=False)
    ab_group_size = fields.Integer(string="Recipients per variant", compute="_test_sizes")
    ab_remaining = fields.Integer(string="Winner audience", compute="_test_sizes")
    ab_result_a = fields.Char(string="Variant A", compute="_test_results")
    ab_result_b = fields.Char(string="Variant B", compute="_test_results")
    _due_tests = models.Index("(ab_deadline, id) WHERE state='sending' AND ab_winner IS NULL AND ab_deadline IS NOT NULL")

    @api.depends("ab_enabled", "ab_template_id.subject", "ab_template_id.body",
                 "ab_template_id.block_ids.sequence", "ab_template_id.block_ids.placement",
                 "ab_template_id.block_ids.block_id.body", "preview_profile_id.name", "campaign_id.revision")
    def _preview_b(self):
        for b in self:
            b.ab_subject = b.ab_body = False
            if b.ab_enabled and b.ab_template_id:
                if b.campaign_id:
                    snapshot = b.campaign_id.revision[0]["experiment"]
                    subject, body = snapshot["subject"], snapshot["body"]
                else:
                    subject, body = b.ab_template_id.subject, b.ab_template_id._composed_body()
                b.ab_subject, b.ab_body = render_email(subject or "", body, b.preview_profile_id.name or "", {})

    def action_test_b(self):
        self.ensure_one()
        self.check_access("write")
        if self.state != "draft" or not self.ab_enabled or not self.ab_template_id:
            raise UserError(self.env._("Choose variant B in a draft A/B test."))
        return self.ab_template_id._test_for_profile(self.preview_profile_id)

    @api.depends("ab_enabled", "ab_template_id", "ab_percent", "ab_minutes", "ab_metric",
                 "ab_template_id.body", "ab_template_id.block_ids.block_id.body")
    def _review_issue(self):
        super()._review_issue()

    def _setup_issue(self):
        issue = super()._setup_issue()
        if issue or not self.ab_enabled:
            return issue
        if not self.ab_template_id or self.ab_template_id == self.template_id:
            return self.env._("Choose a different email template for variant B.")
        if not self.track_engagement:
            return self.env._("Enable tracking for the A/B test.")
        if not 1 <= self.ab_percent <= 99 or not 1 <= self.ab_minutes <= 525600:
            return self.env._("Choose a test share of 1–99% and an observation time of 1–525600 minutes.")
        if self.ab_metric == "conversion" and not self.conversion_event:
            return self.env._("Set a conversion goal before comparing conversion rates.")
        if self.ab_metric == "click" or (self.conversion_event and self.conversion_start == "click"):
            for template in self.template_id | self.ab_template_id:
                parts = _email_parts(template._composed_body(), {"open": False, "click": True})
                if not any(isinstance(part, tuple) for part in parts):
                    return self.env._("Include a tracked link in each variant to measure clicks.")
        return False

    @api.depends("ab_percent", "estimate", "ab_sample", "captured_at")
    def _test_sizes(self):
        for b in self:
            count = b.estimate
            if b.captured_at:
                size = b.ab_sample // 2
            else:
                size = max(1, count * b.ab_percent // 200) if count >= 3 else 0
            b.ab_group_size = size
            b.ab_remaining = count - 2 * size

    @api.depends("ab_scores")
    @api.depends_context("lang")
    def _test_results(self):
        for b in self:
            for variant, name in (("A", "ab_result_a"), ("B", "ab_result_b")):
                hits, accepted = (b.ab_scores or {}).get(variant, (0, 0))
                if not accepted:
                    b[name] = self.env._("No SMTP acceptances yet")
                    continue
                b[name] = self.env._(
                    "%(hits)s of %(accepted)s (%(rate)s%%)",
                    hits=hits, accepted=accepted, rate=round(100 * hits / accepted, 2),
                )

    def _freeze_test(self, member_times):
        # Rank once across all time zones. Pages keep the original local deadlines.
        pages = self.env.execute_query(SQL("""
            WITH ranked AS (
                SELECT id, due, row_number() OVER (ORDER BY random(), id) AS n,
                       count(*) OVER () AS total FROM (%s) eligible
            ), sized AS (
                SELECT *, CASE WHEN total < 3 THEN 0 ELSE greatest(1, total * %s / 200) END AS size
                  FROM ranked
            ), groups AS (
                SELECT id, due, n, CASE WHEN n > 2 * size THEN 'rest'
                                      WHEN mod(n, 2) = 1 THEN 'A' ELSE 'B' END AS cohort
                  FROM sized
            )
            INSERT INTO oducustomer_admission_page(campaign_id, due, members, ab_group)
            SELECT %s, due, jsonb_agg(id ORDER BY n), cohort
              FROM groups GROUP BY due, cohort, (n - 1) / %s ORDER BY min(n)
            RETURNING ab_group, jsonb_array_length(members)
        """, member_times, self.ab_percent, self.campaign_id.id, PAGE))
        count = sum(size for _, size in pages)
        sample = sum(size for group, size in pages if group != "rest")
        values = dict(ab_sample=sample)
        if count and not sample:
            values.update(ab_winner="A", ab_reason="small")
        super(Broadcast, self).write(values)
        self.flush_recordset(["ab_winner"])
        return count

    def _sample_scores(self, cutoff):
        # Only sample pages can have deliveries before the winner is saved.
        if self.ab_metric == "conversion":
            success = SQL("""d.id IN (SELECT delivery_id FROM %s c
                                        WHERE c.campaign_id=%s AND c.converted_at<=%s)""",
                          self.env["oducustomer.email.conversion"]._table_sql, self.campaign_id.id, cutoff)
        else:
            self.env["oducustomer.tracker"].flush_model(["delivery_id", "kind", "first_at", "hits"])
            success = SQL("""EXISTS (SELECT 1 FROM oducustomer_tracker t
                                    WHERE t.delivery_id=d.id AND t.kind=%s AND t.hits>0 AND t.first_at<=%s)""",
                          self.ab_metric, cutoff)
        self.env["oducustomer.delivery"].flush_model(["campaign_id", "state", "arm_id"])
        scores = {"A": [0, 0], "B": [0, 0]}
        for variant, hits, accepted in self.env.execute_query(SQL("""
            SELECT a.variant, count(*) FILTER (WHERE %s), count(*)
              FROM oducustomer_delivery d JOIN oducustomer_arm a ON a.id=d.arm_id
             WHERE d.campaign_id=%s AND d.state='accepted'
             GROUP BY a.variant
        """, success, self.campaign_id.id)):
            scores[variant] = [hits, accepted]
        return scores

    def _refresh_test(self, finished):
        now = fields.Datetime.now()
        if self.ab_deadline and now >= self.ab_deadline:
            return
        scores = self._sample_scores(now)
        values = {}
        if scores != self.ab_scores:
            values["ab_scores"] = scores
        if not self.ab_deadline and finished == self.ab_sample:
            values["ab_deadline"] = now + timedelta(minutes=self.ab_minutes)
        if values:
            super(Broadcast, self).write(values)

    @api.model
    def _choose_due_winner(self, tracking_pending_since):
        self.flush_model(["state", "ab_winner", "ab_deadline"])
        rows = self.env.execute_query(SQL("""
            SELECT id FROM oducustomer_broadcast
             WHERE state='sending' AND ab_winner IS NULL AND ab_deadline<=%s
               AND ab_deadline < coalesce(%s::timestamp, 'infinity'::timestamp)
             ORDER BY ab_deadline, id LIMIT 1 FOR UPDATE SKIP LOCKED
        """, fields.Datetime.now(), tracking_pending_since))
        if not rows:
            return False
        b = self.browse(rows[0][0])
        scores = b._sample_scores(b.ab_deadline)
        hits_a, accepted_a = scores["A"]
        hits_b, accepted_b = scores["B"]
        if not accepted_a or not accepted_b:
            winner = "B" if accepted_b else "A"
            reason = "one" if accepted_a or accepted_b else "none"
        else:
            difference = hits_b * accepted_a - hits_a * accepted_b
            winner = "B" if difference > 0 else "A"
            reason = "rate" if difference else "tie"
        super(Broadcast, b).write(dict(ab_scores=scores, ab_winner=winner, ab_reason=reason))
        b.flush_recordset(["ab_winner"])
        return True

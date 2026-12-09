from datetime import timedelta

from odoo import api, fields, models


class WorkflowSummary(models.Model):
    _name = "oducustomer.workflow.summary"
    _description = "Published workflow statistics"
    _log_access = False

    campaign_id = fields.Many2one(
        "oducustomer.campaign", required=True, ondelete="cascade"
    )
    requested_at = fields.Datetime(required=True)
    refreshed_at = fields.Datetime()
    payload = fields.Json()
    _one_campaign = models.Constraint(
        "UNIQUE(campaign_id)", "One summary per campaign."
    )
    _recent_requests = models.Index("(requested_at)")

    @api.model
    def _request(self, campaign):
        # The caller checked campaign read access. Renew demand at most once a
        # minute and never wait behind a running aggregate to serve the old row.
        self.flush_model(["requested_at", "refreshed_at", "payload"])
        cr = self.env.cr
        cr.execute(
            "SELECT id, requested_at, refreshed_at, payload FROM oducustomer_workflow_summary WHERE campaign_id=%s",
            [campaign.id],
        )
        row = cr.fetchone()
        now = fields.Datetime.now()
        if not row:
            cr.execute(
                """INSERT INTO oducustomer_workflow_summary (campaign_id, requested_at)
                          VALUES (%s,%s) ON CONFLICT (campaign_id) DO NOTHING""",
                [campaign.id, now],
            )
            return False, {}
        row_id, requested_at, refreshed_at, payload = row
        if requested_at <= now - timedelta(minutes=1):
            cr.execute(
                """UPDATE oducustomer_workflow_summary SET requested_at=%s WHERE id IN
                          (SELECT id FROM oducustomer_workflow_summary WHERE id=%s
                           AND requested_at=%s FOR UPDATE SKIP LOCKED)""",
                [now, row_id, requested_at],
            )
        return fields.Datetime.to_string(refreshed_at), payload or {}

    def _refresh(self):
        self.ensure_one()
        campaign = self.campaign_id
        domain = [("campaign_id", "=", campaign.id)]
        waiting = self.env["oducustomer.waiting.contact"]._read_group(
            domain, ["step_number"], ["__count"]
        )
        exits, by_reason = self.env["oducustomer.journey"]._read_grouping_sets(
            [*domain, ("state", "=", "exit"), ("exit_step", ">", 0)],
            [["exit_step"], ["exit_step", "exit_reason"]],
            ["profile_id:count_distinct"],
        )
        exit_reasons = {}
        for step, reason, count in by_reason:
            exit_reasons.setdefault(str(step), {})[reason or "unknown"] = count
        totals, ports = self.env["oducustomer.branch.contact"]._read_grouping_sets(
            domain,
            [["step_number"], ["step_number", "branch_port"]],
            ["profile_id:count_distinct"],
        )
        branches = {}
        for step, port, count in ports:
            branches.setdefault(str(step), {})[port] = count
        self.env["oducustomer.delivery"].flush_model(
            ["campaign_id", "journey_id", "step_sequence", "state", "profile_id"]
        )
        self.env["oducustomer.tracker"].flush_model(
            ["campaign_id", "delivery_id", "kind", "hits"]
        )
        # Immediately after a send, PostgreSQL can still estimate one positive
        # tracker. The engagement aggregate can start from matching trackers
        # while the outcomes aggregate counts every qualifying delivery.
        self.env.cr.execute(
            """
            SELECT step_sequence, state, count(DISTINCT profile_id)
              FROM oducustomer_delivery
             WHERE campaign_id=%s AND state IN ('accepted','skipped','failed','unknown')
               AND journey_id IS NOT NULL AND step_sequence>0
             GROUP BY step_sequence, state
             UNION ALL
            SELECT d.step_sequence, t.kind, count(DISTINCT d.profile_id)
              FROM oducustomer_tracker t
              JOIN oducustomer_delivery d ON d.id=t.delivery_id AND d.campaign_id=t.campaign_id
             WHERE t.campaign_id=%s AND t.hits>0 AND d.state='accepted'
               AND d.journey_id IS NOT NULL AND d.step_sequence>0
             GROUP BY d.step_sequence, t.kind""",
            [campaign.id, campaign.id],
        )
        emails = {}
        for step, metric, contacts in self.env.cr.fetchall():
            metrics = emails.setdefault(str(step), {})
            metrics[metric] = contacts
            if metric == "accepted":
                metrics.setdefault("open", 0)
                metrics.setdefault("click", 0)
        if any(step.get("conversion") for step in campaign.revision or []):
            for position, count in self.env["oducustomer.email.conversion"]._read_group(
                domain, ["step_sequence"], ["profile_id:count_distinct"]
            ):
                emails.setdefault(str(position), {})["converted"] = count
        self.write(
            dict(
                refreshed_at=fields.Datetime.now(),
                payload=dict(
                    exit_reasons=exit_reasons,
                    exits={str(step): count for step, count in exits},
                    waiting={str(step): count for step, count in waiting},
                    totals={str(step): count for step, count in totals},
                    branches=branches,
                    emails=emails,
                ),
            )
        )


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"
    _summary_outcomes = models.Index(
        "(campaign_id, step_sequence, state, profile_id) "
        "WHERE state IN ('accepted','skipped','failed','unknown') AND journey_id IS NOT NULL"
    )

    @api.model
    def refresh_workflow_summary(self):
        """One campaign per private service transaction. Return seconds until the next turn."""
        self._worker()
        self.env["oducustomer.workflow.summary"].flush_model(
            ["requested_at", "refreshed_at"]
        )
        now = fields.Datetime.now()
        self.env.cr.execute(
            """
            SELECT id, refreshed_at FROM oducustomer_workflow_summary
             WHERE requested_at >= %s OR refreshed_at IS NULL OR requested_at > refreshed_at
                OR campaign_id IN (SELECT campaign_id FROM oducustomer_broadcast WHERE state='sending')
             ORDER BY refreshed_at NULLS FIRST, requested_at, id
             LIMIT 1 FOR UPDATE SKIP LOCKED""",
            [now - timedelta(minutes=3)],
        )
        row = self.env.cr.fetchone()
        if not row:
            return 60
        row_id, refreshed_at = row
        if refreshed_at and (delay := 60 - (now - refreshed_at).total_seconds()) > 0:
            return min(delay, 60)
        self.env["oducustomer.workflow.summary"].sudo().browse(row_id)._refresh()
        return 0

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
        self.env.cr.execute(
            """
            SELECT d.step_sequence, d.state, count(DISTINCT d.profile_id),
                   count(DISTINCT d.profile_id) FILTER (WHERE t.kind='open'),
                   count(DISTINCT d.profile_id) FILTER (WHERE t.kind='click')
              FROM oducustomer_delivery d
              LEFT JOIN oducustomer_tracker t ON d.state='accepted' AND t.delivery_id=d.id
                     AND t.campaign_id=d.campaign_id AND t.hits>0
             WHERE d.campaign_id=%s AND d.state IN ('accepted','skipped','failed','unknown')
               AND d.journey_id IS NOT NULL AND d.step_sequence>0
             GROUP BY d.step_sequence, d.state""",
            [campaign.id],
        )
        emails = {}
        for step, state, contacts, opened, clicked in self.env.cr.fetchall():
            metrics = emails.setdefault(str(step), {})
            metrics[state] = contacts
            if state == "accepted":
                metrics.update(open=opened, click=clicked)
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

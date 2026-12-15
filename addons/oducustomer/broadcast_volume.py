from odoo import models


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    _first_email_volume = models.Index(
        "(campaign_id, id) WHERE journey_id IS NOT NULL AND step_sequence = 1"
    )


class WorkflowSummary(models.Model):
    _inherit = "oducustomer.workflow.summary"

    def _refresh(self):
        broadcast = self.campaign_id.broadcast_ids
        # Engagement can keep changing after the last SMTP result. Reuse the
        # final volume snapshot when refreshing clicks and conversions.
        rows = None
        if broadcast and broadcast.state == "complete":
            rows = (self.payload or {}).get("broadcast_volume")
        super()._refresh()
        if broadcast:
            if rows is None:
                rows = self._daily_volume(broadcast)
            self.payload = dict(self.payload, broadcast_volume=rows)

    def _daily_volume(self, broadcast):
        # Delivery keys are flushed by the workflow summary. Attribute results
        # to the UTC start of each attempt, just like the ramp decision.
        self.env["oducustomer.delivery.attempt"].flush_model()
        self.env.cr.execute("""
            SELECT day, count(*) AS authorized,
                   count(*) FILTER (WHERE initial) AS new_emails,
                   count(*) FILTER (WHERE accepted) AS accepted,
                   count(*) FILTER (WHERE refused) AS refused
              FROM (
                SELECT a.started_at::date AS day, a.delivery_id,
                       bool_or(a.number = 1) AS initial,
                       bool_or(a.outcome = 'accepted') AS accepted,
                       bool_or(a.smtp_code BETWEEN 400 AND 499) AS refused
                  FROM oducustomer_delivery d
                  JOIN oducustomer_delivery_attempt a ON a.delivery_id = d.id
                 WHERE d.campaign_id = %s AND d.journey_id IS NOT NULL
                   AND d.step_sequence = 1 AND a.started_at IS NOT NULL
                 GROUP BY a.started_at::date, a.delivery_id
              ) AS daily_emails
             GROUP BY day ORDER BY day DESC
        """, [broadcast.campaign_id.id])
        rows = self.env.cr.dictfetchall()
        limits = {entry.day: entry.daily_limit for entry in broadcast.ramp_history_ids}
        for row in rows:
            row["daily_limit"] = limits.get(row["day"], False)
            row["day"] = row["day"].isoformat()
        return rows

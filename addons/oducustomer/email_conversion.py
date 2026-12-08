from odoo import fields, models
from odoo.exceptions import ValidationError
from odoo.tools import SQL


WINDOW_MINUTES = {"minutes": 1, "hours": 60, "days": 1440}


class Step(models.Model):
    _inherit = "oducustomer.step"

    conversion_event = fields.Char(string="Conversion event")
    conversion_window = fields.Integer(string="Conversion window", default=3)
    conversion_unit = fields.Selection(
        [("minutes", "Minutes"), ("hours", "Hours"), ("days", "Days")],
        string="Window unit",
        required=True,
        default="days",
    )

    def _publish(self, position):
        spec = super()._publish(position)
        event = (self.conversion_event or "").strip()
        if self.kind == "email" and event:
            minutes = self.conversion_window * WINDOW_MINUTES[self.conversion_unit]
            if not 1 <= minutes <= 365 * 1440:
                raise ValidationError(
                    self.env._(
                        "Choose a conversion window between one minute and 365 days."
                    )
                )
            spec["conversion"] = dict(event=event, minutes=minutes)
        return spec


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    def _email_values(self, step):
        values = super()._email_values(step)
        if goal := step.get("conversion"):
            values.update(
                conversion_event=goal["event"], conversion_minutes=goal["minutes"]
            )
        return values


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    conversion_event = fields.Char(readonly=True, copy=False)
    conversion_minutes = fields.Integer(readonly=True, copy=False)
    conversion_ids = fields.One2many(
        "oducustomer.email.conversion", "delivery_id", readonly=True
    )
    _conversion_candidates = models.Index(
        "(profile_id, campaign_id, conversion_event, finished_at DESC, id DESC) "
        "WHERE state='accepted' AND conversion_event IS NOT NULL"
    )


class Event(models.Model):
    _inherit = "oducustomer.event"

    _email_goal_events = models.Index("(profile_id, name, create_date, id)")


class EmailConversion(models.Model):
    _name = "oducustomer.email.conversion"
    _description = "Email conversion"
    _auto = False
    _log_access = False
    _depends = {
        "oducustomer.delivery": [
            "campaign_id",
            "profile_id",
            "journey_id",
            "step_sequence",
            "state",
            "finished_at",
            "conversion_event",
            "conversion_minutes",
        ],
        "oducustomer.event": ["profile_id", "name", "create_date"],
    }

    delivery_id = fields.Many2one("oducustomer.delivery", readonly=True)
    campaign_id = fields.Many2one("oducustomer.campaign", readonly=True)
    profile_id = fields.Many2one("oducustomer.profile", readonly=True)
    step_sequence = fields.Integer(readonly=True)
    converted_at = fields.Datetime(readonly=True)

    @property
    def _table_sql(self):
        # Start from the delivery so step/profile filters reach the indexed event lookup.
        # A newer message can claim this event only while its own window is open.
        return SQL(
            """
            (SELECT d.id, d.id AS delivery_id, d.campaign_id, d.profile_id, d.step_sequence,
                    hit.create_date AS converted_at
               FROM oducustomer_delivery d
               JOIN LATERAL (
                    SELECT e.create_date FROM oducustomer_event e
                     WHERE e.profile_id=d.profile_id AND e.name=d.conversion_event
                       AND e.create_date BETWEEN d.finished_at
                                             AND d.finished_at + d.conversion_minutes * interval '1 minute'
                       AND e.create_date <= (statement_timestamp() AT TIME ZONE 'UTC')
                       AND NOT EXISTS (
                           SELECT 1 FROM oducustomer_delivery newer
                            WHERE newer.profile_id=d.profile_id AND newer.campaign_id=d.campaign_id
                              AND newer.conversion_event=d.conversion_event AND newer.state='accepted'
                              AND newer.journey_id IS NOT NULL AND newer.step_sequence>0
                              AND (newer.finished_at,newer.id) > (d.finished_at,d.id)
                              AND newer.finished_at <= e.create_date
                              AND newer.finished_at + newer.conversion_minutes * interval '1 minute' >= e.create_date
                       )
                     ORDER BY e.create_date,e.id LIMIT 1
               ) hit ON TRUE
              WHERE d.state='accepted' AND d.conversion_event IS NOT NULL AND d.finished_at IS NOT NULL
                AND d.journey_id IS NOT NULL AND d.step_sequence>0)
        """,
            to_flush=(
                self.env[m]._fields[f]
                for m, names in self._depends.items()
                for f in names
            ),
        )

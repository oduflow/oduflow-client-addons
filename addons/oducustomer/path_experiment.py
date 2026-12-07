from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import SQL


class Step(models.Model):
    _inherit = "oducustomer.step"

    success_event = fields.Char(
        string="Success event",
        help="Name of the profile event that counts as a conversion.",
    )
    attribution_days = fields.Integer(string="Measurement window (days)", default=7)

    def _freeze_experiment(self, spec):
        event = (self.success_event or "").strip()
        if not event or not 1 <= self.attribution_days <= 365:
            raise ValidationError(
                self.env._(
                    "Enter a success event and a measurement window of 1 to 365 days."
                )
            )
        control = self.route_ids.filtered("is_control")
        if len(control) != 1 or control.target_id:
            raise ValidationError(
                self.env._(
                    "Choose exactly one holdout path and leave its destination at Finish."
                )
            )
        treatments = self.route_ids - control
        if any(not route.target_id for route in treatments):
            raise ValidationError(
                self.env._("Choose a destination for every treatment path.")
            )
        if self.success_event != event:
            self.success_event = event
        spec.update(
            success_event=event,
            attribution_days=self.attribution_days,
            sticky=True,
            experiment_routes={r._port(): r.id for r in self.route_ids},
        )


class Route(models.Model):
    _inherit = "oducustomer.route"

    is_control = fields.Boolean(string="Holdout")

    @api.onchange("is_control")
    def _onchange_is_control(self):
        if self.is_control:
            self.target_id = False


class Visit(models.Model):
    _inherit = "oducustomer.visit"

    experiment_route_id = fields.Many2one(
        "oducustomer.route", ondelete="restrict", index="btree_not_null"
    )
    exposed_at = fields.Datetime(string="Experiment entry time")


class Event(models.Model):
    _inherit = "oducustomer.event"
    _conversion_events = models.Index("(profile_id, create_date)")


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    path_result_ids = fields.One2many(
        "oducustomer.path.result", "campaign_id", string="Path experiments", copy=False
    )


class PathResult(models.Model):
    _name = "oducustomer.path.result"
    _description = "Path experiment results"
    _auto = False
    _log_access = False
    _rec_name = "name"
    _order = "step_id, is_control desc, sequence, id"
    _depends = {
        "oducustomer.step": [
            "kind",
            "success_event",
            "attribution_days",
            "campaign_id",
        ],
        "oducustomer.campaign": ["state"],
        "oducustomer.route": ["name", "is_control", "sequence", "share", "step_id"],
        "oducustomer.visit": ["experiment_route_id", "exposed_at", "journey_id"],
        "oducustomer.journey": ["profile_id"],
        "oducustomer.event": ["name", "profile_id", "create_date"],
    }

    campaign_id = fields.Many2one("oducustomer.campaign", readonly=True)
    step_id = fields.Many2one("oducustomer.step", string="Experiment", readonly=True)
    name = fields.Char(string="Path", readonly=True)
    is_control = fields.Boolean(string="Holdout", readonly=True)
    sequence = fields.Integer(readonly=True)
    share = fields.Integer(string="Target %", readonly=True)
    success_event = fields.Char(readonly=True)
    attribution_days = fields.Integer(string="Days", readonly=True)
    participants = fields.Integer(string="Profiles", readonly=True)
    converted = fields.Integer(readonly=True)
    pending = fields.Integer(
        string="Pending",
        readonly=True,
        help="Profiles still within the window that have not yet converted.",
    )
    rate = fields.Float(string="Conversion %", readonly=True)
    difference = fields.Char(string="Δ vs holdout (pp)", readonly=True)

    @property
    def _table_sql(self):
        # A re-entry may send another email, but it does not restart measurement.
        return SQL(
            """(
            WITH first_visits AS (
                SELECT v.experiment_route_id AS route_id, j.profile_id, MIN(v.exposed_at) AS started
                  FROM oducustomer_visit v JOIN oducustomer_journey j ON j.id = v.journey_id
                 WHERE v.experiment_route_id IS NOT NULL
                 GROUP BY v.experiment_route_id, j.profile_id
            ), totals AS (
                SELECT r.id, r.step_id, r.name, r.is_control, r.sequence, r.share, s.campaign_id,
                       s.success_event, s.attribution_days, count(f.profile_id) AS participants,
                       count(hit.converted) AS converted,
                       count(f.profile_id) FILTER (WHERE hit.converted IS NULL
                           AND f.started + s.attribution_days * interval '1 day' > timezone('UTC', statement_timestamp())) AS pending
                  FROM oducustomer_route r
                  JOIN oducustomer_step s ON s.id=r.step_id AND s.kind='experiment'
                  JOIN oducustomer_campaign c ON c.id=s.campaign_id AND c.state='running'
                  LEFT JOIN first_visits f ON f.route_id=r.id
                  LEFT JOIN LATERAL (
                        SELECT 1 AS converted FROM oducustomer_event e
                         WHERE e.profile_id=f.profile_id AND e.name=s.success_event
                           AND e.create_date >= f.started
                           AND e.create_date < f.started + s.attribution_days * interval '1 day'
                           AND e.create_date <= timezone('UTC', statement_timestamp())
                         LIMIT 1
                  ) hit ON true
                 GROUP BY r.id, s.id
            ), rates AS (
                SELECT totals.*, 100.0 * converted / NULLIF(participants, 0) AS rate FROM totals
            ), comparison AS (
                SELECT rates.*, MAX(rate) FILTER (WHERE is_control) OVER (PARTITION BY campaign_id, step_id) AS baseline FROM rates
            )
            SELECT comparison.*,
                   CASE WHEN is_control OR rate IS NULL OR baseline IS NULL THEN '—'
                        ELSE round(rate-baseline, 2)::text END AS difference
              FROM comparison
        )""",
            to_flush=(
                self.env[model]._fields[field]
                for model, names in self._depends.items()
                for field in names
            ),
        )

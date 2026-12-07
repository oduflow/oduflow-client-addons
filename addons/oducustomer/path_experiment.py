from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import SQL


class Step(models.Model):
    _inherit = "oducustomer.step"

    success_event = fields.Char(
        string="Success event",
        help="Name of the profile event that counts as a conversion.",
    )
    attribution_days = fields.Integer(string="Measurement window (days)", default=7)

    winner_route_id = fields.Many2one("oducustomer.route", copy=False, readonly=True)
    winner_uid = fields.Many2one("res.users", copy=False, readonly=True)
    winner_at = fields.Datetime(copy=False, readonly=True)

    @api.constrains("winner_route_id", "winner_uid", "winner_at")
    def _no_draft_winner(self):
        if any(s.winner_route_id or s.winner_uid or s.winner_at for s in self):
            raise ValidationError(
                self.env._("Choose a winner from the published results.")
            )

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
    is_rollout = fields.Boolean(string="Assigned after winner selection")
    exposed_at = fields.Datetime(string="Experiment entry time")


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    def _experiment_path(self, step):
        # Shared locks let workers assign in parallel. The winner update waits for
        # their visits to commit, defining the boundary even under concurrent claims.
        self.env.cr.execute(
            "SELECT winner_route_id FROM oducustomer_step WHERE id=%s FOR SHARE",
            [step["seed"]],
        )
        (winner_id,) = self.env.cr.fetchone()
        rollout = False
        if winner_id:
            visits = self.env["oducustomer.visit"]
            previous = visits.search(
                [
                    (
                        "experiment_route_id",
                        "in",
                        list(step["experiment_routes"].values()),
                    ),
                    ("journey_id.profile_id", "=", self.profile_id.id),
                    ("is_rollout", "=", False),
                ],
                limit=1,
            )
            route_id = previous.experiment_route_id.id or winner_id
            rollout = not previous
            port = next(
                p for p, rid in step["experiment_routes"].items() if rid == route_id
            )
            name = next(path["name"] for path in step["routes"] if path["port"] == port)
        else:
            port, name = self._named_path(step)
        self.env.cr.execute("SELECT timezone('UTC', statement_timestamp())")
        return (
            port,
            name,
            dict(
                experiment_route_id=step["experiment_routes"][port],
                exposed_at=self.env.cr.fetchone()[0],
                is_rollout=rollout,
            ),
        )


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
            "winner_route_id",
            "winner_uid",
            "winner_at",
            "campaign_id",
        ],
        "oducustomer.campaign": ["state"],
        "oducustomer.route": ["name", "is_control", "sequence", "share", "step_id"],
        "oducustomer.visit": [
            "experiment_route_id",
            "exposed_at",
            "journey_id",
            "is_rollout",
        ],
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

    has_winner = fields.Boolean(readonly=True)
    is_winner = fields.Boolean(string="Winner", readonly=True)
    rollout = fields.Integer(
        string="Rollout",
        readonly=True,
        help="New profiles assigned to the winner after selection.",
    )
    winner_uid = fields.Many2one("res.users", string="Selected by", readonly=True)
    winner_at = fields.Datetime(string="Selected at", readonly=True)

    def action_choose_winner(self):
        self.ensure_one()
        self.check_access("read")
        if not self.exists() or not self.step_id:
            raise UserError(self.env._("Choose a path in a published experiment."))
        self.campaign_id.check_access("write")
        step = self.step_id
        self.env.cr.execute(
            """UPDATE oducustomer_step
                  SET winner_route_id=%s, winner_uid=%s, winner_at=timezone('UTC', statement_timestamp())
                WHERE id=%s AND winner_route_id IS NULL RETURNING id""",
            [self.id, self.env.uid, step.id],
        )
        selected = self.env.cr.fetchone()
        step.invalidate_recordset(["winner_route_id", "winner_uid", "winner_at"])
        if not selected and step.winner_route_id.id != self.id:
            raise UserError(self.env._("This experiment already has a winner."))
        self.invalidate_model()
        return {"type": "ir.actions.client", "tag": "reload"}

    @property
    def _table_sql(self):
        # A re-entry may send another email, but it does not restart measurement.
        return SQL(
            """(
            WITH first_visits AS (
                SELECT v.experiment_route_id AS route_id, j.profile_id, MIN(v.exposed_at) AS started,
                       bool_and(coalesce(v.is_rollout, false)) AS rollout
                  FROM oducustomer_visit v JOIN oducustomer_journey j ON j.id = v.journey_id
                 WHERE v.experiment_route_id IS NOT NULL
                 GROUP BY v.experiment_route_id, j.profile_id
            ), totals AS (
                SELECT r.id, r.step_id, r.name, r.is_control, r.sequence, r.share, s.campaign_id,
                       s.success_event, s.attribution_days, s.winner_route_id IS NOT NULL AS has_winner,
                       r.id=s.winner_route_id AS is_winner, s.winner_uid, s.winner_at,
                       count(f.profile_id) FILTER (WHERE f.rollout) AS rollout,
                       count(f.profile_id) FILTER (WHERE NOT f.rollout) AS participants,
                       count(hit.converted) AS converted,
                       count(f.profile_id) FILTER (WHERE NOT f.rollout AND hit.converted IS NULL
                           AND f.started + s.attribution_days * interval '1 day' > timezone('UTC', statement_timestamp())) AS pending
                  FROM oducustomer_route r
                  JOIN oducustomer_step s ON s.id=r.step_id AND s.kind='experiment'
                  JOIN oducustomer_campaign c ON c.id=s.campaign_id AND c.state='running'
                  LEFT JOIN first_visits f ON f.route_id=r.id
                  LEFT JOIN LATERAL (
                        SELECT 1 AS converted FROM oducustomer_event e
                         WHERE NOT f.rollout AND e.profile_id=f.profile_id AND e.name=s.success_event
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

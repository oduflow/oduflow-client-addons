from odoo import api, fields, models
from odoo.exceptions import ValidationError


from .conditions import MATCH_MODES


class Route(models.Model):
    _name = "oducustomer.route"
    _description = "Workflow route"
    _order = "sequence, id"

    step_id = fields.Many2one(
        "oducustomer.step", required=True, index=True, ondelete="cascade"
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True)
    target_id = fields.Many2one(
        "oducustomer.step", string="Destination", ondelete="restrict", copy=False
    )
    rule_ids = fields.One2many(
        "oducustomer.condition", "route_id", copy=True, string="Conditions"
    )
    match_mode = fields.Selection(
        MATCH_MODES, default="all", required=True, string="Match"
    )
    wait_kind = fields.Selection(
        [
            ("conditions", "Conditions"),
            ("event_time", "Trigger event time"),
            ("elapsed", "Elapsed time"),
        ],
        string="Path type",
        default="conditions",
        required=True,
    )
    elapsed_minutes = fields.Integer(
        string="Minutes after entering this step", default=60
    )
    time_key = fields.Char(string="Timestamp field")
    time_direction = fields.Selection(
        [("at", "At event time"), ("before", "Before"), ("after", "After")],
        string="Timing",
        default="at",
        required=True,
    )
    time_minutes = fields.Integer(string="Offset (minutes)", default=60)

    share = fields.Integer(string="Share (%)", default=50)
    comparison = fields.Selection(
        [("eq", "Equals"), ("contains", "Contains"), ("exists", "Exists")],
        default="eq",
        required=True,
    )
    value = fields.Char(string="Value")
    segment_id = fields.Many2one(
        "oducustomer.segment", string="Segment", ondelete="restrict"
    )

    @api.model_create_multi
    def create(self, vals_list):
        routes = super().create(vals_list)
        routes.step_id._lock_drafts(routes.step_id.campaign_id.ids)
        return routes

    def write(self, vals):
        if "step_id" in vals and any(r.step_id.id != vals["step_id"] for r in self):
            raise ValidationError(self.env._("A route belongs to its original step."))
        self.step_id._lock_drafts(self.step_id.campaign_id.ids)
        return super().write(vals)

    def unlink(self):
        self.step_id._lock_drafts(self.step_id.campaign_id.ids)
        return super().unlink()

    @api.constrains("step_id", "target_id")
    def _check_target(self):
        for route in self:
            if route.target_id and (
                route.target_id == route.step_id
                or route.target_id.campaign_id != route.step_id.campaign_id
            ):
                raise ValidationError(
                    self.env._("Choose a destination in this campaign.")
                )

    def _graph_label(self):
        step = self.step_id
        if step.winner_route_id:
            if self == step.winner_route_id:
                return self.env._("%s · Winner", self.name)
            return self.name
        if step.kind in ("cohort", "experiment"):
            return f"{self.name} · {self.share}%"
        return self.name

    condition_summary = fields.Char(compute="_compute_condition_summary")

    @api.depends(
        "rule_ids.description",
        "wait_kind",
        "elapsed_minutes",
        "time_key",
        "time_direction",
        "time_minutes",
    )
    def _compute_condition_summary(self):
        for route in self:
            if route.wait_kind == "elapsed":
                route.condition_summary = self.env._(
                    "%s min after step entry", route.elapsed_minutes
                )
                continue
            if route.wait_kind == "event_time":
                key = route.time_key or "…"
                if route.time_direction == "at":
                    route.condition_summary = self.env._("At %s", key)
                elif route.time_direction == "before":
                    route.condition_summary = self.env._(
                        "%s min before %s", route.time_minutes, key
                    )
                else:
                    route.condition_summary = self.env._(
                        "%s min after %s", route.time_minutes, key
                    )
                continue
            route.condition_summary = " · ".join(
                filter(None, route.rule_ids.mapped("description"))
            )

    def _freeze_wait_path(self, positions):
        self.ensure_one()
        if self.wait_kind == "elapsed":
            if not 1 <= self.elapsed_minutes <= self.step_id.timeout_minutes:
                raise ValidationError(
                    self.env._(
                        "Choose a positive delay within the Wait Until timeout for path %s.",
                        self.name,
                    )
                )
            return dict(
                name=self.name.strip(),
                port=self._port(),
                elapsed_minutes=self.elapsed_minutes,
            )
        if self.wait_kind == "event_time":
            key = (self.time_key or "").strip()
            if self.step_id.campaign_id.trigger != "event" or not key:
                raise ValidationError(
                    self.env._(
                        "Choose an event trigger and enter its timestamp field for path %s.",
                        self.name,
                    )
                )
            offset = 0
            if self.time_direction != "at":
                if not 1 <= self.time_minutes <= 5256000:
                    raise ValidationError(
                        self.env._("Choose an offset of 1 to 5,256,000 minutes.")
                    )
                offset = (
                    self.time_minutes
                    if self.time_direction == "after"
                    else -self.time_minutes
                )
            return dict(
                name=self.name.strip(),
                port=self._port(),
                time_key=key,
                offset_minutes=offset,
            )
        if not self.rule_ids:
            raise ValidationError(self.env._("Add a condition to path %s.", self.name))
        return dict(
            name=self.name.strip(),
            port=self._port(),
            match=self.match_mode,
            rules=[
                rule._freeze(positions)
                for rule in self.rule_ids.sorted(key=lambda r: (r.group_no, r.id))
            ],
        )

    def _port(self):
        return f"route_{self.id}"


class Step(models.Model):
    _inherit = "oducustomer.step"

    route_ids = fields.One2many(
        "oducustomer.route", "step_id", string="Paths", copy=True
    )
    split_source = fields.Selection(
        [
            ("profile", "Profile attribute"),
            ("entry", "Trigger event attribute"),
            ("signup", "Signup source at entry"),
            ("journey", "Journey attribute"),
            ("segment", "Segment membership"),
        ],
        default="profile",
        required=True,
        string="Split by",
    )
    split_key = fields.Char(string="Attribute key")
    sticky_cohort = fields.Boolean(
        string="Keep the same path on re-entry", default=True
    )

    def action_distribute_evenly(self):
        self.ensure_one()
        self.check_access("write")
        self._lock_drafts(self.campaign_id.ids)
        routes = self.route_ids
        if self.kind not in ("cohort", "experiment") or not 2 <= len(routes) <= 100:
            raise ValidationError(
                self.env._(
                    "Add between 2 and 100 cohort paths to distribute whole percentages."
                )
            )
        share, remainder = divmod(100, len(routes))
        for index, route in enumerate(routes):
            route.share = share + (index < remainder)

    def _check_path_names(self):
        labels = [r.name.strip().casefold() for r in self.route_ids]
        if not all(labels) or len(labels) != len(set(labels)):
            raise ValidationError(self.env._("Give each path a different name."))

    def _freeze_routes(self, spec):
        self.ensure_one()
        self._check_path_names()
        routes = self.route_ids
        if self.kind in ("cohort", "experiment"):
            if (
                len(routes) < 2
                or any(r.share <= 0 for r in routes)
                or sum(routes.mapped("share")) != 100
            ):
                raise ValidationError(
                    self.env._("Use at least two positive cohort shares totaling 100%.")
                )
            spec.update(seed=self.id, sticky=self.sticky_cohort)
            if self.kind == "experiment":
                self._freeze_experiment(spec)
        elif not routes or (
            self.split_source != "segment" and not (self.split_key or "").strip()
        ):
            raise ValidationError(
                self.env._(
                    "Choose a split attribute and at least one path, or split by segment."
                )
            )
        spec["routes"] = []
        for route in routes:
            path = dict(name=route.name.strip(), port=route._port())
            if self.kind in ("cohort", "experiment"):
                path["share"] = route.share
            else:
                rule = dict(group=1, negate=False, source=self.split_source)
                if self.split_source == "segment":
                    if not route.segment_id:
                        raise ValidationError(
                            self.env._("Choose a segment for each path.")
                        )
                    rule["segment"] = route.segment_id.id
                else:
                    if route.comparison != "exists" and not route.value:
                        raise ValidationError(
                            self.env._("Enter a comparison value for each path.")
                        )
                    rule.update(
                        key=self.split_key.strip(),
                        op=route.comparison,
                        value=route.value,
                    )
                path.update(rules=[rule], match="all")
            spec["routes"].append(path)

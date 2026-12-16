from odoo import api, fields, models
from odoo.exceptions import ValidationError


class Assignment(models.Model):
    _name = "oducustomer.assignment"
    _description = "Journey attribute assignment"
    _rec_name = "key"
    _order = "id"

    step_id = fields.Many2one(
        "oducustomer.step", required=True, index=True, ondelete="cascade"
    )
    key = fields.Char(string="Journey attribute", required=True)
    source = fields.Selection(
        [
            ("text", "Fixed text"),
            ("profile", "Profile attribute"),
            ("entry", "Trigger event attribute"),
            ("journey", "Journey attribute"),
        ],
        string="Value from",
        required=True,
        default="text",
    )
    remove = fields.Boolean(string="Remove attribute")
    value = fields.Char(string="Value or source key")

    @api.model_create_multi
    def create(self, vals_list):
        assignments = super().create(vals_list)
        assignments.step_id._lock_drafts(assignments.step_id.campaign_id.ids)
        return assignments

    def write(self, values):
        if "step_id" in values and any(
            row.step_id.id != values["step_id"] for row in self
        ):
            raise ValidationError(
                self.env._("An assignment belongs to its original step.")
            )
        self.step_id._lock_drafts(self.step_id.campaign_id.ids)
        return super().write(values)

    def unlink(self):
        self.step_id._lock_drafts(self.step_id.campaign_id.ids)
        return super().unlink()


class Step(models.Model):
    _inherit = "oducustomer.step"

    assignment_ids = fields.One2many(
        "oducustomer.assignment", "step_id", string="Assignments", copy=True
    )

    def _publish(self, position):
        spec = super()._publish(position)
        if self.kind == "set_attributes":
            spec["assignments"] = self._assignment_map()
            if not spec["assignments"]:
                raise ValidationError(
                    self.env._("Add at least one journey attribute assignment.")
                )
        return spec

    def _assignment_map(self):
        assignments = {}
        for row in self.assignment_ids:
            key = (row.key or "").strip()
            value = row.value if row.source == "text" else (row.value or "").strip()
            remove = (
                self.kind == "person"
                or (self.kind == "batch" and self.batch_action == "attributes")
            ) and row.remove
            if not key or key in assignments or (not remove and not value):
                raise ValidationError(
                    self.env._(
                        "Give each assignment a unique key and a value or source key."
                    )
                )
            assignments[key] = (
                {"source": "remove"}
                if remove
                else {"source": row.source, "value": value}
            )
        return assignments


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    attribute_overrides = fields.Json(copy=False, readonly=True)
    attributes = fields.Json(string="Journey attributes", compute="_compute_attributes")

    @api.depends("request_id.attributes", "attribute_overrides")
    def _compute_attributes(self):
        for journey in self:
            journey.attributes = (journey.request_id.attributes or {}) | (
                journey.attribute_overrides or {}
            )

    def _resolve_assignments(self, assignments, profile=None):
        # All sources see the state on entry to the card, including a key another row overwrites.
        sources = {
            "journey": self.attributes or {},
            "entry": self.entry_event_id.payload or {},
            "profile": (self.profile_id if profile is None else profile).attributes
            or {},
        }
        updates = {}
        for key, assignment in assignments.items():
            source = assignment["source"]
            if source == "remove":
                continue
            value = assignment["value"]
            if source != "text":
                attrs = sources[source]
                value = attrs.get(value) if isinstance(attrs, dict) else None
            if value is not None:
                updates[key] = value
        return updates

    def _assign_attributes(self, assignments):
        updates = self._resolve_assignments(assignments)
        if updates:
            self.attribute_overrides = (self.attribute_overrides or {}) | updates
        return "updated" if updates else "skipped"

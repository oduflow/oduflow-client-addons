import json
import uuid

from odoo import fields, models
from odoo.exceptions import ValidationError


class Step(models.Model):
    _inherit = "oducustomer.step"

    emitted_name = fields.Char(string="Event name")
    event_profile_id = fields.Many2one(
        "oducustomer.profile",
        string="Record on",
        ondelete="restrict",
        help="Leave empty to record the event on the current participant.",
    )
    event_data_mode = fields.Selection(
        [("fields", "Attribute rows"), ("json", "JSON object")],
        default="fields",
        required=True,
        string="Event data",
    )
    event_json = fields.Text(string="JSON properties")

    def _publish(self, position):
        spec = super()._publish(position)
        if self.kind != "send_event":
            return spec
        name = (self.emitted_name or "").strip()
        if not name:
            raise ValidationError(self.env._("Enter a name for the event."))
        spec.update(event_name=name, event_profile=self.event_profile_id.id)
        if self.event_data_mode == "json":
            raw = self.event_json or "{}"
            self.env.cr.execute("SELECT pg_input_is_valid(%s, 'jsonb')", [raw])
            if not self.env.cr.fetchone()[0]:
                raise ValidationError(
                    self.env._("Enter a valid JSON object for the event properties.")
                )
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValidationError(
                    self.env._("Event properties must be a JSON object.")
                )
            try:
                json.dumps(data, allow_nan=False)
            except ValueError as exc:
                raise ValidationError(
                    self.env._("Event numbers must be finite.")
                ) from exc
            spec["event_data"] = data
        return spec


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    def _emit_event(self, step, position):
        profile = (
            self.env["oducustomer.profile"].browse(step["event_profile"])
            or self.profile_id
        )
        data = step.get("event_data")
        if data is None:
            data = self._resolve_assignments(step["assignments"])
        return self.env["oducustomer.event"]._record_event(
            profile,
            str(uuid.uuid4()),
            step["event_name"],
            data,
            journey=self,
            position=position,
        )

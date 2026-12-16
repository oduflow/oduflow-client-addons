import json
import uuid

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class Step(models.Model):
    _inherit = "oducustomer.step"

    emitted_name = fields.Char(string="Event to record")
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
        if self.kind == "send_event":
            spec.update(self._event_config())
        return spec

    def _event_config(self):
        name = (self.emitted_name or "").strip()
        if not name:
            raise ValidationError(self.env._("Enter a name for the event."))
        spec = dict(event_name=name, event_profile=self.event_profile_id.id)
        if self.event_data_mode == "json":
            raw = self.event_json or "{}"
            self.env.cr.execute("SELECT pg_input_is_valid(%s, 'jsonb')", [raw])
            if not self.env.cr.fetchone()[0]:
                raise ValidationError(
                    self.env._("Enter a valid JSON object for the event properties.")
                )
            try:
                data = json.loads(raw)
                json.dumps(data, allow_nan=False)
            except (ValueError, RecursionError) as exc:
                raise ValidationError(
                    self.env._("Enter JSON properties with supported finite values.")
                ) from exc
            if not isinstance(data, dict):
                raise ValidationError(
                    self.env._("Event properties must be a JSON object.")
                )
            spec["event_data"] = data
        else:
            spec["assignments"] = self._assignment_map()
        return spec

    def action_preview_event(self):
        self.ensure_one()
        self.check_access("read")
        if self.kind != "send_event":
            raise ValidationError(self.env._("Select a Send Event step."))
        self._event_config()
        return dict(
            type="ir.actions.act_window",
            name=self.env._("Preview event"),
            res_model="oducustomer.event.preview",
            views=[(False, "form")],
            target="new",
            context={"default_step_id": self.id},
        )


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    @api.depends(
        "profile_id.display_name", "campaign_id.name", "request_id.request_key", "entry_event_id.external_id"
    )
    @api.depends_context("event_preview_sample", "email_preview_sample")
    def _compute_display_name(self):
        super()._compute_display_name()
        if self.env.context.get("email_preview_sample"):
            for journey in self:
                journey.display_name = " · ".join(filter(None, [
                    journey.campaign_id.name, journey.request_id.request_key or journey.entry_event_id.external_id, f"#{journey.id}",
                ]))
        elif self.env.context.get("event_preview_sample"):
            for journey in self:
                journey.display_name = " · ".join(
                    filter(
                        None,
                        [
                            journey.profile_id.display_name,
                            journey.campaign_id.name,
                            journey.request_id.request_key,
                        ],
                    )
                )

    def _event_values(self, step):
        profile = (
            self.env["oducustomer.profile"].browse(step["event_profile"])
            or self.profile_id
        )
        data = step.get("event_data")
        if data is None:
            data = self._resolve_assignments(step["assignments"])
        return profile, data

    def _emit_event(self, step, position):
        profile, data = self._event_values(step)
        return self.env["oducustomer.event"]._record_event(
            profile,
            str(uuid.uuid4()),
            step["event_name"],
            data,
            journey=self,
            position=position,
        )


class EventPreview(models.TransientModel):
    _name = "oducustomer.event.preview"
    _description = "Workflow event preview"

    step_id = fields.Many2one("oducustomer.step", required=True, readonly=True)
    sample_id = fields.Many2one("oducustomer.journey", string="Sample enrollment")
    event_name = fields.Char(related="step_id.emitted_name")
    profile_id = fields.Many2one(
        "oducustomer.profile", compute="_preview", string="Record on"
    )
    payload = fields.Json(compute="_preview")

    @api.depends("step_id", "sample_id")
    def _preview(self):
        for preview in self:
            if preview.step_id:
                preview.profile_id, preview.payload = preview.sample_id._event_values(
                    preview.step_id._event_config()
                )
            else:
                preview.profile_id, preview.payload = False, {}

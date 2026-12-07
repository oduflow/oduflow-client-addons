import json

from .trace_log import active, scoped

from odoo import fields, models
from odoo.exceptions import ValidationError
from odoo.tools import email_normalize


class Step(models.Model):
    _inherit = "oducustomer.step"

    person_target = fields.Selection(
        [
            ("current", "Current participant"),
            ("fixed", "Fixed external ID"),
            ("entry", "External ID from trigger event"),
        ],
        string="Person to update",
        default="current",
        required=True,
    )
    person_key = fields.Char(string="External ID or event property")
    person_email_source = fields.Selection(
        [
            ("none", "Skip if missing"),
            ("fixed", "Create with a fixed email"),
            ("entry", "Create with an email from the event"),
        ],
        string="If the person is new",
        default="none",
        required=True,
    )
    person_email = fields.Char(string="Email or event property")

    def _publish(self, position):
        spec = super()._publish(position)
        if self.kind != "person":
            return spec
        assignments = self._assignment_map()
        target = self.person_target
        email_source = self.person_email_source if target != "current" else "none"
        key = (self.person_key or "").strip()
        email = (self.person_email or "").strip()
        if target != "current" and not key:
            raise ValidationError(
                self.env._(
                    "Enter the external ID or the trigger event property containing it."
                )
            )
        if "entry" in (target, email_source) and self.campaign_id.trigger != "event":
            raise ValidationError(
                self.env._(
                    "Choose a profile event trigger to read the person's identity from its payload."
                )
            )
        if email_source != "none" and not email:
            raise ValidationError(
                self.env._(
                    "Enter an email or the trigger event property containing it."
                )
            )
        if email_source == "fixed" and not email_normalize(email):
            raise ValidationError(self.env._("Enter a single valid email address."))
        if not assignments and email_source == "none":
            raise ValidationError(
                self.env._("Add at least one profile attribute change.")
            )
        spec.update(
            person_target=target,
            person_key=key,
            email_source=email_source,
            person_email=email,
            assignments=assignments,
        )
        return spec


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    def _update_person(self, step, position):
        profiles = self.env["oducustomer.profile"]._at_workflow_step(
            self.campaign_id, step, position
        )
        target = profiles.browse(self.profile_id.id)
        if step["person_target"] != "current":
            payload = self.entry_event_id.payload or {}
            key = step["person_key"]
            external_id = payload.get(key) if step["person_target"] == "entry" else key
            if not isinstance(external_id, str) or not external_id.strip():
                return "missing_person"
            external_id = external_id.strip()
            target = profiles.search([("external_id", "=", external_id)], limit=1)
            if not target:
                if step["email_source"] == "none":
                    return "missing_person"
                email = step["person_email"]
                if step["email_source"] == "entry":
                    email = payload.get(email)
                address = email_normalize(email) if isinstance(email, str) else False
                if not address:
                    return "missing_email"
                target = profiles.create(
                    dict(
                        name=external_id,
                        external_id=external_id,
                        email=address,
                        subscribed=False,
                        attributes=self._resolve_assignments(step["assignments"]),
                    )
                )
                scoped(
                    "person.target",
                    journey=self,
                    target_profile_id=target.id,
                    outcome="created",
                )
                return "person_created"
        scoped(
            "person.target", journey=self, target_profile_id=target.id, outcome="found"
        )
        if target != self.profile_id and active(target):
            scoped(
                "profile.targeted",
                profile=target,
                campaign=self.campaign_id,
                source_journey_id=self.id,
                participant_id=self.profile_id.id,
            )
        return self._apply_profile_changes(
            target, step["assignments"], self._resolve_assignments(step["assignments"])
        )

    def _apply_profile_changes(self, target, assignments, updates):
        previous = target.attributes
        if previous is not False and not isinstance(previous, dict):
            return "invalid_attributes"
        attributes = dict(previous or {})
        attributes.update(updates)
        for key, assignment in assignments.items():
            if assignment["source"] == "remove":
                attributes.pop(key, None)
        if json.dumps(attributes, sort_keys=True) == json.dumps(
            previous or {}, sort_keys=True
        ):
            return "person_unchanged"
        target.write({"attributes": attributes})
        return "person_updated"

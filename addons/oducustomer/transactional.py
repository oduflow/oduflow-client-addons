"""Published single-recipient messages on the existing API enrollment and delivery queue."""

import json
import re

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import SQL

from .deploy.oducustomer_service.personalization import is_synthetic_recipient


class Transactional(models.Model):
    _name = "oducustomer.transactional"
    _description = "Transactional email"
    _order = "id desc"
    _rec_names_search = ("name", "template_key")

    name = fields.Char(required=True)
    template_key = fields.Char(string="Template key", required=True)
    template_id = fields.Many2one("oducustomer.template", string="Email template", required=True, ondelete="restrict")
    topic_id = fields.Many2one("oducustomer.topic", string="Required subscription topic", ondelete="restrict")
    state = fields.Selection(
        [("draft", "Draft"), ("published", "Published"), ("paused", "Paused")],
        default="draft", required=True, readonly=True, copy=False,
    )
    campaign_id = fields.Many2one("oducustomer.campaign", readonly=True, copy=False, ondelete="restrict")
    request_ids = fields.One2many(related="campaign_id.send_request_ids", string="API requests")
    accepted_count = fields.Integer(related="campaign_id.accepted_count", string="SMTP accepted")
    preview_subject = fields.Char(compute="_preview", string="Subject")
    preview_body = fields.Html(compute="_preview", string="Message")
    request_example = fields.Text(compute="_request_example", string="Example request")

    _unique_key = models.Constraint("UNIQUE(template_key)", "Choose a unique transactional template key.")
    _unique_campaign = models.Constraint("UNIQUE(campaign_id)", "This campaign already has a transactional email.")

    @api.constrains("template_key")
    def _check_template_key(self):
        for message in self:
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9._-]{0,99}", message.template_key or ""):
                raise ValidationError(self.env._(
                    "Start the template key with a letter. Use up to 100 ASCII letters, digits, dots, hyphens or underscores."
                ))

    @api.depends("template_key")
    def _request_example(self):
        for message in self:
            message.request_example = json.dumps({
                "template": message.template_key or "order.confirmed", "recipient": "customer-42",
                "request_id": "order-598", "data": {"order": "598"},
            }, indent=2)

    @api.depends("campaign_id.revision", "template_id.studio_snapshot")
    def _preview(self):
        for message in self:
            template = message.template_id
            snapshot = message.campaign_id.revision[0] if message.campaign_id else template.studio_snapshot
            content = template._select_email(snapshot, self.env["oducustomer.profile"]) if snapshot else {}
            message.preview_subject = content.get("subject")
            message.preview_body = content.get("body")

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([dict(vals, campaign_id=False, state="draft") for vals in vals_list])

    def _lock(self):
        self.check_access("write")
        if self:
            self.env.execute_query(SQL(
                "SELECT id FROM oducustomer_transactional WHERE id IN %s ORDER BY id FOR UPDATE", tuple(self.ids)
            ))
            self.invalidate_recordset()

    def write(self, vals):
        self._lock()
        if {"state", "campaign_id"} & vals.keys() or any(message.state != "draft" for message in self):
            raise UserError(self.env._("Only draft transactional emails can be edited."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_drafts(self):
        self._lock()
        if any(message.state != "draft" for message in self):
            raise UserError(self.env._("Pause published transactional emails to stop new requests."))

    def action_publish(self):
        self.ensure_one()
        self._lock()
        if self.state == "draft":
            campaign = self.env["oducustomer.campaign"].with_context({})._create_transactional(self)
            campaign.action_schedule()
            super().write({"campaign_id": campaign.id, "state": "published"})
        elif self.state == "paused":
            super().write({"state": "published"})
        return True

    def action_pause(self):
        self.ensure_one()
        self._lock()
        if self.state == "published":
            super().write({"state": "paused"})
        return True

    def action_deliveries(self):
        self.ensure_one()
        self.check_access("read")
        action = self.env["ir.actions.actions"]._for_xml_id("oducustomer.action_delivery")
        return dict(action, domain=[("campaign_id", "=", self.campaign_id.id)])

    @api.model
    def send(self, template, recipient, request_id, data=None):
        """Resolve a published technical key and enroll exactly one external profile ID."""
        if not self.env.user.has_group("oducustomer.group_api_sender"):
            raise AccessError(self.env._("Email API sender access required."))
        if not isinstance(recipient, str) or not recipient.strip():
            raise ValidationError(self.env._("Supply a valid profile identifier."))
        if not isinstance(template, str) or not template.strip():
            raise ValidationError(self.env._("Choose a published transactional template key."))
        # A pause and a new enrollment must take effect in a definite order. Existing
        # requests remain replayable if the service lost an acknowledgement.
        self.flush_model(["template_key", "state", "campaign_id"])
        rows = self.env.execute_query(SQL(
            "SELECT campaign_id, state FROM oducustomer_transactional "
            "WHERE template_key=%s AND state != 'draft' FOR SHARE", template,
        ))
        if not rows:
            raise ValidationError(self.env._("Choose a published transactional template key."))
        campaign_id, state = rows[0]
        return self.env["oducustomer.send.request"]._submit(
            self.env["oducustomer.campaign"].sudo().browse(campaign_id), request_id, recipient, data,
            replay_only=state == "paused",
        )


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    is_transactional = fields.Boolean(readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        # Also override context defaults. Only the private publisher may assign priority zero.
        return super().create([dict(vals, is_transactional=False) for vals in vals_list])

    def write(self, vals):
        if "is_transactional" in vals:
            raise AccessError(self.env._("Use Transactional emails to publish a single-recipient message."))
        return super().write(vals)

    def _create_transactional(self, message):
        return super().create({
            "name": message.name, "trigger": "api", "is_transactional": True,
            "topic_id": message.topic_id.id, "track_engagement": False,
            "step_ids": [Command.create({"kind": "email", "template_id": message.template_id.id})],
        })

    def _enroll_transactional(self, profile, request):
        self.ensure_one()
        profile.ensure_one()
        if (not profile.subscribed or (self.topic_id and self.topic_id not in profile.topic_ids)
                or not is_synthetic_recipient(profile.email)):
            return 0
        request.requested_email = profile.email
        return self._insert_members(SQL("SELECT %s AS id", profile.id), fields.Datetime.now(), request.id)


class SendRequest(models.Model):
    _inherit = "oducustomer.send.request"

    requested_email = fields.Char(string="Requested address", readonly=True, copy=False)


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    def _email_values(self, step):
        values = super()._email_values(step)
        if self.campaign_id.is_transactional:
            values["recipient_email"] = self.request_id.requested_email
        return values

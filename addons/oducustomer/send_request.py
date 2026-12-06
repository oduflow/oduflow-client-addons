from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError


class SendRequest(models.Model):
    _name = "oducustomer.send.request"
    _description = "Email API request"
    _rec_name = "request_key"
    _order = "id desc"

    request_key = fields.Char(required=True)
    campaign_id = fields.Many2one(
        "oducustomer.campaign", required=True, ondelete="restrict"
    )
    profile_id = fields.Many2one("oducustomer.profile", ondelete="restrict")
    enrolled = fields.Integer()
    _request_unique = models.Constraint(
        "UNIQUE(request_key)", "Request ID already used."
    )

    @api.model
    def send(self, campaign_id, request_key, profile_external_id=None):
        """One external request per key, across all API campaigns in this database."""
        if not self.env.user.has_group("oducustomer.group_api_sender"):
            raise AccessError(self.env._("Email API sender access required."))
        if not isinstance(request_key, str) or not 1 <= len(request_key.strip()) <= 200:
            raise ValidationError(
                self.env._("Supply a request key of 1 to 200 characters.")
            )
        if type(campaign_id) is not int:
            raise ValidationError(self.env._("Supply a numeric campaign ID."))
        campaign = self.env["oducustomer.campaign"].sudo().browse(campaign_id).exists()
        if not campaign or campaign.trigger != "api" or campaign.state != "running":
            raise ValidationError(self.env._("Select a published API campaign."))
        profile = None
        if profile_external_id is not None:
            if (
                not isinstance(profile_external_id, str)
                or not profile_external_id.strip()
            ):
                raise ValidationError(self.env._("Supply a valid profile identifier."))
            profile = (
                self.env["oducustomer.profile"]
                .sudo()
                .search([("external_id", "=", profile_external_id)], limit=1)
            )
            if not profile:
                raise ValidationError(self.env._("Unknown profile."))
        profile_id = profile.id if profile is not None else None
        self.env.cr.execute(
            """
            INSERT INTO oducustomer_send_request
                (request_key,campaign_id,profile_id,enrolled,create_uid,create_date)
            VALUES (%s,%s,%s,0,%s,timezone('UTC', now()))
            ON CONFLICT (request_key) DO NOTHING RETURNING id
        """,
            [request_key, campaign.id, profile_id, self.env.uid],
        )
        inserted = self.env.cr.fetchone()
        if inserted:
            record = self.sudo().browse(inserted[0])
            record.enrolled = campaign._enroll(profile, request_id=record.id)
            self.env["oducustomer.delivery"]._wake()
        else:
            record = self.sudo().search([("request_key", "=", request_key)], limit=1)
            if record.campaign_id != campaign or record.profile_id.id != (
                profile_id or False
            ):
                raise ValidationError(
                    self.env._("Request key belongs to a different send.")
                )
        return {"request_id": record.id, "enrolled": record.enrolled}


class Campaign(models.Model):
    _inherit = "oducustomer.campaign"

    send_request_ids = fields.One2many("oducustomer.send.request", "campaign_id")

"""One-purpose opt-out capabilities for marketing deliveries."""

import base64
import hmac
import re

from odoo import api, fields, models


TOKEN = re.compile(r"([a-f0-9]{32})\.([A-Za-z0-9_-]{43})")


class Consent(models.Model):
    _inherit = "oducustomer.consent"

    one_click_delivery_id = fields.Many2one(
        "oducustomer.delivery",
        string="Unsubscribe message",
        readonly=True,
        ondelete="set null",
    )
    _profile_version = models.Index("(profile_id, id DESC)")


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    _unsubscribe_lookup = models.Index("(message_ref)")

    @api.model
    def _consent_versions(self, profiles):
        rows = (
            self.env["oducustomer.consent"]
            .sudo()
            ._read_group(
                [("profile_id", "in", profiles.ids)], ["profile_id"], ["id:max"]
            )
        )
        return {profile.id: version for profile, version in rows}

    def _one_click_token(self, versions):
        profile = self.profile_id
        if not profile.preference_token or self.campaign_id.is_transactional:
            return False
        # The public Message-ID is only a locator. The MAC is specific to this
        # delivery and the exact consent generation, even after re-subscription.
        payload = f"oducustomer.unsubscribe.v1\0{self.id}\0{self.message_ref}\0{versions.get(profile.id, 0)}\0{self.recipient_email}"
        digest = hmac.digest(
            profile.preference_token.encode(), payload.encode(), "sha256"
        )
        signature = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        return f"{self.message_ref}.{signature}"

    @api.model
    def claim_batch(
        self,
        tracking_pending_since=None,
        include_progress=False,
        trace_ack=None,
        events_safe_before=None,
    ):
        result = super().claim_batch(
            tracking_pending_since=tracking_pending_since,
            include_progress=include_progress,
            trace_ack=trace_ack,
            events_safe_before=events_safe_before,
        )
        jobs = result["jobs"] if include_progress else result
        if jobs:
            records = self.sudo().browse([job["id"] for job in jobs])
            marketing = records.filtered(
                lambda delivery: not delivery.campaign_id.is_transactional
            )
            if marketing:
                versions = self._consent_versions(marketing.profile_id)
                origin = (
                    self.env.ref("oducustomer.service_config").sudo()._public_origin()
                )
                for delivery, job in zip(records, jobs):
                    if token := delivery._one_click_token(versions):
                        job["one_click_url"] = (
                            f"{origin}/oducustomer/preferences/unsubscribe/{token}"
                        )
        return result

    @api.model
    def one_click_unsubscribe(self, token):
        """Return a cache invalidation key only to the private service."""
        self._worker()
        if not isinstance(token, str) or not (parts := TOKEN.fullmatch(token)):
            return False
        delivery = self.sudo().search(
            [
                ("message_ref", "=", parts[1]),
                ("state", "in", ["sending", "accepted", "unknown"]),
            ],
            limit=1,
        )
        if not delivery or delivery.campaign_id.is_transactional:
            return False
        profile = delivery.profile_id
        self.env.cr.execute(
            "SELECT id FROM oducustomer_profile WHERE id=%s FOR UPDATE", [profile.id]
        )
        if not self.env.cr.fetchone():
            return False
        profile.invalidate_recordset(["subscribed", "email", "preference_token"])
        if not profile.subscribed or delivery.recipient_email != profile.email:
            return False
        expected = delivery._one_click_token(self._consent_versions(profile))
        if not expected or not hmac.compare_digest(token, expected):
            return False
        profile.write({"subscribed": False})
        audit = (
            self.env["oducustomer.consent"]
            .sudo()
            .search(
                [("profile_id", "=", profile.id)],
                order="id desc",
                limit=1,
            )
        )
        audit.one_click_delivery_id = delivery.id
        return profile.preference_token

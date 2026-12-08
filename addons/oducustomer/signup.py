"""Form configuration and atomic admission after service-side email verification."""

import hashlib
import json
import re
from uuid import uuid4

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import SQL


class SignupForm(models.Model):
    _name = "oducustomer.signup.form"
    _description = "Signup form"

    name = fields.Char(required=True, string="Form title")
    description = fields.Text(string="Introduction")
    published = fields.Boolean(default=False)
    public_key = fields.Char(
        default=lambda self: uuid4().hex, readonly=True, copy=False, required=True
    )
    public_url = fields.Char(compute="_compute_public_url", string="Public link")
    field_ids = fields.One2many(
        "oducustomer.signup.field", "form_id", string="Contact fields", copy=True
    )
    _key = models.Constraint("UNIQUE(public_key)", "Form links must be unique.")

    @api.depends("public_key", "published")
    def _compute_public_url(self):
        origin = self.env.ref("oducustomer.service_config").sudo().public_url
        for form in self:
            form.public_url = (
                f"{origin.rstrip('/')}/forms/{form.public_key}"
                if origin and form.published
                else False
            )

    def _definition(self):
        data = dict(
            title=self.name,
            description=self.description or "",
            fields=[
                dict(key=f.key, label=f.name, required=f.mandatory)
                for f in self.field_ids
            ],
        )
        data["version"] = hashlib.sha256(
            json.dumps(data, sort_keys=True).encode()
        ).hexdigest()
        return data


class SignupField(models.Model):
    _name = "oducustomer.signup.field"
    _description = "Signup form field"
    _order = "sequence,id"

    form_id = fields.Many2one(
        "oducustomer.signup.form", required=True, ondelete="cascade"
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Field label", required=True)
    key = fields.Char(string="Attribute key", required=True)
    mandatory = fields.Boolean(string="Required")
    _unique = models.Constraint(
        "UNIQUE(form_id,key)", "Use each attribute once per form."
    )

    @api.constrains("key")
    def _validate_key(self):
        for field in self:
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,63}", field.key or ""):
                raise ValidationError(
                    self.env._(
                        "Use a letter followed by letters, digits or underscores for the attribute key."
                    )
                )


class SignupReceipt(models.Model):
    _name = "oducustomer.signup.receipt"
    _description = "Confirmed signup"
    _log_access = False

    ticket = fields.Char(required=True)
    form_id = fields.Many2one(
        "oducustomer.signup.form", required=True, ondelete="restrict"
    )
    profile_id = fields.Many2one(
        "oducustomer.profile", required=True, ondelete="cascade"
    )
    confirmed_at = fields.Datetime(default=fields.Datetime.now, required=True)
    _unique = models.Constraint("UNIQUE(ticket)", "Confirmation already applied.")


class Profile(models.Model):
    _inherit = "oducustomer.profile"

    _signup_email = models.Index("(lower(btrim(email)))")


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    @api.model
    def signup_catalog(self):
        self._worker()
        forms = (
            self.env["oducustomer.signup.form"]
            .sudo()
            .search([("published", "=", True)])
        )
        return dict(
            origin=self.env.ref("oducustomer.service_config").sudo().public_url,
            forms={f.public_key: f._definition() for f in forms},
        )

    @api.model
    def confirm_signup(self, form_key, version, ticket, email, attributes):
        self._worker()
        if not (
            isinstance(email, str)
            and len(email) <= 254
            and re.fullmatch(r"[a-z0-9._+-]+@(?:[a-z0-9-]+\.)*example\.test", email)
            and isinstance(ticket, str)
            and re.fullmatch(r"[a-f0-9]{64}", ticket)
        ):
            return "invalid"
        receipts = self.env["oducustomer.signup.receipt"].sudo()
        if receipts.search_count([("ticket", "=", ticket)]):
            return "confirmed"
        form = (
            self.env["oducustomer.signup.form"]
            .sudo()
            .search([("public_key", "=", form_key), ("published", "=", True)], limit=1)
        )
        if not form or form._definition()["version"] != version:
            return "changed"
        allowed = {f.key for f in form.field_ids}
        required = {f.key for f in form.field_ids if f.mandatory}
        if (
            not isinstance(attributes, dict)
            or attributes.keys() - allowed
            or required - attributes.keys()
        ):
            return "invalid"
        if any(
            not isinstance(v, str) or not v.strip() or len(v) > 500
            for v in attributes.values()
        ):
            return "invalid"
        profiles = self.env["oducustomer.profile"].sudo()
        ids = self.env.execute_query(
            SQL(
                "SELECT id FROM oducustomer_profile WHERE lower(btrim(email))=%s ORDER BY id LIMIT 2 FOR UPDATE",
                email,
            )
        )
        if len(ids) > 1:
            return "ambiguous"
        if ids:
            profile = profiles.browse(ids[0][0])
            old = profile.attributes
            if attributes and old and not isinstance(old, dict):
                return "ambiguous"
            updates = {} if profile.subscribed else {"subscribed": True}
            if attributes:
                updates["attributes"] = {**(old or {}), **attributes}
            if updates:
                profile.write(updates)
        else:
            # Preserve identity when an earlier signup later changed its email.
            external_id = "signup-" + hashlib.sha256(email.encode()).hexdigest()
            while previous := profiles.search(
                [("external_id", "=", external_id)], limit=1
            ):
                external_id = (
                    "signup-"
                    + hashlib.sha256(f"{email}:{previous.id}".encode()).hexdigest()
                )
            profile = profiles.create(
                dict(
                    name=email,
                    email=email,
                    external_id=external_id,
                    attributes=attributes,
                    subscribed=True,
                )
            )
        receipts.create(dict(form_id=form.id, ticket=ticket, profile_id=profile.id))
        campaigns = (
            self.env["oducustomer.campaign"]
            .sudo()
            .search(
                [
                    ("state", "=", "running"),
                    ("trigger", "=", "form"),
                    ("signup_form_id", "=", form.id),
                ]
            )
        )
        for campaign in campaigns:
            if not campaign.topic_id or campaign.topic_id in profile.topic_ids:
                campaign._insert_members(
                    SQL("SELECT %s::int AS id", profile.id),
                    max(campaign.starts_at, fields.Datetime.now()),
                )
        self._wake()
        return "confirmed"

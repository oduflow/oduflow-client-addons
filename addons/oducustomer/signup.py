"""Form configuration and atomic admission after service-side email verification."""

import hashlib
import json
import re
from uuid import uuid4
from urllib.parse import urlencode

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import SQL

from .service import public_copy, public_languages


PALETTE = (
    "input_background",
    "input_text",
    "input_border",
    "button_background",
    "button_text",
)


class SignupForm(models.Model):
    _name = "oducustomer.signup.form"
    _description = "Signup form"

    name = fields.Char(required=True, string="Form title", translate=True)
    description = fields.Text(string="Introduction", translate=True)
    published = fields.Boolean(default=False)
    input_background = fields.Char(
        string="Field background", default="#ffffff", required=True
    )
    input_text = fields.Char(string="Field text", default="#292333", required=True)
    input_border = fields.Char(string="Field border", default="#968c9d", required=True)
    button_background = fields.Char(
        string="Button background", default="#543968", required=True
    )
    button_text = fields.Char(string="Button text", default="#ffffff", required=True)
    header_text = fields.Text(string="Header", translate=True)
    footer_text = fields.Text(string="Footer", translate=True)
    preview_languages = fields.Json(compute="_compute_preview_languages")
    service_header = fields.Text(compute="_compute_service_frame")
    service_footer = fields.Text(compute="_compute_service_frame")
    service_logo_url = fields.Char(compute="_compute_service_frame")
    example_url = fields.Char(
        compute="_compute_example_url", string="Example tagged link"
    )

    source_stat_ids = fields.One2many("oducustomer.signup.stat", "form_id", string="Source statistics", copy=False)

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

    @api.depends("public_url", "field_ids.url_parameter")
    def _compute_example_url(self):
        for form in self:
            query = urlencode(
                [
                    (key, "example")
                    for key in form.field_ids.mapped("url_parameter")
                    if key
                ]
            )
            form.example_url = (
                f"{form.public_url}?{query}" if query and form.public_url else False
            )

    @api.depends_context("lang")
    @api.depends("name", "description", "header_text", "footer_text", "field_ids.name", "field_ids.key")
    def _compute_preview_languages(self):
        languages = public_languages(self.env)
        config = self.env.ref("oducustomer.service_config").sudo()
        for form in self:
            previews = {}
            for tag, (code, name, lang) in languages.items():
                copy = public_copy(code)
                shared = config.with_context(lang=lang)
                saved = form._origin.with_context(lang=lang)
                previews[tag] = dict(
                    name=name, current=code == (self.env.lang or "en_US"),
                    email=copy["email"], consent=copy["consent"], send=copy["send"],
                    header=(saved and saved.header_text) or shared.form_header or "",
                    footer=(saved and saved.footer_text) or shared.form_footer or "",
                    title=saved.name if saved else "",
                    description=(saved.description or "") if saved else "",
                    labels={field.key: field.name for field in saved.field_ids},
                )
            form.preview_languages = previews

    @api.depends_context("lang")
    def _compute_service_frame(self):
        config = self.env.ref("oducustomer.service_config").sudo()
        for form in self:
            form.service_logo_url = (
                f"{config.public_url.rstrip('/')}/forms/assets/logo/{config.form_logo_digest}"
                if config.form_logo_digest and config.public_url
                else False
            )
            form.service_header = config.form_header
            form.service_footer = config.form_footer

    @api.constrains(*PALETTE)
    def _check_palette(self):
        for form in self:
            if any(
                not re.fullmatch(r"#[0-9a-fA-F]{6}", form[key] or "") for key in PALETTE
            ):
                raise ValidationError(
                    self.env._(
                        "Enter each color as a six-digit hex value, such as #345678."
                    )
                )

    def _entry_source(self, attributes, language=None):
        tagged = self.field_ids.filtered(lambda field: field.url_parameter and field.key in attributes)
        params = [(field.url_parameter, attributes[field.key]) for field in tagged]
        if language and not any(k == "lang" for k, _ in params):
            params.append(("lang", language))
        query = urlencode(params)
        url = self.public_url
        return dict(
            form=self.name,
            url=f"{url}?{query}" if query and url else url,
            tags={field.key: attributes[field.key] for field in tagged},
        )

    def _definition(self):
        data = dict(
            title=self.name,
            description=self.description or "",
            fields=[
                dict(
                    key=f.key,
                    label=f.name,
                    required=f.mandatory,
                    **({"parameter": f.url_parameter} if f.url_parameter else {}),
                )
                for f in self.field_ids
            ],
        )
        data["version"] = hashlib.sha256(
            json.dumps(data, sort_keys=True).encode()
        ).hexdigest()
        # Appearance changes must preserve outstanding email confirmations.
        data["appearance"] = dict(
            header=self.header_text or "",
            footer=self.footer_text or "",
            colors={key: self[key] for key in PALETTE},
        )
        return data


class SignupField(models.Model):
    _name = "oducustomer.signup.field"
    _description = "Signup form field"
    _order = "sequence,id"

    form_id = fields.Many2one(
        "oducustomer.signup.form", required=True, ondelete="cascade"
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Field label", translate=True, required=True)
    key = fields.Char(string="Attribute key", required=True)
    mandatory = fields.Boolean(string="Required")
    url_parameter = fields.Char(
        string="Hidden URL parameter",
        help="Read this query parameter into the attribute after confirmation. Leave blank for a visible field.",
    )
    _unique_parameter = models.Constraint(
        "UNIQUE(form_id,url_parameter)", "Use a URL parameter only once per form."
    )

    @api.constrains("url_parameter", "mandatory")
    def _check_url_parameter(self):
        for field in self.filtered("url_parameter"):
            if field.url_parameter == "lang":
                raise ValidationError(self.env._("The lang parameter is reserved for the page language."))
            if field.mandatory or not re.fullmatch(
                r"[a-zA-Z][a-zA-Z0-9_-]{0,63}", field.url_parameter
            ):
                raise ValidationError(
                    self.env._(
                        "Hidden URL parameters are optional. Start the parameter name with a letter and use only letters, digits, underscores or hyphens."
                    )
                )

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


class Journey(models.Model):
    _inherit = "oducustomer.journey"

    signup_entry = fields.Json(string="Signup source at entry", readonly=True, copy=False)
    entry_form_title = fields.Char(compute="_compute_signup_entry", string="Signup form")
    entry_form_url = fields.Char(compute="_compute_signup_entry", string="Tagged form link")
    entry_form_tags = fields.Json(compute="_compute_signup_entry", string="Entry tags")

    @api.depends("signup_entry")
    def _compute_signup_entry(self):
        for journey in self:
            source = journey.signup_entry or {}
            journey.entry_form_title = source.get("form")
            journey.entry_form_url = source.get("url")
            journey.entry_form_tags = source.get("tags") or False


class SignupCounted(models.Model):
    _name = "oducustomer.signup.counted"
    _description = "Counted signup submission"
    _log_access = False

    form_id = fields.Many2one("oducustomer.signup.form", required=True, ondelete="cascade")
    ticket = fields.Char(required=True)
    _unique = models.Constraint("UNIQUE(ticket)", "Submission already counted.")


class SignupStat(models.Model):
    _name = "oducustomer.signup.stat"
    _description = "Signup statistics by source"
    _log_access = False
    _order = "submitted desc, id"
    _rec_name = "source"

    form_id = fields.Many2one("oducustomer.signup.form", required=True, ondelete="cascade")
    source_key = fields.Char(required=True)
    tags = fields.Json()
    source = fields.Char(compute="_compute_source")
    submitted = fields.Integer(string="Submitted")
    confirmed = fields.Integer(string="Email confirmed")
    entered = fields.Integer(string="Entered a campaign")
    _unique = models.Constraint("UNIQUE(form_id, source_key)", "Source already counted.")

    @api.depends("tags")
    def _compute_source(self):
        for row in self:
            row.source = " · ".join(f"{key} = {value}" for key, value in sorted((row.tags or {}).items())) or self.env._("Untagged")

    @api.model
    def _record(self, submissions, *, confirmed=False, entered=False):
        # Deduplicate the service outbox and the confirmation fast path in the same transaction.
        prepared = {}
        for row in submissions:
            tags = row["tags"]
            source_key = hashlib.sha256(json.dumps(tags, sort_keys=True).encode()).hexdigest()
            prepared[row["ticket"]] = dict(row, source_key=source_key)
        self.env.cr.execute("""
            WITH input AS (
                SELECT f.id AS form_id, r.ticket, r.tags, r.source_key
                  FROM jsonb_to_recordset(%s::jsonb) AS r(form_key text,ticket text,tags jsonb,source_key text)
                  JOIN oducustomer_signup_form f ON f.public_key=r.form_key
            ), added AS (
                INSERT INTO oducustomer_signup_counted (form_id,ticket)
                SELECT form_id,ticket FROM input ORDER BY ticket
                ON CONFLICT (ticket) DO NOTHING RETURNING ticket
            )
            INSERT INTO oducustomer_signup_stat (form_id,source_key,tags,submitted,confirmed,entered)
            SELECT i.form_id,i.source_key,i.tags,count(a.ticket),%s,%s
              FROM input i LEFT JOIN added a USING(ticket)
             GROUP BY i.form_id,i.source_key,i.tags
            HAVING count(a.ticket)>0 OR %s
             ORDER BY i.form_id,i.source_key
            ON CONFLICT (form_id,source_key) DO UPDATE SET
                 submitted=oducustomer_signup_stat.submitted+EXCLUDED.submitted,
                 confirmed=oducustomer_signup_stat.confirmed+EXCLUDED.confirmed,
                 entered=oducustomer_signup_stat.entered+EXCLUDED.entered
        """, [json.dumps(list(prepared.values())), int(confirmed), int(entered), confirmed])
        self.invalidate_model(["submitted", "confirmed", "entered"], flush=False)
        self.env["oducustomer.signup.form"].invalidate_model(["source_stat_ids"], flush=False)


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
    language = fields.Char(readonly=True)
    confirmed_at = fields.Datetime(default=fields.Datetime.now, required=True)
    _unique = models.Constraint("UNIQUE(ticket)", "Confirmation already applied.")


class Profile(models.Model):
    _inherit = "oducustomer.profile"

    _signup_email = models.Index("(lower(btrim(email)))")


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    @api.model
    def signup_catalog(self, known_logo=None):
        self._worker()
        forms = (
            self.env["oducustomer.signup.form"]
            .sudo()
            .search([("published", "=", True)])
        )
        config = self.env.ref("oducustomer.service_config").sudo().with_context(lang="en_US")
        definitions = {f.public_key: f._definition() for f in forms.with_context(lang="en_US")}
        locales = {}
        for tag, (code, name, lang) in public_languages(self.env).items():
            shared = config.with_context(lang=lang)
            locales[tag] = dict(
                name=name, header=shared.form_header or "", footer=shared.form_footer or "",
                messages=public_copy(code),
            )
            if lang == "en_US":
                continue
            for form in forms.with_context(lang=lang):
                definition = definitions[form.public_key]
                translated = form._definition()
                if any(definition[key] != value for key, value in translated.items()):
                    definition.setdefault("locales", {})[tag] = translated
        return dict(
            origin=config.public_url,
            frame=dict(
                locales=locales,
                header=config.form_header or "",
                footer=config.form_footer or "",
                logo=config.form_logo_digest or "",
            ),
            **(
                {
                    "logo_data": config.form_logo.to_base64(),
                    "logo_type": config.form_logo.mimetype,
                }
                if config.form_logo_digest and config.form_logo_digest != known_logo
                else {}
            ),
            forms=definitions,
        )

    @api.model
    def confirm_signup(self, form_key, version, ticket, email, attributes, language=None):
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
        languages = public_languages(self.env)
        if language is not None and (not isinstance(language, str) or language not in languages):
            return "invalid"
        form = form.with_context(lang=languages[language or "en"][2])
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
        if language:
            profiles = profiles.with_context(lang=languages[language][2], consent_language=language)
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
            if attributes or (language and isinstance(old or {}, dict) and "locale" not in (old or {})):
                merged = {**(old or {}), **attributes}
                if language:
                    merged.setdefault("locale", language)
                updates["attributes"] = merged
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
                    attributes={"locale": language, **attributes} if language else attributes,
                    subscribed=True,
                )
            )
        receipts.create(dict(form_id=form.id, ticket=ticket, profile_id=profile.id, language=language))
        campaigns = (
            self.env["oducustomer.campaign"]
            .sudo()
            .search(
                [
                    ("state", "=", "running"),
                    "|", ("stop_at", "=", False), ("stop_at", ">", fields.Datetime.now()),
                    ("trigger", "=", "form"),
                    ("signup_form_id", "=", form.id),
                ]
            )
        )
        entry_source = form._entry_source(attributes, language)
        admitted = 0
        for campaign in campaigns:
            if not campaign.topic_id or campaign.topic_id in profile.topic_ids:
                admitted += campaign._insert_members(
                    SQL("SELECT %s::int AS id", profile.id),
                    max(campaign.starts_at, fields.Datetime.now()),
                    signup_entry=entry_source,
                )
        self.env["oducustomer.signup.stat"]._record(
            [dict(ticket=ticket, form_key=form_key, tags=entry_source["tags"])],
            confirmed=True, entered=bool(admitted),
        )
        self._wake()
        return "confirmed"

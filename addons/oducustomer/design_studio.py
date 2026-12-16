"""Email design, language selection and recipient-specific block composition."""

import re
from html import escape
from urllib.parse import urlsplit

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .conditions import ATTRIBUTE_COMPARISONS, freeze_comparison, matches_attribute
from .deploy.oducustomer_service.personalization import render_email

KEY = re.compile(r"[a-zA-Z0-9_-]{1,128}")
LANGUAGE = re.compile(r"[a-z]{2,3}(?:-[a-z0-9]{2,8}){0,3}")
COLOR = re.compile(r"#[a-fA-F0-9]{6}")


def language_code(value):
    return value.strip().replace("_", "-").lower() if isinstance(value, str) else ""


def _check_language(record, code):
    if not LANGUAGE.fullmatch(language_code(code)):
        raise ValidationError(record.env._("Enter a language code such as en, pl or pt-BR."))


def _language_match(code, choices, default):
    code = language_code(code)
    if LANGUAGE.fullmatch(code):
        while code:
            if code in choices:
                return code
            code = code.rpartition("-")[0]
    return default


def _valid_url(value):
    if any(c.isspace() or ord(c) < 32 or c in '\\{}<>"' for c in value):
        return False
    try:
        parts = urlsplit(value)
        _ = parts.port
        return parts.scheme == "https" and parts.hostname and parts.username is None and parts.password is None
    except ValueError:
        return False


def _assemble(parts, profile, journey):
    output = []
    for part in parts:
        if isinstance(part, str):
            output.append(part)
            continue
        rule = part["rule"]
        if rule["source"] == "profile":
            attributes = profile.attributes
        elif rule["source"] == "journey":
            attributes = journey.attributes if journey else {}
        else:
            attributes = journey.entry_event_id.payload if journey else {}
        match = matches_attribute(attributes, rule) != rule["negate"]
        output.append(part["yes" if match else "no"])
    return "".join(output)


class Brand(models.Model):
    _name = "oducustomer.design.brand"
    _description = "Email brand style"
    _order = "name, id"

    name = fields.Char(required=True)
    accent = fields.Char(string="Button color", required=True, default="#195d56")
    button_text = fields.Char(string="Button text", required=True, default="#ffffff")
    background = fields.Char(string="Background", required=True, default="#f1f5f5")
    ink = fields.Char(string="Text color", required=True, default="#183330")
    font = fields.Selection(
        [("Arial", "Arial"), ("Georgia", "Georgia"), ("Verdana", "Verdana")],
        required=True, default="Arial",
    )
    width = fields.Integer(string="Content width (px)", required=True, default=600)

    @api.constrains("accent", "button_text", "background", "ink", "width")
    def _check_palette(self):
        for brand in self:
            if not all(COLOR.fullmatch(c or "") for c in (brand.accent, brand.button_text, brand.background, brand.ink)):
                raise ValidationError(self.env._("Use six hexadecimal digits after # for each brand color."))
            if not 360 <= brand.width <= 800:
                raise ValidationError(self.env._("Choose a message width between 360 and 800 pixels."))

    def _wrap(self, parts):
        if not self:
            return parts
        start = (
            f'<div style="background-color:{self.background};padding:16px;font-family:{self.font};color:{self.ink}">'
            f'<div style="margin:0 auto;max-width:{self.width}px;background-color:#ffffff;padding:20px;'
            'overflow-wrap:anywhere;line-height:1.55">'
        )
        return [start, *parts, "</div></div>"]


class DesignBlock(models.Model):
    _inherit = "oducustomer.design.block"

    kind = fields.Selection([
        ("html", "Text"), ("image", "Image"), ("button", "Button"), ("columns", "Two columns"),
        ("divider", "Divider"), ("product", "Product"), ("order", "Order table"),
        ("logo", "Logo"), ("signature", "Signature"), ("recommendations", "Recommendations"),
    ], string="Component", default="html", required=True)
    body = fields.Html(required=False)
    right_body = fields.Html(string="Right column", sanitize=True)
    caption = fields.Char(string="Label or alternative text")
    image_url = fields.Char(string="Image URL")
    link_url = fields.Char(string="Destination URL")
    price = fields.Char(string="Price or detail")
    data_key = fields.Char(string="List attribute")
    data_source = fields.Selection(
        [("profile", "Contact"), ("journey", "Journey"), ("event", "Trigger event")],
        string="Recommendations from", required=True, default="profile",
    )
    translation_ids = fields.One2many("oducustomer.design.translation", "block_id", copy=True)

    @api.constrains("kind", "body", "right_body", "caption", "image_url", "link_url", "data_key")
    def _check_component(self):
        for block in self:
            kind = block.kind
            if kind in ("html", "signature", "columns") and not block.body:
                raise ValidationError(self.env._("Enter the block content."))
            if kind == "columns" and not block.right_body:
                raise ValidationError(self.env._("Enter the content of both columns."))
            if kind in ("image", "logo", "button", "product") and not (block.caption or "").strip():
                raise ValidationError(self.env._("Provide a label or alternative text for this block."))
            if kind in ("image", "logo") and not block.image_url:
                raise ValidationError(self.env._("Provide a public HTTPS image URL."))
            if kind == "button" and not block.link_url:
                raise ValidationError(self.env._("Enter the button destination."))
            if any(value and not _valid_url(value) for value in (block.image_url, block.link_url)):
                raise ValidationError(self.env._("Use a fixed HTTPS URL without credentials or placeholders."))
            if kind in ("order", "recommendations") and not KEY.fullmatch(block.data_key or ""):
                raise ValidationError(self.env._("Use a list attribute containing letters, digits, underscores or hyphens."))

    def _localized(self, code):
        variants = {language_code(row.code): row.replacement_id for row in self.translation_ids if row.replacement_id}
        return variants.get(_language_match(code, variants, None), self)

    def _component_html(self, brand):
        if not self:
            return ""
        if self.kind in ("html", "signature"):
            return str(self.body or "")
        if self.kind == "divider":
            return '<hr style="border:0;border-top:1px solid #d5dddd;margin:20px 0">'
        if self.kind == "columns":
            return ('<table role="presentation" width="100%" style="table-layout:fixed"><tr>'
                    f'<td width="50%" valign="top" style="padding-right:8px">{self.body or ""}</td>'
                    f'<td width="50%" valign="top" style="padding-left:8px">{self.right_body or ""}</td></tr></table>')
        if self.kind == "order":
            return "<p>{{journey.%s|order_lines}}</p>" % self.data_key
        if self.kind == "recommendations":
            return "<p>{{%s.%s|recommendations}}</p>" % (self.data_source, self.data_key)
        label = escape(self.caption or "")
        url = escape(self.link_url or "")
        if self.kind == "button":
            return (
                f'<p style="margin:20px 0"><a href="{url}" style="display:inline-block;padding:12px 20px;'
                f'border-radius:5px;text-decoration:none;background-color:{brand.accent or "#195d56"};'
                f'color:{brand.button_text or "#ffffff"};font-weight:bold">{label}</a></p>'
            )
        image = ""
        if self.image_url:
            width = 150 if self.kind == "logo" else (brand.width or 600)
            image = (f'<img src="{escape(self.image_url)}" alt="{label}" width="{width}" '
                     'style="max-width:100%;height:auto;display:block">')
        if self.kind == "product":
            image += f'<strong>{label}</strong>'
            if self.price:
                image += f'<br>{escape(self.price)}'
        if url:
            image = f'<a href="{url}">{image}</a>'
        return f'<div style="margin:12px 0">{image}</div>'


class BlockTranslation(models.Model):
    _name = "oducustomer.design.translation"
    _description = "Localized email component"
    _rec_name = "code"

    block_id = fields.Many2one("oducustomer.design.block", required=True, ondelete="cascade")
    code = fields.Char(string="Language code", required=True)
    replacement_id = fields.Many2one("oducustomer.design.block", string="Use block", required=True, ondelete="restrict")
    _unique_code = models.UniqueIndex("(block_id, lower(replace(btrim(code), '_', '-')))",
                                      "Each block can have one replacement per language.")

    @api.constrains("code", "block_id", "replacement_id")
    def _check_translation(self):
        for row in self:
            _check_language(row, row.code)
            if row.block_id == row.replacement_id:
                raise ValidationError(self.env._("Select a different block for the translation."))


class TemplateLanguage(models.Model):
    _name = "oducustomer.template.language"
    _description = "Email language variant"
    _rec_name = "code"
    _order = "code, id"

    template_id = fields.Many2one("oducustomer.template", required=True, ondelete="cascade")
    code = fields.Char(string="Language code", required=True)
    subject = fields.Char()
    body = fields.Html(sanitize=True)
    _unique_code = models.UniqueIndex("(template_id, lower(replace(btrim(code), '_', '-')))",
                                      "Choose each template language only once.")

    @api.constrains("code", "template_id")
    def _check_language(self):
        for row in self:
            _check_language(row, row.code)
            if language_code(row.code) == language_code(row.template_id.default_language):
                raise ValidationError(self.env._("Edit the default language on the Message tab."))


class Placement(models.Model):
    _inherit = "oducustomer.template.block"

    condition_source = fields.Selection([
        ("always", "Everyone"), ("profile", "Contact attribute"),
        ("event", "Trigger event property"), ("journey", "Journey attribute"),
    ], required=True, default="always", string="Show to")
    key = fields.Char(string="Attribute or property")
    comparison = fields.Selection(ATTRIBUTE_COMPARISONS, required=True, default="eq")
    value = fields.Char()
    upper_value = fields.Char(string="Upper bound")
    negate = fields.Boolean(string="Reverse match")
    fallback_block_id = fields.Many2one("oducustomer.design.block", string="Otherwise show", ondelete="restrict")

    @api.constrains("condition_source", "key", "comparison", "value", "upper_value")
    def _check_rule(self):
        for line in self:
            line._rule()

    def _rule(self):
        if self.condition_source == "always":
            return None
        if not (self.key or "").strip():
            raise ValidationError(self.env._("Enter a condition attribute or property."))
        return dict(source=self.condition_source, key=self.key.strip(), negate=self.negate, **freeze_comparison(self))


# Computed dependencies include changes to a localized replacement or to a hidden branch.
_COMPONENT_FIELDS = ("kind", "body", "right_body", "caption", "link_url", "image_url", "price", "data_key", "data_source")
_STUDIO_DEPENDS = (
    "subject", "body", "default_language", "language_attribute",
    "language_ids.code", "language_ids.subject", "language_ids.body",
    "brand_id.accent", "brand_id.button_text", "brand_id.background", "brand_id.ink", "brand_id.font", "brand_id.width",
    "block_ids.placement", "block_ids.sequence", "block_ids.condition_source", "block_ids.key",
    "block_ids.comparison", "block_ids.value", "block_ids.upper_value", "block_ids.negate",
    *(f"block_ids.{block}.{field}" for block in ("block_id", "fallback_block_id")
      for field in (*_COMPONENT_FIELDS, "translation_ids.code",
                    *(f"translation_ids.replacement_id.{field}" for field in _COMPONENT_FIELDS))),
)


class Template(models.Model):
    _inherit = "oducustomer.template"

    brand_id = fields.Many2one("oducustomer.design.brand", string="Brand", ondelete="restrict")
    default_language = fields.Char(default="en", required=True)
    language_attribute = fields.Char(string="Language attribute", default="locale", required=True)
    language_ids = fields.One2many("oducustomer.template.language", "template_id", string="Language versions", copy=True)
    preview_language = fields.Char(string="Preview language", copy=False)
    resolved_language = fields.Char(string="Selected language", compute="_preview")
    studio_snapshot = fields.Json(compute="_compute_studio")
    language_results = fields.Json(compute="_language_results")

    @api.constrains("default_language", "language_attribute")
    def _check_default_language(self):
        for template in self:
            _check_language(template, template.default_language)
            if not KEY.fullmatch(template.language_attribute or ""):
                raise ValidationError(self.env._("Enter a valid contact attribute for language selection."))
            template.language_ids._check_language()

    @api.depends(*_STUDIO_DEPENDS)
    def _compute_studio(self):
        for template in self:
            template.studio_snapshot = template._email_snapshot(preview=True)

    def _email_snapshot(self, *, preview=False):
        self.ensure_one()
        default = language_code(self.default_language) or "en"
        variants = {default: self}
        variants.update({language_code(row.code): row for row in self.language_ids if row.code})
        lines = []
        for line in self.block_ids.sorted("sequence"):
            if not line.block_id:
                continue
            try:
                rule = line._rule()
            except ValidationError:
                if preview:
                    continue
                raise
            lines.append((line, rule))
        versions = {}
        for code, variant in variants.items():
            sides = {"before": [], "after": []}
            for line, rule in lines:
                content = line.block_id._localized(code)._component_html(self.brand_id)
                if rule:
                    content = dict(rule=rule, yes=content,
                                   no=line.fallback_block_id._localized(code)._component_html(self.brand_id))
                sides[line.placement or "after"].append(content)
            parts = self.brand_id._wrap([*sides["before"], str(variant.body or self.body or ""), *sides["after"]])
            version = {"subject": variant.subject or self.subject or ""}
            if all(isinstance(part, str) for part in parts):
                version["body"] = "".join(parts)
            else:
                version["parts"] = parts
            versions[code] = version
        primary = versions[default]
        result = dict(subject=primary["subject"], email_language=default, design_template_id=self._origin.id or False)
        if "parts" in primary or len(versions) > 1:
            result.update(versions=versions, language_attribute=self.language_attribute)
        result["body"] = primary.get("body") or "".join(
            part for part in primary.get("parts", []) if isinstance(part, str)
        )
        return result

    @api.model
    def _select_email(self, snapshot, profile, journey=None, language=None):
        code = snapshot.get("email_language", False)
        version = snapshot
        if versions := snapshot.get("versions"):
            attrs = profile.attributes if isinstance(profile.attributes, dict) else {}
            requested = language or attrs.get(snapshot["language_attribute"])
            code = _language_match(requested, versions, code)
            version = versions[code]
        body = _assemble(version["parts"], profile, journey) if "parts" in version else version["body"]
        return dict(subject=version["subject"], body=body, email_language=code,
                    design_template_id=snapshot.get("design_template_id", False))

    @api.model
    def _catalog_body(self, snapshot):
        """Collect every possible href for link pickers. This HTML is never sent."""
        if not snapshot.get("versions"):
            return snapshot["body"]
        output = []
        for version in snapshot["versions"].values():
            if "body" in version:
                output.append(version["body"])
            else:
                output.extend(p if isinstance(p, str) else p["yes"] + p["no"] for p in version["parts"])
        return "".join(output)

    def _composed_body(self):
        return self._catalog_body(self.studio_snapshot)

    @api.model
    def _render_snapshot(self, snapshot, profile, journey=None, language=None, annotate=None):
        selected = self._select_email(snapshot, profile, journey, language)
        subject, body = selected["subject"], selected["body"]
        if annotate:
            body = annotate(body)
        values = (journey or self.env["oducustomer.journey"])._email_template_values(subject, body, profile=profile)
        if not journey:
            values["preview_without_journey"] = True
        if snapshot.get("versions"):
            values["message_language"] = selected["email_language"]
        return (*render_email(subject, body, profile.name or "", values), selected["email_language"])

    @api.depends("studio_snapshot", "preview_language", "preview_profile_id.name", "preview_profile_id.attributes",
                 "preview_journey_id.attributes", "preview_journey_id.entry_event_id.payload")
    def _preview(self):
        for template in self:
            template.preview_subject, template.preview_body, template.resolved_language = template._render_snapshot(
                template.studio_snapshot, template.preview_profile_id, template.preview_journey_id, template.preview_language,
            )

    def _language_results(self):
        delivery = self.env["oducustomer.delivery"]
        totals = {}
        for metric in ("accepted", "open", "click"):
            domain = [("design_template_id", "in", self.ids), ("state", "=", "accepted")]
            if metric != "accepted":
                domain.append(("tracker_ids", "any", [("kind", "=", metric), ("hits", ">", 0)]))
            for template, language, count in delivery._read_group(domain, ["design_template_id", "email_language"], ["__count"]):
                totals.setdefault(template.id, {}).setdefault(language, {})[metric] = count
        for template in self:
            template.language_results = totals.get(template.id, {})

    def action_language_deliveries(self):
        self.ensure_one()
        self.check_access("read")
        return dict(type="ir.actions.act_window", name=self.env._("Deliveries by language"),
                    res_model="oducustomer.delivery", views=[(False, "list"), (False, "form")],
                    domain=[("design_template_id", "=", self.id)], context={"group_by": ["email_language", "state"]})


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    design_template_id = fields.Many2one("oducustomer.template", string="Email template", readonly=True,
                                         index="btree_not_null", ondelete="set null", copy=False)
    email_language = fields.Char(string="Message language", readonly=True, copy=False)

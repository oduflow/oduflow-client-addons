"""Static checks over exactly the content published for each language and path."""

from html import escape
from html.parser import HTMLParser
import re
from urllib.parse import unquote, urlsplit

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .tracking import _email_parts, _tag_url, _trackable
from .design_studio import language_code
from .deploy.oducustomer_service.personalization import (
    CURRENCY_CODES,
    EMAIL_TOKEN,
    ORDER_LINES_TOKEN,
    RECOMMENDATIONS_TOKEN,
    is_synthetic_recipient,
)

SNIPPET = re.compile(r"\{\{snippet\.([a-zA-Z0-9_-]+)\}\}")
EXPRESSIONS = re.compile(r"\{\{[^{}]*\}\}|\{\{|\}\}|\{%|%\}")


class Snippet(models.Model):
    _name = "oducustomer.snippet"
    _description = "Reusable email text"
    _order = "name"

    name = fields.Char(string="Snippet key", required=True)
    content = fields.Text(required=True, string="Reusable text")
    token = fields.Char(compute="_token", string="Insert in template")
    _unique_name = models.Constraint("UNIQUE(name)", "Choose another snippet key.")

    @api.depends("name")
    def _token(self):
        for row in self:
            row.token = "{{snippet.%s}}" % row.name if row.name else False

    @api.constrains("name", "content")
    def _validate_snippet(self):
        for row in self:
            if (
                not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", row.name)
                or not row.content.strip()
            ):
                raise ValidationError(
                    self.env._(
                        "Enter text and a key using letters, digits, underscores or hyphens."
                    )
                )
            if SNIPPET.search(row.content):
                raise ValidationError(
                    self.env._("A snippet cannot include another snippet.")
                )

    def _invalidate_drafts(self):
        self.env["oducustomer.template"].invalidate_model(
            [
                "studio_snapshot",
                "email_review",
                "preview_subject",
                "preview_body",
                "resolved_language",
            ]
        )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._invalidate_drafts()
        return records

    def write(self, vals):
        result = super().write(vals)
        self._invalidate_drafts()
        return result

    def unlink(self):
        result = super().unlink()
        self._invalidate_drafts()
        return result


def _safe_destination(value, image):
    if not value or any(c.isspace() or ord(c) < 32 or c in "\\{}" for c in value):
        return False
    if not image and (
        value.startswith("#") or re.fullmatch(r"(?:mailto|tel):.+", value, re.I)
    ):
        return True
    try:
        parts = urlsplit(value)
        _ = parts.port
        return (
            parts.scheme in ("https", "http")
            and bool(parts.hostname)
            and parts.username is None
        )
    except ValueError:
        return False


class _Review(HTMLParser):
    def __init__(self, translate):
        super().__init__()
        self._ = translate
        self.issues = {}
        self.refs = set()
        self.variables = set()
        self.links = self.images = 0
        self.language = ""
        self.location = ""
        self.anchor = None

    def issue(self, message, value="", *, error=False):
        key = (self.language, self.location, message, str(value)[:150])
        self.issues[key] = dict(
            language=self.language,
            location=self.location,
            message=message,
            value=key[-1],
            error=error,
        )

    def check_text(self, text, *, subject=False):
        for expression in EXPRESSIONS.finditer(text):
            value = expression[0]
            match = EMAIL_TOKEN.fullmatch(value)
            if match:
                self.variables.add((match[1], match[2]))
                if match[4] and match[4].upper() not in CURRENCY_CODES:
                    self.issue(self._("Unknown currency code."), value, error=True)
                if match[1]:
                    self.refs.add((self.language, self.location, match[1], match[2]))
            elif ORDER_LINES_TOKEN.fullmatch(value) or RECOMMENDATIONS_TOKEN.fullmatch(
                value
            ):
                self.variables.add(tuple(value[2:-2].split("|")[0].split(".", 1)))
                if subject or text.strip() != value:
                    self.issue(
                        self._(
                            "Place a table token on a line of its own in the message."
                        ),
                        value,
                        error=True,
                    )
            elif SNIPPET.fullmatch(value):
                self.issue(self._("Snippet not found."), value, error=True)
            else:
                self.issue(
                    self._("Unknown or incomplete personalization token."),
                    value,
                    error=True,
                )

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        for key, value in attrs:
            if value and EXPRESSIONS.search(unquote(value)):
                self.issue(
                    self._(
                        "Place personalized values in the text, outside HTML attributes."
                    ),
                    key,
                    error=True,
                )
        if tag not in ("img", "a"):
            return
        image = tag == "img"
        if not image and "href" not in values and ("id" in values or "name" in values):
            return
        url = values.get("src" if image else "href") or ""
        if not _safe_destination(url, image):
            self.issue(
                self._("Check the image address.")
                if image
                else self._("Check the link destination."),
                url,
                error=True,
            )
        elif url.lower().startswith("http:"):
            self.issue(self._("Prefer an HTTPS address."), url)
        if image:
            self.images += 1
            if "alt" not in values:
                self.issue(
                    self._("Add alternative text or mark the image as decorative."), url
                )
            if values.get("alt"):
                self.anchor = None
        else:
            self.links += 1
            self.anchor = None if values.get("aria-label") else url

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor is not None:
            self.issue(self._("Give this link an accessible label."), self.anchor)
            self.anchor = None

    def handle_data(self, data):
        if self.cdata_elem:
            return
        if data.strip():
            self.anchor = None
        self.check_text(data)

    def fragment(self, content):
        self.reset()
        self.anchor = None
        self.feed(content)
        self.close()


def _pieces(version):
    for part in version.get("parts", [version.get("body", "")]):
        if isinstance(part, str):
            yield part
        else:
            yield part["yes"]
            yield part["no"]


def _variants(snapshot):
    return snapshot.get("versions") or {snapshot["email_language"]: snapshot}


class TemplateLanguage(models.Model):
    _inherit = "oducustomer.template.language"

    preheader = fields.Char(string="Inbox preview text")


class Template(models.Model):
    _inherit = "oducustomer.template"

    preheader = fields.Char(string="Inbox preview text")
    from_name = fields.Char(string="Sender name")
    from_address = fields.Char(string="From address")
    reply_address = fields.Char(string="Reply-To")
    include_plain = fields.Boolean(string="Include a plain-text alternative")
    tag_links = fields.Boolean(string="Add UTM parameters")
    utm_source = fields.Char(default="oducustomer", string="UTM source")
    utm_medium = fields.Char(default="email", string="UTM medium")
    utm_campaign = fields.Char(string="UTM campaign")
    utm_content = fields.Char(string="UTM content")
    utm_term = fields.Char(string="UTM term")
    direct_urls = fields.Text(string="Direct links")
    link_preview = fields.Text(compute="_link_preview", string="Final destinations")
    review_languages = fields.Char(string="Expected languages")
    email_review = fields.Json(compute="_compute_review")

    @api.depends(
        "studio_snapshot",
        "review_languages",
        "preview_profile_id.attributes",
        "preview_journey_id.attributes",
        "preview_journey_id.entry_event_id.payload",
    )
    def _compute_review(self):
        for template in self:
            template.email_review = template._review_snapshot(
                template.studio_snapshot, sample=True
            )

    def _review_snapshot(self, snapshot, *, sample=False):
        self.ensure_one()
        qa = _Review(self.env._)
        versions = _variants(snapshot)
        for lang in filter(
            None, map(language_code, (self.review_languages or "").split(","))
        ):
            if lang not in versions:
                qa.issue(
                    self.env._(
                        "Translation missing. The default language will be used."
                    ),
                    lang,
                )
        for item in self.language_ids:
            if not item.subject or not item.body:
                qa.issue(
                    self.env._("This version uses some default content."), item.code
                )
        rules = snapshot.get("link_rules", {})
        if "tags" in rules and not rules["tags"].get("utm_campaign"):
            qa.issue(self.env._("Enter a UTM campaign name."), error=True)
        for tag in rules.get("tags", {}).values():
            if len(tag) > 200 or EXPRESSIONS.search(tag):
                qa.issue(
                    self.env._("Use static UTM values up to 200 characters."),
                    tag,
                    error=True,
                )
        for url in rules.get("direct", []):
            if not _trackable(url) or not _safe_destination(url, False):
                qa.issue(
                    self.env._("Enter one full HTTP or HTTPS address per line."),
                    url,
                    error=True,
                )
        options = snapshot.get("mail_options", {})
        for key in ("from_address", "reply_address"):
            if options.get(key) and (
                not is_synthetic_recipient(options[key])
                or re.search(r"^\.|\.\.|\.@|[@.]-|-(?:\.|$)", options[key])
            ):
                qa.issue(
                    self.env._("Use one address under example.test."),
                    options[key],
                    error=True,
                )
        sender = options.get("from_name", "")
        if sender and (len(sender) > 160 or any(ord(c) < 32 for c in sender)):
            qa.issue(
                self.env._("Use a single sender name of at most 160 characters."),
                error=True,
            )
        for lang, version in versions.items():
            qa.language = lang
            qa.location = self.env._("Subject")
            subject = version["subject"]
            if not subject.strip() or any(ord(c) < 32 for c in subject):
                qa.issue(
                    self.env._("Enter a nonempty single-line subject."), error=True
                )
            if len(subject) > 80:
                qa.issue(self.env._("A long subject may be truncated in the inbox."))
            qa.check_text(subject, subject=True)
            qa.location = self.env._("Message")
            size = 0
            for part in _pieces(version):
                size += len(part.encode())
                qa.fragment(part)
            if size > 100 * 1024:
                qa.issue(
                    self.env._("Large email content may be clipped."),
                    "%d KB" % (size // 1024),
                )
        if sample:
            sources = {
                "profile": self.preview_profile_id.attributes,
                "journey": self.preview_journey_id.attributes,
                "event": self.preview_journey_id.entry_event_id.payload,
            }
            keys = {key for _, _, scope, key in qa.refs if scope == "profile"}
            known = set()
            if keys:
                known = set(
                    self.env["oducustomer.data.index"]
                    .search(
                        [
                            ("kind", "=", "attribute"),
                            ("name", "in", list(keys)),
                            ("observations", ">", 0),
                        ]
                    )
                    .mapped("name")
                )
            for lang, location, scope, key in sorted(qa.refs):
                qa.language, qa.location = lang, location
                value = sources.get("journey" if scope == "data" else scope)
                if isinstance(value, dict) and value.get(key) is not None:
                    continue
                if scope == "profile" and key not in known:
                    qa.issue(
                        self.env._("Contact attribute not observed in Data Index."), key
                    )
                elif (
                    self.preview_profile_id
                    if scope == "profile"
                    else self.preview_journey_id
                ):
                    qa.issue(
                        self.env._("Value missing in the preview sample."),
                        f"{scope}.{key}",
                    )
        issues = sorted(qa.issues.values(), key=lambda issue: not issue["error"])
        return dict(
            issues=issues,
            errors=sum(i["error"] for i in issues),
            links=qa.links,
            images=qa.images,
            languages=len(versions),
            variables=len(qa.variables),
        )

    def _tracking_parts(self, snapshot=None):
        snapshot = snapshot or self.studio_snapshot
        return _email_parts(
            self._catalog_body(snapshot),
            {"open": False, "click": True},
            snapshot.get("link_rules"),
        )

    @api.depends("studio_snapshot")
    def _link_preview(self):
        for t in self:
            rules = t.studio_snapshot.get("link_rules", {})
            urls = _email_parts(t._composed_body(), {"open": False, "click": True})
            t.link_preview = "\n".join(
                dict.fromkeys(
                    _tag_url(p[1], rules) for p in urls if isinstance(p, tuple)
                )
            )

    @api.depends(
        "tag_links",
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_content",
        "utm_term",
        "direct_urls",
        "preheader",
        "language_ids.preheader",
        "from_name",
        "from_address",
        "reply_address",
        "include_plain",
    )
    def _compute_studio(self):
        super()._compute_studio()

    def _email_snapshot(self, *, preview=False):
        snapshot = super()._email_snapshot(preview=preview)
        versions = _variants(snapshot)
        options = {
            k: self[k].strip() if isinstance(self[k], str) else self[k]
            for k in ("from_name", "from_address", "reply_address", "include_plain")
            if self[k]
        }
        rules = {}
        if self.tag_links:
            rules["tags"] = {
                key: self[key].strip()
                for key in (
                    "utm_source",
                    "utm_medium",
                    "utm_campaign",
                    "utm_content",
                    "utm_term",
                )
                if (self[key] or "").strip()
            }
        if self.direct_urls:
            rules["direct"] = list(
                dict.fromkeys(
                    url.strip() for url in self.direct_urls.splitlines() if url.strip()
                )
            )
        if rules:
            snapshot["link_rules"] = rules
        if options:
            snapshot["mail_options"] = options
        preheaders = {
            language_code(line.code): line.preheader for line in self.language_ids
        }
        for lang, version in versions.items():
            if header := preheaders.get(lang) or self.preheader:
                prefix = (
                    '<div style="display:none;max-height:0;overflow:hidden;mso-hide:all">'
                    + escape(header)
                    + "</div>"
                )
                if "parts" in version:
                    version["parts"].insert(0, prefix)
                else:
                    version["body"] = prefix + version["body"]
        keys = set()
        for version in versions.values():
            for content in (version["subject"], *_pieces(version)):
                keys.update(SNIPPET.findall(content))
        if keys:
            snippets = {
                s.name: s.content
                for s in self.env["oducustomer.snippet"].search(
                    [("name", "in", list(keys))]
                )
            }

            def expand(text, html=True):
                def replacement(match):
                    content = snippets.get(match[1])
                    if not content:
                        return match[0]
                    return escape(content) if html else content

                return SNIPPET.sub(replacement, text)

            for version in versions.values():
                version["subject"] = expand(version["subject"], html=False)
                if "parts" in version:
                    for idx, part in enumerate(version["parts"]):
                        if isinstance(part, str):
                            version["parts"][idx] = expand(part)
                        else:
                            for field in ("yes", "no"):
                                part[field] = expand(part[field])
                else:
                    version["body"] = expand(version["body"])
        if "versions" in snapshot:
            default = versions[snapshot["email_language"]]
            snapshot["subject"] = default["subject"]
            snapshot["body"] = default.get("body") or "".join(
                p for p in default.get("parts", []) if isinstance(p, str)
            )
        if not preview:
            report = self._review_snapshot(snapshot)
            if report["errors"]:
                issue = report["issues"][0]
                raise ValidationError(
                    self.env._(
                        "Review %(name)s (%(language)s). %(message)s %(value)s",
                        name=self.name,
                        language=issue["language"] or self.default_language,
                        message=issue["message"],
                        value=issue["value"],
                    )
                )
        return snapshot


class Delivery(models.Model):
    _inherit = "oducustomer.delivery"

    def _email_variant(self):
        step = self._published_step()
        if self.arm_id and self.arm_id.id == step.get("experiment", {}).get("b"):
            step = step["experiment"]
        return step

    def _email_personalization(self):
        payload = super()._email_personalization()
        if options := self._email_variant().get("mail_options"):
            payload["mail_options"] = options
        return payload

"""Subject and HTML personalization shared by Odoo preview and SMTP delivery."""

import html
import re
from decimal import Decimal, DecimalException
from html.parser import HTMLParser

from babel import Locale, UnknownLocaleError
from babel.numbers import format_currency, list_currencies


EMAIL_TOKEN = re.compile(
    r"\{\{(?:name|(event|journey)\.([a-zA-Z0-9_-]+)(?:\|(money)(?::([A-Za-z]{3}))?)?)\}\}"
)
CURRENCY_CODES = list_currencies() - {"XXX", "XTS"}


def money_text(amount, currency, locale):
    if not isinstance(currency, str) or currency.upper() not in CURRENCY_CODES:
        return ""
    if not isinstance(amount, str) or len(amount) > 64:
        return ""
    try:
        number = Decimal(amount)
        if not number.is_finite() or abs(number.adjusted()) > 100:
            return ""
        try:
            language = Locale.parse(locale.replace("-", "_")) if locale and isinstance(locale, str) else None
        except (ValueError, UnknownLocaleError):
            language = None
        return format_currency(number, currency.upper(), locale=language or "en_US")
    except DecimalException:
        return ""


class PersonalizedBody(HTMLParser):
    """Expand scoped values in text nodes while retaining the template markup."""

    def __init__(self, source, resolve, name):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.resolve = resolve
        self.name = html.escape(name)
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]
        self.parts = []
        self.end = 0

    def handle_data(self, data):
        if self.cdata_elem or not ("{{event." in data or "{{journey." in data):
            return
        line, column = self.getpos()
        start = self.lines[line - 1] + column
        self.parts.append(self.source[self.end : start].replace("{{name}}", self.name))
        self.parts.append(
            EMAIL_TOKEN.sub(
                lambda match: html.escape(self.resolve(match)),
                data,
            )
        )
        self.end = start + len(data)

    def render(self):
        self.feed(self.source)
        self.close()
        self.parts.append(self.source[self.end :].replace("{{name}}", self.name))
        return "".join(self.parts)


def render_email(subject, body, name, values):
    """Render a template once and return the subject and HTML before transport links."""
    def resolve(match):
        namespace, key, money, currency = match.groups()
        if namespace is None:
            return name
        if namespace == "event" and "event_values" not in values:
            # Historical templates keep event tokens literal outside event enrollments.
            return match[0]
        source = values.get(f"{namespace}_values", {})
        value = source.get(key, "")
        if money:
            return money_text(value, currency or source.get(f"{key}_currency"), values.get("money_locale"))
        return value

    rendered_subject = EMAIL_TOKEN.sub(
        lambda match: " ".join(resolve(match).splitlines()), subject
    )
    if "{{journey." in body or ("event_values" in values and "{{event." in body):
        content = PersonalizedBody(body, resolve, name).render()
    else:
        content = body.replace("{{name}}", html.escape(name))
    return rendered_subject, content

"""Subject and HTML personalization shared by Odoo preview and SMTP delivery."""

import html
import re
from decimal import Decimal, DecimalException
from html.parser import HTMLParser

from babel import Locale, UnknownLocaleError
from babel.numbers import format_currency, format_decimal, list_currencies


EMAIL_TOKEN = re.compile(
    r"\{\{(?:name|(event|journey|profile|data)\.([a-zA-Z0-9_-]+)(?:\|(money)(?::([A-Za-z]{3}))?)?)\}\}"
)
ORDER_LINES_TOKEN = re.compile(r"\{\{journey\.([a-zA-Z0-9_-]+)\|order_lines\}\}")
RECOMMENDATIONS_TOKEN = re.compile(r"\{\{(profile|journey|event)\.([a-zA-Z0-9_-]+)\|recommendations\}\}")
ORDER_ITEM_FIELDS = ("product", "quantity", "unit_price", "line_total")
CURRENCY_CODES = list_currencies() - {"XXX", "XTS"}
MAX_REPORT_BYTES = 2 * 1024 * 1024


def valid_report_pdf(content):
    """Bound the same binary at both ends of the private worker RPC."""
    return (
        isinstance(content, bytes)
        and len(content) <= MAX_REPORT_BYTES
        and content.startswith(b"%PDF-")
        and content.rstrip().endswith(b"%%EOF")
    )


def email_locale(locale):
    if isinstance(locale, Locale):
        return locale
    try:
        if isinstance(locale, str) and locale:
            return Locale.parse(locale.replace("-", "_"))
    except (ValueError, UnknownLocaleError):
        pass
    return Locale.parse("en_US")


def money_text(amount, currency, locale):
    if not isinstance(currency, str) or currency.upper() not in CURRENCY_CODES:
        return ""
    if not isinstance(amount, str) or len(amount) > 64:
        return ""
    try:
        number = Decimal(amount)
        if not number.is_finite() or abs(number.adjusted()) > 100:
            return ""
        return format_currency(number, currency.upper(), locale=email_locale(locale))
    except DecimalException:
        return ""


def order_items_table(items, currency, locale, language_code=None):
    if not items:
        return ""
    language = email_locale(locale)
    headings = {
        "ru": ("Товар", "Количество", "Цена за единицу", "Сумма строки"),
        "pl": ("Produkt", "Ilość", "Cena jednostkowa", "Wartość pozycji"),
    }.get(email_locale(language_code or language).language, ("Product", "Quantity", "Unit price", "Line total"))
    cells = []
    for item in items:
        product = item.get("product")
        if not isinstance(product, str) or not product.strip():
            continue
        qty = item.get("quantity")
        quantity = ""
        if isinstance(qty, (float, int)) and not isinstance(qty, bool):
            try:
                number = Decimal(str(qty))
                if number.is_finite():
                    quantity = format_decimal(number, locale=language, decimal_quantization=False)
            except DecimalException:
                pass
        values = (product, quantity, money_text(str(item.get("unit_price")), currency, language),
                  money_text(str(item.get("line_total")), currency, language))
        cells.append("<tr>" + "".join(
            f'<td align="{align}" style="padding:6px;border-bottom:1px solid #ddd">{html.escape(value)}</td>'
            for align, value in zip(("left", "right", "right", "right"), values)
        ) + "</tr>")
    if not cells:
        return ""
    headers = "".join(
        f'<th scope="col" align="{align}" style="padding:6px">{label}</th>'
        for align, label in zip(("left", "right", "right", "right"), headings)
    )
    return ('<table width="100%" style="border-collapse:collapse"><thead><tr>' + headers
            + "</tr></thead><tbody>" + "".join(cells) + "</tbody></table>")


def recommendation_table(items):
    rows = []
    for item in items[:12]:
        product = item.get("product")
        if not isinstance(product, str) or not product.strip():
            continue
        price = html.escape(str(item.get("price", "")))
        rows.append(
            f'<tr><td style="padding:8px">{html.escape(product)}</td>'
            f'<td align="right" style="padding:8px">{price}</td></tr>'
        )
    return '<table width="100%" role="presentation">' + "".join(rows) + "</table>" if rows else ""


class PersonalizedBody(HTMLParser):
    """Expand scoped values in text nodes while retaining the template markup."""

    def __init__(self, source, resolve, name, values):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.resolve = resolve
        self.values = values
        self.name = html.escape(name)
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]
        self.parts = []
        self.end = 0

    def handle_data(self, data):
        if self.cdata_elem or "{{" not in data:
            return
        line, column = self.getpos()
        start = self.lines[line - 1] + column
        end = start + len(data)
        marker = ORDER_LINES_TOKEN.fullmatch(data.strip())
        list_marker = RECOMMENDATIONS_TOKEN.fullmatch(data.strip())
        if marker or list_marker:
            # The HTML editor normally wraps a standalone line in a paragraph.
            # Replace its wrapper too: a table cannot be nested inside a paragraph.
            opening = self.get_starttag_text() or ""
            closing = re.match(r"</p\s*>", self.source[end:], re.I) if self.lasttag == "p" else None
            if closing and self.source.startswith(opening, start - len(opening)):
                start -= len(opening)
                end += closing.end()
            if marker:
                table = self.values.get("order_tables", {}).get(marker[1], {})
                replacement = order_items_table(table.get("items"), table.get("currency"),
                                                self.values.get("money_locale"), self.values.get("message_language"))
            else:
                key = f"{list_marker[1]}.{list_marker[2]}"
                replacement = recommendation_table(self.values.get("recommendations", {}).get(key, []))
        else:
            replacement = EMAIL_TOKEN.sub(lambda match: html.escape(self.resolve(match)), data)
        self.parts.append(self.source[self.end : start].replace("{{name}}", self.name))
        self.parts.append(replacement)
        self.end = end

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
        if namespace == "data":
            namespace = "journey"
        if namespace == "journey" and values.get("preview_without_journey"):
            return match[0]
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
    if any(token in body for token in ("{{journey.", "{{event.", "{{profile.", "{{data.")):
        content = PersonalizedBody(body, resolve, name, values).render()
    else:
        content = body.replace("{{name}}", html.escape(name))
    return rendered_subject, content


def is_synthetic_recipient(address):
    """Use the same Mailpit envelope restriction at admission and SMTP handoff."""
    return isinstance(address, str) and bool(
        re.fullmatch(r"[a-zA-Z0-9._+-]+@(?:[a-zA-Z0-9-]+\.)*example\.test", address.strip())
    )

"""Rendering edges that do not need a transport."""

import unittest

from babel import Locale

from personalization import (
    MAX_REPORT_BYTES,
    email_locale,
    is_synthetic_recipient,
    money_text,
    order_items_table,
    recommendation_table,
    render_email,
    valid_report_pdf,
)


class MoneyAndLocaleTest(unittest.TestCase):
    def test_amount_must_be_bounded_decimal_text(self):
        self.assertEqual(money_text("12.5", "usd", "en_US"), "$12.50")
        self.assertEqual(money_text("12.5", "EUR", Locale.parse("de_DE")), "12,50\xa0€")
        self.assertEqual(money_text("12345678901234567890.12", "USD", "en_US"), "$12,345,678,901,234,567,890.12")
        # "1e100" passes the exponent bound but is wider than Babel can quantize.
        for amount in (12.5, 12, None, True, "1" * 65, "", "twelve", "Infinity", "NaN", "1e101", "1e-101", "1e100"):
            self.assertEqual(money_text(amount, "USD", "en_US"), "", amount)
        for currency in (None, 978, "", "EURO", "XXX", "XTS"):
            self.assertEqual(money_text("1", currency, "en_US"), "", currency)

    def test_unknown_locale_falls_back_to_us_english(self):
        polish = Locale.parse("pl_PL")
        self.assertIs(email_locale(polish), polish)
        self.assertEqual(str(email_locale("pt-BR")), "pt_BR")
        for value in (None, "", "zz_ZZ", "not a locale", 5, ["pl"]):
            self.assertEqual(str(email_locale(value)), "en_US", value)

    def test_a_non_decimal_scalar_in_a_money_token_renders_empty(self):
        values = {"journey_values": {"total": 125, "total_currency": "EUR"}}
        subject, body = render_email("Total {{journey.total|money}}.", "<p>{{journey.total|money}}</p>", "Ada", values)
        self.assertEqual((subject, body), ("Total .", "<p></p>"))


class OrderTableTest(unittest.TestCase):
    def rows(self, items, **options):
        html = order_items_table(items, "EUR", "en_US", **options)
        return [row.split("</td>")[:-1] for row in html.split("<tbody>")[1].split("</tr>")[:-1]] if html else html

    def test_lines_without_a_product_are_left_out(self):
        items = [
            {"quantity": 1, "unit_price": 1, "line_total": 1},
            {"product": "   ", "quantity": 1},
            {"product": 5, "quantity": 1},
            {"product": "Kept", "quantity": 2, "unit_price": "3.5", "line_total": 7},
        ]
        (row,) = self.rows(items)
        self.assertEqual([cell.rsplit(">", 1)[1] for cell in row], ["Kept", "2", "€3.50", "€7.00"])
        self.assertEqual(order_items_table(items[:3], "EUR", "en_US"), "")
        self.assertEqual(order_items_table([], "EUR", "en_US"), "")
        self.assertEqual(order_items_table(None, "EUR", "en_US"), "")

    def test_quantity_is_shown_only_for_a_finite_number(self):
        def quantity(value):
            (row,) = self.rows([{"product": "Item", "quantity": value}])
            return row[1].rsplit(">", 1)[1]

        self.assertEqual(quantity(3), "3")
        self.assertEqual(quantity(0.125), "0.125")
        self.assertEqual(quantity(1234.5), "1,234.5")
        for value in ("3", None, True, [3], float("inf"), float("nan")):
            self.assertEqual(quantity(value), "", repr(value))
        # Babel cannot format a number wider than the decimal context precision.
        for value in (1e30, 10**40):
            self.assertEqual(quantity(value), "", repr(value))

    def test_headings_follow_the_message_language(self):
        item = [{"product": "Книга", "quantity": 1}]
        self.assertIn(">Товар</th>", order_items_table(item, "EUR", "ru_RU"))
        self.assertIn(">Produkt</th>", order_items_table(item, "EUR", "en_US", "pl"))
        self.assertIn(">Product</th>", order_items_table(item, "EUR", "ru_RU", "de"))
        self.assertIn("1,00\xa0€</td>", order_items_table([dict(item[0], unit_price=1)], "EUR", "ru_RU", "en"))


class BodyMarkersTest(unittest.TestCase):
    values = {
        "order_tables": {"lines": {"currency": "USD", "items": [{"product": "Book", "quantity": 1}]}},
        "recommendations": {"profile.picks": [{"price": "€1"}, {"product": " "}, {"product": "Pen"}]},
    }

    def body(self, template, **extra):
        return render_email("", template, "Ada & Co", dict(self.values, **extra))[1]

    def test_recommendations_skip_rows_without_a_product(self):
        self.assertEqual(recommendation_table(self.values["recommendations"]["profile.picks"]).count("<tr>"), 1)
        self.assertEqual(recommendation_table([{"price": "€1"}, {"product": ""}]), "")
        body = self.body("<p>{{profile.picks|recommendations}}</p>")
        self.assertTrue(body.startswith("<table"))
        self.assertIn(">Pen</td>", body)
        self.assertIn('<td align="right" style="padding:8px"></td>', body)

    def test_table_replaces_only_its_own_paragraph(self):
        marker = "{{journey.lines|order_lines}}"
        own = self.body(f"<div><p>{marker}</p></div>")
        self.assertTrue(own.startswith("<div><table"))
        self.assertTrue(own.endswith("</table></div>"))
        # Text or markup before the marker means the paragraph is not a bare wrapper.
        for template in (f"<p><b>Order</b>{marker}</p>", f"<p><!-- note -->{marker}</p>", f"<td>{marker}</td>"):
            body = self.body(template)
            self.assertTrue(body.startswith(template.split("{{")[0] + "<table"), body[:60])
            self.assertTrue(body.endswith("</table>" + template.split("}}")[1]), body[-30:])
        mixed = self.body(f"<p>Hello {{{{name}}}}</p><p>See {marker}</p>")
        self.assertEqual(mixed, f"<p>Hello Ada &amp; Co</p><p>See {marker}</p>")

    def test_script_and_style_text_is_not_personalized(self):
        template = "<style>p:after{content:'{{profile.city}}'}</style><p>{{profile.city}}</p>"
        self.assertEqual(
            self.body(template, profile_values={"city": "Łódź"}),
            "<style>p:after{content:'{{profile.city}}'}</style><p>Łódź</p>",
        )

    def test_preview_keeps_journey_tokens_literal(self):
        values = {"preview_without_journey": True, "journey_values": {"total": "5"}, "profile_values": {"city": "Rome"}}
        subject, body = render_email(
            "{{journey.total}} {{data.total|money:EUR}} {{profile.city}}",
            "<p>{{data.total}} / {{journey.total|money:EUR}} / {{profile.city}} / {{name}}</p>", "Ada", values,
        )
        self.assertEqual(subject, "{{journey.total}} {{data.total|money:EUR}} Rome")
        self.assertEqual(body, "<p>{{data.total}} / {{journey.total|money:EUR}} / Rome / Ada</p>")
        del values["preview_without_journey"]
        self.assertEqual(render_email("{{journey.total}} {{data.total|money:EUR}}", "", "Ada", values)[0], "5 €5.00")


class EnvelopeRulesTest(unittest.TestCase):
    def test_only_example_test_addresses_are_synthetic(self):
        for address in ("a@example.test", " A.b+c@Mail.Example.test ".lower(), "x@sub-1.example.test"):
            self.assertTrue(is_synthetic_recipient(address), address)
        for address in ("a@example.com", "a@example.test.org", "a@badexample.test", "a b@example.test",
                        "<a@example.test>", "a@example.test\nBcc: b@example.test", "", None, b"a@example.test"):
            self.assertFalse(is_synthetic_recipient(address), address)

    def test_report_must_be_a_bounded_pdf(self):
        self.assertTrue(valid_report_pdf(b"%PDF-1.7\n1 0 obj\n%%EOF\n"))
        padding = b"0" * (MAX_REPORT_BYTES - 13)
        self.assertTrue(valid_report_pdf(b"%PDF-1.7" + padding + b"%%EOF"))
        self.assertFalse(valid_report_pdf(b"%PDF-1.7" + padding + b"0%%EOF"))
        for content in (b"", b"PDF %%EOF", b"%PDF-1.7 truncated", "%PDF-1.7 %%EOF", bytearray(b"%PDF-1.7 %%EOF"), None):
            self.assertFalse(valid_report_pdf(content), content)


if __name__ == "__main__":
    unittest.main()

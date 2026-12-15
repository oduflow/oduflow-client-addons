"""No transport or external services required."""

from unittest import TestCase

from personalization import render_email


class StudioRenderingTest(TestCase):
    def test_scoped_tokens_are_one_pass_and_do_not_change_attributes(self):
        values = {
            "profile_values": {"city": "Port\r\n<town> {{name}}", "credit": "4.5"},
            "journey_values": {"reference": "Invoice & {{profile.city}}"},
        }
        subject, body = render_email(
            "{{profile.city}} · {{data.reference}}",
            '<a title="{{profile.city}}">{{profile.city}} · {{data.reference}} · {{profile.credit|money:EUR}}</a>',
            "Ada", values,
        )
        self.assertEqual(subject, "Port <town> {{name}} · Invoice & {{profile.city}}")
        self.assertEqual(body, '<a title="{{profile.city}}">Port\r\n&lt;town&gt; {{name}} · '
                               'Invoice &amp; {{profile.city}} · €4.50</a>')

    def test_recommendations_have_fixed_columns_and_a_limit(self):
        items = [dict(product="<tag> & {{name}}", price="€5", cost="private")] * 13
        values = {"recommendations": {"event.picks": items}}
        _, body = render_email("", "<p>{{event.picks|recommendations}}</p>", "Ada", values)
        self.assertEqual(body.count("<tr>"), 12)
        self.assertIn("&lt;tag&gt; &amp; {{name}}", body)
        self.assertNotIn("private", body)
        self.assertNotIn("<p>", body)
        self.assertEqual(render_email("", "<p>{{profile.picks|recommendations}}</p>", "Ada", values)[1], "")

    def test_order_headings_follow_message_and_currency_follows_profile(self):
        values = dict(message_language="pl", money_locale="en_US", order_tables={
            "lines": {"currency": "USD", "items": [{"product": "Book", "quantity": 1, "unit_price": 12}]},
        })
        _, body = render_email("", "<p>{{journey.lines|order_lines}}</p>", "", values)
        self.assertIn("Produkt", body)
        self.assertIn("$12.00", body)

from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

from ..deploy.oducustomer_service.personalization import render_email


@tagged("post_install", "-at_install")
class TestDesignStudio(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Ada", email="studio@example.test", external_id="studio-test", subscribed=True,
            attributes={"locale": "PL_pl", "level": "3", "city": "Gdańsk & <town>", "unused": "private"},
        ))
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Studio", profile_ids=[Command.link(cls.profile.id)],
        ))
        cls.brand = cls.env["oducustomer.design.brand"].create(dict(name="Workshop", accent="#144531"))
        cls.blocks = cls.env["oducustomer.design.block"]
        cls.pl, cls.other = cls.blocks.create([
            dict(name="PL", kind="button", caption="Kup", link_url="https://shop.example.test/pl"),
            dict(name="Other", kind="button", caption="Explore", link_url="https://shop.example.test/catalog"),
        ])
        cls.default = cls.blocks.create(dict(
            name="Offer", kind="button", caption="Buy", link_url="https://shop.example.test/en",
            translation_ids=[Command.create(dict(code="pl", replacement_id=cls.pl.id))],
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Studio", preview_profile_id=cls.profile.id, subject="Hello {{name}}", body="<p>Welcome</p>",
            brand_id=cls.brand.id,
            language_ids=[
                Command.create(dict(code="pl", subject="Dzień dobry {{name}}", body="<p>{{profile.city}}</p>")),
                Command.create(dict(code="pl-CA", subject="Kanada")),
                Command.create(dict(code="ru", body="<p>Добрый день</p>")),
            ],
            block_ids=[Command.create(dict(
                block_id=cls.default.id, condition_source="profile", key="level",
                comparison="gte", value="3", fallback_block_id=cls.other.id,
            ))],
        ))

    def campaign(self, **kw):
        campaign = self.env["oducustomer.campaign"].create(dict(
            name="Studio", segment_id=self.segment.id,
            step_ids=[Command.create(dict(kind="email", template_id=self.template.id, **kw))],
        ))
        campaign.action_schedule()
        return campaign

    def test_preview_fallback_and_replacement(self):
        template = self.template
        self.assertEqual(template.resolved_language, "pl")
        self.assertEqual(template.preview_subject, "Dzień dobry Ada")
        self.assertIn("Gdańsk &amp; &lt;town&gt;", template.preview_body)
        self.assertIn("Kup", template.preview_body)
        self.assertIn("#144531", template.preview_body)
        self.assertNotIn("Explore", template.preview_body)
        self.pl.caption = "Zamów"
        self.assertIn("Zamów", template.preview_body)
        template.preview_language = "pl_CA"
        self.assertEqual(template.preview_subject, "Kanada")
        self.assertIn("Welcome", template.preview_body)
        self.assertIn("Zamów", template.preview_body)
        template.preview_language = "ru"
        self.assertEqual(template.preview_subject, "Hello Ada")
        self.assertIn("Добрый день", template.preview_body)
        self.assertIn("Buy", template.preview_body)
        template.preview_language = False
        for value in ("de", 33, ["pl"], "pl--pl", None):
            self.profile.attributes = {"locale": value}
            self.assertEqual(template.resolved_language, "en")
            self.assertIn("Explore", template.preview_body)
            self.assertNotIn("Buy", template.preview_body)
        template.block_ids.negate = True
        self.assertIn("Buy", template.preview_body)
        template.language_attribute = "language"
        self.profile.attributes = {"language": "pl"}
        self.assertEqual(template.resolved_language, "pl")

    def test_publication_delivery_tracking_and_results(self):
        campaign = self.campaign()
        step = campaign.revision[0]
        self.assertIn("/catalog", self.template._catalog_body(step))
        self.assertIn("/pl", self.template._catalog_body(step))
        self.pl.caption = "Changed"
        self.brand.accent = "#000000"
        self.template.language_ids.filtered(lambda v: v.code == "pl").subject = "Updated"
        journey = campaign.journey_ids
        journey._advance(fields.Datetime.now())
        delivery = campaign.delivery_ids
        self.assertEqual(delivery.email_language, "pl")
        self.assertEqual(delivery.subject, "Dzień dobry {{name}}")
        self.assertIn("Kup", delivery.body)
        self.assertIn("#144531", delivery.body)
        self.assertNotIn("Changed", delivery.body)
        values = delivery._email_personalization()
        self.assertEqual(values["profile_values"], {"city": "Gdańsk & <town>"})
        config = type(self.env["oducustomer.service.config"])
        with patch.object(config, "_public_origin", return_value="https://tracking.example.test"):
            outgoing = delivery._outgoing_body()
        self.assertNotIn("shop.example.test", outgoing)
        link = delivery.tracker_ids.filtered(lambda row: row.kind == "click")
        self.assertEqual(link.destination, "https://shop.example.test/pl")
        link.hits = 4
        delivery.state = "accepted"
        self.assertEqual(self.template.language_results, {"pl": {"accepted": 1, "click": 1}})
        self.assertEqual(self.template.action_language_deliveries()["domain"], [("design_template_id", "=", self.template.id)])

    def test_language_override_and_sample_uses_original_inputs(self):
        template = self.template
        template.preview_language = "ru-RU"
        campaign = self.env["oducustomer.campaign"].browse(template.action_test()["res_id"])
        self.profile.attributes = {}
        campaign.journey_ids._advance(fields.Datetime.now())
        delivery = campaign.delivery_ids
        self.assertEqual(delivery.email_language, "ru")
        self.assertIn("Buy", delivery.body)
        self.assertNotIn("selected_email", delivery._email_personalization())
        self.assertNotIn("Explore", delivery.body)

    def test_scoped_lists_and_conditions(self):
        order, suggestions, bonus = self.blocks.create([
            dict(name="Order", kind="order", data_key="bill_lines"),
            dict(name="Products", kind="recommendations", data_key="suggestions", data_source="journey"),
            dict(name="Bonus", kind="signature", body="<p>{{data.reference}}</p>"),
        ])
        self.template.block_ids = [
            Command.create(dict(block_id=order.id, sequence=30)),
            Command.create(dict(block_id=suggestions.id, sequence=10)),
            Command.create(dict(block_id=bonus.id, sequence=20, condition_source="journey",
                                key="value", comparison="between", value="3", upper_value="8")),
        ]
        journey = self.campaign().journey_ids
        journey.attribute_overrides = {
            "reference": "SALE<4>", "value": 8, "bill_currency": "EUR",
            "bill_lines": [{"product": "Brush", "quantity": 2, "unit_price": 5, "line_total": 10}],
            "suggestions": [{"product": "Paper & ink", "price": "€5", "cost": "secret", "url": "unsafe"}],
        }
        self.template.preview_journey_id = journey
        preview = self.template.preview_body
        self.assertLess(preview.index("Paper &amp; ink"), preview.index("SALE&lt;4&gt;"))
        self.assertLess(preview.index("SALE&lt;4&gt;"), preview.index("Brush"))
        self.assertIn("Produkt", preview)
        journey._advance(fields.Datetime.now())
        delivery = journey.campaign_id.delivery_ids
        values = delivery._email_personalization()
        self.assertEqual(values["recommendations"], {"journey.suggestions": [{"product": "Paper & ink", "price": "€5"}]})
        self.assertEqual(values["journey_values"], {"reference": "SALE<4>"})
        subject, body = render_email(delivery.subject, delivery.body, values["name"], values)
        self.assertEqual(subject, "Dzień dobry Ada")
        self.assertIn("SALE&lt;4&gt;", body)
        self.assertIn("Produkt", body)
        self.assertIn("Paper &amp; ink", body)
        journey.attribute_overrides = {"value": 9}
        self.assertNotIn("SALE", self.template.preview_body)
        self.assertNotIn("<table", self.template.preview_body)

    def test_broadcast_and_variant_preview(self):
        variant = self.template.copy(dict(name="B"))
        variant.language_ids.filtered(lambda v: v.code == "pl").subject = "B {{name}}"
        draft = self.env["oducustomer.broadcast"].create(dict(
            name="Studio A/B", segment_id=self.segment.id, template_id=self.template.id,
            preview_profile_id=self.profile.id, ab_enabled=True, ab_template_id=variant.id,
        ))
        self.assertEqual(draft.preview_subject, "Dzień dobry Ada")
        self.assertEqual(draft.ab_subject, "B Ada")
        self.assertIn("Kup", draft.ab_body)
        campaign = self.campaign(alternate_id=variant.id)
        self.assertEqual(self.template._select_email(campaign.revision[0]["experiment"], self.profile)["subject"],
                         "B {{name}}")

    def test_component_validation(self):
        for url in ("javascript:alert(1)", "https://{{name}}/path", "https://user:pass@shop.example.test",
                    "https://example.test:bad", "https://example.test/\nabc"):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.default.link_url = url
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.template.default_language = "PL"
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.template.block_ids.value = "nan"
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.brand.ink = "#fff;display:none"
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.blocks.create(dict(name="Blank", kind="columns", body="<p>one</p>"))

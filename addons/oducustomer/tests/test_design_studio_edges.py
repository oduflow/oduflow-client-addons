from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDesignStudioEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.blocks = cls.env["oducustomer.design.block"]
        cls.templates = cls.env["oducustomer.template"]
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Ada", external_id="studio-edge", email="studio-edge@example.test", subscribed=True,
        ))
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Studio edges", profile_ids=[Command.link(cls.profile.id)],
        ))
        cls.text = cls.blocks.create(dict(name="Text", body="<p>Plain text block</p>"))

    def template(self, **values):
        return self.templates.create(dict(dict(name="Edges", subject="Edges", body="<p>Message</p>"), **values))

    def test_component_requirements(self):
        for values, issue in (
            (dict(kind="html"), "Enter the block content."),
            (dict(kind="signature"), "Enter the block content."),
            (dict(kind="image", image_url="https://cdn.example.test/a.png", caption="  "),
             "Provide a label or alternative text for this block."),
            (dict(kind="product"), "Provide a label or alternative text for this block."),
            (dict(kind="image", caption="Banner"), "Provide a public HTTPS image URL."),
            (dict(kind="logo", caption="Logo"), "Provide a public HTTPS image URL."),
            (dict(kind="button", caption="Buy"), "Enter the button destination."),
            (dict(kind="order"), "Use a list attribute containing letters, digits, underscores or hyphens."),
            (dict(kind="recommendations", data_key="bad key"),
             "Use a list attribute containing letters, digits, underscores or hyphens."),
        ):
            with self.assertRaisesRegex(ValidationError, issue):
                self.blocks.create(dict(values, name="Invalid"))

    def test_brand_language_and_condition_requirements(self):
        brands = self.env["oducustomer.design.brand"]
        for width in (359, 801):
            with self.assertRaisesRegex(ValidationError, "Choose a message width between 360 and 800 pixels."):
                brands.create(dict(name="Too wide or narrow", width=width))
        self.assertEqual(brands.create(dict(name="Narrow", width=360)).width, 360)
        template = self.template()
        for code in ("english!", "e", "pl_"):
            with self.assertRaisesRegex(ValidationError, "Enter a language code such as en, pl or pt-BR."):
                template.language_ids = [Command.create(dict(code=code))]
        with self.assertRaisesRegex(ValidationError, "Edit the default language on the Message tab."):
            template.language_ids = [Command.create(dict(code="EN"))]
        with self.assertRaisesRegex(ValidationError, "Enter a valid contact attribute for language selection."):
            template.language_attribute = "preferred language"
        with self.assertRaisesRegex(ValidationError, "Enter a condition attribute or property."):
            template.block_ids = [Command.create(dict(block_id=self.text.id, condition_source="profile", key=" "))]
        with self.assertRaisesRegex(ValidationError, "Enter the comparison value."):
            template.block_ids = [Command.create(dict(block_id=self.text.id, condition_source="event", key="plan"))]
        other = self.blocks.create(dict(name="Other", body="<p>Other</p>"))
        with self.assertRaisesRegex(ValidationError, "Select a different block for the translation."):
            self.text.translation_ids = [Command.create(dict(code="pl", replacement_id=self.text.id))]
        with self.assertRaisesRegex(ValidationError, "Enter a language code such as en, pl or pt-BR."):
            self.text.translation_ids = [Command.create(dict(code="polski", replacement_id=other.id))]
        self.assertFalse(template.language_ids or template.block_ids or self.text.translation_ids)

    def test_component_markup(self):
        brand = self.env["oducustomer.design.brand"].create(dict(name="Wide", width=720))
        divider, columns, image, logo, product, bare_product = self.blocks.create([
            dict(name="Divider", kind="divider"),
            dict(name="Columns", kind="columns", body="<p>Left</p>", right_body="<p>Right</p>"),
            dict(name="Banner", kind="image", caption='Spring "sale"', image_url="https://cdn.example.test/banner.png",
                 link_url="https://shop.example.test/sale?a=1&b=2"),
            dict(name="Logo", kind="logo", caption="Workshop", image_url="https://cdn.example.test/logo.png"),
            dict(name="Product", kind="product", caption="Brush <XL>", price="€5 & up",
                 image_url="https://cdn.example.test/brush.png", link_url="https://shop.example.test/brush"),
            dict(name="Bare product", kind="product", caption="Paper"),
        ])
        self.assertEqual(divider._component_html(brand), '<hr style="border:0;border-top:1px solid #d5dddd;margin:20px 0">')
        self.assertEqual(self.blocks._component_html(brand), "")
        html = columns._component_html(brand)
        self.assertIn('<td width="50%" valign="top" style="padding-right:8px"><p>Left</p></td>', html)
        self.assertIn('<td width="50%" valign="top" style="padding-left:8px"><p>Right</p></td>', html)
        self.assertEqual(image._component_html(brand), (
            '<div style="margin:12px 0"><a href="https://shop.example.test/sale?a=1&amp;b=2">'
            '<img src="https://cdn.example.test/banner.png" alt="Spring &quot;sale&quot;" width="720" '
            'style="max-width:100%;height:auto;display:block"></a></div>'
        ))
        self.assertIn('width="600"', image._component_html(brand.browse()))
        self.assertEqual(logo._component_html(brand), (
            '<div style="margin:12px 0"><img src="https://cdn.example.test/logo.png" alt="Workshop" width="150" '
            'style="max-width:100%;height:auto;display:block"></div>'
        ))
        self.assertEqual(product._component_html(brand), (
            '<div style="margin:12px 0"><a href="https://shop.example.test/brush">'
            '<img src="https://cdn.example.test/brush.png" alt="Brush &lt;XL&gt;" width="720" '
            'style="max-width:100%;height:auto;display:block"><strong>Brush &lt;XL&gt;</strong>'
            '<br>€5 &amp; up</a></div>'
        ))
        self.assertEqual(bare_product._component_html(brand), '<div style="margin:12px 0"><strong>Paper</strong></div>')

        template = self.template(brand_id=brand.id, block_ids=[
            Command.create(dict(block_id=logo.id, placement="before", sequence=1)),
            Command.create(dict(block_id=divider.id, placement="before", sequence=2)),
            Command.create(dict(block_id=columns.id, sequence=3)),
            Command.create(dict(block_id=product.id, sequence=4)),
        ])
        body = template.studio_snapshot["body"]
        self.assertNotIn("versions", template.studio_snapshot)
        self.assertTrue(body.startswith('<div style="background-color:#f1f5f5;padding:16px;font-family:Arial;'))
        self.assertIn("max-width:720px", body)
        positions = [body.index(mark) for mark in ("logo.png", "<hr ", "<p>Message</p>", "<p>Left</p>", "brush.png")]
        self.assertEqual(positions, sorted(positions))
        self.assertTrue(body.endswith("</div></div>"))
        review = template.email_review
        self.assertEqual((review["errors"], review["images"], review["links"]), (0, 2, 1))

    def test_event_conditions_use_the_sample_journey(self):
        fallback = self.blocks.create(dict(name="Standard", body="<p>Standard plan</p>"))
        template = self.template(preview_profile_id=self.profile.id, block_ids=[Command.create(dict(
            block_id=self.text.id, condition_source="event", key="plan", value="pro", fallback_block_id=fallback.id,
        ))])
        self.assertIn("Standard plan", template.preview_body)
        self.assertNotIn("Plain text block", template.preview_body)
        campaign = self.env["oducustomer.campaign"].create(dict(
            name="Event sample", segment_id=self.segment.id, trigger="event", trigger_event="upgraded",
            event_frequency="each_event",
            step_ids=[Command.create(dict(kind="email", template_id=template.id))],
        ))
        campaign.action_schedule()
        events = self.env["oducustomer.event"]
        events.track(self.profile.external_id, "studio-edge-pro", "upgraded", {"plan": "pro"})
        events.track(self.profile.external_id, "studio-edge-free", "upgraded", {"plan": "free"})
        pro = campaign.journey_ids.filtered(lambda j: j.entry_event_id.payload == {"plan": "pro"})
        free = campaign.journey_ids - pro
        self.assertEqual((len(pro), len(free)), (1, 1))
        template.preview_journey_id = pro
        self.assertIn("Plain text block", template.preview_body)
        self.assertNotIn("Standard plan", template.preview_body)
        template.preview_journey_id = free
        self.assertIn("Standard plan", template.preview_body)
        selected = self.templates._select_email(campaign.revision[0], self.profile, pro)
        self.assertIn("Plain text block", selected["body"])
        self.assertIn("Standard plan", self.templates._select_email(campaign.revision[0], self.profile)["body"])

    def test_unsaved_layout_skips_incomplete_lines_in_preview_only(self):
        draft = self.templates.new(dict(
            name="Unsaved", subject="Unsaved", body="<p>Message</p>",
            block_ids=[
                Command.create(dict(placement="after", sequence=1)),
                Command.create(dict(block_id=self.text.id, condition_source="profile", sequence=2)),
            ],
        ))
        snapshot = draft.studio_snapshot
        self.assertEqual(snapshot["body"], "<p>Message</p>")
        self.assertNotIn("versions", snapshot)
        self.assertEqual(draft.email_review["errors"], 0)
        with self.assertRaisesRegex(ValidationError, "Enter a condition attribute or property."):
            draft._email_snapshot()

    def test_link_catalog_spans_plain_language_versions(self):
        template = self.template(
            body='<p><a href="https://shop.example.test/en">Shop</a></p>',
            language_ids=[Command.create(dict(
                code="pl", subject="Sklep", body='<p><a href="https://shop.example.test/pl">Sklep</a></p>',
            ))],
        )
        snapshot = template.studio_snapshot
        self.assertEqual(sorted(snapshot["versions"]), ["en", "pl"])
        self.assertTrue(all("body" in version for version in snapshot["versions"].values()))
        self.assertEqual(template.link_preview.splitlines(),
                         ["https://shop.example.test/en", "https://shop.example.test/pl"])
        catalog = template._composed_body()
        self.assertIn("https://shop.example.test/en", catalog)
        self.assertIn("https://shop.example.test/pl", catalog)

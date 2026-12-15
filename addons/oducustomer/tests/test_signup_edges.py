import base64
import hashlib
from io import BytesIO

from PIL import Image

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSignupEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["oducustomer.service.config"].create(
            {"public_url": "https://forms.example.test/"}
        )
        cls.env["ir.model.data"].search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = cls.config.id
        worker = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="signup-edges", name="Signup worker",
            group_ids=[Command.set([
                cls.env.ref("base.group_user").id, cls.env.ref("oducustomer.group_worker").id,
            ])],
        ))
        cls.delivery = cls.env["oducustomer.delivery"].with_user(worker)
        cls.profiles = cls.env["oducustomer.profile"]
        cls.form = cls.env["oducustomer.signup.form"].create(dict(
            name="Edges", published=True,
            field_ids=[Command.create(dict(name="Company", key="company"))],
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Welcome", subject="Welcome", body="<p>Hi</p>",
        ))

    def confirm(self, email, ticket, attributes=None, **values):
        return self.delivery.confirm_signup(**dict(
            form_key=self.form.public_key, version=self.form._definition()["version"],
            ticket=ticket * 64, email=email, attributes=attributes or {}, **values,
        ))

    def test_shared_frame_is_shown_on_the_form(self):
        self.assertFalse(self.form.service_logo_url or self.form.service_header or self.form.service_footer)
        image = BytesIO()
        Image.new("RGB", (32, 16)).save(image, "PNG")
        self.config.write(dict(
            form_logo=base64.b64encode(image.getvalue()).decode(),
            form_header="Shared header", form_footer="Shared footer",
        ))
        self.form.invalidate_recordset()
        digest = self.config.form_logo_digest
        self.assertEqual(digest, hashlib.sha256(self.config.form_logo.content).hexdigest())
        self.assertEqual(self.form.service_logo_url, f"https://forms.example.test/forms/assets/logo/{digest}")
        self.assertEqual((self.form.service_header, self.form.service_footer), ("Shared header", "Shared footer"))
        self.config.public_url = False
        self.form.invalidate_recordset()
        self.assertFalse(self.form.service_logo_url)
        self.assertFalse(self.form.public_url)

    def test_attribute_key_format(self):
        fields = self.env["oducustomer.signup.field"]
        for key in ("1st", "with-hyphen", "with space", "a" * 65, "żółć"):
            with self.assertRaisesRegex(ValidationError, "letter followed by letters"), self.env.cr.savepoint():
                fields.create(dict(form_id=self.form.id, name="Bad", key=key))
        self.assertEqual(fields.create(dict(form_id=self.form.id, name="Good", key="Role_2")).key, "Role_2")

    def test_malformed_confirmations_are_refused(self):
        valid = "new-signup-edges@example.test"
        for email in ("person@example.com", "Upper@example.test", "a" * 250 + "@example.test", None, "@example.test"):
            self.assertEqual(self.confirm(email, "a"), "invalid", email)
        for ticket in ("a" * 63, "A" * 64, "g" * 64, 5):
            self.assertEqual(self.delivery.confirm_signup(
                self.form.public_key, self.form._definition()["version"], ticket, valid, {},
            ), "invalid", ticket)
        for attributes in ({"company": 5}, {"company": "   "}, {"company": "x" * 501}, {"company": None}):
            self.assertEqual(self.confirm(valid, "a", attributes), "invalid", attributes)
        self.assertFalse(self.profiles.search([("email", "=", valid)]))
        self.assertFalse(self.env["oducustomer.signup.receipt"].search([("form_id", "=", self.form.id)]))
        self.assertEqual(self.confirm(valid, "a", {"company": "x" * 500}), "confirmed")
        self.assertTrue(self.profiles.search([("email", "=", valid)]).subscribed)

    def test_ambiguous_contacts_are_left_unchanged(self):
        email = "shared-signup-edges@example.test"
        pair = self.profiles.create([
            dict(name="One", external_id="signup-edges-1", email=email),
            dict(name="Two", external_id="signup-edges-2", email=" Shared-Signup-Edges@example.test "),
        ])
        self.assertEqual(self.confirm(email, "a", {"company": "Acme"}), "ambiguous")
        self.assertFalse(any(pair.mapped("subscribed")) or any(pair.mapped("attributes")))
        legacy = self.profiles.create(dict(
            name="Legacy", external_id="signup-edges-3", email="legacy-signup-edges@example.test",
            attributes=["imported"],
        ))
        self.assertEqual(self.confirm(legacy.email, "b", {"company": "Acme"}), "ambiguous")
        self.assertEqual((legacy.subscribed, legacy.attributes), (False, ["imported"]))
        self.assertFalse(self.env["oducustomer.signup.receipt"].search([("form_id", "=", self.form.id)]))
        # Without new attributes the stored value is not touched and consent is recorded.
        self.assertEqual(self.confirm(legacy.email, "c"), "confirmed")
        self.assertEqual((legacy.subscribed, legacy.attributes), (True, ["imported"]))

    def test_new_contact_never_reuses_a_signup_identity(self):
        email = "returning-signup-edges@example.test"
        self.assertEqual(self.confirm(email, "a"), "confirmed")
        earlier = self.profiles.search([("email", "=", email)])
        derived = "signup-" + hashlib.sha256(email.encode()).hexdigest()
        self.assertEqual(earlier.external_id, derived)
        # The earlier signup later changed its address. The same address signs up again.
        earlier.email = "moved-signup-edges@example.test"
        self.env.flush_all()
        self.assertEqual(self.confirm(email, "b"), "confirmed")
        again = self.profiles.search([("email", "=", email)])
        self.assertEqual(again.external_id, "signup-" + hashlib.sha256(f"{email}:{earlier.id}".encode()).hexdigest())
        self.assertEqual(earlier.external_id, derived)
        self.assertTrue(again.subscribed)

    def test_topic_campaign_admits_only_subscribed_topic_members(self):
        topic = self.env["oducustomer.topic"].create({"name": "Signup edges"})
        campaigns = self.env["oducustomer.campaign"]
        base = dict(
            trigger="form", segment_id=False, signup_form_id=self.form.id,
            step_ids=[Command.create(dict(kind="email", template_id=self.template.id))],
        )
        topical = campaigns.create(dict(base, name="Topical", topic_id=topic.id))
        general = campaigns.create(dict(base, name="General"))
        for campaign in topical | general:
            campaign.action_schedule()
        email = "topic-signup-edges@example.test"
        self.assertEqual(self.confirm(email, "a"), "confirmed")
        profile = self.profiles.search([("email", "=", email)])
        self.assertEqual(general.journey_ids.profile_id, profile)
        self.assertFalse(topical.journey_ids)
        profile.topic_ids = [Command.link(topic.id)]
        self.assertEqual(self.confirm(email, "b"), "confirmed")
        self.assertEqual(topical.journey_ids.profile_id, profile)
        self.assertEqual(len(general.journey_ids), 1)
        stat = self.form.source_stat_ids
        self.assertEqual((stat.source, stat.confirmed, stat.entered), ("Untagged", 2, 2))

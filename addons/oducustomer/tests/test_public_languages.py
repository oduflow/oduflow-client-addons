from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPublicLanguages(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.lang"]._activate_lang("pl_PL")
        cls.env["res.lang"]._activate_lang("ru_RU")
        worker = (
            cls.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="customer-languages-worker-test",
                    name="Languages worker",
                    lang="ru_RU",
                    group_ids=[
                        Command.set(
                            [
                                cls.env.ref("base.group_user").id,
                                cls.env.ref("oducustomer.group_worker").id,
                            ]
                        )
                    ],
                )
            )
        )
        cls.delivery = cls.env["oducustomer.delivery"].with_user(worker)
        cls.form = (
            cls.env["oducustomer.signup.form"]
            .with_context(lang="en_US")
            .create(
                dict(
                    name="Workshop",
                    description="Join us",
                    published=True,
                    field_ids=[Command.create(dict(name="Company", key="company"))],
                )
            )
        )
        cls.polish = cls.form.with_context(lang="pl_PL")
        cls.polish.write(
            dict(
                name="Warsztaty", description="Dołącz do nas", header_text="Organizator"
            )
        )
        cls.polish.field_ids.name = "Firma"

    def test_catalog_and_designer_resolve_the_same_language(self):
        config = self.env.ref("oducustomer.service_config")
        config.with_context(lang="en_US").write(dict(form_footer="Our team"))
        config.with_context(lang="pl_PL").write(dict(form_footer="Nasz zespół"))
        catalog = self.delivery.signup_catalog()
        form = catalog["forms"][self.form.public_key]
        self.assertEqual(form["title"], "Workshop")
        self.assertEqual(form["locales"]["pl"], self.polish._definition())
        self.assertEqual(form["locales"]["pl"]["fields"][0]["label"], "Firma")
        self.assertEqual(catalog["frame"]["locales"]["pl"]["footer"], "Nasz zespół")
        self.assertEqual(
            catalog["frame"]["locales"]["pl"]["messages"]["email"], "Adres e-mail"
        )
        self.assertEqual(
            catalog["frame"]["locales"]["ru"]["messages"]["confirm"],
            "Подтвердите адрес электронной почты",
        )
        preview = self.form.preview_languages["pl"]
        self.assertEqual(preview["title"], "Warsztaty")
        self.assertEqual(preview["labels"], {"company": "Firma"})
        self.assertEqual(preview["footer"], "Nasz zespół")
        self.assertTrue(self.polish.preview_languages["pl"]["current"])
        self.assertTrue(
            self.env["oducustomer.signup.form"].new({}).preview_languages["en"]
        )
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.form.field_ids.url_parameter = "lang"

    def test_language_bound_confirmation_and_contact_locale(self):
        params = dict(
            form_key=self.form.public_key,
            version=self.polish._definition()["version"],
            email="languages-new@example.test",
            ticket="8" * 64,
            attributes={"company": "Team"},
        )
        self.assertEqual(
            self.delivery.confirm_signup(**params, language="en"), "changed"
        )
        self.assertEqual(
            self.delivery.confirm_signup(**params, language="invalid"), "invalid"
        )
        self.polish.footer_text = "Nowa stopka"
        self.assertEqual(
            self.delivery.confirm_signup(**params, language="pl"), "confirmed"
        )
        profile = self.env["oducustomer.profile"].search(
            [("email", "=", params["email"])]
        )
        self.assertEqual(profile.attributes, {"company": "Team", "locale": "pl"})
        self.assertEqual(profile.consent_ids.language, "pl")
        receipt = self.env["oducustomer.signup.receipt"].search(
            [("profile_id", "=", profile.id)]
        )
        self.assertEqual(receipt.language, "pl")
        profile.attributes = {"locale": "ru_RU"}
        params["ticket"] = "9" * 64
        self.assertEqual(
            self.delivery.confirm_signup(**params, language="pl"), "confirmed"
        )
        self.assertEqual(profile.attributes["locale"], "ru_RU")
        self.polish.description = "Zmieniony formularz"
        params["ticket"] = "7" * 64
        self.assertEqual(
            self.delivery.confirm_signup(**params, language="pl"), "changed"
        )

    def test_preference_locale_topic_translation_and_stale_consent(self):
        topic = (
            self.env["oducustomer.topic"]
            .with_context(lang="en_US")
            .create({"name": "News"})
        )
        topic.with_context(lang="pl_PL").name = "Aktualności"
        profile = self.env["oducustomer.profile"].create(
            dict(
                name="Ada",
                email="languages-pref@example.test",
                external_id="language-pref",
                attributes={"locale": "PL_pl", "private": "do not send"},
            )
        )
        token = profile.preference_token
        state = self.delivery.preference_states([token])[token]
        self.assertEqual(state["locale"], "pl-pl")
        self.assertNotIn("do not send", str(state))
        self.assertEqual(dict(state["topics"])[topic.id], "News")
        self.assertEqual(
            dict(state["topic_translations"]["pl"])[topic.id], "Aktualności"
        )
        self.assertEqual(
            self.delivery._preference_label("pl_PL"), "Ustawienia subskrypcji"
        )
        topic.with_context(lang="pl_PL").name = "Wiadomości"
        result = self.delivery.save_preferences(
            token, state["version"], True, [topic.id]
        )
        self.assertEqual(result["status"], "conflict")
        self.assertFalse(profile.subscribed)
        result = self.delivery.save_preferences(
            token, result["state"]["version"], True, [topic.id], language="pl"
        )
        self.assertEqual(result["status"], "saved")
        self.assertEqual(profile.topic_ids, topic)
        self.assertEqual(profile.consent_ids.filtered("subscribed").language, "pl")
        self.assertEqual(
            profile.consent_ids.filtered("subscribed").topics, "Wiadomości"
        )
        self.assertEqual(profile.attributes["locale"], "PL_pl")

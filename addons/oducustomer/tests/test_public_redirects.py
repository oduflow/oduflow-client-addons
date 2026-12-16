from odoo.tests import HttpCase, tagged

TOKEN = "t0Ken-_" * 6 + "x"


@tagged("post_install", "-at_install")
class TestPublicRedirects(HttpCase):
    """Odoo-hosted links issued before the service cutover."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The running service keeps the installed settings. Requests of this
        # test share its transaction and resolve the XML ID to a private record.
        cls.config = cls.env["oducustomer.service.config"].create(
            {"public_url": "https://mail.example.test/"}
        )
        cls.env["ir.model.data"].search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = cls.config.id

    def open(self, path, **options):
        return self.url_open(path, allow_redirects=False, **options)

    def assertRedirect(self, response, status, location):
        self.assertEqual(response.status_code, status)
        self.assertEqual(response.headers["Location"], location)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(response.content, b"")

    def test_preferences_redirect_to_the_service_origin(self):
        target = f"https://mail.example.test/oducustomer/preferences/{TOKEN}"
        self.assertRedirect(self.open(f"/oducustomer/preferences/{TOKEN}"), 303, target)
        # The origin is normalized whether or not it was saved with a slash.
        self.config.public_url = "https://mail.example.test"
        self.assertRedirect(self.open(f"/oducustomer/preferences/{TOKEN}"), 303, target)

    def test_preferences_keep_only_a_well_formed_language(self):
        path = f"/oducustomer/preferences/{TOKEN}"
        target = "https://mail.example.test" + path
        for requested, tag in [
            ("pl", "pl"),
            ("pt_BR", "pt-br"),
            (" EN ", "en"),
            ("zh-Hant-TW", "zh-hant-tw"),
        ]:
            with self.subTest(lang=requested):
                self.assertRedirect(
                    self.open(path, params={"lang": requested}), 303, f"{target}?lang={tag}"
                )
        for requested in ("", "e", "english", "pl&next=https://evil.example.test", "../pl", "pl\r\nX-Injected: 1"):
            with self.subTest(lang=requested):
                response = self.open(path, params={"lang": requested})
                self.assertRedirect(response, 303, target)
                self.assertNotIn("X-Injected", response.headers)
        # Other parameters of an old link are not forwarded.
        self.assertRedirect(
            self.open(path, params={"lang": "de", "topic": "7", "next": "/web"}),
            303,
            target + "?lang=de",
        )

    def test_preferences_form_post_reloads_with_get(self):
        path = f"/oducustomer/preferences/{TOKEN}"
        target = "https://mail.example.test" + path
        self.authenticate(None, None)
        submitted = {"csrf_token": self.csrf_token(), "subscribed": "on", "topic": "3"}
        # 303 makes the browser repeat the request as GET on the service.
        self.assertRedirect(self.open(path, data=submitted), 303, target)
        self.assertRedirect(
            self.open(path, data=dict(submitted, lang="pl_PL")), 303, target + "?lang=pl-pl"
        )

    def test_preferences_reject_malformed_tokens(self):
        for token in (TOKEN[:-1], TOKEN + "x", "x"):
            with self.subTest(length=len(token)):
                response = self.open(f"/oducustomer/preferences/{token}", params={"lang": "pl"})
                self.assertEqual(response.status_code, 404)
                self.assertNotIn("Location", response.headers)
        self.assertEqual(self.open(f"/oducustomer/preferences/{TOKEN}/extra").status_code, 404)
        self.authenticate(None, None)
        response = self.open(
            f"/oducustomer/preferences/{TOKEN[:-1]}", data={"csrf_token": self.csrf_token()}
        )
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("Location", response.headers)

    def test_tracking_links_redirect_and_keep_the_method(self):
        for kind in ("open", "click"):
            path = f"/oducustomer/track/{kind}/{TOKEN}"
            with self.subTest(kind=kind):
                # 307 preserves the method, so mail clients' HEAD probes stay HEAD.
                self.assertRedirect(self.open(path), 307, "https://mail.example.test" + path)
                self.assertRedirect(
                    self.open(path, method="HEAD"), 307, "https://mail.example.test" + path
                )
        # Query parameters of the old link do not reach the service.
        self.assertRedirect(
            self.open(path, params={"url": "https://evil.example.test", "lang": "pl"}),
            307,
            "https://mail.example.test" + path,
        )
        self.config.public_url = "https://mail.example.test"
        self.assertRedirect(self.open(path), 307, "https://mail.example.test" + path)

    def test_tracking_rejects_unknown_kinds_and_malformed_tokens(self):
        for kind, token in [
            ("view", TOKEN),
            ("OPEN", TOKEN),
            ("open", TOKEN[:-1]),
            ("click", TOKEN + "x"),
        ]:
            with self.subTest(kind=kind, length=len(token)):
                for method in ("GET", "HEAD"):
                    response = self.open(f"/oducustomer/track/{kind}/{token}", method=method)
                    self.assertEqual(response.status_code, 404)
                    self.assertNotIn("Location", response.headers)

    def test_tracking_is_unavailable_until_the_service_is_configured(self):
        self.config.public_url = False
        for kind in ("open", "click"):
            for method in ("GET", "HEAD"):
                with self.subTest(kind=kind, method=method):
                    response = self.open(f"/oducustomer/track/{kind}/{TOKEN}", method=method)
                    self.assertEqual(response.status_code, 503)
                    self.assertNotIn("Location", response.headers)
                    self.assertEqual(response.content, b"")
        # A malformed link stays unknown instead of reporting the outage.
        self.assertEqual(self.open(f"/oducustomer/track/view/{TOKEN}").status_code, 404)

    def test_tracking_accepts_only_safe_methods(self):
        self.authenticate(None, None)
        response = self.open(
            f"/oducustomer/track/click/{TOKEN}", data={"csrf_token": self.csrf_token()}
        )
        self.assertEqual(response.status_code, 405)
        self.assertNotIn("Location", response.headers)

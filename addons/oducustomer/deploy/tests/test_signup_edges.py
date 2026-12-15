"""Signup form refusals, rate limits and the confirmation mail loop."""

import asyncio
from email import policy
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp import ClientConnectionError, web
from aiohttp.test_utils import TestClient, TestServer

from gateway import COOKIE, Gateway
from service_fixtures import FakeSMTP, LoopClock, until
from spool import Spool, Store

KEY = "a" * 32
ORIGIN = "https://mail.example.test"


def hidden(body):
    return dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]+)"', body))


def form_definition(version="v1"):
    return dict(
        title="Join the list", version=version, description="Monthly notes",
        fields=[
            dict(key="company", label="Company", required=True),
            dict(key="nick", label="Nickname", required=False),
            dict(key="source", label="Source", required=False, parameter="utm_source"),
        ],
    )


class SignupLimitsTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)

    def test_one_address_can_join_three_forms_in_five_minutes(self):
        with patch("signup.time.time", return_value=1_800_000_000) as clock:
            for form in ("one", "two", "three"):
                self.assertTrue(self.store.signup_request(form, "v", "ann@example.test", {}, {}))
            self.assertFalse(self.store.signup_request("four", "v", "ann@example.test", {}, {}))
            # The same form is an idempotent retry, another address is unaffected.
            self.assertTrue(self.store.signup_request("two", "v", "ann@example.test", {}, {}))
            self.assertTrue(self.store.signup_request("four", "v", "bob@example.test", {}, {}))
            self.assertEqual(len(self.store.signup_stat_batch()), 4)
            clock.return_value += 301
            self.assertTrue(self.store.signup_request("four", "v", "ann@example.test", {}, {}))

    def test_sixty_new_signups_a_minute_for_the_whole_service(self):
        with patch("signup.time.time", return_value=1_800_000_000) as clock:
            for i in range(60):
                self.assertTrue(self.store.signup_request("form", "v", f"user{i}@example.test", {}, {"n": i}))
            self.assertFalse(self.store.signup_request("form", "v", "late@example.test", {}, {}))
            # A refused request leaves neither a grant nor a statistic.
            self.assertEqual(self.store.db.execute("SELECT count(*) FROM signup").fetchone()[0], 60)
            self.assertEqual(self.store.db.execute("SELECT count(*) FROM signup_stat_outbox").fetchone()[0], 60)
            self.assertTrue(self.store.signup_request("form", "v", "user7@example.test", {}, {"n": 7}))
            clock.return_value += 60
            self.assertTrue(self.store.signup_request("form", "v", "late@example.test", {}, {}))
            self.assertEqual(len(self.store.signup_jobs()), 8)


class SignupFormEdgesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = "/forms/" + KEY
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.gateway = Gateway(AsyncMock(), asyncio.Event(), {})
        self.gateway.spool.call = AsyncMock(side_effect=lambda method, *args: getattr(self.store, method)(*args))
        self.gateway.submit = AsyncMock()
        self.catalog = dict(
            frame=dict(locales={"en": dict(name="English"), "pl": dict(name="Polski", messages=dict(fields="Sprawdź pola"))}),
            origin=ORIGIN, forms={KEY: form_definition()},
        )
        self.gateway.apply_catalog(self.catalog)
        app = web.Application()
        self.gateway.routes(app)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def opened(self, path=None):
        page = await self.client.get(path or self.path)
        self.assertEqual(page.status, 200)
        body = await page.text()
        return hidden(body), {"Cookie": COOKIE + "=" + page.cookies[COOKIE].value}

    async def submit(self, path=None, **fields):
        data, headers = await self.opened(path)
        data.update(email="join@example.test", consent="yes", **{"attr.company": "Acme"})
        data.update(fields)
        page = await self.client.post(path or self.path, data=data, headers=headers)
        return page, await page.text()

    def grants(self):
        return self.store.db.execute("SELECT email,attrs FROM signup ORDER BY email").fetchall()

    async def test_unknown_or_unpublished_form_is_a_local_page(self):
        for request in (self.client.get, lambda path: self.client.post(path, data=dict(email="join@example.test"))):
            page = await request("/forms/" + "b" * 32)
            body = await page.text()
            self.assertEqual(page.status, 404)
            self.assertIn("<h1>Link unavailable</h1><p>This form is unavailable.</p>", body)
            self.assertEqual(page.headers["Cache-Control"], "private, no-store")
        self.gateway.apply_catalog(dict(self.catalog, origin=None))
        page = await self.client.get(self.path)
        self.assertEqual(page.status, 404)
        self.assertIn("This form is unavailable.", await page.text())
        self.assertEqual((await self.client.get("/forms/" + "A" * 32)).status, 404)
        self.gateway.spool.call.assert_not_called()

    async def test_only_a_browser_form_post_is_read(self):
        data, headers = await self.opened()
        page = await self.client.post(self.path, json=dict(data, email="join@example.test", consent="yes"), headers=headers)
        self.assertEqual(page.status, 415)
        body = await page.text()
        self.assertIn("<h1>Link unavailable</h1>", body)
        self.assertIn('<p role="alert">Please reopen the form and try again.</p>', body)
        self.assertEqual(page.headers["Content-Language"], "en")
        self.assertEqual(self.grants(), [])

    async def test_switch_to_an_unknown_language_is_refused(self):
        page, body = await self.submit(switch="de")
        self.assertEqual(page.status, 400)
        self.assertIn("Please reopen the form and try again.", body)
        page, body = await self.submit(switch="pl")
        self.assertEqual(page.status, 200)
        self.assertIn('<html lang="pl"', body)
        self.assertEqual(self.grants(), [])

    async def test_required_and_oversized_fields_keep_the_visitor_on_the_form(self):
        for fields in (
            {"attr.company": ""},
            {"attr.company": "   "},
            {"attr.company": "x" * 501},
            {"attr.nick": "y" * 501},
            {"attr.nick": "a\0b"},
        ):
            page, body = await self.submit(**fields)
            self.assertEqual(page.status, 400, fields)
            self.assertIn('<p role="alert">Check the required fields and their length.</p>', body)
            self.assertIn('value="join@example.test"', body)
            self.assertIn(" checked>", body)
        # The address message wins when both are wrong.
        page, body = await self.submit(email="join@example.com", **{"attr.company": ""})
        self.assertEqual(page.status, 400)
        self.assertIn("Enter an example.test email address and agree to receive email.", body)
        self.assertNotIn("Check the required fields", body)
        for fields in (dict(consent="no"), dict(email="a" * 245 + "@example.test"), dict(email="")):
            page, body = await self.submit(**fields)
            self.assertEqual(page.status, 400, fields)
            self.assertIn("Enter an example.test email address", body)
        self.assertEqual(self.grants(), [])

    async def test_empty_optional_field_is_not_stored(self):
        page, body = await self.submit(**{"attr.nick": "   ", "attr.unknown": "ignored", "attr.source": "forged"})
        self.assertEqual(page.status, 200)
        self.assertIn("<h1>Check your email</h1><p>Open the confirmation email to finish signing up.</p>", body)
        self.assertTrue(self.gateway.signup.mail_ready.is_set())
        page, _ = await self.submit(
            self.path + "?utm_source=%20spring%20", email=" Second@Example.Test ", **{"attr.nick": " Bee ", "attr.company": " Acme "}
        )
        self.assertEqual(page.status, 200)
        self.assertEqual(
            [(email, json.loads(attrs)) for email, attrs in self.grants()],
            [("join@example.test", {"company": "Acme"}),
             ("second@example.test", {"company": "Acme", "nick": "Bee", "source": "spring"})],
        )
        self.assertEqual([row["tags"] for row in self.store.signup_stat_batch()], [{}, {"source": "spring"}])

    async def test_repeated_request_with_other_details_is_rate_limited(self):
        page, _ = await self.submit()
        self.assertEqual(page.status, 200)
        self.assertNotIn("Retry-After", page.headers)
        self.gateway.signup.mail_ready.clear()
        page, body = await self.submit(**{"attr.company": "Other"})
        self.assertEqual(page.status, 429)
        self.assertEqual(page.headers["Retry-After"], "60")
        self.assertIn("<h1>Signup unavailable</h1><p>Too many requests. Please try again later.</p>", body)
        self.assertFalse(self.gateway.signup.mail_ready.is_set())
        self.assertEqual([json.loads(attrs) for _, attrs in self.grants()], [{"company": "Acme"}])

    async def test_storage_failure_is_a_busy_page(self):
        for failure in (
            sqlite3.OperationalError("database is locked"), OSError("disk"), TimeoutError(),
            ClientConnectionError("private upstream"),
        ):
            self.gateway.spool.call = AsyncMock(side_effect=failure)
            page = await self.client.get("/forms/confirm/" + "t" * 43 + "?lang=pl")
            body = await page.text()
            self.assertEqual(page.status, 503, failure)
            self.assertIn('<p role="alert">Service busy. Please try again.</p>', body)
            self.assertNotIn("locked", body)
            self.assertEqual(page.headers["Content-Language"], "pl")
            self.assertEqual(page.headers["X-Content-Type-Options"], "nosniff")


class SignupConfirmationEdgesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.gateway = Gateway(AsyncMock(), asyncio.Event(), {})
        self.gateway.spool.call = AsyncMock(side_effect=lambda method, *args: getattr(self.store, method)(*args))
        self.gateway.submit = AsyncMock(return_value="confirmed")
        self.gateway.apply_catalog(dict(frame={}, origin=ORIGIN, forms={KEY: form_definition()}))
        self.assertTrue(self.store.signup_request(KEY, "v1", "join@example.test", {"company": "Acme", "source": "ad"}, {}))
        ((self.digest, _, _, _, token, _),) = self.store.signup_jobs()
        self.link = "/forms/confirm/" + token
        app = web.Application()
        self.gateway.routes(app)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def review(self):
        page = await self.client.get(self.link)
        body = await page.text()
        self.assertEqual(page.status, 200)
        self.assertIn("<dt>Confirmation address</dt><dd>join@example.test</dd><dt>Company</dt><dd>Acme</dd></dl>", body)
        return hidden(body), page.cookies[COOKIE].value

    def confirmed(self):
        return self.store.signup_lookup(self.digest)[4]

    async def test_confirmation_needs_the_form_post_of_the_same_browser(self):
        data, browser = await self.review()
        headers = {"Cookie": COOKIE + "=" + browser}
        self.assertEqual((await self.client.post(self.link, json=data, headers=headers)).status, 415)
        self.assertEqual((await self.client.post(self.link, data=data)).status, 403)
        other = {"Cookie": COOKIE + "=" + "0" * 48}
        self.assertEqual((await self.client.post(self.link, data=data, headers=other)).status, 403)
        self.assertEqual((await self.client.post(self.link, data=dict(data, csrf="0" * 64), headers=headers)).status, 403)
        for expires in (str(int(time.time()) - 5), "1e12", "9" * 12, ""):
            mac = self.gateway.form_mac(self.digest, "signup", browser, expires)
            page = await self.client.post(self.link, data=dict(expires=expires, csrf=mac), headers=headers)
            self.assertEqual(page.status, 403, expires)
            self.assertIn("Please reopen the form and try again.", await page.text())
        self.gateway.submit.assert_not_awaited()
        self.assertEqual(self.confirmed(), 0)

    async def test_declined_confirmation_keeps_the_grant_open(self):
        data, browser = await self.review()
        headers = {"Cookie": COOKIE + "=" + browser}
        self.gateway.submit.return_value = "expired"
        page = await self.client.post(self.link, data=data, headers=headers)
        self.assertEqual(page.status, 409)
        self.assertIn(
            "<h1>Signup unavailable</h1><p>Please contact the organizer or submit the current form.</p>", await page.text()
        )
        self.assertEqual(self.confirmed(), 0)
        self.gateway.submit.return_value = "confirmed"
        page = await self.client.post(self.link, data=data, headers=headers)
        self.assertEqual(page.status, 200)
        self.assertIn("<h1>Email confirmed</h1><p>Your signup is complete.</p>", await page.text())
        self.assertEqual(self.confirmed(), 1)
        self.assertEqual(self.gateway.submit.await_count, 2)

    async def test_changed_or_removed_form_cannot_be_confirmed(self):
        data, browser = await self.review()
        headers = {"Cookie": COOKIE + "=" + browser}
        for forms in ({KEY: form_definition("v2")}, {}):
            self.gateway.signup.forms = forms
            for page in (await self.client.get(self.link), await self.client.post(self.link, data=data, headers=headers)):
                self.assertEqual(page.status, 410)
                self.assertIn("<h1>Form changed</h1><p>Please fill in the current signup form.</p>", await page.text())
        self.gateway.submit.assert_not_awaited()
        self.assertEqual(self.confirmed(), 0)


class ConfirmationMessageTest(unittest.TestCase):
    def message(self, language):
        gateway = Gateway(None, None, {})
        frame = dict(header="Shared header", footer="Shared footer", locales={
            "pl": dict(header="Nagłówek", messages=dict(confirm="Potwierdź adres", signup="Potwierdź zapis", expires="Link wygasa.")),
        })
        gateway.apply_catalog(dict(frame=frame, origin=ORIGIN, forms={}))
        form = dict(title="Zapis", version="v1", appearance={"footer": "Stopka formularza"})
        return gateway.signup.message("join@example.test", "d" * 64, "t" * 43, form, language)

    def test_localized_copy_and_frame_fallbacks(self):
        message = self.message("pl")
        self.assertEqual(message["Subject"], "Potwierdź adres")
        self.assertEqual(message.get_content().strip().split("\n\n"), [
            "Nagłówek", "Zapis", "Potwierdź zapis", f"{ORIGIN}/forms/confirm/{'t' * 43}?lang=pl", "Link wygasa.",
            "Stopka formularza",
        ])
        self.assertEqual(self.message("en").get_content().strip().split("\n\n")[0], "Shared header")

    def test_message_declares_its_language(self):
        for language in ("en", "pl"):
            with self.subTest(language=language):
                raw = self.message(language).as_bytes(policy=policy.SMTP)
                message = BytesParser(policy=policy.default).parsebytes(raw)
                self.assertEqual(message.get_all("Content-Language"), [language])
                self.assertIn(f"?lang={language}", message.get_content())


class ConfirmationMailLoopTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.spool = Spool(str(Path(temp.name) / "signup.sqlite3"))
        await self.spool.start()
        self.addAsyncCleanup(self.spool.close)
        self.gateway = Gateway(self.spool, asyncio.Event(), {})
        self.catalog = dict(frame={"footer": "Example Ltd"}, origin=ORIGIN + "/", forms={KEY: form_definition()})
        self.smtp = FakeSMTP()
        await self.smtp.__aenter__()
        self.addAsyncCleanup(self.smtp.stop)
        redirect = self.smtp.redirected()
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)
        self.clock = LoopClock()
        self.mailer = asyncio.create_task(self.gateway.signup.send_mail("mailpit.invalid"))
        self.addAsyncCleanup(self.stop_mailer)

    async def stop_mailer(self):
        self.mailer.cancel()
        (outcome,) = await asyncio.gather(self.mailer, return_exceptions=True)
        self.assertIsInstance(outcome, asyncio.CancelledError)

    async def query(self, sql):
        return await asyncio.get_running_loop().run_in_executor(
            self.spool.executor, lambda: self.spool.store.db.execute(sql).fetchall()
        )

    async def outbox(self):
        """Addresses whose confirmation mail still waits for a handoff."""
        return [email for (email,) in await self.query("SELECT email FROM signup WHERE secret IS NOT NULL ORDER BY email")]

    async def request(self, email, form=KEY, version="v1"):
        self.assertTrue(await self.spool.call("signup_request", form, version, email, {"company": "Acme"}, {}, "en"))

    async def settle(self):
        for _ in range(20):
            await asyncio.sleep(0.005)

    async def test_mail_waits_for_the_public_origin_and_the_poll_finds_it(self):
        await self.request("join@example.test")
        await self.settle()
        self.assertEqual(self.smtp.requested, [])
        self.assertEqual(await self.outbox(), ["join@example.test"])
        # Nothing signals the loop here. Only its five second poll can find the job.
        self.gateway.apply_catalog(self.catalog)
        await self.settle()
        self.assertEqual(self.smtp.requested, [])
        await self.clock.advance(5)
        await until(lambda: self.smtp.messages, message="the confirmation mail")
        (message,) = self.smtp.messages
        self.assertEqual(self.smtp.requested, [("mailpit.invalid", 1025)])
        self.assertEqual((message["To"], message["From"]), ("join@example.test", "campaigns@example.test"))
        self.assertEqual(message["Subject"], "Confirm your email")
        ((digest,),) = await self.query("SELECT digest FROM signup")
        self.assertEqual(message["Message-ID"], f"<signup-{digest}@example.test>")
        lines = message.get_content().replace("\r\n", "\n").strip().split("\n\n")
        self.assertEqual(lines[:2] + lines[3:], ["Join the list", "Confirm signup", "This link expires in 24 hours.", "Example Ltd"])
        token = re.fullmatch(re.escape(ORIGIN) + r"/forms/confirm/([A-Za-z0-9_-]{43})\?lang=en", lines[2])[1]
        self.assertEqual(hashlib.sha256(token.encode()).hexdigest(), digest)
        await until_async(self, [])
        # The handed-off grant is not mailed again.
        await self.clock.advance(5)
        await self.settle()
        self.assertEqual(len(self.smtp.requested), 1)

    async def test_failed_handoff_is_retried_after_a_minute(self):
        self.gateway.apply_catalog(self.catalog)
        real = time.time
        skew = 0
        with patch("signup.time.time", lambda: real() + skew):
            await self.request("refused-join@example.test")
            self.gateway.signup.mail_ready.set()
            await until(lambda: self.smtp.sessions == 1, message="the refused handoff")
            await self.settle()
            self.assertEqual(await self.outbox(), ["refused-join@example.test"])
            self.assertEqual(self.smtp.messages, [])
            await self.smtp.stop()
            await self.request("join@example.test")
            self.gateway.signup.mail_ready.set()
            await until(lambda: len(self.smtp.requested) == 2, message="the handoff to a closed port")
            await self.settle()
            self.assertEqual(await self.outbox(), ["join@example.test", "refused-join@example.test"])
            # Neither is tried again before its minute has passed.
            await self.smtp.__aenter__()
            await self.clock.advance(5)
            await self.settle()
            self.assertEqual(len(self.smtp.requested), 2)
            skew = 61
            await self.clock.advance(5)
            await until(lambda: len(self.smtp.requested) == 4, message="both retries")
            await until(lambda: self.smtp.to("join@example.test"), message="the retried mail")
            await until_async(self, ["refused-join@example.test"])

    async def test_grant_of_a_changed_form_is_retired_without_mail(self):
        self.gateway.apply_catalog(self.catalog)
        await self.request("old@example.test", version="v0")
        await self.request("gone@example.test", form="b" * 32)
        await self.request("real@example.com")
        await self.request("join@example.test")
        self.gateway.signup.mail_ready.set()
        await until(lambda: self.smtp.messages, message="the one valid mail")
        await until_async(self, [])
        self.assertEqual([message["To"] for message in self.smtp.messages], ["join@example.test"])
        self.assertEqual(len(self.smtp.requested), 1)


async def until_async(case, expected):
    deadline = time.monotonic() + 10
    while await case.outbox() != expected:
        if time.monotonic() > deadline:
            raise AssertionError(f"Outbox stayed {await case.outbox()}, expected {expected}")
        await asyncio.sleep(0.01)


if __name__ == "__main__":
    unittest.main()

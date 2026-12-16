import asyncio
import hashlib
from pathlib import Path
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import AsyncMock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import COOKIE, Gateway
from public_i18n import choose_language
from spool import Store


def hidden(body):
    return dict(
        re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]+)"', body)
    )


class PublicLanguagesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.key = "a" * 32
        self.path = "/forms/" + self.key
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.gateway = Gateway(AsyncMock(), asyncio.Event(), {})
        self.gateway.spool.call = AsyncMock(
            side_effect=lambda method, *args: getattr(self.store, method)(*args)
        )
        self.gateway.submit = AsyncMock()
        frame = dict(
            locales={
                "en": dict(name="English"),
                "pl": dict(
                    name="Polski",
                    header="Nagłówek",
                    footer="Stopka",
                    messages=dict(
                        send="Wyślij",
                        confirm="Potwierdź adres e-mail",
                        confirmed="Adres potwierdzony",
                        check="Sprawdź pocztę",
                        address="Sprawdź adres",
                        preferences="Ustawienia",
                        unavailable="Link wygasł",
                        reopen="Otwórz ponownie",
                        busy="Spróbuj później",
                        conflict="Sprawdź zmiany",
                        saved="Zapisano",
                    ),
                ),
                "ru": dict(
                    name="Русский",
                    header="Новости",
                    messages=dict(
                        send="Отправить",
                        preferences="Настройки",
                    ),
                ),
            }
        )
        source = dict(
            key="source", label="Hidden source", parameter="utm_source", required=False
        )
        form = dict(
            title="Join",
            version="en1",
            description="",
            fields=[
                dict(key="company", label="Company", required=True),
                source,
            ],
        )
        form["locales"] = dict(
            pl=dict(
                title="Zapis <test>",
                version="pl1",
                description="Dołącz",
                fields=[dict(key="company", label="Firma", required=True), source],
                appearance={"header": "Firma & zespół"},
            )
        )
        self.gateway.apply_catalog(
            dict(
                frame=frame,
                origin="https://mail.example.test",
                forms={self.key: form},
            )
        )
        app = web.Application()
        self.gateway.routes(app)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    def test_quality_and_regional_tags(self):
        locales = {"en": {}, "pl": {}, "ru": {}, "fr-ca": {}}
        self.assertEqual(choose_language(locales, "Pl_PL", "ru", "en"), "pl")
        self.assertEqual(choose_language(locales, "de", "ru_RU", "pl"), "ru")
        self.assertEqual(
            choose_language(locales, "", [], "de,ru;q=0.1,pl-PL;q=0.9"), "pl"
        )
        self.assertEqual(choose_language(locales, "", "", "ru;q=0,pl;q=invalid"), "en")
        self.assertEqual(choose_language(locales, "fr"), "fr-ca")
        self.assertEqual(choose_language(locales, 'pl"><script>'), "en")

    async def test_language_switch_retains_values_without_admission(self):
        path = self.path + "?utm_source=summer"
        page = await self.client.get(path, headers={"Accept-Language": "ru-RU"})
        body = await page.text()
        self.assertIn("Отправить", body)
        self.assertIn("<header>Новости</header>", body)
        headers = {"Cookie": COOKIE + "=" + page.cookies[COOKIE].value}
        data = dict(
            hidden(body),
            email="join@example.test",
            switch="pl",
            **{"attr.company": 'A & "B"'},
        )
        page = await self.client.post(path, headers=headers, data=data)
        body = await page.text()
        self.assertEqual(page.status, 200)
        self.assertIn('lang="pl"', body)
        self.assertIn("Zapis &lt;test&gt;", body)
        self.assertIn("Firma &amp; zespół", body)
        self.assertIn("Stopka", body)
        self.assertIn('value="A &amp; &quot;B&quot;"', body)
        self.assertIn('value="join@example.test"', body)
        self.assertNotIn("summer", body)
        self.gateway.spool.call.assert_not_called()
        form = dict(
            hidden(body), email="join@example.test", **{"attr.company": 'A & "B"'}
        )
        bad = await self.client.post(path, headers=headers, data=form)
        self.assertEqual(bad.status, 400)
        self.assertIn("Sprawdź adres", await bad.text())
        form["consent"] = "yes"
        self.assertEqual(
            (
                await self.client.post(
                    path, headers=headers, data=dict(form, language="en")
                )
            ).status,
            403,
        )
        page = await self.client.post(path, headers=headers, data=form)
        self.assertIn("Sprawdź pocztę", await page.text())
        (job,) = self.store.signup_jobs()
        digest, key, version, address, token, language = job
        self.assertEqual((version, language), ("pl1", "pl"))
        msg = self.gateway.signup.message(
            address,
            digest,
            token,
            self.gateway.signup.definition(key, language),
            language,
        )
        self.assertEqual(msg["Subject"], "Potwierdź adres e-mail")
        self.assertIn(
            f"https://mail.example.test/forms/confirm/{token}?lang=pl",
            msg.get_content(),
        )
        self.assertIn("Firma & zespół", msg.get_content())
        self.assertIn("Stopka", msg.get_content())
        link = "/forms/confirm/" + token
        review = await self.client.get(link, headers={"Accept-Language": "ru"})
        body = await review.text()
        self.assertIn("Potwierdź adres e-mail", body)
        self.assertIn("A &amp; &quot;B&quot;", body)
        self.assertNotIn("summer", body)
        self.gateway.submit.assert_not_awaited()
        self.gateway.submit.return_value = "confirmed"
        headers = {"Cookie": COOKIE + "=" + review.cookies[COOKIE].value}
        success = await self.client.post(link, data=hidden(body), headers=headers)
        self.assertIn("Adres potwierdzony", await success.text())
        self.gateway.submit.assert_awaited_once_with(
            "confirm_signup",
            dict(
                form_key=key,
                ticket=digest,
                version=version,
                language=language,
                email=address,
                attributes=dict(company='A & "B"', source="summer"),
            ),
        )
        self.assertIn("Adres potwierdzony", await (await self.client.get(link)).text())

    async def test_errors_use_escaped_localized_service_frame(self):
        page = await self.client.get("/forms/confirm/" + "z" * 43 + "?lang=pl")
        self.assertEqual(page.status, 410)
        self.assertIn("Link wygasł", await page.text())
        self.assertEqual(page.headers["Referrer-Policy"], "no-referrer")
        self.gateway.submit.side_effect = web.HTTPServiceUnavailable(
            text="private RPC failure"
        )
        page = await self.client.get(
            "/oducustomer/preferences/" + "z" * 43 + "?lang=pl"
        )
        self.assertEqual(page.status, 503)
        self.assertIn("Spróbuj później", await page.text())
        self.assertNotIn("private RPC failure", await page.text())

    async def test_preferences_select_and_save_independently_of_language(self):
        token = "b" * 43
        path = "/oducustomer/preferences/" + token
        state = dict(
            subscribed=True,
            version="v1",
            locale="ru_RU",
            selected=[],
            topics=[[1, "News"]],
            topic_translations={"pl": [[1, "Nowości & porady"]]},
        )
        self.gateway.remember(token, state)
        page = await self.client.get(path, headers={"Accept-Language": "pl"})
        body = await page.text()
        self.assertIn("Настройки", body)
        self.assertIn(
            "Ustawienia", await (await self.client.get(path + "?lang=pl")).text()
        )
        headers = {"Cookie": COOKIE + "=" + page.cookies[COOKIE].value}
        page = await self.client.post(
            path, data=dict(hidden(body), switch="pl", topic="1"), headers=headers
        )
        body = await page.text()
        self.assertIn("Nowości &amp; porady", body)
        self.assertIn('value="1" checked', body)
        self.assertNotIn('name="subscribed" checked', body)
        self.assertTrue(state["subscribed"])
        self.gateway.submit.assert_not_awaited()
        self.gateway.submit.return_value = dict(status="conflict", state=state)
        page = await self.client.post(
            path, data=dict(hidden(body), topic="1"), headers=headers
        )
        self.assertEqual(page.status, 409)
        self.assertIn("Sprawdź zmiany", await page.text())
        self.gateway.submit.return_value = dict(status="saved", state=state)
        page = await self.client.post(
            path, data=dict(hidden(body), topic="1"), headers=headers
        )
        self.assertIn("Zapisano", await page.text())
        self.assertEqual(page.headers["Content-Language"], "pl")
        self.assertEqual(self.gateway.submit.await_args.args[1]["language"], "pl")


class PublicLanguageMigrationTest(unittest.TestCase):
    def test_upgrade_legacy_grant_and_restart_polish(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.sqlite"
            old = sqlite3.connect(path)
            old.execute("""CREATE TABLE signup(
                digest TEXT PRIMARY KEY, form_key TEXT, version TEXT, email TEXT,
                attrs TEXT, secret TEXT, created INTEGER, retry INTEGER,
                confirmed INTEGER DEFAULT 0, UNIQUE(form_key,email))""")
            digest = hashlib.sha256(b"old").hexdigest()
            old.execute(
                "INSERT INTO signup VALUES (?,?,?,?,?,?,unixepoch(),0,0)",
                (digest, "key", "version", "old@example.test", "{}", "old"),
            )
            old.commit()
            old.close()
            store = Store(path)
            self.assertEqual(store.signup_lookup(digest)[-1], "en")
            self.assertTrue(
                store.signup_request("key", "v2", "new@example.test", {}, {}, "pl")
            )
            self.assertFalse(
                store.signup_request("key", "v2", "new@example.test", {}, {}, "ru")
            )
            store.db.close()
            store = Store(path)
            self.assertEqual([job[-1] for job in store.signup_jobs()], ["en", "pl"])
            store.db.close()

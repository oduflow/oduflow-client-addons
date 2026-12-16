"""Public gateway refusals, the request pump and the synchronous integration adapters."""

import asyncio
import base64
import hashlib
import re
import unittest
from unittest.mock import AsyncMock

from aiohttp import ClientConnectionError, web
from aiohttp.test_utils import TestClient, TestServer

from gateway import COOKIE, Gateway
from service_fixtures import LoopClock
from spool import Store

PREF = "p" * 43
OTHER = "q" * 43


def hidden(body):
    return dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]+)"', body))


async def drive(gateway, rpc):
    """Serve queued public requests the way the worker loop does between waves."""
    while True:
        await gateway.activity.wait()
        gateway.activity.clear()
        while gateway.has_work({}):
            await gateway.pump(rpc, {})


class CatalogAndCacheTest(unittest.TestCase):
    def test_logo_must_match_its_digest_and_be_a_raster_image(self):
        gateway = Gateway(None, None, {})
        logo = b"\x89PNG fixture"
        digest = hashlib.sha256(logo).hexdigest()
        current = dict(
            frame={"logo": digest, "header": "Current"}, origin="https://mail.example.test", forms={"k": {"version": "1"}},
            logo_data=base64.b64encode(logo).decode(), logo_type="image/png",
        )
        gateway.apply_catalog(current)
        vector = b"<svg onload=alert(1)>"
        for changes in (
            dict(frame={"logo": hashlib.sha256(b"other").hexdigest()}),
            dict(frame={"logo": hashlib.sha256(vector).hexdigest()}, logo_data=base64.b64encode(vector).decode(), logo_type="image/svg+xml"),
            dict(frame={"logo": "0" * 64}, logo_data="not base64!"),
        ):
            with self.assertRaises(ValueError):
                gateway.apply_catalog(dict(current, forms={}, origin="https://changed.example.test", **changes))
            self.assertEqual((gateway.logo_bytes, gateway.logo_type), (logo, "image/png"))
            self.assertEqual(gateway.frame, current["frame"])
            self.assertEqual((gateway.signup.forms, gateway.signup.origin), (current["forms"], "https://mail.example.test"))
        photo = b"\xff\xd8 jpeg fixture"
        gateway.apply_catalog(dict(
            current, frame={"logo": hashlib.sha256(photo).hexdigest()}, logo_data=base64.b64encode(photo).decode(),
            logo_type="image/jpeg",
        ))
        self.assertEqual((gateway.logo_bytes, gateway.logo_type), (photo, "image/jpeg"))

    def test_state_cache_keeps_the_newest_4096_links(self):
        gateway = Gateway(None, None, {})
        for i in range(4096):
            gateway.remember(f"t{i}", {"version": str(i)})
        gateway.remember("t0", {"version": "again"})
        gateway.remember("new", {"version": "new"})
        self.assertEqual(len(gateway.cache), 4096)
        self.assertNotIn("t1", gateway.cache)
        self.assertEqual(gateway.cache["t0"][1], {"version": "again"})
        self.assertEqual(list(gateway.cache)[-2:], ["t0", "new"])


class PumpTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.gateway = Gateway(None, asyncio.Event(), {})
        self.state = dict(version="v1", subscribed=True, selected=[], topics=[])

    async def queued(self, op, args):
        task = asyncio.create_task(self.gateway.submit(op, args))
        await asyncio.sleep(0)
        return task

    async def test_unserved_request_times_out_and_is_never_sent_upstream(self):
        clock = LoopClock()
        abandoned = await self.queued("save", dict(token=PREF, version="v1", subscribed=False, topics=[], language="en"))
        self.assertEqual(self.gateway.waiters, 1)
        self.assertTrue(self.gateway.activity.is_set())
        await clock.advance(34)
        await asyncio.sleep(0.01)
        self.assertFalse(abandoned.done())
        await clock.advance(2)
        with self.assertRaises(web.HTTPServiceUnavailable) as busy:
            await abandoned
        self.assertEqual(busy.exception.text, "Service busy. Please try again.")
        self.assertEqual(busy.exception.headers["Cache-Control"], "private, no-store")
        self.assertEqual(self.gateway.waiters, 0)
        live = await self.queued("confirm_signup", {"ticket": "t"})
        rpc = AsyncMock(return_value="confirmed")
        await self.gateway.pump(rpc, {})
        rpc.assert_awaited_once_with("confirm_signup", {"ticket": "t"})
        self.assertEqual(await live, "confirmed")
        self.assertFalse(self.gateway.pending)

    async def test_only_abandoned_requests_need_no_private_call(self):
        gone = [await self.queued("read", PREF), await self.queued("one_click", {"token": "grant"})]
        for task in gone:
            task.cancel()
        await asyncio.gather(*gone, return_exceptions=True)
        self.assertTrue(self.gateway.has_work({}))
        rpc = AsyncMock()
        await self.gateway.pump(rpc, {})
        rpc.assert_not_awaited()
        self.assertFalse(self.gateway.pending)
        self.assertFalse(self.gateway.has_work({}))
        self.assertEqual(self.gateway.waiters, 0)

    async def test_coalesced_read_ignores_a_reader_that_left(self):
        first, left, same = [await self.queued("read", token) for token in (PREF, OTHER, PREF)]
        left.cancel()
        rpc = AsyncMock(return_value={PREF: self.state})
        await self.gateway.pump(rpc, {})
        rpc.assert_awaited_once_with("preference_states", {"tokens": [PREF, OTHER]})
        self.assertEqual(await first, self.state)
        self.assertEqual(await same, self.state)
        with self.assertRaises(asyncio.CancelledError):
            await left
        self.assertEqual(self.gateway.cache[PREF][1], self.state)
        self.assertIsNone(self.gateway.cache[OTHER][1])
        self.assertEqual(self.gateway.waiters, 0)

    async def test_stale_one_click_grant_succeeds_without_touching_the_cache(self):
        self.gateway.remember(PREF, self.state)
        for invalidated in (False, None, ""):
            click = await self.queued("one_click", {"token": "grant"})
            rpc = AsyncMock(return_value=invalidated)
            await self.gateway.pump(rpc, {})
            rpc.assert_awaited_once_with("one_click_unsubscribe", {"token": "grant"})
            self.assertIs(await click, True)
        self.assertEqual(self.gateway.cache[PREF][1], self.state)

    async def test_reader_leaving_during_the_private_call_does_not_break_the_pump(self):
        args = dict(token=PREF, version="v1", subscribed=False, topics=[], language="en")
        saved = dict(self.state, version="v2", subscribed=False)
        save = await self.queued("save", args)

        async def committed(method, sent):
            self.assertEqual((method, sent), ("save_preferences", args))
            save.cancel()
            return dict(status="saved", state=saved)

        await self.gateway.pump(committed, {})
        with self.assertRaises(asyncio.CancelledError):
            await save
        # The commit happened, so the next page must show it.
        self.assertEqual(self.gateway.cache[PREF][1], saved)

        left, waiting = await self.queued("read", OTHER), await self.queued("read", PREF)

        async def offline(method, sent):
            left.cancel()
            raise ClientConnectionError("private upstream")

        await self.gateway.pump(offline, {})
        with self.assertRaises(ClientConnectionError):
            await waiting
        with self.assertRaises(asyncio.CancelledError):
            await left
        self.assertNotIn(OTHER, self.gateway.cache)
        self.assertEqual(self.gateway.waiters, 0)
        self.assertFalse(self.gateway.pending)

    async def test_integration_grant_is_checked_again_before_the_private_call(self):
        gateway = Gateway(None, asyncio.Event(), {
            "app": dict(sha256="x", scopes=["events"], odoo_key="private-key"),
        })
        rpc = AsyncMock(return_value={"id": 7})
        for identity, scope in (("removed", "events"), ("app", "sends")):
            with self.assertRaises(web.HTTPForbidden):
                await gateway.apply_integration(rpc, identity, scope, {})
        rpc.assert_not_awaited()
        body = {"event_id": "1", "profile_external_id": "a", "name": "seen"}
        self.assertEqual(await gateway.apply_integration(rpc, "app", "events", body), {"id": 7})
        rpc.assert_awaited_once_with("track", body, model="oducustomer.event", integration_key="private-key")


class PreferencePageEdgesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = "/oducustomer/preferences/" + PREF
        self.gateway = Gateway(None, asyncio.Event(), {})
        self.gateway.apply_catalog(dict(
            frame=dict(locales={
                "en": dict(name="English"),
                "pl": dict(name="Polski", messages=dict(conflict="Sprawdź zmiany", preferences="Ustawienia")),
            }),
            origin="", forms={},
        ))
        self.states = {PREF: dict(version="v1", subscribed=True, selected=[2], topics=[[1, "News"], [2, "Offers"]])}
        self.calls = []

        async def rpc(method, args):
            self.calls.append((method, args))
            if method == "preference_states":
                return {token: self.states[token] for token in args["tokens"] if token in self.states}
            self.assertEqual(method, "save_preferences")
            state = dict(self.states[args["token"]], version="v2", subscribed=args["subscribed"], selected=args["topics"])
            self.states[args["token"]] = state
            return dict(status="saved", state=state)

        driver = asyncio.create_task(drive(self.gateway, rpc))
        self.addCleanup(driver.cancel)
        app = web.Application()
        self.gateway.routes(app)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def opened(self):
        page = await self.client.get(self.path)
        body = await page.text()
        self.assertEqual(page.status, 200)
        return body, hidden(body), {"Cookie": COOKIE + "=" + page.cookies[COOKIE].value}

    def saves(self):
        return [args for method, args in self.calls if method == "save_preferences"]

    async def test_unknown_link_is_not_found_and_not_asked_twice(self):
        path = "/oducustomer/preferences/" + OTHER
        for _ in range(2):
            page = await self.client.get(path)
            body = await page.text()
            self.assertEqual(page.status, 404)
            self.assertIn("<h1>Preference link unavailable.</h1>", body)
            self.assertNotIn("<form", body)
            self.assertNotIn("Set-Cookie", page.headers)
            self.assertEqual(page.headers["Cache-Control"], "private, no-store")
        self.assertEqual(self.calls, [("preference_states", {"tokens": [OTHER]})])

    async def test_saved_choice_is_shown_from_the_committed_state(self):
        body, data, headers = await self.opened()
        self.assertIn('name="subscribed" checked>', body)
        self.assertIn('value="2" checked>Offers', body)
        self.assertNotIn('value="1" checked', body)
        page = await self.client.post(self.path, data=dict(data, topic="1"), headers=headers)
        body = await page.text()
        self.assertEqual(page.status, 200)
        self.assertIn('<p role="status">Your email preferences have been saved.</p>', body)
        self.assertIn('value="1" checked>News', body)
        self.assertNotIn('value="2" checked', body)
        self.assertNotIn('name="subscribed" checked', body)
        self.assertEqual(hidden(body)["version"], "v2")
        self.assertEqual(self.saves(), [dict(token=PREF, version="v1", subscribed=False, topics=[1], language="en")])
        # The committed state is served from the cache without another private read.
        again, _, _ = await self.opened()
        self.assertIn('value="1" checked>News', again)
        self.assertEqual([method for method, _ in self.calls], ["preference_states", "save_preferences"])

    async def test_post_must_be_a_valid_browser_form(self):
        _, data, headers = await self.opened()
        page = await self.client.post(self.path, json=data, headers=headers)
        self.assertEqual(page.status, 415)
        self.assertIn('<p role="alert">Please reopen the form and try again.</p>', await page.text())
        for topic in ("abc", "1.5", "-1", "12345678901", "٣"):
            page = await self.client.post(self.path, data=dict(data, topic=topic, subscribed="on"), headers=headers)
            body = await page.text()
            self.assertEqual(page.status, 400, topic)
            self.assertIn('<h1>Link unavailable</h1><p role="alert">Check the selected topics.</p>', body)
        page = await self.client.post(self.path, data=dict(data, switch="de"), headers=headers)
        self.assertEqual(page.status, 400)
        self.assertIn("Please reopen the form and try again.", await page.text())
        self.assertEqual(self.saves(), [])

    async def test_language_switch_after_a_change_elsewhere_shows_the_current_state(self):
        _, data, headers = await self.opened()
        current = dict(self.states[PREF], version="v2", subscribed=False, selected=[1])
        self.states[PREF] = current
        self.gateway.remember(PREF, current)
        page = await self.client.post(self.path, data=dict(data, switch="pl", subscribed="on", topic="2"), headers=headers)
        body = await page.text()
        self.assertEqual(page.status, 409)
        self.assertIn('<p role="status">Sprawdź zmiany</p>', body)
        self.assertIn("<h1>Ustawienia</h1>", body)
        self.assertIn('value="1" checked>News', body)
        self.assertNotIn('value="2" checked', body)
        self.assertNotIn('name="subscribed" checked', body)
        self.assertEqual((hidden(body)["version"], hidden(body)["language"]), ("v2", "pl"))
        self.assertEqual(self.saves(), [])

    async def test_language_switch_reads_an_expired_state_again(self):
        _, data, headers = await self.opened()
        self.gateway.cache.clear()
        page = await self.client.post(self.path, data=dict(data, switch="pl", topic="1"), headers=headers)
        body = await page.text()
        self.assertEqual(page.status, 200)
        self.assertIn('value="1" checked>News', body)
        self.assertNotIn('name="subscribed" checked', body)
        self.assertEqual([method for method, _ in self.calls], ["preference_states"] * 2)
        # The link was withdrawn in the meantime.
        self.gateway.cache.clear()
        del self.states[PREF]
        page = await self.client.post(self.path, data=dict(data, switch="pl"), headers=headers)
        self.assertEqual(page.status, 404)
        self.assertIn("Preference link unavailable.", await page.text())
        self.assertEqual(self.saves(), [])


class IntegrationEdgesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        spool = AsyncMock()
        spool.call.side_effect = lambda method, *args: getattr(self.store, method)(*args)
        self.spool = spool
        credentials = {
            "app": dict(
                sha256=hashlib.sha256(b"app-secret").hexdigest(), scopes=["events", "sends"], odoo_key="private-key",
            ),
        }
        self.gateway = Gateway(spool, asyncio.Event(), credentials)
        self.auth = {"Authorization": "Bearer app-secret"}
        self.calls = []
        self.reply = {"accepted": True}

        async def rpc(method, args, **options):
            self.calls.append((method, args, options))
            return self.reply

        driver = asyncio.create_task(drive(self.gateway, rpc))
        self.addCleanup(driver.cancel)
        app = web.Application(client_max_size=65536)
        self.gateway.routes(app)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.event = {"event_id": "e1", "profile_external_id": "alex", "name": "seen", "payload": {"page": "/"}}
        self.send = {"campaign_id": 5, "request_key": "s1", "profile_external_id": "alex", "attributes": {"code": "A"}}

    async def post(self, path, body, headers=None):
        response = await self.client.post(path, json=body, headers=headers or self.auth)
        return response.status, await response.text()

    async def test_unknown_bearer_is_unauthorized_everywhere(self):
        for headers in ({"Authorization": "Bearer wrong-secret"}, {"Authorization": "Bearer "}, {"Authorization": "Basic YXBw"}):
            for path in ("/api/v1/events", "/json/2/oducustomer.event/track"):
                self.assertEqual((await self.post(path, self.event, headers))[0], 401)
            self.assertEqual((await self.client.get("/api/v1/receipts/" + "0" * 32, headers=headers)).status, 401)
        self.assertEqual((await self.client.get("/api/v1/receipts/" + "0" * 32, headers=self.auth)).status, 404)
        self.spool.call.assert_awaited_once_with("receipt", "app", "0" * 32)
        self.assertEqual(self.calls, [])

    async def test_event_fields(self):
        for changes in (
            dict(profile_external_id=None), dict(profile_external_id="  "), dict(profile_external_id=7), dict(name=""),
            dict(name=None), dict(payload=[]), dict(payload="text"), dict(extra=1), dict(event_id=""), dict(event_id="k" * 201),
            dict(event_id=5), dict(name="a\0b"),
        ):
            status, _ = await self.post("/api/v1/events", dict(self.event, **changes))
            self.assertEqual(status, 400, changes)
        for body in ([self.event], "event", None):
            self.assertEqual((await self.post("/api/v1/events", body))[0], 400)
        self.spool.call.assert_not_called()
        self.assertFalse(self.gateway.activity.is_set())
        for i, changes in enumerate((dict(), dict(payload=None), dict(payload={}))):
            status, _ = await self.post("/api/v1/events", dict(self.event, event_id=f"ok{i}", **changes))
            self.assertEqual(status, 202, changes)
        minimal = {"event_id": "min", "profile_external_id": "alex", "name": "seen"}
        self.assertEqual((await self.post("/api/v1/events", minimal))[0], 202)
        self.assertEqual(len(self.store.ingress_batches(1)[0][2]), 4)

    async def test_send_fields(self):
        for changes in (
            dict(campaign_id="5"), dict(campaign_id=True), dict(campaign_id=0), dict(campaign_id=-1), dict(campaign_id=2**31),
            dict(campaign_id=5.0), dict(campaign_id=None), dict(profile_external_id=""), dict(profile_external_id=9),
            dict(attributes=[]), dict(attributes="x"), dict(request_key=" "), dict(name="seen"),
        ):
            status, text = await self.post("/api/v1/sends", dict(self.send, **changes))
            self.assertEqual(status, 400, changes)
        self.spool.call.assert_not_called()
        for i, changes in enumerate((dict(), dict(profile_external_id=None), dict(attributes=None), dict(campaign_id=2**31 - 1))):
            status, _ = await self.post("/api/v1/sends", dict(self.send, request_key=f"ok{i}", **changes))
            self.assertEqual(status, 202, changes)
        broadcast = {"campaign_id": 1, "request_key": "all"}
        self.assertEqual((await self.post("/api/v1/sends", broadcast))[0], 202)

    async def test_synchronous_adapters_answer_with_the_private_result(self):
        response = await self.client.post("/json/2/oducustomer.event/track", json=self.event, headers=self.auth)
        self.assertEqual((response.status, await response.json()), (200, {"accepted": True}))
        self.reply = [41]
        response = await self.client.post("/json/2/oducustomer.send.request/send", json=self.send, headers=self.auth)
        self.assertEqual((response.status, await response.json()), (200, [41]))
        self.assertEqual(self.calls, [
            ("track", self.event, dict(model="oducustomer.event", integration_key="private-key")),
            ("send", self.send, dict(model="oducustomer.send.request", integration_key="private-key")),
        ])
        # The synchronous adapters validate like the queue and store nothing locally.
        self.assertEqual((await self.post("/json/2/oducustomer.event/track", dict(self.event, name="")))[0], 400)
        self.assertEqual((await self.post("/json/2/oducustomer.send.request/send", dict(self.send, campaign_id=0)))[0], 400)
        self.assertEqual(len(self.calls), 2)
        self.spool.call.assert_not_called()

    async def test_full_local_queue_asks_the_caller_to_retry(self):
        with self.store.db:
            self.store.db.executemany(
                "INSERT INTO ingress(receipt,actor,scope,request_key,body,received) VALUES(?,?,?,?,?,?)",
                ((f"{i:032x}", "bulk", "events", str(i), "{}", "2026-12-01T00:00:00") for i in range(10000)),
            )
        response = await self.client.post("/api/v1/events", json=self.event, headers=self.auth)
        self.assertEqual(response.status, 503)
        self.assertEqual(response.headers["Retry-After"], "5")
        self.assertNotIn("Location", response.headers)
        self.assertFalse(self.gateway.activity.is_set())
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM ingress WHERE actor='app'").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()

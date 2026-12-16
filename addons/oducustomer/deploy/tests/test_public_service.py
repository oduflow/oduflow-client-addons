import asyncio
import base64
import hashlib
from unittest.mock import AsyncMock, patch
import os
import re
import tempfile
import unittest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from gateway import Gateway, public_page
from spool import Store


class PublicLayoutTest(unittest.TestCase):
    def test_frame_inheritance_and_validated_palette(self):
        frame = {"header": "Service & team", "footer": "Contact support"}
        form = {"header": "My <workshop>", "colors": {"button_background": "#123456", "input_text": "red;display:none"}}
        html = public_page("Join", "<form></form>", frame, form)
        self.assertIn("<header>My &lt;workshop&gt;</header>", html)
        self.assertIn("<footer>Contact support</footer>", html)
        self.assertIn("button{background:#123456", html)
        self.assertNotIn("display:none", html)
        self.assertIn("<header>Service &amp; team</header>", public_page("Preferences", "", frame))
        self.assertNotIn("<header>", public_page("Join", "", {}))


class DurableIngressTest(unittest.TestCase):
    def test_ingress_monitor_counts_waiting_and_confirmed_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "queue.sqlite")
            store = Store(path)
            names = ["browse", "purchase", "Purchase", "purchase", "purchase"]
            for i, name in enumerate(names):
                store.admit("source", "events", str(i), {"name": name})
            store.admit("source", "sends", "send", {"name": "purchase"})
            store.admit("source", "events", "1", {"name": "purchase"})
            store.db.execute("UPDATE ingress SET received='1970-01-01T02:46:30'")
            store.db.execute("UPDATE ingress SET received='1970-01-01T02:46:20' WHERE request_key='0'")
            store.db.commit()
            store.db.close()
            store = Store(path)
            with patch("spool.time.time", return_value=10000):
                self.assertNotIn("ingress_metrics", store.queue_report())
                def metrics():
                    return store.queue_report(include_ingress=True)["ingress_metrics"]
                store.ingress_batches(2)
                self.assertEqual(metrics(), {
                    "events": dict(pending=5, age=20, confirmed=0),
                    "purchases": dict(pending=3, age=10, confirmed=0),
                })
                receipts = store.db.execute("SELECT receipt,request_key FROM ingress").fetchall()
                store.finish_ingress([
                    dict(id=receipt, status="rejected" if key == "3" else "applied", result=True)
                    for receipt, key in receipts
                ])
                # At second 10000, 9941 is included and 9940 is expired.
                with store.db:
                    store.db.execute("UPDATE ingress SET completed=9941")
                    store.db.execute("UPDATE ingress SET completed=9940 WHERE request_key='4'")
                self.assertEqual(metrics(), {
                    "events": dict(pending=0, age=None, confirmed=3),
                    "purchases": dict(pending=0, age=None, confirmed=1),
                })
            store.db.close()

    def test_parallel_events_preserve_contact_order_across_retries(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "queue.sqlite"))
            profiles = list(range(64)) + [33, 65]
            for i, profile in enumerate(profiles):
                store.admit("source", "events", str(i), {"profile_external_id": str(profile)})
            first, second = store.ingress_batches(3)
            self.assertEqual([len(first[2]), len(second[2])], [32, 32])
            # The second RPC succeeds while the first must retry.
            store.finish_ingress([dict(id=r["id"], status="applied", result=True) for r in second[2]])
            retry, later = store.ingress_batches(2)
            self.assertEqual(retry, first)
            self.assertEqual([r["body"]["profile_external_id"] for r in later[2]], ["33", "65"])
            store.db.close()

    def test_held_integration_keeps_its_order_without_blocking_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "queue.sqlite"))
            store.admit("first", "events", "1", {"profile_external_id": "a"})
            store.admit("second", "events", "1", {"profile_external_id": "a"})
            store.admit("first", "sends", "2", {"campaign_id": 1})
            [(actor, scope, head)] = store.ingress_batches(1)
            self.assertEqual((actor, scope, len(head)), ("first", "events", 1))
            [(actor, scope, other)] = store.ingress_batches(1, ("first",))
            self.assertEqual((actor, scope, len(other)), ("second", "events", 1))
            self.assertEqual(store.ingress_batches(1, ("first", "second")), [])
            # A later scope of the held integration never overtakes its first command.
            self.assertEqual(store.ingress_batches(1), [("first", "events", head)])
            store.db.close()

    def test_restart_replay_scope_and_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "queue.sqlite")
            store = Store(path)
            body = {"event_id": "1", "name": "started"}
            code, accepted = store.admit("source", "events", "1", body)
            self.assertEqual(code, 202)
            store.db.close()
            store = Store(path)
            self.assertEqual(
                store.admit("source", "events", "1", body), (200, accepted)
            )
            self.assertIsNone(store.receipt("other", accepted["id"]))
            self.assertEqual(
                store.admit("source", "events", "1", dict(body, name="changed"))[0], 409
            )
            [(_, _, rows)] = store.ingress_batches(1)
            self.assertEqual(store.pending_times(), (None, rows[0]["received"]))
            store.finish_ingress(
                [dict(id=accepted["id"], status="applied", result=True)]
            )
            self.assertEqual(store.pending_times(), (None, None))
            self.assertEqual(store.ingress_batches(1), [])
            self.assertTrue(store.receipt("source", accepted["id"])["result"])
            store.db.close()


class SignupPersistenceTest(unittest.TestCase):
    def test_confirmation_outbox_recovery_expiry_and_limits(self):
        import hashlib
        import json
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "signup.sqlite")
            store = Store(path)
            args = ("form", "version", "join@example.test", {"company": "Acme"}, {})
            self.assertTrue(store.signup_request(*args))
            self.assertTrue(store.signup_request(*args))
            self.assertFalse(store.signup_request(*args[:3], {"company": "Other"}, {}))
            store.db.close()
            store = Store(path)
            (job,) = store.signup_jobs()
            digest, key, version, email, token, language = job
            self.assertEqual(language, "en")
            self.assertEqual(hashlib.sha256(token.encode()).hexdigest(), digest)
            self.assertEqual(store.signup_jobs(), [])
            store.signup_sent(digest)
            self.assertEqual(json.loads(store.signup_lookup(digest)[3]), args[3])
            self.assertEqual(store.signup_stat_batch(), [dict(ticket=digest, form_key="form", tags={})])
            store.signup_stat_ack([digest])
            self.assertEqual(store.signup_stat_batch(), [])
            store.signup_complete(digest)
            self.assertEqual(store.signup_lookup(digest)[3:], ("{}", 1, "en"))
            with store.db:
                store.db.execute("UPDATE signup SET created=0")
            self.assertIsNone(store.signup_lookup(digest))
            self.assertEqual(store.signup_jobs(), [])
            store.db.close()


class SignupLinksTest(unittest.IsolatedAsyncioTestCase):
    async def test_cached_logo_and_tagged_form(self):
        key = "a" * 32
        path = "/forms/" + key
        logo = b"cached image fixture"
        digest = hashlib.sha256(logo).hexdigest()
        spool = AsyncMock()
        gateway = Gateway(spool, asyncio.Event(), {})
        form = dict(version="v", title="Join", description="", fields=[
            dict(key="source", label="Hidden source", required=False, parameter="utm_campaign"),
        ])
        catalog = dict(frame={"logo": digest}, origin="https://mail.example.test", forms={key: form})
        gateway.apply_catalog(dict(catalog, logo_type="image/png", logo_data=base64.b64encode(logo)))
        gateway.apply_catalog(catalog)
        app = web.Application()
        gateway.routes(app)
        async with TestClient(TestServer(app)) as client:
            url = path + "?utm_campaign=spring&other=ignored"
            page = await client.get(url)
            html = await page.text()
            self.assertNotIn("Hidden source", html)
            self.assertNotIn("spring", html)
            asset = "/forms/assets/logo/" + digest
            self.assertIn(asset, html)
            image = await client.get(asset)
            self.assertEqual(await image.read(), logo)
            self.assertIn("immutable", image.headers["Cache-Control"])
            spool.call.assert_not_called()
            self.assertEqual((await client.get(url + "&utm_campaign=duplicate")).status, 400)
            self.assertEqual((await client.get(path + "?utm_campaign=" + "a"*501)).status, 400)
            data = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]+)"', html))
            data.update(email="join@example.test", consent="yes", **{"attr.source": "injected"})
            headers = {"Cookie": "__Host-oducustomer-form=" + page.cookies["__Host-oducustomer-form"].value}
            self.assertEqual((await client.post(path, data=data, headers=headers)).status, 403)
            self.assertEqual((await client.post(url, data=data, headers=headers)).status, 200)
            spool.call.assert_awaited_once_with("signup_request", key, "v", "join@example.test", {"source": "spring"}, {"source": "spring"}, "en")
            spool.call.return_value = (key, "v", "join@example.test", '{"source":"spring"}', 0, "en")
            confirmation = await (await client.get("/forms/confirm/" + "a"*43)).text()
            self.assertNotIn("spring", confirmation)
            self.assertIn(asset, confirmation)
            gateway.apply_catalog(dict(catalog, frame={}))
            self.assertEqual((await client.get(asset)).status, 404)


class PreferenceHttpTest(unittest.IsolatedAsyncioTestCase):
    async def test_cold_reads_coalesce_and_only_confirm_a_committed_save(self):
        token = "a" * 43
        path = "/oducustomer/preferences/" + token
        gateway = Gateway(None, asyncio.Event(), {})
        app = web.Application()
        gateway.routes(app)
        calls = []
        state = dict(
            version="abc", subscribed=True, selected=[], topics=[[1, "News & events"]]
        )

        async def rpc(method, args):
            calls.append(method)
            return {token: state}

        async def wait_for_queue(n):
            async with asyncio.timeout(3):
                while len(gateway.pending) < n:
                    await asyncio.sleep(0.005)

        async with TestClient(TestServer(app)) as client:
            reads = [asyncio.create_task(client.get(path)) for _ in range(12)]
            await wait_for_queue(12)
            await gateway.pump(rpc, {})
            responses = await asyncio.gather(*reads)
            self.assertTrue(all(r.status == 200 for r in responses))
            self.assertEqual(calls, ["preference_states"])
            page = await responses[0].text()
            self.assertIn("News &amp; events", page)
            data = dict(
                re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]+)"', page)
            )
            cookie = responses[0].cookies["__Host-oducustomer-form"].value
            self.assertEqual((await client.post(path, data=data)).status, 403)
            task = asyncio.create_task(
                client.post(
                    path,
                    data=data,
                    headers={"Cookie": "__Host-oducustomer-form=" + cookie},
                )
            )
            await wait_for_queue(1)
            handoff = asyncio.get_running_loop().create_future()
            await gateway.pump(rpc, {token: handoff})
            self.assertFalse(task.done())
            self.assertEqual(calls, ["preference_states"])
            handoff.set_result(None)

            async def missing_upstream(method, args):
                self.assertEqual(method, "save_preferences")
                raise web.HTTPServiceUnavailable()

            await gateway.pump(missing_upstream, {token: handoff})
            failed = await task
            self.assertEqual(failed.status, 503)
            self.assertNotIn("have been saved", await failed.text())


if __name__ == "__main__":
    unittest.main()

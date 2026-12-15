"""Tracking endpoint and durable queue edges, on a loopback test server."""

import asyncio
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from spool import PIXEL, Spool, Store

OPEN, CLICK, UNKNOWN = "o" * 43, "c" * 43, "u" * 43
ROUTE = r"/oducustomer/track/{kind:open|click}/{token:[A-Za-z0-9_-]{43}}"


class StoreLimitsTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)

    def test_full_ingress_queue_refuses_new_work_but_replays_known_requests(self):
        body = {"profile_external_id": "a", "name": "seen"}
        code, receipt = self.store.admit("app", "events", "known", body)
        self.assertEqual(code, 202)
        with self.store.db:
            self.store.db.executemany(
                "INSERT INTO ingress(receipt,actor,scope,request_key,body,received) VALUES(?,?,?,?,?,?)",
                ((f"{i:032x}", "bulk", "events", str(i), "{}", "2026-12-01T00:00:00") for i in range(9999)),
            )
        self.assertEqual(self.store.admit("app", "events", "new", body), (503, None))
        self.assertEqual(self.store.admit("app", "identify", "new", dict(request_id="new", external_id="a", name="A")), (503, None))
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM identify_keys").fetchone()[0], 0)
        # A retry of an admitted request is answered from the queue, not refused.
        self.assertEqual(self.store.admit("app", "events", "known", body), (200, receipt))
        self.store.finish_ingress([dict(id=receipt["id"], status="applied", result=True)])
        self.assertEqual(self.store.admit("app", "events", "new", body)[0], 202)

    def test_full_event_waves_fill_every_connection(self):
        for i in range(70):
            self.store.admit("app", "events", str(i), {"profile_external_id": f"p{i}"})
        waves = self.store.ingress_batches(2)
        self.assertEqual([(actor, scope, len(rows)) for actor, scope, rows in waves], [("app", "events", 32)] * 2)
        self.assertEqual(
            [row["body"]["profile_external_id"] for _, _, rows in waves for row in rows], [f"p{i}" for i in range(64)]
        )
        (single,) = self.store.ingress_batches(1)
        self.assertEqual(single, waves[0])

    def test_only_events_are_applied_in_parallel(self):
        for i in range(40):
            self.store.admit("app", "sends", str(i), {"campaign_id": 1, "request_key": str(i)})
        ((actor, scope, rows),) = self.store.ingress_batches(4)
        self.assertEqual((actor, scope, len(rows)), ("app", "sends", 32))

    def test_catalog_cursor_advances_only_with_a_catalog_page(self):
        def target(row_id, token, kind="click"):
            return dict(id=row_id, token=token, kind=kind, destination="https://example.test/" + token)

        self.assertEqual(self.store.cursor(), 0)
        self.store.register([target(5, "a"), target(9, "b")], True)
        self.assertEqual(self.store.cursor(), 9)
        self.store.register([], True)
        self.assertEqual(self.store.cursor(), 9)
        # Targets of a claimed job are committed without moving the catalog cursor.
        self.store.register([target(40, "c"), dict(id=41, token="d", kind="open", destination=None)])
        self.assertEqual(self.store.cursor(), 9)
        # The first registered destination wins.
        self.store.register([dict(target(50, "a"), destination="https://example.test/changed")], True)
        self.assertEqual(self.store.cursor(), 50)
        self.assertEqual(
            self.store.db.execute("SELECT token,kind,destination FROM target ORDER BY token").fetchall(),
            [("a", "click", "https://example.test/a"), ("b", "click", "https://example.test/b"),
             ("c", "click", "https://example.test/c"), ("d", "open", "")],
        )


class TrackingEndpointTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.spool = Spool(str(Path(temp.name) / "tracking.sqlite3"))
        await self.spool.start()
        self.addAsyncCleanup(self.spool.close)
        await self.spool.call("register", [
            dict(token=OPEN, kind="open", destination=None),
            dict(token=CLICK, kind="click", destination="https://shop.example.test/offer?a=1&b=2"),
        ])
        app = web.Application()
        app.router.add_get(ROUTE, self.spool.track)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def pending(self):
        rows = await asyncio.get_running_loop().run_in_executor(
            self.spool.executor, lambda: self.spool.store.db.execute("SELECT token,hits FROM pending ORDER BY token").fetchall()
        )
        return dict(rows)

    def request(self, token, kind, method="GET"):
        return SimpleNamespace(method=method, match_info=dict(kind=kind, token=token))

    async def test_click_redirects_and_open_returns_the_pixel(self):
        click = await self.client.get(f"/oducustomer/track/click/{CLICK}", allow_redirects=False)
        self.assertEqual(click.status, 302)
        self.assertEqual(click.headers["Location"], "https://shop.example.test/offer?a=1&b=2")
        self.assertEqual(click.headers["Cache-Control"], "no-store, max-age=0")
        self.assertEqual(click.headers["Referrer-Policy"], "no-referrer")
        opened = await self.client.get(f"/oducustomer/track/open/{OPEN}")
        self.assertEqual((opened.status, opened.content_type, await opened.read()), (200, "image/gif", PIXEL))
        self.assertEqual(opened.headers["Cache-Control"], "no-store, max-age=0")
        await self.client.get(f"/oducustomer/track/click/{CLICK}", allow_redirects=False)
        self.assertEqual(await self.pending(), {CLICK: 2, OPEN: 1})
        self.assertFalse(self.spool.buffered_hits)

    async def test_unknown_token_or_wrong_kind_is_not_found_and_not_counted(self):
        for path in (
            f"/oducustomer/track/open/{UNKNOWN}",
            f"/oducustomer/track/click/{UNKNOWN}",
            f"/oducustomer/track/open/{CLICK}",
            f"/oducustomer/track/click/{OPEN}",
        ):
            response = await self.client.get(path, allow_redirects=False)
            self.assertEqual(response.status, 404, path)
            self.assertNotIn("Location", response.headers)
        for path in (f"/oducustomer/track/view/{OPEN}", f"/oducustomer/track/open/{OPEN}x", "/oducustomer/track/open/short"):
            self.assertEqual((await self.client.get(path)).status, 404, path)
        self.assertEqual(await self.pending(), {})
        self.assertFalse(self.spool.buffered_hits)

    async def test_head_probe_resolves_the_target_without_counting_a_hit(self):
        probe = await self.client.head(f"/oducustomer/track/click/{CLICK}", allow_redirects=False)
        self.assertEqual((probe.status, probe.headers["Location"]), (302, "https://shop.example.test/offer?a=1&b=2"))
        self.assertEqual((await self.client.head(f"/oducustomer/track/open/{OPEN}")).status, 200)
        self.assertEqual((await self.client.head(f"/oducustomer/track/open/{UNKNOWN}")).status, 404)
        self.assertFalse(self.spool.buffered_hits)
        self.assertEqual(await self.pending(), {})
        self.assertEqual((await self.spool.call("pending_times"))[0], None)
        self.assertEqual((await self.client.post(f"/oducustomer/track/open/{OPEN}")).status, 405)

    async def test_hit_of_a_disconnected_reader_is_still_recorded(self):
        gone = asyncio.create_task(self.spool.track(self.request(OPEN, "open")))
        await asyncio.sleep(0)
        self.assertEqual(len(self.spool.buffered_hits), 1)
        gone.cancel()
        kept = await self.spool.track(self.request(OPEN, "open"))
        self.assertEqual(kept.status, 200)
        self.assertTrue(gone.cancelled())
        await self.spool.queue.join()
        self.assertEqual(await self.pending(), {OPEN: 2})
        self.assertFalse(self.spool.buffered_hits)

    async def test_storage_failure_is_reported_as_unavailable_and_the_writer_survives(self):
        loop = asyncio.get_running_loop()
        db = self.spool.store.db
        await loop.run_in_executor(self.spool.executor, db.execute, "ALTER TABLE target RENAME TO target_offline")
        with self.assertLogs("oducustomer_service", level="ERROR") as logs:
            responses = await asyncio.gather(
                self.client.get(f"/oducustomer/track/open/{OPEN}"),
                self.client.get(f"/oducustomer/track/click/{CLICK}", allow_redirects=False),
            )
        self.assertEqual([r.status for r in responses], [503, 503])
        self.assertIn("Tracking spool write failed", logs.output[0])
        self.assertFalse(self.spool.buffered_hits)
        await loop.run_in_executor(self.spool.executor, db.execute, "ALTER TABLE target_offline RENAME TO target")
        self.assertEqual((await self.client.get(f"/oducustomer/track/open/{OPEN}")).status, 200)
        self.assertEqual(await self.pending(), {OPEN: 1})

    async def test_full_buffer_sheds_load_with_a_retry_hint(self):
        waiting = [asyncio.ensure_future(self.spool.track(self.request(OPEN, "open"))) for _ in range(8192)]
        # One loop pass lets every request enqueue its hit before the writer wakes up.
        await asyncio.sleep(0)
        self.assertTrue(self.spool.queue.full())
        with self.assertRaises(web.HTTPServiceUnavailable) as shed:
            await self.spool.track(self.request(OPEN, "open"))
        self.assertEqual(shed.exception.headers["Retry-After"], "1")
        buffered = len(waiting)
        self.assertEqual(len(self.spool.buffered_hits), buffered)
        results = await asyncio.gather(*waiting)
        self.assertTrue(all(response.status == 200 for response in results))
        self.assertEqual(await self.pending(), {OPEN: buffered})
        self.assertFalse(self.spool.buffered_hits)


if __name__ == "__main__":
    unittest.main()

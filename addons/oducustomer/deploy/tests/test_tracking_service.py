"""Run in the worker image, on loopback only. TRACKING_TEST_HITS=100000 enables the larger run."""

import asyncio
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

from spool import Spool, Store
from worker import message_for, run, smtp_trace


class TrackingServiceTest(unittest.IsolatedAsyncioTestCase):
    def test_entry_event_fields_in_subject_and_body(self):
        job = dict(
            email="qa@example.test",
            name="Alex",
            message_ref="qa",
            preferences="https://example.test/preferences",
            subject="Order {{event.number}} for {{name}}",
            body='<p title="{{event.number}}">Order &amp; {{event.number}}: {{event.missing}}</p>',
            event_values={"number": "Q<1>\n{{name}}"},
        )
        message = message_for(job)
        self.assertEqual(str(message["Subject"]), "Order Q<1> {{name}} for Alex")
        body = message.get_content()
        self.assertIn('title="{{event.number}}"', body)
        self.assertIn("Order &amp; Q&lt;1&gt;\n{{name}}: </p>", body)

    def test_journey_tokens_are_one_pass_and_text_only(self):
        job = dict(
            id=1, email="order@example.test", name="Alex", message_ref="one",
            preferences="https://example.test/preferences",
            subject="Total {{journey.total}} / {{event.total}} - {{journey.title}}",
            body=('<p title="{{journey.total}}">Total &amp; {{journey.total}} / {{event.total}} '
                  '{{journey.title}} {{journey.missing}}</p><!-- {{journey.total}} -->'),
            journey_values={"total": "125.75", "title": "<tag>\r\n{{event.total}}"},
            event_values={"total": "99"},
        )
        message = message_for(job)
        self.assertEqual(str(message["Subject"]), "Total 125.75 / 99 - <tag> {{event.total}}")
        body = message.get_content()
        self.assertIn('title="{{journey.total}}"', body)
        self.assertIn("Total &amp; 125.75 / 99 &lt;tag&gt;", body)
        self.assertIn("{{event.total}} </p><!-- {{journey.total}} -->", body)
        del job["journey_values"], job["event_values"]
        self.assertEqual(str(message_for(job)["Subject"]), "Total  / {{event.total}} - ")

    def test_currency_formatting_in_mime(self):
        job = dict(email="order@example.test", name="Alex", message_ref="money",
                   preferences="https://example.test/preferences",
                   subject="{{journey.total|money}} / {{event.zero|money:JPY}}",
                   body='<p title="{{journey.total|money}}">{{journey.total|money}}</p>',
                   journey_values={"total": "1234.5", "total_currency": "EUR"},
                   event_values={"zero": "0"}, money_locale="fr-FR")
        message = message_for(job)
        self.assertEqual(str(message["Subject"]), "1 234,50 € / 0 JPY")
        self.assertIn('<p title="{{journey.total|money}}">1 234,50 €</p>', message.get_content())
        job.update(money_locale="invalid_locale", subject="{{journey.total|money}}")
        self.assertEqual(str(message_for(job)["Subject"]), "€1,234.50")
        for value, code in [("0", ""), ("10", "ZZZ"), ("false", "USD"), ("NaN", "EUR"), ("1e9999", "EUR")]:
            job["journey_values"] = {"total": value, "total_currency": code}
            self.assertEqual(str(message_for(job)["Subject"]), "")

    def test_order_table_uses_the_captured_rows_only_in_body_text(self):
        token = "{{journey.order_lines|order_lines}}"
        job = dict(email="receipt@example.test", name="Buyer", message_ref="receipt",
                   preferences="https://example.test/preferences", subject="Receipt",
                   body=f'<p>Before</p><p>{token}</p><p title="{token}">After</p>',
                   money_locale="ru_RU", order_tables={"order_lines": {"currency": "EUR", "items": [
                       {"product": "A < B & {{name}}", "quantity": 1.5, "unit_price": 10, "line_total": 12},
                       {"product": "Free sample", "quantity": 1, "unit_price": 0, "line_total": 0},
                   ]}})
        body = message_for(job).get_content()
        self.assertIn("<p>Before</p><table", body)
        self.assertIn("A &lt; B &amp; {{name}}</td>", body)
        for value in ("1,5", "10,00 €", "12,00 €", "0,00 €"):
            self.assertIn(value + "</td>", body)
        self.assertIn(f'</table><p title="{token}">After', body)
        del job["order_tables"]
        self.assertNotIn("<table", message_for(job).get_content())

    def test_smtp_trace_expires_on_claimed_job(self):
        job = {"trace": {"delivery_id": 1}, "trace_until": 1800}
        with patch("worker.time.time", return_value=1799.9) as clock:
            with self.assertLogs("oducustomer_service", level="INFO"):
                smtp_trace(job, "smtp.start")
            clock.return_value = 1800
            with self.assertNoLogs("oducustomer_service", level="INFO"):
                smtp_trace(job, "smtp.result", "accepted")
            del job["trace_until"]
            with self.assertLogs("oducustomer_service", level="INFO"):
                smtp_trace(job, "smtp.result", "accepted")

    def test_queue_report_through_ack_restart_and_window_expiry(self):
        with tempfile.TemporaryDirectory() as temp, patch("spool.time.time") as clock:
            path = str(Path(temp) / "tracking.sqlite3")
            store = Store(path)
            store.register([dict(kind="open", token="a", destination="")])
            start = datetime(2026, 12, 7, 12, tzinfo=timezone.utc).timestamp()
            clock.return_value = start + 8

            def check(pending, age, confirmed):
                self.assertEqual(
                    store.queue_report(),
                    dict(
                        pending_events=pending,
                        oldest_age_seconds=age,
                        confirmed_per_minute=confirmed,
                    ),
                )

            hit = ("a", "open", "2026-12-07T12:00:00.500000")
            store.capture(
                [hit] * 5 + [("a", "open", None), ("unknown", "open", hit[2])]
            )
            check(5, 7, 0)
            [(key, _)] = store.batches(1, 1)
            store.capture([("a", "open", "2026-12-07T12:00:08")] * 2)
            check(7, 7, 0)
            store.db.close()
            store = Store(path)
            self.assertEqual(store.batches(1, 1)[0][0], key)
            clock.return_value += 4
            check(7, 11, 0)
            store.ack(key)
            store.ack(key)
            check(2, 4, 5)
            clock.return_value += 10
            [(key, _)] = store.batches(1, 1)
            store.ack(key)
            store.db.close()
            store = Store(path)
            check(0, None, 7)
            clock.return_value = start + 72
            check(0, None, 2)
            clock.return_value += 10
            check(0, None, 0)
            store.db.close()

    async def test_wait_cutoffs_include_buffered_and_unacknowledged_hits(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as tmp:
            spool = Spool(os.path.join(tmp, "queue.sqlite"))
            await spool.start()
            await spool.call("register", [dict(token="opened", kind="open", destination=None)])
            capture_started, release = asyncio.Event(), asyncio.Event()
            call = spool.call

            async def delay_capture(method, *args):
                if method == "capture":
                    capture_started.set()
                    await release.wait()
                return await call(method, *args)

            try:
                with patch.object(spool, "call", delay_capture):
                    request = SimpleNamespace(method="GET", match_info=dict(kind="open", token="opened"))
                    hit = asyncio.create_task(spool.track(request))
                    await capture_started.wait()
                    oldest = spool.buffered_hits[0]
                    before = await spool.wait_cutoffs(True)
                    self.assertEqual(before["tracking_pending_since"], oldest)
                    self.assertGreater(before["events_safe_before"], oldest)
                    release.set()
                    await hit
                await spool.call("admit", "test", "events", "order", {"name": "purchase"})
                key, _ = (await spool.call("batches", 1, 10))[0]
                tracking, event = await spool.call("pending_times")
                self.assertEqual(tracking, oldest)
                self.assertEqual(await spool.wait_cutoffs(True), dict(tracking_pending_since=oldest, events_safe_before=event))
                self.assertEqual(await spool.wait_cutoffs(False), dict(tracking_pending_since=oldest))
                await spool.call("ack", key)
                self.assertEqual(await spool.wait_cutoffs(True), dict(tracking_pending_since=event, events_safe_before=event))
            finally:
                release.set()
                await spool.close()

    async def test_refused_integration_does_not_block_another(self):
        asyncio.get_running_loop().set_debug(False)
        refused = 0

        async def rpc(request):
            nonlocal refused
            method = request.match_info["method"]
            if method == "apply_requests":
                if request.headers["Authorization"] == "Bearer expired":
                    refused += 1
                    return web.Response(status=401)
                rows = (await request.json())["rows"]
                reply = [dict(id=row["id"], status="applied", result=True) for row in rows]
            elif method == "service_settings":
                reply = dict(connections=1, batch_size=10, interval=1)
            elif method == "claim_batch":
                reply = dict(jobs=[], more_due=False)
            elif method == "bus_settings":
                reply = dict(channel="qa", version="qa")
            elif method == "tracking_targets":
                reply = []
            else:
                reply = 60 if method == "refresh_workflow_summary" else False
            return web.json_response(reply)

        def identity(bearer, key):
            return dict(scopes=["events"], sha256=hashlib.sha256(bearer.encode()).hexdigest(), odoo_key=key)

        app = web.Application()
        app.router.add_post("/json/2/{model}/{method}", rpc)
        body = {"event_id": "1", "profile_external_id": "a", "name": "seen"}
        async with TestServer(app) as mock, aiohttp.ClientSession() as client:
            with tempfile.TemporaryDirectory() as temp:
                path = str(Path(temp) / "tracking.sqlite3")
                config = Path(temp) / "integrations.json"
                config.write_text(json.dumps(dict(
                    stale=identity("stale-bearer", "expired"), healthy=identity("healthy-bearer", "current"),
                )))
                # The integration whose private key expired is first in the queue.
                db = Store(path)
                _, held = db.admit("stale", "events", "1", body)
                _, later = db.admit("healthy", "events", "1", body)
                db.db.close()

                async def receipt(bearer, row):
                    async with client.get(
                        f"http://127.0.0.1:8080/api/v1/receipts/{row['id']}",
                        headers={"Authorization": "Bearer " + bearer},
                    ) as response:
                        return (await response.json())["status"]

                with patch.dict(os.environ, dict(
                    ODOO_URL=str(mock.make_url("/")).rstrip("/"), ODOO_API_KEY="fixture",
                    ODOO_DATABASE="fixture", TRACKING_DB=path, INTEGRATION_CONFIG=str(config),
                )):
                    task = asyncio.create_task(run())
                    try:
                        async with asyncio.timeout(20):
                            while True:
                                try:
                                    if await receipt("healthy-bearer", later) == "applied":
                                        break
                                except aiohttp.ClientConnectionError:
                                    pass
                                await asyncio.sleep(0.05)
                        self.assertGreater(refused, 0)
                        self.assertEqual(await receipt("stale-bearer", held), "queued")
                    finally:
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)

    async def test_offline_restart_and_bounded_replay(self):
        asyncio.get_running_loop().set_debug(False)
        count = int(os.getenv("TRACKING_TEST_HITS", "6000"))
        size = min(1000, count // 24)
        limit = 1
        online = False
        active = 0
        peaks = Counter()
        requests = Counter()
        applied = set()
        hits = 0
        replayed = False
        reports = []

        async def rpc(request):
            nonlocal active, hits, replayed
            method = request.match_info["method"]
            requests[method] += 1
            if not online:
                return web.Response(status=503)
            active += 1
            peaks[limit] = max(peaks[limit], active)
            try:
                if method == "service_settings":
                    reports.append((await request.json())["pending_events"])
                    reply = dict(connections=limit, batch_size=size, interval=1)
                elif method == "refresh_workflow_summary":
                    reply = 60
                elif method == "bus_settings":
                    reply = dict(channel="qa", version="qa")
                elif method == "claim_batch":
                    reply = dict(jobs=[], more_due=False)
                elif method == "tracking_targets":
                    reply = []
                elif method == "apply_tracking_batch":
                    # Simulate the connection failing after the remote commit.
                    data = await request.json()
                    await asyncio.sleep(0.035)
                    if data["batch_key"] in applied:
                        replayed = True
                    else:
                        applied.add(data["batch_key"])
                        hits += sum(r["hits"] for r in data["rows"])
                        if len(applied) == 1:
                            return web.Response(status=503)
                    reply = True
                else:
                    reply = True
                return web.json_response(reply)
            finally:
                active -= 1

        app = web.Application()
        app.router.add_post("/json/2/oducustomer.delivery/{method}", rpc)
        async with (
            TestServer(app) as mock,
            aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=200)) as client,
        ):
            with tempfile.TemporaryDirectory() as temp:
                path = str(Path(temp) / "tracking.sqlite3")
                os.environ.update(
                    ODOO_URL=str(mock.make_url("/")).rstrip("/"),
                    ODOO_API_KEY="fixture",
                    ODOO_DATABASE="fixture",
                    TRACKING_DB=path,
                )
                db = Store(path)
                db.register(
                    [
                        dict(kind="open", token=f"{i:043x}", destination="")
                        for i in range(count)
                    ]
                )
                db.db.close()

                async def start():
                    task = asyncio.create_task(run())
                    for _ in range(100):
                        try:
                            async with client.get("http://127.0.0.1:8080/livez"):
                                return task
                        except aiohttp.ClientConnectionError:
                            await asyncio.sleep(0.02)
                    self.fail("Service did not listen")

                async def stop(task):
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

                async def visit(lane):
                    for i in range(lane, count, 200):
                        async with client.get(
                            f"http://127.0.0.1:8080/oducustomer/track/open/{i:043x}"
                        ) as response:
                            self.assertEqual(response.status, 200)
                            self.assertTrue((await response.read()).startswith(b"GIF"))

                task = await start()
                try:
                    await asyncio.gather(*(visit(lane) for lane in range(200)))
                    self.assertEqual(requests["apply_tracking_batch"], 0)
                    self.assertLess(sum(requests.values()), count // 10)
                finally:
                    await stop(task)
                online = True
                task = await start()
                try:
                    async with asyncio.timeout(150):
                        while not replayed or hits < size * 2:
                            await asyncio.sleep(0.05)
                        self.assertEqual(peaks[1], 1)
                        limit = 4
                        while hits < count or reports[-1] != 0:
                            await asyncio.sleep(0.1)
                    self.assertEqual(reports[0], count)
                    self.assertEqual(hits, count)
                    self.assertGreater(requests["refresh_workflow_summary"], 0)
                    self.assertEqual(peaks[4], 4)
                    print(
                        f"{count} offline GETs, {len(applied)} distinct batches, replay deduplicated, peak RPCs 1 then 4",
                        flush=True,
                    )
                finally:
                    await stop(task)


if __name__ == "__main__":
    unittest.main()

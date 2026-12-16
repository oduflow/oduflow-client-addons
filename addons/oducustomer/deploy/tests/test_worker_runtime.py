"""The real worker loop against a fake Odoo, bus and SMTP peer. Loopback only."""

import asyncio
import base64
import concurrent.futures
import contextlib
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import runpy
import tempfile
import threading
import unittest
from unittest.mock import patch

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

from gateway import COOKIE
from service_fixtures import DROP, FakeOdoo, LoopClock, Service, Status, series, until
from spool import Store
import worker

PREFERENCES = "https://mail.example.test/oducustomer/preferences/"
IDLE = dict(jobs=[], more_due=False)
TRACE = "INFO:oducustomer_service:OC_TRACE "


def job(job_id, email, **changes):
    return dict(
        dict(
            id=job_id, claim=f"claim-{job_id}", name="Ann", email=email, message_ref=f"m{job_id}",
            preferences=PREFERENCES + f"{job_id:043d}", subject="Order for {{name}}", body="<p>Hello {{name}}</p>",
            tracking_targets=[],
        ),
        **changes,
    )


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


async def settled(count, pause=0.3):
    """Wait until a counter stops moving and return it."""
    seen = count()
    while True:
        await asyncio.sleep(pause)
        if count() == seen:
            return seen
        seen = count()


class DeliveryWaveTest(unittest.IsolatedAsyncioTestCase):
    async def test_wave_reports_every_smtp_outcome(self):
        click = "k" * 43
        wave = [
            job(1, "ok@example.test", trace={"delivery_id": 1}, tracking_targets=[
                dict(token=click, kind="click", destination="https://shop.example.test/offer"),
            ]),
            job(2, "refused@example.test"),
            job(3, "rejected@example.test"),
            job(4, "dropped@example.test"),
            job(5, "outside@example.com"),
            job(6, "declined@example.test", trace={"delivery_id": 6}),
        ]
        odoo = FakeOdoo(
            claim_batch=series(
                dict(jobs=wave, more_due=False, trace_rows=[[71, '{"event":"queued"}'], [72, '{"event":"claimed"}']]), IDLE,
            ),
            authorize_batch=[1, 2, 3, 4, 5],
            refresh_audience=series(True, False),
        )
        with self.assertLogs("oducustomer_service", level="INFO") as logs:
            async with Service(odoo) as service:
                await service.until(lambda: odoo.named("finish_batch"), message="the SMTP results")
                await service.until(lambda: len(odoo.named("claim_batch")) >= 2, message="the next claim")
                await service.until(lambda: len(odoo.named("refresh_audience")) >= 2, message="the audience follow-up")
                self.assertEqual(await service.livez(), (200, "ready"))
                async with service.client.get(
                    service.url(f"/oducustomer/track/click/{click}"), allow_redirects=False
                ) as redirect:
                    self.assertEqual((redirect.status, redirect.headers["Location"]), (302, "https://shop.example.test/offer"))
                smtp = service.smtp
        self.assertEqual(service.requested_bind, ("0.0.0.0", 8080))
        self.assertEqual({(call.authorization, call.database) for call in odoo.calls}, {("Bearer worker-key", "fixture-db")})
        self.assertEqual({call.model for call in odoo.calls}, {"oducustomer.delivery"})
        self.assertEqual(
            odoo.bodies("authorize_batch"), [dict(claims=[dict(id=i, claim=f"claim-{i}") for i in range(1, 7)])]
        )
        (finished,) = odoo.bodies("finish_batch")
        self.assertEqual({row["delivery_id"]: row for row in finished["results"]}, {
            1: dict(delivery_id=1, claim="claim-1", outcome="accepted", detail="", smtp_code=250),
            2: dict(delivery_id=2, claim="claim-2", outcome="failed", detail="SMTPRecipientsRefused",
                    smtp_code=550, smtp_reason="5.1.1 Mailbox unavailable"),
            3: dict(delivery_id=3, claim="claim-3", outcome="failed", detail="SMTPDataError",
                    smtp_code=554, smtp_reason="5.7.1 Message rejected"),
            4: dict(delivery_id=4, claim="claim-4", outcome="unknown", detail="SMTPServerDisconnected"),
            5: dict(delivery_id=5, claim="claim-5", outcome="skipped", detail="Invalid synthetic envelope or header"),
        })
        # The declined and the invalid job never reach SMTP.
        self.assertEqual(smtp.requested, [(worker.MAILPIT, 1025)] * 4)
        (message,) = smtp.messages
        self.assertEqual((message["To"], message["Subject"]), ("ok@example.test", "Order for Ann"))
        self.assertIn("<p>Hello Ann</p>", message.get_content())
        self.assertIn(PREFERENCES + f"{1:043d}", message.get_content())
        first, second = odoo.bodies("claim_batch")[:2]
        self.assertEqual((first["include_progress"], first["trace_ack"]), (True, []))
        self.assertIn("tracking_pending_since", first)
        self.assertNotIn("events_safe_before", first)
        self.assertEqual(second["trace_ack"], [71, 72])
        self.assertIn(TRACE + '{"event":"queued"}', logs.output)
        self.assertIn(TRACE + '{"event":"claimed"}', logs.output)
        traces = [json.loads(line[len(TRACE):]) for line in logs.output if line.startswith(TRACE)]
        service_rows = [(row["delivery_id"], row["event"], row.get("outcome")) for row in traces if row.get("origin") == "service"]
        self.assertEqual(sorted(service_rows, key=lambda row: row[0]), [
            (1, "smtp.authorization", "allowed"), (1, "smtp.start", None), (1, "smtp.result", "accepted"),
            (6, "smtp.authorization", "declined"),
        ])
        self.assertEqual(odoo.bodies("refresh_audience")[:2], [{"catalog": True}, {"catalog": False}])

    async def test_report_is_fetched_before_authorization_and_attached(self):
        report = b"%PDF-1.7\nfixture \xff\x00\n%%EOF"
        first = [
            job(11, "invoice@example.test", requires_pdf=True),
            job(12, "missing@example.test", requires_pdf=True),
            job(13, "plain@example.test"),
        ]
        later = [job(14, "later@example.test")]

        def prepare(call):
            if call.body["delivery_id"] == 11:
                return dict(filename="invoice-11.pdf", content=base64.b64encode(report).decode())
            return False

        odoo = FakeOdoo(
            claim_batch=series(dict(jobs=first, more_due=True), dict(jobs=later, more_due=False), IDLE),
            prepare_pdf=prepare,
            authorize_batch=lambda call: [claim["id"] for claim in call.body["claims"] if claim["id"] != 14],
        )
        async with Service(odoo) as service:
            await service.until(lambda: odoo.named("finish_batch"), message="the first wave")
            await service.until(lambda: len(odoo.named("authorize_batch")) == 2, message="the second wave")
            await service.until(lambda: len(odoo.named("claim_batch")) >= 3, message="an idle claim")
            smtp = service.smtp
        self.assertEqual(
            odoo.bodies("prepare_pdf"), [dict(delivery_id=11, claim="claim-11"), dict(delivery_id=12, claim="claim-12")]
        )
        checked, declined = odoo.bodies("authorize_batch")
        # A delivery whose report is unavailable is not offered for authorization.
        self.assertEqual(checked, dict(claims=[
            dict(id=11, claim="claim-11", pdf_checksum=hashlib.sha256(report).hexdigest()), dict(id=13, claim="claim-13"),
        ]))
        self.assertEqual(declined, dict(claims=[dict(id=14, claim="claim-14")]))
        order = [call.method for call in odoo.calls if call.method in ("prepare_pdf", "authorize_batch", "finish_batch")]
        self.assertEqual(order, ["prepare_pdf", "prepare_pdf", "authorize_batch", "finish_batch", "authorize_batch"])
        self.assertEqual(sorted(message["To"] for message in smtp.messages), ["invoice@example.test", "plain@example.test"])
        (invoice,) = smtp.to("invoice@example.test")
        (attachment,) = invoice.iter_attachments()
        self.assertEqual(
            (attachment.get_content_type(), attachment.get_filename(), attachment.get_payload(decode=True)),
            ("application/pdf", "invoice-11.pdf", report),
        )
        self.assertFalse(list(smtp.to("plain@example.test")[0].iter_attachments()))
        (finished,) = odoo.bodies("finish_batch")
        self.assertEqual(
            sorted((row["delivery_id"], row["outcome"], row["smtp_code"]) for row in finished["results"]),
            [(11, "accepted", 250), (13, "accepted", 250)],
        )


class BusTest(unittest.IsolatedAsyncioTestCase):
    async def test_notification_wakes_the_claim_and_a_lost_bus_is_redialled(self):
        odoo = FakeOdoo()
        odoo.bus_available = False
        with self.assertLogs("oducustomer_service", level="INFO") as logs:
            async with Service(odoo, bus_url=lambda base: base + "/") as service:
                clock = LoopClock()
                await service.until(lambda: "INFO:oducustomer_service:Bus disconnected" in logs.output, message="the refused dial")
                await asyncio.sleep(0.1)
                self.assertEqual(len(odoo.bus_requests), 1)
                odoo.bus_available = True
                await clock.advance(10)
                await service.until(lambda: odoo.subscriptions, message="the subscription")
                self.assertEqual(odoo.bus_requests[-1], dict(version="qa-version", origin=service.odoo_url))
                self.assertEqual(odoo.subscriptions, [{
                    "event_name": "subscribe",
                    "data": {"channels": ["qa-channel"], "last": 0, "check_outdated": False},
                }])
                claims = await settled(lambda: len(odoo.named("claim_batch")))
                await odoo.sockets[-1].send_bytes(b"not a notification")
                await asyncio.sleep(0.2)
                self.assertEqual(len(odoo.named("claim_batch")), claims)
                await odoo.sockets[-1].send_str('[{"message":{"type":"oducustomer.delivery"}}]')
                await service.until(lambda: len(odoo.named("claim_batch")) == claims + 1, message="the woken claim")
                # Odoo restarts. The worker waits ten seconds and subscribes again.
                dials = len(odoo.bus_requests)
                await odoo.sockets[-1].close()
                await asyncio.sleep(0.1)
                self.assertEqual(len(odoo.bus_requests), dials)
                await clock.advance(10)
                await service.until(lambda: len(odoo.subscriptions) == 2, message="the second subscription")
                self.assertEqual(odoo.subscriptions[0], odoo.subscriptions[1])


class OutageTest(unittest.IsolatedAsyncioTestCase):
    async def test_outage_keeps_tracking_local_and_the_loop_resumes(self):
        token = "o" * 43
        odoo = FakeOdoo()
        odoo.available = False
        with self.assertLogs("oducustomer_service", level="WARNING") as logs:
            async with Service(odoo, seed=lambda store: store.register([dict(token=token, kind="open", destination="")])) as service:
                clock = LoopClock()
                notice = "WARNING:oducustomer_service:Odoo unavailable; tracking ingress remains local"
                await service.until(lambda: notice in logs.output, message="the outage notice")
                self.assertEqual(await service.livez(), (503, "waiting"))
                async with service.client.get(service.url(f"/oducustomer/track/open/{token}")) as opened:
                    self.assertEqual(opened.status, 200)
                await asyncio.sleep(0.1)
                self.assertEqual([call.method for call in odoo.calls], ["service_settings"])
                odoo.available = True
                await clock.advance(5)
                await service.until(lambda: odoo.named("claim_batch"), message="the resumed loop")
                self.assertEqual(await service.livez(), (200, "ready"))
                await service.stop()
                store = Store(service.path)
                self.addCleanup(store.db.close)
                self.assertEqual(store.batches(1, 10), [])
                self.assertEqual(store.queue_report()["pending_events"], 0)
        self.assertEqual([body["pending_events"] for body in odoo.bodies("service_settings")[:2]], [0, 1])
        (exported,) = odoo.bodies("apply_tracking_batch")
        self.assertEqual([(row["token"], row["hits"]) for row in exported["rows"]], [(token, 1)])
        self.assertRegex(exported["batch_key"], r"^[0-9a-f-]{36}$")

    async def test_failed_refreshes_do_not_stop_delivery(self):
        odoo = FakeOdoo(refresh_workflow_summary=series(Status(500), 60), refresh_audience=series(Status(503), False))
        with self.assertLogs("oducustomer_service", level="WARNING") as logs:
            async with Service(odoo) as service:
                await service.until(lambda: odoo.named("refresh_audience"), message="the audience refresh")
                self.assertEqual(await service.livez(), (200, "ready"))
                await asyncio.sleep(0.2)
        self.assertEqual(logs.output, [
            "WARNING:oducustomer_service:Workflow summary refresh will retry",
            "WARNING:oducustomer_service:Audience refresh will retry",
        ])
        # Both wait for their next period instead of being hammered.
        self.assertEqual(len(odoo.named("refresh_workflow_summary")), 1)
        self.assertEqual(odoo.bodies("refresh_audience"), [{"catalog": True}])


class IngressTest(unittest.IsolatedAsyncioTestCase):
    def identity(self, name, key, scopes=("events",)):
        return dict(sha256=sha(name + "-secret"), scopes=list(scopes), odoo_key=key)

    async def receipt(self, service, name, receipt):
        async with service.client.get(
            service.url("/api/v1/receipts/" + receipt), headers={"Authorization": f"Bearer {name}-secret"}
        ) as response:
            return await response.json()

    async def test_disabled_integration_is_rejected_and_a_refused_one_is_retried(self):
        body = {"event_id": "e1", "profile_external_id": "alex", "name": "seen"}
        receipts = {}
        recovered = False

        def seed(store):
            for actor in ("ghost", "nokey", "revoked", "stale", "healthy"):
                receipts[actor] = store.admit(actor, "events", "e1", body)[1]["id"]

        def apply(call):
            if call.authorization == "Bearer stale-key" and not recovered:
                return Status(401)
            return [dict(id=row["id"], status="applied", result={"event": row["body"]["event_id"]}) for row in call.body["rows"]]

        odoo = FakeOdoo(apply_requests=apply)
        integrations = dict(
            nokey=self.identity("nokey", "  "),
            revoked=self.identity("revoked", "revoked-key", scopes=["sends"]),
            stale=self.identity("stale", "stale-key"),
            healthy=self.identity("healthy", "healthy-key"),
        )
        async with Service(odoo, integrations=integrations, seed=seed) as service:
            clock = LoopClock()

            applied = dict(id=receipts["healthy"], status="applied", result={"event": "e1"})
            await service.until(lambda: len(odoo.named("apply_requests")) == 2, message="both private calls")
            await until_status(self, service, "healthy", receipts, "applied")
            self.assertEqual(await self.receipt(service, "healthy", receipts["healthy"]), applied)
            for name in ("nokey", "revoked"):
                self.assertEqual(
                    await self.receipt(service, name, receipts[name]),
                    dict(id=receipts[name], status="rejected", result="Integration disabled."),
                )
            self.assertEqual((await self.receipt(service, "stale", receipts["stale"]))["status"], "queued")
            await asyncio.sleep(0.2)
            self.assertEqual(len(odoo.named("apply_requests")), 2)
            # The key was renewed in Odoo. The held integration is tried again after five seconds.
            recovered = True
            await clock.advance(5)
            await until_status(self, service, "stale", receipts, "applied")
            await service.stop()
            store = Store(service.path)
            self.addCleanup(store.db.close)
            self.assertEqual(
                store.receipt("ghost", receipts["ghost"]),
                dict(id=receipts["ghost"], status="rejected", result="Integration disabled."),
            )
        calls = odoo.named("apply_requests")
        self.assertEqual([call.authorization for call in calls], ["Bearer stale-key", "Bearer healthy-key", "Bearer stale-key"])
        self.assertEqual({(call.model, call.database) for call in calls}, {("oducustomer.external.ingress", "fixture-db")})
        self.assertEqual(calls[0].body["scope"], "events")
        self.assertEqual([(row["id"], row["body"]) for row in calls[0].body["rows"]], [(receipts["stale"], body)])
        self.assertEqual(calls[0].body, calls[2].body)

    async def test_synchronous_adapter_maps_private_failures(self):
        event = {"event_id": "e1", "profile_external_id": "alex", "name": "seen"}
        odoo = FakeOdoo(track=series({"event": 9}, Status(422), Status(409), Status(403), Status(500), Status(429), DROP))
        integrations = dict(app=self.identity("app", "app-key"))
        async with Service(odoo, integrations=integrations) as service:
            await service.until(lambda: odoo.named("claim_batch"), message="the first cycle")
            answers = []
            for _ in range(7):
                async with service.client.post(
                    service.url("/json/2/oducustomer.event/track"), json=event, headers={"Authorization": "Bearer app-secret"}
                ) as response:
                    answers.append((response.status, await response.json()))
            self.assertEqual(await service.livez(), (200, "ready"))
        declined, unavailable = {"error": "Request declined"}, {"error": "Service unavailable"}
        self.assertEqual(answers, [
            (200, {"event": 9}), (422, declined), (409, declined), (403, declined), (503, unavailable), (503, unavailable),
            (503, unavailable),
        ])
        calls = odoo.named("track")
        self.assertEqual(len(calls), 7)
        self.assertEqual({(call.model, call.authorization, call.database) for call in calls}, {("oducustomer.event", "Bearer app-key", "fixture-db")})
        self.assertEqual(calls[0].body, event)


async def until_status(case, service, name, receipts, expected):
    async def current():
        return (await case.receipt(service, name, receipts[name]))["status"]

    for _ in range(500):
        if await current() == expected:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"Receipt of {name} stayed {await current()}")


class SettingsReportTest(unittest.IsolatedAsyncioTestCase):
    async def test_signup_statistics_and_the_known_logo_are_reported(self):
        key = "a" * 32
        logo = b"\x89PNG logo fixture"
        digest = hashlib.sha256(logo).hexdigest()
        catalog = dict(
            frame={"logo": digest, "footer": "Example Ltd"}, logo_data=base64.b64encode(logo).decode(), logo_type="image/png",
            origin="https://mail.example.test",
            forms={key: dict(title="Join", version="v1", description="News", fields=[
                dict(key="source", label="Source", required=False, parameter="utm_source"),
            ])},
        )
        settings = dict(connections=1, batch_size=10, interval=1)
        odoo = FakeOdoo(service_settings=series(
            dict(settings, signup_catalog=catalog),
            dict(settings, report_ingress_metrics=True, split_wait_queues=True),
            dict(settings, signup_submissions_recorded=True, split_wait_queues=True),
        ))
        async with Service(odoo) as service:
            clock = LoopClock()
            path = service.url(f"/forms/{key}?utm_source=ad")
            await service.until(lambda: odoo.named("claim_batch"), message="the first cycle")
            async with service.client.get(path) as page:
                body = await page.text()
                self.assertEqual(page.status, 200)
                browser = page.cookies[COOKIE].value
            self.assertIn(f'<img class="brand" src="/forms/assets/logo/{digest}" alt="">', body)
            async with service.client.get(service.url("/forms/assets/logo/" + digest)) as image:
                self.assertEqual((image.status, image.content_type, await image.read()), (200, "image/png", logo))
            data = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]+)"', body))
            data.update(email="join@example.test", consent="yes")
            async with service.client.post(path, data=data, headers={"Cookie": f"{COOKIE}={browser}"}) as page:
                self.assertEqual(page.status, 200)
                self.assertIn("Check your email", await page.text())
            await service.until(lambda: service.smtp.messages, message="the confirmation mail")
            (mail,) = service.smtp.messages
            self.assertEqual(mail["To"], "join@example.test")
            self.assertRegex(mail.get_content(), r"https://mail\.example\.test/forms/confirm/[A-Za-z0-9_-]{43}\?lang=en")
            self.assertEqual(service.smtp.requested, [(worker.MAILPIT, 1025)])

            async def report(number, seconds):
                await clock.advance(seconds)
                await service.until(lambda: len(odoo.named("service_settings")) >= number, message=f"report {number}")
                return odoo.bodies("service_settings")[number - 1]

            first = odoo.bodies("service_settings")[0]
            self.assertEqual(
                first, dict(pending_events=0, oldest_age_seconds=None, confirmed_per_minute=0, include_signup_forms=True)
            )
            second = await report(2, 10)
            (submission,) = second["signup_submissions"]
            self.assertEqual((submission["form_key"], submission["tags"]), (key, {"source": "ad"}))
            self.assertRegex(submission["ticket"], r"^[0-9a-f]{64}$")
            self.assertIs(second["include_signup_forms"], False)
            self.assertNotIn("known_logo", second)
            self.assertNotIn("ingress_metrics", second)
            # Odoo did not confirm the statistic, so it is offered again.
            third = await report(3, 10)
            self.assertEqual(third["signup_submissions"], [submission])
            self.assertEqual(set(third["ingress_metrics"]), {"events", "purchases"})
            fourth = await report(4, 11)
            self.assertNotIn("signup_submissions", fourth)
            # Thirty seconds after the catalog the forms are requested again, naming the cached logo.
            self.assertIs(fourth["include_signup_forms"], True)
            self.assertEqual(fourth["known_logo"], digest)
            claims = odoo.bodies("claim_batch")
            self.assertNotIn("events_safe_before", claims[0])
            self.assertIn("events_safe_before", claims[-1])


class ScriptEntryTest(unittest.IsolatedAsyncioTestCase):
    async def test_running_the_file_configures_logging_and_serves_until_cancelled(self):
        loop = asyncio.get_running_loop()
        loop.set_debug(False)
        odoo = FakeOdoo(claim_batch=dict(jobs=[], more_due=False, trace_rows=[[1, "script-entry-trace"]]))
        started = concurrent.futures.Future()
        outcome = []
        root = logging.getLogger()
        handlers, level = root.handlers[:], root.level
        root.handlers[:] = []

        def restore():
            root.handlers[:] = handlers
            root.setLevel(level)

        self.addCleanup(restore)

        class LoopbackSite(web.TCPSite):
            def __init__(self, runner, host, port, **options):
                super().__init__(runner, "127.0.0.1", 0, **options)

            async def start(self):
                await super().start()
                port = self._server.sockets[0].getsockname()[1]
                started.set_result((port, asyncio.get_running_loop(), asyncio.current_task()))

        def script():
            try:
                runpy.run_path(worker.__file__, run_name="__main__")
            except BaseException as exc:
                outcome.append(exc)
                if not started.done():
                    started.set_exception(RuntimeError(f"The script stopped early: {exc!r}"))

        stderr = io.StringIO()
        async with TestServer(odoo.app) as server, aiohttp.ClientSession() as client:
            env = dict(
                ODOO_URL=str(server.make_url("/")), ODOO_API_KEY="script-key", ODOO_DATABASE="script-db",
                INTEGRATION_CONFIG="/nonexistent/integrations.json",
            )
            with (
                tempfile.TemporaryDirectory() as temp,
                patch.object(web, "TCPSite", LoopbackSite),
                patch.dict(os.environ, dict(env, TRACKING_DB=str(Path(temp) / "tracking.sqlite3"))),
            ):
                os.environ.pop("ODOO_BUS_URL", None)
                thread = threading.Thread(target=script, daemon=True)
                with contextlib.redirect_stderr(stderr):
                    thread.start()
                    port, service_loop, main_task = await asyncio.wait_for(asyncio.wrap_future(started), 20)
                livez = f"http://127.0.0.1:{port}/livez"
                try:
                    await until(lambda: "script-entry-trace" in stderr.getvalue(), message="the INFO log line")
                    async with client.get(livez) as response:
                        self.assertEqual((response.status, await response.text()), (200, "ready"))
                    self.assertEqual(root.level, logging.INFO)
                    self.assertIn("INFO:oducustomer_service:OC_TRACE script-entry-trace", stderr.getvalue())
                finally:
                    service_loop.call_soon_threadsafe(main_task.cancel)
                    await loop.run_in_executor(None, thread.join, 20)
                self.assertFalse(thread.is_alive())
                self.assertIsInstance(outcome[0], asyncio.CancelledError)
                with self.assertRaises(aiohttp.ClientConnectionError):
                    await client.get(livez)
                for socket in odoo.sockets:
                    await socket.close()
        first = odoo.calls[0]
        self.assertEqual(
            (first.method, first.authorization, first.database), ("service_settings", "Bearer script-key", "script-db")
        )


if __name__ == "__main__":
    unittest.main()

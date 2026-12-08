"""Async delivery process for the isolated OduCustomer Mailpit stack."""

import asyncio
import html
import json
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4
import logging
import os
import re
import sqlite3
import time
from email.message import EmailMessage
from html.parser import HTMLParser

from aiohttp import web
import aiohttp
import aiosmtplib

from spool import Spool
from gateway import Gateway


MAILPIT = "oduflow-1-svc-oducustomer-mailpit"
LOG = logging.getLogger("oducustomer_service")


def smtp_trace(job, event, outcome=None):
    if job.get("trace_until") is not None and time.time() >= job["trace_until"]:
        return
    if context := job.get("trace"):
        row = dict(
            context,
            event=event,
            origin="service",
            trace_id=uuid4().hex,
            observed_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        )
        if outcome:
            row["outcome"] = outcome
        LOG.info("OC_TRACE %s", json.dumps(row, separators=(",", ":")))


EMAIL_TOKEN = re.compile(r"\{\{(?:name|(event|journey)\.([a-zA-Z0-9_-]+))\}\}")


class PersonalizedBody(HTMLParser):
    """Expand scoped values in text nodes while retaining the template markup."""

    def __init__(self, source, resolve, name):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.resolve = resolve
        self.name = html.escape(name)
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]
        self.parts = []
        self.end = 0

    def handle_data(self, data):
        if self.cdata_elem or not ("{{event." in data or "{{journey." in data):
            return
        line, column = self.getpos()
        start = self.lines[line - 1] + column
        self.parts.append(self.source[self.end : start].replace("{{name}}", self.name))
        self.parts.append(
            EMAIL_TOKEN.sub(
                lambda match: html.escape(self.resolve(match)),
                data,
            )
        )
        self.end = start + len(data)

    def render(self):
        self.feed(self.source)
        self.close()
        self.parts.append(self.source[self.end :].replace("{{name}}", self.name))
        return "".join(self.parts)


def message_for(job):
    address = job["email"].strip()
    if not re.fullmatch(r"[a-zA-Z0-9._+-]+@(?:[a-zA-Z0-9-]+\.)*example\.test", address):
        raise ValueError("Synthetic recipient required")
    msg = EmailMessage()
    msg["From"] = "campaigns@example.test"
    msg["To"] = address
    msg["Message-ID"] = f"<oducustomer-{job['message_ref']}@example.test>"
    def resolve(match):
        namespace, key = match.groups()
        if namespace is None:
            return job["name"]
        if namespace == "event" and "event_values" not in job:
            # Historical templates keep event tokens literal outside event enrollments.
            return match[0]
        return job.get(f"{namespace}_values", {}).get(key, "")

    msg["Subject"] = EMAIL_TOKEN.sub(
        lambda match: " ".join(resolve(match).splitlines()), job["subject"]
    )
    body = job["body"]
    if "{{journey." in body or ("event_values" in job and "{{event." in body):
        content = PersonalizedBody(body, resolve, job["name"]).render()
    else:
        content = body.replace("{{name}}", html.escape(job["name"]))
    url = html.escape(job["preferences"], quote=True)
    msg.set_content(
        content + f'<p><a href="{url}">Email preferences</a></p>', subtype="html"
    )
    return msg


async def run():
    base = os.environ["ODOO_URL"].rstrip("/")
    headers = {
        "Authorization": "Bearer " + os.environ["ODOO_API_KEY"],
        "X-Odoo-Database": os.environ["ODOO_DATABASE"],
    }
    loop = asyncio.get_running_loop()
    last_contact = None

    async def health(request):
        healthy = last_contact is not None and loop.time() - last_contact < 90
        return web.Response(
            text="ready" if healthy else "waiting", status=200 if healthy else 503
        )

    spool = Spool(os.getenv("TRACKING_DB", "/var/lib/oducustomer/tracking.sqlite3"))
    await spool.start()
    activity = asyncio.Event()
    auth_file = Path(os.getenv("INTEGRATION_CONFIG", "/run/worker/integrations.json"))
    gateway = Gateway(
        spool, activity, json.loads(auth_file.read_text()) if auth_file.exists() else {}
    )

    @web.middleware
    async def upstream_errors(request, handler):
        try:
            return await handler(request)
        except aiohttp.ClientResponseError as exc:
            status = exc.status if exc.status in (400, 401, 403, 404, 409, 422) else 503
            return web.json_response(
                {
                    "error": "Request declined"
                    if status < 500
                    else "Service unavailable"
                },
                status=status,
            )
        except (aiohttp.ClientError, sqlite3.Error, OSError, TimeoutError):
            return web.json_response({"error": "Service unavailable"}, status=503)

    app = web.Application(client_max_size=65536, middlewares=[upstream_errors])
    gateway.routes(app)
    app.router.add_get("/livez", health)
    app.router.add_get(
        r"/oducustomer/track/{kind:open|click}/{token:[A-Za-z0-9_-]{43}}", spool.track
    )
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8080).start()
    wake = asyncio.Event()
    bus_ready = asyncio.Event()
    bus = {}
    refresh_at = flush_at = settings_at = catalog_at = claim_at = 0
    summary_at = signup_at = 0
    trace_ack = []
    config = dict(connections=1, batch_size=250, interval=5)
    timeout = aiohttp.ClientTimeout(total=30)

    def session(limit):
        return aiohttp.ClientSession(
            timeout=timeout, connector=aiohttp.TCPConnector(limit=limit)
        )

    client = session(1)
    try:

        async def rpc(
            method, args, *, model="oducustomer.delivery", integration_key=None
        ):
            async with client.post(
                f"{base}/json/2/{model}/{method}",
                headers={**headers, "Authorization": "Bearer " + integration_key}
                if integration_key
                else headers,
                json=args,
                allow_redirects=False,
            ) as response:
                response.raise_for_status()
                return await response.json()

        async def export(key, rows):
            if await rpc("apply_tracking_batch", dict(batch_key=key, rows=rows)):
                await spool.call("ack", key)

        async def deliver(job):
            smtp_trace(job, "smtp.start")
            try:
                message = message_for(job)
            except ValueError:
                outcome, detail = "skipped", "Invalid synthetic envelope or header"
            else:
                try:
                    await asyncio.wait_for(
                        aiosmtplib.send(
                            message,
                            hostname=MAILPIT,
                            port=1025,
                            start_tls=False,
                            timeout=15,
                        ),
                        timeout=30,
                    )
                    outcome, detail = "accepted", ""
                except (aiosmtplib.errors.SMTPRecipientsRefused, aiosmtplib.errors.SMTPSenderRefused,
                        aiosmtplib.errors.SMTPDataError) as exc:
                    outcome, detail = "failed", type(exc).__name__
                except (aiosmtplib.SMTPException, OSError, TimeoutError) as exc:
                    outcome, detail = "unknown", type(exc).__name__
            smtp_trace(job, "smtp.result", outcome)
            return dict(
                delivery_id=job["id"],
                claim=job["claim"],
                outcome=outcome,
                detail=detail,
            )

        async def listen():
            await bus_ready.wait()
            async with session(1) as socket_client:
                while True:
                    try:
                        async with socket_client.ws_connect(
                            base + "/websocket",
                            params={"version": bus["version"]},
                            origin=base,
                            heartbeat=30,
                        ) as ws:
                            await ws.send_json(
                                {
                                    "event_name": "subscribe",
                                    "data": {
                                        "channels": [bus["channel"]],
                                        "last": 0,
                                        "check_outdated": False,
                                    },
                                }
                            )
                            async for event in ws:
                                if event.type == aiohttp.WSMsgType.TEXT:
                                    wake.set()
                                    activity.set()
                    except (aiohttp.ClientError, OSError, TimeoutError):
                        LOG.info("Bus disconnected")
                    await asyncio.sleep(10)

        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(listen())
            tasks.create_task(gateway.signup.send_mail(MAILPIT))
            smtp = None
            sending = {}
            retry_ingress_at = 0

            async def send_group(jobs):
                results = await asyncio.gather(*(deliver(job) for job in jobs))
                activity.set()
                return results

            while True:
                try:
                    activity.clear()
                    if smtp is not None and smtp.done():
                        await rpc("finish_batch", {"results": smtp.result()})
                        smtp = None
                        sending.clear()
                        wake.set()
                    await gateway.pump(rpc, sending)
                    more_ingress = False
                    if loop.time() >= retry_ingress_at and (
                        batch := await spool.call("ingress_batch")
                    ):
                        actor, scope, rows = batch
                        credential = gateway.credentials.get(actor)
                        if credential and scope in credential["scopes"]:
                            try:
                                results = await rpc(
                                    "apply_requests",
                                    {"scope": scope, "rows": rows},
                                    model="oducustomer.external.ingress",
                                    integration_key=credential["odoo_key"],
                                )
                            except (aiohttp.ClientError, OSError, TimeoutError):
                                retry_ingress_at = loop.time() + 5
                            else:
                                await spool.call("finish_ingress", results)
                                more_ingress = True
                        else:
                            await spool.call(
                                "finish_ingress",
                                [
                                    dict(
                                        id=r["id"],
                                        status="rejected",
                                        result="Integration disabled.",
                                    )
                                    for r in rows
                                ],
                            )
                            more_ingress = True
                    if loop.time() >= settings_at:
                        report = await spool.call("queue_report")
                        report["include_signup_forms"] = loop.time() >= signup_at
                        if report["include_signup_forms"] and gateway.frame.get("logo"):
                            report["known_logo"] = gateway.frame["logo"]
                        submissions = await spool.call("signup_stat_batch")
                        if submissions:
                            report["signup_submissions"] = submissions
                        config = await rpc("service_settings", report)
                        if submissions and config.get("signup_submissions_recorded"):
                            await spool.call("signup_stat_ack", [row["ticket"] for row in submissions])
                        if catalog := config.get("signup_catalog"):
                            signup_at = loop.time() + 30
                            gateway.apply_catalog(catalog)
                        if config["connections"] != client.connector.limit:
                            # No RPCs are in flight between waves. Retire excess idle connections.
                            await client.close()
                            client = session(config["connections"])
                        if not bus_ready.is_set():
                            bus.update(await rpc("bus_settings", {}))
                            bus_ready.set()
                        settings_at = loop.time() + 10
                    if loop.time() >= catalog_at:
                        targets = await rpc(
                            "tracking_targets", {"after_id": await spool.call("cursor")}
                        )
                        await spool.call("register", targets, True)
                        catalog_at = loop.time() + (1 if len(targets) == 1000 else 60)
                    if loop.time() >= flush_at:
                        batches = await spool.call(
                            "batches", config["connections"], config["batch_size"]
                        )
                        outcomes = await asyncio.gather(
                            *(export(key, rows) for key, rows in batches),
                            return_exceptions=True,
                        )
                        if any(isinstance(result, Exception) for result in outcomes):
                            LOG.warning("Tracking export will retry")
                        flush_at = loop.time() + config["interval"]
                    if loop.time() >= refresh_at:
                        await rpc("refresh_segments", {})
                        refresh_at = loop.time() + 60
                    jobs = []
                    if smtp is None and (wake.is_set() or loop.time() >= claim_at):
                        wake.clear()
                        progress = await rpc(
                            "claim_batch",
                            {
                                "include_progress": True,
                                "trace_ack": trace_ack,
                                "tracking_pending_since": await spool.call(
                                    "pending_since"
                                ),
                            },
                        )
                        trace_rows = progress.get("trace_rows", [])
                        for _, line in trace_rows:
                            LOG.info("OC_TRACE %s", line)
                        trace_ack = [row_id for row_id, _ in trace_rows]
                        jobs = progress["jobs"]
                        last_contact = loop.time()
                        claim_at = loop.time() + (
                            0
                            if jobs or progress["more_due"] or len(trace_ack) == 250
                            else 10
                        )
                    if jobs:
                        # Commit redirect destinations before SMTP can expose a tracking URL.
                        await spool.call(
                            "register",
                            [t for job in jobs for t in job["tracking_targets"]],
                        )
                        claims = [
                            dict(id=job["id"], claim=job["claim"]) for job in jobs
                        ]
                        allowed = set(await rpc("authorize_batch", dict(claims=claims)))
                        authorized = [job for job in jobs if job["id"] in allowed]
                        for job in jobs:
                            smtp_trace(
                                job,
                                "smtp.authorization",
                                "allowed" if job["id"] in allowed else "declined",
                            )
                        if authorized:
                            smtp = tasks.create_task(send_group(authorized))
                            sending = {
                                job["preferences"].rsplit("/", 1)[-1]: smtp
                                for job in authorized
                            }
                    if loop.time() >= summary_at:
                        try:
                            delay = await rpc("refresh_workflow_summary", {})
                        except (aiohttp.ClientError, OSError, TimeoutError):
                            LOG.warning("Workflow summary refresh will retry")
                            delay = 60
                        summary_at = loop.time() + max(0.1, min(60, delay))
                    if gateway.has_work(sending) or more_ingress:
                        continue
                except (aiohttp.ClientError, OSError, TimeoutError):
                    LOG.warning("Odoo unavailable; tracking ingress remains local")
                    await asyncio.sleep(5)
                    continue
                try:
                    await asyncio.wait_for(
                        activity.wait(),
                        timeout=max(
                            0.01,
                            min(
                                claim_at if smtp is None else float("inf"),
                                settings_at,
                                catalog_at,
                                flush_at,
                                refresh_at,
                                summary_at,
                            )
                            - loop.time(),
                        ),
                    )
                except TimeoutError:
                    pass
    finally:
        await client.close()
        await runner.cleanup()
        await spool.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())

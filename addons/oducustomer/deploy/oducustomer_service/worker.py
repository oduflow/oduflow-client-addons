"""Async delivery process for the isolated OduCustomer Mailpit stack."""

import asyncio
import base64
import hashlib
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
from email.headerregistry import Address
from html.parser import HTMLParser

from aiohttp import web
import aiohttp
import aiosmtplib

from personalization import MAX_REPORT_BYTES, is_synthetic_recipient, render_email, valid_report_pdf
from spool import Spool
from gateway import Gateway
import one_click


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


def report_payload(report):
    """Accept only a server-generated PDF with a fixed, header-safe basename."""
    if not isinstance(report, dict):
        raise ValueError("Missing report")
    filename, content = report.get("filename"), report.get("content")
    if (
        not isinstance(filename, str)
        or not re.fullmatch(r"(?:contact|order|invoice)-[1-9][0-9]{0,9}\.pdf", filename)
        or not isinstance(content, str)
        or len(content) > 4 * ((MAX_REPORT_BYTES + 2) // 3)
    ):
        raise ValueError("Invalid report")
    raw = base64.b64decode(content, validate=True)
    if not valid_report_pdf(raw):
        raise ValueError("Invalid PDF")
    return filename, raw


def attach_report(msg, job):
    if job.get("requires_pdf"):
        filename, raw = report_payload(job.get("pdf"))
        msg.add_attachment(raw, maintype="application", subtype="pdf", filename=filename)


async def prepare_claims(jobs, rpc):
    """Fetch reports before SMTP authorization. A lost RPC leaves a reclaimable lease."""
    claims = []
    for job in jobs:
        claim = dict(id=job["id"], claim=job["claim"])
        if job.get("requires_pdf"):
            try:
                report = await rpc("prepare_pdf", dict(delivery_id=job["id"], claim=job["claim"]))
                if not report:
                    continue
                _, raw = report_payload(report)
            except (ValueError, aiohttp.ClientError, OSError, TimeoutError):
                LOG.warning("PDF unavailable before authorization for delivery %s", job["id"])
                continue
            job["pdf"] = report
            claim["pdf_checksum"] = hashlib.sha256(raw).hexdigest()
        claims.append(claim)
    return claims


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lines = []
        self.href = ""

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3"):
            self.lines.append("\n")
        if tag == "a":
            self.href = dict(attrs).get("href") or ""
        if tag == "img" and (label := dict(attrs).get("alt")):
            self.lines.append(label)

    def handle_endtag(self, tag):
        if tag in ("p", "div", "li", "tr", "h1", "h2", "h3"):
            self.lines.append("\n")
        if tag == "a" and self.href:
            self.lines.append(" <" + self.href + ">")
            self.href = ""
        if tag in ("td", "th"):
            self.lines.append(" ")

    def handle_data(self, data):
        if not self.cdata_elem:
            self.lines.append(data)

    def render(self, content):
        self.feed(content)
        self.close()
        return "\n".join(line.strip() for line in "".join(self.lines).splitlines() if line.strip())


def message_for(job):
    address = job["email"].strip()
    if not is_synthetic_recipient(address):
        raise ValueError("Synthetic recipient required")
    msg = EmailMessage()
    options = job.get("mail_options") or {}
    sender = options.get("from_address") or "campaigns@example.test"
    reply = options.get("reply_address")
    if not is_synthetic_recipient(sender) or (reply and not is_synthetic_recipient(reply)):
        raise ValueError("Synthetic sender required")
    msg["From"] = Address(display_name=options.get("from_name", ""), addr_spec=sender)
    if reply:
        msg["Reply-To"] = reply
    msg["To"] = address
    msg["Message-ID"] = f"<oducustomer-{job['message_ref']}@example.test>"
    msg["Subject"], content = render_email(job["subject"], job["body"], job["name"], job)
    url = html.escape(job["preferences"], quote=True)
    label = html.escape(job.get("preference_label") or "Email preferences")
    content += f'<p><a href="{url}">{label}</a></p>'
    if options.get("include_plain"):
        msg.set_content(_PlainText().render(content))
        msg.add_alternative(content, subtype="html")
    else:
        msg.set_content(content, subtype="html")
    attach_report(msg, job)
    one_click.add_headers(msg, job)
    return msg


def smtp_refusal(exc):
    if isinstance(exc, aiosmtplib.errors.SMTPRecipientsRefused):
        # Each delivery has exactly one envelope recipient.
        exc = next(iter(exc.recipients), None)
    if isinstance(exc, aiosmtplib.errors.SMTPResponseException) and 400 <= exc.code <= 599:
        return {"smtp_code": exc.code, "smtp_reason": exc.message}
    return {}


async def run():
    base = os.environ["ODOO_URL"].rstrip("/")
    bus_base = os.getenv("ODOO_BUS_URL", base).rstrip("/")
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
    one_click.register(app, gateway)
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
    summary_at = signup_at = audience_at = index_at = 0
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

        async def apply_ingress(actor, scope, rows):
            credential = gateway.credentials.get(actor)
            if (
                credential and isinstance(credential.get("scopes"), list)
                and scope in credential["scopes"]
                and isinstance(credential.get("odoo_key"), str) and credential["odoo_key"].strip()
            ):
                try:
                    results = await rpc(
                        "apply_requests", {"scope": scope, "rows": rows},
                        model="oducustomer.external.ingress",
                        integration_key=credential["odoo_key"],
                    )
                except (aiohttp.ClientError, OSError, TimeoutError):
                    return False
            else:
                results = [
                    dict(id=row["id"], status="rejected", result="Integration disabled.")
                    for row in rows
                ]
            await spool.call("finish_ingress", results)
            return True

        async def export(key, rows):
            if await rpc("apply_tracking_batch", dict(batch_key=key, rows=rows)):
                await spool.call("ack", key)

        async def deliver(job):
            smtp_trace(job, "smtp.start")
            response_fields = {}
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
                    # aiosmtplib returns from DATA only after the final 250 reply.
                    response_fields = {"smtp_code": 250}
                    outcome, detail = "accepted", ""
                except (
                    aiosmtplib.errors.SMTPConnectResponseError,
                    aiosmtplib.errors.SMTPHeloError,
                    aiosmtplib.errors.SMTPAuthenticationError,
                    aiosmtplib.errors.SMTPSenderRefused,
                    aiosmtplib.errors.SMTPRecipientsRefused,
                    aiosmtplib.errors.SMTPDataError,
                ) as exc:
                    outcome, detail = "failed", type(exc).__name__
                    response_fields = smtp_refusal(exc)
                except (aiosmtplib.SMTPException, OSError, TimeoutError) as exc:
                    outcome, detail = "unknown", type(exc).__name__
                    response_fields = smtp_refusal(exc)
            smtp_trace(job, "smtp.result", outcome)
            return dict(
                delivery_id=job["id"],
                claim=job["claim"],
                outcome=outcome,
                detail=detail,
                **response_fields,
            )

        async def listen():
            await bus_ready.wait()
            async with session(1) as socket_client:
                while True:
                    try:
                        async with socket_client.ws_connect(
                            bus_base + "/websocket",
                            params={"version": bus["version"]},
                            origin=bus_base,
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
            preparing = None
            smtp = None
            sending = {}
            ingress_retry = {}

            async def send_group(jobs):
                results = await asyncio.gather(*(deliver(job) for job in jobs))
                activity.set()
                return results

            async def prepare_group(jobs):
                # Keep the gateway responsive while Odoo renders one document at a time.
                claims = await prepare_claims(jobs, rpc)
                activity.set()
                return jobs, claims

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
                    for actor in [a for a, at in ingress_retry.items() if at <= loop.time()]:
                        del ingress_retry[actor]
                    if batches := await spool.call(
                        "ingress_batches", config["connections"], tuple(ingress_retry)
                    ):
                        applied = await asyncio.gather(*(apply_ingress(*b) for b in batches))
                        if not all(applied):
                            # Only this integration waits. An expired key or a refused
                            # batch must not hold back commands from the others.
                            ingress_retry[batches[0][0]] = loop.time() + 5
                        more_ingress = True
                    if loop.time() >= settings_at:
                        report = await spool.call("queue_report", config.get("report_ingress_metrics", False))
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
                        if preparing is None and config["connections"] != client.connector.limit:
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
                    if preparing is None and smtp is None and (wake.is_set() or loop.time() >= claim_at):
                        wake.clear()
                        progress = await rpc(
                            "claim_batch",
                            {
                                "include_progress": True,
                                "trace_ack": trace_ack,
                                **await spool.wait_cutoffs(config.get("split_wait_queues", False)),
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
                        if any(job.get("requires_pdf") for job in jobs):
                            preparing = tasks.create_task(prepare_group(jobs))
                            jobs = []
                        else:
                            claims = await prepare_claims(jobs, rpc)
                    if preparing is not None and preparing.done():
                        jobs, claims = preparing.result()
                        preparing = None
                    if jobs:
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
                    if loop.time() >= audience_at:
                        catalog = loop.time() >= index_at
                        try:
                            more = await rpc("refresh_audience", {"catalog": catalog})
                            if catalog:
                                index_at = loop.time() + 300
                            audience_at = loop.time() + (0.25 if more else 30)
                        except (aiohttp.ClientError, OSError, TimeoutError):
                            LOG.warning("Audience refresh will retry")
                            audience_at = loop.time() + 30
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
                                claim_at if smtp is None and preparing is None else float("inf"),
                                settings_at,
                                catalog_at,
                                flush_at,
                                refresh_at,
                                summary_at,
                                audience_at,
                                *ingress_retry.values(),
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

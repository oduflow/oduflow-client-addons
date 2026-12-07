"""Async delivery process for the isolated OduCustomer Mailpit stack."""

import asyncio
import html
import logging
import os
import re
from email.message import EmailMessage

from aiohttp import web
import aiohttp
import aiosmtplib

from spool import Spool

MAILPIT = "oduflow-1-svc-oducustomer-mailpit"
LOG = logging.getLogger("oducustomer_service")


def message_for(job):
    address = job["email"].strip()
    if not re.fullmatch(r"[a-zA-Z0-9._+-]+@(?:[a-zA-Z0-9-]+\.)*example\.test", address):
        raise ValueError("Synthetic recipient required")
    msg = EmailMessage()
    msg["From"] = "campaigns@example.test"
    msg["To"] = address
    msg["Message-ID"] = f"<oducustomer-{job['message_ref']}@example.test>"
    msg["Subject"] = job["subject"].replace("{{name}}", job["name"])
    content = job["body"].replace("{{name}}", html.escape(job["name"]))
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
    app = web.Application()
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
    config = dict(connections=1, batch_size=250, interval=5)
    timeout = aiohttp.ClientTimeout(total=30)

    def session(limit):
        return aiohttp.ClientSession(
            timeout=timeout, connector=aiohttp.TCPConnector(limit=limit)
        )

    client = session(1)
    try:

        async def rpc(method, args):
            async with client.post(
                f"{base}/json/2/oducustomer.delivery/{method}",
                headers=headers,
                json=args,
                allow_redirects=False,
            ) as response:
                response.raise_for_status()
                return await response.json()

        async def export(key, rows):
            if await rpc("apply_tracking_batch", dict(batch_key=key, rows=rows)):
                await spool.call("ack", key)

        async def deliver(job):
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
                except (aiosmtplib.SMTPException, OSError, TimeoutError) as exc:
                    outcome, detail = "unknown", type(exc).__name__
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
                    except (aiohttp.ClientError, OSError, TimeoutError):
                        LOG.info("Bus disconnected")
                    await asyncio.sleep(10)

        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(listen())
            while True:
                try:
                    if loop.time() >= settings_at:
                        config = await rpc(
                            "service_settings",
                            {"pending_events": await spool.call("pending_events")},
                        )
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
                    if wake.is_set() or loop.time() >= claim_at:
                        wake.clear()
                        jobs = await rpc(
                            "claim_batch",
                            {
                                "tracking_pending_since": await spool.call(
                                    "pending_since"
                                )
                            },
                        )
                        last_contact = loop.time()
                        claim_at = loop.time() + (0 if jobs else 10)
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
                        results = await asyncio.gather(
                            *(deliver(job) for job in jobs if job["id"] in allowed)
                        )
                        if results:
                            await rpc("finish_batch", dict(results=results))
                        continue
                except (aiohttp.ClientError, OSError, TimeoutError):
                    LOG.warning("Odoo unavailable; tracking ingress remains local")
                    await asyncio.sleep(5)
                    continue
                try:
                    await asyncio.wait_for(
                        wake.wait(),
                        timeout=max(
                            0.01,
                            min(claim_at, settings_at, catalog_at, flush_at, refresh_at)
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

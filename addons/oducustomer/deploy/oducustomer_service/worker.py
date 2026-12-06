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

MAILPIT = "oduflow-1-svc-oducustomer-mailpit"
LOG = logging.getLogger("oducustomer_service")


def message_for(job):
    address = job["email"].strip()
    if not re.fullmatch(r"[a-zA-Z0-9._+-]+@(?:[a-zA-Z0-9-]+\.)*example\.test", address):
        raise ValueError("Synthetic recipient required")
    msg = EmailMessage()
    msg["From"] = "campaigns@example.test"
    msg["To"] = address
    msg["Message-ID"] = f"<oducustomer-{job['claim']}@example.test>"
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

    app = web.Application()
    app.router.add_get("/livez", health)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8080).start()
    wake = asyncio.Event()
    refresh_at = 0
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as client:

        async def rpc(method, args):
            async with client.post(
                f"{base}/json/2/oducustomer.delivery/{method}",
                headers=headers,
                json=args,
                allow_redirects=False,
            ) as response:
                response.raise_for_status()
                return await response.json()

        async def deliver(job):
            try:
                message = message_for(job)
            except ValueError:
                outcome, detail = "skipped", "Invalid synthetic envelope or header"
            else:
                if not await rpc(
                    "authorize_send", dict(delivery_id=job["id"], claim=job["claim"])
                ):
                    return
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
            await rpc(
                "finish",
                dict(
                    delivery_id=job["id"],
                    claim=job["claim"],
                    outcome=outcome,
                    detail=detail,
                ),
            )

        async def listen():
            while True:
                try:
                    settings = await rpc("bus_settings", {})
                    async with client.ws_connect(
                        base + "/websocket",
                        params={"version": settings["version"]},
                        origin=base,
                        heartbeat=30,
                    ) as ws:
                        await ws.send_json(
                            {
                                "event_name": "subscribe",
                                "data": {
                                    "channels": [settings["channel"]],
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
                wake.clear()
                try:
                    if loop.time() >= refresh_at:
                        await rpc("refresh_segments", {})
                        refresh_at = loop.time() + 60
                    jobs = await rpc("claim_batch", {})
                    last_contact = loop.time()
                    results = await asyncio.gather(
                        *(deliver(job) for job in jobs), return_exceptions=True
                    )
                    if any(isinstance(result, Exception) for result in results):
                        LOG.warning("Some delivery results could not be recorded")
                    if jobs:
                        continue
                except (aiohttp.ClientError, OSError, TimeoutError):
                    LOG.warning("Odoo unavailable during claim")
                try:
                    await asyncio.wait_for(wake.wait(), timeout=10)
                except TimeoutError:
                    pass


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())

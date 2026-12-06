"""Async delivery process for the isolated OduCustomer Mailpit stack."""
import asyncio
import html
import logging
import os
import re
from email.message import EmailMessage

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
    msg["Message-ID"] = f'<oducustomer-{job["claim"]}@example.test>'
    msg["Subject"] = job["subject"].replace("{{name}}", job["name"])
    msg.set_content(job["body"].replace("{{name}}", html.escape(job["name"])), subtype="html")
    return msg


async def run():
    base = os.environ["ODOO_URL"].rstrip("/")
    headers = {"Authorization": "Bearer " + os.environ["ODOO_API_KEY"],
               "X-Odoo-Database": os.environ["ODOO_DATABASE"]}
    wake = asyncio.Event()
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as client:
        async def rpc(method, args):
            async with client.post(f"{base}/json/2/oducustomer.delivery/{method}",
                                   headers=headers, json=args, allow_redirects=False) as response:
                response.raise_for_status()
                return await response.json()

        async def deliver(job):
            try:
                message = message_for(job)
            except ValueError:
                outcome, detail = "skipped", "Invalid synthetic envelope or header"
            else:
                try:
                    await asyncio.wait_for(aiosmtplib.send(message, hostname=MAILPIT, port=1025,
                                                          start_tls=False, timeout=15), timeout=30)
                    outcome, detail = "accepted", ""
                except (aiosmtplib.SMTPException, OSError, TimeoutError) as exc:
                    outcome, detail = "unknown", type(exc).__name__
            await rpc("finish", dict(delivery_id=job["id"], claim=job["claim"], outcome=outcome, detail=detail))

        async def listen():
            while True:
                try:
                    settings = await rpc("bus_settings", {})
                    async with client.ws_connect(base + "/websocket", params={"version": settings["version"]},
                                                 heartbeat=30) as ws:
                        await ws.send_json({"event_name": "subscribe",
                                            "data": {"channels": [settings["channel"]], "last": 0}})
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
                    jobs = await rpc("claim_batch", {})
                    results = await asyncio.gather(*(deliver(job) for job in jobs), return_exceptions=True)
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

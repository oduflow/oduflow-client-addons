import asyncio
import unittest
from unittest.mock import AsyncMock

from aiosmtplib.email import flatten_message
from aiohttp import FormData, web
from aiohttp.test_utils import TestClient, TestServer

from gateway import Gateway
from one_click import register
from worker import message_for

TOKEN = "a" * 32 + "." + "b" * 43
PATH = "/oducustomer/preferences/unsubscribe/" + TOKEN
ORIGIN = "https://mail.example.test"
COMMAND = {"List-Unsubscribe": "One-Click"}


class TestOneClick(unittest.IsolatedAsyncioTestCase):
    def test_wire_headers_only_on_marketing_mail(self):
        job = dict(
            name="Ada",
            email="optout@example.test",
            message_ref="a" * 32,
            preferences=ORIGIN + "/oducustomer/preferences/" + "c" * 43,
            subject="Wiadomości",
            body="<p>News</p>",
            mail_options={"include_plain": True},
        )
        self.assertNotIn("List-Unsubscribe", message_for(job))
        message = message_for(dict(job, one_click_url=ORIGIN + PATH))
        headers, body = flatten_message(message).split(b"\r\n\r\n", 1)
        self.assertIn(f"List-Unsubscribe: <{ORIGIN}{PATH}>".encode(), headers)
        self.assertIn(b"List-Unsubscribe-Post: List-Unsubscribe=One-Click", headers)
        self.assertNotIn(b"c" * 43, headers)
        self.assertNotIn(TOKEN.encode(), body)
        self.assertNotIn(b"/track/", headers)
        for link in (
            job["preferences"],
            "https://private.example.test" + PATH,
            ORIGIN + PATH + "\r\nX: bad",
        ):
            with self.assertRaises(ValueError):
                message_for(dict(job, one_click_url=link))

    async def asyncSetUp(self):
        self.gateway = Gateway(None, asyncio.Event(), {})
        app = web.Application(client_max_size=65536)
        register(app, self.gateway)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def test_get_invalid_command_and_overload(self):
        for method in ("GET", "HEAD"):
            self.assertEqual((await self.client.request(method, PATH)).status, 405)
        self.assertEqual((await self.client.post(PATH, json=COMMAND)).status, 415)
        for data in (
            {"List-Unsubscribe": "no"},
            {**COMMAND, "subscribe": "yes"},
            list(COMMAND.items()) * 2,
        ):
            self.assertEqual((await self.client.post(PATH, data=data)).status, 400)
        self.assertFalse(self.gateway.pending)
        self.gateway.waiters = 256
        self.assertEqual((await self.client.post(PATH, data=COMMAND)).status, 503)

    async def test_serializes_smtp_and_awaits_private_commit(self):
        pref = "c" * 43
        self.gateway.remember(pref, {"subscribed": True})
        rpc = AsyncMock(return_value=pref)
        task = asyncio.create_task(self.client.post(PATH, data=COMMAND))
        await asyncio.wait_for(self.gateway.activity.wait(), 2)
        smtp = asyncio.get_running_loop().create_future()
        await self.gateway.pump(rpc, {pref: smtp})
        rpc.assert_not_awaited()
        self.assertFalse(task.done())
        smtp.set_result(True)
        await self.gateway.pump(rpc, {pref: smtp})
        response = await task
        rpc.assert_awaited_once_with("one_click_unsubscribe", {"token": TOKEN})
        self.assertEqual(response.status, 204)
        self.assertEqual(await response.read(), b"")
        self.assertNotIn(pref, self.gateway.cache)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertNotIn("Set-Cookie", response.headers)

        form = FormData()
        form.add_field("List-Unsubscribe", "One-Click", content_type="text/plain")
        self.gateway.submit = AsyncMock(return_value=False)
        self.assertEqual((await self.client.post(PATH, data=form)).status, 204)
        self.gateway.submit.assert_awaited_once_with("one_click", {"token": TOKEN})
        self.gateway.submit.side_effect = web.HTTPServiceUnavailable()
        self.assertEqual((await self.client.post(PATH, data=COMMAND)).status, 503)

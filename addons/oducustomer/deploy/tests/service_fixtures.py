"""Loopback-only doubles shared by the service edge tests. Nothing here needs a network."""

import asyncio
import contextlib
from email import policy
from email.parser import BytesParser
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

import aiohttp
import aiosmtplib
from aiohttp import web
from aiohttp.test_utils import TestServer

from spool import Store


async def until(predicate, timeout=10, message="the expected state"):
    """Poll on the wall clock, so a moved loop clock cannot shorten the wait."""
    deadline = time.monotonic() + timeout
    while True:
        if value := predicate():
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"Timed out waiting for {message}")
        await asyncio.sleep(0.01)


class LoopClock:
    """Move the running loop's clock forward instead of waiting out production timers.

    Every timer of the service (asyncio.sleep, asyncio.timeout, wait_for and the
    loop.time() deadlines of the worker) reads this one clock.
    """

    def __init__(self):
        self.loop = asyncio.get_running_loop()
        # A jump would otherwise be reported as one very slow callback.
        self.loop.set_debug(False)
        self.offset = 0.0
        real = self.loop.time
        self.loop.time = lambda: real() + self.offset

    async def advance(self, seconds):
        self.offset += seconds
        await asyncio.sleep(0)


class Status:
    """A bare HTTP status from the fake Odoo."""

    def __init__(self, code):
        self.code = code


DROP = object()  # the fake Odoo closes the connection without a reply


def series(*replies):
    """Give each reply once, then keep giving the last one."""
    remaining = list(replies)

    def reply(call):
        return remaining.pop(0) if len(remaining) > 1 else remaining[0]

    return reply


class FakeOdoo:
    """The private JSON-2 endpoint and the bus websocket of Odoo."""

    DEFAULTS = dict(
        service_settings=dict(connections=1, batch_size=10, interval=1),
        bus_settings=dict(channel="qa-channel", version="qa-version"),
        claim_batch=dict(jobs=[], more_due=False),
        tracking_targets=[],
        refresh_workflow_summary=60,
        refresh_audience=False,
    )

    def __init__(self, **replies):
        self.replies = {**self.DEFAULTS, **replies}
        self.calls = []
        self.available = True
        self.bus_available = True
        self.bus_requests = []
        self.subscriptions = []
        self.sockets = []
        self.app = web.Application()
        self.app.router.add_post("/json/2/{model}/{method}", self._rpc)
        self.app.router.add_get("/websocket", self._bus)

    def named(self, method):
        return [call for call in self.calls if call.method == method]

    def bodies(self, method):
        return [call.body for call in self.named(method)]

    async def _rpc(self, request):
        call = SimpleNamespace(
            method=request.match_info["method"],
            model=request.match_info["model"],
            body=await request.json(),
            authorization=request.headers.get("Authorization"),
            database=request.headers.get("X-Odoo-Database"),
        )
        self.calls.append(call)
        if not self.available:
            return web.Response(status=503)
        reply = self.replies.get(call.method, True)
        if callable(reply):
            reply = reply(call)
            if asyncio.iscoroutine(reply):
                reply = await reply
        if reply is DROP:
            request.transport.close()
            return web.Response()
        if isinstance(reply, Status):
            return web.Response(status=reply.code)
        return web.json_response(reply)

    async def _bus(self, request):
        self.bus_requests.append(
            dict(version=request.query.get("version"), origin=request.headers.get("Origin"))
        )
        if not self.bus_available:
            return web.Response(status=503)
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        self.sockets.append(socket)
        async for message in socket:
            if message.type == aiohttp.WSMsgType.TEXT:
                self.subscriptions.append(json.loads(message.data))
        return socket


class FakeSMTP:
    """A minimal SMTP peer. The local part of the recipient selects the scripted reply:

    refused*  -> 550 at RCPT TO          rejected* -> 554 after the message data
    dropped*  -> connection closed at DATA, anything else is accepted with 250.
    """

    def __init__(self):
        self.messages = []
        self.requested = []
        self.sessions = 0

    async def __aenter__(self):
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        await self.stop()

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    def to(self, address):
        return [message for message in self.messages if message["To"] == address]

    async def _serve(self, reader, writer):
        async def say(line):
            writer.write(line.encode() + b"\r\n")
            await writer.drain()

        self.sessions += 1
        recipients = []
        try:
            await say("220 fake ESMTP")
            while line := await reader.readline():
                command = line.decode().strip()
                verb = command.upper()
                if verb.startswith(("EHLO", "HELO")):
                    await say("250 fake")
                elif verb.startswith("MAIL FROM:"):
                    recipients = []
                    await say("250 2.1.0 Sender accepted")
                elif verb.startswith("RCPT TO:"):
                    address = command[8:].strip().split()[0].strip("<>")
                    if address.startswith("refused"):
                        await say("550 5.1.1 Mailbox unavailable")
                    else:
                        recipients.append(address)
                        await say("250 2.1.5 Recipient accepted")
                elif verb == "DATA":
                    if any(address.startswith("dropped") for address in recipients):
                        return
                    await say("354 End data with <CR><LF>.<CR><LF>")
                    data = await reader.readuntil(b"\r\n.\r\n")
                    if any(address.startswith("rejected") for address in recipients):
                        await say("554 5.7.1 Message rejected")
                    else:
                        self.messages.append(
                            BytesParser(policy=policy.default).parsebytes(data[:-3])
                        )
                        await say("250 2.0.0 Queued")
                elif verb == "RSET":
                    await say("250 2.0.0 Reset")
                elif verb == "QUIT":
                    await say("221 2.0.0 Bye")
                    return
                else:
                    await say("502 5.5.1 Not implemented")
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    @contextlib.contextmanager
    def redirected(self):
        """Hand the real aiosmtplib client to this peer and record the requested target.

        The service names a fixed Mailpit host and port 1025. Only that address is
        replaced; the SMTP conversation itself is real.
        """
        real = aiosmtplib.send

        async def send(message, **options):
            self.requested.append((options.get("hostname"), options.get("port")))
            return await real(message, **{**options, "hostname": "127.0.0.1", "port": self.port})

        with patch.object(aiosmtplib, "send", send):
            yield self


class Service:
    """The real worker.run() coroutine with a fake Odoo and SMTP peer.

    The public listener is moved from 0.0.0.0:8080 to an ephemeral loopback port.
    """

    def __init__(self, odoo=None, *, integrations=None, seed=None, bus_url=None):
        self.odoo = odoo or FakeOdoo()
        self.integrations = integrations
        self.seed = seed
        self.bus_url = bus_url
        self.requested_bind = None
        self.port = None
        self.task = None

    async def __aenter__(self):
        import worker

        asyncio.get_running_loop().set_debug(False)
        self.stack = contextlib.AsyncExitStack()
        try:
            temp = self.stack.enter_context(tempfile.TemporaryDirectory())
            self.path = str(Path(temp) / "tracking.sqlite3")
            config = Path(temp) / "integrations.json"
            if self.integrations is not None:
                config.write_text(json.dumps(self.integrations))
            if self.seed:
                store = Store(self.path)
                try:
                    self.seed(store)
                finally:
                    store.db.close()
            server = await self.stack.enter_async_context(TestServer(self.odoo.app))
            self.stack.push_async_callback(self._close_bus)
            self.odoo_url = str(server.make_url("/")).rstrip("/")
            self.smtp = await self.stack.enter_async_context(FakeSMTP())
            self.stack.enter_context(self.smtp.redirected())
            service = self

            class LoopbackSite(web.TCPSite):
                def __init__(self, runner, host, port, **options):
                    service.requested_bind = (host, port)
                    super().__init__(runner, "127.0.0.1", 0, **options)

                async def start(self):
                    await super().start()
                    service.port = self._server.sockets[0].getsockname()[1]

            self.stack.enter_context(patch.object(web, "TCPSite", LoopbackSite))
            env = dict(
                ODOO_URL=self.odoo_url + "/",
                ODOO_API_KEY="worker-key",
                ODOO_DATABASE="fixture-db",
                TRACKING_DB=self.path,
                INTEGRATION_CONFIG=str(config),
            )
            if self.bus_url:
                env["ODOO_BUS_URL"] = self.bus_url(self.odoo_url)
            self.stack.enter_context(patch.dict(os.environ, env))
            if not self.bus_url:
                os.environ.pop("ODOO_BUS_URL", None)
            self.client = await self.stack.enter_async_context(aiohttp.ClientSession())
            self.task = asyncio.create_task(worker.run())
            self.stack.push_async_callback(self.stop)
            await self.until(lambda: self.port, message="the public listener")
            self.base = f"http://127.0.0.1:{self.port}"
        except BaseException:
            await self.stack.aclose()
            raise
        return self

    async def __aexit__(self, *exc):
        await self.stack.aclose()

    async def _close_bus(self):
        for socket in self.odoo.sockets:
            await socket.close()

    async def until(self, predicate, timeout=10, message="the expected state"):
        def check():
            if self.task.done():
                self.task.result()
                raise AssertionError("The service stopped")
            return predicate()

        return await until(check, timeout, message)

    async def stop(self):
        """Cancel the service like a container stop and wait for its cleanup."""
        self.task.cancel()
        (outcome,) = await asyncio.gather(self.task, return_exceptions=True)
        if not isinstance(outcome, asyncio.CancelledError):
            raise AssertionError(f"The service failed: {outcome!r}")

    def url(self, path):
        return self.base + path

    async def livez(self):
        async with self.client.get(self.url("/livez")) as response:
            return response.status, await response.text()

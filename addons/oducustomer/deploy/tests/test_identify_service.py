import asyncio
import hashlib
import tempfile
import unittest
from unittest.mock import AsyncMock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import Gateway
from spool import Store


class IdentifyServiceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = tmp.name + "/ingress.sqlite"
        self.store = Store(self.path)
        self.addCleanup(lambda: self.store.db.close())
        self.body = dict(request_id="first", external_id="alex", email="alex@example.test",
                         attributes={"plan": "trial", "prefs": {"locale": "pl"}})
        self.auth = {"Authorization": "Bearer app"}
        self.route = "/api/v1/identify"

        async def submit(operation, *args):
            return getattr(self.store, operation)(*args)

        self.spool = AsyncMock()
        self.spool.call.side_effect = submit
        credentials = {
            name: dict(sha256=hashlib.sha256(name.encode()).hexdigest(), scopes=scopes, odoo_key="private")
            for name, scopes in (("app", ["identify"]), ("other", ["identify"]), ("sender", ["sends"]),
                                 ("malformed", "identify"))
        }
        gateway = Gateway(self.spool, asyncio.Event(), credentials)
        app = web.Application(client_max_size=65536)
        gateway.routes(app)
        self.client = TestClient(TestServer(app))

    async def test_invalid_requests_never_queued(self):
        async with self.client as client:
            post = client.post
            self.assertEqual((await post(self.route, json=self.body)).status, 401)
            for identity in ("sender", "malformed"):
                response = await post(self.route, json=self.body, headers={"Authorization": "Bearer " + identity})
                self.assertEqual(response.status, 403)
            self.assertEqual((await post("/json/2/oducustomer.profile/create", headers=self.auth, json=self.body)).status, 404)
            self.assertEqual((await post(self.route, headers=self.auth, data="{}")).status, 400)
            for data in ('{"request_id":"a","request_id":"b","external_id":"a","name":"a"}',
                         '{"request_id":"a","external_id":"a","attributes":{"a":1,"a":2}}', '["invalid"]',
                         '{"request_id":"a","external_id":"a","attributes":{"plan":NaN}}'):
                response = await post(self.route, headers={**self.auth, "Content-Type": "application/json"}, data=data)
                self.assertEqual(response.status, 400)
            for changes in (dict(request_id=" "), dict(external_id=True), dict(email="real@example.com"), dict(email="K@example.test"),
                            dict(email="a@example.test.com"), dict(email="Name <a@example.test>"), dict(subscribed=True),
                            dict(attributes={"api_key": "abc"}), dict(attributes={"topic_ids": []}),
                            dict(attributes={"prefs": {"consent": True}}), dict(attributes={"deep": [[[[[[1]]]]]]}),
                            dict(attributes={"many": list(range(65))}), dict(attributes={"a": [1] * 64, "b": [2] * 64,
                                                                                         "c": [3] * 64, "d": [4] * 64}),
                            dict(attributes={"x": "a\0b"}), dict(attributes={"x": ["abc" * 1300] * 10})):
                response = await post(self.route, headers=self.auth, json=dict(self.body, **changes))
                self.assertEqual(response.status, 400)
            self.spool.call.assert_not_called()

    async def test_queue_recovery_expiry_and_private_conflict(self):
        async with self.client as client:
            async def submit(body):
                return await client.post(self.route, headers=self.auth, json=body)
            response = await submit(self.body)
            self.assertEqual(response.status, 202)
            receipt = await response.json()
            location = response.headers["Location"]
            self.assertEqual((await client.get(location, headers={"Authorization": "Bearer other"})).status, 404)
            self.store.db.close()
            self.store = Store(self.path)
            retry = await submit(dict(reversed(list(self.body.items()))))
            self.assertEqual(retry.status, 200)
            self.assertEqual(await retry.json(), receipt)
            changed = dict(self.body, name="Different")
            self.assertEqual((await submit(changed)).status, 409)
            (actor, scope, rows), = self.store.ingress_batches(4)
            self.assertEqual((actor, scope, rows[0]["body"]), ("app", "identify", self.body))
            applied = dict(id=receipt["id"], status="applied", result={"operation": "created"})
            self.store.finish_ingress([applied])
            self.assertEqual(await (await client.get(location, headers=self.auth)).json(), applied)
            self.store.db.execute("UPDATE ingress SET completed=unixepoch()-604802")
            self.store.finish_ingress([])
            self.assertEqual((await client.get(location, headers=self.auth)).status, 404)
            self.assertEqual((await submit(changed)).status, 409)
            fresh = await submit(self.body)
            self.assertEqual(fresh.status, 202)
            conflict = dict(id=(await fresh.json())["id"], status="conflict", result={"code": 409})
            self.store.finish_ingress([conflict])
            result = await client.get(fresh.headers["Location"], headers=self.auth)
            self.assertEqual(result.status, 409)
            self.assertEqual(await result.json(), conflict)
            self.assertEqual((await submit(self.body)).status, 409)

    async def test_serial_batches_per_actor(self):
        async with self.client:
            for i in range(33):
                body = dict(self.body, request_id=str(i))
                self.assertEqual(self.store.admit("app", "identify", str(i), body)[0], 202)
            self.assertEqual(self.store.admit("other", "identify", "0", dict(self.body, request_id="0"))[0], 202)
            for actor, expected in (("app", range(32)), ("app", [32]), ("other", [0])):
                (owner, scope, rows), = self.store.ingress_batches(4)
                self.assertEqual((owner, scope), (actor, "identify"))
                self.assertEqual([r["body"]["request_id"] for r in rows], list(map(str, expected)))
                self.store.finish_ingress([dict(id=r["id"], status="applied", result={}) for r in rows])

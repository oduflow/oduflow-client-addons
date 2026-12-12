import asyncio
import hashlib
import tempfile
import unittest
from unittest.mock import AsyncMock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import Gateway
from spool import Store


class TransactionalHttpTest(unittest.IsolatedAsyncioTestCase):
    async def test_authorized_async_only_single_recipient_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp + "/ingress.sqlite")
            self.addCleanup(store.db.close)

            async def submit(operation, *args):
                return getattr(store, operation)(*args)

            spool = AsyncMock()
            spool.call.side_effect = submit
            credentials = {
                name: dict(sha256=hashlib.sha256(name.encode()).hexdigest(), scopes=[scope])
                for name, scope in (("app", "transactional"), ("other", "transactional"), ("generic", "sends"))
            }
            gateway = Gateway(spool, asyncio.Event(), credentials)
            app = web.Application()
            gateway.routes(app)
            path = "/api/v1/transactional"
            headers = {"Authorization": "Bearer app"}
            body = dict(template="order.confirmed", recipient="alex", request_id="1", data={"order": "A"})
            async with TestClient(TestServer(app)) as client:
                self.assertEqual((await client.post(path, json=body)).status, 401)
                self.assertEqual((await client.post(path, headers={"Authorization": "Bearer generic"}, json=body)).status, 403)
                self.assertEqual((await client.post("/json/2/oducustomer.transactional/send", headers=headers, json=body)).status, 404)
                for changes in ({"recipient": ""}, {"recipient": ["alex"]}, {"template": "not valid"},
                                {"campaign_id": 1}, {"request_id": None}, {"data": []}, {"data": {"note": "\0"}}):
                    response = await client.post(path, json=dict(body, **changes), headers=headers)
                    self.assertEqual(response.status, 400, changes)
                spool.call.assert_not_called()
                first = await client.post(path, json=body, headers=headers)
                self.assertEqual(first.status, 202)
                receipt = await first.json()
                self.assertEqual(receipt["status"], "queued")
                location = first.headers["Location"]
                self.assertEqual((await client.get(location, headers={"Authorization": "Bearer other"})).status, 404)
                retry = await client.post(path, json=body, headers=headers)
                self.assertEqual(retry.status, 200)
                self.assertEqual(await retry.json(), receipt)
                conflict = await client.post(path, json=dict(body, data={"order": "B"}), headers=headers)
                self.assertEqual(conflict.status, 409)
                (actor, scope, rows), = store.ingress_batches(2)
                self.assertEqual((actor, scope), ("app", "transactional"))
                self.assertEqual([row["body"] for row in rows], [body])
                applied = dict(id=receipt["id"], status="applied", result={"request_id": 41, "enrolled": 1})
                store.finish_ingress([applied])
                self.assertEqual(await (await client.get(location, headers=headers)).json(), applied)

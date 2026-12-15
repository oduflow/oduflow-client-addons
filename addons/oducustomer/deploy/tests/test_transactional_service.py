import asyncio
import base64
import hashlib
import tempfile
import unittest
from email import policy
from email.parser import BytesParser
from unittest.mock import AsyncMock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import Gateway
from spool import Store
from worker import message_for, prepare_claims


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


class TransactionalReportTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.binary = b"%PDF-1.6\n\xff\x00\n%%EOF"
        self.report = dict(filename="invoice-10.pdf", content=base64.b64encode(self.binary).decode())
        self.job = dict(
            id=5, claim="private", name="Alex", email="alex@example.test", message_ref="receipt",
            preferences="https://example.test/profile", subject="Receipt", body="<p>Hi {{name}}</p>",
            requires_pdf=True, mail_options=dict(include_plain=True),
        )

    async def test_report_claim_and_multipart_message(self):
        rpc = AsyncMock(return_value=self.report)
        claim, = await prepare_claims([self.job], rpc)
        rpc.assert_awaited_once_with("prepare_pdf", dict(delivery_id=5, claim="private"))
        self.assertEqual(claim, dict(id=5, claim="private", pdf_checksum=hashlib.sha256(self.binary).hexdigest()))
        mime = BytesParser(policy=policy.default).parsebytes(message_for(self.job).as_bytes())
        self.assertEqual(mime.get_content_type(), "multipart/mixed")
        self.assertEqual(mime["To"], self.job["email"])
        self.assertIn("Hi Alex", mime.get_body(("html",)).get_content())
        self.assertIn("Hi Alex", mime.get_body(("plain",)).get_content())
        part, = mime.iter_attachments()
        self.assertEqual(part.get_content_type(), "application/pdf")
        self.assertEqual(part.get_filename(), "invoice-10.pdf")
        self.assertEqual(part.get_payload(decode=True), self.binary)

    async def test_no_missing_or_corrupt_report_can_be_sent(self):
        for report in (
            None, False, dict(self.report, filename="../../escape.pdf"),
            dict(self.report, filename="invoice-1.pdf\r\nBcc: other@example.test"),
            dict(self.report, content="bad!"), dict(self.report, content="eA=="),
            dict(self.report, content="x" * 2800000),
        ):
            with self.assertRaises(ValueError):
                message_for(dict(self.job, pdf=report))
        regular = dict(self.job, id=6, requires_pdf=False)
        rpc = AsyncMock(side_effect=[False, TimeoutError()])
        self.assertEqual(await prepare_claims([self.job, self.job, regular], rpc), [dict(id=6, claim="private")])
        self.assertFalse(list(message_for(dict(regular, pdf=self.report)).iter_attachments()))

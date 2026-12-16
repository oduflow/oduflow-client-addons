import base64
import json
from unittest.mock import patch

from psycopg2.extensions import TransactionRollbackError

from odoo import Command, fields
from odoo.exceptions import MissingError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestTransactionalPdfEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        config = cls.env["oducustomer.service.config"].create({"public_url": "https://tracking.example.test"})
        cls.env["ir.model.data"].search([
            ("module", "=", "oducustomer"), ("name", "=", "service_config")
        ]).res_id = config.id

        def user(login, *groups):
            return cls.env["res.users"].with_context(no_reset_password=True).create(dict(
                login=login, name=login,
                group_ids=[Command.set([cls.env.ref(group).id for group in ("base.group_user", *groups)])],
            ))

        cls.publisher = user("tx-edge-publisher", "oducustomer.group_marketer", "account.group_account_invoice")
        cls.worker = user("tx-edge-worker", "oducustomer.group_worker")
        cls.sender = user("tx-edge-sender", "oducustomer.group_api_sender")
        cls.delivery = cls.env["oducustomer.delivery"].with_user(cls.worker)
        cls.api = cls.env["oducustomer.transactional"].with_user(cls.sender)
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Alex", email="tx-edge@example.test", external_id="tx-edge", subscribed=True,
        ))
        cls.contact = cls.env["res.partner"].create(dict(name="Alex", email=cls.profile.email))
        cls.profile.partner_id = cls.contact
        cls.stranger = cls.env["res.partner"].create(dict(name="Someone else", email="stranger@example.test"))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Document", subject="Your document", body="<p>Attached</p>",
        ))

    def message(self, key, **values):
        return self.env["oducustomer.transactional"].create(dict(
            dict(name=key, template_key=key, template_id=self.template.id), **values,
        ))

    def published(self, key, kind):
        message = self.message(key, pdf_report=kind, pdf_record_key="document_id").with_user(self.publisher)
        message.action_publish()
        self.assertEqual((message.state, message.pdf_user_id), ("published", self.publisher))
        return message

    def send(self, message, document_id, key):
        return self.api.send(template=message.template_key, recipient=self.profile.external_id,
                             request_id=key, data={"document_id": document_id})

    def claim(self, message):
        job, = [job for job in self.delivery.claim_batch() if job["id"] in message.campaign_id.delivery_ids.ids]
        return job, self.env["oducustomer.delivery"].browse(job["id"])

    def prepare(self, job):
        reports = self.env["ir.actions.report"]
        if reports.get_pdf_engine_state(reports._get_pdf_engine()) == "ok":
            return self.delivery.prepare_pdf(job["id"], job["claim"])
        with patch.object(type(reports), "_render_qweb_pdf", return_value=(b"%PDF-1.6\n%%EOF", "pdf")):
            return self.delivery.prepare_pdf(job["id"], job["claim"])

    def test_draft_guards_publication_states_and_request_example(self):
        messages = self.env["oducustomer.transactional"]
        self.assertTrue(messages.write({"name": "Nothing to rename"}))
        message = self.message("edge.receipt")
        self.assertEqual(json.loads(message.request_example), {
            "template": "edge.receipt", "recipient": "customer-42", "request_id": "order-598",
            "data": {"order": "598"},
        })
        message.pdf_report = "order"
        self.assertEqual(json.loads(message.request_example)["data"], {"order": "598", "report_id": 598})
        message.pdf_report = False
        spare = self.message("edge.spare")
        spare.unlink()
        self.assertFalse(spare.exists())

        self.assertTrue(message.action_pause())
        self.assertEqual(message.state, "draft")
        self.assertTrue(message.action_publish())
        campaign = message.campaign_id
        self.assertTrue(message.action_publish())
        self.assertEqual((message.state, message.campaign_id), ("published", campaign))
        self.assertFalse(message.pdf_user_id or message.pdf_company_id)
        action = message.action_deliveries()
        self.assertEqual((action["res_model"], action["domain"]),
                         ("oducustomer.delivery", [("campaign_id", "=", campaign.id)]))
        for template in (None, 7, "", "  "):
            with self.assertRaisesRegex(ValidationError, "Choose a published transactional template key."):
                self.api.send(template=template, recipient=self.profile.external_id, request_id="edge-1")
        self.assertFalse(message.request_ids)
        self.assertEqual(self.api.send(template="edge.receipt", recipient=self.profile.external_id,
                                       request_id="edge-1")["enrolled"], 1)
        job, delivery = self.claim(message)
        # An ordinary transactional email has no report to prepare.
        self.assertFalse(self.delivery.prepare_pdf(job["id"], job["claim"]))
        self.assertEqual((delivery.state, delivery.pdf_status), ("claimed", False))
        self.assertNotIn("requires_pdf", job)
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))

    def test_publication_requires_the_report_action(self):
        message = self.message("edge.contact", pdf_report="contact").with_user(self.publisher)
        self.env.ref("oducustomer.action_report_contact").unlink()
        with self.assertRaisesRegex(ValidationError, "Install the application that provides the selected PDF report."):
            message.action_publish()
        self.assertEqual(message.state, "draft")
        self.assertFalse(message.campaign_id or message.pdf_user_id)

    def test_sales_order_report_is_limited_to_the_recipients_open_orders(self):
        orders = self.env["sale.order"]
        order = orders.create({"partner_id": self.contact.id})
        foreign = orders.create({"partner_id": self.stranger.id})
        cancelled = orders.create({"partner_id": self.contact.id})
        cancelled.state = "cancel"
        message = self.published("edge.order", "order")
        missing = orders.search([], order="id desc", limit=1).id + 1000
        for number, document_id in enumerate((foreign.id, cancelled.id, missing)):
            with self.assertRaisesRegex(ValidationError, "The PDF report is unavailable for this recipient."):
                self.send(message, document_id, f"order-bad-{number}")
        self.assertFalse(message.campaign_id.send_request_ids)
        self.assertEqual(self.send(message, order.id, "order-ok")["enrolled"], 1)
        request = message.campaign_id.send_request_ids
        self.assertEqual((request.pdf_message_id, request.pdf_partner_id), (message, self.contact.id))
        job, delivery = self.claim(message)
        self.assertTrue(job["requires_pdf"])
        report = self.prepare(job)
        self.assertTrue(report, delivery.detail)
        self.assertEqual(report["filename"], f"order-{order.id}.pdf")
        self.assertTrue(base64.b64decode(report["content"]).startswith(b"%PDF-"))
        self.assertEqual((delivery.pdf_status, delivery.pdf_filename), ("ready", f"order-{order.id}.pdf"))
        # The order is rechecked when a later claim asks for the same report.
        order.state = "cancel"
        self.assertFalse(self.delivery.prepare_pdf(job["id"], job["claim"]))
        self.assertEqual((delivery.state, delivery.pdf_status), ("failed", "failed"))
        self.assertFalse(delivery.sudo().pdf_cache)

    def test_invoice_report_requires_a_posted_customer_invoice(self):
        def invoice(partner):
            return self.env["account.move"].create(dict(
                move_type="out_invoice", partner_id=partner.id, invoice_date=fields.Date.today(),
                invoice_line_ids=[Command.create(dict(name="Service", quantity=1, price_unit=100))],
            ))

        own, foreign = invoice(self.contact), invoice(self.stranger)
        foreign.action_post()
        message = self.published("edge.invoice", "invoice")
        for number, document in enumerate((own, foreign)):
            with self.assertRaisesRegex(ValidationError, "The PDF report is unavailable for this recipient."):
                self.send(message, document.id, f"invoice-bad-{number}")
        own.action_post()
        self.assertEqual(own.state, "posted")
        self.assertEqual(self.send(message, own.id, "invoice-ok")["enrolled"], 1)
        job, delivery = self.claim(message)
        report = self.prepare(job)
        self.assertTrue(report, delivery.detail)
        self.assertEqual(report["filename"], f"invoice-{own.id}.pdf")
        self.assertTrue(base64.b64decode(report["content"]).startswith(b"%PDF-"))
        self.assertEqual(delivery.pdf_size, len(base64.b64decode(report["content"])))

    def test_changed_recipient_or_consent_skips_before_rendering(self):
        message = self.published("edge.skip", "contact")
        renderer = type(self.env["ir.actions.report"])
        for key, change, reason in (
            ("skip-address", dict(email="moved@example.test"), "recipient"),
            ("skip-consent", dict(subscribed=False), "consent"),
        ):
            self.assertEqual(self.send(message, self.contact.id, key)["enrolled"], 1)
            job, delivery = self.claim(message)
            self.assertEqual(delivery.pdf_status, "pending")
            self.profile.write(change)
            with patch.object(renderer, "_render_qweb_pdf") as render:
                self.assertFalse(self.delivery.prepare_pdf(job["id"], job["claim"]))
                render.assert_not_called()
            self.assertEqual((delivery.state, delivery.pdf_status), ("skipped", "skipped"))
            self.assertEqual(delivery.detail, "Recipient address or campaign consent changed.")
            self.assertEqual((delivery.journey_id.state, delivery.journey_id.exit_reason), ("exit", reason))
            self.assertFalse(delivery.attempt_ids)
            self.profile.write(dict(email=self.contact.email, subscribed=True))

    def test_render_errors_fail_or_propagate_without_retrying(self):
        message = self.published("edge.render", "contact")
        renderer = type(self.env["ir.actions.report"])
        self.send(message, self.contact.id, "render-conflict")
        job, delivery = self.claim(message)
        with patch.object(renderer, "_render_qweb_pdf", side_effect=TransactionRollbackError("serialization")):
            with self.assertRaises(TransactionRollbackError):
                self.delivery.prepare_pdf(job["id"], job["claim"])
        # The transaction is retried as a whole. No failure or retry is recorded.
        self.assertEqual((delivery.state, delivery.pdf_status, delivery.pdf_failures), ("claimed", "pending", 0))
        with patch.object(renderer, "_render_qweb_pdf", side_effect=MissingError("Record deleted")):
            self.assertFalse(self.delivery.prepare_pdf(job["id"], job["claim"]))
        self.assertEqual((delivery.state, delivery.pdf_status, delivery.pdf_failures), ("failed", "failed", 0))
        self.assertEqual(delivery.detail, "The PDF report is unavailable for this recipient.")
        self.assertNotIn("Record deleted", delivery.detail)
        self.assertFalse(delivery.sudo().pdf_cache or delivery.attempt_ids)
        self.assertFalse(self.delivery.prepare_pdf(job["id"], job["claim"]))

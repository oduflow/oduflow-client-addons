import base64
import hashlib
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from ..deploy.oducustomer_service.personalization import render_email


@tagged("post_install", "-at_install")
class TestTransactional(TransactionCase):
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

        cls.publisher = user("transactional-publisher", "oducustomer.group_marketer")
        cls.worker = user("transactional-worker", "oducustomer.group_worker")
        cls.sender = user("transactional-sender", "oducustomer.group_api_sender")
        cls.delivery = cls.env["oducustomer.delivery"].with_user(cls.worker)
        cls.api = cls.env["oducustomer.transactional"].with_user(cls.sender)
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Alex", email="transactional@example.test", external_id="tx-alex", subscribed=True,
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Receipt", subject="Order {{data.order}}", body="<p>{{name}} · {{data.order}}</p>",
        ))
        cls.message = cls.env["oducustomer.transactional"].create(dict(
            name="Receipt", template_id=cls.template.id, template_key="order.confirmed",
        ))
        cls.body = dict(
            recipient=cls.profile.external_id, template=cls.message.template_key, request_id="tx-1",
            data={"order": "A & B", "private": "do not forward"},
        )

    def test_scoped_ingress_and_publication(self):
        ingress = self.env["oducustomer.external.ingress"].with_user(self.sender)
        rows = [dict(id="receipt", body=self.body)]
        with self.assertRaises(AccessError):
            ingress.apply_requests("transactional", rows)
        with self.assertRaises(AccessError):
            self.api.with_user(self.worker).send(**self.body)
        self.sender.group_ids = [Command.link(self.env.ref("oducustomer.group_service_ingress").id)]
        with self.assertRaises(ValidationError):
            self.api.send(**self.body)
        with self.assertRaises(ValidationError):
            self.message.template_key = "bad key"
        self.message.action_publish()
        campaign = self.message.campaign_id
        self.assertTrue(campaign.is_transactional)
        self.assertFalse(campaign.segment_id)
        self.assertFalse(campaign.journey_ids)
        with self.assertRaises(UserError):
            self.message.template_key = "changed"
        with self.assertRaises(UserError):
            self.message.unlink()
        with self.assertRaises(ValidationError):
            self.env["oducustomer.send.request"].with_user(self.sender).send(campaign.id, "bulk")
        bad = [dict(id="bad", body=dict(self.body, recipient=None))]
        rejected, accepted = ingress.apply_requests("transactional", bad + rows)
        self.assertEqual(rejected["status"], "rejected")
        self.assertEqual(accepted["status"], "applied")
        self.assertEqual(accepted["result"]["enrolled"], 1)
        self.assertEqual(ingress.apply_requests("transactional", rows), [accepted])
        self.assertEqual(campaign.journey_ids.profile_id, self.profile)
        self.assertEqual(self.message.request_ids.request_key, "tx-1")
        self.message.action_pause()
        self.assertEqual(ingress.apply_requests("transactional", rows), [accepted])
        blocked = [dict(id="new", body=dict(self.body, request_id="new"))]
        self.assertEqual(ingress.apply_requests("transactional", blocked)[0]["status"], "rejected")
        self.message.action_publish()
        self.assertEqual(ingress.apply_requests("transactional", rows), [accepted])
        self.assertEqual(self.message.campaign_id, campaign)

    def test_priority_frozen_content_and_idempotency(self):
        segment = self.env["oducustomer.segment"].create(dict(
            name="Other", profile_ids=[Command.link(self.profile.id)],
        ))
        ordinary = self.env["oducustomer.campaign"].with_context(default_is_transactional=True).create(dict(
            name="High priority", send_priority="high", segment_id=segment.id, is_transactional=True,
            step_ids=[Command.create(dict(kind="email", template_id=self.template.id))],
        ))
        self.assertFalse(ordinary.is_transactional)
        with self.assertRaises(AccessError):
            ordinary.is_transactional = True
        ordinary.action_schedule()
        self.message.action_publish()
        self.template.write(dict(subject="Later revision", body="<p>Edited</p>"))
        result = self.api.send(**self.body)
        self.assertEqual(self.api.send(**self.body), result)
        self.assertEqual(self.message.campaign_id.journey_ids.attributes, self.body["data"])
        self.assertFalse(self.profile.attributes)
        other = self.profile.copy(dict(external_id="tx-other"))
        for changes in (dict(data={"order": "changed"}), dict(recipient=other.external_id),
                        dict(recipient=""), dict(data=[]), dict(request_id="")):
            with self.assertRaises(ValidationError):
                self.api.send(**dict(self.body, **changes))
        job, marketing = self.delivery.claim_batch()
        self.assertEqual(marketing["id"], ordinary.delivery_ids.id)
        self.assertEqual(job["id"], self.message.campaign_id.delivery_ids.id)
        self.assertEqual(job["subject"], self.message.preview_subject)
        subject, body = render_email(job["subject"], job["body"], job["name"], job)
        self.assertEqual(subject, "Order A & B")
        self.assertIn("Alex · A &amp; B", body)
        self.assertNotIn("do not forward", repr(job))
        self.assertFalse(job["tracking_targets"])
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))

    def test_consent_topic_and_pinned_recipient(self):
        topic = self.env["oducustomer.topic"].create({"name": "Receipts"})
        self.message.topic_id = topic
        self.message.action_publish()

        def send(key):
            return self.api.send(**dict(self.body, request_id=key))["enrolled"]

        self.assertEqual(send("no-topic"), 0)
        self.profile.write(dict(subscribed=False, topic_ids=[Command.link(topic.id)]))
        self.assertEqual(send("unsubscribed"), 0)
        self.profile.write(dict(subscribed=True, email="alex@example.org"))
        self.assertEqual(send("not-mailpit"), 0)
        self.profile.email = "old@example.test"
        self.assertEqual(send("no-topic"), 0)
        self.assertEqual(send("before-claim"), 1)
        self.profile.email = "changed@example.test"
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(self.message.campaign_id.delivery_ids.state, "skipped")
        self.assertEqual(send("withdrawn"), 1)
        job, = self.delivery.claim_batch()
        self.profile.topic_ids = [Command.clear()]
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
        self.assertEqual(self.env["oducustomer.delivery"].browse(job["id"]).state, "skipped")

    def _pdf_template(self, kind="contact"):
        contact = self.env["res.partner"].create(dict(name="Alex", email=self.profile.email))
        self.profile.partner_id = contact
        message = self.message.with_user(self.publisher)
        message.write(dict(pdf_report=kind, pdf_record_key="source_id"))
        message.action_publish()
        self.assertEqual(message.pdf_user_id, self.publisher)
        self.assertEqual(message.pdf_company_id, self.publisher.company_id)
        self.assertIn('"source_id": 598', message.request_example)
        return contact

    def _pdf_send(self, source_id, key="pdf-test"):
        return self.api.send(**dict(self.body, request_id=key, data={"source_id": source_id}))

    def test_pdf_restricted_to_publishers_document_and_matching_mailbox(self):
        contact = self._pdf_template()
        other = self.env["res.partner"].create(dict(name="Someone else", email=self.profile.email))
        for bad in (other.id, True, None, 2**31, -1, "1", [contact.id], {"id": contact.id}):
            with self.assertRaises(ValidationError):
                self._pdf_send(bad)
        self.assertFalse(self.message.request_ids)
        with self.assertRaises(UserError):
            self.message.pdf_record_key = "substitute"
        contact.email = "other@example.test"
        with self.assertRaises(ValidationError):
            self._pdf_send(contact.id)
        contact.email = self.profile.email
        self.assertEqual(self._pdf_send(contact.id)["enrolled"], 1)
        job, = self.delivery.claim_batch()
        self.assertTrue(job["requires_pdf"])
        self.assertNotIn("pdf", job)
        with self.assertRaises(AccessError):
            self.delivery.with_user(self.sender).prepare_pdf(job["id"], job["claim"])
        self.assertFalse(self.delivery.prepare_pdf(job["id"], "wrong"))
        self.assertFalse(self.delivery.authorize_batch([job]))
        self.profile.partner_id = other
        self.assertFalse(self.delivery.prepare_pdf(job["id"], job["claim"]))
        failed = self.message.campaign_id.delivery_ids
        self.assertEqual((failed.state, failed.pdf_status), ("failed", "failed"))
        self.assertFalse(failed.attempt_ids)

    def test_pdf_real_rendering_claim_replay_and_smtp_retry(self):
        reports = self.env["ir.actions.report"]
        if reports.get_pdf_engine_state(reports._get_pdf_engine()) != "ok":
            self.skipTest("A working Odoo PDF engine is required.")
        contact = self._pdf_template()
        self.assertEqual(self._pdf_send(contact.id), self._pdf_send(contact.id))
        job, = self.delivery.claim_batch()
        delivery = self.message.campaign_id.delivery_ids
        report = self.delivery.prepare_pdf(job["id"], job["claim"])
        self.assertTrue(report, delivery.detail)
        binary = base64.b64decode(report["content"], validate=True)
        self.assertTrue(binary.startswith(b"%PDF-"))
        self.assertEqual(delivery.pdf_size, len(binary))
        self.assertEqual(report["filename"], f"contact-{contact.id}.pdf")
        checksum = hashlib.sha256(binary).hexdigest()
        self.assertEqual(self.delivery.prepare_pdf(job["id"], job["claim"]), report)
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"], "bad"))
        with self.assertRaises(AccessError):
            delivery.with_user(self.publisher).read(["pdf_cache"])
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"], checksum))
        self.assertFalse(self.delivery.prepare_pdf(job["id"], job["claim"]))
        self.delivery.finish(job["id"], job["claim"], "failed", smtp_code=451)
        delivery.due = fields.Datetime.now()
        retry, = self.delivery.claim_batch()
        self.assertEqual(retry["message_ref"], job["message_ref"])
        self.assertNotEqual(retry["claim"], job["claim"])
        with patch.object(type(reports), "_render_qweb_pdf", side_effect=AssertionError):
            self.assertEqual(self.delivery.prepare_pdf(retry["id"], retry["claim"]), report)
        claim = dict(retry, pdf_checksum=checksum)
        self.assertEqual(self.delivery.authorize_batch([claim, claim]), [delivery.id])
        self.delivery.finish(retry["id"], retry["claim"], "accepted", smtp_code=250)
        self.assertEqual(delivery.pdf_status, "attached")
        self.assertFalse(delivery.sudo().pdf_cache)
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(self._pdf_send(contact.id)["enrolled"], 1)
        self.assertFalse(self.delivery.claim_batch())

    def test_pdf_authorization_rechecks_contact_and_clears_bytes(self):
        contact = self._pdf_template()
        self._pdf_send(contact.id)
        job, = self.delivery.claim_batch()
        binary = b"%PDF-1.6\n%%EOF"
        with patch.object(type(self.env["ir.actions.report"]), "_render_qweb_pdf", return_value=(binary, "pdf")):
            self.assertTrue(self.delivery.prepare_pdf(job["id"], job["claim"]))
        contact.email = "moved@example.test"
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"], hashlib.sha256(binary).hexdigest()))
        delivery = self.message.campaign_id.delivery_ids
        self.assertFalse(delivery.sudo().pdf_cache)
        self.assertFalse(delivery.attempt_ids)
        self.assertEqual(delivery.pdf_status, "failed")

    def test_pdf_retries_before_smtp_are_bounded(self):
        contact = self._pdf_template()
        self._pdf_send(contact.id)
        with patch.object(type(self.env["ir.actions.report"]), "_render_qweb_pdf", side_effect=UserError("private")):
            for attempt in range(1, 5):
                job, = self.delivery.claim_batch()
                self.assertFalse(self.delivery.prepare_pdf(job["id"], job["claim"]))
                delivery = self.message.campaign_id.delivery_ids
                self.assertNotIn("private", delivery.detail)
                self.assertFalse(delivery.attempt_ids)
                self.assertEqual(delivery.pdf_failures, attempt)
                self.assertEqual(delivery.state, "pending" if attempt < 4 else "failed")
                self.assertFalse(self.delivery.authorize_batch([job]))
                self.assertFalse(self.delivery.claim_batch())
                if attempt < 4:
                    self.assertGreater(delivery.due, fields.Datetime.now())
                    delivery.due = fields.Datetime.now()

    def test_pdf_no_fallback_to_html_or_oversized_pdf(self):
        contact = self._pdf_template()
        for key, rendered in (
            ("html", (b"<main>secret</main>", "html")),
            ("oversize", (b"%PDF-1.6" + b"x" * (2 * 1024 * 1024) + b"%%EOF", "pdf")),
        ):
            self._pdf_send(contact.id, key)
            job, = self.delivery.claim_batch()
            with patch.object(type(self.env["ir.actions.report"]), "_render_qweb_pdf", return_value=rendered):
                self.assertFalse(self.delivery.prepare_pdf(job["id"], job["claim"]))
            delivery = self.env["oducustomer.delivery"].browse(job["id"])
            self.assertEqual(delivery.pdf_status, "failed")
            self.assertFalse(delivery.sudo().pdf_cache)
            self.assertFalse(self.delivery.authorize_batch([job]))

    def test_pdf_rejects_untrusted_configuration_and_revoked_publisher(self):
        message = self.message.with_user(self.publisher)
        with self.assertRaises(ValidationError):
            message.write(dict(pdf_report="contact", pdf_record_key="order.id"))
        with self.assertRaises(UserError):
            message.pdf_user_id = self.sender
        message.pdf_report = "contact"
        with self.assertRaises(AccessError):
            message.with_user(1).action_publish()
        contact = self._pdf_template()
        self._pdf_send(contact.id)
        job, = self.delivery.claim_batch()
        self.publisher.group_ids = [Command.unlink(self.env.ref("oducustomer.group_marketer").id)]
        with patch.object(type(self.env["ir.actions.report"]), "_render_qweb_pdf") as renderer:
            self.assertFalse(self.delivery.prepare_pdf(job["id"], job["claim"]))
            renderer.assert_not_called()
        self.assertEqual(self.message.campaign_id.delivery_ids.pdf_status, "failed")

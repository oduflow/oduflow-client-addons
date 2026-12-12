from odoo import Command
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

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestOneClick(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        config = cls.env["oducustomer.service.config"].create(
            {"public_url": "https://mail.example.test"}
        )
        cls.env["ir.model.data"].search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = config.id
        cls.worker = (
            cls.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="unsubscribe-worker",
                    name="Unsubscribe worker",
                    group_ids=[
                        Command.set(
                            [
                                cls.env.ref("base.group_user").id,
                                cls.env.ref("oducustomer.group_worker").id,
                            ]
                        )
                    ],
                )
            )
        )
        cls.delivery = cls.env["oducustomer.delivery"].with_user(cls.worker)
        cls.topic = cls.env["oducustomer.topic"].create({"name": "News"})
        cls.profile = cls.env["oducustomer.profile"].create(
            dict(
                name="Ada",
                email="optout@example.test",
                external_id="optout-test",
                subscribed=True,
                topic_ids=[Command.link(cls.topic.id)],
            )
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(
                name="Mailing list",
                profile_ids=[Command.link(cls.profile.id)],
            )
        )
        cls.template = cls.env["oducustomer.template"].create(
            dict(
                name="Marketing",
                subject="Announcement",
                body="<p>News</p>",
            )
        )

    def campaign(self):
        campaign = self.env["oducustomer.campaign"].create(
            dict(
                name="Newsletter",
                segment_id=self.segment.id,
                track_engagement=False,
                step_ids=[
                    Command.create(dict(kind="email", template_id=self.template.id))
                ],
            )
        )
        campaign.action_schedule()
        return campaign

    def accepted_token(self):
        campaign = self.campaign()
        jobs = self.delivery.claim_batch(include_progress=True)["jobs"]
        job = next(item for item in jobs if item["id"] == campaign.delivery_ids.id)
        self.assertNotIn(self.profile.preference_token, job["one_click_url"])
        self.assertTrue(
            job["one_click_url"].startswith(
                "https://mail.example.test/oducustomer/preferences/unsubscribe/"
            )
        )
        self.assertFalse(job["tracking_targets"])
        token = job["one_click_url"].rsplit("/", 1)[-1]
        self.assertFalse(self.delivery.one_click_unsubscribe(token))
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        self.delivery.finish(job["id"], job["claim"], "accepted")
        return token, campaign.delivery_ids

    def test_only_post_capability_withdraws_and_parallel_claim_cannot_send(self):
        token, original = self.accepted_token()
        with self.assertRaises(AccessError):
            self.delivery.with_user(
                self.env.ref("base.public_user")
            ).one_click_unsubscribe(token)
        for wrong in (
            self.profile.preference_token,
            token[:-1] + ("a" if token[-1] != "a" else "b"),
            None,
        ):
            self.assertFalse(self.delivery.one_click_unsubscribe(wrong))
        self.assertTrue(self.profile.subscribed)
        campaign = self.campaign()
        jobs = self.delivery.claim_batch()
        job = next(item for item in jobs if item["id"] == campaign.delivery_ids.id)
        self.assertEqual(
            self.delivery.one_click_unsubscribe(token), self.profile.preference_token
        )
        self.assertFalse(self.profile.subscribed)
        self.assertEqual(self.profile.topic_ids, self.topic)
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
        self.assertEqual(campaign.delivery_ids.state, "skipped")
        self.assertFalse(self.delivery.one_click_unsubscribe(token))
        self.assertEqual(
            self.profile.consent_ids.filtered(
                "one_click_delivery_id"
            ).one_click_delivery_id,
            original,
        )
        self.assertEqual(len(self.profile.consent_ids), 2)
        self.profile.subscribed = True
        self.assertFalse(self.delivery.one_click_unsubscribe(token))
        self.assertTrue(self.profile.subscribed)
        self.assertEqual(len(self.profile.consent_ids), 3)

    def test_new_preferences_or_address_invalidate_prior_mail(self):
        token, _ = self.accepted_token()
        self.profile.email = "changed@example.test"
        self.assertFalse(self.delivery.one_click_unsubscribe(token))
        self.profile.email = "optout@example.test"
        self.profile.topic_ids = [Command.clear()]
        self.assertFalse(self.delivery.one_click_unsubscribe(token))
        self.profile.topic_ids = [Command.link(self.topic.id)]
        self.assertFalse(self.delivery.one_click_unsubscribe(token))
        self.assertTrue(self.profile.subscribed)
        fresh, _ = self.accepted_token()
        self.assertTrue(self.delivery.one_click_unsubscribe(fresh))
        self.assertFalse(self.profile.subscribed)

    def test_transactional_claim_excluded(self):
        sender = (
            self.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="unsubscribe-api",
                    name="Unsubscribe API",
                    group_ids=[
                        Command.set(
                            [
                                self.env.ref("base.group_user").id,
                                self.env.ref("oducustomer.group_api_sender").id,
                            ]
                        )
                    ],
                )
            )
        )
        message = self.env["oducustomer.transactional"].create(
            dict(
                name="Receipt",
                template_id=self.template.id,
                template_key="oneclick.receipt",
            )
        )
        message.action_publish()
        message.with_user(sender).send(
            template=message.template_key,
            recipient=self.profile.external_id,
            request_id="optout-receipt",
        )
        self.campaign()
        jobs = self.delivery.claim_batch()
        job = next(
            item for item in jobs if item["id"] == message.campaign_id.delivery_ids.id
        )
        self.assertNotIn("one_click_url", job)

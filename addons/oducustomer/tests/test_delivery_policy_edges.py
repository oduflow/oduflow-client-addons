from datetime import datetime, timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDeliveryPolicyEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for name, model, values in (
            ("tracking_queue", "oducustomer.tracking.queue", {}),
            ("service_config", "oducustomer.service.config", {"public_url": "https://tracking.example.test"}),
        ):
            cls.env["ir.model.data"].search(
                [("module", "=", "oducustomer"), ("name", "=", name)]
            ).res_id = cls.env[model].create(values).id

        def user(login, group):
            return cls.env["res.users"].with_context(no_reset_password=True).create(dict(
                login=login, name=login,
                group_ids=[Command.set([cls.env.ref("base.group_user").id, cls.env.ref(group).id])],
            ))

        cls.worker = user("policy-edge-worker", "oducustomer.group_worker")
        cls.marketer = user("policy-edge-marketer", "oducustomer.group_marketer")
        cls.delivery = cls.env["oducustomer.delivery"].with_user(cls.worker)
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Ada", external_id="policy-edge", email="policy-edge@example.test", subscribed=True,
        ))
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Policy edges", profile_ids=[Command.link(cls.profile.id)],
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Policy", subject="Policy", body="<p>Policy</p>",
        ))

    def campaign(self, *steps):
        return self.env["oducustomer.campaign"].create(dict(
            name="Policy edges", segment_id=self.segment.id,
            step_ids=[Command.create(dict(step, sequence=n)) for n, step in enumerate(steps)],
        ))

    def email(self, **values):
        return dict(kind="email", template_id=self.template.id, **values)

    def test_send_time_preview_requires_a_recommended_automatic_email(self):
        gate = dict(kind="window", window_start="09:00", window_end="17:00", window_zone="UTC")
        campaign = self.campaign(gate, self.email(recommended_send_time=True, fallback_send_hour=20), self.email())
        window, recommended, ordinary = campaign.step_ids
        for step in (ordinary, window):
            with self.assertRaisesRegex(ValidationError, "Enable recommended send time on an automatic Email step."):
                step.action_preview_send_time()
        action = recommended.action_preview_send_time()
        self.assertEqual(action["res_model"], "oducustomer.send.time.preview")
        self.assertEqual(action["context"], dict(default_step_id=recommended.id, default_window_id=window.id))
        recommended.send_mode = "draft"
        with self.assertRaises(ValidationError):
            recommended.action_preview_send_time()
        recommended.send_mode = "auto"

        previews = self.env["oducustomer.send.time.preview"].with_context(**action["context"])
        empty = previews.new(dict(step_id=recommended.id))
        self.assertEqual(empty.window_ids._origin, window)
        self.assertFalse(empty.source or empty.zone or empty.local_due)
        self.assertEqual((empty.hour, empty.sample_count), (0, 0))
        arrival = datetime(2026, 12, 8, 11)
        preview = previews.create(dict(
            step_id=recommended.id, profile_id=self.profile.id, arrival=arrival, window_id=window.id,
        ))
        self.assertEqual(preview.window_ids, window)
        self.assertEqual((preview.source, preview.hour, preview.zone, preview.sample_count), ("fallback", 20, "UTC", 0))
        self.assertEqual(preview.local_due, "2026-12-09 09:00 +0000")
        preview.window_id = False
        self.assertEqual(preview.local_due, "2026-12-08 20:00 +0000")
        self.assertFalse(previews.new(dict(step_id=ordinary.id)).window_ids)

    def test_smtp_refusals_need_a_recipient_domain(self):
        paces = self.env["oducustomer.smtp.pace"]
        now = fields.Datetime.now()
        known = paces.search([])
        for address in ("", False, "no-domain@", "  "):
            self.assertIsNone(paces._record_refusal(address, 451, now))
        self.assertEqual(paces.search([]), known)
        paces._record_refusal("Ada@Slow.Example.Test ", 451, now)
        pace = paces.search([]) - known
        self.assertEqual((pace.domain, pace.last_code, pace.last_refusal), ("slow.example.test", 451, now))
        self.assertFalse(pace.slow_until)

    def test_slow_domain_action_lists_active_slowdowns(self):
        paces = self.env["oducustomer.smtp.pace"]
        now = fields.Datetime.now()
        active, expired = paces.create([
            dict(domain="slow.example.test", slow_until=now + timedelta(minutes=5)),
            dict(domain="recovered.example.test", slow_until=now - timedelta(minutes=5)),
        ])
        config = self.env.ref("oducustomer.service_config")
        action = config.action_slow_domains()
        self.assertEqual((action["res_model"], action["views"]), ("oducustomer.smtp.pace", [(False, "list")]))
        listed = paces.search(action["domain"])
        self.assertIn(active, listed)
        self.assertNotIn(expired, listed)
        with self.assertRaises(AccessError):
            config.with_user(self.marketer).action_slow_domains()

    def test_draft_review_requires_marketing_membership_even_in_sudo(self):
        campaign = self.campaign(self.email(send_mode="draft"), self.email())
        campaign.action_schedule()
        self.assertFalse(self.delivery.claim_batch())
        draft = campaign.delivery_ids
        self.assertEqual(draft.state, "draft")
        with self.assertRaisesRegex(AccessError, "Customer Marketing access required."):
            draft.with_user(self.worker).sudo().action_approve_email()
        self.assertEqual(draft.state, "draft")
        self.assertFalse(draft.reviewed_by)
        self.assertTrue(draft.with_user(self.marketer).action_approve_email())
        self.assertEqual((draft.state, draft.reviewed_by), ("pending", self.marketer))

    def test_delivery_without_a_journey_is_skipped_after_consent_withdrawal(self):
        campaign = self.campaign(self.email())
        campaign.action_schedule()
        detached = self.env["oducustomer.delivery"].create(dict(
            campaign_id=campaign.id, profile_id=self.profile.id, subject="Imported", body="<p>Imported</p>",
            due=fields.Datetime.now(),
        ))
        self.profile.subscribed = False
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual((detached.state, detached.detail), ("skipped", "Campaign consent withdrawn."))
        self.assertTrue(detached.finished_at)
        self.assertEqual(campaign.journey_ids.state, "exit")

from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from ..broadcast_ab import _fisher_probability


@tagged("post_install", "-at_install")
class TestBroadcastAbEdges(TransactionCase):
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
        cls.worker = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="broadcast-ab-worker", name="Worker",
            group_ids=[Command.set([cls.env.ref("base.group_user").id,
                                    cls.env.ref("oducustomer.group_worker").id])],
        ))
        cls.delivery = cls.env["oducustomer.delivery"].with_user(cls.worker)
        cls.people = cls.env["oducustomer.profile"].create([
            dict(name=f"Reader {n}", external_id=f"ab-edge-{n}", email=f"ab-edge-{n}@example.test", subscribed=True)
            for n in range(21)
        ])
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="A/B edges", profile_ids=[Command.set(cls.people[:6].ids)],
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Original", subject="A", body='<p><a href="https://a.example.test">A</a></p>',
        ))
        cls.alternate = cls.template.copy(dict(
            name="Alternate", subject="B {{name}}", body='<p><a href="https://b.example.test">B</a></p>',
        ))

    def draft(self, **values):
        return self.env["oducustomer.broadcast"].create(dict(dict(
            name="A/B edges", template_id=self.template.id, segment_id=self.segment.id,
            ab_enabled=True, ab_template_id=self.alternate.id, ab_percent=50, ab_minutes=5,
        ), **values))

    def summary(self, broadcast):
        return self.env["oducustomer.workflow.summary"].search([("campaign_id", "=", broadcast.campaign_id.id)])

    def send_sample(self, broadcast, outcome=lambda delivery: "accepted", rounds=2):
        """Claim the sample pages and report one SMTP result per delivery."""
        deliveries = self.env["oducustomer.delivery"]
        for _ in range(rounds):
            for job in self.delivery.claim_batch(include_progress=True)["jobs"]:
                delivery = deliveries.browse(job["id"])
                if delivery.campaign_id != broadcast.campaign_id:
                    continue
                self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
                result = outcome(delivery)
                self.delivery.finish(job["id"], job["claim"], result, smtp_code=250 if result == "accepted" else 550)
        return broadcast.campaign_id.delivery_ids

    def variant(self, deliveries, name):
        return deliveries.filtered(lambda d: d.arm_id.variant == name)

    def test_fisher_probability_ignores_negligible_tails(self):
        self.assertIsNone(_fisher_probability(0, 0, 3, 5))
        self.assertIsNone(_fisher_probability(1, 5, 0, 0))
        self.assertAlmostEqual(_fisher_probability(4, 4, 0, 4), 2 / 70)
        # Both walks stop long before the ends of a 200000-recipient table.
        self.assertEqual(_fisher_probability(50000, 100000, 50000, 100000), 1.0)
        self.assertEqual(_fisher_probability(0, 100000, 100000, 100000), 0.0)
        skewed = _fisher_probability(49000, 100000, 51000, 100000)
        self.assertTrue(0 < skewed < 1e-15, skewed)
        draft = self.draft(ab_significance=True)
        result = draft._test_decision({"A": [0, 100000], "B": [100000, 100000]})
        self.assertEqual((result["ab_winner"], result["ab_reason"], result["ab_checks"][0]["p"]),
                         ("B", "significant", 0.0))

    def test_variant_preview_and_test_send(self):
        plain = self.draft(ab_enabled=False, preview_profile_id=self.people[0].id)
        self.assertFalse(plain.ab_subject)
        self.assertFalse(plain.ab_body)
        with self.assertRaises(UserError):
            plain.action_test_b()
        missing = self.draft(ab_template_id=False)
        self.assertFalse(missing.ab_subject)
        with self.assertRaises(UserError):
            missing.action_test_b()
        draft = self.draft(preview_profile_id=self.people[0].id)
        self.assertEqual(draft.ab_subject, "B Reader 0")
        self.assertIn("https://b.example.test", draft.ab_body)
        action = draft.action_test_b()
        test = self.env["oducustomer.campaign"].browse(action["res_id"])
        self.assertEqual((action["res_model"], test.name), ("oducustomer.campaign", "Test · Alternate"))
        self.assertEqual(test.journey_ids.profile_id, self.people[0])
        self.assertEqual(test.revision[0]["subject"], "B {{name}}")
        draft.action_confirm()
        with self.assertRaises(UserError):
            draft.action_test_b()

    def test_click_comparisons_require_a_tracked_link_in_both_variants(self):
        issue = "Include a tracked link in each variant to measure clicks."
        self.alternate.body = "<p>No links in B</p>"
        draft = self.draft()
        self.assertEqual(draft.setup_issue, issue)
        with self.assertRaisesRegex(ValidationError, issue):
            draft.action_confirm()
        opens = self.draft(ab_metric="open")
        self.assertFalse(opens.setup_issue)
        opens.write(dict(conversion_event="purchase", conversion_start="click"))
        self.assertEqual(opens.setup_issue, issue)
        self.alternate.body = '<p><a href="https://b.example.test">B</a></p>'
        self.assertFalse(draft.setup_issue)
        self.assertFalse(opens.setup_issue)

    def test_planned_group_sizes_follow_the_estimate(self):
        draft = self.draft()
        self.assertEqual((draft.estimate, draft.ab_group_size, draft.ab_remaining), (6, 1, 4))
        draft.ab_percent = 99
        self.assertEqual((draft.ab_group_size, draft.ab_remaining), (2, 2))
        draft.ab_percent = 1
        self.assertEqual((draft.ab_group_size, draft.ab_remaining), (1, 4))
        self.segment.profile_ids = [Command.set(self.people[:2].ids)]
        draft.invalidate_recordset()
        self.assertEqual((draft.estimate, draft.ab_group_size, draft.ab_remaining), (2, 0, 2))

    def test_scores_refresh_until_deadline_and_single_variant_wins(self):
        broadcast = self.draft()
        broadcast.action_confirm()
        self.assertEqual(broadcast.ab_result_a, "No SMTP acceptances yet")
        deliveries = self.send_sample(
            broadcast, lambda delivery: "accepted" if delivery.arm_id.variant == "A" else "failed"
        )
        self.assertEqual(sorted(deliveries.mapped("state")), ["accepted", "failed"])
        summary = self.summary(broadcast)
        summary._refresh()
        deadline = broadcast.ab_deadline
        self.assertTrue(deadline)
        self.assertEqual(broadcast.ab_scores, {"A": [0, 1], "B": [0, 0]})
        self.assertEqual((broadcast.ab_result_a, broadcast.ab_result_b),
                         ("0 of 1 (0.0%)", "No SMTP acceptances yet"))
        self.assertFalse(broadcast.ab_first_check or broadcast.ab_last_check)
        # An unchanged sample neither rewrites the scores nor moves the deadline.
        with patch.object(fields.Datetime, "now", return_value=deadline - timedelta(minutes=1)):
            summary._refresh()
        self.assertEqual((broadcast.ab_deadline, broadcast.ab_scores), (deadline, {"A": [0, 1], "B": [0, 0]}))
        click = self.variant(deliveries, "A").tracker_ids.filtered(lambda t: t.kind == "click")
        click.write(dict(hits=1, first_at=deadline - timedelta(seconds=30)))
        # Once the observation ends, only the decision may publish the final scores.
        with patch.object(fields.Datetime, "now", return_value=deadline):
            summary._refresh()
            self.assertEqual(broadcast.ab_scores, {"A": [0, 1], "B": [0, 0]})
            self.assertFalse(broadcast.ab_winner)
            self.delivery.claim_batch(include_progress=True)
        self.assertEqual((broadcast.ab_winner, broadcast.ab_reason), ("A", "one"))
        self.assertEqual(broadcast.ab_scores, {"A": [1, 1], "B": [0, 0]})
        self.assertEqual((broadcast.ab_result_a, broadcast.ab_result_b),
                         ("1 of 1 (100.0%)", "No SMTP acceptances yet"))
        self.assertEqual(broadcast._test_decision({"A": [0, 0], "B": [0, 3]}),
                         dict(ab_winner="B", ab_reason="one"))
        self.assertEqual(broadcast._test_decision({"A": [0, 0], "B": [0, 0]}),
                         dict(ab_winner="A", ab_reason="none"))

    def test_no_acceptances_selects_a(self):
        broadcast = self.draft()
        broadcast.action_confirm()
        deliveries = self.send_sample(broadcast, lambda delivery: "failed")
        self.assertEqual(deliveries.mapped("state"), ["failed", "failed"])
        self.summary(broadcast)._refresh()
        with patch.object(fields.Datetime, "now", return_value=broadcast.ab_deadline):
            self.delivery.claim_batch(include_progress=True)
        self.assertEqual((broadcast.ab_winner, broadcast.ab_reason), ("A", "none"))
        self.assertEqual((broadcast.ab_result_a, broadcast.ab_result_b),
                         ("No SMTP acceptances yet", "No SMTP acceptances yet"))

    def test_check_labels_for_missing_and_inconclusive_samples(self):
        missing = self.draft(ab_significance=True, ab_fallback="B")
        missing.action_confirm()
        self.send_sample(missing, lambda delivery: "accepted" if delivery.arm_id.variant == "A" else "failed")
        self.summary(missing)._refresh()
        with patch.object(fields.Datetime, "now", return_value=missing.ab_deadline):
            self.delivery.claim_batch(include_progress=True)
        self.assertEqual((missing.ab_winner, missing.ab_reason), ("B", "missing"))
        self.assertEqual(missing.ab_first_check, "Insufficient SMTP acceptances")
        self.assertFalse(missing.ab_last_check)

        extended = self.draft(ab_significance=True, ab_extra_minutes=10)
        extended.action_confirm()
        self.send_sample(extended)
        self.summary(extended)._refresh()
        first = extended.ab_deadline
        with patch.object(fields.Datetime, "now", return_value=first):
            self.delivery.claim_batch(include_progress=True)
        self.assertEqual(extended.ab_deadline, first + timedelta(minutes=10))
        self.assertEqual((extended.ab_first_check, extended.ab_last_check), ("p = 1", False))
        with patch.object(fields.Datetime, "now", return_value=extended.ab_deadline):
            self.delivery.claim_batch(include_progress=True)
        self.assertEqual((extended.ab_winner, extended.ab_reason), ("A", "fallback"))
        self.assertEqual((extended.ab_first_check, extended.ab_last_check), ("p = 1", "p = 1"))

    def test_large_sample_reports_a_very_small_probability(self):
        self.segment.profile_ids = [Command.set(self.people.ids)]
        broadcast = self.draft(ab_percent=99, ab_significance=True)
        self.assertEqual((broadcast.ab_group_size, broadcast.ab_remaining), (10, 1))
        broadcast.action_confirm()
        deliveries = self.send_sample(broadcast, rounds=4)
        self.assertEqual((broadcast.ab_sample, len(deliveries)), (20, 20))
        self.assertEqual(set(deliveries.mapped("state")), {"accepted"})
        now = fields.Datetime.now()
        self.variant(deliveries, "B").tracker_ids.filtered(lambda t: t.kind == "click").write(
            dict(hits=1, first_at=now)
        )
        self.summary(broadcast)._refresh()
        self.assertEqual(broadcast.ab_scores, {"A": [0, 10], "B": [10, 10]})
        self.assertEqual((broadcast.ab_result_a, broadcast.ab_result_b), ("0 of 10 (0.0%)", "10 of 10 (100.0%)"))
        with patch.object(fields.Datetime, "now", return_value=broadcast.ab_deadline):
            self.delivery.claim_batch(include_progress=True)
        self.assertEqual((broadcast.ab_winner, broadcast.ab_reason), ("B", "significant"))
        self.assertAlmostEqual(broadcast.ab_checks[0]["p"], 2 / 184756)
        self.assertEqual(broadcast.ab_first_check, "p < 0.0001")
        self.assertFalse(broadcast.ab_last_check)

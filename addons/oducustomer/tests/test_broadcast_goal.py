from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestBroadcastGoal(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Goal", email="goal@example.test", external_id="broadcast-goal", subscribed=True,
        ))
        segment = cls.env["oducustomer.segment"].create(dict(
            name="Goal", profile_ids=[Command.link(cls.profile.id)],
        ))
        template = cls.env["oducustomer.template"].create(dict(
            name="Goal", subject="Offer", body='<p><a href="https://shop.example.test">Offer</a></p>',
        ))
        cls.draft = cls.env["oducustomer.broadcast"].create(dict(
            name="Goal", segment_id=segment.id, template_id=template.id,
            conversion_event="purchase", conversion_days=1,
            conversion_filter_ids=[
                Command.create(dict(property_name="sku", expected_value="ABC")),
                Command.create(dict(property_name="quantity", expected_value="2")),
            ],
        ))

    def test_goal_window_and_properties(self):
        start = fields.Datetime.now() - timedelta(days=5)

        def accepted(origin):
            broadcast = self.draft.copy(dict(conversion_start=origin))
            broadcast.action_confirm()
            campaign = broadcast.campaign_id
            campaign._freeze_audience()
            journey = campaign.journey_ids
            return self.env["oducustomer.delivery"].create(dict(
                journey._email_values(campaign.revision[0]),
                profile_id=self.profile.id, campaign_id=campaign.id, journey_id=journey.id,
                state="accepted", step_sequence=1, due=start, finished_at=start,
            ))

        sent, opened, clicked = [accepted(origin) for origin in ("sent", "open", "click")]
        deliveries = sent | opened | clicked

        def purchase(key, hour, **payload):
            self.env["oducustomer.event"]._track_received(
                self.profile.external_id, key, "purchase", payload, start + timedelta(hours=hour)
            )

        def credited():
            return self.env["oducustomer.email.conversion"].search([
                ("delivery_id", "in", deliveries.ids)
            ]).delivery_id

        purchase("goal-before", 4, sku="ABC", quantity=2)
        self.assertEqual(credited(), sent)
        for delivery, kind, hour in [(opened, "open", 12), (clicked, "open", 12),
                                     (clicked, "click", 48), (clicked, "click", 50)]:
            self.env["oducustomer.tracker"].create(dict(
                delivery_id=delivery.id, kind=kind, first_at=start + timedelta(hours=hour), hits=1,
            ))
        purchase("goal-open", 28, sku="ABC", quantity=2)
        purchase("goal-other", 49, sku="DEF", quantity=2)
        purchase("goal-missing", 51, sku="ABC")
        purchase("goal-expired", 73, sku="ABC", quantity=2)
        self.assertEqual(credited(), sent | opened)
        purchase("goal-click", 72, sku="ABC", quantity=2)
        self.assertEqual(credited(), deliveries)
        summary = self.env["oducustomer.workflow.summary"]
        summary._request(clicked.campaign_id)
        snapshot = summary.search([("campaign_id", "=", clicked.campaign_id.id)])
        snapshot._refresh()
        self.assertEqual(snapshot.payload["emails"]["1"]["converted"], 1)

    def test_goal_review_and_immutability(self):
        self.draft.write(dict(track_engagement=False, conversion_start="open"))
        with self.assertRaises(ValidationError):
            self.draft.action_confirm()
        self.draft.write(dict(track_engagement=True, conversion_start="click"))
        self.draft.template_id.body = "<p>No links</p>"
        with self.assertRaises(ValidationError):
            self.draft.action_confirm()
        self.draft.conversion_start = "sent"
        self.draft.action_confirm()
        rule = self.draft.conversion_filter_ids[0]
        with self.assertRaises(UserError):
            rule.expected_value = "X"
        with self.assertRaises(UserError):
            rule.unlink()
        with self.assertRaises(UserError):
            rule.create(dict(broadcast_id=self.draft.id, property_name="store", expected_value="Paris"))
        duplicate = self.draft.copy()
        self.assertEqual(len(duplicate.conversion_filter_ids), 2)
        with self.assertRaises(ValidationError):
            duplicate.conversion_filter_ids[0].broadcast_id = self.draft

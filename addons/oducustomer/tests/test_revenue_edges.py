from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRevenueEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Buyer", external_id="revenue-edge", email="revenue-edge@example.test", subscribed=True,
        ))
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Revenue edges", profile_ids=[Command.link(cls.profile.id)],
        ))
        cls.linked = cls.env["oducustomer.template"].create(dict(
            name="Offer", subject="Offer", body='<p><a href="https://shop.example.test">Offer</a></p>',
        ))
        cls.plain = cls.env["oducustomer.template"].create(dict(
            name="Notice", subject="Notice", body="<p>No links</p>",
        ))

    def campaign(self, steps, **values):
        return self.env["oducustomer.campaign"].create(dict(
            dict(name="Goal start", segment_id=self.segment.id, conversion_event="purchase"), **values,
            step_ids=[Command.create(dict(step, sequence=n)) for n, step in enumerate(steps)],
        ))

    def test_broadcast_form_clears_dependent_goal_settings(self):
        form = Form(self.env["oducustomer.broadcast"])
        form.name = "Goal form"
        form.conversion_event = "purchase"
        form.conversion_target = 5
        form.revenue_key = "amount"
        form.revenue_target = 100
        self.assertEqual((form.conversion_target, form.revenue_target), (5, 100))
        form.revenue_key = False
        self.assertEqual((form.conversion_target, form.revenue_target), (5, 0))
        form.revenue_key = "amount"
        form.revenue_target = 40
        form.conversion_event = False
        self.assertEqual((form.conversion_target, form.revenue_key, form.revenue_target), (0, False, 0))
        draft = form.save()
        self.assertFalse(draft.conversion_target or draft.revenue_key or draft.revenue_target)

    def test_campaign_form_clears_the_goal_property_value(self):
        form = Form(self.env["oducustomer.campaign"])
        form.name = "Goal property"
        form.conversion_event = "purchase"
        form.goal_filter_key = "store"
        form.goal_filter_value = "main"
        form.goal_filter_key = False
        self.assertFalse(form.goal_filter_value)

    def test_draft_goal_report_is_empty(self):
        draft = self.env["oducustomer.broadcast"].create(dict(
            name="Draft goal", segment_id=self.segment.id, template_id=self.linked.id,
            conversion_event="purchase", conversion_target=3, revenue_key="amount", revenue_target=50,
        ))
        self.assertFalse(draft.setup_issue)
        self.assertFalse(draft.goal_updated_at or draft.goal_breakdown)
        self.assertEqual((draft.goal_people, draft.goal_events, draft.goal_accepted, draft.goal_excluded), (0, 0, 0, 0))
        self.assertEqual((draft.goal_rate, draft.goal_revenue, draft.goal_revenue_progress), (0, 0, 0))
        campaign = self.campaign([dict(kind="email", template_id=self.linked.id)])
        self.assertFalse(campaign.goal_updated_at or campaign.goal_breakdown or campaign.goal_people)

    def test_goal_start_must_be_measurable_by_an_email_step(self):
        issue = "Choose a goal start supported by at least one email step."
        wait = dict(kind="wait", min_minutes=5, max_minutes=5)
        untracked = self.campaign(
            [wait, dict(kind="email", template_id=self.linked.id)],
            conversion_start="open", track_engagement=False,
        )
        with self.assertRaisesRegex(ValidationError, issue):
            untracked.action_schedule()
        self.assertEqual(untracked.state, "draft")
        untracked.track_engagement = True
        untracked.action_schedule()
        self.assertEqual(untracked.state, "running")

        linkless = self.campaign([dict(kind="email", template_id=self.plain.id)], conversion_start="click")
        with self.assertRaisesRegex(ValidationError, issue):
            linkless.action_schedule()
        opens_only = self.campaign(
            [dict(kind="email", template_id=self.linked.id, track_clicks=False)], conversion_start="click",
        )
        with self.assertRaisesRegex(ValidationError, issue):
            opens_only.action_schedule()
        # Variant B alone can carry the tracked link.
        linkless.step_ids.alternate_id = self.linked
        linkless.action_schedule()
        self.assertEqual(linkless.state, "running")
        self.assertTrue(linkless._supports_goal(linkless.revision[0]))

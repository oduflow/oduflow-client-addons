from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRevenue(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.start = fields.Datetime.now() - timedelta(days=5)
        cls.currency = cls.env.ref("base.USD")
        cls.profile, cls.other = cls.env["oducustomer.profile"].create([
            dict(name=key, external_id="revenue-" + key, subscribed=True, email=key + "@example.test")
            for key in ("first", "second")
        ])
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Goal test", profile_ids=[Command.set((cls.profile | cls.other).ids)],
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Offer", subject="Offer", body='<p><a href="https://shop.example.test">Offer</a></p>',
        ))
        cls.variant = cls.template.copy({"name": "Offer B"})
        cls.settings = dict(
            name="Revenue", segment_id=cls.segment.id, conversion_event="order.paid",
            conversion_days=1, conversion_target=2, revenue_key="gross", revenue_currency_key="ccy",
            revenue_currency_id=cls.currency.id, revenue_target=100,
        )
        cls.credits = cls.env["oducustomer.goal.credit"]

    def campaign(self, **kw):
        return self.env["oducustomer.campaign"].create(dict(
            self.settings | kw,
            step_ids=[Command.create(dict(
                kind="email", sequence=n, template_id=self.template.id, alternate_id=self.variant.id,
            )) for n in (1, 2)],
        ))

    def accepted(self, campaign, hour, step=1, variant="A", profile=None):
        profile = profile or self.profile
        journey = campaign.journey_ids.filtered(lambda j: j.profile_id == profile)
        stamp = self.start + timedelta(hours=hour)
        values = journey._email_values(campaign.revision[step - 1])
        values.update(
            state="accepted", campaign_id=campaign.id, profile_id=profile.id, step_sequence=step,
            journey_id=journey.id, due=stamp, finished_at=stamp, arm_id=campaign.arm_ids.filtered(
                lambda arm: arm.position == step and arm.variant == variant
            ).id,
        )
        return self.env["oducustomer.delivery"].create(values)

    def event(self, key, hour, value, currency="USD", profile=None, **extra):
        self.env["oducustomer.event"]._track_received(
            (profile or self.profile).external_id, key, "order.paid",
            dict(gross=value, ccy=currency, **extra), self.start + timedelta(hours=hour),
        )

    def refresh(self, campaign):
        summary = self.env["oducustomer.workflow.summary"]
        summary._request(campaign)
        snapshot = summary.search([("campaign_id", "=", campaign.id)])
        snapshot._refresh()
        return snapshot.payload["goal"]

    def test_latest_eligible_step_variant_event_and_contact(self):
        campaign = self.campaign(goal_filter_key="store", goal_filter_value="main")
        campaign.action_schedule()
        self.accepted(campaign, 0)
        self.accepted(campaign, 0, profile=self.other)
        self.event("early", 1, "10.455", store="main")
        self.event("later", 3, 60, store="main")
        self.event("later", 3, 60, store="main")
        self.event("two-purchases", 4, 30, store="main")
        self.event("different-store", 4, 100, store="elsewhere")
        self.event("late", 30, 100, store="main")
        self.assertEqual(self.refresh(campaign)["events"], 3)
        latest = self.accepted(campaign, 2, step=2, variant="B")
        goal = self.refresh(campaign)
        self.assertEqual(goal["rows"], [
            dict(step=1, variant="A", people=1, events=1, amount=10.46),
            dict(step=2, variant="B", people=1, events=2, amount=90.0),
        ])
        self.assertEqual(goal, self.refresh(campaign))
        self.assertEqual(campaign.goal_revenue, 100.46)
        self.assertEqual(campaign.goal_people, 1)
        self.assertEqual(campaign.goal_rate, 50)
        self.assertIn("90", campaign.goal_breakdown)
        records = self.credits.search(campaign.action_goal_credits()["domain"])
        self.assertEqual(len(records), 3)
        self.assertEqual(records.filtered(lambda row: row.variant == "B").delivery_id, latest)
        self.assertEqual(records[0].action_event()["res_id"], records[0].event_id.id)
        self.assertEqual(records[0].action_profile()["res_id"], self.profile.id)
        with self.assertRaises(UserError):
            campaign.revenue_key = "changed"
        with self.assertRaises(AccessError):
            records[0].with_user(self.env.ref("base.public_user")).action_event()

    def test_malformed_amounts_and_currency_do_not_change_contact_count(self):
        campaign = self.campaign()
        campaign.action_schedule()
        self.accepted(campaign, 0)
        for i, amount in enumerate((True, False, None, {}, ["3"], "-50", "1e90", "1,23", "9" * 60, 0)):
            self.event(f"bad-{i}", 1, amount)
        self.event("other-currency", 1, 100, "EUR")
        self.event("missing-currency", 1, 100, None)
        self.event("cash", 1, "25.70", "usd")
        goal = self.refresh(campaign)
        self.assertEqual(goal["amount"], 25.7)
        self.assertEqual(goal["events"], 13)
        self.assertEqual(goal["people"], 1)
        self.assertEqual(goal["excluded"], 11)
        self.assertEqual(self.credits.search_count([("result", "=", "credited")]), 2)

    def test_sent_boundaries_ties_gaps_and_reconciliation(self):
        campaign = self.campaign()
        campaign.action_schedule()
        first = self.accepted(campaign, 0)
        tied = self.accepted(campaign, 0, step=2, variant="B")
        later = self.accepted(campaign, 48)
        self.event("before", -1, 100)
        self.event("start", 0, 1)
        self.event("end", 24, 2)
        self.event("gap", 36, 100)
        self.event("second-window", 48, 4)
        self.event("other", 48, 100, profile=self.other)
        self.event("after", 73, 100)
        domain = campaign.action_goal_credits()["domain"]

        def allocations():
            return {r.external_id: r.delivery_id for r in self.credits.search(domain)}

        self.assertEqual(self.refresh(campaign)["amount"], 7)
        self.assertEqual(allocations(), {"start": tied, "end": tied, "second-window": later})
        # A corrected outcome can change the winner or invalidate a window.
        (tied | later).state = "failed"
        self.assertEqual(self.refresh(campaign)["amount"], 3)
        self.assertEqual(allocations(), {"start": first, "end": first})

    def test_delayed_engagement_keeps_acceptance_order(self):
        for hour in (38, 39, 41, 63, 64, 65):
            self.event(f"order-{hour}", hour, 1)
        for kind in ("open", "click"):
            with self.subTest(kind=kind):
                campaign = self.campaign(conversion_start=kind)
                campaign.action_schedule()
                first = self.accepted(campaign, 0)
                second = self.accepted(campaign, 1, step=2, variant="B")
                # The older message gets its first positive hit later. A hit
                # days after SMTP acceptance still gets the entire window.
                self.env["oducustomer.tracker"].create([
                    dict(delivery_id=d.id, kind=kind, first_at=self.start + timedelta(hours=h), hits=n)
                    for d, h, n in ((first, 2, 0), (first, 40, 1), (second, 39, 1), (second, 42, 1))
                ])
                self.assertEqual(self.refresh(campaign)["events"], 4)
                records = self.credits.search(campaign.action_goal_credits()["domain"])
                self.assertEqual({r.external_id: r.delivery_id for r in records}, {
                    "order-39": second, "order-41": second, "order-63": second, "order-64": first,
                })

    def test_broadcast_window_properties_and_variant(self):
        broadcast = self.env["oducustomer.broadcast"].create(dict(
            self.settings, template_id=self.template.id, ab_enabled=True, ab_template_id=self.variant.id,
            conversion_start="click", conversion_filter_ids=[
                Command.create(dict(property_name="sku", expected_value="ABC")),
            ],
        ))
        broadcast.action_confirm()
        campaign = broadcast.campaign_id
        campaign._freeze_audience()
        delivery = self.accepted(campaign, 0, variant="B")
        self.event("before", 1, 20, sku="ABC")
        self.env["oducustomer.tracker"].create(dict(
            delivery_id=delivery.id, kind="click", first_at=self.start + timedelta(hours=2), hits=1,
        ))
        self.event("wrong-item", 4, 30, sku="XYZ")
        self.event("right-item", 26, 40, sku="ABC")
        self.event("too-late", 27, 50, sku="ABC")
        goal = self.refresh(campaign)
        self.assertEqual(goal["amount"], 40)
        self.assertEqual(goal["rows"][0]["variant"], "B")
        self.assertEqual(broadcast.goal_events, 1)
        self.assertEqual(broadcast.goal_revenue, 40)
        self.assertEqual(self.credits.search(broadcast.action_goal_credits()["domain"]).external_id, "right-item")
        self.assertEqual(self.env["oducustomer.email.conversion"].search([]).delivery_id, delivery)

    def test_no_revenue_and_validation(self):
        campaign = self.campaign(revenue_key=False, revenue_target=0, conversion_start="open")
        campaign.action_schedule()
        delivery = self.accepted(campaign, 0)
        self.event("conversion", 2, 10)
        self.assertFalse(self.refresh(campaign)["people"])
        self.env["oducustomer.tracker"].create(dict(
            delivery_id=delivery.id, kind="open", first_at=self.start + timedelta(hours=1), hits=1,
        ))
        self.assertEqual(self.refresh(campaign)["people"], 1)
        self.assertEqual(campaign.goal_revenue, 0)
        for values in (
            dict(revenue_currency_key="gross"), dict(conversion_target=-1), dict(conversion_days=0),
            dict(revenue_key=False), dict(goal_filter_key="sku"), dict(conversion_event=False),
        ):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.campaign(**values).action_schedule()
        broadcast = self.env["oducustomer.broadcast"].create(dict(
            self.settings, template_id=self.template.id, revenue_currency_key=False,
        ))
        with self.assertRaises(ValidationError):
            broadcast.action_confirm()

    def test_click_target_requires_link_and_both_amount_keys(self):
        campaign = self.campaign(conversion_start="click")
        campaign.action_schedule()
        self.assertEqual(campaign.state, "running")
        self.template.body = self.variant.body = "<p>No tracked links</p>"
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.campaign(conversion_start="click").action_schedule()
        draft = self.campaign()
        draft.conversion_event = False
        draft._reset_goals()
        self.assertFalse(draft.revenue_key)
        self.assertFalse(draft.revenue_target)
        self.assertFalse(draft.conversion_target)

    def test_click_goal_ignores_direct_links_in_both_variants(self):
        (self.template | self.variant).write(dict(
            tag_links=True, utm_campaign="Offer", direct_urls="https://shop.example.test",
        ))
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.campaign(conversion_start="click").action_schedule()
        self.variant.direct_urls = False
        campaign = self.campaign(conversion_start="click")
        campaign.action_schedule()
        self.assertEqual(campaign.state, "running")

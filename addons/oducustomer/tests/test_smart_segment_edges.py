from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSmartSegmentEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.profiles = cls.env["oducustomer.profile"].create([
            dict(
                name=key, external_id="smart-edge-" + key, subscribed=key != "out",
                email=key + "@smart-edges.example.test", attributes=dict(plan=plan),
            )
            for key, plan in (("one", "pro"), ("two", "free"), ("out", "pro"))
        ])
        cls.segments = cls.env["oducustomer.segment"]
        cls.base = cls.segments.create(dict(name="Edge base", profile_ids=[Command.set(cls.profiles.ids)]))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Smart edges", subject="Hello", body="<p>Hi</p>",
        ))
        cls.now = fields.Datetime.now()

    def smart(self, *children, name="Smart edge", **values):
        return self.segments.create(dict(
            name=name, kind="domain", smart_rules=dict(kind="all", children=list(children)), **values,
        ))

    def attribute(self, n=0):
        return dict(kind="attribute", key=f"k{n}", op="exists")

    def campaign(self, segment, **values):
        campaign = self.env["oducustomer.campaign"].create(dict(
            name="Smart edges", segment_id=segment.id, trigger="segment",
            step_ids=[Command.create(dict(kind="email", template_id=self.template.id))], **values,
        ))
        campaign.action_schedule()
        return campaign

    def test_malformed_rules_are_refused(self):
        segment = self.smart(self.attribute())
        plan = dict(kind="attribute", key="plan", op="eq", value="pro")
        event = dict(kind="event", name="paid")
        click = dict(kind="email", metric="click")
        incomplete = "Complete each smart rule"
        cases = [
            ("not an object", incomplete),
            (dict(plan, negate="yes"), incomplete),
            (dict(kind=5), incomplete),
            (dict(kind="banana"), incomplete),
            (dict(kind="segment"), incomplete),
            (dict(kind="segment", segment_id=0), incomplete),
            (dict(kind="segment", segment_id=str(self.base.id)), incomplete),
            (dict(kind="segment", segment_id=True), incomplete),
            (dict(kind="segment", segment_id=self.base.id, days=1), incomplete),
            (dict(click, destination=" "), incomplete),
            (dict(click, destination="x" * 1025), incomplete),
            (dict(click, campaign_id=0), incomplete),
            (dict(click, campaign_id="1"), incomplete),
            (dict(click, campaign_id=2147483647), incomplete),
            (dict(kind="email", metric="open", destination="https://example.test/"), incomplete),
            (dict(kind="email", metric=["open"]), incomplete),
            (dict(kind="event"), incomplete),
            (dict(event, occurrence="sometimes"), incomplete),
            (dict(event, count=1000001), incomplete),
            (dict(event, key="total", op="eq"), incomplete),
            (dict(event, metric="open"), incomplete),
            (dict(kind="attribute", op="exists"), incomplete),
            (dict(plan, op="matches"), incomplete),
            (dict(plan, value=""), incomplete),
            (dict(plan, value=5), incomplete),
            (dict(plan, name="paid"), incomplete),
            (dict(event, days=-1), "36,500 days"),
            (dict(event, days=36501), "36,500 days"),
            (dict(click, days="7"), "36,500 days"),
            (dict(kind="segment", segment_id=2147483647), "Choose an existing segment"),
        ]
        for node, message in cases:
            with self.subTest(node=node), self.assertRaisesRegex(ValidationError, message), self.env.cr.savepoint():
                segment.smart_rules = dict(kind="all", children=[node])
        for rules in (plan, dict(kind="all", children="plan"), dict(kind="any")):
            with self.subTest(rules=rules), self.assertRaisesRegex(ValidationError, incomplete), self.env.cr.savepoint():
                segment.smart_rules = rules
        self.assertEqual(segment.smart_rules, dict(kind="all", children=[self.attribute()]))

    def test_depth_and_size_limits(self):
        def nested(levels):
            node = self.attribute()
            for _ in range(levels):
                node = dict(kind="any", children=[node])
            return node

        limit = "at most six levels and 64 rules"
        # The root group is the first level, so four nested groups put the rule on level six.
        self.assertTrue(self.smart(nested(4)))
        with self.assertRaisesRegex(ValidationError, limit):
            self.smart(nested(5))
        self.assertTrue(self.smart(*[self.attribute(n) for n in range(63)]))
        with self.assertRaisesRegex(ValidationError, limit):
            self.smart(*[self.attribute(n) for n in range(64)])

    def test_reference_chain_and_shared_rule_budget(self):
        chain = self.smart(self.attribute(), name="Chain 0")
        for level in range(1, 8):
            chain = self.smart(dict(kind="segment", segment_id=chain.id), name=f"Chain {level}")
        with self.assertRaisesRegex(ValidationError, "at most eight linked segments"):
            self.smart(dict(kind="segment", segment_id=chain.id), name="Chain 8")

        large = self.smart(*[self.attribute(n) for n in range(62)], name="Large")
        middle = self.smart(
            *[self.attribute(n) for n in range(61)], dict(kind="segment", segment_id=large.id), name="Middle",
        )
        reference = dict(kind="segment", segment_id=middle.id)
        budget = "at most 128 rules and groups across linked segments"
        with self.assertRaisesRegex(ValidationError, budget):
            self.smart(reference, self.attribute(), name="Over budget")
        top = self.smart(reference, name="Top")
        # Growing a shared segment is checked against every segment that depends on it.
        with self.assertRaisesRegex(ValidationError, budget), self.env.cr.savepoint():
            large.smart_rules = dict(kind="all", children=[self.attribute(n) for n in range(63)])
        self.assertEqual(len(large.smart_rules["children"]), 62)
        self.assertEqual(top._smart_references(), {middle.id})

    def test_unreferenced_segment_can_be_deleted(self):
        inner = self.smart(self.attribute(), name="Inner")
        outer = self.smart(dict(kind="segment", segment_id=inner.id), name="Outer")
        with self.assertRaisesRegex(ValidationError, "Remove this segment from other smart rules"):
            inner.unlink()
        outer.unlink()
        inner.unlink()
        self.assertFalse((inner | outer).exists())

    def test_negated_membership_search(self):
        pro = self.smart(dict(kind="attribute", key="plan", op="eq", value="pro"))
        mine = [("id", "in", self.profiles.ids)]
        members = self.profiles.search(mine + [("smart_match", "in", pro.ids)])
        self.assertEqual(members, self.profiles[0] | self.profiles[2])
        self.assertEqual(self.profiles.search(mine + [("smart_match", "not in", pro.ids)]), self.profiles[1])
        # Manual segments and segments without smart rules never match this field.
        self.assertFalse(self.profiles.search(mine + [("smart_match", "in", self.base.ids)]))

    def test_explain_action_and_labels(self):
        campaign = self.env["oducustomer.campaign"].create(dict(name="Explained source", segment_id=self.base.id))
        segment = self.smart(
            dict(kind="segment", segment_id=self.base.id),
            dict(
                kind="email", metric="click", destination="https://example.test/offer",
                campaign_id=campaign.id, days=7, negate=True,
            ),
        )
        action = segment.action_explain()
        self.assertEqual((action["res_model"], action["target"]), ("oducustomer.segment.explain", "new"))
        self.assertEqual(action["context"], {"default_segment_id": segment.id})
        wizards = self.env[action["res_model"]].with_context(action["context"])
        self.assertFalse(wizards.new({}).result)
        result = wizards.create(dict(profile_id=self.profiles[2].id)).result.splitlines()
        # The third contact is a member without email consent.
        self.assertEqual(result[:4], [
            "✓ Segment membership", "✗ Email consent", "✗ Eligible for audience preview", "✓ Other dynamic filters",
        ])
        self.assertEqual(result[4:], [
            "✓ All rules",
            "    ✓ Member of Edge base",
            "    ✓ Not (Email activity · click · https://example.test/offer · Explained source · Last 7 days)",
        ])
        plain = self.smart(dict(kind="email", metric="accepted"))
        result = wizards.create(dict(segment_id=plain.id, profile_id=self.profiles[0].id)).result.splitlines()
        self.assertEqual(result[4:], ["✗ All rules", "    ✗ Email activity · accepted"])
        manual = wizards.create(dict(segment_id=self.base.id, profile_id=self.profiles[0].id)).result.splitlines()
        self.assertEqual(manual, [
            "✓ Segment membership", "✓ Email consent", "✓ Eligible for audience preview", "✓ Manual membership",
        ])

    def test_rename_keeps_counts_and_nested_edit_reaches_dependents(self):
        inner = self.segments.create(dict(name="Inner", kind="domain", email_suffix="@nobody.example.test"))
        outer = self.smart(dict(kind="segment", segment_id=inner.id), name="Outer")
        outermost = self.smart(dict(kind="segment", segment_id=outer.id), name="Outermost")
        unrelated = self.smart(self.attribute(), name="Unrelated")
        chain = inner | outer | outermost
        repeating = self.campaign(outermost, segment_frequency="each_entry")
        single = self.campaign(outer)
        entries = self.env["oducustomer.segment.entry"].search([("campaign_id", "=", repeating.id)])
        self.assertFalse(entries)
        self.env.cr.execute(
            "UPDATE oducustomer_campaign SET scan_after=7,scan_due=%s WHERE id=%s", [self.now, single.id],
        )
        single.invalidate_recordset(["scan_after", "scan_due"])
        for segment in chain | unrelated:
            segment._observe_members(self.now)
        self.assertEqual((chain | unrelated).mapped("members"), [0, 0, 0, 0])

        inner.name = "Renamed inner"
        self.assertEqual((chain | unrelated).mapped("observed_at"), [self.now] * 4)

        inner.email_suffix = "@smart-edges.example.test"
        self.assertEqual((chain | unrelated).mapped("observed_at"), [False, False, False, self.now])
        single.invalidate_recordset(["scan_after", "scan_due"])
        self.assertEqual((single.scan_after, single.scan_due), (0, False))
        entries = self.env["oducustomer.segment.entry"].search([("campaign_id", "=", repeating.id)])
        self.assertEqual(entries.profile_id, self.profiles)
        self.assertEqual(entries.filtered("pending").profile_id, self.profiles[:2])

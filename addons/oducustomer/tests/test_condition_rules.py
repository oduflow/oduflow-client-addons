from datetime import datetime, timedelta
from decimal import Decimal

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from ..conditions import decimal_value, event_queue_only


@tagged("post_install", "-at_install")
class TestConditionRules(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Keep the running service on the installed snapshot; this transaction
        # resolves the XML IDs to private fixtures.
        data = cls.env["ir.model.data"]
        queue = cls.env["oducustomer.tracking.queue"].create({})
        data.search(
            [("module", "=", "oducustomer"), ("name", "=", "tracking_queue")]
        ).res_id = queue.id
        config = cls.env["oducustomer.service.config"].create(
            {"public_url": "https://tracking.example.test"}
        )
        data.search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = config.id
        worker = (
            cls.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="condition-rules-worker",
                    name="Condition worker",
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
        cls.delivery = cls.env["oducustomer.delivery"].with_user(worker)
        cls.profile = cls.env["oducustomer.profile"].create(
            dict(
                name="Rule contact",
                email="condition-rules@example.test",
                external_id="condition-rules",
                subscribed=True,
            )
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(name="Rule demo", profile_ids=[Command.link(cls.profile.id)])
        )
        cls.url = "https://shop.example.test/rules"
        cls.template = cls.env["oducustomer.template"].create(
            dict(
                name="Invite",
                subject="Hello",
                body='<p><a href="%s">Open</a></p>' % cls.url,
            )
        )
        cls.email = dict(kind="email", template_id=cls.template.id)

    def campaign(self, *steps, **values):
        return self.env["oducustomer.campaign"].create(
            dict(
                name="Condition rules",
                segment_id=self.segment.id,
                step_ids=[
                    Command.create(dict(step, sequence=n))
                    for n, step in enumerate(steps)
                ],
                **values,
            )
        )

    def assertInvalid(self, action, message):
        with self.assertRaises(ValidationError) as error:
            action()
        self.assertEqual(error.exception.args[0], message)

    def accept(self):
        for job in self.delivery.claim_batch():
            self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
            self.delivery.finish(job["id"], job["claim"], "accepted")

    def test_decimal_literals(self):
        self.assertEqual(decimal_value(" 1,5 "), Decimal("1.5"))
        self.assertEqual(decimal_value(-2), Decimal("-2"))
        for value in (True, None, [], "", "1.2.3", "0x10", "NaN"):
            self.assertIsNone(decimal_value(value), value)
        # A well-formed literal can still exceed the decimal exponent range.
        self.assertIsNone(decimal_value("1e9999999999999999999"))

    def test_rule_descriptions(self):
        c = self.campaign(self.email, dict(kind="branch"))
        mail, gate = c.step_ids
        rules = self.env["oducustomer.condition"].create(
            [
                dict(step_id=gate.id, **values)
                for values in [
                    dict(
                        source="message",
                        message_id=mail.id,
                        metric="click",
                        click_destination=self.url,
                    ),
                    dict(source="message", message_id=mail.id, metric="open"),
                    dict(source="segment", segment_id=self.segment.id),
                    dict(source="event", key="purchase", negate=True),
                    dict(source="profile", key="points", comparison="gt", value="5"),
                    dict(
                        source="journey", key="vip", comparison="exists", value="unused"
                    ),
                    dict(
                        source="entry",
                        key="amount",
                        comparison="between",
                        value="5",
                        upper_value="10",
                    ),
                    dict(
                        source="signup", key="amount", comparison="between", value="5"
                    ),
                    dict(source="segment"),
                ]
            ]
        )
        self.assertEqual(
            rules.mapped("description")[:8],
            [
                "Invite · Clicked · " + self.url,
                "Invite · Opened",
                "Rule demo",
                "Not (purchase)",
                "points Greater than 5",
                "vip Exists",
                "amount Between (inclusive) 5 – 10",
                "amount Between (inclusive) 5 – …",
            ],
        )
        self.assertFalse(rules[8].description)
        self.assertEqual(rules[0].click_options, [self.url])

    def test_rule_owner_is_fixed_and_removal_needs_a_draft(self):
        c = self.campaign(
            dict(kind="branch", rule_ids=[Command.create(dict(source="event", key="a"))]),
            self.email,
            dict(kind="branch"),
        )
        gate, mail, other = c.step_ids
        gate.yes_id = mail
        rule = gate.rule_ids
        self.assertInvalid(
            lambda: rule.write({"step_id": other.id}),
            "A condition stays with its original owner.",
        )
        rule.write({"step_id": gate.id, "key": "b"})
        self.assertEqual(rule.key, "b")
        spare = self.env["oducustomer.condition"].create(
            dict(step_id=gate.id, source="event", key="spare")
        )
        spare.unlink()
        self.assertEqual(gate.rule_ids, rule)
        other.unlink()
        c.action_schedule()
        with self.assertRaises(UserError):
            rule.unlink()
        self.assertTrue(rule.exists())

    def test_rules_need_a_value_or_segment_to_publish(self):
        c = self.campaign(
            dict(
                kind="branch",
                rule_ids=[Command.create(dict(source="profile", key="plan"))],
            ),
            self.email,
        )
        gate, mail = c.step_ids
        gate.yes_id = mail
        rule = gate.rule_ids
        self.assertInvalid(c.action_schedule, "Enter the comparison value.")
        rule.key = " "
        self.assertInvalid(c.action_schedule, "Enter the attribute key or event name.")
        rule.write(dict(source="segment", key=False))
        self.assertInvalid(c.action_schedule, "Choose a segment.")
        rule.write(dict(source="profile", key="plan", comparison="exists"))
        c.action_schedule()
        self.assertEqual(
            c.revision[0]["rules"],
            [
                dict(
                    id=rule.id,
                    group=1,
                    source="profile",
                    negate=False,
                    key="plan",
                    op="exists",
                    value=False,
                )
            ],
        )

    def test_earlier_emails_follow_sequence_then_id(self):
        c = self.campaign(
            self.email, dict(kind="wait"), self.email, dict(kind="branch")
        )
        first, wait, second, gate = c.step_ids
        self.assertEqual(gate.earlier_email_ids, first | second)
        self.assertEqual(second.earlier_email_ids, first)
        self.assertFalse(first.earlier_email_ids)
        # Equal sequences fall back to creation order.
        second.sequence = gate.sequence
        self.assertEqual(gate.earlier_email_ids, first | second)
        self.assertEqual(second.earlier_email_ids, first)
        unsaved = self.env["oducustomer.step"].new(
            dict(campaign_id=c.id, kind="branch", sequence=first.sequence)
        )
        self.assertEqual(unsaved.earlier_email_ids._origin, first)

    def test_wait_until_needs_a_timeout_and_a_condition(self):
        c = self.campaign(dict(kind="until", timeout_minutes=0), self.email)
        gate, mail = c.step_ids
        gate.yes_id = mail
        self.assertInvalid(
            c.action_schedule, "Choose a timeout of 1 to 5,256,000 minutes."
        )
        gate.timeout_minutes = 5256001
        self.assertInvalid(
            c.action_schedule, "Choose a timeout of 1 to 5,256,000 minutes."
        )
        gate.timeout_minutes = 5256000
        self.assertInvalid(c.action_schedule, "Add a condition to Wait Until.")
        gate.rule_ids = [Command.create(dict(source="event", key="replied"))]
        c.action_schedule()
        self.assertEqual(c.revision[0]["timeout_minutes"], 5256000)

    def test_window_configuration_and_preview_action(self):
        invalid = "Select days, a time zone and two different HH:MM times."
        c = self.campaign(
            dict(kind="window", window_zone="UTC", window_start="22:00", window_end="24:00"),
            self.email,
        )
        window, mail = c.step_ids
        self.assertEqual(
            window._window_config(),
            dict(days=[0, 1, 2, 3, 4], zone="UTC", zone_source="fixed", start=1320, end=1440),
        )
        self.assertInvalid(
            mail.action_preview_window, "Select a Time Window step."
        )
        action = window.action_preview_window()
        self.assertEqual(
            (action["res_model"], action["target"], action["context"]),
            ("oducustomer.window.preview", "new", {"default_step_id": window.id}),
        )
        for values in (
            dict(window_start="24:00"),
            dict(window_start="22:00", window_end="22:00"),
            dict(window_end="9:00"),
            dict(window_end=False),
            dict(window_end="24:00", window_zone=False),
            dict(window_zone="UTC", mon=False, tue=False, wed=False, thu=False, fri=False),
        ):
            window.write(values)
            with self.subTest(values=values):
                self.assertInvalid(window._window_config, invalid)
                self.assertInvalid(window.action_preview_window, invalid)
        self.assertInvalid(c.action_schedule, invalid)
        window.sun = True
        c.action_schedule()
        self.assertEqual(c.revision[0]["window"]["days"], [6])

    def test_window_preview_waits_for_its_inputs(self):
        c = self.campaign(
            dict(kind="window", window_zone="UTC", window_start="22:00", window_end="24:00"),
            self.email,
        )
        previews = self.env["oducustomer.window.preview"]
        for values in ({}, dict(step_id=c.step_ids[0].id)):
            preview = previews.new(dict(values, arrival="2027-01-04 06:00:00"))
            self.assertFalse(
                preview.source or preview.status or preview.passes_at
                or preview.used_zone or preview.local_time or preview.profile_zone
            )
        # Monday 23:30 UTC is inside a window that closes at midnight.
        preview = previews.new(
            dict(
                step_id=c.step_ids[0].id,
                profile_id=self.profile.id,
                arrival="2027-01-04 23:30:00",
            )
        )
        self.assertEqual((preview.source, preview.status), ("fixed", "open"))
        self.assertEqual(preview.passes_at, datetime(2027, 1, 4, 23, 30))
        preview.arrival = "2027-01-05 00:00:00"
        self.assertEqual(preview.status, "wait")
        self.assertEqual(preview.passes_at, datetime(2027, 1, 5, 22, 0))
        self.assertEqual(preview.local_time, "2027-01-05 22:00:00+00:00")

    def test_event_queue_only_waits(self):
        def rule(source, metric=None):
            return dict(source=source, metric=metric)

        event = rule("event")
        self.assertTrue(event_queue_only(dict(rules=[event])))
        self.assertTrue(event_queue_only(dict(rules=[rule("message", "converted")])))
        # Delivery outcomes and stored data need no pending open or click.
        self.assertTrue(
            event_queue_only(
                dict(
                    rules=[
                        rule("message", "failed"),
                        rule("profile"),
                        rule("segment"),
                        event,
                    ]
                )
            )
        )
        self.assertTrue(
            event_queue_only(
                dict(
                    wait_paths=[
                        dict(rules=[rule("message", "accepted")]),
                        dict(elapsed_minutes=5),
                        dict(rules=[event]),
                    ]
                )
            )
        )
        self.assertFalse(event_queue_only(dict(rules=[event, rule("message", "open")])))
        self.assertFalse(event_queue_only(dict(rules=[rule("message", "click"), event])))
        self.assertFalse(event_queue_only(dict(rules=[rule("message", "skipped")])))
        self.assertFalse(event_queue_only(dict(rules=[rule("journey")])))
        self.assertFalse(event_queue_only(dict(wait_paths=[dict(elapsed_minutes=5)])))

    def test_parked_wait_records_its_queue_dependency(self):
        c = self.campaign(self.email, dict(kind="until"), self.email)
        invite, gate, follow = c.step_ids
        gate.write(
            dict(
                yes_id=follow.id,
                rule_ids=[
                    Command.create(dict(source="event", key="replied")),
                    Command.create(
                        dict(source="message", message_id=invite.id, metric="failed")
                    ),
                ],
            )
        )
        c.action_schedule()
        self.accept()
        self.delivery.claim_batch()
        journey = c.journey_ids
        self.assertEqual((journey.state, journey.parked_step), ("waiting", 2))
        self.assertTrue(journey.wait_event_queue_only)

    def test_accepted_metric_at_a_past_deadline(self):
        c = self.campaign(self.email, dict(kind="until"), self.email)
        invite, gate, follow = c.step_ids
        gate.write(
            dict(
                yes_id=follow.id,
                rule_ids=[
                    Command.create(
                        dict(source="message", message_id=invite.id, metric="accepted")
                    )
                ],
            )
        )
        c.action_schedule()
        self.accept()
        journey = c.journey_ids
        delivery = c.delivery_ids
        finished = delivery.finished_at
        spec = c.revision[1]
        self.assertTrue(finished)
        self.assertTrue(journey._matches_rules(spec))
        self.assertTrue(journey._matches_rules(spec, finished + timedelta(seconds=1)))
        self.assertFalse(journey._matches_rules(spec, finished - timedelta(seconds=1)))
        # Historical accepted deliveries may lack a completion timestamp.
        delivery.finished_at = False
        self.assertTrue(journey._matches_rules(spec, finished - timedelta(seconds=1)))

    def test_overdue_page_rules_out_contacts_without_the_conversion_event(self):
        second = self.profile.copy(
            dict(
                name="Second",
                email="condition-second@example.test",
                external_id="condition-second",
            )
        )
        self.segment.profile_ids = [Command.link(second.id)]
        c = self.campaign(
            dict(self.email, conversion_event="purchase"),
            dict(kind="until", timeout_minutes=1),
            self.email,
        )
        invite, gate, follow = c.step_ids
        gate.write(
            dict(
                yes_id=follow.id,
                rule_ids=[
                    Command.create(
                        dict(source="message", metric="converted", message_id=invite.id)
                    )
                ],
            )
        )
        c.action_schedule()
        self.accept()
        self.delivery.claim_batch()
        deadline = fields.Datetime.now() - timedelta(seconds=5)
        c.delivery_ids.write(dict(finished_at=deadline - timedelta(minutes=5)))
        self.env["oducustomer.event"]._track_received(
            self.profile.external_id, "condition-purchase", "purchase", {}, deadline
        )
        c.journey_ids.write(dict(due=deadline, wait_deadline=deadline))
        jobs = self.delivery.claim_batch()
        self.assertEqual([job["email"] for job in jobs], [self.profile.email])
        self.assertEqual(
            {
                v.journey_id.profile_id.id: v.outcome
                for v in c.journey_ids.visit_ids
                if v.position == 2
            },
            {self.profile.id: "matched", second.id: "timeout"},
        )

    def test_waiters_wake_only_for_a_named_journey_or_contact(self):
        c = self.campaign(
            dict(
                kind="until",
                timeout_minutes=60,
                rule_ids=[Command.create(dict(source="profile", key="vip", comparison="exists"))],
            ),
            self.email,
        )
        c.step_ids[0].yes_id = c.step_ids[1]
        c.action_schedule()
        self.delivery.claim_batch()
        journey = c.journey_ids
        parked = journey.due
        self.assertTrue(parked > fields.Datetime.now())
        journeys = self.env["oducustomer.journey"]
        journeys._notify_waiters()
        journeys._notify_waiters(journey=journeys, profile=self.profile.browse())
        self.assertEqual(journey.due, parked)
        journeys._notify_waiters(profile=self.profile)
        self.assertTrue(journey.due <= fields.Datetime.now())
        self.assertTrue(journey.wait_deadline)

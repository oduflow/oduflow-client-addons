from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSimulation(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = (
            cls.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="simulation-marketer",
                    name="Simulation",
                    group_ids=[
                        Command.set(
                            [
                                cls.env.ref("base.group_user").id,
                                cls.env.ref("oducustomer.group_marketer").id,
                            ]
                        )
                    ],
                )
            )
        )
        cls.person = cls.env["oducustomer.profile"].create(
            dict(
                name="Mira",
                email="simulation@example.test",
                external_id="simulation-mira",
                subscribed=True,
                attributes={"points": 99, "timezone": "Europe/Chisinau"},
            )
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(name="Demo", profile_ids=[Command.link(cls.person.id)])
        )
        cls.url = "https://shop.example.test/offer"
        cls.template = cls.env["oducustomer.template"].create(
            dict(
                name="Invite",
                subject="Hi {{name}} · {{profile.points}}",
                body='<p>Your offer</p><a href="%s">Open</a><img src="https://shop.example.test/image.jpg"/>'
                % cls.url,
            )
        )
        cls.email = dict(kind="email", template_id=cls.template.id)

    def workflow(self, *steps, **values):
        return (
            self.env["oducustomer.campaign"]
            .create(
                dict(
                    name="Simulation",
                    segment_id=self.segment.id,
                    step_ids=[
                        Command.create(dict(step, sequence=n))
                        for n, step in enumerate(steps)
                    ],
                    **values,
                )
            )
            .with_user(self.user)
        )

    def simulate(self, campaign, **options):
        self.env.flush_all()
        # Even a draft must not queue work, mutate the profile, create an arm,
        # publish an experiment, write visits, or wake a service via NOTIFY.
        execute = type(self.env.cr).execute

        def read_only(cr, query, *args, **kwargs):
            statement = getattr(query, "code", str(query)).lstrip().upper()
            self.assertNotRegex(
                statement,
                r"^(INSERT|DELETE|UPDATE|NOTIFY|CREATE|ALTER|DROP|TRUNCATE)\b",
            )
            return execute(cr, query, *args, **kwargs)

        with patch.object(type(self.env.cr), "execute", read_only):
            result = campaign.workflow_simulate(
                self.person.id, dict(start_at="2027-01-04 06:00:00", **options)
            )
            self.env.flush_all()
        self.assertFalse(campaign.delivery_ids)
        self.assertFalse(self.person.event_ids)
        self.assertEqual(self.person.attributes["points"], 99)
        return result

    def test_numeric_branch_virtual_delay_and_preview(self):
        c = self.workflow(
            dict(
                kind="branch",
                rule_ids=[
                    Command.create(
                        dict(
                            source="profile",
                            key="points",
                            comparison="gte",
                            value="100",
                        )
                    )
                ],
            ),
            dict(kind="wait", min_minutes=10, max_minutes=10),
            self.email,
        )
        c.step_ids[0].yes_id = c.step_ids[1]
        self.assertEqual(self.simulate(c)["steps"][0]["port"], "no")
        run = self.simulate(c, attributes={"points": 100})
        self.assertEqual(run["status"], "done")
        gate, wait, mail = run["steps"]
        self.assertEqual(gate["port"], "yes")
        self.assertEqual(wait["until"], "2027-01-04 06:10:00")
        self.assertEqual(mail["subject"], "Hi Mira · 100")
        self.assertIn("Your offer", mail["preview"])
        self.assertNotIn("https:", mail["preview"])
        self.assertFalse(c.journey_ids)
        self.assertFalse(c.revision)

    def test_draft_ab_and_holdout_are_pure_then_use_published_snapshot(self):
        variant = self.template.copy(dict(name="Second", subject="Second"))
        c = self.workflow(
            dict(self.email, alternate_id=variant.id),
            dict(kind="experiment", success_event=" activated "),
            self.email,
        )
        first, experiment, last = c.step_ids
        experiment.route_ids = [
            Command.create(dict(name="Holdout", share=50, is_control=True)),
            Command.create(dict(name="Reward", share=50, target_id=last.id)),
        ]
        draft = self.simulate(c)
        arms = self.env["oducustomer.arm"]
        self.assertFalse(arms.search([("campaign_id", "=", c.id)]))
        self.assertEqual(experiment.success_event, " activated ")
        c.action_schedule()
        self.assertEqual(experiment.success_event, "activated")
        self.assertEqual(arms.search_count([("campaign_id", "=", c.id)]), 2)
        (self.template | variant).write({"subject": "Unpublished"})
        saved = self.simulate(c)
        self.assertEqual(saved["steps"], draft["steps"])
        self.assertNotIn("Unpublished", saved["steps"][0]["subject"])

    def test_wait_for_click_deadline_and_failure(self):
        c = self.workflow(
            self.email, dict(kind="until", timeout_minutes=30), self.email
        )
        invite, gate, follow = c.step_ids
        gate.write(
            dict(
                yes_id=follow.id,
                rule_ids=[
                    Command.create(
                        dict(
                            source="message",
                            message_id=invite.id,
                            metric="click",
                            click_destination=self.url,
                        )
                    )
                ],
            )
        )
        key = str(invite.id)
        self.assertEqual(c.workflow_simulation_links()[key], [self.url])
        for minutes, url, port in [
            (10, self.url, "matched"),
            (30, self.url, "matched"),
            (31, self.url, "timeout"),
            (3, self.url + "x", "timeout"),
        ]:
            result = self.simulate(
                c, emails={key: dict(outcome="click", minutes=minutes, url=url)}
            )
            self.assertEqual(result["steps"][1]["port"], port)
        self.assertEqual(
            self.simulate(c, emails={key: dict(outcome="failed")})["status"], "waiting"
        )
        gate.rule_ids.write(dict(metric="failed", click_destination=False))
        self.assertEqual(
            self.simulate(c, emails={key: dict(outcome="failed")})["steps"][1]["port"],
            "matched",
        )

    def test_trigger_relative_time_and_ordered_wait(self):
        c = self.workflow(
            dict(kind="until", wait_mode="paths", timeout_minutes=90),
            self.email,
            trigger="event",
            trigger_event="registered",
        )
        gate, mail = c.step_ids
        gate.route_ids = [
            Command.create(
                dict(
                    name="Reminder",
                    sequence=1,
                    wait_kind="event_time",
                    time_key="starts_at",
                    time_direction="before",
                    time_minutes=60,
                    target_id=mail.id,
                )
            ),
            Command.create(
                dict(
                    name="Elapsed", sequence=2, wait_kind="elapsed", elapsed_minutes=30
                )
            ),
        ]
        test = self.simulate(c, trigger={"starts_at": "2027-01-04T07:30:00Z"})
        self.assertEqual(test["steps"][0]["reason"], "Reminder")
        self.assertEqual(test["steps"][1]["at"], "2027-01-04 06:30:00")
        self.assertEqual(self.simulate(c)["steps"][0]["reason"], "Elapsed")

    def test_conversion_belongs_to_most_recent_eligible_email(self):
        email = dict(
            self.email,
            conversion_event="purchase",
            conversion_unit="minutes",
            conversion_window=60,
        )
        c = self.workflow(
            email,
            dict(email, conversion_window=10),
            dict(kind="until", timeout_minutes=40),
            self.email,
            trigger="event",
            trigger_event="purchase",
        )
        a, b, gate, last = c.step_ids
        gate.write(
            dict(
                yes_id=last.id,
                rule_ids=[
                    Command.create(
                        dict(source="message", message_id=a.id, metric="converted")
                    )
                ],
            )
        )
        purchase = dict(name="purchase", minutes=5)
        self.assertEqual(
            self.simulate(c, events=[purchase])["steps"][2]["port"], "timeout"
        )
        result = self.simulate(c, events=[purchase, dict(purchase, minutes=15)])
        self.assertEqual(result["steps"][2]["until"], "2027-01-04 06:15:00")
        gate.rule_ids.message_id = b
        self.assertEqual(
            self.simulate(c, events=[purchase])["steps"][2]["port"], "matched"
        )

    def test_emitted_goal_between_two_emails_at_the_same_instant(self):
        email = dict(self.email, conversion_event="purchase")
        c = self.workflow(
            email,
            dict(kind="send_event", emitted_name="purchase", event_data_mode="json"),
            email,
            dict(kind="branch"),
            self.email,
        )
        a, _, b, gate, last = c.step_ids
        gate.write(
            dict(
                yes_id=last.id,
                rule_ids=[
                    Command.create(
                        dict(source="message", message_id=a.id, metric="converted")
                    )
                ],
            )
        )
        self.assertEqual(self.simulate(c)["steps"][3]["port"], "yes")
        gate.rule_ids.message_id = b
        self.assertEqual(self.simulate(c)["steps"][3]["port"], "no")

    def test_policy_window_and_review(self):
        c = self.workflow(
            dict(kind="window", window_zone_source="contact", window_zone="UTC"),
            self.email,
            dict(self.email, frequency_count=1, frequency_hours=24),
            dict(self.email, send_mode="draft"),
        )
        result = self.simulate(c)
        self.assertEqual(result["status"], "waiting")
        self.assertEqual(result["steps"][0]["until"], "2027-01-04 07:00:00")
        self.assertEqual(
            [s["outcome"] for s in result["steps"]],
            ["visited", "accepted", "skipped", "draft"],
        )
        self.assertEqual(
            self.simulate(c, attributes={"timezone": "bad"})["steps"][0]["until"],
            "2027-01-04 09:00:00",
        )

    def test_entry_goal_and_consent(self):
        c = self.workflow(
            dict(
                kind="until",
                timeout_minutes=10,
                rule_ids=[Command.create(dict(source="event", key="opened"))],
            ),
            self.email,
            goal_event="unsubscribe",
            trigger="event",
            trigger_event="registered",
            entry_rule_ids=[
                Command.create(
                    dict(source="entry", key="plan", comparison="eq", value="gold")
                )
            ],
        )
        c.step_ids[0].yes_id = c.step_ids[1]
        self.assertEqual(self.simulate(c)["status"], "blocked")
        result = self.simulate(
            c, trigger={"plan": "gold"}, events=[dict(name="unsubscribe", minutes=3)]
        )
        self.assertEqual(result["status"], "exit")
        self.assertEqual(result["steps"][0]["until"], "2027-01-04 06:03:00")
        self.person.subscribed = False
        self.assertEqual(
            self.simulate(c, trigger={"plan": "gold"})["status"], "blocked"
        )

    def test_split_first_matching_path_and_otherwise(self):
        c = self.workflow(
            dict(kind="split", split_source="journey", split_key="amount"),
            dict(self.email, finish_here=True),
            self.email,
            trigger="api",
        )
        gate, large, small = c.step_ids
        gate.route_ids = [
            Command.create(
                dict(
                    name="Large order",
                    sequence=1,
                    target_id=large.id,
                    comparison="gte",
                    value="100",
                )
            ),
            Command.create(
                dict(
                    name="Any order",
                    sequence=2,
                    target_id=small.id,
                    comparison="gt",
                    value="0",
                )
            ),
        ]
        for amount, expected in [(100, large), (99, small)]:
            run = self.simulate(c, trigger={"amount": amount})
            self.assertEqual(run["steps"][-1]["step_id"], expected.id)
        self.assertEqual(self.simulate(c)["steps"][0]["port"], "otherwise")

    def test_replay_cohort_and_disabled_tracking(self):
        c = self.workflow(dict(kind="cohort"), dict(self.email, track_clicks=False))
        gate, mail = c.step_ids
        gate.route_ids = [
            Command.create(dict(name=name, share=50, target_id=mail.id))
            for name in ("A", "B")
        ]
        self.assertEqual(c.workflow_simulation_links()[str(mail.id)], [])
        first = self.simulate(
            c, emails={str(mail.id): dict(outcome="click", url=self.url)}
        )
        self.assertIn("cannot be tracked", " ".join(first["steps"][1]["details"]))
        c.action_schedule()
        self.assertEqual(
            first["steps"][0]["port"], self.simulate(c)["steps"][0]["port"]
        )
        self.assertEqual(
            first["steps"][0]["port"], c.journey_ids._named_path(c.revision[0])[0]
        )

    def test_access_and_bounds(self):
        c = self.workflow(self.email)
        visitor = c.with_user(self.env.ref("base.public_user"))
        for func in [
            visitor.workflow_use_cases,
            visitor.workflow_simulation_links,
            lambda: visitor.workflow_simulate(self.person.id),
        ]:
            with self.assertRaises(AccessError):
                func()
        for opts in (
            [],
            {"start_at": "invalid"},
            {"attributes": 0},
            {"events": [{}]},
            {"events": [dict(name="x", minutes=True)]},
            {"emails": {"0": dict(outcome="click")}},
            {"events": [dict(name="x")] * 21},
            {"trigger": {"a": "x" * 65537}},
        ):
            with self.assertRaises(ValidationError):
                c.workflow_simulate(self.person.id, opts)
        self.assertIn("### 12.", c.workflow_use_cases())
        self.assertIn("### 45.", c.workflow_use_cases())

    def test_select_guide_independently_of_odoo_languages(self):
        campaign = self.env["oducustomer.campaign"].with_user(self.user)
        for lang, title in (
            ("ru", "Кейсы применения"),
            ("pl", "Przykłady zastosowań"),
            ("en", "OduCustomer use cases"),
        ):
            text = campaign.workflow_use_cases(lang)
            self.assertIn(title, text)
            self.assertEqual(text.count("### "), 45)
        self.assertEqual(
            campaign.workflow_use_cases("../fr"), campaign.workflow_use_cases("en")
        )

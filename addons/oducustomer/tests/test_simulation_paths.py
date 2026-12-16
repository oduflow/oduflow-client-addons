from unittest.mock import patch

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

from ..simulation import Simulation


@tagged("post_install", "-at_install")
class TestSimulationPaths(TransactionCase):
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
        cls.config = cls.env["oducustomer.service.config"].create(
            {"public_url": "https://tracking.example.test"}
        )
        data.search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = cls.config.id

        def user(login, group):
            return (
                cls.env["res.users"]
                .with_context(no_reset_password=True)
                .create(
                    dict(
                        login=login,
                        name=login,
                        group_ids=[
                            Command.set(
                                [
                                    cls.env.ref("base.group_user").id,
                                    cls.env.ref(group).id,
                                ]
                            )
                        ],
                    )
                )
            )

        cls.user = user("simulation-paths-marketer", "oducustomer.group_marketer")
        cls.delivery = cls.env["oducustomer.delivery"].with_user(
            user("simulation-paths-worker", "oducustomer.group_worker")
        )
        cls.person = cls.env["oducustomer.profile"].create(
            dict(
                name="Mira",
                email="simulation-paths@example.test",
                external_id="simulation-paths-mira",
                subscribed=True,
                attributes={"points": 99, "timezone": "Europe/Chisinau"},
            )
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(name="Path demo", profile_ids=[Command.link(cls.person.id)])
        )
        cls.url = "https://shop.example.test/offer"
        cls.template = cls.env["oducustomer.template"].create(
            dict(
                name="Invite",
                subject="Hi {{name}}",
                body='<p>Your offer</p><a href="%s">Open</a>' % cls.url,
            )
        )
        cls.email = dict(kind="email", template_id=cls.template.id)

    def workflow(self, *steps, **values):
        values.setdefault("segment_id", self.segment.id)
        return (
            self.env["oducustomer.campaign"]
            .create(
                dict(
                    name="Simulation paths",
                    step_ids=[
                        Command.create(dict(step, sequence=n))
                        for n, step in enumerate(steps)
                    ],
                    **values,
                )
            )
            .with_user(self.user)
        )

    def simulate(self, campaign, profile=None, **options):
        profile = profile or self.person
        events = len(profile.event_ids)
        deliveries = len(campaign.delivery_ids)
        journeys = len(campaign.journey_ids)
        result = campaign.workflow_simulate(
            profile.id, dict(start_at="2027-01-04 06:00:00", **options)
        )
        self.env.flush_all()
        self.assertEqual(len(profile.event_ids), events)
        self.assertEqual(len(campaign.delivery_ids), deliveries)
        self.assertEqual(len(campaign.journey_ids), journeys)
        return result

    def profile_rule(self, **values):
        return Command.create(dict(source="profile", key="points", **values))

    def test_published_links_follow_the_frozen_tracking_snapshot(self):
        other = "https://shop.example.test/variant"
        variant = self.template.copy(
            dict(name="Variant", body='<p><a href="%s">Compare</a></p>' % other)
        )
        c = self.workflow(
            dict(self.email, alternate_id=variant.id),
            dict(self.email, track_clicks=False),
        )
        tested, untracked = c.step_ids
        c.action_schedule()
        (self.template | variant).write({"body": "<p>Edited after publication</p>"})
        links = c.workflow_simulation_links()
        self.assertEqual(links[str(tested.id)], [self.url, other])
        self.assertEqual(links[str(untracked.id)], [])

    def test_contact_must_be_an_existing_integer_id(self):
        c = self.workflow(self.email)
        removed = self.person.copy(
            dict(external_id="simulation-paths-removed", email="removed@example.test")
        )
        removed_id = removed.id
        removed.unlink()
        for profile_id in ("1", str(self.person.id), True, None, 0, 2**31, removed_id):
            with self.subTest(profile_id=profile_id), self.assertRaises(
                ValidationError
            ) as error:
                c.workflow_simulate(profile_id, {})
            self.assertEqual(error.exception.args[0], "Choose an existing contact.")

    def test_bypassed_email_has_no_metric(self):
        c = self.workflow(
            dict(kind="branch", rule_ids=[self.profile_rule(comparison="gte", value="100")]),
            self.email,
            dict(kind="branch"),
            self.email,
        )
        gate, invite, accepted, thanks = c.step_ids
        gate.write(dict(yes_id=invite.id, no_id=accepted.id))
        accepted.write(
            dict(
                yes_id=thanks.id,
                rule_ids=[
                    Command.create(
                        dict(source="message", message_id=invite.id, metric="accepted")
                    )
                ],
            )
        )
        bypassed = self.simulate(c)
        self.assertEqual(
            [(s["step_id"], s["port"]) for s in bypassed["steps"]],
            [(gate.id, "no"), (accepted.id, "no")],
        )
        self.assertEqual(bypassed["steps"][1]["details"], ["✕ #2 SMTP accepted"])
        sent = self.simulate(c, attributes={"points": 100})
        self.assertEqual(
            [s["step_id"] for s in sent["steps"]],
            [gate.id, invite.id, accepted.id, thanks.id],
        )
        self.assertEqual(sent["steps"][2]["details"], ["✓ #2 SMTP accepted"])

    def test_conversion_ignores_a_newer_email_whose_window_expired(self):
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
        )
        first, _, gate, last = c.step_ids
        gate.write(
            dict(
                yes_id=last.id,
                rule_ids=[
                    Command.create(
                        dict(source="message", message_id=first.id, metric="converted")
                    )
                ],
            )
        )
        # The second email's ten-minute window closed before the purchase.
        result = self.simulate(c, events=[dict(name="purchase", minutes=15)])
        self.assertEqual(result["steps"][2]["port"], "matched")
        self.assertEqual(result["steps"][2]["until"], "2027-01-04 06:15:00")

    def test_wait_until_profile_and_segment_rules_have_no_deadline_history(self):
        outside = self.env["oducustomer.segment"].create(dict(name="Path outsiders"))
        for rule, inputs in [
            (self.profile_rule(comparison="gte", value="100"), {"points": 100}),
            (Command.create(dict(source="segment", segment_id=outside.id)), None),
        ]:
            c = self.workflow(
                dict(kind="until", timeout_minutes=10, rule_ids=[rule]), self.email
            )
            gate, mail = c.step_ids
            gate.yes_id = mail
            late = self.simulate(c)
            self.assertEqual(late["status"], "done")
            self.assertEqual(
                [(s["port"], s["until"]) for s in late["steps"]],
                [("timeout", "2027-01-04 06:10:00")],
            )
            self.assertEqual(late["steps"][0]["reason"], "Deadline reached.")
            if inputs:
                met = self.simulate(c, attributes=inputs)
            else:
                gate.rule_ids.segment_id = self.segment
                met = self.simulate(c)
            self.assertEqual(
                [(s["port"], s["until"]) for s in met["steps"]],
                [("matched", "2027-01-04 06:00:00"), ("next", "2027-01-04 06:00:00")],
            )
            self.assertEqual(met["steps"][0]["reason"], "Wait condition met.")

    def test_between_and_negated_rules_are_explained(self):
        c = self.workflow(
            dict(
                kind="branch",
                rule_ids=[
                    self.profile_rule(comparison="between", value="50", upper_value="150"),
                    Command.create(
                        dict(source="profile", key="vip", comparison="exists", negate=True)
                    ),
                ],
            ),
            self.email,
        )
        c.step_ids[0].yes_id = c.step_ids[1]
        gate = self.simulate(c)["steps"][0]
        self.assertEqual(gate["port"], "yes")
        self.assertEqual(
            gate["details"],
            [
                "✓ profile.points (99) Between (inclusive) 50 … 150",
                "✓ ¬ profile.vip (—) Exists",
            ],
        )
        gate = self.simulate(c, attributes={"points": 151, "vip": "yes"})["steps"][0]
        self.assertEqual(gate["port"], "no")
        self.assertEqual(
            gate["details"], ["✕ profile.points (151) Between (inclusive) 50 … 150"]
        )

    def test_experiment_winner_and_existing_assignment(self):
        c = self.workflow(
            dict(kind="experiment", success_event="activated", attribution_days=2),
            self.email,
        )
        gate, mail = c.step_ids
        gate.route_ids = [
            Command.create(dict(name="Holdout", sequence=1, share=50, is_control=True)),
            Command.create(
                dict(name="Reward", sequence=2, share=50, target_id=mail.id)
            ),
        ]
        holdout, reward = gate.route_ids
        c.action_schedule()
        # The participant reached the holdout before any winner existed.
        with patch.object(type(c.journey_ids), "_bucket", return_value=0):
            self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(c.journey_ids.visit_ids.experiment_route_id, holdout)
        c.path_result_ids.filtered(lambda r: r.id == reward.id).action_choose_winner()
        assigned = self.simulate(c)
        self.assertEqual(assigned["status"], "done")
        self.assertEqual(
            [(s["port"], s["reason"]) for s in assigned["steps"]],
            [(holdout._port(), "Holdout")],
        )
        self.assertEqual(
            assigned["steps"][0]["details"], ["Existing experiment assignment."]
        )
        newcomer = self.person.copy(
            dict(external_id="simulation-paths-new", email="newcomer@example.test")
        )
        rollout = self.simulate(c, newcomer)
        self.assertEqual(
            [(s["port"], s["reason"]) for s in rollout["steps"][:1]],
            [(reward._port(), "Reward")],
        )
        self.assertEqual(rollout["steps"][0]["details"], ["Winning path."])
        self.assertEqual(rollout["steps"][1]["step_id"], mail.id)
        self.assertEqual(len(c.journey_ids.visit_ids), 1)

    def test_random_cohort_and_delay_are_repeatable_examples(self):
        c = self.workflow(
            dict(kind="cohort", sticky_cohort=False),
            dict(kind="wait", min_minutes=5, max_minutes=15),
            self.email,
        )
        gate, delay, _ = c.step_ids
        gate.route_ids = [
            Command.create(dict(name=name, share=50, target_id=delay.id))
            for name in ("A", "B")
        ]
        first = self.simulate(c)
        self.assertEqual(
            first["warnings"],
            ["Random selections are examples, repeatable for the same start time."],
        )
        self.assertIn(first["steps"][0]["reason"], ("A", "B"))
        waited = first["steps"][1]
        self.assertTrue("2027-01-04 06:05:00" <= waited["until"] <= "2027-01-04 06:15:00")
        self.assertEqual(self.simulate(c)["steps"], first["steps"])

    def test_global_marketing_limit_skips_waits_or_expires(self):
        c = self.workflow(self.email, self.email)
        self.config.marketing_day = 1
        skipped = self.simulate(c)["steps"]
        self.assertEqual(
            [(s["outcome"], s["reason"]) for s in skipped],
            [
                ("accepted", "Assumed SMTP acceptance."),
                ("skipped", "Global marketing limit reached."),
            ],
        )
        self.config.marketing_overflow = "defer"
        deferred = self.simulate(c)
        self.assertEqual(deferred["status"], "done")
        self.assertEqual(deferred["steps"][1]["outcome"], "accepted")
        self.assertEqual(deferred["steps"][1]["at"], "2027-01-04 06:00:00")
        self.assertEqual(deferred["steps"][1]["until"], "2027-01-05 06:00:00")
        self.assertIn("Waited for a marketing slot.", deferred["steps"][1]["details"])
        self.config.marketing_wait = 1
        expired = self.simulate(c)["steps"][1]
        self.assertEqual(
            (expired["outcome"], expired["reason"]),
            ("skipped", "No marketing slot within the maximum wait."),
        )
        self.assertEqual(expired["until"], "2027-01-04 06:00:00")

    def test_step_frequency_limit_counts_simulated_emails_in_its_period(self):
        limited = dict(self.email, frequency_count=2, frequency_hours=24)
        c = self.workflow(
            limited,
            limited,
            limited,
            dict(kind="wait", min_minutes=1440, max_minutes=1440),
            limited,
        )
        steps = self.simulate(c)["steps"]
        self.assertEqual(
            [(s["outcome"], s["reason"]) for s in steps],
            [
                ("accepted", "Assumed SMTP acceptance."),
                ("accepted", "Assumed SMTP acceptance."),
                ("skipped", "Email frequency limit reached."),
                ("visited", "Delay in minutes: 1440"),
                ("accepted", "Assumed SMTP acceptance."),
            ],
        )
        self.assertEqual(steps[4]["at"], "2027-01-05 06:00:00")

    def test_preview_is_plain_text_without_styles_or_scripts(self):
        self.template.body = (
            "<style>p{color:red}</style><p>Visible <b>offer</b></p>"
            "<script>alert(1)</script>"
        )
        # Template HTML is sanitized on save, before any preview reads it.
        self.assertNotIn("color", self.template.body)
        self.assertNotIn("alert", self.template.body)
        (mail,) = self.simulate(self.workflow(self.email))["steps"]
        self.assertEqual(mail["preview"], "Visible offer")

    def test_recommended_send_hour_moves_the_virtual_clock(self):
        c = self.workflow(
            dict(self.email, recommended_send_time=True, fallback_send_hour=9),
            self.email,
        )
        first, second = self.simulate(c)["steps"]
        # 09:00 in Chisinau is 07:00 UTC in January.
        self.assertEqual(first["details"], ["Recommended hour 9 in Europe/Chisinau"])
        self.assertEqual(
            (first["at"], first["until"]),
            ("2027-01-04 06:00:00", "2027-01-04 07:00:00"),
        )
        self.assertEqual(second["at"], "2027-01-04 07:00:00")
        fallback = self.simulate(c, attributes={"timezone": "Mars/Olympus"})
        self.assertEqual(
            fallback["steps"][0]["details"], ["Recommended hour 9 in UTC"]
        )
        self.assertEqual(fallback["steps"][0]["until"], "2027-01-04 09:00:00")

    def test_email_variant_preview_follows_the_bucket(self):
        variant = self.template.copy(dict(name="Second", subject="Second subject"))
        c = self.workflow(dict(self.email, alternate_id=variant.id))
        for bucket, label, subject in ((99, "A", "Hi Mira"), (0, "B", "Second subject")):
            with patch.object(Simulation, "_bucket", return_value=bucket):
                (mail,) = self.simulate(c)["steps"]
            self.assertEqual(mail["details"], ["Email variant %s" % label])
            self.assertEqual(mail["subject"], subject)

    def test_suppressed_and_topic_gated_emails_are_skipped(self):
        topic = self.env["oducustomer.topic"].create(dict(name="Path offers"))
        c = self.workflow(
            dict(self.email, send_mode="suppress"),
            dict(self.email, email_topic_id=topic.id),
            self.email,
        )
        self.assertEqual(
            [(s["outcome"], s["reason"]) for s in self.simulate(c)["steps"]],
            [
                ("skipped", "Suppressed by the email step."),
                ("skipped", "Required email topic is not subscribed."),
                ("accepted", "Assumed SMTP acceptance."),
            ],
        )
        self.person.topic_ids = [Command.link(topic.id)]
        self.assertEqual(
            [s["outcome"] for s in self.simulate(c)["steps"]],
            ["skipped", "accepted", "accepted"],
        )

    def test_simulated_skip_ends_and_unconfirmed_delivery_pauses(self):
        c = self.workflow(self.email, self.email)
        key = str(c.step_ids[0].id)
        for outcome, status, reason, detail in [
            ("skipped", "exit", "The skipped email ends this journey.", "Simulated skip."),
            (
                "unknown",
                "waiting",
                "This result requires manual review.",
                "Delivery unconfirmed.",
            ),
        ]:
            result = self.simulate(c, emails={key: dict(outcome=outcome)})
            self.assertEqual((result["status"], result["reason"]), (status, reason))
            (step,) = result["steps"]
            self.assertEqual(
                (step["outcome"], step["reason"], step["port"]), (outcome, detail, "")
            )

    def test_event_branch_without_rules(self):
        c = self.workflow(
            dict(kind="branch", predicate="event", branch_event="visited"), self.email
        )
        gate, mail = c.step_ids
        gate.yes_id = mail
        absent = self.simulate(c)
        self.assertEqual(
            [(s["port"], s["reason"], s["details"]) for s in absent["steps"]],
            [("no", "Condition not met.", ["visited"])],
        )
        present = self.simulate(c, events=[dict(name="visited")])
        self.assertEqual(
            [(s["port"], s["reason"]) for s in present["steps"]],
            [("yes", "Condition met."), ("next", "Assumed SMTP acceptance.")],
        )

    def test_previous_email_branch_without_rules(self):
        c = self.workflow(
            dict(kind="branch", predicate="open"),
            self.email,
            dict(kind="branch", predicate="click"),
            self.email,
        )
        early, invite, clicked, thanks = c.step_ids
        early.no_id = invite
        clicked.yes_id = thanks
        key = str(invite.id)
        quiet = self.simulate(c)["steps"]
        # No email precedes the first branch; the second one saw no click.
        self.assertEqual([s["port"] for s in quiet], ["no", "next", "no"])
        self.assertEqual(quiet[0]["details"], ["Opened"])
        self.assertEqual(quiet[2]["details"], ["Clicked"])
        opened = self.simulate(c, emails={key: dict(outcome="open")})["steps"]
        self.assertEqual([s["port"] for s in opened], ["no", "next", "no"])
        engaged = self.simulate(c, emails={key: dict(outcome="click", url=self.url)})
        self.assertEqual(
            [s["port"] for s in engaged["steps"]], ["no", "next", "yes", "next"]
        )
        late = self.simulate(
            c, emails={key: dict(outcome="click", url=self.url, minutes=1)}
        )
        self.assertEqual([s["port"] for s in late["steps"]], ["no", "next", "no"])

    def test_unmet_step_condition_skips_or_finishes_a_query_branch(self):
        c = self.workflow(
            dict(self.email, condition_event="eligible"),
            dict(
                kind="query",
                query_key="latest",
                query_branch=True,
                condition_event="eligible",
                query_field_ids=[
                    Command.set(self.env.ref("oducustomer.query_event_name").ids)
                ],
            ),
            self.email,
        )
        _, query, found = c.step_ids
        query.yes_id = found
        skipped = self.simulate(c)
        self.assertEqual(skipped["status"], "done")
        self.assertEqual(
            [(s["port"], s["outcome"], s["reason"]) for s in skipped["steps"]],
            [
                ("next", "skipped", "Step condition not met."),
                ("", "skipped", "Step condition not met."),
            ],
        )
        ran = self.simulate(c, events=[dict(name="eligible")])
        self.assertEqual(
            [(s["port"], s["outcome"]) for s in ran["steps"]],
            [("next", "accepted"), ("query_found", "query_found"), ("next", "accepted")],
        )

    def test_blocked_entries_and_assumed_audience(self):
        empty = self.env["oducustomer.segment"].create(dict(name="Path empty"))
        blocked = self.simulate(self.workflow())
        self.assertEqual(
            (blocked["status"], blocked["reason"], blocked["steps"]),
            ("blocked", "Add a workflow step first.", []),
        )
        with self.assertRaises(ValidationError) as error:
            self.simulate(self.workflow(self.email, trigger="event"))
        self.assertEqual(error.exception.args[0], "Choose a trigger event.")
        assumed = self.simulate(self.workflow(self.email, segment_id=empty.id))
        self.assertEqual(assumed["status"], "done")
        self.assertEqual(
            assumed["warnings"],
            ["Outside the audience. This scenario assumes the contact has entered."],
        )
        outside = self.simulate(
            self.workflow(
                self.email,
                segment_id=empty.id,
                trigger="segment",
                exit_on_segment_leave=True,
            )
        )
        self.assertEqual(
            (outside["status"], outside["reason"], outside["steps"]),
            ("blocked", "The contact is outside the entry segment.", []),
        )

    def test_exit_event_before_the_first_step(self):
        c = self.workflow(self.email, goal_event="purchased")
        result = self.simulate(c, events=[dict(name="purchased")])
        self.assertEqual(
            (result["status"], result["reason"], result["steps"]),
            ("exit", "Exit event observed: purchased", []),
        )
        self.assertEqual(self.simulate(c)["status"], "done")


@tagged("post_install", "-at_install")
class TestSimulationDataPaths(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = [
            cls.env.ref("base.group_user").id,
            cls.env.ref("oducustomer.group_marketer").id,
        ]
        cls.publisher, cls.reader = (
            cls.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                [
                    dict(login=login, name=login, group_ids=[Command.set(groups)])
                    for login in ("simulation-data-publisher", "simulation-data-reader")
                ]
            )
        )
        cls.person, cls.other = cls.env["oducustomer.profile"].create(
            [
                dict(
                    name=key,
                    external_id=key,
                    email=f"{key}@example.test",
                    subscribed=True,
                    attributes={"tier": "basic"},
                )
                for key in ("sim-data-participant", "sim-data-other")
            ]
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(name="Simulated data", profile_ids=[Command.link(cls.person.id)])
        )
        cls.template = cls.env["oducustomer.template"].create(
            dict(name="Tier", subject="Tier {{profile.tier}}", body="<p>Preview</p>")
        )
        cls.email = dict(kind="email", template_id=cls.template.id)
        cls.gold = Command.create(dict(key="tier", value="gold"))

    def campaign(self, *steps, **values):
        return (
            self.env["oducustomer.campaign"]
            .create(
                dict(
                    name="Simulated data paths",
                    segment_id=self.segment.id,
                    step_ids=[
                        Command.create(dict(step, sequence=n))
                        for n, step in enumerate(steps)
                    ],
                    **values,
                )
            )
            .with_user(self.publisher)
        )

    def simulate(self, campaign, options=None, **trigger):
        result = campaign.workflow_simulate(
            self.person.id, dict(options or {}, trigger=trigger)
        )
        self.env.flush_all()
        self.assertFalse(campaign.journey_ids)
        self.assertFalse(campaign.delivery_ids)
        self.assertEqual(self.person.attributes, {"tier": "basic"})
        return result

    def test_batch_leaves_a_contact_outside_the_target_segment(self):
        target = self.env["oducustomer.segment"].create(
            dict(name="Simulated targets", profile_ids=[Command.link(self.other.id)])
        )
        c = self.campaign(
            dict(kind="batch", batch_segment_id=target.id, assignment_ids=[self.gold]),
            self.email,
        )
        batch, mail = self.simulate(c)["steps"]
        self.assertEqual(batch["outcome"], "batch_done")
        self.assertEqual(
            batch["reason"],
            "Batch Update covers only the selected contact in this simulation.",
        )
        self.assertEqual(
            batch["details"],
            ["The contact is unsubscribed or outside the target segment."],
        )
        self.assertEqual(mail["subject"], "Tier basic")
        self.assertEqual(self.other.attributes, {"tier": "basic"})

    def test_person_from_event_targets_self_another_or_a_new_contact(self):
        c = self.campaign(
            dict(
                kind="person",
                person_target="entry",
                person_key="owner",
                person_email_source="entry",
                person_email="email",
                assignment_ids=[self.gold],
            ),
            self.email,
            trigger="event",
            trigger_event="paid",
        )
        excluded = "Another contact is targeted. Its changes are excluded from this journey."
        for payload, outcome, detail, subject in [
            ({}, "missing_person", "Missing external contact ID.", "Tier basic"),
            ({"owner": " "}, "missing_person", "Missing external contact ID.", "Tier basic"),
            (
                {"owner": " %s " % self.person.external_id},
                "person_updated",
                'tier · "basic" → "gold"',
                "Tier gold",
            ),
            ({"owner": self.other.external_id}, "person_updated", excluded, "Tier basic"),
            ({"owner": "sim-data-new"}, "missing_email", excluded, "Tier basic"),
            (
                {"owner": "sim-data-new", "email": "not an address"},
                "missing_email",
                excluded,
                "Tier basic",
            ),
            (
                {"owner": "sim-data-new", "email": "new@example.test"},
                "person_created",
                excluded,
                "Tier basic",
            ),
        ]:
            with self.subTest(payload=payload):
                person, mail = self.simulate(c, **payload)["steps"]
                self.assertEqual(person["outcome"], outcome)
                self.assertEqual(person["reason"], detail)
                self.assertEqual(mail["subject"], subject)
        (person, _) = self.simulate(c, owner="sim-data-new")["steps"]
        self.assertEqual(
            person["details"], ["No valid email address for the new contact."]
        )
        self.assertEqual(self.other.attributes, {"tier": "basic"})
        self.assertFalse(
            self.env["oducustomer.profile"].search(
                [("external_id", "=", "sim-data-new")]
            )
        )

    def test_person_missing_unchanged_and_invalid_attributes(self):
        missing = self.campaign(
            dict(
                kind="person",
                person_target="fixed",
                person_key="sim-data-absent",
                assignment_ids=[self.gold],
            )
        )
        (step,) = self.simulate(missing)["steps"]
        self.assertEqual(step["outcome"], "missing_person")
        unchanged = self.campaign(
            dict(
                kind="person",
                assignment_ids=[
                    Command.create(dict(key="tier", value="basic")),
                    Command.create(dict(key="absent", remove=True)),
                ],
            )
        )
        (step,) = self.simulate(unchanged)["steps"]
        self.assertEqual(
            (step["outcome"], step["reason"]),
            ("person_unchanged", "Contact attributes are unchanged."),
        )
        # A stored JSON array cannot receive attribute assignments.
        self.other.attributes = ["legacy"]
        broken = self.campaign(
            dict(
                kind="person",
                person_target="fixed",
                person_key=self.other.external_id,
                assignment_ids=[self.gold],
            )
        )
        (step,) = self.simulate(broken)["steps"]
        self.assertEqual(step["outcome"], "invalid_attributes")
        self.assertEqual(self.other.attributes, ["legacy"])

    def test_membership_step_skips_a_segment_that_became_dynamic(self):
        target = self.env["oducustomer.segment"].create(dict(name="Simulated club"))
        c = self.campaign(
            dict(
                kind="segment_update",
                target_segment_id=target.id,
                membership_action="add",
            ),
            dict(
                kind="branch",
                rule_ids=[Command.create(dict(source="segment", segment_id=target.id))],
            ),
            self.email,
            trigger="api",
        )
        c.step_ids[1].yes_id = c.step_ids[2]
        c.action_schedule()
        added = self.simulate(c)["steps"]
        self.assertEqual(
            [(s["outcome"], s["reason"]) for s in added[:2]],
            [("segment_added", "Added to Simulated club."), ("yes", "Condition met.")],
        )
        target.write(dict(kind="domain", attribute_key="tier", attribute_value="gold"))
        skipped = self.simulate(c)["steps"]
        self.assertEqual(
            [(s["outcome"], s["reason"]) for s in skipped],
            [
                ("skipped", "Only manual segment membership can be changed."),
                ("no", "Condition not met."),
            ],
        )
        self.assertFalse(target.profile_ids)

    def test_query_is_denied_outside_the_published_company(self):
        elsewhere = self.env["res.company"].create({"name": "Simulation elsewhere"})
        self.reader.write(
            dict(company_ids=[Command.set(elsewhere.ids)], company_id=elsewhere.id)
        )
        c = self.campaign(
            dict(
                kind="query",
                query_key="latest",
                query_field_ids=[
                    Command.set(self.env.ref("oducustomer.query_event_name").ids)
                ],
            ),
            self.email,
            trigger="api",
        )
        c.action_schedule()
        self.assertEqual(self.simulate(c)["status"], "done")
        denied = self.simulate(c.with_user(self.reader))
        self.assertEqual(
            (denied["status"], denied["reason"]),
            ("exit", "The query is unavailable with the current access rights."),
        )
        self.assertEqual([s["outcome"] for s in denied["steps"]], ["query_denied"])

    def test_event_rows_for_another_marketer_include_due_virtual_events(self):
        fields_ = (
            self.env.ref("oducustomer.query_event_name")
            | self.env.ref("oducustomer.query_event_external_id")
            | self.env.ref("oducustomer.query_event_date")
        )
        c = self.campaign(
            dict(
                kind="query",
                query_event="receipt",
                query_key="receipts",
                query_mode="rows",
                query_order="sample",
                query_limit=5,
                query_field_ids=[Command.set(fields_.ids)],
            ),
            dict(
                kind="query",
                query_key="anything",
                query_mode="rows",
                query_order="oldest",
                query_limit=5,
                query_field_ids=[Command.set(fields_[0].ids)],
            ),
            trigger="api",
        )
        c.action_schedule()
        events = self.env["oducustomer.event"]
        events.track(self.person.external_id, "sim-data-receipt", "receipt")
        events.track(self.other.external_id, "sim-data-foreign", "receipt")
        recorded = len(self.person.event_ids)
        result = c.with_user(self.reader).workflow_simulate(
            self.person.id,
            {
                "events": [
                    dict(name="receipt"),
                    dict(name="receipt", minutes=30),
                    dict(name="visit"),
                ]
            },
        )
        self.assertEqual(result["status"], "done")
        named, every = result["steps"]
        self.assertEqual(named["outcome"], "query_found")
        self.assertEqual(named["reason"], "Simulated events use temporary external IDs.")
        self.assertEqual(
            named["details"],
            ["Matching records returned: 2", "receipts · — → Items: 2"],
        )
        # Oldest first: the recorded receipt, then both virtual events due now.
        self.assertEqual(every["reason"], "Matching records returned: 3")
        self.assertEqual(len(self.person.event_ids), recorded)
        self.assertFalse(c.journey_ids)

    def test_sales_rows_must_match_the_publisher_scope(self):
        if "sale.order" not in self.env:
            self.skipTest("Requires Sales")
        self.publisher.group_ids = [
            Command.link(self.env.ref("sales_team.group_sale_salesman").id)
        ]
        self.reader.group_ids = [
            Command.link(self.env.ref("sales_team.group_sale_salesman_all_leads").id)
        ]
        buyer = self.env["res.partner"].create(dict(name="Simulated buyer"))
        orders = self.env["sale.order"]
        c = self.campaign(
            dict(
                kind="query",
                query_source="sale",
                query_key="matched",
                query_field_ids=[
                    Command.set(self.env.ref("oducustomer.query_sale_ref").ids)
                ],
            ),
            dict(
                kind="email",
                template_id=self.template.copy(
                    dict(subject="Order {{journey.matched}}")
                ).id,
            ),
            trigger="api",
        )
        c.action_schedule()
        reader = c.with_user(self.reader)
        # Without a linked buyer, neither marketer finds an order.
        self.assertEqual(
            self.simulate(reader)["steps"][0]["outcome"], "query_empty"
        )
        self.person.partner_id = buyer
        orders.create(
            dict(
                name="SIM-OWN",
                partner_id=buyer.id,
                user_id=self.publisher.id,
                state="sale",
            )
        )
        found = self.simulate(reader)["steps"]
        self.assertEqual(found[0]["outcome"], "query_found")
        self.assertEqual(found[0]["details"], ['matched · — → "SIM-OWN"'])
        self.assertEqual(found[1]["subject"], "Order SIM-OWN")
        # The reader's newest order is invisible to the publisher.
        orders.create(
            dict(
                name="SIM-HIDDEN",
                partner_id=buyer.id,
                user_id=self.reader.id,
                state="sale",
                date_order="2099-01-01 00:00:00",
            )
        )
        denied = self.simulate(reader)
        self.assertEqual(denied["status"], "exit")
        self.assertEqual([s["outcome"] for s in denied["steps"]], ["query_denied"])
        self.assertNotIn("SIM-HIDDEN", str(denied))
        self.assertEqual(self.simulate(c)["steps"][1]["subject"], "Order SIM-OWN")

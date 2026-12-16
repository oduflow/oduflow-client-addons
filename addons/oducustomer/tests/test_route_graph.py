from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRouteGraph(TransactionCase):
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

        cls.marketer = user("route-graph-marketer", "oducustomer.group_marketer")
        cls.delivery = cls.env["oducustomer.delivery"].with_user(
            user("route-graph-worker", "oducustomer.group_worker")
        )
        cls.profile = cls.env["oducustomer.profile"].create(
            dict(
                name="Route contact",
                email="route-graph@example.test",
                external_id="route-graph",
                subscribed=True,
            )
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(name="Route demo", profile_ids=[Command.link(cls.profile.id)])
        )
        cls.template = cls.env["oducustomer.template"].create(
            dict(name="Route mail", subject="Hello", body="<p>Hi</p>")
        )
        cls.email = dict(kind="email", template_id=cls.template.id)

    def campaign(self, *steps, **values):
        return self.env["oducustomer.campaign"].create(
            dict(
                name="Route graph",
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

    def test_route_owner_is_fixed_and_removal_needs_a_draft(self):
        c = self.campaign(dict(kind="cohort"), self.email, dict(kind="cohort"))
        gate, mail, other = c.step_ids
        gate.route_ids = [
            Command.create(dict(name=name, share=50, target_id=mail.id))
            for name in ("A", "B", "Spare")
        ]
        first, second, spare = gate.route_ids
        self.assertInvalid(
            lambda: first.write({"step_id": other.id}),
            "A route belongs to its original step.",
        )
        first.write({"step_id": gate.id, "name": "Control"})
        self.assertEqual(first.name, "Control")
        spare.unlink()
        self.assertEqual(gate.route_ids, first | second)
        other.unlink()
        self.assertEqual(c.step_ids, gate | mail)
        c.action_schedule()
        for change in (second.unlink, mail.unlink, lambda: second.write({"share": 40})):
            with self.assertRaises(UserError):
                change()
        self.assertEqual(len(c.revision[0]["routes"]), 2)

    def test_path_summaries(self):
        c = self.campaign(dict(kind="until", wait_mode="paths"), self.email)
        gate, mail = c.step_ids
        gate.route_ids = [
            Command.create(dict(values, name=str(n), sequence=n, target_id=mail.id))
            for n, values in enumerate(
                [
                    dict(wait_kind="elapsed", elapsed_minutes=45),
                    dict(wait_kind="event_time", time_key="starts_at"),
                    dict(
                        wait_kind="event_time",
                        time_key="starts_at",
                        time_direction="before",
                        time_minutes=30,
                    ),
                    dict(
                        wait_kind="event_time",
                        time_key="ends_at",
                        time_direction="after",
                        time_minutes=15,
                    ),
                    dict(wait_kind="event_time"),
                    dict(
                        rule_ids=[
                            Command.create(dict(source="event", key="replied")),
                            Command.create(dict(source="segment")),
                            Command.create(
                                dict(source="profile", key="plan", value="pro", negate=True)
                            ),
                        ]
                    ),
                    dict(),
                ]
            )
        ]
        self.assertEqual(
            gate.route_ids.mapped("condition_summary")[:6],
            [
                "45 min after step entry",
                "At starts_at",
                "30 min before starts_at",
                "15 min after ends_at",
                "At …",
                "replied · Not (plan Equals pro)",
            ],
        )
        self.assertFalse(gate.route_ids[6].condition_summary)

    def test_trigger_time_offset_bounds(self):
        c = self.campaign(
            dict(kind="until", wait_mode="paths"),
            self.email,
            trigger="event",
            trigger_event="booked",
        )
        gate, mail = c.step_ids
        gate.route_ids = [
            Command.create(
                dict(
                    name="Reminder",
                    wait_kind="event_time",
                    time_key="starts_at",
                    time_direction="before",
                    time_minutes=0,
                    target_id=mail.id,
                )
            )
        ]
        route = gate.route_ids
        for minutes in (0, 5256001):
            route.time_minutes = minutes
            self.assertInvalid(
                c.action_schedule, "Choose an offset of 1 to 5,256,000 minutes."
            )
        # The offset is unused when the path fires at the event time itself.
        route.time_direction = "at"
        c.action_schedule()
        self.assertEqual(c.revision[0]["wait_paths"][0]["offset_minutes"], 0)

    def test_distribute_whole_percentages(self):
        uneven = "Add between 2 and 100 cohort paths to distribute whole percentages."
        c = self.campaign(
            dict(kind="cohort"), dict(kind="split", split_key="plan"), self.email
        )
        cohort, split, mail = c.step_ids
        self.assertInvalid(cohort.action_distribute_evenly, uneven)
        cohort.route_ids = [Command.create(dict(name="A", share=7, target_id=split.id))]
        self.assertInvalid(cohort.action_distribute_evenly, uneven)
        split.route_ids = [
            Command.create(dict(name=name, value=name, target_id=mail.id))
            for name in ("A", "B")
        ]
        self.assertInvalid(split.action_distribute_evenly, uneven)
        cohort.route_ids = [
            Command.create(dict(name=name, share=7, target_id=mail.id))
            for name in ("B", "C")
        ]
        cohort.action_distribute_evenly()
        self.assertEqual(cohort.route_ids.mapped("share"), [34, 33, 33])
        c.action_schedule()
        with self.assertRaises(UserError):
            cohort.action_distribute_evenly()

    def test_split_needs_paths_and_an_attribute_or_segments(self):
        incomplete = (
            "Choose a split attribute and at least one path, or split by segment."
        )
        c = self.campaign(dict(kind="split", split_key="plan"), self.email)
        split, mail = c.step_ids
        self.assertInvalid(c.action_schedule, incomplete)
        split.write(
            dict(
                split_key=" ",
                route_ids=[
                    Command.create(dict(name="Pro", value="pro", target_id=mail.id))
                ],
            )
        )
        self.assertInvalid(c.action_schedule, incomplete)
        split.split_source = "segment"
        self.assertInvalid(c.action_schedule, "Choose a segment for each path.")
        split.route_ids.segment_id = self.segment
        c.action_schedule()
        self.assertEqual(
            c.revision[0]["routes"][0]["rules"],
            [dict(group=1, negate=False, source="segment", segment=self.segment.id)],
        )

    def test_campaign_starts_as_a_draft_without_a_revision(self):
        campaigns = self.env["oducustomer.campaign"]
        base = dict(name="Preset", segment_id=self.segment.id)
        for values in (
            dict(revision=[{"kind": "email"}]),
            dict(published_entry_filter={"match": "all", "rules": []}),
            dict(state="running"),
        ):
            self.assertInvalid(
                lambda: campaigns.create(dict(base, **values)),
                "Use Schedule to publish a revision.",
            )
        draft = campaigns.create(dict(base, state="draft"))
        self.assertEqual((draft.state, draft.revision), ("draft", False))

    def test_copy_with_replacement_steps_keeps_no_links(self):
        c = self.campaign(dict(kind="branch", predicate="event", branch_event="x"), self.email)
        gate, mail = c.step_ids
        gate.yes_id = mail
        replaced = c.copy(
            dict(step_ids=[Command.create(dict(self.email, label="Only step"))])
        )
        self.assertEqual(replaced.step_ids.mapped("label"), ["Only step"])
        linked = c.copy()
        self.assertEqual(linked.step_ids[0].yes_id, linked.step_ids[1])

    def test_engagement_branch_needs_tracking(self):
        c = self.campaign(
            self.email, dict(kind="branch", predicate="open"), self.email,
            track_engagement=False,
        )
        _, gate, last = c.step_ids
        gate.yes_id = last
        self.assertInvalid(c.action_schedule, "Enable tracking for engagement branches.")
        gate.write(dict(predicate="event", branch_event=" "))
        self.assertInvalid(c.action_schedule, "Enter a profile event for the branch.")
        gate.branch_event = "visited"
        c.action_schedule()
        self.assertEqual(
            (c.revision[1]["predicate"], c.revision[1]["event"]), ("event", "visited")
        )

    def test_query_branch_port_labels(self):
        if "sale.order" not in self.env:
            self.skipTest("Requires Sales")
        catalog = self.env["oducustomer.collection"].create(dict(name="Route catalog"))
        query = dict(kind="query", query_key="found", query_branch=True)
        c = self.campaign(
            dict(query, query_source="sale"),
            query,
            dict(kind="collection", collection_id=catalog.id, query_key="item",
                 query_branch=True),
            dict(query, query_branch=False),
            self.email,
        )
        nodes = c.workflow_graph()["nodes"]
        self.assertEqual(
            [node["port_labels"] for node in nodes[:4]],
            [
                {"query_found": "Order found", "query_empty": "Order not found"},
                {"query_found": "Records found", "query_empty": "No records found"},
                {"query_found": "Items found", "query_empty": "Collection empty"},
                {},
            ],
        )
        self.assertEqual(set(nodes[0]["outputs"]), {"query_found", "query_empty"})
        self.assertEqual(set(nodes[3]["outputs"]), {"next"})

    def test_steps_stay_in_their_campaign_and_removal_needs_a_draft(self):
        c = self.campaign(self.email, self.email)
        other = self.campaign(self.email)
        first, second = c.step_ids
        self.assertInvalid(
            lambda: first.write({"campaign_id": other.id}),
            "A workflow step belongs to its original campaign.",
        )
        first.write({"campaign_id": c.id, "label": "Kept"})
        self.assertEqual(first.label, "Kept")
        steps = self.env["oducustomer.step"]
        self.assertFalse(steps.create([]))
        self.assertTrue(steps.browse().unlink())
        second.unlink()
        self.assertEqual(c.step_ids, first)
        c.action_schedule()
        with self.assertRaises(UserError):
            first.unlink()
        with self.assertRaises(UserError):
            steps.create(dict(self.email, campaign_id=c.id))
        self.assertEqual(c.step_ids, first)

    def test_journey_path_flags(self):
        plain = self.campaign(self.email)
        routed = self.campaign(
            dict(kind="cohort"), dict(kind="send_event", emitted_name="route-reached")
        )
        gate, emit = routed.step_ids
        gate.route_ids = [
            Command.create(dict(name=name, share=50, target_id=emit.id))
            for name in ("A", "B")
        ]
        plain.action_schedule()
        routed.action_schedule()
        self.delivery.claim_batch()
        journey = routed.journey_ids
        self.assertEqual(journey.visit_ids.mapped("outcome"), ["routed", "emitted"])
        self.assertTrue(journey.has_named_routes)
        self.assertTrue(journey.has_emitted_events)
        self.assertEqual(journey.visit_ids.emitted_event_id.name, "route-reached")
        self.assertFalse(plain.journey_ids.has_named_routes)
        self.assertFalse(plain.journey_ids.has_emitted_events)
        action = journey.action_path()
        self.assertEqual((action["res_id"], action["target"]), (journey.id, "new"))

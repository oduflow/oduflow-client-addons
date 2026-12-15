from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSimulationActions(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.publisher = (
            cls.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="simulation-actions-publisher",
                    name="Simulation publisher",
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
        cls.person, cls.other = cls.env["oducustomer.profile"].create(
            [
                dict(
                    name=key,
                    external_id=key,
                    email=f"{key}@example.test",
                    subscribed=True,
                    attributes={"tier": "basic", "legacy": "old"},
                )
                for key in ("sim-participant", "sim-other")
            ]
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(name="Simulation audience", profile_ids=[Command.link(cls.person.id)])
        )

    def campaign(self, *steps, **values):
        return (
            self.env["oducustomer.campaign"]
            .create(
                dict(
                    name="Simulated data actions",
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

    def email(self, subject):
        template = self.env["oducustomer.template"].create(
            dict(name="Simulated email", subject=subject, body="<p>Preview</p>")
        )
        return dict(kind="email", template_id=template.id)

    def simulate(self, campaign, **payload):
        result = campaign.workflow_simulate(self.person.id, {"trigger": payload})
        self.assertIn(result["status"], ("done", "exit"), result)
        self.assertFalse(campaign.journey_ids)
        self.assertFalse(campaign.delivery_ids)
        self.assertFalse((self.person | self.other).event_ids)
        for profile in (self.person, self.other):
            self.assertEqual(profile.attributes, {"tier": "basic", "legacy": "old"})
        return result["steps"]

    def test_virtual_assignments_collection_and_both_routes(self):
        catalog = self.env["oducustomer.collection"].create(
            dict(
                name="Simulated catalog",
                item_ids=[Command.create(dict(name="Tripod", category="camera"))],
            )
        )
        campaign = self.campaign(
            dict(
                kind="person",
                assignment_ids=[
                    Command.create(dict(key="tier", source="entry", value="family")),
                    Command.create(dict(key="before", source="profile", value="tier")),
                    Command.create(dict(key="legacy", remove=True)),
                ],
            ),
            dict(
                kind="collection",
                collection_id=catalog.id,
                collection_filter="profile",
                collection_match="tier",
                query_key="offers",
                query_mode="rows",
                query_limit=1,
                query_branch=True,
            ),
            dict(
                kind="set_attributes",
                assignment_ids=[
                    Command.create(
                        dict(key="previous", source="profile", value="before")
                    ),
                    Command.create(
                        dict(key="copied", source="profile", value="offers_names")
                    ),
                ],
            ),
            dict(
                self.email(
                    "{{journey.previous}} / {{journey.copied}} / {{journey.offers_names}}"
                ),
                finish_here=True,
            ),
            self.email("Empty"),
            trigger="event",
            trigger_event="purchase",
        )
        _, query, copy_values, _, empty = campaign.step_ids
        query.write(dict(yes_id=copy_values.id, no_id=empty.id))
        for family, expected, subject in (
            ("camera", "query_found", "basic / Tripod / Tripod"),
            ("audio", "query_empty", "Empty"),
        ):
            steps = self.simulate(campaign, family=family)
            self.assertEqual(steps[0]["outcome"], "person_updated")
            self.assertEqual(steps[1]["port"], expected)
            self.assertEqual(steps[-1]["subject"], subject)

    def test_manual_membership_and_batch_only_affect_participant(self):
        target = self.env["oducustomer.segment"].create(
            dict(name="Simulation targets", profile_ids=[Command.link(self.other.id)])
        )
        batch = dict(kind="batch", batch_segment_id=target.id)
        campaign = self.campaign(
            dict(
                kind="segment_update",
                target_segment_id=target.id,
                membership_action="add",
            ),
            dict(
                batch, assignment_ids=[Command.create(dict(key="tier", value="gold"))]
            ),
            dict(batch, batch_action="event", emitted_name="promoted"),
            dict(
                kind="set_attributes",
                assignment_ids=[
                    Command.create(dict(key="tier", source="profile", value="tier")),
                ],
            ),
            dict(
                kind="query",
                query_source="event",
                query_event="promoted",
                query_key="last",
                query_field_ids=[
                    Command.set(self.env.ref("oducustomer.query_event_name").ids)
                ],
            ),
            self.email("{{journey.tier}} / {{journey.last}}"),
        )
        steps = self.simulate(campaign)
        self.assertEqual(
            [s["outcome"] for s in steps[:-1]],
            [
                "segment_added",
                "batch_done",
                "batch_done",
                "updated",
                "query_found",
            ],
        )
        self.assertEqual(steps[-1]["subject"], "gold / promoted")
        self.assertEqual(target.profile_ids, self.other)

    def test_simulated_segment_exit_stops_before_email(self):
        campaign = self.campaign(
            dict(
                kind="segment_update",
                target_segment_id=self.segment.id,
                membership_action="remove",
            ),
            self.email("Unreachable"),
            trigger="segment",
            exit_on_segment_leave=True,
        )
        steps = self.simulate(campaign)
        self.assertEqual([step["outcome"] for step in steps], ["segment_removed"])
        self.assertEqual(self.segment.profile_ids, self.person)

    def test_other_contact_event_or_creation_cannot_affect_participant(self):
        event_query = dict(
            kind="query",
            query_source="event",
            query_event="receipt",
            query_key="latest",
            query_field_ids=[
                Command.set(self.env.ref("oducustomer.query_event_name").ids)
            ],
        )
        campaign = self.campaign(
            dict(
                kind="person",
                person_target="fixed",
                person_key="sim-missing",
                person_email_source="fixed",
                person_email="sim-missing@example.test",
            ),
            dict(
                kind="send_event",
                emitted_name="receipt",
                event_profile_id=self.other.id,
            ),
            event_query,
            dict(kind="send_event", emitted_name="receipt"),
            event_query,
        )
        steps = self.simulate(campaign)
        self.assertEqual(
            [step["outcome"] for step in steps],
            [
                "person_created",
                "emitted",
                "query_empty",
                "emitted",
                "query_found",
            ],
        )
        self.assertFalse(
            self.env["oducustomer.profile"].search(
                [("external_id", "=", "sim-missing")]
            )
        )

    def test_purchase_lookup_stays_scoped_to_contact_and_caller(self):
        if "sale.order" not in self.env:
            self.skipTest("Requires Sales")
        reader = (
            self.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="simulation-actions-reader",
                    name="Simulation reader",
                    group_ids=[Command.set(self.publisher.group_ids.ids)],
                )
            )
        )
        self.publisher.group_ids = [
            Command.link(self.env.ref("sales_team.group_sale_salesman").id)
        ]
        partner, other = self.env["res.partner"].create(
            [dict(name="Buyer"), dict(name="Other")]
        )
        self.person.partner_id = partner
        for number, buyer in [("ONE", partner), ("TWO", partner), ("FOREIGN", other)]:
            self.env["sale.order"].create(
                dict(
                    name=number,
                    partner_id=buyer.id,
                    user_id=self.publisher.id,
                    state="sale",
                )
            )
        campaign = self.campaign(
            dict(
                kind="query",
                query_source="sale",
                query_sale_number_key="order",
                query_key="matched",
                query_field_ids=[
                    Command.set(self.env.ref("oducustomer.query_sale_ref").ids)
                ],
            ),
            self.email("Order {{journey.matched}}"),
            trigger="event",
            trigger_event="sim-purchase",
        )
        campaign.action_schedule()
        self.assertEqual(
            self.simulate(campaign, order="ONE")[-1]["subject"], "Order ONE"
        )
        for value in ("FOREIGN", "", False):
            self.assertEqual(
                self.simulate(campaign, order=value)[0]["outcome"], "query_empty"
            )
        denied = self.simulate(campaign.with_user(reader), order="ONE")
        self.assertEqual([step["outcome"] for step in denied], ["query_denied"])

    def test_smart_segment_without_legacy_domain_is_not_an_unconditional_match(self):
        target = self.env["oducustomer.segment"].create(
            dict(
                name="Gold customers",
                kind="domain",
                smart_rules=dict(
                    kind="all",
                    children=[
                        dict(kind="attribute", key="tier", op="eq", value="gold")
                    ],
                ),
            )
        )
        campaign = self.campaign(
            dict(
                kind="branch",
                rule_ids=[
                    Command.create(dict(source="segment", segment_id=target.id)),
                ],
            ),
            self.email("Not gold"),
        )
        branch, regular = campaign.step_ids
        branch.no_id = regular.id
        steps = self.simulate(campaign)
        self.assertEqual(steps[0]["port"], "no")
        self.assertEqual(steps[-1]["subject"], "Not gold")

    def test_wait_wakes_when_a_simulated_event_changes_segment_membership(self):
        target = self.env["oducustomer.segment"].create(
            dict(
                name="Activated",
                kind="domain",
                event_name="sim-activated",
            )
        )
        campaign = self.campaign(
            dict(
                kind="until",
                timeout_minutes=60,
                rule_ids=[
                    Command.create(dict(source="segment", segment_id=target.id)),
                ],
            ),
            self.email("Activated"),
        )
        gate, activated = campaign.step_ids
        gate.yes_id = activated.id
        result = campaign.workflow_simulate(
            self.person.id,
            {
                "start_at": "2027-01-02 10:00:00",
                "events": [dict(name="sim-activated", minutes=5)],
            },
        )
        self.assertEqual(result["status"], "done")
        steps = result["steps"]
        self.assertEqual(steps[0]["port"], "matched")
        self.assertEqual(steps[0]["until"], "2027-01-02 10:05:00")
        self.assertEqual(steps[-1]["subject"], "Activated")
        self.assertFalse(self.person.event_ids)
        self.assertFalse(campaign.delivery_ids)
        self.assertFalse(campaign.journey_ids)

    def test_person_update_can_leave_the_dynamic_entry_segment(self):
        segment = self.env["oducustomer.segment"].create(
            dict(
                name="Basic customers",
                kind="domain",
                attribute_key="tier",
                attribute_value="basic",
            )
        )
        campaign = self.campaign(
            dict(
                kind="person",
                assignment_ids=[Command.create(dict(key="tier", value="gold"))],
            ),
            self.email("Unreachable"),
            trigger="segment",
            exit_on_segment_leave=True,
        )
        campaign.segment_id = segment
        result = campaign.workflow_simulate(self.person.id, {})
        self.assertEqual(result["status"], "exit")
        self.assertEqual(
            [step["outcome"] for step in result["steps"]], ["person_updated"]
        )
        self.assertEqual(self.person.attributes["tier"], "basic")
        self.assertFalse(campaign.delivery_ids)
        self.assertFalse(campaign.journey_ids)

    def test_api_attributes_are_not_event_or_signup_properties(self):
        campaign = self.campaign(
            dict(
                kind="set_attributes",
                assignment_ids=[
                    Command.create(
                        dict(key="event_copy", source="entry", value="code")
                    ),
                ],
            ),
            dict(
                kind="set_attributes",
                assignment_ids=[
                    Command.create(
                        dict(key="api_copy", source="journey", value="code")
                    ),
                ],
            ),
            dict(
                kind="branch",
                match_mode="any",
                rule_ids=[
                    Command.create(dict(source=source, key="code", value="api-value"))
                    for source in ["entry", "signup"]
                ],
            ),
            self.email("API {{journey.api_copy}}"),
            trigger="api",
        )
        campaign.step_ids[2].no_id = campaign.step_ids[3].id
        steps = self.simulate(campaign, code="api-value")
        self.assertEqual(
            [s["outcome"] for s in steps[:-1]], ["skipped", "updated", "no"]
        )
        self.assertEqual(steps[-1]["subject"], "API api-value")

    def test_object_order_requires_original_numeric_id_and_matching_contact(self):
        if "sale.order" not in self.env:
            self.skipTest("Requires Sales")
        self.publisher.group_ids = [
            Command.link(self.env.ref("sales_team.group_sale_salesman").id)
        ]
        buyer, other = self.env["res.partner"].create(
            [dict(name="Buyer"), dict(name="Other")]
        )
        self.person.partner_id = buyer
        first, later, foreign = self.env["sale.order"].create(
            [
                dict(
                    name=ref,
                    partner_id=partner.id,
                    user_id=self.publisher.id,
                    state="sale",
                )
                for ref, partner in [
                    ("SO-FIRST", buyer),
                    ("SO-LATER", buyer),
                    ("SO-OTHER", other),
                ]
            ]
        )
        campaign = self.campaign(
            dict(
                kind="set_attributes",
                assignment_ids=[
                    Command.create(dict(key="object_id", value=str(later.id))),
                ],
            ),
            dict(
                kind="query",
                query_source="sale",
                query_trigger_order=True,
                query_key="matched",
                query_field_ids=[
                    Command.set(self.env.ref("oducustomer.query_sale_ref").ids)
                ],
            ),
            self.email("Order {{journey.matched}}"),
            trigger="object",
            object_model="sale.order",
            object_field="state",
            object_after="sale",
        )
        steps = self.simulate(campaign, id=first.id, state="sale")
        self.assertEqual(steps[1]["outcome"], "query_found")
        self.assertEqual(steps[-1]["subject"], "Order SO-FIRST")
        for value in (None, True, str(first.id), 0, 2**31, foreign.id):
            with self.subTest(order_id=value):
                steps = self.simulate(campaign, id=value, state="sale")
                self.assertEqual(steps[1]["outcome"], "query_empty")
                self.assertNotIn("SO-", steps[-1]["subject"])

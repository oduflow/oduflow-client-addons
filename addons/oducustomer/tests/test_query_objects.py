import json

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestQueryObjects(TransactionCase):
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

        cls.marketer = user("query-objects-marketer", "oducustomer.group_marketer")
        cls.delivery = cls.env["oducustomer.delivery"].with_user(
            user("query-objects-worker", "oducustomer.group_worker")
        )
        cls.profile, cls.other = cls.env["oducustomer.profile"].create(
            [
                dict(
                    name=key,
                    external_id=key,
                    email=f"{key}@example.test",
                    subscribed=True,
                )
                for key in ("query-objects-buyer", "query-objects-other")
            ]
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(name="Query objects", profile_ids=[Command.link(cls.profile.id)])
        )
        cls.template = cls.env["oducustomer.template"].create(
            dict(name="Query objects", subject="Hello", body="<p>Hi</p>")
        )

    def field(self, name):
        return self.env.ref("oducustomer.query_" + name)

    def campaign(self, *steps, **values):
        return self.env["oducustomer.campaign"].create(
            dict(
                name="Query objects",
                segment_id=self.segment.id,
                step_ids=[
                    Command.create(dict(step, sequence=n))
                    for n, step in enumerate(steps)
                ],
                **values,
            )
        )

    def query(self, source="event", fields="event_name", **values):
        """A draft query step, read with the marketer's rights."""
        selected = self.env["oducustomer.query.field"]
        for name in fields.split(","):
            selected |= self.field(name)
        step = dict(
            kind="query",
            query_source=source,
            query_key="matched",
            query_field_ids=[Command.set(selected.ids)],
        )
        step.update(values.pop("step", {}))
        return self.campaign(step, **values).step_ids.with_user(self.marketer)

    def sales(self):
        self.marketer.group_ids = [
            Command.link(self.env.ref("sales_team.group_sale_salesman").id)
        ]
        buyer, stranger = self.env["res.partner"].create(
            [dict(name="Query buyer"), dict(name="Query stranger")]
        )
        self.profile.partner_id = buyer
        return buyer, stranger

    def order(self, name, partner, **values):
        return self.env["sale.order"].create(
            dict(
                dict(
                    name=name,
                    partner_id=partner.id,
                    user_id=self.marketer.id,
                    state="sale",
                ),
                **values,
            )
        )

    def test_source_change_keeps_only_matching_fields(self):
        mixed = self.field("event_name") | self.field("partner_city")
        step = self.env["oducustomer.step"].new(
            dict(
                kind="query",
                query_source="partner",
                query_field_ids=[Command.set(mixed.ids)],
            )
        )
        step._onchange_query_source()
        self.assertEqual(step.query_field_ids.mapped("field_name"), ["city"])
        self.assertTrue(step.query_available)

    def test_configuration_guards(self):
        step = self.query(step=dict(query_key=" "))
        with self.assertRaises(ValidationError) as error:
            step._query_config()
        self.assertEqual(
            error.exception.args[0],
            "Choose an installed object type and a destination journey attribute.",
        )
        step.query_key = " matched "
        self.assertEqual(step._query_config()["key"], "matched")
        # OdooBot has no personal record scope to freeze into the revision.
        with self.assertRaises(ValidationError) as error:
            step.with_user(self.env.ref("base.user_root"))._query_config()
        self.assertEqual(
            error.exception.args[0],
            "Use a named internal user to publish or preview an object query.",
        )
        ghost = self.env["oducustomer.query.field"].create(
            dict(name="Ghost", source="event", field_name="x_query_objects_ghost")
        )
        step.query_field_ids = [Command.set(ghost.ids)]
        with self.assertRaises(AccessError) as error:
            step._query_config()
        self.assertEqual(
            error.exception.args[0],
            "One or more selected object fields are unavailable.",
        )

    def test_trigger_order_requires_a_sales_order_trigger(self):
        if "sale.order" not in self.env:
            self.skipTest("Requires Sales")
        buyer, stranger = self.sales()
        step = self.query(
            "sale", "sale_ref", step=dict(query_trigger_order=True)
        )
        with self.assertRaises(ValidationError) as error:
            step._query_config()
        self.assertEqual(
            error.exception.args[0],
            "Choose a sales order trigger with a current contact.",
        )
        step = self.query(
            "sale",
            "sale_ref",
            step=dict(query_trigger_order=True),
            trigger="object",
            object_model="sale.order",
            object_field="state",
            object_after="sale",
        )
        own = self.order("QO-OWN", buyer)
        foreign = self.order("QO-FOREIGN", stranger)
        action = step.action_preview_query()
        self.assertEqual(
            action["context"],
            {
                "default_step_id": step.id,
                "use_trigger_order": True,
                "use_order_event": False,
            },
        )
        previews = self.env["oducustomer.query.preview"].with_user(self.marketer)
        for sample, expected in [(own.id, "QO-OWN"), (foreign.id, None), (0, None)]:
            preview = previews.new(
                dict(
                    step_id=step.id,
                    profile_id=self.profile.id,
                    sample_order_id=sample,
                )
            )
            self.assertEqual(json.loads(preview.result), {"matched": expected})
        self.assertIn("QO-OWN", previews.new(
            dict(step_id=step.id, profile_id=self.profile.id, sample_order_id=own.id)
        ).table)

    def test_currency_and_items_are_saved_only_for_a_single_total(self):
        if "sale.order" not in self.env:
            self.skipTest("Requires Sales")
        buyer, _ = self.sales()
        step = self.query("sale", "sale_total")
        self.assertTrue(step.query_can_include_currency)
        plain = step._query_config()
        self.assertFalse({"include_currency", "include_lines"} & plain.keys())
        step.query_include_currency = True
        priced = step._query_config()
        self.assertTrue(priced["include_currency"])
        self.assertNotIn("include_lines", priced)
        step.write(dict(query_include_currency=False, query_include_lines=True))
        itemized = step._query_config()
        self.assertTrue(itemized["include_currency"] and itemized["include_lines"])
        product = self.env["product.product"].create(
            dict(name="Query tripod", list_price=10)
        )
        order = self.order(
            "QO-ITEMS",
            buyer,
            order_line=[
                Command.create(dict(display_type="line_section", name="Accessories")),
                Command.create(
                    dict(product_id=product.id, product_uom_qty=2, price_unit=10)
                ),
            ],
        )
        line = order.order_line.filtered("product_id")
        self.assertEqual((line.product_uom_qty, line.price_unit), (2, 10))
        rows, value = step._query_result(itemized, self.profile)
        self.assertEqual(value, order.amount_total)
        attributes = step._query_attributes(itemized, rows, value)
        self.assertEqual(attributes["matched_currency"], order.currency_id.name)
        # The section heading is layout, not a purchased item.
        self.assertEqual(
            attributes["matched_lines"],
            [
                dict(
                    product=line.name,
                    quantity=2,
                    unit_price=10,
                    line_total=line.price_total,
                )
            ],
        )
        self.assertEqual(
            step._query_attributes(itemized, [], None),
            {"matched": None, "matched_currency": None, "matched_lines": []},
        )
        step.write(dict(query_mode="rows", query_limit=5))
        self.assertFalse(step.query_can_include_currency)
        self.assertNotIn("include_lines", step._query_config())

    def test_sale_status_filter_and_numeric_order_reference(self):
        if "sale.order" not in self.env:
            self.skipTest("Requires Sales")
        buyer, stranger = self.sales()
        self.order("1001", buyer)
        self.order("QO-QUOTE", buyer, state="draft")
        self.order("1002", stranger)
        step = self.query(
            "sale", "sale_ref", step=dict(query_mode="rows", query_limit=5)
        )

        def names():
            return {
                row["name"]
                for row in step._query_result(step._query_config(), self.profile)[0]
            }

        self.assertEqual(names(), {"1001"})
        step.query_sale_state = "draft"
        self.assertEqual(names(), {"QO-QUOTE"})
        step.query_sale_state = "all"
        self.assertEqual(names(), {"1001", "QO-QUOTE"})
        step.write(dict(query_sale_number_key=" ref ", query_mode="first"))
        config = step._query_config()
        self.assertEqual(config["sale_number_key"], "ref")
        events = self.env["oducustomer.event"]
        for index, (number, expected) in enumerate(
            [(1001, "1001"), ("1001", "1001"), (1002, None), (True, None), (1001.0, None)]
        ):
            events.track(
                self.profile.external_id, f"qo-ref-{index}", "purchase", {"ref": number}
            )
            event = events.search([("external_id", "=", f"qo-ref-{index}")])
            with self.subTest(number=number):
                self.assertEqual(
                    step._query_result(config, self.profile, event)[1], expected
                )
        action = step.action_preview_query()
        self.assertTrue(action["context"]["use_order_event"])
        preview = (
            self.env["oducustomer.query.preview"]
            .with_user(self.marketer)
            .new(dict(step_id=step.id, profile_id=self.profile.id))
        )
        self.assertIn(
            "Select a sample event to look up its order number.", preview.table
        )
        self.assertFalse(preview.result)

    def test_event_query_without_a_name_filter(self):
        events = self.env["oducustomer.event"]
        events.track(self.profile.external_id, "qo-first", "viewed")
        events.track(self.profile.external_id, "qo-second", "purchased")
        events.track(self.other.external_id, "qo-foreign", "refunded")
        step = self.query(step=dict(query_mode="rows", query_limit=5))
        rows, value = step._query_result(step._query_config(), self.profile)
        self.assertEqual(rows, value)
        self.assertEqual({row["name"] for row in rows}, {"viewed", "purchased"})

    def test_preview_action_wizard_and_event_labels(self):
        step = self.query()
        mail = self.campaign(
            dict(kind="email", template_id=self.template.id)
        ).step_ids.with_user(self.marketer)
        with self.assertRaises(ValidationError) as error:
            mail.action_preview_query()
        self.assertEqual(error.exception.args[0], "Choose a Query Objects step.")
        action = step.action_preview_query()
        self.assertEqual(
            (action["res_model"], action["name"], action["target"]),
            ("oducustomer.query.preview", "Preview object query", "new"),
        )
        self.assertEqual(
            action["context"],
            {
                "default_step_id": step.id,
                "use_trigger_order": False,
                "use_order_event": False,
            },
        )
        events = self.env["oducustomer.event"]
        events.track(self.profile.external_id, "qo-label", "purchase")
        event = events.search([("external_id", "=", "qo-label")])
        self.assertEqual(
            event.with_context(query_order_event=True).display_name,
            "purchase · qo-label",
        )
        self.assertNotIn("qo-label", event.display_name or "")
        previews = self.env["oducustomer.query.preview"].with_user(self.marketer)
        empty = previews.new(dict(step_id=step.id))
        self.assertFalse(empty.table)
        self.assertFalse(empty.result)
        preview = previews.new(
            dict(step_id=step.id, profile_id=self.profile.id, entry_event_id=event.id)
        )
        preview._onchange_profile_id()
        self.assertEqual(preview.entry_event_id.id, event.id)
        self.assertEqual(json.loads(preview.result), {"matched": "purchase"})
        preview.profile_id = self.other
        preview._onchange_profile_id()
        self.assertFalse(preview.entry_event_id)
        self.assertIn("No matching records.", preview.table)
        self.assertEqual(json.loads(preview.result), {"matched": None})

    def test_collection_result_is_not_copied_into_invalid_attributes(self):
        catalog = self.env["oducustomer.collection"].create(
            dict(name="Query offers", item_ids=[Command.create(dict(name="Tripod"))])
        )
        campaign = self.campaign(
            dict(kind="collection", collection_id=catalog.id, query_key="offer"),
            dict(kind="send_event", emitted_name="qo-offered"),
        )
        campaign.with_user(self.marketer).action_schedule()
        # Older imports can store a JSON array instead of an object.
        self.profile.attributes = ["legacy"]
        self.delivery.claim_batch()
        journey = campaign.journey_ids
        self.assertEqual(
            journey.visit_ids.mapped("outcome"), ["invalid_attributes", "emitted"]
        )
        self.assertEqual(journey.state, "done")
        self.assertFalse(journey.attribute_overrides)
        self.assertEqual(self.profile.attributes, ["legacy"])


@tagged("post_install", "-at_install")
class TestCollectionQuery(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.marketer = (
            cls.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="collection-query-marketer",
                    name="Collection marketer",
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
        cls.profile = cls.env["oducustomer.profile"].create(
            dict(
                name="Collector",
                external_id="collection-query-contact",
                email="collection-query@example.test",
                subscribed=True,
            )
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(name="Collectors", profile_ids=[Command.link(cls.profile.id)])
        )
        cls.catalog = cls.env["oducustomer.collection"].create(
            dict(
                name="Collection query catalog",
                item_ids=[
                    Command.create(
                        dict(name=name, category=category, sequence=sequence, url=url)
                    )
                    for sequence, category, name, url in [
                        (20, "camera", "Battery", False),
                        (1, "audio", "Cable", "https://shop.example.test/cable"),
                        (10, "camera", "Tripod", False),
                    ]
                ],
            )
        )

    def step(self, **values):
        campaign = self.env["oducustomer.campaign"].create(
            dict(
                name="Collection query",
                segment_id=self.segment.id,
                step_ids=[
                    Command.create(
                        dict(
                            dict(
                                kind="collection",
                                collection_id=self.catalog.id,
                                query_key="offers",
                            ),
                            **values,
                        )
                    )
                ],
            )
        )
        return campaign.step_ids.with_user(self.marketer)

    def assertInvalid(self, step, message):
        with self.assertRaises(ValidationError) as error:
            step._query_config()
        self.assertEqual(error.exception.args[0], message)

    def test_collection_must_be_active_in_the_current_company(self):
        unavailable = "Choose an active collection in the current company."
        step = self.step(collection_id=False)
        self.assertInvalid(step, unavailable)
        step.collection_id = self.catalog
        self.assertEqual(step._query_config()["collection"], self.catalog.id)
        self.catalog.active = False
        self.assertInvalid(step, unavailable)
        self.catalog.active = True
        branch = self.env["res.company"].create({"name": "Collection branch"})
        self.marketer.company_ids = [Command.link(branch.id)]
        self.catalog.company_id = branch
        self.assertInvalid(step, unavailable)
        self.assertEqual(
            step.with_company(branch)._query_config()["company"], branch.id
        )

    def test_destination_lookup_and_named_user_are_required(self):
        incomplete = (
            "Enter the destination attribute and the selected lookup value or key."
        )
        step = self.step(query_key=" ")
        self.assertInvalid(step, incomplete)
        step.write(dict(query_key="offers", collection_filter="fixed"))
        self.assertInvalid(step, incomplete)
        step.collection_match = " camera "
        self.assertEqual(step._query_config()["match"], "camera")
        self.assertInvalid(
            step.with_user(self.env.ref("base.user_root")),
            "Use a named internal user to publish or preview an object query.",
        )
        action = step.action_preview_query()
        self.assertEqual(action["name"], "Preview collection")
        self.assertFalse(action["context"]["use_order_event"])
        step.collection_filter = "entry"
        self.assertTrue(step.action_preview_query()["context"]["use_order_event"])

    def test_all_items_fixed_category_and_removed_collection(self):
        step = self.step(query_mode="rows", query_limit=5)
        everything = step._query_config()
        rows, value = step._query_result(everything, self.profile)
        self.assertEqual(rows, value)
        self.assertEqual([row["name"] for row in rows], ["Cable", "Tripod", "Battery"])
        self.assertEqual(
            rows[0],
            dict(
                name="Cable",
                category="audio",
                description=None,
                url="https://shop.example.test/cable",
            ),
        )
        step.write(dict(collection_filter="fixed", collection_match="camera"))
        cameras = step._query_config()
        rows, _ = step._query_result(cameras, self.profile)
        self.assertEqual([row["name"] for row in rows], ["Tripod", "Battery"])
        self.assertEqual(
            step._query_attributes(cameras, rows, rows)["offers_names"],
            "Tripod, Battery",
        )
        step.write(dict(query_mode="first", collection_column="category"))
        self.assertEqual(
            step._query_result(step._query_config(), self.profile),
            ([{"category": "camera"}], "camera"),
        )
        # A configuration frozen before the collection was removed.
        spare = self.catalog.copy(dict(name="Collection query spare"))
        step.collection_id = spare
        self.catalog.unlink()
        with self.assertRaises(AccessError) as error:
            step._query_result(cameras, self.profile)
        self.assertEqual(error.exception.args[0], "Collection unavailable.")

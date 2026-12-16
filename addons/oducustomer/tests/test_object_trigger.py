from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestObjectTrigger(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.publisher = cls.env.ref("base.user_admin")
        cls.publisher.group_ids = [Command.link(cls.env.ref("oducustomer.group_marketer").id)]
        cls.worker = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="object-worker", name="Object worker",
            group_ids=[Command.set([
                cls.env.ref("base.group_user").id, cls.env.ref("oducustomer.group_worker").id,
            ])],
        ))
        cls.delivery = cls.env["oducustomer.delivery"].with_user(cls.worker)
        cls.changes = cls.env["oducustomer.object.change"]
        cls.partner = cls.env["res.partner"].create(dict(name="Ada", city="Krakow"))
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Ada", email="ada@example.test", external_id="object-test",
            partner_id=cls.partner.id, subscribed=True,
        ))
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Object segment", profile_ids=[Command.link(cls.profile.id)],
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Record update", subject="{{journey.object_name}}", body="<p>Hi</p>",
        ))

    def campaign(self, **kw):
        base = dict(
            trigger="object", name="Object trigger", object_model="res.partner", object_field="city",
            segment_id=self.segment.id, object_action="updated",
            step_ids=[Command.create(dict(kind="email", template_id=self.template.id))],
        )
        campaign = self.env["oducustomer.campaign"].create(base | kw)
        campaign.with_user(self.publisher).action_schedule()
        return campaign

    def drain(self):
        self.env.flush_all()
        for _ in range(50):
            if not self.changes._consume_page():
                return
        self.fail("Object changes did not drain")

    def test_change_preview_filter_snapshot_and_duplicates(self):
        self.profile.copy(dict(external_id="no-consent", subscribed=False))
        self.profile.copy(dict(external_id="not-a-member", segment_ids=[Command.clear()]))
        campaign = self.campaign(
            object_before="Krakow", object_after="Warsaw", object_frequency="each",
            entry_rule_ids=[Command.create(dict(source="entry", key="name", value="Ada"))],
        )
        self.assertIn("city", campaign.workflow_graph()["object_trigger"])
        self.assertFalse(campaign.journey_ids)
        self.partner.city = "Warsaw"
        self.env.flush_all()
        action = campaign.with_user(self.publisher).action_preview_object()
        self.assertIn("Warsaw", action["context"]["default_result"])
        self.assertFalse(campaign.journey_ids)
        self.drain()
        journey = campaign.journey_ids
        self.assertEqual(journey.profile_id, self.profile)
        self.assertEqual(journey.attributes["object_previous_city"], "Krakow")
        self.assertEqual(journey.attributes["object_city"], "Warsaw")
        self.assertEqual(journey.attributes["object_id"], self.partner.id)
        self.assertNotIn("object_email", journey.attributes)
        self.assertFalse(self.profile.attributes)
        self.partner.city = "Warsaw"
        self.partner.zip = "00-123"
        self.drain()
        self.assertEqual(campaign.journey_ids, journey)
        self.partner.city = "Krakow"
        self.drain()
        self.partner.city = "Warsaw"
        self.drain()
        self.assertEqual(len(campaign.journey_ids), 2)
        self.assertNotIn("object_zip", journey.attributes)

    def test_relationship_add_remove_and_reassignment(self):
        self.partner.is_company = True
        added = self.campaign(object_action="linked", object_relation="parent_id", object_exit=True)
        removed = self.campaign(object_action="unlinked", object_relation="parent_id")
        once = self.campaign(object_action="created", object_relation="parent_id", object_frequency="once")
        self.env.flush_all()
        children = self.env["res.partner"].create([
            dict(name=child, parent_id=self.partner.id) for child in ("One", "Two")
        ])
        self.drain()
        self.assertEqual(len(added.journey_ids), 2)
        self.assertEqual(len(once.journey_ids), 1)
        self.assertFalse(removed.journey_ids)
        children[0].parent_id = False
        self.drain()
        self.assertEqual(removed.journey_ids.profile_id, self.profile)
        self.assertEqual(removed.journey_ids.object_record_id, children[0].id)
        self.assertEqual(added.journey_ids.filtered(lambda j: j.state == "exit").object_record_id, children[0].id)
        self.assertEqual(added.journey_ids.filtered(lambda j: j.state == "waiting").object_record_id, children[1].id)

    def test_transferred_relationship_keeps_snapshots_private(self):
        second = self.env["res.partner"].create(dict(name="New owner", is_company=True))
        recipient = self.profile.copy(dict(
            name="Second", email="second-oc@example.test", external_id="object-test-second",
            partner_id=second.id,
        ))
        self.segment.write(dict(profile_ids=[Command.link(recipient.id)]))
        child = self.env["res.partner"].create(dict(
            name="Private", city="Old address", parent_id=self.partner.id,
        ))
        added = self.campaign(object_action="linked", object_relation="parent_id")
        removed = self.campaign(object_action="unlinked", object_relation="parent_id")
        updated = self.campaign(object_relation="parent_id")
        self.env.flush_all()
        child.write(dict(parent_id=second.id, city="New address"))
        self.drain()
        self.assertEqual(added.journey_ids.profile_id, recipient)
        self.assertNotIn("object_previous_city", added.journey_ids.attributes)
        self.assertEqual(removed.journey_ids.profile_id, self.profile)
        self.assertNotIn("New address", removed.journey_ids.attributes.values())
        self.assertFalse(updated.journey_ids)

    def test_exit_before_authorization(self):
        config = self.env["oducustomer.service.config"].create({"public_url": "https://tracking.example.test"})
        self.env["ir.model.data"].search([
            ("module", "=", "oducustomer"), ("name", "=", "service_config")
        ]).res_id = config.id
        campaign = self.campaign(object_after="Lisbon", object_exit=True)
        self.env.flush_all()
        self.partner.city = "Lisbon"
        jobs = self.delivery.claim_batch(include_progress=True)["jobs"]
        self.assertEqual(len(jobs), 1)
        self.partner.city = "Braga"
        self.env.flush_all()
        self.assertFalse(self.delivery.authorize_send(jobs[0]["id"], jobs[0]["claim"]))
        self.assertEqual(campaign.journey_ids.exit_reason, "object")
        self.assertEqual(campaign.delivery_ids.state, "skipped")
        self.assertEqual(campaign.journey_ids.attributes["object_city"], "Lisbon")

    def test_invalid_configuration_topic_and_rollback(self):
        for invalid in [dict(object_properties="bank_ids"), dict(object_field="bank_ids"), dict(object_relation="partner_shipping_id"),
                        dict(object_action="date", object_field="city"),
                        dict(entry_rule_ids=[Command.create(dict(source="entry", key="private", value="x"))])]:
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.campaign(**invalid)
        topic = self.env["oducustomer.topic"].create(dict(name="Record news"))
        campaign = self.campaign(topic_id=topic.id)
        future = self.campaign(starts_at=fields.Datetime.now() + timedelta(days=1))
        self.env.flush_all()
        with self.assertRaises(ValueError), self.env.cr.savepoint():
            self.partner.city = "Rolled back"
            self.env.flush_all()
            self.assertTrue(self.changes.search_count([]))
            raise ValueError()
        self.assertFalse(self.changes.search_count([]))
        self.partner.city = "New"
        self.drain()
        self.assertFalse(campaign.journey_ids)
        self.profile.topic_ids = [Command.link(topic.id)]
        self.partner.city = "Next"
        self.drain()
        self.assertEqual(campaign.journey_ids.profile_id, self.profile)
        self.assertFalse(future.journey_ids)
        with self.assertRaises(AccessError):
            self.changes.with_user(self.publisher).search([])

    def test_relative_date_repeat_and_lost_link(self):
        campaign = self.campaign(object_action="date", object_field="create_date", object_frequency="each",
                                 date_relation="after", date_days=1, date_zone="UTC")
        now = self.partner.create_date + timedelta(days=1)
        campaign._object_date_page(now)
        self.drain()
        self.assertEqual(campaign.journey_ids.profile_id, self.profile)
        campaign._object_date_page(now)
        self.drain()
        self.assertEqual(len(campaign.journey_ids), 1)
        self.profile.partner_id = False
        self.assertTrue(campaign.journey_ids._stop_for_segment_exit(lock=True))
        self.assertEqual(campaign.journey_ids.exit_reason, "object")

    def test_sales_confirmation_query_specific_order_and_cancellation(self):
        if "sale.order" not in self.env:
            self.skipTest("Sales is optional")
        campaign = self.campaign(
            object_model="sale.order", object_field="state", object_after="sale", object_exit=True,
            step_ids=[Command.create(dict(
                kind="query", query_source="sale", query_trigger_order=True, query_key="total",
                query_include_lines=True,
                query_field_ids=[Command.set(self.env.ref("oducustomer.query_sale_total").ids)],
            ))],
        )
        cancelled = self.campaign(object_model="sale.order", object_field="state", object_after="cancel")
        self.env.flush_all()
        product = self.env["product.product"].create(dict(name="Subscription", type="service"))
        orders = self.env["sale.order"].create([
            dict(partner_id=self.partner.id, order_line=[Command.create(dict(
                product_id=product.id, product_uom_qty=1, price_unit=amount,
            ))]) for amount in (100, 200)
        ])
        self.env.flush_all()
        orders.action_confirm()
        self.drain()
        self.assertEqual(len(campaign.journey_ids), 2)
        for journey in campaign.journey_ids:
            order = orders.filtered(lambda o: o.id == journey.object_record_id)
            self.assertEqual(journey._run_query(campaign.revision[0]["query"], 1), "query_found")
            self.assertEqual(journey.attributes["total"], order.amount_total)
            self.assertEqual(journey.attributes["total_lines"][0]["unit_price"], order.order_line.price_unit)
            self.assertEqual(journey.attributes["object_previous_state"], "draft")
            self.assertEqual(journey.attributes["object_state"], "sale")
        orders[0]._action_cancel()
        self.drain()
        self.assertEqual(cancelled.journey_ids.object_record_id, orders[0].id)
        self.assertEqual(campaign.journey_ids.filtered(lambda j: j.state == "exit").object_record_id, orders[0].id)

    def test_paid_invoice(self):
        if "account.move" not in self.env or not self.env.company.chart_template:
            self.skipTest("Accounting with a chart is optional")
        campaign = self.campaign(object_model="account.move", object_field="payment_state", object_after="paid", object_properties="amount_residual")
        self.env.flush_all()
        product = self.env["product.product"].create(dict(name="Service", type="service"))
        invoice = self.env["account.move"].create(dict(
            partner_id=self.partner.id, move_type="out_invoice",
            invoice_line_ids=[Command.create(dict(product_id=product.id, quantity=1, price_unit=100))],
        ))
        invoice.action_post()
        self.drain()
        self.assertFalse(campaign.journey_ids)
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids,
        ).create({})._create_payments()
        self.drain()
        self.assertEqual(campaign.journey_ids.attributes["object_payment_state"], "paid")
        self.assertEqual(campaign.journey_ids.attributes["object_previous_payment_state"], "not_paid")
        self.assertEqual(campaign.journey_ids.attributes["object_amount_residual"], 0)
        self.assertNotIn("object_amount_total", campaign.journey_ids.attributes)
        self.assertNotIn("object_previous_amount_total", campaign.journey_ids.attributes)

    def test_bulk_observation_and_profile_page_resume(self):
        campaign = self.campaign(object_frequency="each")
        records = self.env["res.partner"].create([dict(name=f"Child {i}") for i in range(75)])
        records.write(dict(city="New city"))
        self.env.flush_all()
        self.assertGreater(self.changes.search_count([]), 64)
        self.changes._consume_page()
        self.assertTrue(self.changes.search_count([]))
        self.drain()
        self.assertFalse(campaign.journey_ids)
        # Keep the fixture small while exercising the same continuation path.
        from unittest.mock import patch
        from .. import object_trigger
        with patch.object(object_trigger, "MEMBER_PAGE", 2):
            for i in range(4):
                profile = self.profile.copy(dict(external_id=f"share-{i}"))
                self.segment.profile_ids = [Command.link(profile.id)]
            self.partner.city = "Test"
            self.env.flush_all()
            self.changes._consume_page()
            self.assertEqual(len(campaign.journey_ids), 2)
            self.drain()
            self.assertEqual(len(campaign.journey_ids), 5)

    def test_crm_stage(self):
        if "crm.lead" not in self.env:
            self.skipTest("CRM is optional")
        lead = self.env["crm.lead"].create(dict(name="Lead", type="opportunity", partner_id=self.partner.id))
        old = lead.stage_id
        stage = self.env["crm.stage"].create(dict(name="Ready for review"))
        campaign = self.campaign(object_model="crm.lead", object_field="stage_id", object_after=str(stage.id))
        lead.stage_id = stage
        self.drain()
        self.assertEqual(campaign.journey_ids.attributes["object_stage_id"], stage.id)
        self.assertEqual(campaign.journey_ids.attributes["object_previous_stage_id"], old.id)

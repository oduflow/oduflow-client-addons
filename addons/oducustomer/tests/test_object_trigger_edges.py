import json
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import RedirectWarning, UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestObjectTriggerEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        config = cls.env["oducustomer.service.config"].create({"public_url": "https://tracking.example.test"})
        cls.env["ir.model.data"].search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = config.id
        cls.marketing = cls.env.ref("oducustomer.group_marketer")
        # The administrator can read every optional source model used below.
        cls.publisher = cls.env.ref("base.user_admin")
        cls.publisher.group_ids = [Command.link(cls.marketing.id)]

        def user(login, group):
            return cls.env["res.users"].with_context(no_reset_password=True).create(dict(
                login=login, name=login,
                group_ids=[Command.set([cls.env.ref("base.group_user").id, group.id])],
            ))

        cls.marketer = user("object-edges-marketer", cls.marketing)
        cls.delivery = cls.env["oducustomer.delivery"].with_user(
            user("object-edges-worker", cls.env.ref("oducustomer.group_worker"))
        )
        cls.changes = cls.env["oducustomer.object.change"]
        cls.campaigns = cls.env["oducustomer.campaign"]
        cls.partners = cls.env["res.partner"]
        cls.partner = cls.partners.create(dict(name="Ada", city="Krakow"))
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Ada", email="ada@object-edges.example.test", external_id="object-edges",
            partner_id=cls.partner.id, subscribed=True,
        ))
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Object edges", profile_ids=[Command.link(cls.profile.id)],
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Record update", subject="Record update", body="<p>Hi</p>",
        ))

    def draft(self, **kw):
        return self.campaigns.create(dict(
            trigger="object", name="Object edges", object_model="res.partner", object_field="city",
            segment_id=self.segment.id, object_action="updated",
            step_ids=[Command.create(dict(kind="email", template_id=self.template.id))],
        ) | kw)

    def campaign(self, publisher=None, **kw):
        campaign = self.draft(**kw)
        campaign.with_user(publisher or self.publisher).action_schedule()
        return campaign

    def drain(self):
        self.env.flush_all()
        for _ in range(50):
            if not self.changes._consume_page():
                return
        self.fail("Object changes did not drain")

    def pending(self, campaign):
        return self.changes.search([("campaign_id", "=", campaign.id)])

    def trace_events(self, logs):
        return [json.loads(line.split("OC_TRACE ")[1]) for line in logs.output]

    def test_configuration_guards(self):
        choose = "installed Odoo model, trigger and entry frequency"
        dates = "record date, time zone and calendar offset"
        previous = [Command.create(dict(source="entry", key="previous_zip", value="00-001"))]
        for invalid, message in (
            (dict(object_action=False), choose),
            (dict(object_model=False), choose),
            (dict(object_frequency=False), choose),
            (dict(object_field="active", object_after="maybe"), "valid previous and new values"),
            (dict(object_field="active", object_before="yes", object_after="true"), "valid previous and new values"),
            (dict(object_action="date", object_field="create_date", date_relation="after", date_days=0), dates),
            (dict(object_action="date", object_field="create_date", date_relation="before", date_days=36501), dates),
            (dict(object_action="date", object_field="create_date", date_zone=False), dates),
            (dict(object_action="date", object_field="create_date", date_relation=False), dates),
            (dict(object_exit=True, entry_rule_ids=previous), "Share the previous fields used by the exit check"),
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValidationError, message), \
                    self.env.cr.savepoint():
                self.campaign(**invalid)
        draft = self.draft()
        with self.assertRaisesRegex(ValidationError, "named internal user"):
            draft.action_schedule()
        self.assertEqual(draft.state, "draft")

        shared = self.campaign(object_exit=True, entry_rule_ids=previous, object_properties="zip")
        self.assertEqual(shared.published_entry_filter["shared"], ["city", "id", "name", "zip"])
        boolean = self.campaign(object_field="active", object_before="true", object_after="false")
        self.env.flush_all()
        self.partner.active = False
        self.drain()
        self.assertEqual(boolean.journey_ids.attributes["object_previous_active"], True)
        self.assertEqual(boolean.journey_ids.attributes["object_active"], False)
        self.assertFalse(shared.journey_ids)

    def test_catalog_and_form_resets(self):
        draft = self.draft()
        self.assertIn("city", draft.object_catalog)
        self.assertNotIn("create_date", draft.object_catalog)
        self.assertEqual(
            [list(choice) for choice in draft.object_catalog["active"]["choices"]],
            [["true", "Yes"], ["false", "No"]],
        )
        draft.object_action = "date"
        self.assertEqual(list(draft.object_catalog), ["create_date"])
        self.assertIn("city", draft.object_keys.split(", "))
        draft.object_model = False
        self.assertFalse(draft.object_catalog)
        self.assertEqual(draft.object_keys, "")

        form = self.campaigns.new(dict(
            trigger="object", object_model="res.partner", object_relation="parent_id",
            object_properties="zip", object_field="city", object_before="Krakow", object_after="Warsaw",
        ))
        form._reset_transition()
        self.assertEqual((form.object_field, form.object_before, form.object_after), ("city", False, False))
        form.object_after = "Warsaw"
        form._reset_object()
        self.assertEqual(
            (form.object_relation, form.object_properties, form.object_field, form.object_before, form.object_after),
            ("primary", False, False, False, False),
        )

    def test_preview_skips_non_matching_records_and_lists_five(self):
        plain = self.campaigns.create(dict(name="Audience", segment_id=self.segment.id))
        with self.assertRaisesRegex(ValidationError, "Choose an Odoo record trigger"):
            plain.with_user(self.publisher).action_preview_object()

        def preview(campaign):
            return campaign.with_user(self.publisher).action_preview_object()["context"]["default_result"]

        self.assertEqual(preview(self.campaign(object_after="Warsaw")), "No matching records.")
        self.assertEqual(preview(self.campaign(
            entry_rule_ids=[Command.create(dict(source="entry", key="name", value="Someone else"))],
        )), "No matching records.")
        self.assertIn(f"Ada · #{self.partner.id}", preview(self.campaign(object_after="Krakow")))

        children = self.partners.create([dict(name=f"Branch {n}", parent_id=self.partner.id) for n in range(6)])
        self.env.flush_all()
        listed = preview(self.campaign(object_action="created", object_relation="parent_id")).split("\n\n")
        self.assertEqual(len(listed), 5)
        for child, entry in zip(children, listed):
            heading, _, values = entry.partition("\n")
            self.assertEqual(heading, f"Ada · #{child.id}")
            values = json.loads(values)
            self.assertEqual(values, dict(
                object_id=child.id, object_name=child.name, object_model="res.partner", object_action="created",
            ))

    def test_removed_record_ends_its_journey(self):
        campaign = self.campaign(object_action="created", object_relation="parent_id")
        self.env.flush_all()
        child = self.partners.create(dict(name="Branch", parent_id=self.partner.id))
        self.drain()
        journey = campaign.journey_ids
        self.assertEqual((journey.object_record_id, journey.state), (child.id, "waiting"))
        child.unlink()
        (removal,) = self.pending(campaign)
        self.assertEqual((removal.record_id, removal.old_values["name"]), (journey.object_record_id, "Branch"))
        self.assertFalse(removal.new_values)
        self.drain()
        self.assertEqual((journey.state, journey.exit_reason), ("exit", "object"))
        self.assertEqual(len(campaign.journey_ids), 1)
        self.assertFalse(self.pending(campaign))

    def test_refused_deletion_is_not_a_removed_relationship(self):
        child = self.partners.create(dict(name="Staff", parent_id=self.partner.id))
        self.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="object-edges-staff", name="Staff", partner_id=child.id,
        ))
        campaign = self.campaign(object_action="unlinked", object_relation="parent_id")
        self.env.flush_all()
        # Odoo refuses to delete a user's contact. The caller keeps its transaction,
        # so the observation of the attempted removal stays queued.
        try:
            child.unlink()
        except (RedirectWarning, UserError):
            pass
        else:
            self.fail("The contact of a user was deleted")
        (attempt,) = self.pending(campaign)
        self.assertEqual((attempt.record_id, attempt.old_values["parent_id"]), (child.id, self.partner.id))
        self.assertFalse(attempt.new_values)
        self.drain()
        self.assertFalse(campaign.journey_ids)
        self.assertFalse(self.pending(campaign))
        self.assertEqual(child.exists().parent_id, self.partner)
        # The real removal of the relationship still starts the journey.
        child.parent_id = False
        self.drain()
        self.assertEqual(campaign.journey_ids.object_record_id, child.id)

    def test_any_change_rule_filter_and_missing_recipient(self):
        any_change = self.campaign(object_field=False, object_frequency="each")
        filtered = self.campaign(
            entry_rule_ids=[Command.create(dict(source="entry", key="name", value="Someone else"))],
        )
        by_parent = self.campaign(object_relation="parent_id", object_frequency="each")
        self.env.flush_all()
        # A record created after publication is not an update.
        orphan = self.partners.create(dict(name="Orphan", city="Lodz", type="other"))
        self.drain()
        self.assertFalse((any_change | filtered | by_parent).journey_ids)

        self.partner.zip = "00-950"
        self.drain()
        self.assertEqual(
            any_change.journey_ids.attributes,
            dict(object_id=self.partner.id, object_name="Ada", object_previous_id=self.partner.id,
                 object_previous_name="Ada", object_model="res.partner", object_action="updated"),
        )
        self.partner.city = "Warsaw"
        orphan.city = "Poznan"
        self.drain()
        self.assertEqual(len(any_change.journey_ids), 2)
        self.assertFalse(filtered.journey_ids)
        # Neither the company nor the contact without a parent has a parent recipient.
        self.assertFalse(by_parent.journey_ids)
        orphan.parent_id = self.partner
        self.drain()
        orphan.city = "Gdansk"
        self.drain()
        self.assertEqual(by_parent.journey_ids.object_record_id, orphan.id)
        self.assertEqual(by_parent.journey_ids.attributes["object_previous_city"], "Poznan")
        self.assertFalse(self.changes.search([("campaign_id", "in", (any_change | filtered | by_parent).ids)]))

    def test_values_from_another_company_are_not_published(self):
        other = self.env["res.company"].create(dict(name="Object edges other company"))
        partner = self.partners.create(dict(name="Moved", city="Old city", company_id=other.id))
        profile = self.profile.copy(dict(external_id="object-edges-moved", partner_id=partner.id))
        self.segment.profile_ids = [Command.link(profile.id)]
        campaign = self.campaign(object_frequency="each")
        self.env.flush_all()
        partner.city = "Hidden city"
        self.drain()
        self.assertFalse(campaign.journey_ids)
        partner.write(dict(company_id=False, city="Shared city"))
        self.drain()
        self.assertFalse(campaign.journey_ids)
        partner.city = "Next city"
        self.drain()
        journey = campaign.journey_ids
        self.assertEqual(journey.profile_id, profile)
        self.assertEqual(
            (journey.attributes["object_previous_city"], journey.attributes["object_city"]),
            ("Shared city", "Next city"),
        )

    def test_relationship_exit_checks(self):
        linked = self.campaign(object_action="linked", object_relation="parent_id", object_exit=True)
        unlinked = self.campaign(object_action="unlinked", object_relation="parent_id", object_exit=True)
        self.env.flush_all()
        child = self.partners.create(dict(name="Branch", parent_id=self.partner.id))
        self.drain()
        joined = linked.journey_ids
        self.assertEqual((joined.object_record_id, joined.state), (child.id, "waiting"))
        child.city = "Lodz"
        self.drain()
        self.assertEqual(joined.state, "waiting")

        child.parent_id = False
        self.drain()
        self.assertEqual((joined.state, joined.exit_reason), ("exit", "object"))
        left = unlinked.journey_ids
        self.assertEqual((left.profile_id, left.object_record_id, left.state), (self.profile, child.id, "waiting"))
        # The former contact keeps the journey while the record stays detached.
        child.city = "Poznan"
        self.drain()
        self.assertEqual(left.state, "waiting")
        self.assertNotIn("Poznan", left.attributes.values())
        # Restoring the relationship ends the journey for its removal.
        child.parent_id = self.partner
        self.drain()
        self.assertEqual((left.state, left.exit_reason), ("exit", "object"))
        self.assertEqual(len(linked.journey_ids), 1)

    def test_late_receipt_after_the_journey_completed(self):
        campaign = self.draft(object_frequency="each", step_ids=[
            Command.create(dict(kind="email", template_id=self.template.id, sequence=1)),
            Command.create(dict(kind="branch", sequence=2)),
            Command.create(dict(kind="wait", sequence=3)),
        ])
        email, branch, wait = campaign.step_ids
        branch.write(dict(yes_id=wait.id, rule_ids=[Command.create(
            dict(source="message", metric="unknown", message_id=email.id))]))
        campaign.with_user(self.publisher).action_schedule()
        self.env.flush_all()
        self.partner.city = "Warsaw"
        self.drain()
        (job,) = self.delivery.claim_batch()
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        self.delivery.finish(job["id"], job["claim"], "unknown")
        journey = campaign.journey_ids
        self.assertEqual(journey.state, "waiting")
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(journey.state, "done")
        ended = journey.ended_at
        # The receipt is stored, but a finished record journey is neither exited nor rewound.
        self.assertTrue(self.delivery.finish(job["id"], job["claim"], "accepted"))
        self.assertEqual(campaign.delivery_ids.filtered(lambda d: d.id == job["id"]).state, "accepted")
        self.assertEqual((journey.state, journey.exit_reason, journey.ended_at), ("done", False, ended))

    def test_publisher_without_access_stops_the_trigger(self):
        campaign = self.campaign(self.marketer, object_frequency="each")
        dated = self.campaign(
            self.marketer, object_action="date", object_field="create_date", object_frequency="each",
            date_relation="after", date_days=1, date_zone="UTC",
        )
        (campaign | dated).write({"trace_enabled": True})
        self.env.flush_all()
        self.partner.city = "Warsaw"
        self.drain()
        journey = campaign.journey_ids
        self.assertEqual(journey.state, "waiting")

        self.marketer.group_ids = [Command.unlink(self.marketing.id)]
        with self.assertLogs("oducustomer.trace", level="INFO") as logs:
            self.assertFalse(self.delivery.claim_batch())
        self.assertEqual((journey.state, journey.exit_reason), ("exit", "object"))
        self.assertIn(("journey.exit", "object"), [(e["event"], e.get("reason")) for e in self.trace_events(logs)])
        self.assertFalse(campaign.delivery_ids)

        self.partner.city = "Gdansk"
        self.env.flush_all()
        self.assertTrue(self.pending(campaign))
        with self.assertLogs("oducustomer.trace", level="INFO") as logs:
            self.drain()
        self.assertIn(
            ("object.access_denied", campaign.id),
            [(e["event"], e["campaign_id"]) for e in self.trace_events(logs)],
        )
        self.assertFalse(self.pending(campaign))
        self.assertEqual(campaign.journey_ids, journey)

        now = self.partner.create_date + timedelta(days=1)
        with self.assertLogs("oducustomer.trace", level="INFO") as logs:
            dated._object_date_page(now)
        self.assertEqual(
            [(e["event"], e["campaign_id"]) for e in self.trace_events(logs)],
            [("object.access_denied", dated.id)],
        )
        self.assertFalse(self.pending(dated))
        self.assertEqual((dated.scan_after, dated.scan_due), (0, now + timedelta(minutes=15)))

        # Restored access resumes both triggers.
        self.marketer.group_ids = [Command.link(self.marketing.id)]
        self.partner.city = "Lodz"
        dated._object_date_page(now)
        self.drain()
        self.assertEqual(len(campaign.journey_ids), 2)
        self.assertEqual(dated.journey_ids.object_record_id, self.partner.id)

    def test_sales_total_carries_its_currency(self):
        if "sale.order" not in self.env:
            self.skipTest("Sales is optional")
        campaign = self.campaign(
            object_model="sale.order", object_field="state", object_after="sale", object_properties="amount_total",
        )
        self.env.flush_all()
        product = self.env["product.product"].create(dict(name="Subscription", type="service"))
        order = self.env["sale.order"].create(dict(partner_id=self.partner.id, order_line=[Command.create(dict(
            product_id=product.id, product_uom_qty=2, price_unit=75,
        ))]))
        self.env.flush_all()
        order.action_confirm()
        self.drain()
        attributes = campaign.journey_ids.attributes
        self.assertEqual(attributes["object_amount_total"], order.amount_total)
        self.assertEqual(attributes["object_amount_total_currency"], order.currency_id.name)
        self.assertEqual((attributes["object_previous_state"], attributes["object_state"]), ("draft", "sale"))
        self.assertNotIn("object_currency_id", attributes)

    def test_credit_note_switched_to_invoice_is_not_a_created_invoice(self):
        if "account.move" not in self.env or not self.env.company.chart_template:
            self.skipTest("Accounting with a chart is optional")
        campaign = self.campaign(object_model="account.move", object_action="created", object_field=False)
        self.env.flush_all()
        product = self.env["product.product"].create(dict(name="Service", type="service"))

        def move(move_type):
            return self.env["account.move"].create(dict(
                partner_id=self.partner.id, move_type=move_type,
                invoice_line_ids=[Command.create(dict(product_id=product.id, quantity=1, price_unit=100))],
            ))

        invoice = move("out_invoice")
        credit_note = move("out_refund")
        self.env.flush_all()
        credit_note.action_switch_move_type()
        self.assertEqual(credit_note.move_type, "out_invoice")
        self.drain()
        self.assertEqual(campaign.journey_ids.object_record_id, invoice.id)
        self.assertFalse(self.pending(campaign))

    def test_calendar_date_field_scan_and_changed_date(self):
        if "crm.lead" not in self.env:
            self.skipTest("CRM is optional")
        today = fields.Datetime.now().date()
        deadline = today + timedelta(days=3)

        def lead(name, date=deadline):
            return self.env["crm.lead"].create(dict(
                name=name, type="opportunity", partner_id=self.partner.id, date_deadline=date,
            ))

        due, later = lead("Due"), lead("Later", deadline + timedelta(days=1))
        campaign = self.campaign(
            object_model="crm.lead", object_action="date", object_field="date_deadline", object_frequency="each",
            date_relation="before", date_days=3, date_zone="UTC",
        )
        preview = campaign.with_user(self.publisher).action_preview_object()["context"]["default_result"]
        self.assertIn(f"Ada · #{due.id}", preview)
        self.assertNotIn(f"#{later.id}", preview)

        # The service scans one due campaign per turn.
        for _ in range(50):
            self.delivery.refresh_segments()
            if campaign.scan_due:
                break
        self.drain()
        journey = campaign.journey_ids
        self.assertEqual(journey.object_record_id, due.id)
        self.assertEqual(journey.attributes["object_date_deadline"], str(deadline))
        self.assertEqual(journey.object_entry_key, f"{due.id}/{deadline}")

        # A record whose date moves between the scan and the admission is left out.
        moved = lead("Moved")
        self.env.flush_all()
        campaign._object_date_page(fields.Datetime.now())
        self.assertEqual(set(self.pending(campaign).mapped("record_id")), {due.id, moved.id})
        moved.date_deadline = deadline + timedelta(days=7)
        self.drain()
        self.assertEqual(campaign.journey_ids, journey)
        self.assertFalse(self.pending(campaign))

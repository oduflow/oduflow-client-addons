from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

from .. import admission, workflow_batch


@tagged("post_install", "-at_install")
class TestWorkflowRuntime(TransactionCase):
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
                    login="workflow-runtime-worker",
                    name="Runtime worker",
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
        cls.profile, cls.first, cls.second = cls.env["oducustomer.profile"].create(
            [
                dict(
                    name=name,
                    email=f"{key}@example.test",
                    external_id=key,
                    subscribed=True,
                )
                for name, key in [
                    ("Alex", "workflow-runtime"),
                    ("First", "workflow-runtime-first"),
                    ("Second", "workflow-runtime-second"),
                ]
            ]
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(name="Runtime entry", profile_ids=[Command.link(cls.profile.id)])
        )
        cls.targets = cls.env["oducustomer.segment"].create(
            dict(
                name="Runtime targets",
                profile_ids=[Command.set((cls.first | cls.second).ids)],
            )
        )
        cls.template = cls.env["oducustomer.template"].create(
            dict(name="Runtime mail", subject="Hello", body="<p>Hi</p>")
        )
        cls.email = dict(kind="email", template_id=cls.template.id)
        cls.gold = Command.create(dict(key="tier", value="gold"))

    def campaign(self, *steps, **values):
        return self.env["oducustomer.campaign"].create(
            dict(
                name="Runtime",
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

    def pages(self, journey):
        return self.env["oducustomer.batch.page"].search(
            [("journey_id", "=", journey.id)]
        )

    def test_batch_event_reaching_the_exit_goal_stops_the_batch(self):
        self.targets.profile_ids = [Command.link(self.profile.id)]
        plain = self.campaign(self.email)
        c = self.campaign(
            dict(
                kind="batch",
                batch_segment_id=self.targets.id,
                batch_action="event",
                emitted_name="runtime-goal",
                event_data_mode="json",
                event_json='{"source": "batch", "rank": 1}',
            ),
            self.email,
            goal_event="runtime-goal",
        )
        self.assertEqual(c._publish_workflow()[0]["event_data"], {"source": "batch", "rank": 1})
        plain.action_schedule()
        c.action_schedule()
        self.delivery.claim_batch()
        journey = c.journey_ids
        # The participant is the first target; its own event ends the journey.
        self.assertEqual(
            (journey.state, journey.exit_reason, journey.exit_step), ("exit", "goal", 1)
        )
        self.assertEqual((journey.batch_total, journey.batch_affected), (3, 1))
        events = self.env["oducustomer.event"].search([("name", "=", "runtime-goal")])
        self.assertEqual(events.profile_id, self.profile)
        self.assertEqual(events.payload, {"source": "batch", "rank": 1})
        self.assertEqual(events.source_journey_id, journey)
        self.assertFalse(self.pages(journey))
        self.assertFalse(c.delivery_ids)
        self.assertTrue(journey.has_batch)
        self.assertFalse(plain.journey_ids.has_batch)

    def test_batch_stops_when_the_participant_withdraws_consent(self):
        c = self.campaign(
            dict(kind="batch", batch_segment_id=self.targets.id, assignment_ids=[self.gold]),
            self.email,
        )
        c.action_schedule()
        with patch.object(workflow_batch, "PAGE", 1):
            self.delivery.claim_batch()
            journey = c.journey_ids
            self.assertEqual((journey.state, journey.batch_affected), ("batch", 1))
            self.assertEqual(len(self.pages(journey)), 1)
            self.profile.subscribed = False
            self.delivery.claim_batch()
        self.assertEqual(
            (journey.state, journey.exit_reason, journey.exit_step), ("exit", "consent", 1)
        )
        self.assertFalse(self.pages(journey))
        self.assertEqual(self.first.attributes, {"tier": "gold"})
        self.assertFalse(self.second.attributes)
        self.assertFalse(c.delivery_ids)

    def test_batch_stops_when_the_participant_leaves_the_entry_segment(self):
        c = self.campaign(
            dict(kind="batch", batch_segment_id=self.targets.id, assignment_ids=[self.gold]),
            self.email,
            trigger="segment",
            exit_on_segment_leave=True,
        )
        c.action_schedule()
        with patch.object(workflow_batch, "PAGE", 1):
            self.delivery.claim_batch(include_progress=True)
            journey = c.journey_ids
            self.assertEqual((journey.state, journey.batch_affected), ("batch", 1))
            self.segment.profile_ids = [Command.unlink(self.profile.id)]
            self.delivery.claim_batch()
        self.assertEqual((journey.state, journey.exit_reason), ("exit", "segment"))
        self.assertFalse(self.pages(journey))
        self.assertFalse(self.second.attributes)
        self.assertFalse(c.delivery_ids)

    def test_send_event_preview_guards_and_sample_labels(self):
        c = self.campaign(
            dict(
                kind="send_event",
                emitted_name="runtime-preview",
                assignment_ids=[Command.create(dict(key="plan", value="pro"))],
            ),
            self.email,
        )
        send, mail = c.step_ids
        self.assertInvalid(mail.action_preview_event, "Select a Send Event step.")
        action = send.action_preview_event()
        self.assertEqual(
            (action["res_model"], action["context"]),
            ("oducustomer.event.preview", {"default_step_id": send.id}),
        )
        previews = self.env["oducustomer.event.preview"]
        empty = previews.new({})
        self.assertFalse(empty.profile_id)
        self.assertFalse(empty.payload)
        c.action_schedule()
        journey = c.journey_ids
        preview = previews.new(dict(step_id=send.id, sample_id=journey.id))
        self.assertEqual(preview.profile_id, self.profile)
        self.assertEqual(preview.payload, {"plan": "pro"})
        self.assertEqual(preview.event_name, "runtime-preview")
        self.assertFalse(self.profile.event_ids)
        self.assertEqual(
            journey.with_context(event_preview_sample=True).display_name,
            "Alex · Runtime",
        )
        self.assertEqual(
            journey.with_context(email_preview_sample=True).display_name,
            "Runtime · #%s" % journey.id,
        )
        self.assertEqual(journey.display_name, "Alex")

    def test_person_step_publication_guards(self):
        c = self.campaign(dict(kind="person", person_target="fixed", person_key=" "))
        step = c.step_ids
        self.assertInvalid(
            c.action_schedule,
            "Enter the external ID or the trigger event property containing it.",
        )
        step.write(dict(person_key="runtime-owner", person_email_source="fixed"))
        self.assertInvalid(
            c.action_schedule,
            "Enter an email or the trigger event property containing it.",
        )
        step.person_email = "two@example.test, addresses@example.test"
        self.assertInvalid(c.action_schedule, "Enter a single valid email address.")
        step.write(dict(person_email_source="none", person_email=False))
        self.assertInvalid(
            c.action_schedule, "Add at least one profile attribute change."
        )
        step.person_target = "entry"
        self.assertInvalid(
            c.action_schedule,
            "Choose a profile event trigger to read the person's identity from its payload.",
        )
        step.write(dict(person_target="fixed", assignment_ids=[self.gold]))
        c.action_schedule()
        self.assertEqual(
            {k: c.revision[0][k] for k in ("person_target", "person_key", "email_source")},
            dict(person_target="fixed", person_key="runtime-owner", email_source="none"),
        )

    def test_person_step_missing_traced_and_invalid_targets(self):
        missing = self.campaign(
            dict(
                kind="person",
                person_target="fixed",
                person_key="runtime-absent",
                assignment_ids=[self.gold],
            )
        )
        traced = self.campaign(
            dict(
                kind="person",
                person_target="fixed",
                person_key=self.first.external_id,
                assignment_ids=[self.gold],
            )
        )
        broken = self.campaign(dict(kind="person", assignment_ids=[self.gold]))
        for campaign in (missing, traced, broken):
            campaign.action_schedule()
        self.first.trace_enabled = True
        # Older imports can store a JSON array instead of an object.
        self.profile.attributes = ["legacy"]
        with self.assertLogs("oducustomer.trace", "INFO") as trace:
            self.delivery.claim_batch()
        self.assertEqual(missing.journey_ids.visit_ids.outcome, "missing_person")
        self.assertFalse(
            self.env["oducustomer.profile"].search(
                [("external_id", "=", "runtime-absent")]
            )
        )
        self.assertEqual(traced.journey_ids.visit_ids.outcome, "person_updated")
        self.assertEqual(self.first.attributes, {"tier": "gold"})
        targeted = [line for line in trace.output if '"event":"profile.targeted"' in line]
        self.assertEqual(len(targeted), 1)
        self.assertIn('"profile_id":%s,' % self.first.id, targeted[0])
        self.assertIn('"participant_id":%s' % self.profile.id, targeted[0])
        self.assertIn('"source_journey_id":%s' % traced.journey_ids.id, targeted[0])
        self.assertEqual(broken.journey_ids.visit_ids.outcome, "invalid_attributes")
        self.assertEqual(self.profile.attributes, ["legacy"])

    def test_assignment_owner_and_unresolved_sources(self):
        c = self.campaign(
            dict(
                kind="set_attributes",
                assignment_ids=[
                    Command.create(dict(key="plan", source="profile", value="plan")),
                    Command.create(dict(key="order", source="entry", value="order")),
                ],
            ),
            self.email,
            dict(kind="set_attributes"),
        )
        assign, mail, other = c.step_ids
        row = assign.assignment_ids[0]
        self.assertInvalid(
            lambda: row.write({"step_id": other.id}),
            "An assignment belongs to its original step.",
        )
        row.write({"step_id": assign.id, "key": "tier"})
        self.assertEqual(row.key, "tier")
        other.unlink()
        c.action_schedule()
        self.delivery.claim_batch()
        journey = c.journey_ids
        # Neither source exists for this contact, so nothing is assigned.
        self.assertEqual(journey.visit_ids.mapped("outcome"), ["skipped", "visited"])
        self.assertFalse(journey.attribute_overrides)
        self.assertFalse(journey.attributes)
        self.assertEqual(c.delivery_ids.profile_id, self.profile)

    def test_date_trigger_enrolls_from_the_admission_tick(self):
        now = fields.Datetime.now()
        c = self.campaign(
            self.email, trigger="date", date_attribute="renewal", date_zone="UTC"
        )
        self.profile.attributes = {"renewal": now.date().isoformat()}
        c.action_schedule()
        self.assertFalse(c.journey_ids)
        self.env.flush_all()
        self.assertTrue(self.delivery._admission_tick())
        self.assertEqual(c.journey_ids.profile_id, self.profile)
        self.assertEqual(c.scan_day, now.date())
        self.assertTrue(c.scan_due > now)
        self.delivery._admission_tick()
        self.assertEqual(len(c.journey_ids), 1)

    def test_changed_contact_visits_segment_campaigns_four_at_a_time(self):
        campaigns = self.env["oducustomer.campaign"]
        for _ in range(5):
            campaigns |= self.campaign(self.email, trigger="segment")
        for campaign in campaigns:
            campaign.action_schedule()
        self.assertEqual(set(campaigns.journey_ids.profile_id.ids), {self.profile.id})
        queue = self.env["oducustomer.changed.profile"]
        queue.search([]).unlink()
        self.assertFalse(self.env["oducustomer.profile"].create([]))
        self.assertFalse(queue.search([]))
        self.segment.profile_ids = [Command.link(self.first.id)]
        self.first.name = "First renamed"
        row = queue.search([])
        self.assertEqual((row.profile_id, row.after_campaign), (self.first, 0))
        worker = self.delivery.sudo()
        self.assertTrue(worker._refresh_changed_profiles(campaigns.sudo()))
        row.invalidate_recordset()
        self.assertEqual(row.after_campaign, campaigns[3].id)
        self.assertEqual(
            campaigns.journey_ids.filtered(lambda j: j.profile_id == self.first).campaign_id,
            campaigns[:4],
        )
        self.assertTrue(worker._refresh_changed_profiles(campaigns.sudo()))
        self.assertFalse(queue.search([]))
        self.assertEqual(
            campaigns.journey_ids.filtered(lambda j: j.profile_id == self.first).campaign_id,
            campaigns,
        )
        self.assertFalse(worker._refresh_changed_profiles(campaigns.sudo()))

    def test_segment_rename_keeps_the_reconciliation_schedule(self):
        c = self.campaign(self.email, trigger="segment")
        c.action_schedule()
        self.env.flush_all()
        self.assertTrue(self.delivery._admission_tick())
        c.invalidate_recordset()
        scheduled = c.scan_due
        self.assertTrue(scheduled)
        self.segment.name = "Runtime entry renamed"
        c.invalidate_recordset()
        self.assertEqual(c.scan_due, scheduled)
        self.segment.email_suffix = "@example.test"
        c.invalidate_recordset()
        self.assertFalse(c.scan_due)

    def test_segment_scan_ends_after_an_exact_last_page(self):
        c = self.campaign(self.email, trigger="segment")
        c.action_schedule()
        total = self.env["oducustomer.profile"].search_count([])
        last = self.env["oducustomer.profile"].search([], order="id desc", limit=1)
        worker = self.delivery.sudo()
        campaigns = self.env["oducustomer.campaign"].sudo()
        self.env.flush_all()
        with patch.object(admission, "PAGE", total):
            self.assertTrue(worker._reconcile_segment_page(campaigns))
            c.invalidate_recordset()
            # A full page cannot tell whether more contacts follow.
            self.assertEqual(c.scan_after, last.id)
            self.assertTrue(worker._reconcile_segment_page(campaigns))
            c.invalidate_recordset()
        self.assertEqual(c.scan_after, 0)
        self.assertTrue(c.scan_due > fields.Datetime.now())
        self.assertEqual(c.journey_ids.profile_id, self.profile)

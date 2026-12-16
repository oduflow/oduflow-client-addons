from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSegmentEntryEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        config = cls.env["oducustomer.service.config"].create({"public_url": "https://tracking.example.test"})
        cls.env["ir.model.data"].search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = config.id
        worker = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="segment-entry-edges", name="Entry worker",
            group_ids=[Command.set([
                cls.env.ref("base.group_user").id, cls.env.ref("oducustomer.group_worker").id,
            ])],
        ))
        cls.delivery = cls.env["oducustomer.delivery"].with_user(worker)
        cls.profile, cls.other = cls.env["oducustomer.profile"].create([
            dict(name=name, email=f"{name}@entry-edges.example.test", external_id=f"entry-edges-{name}", subscribed=True)
            for name in ("ada", "bob")
        ])
        cls.segments = cls.env["oducustomer.segment"]
        cls.manual = cls.segments.create(dict(name="Entry edges", profile_ids=[Command.link(cls.profile.id)]))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Entry edges", subject="Hello", body="<p>Hi</p>",
        ))
        cls.ledger = cls.env["oducustomer.segment.entry"]
        cls.events = cls.env["oducustomer.event"]

    def campaign(self, segment, steps=None, **values):
        campaign = self.env["oducustomer.campaign"].create(dict(
            name="Entry edges", segment_id=segment.id, trigger="segment",
            step_ids=[
                Command.create(dict(step, sequence=n))
                for n, step in enumerate(steps or [dict(kind="email", template_id=self.template.id)])
            ],
            **values,
        ))
        campaign.action_schedule()
        return campaign

    def entries(self, campaign):
        return self.ledger.search([("campaign_id", "=", campaign.id)], order="number")

    def test_interval_beyond_the_calendar_is_skipped_without_a_date(self):
        days = 4000000
        campaign = self.campaign(self.manual, segment_frequency="each_entry", segment_reentry_days=days)
        self.ledger._consume_page()
        self.assertEqual(campaign.journey_ids.segment_entry_number, 1)
        self.manual.write({"profile_ids": [Command.unlink(self.profile.id)]})
        self.manual.write({"profile_ids": [Command.link(self.profile.id)]})
        self.ledger._consume_page()
        first, second = self.entries(campaign)
        self.assertEqual(len(campaign.journey_ids), 1)
        self.assertEqual((first.skipped_interval_days, second.skipped_interval_days), (0, days))
        self.assertFalse(second.next_entry_at or second.pending)
        skipped = self.env["oducustomer.profile.activity"].search(
            [("profile_id", "=", self.profile.id), ("kind", "=", "reentry_skipped")]
        )
        self.assertEqual((skipped.campaign_id, skipped.skipped_interval_days), (campaign, days))
        self.assertFalse(skipped.next_entry_at)

    def test_event_defined_segment_follows_event_edits(self):
        segment = self.segments.create(dict(name="Joined", kind="domain", event_name="entry-edge-joined"))
        self.assertEqual(segment._membership_fields(), {"event_ids"})
        campaign = self.campaign(segment, segment_frequency="each_entry")
        self.assertFalse(self.entries(campaign))
        event = self.events.create(dict(
            name="entry-edge-joined", external_id="entry-edge-1", profile_id=self.profile.id,
        ))
        (entry,) = self.entries(campaign)
        self.assertEqual((entry.profile_id, entry.number, entry.left_at), (self.profile, 1, False))

        # A payload correction does not move anyone in or out.
        event.payload = {"source": "import"}
        self.assertEqual(self.entries(campaign), entry)
        self.assertFalse(entry.left_at)

        event.name = "entry-edge-renamed"
        self.assertTrue(entry.left_at)
        event.name = "entry-edge-joined"
        self.assertEqual(self.entries(campaign).mapped("number"), [1, 2])

        # Moving the event to another contact closes one interval and opens another.
        event.profile_id = self.other
        open_entries = self.entries(campaign).filtered(lambda e: not e.left_at)
        self.assertEqual((open_entries.profile_id, open_entries.number), (self.other, 1))

        event.unlink()
        self.assertFalse(self.entries(campaign).filtered(lambda e: not e.left_at))
        self.ledger._consume_page()
        self.assertEqual(
            sorted(campaign.journey_ids.mapped(lambda j: (j.profile_id.id, j.segment_entry_number))),
            sorted([(self.profile.id, 1), (self.profile.id, 2), (self.other.id, 1)]),
        )

    def test_own_event_that_ends_membership_exits_at_the_emitting_step(self):
        segment = self.segments.create(dict(
            name="Not yet converted", kind="domain",
            smart_rules=dict(kind="all", children=[
                dict(kind="segment", segment_id=self.manual.id),
                dict(kind="event", name="entry-edge-converted", occurrence="none"),
            ]),
        ))
        campaign = self.campaign(
            segment,
            [dict(kind="send_event", emitted_name="entry-edge-converted"),
             dict(kind="email", template_id=self.template.id)],
            exit_on_segment_leave=True, goal_event="entry-edge-converted",
        )
        self.ledger._consume_page()
        journey = campaign.journey_ids
        self.assertEqual((journey.profile_id, journey.state), (self.profile, "waiting"))
        self.assertFalse(self.delivery.claim_batch())
        event = self.events.search([("source_journey_id", "=", journey.id)])
        self.assertEqual((event.name, event.source_position, event.profile_id), ("entry-edge-converted", 1, self.profile))
        # Leaving the segment takes precedence over the exit event of the same step.
        self.assertEqual((journey.state, journey.exit_reason, journey.exit_step), ("exit", "segment", 1))
        self.assertEqual(journey.ended_at, journey.segment_entry_id.left_at)
        self.assertEqual(journey.position, 0)
        self.assertFalse(campaign.delivery_ids)
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(self.events.search_count([("source_journey_id", "=", journey.id)]), 1)

    def test_recovered_claim_is_dropped_after_leaving_the_segment(self):
        campaign = self.campaign(self.manual, exit_on_segment_leave=True)
        self.ledger._consume_page()
        (job,) = self.delivery.claim_batch()
        journey = campaign.journey_ids
        self.manual.write({"profile_ids": [Command.unlink(self.profile.id)]})
        self.assertTrue(journey.segment_entry_id.left_at)
        self.assertEqual((journey.state, campaign.delivery_ids.state), ("sending", "claimed"))
        # The service lost its lease. The next claim notices the departure before reissuing the email.
        later = fields.Datetime.now() + timedelta(minutes=6)
        with patch.object(fields.Datetime, "now", return_value=later):
            self.assertFalse(self.delivery.claim_batch())
        self.assertEqual((journey.state, journey.exit_reason), ("exit", "segment"))
        self.assertEqual(
            (campaign.delivery_ids.state, campaign.delivery_ids.detail),
            ("skipped", "Contact left the campaign segment."),
        )
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))

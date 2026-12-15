import json
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.addons.bus.websocket import WebsocketConnectionHandler
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from .. import models as campaign_models


@tagged("post_install", "-at_install")
class TestModelsEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        config = cls.env["oducustomer.service.config"].create({"public_url": "https://tracking.example.test"})
        cls.env["ir.model.data"].search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = config.id
        cls.user = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="models-edges-worker", name="Worker",
            group_ids=[Command.set([
                cls.env.ref("base.group_user").id, cls.env.ref("oducustomer.group_worker").id,
            ])],
        ))
        cls.delivery = cls.env["oducustomer.delivery"].with_user(cls.user)
        cls.profiles = cls.env["oducustomer.profile"]
        cls.profile = cls.profiles.create(dict(
            name="Alex", email="alex@models-edges.example.test", external_id="models-edges", subscribed=True,
        ))
        cls.segments = cls.env["oducustomer.segment"]
        cls.segment = cls.segments.create(dict(name="Models edges", profile_ids=[Command.link(cls.profile.id)]))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Models edges", subject="Hello {{name}}", body="<p>Hi</p>",
        ))
        cls.events = cls.env["oducustomer.event"]

    def campaign(self, steps=None, **values):
        return self.env["oducustomer.campaign"].create(dict(
            name="Models edges", segment_id=values.pop("segment_id", self.segment.id),
            step_ids=[Command.create(dict(step, sequence=n)) for n, step in enumerate(steps or [self.email()])],
            **values,
        ))

    def email(self):
        return dict(kind="email", template_id=self.template.id)

    def second(self, **values):
        profile = self.profile.copy(dict(
            name="Second", email="second@models-edges.example.test", external_id="models-edges-second",
        ) | values)
        self.segment.profile_ids = [Command.link(profile.id)]
        return profile

    def trace_events(self, logs):
        return [json.loads(line.split("OC_TRACE ")[1]) for line in logs.output]

    def test_text_attribute_filter_matches_in_memory_and_in_sql(self):
        people = self.profiles.create([
            dict(name=name, email=f"{name}@models-edges.example.test", external_id=f"models-edges-{name}",
                 attributes=attributes)
            for name, attributes in (
                ("text", {"plan": "pro"}), ("number", {"plan": 5}), ("other", {"plan": "free"}),
                ("legacy", ["pro"]),
            )
        ])
        mine = [("id", "in", people.ids)]
        for domain, expected in (
            ([("attributes.plan", "=", "pro")], people[0]),
            ([("attributes.plan", "in", ["pro", "free"])], people[0] | people[2]),
            ([("attributes.missing", "=", "pro")], people.browse()),
        ):
            self.assertEqual(people.filtered_domain(domain), expected, domain)
            self.assertEqual(people.search(mine + domain), expected, domain)
        self.assertEqual(people.filtered_domain([("attributes", "!=", False)]), people)

    def test_event_tracking_arguments_are_validated(self):
        external = self.profile.external_id
        for payload in (["list"], "text", 5):
            with self.assertRaisesRegex(ValidationError, "Event payload must be a JSON object"):
                self.events.track(external, "models-edge-1", "viewed", payload)
        for arguments in (("nobody", "models-edge-1", "viewed"), (external, "", "viewed"), (external, "models-edge-1", "")):
            with self.assertRaisesRegex(ValidationError, "existing profile, event ID and name"):
                self.events.track(*arguments)
        self.assertFalse(self.events.search([("external_id", "=", "models-edge-1")]))
        self.assertTrue(self.events.track(external, "models-edge-1", "viewed"))
        # An imported event may state that it has no workflow origin.
        imported = self.events.create(dict(
            name="viewed", external_id="models-edge-2", profile_id=self.profile.id, source_position=0,
        ))
        self.assertFalse(imported.source_journey_id)
        with self.assertRaisesRegex(ValidationError, "Only a workflow step can set an event's origin"):
            self.events.create(dict(
                name="viewed", external_id="models-edge-3", profile_id=self.profile.id, source_position=2,
            ))

    def test_event_not_enrolled_reasons_are_traced(self):
        outsider = self.profile.copy(dict(
            name="Outsider", email="outsider@models-edges.example.test", external_id="models-edges-outsider",
            segment_ids=[Command.clear()],
        ))
        opted_out = self.second(subscribed=False)
        campaign = self.campaign(trigger="event", trigger_event="models-edge-started")
        campaign.action_schedule()
        campaign.trace_enabled = True

        def reason(profile, event_id):
            with self.assertLogs("oducustomer.trace", level="INFO") as logs:
                self.events.track(profile.external_id, event_id, "models-edge-started")
            return [row.get("reason") for row in self.trace_events(logs) if row["event"] == "event.not_enrolled"]

        self.assertEqual(reason(self.profile, "models-edge-a"), [])
        self.assertEqual(campaign.journey_ids.profile_id, self.profile)
        self.assertEqual(reason(self.profile, "models-edge-b"), ["already_enrolled"])
        self.assertEqual(reason(opted_out, "models-edge-c"), ["unsubscribed"])
        self.assertEqual(reason(outsider, "models-edge-d"), ["outside_audience"])
        self.assertEqual(len(campaign.journey_ids), 1)

    def test_legacy_dynamic_filters(self):
        for values in (
            dict(attribute_key="plan"), dict(attribute_value="pro"),
            dict(attribute_key="  ", attribute_value="pro"), dict(attribute_key=" "),
        ):
            with self.assertRaisesRegex(ValidationError, "both a profile attribute and a text value"), \
                    self.env.cr.savepoint():
                self.segments.create(dict(name="Incomplete", kind="domain", **values))
        self.assertTrue(self.segments.create(dict(name="Manual", attribute_key="plan")))
        people = self.profiles.create([
            dict(name=name, email=f"{name}@{domain}", external_id=f"models-edges-{name}", subscribed=True,
                 attributes={"plan": plan})
            for name, domain, plan in (
                ("match", "legacy.example.test", "pro"), ("plan", "legacy.example.test", "free"),
                ("domain", "elsewhere.example.test", "pro"), ("quiet", "legacy.example.test", "pro"),
            )
        ])
        for person in people[:3]:
            self.events.track(person.external_id, "models-edge-paid-" + person.name, "models-edge-paid")
        segment = self.segments.create(dict(
            name="Legacy", kind="domain", event_name="models-edge-paid",
            attribute_key=" plan ", attribute_value="pro", email_suffix="@legacy.example.test",
        ))
        self.assertEqual(segment._audience(), people[0])
        self.assertEqual(segment._membership_fields(), {"attributes", "event_ids", "email"})

    def test_template_preview_profile_and_plain_test_send(self):
        second = self.second()
        source = self.campaign()
        source.action_schedule()
        foreign = source.journey_ids.filtered(lambda j: j.profile_id == second)
        own = source.journey_ids - foreign
        form = self.env["oducustomer.template"].new(dict(
            name="Form", subject="S", body="<p>B</p>", preview_profile_id=self.profile.id, preview_journey_id=foreign.id,
        ))
        form._onchange_preview_profile()
        self.assertFalse(form.preview_journey_id)
        form.preview_journey_id = own
        form._onchange_preview_profile()
        self.assertEqual(form.preview_journey_id, own)
        with self.assertRaisesRegex(ValidationError, "journey belonging to the preview profile"), \
                self.env.cr.savepoint():
            self.template.write(dict(preview_profile_id=self.profile.id, preview_journey_id=foreign.id))

        opted_out = self.profile.copy(dict(external_id="models-edges-out", subscribed=False))
        real = self.profile.copy(dict(external_id="models-edges-real", email="person@example.com"))
        for recipient in (opted_out, real):
            self.template.preview_profile_id = recipient
            with self.assertRaisesRegex(UserError, "subscribed test profile at example.test"):
                self.template.action_test()

        self.template.preview_profile_id = self.profile
        action = self.template.action_test()
        test = self.env[action["res_model"]].browse(action["res_id"])
        self.assertEqual((test.state, test.name, test.segment_id.name), ("running", "Test · Models edges", "Preview · Alex"))
        self.assertEqual(test.journey_ids.profile_id, self.profile)
        # A plain template needs no stored preview choice.
        self.assertFalse(test.journey_ids.sudo().preview_email_context)
        (job,) = [job for job in self.delivery.claim_batch() if job["id"] in test.delivery_ids.ids]
        self.assertEqual((job["email"], job["subject"], job["name"]), (self.profile.email, "Hello {{name}}", "Alex"))

    def test_participant_and_accepted_counts(self):
        self.second()
        active, idle = self.campaign(), self.campaign(segment_id=self.segments.create(dict(name="Empty")).id)
        (active | idle).invalidate_recordset()
        self.assertEqual((active | idle).mapped("participant_count"), [0, 0])
        active.action_schedule()
        idle.action_schedule()
        first, _second = self.delivery.claim_batch()
        self.assertTrue(self.delivery.authorize_send(first["id"], first["claim"]))
        self.delivery.finish(first["id"], first["claim"], "accepted")
        (active | idle).invalidate_recordset()
        self.assertEqual((active | idle).mapped("participant_count"), [2, 0])
        self.assertEqual((active | idle).mapped("accepted_count"), [1, 0])

    def test_publication_and_published_step_guards(self):
        draft = self.campaign()
        for values in ({"revision": []}, {"state": "running"}, {"published_entry_filter": {}}):
            with self.assertRaisesRegex(AccessError, "Use Schedule to publish a revision"):
                draft.write(values)
        for campaign in (self.env["oducustomer.campaign"].create(dict(name="Empty", segment_id=self.segment.id)),
                         self.campaign([dict(kind="wait", min_minutes=5, max_minutes=5)])):
            with self.assertRaisesRegex(UserError, "Add an email or a data action before scheduling"):
                campaign.action_schedule()
            self.assertEqual(campaign.state, "draft")
        with self.assertRaisesRegex(ValidationError, "Choose a trigger event"):
            self.campaign(trigger="event").action_schedule()

        editable = self.campaign([self.email(), dict(kind="wait")])
        editable.step_ids[1].unlink()
        self.assertEqual(editable.step_ids.mapped("kind"), ["email"])
        draft.action_schedule()
        self.env.flush_all()
        locked = "Duplicate a scheduled campaign to revise it"
        with self.assertRaisesRegex(UserError, locked):
            draft.step_ids.min_minutes = 5
        with self.assertRaisesRegex(UserError, locked):
            draft.step_ids.unlink()
        with self.assertRaisesRegex(UserError, locked):
            self.env["oducustomer.step"].create(dict(campaign_id=draft.id, kind="wait"))
        with self.assertRaisesRegex(UserError, locked):
            draft.name = "Renamed"
        self.assertEqual((len(draft.step_ids), draft.step_ids.min_minutes, draft.name), (1, 0, "Models edges"))

    def test_step_edit_inside_the_publishing_transaction(self):
        # A script publishes and edits in one transaction. Until the new state reaches
        # the database the campaign row lock still sees a draft, so the step's own
        # guard must refuse to change the published revision.
        campaign = self.campaign(trigger="event", trigger_event="models-edge-started")
        campaign.action_schedule()
        # assertRaises would open a savepoint and flush the publication first.
        try:
            campaign.step_ids.min_minutes = 5
        except UserError as error:
            self.assertEqual(error.args[0], "Scheduled steps belong to a published revision.")
        else:
            self.fail("The published step was edited")
        self.assertEqual((campaign.state, campaign.step_ids.min_minutes), ("running", 0))
        self.assertEqual(campaign.revision[0]["minimum"], 0)

    def test_zero_wait_and_required_topic_at_the_email_step(self):
        topic = self.env["oducustomer.topic"].create({"name": "Models edges"})
        campaign = self.campaign([dict(kind="wait"), dict(self.email(), email_topic_id=topic.id), self.email()])
        campaign.action_schedule()
        self.assertEqual(campaign.revision[1]["policy"]["topic"], topic.id)
        # The wait adds no delay. The first email requires a topic the contact has not chosen.
        self.assertFalse(self.delivery.claim_batch())
        skipped = campaign.delivery_ids
        self.assertEqual(
            (skipped.state, skipped.step_sequence, skipped.detail),
            ("skipped", 2, "Required email topic is not subscribed."),
        )
        journey = campaign.journey_ids
        self.assertEqual((journey.state, journey.position), ("waiting", 2))
        (job,) = self.delivery.claim_batch()
        self.assertEqual(self.env["oducustomer.delivery"].browse(job["id"]).step_sequence, 3)
        self.assertEqual(journey.state, "sending")

    def test_standalone_delivery_uses_campaign_tracking_and_finishes(self):
        campaign = self.campaign(segment_id=self.segments.create(dict(name="Nobody")).id)
        campaign.action_schedule()
        self.assertFalse(campaign.journey_ids)
        delivery = self.env["oducustomer.delivery"].create(dict(
            campaign_id=campaign.id, profile_id=self.profile.id, subject="Standalone",
            body='<p><a href="https://shop.example.test/offer">Offer</a></p>', due=fields.Datetime.now(),
        ))
        (job,) = self.delivery.claim_batch()
        self.assertEqual((job["id"], job["subject"], job["name"], job["email"]),
                         (delivery.id, "Standalone", "Alex", self.profile.email))
        self.assertNotIn("message_language", job)
        self.assertEqual(sorted(target["kind"] for target in job["tracking_targets"]), ["click", "open"])
        self.assertNotIn("shop.example.test", job["body"])
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        self.assertTrue(self.delivery.finish(job["id"], job["claim"], "accepted", smtp_code=250))
        self.assertEqual((delivery.state, delivery.attempt_ids.outcome, delivery.attempt_ids.smtp_code),
                         ("accepted", "accepted", 250))
        self.assertTrue(delivery.finished_at)

    def test_bus_settings_are_private_to_the_service(self):
        with self.assertRaises(AccessError):
            self.env["oducustomer.delivery"].with_user(self.env.ref("base.public_user")).bus_settings()
        settings = self.delivery.bus_settings()
        self.assertEqual(set(settings), {"version", "channel"})
        self.assertEqual(settings["version"], WebsocketConnectionHandler._VERSION)
        self.assertRegex(settings["channel"], r"^[0-9a-f]{64}$")
        self.assertEqual(settings, self.delivery.bus_settings())
        self.assertNotIn(self.env["ir.config_parameter"].sudo().get_str("database.secret"), settings["channel"])

    def test_recovered_claim_rechecks_consent(self):
        campaign = self.campaign()
        campaign.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.profile.subscribed = False
        later = fields.Datetime.now() + timedelta(minutes=6)
        with patch.object(fields.Datetime, "now", return_value=later):
            self.assertFalse(self.delivery.claim_batch())
        delivery = campaign.delivery_ids
        self.assertEqual((delivery.state, delivery.detail), ("skipped", "Campaign consent withdrawn."))
        self.assertEqual((campaign.journey_ids.state, campaign.journey_ids.exit_reason), ("exit", "consent"))
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))

    def test_exit_event_between_claim_and_authorization(self):
        campaign = self.campaign(goal_event="models-edge-bought")
        campaign.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.events.track(self.profile.external_id, "models-edge-goal", "models-edge-bought")
        self.assertEqual(campaign.journey_ids.state, "sending")
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
        delivery = campaign.delivery_ids
        self.assertEqual((delivery.state, delivery.detail), ("skipped", "Campaign exit event received."))
        self.assertEqual((campaign.journey_ids.state, campaign.journey_ids.exit_reason), ("exit", "goal"))
        self.assertFalse(delivery.attempt_ids)

    def test_receipt_status_and_smtp_code_are_validated(self):
        campaign = self.campaign()
        campaign.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        for outcome in ("delivered", "pending", ""):
            with self.assertRaisesRegex(ValidationError, "Unsupported delivery status"):
                self.delivery.finish(job["id"], job["claim"], outcome)
        for outcome, code in (
            ("accepted", 451), ("failed", 250), ("failed", 399), ("unknown", 600),
            ("failed", "451"), ("failed", True), ("skipped", 550),
        ):
            with self.assertRaisesRegex(ValidationError, "Invalid SMTP refusal code"):
                self.delivery.finish(job["id"], job["claim"], outcome, smtp_code=code)
        delivery = campaign.delivery_ids
        self.assertEqual((delivery.state, delivery.attempt_ids.outcome), ("sending", "sending"))
        self.assertTrue(self.delivery.finish(job["id"], job["claim"], "failed", smtp_code=550, smtp_reason="No such user"))
        self.assertEqual((delivery.state, delivery.smtp_code, delivery.smtp_reason), ("failed", 550, "No such user"))
        self.assertEqual(campaign.journey_ids.state, "review")

    def test_expired_wait_page_shares_one_conversion_lookup(self):
        second = self.second()
        campaign = self.campaign([
            dict(self.email(), conversion_event="models-edge-purchase"),
            dict(kind="until", timeout_minutes=1), self.email(),
        ])
        invite, gate, follow = campaign.step_ids
        gate.write(dict(yes_id=follow.id, rule_ids=[Command.create(dict(
            source="message", metric="converted", message_id=invite.id,
        ))]))
        campaign.action_schedule()
        for job in self.delivery.claim_batch():
            self.delivery.authorize_send(job["id"], job["claim"])
            self.delivery.finish(job["id"], job["claim"], "accepted")
        self.delivery.claim_batch()
        self.assertTrue(all(campaign.journey_ids.mapped("wait_deadline")))
        deadline = fields.Datetime.now() - timedelta(seconds=5)
        campaign.delivery_ids.write(dict(finished_at=deadline - timedelta(minutes=5)))
        # Only the later contact of the page converted, exactly at its deadline.
        self.events._track_received(second.external_id, "models-edge-purchase-1", "models-edge-purchase", {}, deadline)
        campaign.journey_ids.write(dict(due=deadline, wait_deadline=deadline))
        # A page made only of expired waits looks for more of them and finds none.
        with patch.object(campaign_models, "DUE_JOURNEY_LIMIT", 2), \
                patch.object(campaign_models, "EXPIRED_WAIT_LIMIT", 4):
            jobs = self.delivery.claim_batch()
        self.assertEqual([job["email"] for job in jobs], [second.email])
        self.assertEqual(
            {v.journey_id.profile_id: v.outcome for v in campaign.journey_ids.visit_ids if v.position == 2},
            {self.profile: "timeout", second: "matched"},
        )
        self.assertEqual(
            dict(campaign.journey_ids.mapped(lambda j: (j.profile_id, j.state))),
            {self.profile: "done", second: "sending"},
        )

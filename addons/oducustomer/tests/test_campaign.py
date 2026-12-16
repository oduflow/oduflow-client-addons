import base64
import json
from unittest.mock import patch
from html import unescape
from datetime import timedelta

from psycopg2.errors import CheckViolation

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestEmailCampaign(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The running service continues reporting to the installed snapshot.
        # Resolve its XML ID to a private fixture inside this test transaction.
        snapshot = cls.env["oducustomer.tracking.queue"].create({})
        cls.env["ir.model.data"].search(
            [("module", "=", "oducustomer"), ("name", "=", "tracking_queue")]
        ).res_id = snapshot.id
        config = cls.env["oducustomer.service.config"].create(
            {"public_url": "https://tracking.example.test"}
        )
        cls.env["ir.model.data"].search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = config.id
        cls.user = (
            cls.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="customer-worker-test",
                    name="Worker",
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
        cls.delivery = cls.env["oducustomer.delivery"].with_user(cls.user)
        cls.profile = cls.env["oducustomer.profile"].create(
            dict(
                name="Alex",
                email="alex@example.test",
                external_id="alex-test",
                subscribed=True,
            )
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(name="Preview", profile_ids=[Command.link(cls.profile.id)])
        )
        cls.template = cls.env["oducustomer.template"].create(
            dict(name="Preview", subject="Hello {{name}}", body="<p>Hi</p>")
        )

    def campaign(self, steps=None, **values):
        return self.env["oducustomer.campaign"].create(
            dict(
                name="QA",
                segment_id=values.pop("segment_id", self.segment.id),
                step_ids=[
                    Command.create(dict(step, sequence=n))
                    for n, step in enumerate(steps or [self.email()])
                ],
                **values,
            )
        )

    def email(self):
        return dict(kind="email", template_id=self.template.id)

    def refreshed_graph(self, campaign):
        graph = campaign.workflow_graph()
        if not graph["draft"]:
            self.env["oducustomer.workflow.summary"].search(
                [("campaign_id", "=", campaign.id)]
            )._refresh()
            graph = campaign.workflow_graph()
        return graph

    def _stop_automation(self, campaign, policy, at=None):
        self.env["oducustomer.stop.campaign"].create(dict(
            campaign_id=campaign.id, policy=policy,
            timing="later" if at else "now", stop_at=at,
        )).action_confirm()

    def _automation_tick(self):
        self.env.flush_all()
        return self.delivery.sudo()._control_tick()

    def test_automation_pause_after_claim_and_stop_while_sending(self):
        c = self.campaign([self.email(), self.email()])
        c.action_schedule()
        (job,) = self.delivery.claim_batch()
        with self.assertRaises(AccessError):
            c.with_user(self.user).action_pause_automation()
        c.action_pause_automation()
        with self.assertRaises(UserError):
            c.write({"name": "Modified"})
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
        self.assertFalse(self.delivery.claim_batch())
        c.action_resume_automation()
        (second,) = self.delivery.claim_batch()
        self.assertNotEqual(second["claim"], job["claim"])
        self.assertTrue(self.delivery.authorize_send(second["id"], second["claim"]))
        self._stop_automation(c, "exit")
        self.assertTrue(self._automation_tick())
        self.delivery.finish(second["id"], second["claim"], "accepted")
        self.assertEqual(c.journey_ids.state, "exit")
        self.assertEqual(c.delivery_ids.state, "accepted")
        self.assertTrue(self._automation_tick())
        self.assertEqual(c.state, "stopped")
        self.assertFalse(self.delivery.claim_batch())
        c.action_archive_automation()
        draft = self.env[c._name].browse(c.action_new_revision()["res_id"])
        self.assertEqual((draft.state, len(draft.step_ids)), ("draft", 2))
        self.assertFalse(draft.journey_ids or draft.control_ids or draft.revision)
        c.action_restore_automation()
        self.assertEqual(c.state, "stopped")
        self.assertEqual(c.control_ids.sorted("id").mapped("operation"),
                         ["publish", "pause", "resume", "exit", "complete", "archive", "restore"])

    def test_automation_finish_pending_journeys_and_close_entries(self):
        c = self.campaign(trigger="event", trigger_event="started", event_frequency="each_event")
        c.action_schedule()
        self.env["oducustomer.event"].track(self.profile.external_id, "auto-1", "started")
        self._stop_automation(c, "finish")
        self.env["oducustomer.event"].track(self.profile.external_id, "auto-2", "started")
        self.assertEqual(c.state, "finishing")
        self.assertEqual(len(c.journey_ids), 1)
        self.assertFalse(self._automation_tick())
        (job,) = self.delivery.claim_batch()
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        self.delivery.finish(job["id"], job["claim"], "accepted")
        self.delivery.claim_batch()
        self.assertTrue(self._automation_tick())
        self.assertEqual(c.state, "stopped")
        self.assertEqual(c.journey_ids.state, "done")

    def test_automation_deadline_closes_admissions_before_tick(self):
        now = fields.Datetime.now()
        c = self.campaign(trigger="event", trigger_event="started", event_frequency="each_event",
                          stop_at=now + timedelta(hours=1))
        c.action_schedule()
        self.env["oducustomer.event"].track(self.profile.external_id, "auto-before", "started")
        with patch.object(fields.Datetime, "now", return_value=now + timedelta(hours=2)):
            self.env["oducustomer.event"].track(self.profile.external_id, "auto-after", "started")
            self.assertEqual(len(c.journey_ids), 1)
            with self.assertRaises(UserError):
                self._stop_automation(c, "finish", now + timedelta(hours=3))
            self.assertTrue(self._automation_tick())
            self.assertEqual(c.state, "finishing")

    def test_automation_stop_deadline_cancels_claim_before_tick(self):
        now = fields.Datetime.now()
        c = self.campaign(starts_at=now - timedelta(hours=1))
        c.action_schedule()
        (job,) = self.delivery.claim_batch()
        self._stop_automation(c, "finish", now + timedelta(hours=1))
        c.action_cancel_stop()
        self.assertFalse(c.stop_at)
        self._stop_automation(c, "exit", now + timedelta(hours=1))
        with patch.object(fields.Datetime, "now", return_value=now + timedelta(hours=2)):
            self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
            self.assertTrue(self._automation_tick())
            self.assertEqual(c.state, "stopping")
            self.assertTrue(self._automation_tick())
            self.assertTrue(self._automation_tick())
        self.assertEqual(c.journey_ids.exit_reason, "stopped")
        self.assertEqual(c.delivery_ids.state, "skipped")
        self.assertEqual(c.state, "stopped")

    def test_exact_click_rules_freeze_and_deadline(self):
        good = "https://shop.example.test/p?sku=A"
        other = "https://shop.example.test/p?sku=B"
        self.template.body = (
            '<p><a href="%s">See</a><a href="mailto:test@example.test">Email</a></p>'
            % good
        )
        variant = self.template.copy(
            dict(name="Variant", body='<p><a href="%s">Compare</a></p>' % other)
        )
        c = self.campaign(
            [
                dict(self.email(), alternate_id=variant.id),
                dict(kind="branch"),
                self.email(),
            ]
        )
        invite, branch, follow = c.step_ids
        branch.yes_id = follow
        branch.rule_ids = [
            Command.create(
                dict(
                    source="message",
                    message_id=invite.id,
                    metric="click",
                    click_destination=good,
                )
            )
        ]
        rule = branch.rule_ids
        self.assertEqual(set(rule.click_options), {good, other})
        rule.click_destination = "https://shop.example.test/missing"
        with self.assertRaises(ValidationError):
            c.action_schedule()
        rule.click_destination = good
        c.action_schedule()
        j = c.journey_ids
        frozen = c.revision[1]
        stamp = fields.Datetime.to_datetime("2026-01-02 09:00:00")

        def hit(journey, destination, first):
            delivery = self.env["oducustomer.delivery"].create(
                dict(
                    campaign_id=c.id,
                    profile_id=self.profile.id,
                    journey_id=journey.id,
                    step_sequence=1,
                    due=stamp,
                    state="accepted",
                    subject="QA",
                    body="<p>QA</p>",
                )
            )
            self.env["oducustomer.tracker"].create(
                dict(
                    delivery_id=delivery.id,
                    kind="click",
                    destination=destination,
                    hits=1,
                    first_at=first,
                )
            )

        hit(j, other, stamp)
        hit(self.env["oducustomer.journey"], good, stamp)
        self.assertFalse(j._matches_rules(frozen))
        hit(j, good, stamp + timedelta(seconds=1))
        self.assertFalse(j._matches_rules(frozen, stamp))
        self.assertTrue(j._matches_rules(frozen, stamp + timedelta(seconds=1)))
        copy = c.copy()
        self.assertEqual(copy.step_ids[1].rule_ids.click_destination, good)
        self.assertEqual(copy.step_ids[1].rule_ids.message_id, copy.step_ids[0])

    def test_collection_scope_preview_snapshot_and_bounds(self):
        marketer = (
            self.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="catalog-marketer",
                    name="Catalog publisher",
                    group_ids=[
                        Command.set(
                            [
                                self.env.ref("base.group_user").id,
                                self.env.ref("oducustomer.group_marketer").id,
                            ]
                        )
                    ],
                )
            )
        )
        catalog = (
            self.env["oducustomer.collection"]
            .with_user(marketer)
            .create(
                dict(
                    name="Accessories",
                    item_ids=[
                        Command.create(dict(name=n, category=k, sequence=i))
                        for i, k, n in [
                            (20, "camera", "Battery"),
                            (1, "audio", "Cable"),
                            (10, "camera", "Tripod"),
                        ]
                    ],
                )
            )
        )
        c = self.campaign(
            [
                dict(
                    kind="collection",
                    collection_id=catalog.id,
                    collection_filter="entry",
                    collection_match="family",
                    query_key="suggestion",
                    query_mode="rows",
                    query_limit=1,
                )
            ]
        )
        step = c.step_ids.with_user(marketer)
        self.env["oducustomer.event"].track(
            self.profile.external_id, "catalog-test", "purchase", {"family": "camera"}
        )
        ev = self.profile.event_ids[:1]
        cfg = step._query_config()
        rows, result = step._query_result(cfg, self.profile, ev)
        self.assertEqual([r["name"] for r in result], ["Tripod"])
        self.assertEqual(rows, result)
        self.assertEqual(
            step._query_attributes(cfg, rows, result)["suggestion_names"], "Tripod"
        )
        other_company = self.env["res.company"].create(
            {"name": "Private catalog company"}
        )
        private = self.env["oducustomer.collection"].create(
            dict(
                name="Private",
                company_id=other_company.id,
                item_ids=[Command.create(dict(name="Private item"))],
            )
        )
        with self.assertRaises(AccessError):
            step._query_result(dict(cfg, collection=private.id), self.profile, ev)
        self.assertFalse(
            self.env["oducustomer.collection.item"]
            .with_user(marketer)
            .search([("collection_id", "=", private.id)])
        )
        self.assertEqual(step._query_result(cfg, self.profile)[1], [])
        foreign = self.profile.copy(
            dict(
                email="other@example.test",
                external_id="catalog-other",
                segment_ids=[Command.clear()],
            )
        )
        self.assertEqual(step._query_result(cfg, foreign, ev)[1], [])
        step.query_limit = 51
        with self.assertRaises(ValidationError):
            step._query_config()
        step.write(
            dict(
                query_mode="first",
                collection_filter="profile",
                collection_match="family",
            )
        )
        self.profile.attributes = {"family": "camera"}
        preview = (
            self.env["oducustomer.query.preview"]
            .with_user(marketer)
            .new(dict(step_id=step.id, profile_id=self.profile.id))
        )
        self.assertIn("Tripod", preview.result)
        self.assertNotIn("suggestion", self.profile.attributes)
        c.with_user(marketer).action_schedule()
        self.delivery.claim_batch()
        self.assertEqual(c.journey_ids.attributes["suggestion"], "Tripod")
        self.assertEqual(
            self.profile.attributes, {"family": "camera", "suggestion": "Tripod"}
        )
        catalog.item_ids.filtered(lambda r: r.name == "Tripod").name = "Updated"
        self.assertEqual(c.journey_ids.attributes["suggestion"], "Tripod")
        catalog.active = False
        self.assertEqual(
            step._query_result(c.revision[0]["query"], self.profile), ([], None)
        )
        marketer.active = False
        with self.assertRaises(AccessError):
            c.step_ids._query_result(c.revision[0]["query"], self.profile)

    def test_send_time_history_and_replay(self):
        campaign = self.campaign()
        self.profile.attributes = {"timezone": "Asia/Kolkata"}
        def message():
            return self.env["oducustomer.delivery"].create(dict(
                campaign_id=campaign.id, profile_id=self.profile.id, subject="History", body="<p>QA</p>",
                due="2026-01-01 00:00:00", state="accepted"))
        def hit(delivery, date, kind="click"):
            return self.env["oducustomer.tracker"].create(dict(
                delivery_id=delivery.id, kind=kind, first_at=date, last_at=date, hits=10))
        first = message()
        hit(first, "2026-01-10 02:50:00")
        hit(first, "2026-01-10 18:50:00")
        hit(message(), "2026-01-12 02:40:00")
        hit(message(), "2026-01-13 18:00:00", "open")
        self.delivery.refresh_workflow_summary()
        arrival = fields.Datetime.to_datetime("2026-02-01 01:45:17")
        plan = self.profile._send_time(15, arrival)
        self.assertEqual((plan["send_time_source"], plan["send_time_count"]), ("fallback", 2))
        hit(message(), "2026-01-14 08:02:00")
        self.delivery.refresh_workflow_summary()
        plan = self.profile._send_time(15, arrival)
        self.assertEqual((plan["send_time_source"], plan["send_time_count"], plan["send_time_hour"]), ("clicks", 3, 8))
        self.assertEqual(str(plan["due"]), "2026-02-01 02:30:00")
        self.assertEqual(self.delivery._refresh_click_times(), 0)
        # A late export containing an earlier click corrects the vote of that email.
        hit(first, "2026-01-09 08:40:00")
        self.delivery.refresh_workflow_summary()
        self.assertEqual(self.profile._send_time(15, arrival)["send_time_hour"], 13)
        self.profile.attributes = {"timezone": "Invalid/Zone"}
        plan = self.profile._send_time(15, arrival)
        self.assertEqual((plan["send_time_zone"], plan["send_time_hour"]), ("UTC", 8))

    def test_send_time_window_dst_and_publication(self):
        from datetime import datetime
        windows = dict(days=[0], start=9*60, end=17*60, zone="UTC")
        self.profile.attributes = {"timezone": "America/New_York"}
        self.assertEqual(self.profile._send_time(2, datetime(2026, 3, 8, 6, 59))["due"], datetime(2026, 3, 9, 6))
        self.assertEqual(self.profile._send_time(1, datetime(2026, 11, 1, 6, 40))["due"], datetime(2026, 11, 1, 6, 40))
        self.profile.attributes = {}
        self.assertEqual(self.profile._send_time(19, datetime(2026, 12, 7, 10), windows)["due"], datetime(2026, 12, 14, 9))
        self.assertNotIn("fallback_send_hour", self.campaign().step_ids._publish(1))
        step = self.campaign([dict(self.email(), recommended_send_time=True, fallback_send_hour=0)]).step_ids
        self.assertEqual(step._publish(1)["fallback_send_hour"], 0)
        step.send_mode = "draft"
        self.assertNotIn("fallback_send_hour", step._publish(1))
        gate = self.campaign([dict(kind="window", window_start="09:00", window_end="17:00", window_zone="UTC"),
                              dict(self.email(), recommended_send_time=True, fallback_send_hour=20)])
        gate.action_schedule()
        arrival = datetime(2026, 12, 8, 11)
        journey = gate.journey_ids
        journey.due = arrival
        journey._advance(arrival)
        delivery = self.env["oducustomer.delivery"].search([("journey_id", "=", journey.id)])
        self.assertEqual(delivery.due, datetime(2026, 12, 9, 9))
        self.assertEqual(delivery.send_time_source, "fallback")
        email_step = gate.step_ids[1]
        wizard = self.env["oducustomer.send.time.preview"].with_context(
            **email_step.action_preview_send_time()["context"]).new(dict(
                step_id=email_step.id, profile_id=self.profile.id, arrival=arrival,
                window_id=gate.step_ids[0].id))
        self.assertEqual(wizard.local_due, "2026-12-09 09:00 +0000")
        with self.assertRaises(AccessError):
            self.delivery.with_user(self.env.ref("base.public_user")).refresh_workflow_summary()

    def test_query_objects_records_preview_scope_and_missing(self):
        marketer = self.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="object-query-marketer", name="Objects QA",
            group_ids=[Command.set([self.env.ref("base.group_user").id,
                                    self.env.ref("oducustomer.group_marketer").id])]))
        name = self.env.ref("oducustomer.query_event_name")
        date = self.env.ref("oducustomer.query_event_date")
        event_id = self.env.ref("oducustomer.query_event_external_id")
        campaign = self.campaign([dict(kind="query", query_key="matches", query_mode="rows",
                                      query_field_ids=[Command.set((name | date | event_id).ids)],
                                      query_event="order", query_limit=2)])
        step = campaign.step_ids.with_user(marketer)
        events = self.env["oducustomer.event"]
        for n in range(3):
            events.track(self.profile.external_id, f"query-event-{n}", "order")
        other = self.profile.copy(dict(external_id="other-query", email="other@example.test", segment_ids=[Command.clear()]))
        events.track(other.external_id, "foreign-query-event", "order")
        events.track(self.profile.external_id, "ignored-query-event", "different")
        def result():
            return step._query_result(step._query_config(), self.profile)[1]
        rows = result()
        self.assertEqual([r["external_id"] for r in rows], ["query-event-2", "query-event-1"])
        self.assertIsInstance(rows[0]["create_date"], str)
        step.query_order = "oldest"
        self.assertEqual(result()[0]["external_id"], "query-event-0")
        step.query_order = "sample"
        self.assertEqual(result(), result())
        self.assertEqual(len(result()), 2)
        step.query_mode = "first"
        with self.assertRaises(ValidationError):
            step._query_config()
        step.query_field_ids = [Command.set(event_id.ids)]
        step.query_order = "newest"
        campaign.with_user(marketer).action_schedule()
        self.assertFalse(self.delivery.claim_batch())
        j = campaign.journey_ids
        self.assertEqual(j.attributes["matches"], "query-event-2")
        self.assertEqual(j.visit_ids.outcome, "query_found")
        preview = self.env["oducustomer.query.preview"].with_user(marketer).new(
            dict(profile_id=other.id, step_id=step.id))
        self.assertIn("foreign-query-event", preview.result)
        self.assertNotIn("foreign-query-event", str(j.attributes))
        missing = dict(campaign.revision[0]["query"], event="absent")
        self.assertEqual(j._run_query(missing, 1), "query_empty")
        self.assertIsNone(j.attributes["matches"])
        self.assertEqual(step._query_result(dict(missing, mode="rows"), self.profile)[1], [])
        marketer.active = False
        self.assertEqual(j._run_query(missing, 1), "query_denied")
        self.assertEqual((j.state, j.exit_reason), ("exit", "query_access"))

    def test_email_conversion_attribution_and_cutoff(self):
        campaign = self.campaign([dict(self.email(), conversion_event="purchase")] * 2)
        campaign.action_schedule()
        other = self.campaign([dict(self.email(), conversion_event="purchase")])
        other.action_schedule()
        start = fields.Datetime.now() - timedelta(days=2)

        def delivery(c, number, minutes, duration, state="accepted", goal="purchase"):
            stamp = start + timedelta(minutes=minutes)
            return self.env["oducustomer.delivery"].create(dict(
                campaign_id=c.id, profile_id=self.profile.id, journey_id=c.journey_ids.id,
                step_sequence=number, subject="QA", body="<p>QA</p>", state=state,
                due=stamp, finished_at=stamp, conversion_event=goal, conversion_minutes=duration))

        earlier = delivery(campaign, 1, 0, 60)
        later = delivery(campaign, 2, 5, 5)
        separate = delivery(other, 1, 0, 60)
        delivery(campaign, 1, 5, 60, state="failed")
        delivery(campaign, 1, 5, 60, goal="renewal")
        # Same acceptance timestamp and campaign: higher delivery id wins.
        tied = delivery(campaign, 2, 5, 5)
        events = self.env["oducustomer.event"]
        def purchase(key, minute):
            events._track_received(self.profile.external_id, key, "purchase", {}, start + timedelta(minutes=minute))
        purchase("before", -1)
        purchase("beyond", 61)
        conversions = self.env["oducustomer.email.conversion"]
        domain = [("delivery_id", "in", (earlier | later | separate | tied).ids)]
        self.assertFalse(conversions.search(domain))
        purchase("at-upper-bound", 10)
        purchase("at-upper-bound", 10)
        self.assertEqual(conversions.search(domain).delivery_id, tied | separate)
        # When the newer window expires, the earlier eligible message can receive credit.
        purchase("at-long-upper-bound", 60)
        self.assertEqual(conversions.search(domain).delivery_id, earlier | tied | separate)
        # Late arrival uses the original ingress timestamp, not processing time.
        purchase("at-lower-bound", 0)
        self.assertEqual(conversions.search_count([("delivery_id", "=", earlier.id), ("converted_at", "=", start)]), 1)
        rule = dict(rules=[dict(id=1, group=1, source="message", metric="converted", position=2, negate=False)], match="all")
        self.assertFalse(campaign.journey_ids._matches_rules(rule, start + timedelta(minutes=9)))
        self.assertTrue(campaign.journey_ids._matches_rules(rule, start + timedelta(minutes=10)))
        nodes = self.refreshed_graph(campaign)["nodes"]
        self.assertEqual([n["email_stats"]["converted"] for n in nodes], [1, 1])
        self.assertEqual(nodes[1]["email_stats"]["accepted"], 1)

    def test_email_conversion_publication_and_delivery_snapshot(self):
        c = self.campaign([self.email(), dict(kind="branch"), self.email()])
        message, branch, reply = c.step_ids
        branch.yes_id = reply
        branch.rule_ids = [Command.create(dict(source="message", message_id=message.id, metric="converted"))]
        with self.assertRaises(ValidationError):
            c.action_schedule()
        message.write(dict(conversion_event=" purchase ", conversion_unit="hours", conversion_window=0))
        with self.assertRaises(ValidationError):
            c.action_schedule()
        message.conversion_window = 2
        c.track_engagement = False
        c.action_schedule()
        self.assertEqual(c.revision[0]["conversion"], {"event": "purchase", "minutes": 120})
        self.assertNotIn("conversion", c.revision[2])
        self.delivery.claim_batch()
        self.assertEqual((c.delivery_ids.conversion_event, c.delivery_ids.conversion_minutes), ("purchase", 120))
        self.assertFalse(c.journey_ids._matches_rules(c.revision[1]))

    def test_collection_result_routes_and_distinct_counts(self):
        publisher = self.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="collection-route-publisher", name="Collection publisher",
            group_ids=[Command.set([self.env.ref("base.group_user").id,
                                    self.env.ref("oducustomer.group_marketer").id])]))
        catalog = self.env["oducustomer.collection"].create(dict(
            name="Accessories", item_ids=[Command.create(dict(name="Tripod", category="camera"))]))
        query = dict(kind="collection", collection_id=catalog.id, collection_filter="entry",
                     collection_match="family", query_mode="first", collection_column="description",
                     query_key="recommendation", query_branch=True)
        campaign = self.campaign([query, dict(self.email(), finish_here=True), self.email()],
                                 trigger="event", trigger_event="purchase", event_frequency="each_event")
        step, found, empty = campaign.step_ids
        step.write(dict(yes_id=found.id, no_id=empty.id))
        duplicate = campaign.copy()
        q, yes, no = duplicate.step_ids
        self.assertEqual(q._outputs(yes), [("query_found", yes), ("query_empty", no)])
        campaign.with_user(publisher).action_schedule()
        for number, family in enumerate(("camera", "camera", "audio", "camera")):
            self.env["oducustomer.event"].track(self.profile.external_id, f"cb-{number}", "purchase", {"family": family})
            journey = campaign.journey_ids.filtered(lambda j: j.entry_event_id.external_id == f"cb-{number}")
            if number == 3:
                publisher.active = False
            journey._advance(fields.Datetime.now())
            visit = journey.visit_ids.filtered(lambda v: v.position == 1)
            if number == 3:
                self.assertEqual((journey.exit_reason, visit.branch_port), ("query_access", False))
            else:
                port, destination = ("query_found", 2) if family == "camera" else ("query_empty", 3)
                # The matched row's optional description is empty in this catalog.
                self.assertIsNone(journey.attributes["recommendation"])
                self.assertEqual((visit.branch_port, visit.destination), (port, destination))
        node = self.refreshed_graph(campaign)["nodes"][0]
        self.assertEqual(node["passed_counts"], {"query_found": 1, "query_empty": 1})
        self.assertEqual(node["passed_contacts"], 1)
        rows = self.env["oducustomer.branch.contact"].search([("campaign_id", "=", campaign.id)])
        self.assertEqual({r.branch_port: r.passages for r in rows}, {"query_found": 2, "query_empty": 1})

    def test_query_branches_route_and_count_only_executed_results(self):
        publisher = self.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="query-path-publisher", name="Query path publisher", group_ids=[Command.set([
                self.env.ref("base.group_user").id, self.env.ref("oducustomer.group_marketer").id,
            ])]))
        field = self.env.ref("oducustomer.query_event_name")
        query = dict(kind="query", query_key="matched", query_branch=True, query_event="receipt",
                     condition_event="eligible", query_field_ids=[Command.set(field.ids)])
        campaign = self.campaign([query, dict(self.email(), finish_here=True),
                                  dict(kind="send_event", emitted_name="missing")])
        step, found, empty = campaign.step_ids
        step.write({"yes_id": found.id, "no_id": empty.id})
        copied = campaign.copy()
        q, yes, no = copied.step_ids
        self.assertEqual(q._outputs(yes), [("query_found", yes), ("query_empty", no)])
        other, skipped = self.env["oducustomer.profile"].create([
            dict(name=key, external_id=key, email=key + "@example.test", subscribed=True)
            for key in ("without-order", "skipped-query")])
        self.segment.write({"profile_ids": [Command.link(other.id), Command.link(skipped.id)]})
        for person in (self.profile, other):
            self.env["oducustomer.event"].track(person.external_id, person.external_id + "-ok", "eligible")
        self.env["oducustomer.event"].track(self.profile.external_id, "existing-receipt", "receipt")
        campaign.with_user(publisher).action_schedule()
        jobs = self.delivery.claim_batch()
        self.assertEqual([job["email"] for job in jobs], [self.profile.email])
        visits = campaign.journey_ids.visit_ids.filtered(lambda v: v.position == 1)
        self.assertEqual({v.journey_id.profile_id.id: (v.outcome, v.branch_port, v.destination) for v in visits},
                         {self.profile.id: ("query_found", "query_found", 2),
                          other.id: ("query_empty", "query_empty", 3), skipped.id: ("skipped", False, 0)})
        node = self.refreshed_graph(campaign)["nodes"][0]
        self.assertEqual(node["passed_counts"], {"query_found": 1, "query_empty": 1})
        self.assertEqual(node["passed_contacts"], 2)

    def test_sale_query_matches_original_event_order_number(self):
        if "sale.order" not in self.env:
            self.skipTest("Sales order integration requires the optional sale module")
        seller = self.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="purchase-query", name="Purchase QA", group_ids=[Command.set([
                self.env.ref("base.group_user").id, self.env.ref("oducustomer.group_marketer").id,
                self.env.ref("sales_team.group_sale_salesman").id,
            ])]))
        partner, other = self.env["res.partner"].create([{"name": "Buyer"}, {"name": "Other buyer"}])
        self.profile.partner_id = partner
        orders = self.env["sale.order"]
        def order(name, buyer=partner, state="sale"):
            return orders.create(dict(name=name, partner_id=buyer.id, user_id=seller.id, state=state))
        first = order("SO-001")
        later = order("SO-002")
        order("FOREIGN", other)
        order("QUOTE", state="draft")
        campaign = self.campaign([dict(kind="query", query_source="sale",
            query_sale_number_key="purchase_ref", query_key="matched",
            query_field_ids=[Command.set(self.env.ref("oducustomer.query_sale_ref").ids)])],
            trigger="event", trigger_event="purchase", event_frequency="each_event")
        campaign.with_user(seller).action_schedule()
        query = campaign.revision[0]["query"]
        step = campaign.step_ids.with_user(seller)
        for i, (number, expected) in enumerate([(later.name, later.name), (first.name, first.name),
                ("FOREIGN", None), ("QUOTE", None), ("SO-%", None), ("so-001", None),
                (None, None), (True, None), ([], None)]):
            self.env["oducustomer.event"].track(self.profile.external_id, f"purchase-{i}", "purchase",
                                                {"purchase_ref": number})
            journey = campaign.journey_ids.filtered(lambda j: j.entry_event_id.external_id == f"purchase-{i}")
            self.assertEqual(journey._run_query(query, 1), "query_found" if expected else "query_empty")
            self.assertEqual(journey.attributes["matched"], expected)
            preview = self.env["oducustomer.query.preview"].with_user(seller).new(dict(
                step_id=step.id, profile_id=self.profile.id, entry_event_id=journey.entry_event_id.id))
            self.assertEqual(json.loads(preview.result)["matched"], expected)
        order(first.name)
        event = campaign.journey_ids.filtered(lambda j: j.entry_event_id.external_id == "purchase-1").entry_event_id
        options = self.env["oducustomer.event"].with_user(seller).with_context(query_order_event=True)
        self.assertEqual(options.search([("profile_id", "=", self.profile.id),
                                         ("display_name", "ilike", event.external_id)]).ids, event.ids)
        self.assertEqual(step._query_result(query, self.profile, event), ([], None))
        self.assertEqual(step._query_result(dict(query, mode="rows"), self.profile), ([], []))

    def test_query_objects_relationship_and_publication_guards(self):
        marketer = self.env.ref("base.user_admin")
        # A fresh database does not grant the administrator the marketing group.
        marketer.group_ids = [Command.link(self.env.ref("oducustomer.group_marketer").id)]
        step = self.campaign([dict(kind="query", query_source="partner", query_key="city",
                                   query_field_ids=[Command.set(self.env.ref("oducustomer.query_partner_city").ids)])]).step_ids.with_user(marketer)
        config = step._query_config()
        self.assertIsNone(step._query_result(config, self.profile)[1])
        self.profile.partner_id = self.env["res.partner"].create(dict(name="Query customer", city="Warsaw"))
        self.assertEqual(step._query_result(config, self.profile)[1], "Warsaw")
        step.query_field_ids = [Command.set(self.env.ref("oducustomer.query_event_name").ids)]
        with self.assertRaises(ValidationError):
            step._query_config()
        step.query_field_ids = [Command.set(self.env.ref("oducustomer.query_partner_city").ids)]
        step.write(dict(query_mode="rows", query_limit=51))
        with self.assertRaises(ValidationError):
            step._query_config()
        campaign = self.env["oducustomer.campaign"].with_context(
            default_state="running", default_revision=[{"kind": "query"}]).create(
                dict(name="New draft", segment_id=self.segment.id))
        self.assertEqual(campaign.state, "draft")
        self.assertFalse(campaign.revision)

    def test_workflow_summary_reads_saved_email_statistics(self):
        campaign = self.campaign()
        campaign.action_schedule()
        self.assertEqual(len(self.delivery.claim_batch()), 1)
        self.assertFalse(campaign.workflow_graph()["refreshed_at"])
        self.assertIsNone(campaign.workflow_graph()["nodes"][0]["waiting_count"])
        summary = self.env["oducustomer.workflow.summary"].search(
            [("campaign_id", "=", campaign.id)]
        )
        self.assertEqual(len(summary), 1)

        def drain():
            while self.delivery.refresh_workflow_summary() == 0:
                pass

        drain()
        self.assertTrue(campaign.workflow_graph()["refreshed_at"])
        self.assertEqual(campaign.workflow_graph()["nodes"][0]["email_stats"], {})
        delivery = campaign.delivery_ids
        delivery.state = "accepted"
        delivery.tracker_ids.filtered(lambda t: t.kind == "open").hits = 2
        drain()
        self.assertEqual(campaign.workflow_graph()["nodes"][0]["email_stats"], {})
        summary.refreshed_at = fields.Datetime.now() - timedelta(minutes=2)
        drain()
        self.assertEqual(
            campaign.workflow_graph()["nodes"][0]["email_stats"],
            dict(accepted=1, open=1, click=0),
        )

    def test_workflow_summary_delivery_outcomes(self):
        campaign = self.campaign([self.email(), self.email()])
        campaign.action_schedule()
        self.assertEqual(len(self.delivery.claim_batch()), 1)
        original = campaign.delivery_ids
        # The same contact may return, and multiple tracker hits on an
        # unconfirmed message must never count as engagement.
        original.tracker_ids.filtered(lambda t: t.kind == "open").hits = 2
        original.state = "unknown"
        base = dict(
            campaign_id=campaign.id,
            profile_id=self.profile.id,
            journey_id=original.journey_id.id,
            subject="QA",
            body="<p>QA</p>",
            step_sequence=1,
            due=original.due,
        )
        self.env["oducustomer.delivery"].create(
            [
                dict(base, state="skipped"),
                dict(base, state="skipped"),
                dict(base, state="failed"),
                dict(base, state="failed", step_sequence=2),
                dict(base, state="accepted", journey_id=False),
            ]
        )
        first, second = self.refreshed_graph(campaign)["nodes"]
        self.assertEqual(first["email_stats"], dict(skipped=1, failed=1, unknown=1))
        self.assertEqual(second["email_stats"], dict(failed=1))
        original.state = "accepted"
        self.assertEqual(
            campaign.workflow_graph()["nodes"][0]["email_stats"], first["email_stats"]
        )
        stats = self.refreshed_graph(campaign)["nodes"][0]["email_stats"]
        self.assertEqual(stats, dict(skipped=1, failed=1, accepted=1, open=1, click=0))

    def test_attribute_date_publication_and_start(self):
        campaign = self.campaign(trigger="date", date_relation="before", date_days=3)
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        campaign.write(dict(date_attribute="renewal", date_days=0))
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        now = fields.Datetime.now()
        campaign.write(
            dict(date_days=3, date_zone="UTC", starts_at=now + timedelta(days=1))
        )
        self.profile.attributes = {
            "renewal": (now.date() + timedelta(days=3)).isoformat()
        }
        campaign.action_schedule()
        self.delivery._admission_tick()
        self.assertFalse(campaign.journey_ids)
        with self.assertRaises(UserError):
            campaign.date_days = 4
        copy = campaign.copy()
        self.assertEqual(
            (copy.date_attribute, copy.date_days, copy.date_zone), ("renewal", 3, "UTC")
        )

    def test_attribute_date_pages_and_calendar_boundaries(self):
        from unittest.mock import patch
        from .. import admission

        # On the DST transition, 04:30 UTC is still Saturday in New York.
        now = fields.Datetime.to_datetime("2026-03-08 04:30:00")
        topic = self.env["oducustomer.topic"].create({"name": "Date reminders"})
        campaign = self.campaign(
            trigger="date",
            date_attribute="renewal",
            date_days=3,
            date_relation="before",
            date_zone="America/New_York",
            starts_at=now,
            topic_id=topic.id,
        )

        def profile(label, value, **values):
            return self.env["oducustomer.profile"].create(
                dict(
                    name=label,
                    external_id="date-test-" + label,
                    email=label + "@example.test",
                    subscribed=True,
                    segment_ids=[Command.link(self.segment.id)],
                    topic_ids=[Command.link(topic.id)],
                    attributes={"renewal": value},
                )
                | values
            )

        a = profile("first", "2026-03-10")
        b = profile("second", "2026-03-10")
        tomorrow = profile("tomorrow", "2026-03-11")
        edited = profile("edited", None)
        profile("array", ["2026-03-10"])
        profile("invalid", "2026-02-31")
        profile("timestamp", "2026-03-10T00:00:00Z")
        profile("no-consent", "2026-03-10", subscribed=False)
        profile("no-topic", "2026-03-10", topic_ids=[])
        profile("outside", "2026-03-10", segment_ids=[])
        campaign.action_schedule()
        self.assertFalse(campaign.journey_ids)
        with patch.object(admission, "PAGE", 1):
            campaign._enroll_date_page(now)
            self.assertEqual(campaign.journey_ids.profile_id, a)
            self.assertEqual(campaign.scan_after, a.id)
            campaign._enroll_date_page(now)
        self.assertEqual(campaign.journey_ids.profile_id, a | b)
        edited.attributes = {"renewal": "2026-03-10"}
        campaign._enroll_date_page(now)
        campaign._enroll_date_page(now)
        self.assertEqual(
            set(campaign.journey_ids.profile_id.ids), {a.id, b.id, edited.id}
        )
        campaign._enroll_date_page(now + timedelta(minutes=30))
        self.assertEqual(
            set(campaign.journey_ids.profile_id.ids),
            {a.id, b.id, edited.id, tomorrow.id},
        )
        for relation, instant in [
            ("after", "2026-03-13 12:00:00"),
            ("on", "2026-03-10 12:00:00"),
        ]:
            other = campaign.copy(dict(date_relation=relation))
            other.action_schedule()
            other._enroll_date_page(fields.Datetime.to_datetime(instant))
            self.assertEqual(
                set(other.journey_ids.profile_id.ids), {a.id, b.id, edited.id}
            )

    def test_date_reentry_is_keyed_by_the_attribute_date(self):
        from odoo.tools import SQL

        now = fields.Datetime.to_datetime("2026-12-08 10:00:00")
        campaign = self.campaign(
            trigger="date",
            date_attribute="renewal",
            date_days=3,
            date_relation="before",
            date_zone="UTC",
            starts_at=now,
        )
        recurring = campaign.copy(dict(date_frequency="each_date"))
        self.assertEqual(campaign.date_frequency, "once")
        campaign.action_schedule()
        recurring.action_schedule()

        def scan(day, value):
            self.profile.attributes = {"renewal": value}
            for c in campaign | recurring:
                c._enroll_date_page(day)

        scan(now, "2026-12-11")
        scan(now + timedelta(days=31), "2027-01-11")
        scan(now, "2026-12-11")
        self.profile.subscribed = False
        scan(now + timedelta(days=32), "2027-01-12")
        self.assertEqual(len(campaign.journey_ids), 1)
        self.assertFalse(campaign.journey_ids.entry_date)
        self.assertEqual(
            sorted(recurring.journey_ids.mapped("entry_date")),
            [fields.Date.to_date("2026-12-11"), fields.Date.to_date("2027-01-11")],
        )
        # An insert retry with an already-selected page also hits the database key.
        members = SQL("SELECT %s::integer AS id", self.profile.id)
        self.assertEqual(
            recurring._insert_members(members, now, entry_date="2027-01-11"), 0
        )
        self.assertEqual(campaign._insert_members(members, now), 0)
        self.assertEqual(recurring.copy().date_frequency, "each_date")

    def test_waiting_counts_follow_contacts_across_steps(self):
        c = self.campaign(
            [
                dict(kind="wait", min_minutes=10, max_minutes=10),
                dict(
                    kind="until",
                    timeout_minutes=20,
                    rule_ids=[Command.create(dict(source="event", key="continue"))],
                ),
                dict(self.email(), send_mode="draft"),
            ]
        )
        c.step_ids[1].yes_id = c.step_ids[2]
        c.action_schedule()
        self.delivery.claim_batch()
        j = c.journey_ids
        req = self.env["oducustomer.send.request"].create(
            dict(campaign_id=c.id, request_key="repeat")
        )
        repeat = self.env["oducustomer.journey"].create(
            dict(
                campaign_id=c.id,
                profile_id=self.profile.id,
                request_id=req.id,
                due=fields.Datetime.now(),
                state="waiting",
            )
        )
        repeat._advance(repeat.due)

        def counts():
            return [n["waiting_count"] for n in self.refreshed_graph(c)["nodes"]]

        contacts = self.env["oducustomer.waiting.contact"]
        rows = contacts.search([("campaign_id", "=", c.id)])
        self.assertEqual(counts(), [1, 0, 0])
        self.assertEqual((rows.profile_id, rows.enrollments), (self.profile, 2))
        self.assertEqual(rows.action_open_contact()["res_id"], self.profile.id)
        j._advance(j.due)
        self.assertEqual(counts(), [1, 1, 0])
        self.assertEqual(self.refreshed_graph(c)["nodes"][1]["passed_contacts"], 0)
        self.assertEqual(self.refreshed_graph(c)["nodes"][1]["passed_counts"], {})
        self.env.invalidate_all()
        row = contacts.search([("campaign_id", "=", c.id), ("step_number", "=", 2)])
        self.assertEqual((row.next_check, row.deadline), (j.due, j.wait_deadline))
        j._advance(j.wait_deadline)
        self.assertEqual(counts(), [1, 0, 0])
        self.env["oducustomer.event"].create(
            dict(
                name="continue",
                external_id="count-continue",
                profile_id=self.profile.id,
            )
        )
        repeat._advance(repeat.due)
        self.assertEqual(repeat.state, "draft")
        self.assertEqual(counts(), [0, 0, 1])
        self.assertEqual(
            self.refreshed_graph(c)["nodes"][1]["passed_counts"],
            {"matched": 1, "timeout": 1},
        )
        for port in ("matched", "timeout"):
            row = self.env["oducustomer.branch.contact"].search(
                [
                    ("campaign_id", "=", c.id),
                    ("step_number", "=", 2),
                    ("branch_port", "=", port),
                ]
            )
            self.assertEqual((row.profile_id, row.passages), (self.profile, 1))
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_marketer").id)
        ]
        c.delivery_ids.with_user(self.user).action_skip_email()
        self.assertEqual(counts(), [0, 0, 0])

    def test_delay_followed_by_closed_window_keeps_distinct_counts(self):
        c = self.campaign(
            [
                dict(kind="wait", min_minutes=5, max_minutes=5),
                dict(
                    kind="window",
                    window_zone="UTC",
                    window_start="09:00",
                    window_end="17:00",
                ),
                dict(kind="send_event", emitted_name="window-opened"),
            ],
            trigger="api",
        )
        c.action_schedule()
        start = fields.Datetime.to_datetime("2026-12-07 08:00:00")
        j = self.env["oducustomer.journey"].create(
            dict(
                campaign_id=c.id, profile_id=self.profile.id, state="waiting", due=start
            )
        )

        def counts():
            return [n["waiting_count"] for n in self.refreshed_graph(c)["nodes"]]

        self.assertEqual(counts(), [0, 0, 0])
        j._advance(start)
        self.assertEqual(counts(), [1, 0, 0])
        j._advance(j.due)
        self.assertEqual(counts(), [0, 1, 0])
        self.assertEqual(j.due, start + timedelta(hours=1))
        j._advance(j.due)
        self.assertEqual(counts(), [0, 0, 0])
        with self.assertRaises(AccessError):
            self.env["oducustomer.waiting.contact"].with_user(self.user).search([])

    def test_service_preference_commit_precedes_smtp(self):
        topic = self.env["oducustomer.topic"].create({"name": "Updates"})
        c = self.campaign()
        c.action_schedule()
        (job,) = self.delivery.claim_batch()
        token = self.profile.preference_token
        self.assertEqual(
            job["preferences"],
            "https://tracking.example.test/oducustomer/preferences/" + token,
        )
        with self.assertRaises(AccessError):
            self.delivery.with_user(self.env.ref("base.public_user")).preference_states(
                [token]
            )
        state = self.delivery.preference_states([token])[token]
        result = self.delivery.save_preferences(
            token, state["version"], False, [topic.id]
        )
        self.assertEqual(result["status"], "saved")
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
        self.assertEqual(
            self.delivery.save_preferences(token, state["version"], True, [])["status"],
            "conflict",
        )
        self.assertEqual(
            self.delivery.save_preferences(token, result["state"]["version"], True, [])[
                "status"
            ],
            "saved",
        )
        self.assertTrue(self.profile.subscribed)

    def test_trigger_filter_admission_and_replay(self):
        from odoo.exceptions import UserError

        def rule(key, group=1, **values):
            return Command.create(
                dict(source="entry", key=key, group_no=group, **values)
            )

        campaign = self.campaign(
            trigger="event",
            trigger_event="paid",
            entry_rule_ids=[
                rule("tier", value="pro"),
                rule("reference", comparison="exists"),
                rule("channel", group=2, comparison="contains", value="partner"),
            ],
        )
        unfiltered = self.campaign(trigger="event", trigger_event="paid")
        campaign.action_schedule()
        unfiltered.action_schedule()
        for row in campaign.entry_rule_ids:
            with self.assertRaises(UserError):
                row.value = "changed"
        copy = campaign.copy()
        self.assertFalse(copy.published_entry_filter)
        self.assertEqual(len(copy.entry_rule_ids), 3)
        copy.entry_rule_ids[0].value = "different"
        events = self.env["oducustomer.event"]

        def pay(key, payload):
            return events.track(self.profile.external_id, key, "paid", payload)

        pay("ignored", {"tier": "pro", "reference": None})
        self.assertFalse(campaign.journey_ids)
        self.assertEqual(unfiltered.journey_ids.entry_event_id.external_id, "ignored")
        self.assertIn("ignored", self.profile.event_ids.mapped("external_id"))
        pay("qualifies", {"tier": "pro", "reference": 0})
        pay("qualifies", {"tier": "pro", "reference": 0})
        pay("qualifies-later", {"channel": "our-partner"})
        self.assertEqual(campaign.journey_ids.entry_event_id.external_id, "qualifies")
        self.assertEqual(len(campaign.journey_ids), 1)

    def test_journey_email_claim_is_scoped_to_the_current_enrollment(self):
        self.template.write(dict(
            subject="Order {{journey.total}}",
            body="<p>{{journey.flag}} {{journey.empty}} {{journey.rows}} {{journey.note}}</p>",
        ))
        self.profile.attributes = {"note": "from earlier step", "total": "wrong source"}
        write_note = dict(kind="set_attributes", assignment_ids=[Command.create(
            dict(key="note", source="profile", value="note"))])
        c = self.campaign([write_note, self.email()], trigger="api")
        c.action_schedule()
        self.user.group_ids = [Command.link(self.env.ref("oducustomer.group_api_sender").id)]
        sender = self.env["oducustomer.send.request"].with_user(self.user)
        for key, amount in [("order-A", 125.75), ("order-B", 0)]:
            sender.send(c.id, key, self.profile.external_id, attributes={
                "total": amount, "flag": False, "empty": None, "rows": [1, 2],
                "note": "old value", "private": "omit",
            })
        jobs = self.delivery.claim_batch()
        self.assertEqual(len(jobs), 2)
        for job in jobs:
            journey = c.delivery_ids.browse(job["id"]).journey_id
            self.assertEqual(job["journey_values"], {
                "total": str(journey.request_id.attributes["total"]),
                "flag": "false", "note": "from earlier step",
            })
            self.assertNotIn("event_values", job)

    def test_per_event_orders_and_cycle_protection(self):
        def emit(name):
            return dict(kind="send_event", emitted_name=name)

        self.template.subject = "Order {{event.order_number}}"
        a = self.campaign(
            [self.email(), emit("handoff")],
            trigger="event",
            trigger_event="order",
            event_frequency="each_event",
            entry_rule_ids=[
                Command.create(dict(source="entry", key="status", value="paid"))
            ],
        )
        b = self.campaign(
            [emit("order")],
            trigger="event",
            trigger_event="handoff",
            event_frequency="each_event",
        )
        b.step_ids.event_data_mode = "json"
        b.step_ids.event_json = '{"status":"paid"}'
        a.action_schedule()
        b.action_schedule()
        events = self.env["oducustomer.event"]
        for key in ("first", "second", "first", "excluded"):
            events.track(
                self.profile.external_id,
                key,
                "order",
                dict(
                    status="other" if key == "excluded" else "paid",
                    order_number=key,
                    private_value="unused",
                ),
            )
        self.assertEqual(
            set(a.journey_ids.mapped("entry_event_ref")), {"first", "second"}
        )
        jobs = self.delivery.claim_batch()
        self.assertEqual(
            sorted(
                (job["event_values"] for job in jobs), key=lambda v: v["order_number"]
            ),
            [{"order_number": "first"}, {"order_number": "second"}],
        )
        for job in jobs:
            self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
            self.delivery.finish(job["id"], job["claim"], "accepted")
        for _ in range(4):
            self.delivery.claim_batch()
        self.assertEqual(len(b.journey_ids), 2)
        self.assertEqual(len(a.journey_ids), 2)
        self.assertEqual(len(a.delivery_ids), 2)
        self.assertEqual(len(b.journey_ids.visit_ids.emitted_event_id), 2)
        # Replaying admission itself, independently of event intake, stays idempotent.
        self.assertEqual(
            a._enroll(self.profile, entry_event_id=a.journey_ids[0].entry_event_id.id),
            0,
        )

    def test_workflow_event_filter_groups_and_validation(self):
        c = self.campaign(trigger="event", trigger_event="renew", entry_match="any")
        c.entry_rule_ids = [
            Command.create(
                dict(source="entry", key="active", group_no=1, value="true")
            ),
            Command.create(
                dict(source="entry", key="source", group_no=1, value="event")
            ),
            Command.create(
                dict(
                    source="entry",
                    key="test",
                    group_no=2,
                    comparison="exists",
                    negate=True,
                )
            ),
        ]
        c.entry_rule_ids[0].key = " "
        with self.assertRaises(ValidationError):
            c.action_schedule()
        c.entry_rule_ids[0].key = "active"
        c.action_schedule()
        self.env["oducustomer.event"].track(
            self.profile.external_id,
            "ignored-renew",
            "renew",
            {"active": True, "test": False},
        )
        self.assertFalse(c.journey_ids)
        sender = self.campaign(
            [
                dict(
                    kind="send_event",
                    emitted_name="renew",
                    event_data_mode="json",
                    event_json='{"source":"event"}',
                )
            ]
        )
        sender.action_schedule()
        self.delivery.claim_batch()
        self.assertEqual(
            c.journey_ids.entry_event_id.source_journey_id, sender.journey_ids
        )

    def test_person_attributes_and_segment_entry(self):
        from odoo.exceptions import UserError

        self.profile.attributes = {"legacy": "old", "keep": 42, "active": True}
        segment = self.env["oducustomer.segment"].create(
            dict(
                name="Pro",
                kind="domain",
                attribute_key="plan",
                attribute_value="pro",
                rule=repr([("external_id", "=", self.profile.external_id)]),
            )
        )
        follow = self.campaign(trigger="segment")
        follow.segment_id = segment
        follow.action_schedule()
        c = self.campaign(
            [
                dict(
                    kind="person",
                    assignment_ids=[
                        Command.create(dict(key="plan", source="entry", value="tier")),
                        Command.create(
                            dict(key="active", source="entry", value="number")
                        ),
                        Command.create(dict(key="legacy", remove=True)),
                        Command.create(
                            dict(key="keep", source="entry", value="missing")
                        ),
                    ],
                )
            ],
            trigger="event",
            trigger_event="paid",
        )
        c.action_schedule()
        self.assertEqual(len(c.copy().step_ids.assignment_ids), 4)
        with self.assertRaises(UserError):
            c.step_ids.assignment_ids[0].value = "changed"
        events = self.env["oducustomer.event"]
        for _ in range(2):
            events.track(
                self.profile.external_id,
                "one-payment",
                "paid",
                {"tier": "pro", "number": 1},
            )
        self.delivery.claim_batch(include_progress=True)
        self.assertEqual(c.journey_ids.visit_ids.outcome, "person_updated")
        self.assertEqual(
            self.profile.attributes, {"keep": 42, "plan": "pro", "active": 1}
        )
        self.assertIs(type(self.profile.attributes["active"]), int)
        self.assertEqual(segment._audience(), self.profile)
        self.assertEqual(
            self.env["oducustomer.profile"].search(segment.action_members()["domain"]),
            self.profile,
        )
        for _ in range(20):
            self.delivery.claim_batch(include_progress=True)
            if follow.journey_ids:
                break
        self.assertEqual(follow.journey_ids.profile_id, self.profile)

    def test_person_external_target_and_creation_consent(self):
        def person(**kw):
            return dict(
                kind="person",
                person_target="entry",
                person_key="owner",
                person_email_source="entry",
                person_email="email",
                assignment_ids=[
                    Command.create(dict(key="plan", source="entry", value="plan"))
                ],
                **kw,
            )

        def run(event, payload):
            c = self.campaign([person()], trigger="event", trigger_event=event)
            c.action_schedule()
            self.env["oducustomer.event"].track(
                self.profile.external_id, event, event, payload
            )
            self.delivery.claim_batch()
            return c.journey_ids.visit_ids.outcome

        self.assertEqual(run("no-key", {"email": "new@example.test"}), "missing_person")
        self.assertEqual(
            run(
                "bad-email",
                {"owner": "owner", "email": "a@example.test, b@example.test"},
            ),
            "missing_email",
        )
        self.assertEqual(
            run(
                "create-owner",
                {"owner": "owner", "email": "new@example.test", "plan": "pro"},
            ),
            "person_created",
        )
        target = self.env["oducustomer.profile"].search([("external_id", "=", "owner")])
        self.assertEqual(target.attributes, {"plan": "pro"})
        self.assertFalse(target.subscribed)
        self.assertEqual(len(target.consent_ids), 1)
        self.assertEqual(
            run(
                "keep-owner",
                {"owner": "owner", "email": "other@example.test", "plan": "pro"},
            ),
            "person_unchanged",
        )
        self.assertEqual(
            run("update-owner", {"owner": "owner", "plan": "free"}), "person_updated"
        )
        self.assertEqual(target.email, "new@example.test")
        self.assertFalse(target.subscribed)
        self.assertFalse(self.profile.attributes)
        c = self.campaign([person()])
        with self.assertRaises(ValidationError):
            c.action_schedule()
        c.step_ids.write(
            dict(
                person_target="fixed",
                person_key="owner",
                person_email_source="fixed",
                person_email="invalid",
            )
        )
        with self.assertRaises(ValidationError):
            c.action_schedule()
        c.step_ids.person_email = "unused@example.test"
        c.action_schedule()
        self.delivery.claim_batch()
        self.assertEqual(c.journey_ids.visit_ids.outcome, "person_unchanged")

    def test_batch_snapshot_restart_and_profile_workspace(self):
        from unittest.mock import patch
        from .. import workflow_batch

        people = self.env["oducustomer.profile"].create(
            [
                dict(
                    name=tag,
                    email=f"{tag}@example.test",
                    external_id=tag,
                    subscribed=True,
                    attributes={"source": tag, "delete": True},
                )
                for tag in ("batch-one", "batch-two", "batch-three", "batch-late")
            ]
        )
        target = self.env["oducustomer.segment"].create(
            dict(name="Batch targets", profile_ids=[Command.set(people[:3].ids)])
        )
        config = dict(kind="batch", batch_segment_id=target.id)
        source = self.campaign(
            [
                dict(
                    config,
                    assignment_ids=[
                        Command.create(
                            dict(key="copied", source="profile", value="source")
                        ),
                        Command.create(dict(key="delete", remove=True)),
                    ],
                ),
                dict(
                    config,
                    batch_action="event",
                    emitted_name="batch-reached",
                    assignment_ids=[
                        Command.create(
                            dict(key="contact", source="profile", value="source")
                        )
                    ],
                ),
                self.email(),
            ]
        )
        with patch.object(workflow_batch, "PAGE", 1):
            source.action_schedule()
            self.delivery.claim_batch()
            j = source.journey_ids
            self.assertEqual(
                (j.state, j.batch_total, j.batch_affected), ("batch", 3, 1)
            )
            self.assertEqual(
                [n["waiting_count"] for n in self.refreshed_graph(source)["nodes"]],
                [1, 0, 0],
            )
            people[1].segment_ids = [Command.unlink(target.id)]
            people[2].subscribed = False
            people[3].segment_ids = [Command.link(target.id)]
            self.env.invalidate_all()
            self.delivery.claim_batch()
            self.delivery.claim_batch()
            self.assertEqual(j.visit_ids.batch_summary, "2 / 3")
            self.assertEqual(
                people[1].attributes, {"source": "batch-two", "copied": "batch-two"}
            )
            self.assertTrue(people[2].attributes["delete"])
            self.assertNotIn("copied", people[3].attributes)
            self.delivery.claim_batch()
            self.delivery.claim_batch()
            (job,) = self.delivery.claim_batch()
            self.assertEqual(job["email"], self.profile.email)
            self.assertEqual(
                j.visit_ids.mapped("outcome"), ["batch_done", "batch_done", "visited"]
            )
            events = self.env["oducustomer.event"].search(
                [("source_journey_id", "=", j.id)]
            )
            self.assertEqual(
                set(events.profile_id.ids), set((people[0] | people[3]).ids)
            )
            for event in events:
                self.assertEqual(
                    event.payload, {"contact": event.profile_id.external_id}
                )
                self.assertEqual(
                    self.env["oducustomer.event"]._record_event(
                        event.profile_id,
                        "repeat",
                        event.name,
                        event.payload,
                        journey=j,
                        position=2,
                    ),
                    event,
                )
            self.assertFalse(
                self.env["oducustomer.batch.page"].search([("journey_id", "=", j.id)])
            )
        dynamic = self.env["oducustomer.segment"].create(
            dict(
                name="Copies",
                kind="domain",
                attribute_key="copied",
                attribute_value="batch-one",
            )
        )
        self.assertIn(dynamic.id, [r["id"] for r in people[0].matching_segments()])
        self.assertNotIn(dynamic.id, [r["id"] for r in people[1].matching_segments()])
        activity = self.env["oducustomer.profile.activity"].search(
            [("profile_id", "=", people[0].id)]
        )
        self.assertTrue(
            {"attribute", "event", "consent"} <= set(activity.mapped("kind"))
        )
        changed_targets = self.env["oducustomer.attribute.change"].search(
            [("profile_id", "in", people.ids), ("workflow_campaign_id", "=", source.id)]
        )
        self.assertEqual(set(changed_targets.profile_id.ids), set(people[:2].ids))
        self.assertEqual([c.workflow_source["number"] for c in changed_targets], [1, 1])
        self.assertIn("copied, delete", activity.mapped("name"))
        batch_change = self.env["oducustomer.attribute.change"].search(
            [("profile_id", "=", people[0].id), ("name", "=", "copied, delete")]
        )
        self.assertEqual(
            batch_change.value_changes,
            [
                dict(key="copied", source="attribute", new='"batch-one"'),
                dict(key="delete", source="attribute", old="true"),
            ],
        )
        self.assertTrue(j.create_date)
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        self.delivery.finish(job["id"], job["claim"], "accepted")
        outcome = self.env["oducustomer.profile.activity"].search(
            [
                ("profile_id", "=", self.profile.id),
                ("kind", "=", "accepted"),
                ("delivery_id", "=", job["id"]),
            ]
        )
        self.assertEqual(len(outcome), 1)
        self.assertTrue(outcome.occurred_at)

    def test_attribute_history_author_and_workflow_steps(self):
        history = self.env["oducustomer.attribute.change"]
        marketer = (
            self.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="history-marketer",
                    name="History Marketer",
                    group_ids=[
                        Command.set(
                            [
                                self.env.ref("base.group_user").id,
                                self.env.ref("oducustomer.group_marketer").id,
                            ]
                        )
                    ],
                )
            )
        )
        profile = self.profile.with_user(marketer).with_context(
            oducustomer_attribute_step={
                "campaign_id": 123,
                "number": 2,
                "label": "fake",
            },
            default_workflow_source={"number": 99},
            default_workflow_campaign_id=123,
        )
        profile.write({"attributes": {"tier": "manual"}})
        manual = history.search([("profile_id", "=", profile.id)], limit=1)
        self.assertEqual(manual.create_uid, marketer)
        self.assertFalse(manual.workflow_source)
        self.assertFalse(manual.workflow_campaign_id)

        def step(label, value, **kw):
            return dict(
                kind="person",
                label=label,
                assignment_ids=[Command.create(dict(key="tier", value=value))],
                **kw,
            )

        campaign = self.campaign(
            [
                step(
                    "Create owner",
                    "new",
                    person_target="fixed",
                    person_key="audit-owner",
                    person_email_source="fixed",
                    person_email="audit-owner@example.test",
                ),
                step("Promote participant", "pro"),
                step(
                    "Update owner",
                    "updated",
                    person_target="fixed",
                    person_key="audit-owner",
                ),
                dict(
                    kind="batch",
                    label="Batch tier",
                    batch_segment_id=self.segment.id,
                    assignment_ids=[Command.create(dict(key="tier", value="batch"))],
                ),
            ]
        )
        campaign.action_schedule()
        self.delivery.claim_batch()
        self.delivery.claim_batch()
        owner = self.env["oducustomer.profile"].search(
            [("external_id", "=", "audit-owner")]
        )
        changes = history.search(
            [("workflow_campaign_id", "=", campaign.id)], order="id"
        )
        self.assertEqual(
            changes.mapped("workflow_source"),
            [
                {"campaign": campaign.name, "number": pos, "label": label}
                for pos, label in enumerate(
                    [
                        "Create owner",
                        "Promote participant",
                        "Update owner",
                        "Batch tier",
                    ],
                    1,
                )
            ],
        )
        self.assertEqual(
            [r.profile_id.id for r in changes],
            [owner.id, profile.id, owner.id, profile.id],
        )
        self.assertEqual(changes.create_uid, self.user)
        self.assertFalse(manual.workflow_source)
        profile.write({"attributes": {"tier": "batch"}})
        self.assertEqual(
            history.search_count(
                [("id", ">", changes[-1].id), ("profile_id", "=", profile.id)]
            ),
            0,
        )

    def test_attribute_history_keeps_typed_values_per_profile(self):
        history = self.env["oducustomer.attribute.change"]
        profiles = self.env["oducustomer.profile"].create(
            [
                dict(
                    name=tag,
                    email=f"{tag}@example.test",
                    external_id=tag,
                    attributes={
                        "name": None,
                        "removed": tag,
                        "count": 0,
                        "nested": {"b": 2, "a": 1},
                    },
                )
                for tag in ("diff-one", "diff-two")
            ]
        )
        for profile in profiles:
            initial = history.search([("profile_id", "=", profile.id)])
            self.assertEqual(len(initial), 1)
            self.assertTrue(all("old" not in item for item in initial.value_changes))
        attrs = {
            "name": "",
            "count": False,
            "large": 9007199254740993,
            "nested": {"a": 1, "b": 2},
        }
        profiles.write({"attributes": attrs, "name": "New"})
        for profile in profiles:
            rows = history.search([("profile_id", "=", profile.id)])
            self.assertEqual(len(rows), 2)
            changes = {
                (d["source"], d["key"]): (d.get("old"), d.get("new"))
                for d in rows[0].value_changes
            }
            self.assertEqual(
                changes,
                {
                    ("field", "name"): (f'"{profile.external_id}"', '"New"'),
                    ("attribute", "name"): ("null", '""'),
                    ("attribute", "count"): ("0", "false"),
                    ("attribute", "large"): (None, "9007199254740993"),
                    ("attribute", "removed"): (f'"{profile.external_id}"', None),
                },
            )
        domain = [("profile_id", "in", profiles.ids)]
        profiles.write({"attributes": attrs, "name": "New"})
        self.assertEqual(history.search_count(domain), 4)
        with self.assertRaises(RuntimeError), self.env.cr.savepoint():
            profiles.write({"attributes": {"different": [1, 2]}})
            self.assertEqual(history.search_count(domain), 6)
            raise RuntimeError("roll back profile change and history")
        self.assertEqual(history.search_count(domain), 4)

    def test_batch_validation_empty_audience_and_attribute_editor(self):
        c = self.campaign([dict(kind="batch")])
        with self.assertRaises(ValidationError):
            c.action_schedule()
        c.step_ids.batch_segment_id = self.env["oducustomer.segment"].create(
            {"name": "Empty"}
        )
        with self.assertRaises(ValidationError):
            c.action_schedule()
        c.step_ids.write(dict(batch_action="event", emitted_name="empty"))
        c.action_schedule()
        self.delivery.claim_batch()
        self.delivery.claim_batch()
        self.assertEqual(c.journey_ids.state, "done")
        self.assertEqual(c.journey_ids.visit_ids.batch_summary, "0 / 0")
        editor = self.env["oducustomer.attribute.edit"].create(
            dict(
                profile_id=self.profile.id, key="tier", operation="json", value="[1,2]"
            )
        )
        editor.action_apply()
        self.assertEqual(self.profile.attributes, {"tier": [1, 2]})
        editor.value = "{"
        with self.assertRaises(ValidationError):
            editor.action_apply()
        editor.operation = "remove"
        editor.action_apply()
        self.assertFalse(self.profile.attributes)

    def test_trace_timer_renewal_overlap_and_expiry(self):
        from datetime import timezone
        from unittest.mock import patch
        from ..trace_log import active, scoped, smtp_context

        campaign = self.campaign()
        campaign.action_schedule()
        start = fields.Datetime.now()
        with patch.object(fields.Datetime, "now", return_value=start) as clock:
            campaign.action_trace_30_minutes()
            self.assertEqual(campaign.trace_until, start + timedelta(minutes=30))
            self.assertFalse(campaign.copy().trace_until)
            clock.return_value += timedelta(minutes=10)
            self.profile.action_trace_30_minutes()
            clock.return_value += timedelta(minutes=1)
            self.profile.action_trace_30_minutes()
            deadline = start + timedelta(minutes=41)
            self.assertEqual(self.profile.trace_until, deadline)
            (job,) = self.delivery.claim_batch()
            delivery = self.env["oducustomer.delivery"].browse(job["id"])
            self.assertEqual(
                job["trace_until"],
                int(deadline.replace(tzinfo=timezone.utc).timestamp()),
            )
            clock.return_value = campaign.trace_until
            self.assertFalse(active(campaign))
            with self.assertLogs("oducustomer.trace", level="INFO"):
                scoped("timer.overlap", delivery=delivery)
            clock.return_value = deadline
            with self.assertNoLogs("oducustomer.trace", level="INFO"):
                scoped("timer.expired", delivery=delivery)
                self.profile.name = "After expiry"
            self.assertEqual(smtp_context(delivery), {})
            campaign.action_trace_continuously()
            self.assertFalse(campaign.trace_until)
            self.profile.action_trace_30_minutes()
            self.assertNotIn("trace_until", smtp_context(delivery))
            campaign.action_stop_trace()
            self.assertTrue(active(self.profile))
            self.profile.action_stop_trace()
            self.assertFalse(self.profile.trace_until)
            self.assertEqual(smtp_context(delivery), {})

    def test_live_trace_scopes_and_relay(self):
        import json
        from odoo.exceptions import UserError

        other = self.env["oducustomer.profile"].create(
            dict(
                name="Private Name",
                external_id="scope-test",
                email="scope@example.test",
                subscribed=True,
            )
        )
        self.segment.profile_ids = [Command.link(other.id)]
        c = self.campaign(
            [dict(kind="branch"), self.email()],
            trigger="event",
            trigger_event="trace-entry",
        )
        branch, mail = c.step_ids
        branch.write(
            dict(
                yes_id=mail.id,
                rule_ids=[
                    Command.create(
                        dict(source="entry", key="private-key", value="private-value")
                    )
                ],
            )
        )
        c.action_schedule()
        c.trace_enabled = True
        with self.assertRaises(UserError):
            c.write(dict(name="blocked", trace_enabled=False))
        self.assertFalse(c.copy().trace_enabled)
        with self.assertLogs("oducustomer.trace", level="INFO") as logs:
            self.env["oducustomer.event"].track(
                other.external_id,
                "private-event-id",
                "trace-entry",
                {"private-key": "private-value"},
            )
            (job,) = self.delivery.claim_batch()
            self.assertEqual(job["trace"]["profile_id"], other.id)
            self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
            self.delivery.finish(job["id"], job["claim"], "accepted")
        lines = [json.loads(line.split("OC_TRACE ")[1]) for line in logs.output]
        self.assertTrue(
            any(
                row["event"] == "node.rule" and row["matched"] and row["step"] == 1
                for row in lines
            )
        )
        self.assertTrue(
            any(
                row["event"] == "node.result"
                and row["port"] == "yes"
                and row["next_step"] == 2
                for row in lines
            )
        )
        self.assertTrue(any(row["event"] == "delivery.finished" for row in lines))
        for private in (
            other.email,
            other.name,
            "private-key",
            "private-value",
            "private-event-id",
            job["claim"],
        ):
            self.assertNotIn(private, str(lines))
        c.trace_enabled = False
        self.profile.trace_enabled = True
        with self.assertNoLogs("oducustomer.trace", level="INFO"):
            self.env["oducustomer.event"].track(
                other.external_id, "untraced-one", "unrelated"
            )
        with self.assertLogs("oducustomer.trace", level="INFO"):
            self.env["oducustomer.event"].track(
                self.profile.external_id, "profile-one", "unrelated"
            )
        self.profile.trace_enabled = False
        self.env.cr.flush()
        batch = self.delivery.claim_batch(include_progress=True, trace_ack=[])[
            "trace_rows"
        ]
        ids = [i for i, _ in batch]
        self.assertTrue(
            {row["trace_id"] for row in lines}
            <= {json.loads(line)["trace_id"] for _, line in batch}
        )
        self.assertEqual(self.env["oducustomer.trace"]._exchange([]), batch)
        self.assertFalse(
            set(ids) & {i for i, _ in self.env["oducustomer.trace"]._exchange(ids)}
        )

    def test_scoped_service_ingress_time_and_replay(self):
        rows = [
            dict(
                id="r1",
                body={
                    "profile_external_id": self.profile.external_id,
                    "event_id": "gateway-1",
                    "name": "checkout",
                },
                received="2026-12-01T10:00:00.234567",
            )
        ]
        model = self.env["oducustomer.external.ingress"].with_user(self.user)
        with self.assertRaises(AccessError):
            model.apply_requests("events", rows)
        self.user.group_ids = [
            Command.link(self.env.ref(g).id)
            for g in ["oducustomer.group_service_ingress", "oducustomer.group_marketer"]
        ]
        self.assertEqual(model.apply_requests("events", rows)[0]["status"], "applied")
        self.assertEqual(model.apply_requests("events", rows)[0]["status"], "applied")
        event = self.env["oducustomer.event"].search(
            [("external_id", "=", "gateway-1")]
        )
        self.assertEqual(len(event), 1)
        self.assertEqual(event.create_date.date().isoformat(), "2026-12-01")
        with self.assertRaises(AccessError):
            model.apply_requests("sends", rows)

        # One command that can never be stored is rejected alone. Failing the batch
        # would make the service replay it ahead of the integration's later commands.
        events = type(self.env["oducustomer.event"])
        stored = events._track_received

        def refuse_poison(self, profile_external_id, event_id, *args, **kwargs):
            if event_id == "poison":
                raise UserError("Unavailable")
            return stored(self, profile_external_id, event_id, *args, **kwargs)

        batch = [
            dict(row, id=key, body=dict(row["body"], event_id=key))
            for row in rows
            for key in ("poison", "later")
        ]
        with patch.object(events, "_track_received", refuse_poison):
            results = model.apply_requests("events", batch)
        self.assertEqual([r["status"] for r in results], ["rejected", "applied"])
        self.assertEqual(
            self.env["oducustomer.event"].search_count([("external_id", "=", "later")]), 1
        )

    def test_paged_publication_preserves_original_members(self):
        from unittest.mock import patch
        from .. import admission

        p2 = self.env["oducustomer.profile"].create(
            dict(
                name="Second",
                email="p2@example.test",
                external_id="snapshot-p2",
                subscribed=True,
            )
        )
        self.segment.write({"profile_ids": [Command.link(p2.id)]})
        c = self.campaign()
        with patch.object(admission, "PAGE", 1):
            c.action_schedule()
            self.assertFalse(c.journey_ids)
            self.segment.write({"profile_ids": [Command.unlink(p2.id)]})
            self.delivery._admission_tick()
            self.delivery._admission_tick()
            self.assertEqual(
                set(c.journey_ids.profile_id.ids), {self.profile.id, p2.id}
            )

    def test_journey_and_long_wait(self):
        steps = [
            dict(kind="wait", min_minutes=1, max_minutes=600),
            self.email(),
            dict(kind="wait", min_minutes=10080, max_minutes=10080),
            self.email(),
            dict(kind="wait", min_minutes=1, max_minutes=600),
            dict(kind="wait", min_minutes=1438560, max_minutes=1438560),
        ]
        campaign = self.campaign(steps)
        campaign.action_schedule()
        campaign.action_schedule()
        journey = campaign.journey_ids
        self.assertEqual(len(journey), 1)
        for _ in range(10):
            jobs = self.delivery.claim_batch()
            for job in jobs:
                self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
                self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
                self.delivery.finish(job["id"], job["claim"], "accepted")
            if journey.position == 6:
                break
            journey.due = fields.Datetime.now()
            journey.flush_recordset()
        self.assertEqual(journey.state, "waiting")
        self.assertGreater(journey.due, fields.Datetime.now() + timedelta(days=998))
        self.assertEqual(len(campaign.delivery_ids), 2)

    def test_consent_after_claim(self):
        c = self.campaign()
        c.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.profile.subscribed = False
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
        self.assertEqual(c.delivery_ids.state, "skipped")

    def test_duplicate_event_and_conditional_step(self):
        campaign = self.campaign(
            [dict(self.email(), condition_event="paid"), self.email()],
            trigger="event",
            trigger_event="signup",
        )
        campaign.action_schedule()
        for _ in range(2):
            self.env["oducustomer.event"].track("alex-test", "request-1", "signup")
        self.assertEqual(len(self.profile.event_ids), 1)
        (job,) = self.delivery.claim_batch()
        self.assertEqual(campaign.delivery_ids.step_sequence, 2)
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        self.delivery.finish(job["id"], job["claim"], "unknown")
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(campaign.journey_ids.state, "review")

    def test_permissions(self):
        with self.assertRaises(AccessError):
            self.env["oducustomer.delivery"].with_user(
                self.env.ref("base.public_user")
            ).claim_batch()

    def test_smtp_refusal_receipt(self):
        campaign = self.campaign()
        campaign.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        record = campaign.delivery_ids
        # A legacy worker can report uncertainty without a server response.
        self.delivery.finish(job["id"], job["claim"], "unknown", "TimeoutError")
        self.assertFalse(record.smtp_code)
        self.assertFalse(record.smtp_reason)
        receipt = dict(delivery_id=job["id"], claim=job["claim"], outcome="failed",
                       detail="SMTPRecipientsRefused", smtp_code=550,
                       smtp_reason="5.1.1 Mailbox\r\n unavailable\x00")
        self.delivery.finish_batch([{**receipt, "claim": "superseded"}])
        self.assertEqual(record.state, "unknown")
        self.assertFalse(record.smtp_code)
        self.delivery.finish_batch([receipt])
        self.assertEqual((record.state, record.smtp_code, record.smtp_reason),
                         ("failed", 550, "5.1.1 Mailbox unavailable"))
        self.delivery.finish_batch([{**receipt, "smtp_code": 451, "smtp_reason": "Later"}])
        self.assertEqual(record.smtp_code, 550)
        self.assertEqual(len(record.attempt_ids), 1)
        self.assertEqual((record.attempt_ids.outcome, record.attempt_ids.smtp_code, record.attempt_ids.reason),
                         ("failed", 550, "5.1.1 Mailbox unavailable"))


    def test_temporary_smtp_refusals_pace_one_domain(self):
        additional = self.env["oducustomer.profile"].create([
            dict(name=key, external_id=key, email=key + "@EXAMPLE.TEST", subscribed=True)
            for key in ("pace-b", "pace-c", "pace-d", "pace-e")
        ])
        self.segment.profile_ids = [Command.link(p.id) for p in additional]
        free = self.env["oducustomer.profile"].create(dict(
            name="Other domain", external_id="pace-other", email="free@other.example.test",
            subscribed=True,
        ))
        self.segment.profile_ids = [Command.link(free.id)]
        c = self.campaign()
        c.action_schedule()
        start = fields.Datetime.now()
        def clock(seconds):
            return patch.object(fields.Datetime, "now", return_value=start + timedelta(seconds=seconds))

        with clock(0):
            jobs = self.delivery.claim_batch()
            same = [j for j in jobs if j["email"].lower().endswith("@example.test")]
            other, = [j for j in jobs if j not in same]
            for j in same[:3]:
                self.assertTrue(self.delivery.authorize_send(j["id"], j["claim"]))
            first = same[0]
            self.delivery.finish(first["id"], first["claim"], "unknown", smtp_code=451)
            self.delivery.finish(first["id"], first["claim"], "failed", smtp_code=451)
        pace = self.env["oducustomer.smtp.pace"].search([("domain", "=", "example.test")])
        first_delivery = self.env["oducustomer.delivery"].browse(first["id"])
        self.assertEqual((first_delivery.state, first_delivery.smtp_retry_count), ("failed", 0))
        self.assertFalse(pace.previous_refusal)
        with clock(12):
            self.delivery.finish(same[1]["id"], same[1]["claim"], "failed", smtp_code=450)
            self.assertFalse(pace.slow_until)
        with clock(35):
            self.delivery.finish(same[2]["id"], same[2]["claim"], "failed", smtp_code=452)
            self.assertEqual(pace.slow_until, start + timedelta(seconds=335))
            self.assertTrue(self.delivery.authorize_send(other["id"], other["claim"]))
            self.assertFalse(self.delivery.authorize_batch(same[3:]))
            self.assertFalse(self.delivery.claim_batch())
        with clock(45):
            ready = self.delivery.claim_batch()
            self.assertEqual(len(ready), 2)
            self.assertEqual(self.delivery.authorize_batch(ready), [ready[0]["id"]])
            self.assertFalse(self.delivery.claim_batch())
        with clock(335):
            overflow_ids = {j["id"] for j in same[3:]}
            last, = [j for j in self.delivery.claim_batch() if j["id"] in overflow_ids]
            self.assertTrue(self.delivery.authorize_send(last["id"], last["claim"]))
            self.delivery.finish(last["id"], last["claim"], "failed", smtp_code=451)
            self.assertEqual(pace.slow_until, start + timedelta(seconds=335))

    def test_smtp_retry_backoff_and_exhaustion(self):
        campaign = self.campaign()
        campaign.action_schedule()
        (job,) = self.delivery.claim_batch()
        delivery = campaign.delivery_ids
        notices = []
        now = fields.Datetime.now()
        for number, minutes in enumerate((1, 5, 15), start=1):
            self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
            with patch.object(fields.Datetime, "now", return_value=now):
                self.delivery.finish(job["id"], job["claim"], "failed", smtp_code=451, smtp_reason="Busy")
            notices.append(job["claim"])
            self.assertEqual(delivery.due, now + timedelta(minutes=minutes))
            self.assertEqual((delivery.state, delivery.smtp_retry_count, delivery.smtp_reason),
                             ("pending", number, "Busy"))
            self.assertEqual(campaign.journey_ids.state, "sending")
            self.assertFalse(delivery.finished_at)
            with patch.object(fields.Datetime, "now", return_value=delivery.due - timedelta(seconds=1)):
                self.assertFalse(self.delivery.claim_batch())
            with patch.object(fields.Datetime, "now", return_value=delivery.due):
                (new_job,) = self.delivery.claim_batch()
            self.assertEqual(new_job["message_ref"], job["message_ref"])
            self.assertNotEqual(new_job["claim"], job["claim"])
            job = new_job
            now = delivery.due
            for old in notices:
                self.delivery.finish(job["id"], old, "accepted")
            self.assertEqual(delivery.state, "claimed")
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        self.delivery.finish(job["id"], job["claim"], "failed", smtp_code=452)
        self.assertEqual((delivery.state, delivery.smtp_code, delivery.smtp_retry_count), ("failed", 452, 3))
        attempts = delivery.attempt_ids.sorted("number")
        self.assertEqual(attempts.mapped("number"), [1, 2, 3, 4])
        self.assertEqual(attempts.mapped("smtp_code"), [451, 451, 451, 452])
        self.assertEqual(attempts.mapped("outcome"), ["failed"] * 4)
        self.assertEqual(attempts[:3].mapped("reason"), ["Busy"] * 3)
        self.assertTrue(all(a.started_at and a.ended_at for a in attempts))
        self.assertTrue(delivery.finished_at)
        self.assertEqual(campaign.journey_ids.state, "review")
        self.assertFalse(self.delivery.claim_batch())

    def test_smtp_retry_rechecks_recipient(self):
        campaign = self.campaign()
        campaign.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        self.delivery.finish(job["id"], job["claim"], "failed", smtp_code=450)
        self.profile.email = "replacement@example.test"
        with patch.object(fields.Datetime, "now", return_value=campaign.delivery_ids.due):
            self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(campaign.delivery_ids.state, "skipped")
        self.assertEqual(campaign.journey_ids.exit_reason, "recipient")

    def test_expired_leases(self):
        campaign = self.campaign()
        campaign.action_schedule()
        (old,) = self.delivery.claim_batch()
        campaign.delivery_ids.claimed_at = fields.Datetime.now() - timedelta(minutes=6)
        (replacement,) = self.delivery.claim_batch()
        self.assertNotEqual(replacement["claim"], old["claim"])
        self.assertFalse(self.delivery.authorize_send(old["id"], old["claim"]))
        self.assertTrue(
            self.delivery.authorize_send(replacement["id"], replacement["claim"])
        )
        campaign.delivery_ids.claimed_at = fields.Datetime.now() - timedelta(minutes=6)
        self.assertFalse(self.delivery.claim_batch())
        campaign.delivery_ids.invalidate_recordset()
        self.assertEqual(campaign.delivery_ids.state, "unknown")
        self.assertIn("lease expired", campaign.delivery_ids.detail)
        self.assertTrue(campaign.delivery_ids.finished_at)
        self.assertEqual(campaign.journey_ids.state, "review")
        attempt = campaign.delivery_ids.attempt_ids
        self.assertEqual((len(attempt), attempt.outcome), (1, "unknown"))
        self.assertIn("lease expired", attempt.reason)
        self.delivery.finish(replacement["id"], replacement["claim"], "accepted", smtp_code=250)
        self.delivery.finish(replacement["id"], replacement["claim"], "failed", smtp_code=550)
        self.assertEqual(campaign.delivery_ids.attempt_ids, attempt)
        self.assertEqual((attempt.outcome, attempt.smtp_code), ("accepted", 250))
        self.assertFalse(attempt.reason)


    def test_topic_and_dynamic_segment(self):
        topic = self.env["oducustomer.topic"].create({"name": "News"})
        self.segment.write(
            dict(kind="domain", rule="[('external_id', '=', 'alex-test')]")
        )
        campaign = self.campaign(topic_id=topic.id, trigger="segment")
        campaign.action_schedule()
        self.delivery.refresh_segments()
        self.assertEqual(len(campaign.journey_ids), 1)
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(campaign.journey_ids.state, "exit")

    def test_dynamic_segment_rule_accepts_only_literal_comparisons(self):
        segments = self.env["oducustomer.segment"]
        # The service evaluates rules without access rules. A nested domain
        # would let a marketer test data on any model linked to a contact.
        for rule in (
            "[('partner_id', 'any', [('user_ids.login', '=', 'admin')])]",
            "[('partner_id', 'not any', [('bank_ids.acc_number', 'like', '1')])]",
            "[('external_id', 'in', [['alex-test']])]",
        ):
            with self.assertRaises(ValidationError):
                segments.create(dict(name="Nested", kind="domain", rule=rule))
        flat = segments.create(
            dict(
                name="Flat",
                kind="domain",
                rule=repr(
                    [
                        "|",
                        ("external_id", "in", [self.profile.external_id]),
                        ("event_ids.name", "=like", "check%"),
                    ]
                ),
            )
        )
        self.assertIn(self.profile, flat._audience())

    def test_engagement_tracking(self):
        from lxml import html

        self.template.body = '<p><a href="https://example.test/a?x=1&amp;y=2">One</a> <a href="https://example.test/a?x=1&amp;y=2">Two</a> <a href="mailto:test@example.test">Mail</a></p>'
        campaign = self.campaign()
        campaign.action_schedule()
        (job,) = self.delivery.claim_batch()
        fragment = html.fromstring(job["body"])
        urls = fragment.xpath("//a/@href")
        self.assertEqual(urls[0], urls[1])
        self.assertIn("/oducustomer/track/click/", urls[0])
        self.assertEqual(urls[2], "mailto:test@example.test")
        self.assertEqual(len(fragment.xpath("//img[@width='1']")), 1)
        targets = campaign.delivery_ids.tracker_ids
        self.assertEqual(len(targets), 2)
        for target in targets:
            target._record_hit()
            target._record_hit()
        self.assertEqual(targets.mapped("hits"), [2, 2])
        self.assertEqual((campaign.opened_count, campaign.clicked_count), (1, 1))
        self.assertEqual(campaign.delivery_ids._outgoing_body(), job["body"])

    def test_tracking_disabled(self):
        campaign = self.campaign(track_engagement=False)
        campaign.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.assertNotIn("/oducustomer/track/", job["body"])
        self.assertFalse(campaign.delivery_ids.tracker_ids)

    def test_independent_email_tracking(self):
        from lxml import html

        original = "https://example.test/workshop"
        self.template.body = f'<p><a href="{original}">Workshop</a></p>'
        modes = [(True, False), (False, True), (False, False), (True, True)]
        campaign = self.campaign(
            [dict(self.email(), track_opens=o, track_clicks=c) for o, c in modes]
        )
        campaign.action_schedule()
        copy = campaign.copy()
        copy.step_ids[0].track_opens = False
        for opens, clicks in modes:
            (job,) = self.delivery.claim_batch()
            delivery = self.env["oducustomer.delivery"].browse(job["id"])
            body = html.fromstring(job["body"])
            self.assertEqual(
                bool(body.xpath('//img[contains(@src, "/track/open/")]')), opens
            )
            self.assertEqual(body.xpath("//a/@href")[0] == original, not clicks)
            self.assertEqual(
                set(delivery.tracker_ids.mapped("kind")),
                {k for k, enabled in (("open", opens), ("click", clicks)) if enabled},
            )
            self.assertEqual(delivery._outgoing_body(), job["body"])
            self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
            self.delivery.finish(job["id"], job["claim"], "accepted")

    def test_preexisting_email_revision_tracking(self):
        campaign = self.campaign()
        campaign.action_schedule()
        # A published revision from before per-email tracking.
        self.env.cr.execute(
            "UPDATE oducustomer_campaign SET revision = revision #- '{0,tracking}' WHERE id=%s",
            [campaign.id],
        )
        campaign.invalidate_recordset(["revision"])
        (job,) = self.delivery.claim_batch()
        self.assertIn("/track/open/", job["body"])

    def test_message_condition_requires_selected_email_metric(self):
        from odoo.exceptions import ValidationError

        campaign = self.campaign([dict(self.email(), track_clicks=False), self.email()])
        earlier, later = campaign.step_ids
        later.rule_ids = [
            Command.create(
                dict(source="message", message_id=earlier.id, metric="click")
            )
        ]
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        later.rule_ids.metric = "open"
        campaign.action_schedule()

    def test_email_status_branch_wait_and_late_receipt(self):
        for metric in ("skipped", "failed", "unknown"):
            c = self.campaign([dict(self.email(), track_clicks=False, track_opens=False),
                               dict(kind="branch"), dict(kind="until"), self.email()])
            email, branch, wait, followup = c.step_ids
            for gate, target in [(branch, wait), (wait, followup)]:
                gate.write(dict(yes_id=target.id, rule_ids=[Command.create(
                    dict(source="message", metric=metric, message_id=email.id))]))
            c.action_schedule()
            (job,) = self.delivery.claim_batch()
            self.delivery.authorize_send(job["id"], job["claim"])
            self.delivery.finish(job["id"], job["claim"], metric)
            journey = c.journey_ids
            self.assertEqual(journey.state, "waiting")
            record = self.env["oducustomer.delivery"].browse(job["id"])
            self.assertFalse(journey._matches_rules(c.revision[1], record.finished_at - timedelta(seconds=1)))
            (next_job,) = self.delivery.claim_batch()
            self.assertEqual(journey.visit_ids.filtered(lambda v: v.position in (2,3)).mapped("outcome"), ["yes","matched"])
            if metric == "unknown":
                first_at = record.routed_unknown_at
                self.assertTrue(first_at)
                self.delivery.finish(job["id"], job["claim"], "accepted")
                self.assertEqual(journey.state, "sending")
                self.assertFalse(journey._matches_rules(c.revision[1]))
                record.finished_at = first_at + timedelta(seconds=5)
                self.assertTrue(journey._matches_rules(c.revision[1], first_at))
            self.delivery.authorize_send(next_job["id"], next_job["claim"])
            self.delivery.finish(next_job["id"], next_job["claim"], "accepted")
            self.assertFalse(self.delivery.claim_batch())

    def test_copy_workflow_fragment_boundaries_and_named_paths(self):
        source = self.campaign([self.email(), dict(kind="until", wait_mode="paths"),
                                self.email(), self.email(), self.email()])
        email, gate, middle, outside, end = source.step_ids
        gate.write(dict(no_id=outside.id, route_ids=[Command.create(dict(
            name="Skipped invitation", target_id=middle.id,
            rule_ids=[Command.create(dict(source="message", metric="skipped", message_id=email.id))]))]))
        outside.rule_ids = [Command.create(dict(source="message", metric="accepted", message_id=email.id))]
        source.action_schedule()
        dest = self.campaign()
        wizard_model = self.env["oducustomer.workflow.copy"]
        values = dict(source_id=source.id, target_id=dest.id,
                      step_ids=[Command.set((email | gate | middle | end).ids)])
        self.assertIn("timeout", wizard_model.new(values).review)
        fragment = wizard_model.create(values)
        self.assertIn("Finish", fragment.review)
        fragment.action_copy()
        fragment.action_copy()
        self.assertEqual(len(dest.step_ids), 5)
        first, copied_gate, copied_mid, copied_end = dest.step_ids[1:]
        self.assertEqual(copied_gate.route_ids.target_id, copied_mid)
        self.assertEqual(copied_gate.route_ids.rule_ids.message_id, first)
        self.assertEqual(copied_gate.route_ids.name, "Skipped invitation")
        self.assertFalse(copied_gate.no_id)
        self.assertTrue(copied_mid.finish_here and copied_end.finish_here)
        fragment2 = self.env["oducustomer.workflow.copy"].create(dict(source_id=source.id, target_id=dest.id,
            step_ids=[Command.set(outside.ids)]))
        self.assertIn("earlier email", fragment2.review)
        fragment2.action_copy()
        self.assertFalse(dest.step_ids[-1].rule_ids.message_id)
        fragment2.target_id = source
        with self.assertRaises(ValidationError):
            fragment2.action_copy()

    def test_variant_tracking_uses_enabled_metric(self):
        from odoo.exceptions import ValidationError

        campaign = self.campaign(
            [
                dict(
                    self.email(),
                    alternate_id=self.template.copy().id,
                    track_opens=False,
                    track_clicks=False,
                )
            ]
        )
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        campaign.step_ids.track_clicks = True
        campaign.action_schedule()
        self.assertEqual(
            campaign.revision[0]["tracking"], {"open": False, "click": True}
        )
        self.assertEqual(len(campaign.arm_ids), 2)

    def test_direct_and_tagged_links_keep_the_report_key(self):
        shop = "https://shop.example.test/p?utm_source=old&sku=AB%2FC#buy"
        direct = "https://shop.example.test/signed?token=ABC"
        self.template.write(dict(
            body=f'<p><a href="{shop}">Shop</a><a href="{direct}">Account</a></p>',
            tag_links=True, utm_campaign="May sale", direct_urls=direct,
        ))
        tagged = "https://shop.example.test/p?utm_source=old&sku=AB%2FC&utm_campaign=May+sale&utm_medium=email#buy"
        self.assertIn(tagged, self.template.link_preview)
        self.assertEqual([p[1] for p in self.template._tracking_parts() if isinstance(p, tuple)], [shop])
        c = self.campaign()
        c.action_schedule()
        self.template.utm_campaign = "Changed"
        self.template.direct_urls = False
        (job,) = self.delivery.claim_batch()
        self.assertIn(direct, job["body"])
        self.assertNotIn("utm_campaign", job["body"])
        (target,) = [t for t in job["tracking_targets"] if t["kind"] == "click"]
        self.assertEqual(target["destination"], tagged)
        self.assertIn(target, self.delivery.tracking_targets(target["id"] - 1))
        self.assertEqual(c.delivery_ids.tracker_ids.filtered(lambda t: t.kind == "click").destination, shop)
        c2 = self.campaign(track_engagement=False)
        c2.action_schedule()
        (other,) = self.delivery.claim_batch()
        self.assertFalse(other["tracking_targets"])
        self.assertIn(tagged.replace("May+sale", "Changed"), unescape(other["body"]))

    def test_batched_tracking_replay_and_event_time(self):
        from uuid import uuid4

        c = self.campaign()
        c.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.assertIn(
            "https://tracking.example.test/oducustomer/track/open/", job["body"]
        )
        (target,) = job["tracking_targets"]
        row = dict(
            token=target["token"],
            hits=100,
            first_at="2026-12-01 03:00:00",
            last_at="2026-12-01 04:00:00",
        )
        key = str(uuid4())
        with self.assertRaises(AccessError):
            self.delivery.with_user(
                self.env.ref("base.public_user")
            ).apply_tracking_batch(key, [row])
        self.assertTrue(self.delivery.apply_tracking_batch(key, [row]))
        self.assertTrue(self.delivery.apply_tracking_batch(key, [row]))
        self.delivery.apply_tracking_batch(
            str(uuid4()), [dict(row, hits=1, first_at="2026-11-30 23:00:00")]
        )
        tracker = c.delivery_ids.tracker_ids
        self.assertEqual(tracker.hits, 101)
        self.assertEqual(str(tracker.first_at), "2026-11-30 23:00:00")
        self.assertEqual(str(tracker.last_at), "2026-12-01 04:00:00")
        self.assertEqual(self.delivery.service_settings()["connections"], 1)
        self.assertTrue(
            any(
                t["id"] == tracker.id
                for t in self.delivery.tracking_targets(tracker.id - 1)
            )
        )

    def test_tracking_queue_last_report(self):
        snapshot = self.env.ref("oducustomer.tracking_queue")
        snapshot.reported_at = (
            False  # Simulate first startup on an already-used database.
        )
        self.assertFalse(snapshot.reported_at)
        public = self.env.ref("base.public_user")
        with self.assertRaises(AccessError):
            self.delivery.with_user(public).service_settings(pending_events=7)
        with self.assertRaises(AccessError):
            snapshot.with_user(self.user).read(["pending_events"])
        for invalid in [-1, True, 2.5, "12"]:
            with self.assertRaises(ValidationError):
                self.delivery.service_settings(pending_events=invalid)
        self.delivery.service_settings(pending_events=314)
        self.assertEqual(snapshot.pending_events, 314)
        self.assertTrue(snapshot.reported_at)
        self.assertFalse(snapshot.stale)
        snapshot.reported_at = fields.Datetime.now() - timedelta(seconds=61)
        self.delivery.service_settings()  # A previous worker cannot report a count.
        self.assertTrue(snapshot.stale)
        self.assertEqual(snapshot.pending_events, 314)
        self.delivery.service_settings(pending_events=0)
        self.assertFalse(snapshot.stale)
        self.assertEqual(snapshot.pending_events, 0)

    def test_tracking_queue_age_and_rate(self):
        snapshot = self.env.ref("oducustomer.tracking_queue")
        self.delivery.service_settings(
            pending_events=15, oldest_age_seconds=0, confirmed_per_minute=21
        )
        self.assertTrue(snapshot.has_processing_metrics)
        self.assertEqual(snapshot.oldest_age_seconds, 0)
        self.assertEqual(snapshot.confirmed_per_minute, 21)
        self.delivery.service_settings(
            pending_events=15, oldest_age_seconds=97, confirmed_per_minute=0
        )
        self.delivery.service_settings()
        self.assertEqual(snapshot.oldest_age_seconds, 97)
        for args in [(0, 3, 5), (1, None, 5), (1, -3, 1), (1, 6, -1), (1, False, 2)]:
            with self.assertRaises(ValidationError):
                self.delivery.service_settings(*args)
        self.delivery.service_settings(pending_events=0, confirmed_per_minute=15)
        self.assertEqual(snapshot.confirmed_per_minute, 15)
        self.assertEqual(snapshot.oldest_age_seconds, 0)
        self.delivery.service_settings(pending_events=7)
        self.assertFalse(snapshot.has_processing_metrics)

    def test_smtp_retry_monitor_snapshot(self):
        snapshot = self.env.ref("oducustomer.tracking_queue")
        self.delivery.service_settings(pending_events=0)
        baseline = (snapshot.retry_waiting, snapshot.retry_exhausted)
        start = snapshot.retries_reported_at
        campaign = self.campaign()
        cases = [
            ("pending", 0, 0), ("pending", 2, 451), ("claimed", 1, 451),
            ("sending", 3, 0), ("unknown", 3, 451), ("accepted", 3, 0),
            ("skipped", 2, 450), ("failed", 2, 450), ("failed", 3, 550), ("failed", 3, 0),
            ("failed", 3, 452),
        ]
        rows = self.env["oducustomer.delivery"].create([
            dict(campaign_id=campaign.id, profile_id=self.profile.id, subject="Monitor",
                 body="<p>QA</p>", due=start, state=state, smtp_retry_count=count, smtp_code=code)
            for state, count, code in cases
        ])
        with patch.object(fields.Datetime, "now", return_value=start + timedelta(seconds=59)):
            self.delivery.service_settings(pending_events=0)
            self.assertEqual(snapshot.retries_reported_at, start)
            self.assertEqual((snapshot.retry_waiting, snapshot.retry_exhausted), baseline)
        with patch.object(fields.Datetime, "now", return_value=start + timedelta(minutes=1)):
            self.delivery.service_settings()
            self.assertEqual(snapshot.retries_reported_at, start)
            self.delivery.service_settings(pending_events=0)
            self.assertEqual((snapshot.retry_waiting, snapshot.retry_exhausted), (baseline[0]+2, baseline[1]+1))
        waiting = snapshot.action_retry_deliveries("waiting")
        exhausted = snapshot.action_retry_deliveries("exhausted")
        self.assertEqual(waiting["res_model"], "oducustomer.delivery")
        self.assertEqual(rows.filtered_domain(waiting["domain"]), rows[1:3])
        self.assertEqual(rows.filtered_domain(exhausted["domain"]), rows[-1:])
        with self.assertRaises(ValidationError):
            snapshot.action_retry_deliveries("all")
        with self.assertRaises(AccessError):
            snapshot.with_user(self.user).action_retry_deliveries("waiting")
        rows[1].state = "accepted"
        rows[2].write(dict(state="failed", smtp_retry_count=3, smtp_code=451))
        with patch.object(fields.Datetime, "now", return_value=start + timedelta(minutes=2)):
            self.delivery.service_settings(pending_events=0)
            self.assertEqual((snapshot.retry_waiting, snapshot.retry_exhausted), (baseline[0], baseline[1]+2))

    def test_ingress_queue_report_and_legacy_worker(self):
        snapshot = self.env.ref("oducustomer.tracking_queue")
        metrics = {
            "events": dict(pending=5, age=23, confirmed=8),
            "purchases": dict(pending=1, age=6, confirmed=2),
        }
        self.assertTrue(self.delivery.service_settings()["report_ingress_metrics"])
        self.delivery.service_settings(pending_events=0, ingress_metrics=metrics)
        self.delivery.service_settings()
        self.assertEqual(snapshot.ingress_metrics, metrics)
        for changes in [dict(confirmed=9), dict(pending=True), dict(age=-1),
                        dict(pending=0, age=0), dict(age=24)]:
            malformed = dict(metrics, purchases=dict(metrics["purchases"], **changes))
            with self.assertRaises(ValidationError):
                self.delivery.service_settings(pending_events=0, ingress_metrics=malformed)
        with self.assertRaises(ValidationError):
            self.delivery.service_settings(ingress_metrics=metrics)
        with self.assertRaises(AccessError):
            self.delivery.with_user(self.env.ref("base.public_user")).service_settings(
                pending_events=0, ingress_metrics=metrics
            )
        self.assertEqual(snapshot.ingress_metrics, metrics)
        self.delivery.service_settings(pending_events=0)
        self.assertFalse(snapshot.ingress_metrics)

    def test_queued_click_can_release_expired_wait(self):
        from uuid import uuid4

        self.template.body = '<a href="https://example.test/workshop">Workshop</a>'
        c = self.campaign(
            [self.email(), dict(kind="until", timeout_minutes=1), self.email()]
        )
        invite, gate, follow = c.step_ids
        gate.write(
            dict(
                yes_id=follow.id,
                rule_ids=[
                    Command.create(
                        dict(source="message", message_id=invite.id, metric="click")
                    )
                ],
            )
        )
        c.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.delivery.authorize_send(job["id"], job["claim"])
        self.delivery.finish(job["id"], job["claim"], "accepted")
        self.assertFalse(self.delivery.claim_batch())
        cutoff = fields.Datetime.now() - timedelta(seconds=5)
        c.journey_ids.write(dict(wait_deadline=cutoff, due=cutoff))
        recorded = (cutoff - timedelta(seconds=1)).isoformat()
        self.assertFalse(self.delivery.claim_batch(tracking_pending_since=recorded))
        self.assertEqual(c.journey_ids.wait_deadline, cutoff)
        click = next(t for t in job["tracking_targets"] if t["kind"] == "click")
        self.delivery.apply_tracking_batch(
            str(uuid4()),
            [dict(token=click["token"], hits=1, first_at=recorded, last_at=recorded)],
        )
        self.assertEqual(len(self.delivery.claim_batch()), 1)
        self.assertEqual(
            c.journey_ids.visit_ids.filtered(lambda v: v.position == 2).outcome,
            "matched",
        )

    def test_event_wait_uses_its_own_queue_at_deadline(self):
        campaign = self.campaign([dict(kind="until", timeout_minutes=1), self.email()])
        gate, follow = campaign.step_ids
        gate.write(dict(yes_id=follow.id, rule_ids=[
            Command.create(dict(source="event", key="purchase")),
        ]))
        campaign.action_schedule()
        self.delivery.claim_batch()
        journey = campaign.journey_ids
        self.assertTrue(journey.wait_event_queue_only)
        deadline = fields.Datetime.now() - timedelta(seconds=2)
        journey.write(dict(wait_deadline=deadline, due=deadline))
        tracking = (deadline - timedelta(minutes=5)).isoformat()
        # With an older worker the only available timestamp covers both queues.
        self.assertFalse(self.delivery.claim_batch(tracking_pending_since=tracking))
        # An event exactly at the deadline can still change this outcome.
        self.assertFalse(self.delivery.claim_batch(
            tracking_pending_since=tracking, events_safe_before=deadline.isoformat()
        ))
        self.assertEqual(journey.wait_deadline, deadline)
        self.env["oducustomer.event"]._track_received(
            self.profile.external_id, "late-purchase", "purchase", {}, deadline + timedelta(seconds=1)
        )
        self.delivery.claim_batch(tracking_pending_since=tracking, events_safe_before=fields.Datetime.now().isoformat())
        self.assertEqual(journey.visit_ids.filtered(lambda v: v.position == 1).outcome, "timeout")

    def test_expired_wait_claim_size_and_queue_order(self):
        campaign = self.campaign()
        now = fields.Datetime.to_datetime("2001-01-02 12:00:00")
        deadline = now - timedelta(seconds=1)
        profiles = self.env["oducustomer.profile"].create([
            dict(name=str(i), external_id=f"claim-size-{i}", email=f"claim-{i}@example.test")
            for i in range(260)
        ])
        journeys = self.env["oducustomer.journey"].create([
            dict(profile_id=p.id, campaign_id=campaign.id, state="waiting", due=deadline,
                 wait_deadline=deadline, wait_event_queue_only=True)
            for p in profiles
        ])

        def claim():
            self.env.flush_all()
            return self.delivery._claim_due_journeys(now, deadline, now)

        self.assertEqual(claim(), journeys.ids[:256])
        # A mixed-queue wait exactly at the tracking watermark stays parked.
        journeys[95].wait_event_queue_only = False
        self.assertEqual(claim(), (journeys[:95] + journeys[96:257]).ids)
        journeys[95].wait_event_queue_only = True
        # The first ordinary journey in the extension starts the next claim.
        journeys[128].wait_deadline = False
        self.assertEqual(claim(), journeys.ids[:128])
        # A not-yet-expired wait in the head retains the normal 64-row cap.
        journeys[4].wait_deadline = now + timedelta(minutes=1)
        self.assertEqual(claim(), journeys.ids[:64])

    def test_overdue_wait_page_event_cutoffs_and_branch(self):
        profiles = self.env["oducustomer.profile"].create([
            dict(name=key, email=key + "@example.test", external_id=key, subscribed=True)
            for key in ("at-cutoff", "after-cutoff", "no-purchase")
        ])
        self.segment.profile_ids = [Command.set(profiles.ids)]
        campaign = self.campaign([dict(kind="until", wait_mode="paths"), dict(kind="branch"), self.email()])
        gate, branch, reply = campaign.step_ids
        gate.write(dict(no_id=branch.id, route_ids=[Command.create(dict(
            name="Purchase", target_id=branch.id,
            rule_ids=[Command.create(dict(source="event", key="purchase"))],
        ))]))
        branch.write(dict(yes_id=reply.id, rule_ids=[
            Command.create(dict(source="event", key="purchase", negate=True)),
        ]))
        campaign.action_schedule()
        self.delivery.claim_batch()
        deadline = fields.Datetime.now() - timedelta(seconds=3)
        for profile, delta in [(profiles[0], 0), (profiles[1], 1)]:
            self.env["oducustomer.event"]._track_received(
                profile.external_id, profile.external_id, "purchase", {}, deadline + timedelta(seconds=delta)
            )
        campaign.journey_ids.write(dict(wait_deadline=deadline, due=deadline))
        self.delivery.claim_batch()
        expected = {
            "at-cutoff": ["matched", "no"],
            "after-cutoff": ["timeout", "no"],
            "no-purchase": ["timeout", "yes", "visited"],
        }
        for journey in campaign.journey_ids:
            self.assertEqual(journey.visit_ids.mapped("outcome"), expected[journey.profile_id.external_id])

    def test_overdue_page_keeps_conversion_window_and_deadline(self):
        second = self.profile.copy(dict(name="Second", email="second@example.test", external_id="second"))
        self.segment.profile_ids = [Command.link(second.id)]
        c = self.campaign([dict(self.email(), conversion_event="purchase"),
                           dict(kind="until", timeout_minutes=1), self.email()])
        invite, gate, follow = c.step_ids
        gate.write(dict(yes_id=follow.id, rule_ids=[Command.create(dict(
            source="message", metric="converted", message_id=invite.id,
        ))]))
        c.action_schedule()
        for job in self.delivery.claim_batch():
            self.delivery.authorize_send(job["id"], job["claim"])
            self.delivery.finish(job["id"], job["claim"], "accepted")
        self.delivery.claim_batch()
        deadline = fields.Datetime.now() - timedelta(seconds=5)
        self.assertTrue(all(c.journey_ids.mapped("wait_deadline")))
        c.delivery_ids.write(dict(finished_at=deadline - timedelta(minutes=5)))
        for profile, delta in [(self.profile, 0), (second, 1)]:
            self.env["oducustomer.event"]._track_received(
                profile.external_id, "purchase-" + profile.external_id, "purchase", {},
                deadline + timedelta(seconds=delta),
            )
        c.journey_ids.write(dict(due=deadline, wait_deadline=deadline))
        jobs = self.delivery.claim_batch()
        self.assertEqual([job["email"] for job in jobs], [self.profile.email])
        self.assertEqual(
            {v.journey_id.profile_id.id: v.outcome for v in c.journey_ids.visit_ids if v.position == 2},
            {self.profile.id: "matched", second.id: "timeout"},
        )
        self.assertFalse(self.delivery.claim_batch())

    def test_overdue_page_sees_an_event_emitted_inside_the_claim(self):
        # The same contact is parked in two campaigns. Finishing the first
        # wait emits an event that the following claim-row's Branch must see.
        def campaign_with_tail(tail):
            c = self.campaign([dict(kind="until"), *tail])
            gate, following = c.step_ids[:2]
            gate.write(dict(no_id=following.id, rule_ids=[
                Command.create(dict(source="event", key="in-page")),
            ]))
            return c

        producer = campaign_with_tail([dict(kind="send_event", emitted_name="in-page")])
        consumer = campaign_with_tail([dict(kind="branch"), self.email()])
        branch, reply = consumer.step_ids[1:]
        branch.write(dict(yes_id=reply.id, rule_ids=[
            Command.create(dict(source="event", key="in-page")),
        ]))
        producer.action_schedule()
        consumer.action_schedule()
        self.delivery.claim_batch()
        deadline = fields.Datetime.now() - timedelta(seconds=3)
        # Lock order is due, id. Both waits expire before the emission.
        producer.journey_ids.write(dict(wait_deadline=deadline, due=deadline))
        consumer.journey_ids.write(dict(wait_deadline=deadline, due=deadline + timedelta(seconds=1)))
        self.delivery.claim_batch()
        self.assertEqual(producer.journey_ids.visit_ids.mapped("outcome"), ["timeout", "emitted"])
        self.assertEqual(consumer.journey_ids.visit_ids.mapped("outcome"), ["timeout", "yes", "visited"])

    def test_wait_queue_dependencies_across_paths(self):
        from odoo.addons.oducustomer.conditions import event_queue_only

        goal = dict(source="message", metric="converted")
        event = dict(source="event", key="purchase")
        timer = dict(elapsed_minutes=2)
        self.assertTrue(event_queue_only(dict(wait_paths=[timer, dict(rules=[goal, event])])))
        for metric in ("open", "click"):
            tracking = dict(source="message", metric=metric, negate=True)
            self.assertFalse(event_queue_only(dict(rules=[goal, tracking])))
            self.assertFalse(event_queue_only(dict(wait_paths=[dict(rules=[tracking]), dict(rules=[goal])])))
        self.assertFalse(event_queue_only(dict(wait_paths=[timer])))

    def test_api_send_idempotency(self):
        from odoo.exceptions import ValidationError

        campaign = self.campaign(trigger="api")
        campaign.action_schedule()
        self.assertFalse(campaign.journey_ids)
        api = self.env["oducustomer.send.request"].with_user(self.user)
        with self.assertRaises(AccessError):
            api.send(campaign.id, "first", self.profile.external_id)
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_api_sender").id)
        ]
        result = api.send(campaign.id, "first", self.profile.external_id)
        self.assertEqual(result["enrolled"], 1)
        self.assertEqual(
            api.send(campaign.id, "first", self.profile.external_id), result
        )
        with self.assertRaises(ValidationError):
            api.send(campaign.id, "first")
        self.assertEqual(api.send(campaign.id, "broadcast")["enrolled"], 1)
        self.assertEqual(len(campaign.journey_ids), 2)

    def test_untracked_markup_preserved(self):
        from ..tracking import _email_parts

        source = '<!-- header -->\n<div><a href="https://example.test/{{name}}">Hello {{name}}</a> &amp; <a href="#section">Section</a></div>'
        result = "".join(
            "/pixel" if isinstance(part, tuple) else part
            for part in _email_parts(source, {"open": True, "click": True})
        )
        self.assertTrue(result.startswith(source))

    def test_experiment_snapshot_and_assignment(self):
        variant = self.template.copy({"name": "Alternative", "subject": "Version B"})
        campaign = self.campaign(
            [dict(self.email(), alternate_id=variant.id, b_share=35)], trigger="api"
        )
        campaign.action_schedule()
        campaign.action_schedule()
        self.assertEqual(len(campaign.arm_ids), 2)
        variant.subject = "Changed after publication"
        campaign._enroll(self.profile)
        (job,) = self.delivery.claim_batch()
        delivery = campaign.delivery_ids
        expected = (
            "Version B" if delivery.arm_id.variant == "B" else self.template.subject
        )
        self.assertEqual(job["subject"], expected)
        self.assertEqual(
            delivery.journey_id._email_values(campaign.revision[0])["arm_id"],
            delivery.arm_id.id,
        )
        self.assertEqual(sum(campaign.arm_ids.mapped("share")), 100)
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        self.delivery.finish(job["id"], job["claim"], "accepted")
        pixel = delivery.tracker_ids.filtered(lambda t: t.kind == "open")
        pixel._record_hit()
        pixel._record_hit()
        self.assertEqual(
            (
                delivery.arm_id.accepted,
                delivery.arm_id.opened,
                delivery.arm_id.open_rate,
            ),
            (1, 1, 100),
        )
        self.assertEqual(sum(campaign.arm_ids.mapped("assigned")), 1)

    def test_experiment_requires_tracking(self):
        from odoo.exceptions import ValidationError

        campaign = self.campaign(
            [dict(self.email(), alternate_id=self.template.copy().id)],
            track_engagement=False,
        )
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        self.assertEqual(campaign.state, "draft")

    def test_performance_period_and_drilldown(self):
        from datetime import datetime

        campaign = self.campaign()
        report = self.env["oducustomer.delivery"].with_context(tz="America/New_York")

        def delivery(at):
            return report.create(
                dict(
                    profile_id=self.profile.id,
                    campaign_id=campaign.id,
                    subject="QA",
                    body="<p>QA</p>",
                    state="accepted",
                    due=at,
                    claimed_at=at,
                )
            )

        # The local spring-forward day spans 05:00 UTC to 04:00 UTC next day.
        first = delivery(datetime(2024, 3, 10, 5))
        last = delivery(datetime(2024, 3, 11, 3, 59, 59))
        delivery(datetime(2024, 3, 11, 4))
        for kind in ("open", "click", "click"):
            self.env["oducustomer.tracker"].create(
                dict(delivery_id=first.id, kind=kind, hits=3)
            )
        self.env["oducustomer.tracker"].create(
            dict(delivery_id=last.id, kind="open", hits=0)
        )
        result = report.performance("2024-03-10", "2024-03-10")
        self.assertEqual(result["totals"], dict(accepted=2, opened=1, clicked=1))
        for metric, expected in (
            ("opened", first),
            ("clicked", first),
            ("accepted", first | last),
        ):
            action = report.performance_deliveries(
                result["start"], result["end"], metric, campaign.id
            )
            self.assertEqual(
                set(report.search(action["domain"]).ids), set(expected.ids)
            )
        self.assertFalse(report.performance("2024-02-01", "2024-02-01")["campaigns"])

    def test_email_step_performance_send_cohort(self):
        campaign = self.campaign(
            [dict(self.email(), conversion_event="purchase"), self.email()]
        )
        campaign.action_schedule()
        report = self.env["oducustomer.delivery"].with_context(tz="UTC")
        at = fields.Datetime.to_datetime("2024-03-10 23:30:00")
        base = dict(
            campaign_id=campaign.id,
            profile_id=self.profile.id,
            journey_id=campaign.journey_ids.id,
            step_sequence=1,
            subject="Offer",
            body="<p>QA</p>",
            state="accepted",
            due=at,
            claimed_at=at,
            finished_at=at,
            conversion_event="purchase",
            conversion_minutes=180,
        )
        report.create(
            [
                base,
                base,
                dict(base, step_sequence=2, conversion_event=False),
                dict(base, state="failed"),
                dict(base, journey_id=False),
            ]
        )
        self.env["oducustomer.event"]._track_received(
            self.profile.external_id,
            "late-order",
            "purchase",
            {},
            at + timedelta(hours=1),
        )

        def results(day):
            return report.email_step_performance(day, day, campaign.id)

        first, second = results("2024-03-10")
        self.assertEqual(
            (
                first["position"],
                first["event"],
                first["recipients"],
                first["converted"],
            ),
            (1, "purchase", 1, 1),
        )
        self.assertEqual(
            (second["position"], second["event"], second["recipients"]), (2, None, 1)
        )
        self.assertEqual(
            [(r["recipients"], r["converted"]) for r in results("2024-03-11")],
            [(0, 0), (0, 0)],
        )
        with self.assertRaises(AccessError):
            report.with_user(self.env.ref("base.public_user")).email_step_performance(
                "2024-03-10", "2024-03-10", campaign.id
            )

    def test_performance_permissions_and_dates(self):
        from odoo.exceptions import ValidationError

        report = self.env["oducustomer.delivery"]
        with self.assertRaises(AccessError):
            report.with_user(self.env.ref("base.public_user")).performance()
        with self.assertRaises(ValidationError):
            report.performance("2024-03-02", "2024-03-01")

    def test_saved_report_privacy(self):
        def as_marketer(login):
            user = (
                self.env["res.users"]
                .with_context(no_reset_password=True)
                .create(
                    dict(
                        login=login,
                        name=login,
                        group_ids=[
                            Command.set(
                                [
                                    self.env.ref("base.group_user").id,
                                    self.env.ref("oducustomer.group_marketer").id,
                                ]
                            )
                        ],
                    )
                )
            )
            return self.env["oducustomer.saved.report"].with_user(user)

        first = as_marketer("report-owner-a")
        second = as_marketer("report-owner-b")
        values = dict(name="Launch", start="2024-03-01", end="2024-03-31")
        owned = first.create(values)
        other = second.create(values)
        self.assertEqual(second.search([]), other)
        hidden = second.browse(owned.id)
        with self.assertRaises(AccessError):
            hidden.read(["start"])
        with self.assertRaises(AccessError):
            hidden.write({"name": "Changed"})
        with self.assertRaises(AccessError):
            hidden.unlink()
        with self.assertRaises(AccessError):
            first.with_user(self.user).create(values)
        owned.unlink()
        self.assertFalse(first.search([]))
        self.assertEqual(second.search([]), other)

    def test_saved_report_constraints(self):
        from psycopg2 import IntegrityError
        from odoo.tools import mute_logger

        model = self.env["oducustomer.saved.report"]
        values = dict(name="March", start="2024-03-01", end="2024-03-31")
        model.create(values)
        for changes in ({}, {"name": " "}, {"start": "2024-04-01", "name": "April"}):
            with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
                model.create(dict(values, **changes))

    def test_email_preview_uses_selected_journey_and_snapshots_test_send(self):
        source = self.campaign(
            [dict(kind="wait", min_minutes=60, max_minutes=60), self.email()],
            trigger="event", trigger_event="purchase", event_frequency="each_event",
        )
        source.action_schedule()
        for key in ("first", "second"):
            self.env["oducustomer.event"].track(self.profile.external_id, key, "purchase", {"ref": key})
        first, second = source.journey_ids.sorted("id")
        first.attribute_overrides = {"amount": 125.75, "unused": "private"}
        second.attribute_overrides = {"amount": 0}
        block = self.env["oducustomer.design.block"].create(dict(
            name="Receipt", body="<p>Receipt {{journey.amount}}</p>"))
        self.template.write(dict(
            preview_profile_id=self.profile.id, preview_journey_id=first.id,
            subject="{{name}} / {{event.ref}} / {{journey.amount}}",
            body="<p>{{journey.amount}} / {{journey.missing}}</p>",
            block_ids=[Command.create(dict(block_id=block.id))],
        ))
        self.assertEqual(self.template.preview_subject, "Alex / first / 125.75")
        self.assertIn("Receipt 125.75", self.template.preview_body)
        self.template.preview_journey_id = second
        self.assertEqual(self.template.preview_subject, "Alex / second / 0")
        self.assertIn("<p>0 / </p>", self.template.preview_body)
        self.assertNotEqual(first.with_context(email_preview_sample=True).display_name,
                            second.with_context(email_preview_sample=True).display_name)
        self.template.preview_journey_id = first
        preview_campaign = self.env["oducustomer.campaign"].browse(self.template.action_test()["res_id"])
        self.assertEqual(preview_campaign.journey_ids.profile_id, self.profile)
        first.attribute_overrides = {"amount": 999}
        self.assertEqual(self.template.preview_subject, "Alex / first / 999")
        (job,) = self.delivery.claim_batch()
        self.assertEqual(job["journey_values"], {"amount": "125.75"})
        self.assertEqual(job["event_values"], {"ref": "first"})
        self.assertEqual(self.env["oducustomer.delivery"].browse(job["id"]).campaign_id, preview_campaign)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.template.preview_profile_id = False
        self.template.preview_journey_id = False
        self.assertEqual(self.template.preview_subject, "Alex / {{event.ref}} / {{journey.amount}}")

    def test_money_preview_and_test_snapshot(self):
        source = self.campaign([dict(kind="wait", min_minutes=30, max_minutes=30), self.email()])
        source.action_schedule()
        sample = source.journey_ids
        sample.attribute_overrides = {"amount": 1234.5, "amount_currency": "EUR", "private": "unused"}
        self.profile.attributes = {"locale": "fr-FR"}
        self.template.write(dict(preview_profile_id=self.profile.id, preview_journey_id=sample.id,
                                 subject="{{journey.amount|money}}", body="<p>{{journey.amount|money:USD}}</p>"))
        self.assertEqual(self.template.preview_subject, "1 234,50 €")
        self.assertEqual(unescape(self.template.preview_body), "<p>1 234,50 $US</p>")
        self.template.action_test()
        self.profile.attributes = {"locale": "en_US"}
        self.assertEqual(self.template.preview_subject, "€1,234.50")
        sample.attribute_overrides = {"amount": 0}
        self.assertFalse(self.template.preview_subject)
        self.assertIn("$0.00", self.template.preview_body)
        job, = self.delivery.claim_batch()
        self.assertEqual(job["money_locale"], "fr-FR")
        self.assertEqual(job["journey_values"], {"amount": "1234.5", "amount_currency": "EUR"})

    def test_order_items_test_send_captures_visible_columns(self):
        source = self.campaign([dict(kind="wait", min_minutes=30, max_minutes=30), self.email()])
        source.action_schedule()
        sample = source.journey_ids
        sample.attribute_overrides = {"bill_currency": "EUR", "bill_lines": [
            {"product": "Pen & ink", "quantity": 2, "unit_price": 5, "line_total": 9, "cost": 1}]}
        self.template.write(dict(preview_profile_id=self.profile.id, preview_journey_id=sample.id,
                                 body="<p>{{journey.bill_lines|order_lines}}</p>"))
        self.assertIn("Pen &amp; ink", self.template.preview_body)
        self.template.action_test()
        sample.attribute_overrides = {}
        self.assertNotIn("<table", self.template.preview_body or "")
        job, = self.delivery.claim_batch()
        self.assertEqual(job["order_tables"], {"bill_lines": {"currency": "EUR", "items": [
            {"product": "Pen & ink", "quantity": 2, "unit_price": 5, "line_total": 9}]}})

    def test_design_blocks_preview_and_publication(self):
        blocks = self.env["oducustomer.design.block"]
        header, footer = blocks.create(
            [
                dict(name="Greeting", body="<p>Dear {{name}}</p>"),
                dict(name="Signature", body="<p>Contact us</p>"),
            ]
        )
        self.template.write(
            dict(
                preview_profile_id=self.profile.id,
                block_ids=[
                    Command.create(
                        dict(sequence=30, placement="after", block_id=footer.id)
                    ),
                    Command.create(
                        dict(sequence=10, placement="before", block_id=header.id)
                    ),
                    Command.create(
                        dict(sequence=20, placement="after", block_id=header.id)
                    ),
                ],
            )
        )
        alt = self.template.copy(dict(body="<p>Alternate</p>"))
        expected = "<p>Dear Alex</p><p>Hi</p><p>Dear Alex</p><p>Contact us</p>"
        self.assertEqual(self.template.preview_body, expected)
        campaign = self.campaign(
            steps=[dict(self.email(), alternate_id=alt.id)], track_engagement=True
        )
        campaign.action_schedule()
        published = expected.replace("Alex", "{{name}}")
        header.write(dict(body="<p>Welcome back</p>", active=False))
        self.assertIn("Welcome back", self.template.preview_body)
        self.assertIn("Welcome back", alt._composed_body())
        self.assertEqual(campaign.revision[0]["body"], published)
        self.assertEqual(
            campaign.revision[0]["experiment"]["body"],
            published.replace("Hi", "Alternate"),
        )

    def test_event_routes_rejoin_and_copy(self):
        other = self.profile.copy(
            dict(name="Else", email="else@example.test", external_id="else")
        )
        self.segment.profile_ids = [Command.link(other.id)]
        self.env["oducustomer.event"].track("alex-test", "route-1", "paid")
        campaign = self.campaign(
            [
                dict(kind="branch", predicate="event", branch_event="paid"),
                self.email(),
                self.email(),
                self.email(),
            ]
        )
        branch, yes, no, common = campaign.step_ids
        branch.write(dict(yes_id=yes.id, no_id=no.id))
        yes.next_id = common
        campaign.action_schedule()
        draft = campaign.copy()
        self.assertEqual(draft.step_ids[0].yes_id, draft.step_ids[1])
        self.assertEqual(draft.step_ids[1].next_id, draft.step_ids[3])
        jobs = self.delivery.claim_batch()
        self.assertEqual(len(jobs), 2)
        for job in jobs:
            self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
            self.delivery.finish(job["id"], job["claim"], "accepted")
        self.env["oducustomer.event"].track("else", "route-late", "paid")
        jobs = self.delivery.claim_batch()
        self.assertEqual(len(jobs), 2)
        for job in jobs:
            self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
            self.delivery.finish(job["id"], job["claim"], "accepted")
        self.assertFalse(self.delivery.claim_batch())
        for journey in campaign.journey_ids:
            positive = journey.profile_id == self.profile
            self.assertEqual(journey.state, "done")
            self.assertEqual(
                journey.visit_ids.mapped("position"), [1, 2 if positive else 3, 4]
            )
            self.assertEqual(journey.visit_ids[0].outcome, "yes" if positive else "no")

    def test_previous_email_click_and_end(self):
        campaign = self.campaign(
            [
                self.email(),
                dict(kind="wait", min_minutes=20, max_minutes=20),
                dict(kind="branch", predicate="click"),
                self.email(),
            ]
        )
        campaign.step_ids[2].yes_id = campaign.step_ids[3]
        campaign.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        self.delivery.finish(job["id"], job["claim"], "accepted")
        self.assertFalse(self.delivery.claim_batch())
        journey = campaign.journey_ids
        self.assertEqual(journey.position, 2)
        target = self.env["oducustomer.tracker"].create(
            dict(kind="click", delivery_id=job["id"], hits=1)
        )
        self.assertTrue(journey._branch_matches({"predicate": "click"}, set()))
        self.assertFalse(journey._branch_matches({"predicate": "open"}, set()))
        target.hits = 0
        journey.due = fields.Datetime.now()
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual((journey.state, journey.visit_ids[-1].outcome), ("done", "no"))
        target._record_hit()
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(len(campaign.delivery_ids), 1)

    def test_invalid_workflow(self):
        from odoo.exceptions import ValidationError

        campaign = self.campaign(
            [dict(kind="branch", predicate="event"), self.email(), self.email()]
        )
        branch, yes, no = campaign.step_ids
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        branch.write(dict(yes_id=yes.id, no_id=no.id))
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        branch.branch_event = "paid"
        no.next_id = branch
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        no.next_id = False
        yes.next_id = no
        branch.no_id = False
        yes.finish_here = True
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        other = self.campaign()
        with self.assertRaises(ValidationError):
            branch.no_id = other.step_ids

    def test_contact_calendar_window_and_fallback(self):
        campaign = self.campaign(
            [dict(kind="window", window_zone_source="contact", window_zone="Europe/Chisinau",
                  window_start="09:00", window_end="11:00"), self.email()],
            trigger="api",
        )
        campaign.action_schedule()
        step = campaign.revision[0]
        self.assertEqual(step["window"]["zone_source"], "contact")
        now = fields.Datetime.to_datetime("2026-12-07 07:30:00")
        journey = self.env["oducustomer.journey"].create(
            dict(campaign_id=campaign.id, profile_id=self.profile.id, state="waiting", due=now)
        )
        for attrs in ({}, {"timezone": ""}, {"timezone": ["UTC"]}, {"timezone": "Wrong/City"},
                      ["legacy"], {"timezone": "Europe/Chisinau"}):
            self.profile.attributes = attrs
            self.assertEqual(journey._window_due(step, now), now)
        self.profile.attributes = {"timezone": "America/New_York"}
        old_window = dict(step["window"])
        del old_window["zone_source"]
        self.assertEqual(journey._window_due({"window": old_window}, now), now)
        journey._advance(now)
        self.assertFalse(campaign.delivery_ids)
        self.assertEqual(journey.due, now.replace(hour=14, minute=0))
        journey._advance(journey.due)
        self.assertEqual(campaign.delivery_ids.profile_id, self.profile)

    def test_preview_window_for_contact_without_enrollment(self):
        campaign = self.campaign(
            [dict(kind="window", window_zone_source="contact", window_zone="Europe/Chisinau"),
             self.email()], trigger="api",
        )
        step = campaign.step_ids[0]
        action = step.action_preview_window()
        arrival = fields.Datetime.to_datetime("2026-12-07 07:30:45")
        for value, expected_source in (
            ("America/New_York", "contact"), (None, "missing"),
            ("Bad/Zone", "invalid"), (["UTC"], "invalid"),
        ):
            self.profile.attributes = {"timezone": value}
            preview = self.env[action["res_model"]].new(
                dict(step_id=step.id, profile_id=self.profile.id, arrival=arrival)
            )
            self.assertEqual(preview.source, expected_source)
            if value == "America/New_York":
                self.assertEqual((preview.status, preview.used_zone), ("wait", value))
                self.assertEqual(preview.local_time, "2026-12-07 09:00:00-05:00")
                self.assertEqual(preview.passes_at, arrival.replace(hour=14, minute=0, second=0))
            else:
                self.assertEqual((preview.status, preview.used_zone), ("open", "Europe/Chisinau"))
                self.assertEqual(preview.passes_at, arrival)
        self.profile.attributes = {"timezone": "America/New_York"}
        step.window_zone_source = "fixed"
        preview = self.env[action["res_model"]].new(
            dict(step_id=step.id, profile_id=self.profile.id, arrival=arrival)
        )
        self.assertEqual((preview.profile_zone, preview.source, preview.used_zone),
                         ("America/New_York", "fixed", "Europe/Chisinau"))
        self.assertFalse(campaign.journey_ids or campaign.delivery_ids)

    def test_signup_design_preserves_pending_confirmations(self):
        form = self.env["oducustomer.signup.form"].create(dict(name="Workshop", published=True))
        before = form._definition()
        form.write(dict(input_background="#ebf8ff", button_background="#164e63", header_text="Workshop team"))
        after = form._definition()
        self.assertEqual(after["version"], before["version"])
        self.assertEqual(after["appearance"]["colors"]["input_background"], "#ebf8ff")
        self.assertEqual(after["appearance"]["header"], "Workshop team")
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            form.input_text = "red;display:none"
        form.description = "A different workshop"
        self.assertNotEqual(form._definition()["version"], before["version"])

    def test_signup_logo_catalog_and_optional_url_mapping(self):
        import base64
        import hashlib
        from io import BytesIO
        from PIL import Image

        form = self.env["oducustomer.signup.form"].create(dict(name="Join", published=True))
        field = self.env["oducustomer.signup.field"].create(dict(form_id=form.id, name="Source", key="source"))
        previous = form._definition()
        self.assertNotIn("parameter", previous["fields"][0])
        field.url_parameter = "utm_campaign"
        definition = form._definition()
        self.assertNotEqual(previous["version"], definition["version"])
        self.assertIn("?utm_campaign=example", form.example_url)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            field.mandatory = True
        config = self.env.ref("oducustomer.service_config")
        image = BytesIO()
        Image.new("RGB", (800, 200)).save(image, "PNG")
        config.form_logo = base64.b64encode(image.getvalue()).decode()
        catalog = self.delivery.signup_catalog()
        binary = base64.b64decode(catalog["logo_data"])
        self.assertEqual(Image.open(BytesIO(binary)).size, (640, 160))
        self.assertEqual(catalog["frame"]["logo"], hashlib.sha256(binary).hexdigest())
        self.assertEqual(catalog["logo_type"], "image/png")
        self.assertNotIn("logo_data", self.delivery.signup_catalog(catalog["frame"]["logo"]))
        self.assertEqual(form._definition()["version"], definition["version"])
        config.form_logo = False
        self.assertFalse(self.delivery.signup_catalog()["frame"]["logo"])
        params = dict(form_key=form.public_key, version=definition["version"], email=self.profile.email)
        self.assertEqual(self.delivery.confirm_signup(**params, ticket="a"*64, attributes={"source": "spring"}), "confirmed")
        self.assertEqual(self.delivery.confirm_signup(**params, ticket="b"*64, attributes={}), "confirmed")
        self.assertEqual(self.profile.attributes["source"], "spring")

    def test_signup_source_funnel_handles_replay_and_confirmation_before_sync(self):
        form = self.env["oducustomer.signup.form"].create(dict(
            name="Webinar", published=True,
            field_ids=[Command.create(dict(name="Source", key="campaign_source", url_parameter="utm_campaign"))],
        ))
        tags = {"campaign_source": "spring"}
        spring = dict(ticket="a"*64, form_key=form.public_key, tags=tags)
        plain = dict(ticket="b"*64, form_key=form.public_key, tags={})
        for _ in range(2):
            self.delivery.service_settings(signup_submissions=[spring, plain, spring])
        def totals():
            return {r.source: (r.submitted, r.confirmed, r.entered) for r in form.source_stat_ids}
        label = "campaign_source = spring"
        self.assertEqual(totals(), {label: (1, 0, 0), "Untagged": (1, 0, 0)})
        params = dict(form_key=form.public_key, version=form._definition()["version"], email=self.profile.email)
        self.assertEqual(self.delivery.confirm_signup(**params, ticket=plain["ticket"], attributes={}), "confirmed")
        for _ in range(2):
            campaign = self.campaign(trigger="form", segment_id=False, signup_form_id=form.id)
            campaign.action_schedule()
        later = dict(spring, ticket="c"*64)
        for _ in range(2):
            self.assertEqual(self.delivery.confirm_signup(**params, ticket=later["ticket"], attributes=tags), "confirmed")
        self.delivery.service_settings(signup_submissions=[later, spring])
        self.assertEqual(self.delivery.confirm_signup(**params, ticket=spring["ticket"], attributes=tags), "confirmed")
        self.assertEqual(totals(), {label: (2, 2, 1), "Untagged": (1, 1, 0)})

    def test_signup_entry_source_survives_changes_and_repeat_confirmation(self):
        form = self.env["oducustomer.signup.form"].create(dict(
            name="Workshop", published=True,
            field_ids=[Command.create(dict(name="Source", key="source", url_parameter="utm_campaign")),
                       Command.create(dict(name="Company", key="company"))],
        ))
        campaign = self.campaign([
            dict(kind="branch", rule_ids=[Command.create(dict(source="signup", key="source", comparison="exists"))]),
            dict(kind="split", split_source="signup", split_key="source"),
            self.email(), self.email(),
        ], trigger="form", segment_id=False, signup_form_id=form.id)
        branch, split, spring, other = campaign.step_ids
        branch.write(dict(yes_id=split.id, no_id=other.id))
        split.write(dict(no_id=other.id, route_ids=[Command.create(dict(
            name="Spring", comparison="eq", value="spring & summer", target_id=spring.id))]))
        spring.finish_here = True
        campaign.action_schedule()
        params = dict(form_key=form.public_key, version=form._definition()["version"], email=self.profile.email)
        tagged = {"source": "spring & summer", "company": "Visible answer"}
        self.assertEqual(self.delivery.confirm_signup(**params, ticket="a"*64, attributes=tagged), "confirmed")
        journey = campaign.journey_ids
        original = dict(form="Workshop", url=form.public_url+"?utm_campaign=spring+%26+summer",
                        tags={"source": "spring & summer"})
        self.assertEqual(journey.signup_entry, original)
        for ticket in ("a", "b"):
            self.assertEqual(self.delivery.confirm_signup(**params, ticket=ticket*64, attributes={"source": "partner"}), "confirmed")
        self.assertEqual(self.profile.attributes["source"], "partner")
        self.assertEqual(campaign.journey_ids, journey)
        self.assertEqual(journey.signup_entry, original)
        plain_email = "plain-source@example.test"
        self.env["oducustomer.profile"].create(dict(name="Plain", external_id="plain-source", email=plain_email,
                                                    attributes={"source": "old"}))
        self.assertEqual(self.delivery.confirm_signup(**dict(params, email=plain_email), ticket="c"*64, attributes={}), "confirmed")
        plain = campaign.journey_ids - journey
        self.assertEqual(plain.signup_entry, dict(form="Workshop", url=form.public_url, tags={}))
        form.name = "Renamed"
        self.assertEqual(journey.entry_form_title, "Workshop")
        self.assertTrue(journey._matches_rules(campaign.revision[0]))
        self.assertFalse(plain._matches_rules(campaign.revision[0]))
        self.assertEqual(journey._named_path(campaign.revision[1])[1], "Spring")
        self.assertEqual(plain._named_path(campaign.revision[1])[1], "All others")

    def test_signup_confirmation_maps_fields_before_admission(self):
        form = self.env["oducustomer.signup.form"].create(dict(
            name="Webinar", published=True, field_ids=[
                Command.create(dict(name="Company", key="company", mandatory=True)),
                Command.create(dict(name="Role", key="role")),
            ],
        ))
        campaign = self.campaign(trigger="form", segment_id=False, signup_form_id=form.id)
        campaign.action_schedule()
        params = dict(form_key=form.public_key, version=form._definition()["version"],
                      ticket="1" * 64, email=self.profile.email, attributes={"company": "Acme"})
        self.profile.write(dict(subscribed=False, attributes={"role":"Editor"}))
        self.assertEqual(self.delivery.confirm_signup(**dict(params, attributes={})), "invalid")
        self.assertEqual(self.delivery.confirm_signup(**dict(params, attributes={"external_id":"id"})), "invalid")
        self.assertFalse(campaign.journey_ids)
        self.assertEqual(self.delivery.confirm_signup(**params), "confirmed")
        self.assertEqual(self.profile.attributes, {"company":"Acme","role":"Editor"})
        self.assertEqual(campaign.journey_ids.profile_id, self.profile)
        self.profile.subscribed = False
        self.assertEqual(self.delivery.confirm_signup(**params), "confirmed")
        self.assertFalse(self.profile.subscribed)
        self.assertEqual(len(campaign.journey_ids), 1)
        new = dict(params, email="new-signup@example.test", ticket="2"*64)
        self.assertEqual(self.delivery.confirm_signup(**new), "confirmed")
        self.assertEqual(len(campaign.journey_ids), 2)
        form.description = "Updated form"
        self.assertEqual(self.delivery.confirm_signup(**dict(new,ticket="3"*64)), "changed")
        form.published = False
        self.assertNotIn(form.public_key, self.delivery.signup_catalog()["forms"])
        with self.assertRaises(AccessError):
            self.delivery.with_user(self.env.ref("base.public_user")).confirm_signup(**params)

    def test_calendar_boundaries(self):
        from datetime import datetime
        from ..conditions import opening_minute

        # The nonexistent Sunday 02:15 window next opens the following Sunday.
        def first(now, days, start, end):
            return opening_minute(
                datetime.fromisoformat(now), "America/New_York", days, start, end
            )

        self.assertEqual(
            first("2026-03-08 06:55", (6,), 135, 150), datetime(2026, 3, 15, 6, 15)
        )
        self.assertEqual(
            first("2026-11-01 05:50", (6,), 90, 105), datetime(2026, 11, 1, 6, 30)
        )
        self.assertEqual(
            first("2026-12-05 05:59", (4,), 22 * 60, 60), datetime(2026, 12, 5, 5, 59)
        )
        self.assertEqual(
            first("2026-12-05 06:00", (4,), 22 * 60, 60), datetime(2026, 12, 12, 3, 0)
        )

    def test_until_scoped_click_and_copy(self):
        from odoo.exceptions import UserError, ValidationError

        c = self.campaign(
            [
                self.email(),
                self.email(),
                dict(kind="until", timeout_minutes=5),
                self.email(),
            ]
        )
        first, second, gate, followup = c.step_ids
        gate.write(
            dict(
                yes_id=followup.id,
                rule_ids=[
                    Command.create(
                        dict(source="message", message_id=first.id, metric="click")
                    )
                ],
            )
        )
        c.action_schedule()
        copied = c.copy()
        self.assertEqual(copied.step_ids[2].rule_ids.message_id, copied.step_ids[0])
        with self.assertRaises(UserError):
            gate.rule_ids.write({"negate": True})
        with self.assertRaises(ValidationError):
            copied.step_ids[2].rule_ids.message_id = copied.step_ids[-1]
            copied.action_schedule()
        sent = []
        for _ in range(2):
            (job,) = self.delivery.claim_batch()
            self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
            self.delivery.finish(job["id"], job["claim"], "accepted")
            sent.append(job["id"])
        self.assertFalse(self.delivery.claim_batch())
        j = c.journey_ids
        deadline = j.wait_deadline
        self.assertTrue(deadline)

        def click(delivery_id):
            self.env["oducustomer.tracker"].create(
                dict(delivery_id=delivery_id, kind="click")
            )._record_hit()

        click(sent[1])
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(j.wait_deadline, deadline)
        click(sent[0])
        (job,) = self.delivery.claim_batch()
        self.assertEqual(
            j.visit_ids.filtered(lambda v: v.position == 3).outcome, "matched"
        )
        self.assertFalse(j.wait_deadline)
        self.assertEqual(
            c.delivery_ids.filtered(lambda d: d.id == job["id"]).step_sequence, 4
        )

    def test_ordered_wait_tie_and_copy(self):
        from odoo.exceptions import UserError

        campaign = self.campaign(
            [self.email(), dict(kind="until", wait_mode="paths"), self.email()]
        )
        invite, gate, fallback = campaign.step_ids
        gate.no_id = fallback
        gate.route_ids = [
            Command.create(
                dict(
                    name="Clicked",
                    sequence=20,
                    target_id=fallback.id,
                    rule_ids=[
                        Command.create(
                            dict(source="message", metric="click", message_id=invite.id)
                        )
                    ],
                )
            ),
            Command.create(
                dict(
                    name="Registered",
                    sequence=10,
                    rule_ids=[Command.create(dict(source="event", key="registered"))],
                )
            ),
        ]
        campaign.action_schedule()
        draft = campaign.copy()
        first, second = draft.step_ids[1]._ordered_wait_paths()
        self.assertEqual(second.rule_ids.message_id, draft.step_ids[0])
        self.assertEqual(second.target_id, draft.step_ids[2])
        first.sequence = 30
        draft.action_schedule()
        self.assertEqual(draft.revision[1]["wait_paths"][0]["name"], "Clicked")
        with self.assertRaises(UserError):
            gate.route_ids[0].rule_ids.write({"negate": True})
        for job in self.delivery.claim_batch():
            self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
            self.delivery.finish(job["id"], job["claim"], "accepted")
        self.assertFalse(self.delivery.claim_batch())
        for delivery in (campaign | draft).delivery_ids:
            self.env["oducustomer.tracker"].create(
                dict(delivery_id=delivery.id, kind="click")
            )._record_hit()
        self.env["oducustomer.event"].track(
            self.profile.external_id, "registration", "registered"
        )
        self.assertEqual(len(self.delivery.claim_batch()), 1)
        for c, name in [(campaign, "Registered"), (draft, "Clicked")]:
            visit = c.journey_ids.visit_ids.filtered(lambda v: v.position == 2)
            self.assertEqual((visit.outcome, visit.route_name), ("matched", name))
            winner = c.step_ids[1].route_ids.filtered(lambda r: r.name == name)
            self.assertEqual(
                self.refreshed_graph(c)["nodes"][1]["passed_counts"],
                {winner._port(): 1},
            )
            self.assertFalse(c.journey_ids.wait_deadline)
        self.assertEqual(len(campaign.delivery_ids), 1)
        self.assertEqual(len(draft.delivery_ids), 2)

    def test_ordered_wait_validates_paths_and_recovers_after_deadline(self):
        from odoo.exceptions import ValidationError

        c = self.campaign(
            [dict(kind="until", wait_mode="paths", timeout_minutes=1), self.email()]
        )
        gate, reminder = c.step_ids
        gate.no_id = reminder
        with self.assertRaises(ValidationError):
            c.action_schedule()
        gate.route_ids = [Command.create(dict(name="Registered"))]
        with self.assertRaises(ValidationError):
            c.action_schedule()
        gate.route_ids.rule_ids = [
            Command.create(dict(source="event", key="registered"))
        ]
        gate.route_ids = [
            Command.create(
                dict(
                    name="registered",
                    rule_ids=[Command.create(dict(source="event", key="late"))],
                )
            )
        ]
        with self.assertRaises(ValidationError):
            c.action_schedule()
        gate.route_ids[1].name = "Late"
        c.action_schedule()
        self.assertFalse(self.delivery.claim_batch())
        j = c.journey_ids
        self.assertTrue(j.wait_deadline)
        j.wait_deadline = fields.Datetime.now() - timedelta(seconds=2)
        self.env["oducustomer.event"].track(
            self.profile.external_id, "registration", "registered"
        )
        self.assertEqual(len(self.delivery.claim_batch()), 1)
        self.assertEqual(j.visit_ids[0].outcome, "timeout")
        self.assertFalse(j.visit_ids[0].route_name)
        self.assertEqual(
            self.refreshed_graph(c)["nodes"][0]["passed_counts"], {"timeout": 1}
        )
        self.assertFalse(j.wait_deadline)

    def test_elapsed_path_restart_and_priority(self):
        for timer_first in (True, False):
            c = self.campaign(
                [
                    dict(kind="until", wait_mode="paths", timeout_minutes=3),
                    self.email(),
                ],
                trigger="event",
                trigger_event="enter-timer",
            )
            gate, mail = c.step_ids
            gate.route_ids = [
                Command.create(
                    dict(
                        name="Timer",
                        sequence=1 if timer_first else 3,
                        wait_kind="elapsed",
                        elapsed_minutes=4,
                        target_id=mail.id,
                    )
                ),
                Command.create(
                    dict(
                        name="Signal",
                        sequence=2,
                        rule_ids=[
                            Command.create(
                                dict(source="event", key="signal-" + str(c.id))
                            )
                        ],
                    )
                ),
            ]
            timer = gate.route_ids.filtered(lambda r: r.wait_kind == "elapsed")
            with self.assertRaises(ValidationError):
                c.action_schedule()
            timer.elapsed_minutes = 2
            c.action_schedule()
            self.env["oducustomer.event"].track(
                self.profile.external_id, f"enter-{c.id}", "enter-timer"
            )
            j = c.journey_ids
            now = fields.Datetime.now()
            j._advance(now)
            self.env.flush_all()
            self.env.invalidate_all()
            j._advance(now + timedelta(seconds=119))
            self.assertEqual(j.due, now + timedelta(minutes=2))
            self.assertFalse(j.visit_ids)
            self.assertEqual(self.refreshed_graph(c)["nodes"][0]["passed_counts"], {})
            self.env["oducustomer.event"].track(
                self.profile.external_id, f"signal-{c.id}", f"signal-{c.id}"
            )
            j._advance(now + timedelta(minutes=4))
            self.assertEqual(
                j.visit_ids[0].route_name, "Timer" if timer_first else "Signal"
            )
            self.assertEqual(
                self.refreshed_graph(c)["nodes"][0]["passed_counts"],
                {gate._ordered_wait_paths()[0]._port(): 1},
            )

    def test_segment_reentry_records_rapid_changes_and_consent(self):
        campaign = self.campaign(trigger="segment", segment_frequency="each_entry")
        once = self.campaign(trigger="segment")
        campaign.action_schedule()
        once.action_schedule()
        ledger = self.env["oducustomer.segment.entry"]

        def toggle(command):
            self.segment.write({"profile_ids": [command(self.profile.id)]})

        toggle(Command.unlink)
        toggle(Command.link)
        toggle(Command.link)
        campaign._record_segment_edges(self.profile)
        ledger._consume_page()
        self.assertEqual(
            sorted(campaign.journey_ids.mapped("segment_entry_number")), [1, 2]
        )
        self.assertTrue(all(campaign.journey_ids.mapped("segment_entered_at")))
        toggle(Command.unlink)
        self.profile.subscribed = False
        toggle(Command.link)
        self.profile.subscribed = True
        campaign._record_segment_edges(self.profile)
        self.assertFalse(ledger._consume_page())
        toggle(Command.unlink)
        toggle(Command.link)
        self.profile.subscribed = False
        ledger._consume_page()
        self.profile.subscribed = True
        self.profile.write({"segment_ids": [Command.unlink(self.segment.id)]})
        self.profile.write({"segment_ids": [Command.link(self.segment.id)]})
        ledger._consume_page()
        self.assertEqual(
            sorted(campaign.journey_ids.mapped("segment_entry_number")), [1, 2, 5]
        )
        once._enroll(self.profile)
        self.assertEqual(len(once.journey_ids), 1)

    def test_segment_reentry_interval_uses_last_admitted_membership_time(self):
        campaign = self.campaign(
            trigger="segment",
            segment_frequency="each_entry",
            segment_reentry_days=7,
            exit_on_segment_leave=True,
        )
        campaign.action_schedule()
        ledger = self.env["oducustomer.segment.entry"]
        start = fields.Datetime.now() - timedelta(days=30)

        def record(offset, *, first=False):
            if not first:
                self.segment.write({"profile_ids": [Command.unlink(self.profile.id)]})
                self.segment.write({"profile_ids": [Command.link(self.profile.id)]})
            entry = ledger.search(
                [("campaign_id", "=", campaign.id)], order="number desc", limit=1
            )
            entry.entered_at = start + offset
            entry.flush_recordset(["entered_at"])
            return entry

        record(timedelta(0), first=True)
        second = record(timedelta(days=7, seconds=-1))
        third = record(timedelta(days=7))
        # A concurrent worker that skipped the first locked entry must defer both later decisions.
        consent = (
            self.env["oducustomer.profile"]
            ._search(campaign._segment_consent_domain())
            .select()
        )
        self.assertEqual(
            ledger._spaced_entries(campaign, (second | third).ids, consent), ([], [])
        )
        ledger._consume_page()
        self.assertEqual(
            sorted(campaign.journey_ids.mapped("segment_entry_number")), [1, 3]
        )
        self.assertEqual(
            campaign.journey_ids.filtered(
                lambda j: j.segment_entry_number == 1
            ).exit_reason,
            "segment",
        )
        record(timedelta(days=14, seconds=-1))
        ledger._consume_page()
        campaign._record_segment_edges(self.profile)
        self.assertFalse(ledger._consume_page())
        self.assertEqual(len(campaign.journey_ids), 2)
        record(timedelta(days=14))
        ledger._consume_page()
        self.assertEqual(
            sorted(campaign.journey_ids.mapped("segment_entry_number")), [1, 3, 5]
        )

        activity = self.env["oducustomer.profile.activity"].search(
            [("profile_id", "=", self.profile.id), ("kind", "=", "reentry_skipped")],
            order="occurred_at",
        )
        self.assertEqual(activity.campaign_id, campaign)
        self.assertEqual(activity.mapped("skipped_interval_days"), [7, 7])
        deadlines = [start + timedelta(days=n) for n in (7, 14)]
        self.assertEqual(activity.mapped("next_entry_at"), deadlines)
        self.assertEqual(
            activity.mapped("occurred_at"), [d - timedelta(seconds=1) for d in deadlines]
        )
        self.assertFalse(activity.journey_id or activity.delivery_id)

    def test_segment_reentry_interval_consent_and_default(self):
        limited = self.campaign(
            trigger="segment", segment_frequency="each_entry", segment_reentry_days=7
        )
        unlimited = self.campaign(trigger="segment", segment_frequency="each_entry")
        with self.assertRaises(CheckViolation):
            with self.env.cr.savepoint():
                unlimited.segment_reentry_days = -1
                unlimited.flush_recordset()
        self.profile.subscribed = False
        limited.action_schedule()
        unlimited.action_schedule()
        self.profile.subscribed = True
        ledger = self.env["oducustomer.segment.entry"]

        def reenter():
            self.segment.write({"profile_ids": [Command.unlink(self.profile.id)]})
            self.segment.write({"profile_ids": [Command.link(self.profile.id)]})

        reenter()
        self.profile.subscribed = False
        ledger._consume_page()
        self.profile.subscribed = True
        reenter()
        reenter()
        ledger._consume_page()
        self.assertEqual(limited.journey_ids.mapped("segment_entry_number"), [3])
        self.assertEqual(
            sorted(unlimited.journey_ids.mapped("segment_entry_number")), [3, 4]
        )
        history = self.env["oducustomer.profile.activity"].search(
            [("profile_id", "=", self.profile.id), ("kind", "=", "reentry_skipped")]
        )
        self.assertEqual(len(history), 1)
        self.assertEqual(history.campaign_id, limited)
        with self.assertRaises(UserError):
            limited.segment_reentry_days = 3

    def test_segment_exit_wait_and_quick_return(self):
        def publish(frequency, exit_on_leave):
            campaign = self.campaign(
                [dict(kind="wait", min_minutes=30, max_minutes=30), self.email()],
                trigger="segment",
                segment_frequency=frequency,
                exit_on_segment_leave=exit_on_leave,
            )
            campaign.action_schedule()
            return campaign

        once = publish("once", True)
        recurring = publish("each_entry", True)
        keep = publish("each_entry", False)
        self.delivery.claim_batch(include_progress=True)
        old = recurring.journey_ids
        self.assertEqual(old.parked_step, 1)
        self.segment.write({"profile_ids": [Command.unlink(self.profile.id)]})
        self.segment.write({"profile_ids": [Command.link(self.profile.id)]})
        self.delivery.claim_batch(include_progress=True)
        self.assertEqual(old.state, "exit")
        self.assertEqual(old.exit_reason, "segment")
        self.assertEqual(old.ended_at, old.segment_entry_id.left_at)
        self.assertEqual(old.parked_step, 0)
        self.assertEqual(once.journey_ids.state, "exit")
        self.assertEqual((recurring.journey_ids - old).state, "waiting")
        self.assertEqual(keep.journey_ids.mapped("state"), ["waiting", "waiting"])
        self.assertFalse((once | recurring | keep).delivery_ids)

    def test_step_exit_summary_counts_contacts_across_reentry(self):
        campaign = self.campaign(
            [
                dict(
                    kind="wait", label="Payment window", min_minutes=30, max_minutes=30
                ),
                self.email(),
            ],
            trigger="segment",
            segment_frequency="each_entry",
            exit_on_segment_leave=True,
        )
        campaign.action_schedule()
        self.delivery.claim_batch(include_progress=True)
        self.assertIsNone(campaign.workflow_graph()["nodes"][0]["exited_count"])
        for i in range(2):
            self.segment.write({"profile_ids": [Command.unlink(self.profile.id)]})
            self.delivery.claim_batch(include_progress=True)
            if i == 0:
                self.segment.write({"profile_ids": [Command.link(self.profile.id)]})
                self.delivery.claim_batch(include_progress=True)
        self.assertEqual(
            campaign.journey_ids.mapped("exit_step_display"), ["1 · Payment window"] * 2
        )
        self.assertEqual(
            [n["exited_count"] for n in self.refreshed_graph(campaign)["nodes"]], [1, 0]
        )
        rows = self.env["oducustomer.exit.contact"].search(
            [("campaign_id", "=", campaign.id), ("step_number", "=", 1)]
        )
        self.assertEqual((rows.profile_id, rows.exits), (self.profile, 2))
        self.assertEqual(rows.action_open_contact()["res_id"], self.profile.id)
        self.assertEqual(rows.last_exit, max(campaign.journey_ids.mapped("ended_at")))
        # An interval closed before its first worker turn has no visited card.
        self.segment.write({"profile_ids": [Command.link(self.profile.id)]})
        self.segment.write({"profile_ids": [Command.unlink(self.profile.id)]})
        self.delivery.claim_batch(include_progress=True)
        latest = campaign.journey_ids.sorted("id")[-1]
        self.assertEqual(latest.state, "exit")
        self.assertFalse(latest.exit_step_display)
        self.assertEqual(rows.exits, 2)

    def test_exit_reason_snapshot_and_contact_list(self):
        campaign = self.campaign(
            [dict(kind="wait", min_minutes=30, max_minutes=30), self.email()]
        )
        campaign.action_schedule()
        journeys = self.env["oducustomer.journey"]
        for day, reason, step in [
            (1, "segment", 1),
            (2, "segment", 1),
            (3, "goal", 1),
            (4, False, 1),
            (5, "consent", 2),
            (6, "recipient", 0),
        ]:
            journeys.create(
                dict(
                    campaign_id=campaign.id,
                    profile_id=self.profile.id,
                    state="exit",
                    due=fields.Datetime.now(),
                    exit_step=step,
                    exit_reason=reason,
                    entry_date=f"2026-01-{day:02d}",
                )
            )
        nodes = self.refreshed_graph(campaign)["nodes"]
        self.assertEqual(nodes[0]["exited_count"], 1)
        self.assertEqual(
            {r["key"]: r["count"] for r in nodes[0]["exit_reasons"]},
            dict(segment=1, goal=1, unknown=1),
        )
        self.assertEqual([r["key"] for r in nodes[1]["exit_reasons"]], ["consent"])
        rows = self.env["oducustomer.exit.contact"].search(
            [("campaign_id", "=", campaign.id), ("step_number", "=", 1)]
        )
        self.assertEqual(rows.exits, 4)
        self.assertEqual(set(rows.reason_codes), {"segment", "goal", "unknown"})
        self.assertIn("Reason not recorded", rows.reason_names)
        for reason, count in (
            ("segment", 2),
            ("goal", 1),
            ("unknown", 1),
            ("consent", 0),
        ):
            action = campaign.action_exit_journeys(1, reason)
            matches = journeys.search(action["domain"])
            self.assertEqual(len(matches), count)
            for record in matches:
                self.assertEqual(record.action_path()["res_id"], record.id)
                self.assertEqual(
                    record.exit_reason, False if reason == "unknown" else reason
                )
                self.assertEqual((record.campaign_id, record.exit_step), (campaign, 1))
        with self.assertRaises(UserError):
            campaign.action_exit_journeys(0, "goal")
        with self.assertRaises(UserError):
            campaign.action_exit_journeys(1, "invalid")
        summary = self.env["oducustomer.workflow.summary"].search(
            [("campaign_id", "=", campaign.id)]
        )
        summary.payload = {"exits": {"1": 1}}
        self.assertIsNone(campaign.workflow_graph()["nodes"][0]["exit_reasons"])

    def test_exit_segment_during_pause_and_drain(self):
        paused = self.campaign(trigger="segment", exit_on_segment_leave=True)
        finishing = self.campaign(trigger="segment", exit_on_segment_leave=True)
        for c in (paused, finishing):
            c.action_schedule()
        jobs = self.delivery.claim_batch(include_progress=True)["jobs"]
        self.assertEqual(len(jobs), 2)
        paused.action_pause_automation()
        self._stop_automation(finishing, "finish")
        self.segment.write({"profile_ids": [Command.unlink(self.profile.id)]})
        self.segment.write({"profile_ids": [Command.link(self.profile.id)]})
        paused.action_resume_automation()
        for job in jobs:
            self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
        for c in (paused, finishing):
            self.assertEqual(c.journey_ids.exit_reason, "segment")
            self.assertEqual(c.delivery_ids.state, "skipped")

    def test_segment_exit_claim_draft_and_authorized_receipt(self):
        def publish(mode):
            campaign = self.campaign(
                [dict(self.email(), send_mode=mode), self.email()],
                trigger="segment",
                exit_on_segment_leave=True,
            )
            campaign.action_schedule()
            return campaign

        claimed = publish("auto")
        authorized = publish("auto")
        draft = publish("draft")
        batch = self.delivery.claim_batch(include_progress=True)["jobs"]
        jobs = {job["id"]: job["claim"] for job in batch}
        d = authorized.delivery_ids
        self.assertTrue(self.delivery.authorize_send(d.id, jobs[d.id]))
        self.segment.write({"profile_ids": [Command.unlink(self.profile.id)]})
        before = claimed.delivery_ids
        self.assertFalse(self.delivery.authorize_send(before.id, jobs[before.id]))
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_marketer").id)
        ]
        draft.delivery_ids.with_user(self.user).action_approve_email()
        self.delivery.finish(d.id, jobs[d.id], "accepted")
        self.delivery.claim_batch(include_progress=True)
        for campaign in (claimed, authorized, draft):
            self.assertEqual(campaign.journey_ids.exit_step, 1)
            self.assertEqual(campaign.journey_ids.exit_reason, "segment")
            self.assertEqual(campaign.journey_ids.state, "exit")
            self.assertEqual(len(campaign.delivery_ids), 1)
        self.assertEqual(d.state, "accepted")
        self.assertEqual(
            (before | draft.delivery_ids).mapped("state"), ["skipped", "skipped"]
        )

    def test_segment_exit_during_own_step(self):
        campaign = self.campaign(
            [
                dict(
                    kind="segment_update",
                    target_segment_id=self.segment.id,
                    membership_action="remove",
                ),
                self.email(),
            ],
            trigger="segment",
            exit_on_segment_leave=True,
        )
        campaign.action_schedule()
        self.delivery.claim_batch(include_progress=True)
        self.assertEqual(campaign.journey_ids.exit_reason, "segment")
        self.assertEqual(
            campaign.journey_ids.visit_ids.mapped("outcome"), ["segment_removed"]
        )
        self.assertFalse(campaign.delivery_ids)

    def test_dynamic_segment_reentry_and_rule_changes(self):
        campaign = self.campaign(trigger="segment", segment_frequency="each_entry")
        campaign.segment_id = self.env["oducustomer.segment"].create(
            dict(
                name="Risk", kind="domain", attribute_key="risk", attribute_value="high"
            )
        )
        campaign.action_schedule()
        for value in ("high", "low", "high", "high"):
            self.profile.attributes = {"risk": value}
        campaign.segment_id.attribute_value = "low"
        campaign.segment_id.attribute_value = "high"
        self.env["oducustomer.segment.entry"]._consume_page()
        self.assertEqual(
            sorted(campaign.journey_ids.mapped("segment_entry_number")), [1, 2, 3]
        )

    def test_segment_action_does_not_restart_its_own_workflow(self):
        campaign = self.campaign(
            [
                dict(
                    kind="segment_update",
                    target_segment_id=self.segment.id,
                    membership_action=action,
                )
                for action in ("remove", "add")
            ],
            trigger="segment",
            segment_frequency="each_entry",
        )
        campaign.action_schedule()
        self.delivery.claim_batch(include_progress=True)
        self.delivery.claim_batch(include_progress=True)
        self.assertEqual(len(campaign.journey_ids), 1)
        intervals = self.env["oducustomer.segment.entry"].search(
            [("campaign_id", "=", campaign.id)], order="number"
        )
        self.assertEqual(intervals.mapped("number"), [1, 2])
        self.assertEqual(intervals[1].source_journey_id, campaign.journey_ids)
        self.assertFalse(intervals[1].pending)

    def test_manual_segment_action(self):
        segment = self.env["oducustomer.segment"].create(
            dict(name="Qualified", kind="domain")
        )

        def action(operation, **extra):
            return dict(
                kind="segment_update",
                target_segment_id=segment.id,
                membership_action=operation,
                **extra,
            )

        c = self.campaign(
            [action("add"), action("add"), action("remove", condition_event="never")]
        )
        with self.assertRaises(ValidationError):
            c.action_schedule()
        segment.kind = "manual"
        c.action_schedule()
        self.delivery.claim_batch()
        self.assertIn(segment, self.profile.segment_ids)
        self.assertEqual(
            c.journey_ids.visit_ids.mapped("outcome"),
            ["segment_added", "segment_added", "skipped"],
        )
        removal = self.campaign([action("remove"), action("remove")])
        removal.action_schedule()
        self.delivery.claim_batch()
        self.assertNotIn(segment, self.profile.segment_ids)
        self.assertIn(self.segment, self.profile.segment_ids)
        self.assertTrue(self.profile.subscribed)
        self.assertEqual(
            removal.journey_ids.visit_ids.mapped("outcome"), ["segment_removed"] * 2
        )
        converted = self.campaign([action("add")])
        converted.action_schedule()
        segment.kind = "domain"
        self.delivery.claim_batch()
        self.assertEqual(converted.journey_ids.visit_ids.outcome, "skipped")

    def test_trigger_time_parsing(self):
        from datetime import datetime
        from ..conditions import event_time_target

        def target(value, offset=0):
            return event_time_target({"starts_at": value}, "starts_at", offset)

        reference = datetime(2026, 12, 7, 12)
        self.assertEqual(target("2026-12-07T13:00:00Z", -60), reference)
        self.assertEqual(target("2026-12-07T07:00:00-05:00"), reference)
        self.assertEqual(target("2026-12-07T13:30:00+02:00", 30), reference)
        self.assertEqual(
            target("2026-12-07T12:00:00.001Z"), reference + timedelta(seconds=1)
        )
        for value in [
            False,
            {},
            None,
            "tomorrow",
            "2026-12-07",
            "2026-12-07T12:00:00",
            "2026-02-31T12:00:00Z",
            "2026-12-07T12:00:00+04:65",
            "0001-01-01T00:00:00+12:00",
        ]:
            with self.subTest(value=value):
                self.assertIsNone(target(value))

    def test_trigger_time_deadline_and_first_event(self):
        from odoo.exceptions import ValidationError

        campaign = self.campaign(
            [dict(kind="until", wait_mode="paths", timeout_minutes=1), self.email()],
            trigger="event",
            trigger_event="registered",
        )
        gate, mail = campaign.step_ids
        gate.route_ids = [
            Command.create(
                dict(
                    name="Reminder due",
                    wait_kind="event_time",
                    time_direction="before",
                    time_minutes=60,
                    target_id=mail.id,
                )
            )
        ]
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        gate.route_ids.time_key = "starts_at"
        campaign.action_schedule()
        draft = campaign.copy()
        draft.trigger = "api"
        with self.assertRaises(ValidationError):
            draft.action_schedule()
        now = fields.Datetime.now()
        deadline = now + timedelta(minutes=1)
        events = self.env["oducustomer.event"]
        events.track(
            self.profile.external_id,
            "first-registration",
            "registered",
            {"starts_at": (deadline + timedelta(hours=1)).isoformat() + "Z"},
        )
        journey = campaign.journey_ids
        journey._advance(now)
        self.assertEqual((journey.wait_deadline, journey.due), (deadline, deadline))
        events.track(
            self.profile.external_id,
            "other-event",
            "unrelated",
            {"starts_at": "2000-01-01T00:00:00Z"},
        )
        journey._advance(now + timedelta(seconds=59))
        self.assertFalse(campaign.delivery_ids)
        journey._advance(deadline + timedelta(seconds=10))
        self.assertEqual(journey.visit_ids[0].route_name, "Reminder due")
        self.assertEqual(len(campaign.delivery_ids), 1)

    def test_late_trigger_time_loses_to_timeout_after_restart(self):
        c = self.campaign(
            [dict(kind="until", wait_mode="paths", timeout_minutes=1), self.email()],
            trigger="event",
            trigger_event="registered",
        )
        gate, mail = c.step_ids
        gate.no_id = mail
        gate.route_ids = [
            Command.create(
                dict(name="Timed path", wait_kind="event_time", time_key="starts_at")
            )
        ]
        c.action_schedule()
        now = fields.Datetime.now()
        self.env["oducustomer.event"].track(
            self.profile.external_id,
            "future",
            "registered",
            {"starts_at": (now + timedelta(seconds=61)).isoformat() + "Z"},
        )
        j = c.journey_ids
        j._advance(now)
        self.assertEqual(j.due, now + timedelta(seconds=60))
        j._advance(now + timedelta(seconds=62))
        self.assertEqual(j.visit_ids[0].outcome, "timeout")
        self.assertEqual(len(c.delivery_ids), 1)

    def test_event_payload_groups_timeout_and_late_event(self):
        from odoo.exceptions import ValidationError

        c = self.campaign(
            [dict(kind="until", timeout_minutes=1), self.email()],
            trigger="event",
            trigger_event="started",
        )
        gate, mail = c.step_ids
        self.profile.attributes = {"tier": "pro"}
        gate.write(
            dict(
                no_id=mail.id,
                rule_ids=[
                    Command.create(r)
                    for r in [
                        dict(source="entry", key="order", value="7"),
                        dict(source="event", key="paid"),
                        dict(group_no=2, source="profile", key="tier", value="free"),
                    ]
                ],
            )
        )
        c.action_schedule()
        events = self.env["oducustomer.event"]
        events.track(self.profile.external_id, "start-proof", "started", {"order": 7})
        with self.assertRaises(ValidationError):
            events.track(
                self.profile.external_id, "start-proof", "started", {"order": 8}
            )
        self.assertFalse(self.delivery.claim_batch())
        j = c.journey_ids
        self.assertEqual(j.entry_event_id.payload, {"order": 7})
        j.wait_deadline = fields.Datetime.now() - timedelta(seconds=5)
        events.track(self.profile.external_id, "late-proof", "paid")
        self.assertEqual(len(self.delivery.claim_batch()), 1)
        self.assertEqual(j.visit_ids[0].outcome, "timeout")
        self.assertFalse(j.wait_deadline)

    def test_request_attributes_and_action_conditions(self):
        from odoo.exceptions import ValidationError

        c = self.campaign(
            [
                dict(
                    self.email(),
                    rule_ids=[
                        Command.create(dict(source="journey", key="locale", value="pl"))
                    ],
                ),
                dict(
                    self.email(),
                    rule_ids=[
                        Command.create(
                            dict(source="segment", segment_id=self.segment.id)
                        )
                    ],
                ),
            ],
            trigger="api",
        )
        c.action_schedule()
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_api_sender").id)
        ]
        api = self.env["oducustomer.send.request"].with_user(self.user)
        api.send(c.id, "attrs", attributes={"locale": "ru"})
        with self.assertRaises(ValidationError):
            api.send(c.id, "attrs", attributes={"locale": "pl"})
        (job,) = self.delivery.claim_batch()
        self.assertEqual(c.delivery_ids.step_sequence, 2)

    def test_branch_contacts_count_distinct_profiles_by_published_output(self):
        c = self.campaign(
            [
                dict(
                    kind="branch",
                    rule_ids=[
                        Command.create(
                            dict(source="journey", key="tier", comparison="exists")
                        )
                    ],
                ),
                dict(kind="split", split_source="journey", split_key="tier"),
                dict(kind="send_event", emitted_name="branch-complete"),
            ],
            trigger="api",
        )
        branch, split, end = c.step_ids
        branch.yes_id = split
        split.write(
            dict(
                no_id=end.id,
                route_ids=[
                    Command.create(
                        dict(name="All others", value="pro", target_id=end.id)
                    ),
                    Command.create(
                        dict(name="Empty path", value="empty", target_id=end.id)
                    ),
                ],
            )
        )
        self.assertIsNone(self.refreshed_graph(c)["nodes"][0]["passed_counts"])
        c.action_schedule()
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_api_sender").id)
        ]
        sender = self.env["oducustomer.send.request"].with_user(self.user)
        for i, attrs in enumerate(
            [{"tier": "pro"}, {"tier": "pro"}, {"tier": "trial"}, {}]
        ):
            sender.send(
                c.id, f"branch-test-{i}", self.profile.external_id, attributes=attrs
            )
        self.delivery.claim_batch()
        self.assertEqual(set(c.journey_ids.mapped("state")), {"done"})
        first_port = split.route_ids[0]._port()
        nodes = self.refreshed_graph(c)["nodes"]
        self.assertEqual(nodes[0]["passed_contacts"], 1)
        self.assertEqual(nodes[1]["passed_contacts"], 1)
        self.assertEqual(nodes[0]["passed_counts"], {"yes": 1, "no": 1})
        self.assertEqual(nodes[1]["passed_counts"], {first_port: 1, "otherwise": 1})
        self.assertIsNone(nodes[2]["passed_counts"])
        report = self.env["oducustomer.branch.contact"]
        with self.assertRaises(AccessError):
            report.with_user(self.user).search([])
        domain = [("campaign_id", "=", c.id), ("step_number", "=", 2)]
        named = report.search(domain + [("branch_port", "=", first_port)])
        self.assertEqual((named.profile_id, named.passages), (self.profile, 2))
        self.assertEqual(named.action_open_contact()["res_id"], self.profile.id)
        self.assertTrue(named.first_passed <= named.last_passed)
        self.assertEqual(
            report.search(domain + [("branch_port", "=", "otherwise")]).passages, 1
        )
        self.assertFalse(
            report.search(domain + [("branch_port", "=", split.route_ids[1]._port())])
        )

    def test_numeric_attribute_comparisons(self):
        from ..conditions import matches_attribute

        def match(actual, op, threshold="100.00", upper="150.50"):
            return matches_attribute({"total": actual}, dict(key="total", op=op, value=threshold, upper=upper))

        for op, expected in {
            "lt": [True, False, False], "lte": [True, True, False],
            "gt": [False, False, True], "gte": [False, True, True],
            "num_eq": [False, True, False],
        }.items():
            self.assertEqual([match(v, op) for v in (99.99, "100,00", 100.01)], expected)
        for actual in [100, "150.50", 125]:
            self.assertTrue(match(actual, "between"))
        for actual in [None, False, True, {}, [101], "", "USD 125", "NaN", "1,000.00", float("inf")]:
            self.assertFalse(match(actual, "lte"))
        self.assertTrue(match("-0.01", "lt", "0"))
        self.assertTrue(match("9007199254740993", "gt", "9007199254740992"))
        self.assertFalse(match("150.50000000000001", "between"))
        self.assertFalse(match("100.0", "eq", "100"))
        self.assertTrue(match("item 100", "contains", "100"))

    def test_numeric_branch_split_publication_and_priority(self):
        c = self.campaign([dict(kind="branch"), dict(kind="split", split_source="journey", split_key="total"),
                           self.email(), self.email(), self.email()])
        branch, split, high, mid, other = c.step_ids
        c.step_ids[2:].write(dict(finish_here=True))
        branch.write(dict(yes_id=split.id, no_id=other.id, rule_ids=[
            Command.create(dict(source="journey", key="total", comparison="gte", value="100 USD"))]))
        split.write(dict(no_id=other.id, route_ids=[
            Command.create(dict(name="High", comparison="gt", value="150.50", target_id=high.id)),
            Command.create(dict(name="Mid", comparison="between", value="100", upper_value="99", target_id=mid.id))]))
        with self.assertRaisesRegex(ValidationError, "numeric comparison"):
            c.action_schedule()
        branch.rule_ids.value = "100,00"
        with self.assertRaisesRegex(ValidationError, "upper bound"):
            c.action_schedule()
        split.route_ids[1].upper_value = "150,50"
        c.action_schedule()
        self.assertEqual(c.revision[0]["rules"][0]["value"], "100.00")
        self.assertEqual(c.revision[1]["routes"][1]["rules"][0]["upper"], "150.50")
        self.assertEqual(c.copy().step_ids[1].route_ids[1].upper_value, "150,50")
        journey = c.journey_ids
        for amount, yes, path in [(None, False, "All others"), (99, False, "All others"),
                                  (100, True, "Mid"), (150.50, True, "Mid"), (151, True, "High")]:
            journey.attribute_overrides = {"total": amount}
            self.assertEqual(journey._matches_rules(c.revision[0]), yes)
            self.assertEqual(journey._named_path(c.revision[1])[1], path)

    def test_multi_split_priority_copy_and_fallback(self):
        from odoo.exceptions import UserError

        c = self.campaign(
            [
                dict(kind="split", split_key="tier"),
                self.email(),
                self.email(),
                self.email(),
            ]
        )
        split, first, second, other = c.step_ids
        c.step_ids[1:].write(dict(finish_here=True))
        split.write(
            dict(
                no_id=other.id,
                route_ids=[
                    Command.create(
                        dict(
                            name="Pro",
                            comparison="contains",
                            value="pro",
                            target_id=first.id,
                        )
                    ),
                    Command.create(
                        dict(
                            name="Known tier", comparison="exists", target_id=second.id
                        )
                    ),
                ],
            )
        )
        c.action_schedule()
        copied = c.copy()
        self.assertEqual(
            copied.step_ids[0].route_ids.mapped("target_id"), copied.step_ids[1:3]
        )
        self.assertEqual(
            copied.step_ids[0].route_ids.mapped("name"), ["Pro", "Known tier"]
        )
        self.assertEqual(copied.step_ids[0].no_id, copied.step_ids[-1])
        with self.assertRaises(UserError):
            split.route_ids[0].write(dict(name="Changed"))
        with self.assertRaises(UserError):
            split.route_ids[0].unlink()
        j = c.journey_ids
        for attrs, route, target in [
            ({"tier": "pro"}, "Pro", 2),
            ({"tier": "trial"}, "Known tier", 3),
            ({}, "All others", 4),
        ]:
            j.profile_id.attributes = attrs
            spec = c.revision[0]
            key, name = j._named_path(spec)
            self.assertEqual((name, spec[key] + 1), (route, target))
        (mail,) = self.delivery.claim_batch()
        self.assertEqual(j.visit_ids[0].route_name, "All others")
        self.assertEqual(
            self.env["oducustomer.delivery"].browse(mail["id"]).step_sequence, 4
        )

    def test_cohort_validation_and_bucket_boundaries(self):
        from unittest.mock import patch
        from odoo.exceptions import ValidationError

        c = self.campaign([dict(kind="cohort"), self.email()])
        gate, email = c.step_ids
        for seq, name in enumerate(["Control", "Weekly", "Monthly"]):
            gate.route_ids = [
                Command.create(
                    dict(sequence=seq, name=name, share=30, target_id=email.id)
                )
            ]
        with self.assertRaises(ValidationError):
            c.action_schedule()
        gate.action_distribute_evenly()
        self.assertEqual(gate.route_ids.mapped("share"), [34, 33, 33])
        c.action_schedule()
        spec = c.revision[0]
        j = c.journey_ids
        for bucket, name in [
            (0, "Control"),
            (33, "Control"),
            (34, "Weekly"),
            (66, "Weekly"),
            (67, "Monthly"),
            (99, "Monthly"),
        ]:
            with patch.object(type(j), "_bucket", return_value=bucket) as draw:
                self.assertEqual(j._named_path(spec)[1], name)
                draw.assert_called_once_with(gate.id, j.profile_id.id)
                j._named_path(dict(spec, sticky=False))
                draw.assert_called_with(gate.id, j.id)

    def test_random_cohort_counts_repeated_passages_per_output(self):
        from unittest.mock import patch

        c = self.campaign(
            [
                dict(kind="cohort", sticky_cohort=False),
                dict(kind="send_event", emitted_name="cohort-finished"),
            ],
            trigger="api",
        )
        gate, end = c.step_ids
        gate.route_ids = [
            Command.create(dict(name=name, share=share, target_id=end.id))
            for name, share in [("A", 30), ("B", 30), ("C", 40)]
        ]
        c.action_schedule()
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_api_sender").id)
        ]
        sender = self.env["oducustomer.send.request"].with_user(self.user)
        for i, bucket in enumerate([0, 0, 50]):
            sender.send(c.id, f"cohort-passage-{i}", self.profile.external_id)
            with patch.object(type(c.journey_ids), "_bucket", return_value=bucket):
                self.delivery.claim_batch()
        a, b, unused = gate.route_ids
        self.assertEqual(
            self.refreshed_graph(c)["nodes"][0]["passed_counts"],
            {a._port(): 1, b._port(): 1},
        )
        rows = self.env["oducustomer.branch.contact"].search(
            [("campaign_id", "=", c.id)]
        )
        self.assertEqual(rows.profile_id, self.profile)
        self.assertEqual(
            {row.branch_port: row.passages for row in rows},
            {a._port(): 2, b._port(): 1},
        )
        self.assertFalse(rows.filtered(lambda row: row.branch_port == unused._port()))

    def test_split_segment_foreign_target_and_order(self):
        from odoo.exceptions import ValidationError

        c = self.campaign(
            [self.email(), dict(kind="split", split_source="segment"), self.email()]
        )
        first, split, last = c.step_ids
        split.write(
            dict(
                route_ids=[
                    Command.create(
                        dict(
                            name="Members",
                            segment_id=self.segment.id,
                            target_id=first.id,
                        )
                    )
                ]
            )
        )
        with self.assertRaises(ValidationError):
            c.action_schedule()
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            split.route_ids.target_id = self.campaign().step_ids
        split.route_ids.target_id = last
        c.action_schedule()
        spec = c.revision[1]
        self.assertEqual(c.journey_ids._named_path(spec)[1], "Members")

    def test_suppression_and_manual_review(self):
        c = self.campaign(
            [
                dict(self.email(), send_mode="suppress"),
                dict(self.email(), send_mode="draft"),
                self.email(),
            ]
        )
        c.action_schedule()
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(c.delivery_ids.state, "skipped")
        self.assertFalse(self.delivery.claim_batch())
        draft = c.delivery_ids.filtered(lambda d: d.state == "draft")
        self.assertEqual(c.journey_ids.state, "draft")
        self.assertFalse(self.delivery.claim_batch())
        with self.assertRaises(AccessError):
            draft.with_user(self.user).action_approve_email()
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_marketer").id)
        ]
        draft.with_user(self.user).action_skip_email()
        draft.with_user(self.user).action_approve_email()
        self.assertEqual(draft.reviewed_by, self.user)
        self.assertEqual(draft.state, "skipped")
        self.assertEqual(
            c.journey_ids.visit_ids.mapped("outcome"), ["skipped", "skipped"]
        )
        (job,) = self.delivery.claim_batch()
        self.assertEqual(
            self.env["oducustomer.delivery"].browse(job["id"]).step_sequence, 3
        )

    def test_draft_approval_rechecks_topic_and_global_consent(self):
        topic = self.env["oducustomer.topic"].create(dict(name="Product news"))
        self.profile.topic_ids = [Command.link(topic.id)]
        c = self.campaign(
            [
                dict(self.email(), send_mode="draft", email_topic_id=topic.id),
                self.email(),
            ]
        )
        c.action_schedule()
        self.assertFalse(self.delivery.claim_batch())
        draft = c.delivery_ids
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_marketer").id)
        ]
        draft.with_user(self.user).action_approve_email()
        draft.with_user(self.user).action_approve_email()
        (job,) = self.delivery.claim_batch()
        self.profile.topic_ids = [Command.clear()]
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
        self.assertEqual(draft.state, "skipped")
        self.assertEqual(c.journey_ids.state, "waiting")
        (next_job,) = self.delivery.claim_batch()
        self.profile.subscribed = False
        self.assertFalse(
            self.delivery.authorize_send(next_job["id"], next_job["claim"])
        )
        self.assertEqual(c.journey_ids.state, "exit")

    def test_marketing_priority_and_deferred_recheck(self):
        config = self.env.ref("oducustomer.service_config")
        config.write(dict(marketing_day=1, marketing_week=3, marketing_gap=60,
                          marketing_overflow="defer", marketing_wait=48))
        low = self.campaign(send_priority="low")
        high = self.campaign(send_priority="high")
        low.action_schedule()
        high.action_schedule()
        jobs = self.delivery.claim_batch()
        self.assertEqual([j["id"] for j in jobs], [high.delivery_ids.id, low.delivery_ids.id])
        claims = [dict(id=j["id"], claim=j["claim"]) for j in jobs]
        self.assertEqual(self.delivery.authorize_batch(claims), high.delivery_ids.ids)
        pending = low.delivery_ids
        self.assertEqual(pending.state, "pending")
        self.assertFalse(pending.claim)
        self.assertFalse(pending.attempt_ids)
        self.assertEqual(pending.due, high.delivery_ids.claimed_at + timedelta(days=1))
        self.assertTrue(pending.frequency_deadline)
        self.assertFalse(self.delivery.authorize_send(pending.id, jobs[1]["claim"]))
        self.delivery.finish(jobs[0]["id"], jobs[0]["claim"], "accepted")
        due = pending.due
        with patch.object(fields.Datetime, "now", return_value=due):
            (job,) = self.delivery.claim_batch()
            self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
            self.assertFalse(pending.frequency_deadline)

    def test_marketing_windows_skip_and_expiry(self):
        config = self.env.ref("oducustomer.service_config")
        config.write(dict(marketing_week=1, marketing_day=2))
        def offer():
            campaign = self.campaign()
            campaign.action_schedule()
            (job,) = self.delivery.claim_batch()
            self.delivery.authorize_send(job["id"], job["claim"])
            return campaign.delivery_ids
        first = offer()
        self.delivery.finish(first.id, first.claim, "unknown")
        first.claimed_at = fields.Datetime.now() - timedelta(days=2)
        self.assertEqual(offer().state, "skipped")
        config.write(dict(marketing_overflow="defer", marketing_wait=48))
        self.assertEqual(offer().state, "skipped")
        config.write(dict(marketing_week=0, marketing_gap=30))
        first.claimed_at = fields.Datetime.now()
        waiting = offer()
        self.assertEqual(waiting.due, first.claimed_at + timedelta(minutes=30))
        waiting.write(dict(frequency_deadline=fields.Datetime.now()-timedelta(seconds=1),
                           due=fields.Datetime.now()))
        (job,) = self.delivery.claim_batch()
        self.assertFalse(self.delivery.authorize_send(job["id"],job["claim"]))
        self.assertEqual(waiting.state, "skipped")
        first.dispatch_rank = 0
        self.assertEqual(offer().state, "sending")

    def test_frequency_reservation_across_campaigns_and_expiry(self):
        first = self.campaign()
        capped = self.campaign(
            [dict(self.email(), frequency_count=1, frequency_hours=4)]
        )
        first.action_schedule()
        capped.action_schedule()
        jobs = self.delivery.claim_batch()
        by_id = {j["id"]: j["claim"] for j in jobs}
        self.assertTrue(
            self.delivery.authorize_send(
                first.delivery_ids.id, by_id[first.delivery_ids.id]
            )
        )
        self.assertFalse(
            self.delivery.authorize_send(
                capped.delivery_ids.id, by_id[capped.delivery_ids.id]
            )
        )
        self.assertEqual(capped.delivery_ids.state, "skipped")
        self.delivery.finish(
            first.delivery_ids.id, by_id[first.delivery_ids.id], "unknown"
        )
        against_unknown = capped.copy()
        against_unknown.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
        first.delivery_ids.claimed_at = fields.Datetime.now() - timedelta(hours=5)
        later = capped.copy()
        later.action_schedule()
        (job,) = self.delivery.claim_batch()
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))

    def experiment_campaign(self, **values):
        c = self.campaign(
            [
                dict(
                    kind="experiment",
                    label="Activation trial",
                    success_event="activated",
                    attribution_days=2,
                ),
                self.email(),
            ],
            **values,
        )
        gate, email = c.step_ids
        gate.route_ids = [
            Command.create(
                dict(name="Holdout", sequence=10, share=50, is_control=True)
            ),
            Command.create(
                dict(name="Onboarding", sequence=20, share=50, target_id=email.id)
            ),
        ]
        return c

    def test_experiment_publication_and_copy(self):
        from odoo.exceptions import ValidationError, UserError

        c = self.experiment_campaign()
        gate, email = c.step_ids
        control, treatment = gate.route_ids
        for record, field, invalid, valid in [
            (gate, "success_event", " ", "activated"),
            (gate, "attribution_days", 0, 2),
            (control, "is_control", False, True),
            (treatment, "is_control", True, False),
            (control, "target_id", email.id, False),
            (treatment, "target_id", False, email.id),
            (control, "share", 40, 50),
        ]:
            record[field] = invalid
            with self.assertRaises(ValidationError):
                c.action_schedule()
            record[field] = valid
        c.action_schedule()
        with self.assertRaises(UserError):
            gate.attribution_days = 4
        copied = c.copy()
        self.assertFalse(copied.path_result_ids)
        self.assertEqual(
            copied.step_ids[0].route_ids.filtered("is_control").name, "Holdout"
        )
        self.assertEqual(copied.step_ids[0].route_ids[1].target_id, copied.step_ids[1])
        self.assertEqual(len(c.path_result_ids), 2)
        self.assertFalse(any(c.path_result_ids.mapped("participants")))
        self.assertEqual(c.path_result_ids.mapped("difference"), ["—", "—"])

    def test_path_experiment_attribution_and_reentry(self):
        from unittest.mock import patch

        c = self.experiment_campaign(trigger="api")
        p = self.profile.copy(
            dict(
                name="Treatment",
                external_id="treatment-test",
                email="treatment@example.test",
            )
        )
        self.segment.profile_ids = [Command.link(p.id)]
        c.action_schedule()
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_api_sender").id)
        ]
        sender = self.env["oducustomer.send.request"].with_user(self.user)
        events = self.env["oducustomer.event"]
        events.track(self.profile.external_id, "exp-before", "activated")
        sender.send(c.id, "exp-first")
        sender.send(c.id, "exp-second")
        with patch.object(
            type(c.journey_ids),
            "_bucket",
            lambda j, seed, member: 0 if member == self.profile.id else 90,
        ):
            jobs = self.delivery.claim_batch()
        self.assertEqual(len(jobs), 2)
        self.assertEqual(set(c.delivery_ids.mapped("profile_id").ids), {p.id})
        self.assertEqual(
            c.journey_ids.filtered(lambda j: j.profile_id == self.profile).mapped(
                "state"
            ),
            ["done", "done"],
        )

        def counts():
            self.env.invalidate_all()
            return {
                r.name: (r.participants, r.converted, r.pending, r.difference)
                for r in c.path_result_ids
            }

        self.assertEqual(
            counts(), {"Holdout": (1, 0, 1, "—"), "Onboarding": (1, 0, 1, "0.00")}
        )
        events.track(p.external_id, "exp-post", "activated")
        events.track(p.external_id, "exp-post", "activated")
        events.track(p.external_id, "exp-post-2", "activated")
        self.assertEqual(counts()["Onboarding"], (1, 1, 0, "100.00"))
        # Put the end of the first observation window exactly on the goal event.
        # A second enrollment inside its own window must not extend attribution.
        event = events.search([("external_id", "=", "exp-post")])
        first = (
            c.journey_ids.filtered(lambda j: j.profile_id == p)
            .visit_ids.filtered("experiment_route_id")
            .sorted("exposed_at")[0]
        )
        first.exposed_at = event.create_date - timedelta(days=2)
        self.assertEqual(counts()["Onboarding"], (1, 0, 0, "0.00"))
        events.track(self.profile.external_id, "exp-control", "activated")
        self.assertEqual(
            counts(), {"Holdout": (1, 1, 0, "—"), "Onboarding": (1, 0, 0, "-100.00")}
        )

    def test_select_winner_preserves_assignments_and_experimental_metrics(self):
        from unittest.mock import patch
        from odoo.exceptions import UserError

        campaign = self.experiment_campaign(trigger="api")
        campaign.action_schedule()
        step = campaign.step_ids[0]
        control, treatment = campaign.path_result_ids
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_api_sender").id)
        ]
        sender = self.env["oducustomer.send.request"].with_user(self.user)
        sender.send(campaign.id, "winner-first")
        with patch.object(type(campaign.journey_ids), "_bucket", return_value=0):
            self.assertFalse(self.delivery.claim_batch())
        with self.assertRaises(AccessError):
            treatment.with_user(self.user).action_choose_winner()

        # Enrolled already, but reaching the experiment for the first time after selection.
        new = self.profile.copy(
            dict(name="New", external_id="winner-new", email="winner-new@example.test")
        )
        self.segment.profile_ids = [Command.link(new.id)]
        sender.send(campaign.id, "winner-second")
        treatment.action_choose_winner()
        first_date = step.winner_at
        treatment.action_choose_winner()
        self.assertEqual(step.winner_at, first_date)
        self.assertEqual(step.winner_uid, self.env.user)
        with self.assertRaises(UserError):
            control.action_choose_winner()
        sender.send(campaign.id, "winner-third", new.external_id)
        jobs = self.delivery.claim_batch()
        self.assertEqual(len(jobs), 2)
        self.assertEqual(campaign.delivery_ids.profile_id, new)
        self.assertEqual(
            campaign.journey_ids.filtered(
                lambda j: j.profile_id == self.profile
            ).mapped("state"),
            ["done", "done"],
        )
        for profile in (new, self.profile):
            self.env["oducustomer.event"].track(
                profile.external_id, "goal-" + profile.external_id, "activated"
            )
        self.env.invalidate_all()
        self.assertEqual(
            (control.participants, control.converted, control.rollout), (1, 1, 0)
        )
        self.assertEqual(
            (treatment.participants, treatment.converted, treatment.rollout), (0, 0, 1)
        )
        self.assertEqual(
            self.refreshed_graph(campaign)["nodes"][0]["passed_contacts"], 2
        )
        holdout_port, treatment_port = [route._port() for route in step.route_ids]
        self.assertEqual(
            self.refreshed_graph(campaign)["nodes"][0]["passed_counts"],
            {holdout_port: 1, treatment_port: 1},
        )
        rows = self.env["oducustomer.branch.contact"].search(
            [("campaign_id", "=", campaign.id)]
        )
        self.assertEqual(
            {row.branch_port: (row.profile_id, row.passages) for row in rows},
            {holdout_port: (self.profile, 2), treatment_port: (new, 2)},
        )
        self.assertTrue(treatment.is_winner)
        self.assertTrue(control.has_winner)
        self.assertFalse(control.is_winner)
        self.assertFalse(campaign.copy().step_ids[0].winner_route_id)

    def test_holdout_winner_only_applies_to_its_experiment(self):
        from unittest.mock import patch

        c = self.experiment_campaign()
        other = self.experiment_campaign()
        for campaign in (c, other):
            campaign.action_schedule()
        c.path_result_ids.filtered("is_control").action_choose_winner()
        with patch.object(type(c.journey_ids), "_bucket", return_value=99):
            self.assertEqual(len(self.delivery.claim_batch()), 1)
        self.assertFalse(c.delivery_ids)
        self.assertTrue(other.delivery_ids)
        self.env.invalidate_all()
        self.assertEqual(c.path_result_ids.filtered("is_winner").rollout, 1)
        self.assertFalse(other.path_result_ids.filtered("has_winner"))
        holdout = c.step_ids[0].route_ids.filtered("is_control")
        self.assertEqual(
            self.refreshed_graph(c)["nodes"][0]["passed_counts"], {holdout._port(): 1}
        )
        row = self.env["oducustomer.branch.contact"].search(
            [("campaign_id", "=", c.id), ("branch_port", "=", holdout._port())]
        )
        self.assertEqual(row.action_open_contact()["res_id"], self.profile.id)

    def test_journey_assignments_isolate_reentry_and_survive_wait(self):
        def row(key, source, value):
            return Command.create(dict(key=key, source=source, value=value))

        self.profile.attributes = {"enabled": False, "tier": 0}
        c = self.campaign(
            [
                dict(
                    kind="set_attributes",
                    assignment_ids=[
                        row("interest", "text", "workshop"),
                        row("original_interest", "journey", "interest"),
                        row("bundle", "journey", "input"),
                        row("enabled", "profile", "enabled"),
                        row("tier", "profile", "tier"),
                        row("keep", "entry", "absent"),
                    ],
                    rule_ids=[
                        Command.create(dict(source="journey", key="apply", value="yes"))
                    ],
                ),
                dict(kind="wait", min_minutes=10, max_minutes=10),
                dict(
                    kind="branch",
                    rule_ids=[
                        Command.create(
                            dict(source="journey", key="interest", value="workshop")
                        )
                    ],
                ),
                self.email(),
            ],
            trigger="api",
        )
        setter, wait, branch, mail = c.step_ids
        branch.yes_id = mail.id
        c.action_schedule()
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_api_sender").id)
        ]
        sender = self.env["oducustomer.send.request"].with_user(self.user)
        initial = dict(interest="guide", keep="present", input=[1, 2])
        for key in ["yes", "no"]:
            vals = dict(initial, apply=key)
            sender.send(c.id, key, self.profile.external_id, vals)
            sender.send(c.id, key, self.profile.external_id, vals)
        self.assertFalse(self.delivery.claim_batch())
        self.env.invalidate_all()
        updated, skipped = c.journey_ids.sorted("id")
        self.assertEqual(
            updated.attributes,
            dict(
                initial,
                apply="yes",
                interest="workshop",
                original_interest="guide",
                bundle=[1, 2],
                enabled=False,
                tier=0,
            ),
        )
        self.assertEqual(skipped.attributes, dict(initial, apply="no"))
        self.assertEqual(updated.visit_ids[0].outcome, "updated")
        self.assertEqual(skipped.visit_ids[0].outcome, "skipped")
        self.assertEqual(updated.request_id.attributes, dict(initial, apply="yes"))
        self.assertEqual(self.profile.attributes, {"enabled": False, "tier": 0})
        c.journey_ids.due = fields.Datetime.now()
        self.assertEqual(len(self.delivery.claim_batch()), 1)
        self.assertEqual(c.delivery_ids.journey_id, updated)
        self.assertEqual(skipped.state, "done")

    def test_event_assignment_and_publication_guards(self):
        from odoo.exceptions import ValidationError, UserError

        campaign = self.campaign(
            [dict(kind="set_attributes"), self.email()],
            trigger="event",
            trigger_event="workshop-picked",
        )
        step = campaign.step_ids[0]
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        step.assignment_ids = [
            Command.create(dict(key=" plan ", source="entry", value=" sku ")),
            Command.create(dict(key="plan", source="text", value="guide")),
        ]
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        step.assignment_ids[1].unlink()
        campaign.action_schedule()
        with self.assertRaises(UserError):
            step.assignment_ids.value = "changed"
        copy = campaign.copy()
        copy.step_ids[0].assignment_ids.value = "different"
        self.env["oducustomer.event"].track(
            self.profile.external_id,
            "event-assign",
            "workshop-picked",
            {"sku": {"id": 13}},
        )
        self.assertEqual(len(self.delivery.claim_batch()), 1)
        self.assertEqual(campaign.journey_ids.attributes, {"plan": {"id": 13}})
        self.assertEqual(
            campaign.journey_ids.entry_event_id.payload, {"sku": {"id": 13}}
        )

    def test_workflow_event_starts_campaign_and_respects_enrollment_identity(self):
        downstream = self.campaign(
            [
                dict(
                    self.email(),
                    rule_ids=[
                        Command.create(dict(source="entry", key="level", value="0"))
                    ],
                )
            ],
            trigger="event",
            trigger_event="handoff",
        )
        downstream.action_schedule()
        c = self.campaign(
            [
                dict(
                    kind="send_event",
                    emitted_name=" handoff ",
                    assignment_ids=[
                        Command.create(
                            dict(key="level", source="journey", value="input")
                        ),
                        Command.create(
                            dict(key="tier", source="profile", value="tier")
                        ),
                        Command.create(
                            dict(key="absent", source="journey", value="missing")
                        ),
                    ],
                ),
                dict(self.email(), condition_event="handoff"),
            ],
            trigger="api",
        )
        c.action_schedule()
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_api_sender").id)
        ]
        sender = self.env["oducustomer.send.request"].with_user(self.user)
        self.profile.attributes = {"tier": "gold"}
        for request in ("handoff-one", "handoff-one", "handoff-two"):
            sender.send(c.id, request, self.profile.external_id, {"input": 0})
        jobs = self.delivery.claim_batch()
        self.assertEqual(len(jobs), 2)
        original = c.journey_ids.sorted("id")[0]
        events = c.journey_ids.visit_ids.emitted_event_id
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0].payload, {"level": 0, "tier": "gold"})
        self.profile.attributes = {"tier": "changed"}
        self.assertEqual(
            original._emit_event(c.revision[0], 1), original.visit_ids.emitted_event_id
        )
        self.assertEqual(original.visit_ids.emitted_event_id.payload["tier"], "gold")
        self.assertEqual(len(downstream.journey_ids), 1)
        self.assertIn(downstream.journey_ids.entry_event_id, events)
        self.assertEqual(len(self.delivery.claim_batch()), 1)
        self.assertEqual(len(downstream.delivery_ids), 1)

    def test_workflow_event_targets_properties_and_goal_exit(self):
        from odoo.exceptions import ValidationError

        other = self.profile.copy(
            dict(
                name="Other",
                external_id="target-other",
                email="other@example.test",
                segment_ids=[Command.clear()],
            )
        )
        c = self.campaign(
            [
                dict(kind="send_event"),
                dict(kind="send_event", emitted_name="stop-workflow"),
                self.email(),
            ],
            goal_event="stop-workflow",
        )
        target = c.step_ids[0]
        with self.assertRaises(ValidationError):
            c.action_schedule()
        target.write(
            dict(
                emitted_name="other-ready",
                event_profile_id=other.id,
                event_data_mode="json",
            )
        )
        for invalid in ("[]", "{oops", '{"v":1e400}'):
            target.event_json = invalid
            with self.assertRaises(ValidationError):
                c.action_schedule()
        target.event_json = '{"enrolled":false,"values":[1,2]}'
        c.action_schedule()
        self.assertFalse(self.delivery.claim_batch())
        j = c.journey_ids
        self.assertEqual(j.state, "exit")
        self.assertEqual(j.exit_step, 2)
        self.assertEqual(j.visit_ids.mapped("outcome"), ["emitted", "emitted"])
        self.assertEqual(j.visit_ids[-1].destination, 0)
        self.assertEqual(other.event_ids.payload, {"enrolled": False, "values": [1, 2]})
        self.assertEqual(self.profile.event_ids.mapped("name"), ["stop-workflow"])
        self.assertFalse(c.delivery_ids)

    def test_workflow_event_condition_wait_and_experiment_conversion(self):
        c = self.experiment_campaign()
        c.action_schedule()
        self.delivery.claim_batch()
        waiting = self.campaign(
            [
                dict(
                    kind="until",
                    rule_ids=[Command.create(dict(source="event", key="activated"))],
                ),
                self.email(),
            ]
        )
        waiting.step_ids[0].yes_id = waiting.step_ids[1]
        waiting.action_schedule()
        self.delivery.claim_batch()
        self.assertTrue(waiting.journey_ids.wait_deadline)
        source = self.campaign(
            [
                dict(
                    kind="send_event",
                    emitted_name="skipped-event",
                    condition_event="absent",
                ),
                dict(kind="send_event", emitted_name="activated"),
            ]
        )
        source.action_schedule()
        self.delivery.claim_batch()
        self.delivery.claim_batch()
        self.assertEqual(
            source.journey_ids.visit_ids.mapped("outcome"), ["skipped", "emitted"]
        )
        self.assertEqual(self.profile.event_ids.mapped("name"), ["activated"])
        self.assertEqual(len(waiting.delivery_ids), 1)
        self.env.invalidate_all()
        self.assertEqual(sum(c.path_result_ids.mapped("converted")), 1)

    def test_event_preview_has_no_side_effect_and_origin_requires_workflow(self):
        from odoo.exceptions import ValidationError

        c = self.campaign(
            [
                dict(
                    kind="send_event",
                    emitted_name="demo",
                    assignment_ids=[
                        Command.create(dict(key="tier", source="profile", value="tier"))
                    ],
                )
            ]
        )
        c.action_schedule()
        self.profile.attributes = {"tier": "pro"}
        step = c.step_ids
        action = step.action_preview_event()
        preview = (
            self.env[action["res_model"]]
            .with_context(**action["context"])
            .new(dict(step_id=step.id, sample_id=c.journey_ids.id))
        )
        self.assertEqual(preview.profile_id, self.profile)
        self.assertEqual(preview.payload, {"tier": "pro"})
        self.assertFalse(self.profile.event_ids)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.env["oducustomer.event"].create(
                dict(
                    profile_id=self.profile.id,
                    name="demo",
                    external_id="test-origin",
                    source_journey_id=c.journey_ids.id,
                    source_position=1,
                )
            )

    def test_auto_experiment_evidence_rule(self):
        from ..path_experiment import compare_paths

        self.assertEqual(compare_paths([(1, 20, 20), (2, 20, 0)], 20), (1, "winner"))
        self.assertEqual(compare_paths([(1, 20, 0), (2, 20, 20)], 20), (2, "winner"))
        self.assertEqual(compare_paths([(1, 20, 20), (2, 19, 0)], 20), (None, "small"))
        self.assertEqual(
            compare_paths([(1, 20, 11), (2, 20, 10)], 20), (None, "uncertain")
        )
        self.assertEqual(
            compare_paths([(1, 20, 20), (2, 20, 20), (3, 20, 0)], 20),
            (None, "uncertain"),
        )
        self.assertEqual(
            compare_paths([(1, 100, 80), (2, 100, 1), (3, 100, 50)], 30), (1, "winner")
        )

    def test_auto_experiment_cutoff_maturity_and_manual_fallback(self):
        from odoo.exceptions import ValidationError, UserError

        campaign = self.experiment_campaign()
        gate = campaign.step_ids[0]
        now = fields.Datetime.now()
        gate.write(dict(winner_mode="auto", minimum_profiles=2))
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        gate.enrollment_end = now + timedelta(days=1)
        gate.minimum_profiles = 0
        with self.assertRaises(ValidationError):
            campaign.action_schedule()
        gate.minimum_profiles = 2
        campaign.action_schedule()
        self.delivery.claim_batch()
        self.assertEqual(campaign.path_result_ids[0].auto_state, "collecting")
        with self.assertRaises(UserError):
            campaign.path_result_ids[0].action_choose_winner()

        # Advance only this experiment's synthetic timeline. A conversion does
        # not shorten its window, and first exposure at the cutoff is excluded.
        cutoff = now - timedelta(hours=1)
        self.env.cr.execute(
            "UPDATE oducustomer_step SET enrollment_end=%s WHERE id=%s",
            [cutoff, gate.id],
        )
        visit = campaign.journey_ids.visit_ids.filtered("experiment_route_id")
        visit.exposed_at = cutoff
        self.env.invalidate_all()
        self.assertEqual(sum(campaign.path_result_ids.mapped("outside_sample")), 1)
        visit.exposed_at = cutoff - timedelta(hours=1)
        self.env["oducustomer.event"].track(
            self.profile.external_id, "auto-early", "activated"
        )
        self.delivery.refresh_segments()
        self.env.invalidate_all()
        self.assertTrue(gate.check_after > now)
        self.assertFalse(gate.evaluated_at)
        self.assertEqual(sum(campaign.path_result_ids.mapped("converted")), 1)
        self.assertEqual(campaign.path_result_ids[0].auto_state, "measuring")
        self.delivery.refresh_segments()
        self.assertFalse(gate.evaluated_at)

        visit.exposed_at = cutoff - timedelta(days=3)
        self.env.cr.execute(
            "UPDATE oducustomer_step SET check_after=%s WHERE id=%s", [cutoff, gate.id]
        )
        self.env.invalidate_all()
        self.delivery.refresh_segments()
        self.env.invalidate_all()
        self.assertEqual(gate.decision_evidence["result"], "small")
        self.assertEqual(campaign.path_result_ids[0].auto_state, "none")
        record = gate.decision_evidence
        campaign.path_result_ids[0].action_choose_winner()
        self.delivery.refresh_segments()
        self.env.invalidate_all()
        self.assertEqual(gate.decision_evidence, record)
        self.assertEqual(campaign.path_result_ids[0].auto_state, "manual")
        copied = campaign.copy().step_ids[0]
        self.assertFalse(
            copied.evaluated_at
            or copied.check_after
            or copied.decision_evidence
            or copied.enrollment_end
        )

    def test_auto_winner_rollout_and_excluded_returning_profile(self):
        from unittest.mock import patch

        c = self.experiment_campaign(trigger="api")
        gate = c.step_ids[0]
        now = fields.Datetime.now()
        gate.write(
            dict(
                winner_mode="auto",
                minimum_profiles=5,
                enrollment_end=now + timedelta(days=1),
            )
        )
        c.action_schedule()
        people = self.env["oducustomer.profile"].create(
            [
                dict(
                    name=f"Auto {i}",
                    email=f"auto-{i}@example.test",
                    external_id=f"auto-{i}",
                    subscribed=True,
                )
                for i in range(12)
            ]
        )
        self.segment.profile_ids = [Command.set(people.ids)]
        self.user.group_ids = [
            Command.link(self.env.ref("oducustomer.group_api_sender").id)
        ]
        sender = self.env["oducustomer.send.request"].with_user(self.user)
        sender.send(c.id, "auto-initial")
        with patch.object(
            type(c.journey_ids),
            "_bucket",
            lambda j, seed, member: 0 if member in people[:6].ids else 99,
        ):
            self.delivery.claim_batch()
        exposure = now - timedelta(days=4)
        sampled = c.journey_ids.visit_ids.filtered("experiment_route_id")
        sampled.exposed_at = exposure
        cutoff = now - timedelta(days=1)
        # One original control was first assigned after enrollment had already closed.
        late = people[0]
        sampled.filtered(lambda v: v.journey_id.profile_id == late).exposed_at = cutoff
        self.env.cr.execute(
            "UPDATE oducustomer_step SET enrollment_end=%s WHERE id=%s",
            [cutoff, gate.id],
        )
        for p in people[6:]:
            self.env["oducustomer.event"].track(
                p.external_id, "auto-conv-" + p.external_id, "activated"
            )
            self.env.cr.execute(
                "UPDATE oducustomer_event SET create_date=%s WHERE external_id=%s",
                [exposure + timedelta(hours=1), "auto-conv-" + p.external_id],
            )
        self.env.invalidate_all()
        self.delivery.refresh_segments()
        self.delivery.refresh_segments()
        self.env.invalidate_all()
        control, treatment = c.path_result_ids
        self.assertEqual(
            (control.participants, control.outside_sample, treatment.converted),
            (5, 1, 6),
        )
        self.assertEqual(treatment.auto_state, "winner")
        self.assertTrue(treatment.is_winner)
        self.assertFalse(gate.winner_uid)
        self.segment.profile_ids = [Command.link(self.profile.id)]
        sender.send(c.id, "auto-late-return", late.external_id)
        sender.send(c.id, "auto-first", self.profile.external_id)
        self.delivery.claim_batch()
        self.env.invalidate_all()
        self.assertEqual(treatment.rollout, 1)
        self.assertEqual(control.outside_sample, 1)
        self.assertFalse(c.delivery_ids.filtered(lambda d: d.profile_id == late))
        self.assertEqual(
            len(c.delivery_ids.filtered(lambda d: d.profile_id == self.profile)), 1
        )

    def test_broadcast_csv_preview_and_apply(self):
        broadcast = self.env["oducustomer.broadcast"].create(
            dict(name="CSV audience", segment_id=self.segment.id, template_id=self.template.id)
        )
        self.env["oducustomer.profile"].create([
            dict(name=key, external_id=key, email="shared@example.test")
            for key in ("shared-1", "shared-2")
        ])
        wizard = self.env["oducustomer.broadcast.csv"].create(dict(
            broadcast_id=broadcast.id,
            file_data=base64.b64encode(
                b"\xef\xbb\xbfemail,note\r\n ALEX@example.test ,first\r\n"
                b"alex@example.test,repeat\r\nshared@example.test,two\r\nnobody@example.test,absent"
            ).decode(),
        ))
        wizard.action_preview()
        self.assertEqual((wizard.matched, wizard.eligible, wizard.repeated,
                          wizard.missing, wizard.ambiguous), (1, 1, 1, 1, 1))
        self.assertEqual(wizard.profile_ids, self.profile)
        self.assertEqual(broadcast.segment_id, self.segment)
        for invalid in ("email,external_id\nfoo,bar", "id\n", "email,note\n,empty"):
            wizard.file_data = base64.b64encode(invalid.encode()).decode()
            with self.assertRaises(ValidationError):
                wizard.action_preview()
            with self.assertRaises(UserError):
                wizard.action_apply()
        broadcast.topic_id = self.env["oducustomer.topic"].create({"name": "CSV topic"})
        wizard.file_data = base64.b64encode(b"id;note\nalex-test;yes\nAlex-test;no").decode()
        wizard.action_preview()
        self.assertEqual((wizard.matched, wizard.eligible, wizard.missing), (1, 0, 1))
        wizard.action_apply()
        self.assertNotEqual(broadcast.segment_id, self.segment)
        self.assertEqual(broadcast.segment_id.profile_ids, self.profile)
        self.assertEqual(broadcast.estimate, 0)

    def test_broadcast_local_schedule(self):
        stamp = fields.Datetime.to_datetime
        self.profile.attributes = {"timezone": " America/New_York "}
        unknown, missing = self.env["oducustomer.profile"].create([
            dict(name=key, external_id=key, email=key + "@example.test",
                 subscribed=True, attributes=attrs)
            for key, attrs in (("bad-zone", {"timezone": "no/such"}), ("no-zone", {}))
        ])
        self.segment.profile_ids = [Command.link(unknown.id), Command.link(missing.id)]
        def draft(day, clock):
            return self.env["oducustomer.broadcast"].create(dict(
                name="Local release", segment_id=self.segment.id, template_id=self.template.id,
                timing="local", local_date=day, local_clock=clock, fallback_zone="Asia/Kathmandu",
            ))

        before = stamp("2030-01-01 00:00:00")
        with patch.object(fields.Datetime, "now", return_value=before):
            for day, clock in [(False, "09:00"), ("2029-01-01", "09:00"), ("2030-11-03", "24:00")]:
                with self.assertRaises(ValidationError):
                    draft(day, clock).action_confirm()

            spring = draft("2030-03-10", "02:30")
            fall = draft("2030-11-03", "01:30")
            spring.action_confirm()
            fall.action_confirm()
            self.assertFalse(spring._capture_due())

        for broadcast, opening, new_york, kathmandu in (
            (spring, "2030-03-09 12:30:00", "2030-03-10 07:30:00", "2030-03-09 20:45:00"),
            (fall, "2030-11-02 11:30:00", "2030-11-03 06:30:00", "2030-11-02 19:45:00"),
        ):
            self.assertEqual(broadcast.scheduled_at, stamp(opening))
            self.profile.attributes = {"timezone": " America/New_York "}
            with patch.object(fields.Datetime, "now", return_value=stamp(opening)):
                self.assertTrue(broadcast._capture_due())
                self.assertFalse(broadcast._capture_due())
                self.profile.attributes = {"timezone": "UTC"}
                broadcast.action_pause()
                self.delivery._admission_tick()
                self.assertFalse(broadcast.campaign_id.journey_ids)
                broadcast.action_resume()
                for _ in range(2):
                    self.delivery._admission_tick()
                self.env.invalidate_all()
                journeys = broadcast.campaign_id.journey_ids
                self.assertEqual(len(journeys), 3)
                for journey in journeys:
                    expected = new_york if journey.profile_id == self.profile else kathmandu
                    self.assertEqual(journey.due, stamp(expected))
                    self.assertGreater(journey.due, stamp(opening))

    def test_broadcast_captures_due_members_once(self):
        later = fields.Datetime.now() + timedelta(days=1)
        broadcast = self.env["oducustomer.broadcast"].create(dict(
            name="Release", timing="later", scheduled_at=later,
            segment_id=self.segment.id, template_id=self.template.id,
            preview_profile_id=self.profile.id, conversion_event="purchase",
        ))
        self.assertEqual(broadcast.estimate, 1)
        self.assertEqual(broadcast.preview_subject, "Hello Alex")
        broadcast.action_confirm()
        campaign = broadcast.campaign_id
        self.template.subject = "Revised"
        self.assertEqual(broadcast.preview_subject, "Hello Alex")
        self.assertEqual(campaign.revision[0]["conversion"]["event"], "purchase")
        broadcast.action_confirm()
        self.assertEqual(broadcast.campaign_id, campaign)
        with self.assertRaises(UserError):
            broadcast.write({"timing": "now"})
        other = self.env["oducustomer.profile"].create(dict(
            name="Joined later", email="joined-later@example.test",
            external_id="broadcast-late", subscribed=True,
        ))
        self.segment.profile_ids = [Command.set(other.ids)]
        broadcast._capture_due()
        self.assertFalse(campaign.journey_ids)
        with patch.object(fields.Datetime, "now", return_value=later):
            self.delivery.refresh_segments()
            self.delivery.refresh_segments()
        self.assertEqual(campaign.journey_ids.profile_id, other)
        self.assertEqual(broadcast.audience_size, 1)
        self.assertEqual(broadcast.state, "sending")
        duplicate = broadcast.copy()
        self.assertEqual(duplicate.state, "draft")
        self.assertFalse(duplicate.campaign_id)

    def test_broadcast_ranked_link_snapshot(self):
        urls = [f"https://shop.example.test/list?offer={i:02}" for i in range(23)]
        self.template.body = "".join(f'<p><a href="{url}">Offer</a></p>' for url in urls)
        extra = self.env["oducustomer.profile"].create([
            dict(name=key, external_id=key, email=key + "@example.test", subscribed=True)
            for key in ("link-second", "link-failed")
        ])
        self.segment.profile_ids = [Command.link(p.id) for p in extra]
        broadcast = self.env["oducustomer.broadcast"].create(dict(
            name="Link report", template_id=self.template.id, segment_id=self.segment.id,
        ))
        broadcast.action_confirm()
        self.assertEqual(len(self.delivery.claim_batch(include_progress=True)["jobs"]), 3)
        deliveries = broadcast.campaign_id.delivery_ids
        deliveries.state = "accepted"
        summary = self.env["oducustomer.workflow.summary"].search(
            [("campaign_id", "=", broadcast.campaign_id.id)]
        )
        summary._refresh()
        self.assertEqual(broadcast.ranked_links, {"rows": []})
        first = deliveries.filtered(lambda d: d.profile_id == self.profile)
        second = deliveries.filtered(lambda d: d.profile_id == extra[0])
        failed = deliveries - first - second
        failed.state = "failed"
        first.tracker_ids.filtered(lambda t: t.kind == "click").hits = 1
        first.tracker_ids.filtered(lambda t: t.destination == urls[1]).hits = 5
        second.tracker_ids.filtered(lambda t: t.destination == urls[9]).hits = 1
        failed.tracker_ids.filtered(lambda t: t.destination == urls[2]).hits = 20
        broadcast.invalidate_recordset(["ranked_links"])
        self.assertEqual(broadcast.ranked_links, {"rows": []})
        summary._refresh()
        broadcast.invalidate_recordset(["ranked_links"])
        rows = broadcast.ranked_links["rows"]
        self.assertEqual(len(rows), 20)
        self.assertEqual(rows[:2], [
            {"destination": urls[9], "recipients": 2, "clicks": 2},
            {"destination": urls[1], "recipients": 1, "clicks": 5},
        ])
        self.assertEqual([r["destination"] for r in rows[2:]],
                         [u for u in urls if u not in (urls[9], urls[1])][:18])

        # The preview also covers destinations below the Results table's cut-off.
        from lxml import html
        broadcast.invalidate_recordset()
        preview = html.fragment_fromstring(str(broadcast.preview_body), create_parent=True)
        self.assertEqual(preview.xpath("//a")[-1].getnext().text, "Recipients 1 · Clicks 1")
        self.assertNotIn(urls[-1], [row["destination"] for row in rows])
        self.assertNotIn("Recipients ", self.template.body)
        self.assertNotIn("Recipients ", broadcast.campaign_id.revision[0]["body"])

        # An older top-20 snapshot can't establish zero clicks on the other links.
        summary.payload = dict(ranked_links=rows)
        broadcast.invalidate_recordset()
        self.assertFalse(broadcast.preview_stats_ready)
        self.assertNotIn("Recipients ", broadcast.preview_body)

    def test_broadcast_preview_link_eligibility(self):
        self.template.body = (
            '<p><a href="https://shop.example.test/p?a=1&amp;b=2"><strong>Details</strong></a> or '
            '<a href="https://shop.example.test/p?a=1&amp;b=2">More</a></p>'
            '<p><a href="mailto:help@example.test">Email</a> '
            '<a href="https://shop.example.test/oducustomer/preferences/demo">Preferences</a></p>'
        )
        broadcast = self.env["oducustomer.broadcast"].create(dict(
            name="Preview links", template_id=self.template.id, segment_id=self.segment.id,
        ))
        self.assertNotIn("Recipients ", broadcast.preview_body)
        broadcast.action_confirm()
        self.delivery.claim_batch(include_progress=True)
        summary = self.env["oducustomer.workflow.summary"].search(
            [("campaign_id", "=", broadcast.campaign_id.id)]
        )
        summary._refresh()
        broadcast.invalidate_recordset()
        self.assertEqual(broadcast.preview_body.count("Recipients 0 · Clicks 0"), 2)
        self.assertIn("</span> or ", broadcast.preview_body)
        self.assertIn("<strong>Details</strong>", broadcast.preview_body)
        untracked = broadcast.copy({"track_engagement": False})
        untracked.action_confirm()
        self.delivery.claim_batch(include_progress=True)
        self.env["oducustomer.workflow.summary"].search(
            [("campaign_id", "=", untracked.campaign_id.id)]
        )._refresh()
        self.assertNotIn("Recipients ", untracked.preview_body)

    def _ab_draft(self, **values):
        other = self.template.copy(dict(name="Alternate", subject="B", body='<a href="https://b.example.test">B</a>'))
        self.template.body = '<a href="https://a.example.test">A</a>'
        more = self.env["oducustomer.profile"].create([
            dict(name=key, external_id=key, email=key + "@example.test", subscribed=True)
            for key in ("ab-two", "ab-three", "ab-four", "ab-five", "ab-six")
        ])
        self.segment.profile_ids = [Command.link(p.id) for p in more]
        return self.env["oducustomer.broadcast"].create(dict(
            name="Sample", template_id=self.template.id, segment_id=self.segment.id,
            ab_enabled=True, ab_template_id=other.id, ab_percent=50, ab_minutes=5, **values,
        ))

    def _ab_sample(self, b):
        b.action_confirm()
        b.ab_template_id.subject = "Changed after confirmation"
        self.assertEqual(b.ab_subject, "B")
        for _ in range(2):
            jobs = self.delivery.claim_batch(include_progress=True)["jobs"]
            for job in jobs:
                if job["id"] in b.campaign_id.delivery_ids.ids:
                    self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
                    self.delivery.finish(job["id"], job["claim"], "accepted", smtp_code=250)
        self.assertEqual((b.audience_size, b.ab_sample, b.ab_remaining), (6, 2, 4))
        self.assertEqual(sorted(b.campaign_id.delivery_ids.mapped("arm_id.variant")), ["A", "B"])
        summary = self.env["oducustomer.workflow.summary"].search([("campaign_id", "=", b.campaign_id.id)])
        summary._refresh()
        self.assertTrue(b.ab_deadline)
        return b.campaign_id.delivery_ids.filtered(lambda d: d.arm_id.variant == "B")

    def test_broadcast_sample_waits_for_tracking_and_releases_once(self):
        b = self._ab_draft()
        variant_b = self._ab_sample(b)
        link = variant_b.tracker_ids.filtered(lambda t: t.kind == "click")
        link.write(dict(hits=3, first_at=b.ab_deadline))
        self.delivery.claim_batch(include_progress=True)
        self.assertEqual(len(b.campaign_id.delivery_ids), 2)
        b.action_pause()
        with patch.object(fields.Datetime, "now", return_value=b.ab_deadline + timedelta(seconds=2)):
            self.delivery.claim_batch(include_progress=True)
            self.assertFalse(b.ab_winner)
            b.action_resume()
            self.delivery.claim_batch(include_progress=True, tracking_pending_since=b.ab_deadline)
            self.assertFalse(b.ab_winner)
            self.delivery.claim_batch(include_progress=True)
            self.assertEqual((b.ab_winner, b.ab_reason), ("B", "rate"))
            self.assertEqual(b.ab_scores, {"A": [0, 1], "B": [1, 1]})
            self.delivery.claim_batch(include_progress=True)
        deliveries = b.campaign_id.delivery_ids
        self.assertEqual(len(deliveries), 6)
        self.assertEqual(len(deliveries.profile_id), 6)
        self.assertEqual(deliveries.mapped("subject").count("B"), 5)
        reminder = b.copy(dict(previous_broadcast_id=b.id))
        self.assertFalse(reminder.ab_winner or reminder.ab_sample or reminder.ab_deadline)
        self.assertIn("https://b.example.test", reminder.click_options)

    def test_broadcast_winner_uses_matching_conversions(self):
        b = self._ab_draft(ab_metric="conversion", conversion_event="purchase",
                           conversion_filter_ids=[Command.create(dict(property_name="sku", expected_value="ABC"))])
        variant_b = self._ab_sample(b)
        for delivery in b.campaign_id.delivery_ids:
            self.env["oducustomer.event"].track(
                delivery.profile_id.external_id, "purchase-ab-%s" % delivery.id,
                "purchase", dict(sku="ABC" if delivery == variant_b else "XYZ"),
            )
        with patch.object(fields.Datetime, "now", return_value=b.ab_deadline):
            self.delivery.claim_batch(include_progress=True)
        self.assertEqual(b.ab_winner, "B")

    def test_broadcast_sample_tie_and_late_open(self):
        b = self._ab_draft(ab_metric="open")
        variant_b = self._ab_sample(b)
        variant_b.tracker_ids.filtered(lambda t: t.kind == "open").write(
            dict(hits=1, first_at=b.ab_deadline + timedelta(seconds=1))
        )
        with patch.object(fields.Datetime, "now", return_value=b.ab_deadline + timedelta(minutes=2)):
            self.delivery.claim_batch(include_progress=True)
        self.assertEqual((b.ab_winner, b.ab_reason), ("A", "tie"))

    def test_broadcast_sample_review_and_small_audience(self):
        b = self._ab_draft()
        for vals in (dict(ab_percent=100), dict(ab_minutes=0), dict(ab_metric="conversion"),
                     dict(track_engagement=False), dict(ab_template_id=self.template.id)):
            with self.assertRaises(ValidationError):
                b.copy(vals).action_confirm()
        self.segment.profile_ids = [Command.set([self.profile.id])]
        b.action_confirm()
        self.delivery.claim_batch(include_progress=True)
        self.assertEqual((b.ab_sample, b.ab_winner, b.ab_reason), (0, "A", "small"))
        self.assertEqual(b.campaign_id.delivery_ids.arm_id.variant, "A")

    def test_broadcast_significance_thresholds(self):
        b = self._ab_draft(ab_significance=True, ab_fallback="B")
        self._ab_sample(b)
        scores = {"A": [4, 4], "B": [0, 4]}
        result = b._test_decision(scores)
        self.assertAlmostEqual(result["ab_checks"][0]["p"], 2 / 70)
        self.assertEqual((result["ab_winner"], result["ab_reason"]), ("A", "significant"))
        result = b._test_decision({"A": [1, 2], "B": [0, 2]})
        self.assertEqual((result["ab_winner"], result["ab_reason"]), ("B", "fallback"))
        self.assertEqual(b._test_decision({"A": [1, 1], "B": [0, 0]})["ab_reason"], "missing")
        result = b._test_decision({"A": [6, 8], "B": [1, 5]})
        self.assertAlmostEqual(result["ab_checks"][0]["p"], 0.10256410256410256)

    def test_broadcast_significance_extension_and_fallback(self):
        b = self._ab_draft(ab_significance=True, ab_extra_minutes=15, ab_fallback="B")
        self._ab_sample(b)
        first = b.ab_deadline
        first_decision = b._test_decision({"A": [4, 4], "B": [0, 4]})
        self.assertNotIn("ab_winner", first_decision)
        with patch.object(fields.Datetime, "now", return_value=first):
            self.delivery.claim_batch(include_progress=True)
            self.delivery.claim_batch(include_progress=True)
        self.assertEqual(b.ab_deadline, first + timedelta(minutes=15))
        self.assertEqual(len(b.ab_checks), 1)
        self.assertFalse(b.ab_winner)
        self.assertEqual(len(b.campaign_id.delivery_ids), 2)
        result = b._test_decision({"A": [5, 5], "B": [0, 5]})
        self.assertEqual((result["ab_winner"], result["ab_reason"]), ("A", "significant"))
        with patch.object(fields.Datetime, "now", return_value=b.ab_deadline):
            self.delivery.claim_batch(include_progress=True, tracking_pending_since=b.ab_deadline)
            self.assertFalse(b.ab_winner)
            self.delivery.claim_batch(include_progress=True)
            self.delivery.claim_batch(include_progress=True)
        self.assertEqual((b.ab_winner, b.ab_reason), ("B", "fallback"))
        self.assertEqual(len(b.ab_checks), 2)
        self.assertEqual(len(b.campaign_id.delivery_ids), 6)
        self.assertEqual(b.campaign_id.delivery_ids.mapped("subject").count("B"), 5)
        self.assertFalse(b.copy().ab_checks)

    def test_broadcast_significance_small_audience(self):
        b = self._ab_draft(ab_significance=True, ab_extra_minutes=10, ab_fallback="B")
        with self.assertRaises(ValidationError):
            b.copy(dict(ab_extra_minutes=-1)).action_confirm()
        self.segment.profile_ids = [Command.set([self.profile.id])]
        b.action_confirm()
        self.delivery.claim_batch(include_progress=True)
        self.assertEqual((b.ab_winner, b.ab_reason), ("B", "small_fallback"))
        self.assertEqual(b.campaign_id.delivery_ids.arm_id.variant, "B")

    def test_broadcast_daily_ramp(self):
        profiles = self.env["oducustomer.profile"].create([
            dict(name=key, external_id=key, email=key + "@ramp.example.test", subscribed=True)
            for key in ("ramp-two", "ramp-three", "ramp-four", "ramp-five", "ramp-six")
        ])
        self.segment.profile_ids = [Command.link(p.id) for p in profiles]
        b = self.env["oducustomer.broadcast"].create(dict(
            name="Daily ramp", template_id=self.template.id, segment_id=self.segment.id,
            daily_ramp=True, ramp_start=2, ramp_target=4, ramp_days=3, ramp_threshold=50,
            emails_per_minute=2,
        ))
        self.assertEqual(b.ramp_preview, "2 → 3 → 4")
        def claim_jobs():
            jobs = self.delivery.claim_batch(include_progress=True)["jobs"]
            ids = set(b.campaign_id.delivery_ids.ids)
            return [job for job in jobs if job["id"] in ids]

        now = fields.Datetime.now().replace(hour=10, minute=0, second=0)
        with patch.object(fields.Datetime, "now", return_value=now):
            b.action_confirm()
            jobs = claim_jobs()
            first, second = jobs[:2]
            self.assertEqual(self.delivery.authorize_batch(jobs), [first["id"], second["id"]])
            self.delivery.finish(first["id"], first["claim"], "failed", smtp_code=451)
            self.delivery.finish(second["id"], second["claim"], "failed", smtp_code=550)
        with patch.object(fields.Datetime, "now", return_value=now + timedelta(minutes=2)):
            retry, = claim_jobs()
            self.assertEqual(retry["id"], first["id"])
            self.assertTrue(self.delivery.authorize_send(retry["id"], retry["claim"]))
            self.delivery.finish(retry["id"], retry["claim"], "failed", smtp_code=450)
            self.assertEqual(b.ramp_used, 2)
            self.assertFalse(claim_jobs())
            b.action_pause()
            b.action_resume()
            self.assertEqual(b.ramp_used, 2)
        with patch.object(fields.Datetime, "now", return_value=now + timedelta(days=4)):
            jobs = claim_jobs()
            allowed = self.delivery.authorize_batch(jobs)
            self.assertEqual(len(allowed), 2)
            self.assertEqual((b.ramp_limit, b.ramp_stage), (3, 2))
            self.assertEqual(b.ramp_sample, dict(day=now.date().isoformat(), decision="advance", total=2, refused=1))
            new_count = sum(j["id"] != first["id"] for j in jobs if j["id"] in allowed)
            self.assertEqual(b.ramp_used, new_count)
        # One unconfirmed/in-flight day cannot advance even after several idle dates.
        with patch.object(fields.Datetime, "now", return_value=now + timedelta(days=5)):
            self.assertTrue(self.delivery.authorize_batch(claim_jobs()))
            self.assertEqual((b.ramp_limit, b.ramp_sample["decision"]), (3, "incomplete"))
        first_day, held_day, active_day = b.ramp_history_ids.sorted("day")
        self.assertEqual((first_day.day, first_day.daily_limit, first_day.total, first_day.refused,
                          first_day.rate, first_day.decision, first_day.next_limit),
                         (now.date(), 2, 2, 1, 50.0, "advance", 3))
        self.assertEqual((held_day.decision, held_day.next_limit), ("incomplete", 3))
        self.assertEqual((active_day.decision, active_day.daily_limit), ("open", 3))
        duplicate = b.copy()
        self.assertFalse(duplicate.ramp_history_ids)
        self.assertTrue(duplicate.daily_ramp)
        self.assertFalse(duplicate.ramp_day)
        self.assertEqual(duplicate.ramp_used, 0)

    def test_daily_ramp_resumes_after_healthy_day(self):
        profiles = self.env["oducustomer.profile"].create([
            dict(name=key, external_id=key, email=key + "@ramp.example.test", subscribed=True)
            for key in ("recover-two", "recover-three", "recover-four")
        ])
        self.segment.profile_ids = [Command.link(p.id) for p in profiles]
        b = self.env["oducustomer.broadcast"].create(dict(
            name="Recovering", template_id=self.template.id, segment_id=self.segment.id,
            daily_ramp=True, ramp_start=1, ramp_target=2, ramp_days=2, ramp_threshold=0,
        ))
        def claim_jobs():
            jobs = self.delivery.claim_batch(include_progress=True)["jobs"]
            ids = set(b.campaign_id.delivery_ids.ids)
            return [job for job in jobs if job["id"] in ids]

        now = fields.Datetime.now().replace(hour=10, minute=0, second=0)
        with patch.object(fields.Datetime, "now", return_value=now):
            b.action_confirm()
            jobs = claim_jobs()
            first, = self.delivery.authorize_batch(jobs)
            self.delivery.finish(first, jobs[0]["claim"], "failed", smtp_code=451)
        for day, expected, decision in [(1, 1, "refusals"), (2, 2, "advance")]:
            with patch.object(fields.Datetime, "now", return_value=now + timedelta(days=day)):
                jobs = claim_jobs()
                allowed = self.delivery.authorize_batch(jobs)
                self.assertEqual((b.ramp_limit, b.ramp_used, b.ramp_sample["decision"]), (expected, expected, decision))
                for job in jobs:
                    if job["id"] in allowed:
                        self.delivery.finish(job["id"], job["claim"], "accepted", smtp_code=250)
                self.assertFalse(claim_jobs())

    def test_broadcast_rolling_send_limit(self):
        extra = self.env["oducustomer.profile"].create([
            dict(name=key, external_id=key, email=key + "@example.test", subscribed=True)
            for key in ("rate-two", "rate-three", "rate-four")
        ])
        self.segment.profile_ids = [Command.link(p.id) for p in extra]
        broadcast = self.env["oducustomer.broadcast"].create(dict(
            name="Paced", template_id=self.template.id, segment_id=self.segment.id, emails_per_minute=2,
        ))
        start = fields.Datetime.now()
        def clock(seconds):
            return patch.object(fields.Datetime, "now", return_value=start + timedelta(seconds=seconds))

        with clock(0):
            broadcast.action_confirm()
            jobs = self.delivery.claim_batch(include_progress=True)["jobs"]
            first, second, third, fourth = jobs
            self.assertTrue(self.delivery.authorize_send(first["id"], first["claim"]))
            self.assertFalse(self.delivery.authorize_send(first["id"], first["claim"]))
        with clock(30):
            claims = [dict(id=j["id"], claim=j["claim"]) for j in (second, third, fourth)]
            self.assertEqual(self.delivery.authorize_batch(claims), [second["id"]])
            self.assertFalse(self.delivery.claim_batch())
            broadcast.action_pause()
            broadcast.action_resume()
            self.assertFalse(self.delivery.claim_batch())
        with clock(59):
            self.assertFalse(self.delivery.claim_batch())
        with clock(61):
            remaining = self.delivery.claim_batch()
            self.assertEqual([j["id"] for j in remaining], [third["id"], fourth["id"]])
            self.assertFalse(self.delivery.authorize_send(third["id"], third["claim"]))
            self.assertEqual(self.delivery.authorize_batch(remaining), [third["id"]])
        with clock(90):
            self.assertFalse(self.delivery.claim_batch())
        with clock(91):
            last, = self.delivery.claim_batch()
            self.assertEqual(last["id"], fourth["id"])
            self.assertTrue(self.delivery.authorize_send(last["id"], last["claim"]))
        duplicate = broadcast.copy()
        self.assertEqual(duplicate.emails_per_minute, 2)
        self.assertFalse(duplicate.pace_resume_at)
        self.assertFalse(duplicate.pace_buckets)

    def test_broadcast_empty_and_draft_guards(self):
        broadcast = self.env["oducustomer.broadcast"].create({"name": "Empty audience"})
        with self.assertRaises(ValidationError):
            broadcast.action_confirm()
        broadcast.write(dict(template_id=self.template.id, segment_id=self.segment.id,
                             topic_id=self.env["oducustomer.topic"].create({"name": "Product"}).id))
        self.assertEqual(broadcast.estimate, 0)
        broadcast.action_confirm()
        self.delivery.refresh_segments()
        self.assertEqual(broadcast.state, "complete")
        self.assertFalse(broadcast.campaign_id.journey_ids)
        with self.assertRaises(UserError):
            broadcast.unlink()

    def test_broadcast_pause_before_capture_and_after_claim(self):
        broadcast = self.env["oducustomer.broadcast"].create(dict(
            name="Pause", template_id=self.template.id, segment_id=self.segment.id,
        ))
        broadcast.action_confirm()
        broadcast.action_pause()
        self.delivery.refresh_segments()
        self.assertFalse(broadcast.captured_at)
        broadcast.action_resume()
        jobs = self.delivery.claim_batch(include_progress=True)["jobs"]
        job, = jobs
        broadcast.action_pause()
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
        self.assertEqual(self.delivery.claim_batch(), [])
        self.segment.profile_ids = [Command.clear()]
        broadcast.action_resume()
        broadcast.action_resume()
        resumed, = self.delivery.claim_batch()
        self.assertEqual(resumed["id"], job["id"])
        self.assertFalse(self.delivery.authorize_send(job["id"], job["claim"]))
        self.assertTrue(self.delivery.authorize_send(resumed["id"], resumed["claim"]))
        broadcast.action_pause()
        self.delivery.finish(resumed["id"], resumed["claim"], "accepted")
        broadcast.action_resume()
        self.assertFalse(self.delivery.claim_batch())
        self.assertEqual(broadcast.audience_size, 1)

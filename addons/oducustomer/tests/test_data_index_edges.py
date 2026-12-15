from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.sql_db import db_connect
from odoo.tests import TransactionCase, tagged

from .. import data_index

LOCK = "SELECT pg_advisory_xact_lock(hashtext('oducustomer.data.index'))"


@tagged("post_install", "-at_install")
class TestDataIndexEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        user = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="data-index-edges", name="Index worker",
            group_ids=[Command.set([
                cls.env.ref("base.group_user").id, cls.env.ref("oducustomer.group_worker").id,
            ])],
        ))
        cls.worker = cls.env["oducustomer.delivery"].with_user(user)
        cls.index = cls.env["oducustomer.data.index"]
        cls.segments = cls.env["oducustomer.segment"]
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Indexed", email="indexed@example.test", external_id="data-index-edges", subscribed=True,
            attributes={"edge_idx_plan": "pro", "edge_idx_birthday": "2000-01-01"},
        ))
        cls.env["oducustomer.event"].track(
            cls.profile.external_id, "edge-idx-1", "edge-idx-paid", {"edge_idx_total": 5},
        )

    def revision(self):
        revisions = self.env["oducustomer.audience.revision"]
        revision = revisions.search([], limit=1) or revisions.create({})
        revision.write(dict(checked_at=False, counted_at=False, fingerprint=False))
        return revision

    def item(self, kind, name):
        return self.index.search([("kind", "=", kind), ("name", "=", name)])

    def test_usage_links_segments_and_campaigns(self):
        self.env.cr.execute(LOCK)
        self.index._refresh(fields.Datetime.now())
        plan = self.item("attribute", "edge_idx_plan")
        birthday = self.item("attribute", "edge_idx_birthday")
        paid = self.item("event", "edge-idx-paid")
        total = self.item("property", "edge_idx_total")
        self.assertEqual((plan.people, plan.value_types, plan.sample), (1, "string", "•••"))
        self.assertEqual((paid.observations, paid.value_types), (1, "event"))
        self.assertEqual((total.event_name, total.sample), ("edge-idx-paid", "###"))

        def smart(node):
            return self.segments.create(dict(
                name="Smart", kind="domain", smart_rules=dict(kind="all", children=[node]),
            ))

        legacy_attribute = self.segments.create(dict(
            name="Legacy attribute", kind="domain", attribute_key="edge_idx_plan", attribute_value="pro",
        ))
        legacy_event = self.segments.create(dict(name="Legacy event", kind="domain", event_name="edge-idx-paid"))
        smart_attribute = smart(dict(kind="attribute", key="edge_idx_plan", op="exists"))
        smart_event = smart(dict(kind="event", name="edge-idx-paid"))
        smart_property = smart(dict(kind="event", name="edge-idx-paid", key="edge_idx_total", op="exists"))
        other_property = smart(dict(kind="event", name="edge-idx-paid", key="edge_idx_other", op="exists"))
        mine = (legacy_attribute | legacy_event | smart_attribute | smart_event | smart_property | other_property)
        self.assertEqual(plan.segment_ids & mine, legacy_attribute | smart_attribute)
        self.assertEqual(paid.segment_ids & mine, legacy_event | smart_event | smart_property | other_property)
        self.assertEqual(total.segment_ids & mine, smart_property)
        self.assertFalse(birthday.segment_ids & mine)

        campaigns = self.env["oducustomer.campaign"]
        (plan | birthday | paid | total).invalidate_recordset(["segment_ids", "campaign_ids"])
        base = dict(name="Index usage", segment_id=legacy_event.id)
        dated = campaigns.create(dict(base, trigger="date", date_attribute="edge_idx_birthday"))
        triggered = campaigns.create(dict(base, trigger="event", trigger_event="edge-idx-paid"))
        goal = campaigns.create(dict(base, goal_event="edge-idx-paid"))
        unrelated = campaigns.create(dict(base, trigger_event="edge-idx-paid"))
        self.assertFalse(birthday.segment_ids & mine)
        self.assertEqual(birthday.campaign_ids, dated)
        self.assertFalse(plan.campaign_ids)
        self.assertEqual(paid.campaign_ids, triggered | goal)
        self.assertNotIn(unrelated, paid.campaign_ids)

    def test_new_segment_action_prefills_one_rule(self):
        self.env.cr.execute(LOCK)
        self.index._refresh(fields.Datetime.now())
        expected = {
            ("attribute", "edge_idx_plan"): dict(kind="attribute", key="edge_idx_plan", op="exists"),
            ("event", "edge-idx-paid"): dict(kind="event", name="edge-idx-paid"),
            ("property", "edge_idx_total"): dict(kind="event", name="edge-idx-paid", key="edge_idx_total", op="exists"),
        }
        for (kind, name), node in expected.items():
            action = self.item(kind, name).action_segment()
            self.assertEqual(action["res_model"], "oducustomer.segment")
            self.assertEqual(action["context"]["default_kind"], "domain")
            rules = action["context"]["default_smart_rules"]
            self.assertEqual(rules, dict(kind="all", children=[node]))
            segment = self.segments.with_context(action["context"]).create(dict(name="From index"))
            self.assertEqual(segment._audience(self.profile), self.profile)

    def test_catalog_refresh_cadence(self):
        self.env.cr.execute(LOCK)
        revision = self.revision()
        # Pin the clock just ahead of the fixtures' database timestamps.
        start = fields.Datetime.now() + timedelta(minutes=1)
        events = self.env["oducustomer.event"]
        worker = type(self.worker)

        def refresh(now, statistics):
            with patch.object(worker, "_audience_revisions", return_value=(statistics, "manual", "dynamic")), \
                    patch.object(fields.Datetime, "now", return_value=now):
                self.assertTrue(self.worker.refresh_audience(catalog=True))

        refresh(start, "data-1")
        paid = self.item("event", "edge-idx-paid")
        self.assertEqual((paid.observations, paid.recent_count), (1, 1))
        self.assertEqual((revision.fingerprint, revision.counted_at, revision.checked_at), ("data-1", start, start))

        # Within five minutes of a check the catalog is left alone.
        events.track(self.profile.external_id, "edge-idx-2", "edge-idx-paid")
        refresh(start + timedelta(minutes=4), "data-2")
        self.assertEqual((paid.observations, paid.recent_count), (1, 1))
        self.assertEqual((revision.fingerprint, revision.checked_at), ("data-1", start))

        # Unchanged table statistics only refresh the rolling 24-hour window.
        later = start + timedelta(minutes=6)
        refresh(later, "data-1")
        self.assertEqual((paid.observations, paid.recent_count), (1, 2))
        self.assertEqual((revision.counted_at, revision.checked_at), (start, later))
        self.assertEqual(self.item("attribute", "edge_idx_plan").recent_count, 0)

        # Changed statistics trigger a complete recount.
        recount = start + timedelta(minutes=12)
        refresh(recount, "data-2")
        self.assertEqual((paid.observations, paid.recent_count), (2, 2))
        self.assertEqual((revision.fingerprint, revision.counted_at), ("data-2", recount))

    def test_catalog_refresh_yields_to_a_concurrent_worker(self):
        other = db_connect(self.env.cr.dbname).cursor()
        try:
            # Take the worker's lock first, so that no other refresh holds the checkpoint row.
            other.execute(LOCK)
            revision = self.revision()
            self.assertTrue(self.worker.refresh_audience(catalog=True))
        finally:
            other.rollback()
            other.close()
        self.assertFalse(revision.checked_at)
        self.assertFalse(self.item("event", "edge-idx-paid"))

    def test_segment_observation_stops_at_its_time_budget(self):
        pending = [("observed_at", "=", False)]
        created = self.segments.create([dict(name=f"Budget {n}") for n in range(2)])
        waiting = self.segments.search_count(pending)
        with patch.object(data_index, "monotonic", side_effect=[0.0, 1.0]):
            self.assertTrue(self.worker.refresh_audience())
        self.assertEqual(self.segments.search_count(pending), waiting - 1)
        self.assertTrue(created.filtered(lambda segment: not segment.observed_at))

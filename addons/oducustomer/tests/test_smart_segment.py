import json
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSmartSegment(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.profiles = cls.env["oducustomer.profile"].create(
            [
                dict(
                    name=key,
                    external_id="smart-" + key,
                    subscribed=key != "out",
                    email=key + "@smart.example.test",
                    attributes=dict(plan=plan, score=score),
                )
                for key, plan, score in (
                    ("one", "pro", 30),
                    ("two", "pro", "3,5"),
                    ("three", "free", "1e999999"),
                    ("out", "pro", 30),
                )
            ]
        )
        cls.segments = cls.env["oducustomer.segment"]
        cls.base = cls.segments.create(
            dict(name="Base", profile_ids=[Command.set(cls.profiles.ids)])
        )
        cls.events = cls.env["oducustomer.event"]
        for index, person in enumerate(cls.profiles):
            for i in range(index + 1):
                cls.events.track(
                    person.external_id,
                    f"paid-{index}-{i}",
                    "smart-paid",
                    dict(total=15, secret="dont-copy-this"),
                )
        cls.now = fields.Datetime.now()

    def segment(self, *children, **values):
        return self.segments.create(
            dict(
                name="Smart",
                kind="domain",
                smart_rules=dict(
                    kind="all",
                    children=[dict(kind="segment", segment_id=self.base.id), *children],
                ),
                **values,
            )
        )

    def test_group_counts_and_legacy_intersection(self):
        segment = self.segment(
            dict(
                kind="any",
                children=[
                    dict(kind="attribute", key="score", op="gte", value="10"),
                    dict(
                        kind="event",
                        name="smart-paid",
                        occurrence="exact",
                        count=2,
                        days=1,
                        key="total",
                        op="lt",
                        value="20",
                    ),
                ],
            ),
            dict(
                kind="event",
                name="smart-paid",
                key="secret",
                op="eq",
                value="wrong",
                occurrence="none",
            ),
            email_suffix="@smart.example.test",
        )
        self.assertEqual(segment._audience(), self.profiles[:2])
        self.assertEqual(
            self.profiles.search(segment._membership_domain()),
            self.profiles[:2] | self.profiles[-1],
        )
        self.assertIn("event_ids", segment._membership_fields())
        self.assertIn("segment_ids", segment._membership_fields())
        self.assertEqual(
            self.profiles.search(
                json.loads(json.dumps(segment.action_members()["domain"]))
            ),
            self.profiles[:2],
        )
        self.assertEqual(self.profiles[1].matching_segments()[-1]["name"], segment.name)
        segment.write(dict(attribute_key="plan", attribute_value="free"))
        self.assertFalse(segment._audience())

    def test_event_window_and_negation(self):
        segment = self.segment(
            dict(
                kind="event", name="smart-paid", occurrence="at_most", count=1, days=1
            ),
            dict(kind="attribute", key="missing", op="exists", negate=True),
        )
        self.assertEqual(segment._audience(), self.profiles[:1])
        self.env.cr.execute(
            "UPDATE oducustomer_event SET create_date=%s WHERE external_id=%s",
            [self.now - timedelta(days=2), "paid-1-0"],
        )
        self.assertEqual(segment._audience(), self.profiles[:2])
        self.assertTrue(segment._audience(self.profiles[1]))
        preview = self.env["oducustomer.segment.explain"].new(
            dict(segment_id=segment.id, profile_id=self.profiles[2].id)
        )
        self.assertIn("✗", preview.result)
        self.assertIn("smart-paid", preview.result)

    def test_invalid_inputs_and_references(self):
        segment = self.segment()
        for rule in [
            dict(kind="event", name="x", count=0),
            dict(kind="attribute", key="score", op="gt", value="NaN"),
            dict(kind="segment", segment_id=segment.id),
            dict(kind="any", children=[]),
            dict(kind="email", metric="anything"),
        ]:
            with self.assertRaises(ValidationError):
                segment.smart_rules = dict(kind="all", children=[rule])
        other = self.segment(dict(kind="segment", segment_id=segment.id))
        with self.assertRaises(ValidationError):
            segment.smart_rules = dict(
                kind="all", children=[dict(kind="segment", segment_id=other.id)]
            )
        with self.assertRaises(ValidationError):
            segment.unlink()

    def test_data_index_and_usage(self):
        index = self.env["oducustomer.data.index"]
        index._refresh(self.now + timedelta(seconds=2))
        entry = index.search(
            [("event_name", "=", "smart-paid"), ("name", "=", "secret")]
        )
        self.assertEqual(entry.people, 4)
        self.assertEqual(entry.recent_count, 10)
        index._refresh_recent(self.now + timedelta(days=2))
        self.assertEqual(entry.recent_count, 0)
        self.assertEqual(entry.observations, 10)
        self.assertEqual(entry.value_types, "string")
        self.assertNotIn("dont-copy-this", json.dumps(entry.read(), default=str))
        rule = entry.action_segment()["context"]["default_smart_rules"]
        seg = self.segments.create(
            dict(name="Index user", kind="domain", smart_rules=rule)
        )
        index._refresh(self.now)
        self.assertIn(seg, entry.segment_ids)
        self.assertEqual(entry.observations, 10)
        self.assertEqual(seg._audience(), self.profiles[:3])
        self.assertIn("number", index.search([("name", "=", "score")]).value_types)
        self.profiles[0].attributes = {}
        index._refresh(self.now)
        self.assertEqual(index.search([("name", "=", "score")]).people, 3)

    def test_history_and_size(self):
        segment = self.segment(dict(kind="attribute", key="plan", op="eq", value="pro"))
        segment._observe_members(self.now)
        self.assertEqual(segment.members, 3)
        self.assertEqual(segment.subscribers, 2)
        segment._observe_members(self.now)
        self.assertEqual(len(segment.snapshot_ids), 1)
        self.profiles[1].attributes = dict(plan="free")
        segment._observe_members(self.now + timedelta(minutes=5))
        self.assertEqual(segment.members, 2)
        self.assertEqual(segment.snapshot_ids[0].departed, 1)
        self.assertTrue(segment.history_ids.filtered("left_at"))
        self.profiles[1].attributes = dict(plan="pro")
        segment._observe_members(self.now + timedelta(minutes=10))
        self.assertEqual(segment.members, 3)
        self.assertEqual(len(segment.history_ids), 4)

    def test_message_campaign_and_consent(self):
        campaign = self.env["oducustomer.campaign"].create(
            dict(name="Source", segment_id=self.base.id)
        )
        campaign._enroll()
        journey = campaign.journey_ids[0]
        delivery = self.env["oducustomer.delivery"].create(
            dict(
                profile_id=journey.profile_id.id,
                campaign_id=campaign.id,
                journey_id=journey.id,
                state="accepted",
                subject="Sample",
                body="<p>Hi</p>",
                due=self.now,
                finished_at=self.now,
            )
        )
        self.env["oducustomer.tracker"].create(
            dict(
                delivery_id=delivery.id,
                kind="click",
                destination="https://example.test/test",
                hits=2,
                last_at=self.now,
            )
        )
        for metric in ("accepted", "click", "open"):
            seg = self.segment(
                dict(kind="email", metric=metric, campaign_id=campaign.id, days=7)
            )
            self.assertEqual(
                seg._audience(),
                journey.profile_id if metric != "open" else self.profiles.browse(),
            )
        exact = self.segment(
            dict(kind="email", metric="click", destination="https://example.test/test")
        )
        self.assertEqual(exact._audience(), journey.profile_id)
        other = self.segment(
            dict(
                kind="email",
                metric="click",
                destination="https://example.test/test?other",
            )
        )
        self.assertFalse(other._audience())
        with self.assertRaises(AccessError):
            self.env["oducustomer.delivery"].with_user(
                self.env.ref("base.public_user")
            ).refresh_audience()

    def test_worker_catalog_and_snapshots(self):
        worker = self.env["oducustomer.delivery"].sudo()
        from unittest.mock import patch

        with patch.object(type(worker), "_worker"):
            worker.refresh_audience(catalog=True)
            self.assertTrue(self.env["oducustomer.audience.revision"].search([]))
            # A worker turn covers at most eight segments and can stop earlier
            # on its time budget. Older rows may already be waiting on upgrade.
            extra = self.segments.create([dict(name=f"Page {n}") for n in range(9)])
            self.assertTrue(worker.refresh_audience())
            for _ in range(self.segments.search_count([]) + 1):
                if not worker.refresh_audience():
                    break
            else:
                self.fail("Audience refresh did not drain the queue")
            self.assertTrue(all((extra | self.base).mapped("observed_at")))
            self.assertEqual(self.base.members, 4)
            self.assertFalse(worker.refresh_audience())

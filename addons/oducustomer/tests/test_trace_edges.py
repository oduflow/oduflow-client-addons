import json
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

from .. import trace_log


@tagged("post_install", "-at_install")
class TestTraceEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.traces = cls.env["oducustomer.trace"]
        cls.profiles = cls.env["oducustomer.profile"]

    def profile(self, **values):
        return self.profiles.create(dict(
            name="Traced", email="traced@example.test", external_id="trace-edges",
        ) | values)

    def queued(self, profile):
        return [
            row for _, line in self.traces._exchange([])
            if (row := json.loads(line)).get("profile_id") == profile.id
        ]

    def test_acknowledgements_are_validated(self):
        kept = self.traces.create(dict(line="{}", queued_at=fields.Datetime.now()))
        for invalid in (None, str(kept.id), (kept.id,), [0], [-kept.id], [True], [str(kept.id)],
                        list(range(1, trace_log.BATCH + 2))):
            with self.assertRaisesRegex(ValidationError, "Invalid trace acknowledgement"):
                self.traces._exchange(invalid)
        self.assertIn(kept.id, [row_id for row_id, _ in self.traces._exchange([])])
        self.assertNotIn(kept.id, [row_id for row_id, _ in self.traces._exchange([kept.id])])

    def test_undelivered_records_expire_after_a_day(self):
        now = fields.Datetime.now()
        old, recent = self.traces.create([
            dict(line='{"age":"old"}', queued_at=now - timedelta(days=1, minutes=5)),
            dict(line='{"age":"recent"}', queued_at=now - timedelta(hours=23)),
        ])
        self.traces._gc_trace()
        self.assertEqual((old | recent).exists(), recent)

    def test_traced_contact_creation_and_deletion_are_reported(self):
        with self.assertNoLogs("oducustomer.trace", level="INFO"):
            self.profile(external_id="trace-edges-quiet").unlink()
        with self.assertLogs("oducustomer.trace", level="INFO") as logs:
            continuous = self.profile(trace_enabled=True, subscribed=True)
            timed = self.profile(
                external_id="trace-edges-timed", trace_until=fields.Datetime.now() + timedelta(minutes=30),
            )
            ids = (continuous | timed).ids
            (continuous | timed).unlink()
        rows = [json.loads(line.split("OC_TRACE ")[1]) for line in logs.output]
        self.assertEqual(
            [(row["event"], row["profile_id"]) for row in rows if row["event"] != "profile.changed"],
            [("profile.created", ids[0]), ("profile.created", ids[1]),
             ("profile.deleted", ids[0]), ("profile.deleted", ids[1])],
        )
        created = {row["profile_id"]: row["subscribed"] for row in rows if row["event"] == "profile.created"}
        self.assertEqual(created, {ids[0]: True, ids[1]: False})
        self.assertNotIn("traced@example.test", str(rows))

    def test_full_batch_is_stored_once_before_commit(self):
        profile = self.profile()
        self.env.cr.flush()
        with patch.object(trace_log, "BATCH", 3):
            profile.trace_enabled = True
            profile.name = "Second"
            self.assertFalse(self.queued(profile))
            profile.name = "Third"
            # The third record fills the batch and is written without waiting for the commit.
            self.assertEqual(len(self.queued(profile)), 3)
            self.env.cr.flush()
            self.assertEqual(len(self.queued(profile)), 3)
            profile.name = "Fourth"
            self.assertEqual(len(self.queued(profile)), 3)
            self.env.cr.flush()
        rows = self.queued(profile)
        self.assertEqual([row["event"] for row in rows], ["profile.changed"] * 4)
        self.assertEqual(len({row["trace_id"] for row in rows}), 4)

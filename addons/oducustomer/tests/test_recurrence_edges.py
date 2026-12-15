from datetime import date, datetime, timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRecurrenceEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.marketer = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            name="Newsletter editor", login="newsletter-edges",
            group_ids=[Command.set([cls.env.ref("base.group_user").id,
                                    cls.env.ref("oducustomer.group_marketer").id])],
        ))
        cls.series = cls.env["oducustomer.recurrence"].with_user(cls.marketer)
        profile = cls.env["oducustomer.profile"].create(dict(
            name="Ada", external_id="newsletter-edge", email="newsletter-edge@example.test", subscribed=True,
        ))
        cls.due = datetime(2024, 1, 1, 9)
        cls.values = dict(
            name="Edge news", start_date=cls.due.date(), cadence="daily", timezone="UTC", local_time="09:00",
            template_id=cls.env["oducustomer.template"].create(dict(
                name="News", subject="Issue", body="<p>News</p>",
            )).id,
            segment_id=cls.env["oducustomer.segment"].create(dict(
                name="Readers", profile_ids=[Command.link(profile.id)],
            )).id,
        )

    def at(self, moment):
        return patch.object(fields.Datetime, "now", return_value=moment)

    def test_empty_sets_and_draft_deletion(self):
        self.assertTrue(self.series.write({"name": "Nothing to rename"}))
        draft = self.series.create(self.values)
        draft.name = "Renamed"
        draft.unlink()
        self.assertFalse(draft.exists())

    def test_actions_ignore_other_states(self):
        draft = self.series.create(self.values)
        self.assertFalse(draft.action_resume())
        self.assertFalse(draft.action_pause())
        self.assertFalse(draft.action_finish())
        self.assertEqual(draft.state, "draft")
        self.assertFalse(draft.next_run or draft.publisher_id)
        with self.at(self.due - timedelta(minutes=1)):
            self.assertTrue(draft.action_start())
            self.assertFalse(draft.action_start())
        self.assertEqual((draft.state, draft.next_run, draft.publisher_id), ("running", self.due, self.marketer))
        self.assertTrue(draft.action_finish())
        self.assertFalse(draft.action_pause())
        self.assertFalse(draft.action_finish())
        self.assertEqual(draft.state, "done")
        self.assertFalse(draft.upcoming)

    def test_upcoming_explains_invalid_and_exhausted_rules(self):
        unzoned = self.series.new(dict(self.values, timezone=False))
        self.assertEqual(unzoned.upcoming, "Choose a time zone.")
        unselected = self.series.new(dict(self.values, cadence="weekly", monday=False))
        self.assertEqual(unselected.upcoming, "Select at least one weekday.")
        ended = self.series.create(dict(self.values, end_date=date(2024, 1, 31)))
        with self.at(datetime(2024, 2, 1)):
            self.assertEqual(ended.upcoming, "No future dates in this schedule.")
            with self.assertRaisesRegex(ValidationError, "No future dates in this schedule."):
                ended.action_start()
        self.assertEqual(ended.state, "draft")
        with self.at(datetime(2024, 1, 30, 12)):
            ended.invalidate_recordset(["upcoming"])
            self.assertEqual(ended.upcoming, "2024-01-31 · 09:00 UTC")
            ended.end_date = False
            self.assertEqual(ended.upcoming.splitlines(), [
                "2024-01-31 · 09:00 UTC", "2024-02-01 · 09:00 UTC", "2024-02-02 · 09:00 UTC",
            ])

    def test_monthly_day_before_the_anchor_moves_to_the_next_cycle(self):
        schedule = self.series.create(dict(
            self.values, cadence="monthly", month_day=5, start_date=date(2024, 1, 31),
        ))
        self.assertEqual(schedule._next_after(self.due), datetime(2024, 2, 5, 9))
        self.assertEqual(schedule._next_after(datetime(2024, 2, 5, 9)), datetime(2024, 3, 5, 9))
        schedule.interval = 2
        self.assertEqual(schedule._next_after(self.due), datetime(2024, 3, 5, 9))
        self.assertEqual(schedule._next_after(datetime(2024, 3, 5, 9)), datetime(2024, 5, 5, 9))

    def test_calendar_stops_at_the_last_representable_date(self):
        # 9999-12-31 is a Friday. The following Monday does not exist.
        weekly = self.series.create(dict(self.values, cadence="weekly", start_date=date(9999, 12, 31)))
        self.assertFalse(weekly._next_after(self.due))
        self.assertEqual(weekly.upcoming, "No future dates in this schedule.")
        daily = self.series.create(dict(self.values, start_date=date(9999, 12, 31)))
        last = datetime(9999, 12, 31, 9)
        self.assertEqual(daily._next_after(self.due), last)
        self.assertFalse(daily._next_after(last, issued=last.date()))
        self.assertEqual(daily.upcoming, "9999-12-31 · 09:00 UTC")

    def test_skipped_issue_has_no_broadcast_to_open(self):
        schedule = self.series.create(self.values)
        with self.at(self.due - timedelta(minutes=1)):
            schedule.action_start()
        self.assertEqual(self.series.sudo()._run_due(self.due + timedelta(hours=2)), 1)
        run = schedule.run_ids
        self.assertEqual((run.outcome, run.local_date), ("late", self.due.date()))
        self.assertFalse(run.broadcast_id)
        self.assertFalse(run.action_open_broadcast())
        self.assertEqual(schedule.next_run, self.due + timedelta(days=1))

from datetime import date, datetime, timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from ..recurrence import BATCH_SIZE


@tagged("post_install", "-at_install")
class TestRecurrence(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.marketer, cls.worker = users.create(
            [
                dict(
                    name=login,
                    login=login,
                    group_ids=[
                        Command.set(
                            [
                                cls.env.ref("base.group_user").id,
                                cls.env.ref("oducustomer." + group).id,
                            ]
                        )
                    ],
                )
                for login, group in (
                    ("newsletter-marketer", "group_marketer"),
                    ("newsletter-worker", "group_worker"),
                )
            ]
        )
        cls.delivery = cls.env["oducustomer.delivery"].with_user(cls.worker)
        cls.series = cls.env["oducustomer.recurrence"].with_user(cls.marketer)
        cls.topic = cls.env["oducustomer.topic"].create({"name": "Product updates"})
        cls.profile = cls.env["oducustomer.profile"].create(
            dict(
                name="Ada",
                external_id="newsletter-a",
                email="newsletter-a@example.test",
                subscribed=True,
                topic_ids=[Command.link(cls.topic.id)],
            )
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(
                name="Newsletter subscribers",
                profile_ids=[Command.link(cls.profile.id)],
            )
        )
        cls.template = cls.env["oducustomer.template"].create(
            dict(
                name="Current news",
                subject="First issue",
                body="<p>News</p>",
            )
        )
        cls.due = datetime(2024, 1, 1, 9)
        cls.values = dict(
            name="Weekly news",
            start_date=cls.due.date(),
            cadence="daily",
            timezone="UTC",
            local_time="09:00",
            template_id=cls.template.id,
            segment_id=cls.segment.id,
            topic_id=cls.topic.id,
            emails_per_minute=12,
            send_priority="low",
            frequency_count=2,
            frequency_hours=48,
        )

    def start(self, **kw):
        schedule = self.series.create(self.values | kw)
        with patch.object(
            fields.Datetime, "now", return_value=self.due - timedelta(minutes=1)
        ):
            schedule.action_start()
        return schedule

    def test_calendar_interval_and_short_months(self):
        schedule = self.series.create(
            self.values
            | dict(
                cadence="weekly",
                interval=2,
                start_date=date(2024, 1, 3),
                thursday=True,
            )
        )
        self.assertEqual(schedule._next_after(self.due), datetime(2024, 1, 4, 9))
        self.assertEqual(
            schedule._next_after(datetime(2024, 1, 4, 9)), datetime(2024, 1, 15, 9)
        )
        schedule.write(
            dict(
                cadence="monthly", interval=1, month_day=31, end_date=date(2024, 3, 31)
            )
        )
        slot = schedule._next_after(self.due)
        for day in [date(2024, 1, 31), date(2024, 2, 29), date(2024, 3, 31)]:
            self.assertEqual(slot.date(), day)
            slot = schedule._next_after(slot)
        self.assertFalse(slot)
        schedule.write(dict(cadence="daily", interval=3, end_date=False))
        self.assertEqual(
            schedule._next_after(datetime(2024, 1, 3, 9)), datetime(2024, 1, 6, 9)
        )

    def test_calendar_dst_gap_and_repeat(self):
        schedule = self.series.create(
            self.values | dict(timezone="Europe/Warsaw", local_time="02:30")
        )
        self.assertEqual(
            schedule._next_after(datetime(2024, 3, 31)), datetime(2024, 3, 31, 1, 30)
        )
        self.assertEqual(
            schedule._next_after(datetime(2024, 4, 1)), datetime(2024, 4, 1, 0, 30)
        )
        first = schedule._next_after(datetime(2024, 10, 27))
        self.assertEqual(first, datetime(2024, 10, 27, 0, 30))
        self.assertEqual(schedule._next_after(first), datetime(2024, 10, 28, 1, 30))
        self.assertEqual(
            schedule._next_after(datetime(2024, 10, 27, 1, 0)),
            datetime(2024, 10, 28, 1, 30),
        )

    def test_rules_and_permissions(self):
        for bad in (
            dict(interval=0),
            dict(local_time="24:00"),
            dict(cadence="weekly", monday=False),
            dict(cadence="monthly", month_day=32),
            dict(end_date=date(2023, 12, 31)),
            dict(emails_per_minute=-1),
        ):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.series.create(self.values | bad)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.start(frequency_hours=-1)
        schedule = self.series.with_context(default_next_run=self.due).create(
            self.values | dict(state="running", publisher_id=self.worker.id)
        )
        self.assertEqual(schedule.state, "draft")
        self.assertFalse(schedule.next_run or schedule.publisher_id)
        with self.assertRaises(UserError):
            schedule.write(dict(state="running"))
        with self.assertRaises(AccessError):
            schedule.with_user(self.worker).action_start()
        with self.assertRaises(AccessError):
            self.delivery.with_user(self.marketer).refresh_segments()
        with self.assertRaises(AccessError):
            self.env["oducustomer.recurrence.run"].with_user(self.marketer).create({})

    def test_publish_current_content_and_audience_once(self):
        schedule = self.start(end_date=self.due.date())
        self.assertEqual(schedule.estimate, 1)
        self.assertEqual(schedule.next_run, self.due)
        self.assertIn("2024-01-01", schedule.upcoming)
        self.template.subject = "Updated issue"
        self.profile.subscribed = False
        for key, eligible in (("newsletter-b", True), ("newsletter-c", False)):
            self.profile.copy(
                dict(
                    name=key,
                    external_id=key,
                    email=key + "@example.test",
                    subscribed=True,
                    segment_ids=[Command.set(self.segment.ids)],
                    topic_ids=[Command.set(self.topic.ids if eligible else [])],
                )
            )
        with patch.object(fields.Datetime, "now", return_value=self.due):
            for _ in range(2):
                self.delivery.refresh_segments()
        self.assertEqual(len(schedule.run_ids), 1)
        self.assertEqual(schedule.state, "done")
        self.assertFalse(schedule.next_run)
        broadcast = schedule.last_broadcast_id
        self.assertEqual(
            schedule.run_ids.action_open_broadcast()["res_id"], broadcast.id
        )
        self.assertEqual(broadcast.create_uid, self.marketer)
        self.assertEqual(broadcast.send_priority, "low")
        self.assertEqual(broadcast.emails_per_minute, 12)
        self.assertEqual(broadcast.frequency_count, 2)
        self.assertEqual(broadcast.audience_size, 1)
        self.assertEqual(
            broadcast.campaign_id.journey_ids.profile_id.external_id, "newsletter-b"
        )
        self.template.subject = "Later edit"
        self.assertEqual(broadcast.campaign_id.revision[0]["subject"], "Updated issue")
        duplicate = schedule.copy()
        self.assertEqual(duplicate.state, "draft")
        self.assertFalse(
            duplicate.run_ids or duplicate.next_run or duplicate.publisher_id
        )
        with self.assertRaises(UserError):
            schedule.unlink()

    def test_pause_resume_skips_paused_dates_and_never_reissues(self):
        schedule = self.start()
        with self.assertRaises(UserError):
            schedule.name = "Changed"
        with patch.object(fields.Datetime, "now", return_value=self.due):
            self.delivery.refresh_segments()
        schedule.action_pause()
        self.assertFalse(schedule.next_run)
        schedule.local_time = "10:00"
        with patch.object(fields.Datetime, "now", return_value=self.due):
            schedule.action_resume()
        self.assertEqual(schedule.next_run, datetime(2024, 1, 2, 10))
        schedule.action_pause()
        with patch.object(
            fields.Datetime, "now", return_value=datetime(2024, 1, 9, 12)
        ):
            schedule.action_resume()
        self.assertEqual(schedule.next_run, datetime(2024, 1, 10, 10))
        previous = schedule.last_broadcast_id
        self.assertEqual(previous.state, "sending")
        with patch.object(fields.Datetime, "now", return_value=schedule.next_run):
            self.delivery.refresh_segments()
        self.assertEqual(
            set(schedule.run_ids.mapped("outcome")), {"published", "overlap"}
        )
        self.assertEqual(schedule.last_broadcast_id, previous)
        schedule.action_finish()
        self.assertFalse(schedule.next_run)
        self.assertEqual(schedule.state, "done")

    def test_late_batch_is_bounded_and_skips_backlog(self):
        schedules = self.series.browse()
        for _ in range(BATCH_SIZE + 1):
            schedules |= self.start()
        now = self.due + timedelta(days=230, hours=2)
        self.series.sudo()._run_due(now)
        self.assertEqual(len(schedules.run_ids), BATCH_SIZE)
        self.series.sudo()._run_due(now)
        self.assertEqual(len(schedules.run_ids), BATCH_SIZE + 1)
        self.assertEqual(set(schedules.run_ids.mapped("outcome")), {"late"})
        self.assertEqual(
            set(schedules.mapped("next_run")), {self.due + timedelta(days=231)}
        )
        self.assertFalse(schedules.last_broadcast_id)

    def test_revoked_authority_pauses_with_history(self):
        schedule = self.start()
        self.marketer.group_ids = [
            Command.unlink(self.env.ref("oducustomer.group_marketer").id)
        ]
        with patch.object(fields.Datetime, "now", return_value=self.due):
            self.delivery.refresh_segments()
        schedule = schedule.sudo()
        self.assertEqual(schedule.state, "paused")
        self.assertFalse(schedule.next_run or schedule.last_broadcast_id)
        self.assertEqual(schedule.run_ids.outcome, "error")
        self.assertTrue(schedule.problem)

    def test_blocked_template_does_not_leave_draft_or_stop_other_issues(self):
        blocked = self.start(name="Blocked newsletter")
        good = self.start(name="Valid newsletter")
        model = type(self.env["oducustomer.broadcast"])
        confirm = model.action_confirm

        def reject(broadcast):
            if broadcast.name.startswith("Blocked newsletter"):
                raise ValidationError("Template requires review")
            return confirm(broadcast)

        with (
            patch.object(model, "action_confirm", reject),
            patch.object(fields.Datetime, "now", return_value=self.due),
        ):
            self.delivery.refresh_segments()
        self.assertEqual(blocked.state, "paused")
        self.assertEqual(blocked.problem, "Template requires review")
        self.assertFalse(
            self.env["oducustomer.broadcast"].search(
                [("name", "=", "Blocked newsletter · 2024-01-01")]
            )
        )
        self.assertEqual(good.run_ids.outcome, "published")

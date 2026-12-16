from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPerformanceReport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Reader", external_id="report-reader", email="report-reader@example.test", subscribed=True,
        ))
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Report", profile_ids=[Command.link(cls.profile.id)],
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Report", subject="Report", body="<p>Report</p>",
        ))
        cls.report = cls.env["oducustomer.delivery"].with_context(tz="Asia/Tokyo")

    def campaign(self, name, steps=None):
        return self.env["oducustomer.campaign"].create(dict(
            name=name, segment_id=self.segment.id,
            step_ids=[Command.create(step) for step in steps or [dict(kind="email", template_id=self.template.id)]],
        ))

    def accepted(self, campaign, at, **values):
        return self.env["oducustomer.delivery"].create(dict(dict(
            campaign_id=campaign.id, profile_id=self.profile.id, journey_id=campaign.journey_ids.id,
            step_sequence=1, subject="Report", body="<p>Report</p>", state="accepted",
            due=at, claimed_at=at, finished_at=at,
        ), **values))

    def test_default_period_is_the_last_thirty_local_days(self):
        campaign = self.campaign("Recent")
        campaign.action_schedule()
        now = fields.Datetime.now()
        recent = self.accepted(campaign, now)
        self.accepted(campaign, now - timedelta(days=31))
        today = datetime.now(ZoneInfo("Asia/Tokyo")).date()
        result = self.report.performance()
        self.assertEqual(result["end"], today.isoformat())
        self.assertEqual(result["start"], (today - timedelta(days=29)).isoformat())
        row, = [row for row in result["campaigns"] if row["id"] == campaign.id]
        self.assertEqual(row, dict(id=campaign.id, name="Recent", accepted=1, opened=0, clicked=0))
        action = self.report.performance_deliveries(None, None, "accepted", campaign.id)
        self.assertEqual(self.report.search(action["domain"]), recent)

    def test_invalid_periods_and_measures_are_rejected(self):
        for start, end in (("2024-13-01", "2024-12-01"), (None, "2024-03-01"), ("2024-03-01", None),
                           ("9999-12-01", "9999-12-31"), (20240301, 20240302)):
            with self.assertRaisesRegex(ValidationError, "Choose a valid start and end date."):
                self.report.performance(start, end)
        with self.assertRaisesRegex(ValidationError, "Unknown report measure."):
            self.report.performance_deliveries("2024-03-01", "2024-03-02", "bounced")
        with self.assertRaisesRegex(ValidationError, "Select a campaign"):
            self.report.email_step_performance("2024-03-01", "2024-03-02", "12")

    def test_drilldown_without_a_campaign_spans_all_campaigns(self):
        first, second = self.campaign("First"), self.campaign("Second")
        first.action_schedule()
        second.action_schedule()
        at = fields.Datetime.to_datetime("2024-03-10 03:00:00")
        deliveries = self.accepted(first, at) | self.accepted(second, at)
        self.env["oducustomer.tracker"].create(dict(delivery_id=deliveries[0].id, kind="open", hits=1))
        action = self.report.performance_deliveries("2024-03-10", "2024-03-10", "accepted")
        self.assertEqual((action["name"], action["res_model"]), ("SMTP accepted", "oducustomer.delivery"))
        found = self.report.search(action["domain"])
        self.assertEqual(found & deliveries, deliveries)
        self.assertEqual(set(found.mapped("state")), {"accepted"})
        opened = self.report.performance_deliveries("2024-03-10", "2024-03-10", "opened")
        self.assertEqual(opened["name"], "Opened emails")
        self.assertEqual(self.report.search(opened["domain"]) & deliveries, deliveries[0])
        scoped = self.report.performance_deliveries("2024-03-10", "2024-03-10", "clicked", second.id)
        self.assertEqual(scoped["name"], "Clicked emails")
        self.assertFalse(self.report.search(scoped["domain"]))

    def test_step_report_handles_missing_campaigns_and_steps_without_goals(self):
        day = "2024-03-10"
        draft = self.campaign("Draft")
        self.assertEqual(self.report.email_step_performance(day, day, draft.id), [])
        removed = draft.id
        draft.unlink()
        self.assertEqual(self.report.email_step_performance(day, day, removed), [])
        campaign = self.campaign("No goals", [
            dict(kind="email", template_id=self.template.id, sequence=1, label="Welcome"),
            dict(kind="wait", min_minutes=5, max_minutes=5, sequence=2),
            dict(kind="email", template_id=self.template.id, sequence=3),
        ])
        campaign.action_schedule()
        at = fields.Datetime.to_datetime("2024-03-10 03:00:00")
        self.accepted(campaign, at)
        self.accepted(campaign, at, step_sequence=3)
        self.accepted(campaign, at, step_sequence=3, state="failed")
        rows = self.report.email_step_performance(day, day, campaign.id)
        self.assertEqual([(r["position"], r["event"], r["recipients"], r["converted"]) for r in rows],
                         [(1, None, 1, 0), (3, None, 1, 0)])
        self.assertEqual(rows[0]["name"], "Welcome")
        self.assertTrue(rows[1]["name"])

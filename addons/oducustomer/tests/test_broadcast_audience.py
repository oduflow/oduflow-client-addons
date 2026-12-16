from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestBroadcastAudience(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.target = "https://signup.example.test/register"
        cls.other = "https://signup.example.test/details"
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Invitation", subject="Invitation",
            body=f'<p><a href="{cls.target}">Register</a><a href="{cls.other}">Details</a></p>',
        ))
        cls.people = cls.env["oducustomer.profile"].create([
            dict(name=key, external_id="invite-" + key, subscribed=True,
                 email=key + "@invite.example.test")
            for key in ("registered", "details", "neither", "missing", "failed", "unsubscribed")
        ])
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Invited", profile_ids=[Command.set(cls.people.ids)],
        ))
        cls.source = cls.env["oducustomer.broadcast"].create(dict(
            name="Invite", template_id=cls.template.id, segment_id=cls.segment.id,
        ))
        cls.source.action_confirm()
        cls.source._capture_due()
        campaign = cls.source.campaign_id
        for journey in campaign.journey_ids:
            name = journey.profile_id.name
            delivery = cls.env["oducustomer.delivery"].create(dict(
                campaign_id=campaign.id, profile_id=journey.profile_id.id,
                journey_id=journey.id, step_sequence=1, due=fields.Datetime.now(),
                state="failed" if name == "failed" else "accepted",
                subject=cls.template.subject, body=cls.template.body,
            ))
            if name == "missing":
                continue
            cls.env["oducustomer.tracker"].create([
                dict(delivery_id=delivery.id, kind="click", destination=cls.target,
                     hits=2 if name == "registered" else 0),
                dict(delivery_id=delivery.id, kind="click", destination=cls.other,
                     hits=1 if name == "details" else 0),
                dict(delivery_id=delivery.id, kind="open", hits=1 if name == "details" else 0),
            ])
        cls.people[-1].subscribed = False
        cls.template.body = "<p>Revised since publication</p>"
        cls.segment.profile_ids = [Command.clear()]

    def _reminder(self, **values):
        return self.env["oducustomer.broadcast"].create(dict(
            name="Reminder", template_id=self.template.id,
            previous_broadcast_id=self.source.id, **values,
        ))

    def test_previous_email_filters_and_exact_link(self):
        reminder = self._reminder()
        self.assertEqual(reminder.click_options, [self.target, self.other])
        for metric, link, expected in [
            ("accepted", False, self.people[:4]),
            ("open", False, self.people[1]),
            ("click", False, self.people[:2]),
            ("click", self.target, self.people[0]),
            ("no_click", self.target, self.people[1:3]),
            ("no_click", False, self.people[2]),
        ]:
            reminder.write(dict(previous_metric=metric, click_destination=link))
            self.assertEqual(reminder.estimate, len(expected))
            self.assertEqual(self.people.search(reminder._audience()), expected)

    def test_scheduled_reminder_uses_latest_clicks(self):
        later = fields.Datetime.now() + timedelta(days=1)
        reminder = self._reminder(previous_metric="no_click", click_destination=self.target,
                                  timing="later", scheduled_at=later)
        self.assertEqual(reminder.estimate, 2)
        reminder.action_confirm()
        tracker = self.people[2].delivery_ids.tracker_ids.filtered(lambda t: t.destination == self.target)
        tracker.hits = 1
        with patch.object(fields.Datetime, "now", return_value=later):
            self.assertTrue(reminder._capture_due())
        self.assertEqual(reminder.campaign_id.journey_ids.profile_id, self.people[1])

    def test_local_reminder_intersects_segment(self):
        self.segment.profile_ids = [Command.set(self.people[:2].ids)]
        reminder = self._reminder(previous_metric="no_click", click_destination=self.target,
                                  timing="local", segment_id=self.segment.id,
                                  local_date=fields.Datetime.now().date() + timedelta(days=2))
        self.assertEqual(reminder.estimate, 1)
        reminder.action_confirm()
        with patch.object(fields.Datetime, "now", return_value=reminder.scheduled_at):
            self.assertTrue(reminder._capture_due())
        page = self.env["oducustomer.admission.page"].search([("campaign_id", "=", reminder.campaign_id.id)])
        self.assertEqual(page.members, self.people[1].ids)

    def test_invalid_prior_link_and_disabled_tracking(self):
        reminder = self._reminder(previous_metric="no_click", click_destination="https://invalid.example.test")
        with self.assertRaises(ValidationError):
            reminder.action_confirm()
        source = self.source.copy({"track_engagement": False})
        reminder.write(dict(previous_broadcast_id=source.id, click_destination=False))
        with self.assertRaises(ValidationError):
            reminder.action_confirm()
        source.action_confirm()
        source._capture_due()
        with self.assertRaises(ValidationError):
            reminder.action_confirm()
        reminder.previous_metric = "accepted"
        self.assertFalse(reminder.setup_issue)

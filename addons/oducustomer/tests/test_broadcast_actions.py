from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestBroadcastActions(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The running service keeps the installed singletons. Use private ones here.
        for name, model, values in (
            ("tracking_queue", "oducustomer.tracking.queue", {}),
            ("service_config", "oducustomer.service.config", {"public_url": "https://tracking.example.test"}),
        ):
            cls.env["ir.model.data"].search(
                [("module", "=", "oducustomer"), ("name", "=", name)]
            ).res_id = cls.env[model].create(values).id
        cls.worker = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="broadcast-actions-worker", name="Worker",
            group_ids=[Command.set([cls.env.ref("base.group_user").id,
                                    cls.env.ref("oducustomer.group_worker").id])],
        ))
        cls.delivery = cls.env["oducustomer.delivery"].with_user(cls.worker)
        cls.people = cls.env["oducustomer.profile"].create([
            dict(name=key, external_id="action-" + key, email=key + "@actions.example.test", subscribed=True)
            for key in ("one", "two", "three", "four", "five", "six")
        ])
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Actions", profile_ids=[Command.set(cls.people[:3].ids)],
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Actions", subject="Hello {{name}}", body='<p><a href="https://a.example.test">A</a></p>',
        ))

    def draft(self, **values):
        return self.env["oducustomer.broadcast"].create(dict(
            dict(name="Actions", template_id=self.template.id, segment_id=self.segment.id), **values,
        ))

    def claimed(self, broadcast):
        jobs = self.delivery.claim_batch(include_progress=True)["jobs"]
        ids = set(broadcast.campaign_id.delivery_ids.ids)
        return [job for job in jobs if job["id"] in ids]

    def summary(self, broadcast):
        return self.env["oducustomer.workflow.summary"].search([("campaign_id", "=", broadcast.campaign_id.id)])

    def test_draft_guards_cover_empty_sets_and_deletion(self):
        broadcasts = self.env["oducustomer.broadcast"]
        self.assertTrue(broadcasts.write({"name": "Nothing to edit"}))
        empty = broadcasts.create({"name": "No audience"})
        self.assertEqual(empty.estimate, 0)
        self.assertEqual(empty.setup_issue, "Choose an email template and a segment or previous broadcast.")
        draft = self.draft()
        self.assertEqual(draft.estimate, 3)
        draft.action_pause()
        draft.action_resume()
        self.assertEqual(draft.state, "draft")
        self.assertFalse(draft.campaign_id)
        (draft | empty).unlink()
        self.assertFalse((draft | empty).exists())

    def test_review_reports_schedule_and_goal_issues(self):
        past = fields.Datetime.now() - timedelta(minutes=1)
        for values, issue in (
            (dict(timing="later"), "Choose a future send time."),
            (dict(timing="later", scheduled_at=past), "Choose a future send time."),
            (dict(timing="local"), "Choose a local date and a fallback time zone."),
            (dict(frequency_count=-1), "Check the email limit and rolling period."),
            (dict(frequency_count=1, frequency_hours=0), "Check the email limit and rolling period."),
            (dict(conversion_event="purchase", conversion_days=0),
             "Choose a conversion event and a window from 1 to 365 days."),
            (dict(conversion_event="   "), "Choose a conversion event and a window from 1 to 365 days."),
        ):
            draft = self.draft(**values)
            self.assertEqual(draft.setup_issue, issue)
            with self.assertRaisesRegex(ValidationError, issue[:30]):
                draft.action_confirm()
            self.assertEqual(draft.state, "draft")
        later = self.draft(timing="later", scheduled_at=fields.Datetime.now() + timedelta(hours=1),
                           conversion_event="purchase", conversion_days=365)
        self.assertFalse(later.setup_issue)

    def test_review_time_zone_follows_context_then_user(self):
        draft = self.draft()
        self.env.user.tz = "Asia/Tokyo"
        self.assertEqual(draft.with_context(tz="Europe/Warsaw").review_timezone, "Europe/Warsaw")
        self.assertEqual(draft.with_context(tz=False).review_timezone, "Asia/Tokyo")
        self.env.user.tz = False
        draft.invalidate_recordset(["review_timezone"])
        self.assertEqual(draft.with_context(tz=False).review_timezone, "UTC")

    def test_draft_actions_open_test_send_review_and_csv_wizard(self):
        empty = self.env["oducustomer.broadcast"].create({"name": "No template"})
        with self.assertRaises(UserError):
            empty.action_test_email()
        draft = self.draft(preview_profile_id=self.people[0].id)
        action = draft.action_test_email()
        self.assertEqual(action["res_model"], "oducustomer.campaign")
        test = self.env["oducustomer.campaign"].browse(action["res_id"])
        self.assertEqual(test.name, "Test · Actions")
        self.assertEqual(test.journey_ids.profile_id, self.people[0])
        self.assertFalse(draft.campaign_id)
        self.people[0].subscribed = False
        with self.assertRaises(UserError):
            draft.action_test_email()
        self.people[0].subscribed = True

        wizard = draft.action_csv_recipients()
        self.assertEqual((wizard["res_model"], wizard["target"]), ("oducustomer.broadcast.csv", "new"))
        self.assertEqual(wizard["context"], {"default_broadcast_id": draft.id})
        review = draft.action_review()
        self.assertEqual((review["res_model"], review["res_id"], review["target"]),
                         ("oducustomer.broadcast", draft.id, "new"))
        self.assertEqual(review["views"], [(self.env.ref("oducustomer.view_broadcast_review").id, "form")])

        self.assertEqual(draft.action_confirm(), {"type": "ir.actions.act_window_close"})
        self.assertEqual(draft.state, "scheduled")
        with self.assertRaises(UserError):
            draft.action_test_email()
        with self.assertRaises(UserError):
            draft.action_csv_recipients()

    def test_recipient_outcomes_and_result_actions(self):
        outcomes = dict(self.env["oducustomer.journey"].fields_get(["broadcast_outcome"])["broadcast_outcome"]["selection"])
        self.assertEqual(outcomes, dict(self.env["oducustomer.delivery"]._fields["state"]._description_selection(self.env)))
        broadcast = self.draft()
        broadcast.action_confirm()
        self.assertTrue(broadcast._capture_due())
        journeys = broadcast.campaign_id.journey_ids
        self.assertEqual(journeys.mapped("broadcast_outcome"), ["pending"] * 3)
        self.people[2].subscribed = False
        jobs = self.claimed(broadcast)
        self.assertEqual(len(jobs), 2)
        first = jobs[0]
        self.assertTrue(self.delivery.authorize_send(first["id"], first["claim"]))
        self.delivery.finish(first["id"], first["claim"], "accepted", smtp_code=250)
        journeys.invalidate_recordset()
        by_profile = {journey.profile_id: journey.broadcast_outcome for journey in journeys}
        accepted = self.env["oducustomer.delivery"].browse(first["id"]).profile_id
        self.assertEqual(by_profile.pop(self.people[2]), "skipped")
        self.assertEqual(by_profile.pop(accepted), "accepted")
        self.assertEqual(list(by_profile.values()), ["claimed"])

        recipients = broadcast.action_recipients()
        self.assertEqual(recipients["views"], [(self.env.ref("oducustomer.view_broadcast_recipients").id, "list")])
        self.assertEqual(self.env[recipients["res_model"]].search(recipients["domain"]), journeys)
        deliveries = broadcast.action_deliveries()
        self.assertEqual(deliveries["res_model"], "oducustomer.delivery")
        self.assertEqual(self.env["oducustomer.delivery"].search(deliveries["domain"]),
                         broadcast.campaign_id.delivery_ids)
        self.assertEqual(len(broadcast.campaign_id.delivery_ids), 2)

    def test_completed_broadcast_ignores_pause(self):
        self.segment.profile_ids = [Command.set(self.people[0].ids)]
        broadcast = self.draft()
        broadcast.action_confirm()
        job, = self.claimed(broadcast)
        self.assertTrue(self.delivery.authorize_send(job["id"], job["claim"]))
        self.delivery.finish(job["id"], job["claim"], "accepted", smtp_code=250)
        self.assertEqual(broadcast.state, "sending")
        self.summary(broadcast)._refresh()
        self.assertEqual(broadcast.state, "complete")
        self.assertFalse(broadcast.ramp_history_ids)
        broadcast.action_pause()
        broadcast.action_resume()
        self.assertEqual(broadcast.state, "complete")
        self.assertEqual((broadcast.accepted, broadcast.pending), (1, 0))

    def test_local_schedule_samples_variants_across_time_zones(self):
        stamp = fields.Datetime.to_datetime
        self.segment.profile_ids = [Command.set(self.people.ids)]
        self.people[0].attributes = {"timezone": "America/New_York"}
        other = self.template.copy(dict(name="B", subject="B", body='<p><a href="https://b.example.test">B</a></p>'))
        broadcast = self.draft(
            timing="local", local_date="2030-06-03", local_clock="09:00", fallback_zone="Asia/Kathmandu",
            ab_enabled=True, ab_template_id=other.id, ab_percent=50, ab_minutes=5,
        )
        with patch.object(fields.Datetime, "now", return_value=stamp("2030-01-01 00:00:00")):
            self.assertEqual((broadcast.ab_group_size, broadcast.ab_remaining), (1, 4))
            broadcast.action_confirm()
        self.assertEqual(broadcast.scheduled_at, stamp("2030-06-02 19:00:00"))
        with patch.object(fields.Datetime, "now", return_value=broadcast.scheduled_at):
            self.assertTrue(broadcast._capture_due())
        self.assertEqual((broadcast.state, broadcast.audience_size, broadcast.ab_sample), ("sending", 6, 2))
        self.assertEqual((broadcast.ab_group_size, broadcast.ab_remaining), (1, 4))
        pages = self.env["oducustomer.admission.page"].search([("campaign_id", "=", broadcast.campaign_id.id)])
        sizes = {}
        for page in pages:
            sizes[page.ab_group] = sizes.get(page.ab_group, 0) + len(page.members)
            expected = "2030-06-03 13:00:00" if page.members == self.people[0].ids else "2030-06-03 03:15:00"
            if self.people[0].id in page.members:
                self.assertEqual(page.members, self.people[0].ids)
            self.assertEqual(page.due, stamp(expected))
        self.assertEqual(sizes, {"A": 1, "B": 1, "rest": 4})
        self.assertEqual(sorted(member for page in pages for member in page.members), self.people.ids)

    def test_daily_ramp_notes_history_and_completion(self):
        self.segment.profile_ids = [Command.set(self.people.ids)]
        broadcast = self.draft(daily_ramp=True, ramp_start=1, ramp_target=2, ramp_days=2, ramp_threshold=0)
        self.assertFalse(broadcast.ramp_note)
        start = fields.Datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)

        def day(number):
            return patch.object(fields.Datetime, "now", return_value=start + timedelta(days=number))

        def stamp(number):
            return (start + timedelta(days=number)).date().isoformat()

        def accept(job):
            self.delivery.finish(job["id"], job["claim"], "accepted", smtp_code=250)

        def authorized(jobs):
            allowed = self.delivery.authorize_batch(jobs)
            return [job for job in jobs if job["id"] in allowed]

        with day(0):
            broadcast.action_confirm()
            refused, = authorized(self.claimed(broadcast))
            self.assertEqual(broadcast.ramp_note, "Starting daily limit.")
            self.delivery.finish(refused["id"], refused["claim"], "failed", smtp_code=451)
        with day(1):
            # The retry does not use the daily allowance. One new email stays unconfirmed.
            jobs = {job["id"]: job for job in authorized(self.claimed(broadcast))}
            retry = jobs.pop(refused["id"])
            self.assertEqual(len(jobs), 1)
            self.assertEqual(broadcast.ramp_note, (
                "Growth paused because the 4xx rate exceeded the threshold. "
                f"{stamp(0)} UTC: 1 of 1 emails received a 4xx (100.0%)."
            ))
            accept(retry)
        with day(2):
            job, = authorized(self.claimed(broadcast))
            self.assertEqual(broadcast.ramp_note, (
                f"Limit held pending confirmed SMTP results. {stamp(1)} UTC: 0 of 2 emails received a 4xx (0.0%)."
            ))
            self.assertEqual((broadcast.ramp_stage, broadcast.ramp_limit), (1, 1))
            accept(job)
        with day(3):
            jobs = authorized(self.claimed(broadcast))
            self.assertEqual(len(jobs), 2)
            self.assertEqual(broadcast.ramp_note,
                             f"Daily limit advanced. {stamp(2)} UTC: 0 of 1 emails received a 4xx (0.0%).")
            self.assertEqual((broadcast.ramp_stage, broadcast.ramp_limit), (2, 2))
            for job in jobs:
                accept(job)
        with day(4):
            last, = authorized(self.claimed(broadcast))
            self.assertEqual(broadcast.ramp_note,
                             f"Target daily limit reached. {stamp(3)} UTC: 0 of 2 emails received a 4xx (0.0%).")
            self.assertEqual((broadcast.ramp_stage, broadcast.ramp_limit), (2, 2))
            accept(last)
            self.assertEqual(broadcast.state, "sending")
            self.summary(broadcast)._refresh()
        self.assertEqual(broadcast.state, "complete")
        self.assertEqual((broadcast.accepted, broadcast.unconfirmed, broadcast.pending), (5, 1, 0))
        history = broadcast.ramp_history_ids.sorted("day")
        self.assertEqual(history.mapped("decision"), ["refusals", "incomplete", "advance", "target", "complete"])
        self.assertEqual(history.mapped("daily_limit"), [1, 1, 1, 2, 2])
        self.assertEqual(history.mapped("total"), [1, 2, 1, 2, 1])
        self.assertEqual(history.mapped("next_limit"), [1, 1, 2, 2, 0])
        self.assertEqual(history[0].rate, 100.0)
        self.assertEqual(history[-1].rate, 0.0)

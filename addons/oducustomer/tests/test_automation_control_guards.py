from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAutomationControlGuards(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Keep the running service on the installed snapshot; this transaction
        # resolves the XML IDs to private fixtures.
        data = cls.env["ir.model.data"]
        queue = cls.env["oducustomer.tracking.queue"].create({})
        data.search(
            [("module", "=", "oducustomer"), ("name", "=", "tracking_queue")]
        ).res_id = queue.id
        config = cls.env["oducustomer.service.config"].create(
            {"public_url": "https://tracking.example.test"}
        )
        data.search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = config.id
        worker = (
            cls.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                dict(
                    login="automation-guards-worker",
                    name="Automation worker",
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
        cls.delivery = cls.env["oducustomer.delivery"].with_user(worker)
        cls.profile = cls.env["oducustomer.profile"].create(
            dict(
                name="Alex",
                email="automation-guards@example.test",
                external_id="automation-guards",
                subscribed=True,
            )
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(name="Automation guards", profile_ids=[Command.link(cls.profile.id)])
        )
        cls.template = cls.env["oducustomer.template"].create(
            dict(name="Automation mail", subject="Hello", body="<p>Hi</p>")
        )

    def campaign(self, **values):
        values.setdefault("segment_id", self.segment.id)
        return self.env["oducustomer.campaign"].create(
            dict(
                name="Automation",
                step_ids=[
                    Command.create(dict(kind="email", template_id=self.template.id))
                ],
                **values,
            )
        )

    def stop(self, campaign, policy="finish", at=None, timing=None):
        return (
            self.env["oducustomer.stop.campaign"]
            .create(
                dict(
                    campaign_id=campaign.id,
                    policy=policy,
                    timing=timing or ("later" if at else "now"),
                    stop_at=at,
                )
            )
            .action_confirm()
        )

    def tick(self):
        self.env.flush_all()
        return self.delivery.sudo()._control_tick()

    def assertUnavailable(self, action, message):
        with self.assertRaises(UserError) as error:
            action()
        self.assertEqual(error.exception.args[0], message)

    def test_stop_time_must_follow_the_start_and_lie_ahead(self):
        now = fields.Datetime.now()
        for stop_at in (now, now - timedelta(minutes=1)):
            with self.assertRaises(ValidationError) as error:
                self.campaign(starts_at=now, stop_at=stop_at)
            self.assertEqual(
                error.exception.args[0], "The stop time must follow the start time."
            )
        c = self.campaign(
            starts_at=now - timedelta(hours=2), stop_at=now - timedelta(hours=1)
        )
        with self.assertRaises(ValidationError) as error:
            c.action_schedule()
        self.assertEqual(
            error.exception.args[0], "Choose a future stop time before scheduling."
        )
        self.assertEqual(c.state, "draft")
        c.stop_at = now + timedelta(hours=1)
        c.action_schedule()
        self.assertEqual(c.state, "running")
        self.assertEqual(c.control_ids.mapped("operation"), ["publish"])
        self.assertEqual(c.control_ids.deadline, c.stop_at)

    def test_controls_follow_the_campaign_state(self):
        unavailable = "This action is unavailable for this campaign."
        draft = self.campaign()
        for action in (
            draft.action_pause_automation,
            draft.action_resume_automation,
            draft.action_cancel_stop,
            draft.action_archive_automation,
            draft.action_restore_automation,
            lambda: self.stop(draft),
        ):
            self.assertUnavailable(action, unavailable)
        self.assertUnavailable(
            draft.action_new_revision, "Choose a published automation."
        )
        self.assertFalse(draft.control_ids)
        running = self.campaign()
        running.action_schedule()
        self.assertUnavailable(running.action_resume_automation, unavailable)
        self.assertUnavailable(running.action_cancel_stop, "Choose a future stop time.")
        self.assertEqual(running.control_ids.mapped("operation"), ["publish"])

    def test_resume_and_cancel_after_the_scheduled_stop_has_passed(self):
        now = fields.Datetime.now()
        c = self.campaign(starts_at=now - timedelta(hours=1))
        c.action_schedule()
        self.stop(c, "exit", now + timedelta(hours=1))
        c.action_pause_automation()
        self.assertEqual((c.state, c.stop_policy), ("paused", "exit"))
        with patch.object(
            fields.Datetime, "now", return_value=now + timedelta(hours=2)
        ):
            self.assertUnavailable(
                c.action_resume_automation,
                "The scheduled stop has already been reached.",
            )
            self.assertUnavailable(c.action_cancel_stop, "Choose a future stop time.")
            self.assertUnavailable(
                lambda: self.stop(c, "exit"),
                "The scheduled stop has already been reached.",
            )
        self.assertEqual(c.state, "paused")
        c.action_resume_automation()
        self.assertEqual(c.state, "running")
        self.assertEqual(
            c.control_ids.sorted("id").mapped("operation"),
            ["publish", "schedule", "pause", "resume"],
        )

    def test_stop_dialog_defaults_and_choices(self):
        now = fields.Datetime.now()
        c = self.campaign()
        c.action_schedule()
        action = c.action_schedule_stop()
        self.assertEqual(
            (action["res_model"], action["target"]),
            ("oducustomer.stop.campaign", "new"),
        )
        self.assertEqual(
            action["context"],
            dict(
                default_campaign_id=c.id,
                default_policy="finish",
                default_stop_at=False,
                default_timing="now",
            ),
        )
        for stop_at in (False, now - timedelta(minutes=1)):
            with self.assertRaises(ValidationError) as error:
                self.stop(c, "exit", stop_at, timing="later")
            self.assertEqual(error.exception.args[0], "Choose a future stop time.")
        later = now + timedelta(hours=3)
        self.assertEqual(
            self.stop(c, "exit", later), {"type": "ir.actions.act_window_close"}
        )
        context = c.action_schedule_stop()["context"]
        self.assertEqual(
            (context["default_policy"], context["default_stop_at"], context["default_timing"]),
            ("exit", later, "later"),
        )
        c.action_cancel_stop()
        self.stop(c, "finish")
        self.assertEqual(c.state, "finishing")
        self.assertEqual(c.action_schedule_stop()["context"]["default_policy"], "exit")
        finishing = "This campaign is already finishing its journeys."
        self.assertUnavailable(lambda: self.stop(c, "finish"), finishing)
        self.assertUnavailable(lambda: self.stop(c, "exit", later), finishing)
        self.assertEqual(c.state, "finishing")
        self.stop(c, "exit")
        self.assertEqual(c.state, "stopping")
        self.assertEqual(
            c.control_ids.sorted("id").mapped("operation"),
            ["publish", "schedule", "cancel", "finish", "exit"],
        )

    def test_stopping_drains_frozen_pages_in_bounded_steps(self):
        c = self.campaign()
        c.action_schedule()
        pages = self.env["oducustomer.admission.page"]
        pages.create(
            [
                dict(campaign_id=c.id, members=[self.profile.id], due=c.starts_at)
                for _ in range(251)
            ]
        )
        self.stop(c, "exit")
        domain = [("campaign_id", "=", c.id)]
        self.assertTrue(self.tick())
        self.assertEqual((c.state, pages.search_count(domain)), ("stopping", 1))
        self.assertEqual(c.journey_ids.state, "waiting")
        self.assertTrue(self.tick())
        self.assertEqual((c.state, pages.search_count(domain)), ("stopping", 0))
        self.assertEqual(
            (c.journey_ids.state, c.journey_ids.exit_reason), ("exit", "stopped")
        )
        self.assertTrue(self.tick())
        self.assertEqual(c.state, "stopped")
        self.assertFalse(self.tick())
        self.assertEqual(len(c.journey_ids), 1)

    def test_stopping_closes_pending_segment_entries_in_bounded_steps(self):
        people = self.env["oducustomer.profile"].create(
            [
                dict(
                    name=f"Entry {index}",
                    email=f"automation-entry-{index}@example.test",
                    external_id=f"automation-entry-{index}",
                    subscribed=True,
                )
                for index in range(250)
            ]
        )
        crowd = self.env["oducustomer.segment"].create(
            dict(name="Automation crowd", profile_ids=[Command.set(people.ids)])
        )
        c = self.campaign(
            segment_id=crowd.id, trigger="segment", segment_frequency="each_entry"
        )
        c.action_schedule()
        entries = self.env["oducustomer.segment.entry"]
        pending = [("campaign_id", "=", c.id), ("pending", "=", True)]
        self.assertEqual(entries.search_count(pending), 250)
        self.stop(c, "exit")
        self.assertTrue(self.tick())
        entries.invalidate_model()
        self.assertEqual((c.state, entries.search_count(pending)), ("stopping", 0))
        self.assertTrue(self.tick())
        self.assertEqual(c.state, "stopped")
        self.assertFalse(c.journey_ids)
        self.assertEqual(
            c.control_ids.sorted("id").mapped("operation"),
            ["publish", "exit", "complete"],
        )

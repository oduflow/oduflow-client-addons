from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSendRequestEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sender = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="send-request-edges", name="API sender",
            group_ids=[Command.set([cls.env.ref(group).id for group in (
                "base.group_user", "oducustomer.group_api_sender", "oducustomer.group_service_ingress",
            )])],
        ))
        cls.api = cls.env["oducustomer.send.request"].with_user(cls.sender)
        cls.people = cls.env["oducustomer.profile"].create([
            dict(name=key, external_id="request-" + key, email=key + "@request.example.test", subscribed=True)
            for key in ("ada", "bob", "cy")
        ])
        segment = cls.env["oducustomer.segment"].create(dict(
            name="API audience", profile_ids=[Command.set(cls.people.ids)],
        ))
        template = cls.env["oducustomer.template"].create(dict(name="API", subject="API", body="<p>API</p>"))
        cls.campaign = cls.env["oducustomer.campaign"].create(dict(
            name="API", trigger="api", segment_id=segment.id,
            step_ids=[Command.create(dict(kind="email", template_id=template.id))],
        ))
        cls.campaign.action_schedule()

    def test_invalid_campaign_and_profile_identifiers(self):
        target = self.people[0].external_id
        for campaign_id, issue in ((str(self.campaign.id), "Supply a numeric campaign ID."),
                                   (True, "Supply a numeric campaign ID."),
                                   (0, "Select a published API campaign.")):
            with self.assertRaisesRegex(ValidationError, issue):
                self.api.send(campaign_id, "bad-campaign", target)
        for profile, issue in ((7, "Supply a valid profile identifier."), ("  ", "Supply a valid profile identifier."),
                               ("request-nobody", "Unknown profile.")):
            with self.assertRaisesRegex(ValidationError, issue):
                self.api.send(self.campaign.id, "bad-profile", profile)
        self.assertFalse(self.campaign.send_request_ids)
        self.assertFalse(self.campaign.journey_ids)

    def test_service_batch_freezes_the_segment_once(self):
        ingress = self.env["oducustomer.external.ingress"].with_user(self.sender)
        rows = [dict(id="bulk", body=dict(campaign_id=self.campaign.id, request_key="bulk-1"))]
        result, = ingress.apply_requests("sends", rows)
        self.assertEqual((result["status"], result["result"]["enrolled"]), ("applied", 3))
        self.assertEqual(self.campaign.journey_ids.profile_id, self.people)
        self.assertEqual(set(self.campaign.journey_ids.mapped("request_id.request_key")), {"bulk-1"})
        self.assertEqual(ingress.apply_requests("sends", rows), [result])
        self.assertEqual(len(self.campaign.journey_ids), 3)

    def test_paused_campaign_replays_known_requests_only(self):
        target = self.people[0].external_id
        first = self.api.send(self.campaign.id, "before-pause", target)
        self.assertEqual(first["enrolled"], 1)
        self.campaign.action_pause_automation()
        self.assertEqual(self.api.send(self.campaign.id, "before-pause", target), first)
        with self.assertRaisesRegex(ValidationError, "Select a published API campaign."):
            self.api.send(self.campaign.id, "during-pause", target)
        with self.assertRaisesRegex(ValidationError, "Request key belongs to a different send."):
            self.api.send(self.campaign.id, "before-pause", self.people[1].external_id)
        self.assertEqual(self.campaign.send_request_ids.mapped("request_key"), ["before-pause"])
        self.campaign.action_resume_automation()
        self.assertEqual(self.api.send(self.campaign.id, "during-pause", target)["enrolled"], 1)
        self.assertEqual(len(self.campaign.journey_ids), 2)

from datetime import datetime, timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestBroadcastVolume(TransactionCase):
    def test_daily_volume_deduplicates_retries_and_keeps_final_snapshot(self):
        profile = self.env["oducustomer.profile"].create(dict(
            name="Volume", external_id="volume-test", email="volume@example.test", subscribed=True,
        ))
        segment = self.env["oducustomer.segment"].create(dict(
            name="Volume", profile_ids=[Command.link(profile.id)],
        ))
        template = self.env["oducustomer.template"].create(dict(
            name="Volume", subject="Volume", body="<p>Send volume</p>",
        ))
        broadcast = self.env["oducustomer.broadcast"].create(dict(
            name="Volume", template_id=template.id, segment_id=segment.id,
            track_engagement=False, daily_ramp=True,
        ))
        start = datetime(2024, 1, 1, 23, 58)
        with patch.object(fields.Datetime, "now", return_value=start):
            broadcast.action_confirm()
            broadcast._capture_due()
        campaign = broadcast.campaign_id
        summary = self.env["oducustomer.workflow.summary"].search([("campaign_id", "=", campaign.id)])
        journey = campaign.journey_ids
        delivery = self.env["oducustomer.delivery"].create(dict(
            campaign_id=campaign.id, journey_id=journey.id, profile_id=profile.id, step_sequence=1,
            subject=template.subject, body=template.body, due=start,
        ))
        broadcast._save_ramp_day(start.date(), 500, decision="refusals")
        broadcast._save_ramp_day(start.date() + timedelta(days=1), 500, decision="open")
        attempts = self.env["oducustomer.delivery.attempt"]
        attempts.create([
            dict(delivery_id=delivery.id, number=i + 1, started_at=start + timedelta(minutes=i),
                 outcome="failed", smtp_code=451)
            for i in range(3)
        ])
        summary._refresh()
        first = dict(day="2024-01-01", daily_limit=500, authorized=1, new_emails=1, accepted=0, refused=1)
        second = dict(day="2024-01-02", daily_limit=500, authorized=1, new_emails=0, accepted=0, refused=1)
        self.assertEqual(broadcast.daily_volume, {"rows": [second, first]})
        attempts.create(dict(delivery_id=delivery.id, number=4, started_at=start + timedelta(minutes=15),
                             outcome="accepted", smtp_code=250))
        delivery.state = "accepted"
        summary._refresh()
        self.assertEqual(broadcast.state, "complete")
        self.assertEqual(broadcast.daily_volume, {"rows": [dict(second, accepted=1), first]})
        with patch.object(type(summary), "_daily_volume", side_effect=AssertionError):
            summary._refresh()
        self.assertEqual(summary.payload["broadcast_volume"], broadcast.daily_volume["rows"])

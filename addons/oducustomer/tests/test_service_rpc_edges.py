import base64
import json
from io import BytesIO
from uuid import uuid4

from PIL import Image

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

from ..service import public_languages


@tagged("post_install", "-at_install")
class TestServiceRpcEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Private fixtures: the running service keeps reporting to the installed rows.
        snapshot = cls.env["oducustomer.tracking.queue"].create({})
        cls.env["ir.model.data"].search(
            [("module", "=", "oducustomer"), ("name", "=", "tracking_queue")]
        ).res_id = snapshot.id
        cls.config = cls.env["oducustomer.service.config"].create(
            {"public_url": "https://tracking.example.test"}
        )
        cls.env["ir.model.data"].search(
            [("module", "=", "oducustomer"), ("name", "=", "service_config")]
        ).res_id = cls.config.id
        cls.user = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="service-rpc-edges", name="Service worker",
            group_ids=[Command.set([
                cls.env.ref("base.group_user").id, cls.env.ref("oducustomer.group_worker").id,
            ])],
        ))
        cls.delivery = cls.env["oducustomer.delivery"].with_user(cls.user)
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Rita", email="rita@example.test", external_id="service-rpc-edges", subscribed=True,
        ))
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Service edges", profile_ids=[Command.link(cls.profile.id)],
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Service edges", subject="Hello", body="<p>Hi</p>",
        ))

    def campaign(self, **values):
        campaign = self.env["oducustomer.campaign"].create(dict(
            name="Service edges", segment_id=self.segment.id,
            step_ids=[Command.create(dict(kind="email", template_id=self.template.id))],
            **values,
        ))
        campaign.action_schedule()
        return campaign

    def trace_events(self, logs):
        return [json.loads(line.split("OC_TRACE ")[1]) for line in logs.output]

    def test_additional_installed_language_is_public(self):
        self.env["res.lang"]._activate_lang("fr_FR")
        languages = public_languages(self.env)
        code, name, orm_lang = languages["fr-fr"]
        self.assertEqual((code, orm_lang), ("fr_FR", "fr_FR"))
        self.assertEqual(name, dict(self.env["res.lang"].get_installed())["fr_FR"])
        # A catalog shipped with the module is offered even before its activation.
        self.assertEqual(languages["en"][0], "en_US")
        self.assertIn(languages["pl"][2], ("pl_PL", "en_US"))
        token = self.profile.preference_token
        saved = self.delivery.save_preferences(token, "any", True, [], language="fr-fr")
        self.assertEqual(saved["status"], "saved")

    def test_logo_type_and_public_origin_are_validated(self):
        gif = BytesIO()
        Image.new("P", (8, 8)).save(gif, "GIF")
        with self.assertRaisesRegex(ValidationError, "PNG or JPEG"), self.env.cr.savepoint():
            self.config.form_logo = base64.b64encode(gif.getvalue()).decode()
        self.assertFalse(self.config.form_logo_digest)
        for invalid in ("https://tracking.example.test:port", "https://[tracking.example.test"):
            with self.assertRaisesRegex(ValidationError, "HTTPS origin"), self.env.cr.savepoint():
                self.config.public_url = invalid
        self.assertEqual(self.config._public_origin(), "https://tracking.example.test")
        self.config.public_url = False
        with self.assertRaisesRegex(ValidationError, "public service URL"):
            self.config._public_origin()

    def test_ingress_report_shape_and_idle_queues(self):
        snapshot = self.env.ref("oducustomer.tracking_queue")
        idle = dict(pending=0, age=None, confirmed=0)
        metrics = {"events": dict(idle, confirmed=4), "purchases": dict(idle)}
        self.delivery.service_settings(pending_events=0, ingress_metrics=metrics)
        self.assertEqual(snapshot.ingress_metrics, metrics)
        for malformed in (
            [metrics],
            {"events": idle},
            dict(metrics, extra=idle),
            dict(metrics, purchases=[0, None, 0]),
            dict(metrics, purchases=dict(pending=0, age=None)),
        ):
            with self.assertRaisesRegex(ValidationError, "Invalid incoming event queue report"):
                self.delivery.service_settings(pending_events=0, ingress_metrics=malformed)
        self.assertEqual(snapshot.ingress_metrics, metrics)

    def test_preference_lookup_bounds_trace_and_unchanged_save(self):
        token = self.profile.preference_token
        topic = self.env["oducustomer.topic"].create({"name": "Edges"})
        for invalid in (token, [], [token] * 129):
            with self.assertRaisesRegex(ValidationError, "Invalid preference lookup"):
                self.delivery.preference_states(invalid)
        with self.assertNoLogs("oducustomer.trace", level="INFO"):
            state = self.delivery.preference_states([token, "unknown-token"])
        self.assertEqual(list(state), [token])
        state = state[token]
        self.assertEqual((state["subscribed"], state["selected"]), (True, []))

        for arguments in (
            (token, state["version"], "yes", []),
            (token, state["version"], True, (topic.id,)),
            (token, state["version"], True, [str(topic.id)]),
            (token, state["version"], True, [True]),
        ):
            with self.assertRaisesRegex(ValidationError, "Invalid preferences"):
                self.delivery.save_preferences(*arguments)
        for language in ("xx", 5):
            with self.assertRaisesRegex(ValidationError, "Invalid preferences"):
                self.delivery.save_preferences(token, state["version"], True, [], language=language)
        self.assertEqual(
            self.delivery.save_preferences("unknown-token", state["version"], False, []),
            {"status": "missing"},
        )

        history = len(self.profile.consent_ids)
        self.profile.trace_enabled = True
        with self.assertLogs("oducustomer.trace", level="INFO") as logs:
            self.assertEqual(self.delivery.preference_states([token])[token], state)
            # An identical choice is confirmed even when the page version is stale.
            result = self.delivery.save_preferences(token, "stale", True, [])
        self.assertEqual(result, {"status": "saved", "state": state})
        events = [row["event"] for row in self.trace_events(logs)]
        self.assertEqual(events, ["preferences.read", "preferences.unchanged"])
        self.assertEqual(len(self.profile.consent_ids), history)
        self.assertTrue(self.profile.subscribed)

    def test_signup_statistics_batch_is_bounded(self):
        form = self.env["oducustomer.signup.form"].create(dict(name="Edges", published=True))
        row = dict(form_key=form.public_key, tags={})
        for invalid in ({"ticket": "a" * 64}, [dict(row, ticket=f"{n:064x}") for n in range(101)]):
            with self.assertRaisesRegex(ValidationError, "Invalid signup statistics batch"):
                self.delivery.service_settings(signup_submissions=invalid)
        self.assertFalse(form.source_stat_ids)
        result = self.delivery.service_settings(signup_submissions=[dict(row, ticket="a" * 64)])
        self.assertTrue(result["signup_submissions_recorded"])
        self.assertEqual(form.source_stat_ids.submitted, 1)
        self.assertFalse(self.delivery.service_settings()["signup_submissions_recorded"])

    def test_tracking_batch_validation_and_traced_application(self):
        campaign = self.campaign()
        (job,) = self.delivery.claim_batch()
        (target,) = job["tracking_targets"]
        row = dict(token=target["token"], hits=2, first_at="2026-12-01 03:00:00", last_at="2026-12-01 04:00:00")
        tracker = campaign.delivery_ids.tracker_ids
        for key, rows in ((str(uuid4()).upper(), [row]), (str(uuid4()), []), (str(uuid4()), [row] * 1001)):
            with self.assertRaisesRegex(ValidationError, "Invalid tracking batch"):
                self.delivery.apply_tracking_batch(key, rows)
        self.assertEqual(tracker.hits, 0)
        with self.assertNoLogs("oducustomer.trace", level="INFO"):
            self.assertTrue(self.delivery.apply_tracking_batch(str(uuid4()), [row]))
        campaign.trace_enabled = True
        with self.assertLogs("oducustomer.trace", level="INFO") as logs:
            self.assertTrue(self.delivery.apply_tracking_batch(str(uuid4()), [dict(row, hits=3)]))
        (applied,) = [row for row in self.trace_events(logs) if row["event"] == "tracking.applied"]
        self.assertEqual(
            (applied["tracker_id"], applied["kind"], applied["hits"], applied["delivery_id"], applied["campaign_id"]),
            (tracker.id, "open", 3, campaign.delivery_ids.id, campaign.id),
        )
        self.assertEqual((applied["first_at"], applied["last_at"]), (row["first_at"], row["last_at"]))
        self.assertNotIn(target["token"], str(logs.output))
        self.assertEqual(tracker.hits, 5)

    def test_bulk_send_scope_rejects_only_the_invalid_command(self):
        campaign = self.campaign(trigger="api")
        self.user.group_ids = [
            Command.link(self.env.ref(group).id)
            for group in ("oducustomer.group_service_ingress", "oducustomer.group_api_sender")
        ]
        ingress = self.env["oducustomer.external.ingress"].with_user(self.user)
        body = dict(campaign_id=campaign.id, request_key="edge-send-1", profile_external_id=self.profile.external_id)
        rows = [
            dict(id="ok", body=body),
            dict(id="unknown", body=dict(body, request_key="edge-send-2", profile_external_id="nobody")),
            dict(id="extra", body=dict(body, request_key="edge-send-3", unexpected=True)),
        ]
        for invalid in ("rows", [], rows * 11):
            with self.assertRaisesRegex(ValidationError, "Invalid request batch"):
                ingress.apply_requests("sends", invalid)
        applied, unknown, extra = ingress.apply_requests("sends", rows)
        request = self.env["oducustomer.send.request"].search([("campaign_id", "=", campaign.id)])
        self.assertEqual(request.request_key, "edge-send-1")
        self.assertEqual(applied, dict(id="ok", status="applied", result={"request_id": request.id, "enrolled": 1}))
        for rejected in (unknown, extra):
            self.assertEqual(rejected["status"], "rejected")
            self.assertEqual(rejected["result"], "Invalid request or insufficient permission.")
        self.assertEqual(campaign.journey_ids.profile_id, self.profile)
        # A replay returns the stored outcome without a second enrollment.
        self.assertEqual(ingress.apply_requests("sends", rows[:1]), [applied])
        self.assertEqual(len(campaign.journey_ids), 1)

    def test_malformed_direct_link_and_already_tagged_links(self):
        tagged_url = "https://shop.example.test/p?utm_source=a&utm_medium=b&utm_campaign=c"
        self.template.write(dict(
            body=f'<p><a href="{tagged_url}">Shop</a></p>',
            tag_links=True, utm_campaign="Spring", direct_urls="http://[broken",
        ))
        # A direct link that is not a parseable URL is reported, never raised.
        review = self.template.email_review
        (issue,) = [i for i in review["issues"] if i["value"] == "http://[broken"]
        self.assertTrue(issue["error"])
        self.assertIn("full HTTP or HTTPS address", issue["message"])
        self.template.direct_urls = False
        self.assertFalse(self.template.email_review["errors"])
        campaign = self.campaign()
        (job,) = self.delivery.claim_batch()
        (click,) = [t for t in job["tracking_targets"] if t["kind"] == "click"]
        # Existing campaign parameters win. The link is tracked without rewriting it.
        self.assertEqual(click["destination"], tagged_url)
        tracker = campaign.delivery_ids.tracker_ids.filtered(lambda t: t.kind == "click")
        self.assertEqual((tracker.destination, tracker.redirect_url), (tagged_url, tagged_url))
        self.assertNotIn("shop.example.test", job["body"])

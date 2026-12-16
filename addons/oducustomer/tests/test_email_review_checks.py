from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestEmailReviewChecks(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for name, model, values in (
            ("tracking_queue", "oducustomer.tracking.queue", {}),
            ("service_config", "oducustomer.service.config", {"public_url": "https://tracking.example.test"}),
        ):
            cls.env["ir.model.data"].search(
                [("module", "=", "oducustomer"), ("name", "=", name)]
            ).res_id = cls.env[model].create(values).id
        cls.worker = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            login="review-checks-worker", name="Worker",
            group_ids=[Command.set([cls.env.ref("base.group_user").id,
                                    cls.env.ref("oducustomer.group_worker").id])],
        ))
        cls.profile = cls.env["oducustomer.profile"].create(dict(
            name="Review", external_id="review-checks", email="review-checks@example.test", subscribed=True,
            attributes={"plan": "pro", "rc_plan": "pro"},
        ))
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Review checks", profile_ids=[Command.link(cls.profile.id)],
        ))
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Checks", subject="Hello {{name}}", body="<p>Body</p>",
        ))

    def review(self, body="<p>Body</p>", **values):
        """Review unsaved editor content, as the form does before sanitizing on save."""
        draft = self.env["oducustomer.template"].new(dict(dict(name="Draft", subject="Hello", body=body), **values))
        return draft.email_review

    def messages(self, report, *, error=None):
        return [issue["message"] for issue in report["issues"] if error is None or issue["error"] == error]

    def publish(self, template=None):
        campaign = self.env["oducustomer.campaign"].create(dict(
            name="Review checks", segment_id=self.segment.id,
            step_ids=[Command.create(dict(kind="email", template_id=(template or self.template).id))],
        ))
        campaign.action_schedule()
        return campaign

    def test_snippet_tokens_keys_and_removal(self):
        snippets = self.env["oducustomer.snippet"]
        self.assertFalse(snippets.new({}).token)
        for values in (dict(name="bad key", content="Text"), dict(name="terms", content="   "),
                       dict(name="x" * 101, content="Text")):
            with self.assertRaisesRegex(ValidationError, "Enter text and a key"):
                snippets.create(values)
        snippet = snippets.create(dict(name="terms", content="Terms & conditions"))
        self.assertEqual(snippet.token, "{{snippet.terms}}")
        self.template.body = "<p>{{snippet.terms}}</p>"
        self.assertIn("Terms &amp; conditions", self.template.preview_body)
        self.assertEqual(self.template.email_review["errors"], 0)
        snippet.unlink()
        self.assertIn("{{snippet.terms}}", self.template.studio_snapshot["body"])
        report = self.template.email_review
        self.assertEqual(self.messages(report, error=True), ["Snippet not found."])
        self.assertEqual(report["issues"][0]["value"], "{{snippet.terms}}")
        with self.assertRaisesRegex(ValidationError, "Snippet not found."):
            self.publish()

    def test_link_and_image_destinations(self):
        clean = self.review(
            '<p><a id="top">Top</a><a name="legacy">Old anchor</a>'
            '<a href="https://example.test/logo"><img src="https://example.test/logo.png" alt="Logo"></a>'
            '<a href="https://example.test/help" aria-label="Help"><img src="https://example.test/q.png" alt=""></a>'
            '<a href="#top">Back</a><a href="mailto:help@example.test">Write</a></p>'
        )
        self.assertEqual((clean["issues"], clean["links"], clean["images"]), ([], 4, 2))
        for body, message in (
            ('<a href="https://example.test/a b">Spaced</a>', "Check the link destination."),
            ('<a href="">Empty</a>', "Check the link destination."),
            ('<a href="https://example.test:99999/x">Port</a>', "Check the link destination."),
            ('<a href="https://[broken/x">Bracket</a>', "Check the link destination."),
            ('<a href="https://user@example.test/x">User</a>', "Check the link destination."),
            ('<img src="https://example.test:99999/a.png" alt="">', "Check the image address."),
            ('<img src="mailto:help@example.test" alt="">', "Check the image address."),
        ):
            report = self.review(body)
            self.assertEqual(self.messages(report, error=True), [message], body)
        unlabeled = self.review('<a href="https://example.test/x"><img src="https://example.test/a.png" alt=""></a>')
        self.assertEqual(unlabeled["errors"], 0)
        self.assertEqual(self.messages(unlabeled), ["Give this link an accessible label."])
        self.assertEqual(unlabeled["issues"][0]["value"], "https://example.test/x")
        undescribed = self.review('<a href="https://example.test/x"><img src="https://example.test/a.png"></a>')
        self.assertEqual(sorted(self.messages(undescribed)), [
            "Add alternative text or mark the image as decorative.", "Give this link an accessible label.",
        ])

    def test_style_content_is_not_read_as_personalization(self):
        styled = self.review("<style>.a{{color:red}} {% raw %}</style><p>Hello {{name}}</p>")
        self.assertEqual((styled["issues"], styled["variables"]), ([], 1))
        text = self.review("<p>.a{{color:red}}</p>")
        self.assertEqual(self.messages(text, error=True), ["Unknown or incomplete personalization token."])

    def test_utm_direct_link_and_subject_rules(self):
        self.assertEqual(self.messages(self.review(tag_links=True), error=True), ["Enter a UTM campaign name."])
        for values in (dict(utm_source="s" * 201), dict(utm_medium="{{name}}")):
            report = self.review(tag_links=True, utm_campaign="spring", **values)
            self.assertEqual(self.messages(report, error=True), ["Use static UTM values up to 200 characters."])
        self.assertFalse(self.review(tag_links=True, utm_campaign="spring", utm_term="shoes")["issues"])
        direct = self.review(direct_urls="https://example.test/ok\nmailto:help@example.test\nhttps://example.test/a b")
        self.assertEqual(self.messages(direct, error=True),
                         ["Enter one full HTTP or HTTPS address per line."] * 2)
        self.assertEqual([issue["value"] for issue in direct["issues"]],
                         ["mailto:help@example.test", "https://example.test/a b"])

        self.assertEqual(self.messages(self.review(subject="   "), error=True),
                         ["Enter a nonempty single-line subject."])
        self.assertEqual(self.messages(self.review(subject="Line\tbreak"), error=True),
                         ["Enter a nonempty single-line subject."])
        long = self.review(subject="S" * 81)
        self.assertEqual((long["errors"], self.messages(long)),
                         (0, ["A long subject may be truncated in the inbox."]))
        self.assertFalse(self.review(subject="S" * 80)["issues"])
        large = self.review("<p>%s</p>" % ("x" * (100 * 1024)))
        self.assertEqual((large["errors"], self.messages(large)), (0, ["Large email content may be clipped."]))
        self.assertEqual(large["issues"][0]["value"], "100 KB")

        self.template.write(dict(tag_links=True, utm_campaign=False))
        with self.assertRaisesRegex(ValidationError, "Enter a UTM campaign name."):
            self.publish()
        self.template.utm_campaign = "spring"
        self.assertEqual(self.publish().revision[0]["link_rules"]["tags"]["utm_campaign"], "spring")

    def test_preview_sample_reports_missing_values(self):
        template = self.template
        template.body = "<p>{{profile.rc_plan}} {{profile.rc_city}} {{journey.total}} {{data.coupon}} {{event.sku}}</p>"
        missing = "Value missing in the preview sample."
        unknown = "Contact attribute not observed in Data Index."
        self.assertEqual(self.messages(template.email_review), [unknown, unknown])
        self.env["oducustomer.data.index"].create([
            dict(kind="attribute", name=key, observations=2) for key in ("rc_plan", "rc_city")
        ])
        template.invalidate_recordset(["email_review"])
        self.assertFalse(template.email_review["issues"])
        template.preview_profile_id = self.profile
        report = template.email_review
        self.assertEqual(self.messages(report), [missing])
        self.assertEqual((report["issues"][0]["value"], report["errors"], report["variables"]), ("profile.rc_city", 0, 6))
        campaign = self.env["oducustomer.campaign"].create(dict(
            name="Sample", segment_id=self.segment.id, trigger="event", trigger_event="ordered",
            step_ids=[Command.create(dict(kind="email", template_id=template.id))],
        ))
        campaign.action_schedule()
        self.env["oducustomer.event"].track(self.profile.external_id, "review-sample", "ordered", {"sku": "ABC"})
        journey = campaign.journey_ids
        journey.attribute_overrides = {"total": 12}
        template.preview_journey_id = journey
        report = template.email_review
        self.assertEqual(sorted(issue["value"] for issue in report["issues"]), ["data.coupon", "profile.rc_city"])
        self.assertEqual(set(self.messages(report)), {missing})
        self.profile.attributes = {"rc_plan": "pro", "rc_city": "Gdynia"}
        journey.attribute_overrides = {"total": 12, "coupon": "WELCOME"}
        self.assertFalse(template.email_review["issues"])

    def test_preheader_and_snippets_in_conditional_content(self):
        self.env["oducustomer.snippet"].create(dict(name="legal", content="Terms & more"))
        blocks = self.env["oducustomer.design.block"]
        shown, fallback = blocks.create([
            dict(name="Members", body="<p>Members {{snippet.legal}}</p>"),
            dict(name="Guests", body="<p>Guests {{snippet.legal}} {{snippet.unknown}}</p>"),
        ])
        self.template.write(dict(
            subject="News {{snippet.legal}}", body="<p>Intro {{snippet.legal}}</p>", preheader="Inside <today>",
            block_ids=[Command.create(dict(
                block_id=shown.id, condition_source="profile", key="plan", comparison="eq", value="pro",
                fallback_block_id=fallback.id,
            ))],
        ))
        snapshot = self.template.studio_snapshot
        version = snapshot["versions"]["en"]
        self.assertEqual(snapshot["subject"], "News Terms & more")
        self.assertTrue(version["parts"][0].startswith('<div style="display:none'))
        self.assertIn("Inside &lt;today&gt;", version["parts"][0])
        self.assertIn("Intro Terms &amp; more", version["parts"][1])
        rule = version["parts"][2]
        self.assertIn("Members Terms &amp; more", rule["yes"])
        self.assertIn("Guests Terms &amp; more {{snippet.unknown}}", rule["no"])
        self.assertEqual(snapshot["body"], version["parts"][0] + version["parts"][1])
        self.assertEqual(self.messages(self.template.email_review, error=True), ["Snippet not found."])
        self.template.preview_profile_id = self.profile
        self.assertIn("Members Terms &amp; more", self.template.preview_body)
        self.assertNotIn("Guests", self.template.preview_body)

    def test_sender_options_reach_the_delivery_service(self):
        self.template.write(dict(from_name=" Customer care ", reply_address="reply@example.test", include_plain=True))
        campaign = self.publish()
        options = dict(from_name="Customer care", reply_address="reply@example.test", include_plain=True)
        self.assertEqual(campaign.revision[0]["mail_options"], options)
        self.template.from_name = "Changed later"
        job, = [job for job in self.env["oducustomer.delivery"].with_user(self.worker).claim_batch()
                if job["id"] in campaign.delivery_ids.ids]
        self.assertEqual(job["mail_options"], options)
        plain = self.template.copy(dict(from_name=False, reply_address=False, include_plain=False))
        other = self.publish(plain)
        job, = [job for job in self.env["oducustomer.delivery"].with_user(self.worker).claim_batch()
                if job["id"] in other.delivery_ids.ids]
        self.assertNotIn("mail_options", job)

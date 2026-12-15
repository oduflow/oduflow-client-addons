from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestEmailReview(TransactionCase):
    def setUp(self):
        super().setUp()
        self.t = self.env["oducustomer.template"].create(
            {
                "name": "News",
                "subject": "Hello {{name}}",
                "body": "<p>Body</p>",
            }
        )
        self.profile = self.env["oducustomer.profile"].create(
            {
                "name": "Review",
                "external_id": "qa-review",
                "email": "review@example.test",
                "subscribed": True,
            }
        )
        self.segment = self.env["oducustomer.segment"].create(
            {"name": "Reviews", "profile_ids": [Command.link(self.profile.id)]}
        )

    def publish(self, **kw):
        campaign = self.env["oducustomer.campaign"].create(
            {
                "name": "Preflight",
                "segment_id": self.segment.id,
                "step_ids": [
                    Command.create(dict(kind="email", template_id=self.t.id, **kw))
                ],
            }
        )
        campaign.action_schedule()
        return campaign

    def test_quality_checks_all_paths_and_subjects(self):
        self.t.write(
            dict(
                review_languages="en,fr",
                body='<img src="http://example.test/a.png"/><p>{{profile.no_such_key}}</p>',
            )
        )
        report = self.t.email_review
        self.assertEqual(report["errors"], 0)
        self.assertGreaterEqual(len(report["issues"]), 3)
        self.assertEqual(report["images"], 1)
        self.t.language_ids = [
            Command.create(dict(code="fr", subject="Bonjour {{naem}}"))
        ]
        self.assertEqual(self.t.email_review["errors"], 1)
        with self.assertRaises(ValidationError):
            self.publish()
        self.t.language_ids.subject = "Bonjour"
        self.assertFalse(self.t.email_review["errors"])
        alt = self.t.copy(dict(subject="Test {{data.bill|money:XXX}}"))
        with self.assertRaises(ValidationError):
            self.publish(alternate_id=alt.id, b_share=30)
        b1, b2 = self.env["oducustomer.design.block"].create(
            [
                dict(name="Visible", body="<p>Good</p>"),
                dict(name="Fallback", body='<a href="/private">Broken</a>'),
            ]
        )
        self.t.block_ids = [
            Command.create(
                dict(
                    block_id=b1.id,
                    condition_source="profile",
                    key="plan",
                    comparison="exists",
                    fallback_block_id=b2.id,
                )
            )
        ]
        self.assertGreater(self.t.email_review["errors"], 0)
        with self.assertRaises(ValidationError):
            self.publish()

    def test_sender_and_rich_tokens(self):
        for text in [
            "<p>{{unknown}}</p>",
            "<p>text {{journey.lines|order_lines}}</p>",
            "<p>{{journey.bill</p>",
            '<a href="https://example.test/{{name}}">bad</a>',
        ]:
            self.t.body = text
            self.assertGreater(self.t.email_review["errors"], 0, text)
        self.t.body = "<p>Body</p>"
        self.t.from_address = "support@example.org"
        with self.assertRaises(ValidationError):
            self.publish()
        self.t.from_address = "bad..box@example.test"
        with self.assertRaises(ValidationError):
            self.publish()
        self.t.from_address = False
        self.t.from_name = "Name\r\n Bcc"
        with self.assertRaises(ValidationError):
            self.publish()

    def test_snippets_and_mail_options_frozen(self):
        self.t.write(
            dict(
                subject="Sale {{snippet.oc_review}}",
                body="<p>{{snippet.oc_review}}</p>",
                preheader="Offer for {{name}}",
                from_name="Customer care",
                reply_address="reply@example.test",
                include_plain=True,
            )
        )
        self.assertGreater(self.t.email_review["errors"], 0)
        snippet = self.env["oducustomer.snippet"].create(
            dict(name="oc_review", content="A & B")
        )
        self.assertIn("A &amp; B", self.t.preview_body)
        self.assertFalse(self.t.email_review["errors"])
        c = self.publish()
        snippet.content = "Different"
        self.assertEqual(self.t.preview_subject, "Sale Different")
        self.assertEqual(c.revision[0]["subject"], "Sale A & B")
        self.assertIn("Offer for {{name}}", c.revision[0]["body"])
        self.assertTrue(c.revision[0]["mail_options"]["include_plain"])
        with self.assertRaises(ValidationError):
            snippet.content = "{{snippet.oc_review}}"

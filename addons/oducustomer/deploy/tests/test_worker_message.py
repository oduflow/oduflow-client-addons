"""Message building, tracing and SMTP reply mapping of the worker, without a running service."""

import json
import unittest

from aiosmtplib import errors

from worker import _PlainText, message_for, report_payload, smtp_refusal, smtp_trace


def job(**changes):
    return dict(
        dict(
            id=1, claim="c1", name="Ann", email="ann@example.test", message_ref="ref",
            preferences="https://mail.example.test/oducustomer/preferences/" + "p" * 43,
            subject="Hi {{name}}", body="<p>Hi {{name}}</p>",
        ),
        **changes,
    )


class TraceTest(unittest.TestCase):
    def test_only_a_traced_job_is_logged(self):
        with self.assertNoLogs("oducustomer_service", level="INFO"):
            smtp_trace(job(), "smtp.start")
            smtp_trace(job(trace={}), "smtp.start")
            smtp_trace(job(trace=None, trace_until=None), "smtp.result", "accepted")
        with self.assertLogs("oducustomer_service", level="INFO") as logs:
            smtp_trace(job(trace={"delivery_id": 9, "origin": "odoo"}), "smtp.start")
            smtp_trace(job(trace={"delivery_id": 9}), "smtp.result", "failed")
        prefix = "INFO:oducustomer_service:OC_TRACE "
        self.assertTrue(all(line.startswith(prefix) for line in logs.output))
        start, result = (json.loads(line[len(prefix):]) for line in logs.output)
        self.assertEqual((start["delivery_id"], start["event"], start["origin"]), (9, "smtp.start", "service"))
        self.assertNotIn("outcome", start)
        self.assertEqual((result["event"], result["outcome"]), ("smtp.result", "failed"))
        self.assertRegex(start["trace_id"], r"^[0-9a-f]{32}$")
        self.assertNotEqual(start["trace_id"], result["trace_id"])
        self.assertRegex(start["observed_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}\+00:00$")


class PlainTextTest(unittest.TestCase):
    def test_structure_links_images_and_hidden_text(self):
        html = (
            "<style>p{color:red}</style><script>track('x')</script>"
            '<h1>Offer</h1><p>Hello <img src="a.png" alt="Logo"><img src="spacer.gif"><img alt=""></p>'
            "<table><tr><th>Item</th><th>Price</th></tr><tr><td>Pen</td><td>2</td></tr></table>"
            '<ul><li>One</li><li>Two<br>lines</li></ul><div><a href="https://example.test/a">Open</a>'
            "<a>bare</a></div>"
        )
        self.assertEqual(
            _PlainText().render(html),
            "Offer\nHello Logo\nItem Price\nPen 2\nOne\nTwo\nlines\nOpen <https://example.test/a>bare",
        )

    def test_plain_alternative_of_a_message_carries_the_image_label(self):
        message = message_for(job(
            body='<p><img src="https://example.test/l.png" alt="Shop logo"></p><table><tr><td>A</td><td>B</td></tr></table>',
            mail_options={"include_plain": True},
        ))
        plain = message.get_body(("plain",)).get_content()
        self.assertIn("Shop logo\nA B\n", plain)
        self.assertIn("Email preferences <https://mail.example.test/oducustomer/preferences/", plain)


class EnvelopeTest(unittest.TestCase):
    def test_recipient_and_sender_must_be_synthetic(self):
        message = message_for(job(email="  ann@example.test \n"))
        self.assertEqual(message["To"], "ann@example.test")
        self.assertEqual(message["From"], "campaigns@example.test")
        self.assertEqual(message["Message-ID"], "<oducustomer-ref@example.test>")
        self.assertEqual(message.get_content_type(), "text/html")
        self.assertIsNone(message["Reply-To"])
        for email in ("ann@example.com", "ann@example.test, eve@example.com", "Ann <ann@example.test>", ""):
            with self.assertRaisesRegex(ValueError, "Synthetic recipient required"):
                message_for(job(email=email))
        for options in ({"from_address": "sales@shop.example"}, {"reply_address": "ceo@example.org"}):
            with self.assertRaisesRegex(ValueError, "Synthetic sender required"):
                message_for(job(mail_options=options))

    def test_preference_link_is_escaped_once(self):
        message = message_for(job(preferences='https://mail.example.test/p?a=1&b="2"', preference_label="A <b> & c"))
        self.assertIn(
            '<p><a href="https://mail.example.test/p?a=1&amp;b=&quot;2&quot;">A &lt;b&gt; &amp; c</a></p>',
            message.get_content(),
        )

    def test_report_is_required_only_when_the_job_asks_for_it(self):
        self.assertFalse(list(message_for(job()).iter_attachments()))
        for report in (None, "report.pdf", ["invoice-1.pdf"]):
            with self.assertRaisesRegex(ValueError, "Missing report"):
                report_payload(report)
        with self.assertRaisesRegex(ValueError, "Missing report"):
            message_for(job(requires_pdf=True))
        for filename in ("invoice-0.pdf", "invoice-12345678901.pdf", "report-1.pdf", "invoice-1.PDF", 7):
            with self.assertRaisesRegex(ValueError, "Invalid report"):
                report_payload(dict(filename=filename, content="JVBERi0xLjcKJSVFT0Y="))
        with self.assertRaisesRegex(ValueError, "Invalid PDF"):
            report_payload(dict(filename="order-7.pdf", content="bm90IGEgcGRm"))
        self.assertEqual(
            report_payload(dict(filename="contact-7.pdf", content="JVBERi0xLjcKJSVFT0Y=")),
            ("contact-7.pdf", b"%PDF-1.7\n%%EOF"),
        )


class SmtpRefusalTest(unittest.TestCase):
    def test_only_a_final_smtp_reply_is_reported(self):
        refused = errors.SMTPRecipientRefused(550, "5.1.1 No such user", "a@example.test")
        self.assertEqual(
            smtp_refusal(errors.SMTPRecipientsRefused([refused])),
            {"smtp_code": 550, "smtp_reason": "5.1.1 No such user"},
        )
        self.assertEqual(smtp_refusal(errors.SMTPRecipientsRefused([])), {})
        self.assertEqual(
            smtp_refusal(errors.SMTPDataError(451, "4.3.0 Try later")),
            {"smtp_code": 451, "smtp_reason": "4.3.0 Try later"},
        )
        self.assertEqual(
            smtp_refusal(errors.SMTPSenderRefused(553, "5.1.8 Bad sender", "x@example.test")),
            {"smtp_code": 553, "smtp_reason": "5.1.8 Bad sender"},
        )
        for exc in (
            errors.SMTPResponseException(250, "Unexpected success"),
            errors.SMTPResponseException(399, "Not a refusal"),
            errors.SMTPResponseException(600, "Out of range"),
            errors.SMTPServerDisconnected("closed"),
            errors.SMTPTimeoutError("slow"),
            ConnectionRefusedError(),
            TimeoutError(),
        ):
            self.assertEqual(smtp_refusal(exc), {}, exc)


if __name__ == "__main__":
    unittest.main()

import unittest
from worker import message_for


class TestEnvelope(unittest.TestCase):
    def test_synthetic_sender_and_alternative(self):
        job = dict(
            name="Ann",
            email="ann@example.test",
            message_ref="x",
            preferences="https://example.test/p",
            preference_label="Ustawienia",
            subject="Hi {{name}}",
            body='<p>Hi {{name}}</p><a href="https://example.test/b">Info</a>',
            mail_options=dict(
                include_plain=True,
                from_address="info@example.test",
                from_name="Service",
                reply_address="support@example.test",
            ),
        )
        message = message_for(job)
        self.assertEqual(message["From"], "Service <info@example.test>")
        self.assertEqual(message["Reply-To"], "support@example.test")
        self.assertEqual(message.get_content_type(), "multipart/alternative")
        self.assertIn("Hi Ann\nInfo", message.get_body(("plain",)).get_content())
        for mime in ["plain", "html"]:
            body = message.get_body((mime,)).get_content()
            for item in [
                "https://example.test/p",
                "https://example.test/b",
                "Ustawienia",
                "Hi Ann",
            ]:
                self.assertIn(item, body)
        job["mail_options"]["reply_address"] = "not-allowed@example.org"
        with self.assertRaises(ValueError):
            message_for(job)

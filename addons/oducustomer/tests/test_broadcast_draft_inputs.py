import base64

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestBroadcastDraftInputs(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.link = "https://signup.example.test/register"
        cls.template = cls.env["oducustomer.template"].create(dict(
            name="Invitation", subject="Invitation", body=f'<p><a href="{cls.link}">Register</a></p>',
        ))
        cls.plain = cls.env["oducustomer.template"].create(dict(
            name="Plain", subject="Plain", body="<p>No links</p>",
        ))
        cls.people = cls.env["oducustomer.profile"].create([
            dict(name=key, external_id="input-" + key, email=key + "@input.example.test", subscribed=True)
            for key in ("ada", "bob")
        ])
        cls.segment = cls.env["oducustomer.segment"].create(dict(
            name="Inputs", profile_ids=[Command.set(cls.people.ids)],
        ))

    def broadcast(self, **values):
        return self.env["oducustomer.broadcast"].create(dict(
            dict(name="Inputs", template_id=self.template.id, segment_id=self.segment.id), **values,
        ))

    def sent(self, **values):
        source = self.broadcast(**values)
        source.action_confirm()
        self.assertTrue(source._capture_due())
        return source

    def wizard(self, broadcast, content):
        return self.env["oducustomer.broadcast.csv"].create(dict(
            broadcast_id=broadcast.id, file_data=base64.b64encode(content).decode(),
        ))

    def test_previous_links_depend_on_tracking_and_published_email(self):
        tracked = self.sent()
        untracked = self.sent(track_engagement=False)
        linkless = self.sent(template_id=self.plain.id)
        unpublished = self.broadcast()
        reminder = self.broadcast(segment_id=False, previous_broadcast_id=tracked.id, previous_metric="click")
        self.assertEqual(reminder.click_options, [self.link])
        self.assertFalse(reminder.setup_issue)
        for source, issue in (
            (untracked, "Tracking was disabled for the previous broadcast. Choose SMTP accepted."),
            (linkless, "The previous email has no tracked links."),
            (unpublished, "Choose a broadcast whose audience has already been selected."),
        ):
            reminder.previous_broadcast_id = source
            self.assertFalse(reminder.click_options)
            self.assertEqual(reminder.setup_issue, issue)
            # An unusable source selects nobody instead of everyone subscribed.
            self.assertEqual(reminder.estimate, 0)
            self.assertFalse(self.people.search(reminder._audience()))
            with self.assertRaisesRegex(ValidationError, issue[:30]):
                reminder.action_confirm()
        reminder.write(dict(previous_broadcast_id=linkless.id, previous_metric="accepted"))
        self.assertFalse(reminder.setup_issue)

    def test_changing_the_previous_broadcast_clears_the_selected_link(self):
        first, second = self.sent(), self.sent()
        form = Form(self.env["oducustomer.broadcast"])
        form.name = "Reminder"
        form.template_id = self.template
        form.previous_broadcast_id = first
        form.previous_metric = "click"
        form.click_destination = self.link
        form.previous_broadcast_id = second
        self.assertFalse(form.click_destination)
        reminder = form.save()
        self.assertEqual((reminder.previous_broadcast_id, reminder.click_destination), (second, False))
        self.assertEqual(reminder.click_options, [self.link])

    def test_csv_rejects_unreadable_files(self):
        broadcast = self.broadcast()
        for content, issue in (
            (b"email\n\xff\xfe\xfa", "Upload a UTF-8 CSV file."),
            (b'email,note\n"ada@input.example.test,open quote', "Invalid CSV near line"),
            (b"email\n\n , \n", "The CSV contains no recipients."),
        ):
            wizard = self.wizard(broadcast, content)
            with self.assertRaisesRegex(ValidationError, issue):
                wizard.action_preview()
            self.assertFalse(wizard.reviewed)
            with self.assertRaises(UserError):
                wizard.action_apply()
        self.assertEqual(broadcast.segment_id, self.segment)

    def test_csv_skips_blank_rows_and_limits_the_preview(self):
        broadcast = self.broadcast()
        unknown = "".join(f"nobody-{n}@input.example.test,\n" for n in range(101))
        wizard = self.wizard(
            broadcast, ("email,note\nada@input.example.test,first\n\n , \n" + unknown).encode()
        )
        action = wizard.action_preview()
        self.assertEqual((action["res_model"], action["res_id"], action["target"]), (wizard._name, wizard.id, "new"))
        self.assertEqual((wizard.matched, wizard.eligible, wizard.missing, wizard.repeated), (1, 1, 101, 0))
        lines = wizard.details.splitlines()
        self.assertEqual(len(lines), 100)
        self.assertEqual(lines[0], "ada@input.example.test → ada")
        self.assertEqual(lines[-1], "nobody-98@input.example.test → Unknown")
        self.assertEqual(wizard.action_apply(), {"type": "ir.actions.act_window_close"})
        self.assertEqual(broadcast.segment_id.profile_ids, self.people[0])
        self.assertEqual(broadcast.segment_id.name, "Inputs · CSV")
        self.assertFalse(wizard.exists())

    def test_goal_properties_are_validated_and_editable_in_drafts(self):
        rules = self.env["oducustomer.broadcast.goal.filter"]
        self.assertTrue(rules.write({"expected_value": "ignored"}))
        self.assertFalse(rules.create([]))
        draft = self.broadcast(conversion_event="purchase")
        for values in (dict(property_name="  ", expected_value="ABC"), dict(property_name="sku", expected_value=" ")):
            with self.assertRaisesRegex(ValidationError, "Enter a property name and the expected value."):
                rules.create(dict(values, broadcast_id=draft.id))
        rule = rules.create(dict(broadcast_id=draft.id, property_name="sku", expected_value="ABC"))
        rule.expected_value = "XYZ"
        self.assertEqual(draft.conversion_filter_ids.expected_value, "XYZ")
        with self.assertRaises(ValidationError):
            rule.property_name = " "
        rule.unlink()
        self.assertFalse(draft.conversion_filter_ids)

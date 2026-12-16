from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPeopleEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        def user(login, group):
            return cls.env["res.users"].with_context(no_reset_password=True).create(dict(
                name=login, login=login,
                group_ids=[Command.set([cls.env.ref("base.group_user").id, cls.env.ref(group).id])],
            ))

        cls.marketer = user("people-edges-marketer", "oducustomer.group_marketer")
        cls.worker = user("people-edges-worker", "oducustomer.group_worker")
        cls.profile = cls.env["oducustomer.profile"].with_user(cls.marketer).create(dict(
            name="Pat", email="pat@people-edges.example.test", external_id="people-edges",
            subscribed=True, attributes={"plan": "pro"},
        ))
        cls.segments = cls.env["oducustomer.segment"]

    def editor(self, **values):
        action = self.profile.action_edit_attribute()
        self.assertEqual((action["res_model"], action["target"]), ("oducustomer.attribute.edit", "new"))
        self.assertEqual(action["context"], {"default_profile_id": self.profile.id})
        return self.env[action["res_model"]].with_user(self.marketer).with_context(action["context"]).create(values)

    def test_attribute_editor_sets_text_and_validates(self):
        with self.assertRaises(AccessError):
            self.profile.with_user(self.worker).action_edit_attribute()
        self.assertEqual(self.editor(key=" city ", value="Gdynia").action_apply()["type"], "ir.actions.act_window_close")
        self.assertEqual(self.profile.attributes, {"plan": "pro", "city": "Gdynia"})
        # Text is stored as written, even when it looks like JSON. An empty value is an empty text.
        self.editor(key="plan", value="5").action_apply()
        self.editor(key="note").action_apply()
        self.assertEqual(self.profile.attributes, {"plan": "5", "city": "Gdynia", "note": ""})
        change = self.env["oducustomer.attribute.change"].search([("profile_id", "=", self.profile.id)], limit=1)
        self.assertEqual(change.value_changes, [dict(key="note", source="attribute", new='""')])
        with self.assertRaisesRegex(ValidationError, "Enter an attribute name"):
            self.editor(key="   ", value="x").action_apply()
        self.profile.attributes = ["legacy", "list"]
        for operation in ("text", "json", "remove"):
            with self.assertRaisesRegex(ValidationError, "must be a JSON object"):
                self.editor(key="plan", operation=operation, value="1").action_apply()
        self.assertEqual(self.profile.attributes, ["legacy", "list"])

    def all_matches(self, profile):
        result = []
        while True:
            page = profile.matching_segments(len(result), 51)
            result.extend(page)
            if len(page) < 51:
                return result

    def test_matching_segments_pages_across_segment_batches(self):
        for arguments in ((-1, 21), (0, 0), (0, 52), ("0", 21), (0, "21"), (True, 21), (0, True)):
            with self.assertRaisesRegex(ValidationError, "valid segment page"):
                self.profile.matching_segments(*arguments)
        suffix = "@people-edges.example.test"
        first, second = self.segments.create([
            dict(name=name, kind="domain", email_suffix=suffix) for name in ("Edge first", "Edge second")
        ])
        other = self.segments.create(dict(name="Edge other", kind="domain", email_suffix="@elsewhere.example.test"))
        manual = self.segments.create(dict(name="Edge manual", profile_ids=[Command.link(self.profile.id)]))
        # Fill the last batch of 50, so that the scan continues until an empty batch.
        dynamic = self.segments.search_count([("kind", "=", "domain")])
        self.segments.create([
            dict(name=f"Edge filler {n}", kind="domain", email_suffix="@filler.example.test")
            for n in range(-dynamic % 50)
        ])
        self.assertEqual(self.segments.search_count([("kind", "=", "domain")]) % 50, 0)

        matches = self.all_matches(self.profile)
        ids = [row["id"] for row in matches]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual([row for row in matches if row["id"] in (first | second | other | manual).ids], [
            dict(id=first.id, name="Edge first"), dict(id=second.id, name="Edge second"),
        ])
        position = ids.index(first.id)
        self.assertEqual(self.profile.matching_segments(position, 1), [dict(id=first.id, name="Edge first")])
        self.assertEqual(self.profile.matching_segments(position + 1, 1), [dict(id=second.id, name="Edge second")])
        self.assertEqual(self.profile.matching_segments(len(ids), 1), [])

        self.profile.subscribed = False
        self.assertEqual(self.profile.matching_segments(), [])
        with self.assertRaises(AccessError):
            self.profile.with_user(self.worker).matching_segments()

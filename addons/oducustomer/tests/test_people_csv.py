import csv
import io
import json

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools.binary import BinaryBytes


@tagged("post_install", "-at_install")
class TestPeopleCSV(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        def user(login, *groups):
            return (
                cls.env["res.users"]
                .with_context(no_reset_password=True)
                .create(
                    dict(
                        name=login,
                        login=login,
                        group_ids=[Command.set([cls.env.ref(group).id for group in ("base.group_user", *groups)])],
                    )
                )
            )

        cls.author = user("csv-author", "oducustomer.group_marketer", "base.group_allow_export")
        cls.other = user("csv-other", "oducustomer.group_marketer")
        cls.worker = user("csv-worker", "oducustomer.group_worker")
        cls.profiles = cls.env["oducustomer.profile"].with_user(cls.author)
        cls.csv = cls.env["oducustomer.people.csv"].with_user(cls.author)
        cls.topic = cls.env["oducustomer.topic"].create({"name": "News"})
        cls.known = cls.profiles.create(
            dict(
                name="Known",
                external_id="csv-1",
                email="known@example.test",
                subscribed=True,
                attributes={"city": "Gdańsk", "points": 5, "old": {"a": 1}},
                topic_ids=[Command.link(cls.topic.id)],
            )
        )
        cls.opted_out = cls.profiles.create(
            dict(
                name="Opted out",
                external_id="csv-2",
                email="out@example.test",
                subscribed=False,
            )
        )
        cls.segment = cls.env["oducustomer.segment"].create(
            dict(
                name="CSV test",
                kind="manual",
                profile_ids=[Command.link(cls.opted_out.id)],
            )
        )

    def wizard(self, text, **values):
        opened = self.profiles.action_import_people_csv()
        wizard = self.csv.browse(opened["res_id"])
        wizard.write(dict(file_data=BinaryBytes(text.encode("utf-8-sig")), **values))
        wizard.action_match()
        return wizard

    def rows(self, file):
        return list(csv.DictReader(io.StringIO(file.content.decode("utf-8-sig"))))

    def test_map_merge_and_no_consent_or_privileged_defaults(self):
        wizard = self.wizard(
            "key;name;email;town;json.points;subscribed;preference_token;topic_ids\n"
            "csv-1;Ana;KNOWN@example.test;;0;false;hack;9\n"
            "csv-2;Bea;;Łódź;;true;hack;9\n"
            "csv-3;Вера;vera@example.test;Одесса;15;true;hack;9\n",
            segment_id=self.segment.id,
        )
        self.assertEqual(
            wizard.column_ids.mapped("target"),
            ["ignore", "name", "email", "ignore", "json", "ignore", "ignore", "ignore"],
        )
        wizard.write(
            {
                "column_ids": [
                    Command.update(wizard.column_ids[0].id, {"target": "external_id"}),
                    Command.update(wizard.column_ids[3].id, {"target": "text", "attribute_key": "city"}),
                ]
            }
        )
        wizard.action_preview()
        self.assertEqual((wizard.create_count, wizard.update_count, wizard.error_count), (1, 2, 0))
        self.assertEqual(self.known.name, "Known")
        self.assertFalse(self.profiles.search([("external_id", "=", "csv-3")]))
        history = self.known.consent_ids | self.opted_out.consent_ids
        wizard.with_context(
            default_subscribed=True,
            default_topic_ids=[Command.link(self.topic.id)],
            default_trace_enabled=True,
            default_preference_token="hack",
        ).action_apply()
        self.assertEqual(wizard.state, "done")
        self.assertFalse(wizard.file_data)
        self.assertFalse(wizard.column_ids)
        self.assertEqual(self.known.name, "Ana")
        self.assertTrue(self.known.subscribed)
        self.assertEqual(self.known.email, "known@example.test")
        self.assertEqual(self.known.topic_ids, self.topic)
        self.assertEqual(self.known.attributes, {"city": "Gdańsk", "points": 0, "old": {"a": 1}})
        self.assertEqual(self.opted_out.attributes, {"city": "Łódź"})
        self.assertFalse(self.opted_out.subscribed)
        self.assertEqual(history, self.known.consent_ids | self.opted_out.consent_ids)
        created = self.profiles.search([("external_id", "=", "csv-3")])
        self.assertEqual(created.attributes, {"city": "Одесса", "points": 15})
        self.assertFalse(created.subscribed or created.topic_ids or created.trace_enabled)
        self.assertNotEqual(created.sudo().preference_token, "hack")
        self.assertEqual(set(self.segment.profile_ids.ids), {self.known.id, self.opted_out.id, created.id})
        with self.assertRaises(UserError):
            wizard.action_apply()
        self.assertFalse(created.delivery_ids)

    def test_errors_duplicates_conflicts_and_explicit_partial_import(self):
        wizard = self.wizard(
            "external_id,name,email,json.points\n"
            "same,One,one@example.test,1\nsame,Two,two@example.test,1\n"
            "third,Third,third@example.test,1\nfourth,Fourth,THIRD@example.test,2\n"
            "fifth,Email conflict,known@example.test,1\n"
            "csv-2,Redirect,changed@example.test,2\n"
            "not-valid,Bad JSON,bad@example.test,[]\n"
            "nan,Bad number,nan@example.test,NaN\n"
            "broken,Short\n"
            "=1+2,<script>,bad,1\n"
            "ok,Good,good@example.test,true\n"
        )
        wizard.action_preview()
        self.assertEqual((wizard.create_count, wizard.error_count), (1, 10))
        self.assertNotIn("<script>", wizard.preview)
        errors = self.rows(wizard.errors)
        self.assertEqual([int(row["line"]) for row in errors], list(range(2, 12)))
        self.assertEqual(errors[-1]["external_id"], "'=1+2")
        with self.assertRaises(UserError):
            wizard.action_apply()
        wizard.action_apply_valid()
        self.assertEqual(self.profiles.search([("external_id", "=", "ok")]).attributes, {"points": True})
        self.assertFalse(self.profiles.search([("external_id", "in", ["same", "third", "fifth"])]))
        self.assertEqual(self.opted_out.email, "out@example.test")
        self.assertEqual(self.rows(wizard.errors), errors)

    def test_recheck_previews_and_limits(self):
        wizard = self.wizard("external_id\tattribute.city\ncsv-1\tWarsaw\n", mode="update")
        wizard.action_preview()
        with self.assertRaises(UserError):
            wizard.write({"signature": "forged"})
        with self.assertRaises(UserError):
            wizard.column_ids[1].attribute_key = "subscribed"
        self.known.attributes = {"city": "Kraków", "kept": True}
        with self.assertRaises(UserError):
            wizard.action_apply()
        wizard.action_back()
        wizard.action_preview()
        wizard.action_apply()
        self.assertEqual(self.known.attributes, {"city": "Warsaw", "kept": True})
        for bad in ("id,id\n1,2", "id\n", "id\n\x00", "id\n" + "row\n" * 1001, 'id\n"unfinished'):
            with self.assertRaises(ValidationError):
                self.wizard(bad)
        with self.assertRaises(ValidationError):
            self.csv.create({"file_data": BinaryBytes(b"\xff")}).action_match()
        with self.assertRaises(ValidationError):
            self.csv.create({"file_data": BinaryBytes(b"A" * (2 * 1024 * 1024 + 1))}).action_match()

    def test_modes_mapping_and_protected_attributes(self):
        wizard = self.wizard("external_id,name,email,extra\ncsv-1,A,known@example.test,Y\n", mode="create")
        for destination in (
            "subscribed",
            "token",
            "preference_token",
            "topic_ids",
            "x.password",
            "password",
            "api_key",
        ):
            wizard.column_ids[-1].write({"target": "text", "attribute_key": destination})
            with self.assertRaises(ValidationError):
                wizard.action_preview()
        wizard.column_ids[-1].target = "name"
        with self.assertRaises(ValidationError):
            wizard.action_preview()
        wizard.column_ids[-1].target = "ignore"
        wizard.action_preview()
        self.assertEqual(wizard.error_count, 1)
        wizard = self.wizard("external_id,name\ncsv-1,Known\ncsv-99,New\n", mode="update")
        wizard.action_preview()
        self.assertEqual((wizard.error_count, wizard.unchanged_count), (1, 1))
        with self.assertRaises(UserError):
            wizard.action_apply_valid()
        dynamic = self.env["oducustomer.segment"].create(dict(name="Dynamic", kind="domain"))
        wizard = self.wizard("external_id,name\ncsv-1,Edit\n", mode="update", segment_id=dynamic.id)
        with self.assertRaises(ValidationError):
            wizard.action_preview()

    def test_export_is_scoped_formula_safe_and_private(self):
        self.known.write(
            dict(
                name="=1+2",
                attributes={"points": -3, "city": "Łódź", "other": "not requested", "token": "private"},
            )
        )
        selected = self.known | self.opted_out
        export = self.csv.browse(selected.action_export_people_csv()["res_id"])
        export.write(dict(attribute_keys="city,points", exclude_id=self.segment.id))
        export.action_export()
        self.assertEqual(export.export_count, 1)
        (row,) = self.rows(export.export_file)
        self.assertEqual(set(row), {"external_id", "email", "name", "subscribed", "json.city", "json.points"})
        self.assertEqual(row["name"], "'=1+2")
        self.assertEqual(json.loads(row["json.city"]), "Łódź")
        self.assertEqual(json.loads(row["json.points"]), -3)
        self.assertNotIn("private", export.export_file.content.decode())
        with self.assertRaises(AccessError):
            self.profiles.with_user(self.other).action_export_people_csv()
        with self.assertRaises(AccessError):
            self.profiles.with_user(self.worker).action_import_people_csv()
        with self.assertRaises(AccessError):
            export.with_user(self.other).read(["filename"])
        wizard = self.csv.browse(self.profiles.action_export_people_csv()["res_id"])
        wizard.write({"source_id": self.segment.id, "attribute_keys": "api_key"})
        with self.assertRaises(ValidationError):
            wizard.action_export()
        wizard.attribute_keys = False
        wizard.action_export()
        self.assertEqual(self.rows(wizard.export_file)[0]["external_id"], "csv-2")
        wizard = self.csv.browse(self.profiles.action_export_people_csv()["res_id"])
        wizard.write(dict(scope="all", subscribed_only=True))
        wizard.action_export()
        self.assertTrue(all(row["subscribed"] == "true" for row in self.rows(wizard.export_file)))

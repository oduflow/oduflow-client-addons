import csv
import io
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools.binary import BinaryBytes

from .. import people_csv


@tagged("post_install", "-at_install")
class TestPeopleCSVEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.author = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            name="csv-edges", login="csv-edges",
            group_ids=[Command.set([cls.env.ref(group).id for group in (
                "base.group_user", "oducustomer.group_marketer", "base.group_allow_export",
            )])],
        ))
        cls.profiles = cls.env["oducustomer.profile"].with_user(cls.author)
        cls.csv = cls.env["oducustomer.people.csv"].with_user(cls.author)
        cls.known = cls.profiles.create(dict(
            name="Known", external_id="csv-edge-1", email="known-edge@example.test",
            attributes={"city": "Gdynia", "nested": {"a": 1}},
        ))
        cls.legacy = cls.profiles.create(dict(
            name="Legacy", external_id="csv-edge-2", email="legacy-edge@example.test", attributes=["imported"],
        ))
        cls.segment = cls.env["oducustomer.segment"].create(dict(name="CSV edges", kind="manual"))

    def wizard(self, text, **values):
        wizard = self.csv.browse(self.profiles.action_import_people_csv()["res_id"])
        wizard.write(dict(file_data=BinaryBytes(text.encode("utf-8-sig")), **values))
        wizard.action_match()
        return wizard

    def rows(self, file):
        return list(csv.DictReader(io.StringIO(file.content.decode("utf-8-sig"))))

    def export(self, records=None, **values):
        wizard = self.csv.browse((records or self.profiles.browse()).action_export_people_csv()["res_id"])
        if values:
            wizard.write(values)
        return wizard

    def test_mapping_must_stay_bound_to_the_uploaded_columns(self):
        wizard = self.wizard("external_id,name,email\ncsv-edge-9,New,new-edge@example.test\n")
        other = self.wizard("external_id\ncsv-edge-1\n", mode="update")
        columns = self.env["oducustomer.people.csv.column"].with_user(self.author)
        for command in (
            Command.create(dict(position=3, heading="extra", target="text", attribute_key="extra")),
            Command.delete(wizard.column_ids[0].id),
            Command.update(other.column_ids.id, {"target": "ignore"}),
        ):
            with self.assertRaisesRegex(ValidationError, "Edit only the columns in this file"):
                wizard.write({"column_ids": [command]})
        with self.assertRaisesRegex(UserError, "Edit only the columns in this file"):
            columns.create(dict(wizard_id=wizard.id, position=3, heading="extra"))
        self.assertEqual(wizard.column_ids.mapped("heading"), ["external_id", "name", "email"])

        wizard.column_ids[0].target = "ignore"
        with self.assertRaisesRegex(ValidationError, "Map one column to External ID"):
            wizard.action_preview()
        wizard.column_ids[0].target = "external_id"
        wizard.column_ids[2].target = "ignore"
        with self.assertRaisesRegex(ValidationError, "Map Name and Email to create profiles"):
            wizard.action_preview()
        wizard.column_ids[2].target = "email"
        wizard.column_ids[2].unlink()
        with self.assertRaisesRegex(ValidationError, "column mapping does not match the file"):
            wizard.action_preview()
        self.assertEqual(wizard.state, "map")
        self.assertFalse(self.profiles.search([("external_id", "=", "csv-edge-9")]))

    def test_row_level_rejections_and_unchanged_values(self):
        long_key = "k" * 201
        long_name = "N" * 256
        wizard = self.wizard(
            "external_id,name,email,json.points,attribute.city\n"
            " , , , , \n"
            ",No key,no-key@example.test,1,\n"
            f"{long_key},Long key,long-key@example.test,1,\n"
            "zero​width,Hidden,hidden@example.test,1,\n"
            "csv-edge-3,No email,,1,\n"
            f"csv-edge-4,{long_name},long-name@example.test,1,\n"
            "csv-edge-5,Bad JSON,bad-json@example.test,{,\n"
            "csv-edge-2,Legacy,,1,\n"
            "csv-edge-1,Known,,,Gdynia\n"
            "csv-edge-6,Fine,fine-edge@example.test,2,Sopot\n"
        )
        wizard.action_preview()
        errors = {int(row["line"]): row["error"] for row in self.rows(wizard.errors)}
        self.assertEqual(errors, {
            3: "Missing or invalid external ID.",
            4: "Missing or invalid external ID.",
            5: "Missing or invalid external ID.",
            6: "New profiles need a name and email.",
            7: "Invalid profile name.",
            8: "Invalid JSON in attribute points.",
            9: "The stored attributes must be a JSON object.",
        })
        self.assertEqual(
            (wizard.error_count, wizard.create_count, wizard.update_count, wizard.unchanged_count), (7, 1, 0, 1)
        )
        wizard.action_apply_valid()
        self.assertEqual(self.profiles.search([("external_id", "=", "csv-edge-6")]).attributes, {"points": 2, "city": "Sopot"})
        self.assertEqual(self.known.attributes, {"city": "Gdynia", "nested": {"a": 1}})
        self.assertEqual(self.legacy.attributes, ["imported"])
        self.assertFalse(self.profiles.search([("external_id", "in", ["csv-edge-3", "csv-edge-4", "csv-edge-5"])]))

    def test_unchanged_profile_is_still_added_to_the_segment(self):
        history = self.env["oducustomer.attribute.change"].search_count([("profile_id", "=", self.known.id)])
        wizard = self.wizard(
            "external_id,name,attribute.city\ncsv-edge-1,Known,Gdynia\n", mode="update", segment_id=self.segment.id,
        )
        wizard.action_preview()
        self.assertEqual((wizard.update_count, wizard.unchanged_count, wizard.error_count), (1, 0, 0))
        wizard.action_apply()
        self.assertEqual(self.segment.profile_ids, self.known)
        self.assertEqual(
            self.env["oducustomer.attribute.change"].search_count([("profile_id", "=", self.known.id)]), history
        )
        again = self.wizard(
            "external_id,name,attribute.city\ncsv-edge-1,Known,Gdynia\n", mode="update", segment_id=self.segment.id,
        )
        again.action_preview()
        self.assertEqual((again.update_count, again.unchanged_count), (0, 1))
        with self.assertRaisesRegex(UserError, "no changes to apply"):
            again.action_apply()

    def test_export_selection_scope_and_size_guards(self):
        for selection in ("all", [0], [True], [2**31], ["1"], list(range(1, people_csv.MAX_EXPORT + 2))):
            with self.assertRaisesRegex(ValidationError, "Select at most 10,000 profiles"):
                self.csv.create({"operation": "export", "selection": selection})
        with self.assertRaisesRegex(ValidationError, "Select profiles in People before exporting"):
            self.export(scope="selected").action_export()
        with self.assertRaisesRegex(ValidationError, "Choose a segment to export"):
            self.export().action_export()
        with self.assertRaisesRegex(ValidationError, "No profiles match this export"):
            self.export(source_id=self.segment.id).action_export()
        with self.assertRaisesRegex(ValidationError, "Attribute nested must be a short text"):
            self.export(self.known, attribute_keys="city,nested").action_export()
        both = self.known | self.legacy
        wizard = self.export(both, attribute_keys="city")
        with patch.object(people_csv, "MAX_EXPORT", 1), \
                self.assertRaisesRegex(ValidationError, "at most 10,000 profiles"):
            wizard.action_export()
        self.assertEqual(wizard.state, "export")
        wizard.action_export()
        self.assertEqual(
            [(row["external_id"], row["json.city"]) for row in self.rows(wizard.export_file)],
            [("csv-edge-1", '"Gdynia"'), ("csv-edge-2", "")],
        )

    def test_oversized_export_is_refused(self):
        huge = self.profiles.create(dict(
            name="x" * (10 * 1024 * 1024), external_id="csv-edge-huge", email="huge-edge@example.test",
        ))
        wizard = self.export(huge)
        with self.assertRaisesRegex(ValidationError, "Reduce the number of profiles or attributes"):
            wizard.action_export()
        self.assertEqual(wizard.state, "export")
        self.assertFalse(wizard.export_file)

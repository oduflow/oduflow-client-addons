from unittest.mock import patch

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestIdentifyEdges(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        writer = cls.env["res.users"].with_context(no_reset_password=True).create(dict(
            name="identify-edges", login="identify-edges",
            group_ids=[Command.set([cls.env.ref(group).id for group in (
                "base.group_user", "oducustomer.group_service_ingress", "oducustomer.group_api_identify",
            )])],
        ))
        cls.api = cls.env["oducustomer.external.ingress"].with_user(writer)
        cls.profiles = cls.env["oducustomer.profile"]
        cls.known = cls.profiles.create(dict(
            name="Known", email="known-identify@example.test", external_id="identify-edges-known",
        ))

    def apply(self, *bodies):
        return self.api.apply_requests("identify", [
            dict(id=str(index), body=body) for index, body in enumerate(bodies)
        ])

    def test_profile_field_names_are_not_attributes(self):
        body = dict(request_id="field", external_id="identify-edges-new", email="new-identify@example.test")
        for key in ("trace_enabled", "Create_Date", "smart_match"):
            (result,) = self.apply(dict(body, request_id="field-" + key, attributes={key: True}))
            self.assertEqual(result, dict(id="0", status="rejected", result={"code": 422}))
        self.assertFalse(self.profiles.search([("external_id", "=", body["external_id"])]))
        (result,) = self.apply(dict(body, attributes={"plan": "trial"}))
        self.assertEqual(result["result"], {"operation": "created"})

    def test_name_only_update_and_empty_stored_attributes(self):
        self.known.attributes = False
        self.assertFalse(self.known.attributes)
        renamed, same, attributed = self.apply(
            dict(request_id="rename", external_id=self.known.external_id, name="Renamed"),
            dict(request_id="rename-again", external_id=self.known.external_id, name="Renamed"),
            dict(request_id="attributes", external_id=self.known.external_id, attributes={"plan": "pro"}),
        )
        self.assertEqual(renamed["result"], {"operation": "updated"})
        self.assertEqual(same["result"], {"operation": "unchanged"})
        self.assertEqual(attributed["result"], {"operation": "updated"})
        self.assertEqual((self.known.name, self.known.attributes), ("Renamed", {"plan": "pro"}))
        self.known.attributes = ["legacy"]
        (rejected,) = self.apply(
            dict(request_id="legacy", external_id=self.known.external_id, attributes={"plan": "max"}),
        )
        self.assertEqual(rejected, dict(id="0", status="rejected", result={"code": 422}))
        self.assertEqual(self.known.attributes, ["legacy"])

    def test_refused_profile_write_rejects_only_its_command(self):
        # A write can still be refused after the contract check, for example by a
        # validation added to the profile model. Its row must not fail the batch.
        profiles = type(self.profiles)
        stored = profiles.write

        def refuse(self, values):
            result = stored(self, values)
            if values.get("name") == "Refused":
                raise ValidationError("Refused")
            return result

        command = dict(request_id="refused", external_id=self.known.external_id, name="Refused")
        with patch.object(profiles, "write", refuse):
            refused, applied = self.apply(command, dict(command, request_id="accepted", name="Accepted"))
        self.assertEqual(refused, dict(id="0", status="rejected", result={"code": 400}))
        self.assertEqual(applied, dict(id="1", status="applied", result={"operation": "updated"}))
        self.assertEqual(self.known.name, "Accepted")
        receipts = self.env["oducustomer.identify.receipt"].search([("request_key", "in", ["refused", "accepted"])])
        self.assertEqual(receipts.mapped("request_key"), ["accepted"])
        # The refused command left no receipt, so that a later retry is applied.
        (retried,) = self.apply(command)
        self.assertEqual(retried["result"], {"operation": "updated"})
        self.assertEqual(self.known.name, "Refused")

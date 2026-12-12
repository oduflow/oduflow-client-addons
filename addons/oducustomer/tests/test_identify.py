from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestIdentify(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        def account(login, *groups):
            return cls.env["res.users"].with_context(no_reset_password=True).create(dict(
                name=login, login=login,
                group_ids=[Command.set([cls.env.ref(group).id for group in ("base.group_user", *groups)])],
            ))
        ingress = "oducustomer.group_service_ingress"
        identify = "oducustomer.group_api_identify"
        cls.writer = account("identify-writer", ingress, identify)
        cls.writer2 = account("identify-second", ingress, identify)
        cls.limited = account("identify-limited", identify)
        cls.ingress_only = account("identify-ingress", ingress)
        cls.api = cls.env["oducustomer.external.ingress"].with_user(cls.writer)
        cls.profiles = cls.env["oducustomer.profile"]
        cls.changes = cls.env["oducustomer.attribute.change"]
        cls.body = dict(
            request_id="first", external_id="identify-123", email="Alex@Example.Test", name="Alex",
            attributes={"plan": "trial", "count": 1, "prefs": {"locale": "pl"}, "tags": ["first"]},
        )

    def apply(self, *bodies, api=None):
        return (self.api if api is None else api).apply_requests("identify", [
            dict(id=str(index), body=body) for index, body in enumerate(bodies)
        ])

    def test_scoped_creation_no_implicit_consent(self):
        for user in (self.limited, self.ingress_only):
            with self.assertRaises(AccessError):
                self.apply(self.body, api=self.api.with_user(user))
        for scope in ("sends", "events", "transactional"):
            with self.assertRaises(AccessError):
                self.api.apply_requests(scope, [dict(id="r", body=self.body)])
        with self.assertRaises(AccessError):
            self.profiles.with_user(self.writer).search([])
        with self.assertRaises(AccessError):
            self.env["oducustomer.identify.receipt"].with_user(self.writer).search([])
        topic = self.env["oducustomer.topic"].create(dict(name="Offers"))
        api = self.api.with_context(default_subscribed=True, default_topic_ids=[Command.link(topic.id)],
                                    default_partner_id=self.writer.partner_id.id, default_trace_enabled=True)
        result, = self.apply(self.body, api=api)
        self.assertEqual(result, dict(id="0", status="applied", result={"operation": "created"}))
        profile = self.profiles.search([("external_id", "=", "identify-123")])
        self.assertEqual(profile.attributes, self.body["attributes"])
        self.assertEqual(profile.email, "alex@example.test")
        self.assertFalse(profile.subscribed or profile.partner_id or profile.trace_enabled or profile.topic_ids)
        self.assertFalse(profile.consent_ids.subscribed)
        self.assertTrue(self.changes.search([("profile_id", "=", profile.id)]))
        self.assertEqual(self.apply(self.body), [result])
        self.assertEqual(self.apply(dict(self.body, name="Changed"))[0]["result"]["code"], 409)
        self.assertEqual(profile.name, "Alex")

    def test_updates_preserve_ownership_consent_history_and_retry(self):
        self.apply(self.body)
        profile = self.profiles.search([("external_id", "=", "identify-123")])
        topic = self.env["oducustomer.topic"].create(dict(name="Offers"))
        profile.write(dict(subscribed=True, topic_ids=[Command.link(topic.id)]))
        history = profile.consent_ids
        command = dict(request_id="change", external_id=profile.external_id, name="Aleks",
                       attributes={"plan": "paid", "count": True})
        bad, updated, unchanged = self.apply(
            dict(self.body, request_id="wrong", email="other@example.test"), command,
            dict(command, request_id="unchanged"),
        )
        self.assertEqual(bad["status"], "rejected")
        self.assertEqual(updated["result"]["operation"], "updated")
        self.assertEqual(unchanged["result"]["operation"], "unchanged")
        self.assertEqual(profile.email, "alex@example.test")
        self.assertEqual(profile.name, "Aleks")
        self.assertTrue(profile.subscribed)
        self.assertEqual(profile.topic_ids, topic)
        self.assertEqual(profile.consent_ids, history)
        self.assertIs(profile.attributes["count"], True)
        self.assertEqual(profile.attributes["prefs"]["locale"], "pl")
        log = self.changes.search([("profile_id", "=", profile.id)])
        self.assertEqual(len(log), 2)
        self.assertEqual({row["key"] for row in log[0].value_changes}, {"name", "plan", "count"})
        profile.name = "Later edit"
        self.assertEqual(self.apply(command)[0]["result"], updated["result"])
        self.assertEqual(profile.name, "Later edit")
        self.assertEqual(self.apply(dict(command, name="Client 2"), api=self.api.with_user(self.writer2))[0]["status"], "applied")
        self.assertEqual(profile.name, "Client 2")

    def test_validation_duplicate_address_and_ordered_batch(self):
        for rows in ([], [{"id": "test"}] * 33, ["bad"], [{"id": "one", "body": {}, "context": {}}]):
            with self.assertRaises(ValidationError):
                self.api.apply_requests("identify", rows)
        malformed = [
            dict(self.body, **changes) for changes in (
                dict(subscribed=True), dict(topic_ids=[1]), dict(partner_id=1), dict(email="real@example.com"),
                dict(attributes={"access_token": "x"}), dict(attributes={"subscribed": True}),
                dict(attributes={"plan": ["x" * 4097]}), dict(attributes={"prefs": {"password": "no"}}),
                dict(attributes={"x": 2**53}), dict(attributes=[]), dict(name="\n"), dict(email="a..b@example.test"),
            )
        ]
        self.assertTrue(all(row["status"] == "rejected" for row in self.apply(*malformed)))
        self.assertFalse(self.profiles.search([("external_id", "=", self.body["external_id"])]))
        update = dict(request_id="second", external_id=self.body["external_id"], attributes={"plan": "pro"})
        results = self.apply(
            dict(update, request_id="missing"), self.body, update,
            dict(self.body, request_id="dup", external_id="second-id"),
            dict(update, attributes={"plan": "changed"}),
        )
        self.assertEqual([r["status"] for r in results], ["rejected", "applied", "applied", "rejected", "conflict"])
        self.assertEqual(self.profiles.search([("external_id", "=", self.body["external_id"])]).attributes["plan"], "pro")
        self.assertFalse(self.profiles.search([("external_id", "=", "second-id")]))
        self.assertEqual(self.apply(dict(update, request_id="missing"))[0]["status"], "rejected")

    def test_atomic_recovery_and_malformed_legacy_attributes(self):
        with self.assertRaises(ValueError), self.env.cr.savepoint():
            self.assertEqual(self.apply(self.body)[0]["status"], "applied")
            raise ValueError()
        self.assertEqual(self.apply(self.body)[0]["result"]["operation"], "created")
        profile = self.profiles.search([("external_id", "=", self.body["external_id"])])
        profile.attributes = ["old"]
        result, = self.apply(dict(self.body, request_id="legacy", name="New"))
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(profile.name, "Alex")
        self.assertEqual(profile.attributes, ["old"])
        profile.attributes = {"legacy": "x" * 262140}
        result, = self.apply(dict(self.body, request_id="limit", name="New"))
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(profile.name, "Alex")

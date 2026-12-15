"""The identify contract is shared with Odoo, so it is checked without the HTTP layer."""

import unittest

from identify_contract import fingerprint, unique_object, valid_address, valid_identify


class IdentifyContractTest(unittest.TestCase):
    def setUp(self):
        self.body = dict(request_id="r1", external_id="alex", attributes={"plan": "trial"})

    def test_envelope_must_be_a_known_object(self):
        self.assertTrue(valid_identify(self.body))
        for body in (None, [], "request", [("request_id", "r1")], dict(self.body, subscribed=True)):
            self.assertFalse(valid_identify(body), body)

    def test_identity_and_name_must_be_trimmed_printable_text(self):
        for changes in (
            dict(name=""), dict(name=" Alex"), dict(name="Alex\n"), dict(name="a" * 201), dict(name=7),
            dict(name=None), dict(request_id="r\t1"), dict(external_id="x" * 201),
        ):
            self.assertFalse(valid_identify(dict(self.body, **changes)), changes)
        self.assertTrue(valid_identify(dict(self.body, name="Alex Doe")))
        self.assertTrue(valid_identify(dict(self.body, name="a" * 200)))

    def test_request_must_carry_something_to_store(self):
        bare = dict(request_id="r1", external_id="alex")
        self.assertFalse(valid_identify(bare))
        self.assertFalse(valid_identify(dict(bare, attributes={})))
        for attributes in ([], "plan", None, 1):
            self.assertFalse(valid_identify(dict(bare, name="Alex", attributes=attributes)), attributes)
        self.assertTrue(valid_identify(dict(bare, name="Alex")))
        self.assertTrue(valid_identify(dict(bare, email="alex@example.test")))
        self.assertTrue(valid_identify(dict(bare, email="alex@example.test", attributes={})))

    def test_attribute_scalars(self):
        accepted = {
            "none": None, "yes": True, "no": False, "ratio": 0.5, "count": 2**53 - 1,
            "debt": -(2**53 - 1), "text": "x" * 4096, "list": [None, 1.5, "a", {"deep": [True]}],
        }
        self.assertTrue(valid_identify(dict(self.body, attributes=accepted)))
        for value in (2**53, -(2**53), float("inf"), float("-inf"), float("nan"), "x" * 4097,
                      "lone\ud800surrogate", (1, 2), {1: "numeric key"}, {"bad key": 1}, {"1st": 1},
                      {"k" * 65: 1}, {"Email": "a"}, {"Password": "a"}, {"opt_out": True}):
            self.assertFalse(valid_identify(dict(self.body, attributes={"value": value})), repr(value)[:40])

    def test_size_limits(self):
        wide = {f"k{i}": i for i in range(64)}
        self.assertTrue(valid_identify(dict(self.body, attributes=wide)))
        self.assertFalse(valid_identify(dict(self.body, attributes=dict(wide, extra=1))))
        # 255 values and the attribute object itself use the whole budget of 256 nodes.
        rows = {f"k{i}": list(range(63)) for i in range(3)}
        self.assertTrue(valid_identify(dict(self.body, attributes=dict(rows, last=list(range(62))))))
        self.assertFalse(valid_identify(dict(self.body, attributes=dict(rows, last=list(range(63))))))
        nested = value = {}
        for _ in range(6):
            value["level"] = value = {}
        self.assertTrue(valid_identify(dict(self.body, attributes=nested)))
        value["level"] = {}
        self.assertFalse(valid_identify(dict(self.body, attributes=nested)))
        heavy = {f"k{i}": "ж" * 4096 for i in range(4)}
        self.assertTrue(valid_identify(dict(self.body, attributes=dict(list(heavy.items())[:3]))))
        self.assertFalse(valid_identify(dict(self.body, attributes=heavy)))

    def test_address_shape(self):
        for address in ("a@example.test", "first.last+tag@mail.example.test", "a" * 64 + "@example.test",
                        "A@EXAMPLE.TEST"):
            self.assertTrue(valid_address(address), address)
        for address in ("", "a@example.com", "a@example.test.", ".a@example.test", "a.@example.test",
                        "a..b@example.test", "a" * 65 + "@example.test", "a@-x.example.test",
                        "ä@example.test", " a@example.test", "a@b@example.test", None, 5,
                        "a@" + "b" * 250 + ".example.test"):
            self.assertFalse(valid_address(address), address)

    def test_fingerprint_ignores_key_order_and_duplicate_keys_are_refused(self):
        self.assertEqual(fingerprint({"a": 1, "b": {"c": "ж", "d": 2}}), fingerprint({"b": {"d": 2, "c": "ж"}, "a": 1}))
        self.assertNotEqual(fingerprint({"a": 1}), fingerprint({"a": 1.5}))
        with self.assertRaises(ValueError):
            fingerprint({"a": float("nan")})
        self.assertEqual(unique_object([("a", 1), ("b", 2)]), {"a": 1, "b": 2})
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
            unique_object([("a", 1), ("a", 2)])


if __name__ == "__main__":
    unittest.main()

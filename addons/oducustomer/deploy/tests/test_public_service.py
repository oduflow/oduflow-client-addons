import os
import tempfile
import unittest
from spool import Store


class DurableIngressTest(unittest.TestCase):
    def test_restart_replay_scope_and_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "queue.sqlite")
            store = Store(path)
            body = {"event_id": "1", "name": "started"}
            code, accepted = store.admit("source", "events", "1", body)
            self.assertEqual(code, 202)
            store.db.close()
            store = Store(path)
            self.assertEqual(
                store.admit("source", "events", "1", body), (200, accepted)
            )
            self.assertIsNone(store.receipt("other", accepted["id"]))
            self.assertEqual(
                store.admit("source", "events", "1", dict(body, name="changed"))[0], 409
            )
            _, _, rows = store.ingress_batch()
            self.assertEqual(store.pending_since(), rows[0]["received"])
            store.finish_ingress(
                [dict(id=accepted["id"], status="applied", result=True)]
            )
            self.assertIsNone(store.pending_since())
            self.assertIsNone(store.ingress_batch())
            self.assertTrue(store.receipt("source", accepted["id"])["result"])
            store.db.close()


if __name__ == "__main__":
    unittest.main()

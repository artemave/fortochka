import os
import tempfile
import unittest

from fortochka import state
from fortochka.settings import parse


def config(*clients, subnet="10.13.13.0/24", relay_port=None):
    return parse(
        {
            "endpoint_host": "vpn.example.org",
            "vpn_subnet": subnet,
            "relay_port": relay_port,
            "clients": [c if isinstance(c, dict) else {"name": c} for c in clients],
        }
    )


class ReconcileTest(unittest.TestCase):
    def test_first_start_generates_everything(self):
        current, events = state.reconcile(None, config("alice", "bob"))
        self.assertEqual(len(current["server"]["private_key"]), 44)
        self.assertEqual(len(current["obfuscation"]["HeaderProtectionKey"]), 44)
        self.assertEqual(current["clients"]["alice"]["address"], "10.13.13.2")
        self.assertEqual(current["clients"]["bob"]["address"], "10.13.13.3")
        self.assertNotEqual(current["clients"]["alice"]["private_key"], current["clients"]["bob"]["private_key"])
        self.assertIn("Added client bob", events)

    def test_adding_and_removing_clients_keeps_the_others(self):
        first, _ = state.reconcile(None, config("alice", "bob", "carol"))
        second, events = state.reconcile(first, config("alice", "carol", "dave"))
        self.assertEqual(second["server"], first["server"])
        self.assertEqual(second["obfuscation"], first["obfuscation"])
        self.assertEqual(second["clients"]["alice"], first["clients"]["alice"])
        self.assertEqual(second["clients"]["carol"], first["clients"]["carol"])
        self.assertNotIn("bob", second["clients"])
        self.assertEqual(second["clients"]["dave"]["address"], "10.13.13.3")
        self.assertIn("Removed client bob; its access is revoked", events)

    def test_rotation_replaces_only_that_clients_keys(self):
        first, _ = state.reconcile(None, config("alice", "bob"))
        second, events = state.reconcile(first, config({"name": "alice", "key_generation": 1}, "bob"))
        for key in ("private_key", "public_key", "preshared_key"):
            self.assertNotEqual(second["clients"]["alice"][key], first["clients"]["alice"][key])
        self.assertEqual(second["clients"]["alice"]["address"], first["clients"]["alice"]["address"])
        self.assertEqual(second["clients"]["bob"], first["clients"]["bob"])
        self.assertEqual(events, ["Rotated keys for client alice; it must re-import its configuration"])

    def test_unchanged_config_is_a_no_op(self):
        first, _ = state.reconcile(None, config("alice"))
        second, events = state.reconcile(first, config("alice"))
        self.assertEqual(second, first)
        self.assertEqual(events, [])

    def test_subnet_change_readdresses_only_clients_outside_it(self):
        first, _ = state.reconcile(None, config("alice", subnet="10.13.13.0/24"))
        wider, events = state.reconcile(first, config("alice", subnet="10.13.0.0/16"))
        self.assertEqual(wider["clients"]["alice"]["address"], "10.13.13.2")
        self.assertEqual(events, [])
        moved, events = state.reconcile(first, config("alice", subnet="10.99.0.0/24"))
        self.assertEqual(moved["clients"]["alice"]["address"], "10.99.0.2")
        self.assertEqual(len(events), 1)

    def test_relay_keys_are_generated_once_when_a_relay_is_configured(self):
        direct, _ = state.reconcile(None, config("alice"))
        self.assertNotIn("relay", direct)
        relayed, events = state.reconcile(direct, config("alice", relay_port=51822))
        self.assertEqual(events, ["Generated relay link keys"])
        self.assertEqual(relayed["clients"], direct["clients"])
        self.assertNotEqual(relayed["relay"]["private_key"], relayed["relay"]["server_private_key"])
        again, events = state.reconcile(relayed, config("alice", relay_port=51822))
        self.assertEqual(again, relayed)
        self.assertEqual(events, [])

    def test_save_is_private_and_round_trips(self):
        current, _ = state.reconcile(None, config("alice"))
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "state.json")
            state.save(path, current)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            self.assertEqual(state.load(path), current)
            self.assertIsNone(state.load(os.path.join(directory, "missing.json")))


if __name__ == "__main__":
    unittest.main()

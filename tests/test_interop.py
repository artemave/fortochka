"""Generated configurations against real amneziawg-go devices (see tests/interop/main.go).

Needs the harness binary in $INTEROP_BIN and must run in a network namespace
where UDP 51820 on loopback is free.
"""

import os
import subprocess
import tempfile
import unittest

from fortochka import awg, state
from fortochka.settings import parse


def config(*clients):
    return parse(
        {
            "endpoint_host": "vpn.example.org",
            "endpoint_port": 443,
            "clients": [c if isinstance(c, dict) else {"name": c} for c in clients],
        }
    )


class InteropTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.directory.cleanup()

    def write(self, name, text):
        path = os.path.join(self.directory.name, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def interop(self, current, **clients):
        server = self.write("server.conf", awg.server_config(current))
        args = [f"{expectation.split('_')[0]}={path}" for expectation, path in clients.items()]
        result = subprocess.run([os.environ["INTEROP_BIN"], server, *args], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def client_file(self, cfg, current, name, label):
        return self.write(f"{label}.conf", awg.client_config(cfg, current, name))

    def test_clients_connect_and_removed_or_rotated_clients_do_not(self):
        cfg = config("alice", "bob")
        current, _ = state.reconcile(None, cfg)
        alice = self.client_file(cfg, current, "alice", "alice")
        bob = self.client_file(cfg, current, "bob", "bob")
        self.interop(current, ok_alice=alice, ok_bob=bob)

        cfg = config({"name": "alice", "key_generation": 1})
        rotated, _ = state.reconcile(current, cfg)
        alice_new = self.client_file(cfg, rotated, "alice", "alice-new")
        self.interop(rotated, ok_alice=alice_new, revoked_alice_old=alice, revoked_bob=bob)


class ClientConfigTest(unittest.TestCase):
    def test_client_config_contents(self):
        cfg = config("alice", "bob")
        current, _ = state.reconcile(None, cfg)
        text = awg.client_config(cfg, current, "alice")
        self.assertIn("Endpoint = vpn.example.org:443\n", text)
        self.assertIn("AllowedIPs = 0.0.0.0/0, ::/0\n", text)
        self.assertIn("DNS = 1.1.1.1, 1.0.0.1\n", text)
        self.assertIn(f"HeaderProtectionKey = {current['obfuscation']['HeaderProtectionKey']}\n", text)
        self.assertNotIn(current["server"]["private_key"], text)
        self.assertNotIn(current["clients"]["bob"]["private_key"], text)
        self.assertNotIn(current["clients"]["bob"]["preshared_key"], text)


if __name__ == "__main__":
    unittest.main()

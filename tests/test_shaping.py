import unittest

from fortochka import shaping
from fortochka.settings import parse


def plan(*clients):
    cfg = parse(
        {
            "endpoint_host": "vpn.example.org",
            "bandwidth": {"download_limit_mbps": 15, "upload_limit_mbps": 5},
            "clients": list(clients),
        }
    )
    current = {"clients": {c.name: {"address": f"10.13.13.{i + 2}"} for i, c in enumerate(cfg.clients)}}
    return shaping.plan(cfg, current)


class PlanTest(unittest.TestCase):
    def test_clients_share_the_aggregate_equally_and_may_borrow_up_to_it(self):
        alice, bob = plan({"name": "alice"}, {"name": "bob"})
        self.assertEqual((alice.download_rate_kbit, alice.download_ceil_kbit), (7500, 15000))
        self.assertEqual((bob.upload_rate_kbit, bob.upload_ceil_kbit), (2500, 5000))
        self.assertEqual((alice.download_classid, alice.upload_classid), ("1:10", "2:10"))
        self.assertEqual(bob.download_classid, "1:11")

    def test_per_client_limit_caps_rate_and_ceiling(self):
        (alice,) = plan({"name": "alice", "download_limit_mbps": 3, "upload_limit_mbps": 5})
        self.assertEqual((alice.download_rate_kbit, alice.download_ceil_kbit), (3000, 3000))
        self.assertEqual((alice.upload_rate_kbit, alice.upload_ceil_kbit), (5000, 5000))


if __name__ == "__main__":
    unittest.main()

import ipaddress
import unittest

from fortochka.settings import ConfigError, parse

VALID = {
    "endpoint_host": "Example-VPN.duckdns.org",
    "endpoint_port": 51820,
    "vpn_subnet": "10.13.13.0/24",
    "dns": ["1.1.1.1", "1.0.0.1"],
    "bandwidth": {"download_limit_mbps": 15, "upload_limit_mbps": 5},
    "clients": [{"name": "friend", "download_limit_mbps": 10}],
}


def with_(**overrides):
    return {**VALID, **overrides}


class ParseTest(unittest.TestCase):
    def test_valid_options(self):
        config = parse(VALID)
        self.assertEqual(config.endpoint_host, "example-vpn.duckdns.org")
        self.assertEqual(config.server_address, ipaddress.IPv4Address("10.13.13.1"))
        self.assertEqual(config.clients[0].download_mbps, 10)
        self.assertIsNone(config.clients[0].upload_mbps)
        self.assertEqual(config.clients[0].key_generation, 0)

    def test_public_ipv4_endpoint(self):
        self.assertEqual(parse(with_(endpoint_host="185.10.20.30")).endpoint_host, "185.10.20.30")

    def assertRejected(self, options, message):
        with self.assertRaises(ConfigError) as caught:
            parse(options)
        self.assertIn(message, str(caught.exception))

    def test_rejects_missing_endpoint(self):
        self.assertRejected(with_(endpoint_host=""), "endpoint_host is required")

    def test_rejects_private_endpoint_ip(self):
        self.assertRejected(with_(endpoint_host="192.168.1.10"), "not a public IPv4")

    def test_rejects_malformed_hostname(self):
        self.assertRejected(with_(endpoint_host="bad_host!"), "not a valid hostname")

    def test_rejects_public_subnet(self):
        self.assertRejected(with_(vpn_subnet="8.8.8.0/24"), "must be inside")

    def test_rejects_subnet_with_host_bits(self):
        self.assertRejected(with_(vpn_subnet="10.13.13.1/24"), "vpn_subnet")

    def test_rejects_private_dns(self):
        self.assertRejected(with_(dns=["192.168.1.1"]), "not public")

    def test_rejects_client_limit_above_aggregate(self):
        self.assertRejected(with_(clients=[{"name": "a", "upload_limit_mbps": 6}]), "aggregate limit 5")

    def test_rejects_duplicate_client(self):
        self.assertRejected(with_(clients=[{"name": "a"}, {"name": "a"}]), "more than once")

    def test_rejects_bad_client_name(self):
        self.assertRejected(with_(clients=[{"name": "Bob Smith"}]), "client name")

    def test_rejects_more_clients_than_subnet_holds(self):
        clients = [{"name": f"c{i}"} for i in range(6)]
        self.assertRejected(with_(vpn_subnet="10.13.13.0/29", clients=clients), "room for 5 clients")

    def test_relay_port_is_optional(self):
        self.assertIsNone(parse(VALID).relay_port)
        self.assertEqual(parse(with_(endpoint_port=51821, relay_port=51822)).relay_port, 51822)

    def test_rejects_relay_port_equal_to_endpoint_port(self):
        self.assertRejected(with_(relay_port=51820), "relay_port must differ")

    def test_rejects_subnet_overlapping_the_relay_link(self):
        self.assertRejected(with_(vpn_subnet="10.255.255.0/24"), "relay link")

    def test_reports_every_error(self):
        with self.assertRaises(ConfigError) as caught:
            parse(with_(endpoint_host="", dns=["10.0.0.1"]))
        self.assertIn("endpoint_host", str(caught.exception))
        self.assertIn("dns", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

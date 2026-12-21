"""Firewall and traffic shaping in network namespaces that model the deployment.

    cli1 (10.13.13.2) ─┐
                       hub ── awg0 [srv: the add-on] eth0 ── host ── internet (9.9.9.9)
    cli2 (10.13.13.3) ─┘      10.13.13.1        172.30.33.5  │  185.0.0.1 (residential WAN IP)
                                                             │  172.30.32.1 (Docker gateway)
                                                             │  100.100.1.1 (Tailscale)
                                                             └─ lan (192.168.1.20)
    srv relay0 (10.255.255.254) ── vps (10.255.255.253; public 91.0.0.1) ── internet (91.0.0.2)

The tunnel is a veth pair: the hub forwards everything a client sends to srv's awg0,
like amneziawg-go delivering decrypted packets. The relay link is a veth pair too, standing in
for the WireGuard link to a relay server; a UDP echo on srv port 51820 stands in for amneziawg-go. Runs as root with NETNS_TESTS=1 and
PYTHONPATH pointing at the fortochka package.
"""

import json
import os
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
IPERF_PORTS = {"cli1": 5201, "cli2": 5202, "srv": 5203}

ECHO_SERVER = """
import socket
server = socket.create_server(("0.0.0.0", 8080))
while True:
    conn, peer = server.accept()
    conn.sendall(peer[0].encode())
    conn.close()
"""

UDP_ECHO = """
import socket
server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
server.bind(("0.0.0.0", 51820))
while True:
    data, peer = server.recvfrom(64)
    server.sendto(peer[0].encode(), peer)
"""

UDP_SEND = """
import socket, sys
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
    sock.settimeout(2)
    sock.sendto(b"hello", (sys.argv[1], int(sys.argv[2])))
    try:
        print(sock.recv(64).decode())
    except OSError as e:
        print(f"blocked: {e}")
"""

RELAY_RULES = """
import json, sys
from fortochka import relay, state
from fortochka.settings import parse
config = parse(json.loads(sys.argv[1]))
current, _ = state.reconcile(None, config)
for line in relay.server_config(config, current).splitlines():
    if line.startswith("PostUp = "):
        print(line.removeprefix("PostUp = ").replace("%i", "wg"))
"""

CONNECT = """
import socket, sys
try:
    with socket.create_connection((sys.argv[1], 8080), timeout=2) as conn:
        print(conn.recv(64).decode())
except OSError as e:
    print(f"blocked: {e}")
"""

SETUP_SERVER = """
import ipaddress, json, sys
from fortochka import firewall, shaping, state
from fortochka.__main__ import uplink_interface
from fortochka.settings import parse
config = parse(json.loads(sys.argv[1]))
current, _ = state.reconcile(None, config)
classes = shaping.plan(config, current)
uplink = uplink_interface()
firewall.apply(firewall.ruleset(config, uplink, {ipaddress.IPv4Address("185.0.0.1")}, classes))
shaping.apply(config, classes, uplink)
"""


class Namespaces:
    def __init__(self):
        self.pids = {}
        self.background = []

    def add(self, *names):
        for name in names:
            process = subprocess.Popen(["unshare", "-n", "sleep", "infinity"], stdout=subprocess.DEVNULL)
            self.background.append(process)
            own = os.readlink("/proc/self/ns/net")
            while os.readlink(f"/proc/{process.pid}/ns/net") == own:
                time.sleep(0.01)
            self.pids[name] = process.pid
            self.run(name, "ip", "link", "set", "lo", "up")

    def run(self, name, *command, check=True):
        return subprocess.run(
            ["nsenter", "-t", str(self.pids[name]), "-n", *command],
            check=check,
            capture_output=True,
            text=True,
        )

    def spawn(self, name, *command):
        process = subprocess.Popen(
            ["nsenter", "-t", str(self.pids[name]), "-n", *command],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.background.append(process)

    def link(self, a, a_if, b, b_if):
        self.run(a, "ip", "link", "add", a_if, "type", "veth", "peer", "name", b_if, "netns", str(self.pids[b]))
        self.run(a, "ip", "link", "set", a_if, "up")
        self.run(b, "ip", "link", "set", b_if, "up")

    def devconf(self, name, interface, *settings):
        self.run(name, sys.executable, os.path.join(HERE, "devconf.py"), interface, *settings)

    def close(self):
        for process in self.background:
            process.kill()
            process.wait()


@unittest.skipUnless(os.environ.get("NETNS_TESTS") == "1", "needs root in a disposable network namespace")
class NetworkTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        net = cls.net = Namespaces()
        cls.addClassCleanup(net.close)
        net.add("cli1", "cli2", "hub", "srv", "host", "lan", "internet", "vps")

        net.link("srv", "awg0", "hub", "a0")
        net.link("hub", "c1", "cli1", "eth0")
        net.link("hub", "c2", "cli2", "eth0")
        net.link("srv", "eth0", "host", "h0")
        net.link("host", "lan0", "lan", "eth0")
        net.link("host", "inet0", "internet", "eth0")
        net.link("srv", "relay0", "vps", "wg")
        net.link("vps", "eth0", "internet", "v0")

        for client, address in (("cli1", "10.13.13.2"), ("cli2", "10.13.13.3")):
            net.run(client, "ip", "address", "add", f"{address}/32", "dev", "eth0")
            net.run(client, "ip", "route", "add", "default", "dev", "eth0")

        net.run("hub", "ip", "address", "add", "10.13.13.254/32", "dev", "a0")
        for interface, address in (("c1", "10.13.13.2"), ("c2", "10.13.13.3")):
            net.run("hub", "ip", "route", "add", address, "dev", interface)
            net.run("hub", "ip", "rule", "add", "iif", interface, "lookup", "100")
        net.run("hub", "ip", "route", "add", "default", "via", "10.13.13.1", "dev", "a0", "onlink", "table", "100")
        for interface in ("a0", "c1", "c2"):
            net.devconf("hub", interface, "forwarding=1", "proxy_arp=1", "rp_filter=0")

        net.run("srv", "ip", "address", "add", "10.13.13.1/24", "dev", "awg0")
        net.run("srv", "ip", "address", "add", "172.30.33.5/23", "dev", "eth0")
        net.run("srv", "ip", "route", "add", "default", "via", "172.30.32.1")
        net.run("srv", "ip", "address", "add", "10.255.255.254/30", "dev", "relay0")
        for interface in ("awg0", "eth0", "relay0"):
            net.devconf("srv", interface, "forwarding=1")

        net.run("vps", "ip", "address", "add", "10.255.255.253/30", "dev", "wg")
        net.run("vps", "ip", "address", "add", "91.0.0.1/24", "dev", "eth0")
        net.run("vps", "ip", "route", "add", "default", "via", "91.0.0.2")
        net.run("vps", "ip", "route", "add", "192.168.1.0/24", "via", "10.255.255.254")
        net.run("srv", "ip", "route", "add", "91.0.0.2/32", "via", "10.255.255.253")
        for interface in ("wg", "eth0"):
            net.devconf("vps", interface, "forwarding=1")

        net.run("host", "ip", "address", "add", "172.30.32.1/23", "dev", "h0")
        net.run("host", "ip", "address", "add", "192.168.1.1/24", "dev", "lan0")
        net.run("host", "ip", "address", "add", "185.0.0.1/24", "dev", "inet0")
        net.run("host", "ip", "address", "add", "100.100.1.1/32", "dev", "lo")
        net.run("host", "ip", "route", "add", "9.9.9.9", "via", "185.0.0.2")
        net.run("host", "ip", "route", "add", "10.13.13.0/24", "via", "172.30.33.5")
        net.run("host", "ip", "route", "add", "10.255.255.252/30", "via", "172.30.33.5")
        for interface in ("h0", "lan0", "inet0"):
            net.devconf("host", interface, "forwarding=1")

        net.run("lan", "ip", "address", "add", "192.168.1.20/24", "dev", "eth0")
        net.run("lan", "ip", "route", "add", "default", "via", "192.168.1.1")

        net.run("internet", "ip", "address", "add", "185.0.0.2/24", "dev", "eth0")
        net.run("internet", "ip", "address", "add", "9.9.9.9/32", "dev", "lo")
        net.run("internet", "ip", "route", "add", "172.30.32.0/23", "via", "185.0.0.1")
        net.run("internet", "ip", "address", "add", "91.0.0.2/24", "dev", "v0")
        net.run("internet", "ip", "route", "add", "10.255.255.252/30", "via", "91.0.0.1")

        for name in ("cli1", "cli2", "srv", "host", "lan", "internet"):
            net.spawn(name, sys.executable, "-c", ECHO_SERVER)
        net.spawn("srv", sys.executable, "-c", UDP_ECHO)
        for port in IPERF_PORTS.values():
            net.spawn("internet", "iperf3", "--server", "--bind", "9.9.9.9", "--port", str(port))
        time.sleep(1)

    def configure(self, *clients, download=15, upload=5):
        options = {
            "endpoint_host": "185.0.0.1",
            "bandwidth": {"download_limit_mbps": download, "upload_limit_mbps": upload},
            "clients": list(clients),
        }
        result = self.net.run("srv", sys.executable, "-c", SETUP_SERVER, json.dumps(options), check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def send_udp(self, name, address, port):
        return self.net.run(name, sys.executable, "-c", UDP_SEND, address, str(port)).stdout.strip()

    def connect(self, name, address):
        return self.net.run(name, sys.executable, "-c", CONNECT, address).stdout.strip()

    def iperf(self, name, reverse=False):
        command = ["iperf3", "--client", "9.9.9.9", "--port", str(IPERF_PORTS[name]), "--time", "5", "--omit", "1", "--json"]
        result = self.net.run(name, *command, *(["--reverse"] if reverse else []), check=False)
        self.assertEqual(result.returncode, 0, result.stdout)
        return result

    @staticmethod
    def mbps(result):
        return json.loads(result.stdout)["end"]["sum_received"]["bits_per_second"] / 1e6

    def test_firewall_allows_only_the_internet(self):
        self.configure({"name": "alice"}, {"name": "bob"})
        self.assertEqual(self.connect("cli1", "9.9.9.9"), "172.30.33.5", "masqueraded to the add-on address")
        for address in (
            "10.13.13.1",  # the add-on, tunnel side
            "172.30.33.5",  # the add-on, Docker side
            "172.30.32.1",  # Docker gateway / Home Assistant host
            "192.168.1.20",  # home LAN
            "100.100.1.1",  # Tailscale
            "185.0.0.1",  # residential public IP (NAT loopback)
            "10.13.13.3",  # another VPN client
        ):
            with self.subTest(address=address):
                self.assertTrue(self.connect("cli1", address).startswith("blocked"))

    def test_control_without_the_firewall_everything_is_reachable(self):
        self.configure({"name": "alice"}, {"name": "bob"})
        self.net.run("srv", "nft", "delete", "table", "inet", "fortochka")
        for address in ("10.13.13.1", "172.30.33.5", "172.30.32.1", "192.168.1.20", "100.100.1.1", "185.0.0.1", "10.13.13.3"):
            with self.subTest(address=address):
                self.assertEqual(self.connect("cli1", address), "10.13.13.2")
        self.assertEqual(self.connect("host", "10.13.13.2"), "172.30.32.1")
        self.assertEqual(self.connect("vps", "10.255.255.254"), "10.255.255.253")
        self.assertEqual(self.connect("vps", "192.168.1.20"), "10.255.255.253")

    def test_nothing_outside_reaches_clients(self):
        self.configure({"name": "alice"}, {"name": "bob"})
        self.assertTrue(self.connect("host", "10.13.13.2").startswith("blocked"))
        self.assertTrue(self.connect("lan", "10.13.13.2").startswith("blocked"))

    def test_public_ip_change_moves_the_nat_loopback_block(self):
        self.configure({"name": "alice"})
        self.assertEqual(self.connect("cli1", "185.0.0.2"), "172.30.33.5")
        update = "import ipaddress; from fortochka import firewall; firewall.update_wan({ipaddress.IPv4Address('185.0.0.2')})"
        self.net.run("srv", sys.executable, "-c", update)
        self.assertTrue(self.connect("cli1", "185.0.0.2").startswith("blocked"))
        self.assertEqual(self.connect("cli1", "185.0.0.1"), "172.30.33.5")

    def test_removed_client_is_cut_off(self):
        self.configure({"name": "alice"})
        self.assertEqual(self.connect("cli1", "9.9.9.9"), "172.30.33.5")
        self.assertTrue(self.connect("cli2", "9.9.9.9").startswith("blocked"))

    def test_aggregate_limits(self):
        self.configure({"name": "alice"}, {"name": "bob"})
        self.assertAlmostEqual(self.mbps(self.iperf("cli1", reverse=True)), 15, delta=1.5)
        self.assertAlmostEqual(self.mbps(self.iperf("cli1")), 5, delta=0.5)

    def test_concurrent_clients_share_fairly_within_the_aggregate(self):
        self.configure({"name": "alice"}, {"name": "bob"})
        command = ["iperf3", "--client", "9.9.9.9", "--time", "6", "--omit", "1", "--json", "--reverse"]
        runs = [
            subprocess.Popen(
                ["nsenter", "-t", str(self.net.pids[name]), "-n", *command, "--port", str(IPERF_PORTS[name])],
                stdout=subprocess.PIPE,
                text=True,
            )
            for name in ("cli1", "cli2")
        ]
        rates = [json.loads(run.communicate()[0])["end"]["sum_received"]["bits_per_second"] / 1e6 for run in runs]
        self.assertAlmostEqual(sum(rates), 15, delta=1.5)
        for rate in rates:
            self.assertAlmostEqual(rate, 7.5, delta=2)

    def test_per_client_limits_apply_below_the_aggregate(self):
        self.configure({"name": "alice"}, {"name": "bob", "download_limit_mbps": 3, "upload_limit_mbps": 2})
        self.assertAlmostEqual(self.mbps(self.iperf("cli2", reverse=True)), 3, delta=0.4)
        self.assertAlmostEqual(self.mbps(self.iperf("cli2")), 2, delta=0.3)
        self.assertAlmostEqual(self.mbps(self.iperf("cli1", reverse=True)), 15, delta=1.5)

    def test_relay_link_carries_only_the_amneziawg_port(self):
        self.configure({"name": "alice"})
        options = {"endpoint_host": "91.0.0.1", "endpoint_port": 51821, "relay_port": 51822}
        rules = self.net.run("vps", sys.executable, "-c", RELAY_RULES, json.dumps(options)).stdout
        self.assertEqual(self.connect("srv", "91.0.0.2"), "10.255.255.254", "control: srv routes through vps unhindered")
        self.net.run("vps", "sh", "-c", rules)
        self.addCleanup(self.net.run, "vps", "sh", "-c", rules.replace(" -A ", " -D "))

        self.assertEqual(self.send_udp("internet", "91.0.0.1", 51821), "10.255.255.253", "a client reaches the listener")
        self.assertTrue(self.connect("srv", "91.0.0.2").startswith("blocked"), "the relay is not an exit for srv")
        self.assertTrue(self.connect("vps", "10.255.255.254").startswith("blocked"))
        self.assertTrue(self.connect("vps", "192.168.1.20").startswith("blocked"))

    def test_traffic_not_from_clients_is_not_shaped(self):
        self.configure({"name": "alice"})
        self.assertGreater(self.mbps(self.iperf("srv")), 100)


if __name__ == "__main__":
    unittest.main()

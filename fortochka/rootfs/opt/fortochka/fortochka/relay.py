"""Plain WireGuard link the add-on dials out to a relay server, for homes behind carrier-grade NAT.

The relay forwards UDP endpoint_port down the link to the AmneziaWG listener and masquerades it,
so replies to clients leave through the link too.
"""

from . import awg
from .settings import RELAY_LINK, Config
from .system import run

INTERFACE = "relay0"
SERVER_ADDRESS = RELAY_LINK.network_address + 1
ADDRESS = RELAY_LINK.network_address + 2
MTU = 1420
KEEPALIVE = 25


def generate_keys() -> dict[str, str]:
    private_key = awg.genkey()
    server_private_key = awg.genkey()
    return {
        "private_key": private_key,
        "public_key": awg.pubkey(private_key),
        "server_private_key": server_private_key,
        "server_public_key": awg.pubkey(server_private_key),
    }


def link_config(state: dict, endpoint: str) -> str:
    keys = state["relay"]
    return "\n".join(
        [
            "[Interface]",
            f"PrivateKey = {keys['private_key']}",
            "",
            "[Peer]",
            f"PublicKey = {keys['server_public_key']}",
            f"AllowedIPs = {SERVER_ADDRESS}/32",
            f"Endpoint = {endpoint}",
            f"PersistentKeepalive = {KEEPALIVE}",
        ]
    ) + "\n"


def server_config(config: Config, state: dict) -> str:
    """wg-quick configuration for the relay server."""
    keys = state["relay"]
    rules = [
        f"-t nat -A PREROUTING ! -i %i -p udp --dport {config.endpoint_port} -j DNAT --to-destination {ADDRESS}:{awg.LISTEN_PORT}",
        "-t nat -A POSTROUTING -o %i -j MASQUERADE",
        "-A FORWARD -i %i -m conntrack --ctstate NEW -j DROP",
    ]
    post_up = "; ".join(f"iptables {rule}" for rule in rules)
    return "\n".join(
        [
            "[Interface]",
            f"Address = {SERVER_ADDRESS}/{RELAY_LINK.prefixlen}",
            f"ListenPort = {config.relay_port}",
            f"PrivateKey = {keys['server_private_key']}",
            f"PostUp = {post_up}",
            f"PostDown = {post_up.replace(' -A ', ' -D ')}",
            "",
            "[Peer]",
            f"PublicKey = {keys['public_key']}",
            f"AllowedIPs = {ADDRESS}/32",
        ]
    ) + "\n"


def up(state: dict, endpoint: str) -> None:
    run("ip", "address", "add", f"{ADDRESS}/{RELAY_LINK.prefixlen}", "dev", INTERFACE)
    run("ip", "link", "set", INTERFACE, "mtu", str(MTU))
    awg.setconf(link_config(state, endpoint), INTERFACE)
    run("ip", "link", "set", INTERFACE, "up")


def set_endpoint(state: dict, endpoint: str) -> None:
    run("awg", "set", INTERFACE, "peer", state["relay"]["server_public_key"], "endpoint", endpoint)

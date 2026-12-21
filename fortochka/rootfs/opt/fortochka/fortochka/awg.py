import secrets

from .settings import Config
from .system import run

INTERFACE = "awg0"
LISTEN_PORT = 51820
MTU = 1280
CLIENT_KEEPALIVE = "25-35"


def genkey() -> str:
    return _awg("genkey")


def genpsk() -> str:
    return _awg("genpsk")


def pubkey(private_key: str) -> str:
    return _awg("pubkey", stdin=private_key)


def generate_obfuscation() -> dict[str, str]:
    # Mirrors AwgInstaller::generateAwgParameters in amnezia-client 5.1.1.10 (AWG 3.1 profile).
    return {
        "Jc": str(4 + secrets.randbelow(3)),
        "Jmin": "10",
        "Jmax": "50",
        "S1": "12",
        "S2": "12",
        "S3": "12",
        "S4": "12",
        "H1": "1",
        "H2": "2",
        "H3": "3",
        "H4": "4",
        "HeaderProtectionKey": genkey(),
        "RekeyAfterTime": "100-120",
        "RekeyTimeout": "3-7",
        "RejectAfterTime": "150-180",
        "KeepaliveTimeout": "5-15",
        "MaxHandshakeAttempts": "15-20",
        "RandomTrailers": "on",
        "DisableCookies": "on",
    }


def server_config(state: dict) -> str:
    lines = [
        "[Interface]",
        f"PrivateKey = {state['server']['private_key']}",
        f"ListenPort = {LISTEN_PORT}",
        *_obfuscation_lines(state),
    ]
    for client in state["clients"].values():
        lines += [
            "",
            "[Peer]",
            f"PublicKey = {client['public_key']}",
            f"PresharedKey = {client['preshared_key']}",
            f"AllowedIPs = {client['address']}/32",
        ]
    return "\n".join(lines) + "\n"


def client_config(config: Config, state: dict, name: str) -> str:
    client = state["clients"][name]
    return "\n".join(
        [
            "[Interface]",
            f"PrivateKey = {client['private_key']}",
            f"Address = {client['address']}/32",
            f"DNS = {', '.join(str(d) for d in config.dns)}",
            f"MTU = {MTU}",
            *_obfuscation_lines(state),
            "",
            "[Peer]",
            f"PublicKey = {state['server']['public_key']}",
            f"PresharedKey = {client['preshared_key']}",
            "AllowedIPs = 0.0.0.0/0, ::/0",
            f"Endpoint = {config.endpoint_host}:{config.endpoint_port}",
            f"PersistentKeepalive = {CLIENT_KEEPALIVE}",
        ]
    ) + "\n"


def setconf(text: str, interface: str = INTERFACE) -> None:
    _awg("setconf", interface, "/dev/stdin", stdin=text)


def latest_handshakes(interface: str = INTERFACE) -> dict[str, int]:
    output = _awg("show", interface, "latest-handshakes")
    return {key: int(epoch) for key, epoch in (line.split("\t") for line in output.splitlines())}


def _obfuscation_lines(state: dict) -> list[str]:
    return [f"{key} = {value}" for key, value in state["obfuscation"].items()]


def _awg(*args: str, stdin: str | None = None) -> str:
    return run("awg", *args, stdin=stdin, secret=stdin is not None)

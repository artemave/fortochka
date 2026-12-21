import ipaddress
import json
import re
from dataclasses import dataclass

NON_PUBLIC_V4 = tuple(
    ipaddress.IPv4Network(net)
    for net in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.88.99.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/3",
    )
)
PRIVATE_V4 = tuple(ipaddress.IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
RELAY_LINK = ipaddress.IPv4Network("10.255.255.252/30")

CLIENT_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
HOSTNAME = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$", re.IGNORECASE)


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Client:
    name: str
    download_mbps: int | None
    upload_mbps: int | None
    key_generation: int


@dataclass(frozen=True)
class Config:
    endpoint_host: str
    endpoint_port: int
    subnet: ipaddress.IPv4Network
    dns: tuple[ipaddress.IPv4Address, ...]
    download_mbps: int
    upload_mbps: int
    clients: tuple[Client, ...]
    relay_port: int | None = None

    @property
    def server_address(self) -> ipaddress.IPv4Address:
        return self.subnet.network_address + 1


def is_public(address: ipaddress.IPv4Address) -> bool:
    return not any(address in net for net in NON_PUBLIC_V4)


def load(path: str) -> Config:
    with open(path) as f:
        return parse(json.load(f))


def parse(options: dict) -> Config:
    errors = []

    host = str(options.get("endpoint_host") or "").strip().lower()
    if not host:
        errors.append("endpoint_host is required")
    elif _ipv4(host):
        if not is_public(_ipv4(host)):
            errors.append(f"endpoint_host {host} is not a public IPv4 address")
    elif not HOSTNAME.match(host):
        errors.append(f"endpoint_host {host!r} is not a valid hostname or IPv4 address")

    port = options.get("endpoint_port", 51820)
    if not _int_in(port, 1, 65535):
        errors.append(f"endpoint_port {port!r} must be between 1 and 65535")

    subnet = None
    try:
        subnet = ipaddress.IPv4Network(options.get("vpn_subnet", "10.13.13.0/24"))
    except ValueError as e:
        errors.append(f"vpn_subnet: {e}")
    if subnet is not None:
        if not any(subnet.subnet_of(net) for net in PRIVATE_V4):
            errors.append(f"vpn_subnet {subnet} must be inside 10.0.0.0/8, 172.16.0.0/12 or 192.168.0.0/16")
        if not 16 <= subnet.prefixlen <= 29:
            errors.append(f"vpn_subnet {subnet} prefix length must be between /16 and /29")
        if subnet.overlaps(RELAY_LINK):
            errors.append(f"vpn_subnet {subnet} overlaps {RELAY_LINK}, which the relay link uses")

    relay_port = options.get("relay_port")
    if relay_port is not None:
        if not _int_in(relay_port, 1, 65535):
            errors.append(f"relay_port {relay_port!r} must be between 1 and 65535")
        elif relay_port == port:
            errors.append(f"relay_port must differ from endpoint_port {port}")

    dns = []
    raw_dns = options.get("dns", ["1.1.1.1", "1.0.0.1"])
    if not isinstance(raw_dns, list) or not 1 <= len(raw_dns) <= 4:
        errors.append("dns must list 1 to 4 IPv4 addresses")
        raw_dns = []
    for entry in raw_dns:
        address = _ipv4(str(entry))
        if address is None:
            errors.append(f"dns entry {entry!r} is not an IPv4 address")
        elif not is_public(address):
            errors.append(f"dns entry {address} is not public; VPN clients cannot reach non-public addresses")
        else:
            dns.append(address)

    bandwidth = options.get("bandwidth") or {}
    download = bandwidth.get("download_limit_mbps", 15)
    upload = bandwidth.get("upload_limit_mbps", 5)
    for key, value in (("download_limit_mbps", download), ("upload_limit_mbps", upload)):
        if not _int_in(value, 1, 10000):
            errors.append(f"bandwidth.{key} {value!r} must be between 1 and 10000")

    clients = []
    seen = set()
    for entry in options.get("clients") or []:
        name = str(entry.get("name", ""))
        if not CLIENT_NAME.match(name):
            errors.append(
                f"client name {name!r} must be 1-32 characters of lowercase letters, digits, '-' or '_', "
                "starting with a letter or digit"
            )
            continue
        if name in seen:
            errors.append(f"client name {name!r} is used more than once")
            continue
        seen.add(name)
        client_download = entry.get("download_limit_mbps")
        client_upload = entry.get("upload_limit_mbps")
        for key, value, aggregate in (
            ("download_limit_mbps", client_download, download),
            ("upload_limit_mbps", client_upload, upload),
        ):
            cap = aggregate if _int_in(aggregate, 1, 10000) else 10000
            if value is not None and not _int_in(value, 1, cap):
                errors.append(f"client {name}: {key} {value!r} must be between 1 and the aggregate limit {cap}")
        generation = entry.get("key_generation", 0)
        if not _int_in(generation, 0, 2**31):
            errors.append(f"client {name}: key_generation {generation!r} must be a non-negative integer")
        clients.append(Client(name, client_download, client_upload, generation))

    if subnet is not None and len(clients) > subnet.num_addresses - 3:
        errors.append(f"vpn_subnet {subnet} has room for {subnet.num_addresses - 3} clients, {len(clients)} configured")

    if errors:
        raise ConfigError("; ".join(errors))

    return Config(
        endpoint_host=host,
        endpoint_port=port,
        subnet=subnet,
        dns=tuple(dns),
        download_mbps=download,
        upload_mbps=upload,
        clients=tuple(clients),
        relay_port=relay_port,
    )


def _ipv4(text: str) -> ipaddress.IPv4Address | None:
    try:
        return ipaddress.IPv4Address(text)
    except ValueError:
        return None


def _int_in(value, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high

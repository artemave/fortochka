import ipaddress

from . import relay
from .awg import INTERFACE, LISTEN_PORT
from .settings import NON_PUBLIC_V4, Config
from .shaping import ClientClass
from .system import run

TABLE = "inet fortochka"
# Every network namespace draws on the host's global conntrack table, which Home Assistant's own
# Docker NAT also needs; one client opening connections without bound could exhaust it.
MAX_CONNECTIONS_PER_CLIENT = 4096


def ruleset(config: Config, uplink: str, wan: set[ipaddress.IPv4Address], classes: list[ClientClass]) -> str:
    tunnel = f'"{INTERFACE}"'
    out = f'"{uplink}"'
    return f"""\
table {TABLE}
delete table {TABLE}
table {TABLE} {{
	set non_public {{
		type ipv4_addr
		flags interval
		elements = {{ {", ".join(str(net) for net in NON_PUBLIC_V4)} }}
	}}

	set wan {{
		type ipv4_addr
		{_elements(str(ip) for ip in sorted(wan))}
	}}

	set client_connections {{
		type ipv4_addr
		size 65535
		flags dynamic
	}}

	map download_class {{
		type ipv4_addr : classid
		{_elements(f"{c.address} : {c.download_classid}" for c in classes)}
	}}

	map upload_class {{
		type ipv4_addr : classid
		{_elements(f"{c.address} : {c.upload_classid}" for c in classes)}
	}}

	chain input {{
		type filter hook input priority filter; policy drop;
		iif "lo" accept
		iifname {tunnel} drop
		ct state established,related accept
		iifname {{ {out}, "{relay.INTERFACE}" }} udp dport {LISTEN_PORT} accept
		iifname {out} icmpv6 type {{ nd-neighbor-solicit, nd-neighbor-advert, nd-router-advert }} accept
	}}

	chain forward {{
		type filter hook forward priority filter; policy drop;
		ct state invalid drop
		iifname {tunnel} ct state new add @client_connections {{ ip saddr ct count over {MAX_CONNECTIONS_PER_CLIENT} }} reject with icmpx admin-prohibited
		iifname {tunnel} oifname {out} ip saddr {config.subnet} ip daddr != @non_public ip daddr != @wan meta priority set ip saddr map @upload_class accept
		iifname {tunnel} reject with icmpx admin-prohibited
		iifname {out} oifname {tunnel} ct state established,related meta priority set ip daddr map @download_class accept
	}}

	chain output {{
		type filter hook output priority filter; policy accept;
		oifname {tunnel} ct state new drop
	}}

	chain postrouting {{
		type nat hook postrouting priority srcnat; policy accept;
		oifname {out} ip saddr {config.subnet} masquerade
	}}
}}
"""


def apply(text: str) -> None:
    run("nft", "-f", "-", stdin=text)


def update_wan(wan: set[ipaddress.IPv4Address]) -> None:
    run("nft", "-f", "-", stdin=f"flush set {TABLE} wan\nadd element {TABLE} wan {{ {', '.join(map(str, sorted(wan)))} }}\n")


def _elements(items) -> str:
    items = list(items)
    return f"elements = {{ {', '.join(items)} }}" if items else ""

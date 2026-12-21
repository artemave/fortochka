"""Set IPv4 per-interface devconf values over rtnetlink.

The test sandbox cannot write /proc/sys, so forwarding, rp_filter and
proxy_arp are set per interface with RTM_SETLINK / IFLA_INET_CONF instead.

usage: devconf.py IFNAME KEY=VALUE...   (keys: forwarding, proxy_arp, rp_filter)
"""

import socket
import struct
import sys

RTM_SETLINK = 19
NLM_F_REQUEST, NLM_F_ACK = 1, 4
NLMSG_ERROR = 2
IFLA_AF_SPEC, IFLA_INET_CONF = 26, 1
NLA_F_NESTED = 0x8000
DEVCONF = {"forwarding": 1, "proxy_arp": 3, "rp_filter": 8}


def attr(kind, payload):
    length = 4 + len(payload)
    return struct.pack("HH", length, kind) + payload + b"\0" * (-length % 4)


def main(ifname, *settings):
    conf = b"".join(
        attr(DEVCONF[key], struct.pack("I", int(value)))
        for key, value in (s.split("=") for s in settings)
    )
    spec = attr(IFLA_AF_SPEC | NLA_F_NESTED, attr(socket.AF_INET | NLA_F_NESTED, attr(IFLA_INET_CONF | NLA_F_NESTED, conf)))
    body = struct.pack("BxHiII", socket.AF_UNSPEC, 0, socket.if_nametoindex(ifname), 0, 0) + spec
    msg = struct.pack("IHHII", 16 + len(body), RTM_SETLINK, NLM_F_REQUEST | NLM_F_ACK, 1, 0) + body
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE) as sock:
        sock.send(msg)
        reply = sock.recv(4096)
    kind, = struct.unpack_from("H", reply, 4)
    error, = struct.unpack_from("i", reply, 16)
    if kind != NLMSG_ERROR or error:
        raise OSError(-error, f"RTM_SETLINK {ifname}: {settings}")


if __name__ == "__main__":
    main(*sys.argv[1:])

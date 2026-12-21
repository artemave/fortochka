"""Minimal DNS A-record lookup against a chosen server.

The endpoint's public IP is looked up through public resolvers rather than the
system resolver, which on many homes rewrites the DDNS name to a LAN address.
"""

import ipaddress
import secrets
import socket
import struct

from .settings import is_public

TYPE_A = 1
CLASS_IN = 1


def resolve_public(
    host: str, servers: tuple[ipaddress.IPv4Address, ...], port: int = 53
) -> set[ipaddress.IPv4Address]:
    try:
        return {ipaddress.IPv4Address(host)}
    except ValueError:
        pass
    errors = []
    for server in servers:
        try:
            addresses = query_a(host, str(server), port)
        except OSError as e:
            errors.append(str(e))
            continue
        public = {address for address in addresses if is_public(address)}
        if not public:
            raise OSError(f"{host} resolves only to non-public {', '.join(map(str, sorted(addresses)))}")
        return public
    raise OSError("; ".join(errors))


def query_a(host: str, server: str, port: int = 53, timeout: float = 3) -> set[ipaddress.IPv4Address]:
    query_id = secrets.randbits(16)
    name = b"".join(bytes([len(label)]) + label.encode() for label in host.rstrip(".").split(".")) + b"\0"
    packet = struct.pack(">HHHHHH", query_id, 0x0100, 1, 0, 0, 0) + name + struct.pack(">HH", TYPE_A, CLASS_IN)

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.connect((server, port))
        sock.send(packet)
        reply = sock.recv(4096)

    reply_id, flags, questions, answers = struct.unpack_from(">HHHH", reply)
    if reply_id != query_id or not flags & 0x8000:
        raise OSError(f"unexpected DNS reply from {server}")
    if flags & 0xF:
        raise OSError(f"{server} answered {host} with DNS error code {flags & 0xF}")

    offset = 12
    for _ in range(questions):
        offset = _skip_name(reply, offset) + 4
    addresses = set()
    for _ in range(answers):
        offset = _skip_name(reply, offset)
        kind, klass, _ttl, length = struct.unpack_from(">HHIH", reply, offset)
        offset += 10
        if kind == TYPE_A and klass == CLASS_IN and length == 4:
            addresses.add(ipaddress.IPv4Address(reply[offset : offset + 4]))
        offset += length
    if not addresses:
        raise OSError(f"{server} has no A record for {host}")
    return addresses


def _skip_name(data: bytes, offset: int) -> int:
    while True:
        length = data[offset]
        if length & 0xC0 == 0xC0:
            return offset + 2
        if length == 0:
            return offset + 1
        offset += length + 1

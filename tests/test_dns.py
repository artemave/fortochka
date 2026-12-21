import ipaddress
import socket
import struct
import threading
import unittest

from fortochka.dns import query_a, resolve_public


def answer(query: bytes, records: list[tuple[int, bytes]], rcode: int = 0) -> bytes:
    """Reply to query with records given as (type, rdata), each owned by the question name (pointer 0xc00c)."""
    (query_id,) = struct.unpack_from(">H", query)
    question = query[12:]
    header = struct.pack(">HHHHHH", query_id, 0x8180 | rcode, 1, len(records), 0, 0)
    body = b"".join(struct.pack(">HHHIH", 0xC00C, kind, 1, 60, len(rdata)) + rdata for kind, rdata in records)
    return header + question + body


class Responder:
    def __init__(self, records, rcode=0):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        thread = threading.Thread(target=self.serve, args=(records, rcode), daemon=True)
        thread.start()

    def serve(self, records, rcode):
        query, peer = self.sock.recvfrom(512)
        self.sock.sendto(answer(query, records, rcode), peer)
        self.sock.close()


class QueryTest(unittest.TestCase):
    def test_collects_a_records_past_a_cname(self):
        cname = b"\x03cdn\xc0\x0c"
        responder = Responder([(5, cname), (1, bytes([185, 1, 2, 3])), (1, bytes([185, 1, 2, 4]))])
        self.assertEqual(
            query_a("vpn.example.org", "127.0.0.1", responder.port),
            {ipaddress.IPv4Address("185.1.2.3"), ipaddress.IPv4Address("185.1.2.4")},
        )

    def test_nxdomain_is_an_error(self):
        responder = Responder([], rcode=3)
        with self.assertRaisesRegex(OSError, "error code 3"):
            query_a("vpn.example.org", "127.0.0.1", responder.port)

    def test_no_a_record_is_an_error(self):
        responder = Responder([])
        with self.assertRaisesRegex(OSError, "no A record"):
            query_a("vpn.example.org", "127.0.0.1", responder.port)


class ResolvePublicTest(unittest.TestCase):
    def test_keeps_only_public_addresses(self):
        responder = Responder([(1, bytes([192, 168, 1, 10])), (1, bytes([185, 1, 2, 3]))])
        self.assertEqual(
            resolve_public("vpn.example.org", (ipaddress.IPv4Address("127.0.0.1"),), responder.port),
            {ipaddress.IPv4Address("185.1.2.3")},
        )

    def test_split_horizon_answer_is_refused(self):
        responder = Responder([(1, bytes([192, 168, 1, 10]))])
        with self.assertRaisesRegex(OSError, "only to non-public 192.168.1.10"):
            resolve_public("vpn.example.org", (ipaddress.IPv4Address("127.0.0.1"),), responder.port)

    def test_ip_literal_needs_no_lookup(self):
        self.assertEqual(resolve_public("185.1.2.3", ()), {ipaddress.IPv4Address("185.1.2.3")})


if __name__ == "__main__":
    unittest.main()

import json
from dataclasses import dataclass

from .awg import INTERFACE
from .settings import Config
from .system import run

DOWNLOAD_HANDLE = 1
UPLOAD_HANDLE = 2
FIRST_CLIENT_MINOR = 0x10
LEAF_QUANTUM = 1514


@dataclass(frozen=True)
class ClientClass:
    address: str
    minor: int
    download_rate_kbit: int
    download_ceil_kbit: int
    upload_rate_kbit: int
    upload_ceil_kbit: int

    @property
    def download_classid(self) -> str:
        return f"{DOWNLOAD_HANDLE:x}:{self.minor:x}"

    @property
    def upload_classid(self) -> str:
        return f"{UPLOAD_HANDLE:x}:{self.minor:x}"


def plan(config: Config, state: dict) -> list[ClientClass]:
    count = len(config.clients)
    classes = []
    for index, client in enumerate(config.clients):
        download_ceil = (client.download_mbps or config.download_mbps) * 1000
        upload_ceil = (client.upload_mbps or config.upload_mbps) * 1000
        classes.append(
            ClientClass(
                address=state["clients"][client.name]["address"],
                minor=FIRST_CLIENT_MINOR + index,
                download_rate_kbit=min(download_ceil, config.download_mbps * 1000 // count),
                download_ceil_kbit=download_ceil,
                upload_rate_kbit=min(upload_ceil, config.upload_mbps * 1000 // count),
                upload_ceil_kbit=upload_ceil,
            )
        )
    return classes


def apply(config: Config, classes: list[ClientClass], uplink: str) -> None:
    trees = (
        (INTERFACE, DOWNLOAD_HANDLE, config.download_mbps,
         [(c.minor, c.download_rate_kbit, c.download_ceil_kbit) for c in classes]),
        (uplink, UPLOAD_HANDLE, config.upload_mbps,
         [(c.minor, c.upload_rate_kbit, c.upload_ceil_kbit) for c in classes]),
    )
    for device, handle, total_mbps, leaves in trees:
        root = json.loads(run("tc", "-json", "qdisc", "show", "dev", device, "root"))
        if root and root[0]["handle"] == f"{handle:x}:":
            run("tc", "qdisc", "del", "dev", device, "root")
        for command in _tree(device, handle, total_mbps * 1000, leaves):
            run(*command)


def _tree(device: str, handle: int, total_kbit: int, leaves: list[tuple[int, int, int]]) -> list[list[str]]:
    # Packets are steered into leaf classes by skb->priority, which the firewall sets per client;
    # anything without a matching priority (the tunnel's own UDP packets) bypasses shaping.
    root = f"{handle:x}:"
    parent = f"{handle:x}:1"
    tree = [
        ["tc", "qdisc", "add", "dev", device, "root", "handle", root, "htb", "default", "0"],
        ["tc", "class", "add", "dev", device, "parent", root, "classid", parent,
         "htb", "rate", f"{total_kbit}kbit", "ceil", f"{total_kbit}kbit"],
    ]
    for minor, rate, ceil in leaves:
        classid = f"{handle:x}:{minor:x}"
        tree += [
            ["tc", "class", "add", "dev", device, "parent", parent, "classid", classid,
             "htb", "rate", f"{rate}kbit", "ceil", f"{ceil}kbit", "quantum", str(LEAF_QUANTUM)],
            ["tc", "qdisc", "add", "dev", device, "parent", classid, "fq_codel"],
        ]
    return tree

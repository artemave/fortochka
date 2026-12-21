import copy
import ipaddress
import json
import os

from . import awg, relay
from .settings import Config


def load(path: str) -> dict | None:
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def save(path: str, state: dict) -> None:
    tmp = f"{path}.tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(state, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    directory = os.open(os.path.dirname(path), os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def reconcile(state: dict | None, config: Config) -> tuple[dict, list[str]]:
    events = []
    if state is None:
        private_key = awg.genkey()
        state = {
            "server": {"private_key": private_key, "public_key": awg.pubkey(private_key)},
            "obfuscation": awg.generate_obfuscation(),
            "clients": {},
        }
        events.append("Generated server keys and obfuscation parameters")
    else:
        state = copy.deepcopy(state)

    if config.relay_port is not None and "relay" not in state:
        state["relay"] = relay.generate_keys()
        events.append("Generated relay link keys")

    clients = state["clients"]
    wanted = {client.name: client for client in config.clients}

    for name in sorted(set(clients) - set(wanted)):
        del clients[name]
        events.append(f"Removed client {name}; its access is revoked")

    for client in config.clients:
        existing = clients.get(client.name)
        if existing is None:
            clients[client.name] = {**_client_keys(), "address": None, "key_generation": client.key_generation}
            events.append(f"Added client {client.name}")
        elif existing["key_generation"] != client.key_generation:
            existing.update(_client_keys(), key_generation=client.key_generation)
            events.append(f"Rotated keys for client {client.name}; it must re-import its configuration")

    hosts = set(config.subnet.hosts()) - {config.server_address}
    for name, client in clients.items():
        if client["address"] is not None and ipaddress.IPv4Address(client["address"]) not in hosts:
            client["address"] = None
            events.append(f"Client {name} is outside vpn_subnet {config.subnet}; it must re-import its configuration")
    free = iter(sorted(hosts - {ipaddress.IPv4Address(c["address"]) for c in clients.values() if c["address"]}))
    for client in config.clients:
        if clients[client.name]["address"] is None:
            clients[client.name]["address"] = str(next(free))

    state["clients"] = {client.name: clients[client.name] for client in config.clients}
    return state, events


def _client_keys() -> dict[str, str]:
    private_key = awg.genkey()
    return {"private_key": private_key, "public_key": awg.pubkey(private_key), "preshared_key": awg.genpsk()}

import ipaddress
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time

from . import awg, dns, export, firewall, relay, settings, shaping, state
from .system import run

OPTIONS_PATH = "/data/options.json"
STATE_PATH = "/data/state.json"
CLIENTS_DIR = "/config/clients"
RELAY_DIR = "/config/relay"
TICK_SECONDS = 10
RESOLVE_EVERY_TICKS = 6
HANDSHAKE_ACTIVE_SECONDS = 180

log = logging.getLogger("fortochka")


def main() -> None:
    logging.basicConfig(
        format="[%(asctime)s] %(levelname)s: %(message)s", datefmt="%H:%M:%S", level=logging.INFO, stream=sys.stdout
    )
    os.umask(0o077)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        serve(settings.load(OPTIONS_PATH), stop)
    except settings.ConfigError as e:
        log.error("Invalid configuration: %s", e)
        sys.exit(1)


def serve(config: settings.Config, stop: threading.Event) -> None:
    require_forwarding()
    uplink = uplink_interface()
    for network in local_networks():
        if network.overlaps(config.subnet):
            raise settings.ConfigError(f"vpn_subnet {config.subnet} overlaps the add-on network {network}")

    current, events = state.reconcile(state.load(STATE_PATH), config)
    state.save(STATE_PATH, current)
    for event in events:
        log.info(event)

    configs = {client.name: awg.client_config(config, current, client.name) for client in config.clients}
    for name in export.export(CLIENTS_DIR, configs):
        log.info("Deleted exported configuration of %s", name)
    log.info("Client configurations exported for: %s", ", ".join(configs) or "no clients")
    export.export_relay(RELAY_DIR, relay.server_config(config, current) if config.relay_port else None)

    wan = resolve_until_known(config, stop)
    if wan is None:
        return

    classes = shaping.plan(config, current)
    firewall.apply(firewall.ruleset(config, uplink, wan, classes))
    log.info("Firewall applied")

    daemons = []
    try:
        start_daemon(awg.INTERFACE, daemons)
        run("ip", "address", "add", f"{config.server_address}/{config.subnet.prefixlen}", "dev", awg.INTERFACE)
        run("ip", "link", "set", awg.INTERFACE, "mtu", str(awg.MTU))
        shaping.apply(config, classes, uplink)
        log.info(
            "Traffic shaping applied: %d Mbps download, %d Mbps upload in total",
            config.download_mbps,
            config.upload_mbps,
        )
        awg.setconf(awg.server_config(current))
        run("ip", "link", "set", awg.INTERFACE, "up")
        log.info(
            "AmneziaWG listening on UDP %d for %s:%d",
            awg.LISTEN_PORT,
            config.endpoint_host,
            config.endpoint_port,
        )
        if config.relay_port:
            start_daemon(relay.INTERFACE, daemons)
            relay.up(current, relay_endpoint(config, wan))
            log.info("Relay link configured to %s", relay_endpoint(config, wan))
        monitor(config, current, wan, daemons, stop)
    finally:
        for daemon in daemons:
            daemon.terminate()
        for daemon in daemons:
            try:
                daemon.wait(timeout=5)
            except subprocess.TimeoutExpired:
                daemon.kill()
    log.info("Stopped")


def start_daemon(interface: str, daemons: list[subprocess.Popen]) -> None:
    # WG_PROCESS_FOREGROUND suppresses a banner recommending the AmneziaWG kernel module.
    # Its error messages can contain client IP addresses, so it logs nothing.
    daemon = subprocess.Popen(
        ["amneziawg-go", "--foreground", interface],
        env={**os.environ, "WG_PROCESS_FOREGROUND": "1", "LOG_LEVEL": "silent"},
    )
    daemons.append(daemon)
    socket = f"/var/run/amneziawg/{interface}.sock"
    deadline = time.monotonic() + 10
    while not os.path.exists(socket):
        if daemon.poll() is not None:
            raise RuntimeError(f"amneziawg-go for {interface} exited with code {daemon.returncode}")
        if time.monotonic() > deadline:
            raise RuntimeError(f"amneziawg-go did not create its control socket for {interface}")
        time.sleep(0.1)


def relay_endpoint(config: settings.Config, wan: set[ipaddress.IPv4Address]) -> str:
    return f"{min(wan)}:{config.relay_port}"


def monitor(config, current, wan, daemons, stop) -> None:
    names = {client["public_key"]: name for name, client in current["clients"].items()}
    active = set()
    relay_up = False
    tick = 0
    while not stop.wait(TICK_SECONDS):
        for daemon in daemons:
            if daemon.poll() is not None:
                raise RuntimeError(f"amneziawg-go exited with code {daemon.returncode}")

        now = time.time()
        handshakes = awg.latest_handshakes()
        connected = {names[key] for key, epoch in handshakes.items() if now - epoch < HANDSHAKE_ACTIVE_SECONDS}
        for name in sorted(connected - active):
            log.info("Client %s connected", name)
        for name in sorted(active - connected):
            log.info("Client %s disconnected", name)
        active = connected

        if config.relay_port:
            link = any(now - epoch < HANDSHAKE_ACTIVE_SECONDS for epoch in awg.latest_handshakes(relay.INTERFACE).values())
            if link != relay_up:
                log.info("Relay link is %s", "up" if link else "down")
            relay_up = link

        tick += 1
        if tick % RESOLVE_EVERY_TICKS == 0:
            try:
                resolved = dns.resolve_public(config.endpoint_host, config.dns)
            except OSError as e:
                log.warning("Cannot resolve %s, keeping the previous public IP: %s", config.endpoint_host, e)
                continue
            if resolved != wan:
                firewall.update_wan(resolved)
                log.info("Public IP of %s is now %s", config.endpoint_host, ", ".join(map(str, sorted(resolved))))
                wan = resolved
                if config.relay_port:
                    relay.set_endpoint(current, relay_endpoint(config, wan))


def require_forwarding() -> None:
    with open("/proc/sys/net/ipv4/ip_forward") as f:
        if f.read().strip() != "1":
            raise RuntimeError("IPv4 forwarding is disabled in the add-on network namespace")


def uplink_interface() -> str:
    routes = json.loads(run("ip", "-json", "-4", "route", "show", "default"))
    return routes[0]["dev"]


def local_networks() -> list[ipaddress.IPv4Network]:
    links = json.loads(run("ip", "-json", "-4", "address", "show"))
    return [
        ipaddress.IPv4Network(f"{addr['local']}/{addr['prefixlen']}", strict=False)
        for link in links
        if link["ifname"] != "lo"
        for addr in link["addr_info"]
    ]


def resolve_until_known(config: settings.Config, stop: threading.Event) -> set[ipaddress.IPv4Address] | None:
    while True:
        try:
            wan = dns.resolve_public(config.endpoint_host, config.dns)
        except OSError as e:
            log.warning("Waiting for %s to resolve to a public IP: %s", config.endpoint_host, e)
            if stop.wait(15):
                return None
            continue
        addresses = ", ".join(map(str, sorted(wan)))
        if addresses != config.endpoint_host:
            log.info("Public IP of %s is %s", config.endpoint_host, addresses)
        return wan


if __name__ == "__main__":
    main()

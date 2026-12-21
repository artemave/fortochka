# Fortochka

Fortochka turns Home Assistant into an [AmneziaWG](https://docs.amnezia.org/) VPN exit node.
Clients reach the internet through your home connection and nothing else: not your LAN,
not Home Assistant, not other containers, not Tailscale, not each other.

AmneziaWG is WireGuard with traffic obfuscation that makes it hard for DPI systems to detect
and block. Fortochka generates AmneziaWG 3.1 configurations (header protection, randomised
packet trailers and timings), the same profile the official Amnezia installer produces.

## How it works

- `amneziawg-go` (userspace, no kernel module) runs in the add-on's own Docker network
  namespace. The add-on uses `NET_ADMIN` and `/dev/net/tun` only inside that namespace;
  it does not use host networking, privileged mode or host files, and protection mode stays on.
- An nftables firewall inside the add-on drops everything by default. Clients may only open
  connections to public IPv4 addresses, which are masqueraded to the add-on's address. Non-public
  ranges (RFC 1918, CGNAT/Tailscale, link-local, loopback, multicast, documentation and benchmark
  ranges), your own public IP (NAT loopback), the add-on itself, other clients and all IPv6 are
  refused. Nothing from outside can open a connection to a client.
- `tc` HTB queues inside the add-on enforce the aggregate and per-client bandwidth limits and share
  bandwidth fairly between clients. Only client traffic is shaped; nothing outside the add-on is touched.
- Each client may keep at most 4096 connections open, so that no client can exhaust the connection
  tracking table the host shares with Home Assistant.
- The firewall and the shaping are in place before the VPN accepts any peer. If either cannot be
  set up, the add-on stops instead of running without them.

## Before you start

Clients must be able to reach the add-on from the internet. If your router has a public IPv4 address:

1. Give the Home Assistant machine a fixed LAN address (DHCP reservation).
2. Forward a public UDP port to that address. Forward to the host port shown in the add-on's
   **Network** section (default `51820`). The public port is what goes into `endpoint_port`.
3. Have a DNS name that follows your public IP, such as a DuckDNS hostname.

If the WAN address your router shows is in `100.64.0.0/10`, `10.0.0.0/8`, `172.16.0.0/12` or
`192.168.0.0/16`, your provider puts you behind carrier-grade NAT (Starlink residential plans and many
mobile providers do). No port forward can work then; use a [relay server](#relay-server-for-carrier-grade-nat).

## Installation

1. In Home Assistant open the app (add-on) store under **Settings**, open the ⋮ menu,
   choose **Repositories** and add `https://github.com/artemave/fortochka`.
2. Install **Fortochka**.
3. On the **Configuration** tab set `endpoint_host` and add your clients (see below).
4. Start the add-on and check the **Log** tab.

## Configuration

```yaml
endpoint_host: my-home.duckdns.org
endpoint_port: 51820
vpn_subnet: 10.13.13.0/24
dns:
  - 1.1.1.1
  - 1.0.0.1
bandwidth:
  download_limit_mbps: 15
  upload_limit_mbps: 5
clients:
  - name: friend
    download_limit_mbps: 15
    upload_limit_mbps: 5
```

| Option | Description |
| --- | --- |
| `endpoint_host` | Required. Public hostname (or public IPv4) clients connect to. It goes into client configurations. Fortochka also looks it up every minute through the `dns` servers, not your home resolver, to block your own public IP from clients; it waits until the name resolves to a public address. |
| `endpoint_port` | Public UDP port clients connect to, forwarded by your router or the relay server. It goes into client configurations. The add-on itself always listens on container port 51820; change the host port in the **Network** section. |
| `relay_port` | Optional. Set it only when you use a [relay server](#relay-server-for-carrier-grade-nat): the UDP port of the link to the relay at `endpoint_host`. Must differ from `endpoint_port`. |
| `vpn_subnet` | Private IPv4 subnet for tunnel addresses (/16 to /29). The server takes the first address and clients get the following ones. |
| `dns` | 1 to 4 public IPv4 DNS servers for clients. Queries go through the tunnel. |
| `bandwidth.download_limit_mbps` | Total download speed for all clients together, i.e. traffic to the clients. |
| `bandwidth.upload_limit_mbps` | Total upload speed for all clients together, i.e. traffic from the clients. |
| `clients[].name` | Lowercase letters, digits, `-` and `_`, up to 32 characters. |
| `clients[].download_limit_mbps` / `upload_limit_mbps` | Optional per-client caps, at most the aggregate limits. |
| `clients[].key_generation` | Optional, default `0`. Increase it to issue new keys to that client. |

Limits are measured on the traffic inside the tunnel. On your line, both directions also carry
AmneziaWG overhead, and client downloads use your *upload* (Fortochka sends them to the client),
so the defaults use about 20 Mbps of upload: 15 to clients plus 5 from clients to the internet.

Concurrent clients get equal shares of the aggregate limits. A client that is alone may use the
whole aggregate, up to its own cap.

## Client configurations

For every client the add-on writes, readable only by root:

```
<app config folder>/clients/<name>/fortochka.conf   # AmneziaWG configuration
<app config folder>/clients/<name>/fortochka.png    # the same as a QR code
```

The app config folder is `addon_configs/<id>_fortochka` (`app_configs` on newer installations),
reachable with the Samba share, File editor or SSH add-ons.

These files contain the client's private key. Send each one only to its owner, over an end-to-end
encrypted channel, and delete your copy of the message afterwards.

- **Adding a client** creates its files. Other clients' configurations do not change.
Options take effect when the add-on restarts.

- **Removing a client** revokes its access and deletes its files.
- **Rotating keys**: increase `key_generation` for the client. The old configuration stops working;
  send the new one.
- Changing `endpoint_host`, `endpoint_port` or `dns` rewrites the files of all clients, but
  existing configurations keep working until you send the new ones (unless the old host or
  port stops reaching you).
- Changing `vpn_subnet` so that existing addresses fall outside it gives those clients new
  addresses; they must import their new configuration.

The server key and the obfuscation parameters (including the header protection key) are shared by
all clients and never change, so a removed client's old configuration can no longer connect but
still identifies your server's traffic. If one leaks to someone hostile, uninstall and reinstall the
add-on to start over with new server secrets, and send every client a new configuration.

Keys, addresses and obfuscation parameters are stored in the add-on's `/data/state.json` and
survive restarts, updates and Home Assistant backups. Backups therefore contain the keys.

## Instructions for your friends

1. Install the free **AmneziaWG** app, version 3.1 or newer
   ([Android](https://github.com/amnezia-vpn/amneziawg-android/releases),
   [Windows](https://github.com/amnezia-vpn/amneziawg-windows-client/releases), iOS and macOS from the
   App Store), or **Amnezia VPN** 5.1 or newer. No account is needed.
2. Import `fortochka.conf` (**+ → Import from file**), or scan `fortochka.png` (**+ → Scan QR code**).
3. Turn the tunnel on.
4. Open <https://ifconfig.me>: it should show the home public IP of whoever gave you the configuration.
5. Android: in the system VPN settings, turn on **Always-on VPN** and **Block connections without VPN**
   for AmneziaWG so that no traffic leaves outside the tunnel while it reconnects.

If the tunnel stops working after a while, turn it off and on: clients look up `endpoint_host`
only when connecting, so this picks up a new home IP.

## Relay server for carrier-grade NAT

Behind carrier-grade NAT, a server with a public IPv4 address (a small VPS is enough) receives the
clients' packets and passes them to the add-on over a WireGuard link that the add-on opens from
inside your network. Clients still leave through your home connection: websites see your home IP.

```
client ── endpoint_host:endpoint_port ── relay server ══ WireGuard link (relay_port) ══ add-on ── your internet connection
```

The relay passes only AmneziaWG packets, which it cannot decrypt. It refuses to forward anything the
add-on sends, and the add-on accepts nothing from the link except AmneziaWG packets, so a compromised
relay can neither reach your network nor use your connection. The relay does see which IP addresses
connect and when, as does its hosting provider. Censors also block data-centre addresses more readily
than home ones, so check that the relay is reachable from your friends' networks before relying on it.

1. Set `endpoint_host` to the relay's public IPv4 or DNS name, `endpoint_port` to the public port for
   clients (e.g. `51821`) and `relay_port` to a second port for the link (e.g. `51822`). Restart the add-on.
2. The add-on writes the relay's WireGuard configuration to `<app config folder>/relay/fortochka.conf`.
   It contains the relay's private key; copy it to the server without keeping other copies.
3. On the server, with Docker, put that file at `/opt/fortochka-relay/wg_confs/fortochka.conf` and add
   this service to a Compose file, with the two ports you chose:

   ```yaml
   services:
     fortochka-relay:
       image: lscr.io/linuxserver/wireguard:latest
       container_name: fortochka-relay
       cap_add:
         - NET_ADMIN
       volumes:
         - /opt/fortochka-relay:/config
       ports:
         - 51821:51821/udp  # endpoint_port
         - 51822:51822/udp  # relay_port
       sysctls:
         - net.ipv4.ip_forward=1
       restart: unless-stopped
   ```

   Run `docker compose up -d fortochka-relay`. Open both UDP ports in any firewall your hosting
   provider applies in front of the server.
4. Within a minute the add-on log shows `Relay link is up`.

The add-on re-resolves `endpoint_host` every minute and follows the relay to a new address. Removing
`relay_port` deletes the exported relay configuration; the relay keys stay in the add-on's state, so
setting it again reuses the same server configuration.

## Logs

The log shows startup steps, client additions, removals and key rotations, clients connecting and
disconnecting (based on handshakes), public IP changes and the relay link going up or down. It never
shows keys, configurations,
client IP addresses or the sites clients visit.

## Troubleshooting

| Log message | Meaning |
| --- | --- |
| `Invalid configuration: …` | Fix the listed options. |
| `IPv4 forwarding is disabled in the add-on network namespace` | The host did not enable IP forwarding. Docker enables it on Home Assistant OS; on other installations enable `net.ipv4.ip_forward` on the host. |
| `Traffic shaping failed …` | The kernel lacks `sch_htb` or `sch_fq_codel`. The Raspberry Pi images of Home Assistant OS have them; the generic x86-64 and generic-aarch64 images do not, so Fortochka refuses to run there. |
| `Waiting for … to resolve to a public IP` | `endpoint_host` does not resolve through the `dns` servers, or only to private addresses. Check its spelling and your DDNS. Nothing is accepted until it resolves. |
| No `Client … connected` after the client turns the tunnel on | The client's packets do not arrive: check the port forward (or the relay), `endpoint_port`, and that the client has the latest configuration. Test from mobile data, not from your home Wi-Fi. |
| `Relay link is down`, or never `up` | The relay server does not answer on `relay_port`: check that its WireGuard service runs with the current `relay/fortochka.conf` and that the hosting provider's firewall allows the port. |

If the connection is blocked in the client's country even though everything above works, try a
different public port (forward it on the router, set `endpoint_port`, and resend the configurations).
Some networks also block DuckDNS names; then use a hostname under a less common domain.

## Checking a deployment

With a client connected over mobile data:

- <https://ifconfig.me> shows your home public IPv4.
- <https://browserleaks.com/dns> lists only resolvers of the configured `dns` servers.
- <https://test-ipv6.com> reports no IPv6 connectivity.
- Your router (e.g. `192.168.1.1`), Home Assistant (`http://homeassistant.local:8123`), Tailscale
  addresses (`100.x.y.z`), `http://<your public IP>` and other clients do not load.
- A speed test shows at most the configured limits; two clients testing at once share them.
- After removing a client and restarting, its tunnel no longer connects.

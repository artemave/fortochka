# fortochka

Home Assistant app (add-on) repository with one app, [Fortochka](fortochka/DOCS.md): a self-hosted
AmneziaWG VPN exit node that gives remote clients internet access through your home connection,
isolated from your network and rate-limited. Homes behind carrier-grade NAT (e.g. Starlink) can take
inbound connections through a small [relay server](fortochka/DOCS.md#relay-server-for-carrier-grade-nat).
The same image also runs [without Home Assistant](#running-without-home-assistant), for example on a VPS.

[![Add repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fartemave%2Ffortochka)

## Platform requirements

Fortochka needs, inside its own container network namespace:

| Requirement | Home Assistant OS 18.5 on Raspberry Pi 5 |
| --- | --- |
| `NET_ADMIN`, `/dev/net/tun` with protection mode on | Supported by Supervisor (`privileged`, `devices`) |
| IPv4 forwarding | Inherited from the host, where Docker enables it; checked at startup |
| nftables with NAT, conntrack, reject | `CONFIG_NF_TABLES`, `NFT_NAT`, `NFT_MASQ`, `NFT_CT`, `NFT_REJECT_INET` |
| `tc` HTB + fq_codel | `CONFIG_NET_SCH_HTB`, `CONFIG_NET_SCH_FQ_CODEL` (Raspberry Pi kernel config) |
| TUN | `CONFIG_TUN` |

The generic x86-64 and generic-aarch64 Home Assistant OS images build their kernels without HTB,
so on them Fortochka refuses to start rather than run without bandwidth limits. The amd64 image
works on hosts whose kernel has HTB, such as Supervised installations on Debian.

## Layout

```
fortochka/                 the app
  config.yaml              Supervisor manifest
  Dockerfile               builds pinned amneziawg-go and amneziawg-tools
  rootfs/opt/fortochka/    Python service that configures and supervises the VPN
tests/                     unit, interop and network-namespace tests
```

## Tests

CI builds the image and runs every test inside it:

```sh
docker build -t fortochka fortochka
docker build -t fortochka-test -f tests/Dockerfile --build-arg IMAGE=fortochka .
docker run --rm --privileged fortochka-test
```

- `test_interop.py` configures in-process amneziawg-go devices with the real `awg setconf` and
  checks that generated server and client configurations pass traffic, and that removed or
  rotated-out clients don't.
- `test_network.py` builds namespaces for clients, the add-on, the Docker host, the LAN, the
  internet and a relay server, applies the real firewall, shaping and relay rules, and checks
  reachability and iperf3 throughput.

Images are published to `ghcr.io/artemave/fortochka` on pushes to `main`.

## Running a local build

To run the working tree on a Home Assistant machine without the published image, copy `fortochka/`
into its `/addons` folder (`/local_apps` in the Terminal & SSH app), delete the `image:` line from the
copy's `config.yaml` so that Supervisor builds it on the device, then reload the app store and install
**Fortochka** from **Local apps**. After changing files, rebuild it with `ha apps rebuild local_fortochka`.

## Running without Home Assistant

The image runs under plain Docker on any Linux host whose kernel has TUN, nftables and HTB, which
most distribution kernels do. Clients then exit through that host's internet connection, with the
same firewall and bandwidth limits. Fortochka reads its options from `/data/options.json`, keeps its
keys in `/data` and writes client configurations to `/config/clients/<name>/`.

```yaml
services:
  fortochka:
    image: ghcr.io/artemave/fortochka:0.1.0
    container_name: fortochka
    cap_add:
      - NET_ADMIN
    devices:
      - /dev/net/tun
    sysctls:
      - net.ipv4.ip_forward=1
    volumes:
      - /opt/fortochka/data:/data
      - /opt/fortochka/config:/config
    ports:
      - 51820:51820/udp
    restart: unless-stopped
```

Create `/opt/fortochka/data/options.json` with mode 0600 before starting the container:

```json
{
  "endpoint_host": "vpn.example.com",
  "endpoint_port": 51820,
  "vpn_subnet": "10.14.14.0/24",
  "dns": ["1.1.1.1", "1.0.0.1"],
  "bandwidth": {"download_limit_mbps": 300, "upload_limit_mbps": 100},
  "clients": [{"name": "alice"}, {"name": "bob"}]
}
```

The options are those described in the [documentation](fortochka/DOCS.md), except `relay_port`,
which is only for a home behind carrier-grade NAT. `endpoint_host` is the host's public address or
a name that resolves to it, and `endpoint_port` is the host port published to the container's
51820. Omitted options take their defaults. After editing the file, run `docker restart fortochka`.

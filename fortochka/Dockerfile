FROM golang:1.26-alpine3.23@sha256:23f198931d4bd83b4f5a613bd75656257ae8bf832dcbc2db80e1050b5219ca2a AS build

# amneziawg-go v3.1.20261116, amneziawg-tools v3.1.20260812
ARG AMNEZIAWG_GO_COMMIT=08fe3d33bbb116be09a6183d02609311b8b0c9e8
ARG AMNEZIAWG_TOOLS_COMMIT=ee0f0a9aa34ff0a0da4b3433b9512781cfe02843

RUN apk add --no-cache build-base git linux-headers

WORKDIR /src
RUN git init -q amneziawg-go \
    && git -C amneziawg-go fetch -q --depth 1 https://github.com/amnezia-vpn/amneziawg-go "${AMNEZIAWG_GO_COMMIT}" \
    && git -C amneziawg-go checkout -q FETCH_HEAD \
    && cd amneziawg-go \
    && CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /out/amneziawg-go .

RUN git init -q amneziawg-tools \
    && git -C amneziawg-tools fetch -q --depth 1 https://github.com/amnezia-vpn/amneziawg-tools "${AMNEZIAWG_TOOLS_COMMIT}" \
    && git -C amneziawg-tools checkout -q FETCH_HEAD \
    && make -C amneziawg-tools/src -j"$(nproc)" \
    && install -D -m 0755 amneziawg-tools/src/wg /out/awg

FROM ghcr.io/home-assistant/base:3.23-2026.11.1@sha256:b9916671d3df931e47f2f90a219520e091b364c3a05a6d54dc5c9e1545bccf0b

RUN apk add --no-cache \
    iproute2~6.17.0 \
    iproute2-tc~6.17.0 \
    libqrencode-tools~4.1.1 \
    nftables~1.1.5 \
    python3~3.12.16

COPY --from=build /out/ /usr/local/bin/
COPY rootfs /

LABEL \
    org.opencontainers.image.title="Home Assistant App: Fortochka" \
    org.opencontainers.image.description="AmneziaWG VPN exit node" \
    org.opencontainers.image.source="https://github.com/artemave/fortochka"

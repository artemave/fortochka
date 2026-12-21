# Test image: the add-on image plus the interop harness, iperf3, and iptables for the relay server rules.
#   docker build -t fortochka fortochka
#   docker build -t fortochka-test -f tests/Dockerfile --build-arg IMAGE=fortochka .
#   docker run --rm --privileged fortochka-test
ARG IMAGE

FROM golang:1.26-alpine3.23@sha256:23f198931d4bd83b4f5a613bd75656257ae8bf832dcbc2db80e1050b5219ca2a AS interop
WORKDIR /src
COPY tests/interop/go.mod tests/interop/go.sum ./
RUN go mod download
COPY tests/interop/ ./
RUN CGO_ENABLED=0 go build -o /out/interop .

FROM ${IMAGE}
RUN apk add --no-cache iperf3~3.19.1 iptables~1.8.11
COPY --from=interop /out/interop /usr/local/bin/interop
COPY tests /tests
ENV PYTHONPATH=/opt/fortochka INTEROP_BIN=/usr/local/bin/interop NETNS_TESTS=1
ENTRYPOINT []
CMD ["sh", "-c", "ip link set lo up && python3 -m unittest discover --start-directory /tests --verbose"]

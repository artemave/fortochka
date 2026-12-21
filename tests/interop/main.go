// Command interop checks that generated AmneziaWG configurations interoperate.
//
// It runs an in-process amneziawg-go server and one device per client, each
// backed by an in-memory TUN and configured by the real `awg setconf` over its
// UAPI socket, all on loopback. A client marked ok= must exchange a packet with
// the internet side of the server in both directions; a client marked revoked=
// must not get a packet through.
//
// usage: interop SERVER_CONF ok=CLIENT_CONF... revoked=CLIENT_CONF...
package main

import (
	"bytes"
	"fmt"
	"net/netip"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/amnezia-vpn/amneziawg-go/v3/conn"
	"github.com/amnezia-vpn/amneziawg-go/v3/device"
	"github.com/amnezia-vpn/amneziawg-go/v3/ipc"
	"github.com/amnezia-vpn/amneziawg-go/v3/tun/tuntest"
)

var (
	wgQuickOnly = regexp.MustCompile(`(?m)^(Address|DNS|MTU) = .*\n`)
	endpoint    = regexp.MustCompile(`(?m)^Endpoint = .*$`)
	address     = regexp.MustCompile(`(?m)^Address = ([0-9.]+)/32$`)
	internet    = netip.MustParseAddr("9.9.9.9")
)

func main() {
	if err := run(os.Args[1], os.Args[2:]); err != nil {
		fmt.Fprintln(os.Stderr, "FAIL:", err)
		os.Exit(1)
	}
	fmt.Println("PASS")
}

func run(serverConf string, clients []string) error {
	server, err := start("srv", serverConf)
	if err != nil {
		return err
	}
	for i, arg := range clients {
		expectation, path, _ := strings.Cut(arg, "=")
		text, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		ip := netip.MustParseAddr(string(address.FindSubmatch(text)[1]))
		text = wgQuickOnly.ReplaceAll(text, nil)
		text = endpoint.ReplaceAll(text, []byte("Endpoint = 127.0.0.1:51820"))
		stripped := filepath.Join(os.TempDir(), fmt.Sprintf("interop-cli%d.conf", i))
		if err := os.WriteFile(stripped, text, 0o600); err != nil {
			return err
		}
		client, err := start(fmt.Sprintf("cli%d", i), stripped)
		if err != nil {
			return err
		}

		through := exchange(client, server, ip)
		fmt.Printf("%s (%s): traffic passes=%v\n", path, ip, through)
		if expectation == "ok" && !through {
			return fmt.Errorf("%s: expected traffic to pass", path)
		}
		if expectation == "revoked" && through {
			return fmt.Errorf("%s: revoked client got traffic through", path)
		}
	}
	return nil
}

func exchange(client, server *tuntest.ChannelTUN, ip netip.Addr) bool {
	return relay(client, server, tuntest.Ping(internet, ip)) && relay(server, client, tuntest.Ping(ip, internet))
}

func relay(from, to *tuntest.ChannelTUN, packet []byte) bool {
	timeout := time.After(10 * time.Second)
	select {
	case from.Outbound <- packet:
	case <-timeout:
		return false
	}
	for {
		select {
		case got := <-to.Inbound:
			if bytes.Equal(got, packet) {
				return true
			}
		case <-timeout:
			return false
		}
	}
}

func start(name, conf string) (*tuntest.ChannelTUN, error) {
	tunDev := tuntest.NewChannelTUN()
	dev := device.NewDevice(tunDev.TUN(), conn.NewDefaultBind(), device.NewLogger(device.LogLevelError, name+": "))
	file, err := ipc.UAPIOpen(name)
	if err != nil {
		return nil, err
	}
	listener, err := ipc.UAPIListen(name, file)
	if err != nil {
		return nil, err
	}
	go func() {
		for {
			c, err := listener.Accept()
			if err != nil {
				return
			}
			go dev.IpcHandle(c)
		}
	}()
	if out, err := exec.Command("awg", "setconf", name, conf).CombinedOutput(); err != nil {
		return nil, fmt.Errorf("awg setconf %s: %v: %s", name, err, out)
	}
	return tunDev, dev.Up()
}

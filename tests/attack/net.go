package main

import (
	"fmt"
	"math/rand/v2"
	"net"
	"os"
	"runtime"
	"sync"
	"time"

	"golang.org/x/sys/unix"
)

// Link is what happens to packets from one machine to another. The zero value is a perfect link.
type Link struct {
	Cut    bool
	Loss   float64
	Delay  time.Duration
	Jitter time.Duration // more than the gap between packets, so it also changes their order
	Rate   float64       // bytes per second
}

const longestQueue = 300 * time.Millisecond

// Switch joins the machines. Each lives in a network namespace whose only way out is a tun device, and the
// packets of all devices pass through here.
type Switch struct {
	mu    sync.Mutex
	links [][]Link
	free  [][]time.Time
	ports []*Port
}

type Port struct {
	n   int
	tun *os.File
	do  chan func()
}

func NewSwitch(n int) (*Switch, error) {
	s := &Switch{links: make([][]Link, n), free: make([][]time.Time, n)}
	for i := range n {
		s.links[i], s.free[i] = make([]Link, n), make([]time.Time, n)
		p := &Port{n: i, do: make(chan func())}
		failed := make(chan error)
		go p.live(failed)
		if err := <-failed; err != nil {
			return nil, err
		}
		s.ports = append(s.ports, p)
	}
	for _, p := range s.ports {
		go s.forward(p)
	}
	return s, nil
}

func inside(n int) string { return fmt.Sprintf("10.90.0.%d", n+1) }

// live keeps one thread in the machine's namespace for good. What Port.in runs, and what it starts, is in there too.
func (p *Port) live(failed chan error) {
	runtime.LockOSThread()
	failed <- p.open()
	for f := range p.do {
		f()
	}
}

func (p *Port) in(f func()) {
	done := make(chan struct{})
	p.do <- func() { f(); close(done) }
	<-done
}

func (p *Port) open() error {
	if err := unix.Unshare(unix.CLONE_NEWNET); err != nil {
		return fmt.Errorf("a new network namespace needs root: %w", err)
	}
	fd, err := unix.Open("/dev/net/tun", unix.O_RDWR|unix.O_CLOEXEC, 0)
	if err != nil {
		return err
	}
	r, _ := unix.NewIfreq("tun0")
	r.SetUint16(unix.IFF_TUN | unix.IFF_NO_PI)
	if err := unix.IoctlIfreq(fd, unix.TUNSETIFF, r); err != nil {
		return err
	}
	s, err := unix.Socket(unix.AF_INET, unix.SOCK_DGRAM|unix.SOCK_CLOEXEC, 0)
	if err != nil {
		return err
	}
	defer unix.Close(s)
	address := func(what uint, ip string) error {
		r, _ := unix.NewIfreq("tun0")
		r.SetInet4Addr(net.ParseIP(ip).To4())
		return unix.IoctlIfreq(s, what, r)
	}
	if err := address(unix.SIOCSIFADDR, inside(p.n)); err != nil {
		return err
	}
	if err := address(unix.SIOCSIFNETMASK, "255.255.255.0"); err != nil {
		return err
	}
	r, _ = unix.NewIfreq("tun0")
	r.SetUint32(mtu)
	if err := unix.IoctlIfreq(s, unix.SIOCSIFMTU, r); err != nil {
		return err
	}
	for _, name := range []string{"lo", "tun0"} {
		r, _ := unix.NewIfreq(name)
		r.SetUint16(unix.IFF_UP | unix.IFF_RUNNING)
		if err := unix.IoctlIfreq(s, unix.SIOCSIFFLAGS, r); err != nil {
			return err
		}
	}
	if err := unix.SetNonblock(fd, true); err != nil {
		return err
	}
	p.tun = os.NewFile(uintptr(fd), "tun")
	return nil
}

const mtu = 9000

func (s *Switch) forward(p *Port) {
	b := make([]byte, mtu+100)
	for {
		n, err := p.tun.Read(b)
		if err != nil {
			return
		}
		if n < 20 || b[0]>>4 != 4 || b[16] != 10 || b[17] != 90 || b[18] != 0 || int(b[19]) < 1 || int(b[19]) > len(s.ports) {
			continue
		}
		to := s.ports[b[19]-1]
		s.mu.Lock()
		l := s.links[p.n][to.n]
		var wait time.Duration
		if l.Rate > 0 {
			now := time.Now()
			if s.free[p.n][to.n].Before(now) {
				s.free[p.n][to.n] = now
			}
			wait = s.free[p.n][to.n].Sub(now)
			if wait > longestQueue {
				l.Cut = true
			} else {
				s.free[p.n][to.n] = s.free[p.n][to.n].Add(time.Duration(float64(n) / l.Rate * 1e9))
			}
		}
		s.mu.Unlock()
		if l.Cut || l.Loss > 0 && rand.Float64() < l.Loss {
			continue
		}
		wait += l.Delay
		if l.Jitter > 0 {
			wait += rand.N(l.Jitter)
		}
		if wait == 0 {
			to.tun.Write(b[:n])
			continue
		}
		c := append([]byte(nil), b[:n]...)
		time.AfterFunc(wait, func() { to.tun.Write(c) })
	}
}

// Set replaces all links at once.
func (s *Switch) Set(f func(from, to int) Link) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for i := range s.links {
		for j := range s.links {
			if i != j {
				s.links[i][j] = f(i, j)
			}
		}
	}
}

func (s *Switch) Heal() { s.Set(func(int, int) Link { return Link{} }) }

// Dial connects to a port on the loopback device of one machine, as a proxy on that machine would.
func (p *Port) Dial(port int) (net.Conn, error) {
	var fd int
	var err error
	p.in(func() {
		fd, err = unix.Socket(unix.AF_INET, unix.SOCK_STREAM|unix.SOCK_NONBLOCK|unix.SOCK_CLOEXEC, 0)
		if err != nil {
			return
		}
		err = unix.Connect(fd, &unix.SockaddrInet4{Port: port, Addr: [4]byte{127, 0, 0, 1}})
		if err == unix.EINPROGRESS {
			err = nil
		}
		if err != nil {
			unix.Close(fd)
		}
	})
	if err != nil {
		return nil, err
	}
	f := os.NewFile(uintptr(fd), "client")
	defer f.Close()
	return net.FileConn(f)
}

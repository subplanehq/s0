package main

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"

	"golang.org/x/sys/unix"
)

type Machine struct {
	*Port
	Name   string
	dir    string
	client *http.Client
	shift  []byte // the file that clock.so reads
	passed *atomic.Int64

	mu     sync.Mutex
	binary string
	leaves bool // it may end by itself
	cmd    *exec.Cmd
	ended  chan struct{}
	wanted bool // it should run, so an end is a crash
	serves bool
	life   int // counts how often it joined
	token  string
}

type Cluster struct {
	*Switch
	binary, shim, dir string
	root              Key
	secret            string
	disks             int
	machines          []*Machine
	first             int           // how many the cluster starts with
	passed            *atomic.Int64 // how far all clocks were moved on together
	encrypt           bool
	ahead             map[int]bool // the machines whose clocks are ahead now
	report            func(string, ...any)
	fail              func(string, ...any)
}

// Shift is how far the clock is ahead of all others.
func (m *Machine) Shift() time.Duration { return m.clock() - time.Duration(m.passed.Load()) }
func (m *Machine) SetShift(d time.Duration) {
	binary.LittleEndian.PutUint64(m.shift, uint64(d)+uint64(m.passed.Load()))
}
func (m *Machine) Now() time.Time       { return time.Now().Add(m.clock()) }
func (m *Machine) clock() time.Duration { return time.Duration(binary.LittleEndian.Uint64(m.shift)) }
func (c *Cluster) Now() time.Time       { return time.Now().Add(time.Duration(c.passed.Load())) }

func NewCluster(binary, shim, dir string, first, spare, disks int) (*Cluster, error) {
	s, err := NewSwitch(first + spare)
	if err != nil {
		return nil, err
	}
	c := &Cluster{Switch: s, binary: binary, shim: shim, dir: dir, first: first, disks: disks, ahead: map[int]bool{}, passed: &atomic.Int64{},
		root: Key{"attackroot", "attack-root-secret"}, secret: "attack-bootstrap-secret"}
	for i, p := range s.ports {
		m := &Machine{Port: p, Name: fmt.Sprintf("m%d", i+1), dir: filepath.Join(dir, fmt.Sprintf("m%d", i+1)), client: newClient(p), serves: i < first, passed: c.passed, binary: binary}
		if err := os.MkdirAll(m.dir, 0o755); err != nil {
			return nil, err
		}
		f, err := os.OpenFile(filepath.Join(m.dir, "clock"), os.O_CREATE|os.O_RDWR, 0o644)
		if err != nil {
			return nil, err
		}
		if err := f.Truncate(8); err != nil {
			return nil, err
		}
		if m.shift, err = unix.Mmap(int(f.Fd()), 0, 8, unix.PROT_READ|unix.PROT_WRITE, unix.MAP_SHARED); err != nil {
			return nil, err
		}
		f.Close()
		c.machines = append(c.machines, m)
	}
	return c, nil
}

func (c *Cluster) Members() []*Machine {
	var out []*Machine
	for _, m := range c.machines {
		m.mu.Lock()
		if m.serves {
			out = append(out, m)
		}
		m.mu.Unlock()
	}
	return out
}

func (c *Cluster) Start(m *Machine) error {
	args := []string{"server", "--listen", "127.0.0.1:9000", "--internal", inside(m.n) + ":9001", "--name", m.name(), "--gateways", "2"}
	for d := range c.disks {
		p := filepath.Join(m.dir, fmt.Sprintf("disk%d", d))
		if err := os.MkdirAll(p, 0o755); err != nil {
			return err
		}
		args = append(args, "--data", p)
	}
	if c.encrypt {
		args = append(args, "--keys", filepath.Join(c.dir, "keys"), "--encrypt-all")
	}
	if m.life > 0 {
		args = append(args, "--join", m.token)
	} else {
		var all []string
		for _, x := range c.machines[:c.first] {
			all = append(all, x.Name+"="+inside(x.n)+":9001")
		}
		args = append(args, "--bootstrap", strings.Join(all, ","))
	}
	log, err := os.OpenFile(filepath.Join(m.dir, "log"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	defer log.Close()
	fmt.Fprintf(log, "--- start %s\n", time.Now().Format("15:04:05.000"))
	cmd := exec.Command(m.binary, args...)
	cmd.Stdout, cmd.Stderr = log, log
	cmd.Env = append(os.Environ(), "MINIO_ROOT_USER="+c.root.Access, "MINIO_ROOT_PASSWORD="+c.root.Secret, "S0_BOOTSTRAP_SECRET="+c.secret,
		"LD_PRELOAD="+c.shim, "ATTACK_CLOCK="+filepath.Join(m.dir, "clock"))
	cmd.SysProcAttr = &syscall.SysProcAttr{Pdeathsig: syscall.SIGKILL}
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.wanted {
		return nil
	}
	m.in(func() { err = cmd.Start() })
	if err != nil {
		return err
	}
	ended := make(chan struct{})
	m.cmd, m.ended, m.wanted = cmd, ended, true
	go func() {
		cmd.Wait()
		m.mu.Lock()
		if m.wanted && m.cmd == cmd {
			if !m.leaves {
				c.fail("%s ended by itself: %s", m.Name, cmd.ProcessState)
			}
			m.wanted = false
		}
		m.mu.Unlock()
		close(ended)
	}()
	return nil
}

func (m *Machine) name() string {
	if m.life == 0 {
		return m.Name
	}
	return fmt.Sprintf("%s-%d", m.Name, m.life)
}

func (m *Machine) Signal(s syscall.Signal) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.cmd != nil && m.wanted {
		m.cmd.Process.Signal(s)
	}
}

func (m *Machine) Kill() {
	m.mu.Lock()
	cmd, ended := m.cmd, m.ended
	m.wanted = false
	m.mu.Unlock()
	if cmd != nil {
		cmd.Process.Kill()
		<-ended
	}
}

func (m *Machine) member() bool     { m.mu.Lock(); defer m.mu.Unlock(); return m.serves }
func (m *Machine) setMember(b bool) { m.mu.Lock(); defer m.mu.Unlock(); m.serves = b }

// gone ends a machine that has left. A fault that still wants to start it again finds that it isn't a member any more.
func (m *Machine) gone() { m.setMember(false); m.Kill() }

func (m *Machine) Running() bool {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.wanted
}

// Admin runs one operator command against one machine.
func (c *Cluster) Admin(m *Machine, wait time.Duration, name string, args map[string]string) (map[string]any, error) {
	ctx, stop := context.WithTimeout(context.Background(), wait)
	defer stop()
	if args == nil {
		args = map[string]string{}
	}
	body, _ := json.Marshal(args)
	a, err := m.Do(ctx, c.root, Call{Method: "POST", Path: "/s0/admin/v1/" + name, Head: map[string]string{"Content-Type": "application/json"}, Body: body})
	if err != nil {
		return nil, fmt.Errorf("%w %.200s", err, a.Body)
	}
	if a.Status != 200 {
		return nil, fmt.Errorf("status %d %.300s", a.Status, a.Body)
	}
	var v any
	if err := json.Unmarshal(a.Body, &v); err != nil {
		return nil, err
	}
	if o, ok := v.(map[string]any); ok {
		return o, nil
	}
	return map[string]any{"": v}, nil
}

// Ready waits until every member answers, and says how long that took.
func (c *Cluster) Ready(limit time.Duration) (time.Duration, error) {
	from := time.Now()
	for {
		var last error
		for _, m := range c.Members() {
			ctx, stop := context.WithTimeout(context.Background(), 2*time.Second)
			a, err := m.Do(ctx, c.root, Call{Method: "GET", Path: "/"})
			stop()
			if err == nil && a.Status != 200 {
				err = fmt.Errorf("status %d %s", a.Status, a.Code)
			}
			if err != nil {
				last = fmt.Errorf("%s: %w", m.Name, err)
				break
			}
		}
		if last == nil {
			return time.Since(from), nil
		}
		if time.Since(from) > limit {
			return 0, last
		}
		time.Sleep(100 * time.Millisecond)
	}
}

var bad = regexp.MustCompile(`(?i)\b(panic|trap|trapped|abort|assert)`)

func (c *Cluster) ReadLogs() {
	for _, m := range c.machines {
		b, _ := os.ReadFile(filepath.Join(m.dir, "log"))
		for _, l := range strings.Split(string(b), "\n") {
			if bad.MatchString(l) {
				c.fail("%s logged: %.300s", m.Name, l)
			}
		}
	}
}

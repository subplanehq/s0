package main

import (
	"bytes"
	"context"
	"fmt"
	"math/rand/v2"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"syscall"
	"time"
)

// A fault breaks something and returns what mends it, or nil if it couldn't.
type fault func(c *Cluster) (string, func())

func some(ms []*Machine, n int) []*Machine {
	ms = append([]*Machine{}, ms...)
	rand.Shuffle(len(ms), func(i, j int) { ms[i], ms[j] = ms[j], ms[i] })
	return ms[:min(n, len(ms))]
}

func names(ms []*Machine) string {
	var out []string
	for _, m := range ms {
		out = append(out, m.Name)
	}
	return strings.Join(out, " ")
}

// leader is the machine that leads now, or any if nobody knows.
func (c *Cluster) leader() *Machine {
	for _, m := range some(c.Members(), 9) {
		if v, err := c.Admin(m, 2*time.Second, "status", nil); err == nil {
			for _, x := range c.machines {
				if x.name() == v["leader"] {
					return x
				}
			}
		}
	}
	return some(c.Members(), 1)[0]
}

func (c *Cluster) victim() *Machine {
	if rand.IntN(2) == 0 {
		return c.leader()
	}
	return some(c.Members(), 1)[0]
}

func span(low, high time.Duration) time.Duration { return low + rand.N(high-low) }

var faults = map[string]fault{
	"split": func(c *Cluster) (string, func()) {
		ms := some(c.Members(), 99)
		side := map[int]bool{}
		for _, m := range ms[:1+rand.IntN(len(ms)-1)] {
			side[m.n] = true
		}
		c.Set(func(i, j int) Link { return Link{Cut: side[i] != side[j]} })
		return fmt.Sprintf("split off %v", keysOf(side)), c.Heal
	},
	"alone": func(c *Cluster) (string, func()) {
		m := c.victim()
		c.Set(func(i, j int) Link { return Link{Cut: i == m.n || j == m.n} })
		return "nobody reaches " + m.Name, c.Heal
	},
	"oneway": func(c *Cluster) (string, func()) {
		m, out := c.victim(), rand.IntN(2) == 0
		c.Set(func(i, j int) Link { return Link{Cut: out && i == m.n || !out && j == m.n} })
		return fmt.Sprintf("%s can only %s", m.Name, map[bool]string{true: "hear", false: "speak"}[out]), c.Heal
	},
	"ring": func(c *Cluster) (string, func()) {
		ms := some(c.Members(), 99)
		at := map[int]int{}
		for i, m := range ms {
			at[m.n] = i
		}
		c.Set(func(i, j int) Link {
			d := (at[i] - at[j] + len(ms)) % len(ms)
			if len(ms) == 3 {
				return Link{Cut: at[i]+at[j] == 1} // a line: both ends reach only the middle
			}
			return Link{Cut: d != 1 && d != len(ms)-1}
		})
		return "each reaches only its neighbours in " + names(ms), c.Heal
	},
	"flaky": func(c *Cluster) (string, func()) {
		loss := 0.01 + rand.Float64()*0.3
		one := rand.IntN(len(c.machines) + 1)
		c.Set(func(i, j int) Link {
			if one == len(c.machines) || i == one || j == one {
				return Link{Loss: loss}
			}
			return Link{}
		})
		return fmt.Sprintf("%.0f%% of packets are lost (machine %d, all if it is %d)", loss*100, one+1, len(c.machines)+1), c.Heal
	},
	"slow": func(c *Cluster) (string, func()) {
		l := Link{Delay: rand.N(400 * time.Millisecond), Jitter: rand.N(200 * time.Millisecond)}
		if rand.IntN(2) == 0 {
			l = Link{Rate: 20_000 + rand.Float64()*2e6, Delay: 5 * time.Millisecond}
		}
		m := c.victim()
		all := rand.IntN(3) == 0
		c.Set(func(i, j int) Link {
			if all || i == m.n || j == m.n {
				return l
			}
			return Link{}
		})
		return fmt.Sprintf("slow links of %s (all: %v): %v", m.Name, all, l), c.Heal
	},
	"flap": func(c *Cluster) (string, func()) {
		m := c.victim()
		ctx, stop := context.WithCancel(context.Background())
		done := make(chan struct{})
		go func() {
			defer close(done)
			for cut := true; ctx.Err() == nil; cut = !cut {
				c.Set(func(i, j int) Link { return Link{Cut: cut && (i == m.n || j == m.n)} })
				time.Sleep(span(50*time.Millisecond, 1500*time.Millisecond))
			}
		}()
		return "the links of " + m.Name + " come and go", func() { stop(); <-done; c.Heal() }
	},
	"freeze": func(c *Cluster) (string, func()) {
		ms := []*Machine{c.victim()}
		if rand.IntN(3) == 0 {
			ms = some(c.Members(), 1+rand.IntN(len(c.Members())))
		}
		for _, m := range ms {
			m.Signal(syscall.SIGSTOP)
		}
		return "frozen: " + names(ms), func() {
			for _, m := range ms {
				m.Signal(syscall.SIGCONT)
				time.Sleep(rand.N(300 * time.Millisecond))
			}
		}
	},
	"stutter": func(c *Cluster) (string, func()) {
		m := c.victim()
		ctx, stop := context.WithCancel(context.Background())
		done := make(chan struct{})
		go func() {
			defer close(done)
			for ctx.Err() == nil {
				m.Signal(syscall.SIGSTOP)
				time.Sleep(span(20*time.Millisecond, 1200*time.Millisecond))
				m.Signal(syscall.SIGCONT)
				time.Sleep(span(time.Millisecond, 400*time.Millisecond))
			}
		}()
		return m.Name + " stutters", func() { stop(); <-done; m.Signal(syscall.SIGCONT) }
	},
	"kill": func(c *Cluster) (string, func()) {
		ms := []*Machine{c.victim()}
		switch rand.IntN(5) {
		case 0:
			ms = c.Members()
		case 1:
			ms = some(c.Members(), 2)
		}
		for _, m := range ms {
			m.Kill()
		}
		return "killed: " + names(ms), func() {
			for _, m := range some(ms, 99) {
				if err := c.Start(m); err != nil {
					c.fail("start of %s: %v", m.Name, err)
				}
			}
		}
	},
	// Some fall behind, and the leader goes away at the moment they come back. Whoever leads next has to know everything.
	"behind": func(c *Cluster) (string, func()) {
		first := c.leader()
		var others []*Machine
		for _, m := range c.Members() {
			if m != first {
				others = append(others, m)
			}
		}
		late := map[int]bool{}
		for _, m := range some(others, (len(others)+1)/2) {
			late[m.n] = true
		}
		c.Set(func(i, j int) Link { return Link{Cut: late[i] || late[j]} })
		time.Sleep(span(300*time.Millisecond, 4*time.Second))
		cut := rand.IntN(2) == 0
		if cut {
			c.Set(func(i, j int) Link { return Link{Cut: i == first.n || j == first.n} })
		} else {
			first.Kill()
			c.Heal()
		}
		return fmt.Sprintf("%v were behind when the leader %s went away (cut off: %v)", keysOf(late), first.Name, cut), func() {
			c.Heal()
			if !cut {
				if err := c.Start(first); err != nil {
					c.fail("start of %s: %v", first.Name, err)
				}
			}
		}
	},
	"crashloop": func(c *Cluster) (string, func()) {
		m := c.victim()
		for range 4 {
			m.Kill()
			if err := c.Start(m); err != nil {
				c.fail("start of %s: %v", m.Name, err)
			}
			time.Sleep(rand.N(900 * time.Millisecond))
		}
		return m.Name + " was killed four times in a row", func() {}
	},
	"clock": func(c *Cluster) (string, func()) {
		said := "clocks are off:"
		for _, m := range some(c.Members(), 1+rand.IntN(len(c.Members()))) {
			d := time.Duration(rand.NormFloat64() * float64([]time.Duration{50 * time.Millisecond, 2 * time.Second, time.Minute, time.Hour, 30 * time.Hour}[rand.IntN(5)]))
			if d > 0 && !c.mayBeAhead(m) {
				d = -d
			}
			m.SetShift(d)
			said += fmt.Sprintf(" %s %v", m.Name, d.Round(time.Millisecond))
		}
		return said, func() {
			for _, m := range c.machines {
				m.SetShift(0)
			}
			clear(c.ahead)
		}
	},
	"strobe": func(c *Cluster) (string, func()) {
		m := c.victim()
		ahead := c.mayBeAhead(m)
		most := []time.Duration{200 * time.Millisecond, 10 * time.Second, 48 * time.Hour}[rand.IntN(3)]
		ctx, stop := context.WithCancel(context.Background())
		done := make(chan struct{})
		go func() {
			defer close(done)
			for ctx.Err() == nil {
				d := rand.N(2*most) - most
				if d > 0 && !ahead {
					d = -d
				}
				m.SetShift(d)
				time.Sleep(rand.N(50 * time.Millisecond))
			}
		}()
		return fmt.Sprintf("the clock of %s jumps around by up to %v", m.Name, most), func() { stop(); <-done; m.SetShift(0); delete(c.ahead, m.n) }
	},
}

// mayBeAhead says yes to one machine of three, or two of more, until all clocks are right again. Clocks of a majority
// that are ahead do end a lock early.
func (c *Cluster) mayBeAhead(m *Machine) bool {
	if !c.ahead[m.n] && len(c.ahead) >= (c.first-1)/2 {
		return false
	}
	c.ahead[m.n] = true
	return true
}

func keysOf(m map[int]bool) (out []int) {
	for k := range m {
		out = append(out, k+1)
	}
	sort.Ints(out)
	return
}

// Attack breaks things until the time is over, often two at once, and mends everything at the end.
func (c *Cluster) Attack(ctx context.Context, kinds []string, moves, single bool) {
	moving := make(chan struct{})
	go func() {
		defer close(moving)
		for moves && ctx.Err() == nil {
			c.move(ctx)
			nap(ctx, span(2*time.Second, 8*time.Second))
		}
	}()
	if len(kinds) == 0 {
		<-ctx.Done()
	}
	for ctx.Err() == nil {
		nap(ctx, span(500*time.Millisecond, 5*time.Second))
		var mend []func()
		n := 1 + rand.IntN(3)/2
		if single {
			n = 1
		}
		for range n {
			k := kinds[rand.IntN(len(kinds))]
			said, undo := faults[k](c)
			c.report("%s: %s", k, said)
			mend = append(mend, undo)
			nap(ctx, rand.N(2*time.Second))
		}
		nap(ctx, []time.Duration{span(500*time.Millisecond, 4*time.Second), span(4*time.Second, 16*time.Second)}[rand.IntN(2)])
		for i := range mend {
			mend[len(mend)-1-i]()
		}
		c.report("mended")
	}
	<-moving
}

func nap(ctx context.Context, d time.Duration) {
	select {
	case <-ctx.Done():
	case <-time.After(d):
	}
}

func (c *Cluster) rows(ctx context.Context) map[string]map[string]any {
	for ctx.Err() == nil {
		m := some(c.Members(), 1)[0]
		if v, err := c.Admin(m, 3*time.Second, "machine.list", nil); err == nil {
			out := map[string]map[string]any{}
			if rows, ok := v[""].([]any); ok {
				for _, r := range rows {
					x := r.(map[string]any)
					out[x["name"].(string)] = x
				}
				return out
			}
		}
		nap(ctx, 300*time.Millisecond)
	}
	return nil
}

func (c *Cluster) join(m *Machine, members []*Machine) bool {
	v, err := c.Admin(some(members, 1)[0], 5*time.Second, "token.create", nil)
	if err != nil {
		return false
	}
	m.life++
	m.token, _ = v["token"].(string)
	c.report("move: %s joins as %s", m.Name, m.name())
	if err := c.Start(m); err != nil {
		c.fail("start of %s: %v", m.Name, err)
	}
	return true
}

// renew gives a machine another token. A token lasts an hour, so it is over at once when the leader's clock jumps.
func (c *Cluster) renew(m *Machine, members []*Machine) {
	b, _ := os.ReadFile(filepath.Join(m.dir, "log"))
	said := string(b[max(bytes.LastIndex(b, []byte("--- start")), 0):])
	if !strings.Contains(said, "the join token is unknown") && !strings.Contains(said, "was refused: no join token is open") {
		return
	}
	v, err := c.Admin(some(members, 1)[0], 5*time.Second, "token.create", nil)
	if err != nil {
		return
	}
	m.Kill()
	m.token, _ = v["token"].(string)
	c.report("move: %s gets another token", m.name())
	if err := c.Start(m); err != nil {
		c.fail("start of %s: %v", m.Name, err)
	}
}

// swap takes all disks from a machine. It first starts with its old command, as a service would, and must serve nobody
// then. After that it joins as a new one and takes the place of the old one.
func (c *Cluster) swap(ctx context.Context) {
	m := c.victim()
	if rand.IntN(3) == 0 {
		m = c.machines[0]
	}
	if !m.member() {
		return
	}
	old := m.name()
	c.report("move: %s loses its disks", old)
	m.Kill()
	m.wipe()
	if err := c.Start(m); err != nil {
		c.fail("start of %s: %v", m.Name, err)
	}
	nap(ctx, span(0, 8*time.Second))
	m.Kill()
	m.wipe()
	var others []*Machine
	for _, x := range c.Members() {
		if x != m {
			others = append(others, x)
		}
	}
	for !c.join(m, others) {
		time.Sleep(time.Second)
	}
	var tidy time.Time // when the attack was over
	for {
		rows := c.rows(context.Background())
		err := fmt.Errorf("%s is %v", old, rows[old]["state"])
		if rows[old] != nil && rows[old]["state"] == "down" {
			_, err = c.Admin(some(others, 1)[0], 5*time.Second, "machine.replace", map[string]string{"machine": old, "with": m.name()})
		}
		if err == nil || rows[old] == nil {
			c.report("move: %s takes the place of %s", m.name(), old)
			return
		}
		if !tidy.IsZero() && time.Since(tidy) > 2*time.Minute {
			c.fail("%s can't take the place of %s: %v", m.name(), old, err)
			return
		}
		if tidy.IsZero() && ctx.Err() != nil {
			tidy = time.Now()
		}
		c.renew(m, others)
		time.Sleep(time.Second)
	}
}

// move lets a machine join, or makes one leave, while other things break.
func (c *Cluster) move(ctx context.Context) {
	if rand.IntN(3) == 0 && c.healthy() {
		c.swap(ctx)
		return
	}
	members := c.Members()
	grow := len(members) == c.first || len(members) < len(c.machines) && rand.IntN(2) == 0
	if grow {
		var m *Machine
		for _, x := range c.machines {
			if !x.member() {
				m = x
			}
		}
		if !c.join(m, members) {
			return
		}
		m.setMember(true)
		for start := time.Now(); ctx.Err() == nil || time.Since(start) < 2*time.Minute; time.Sleep(time.Second) {
			if r := c.rows(context.Background())[m.name()]; r != nil && r["state"] == "up" {
				c.report("move: %s is in", m.name())
				return
			}
			c.renew(m, members)
		}
		return
	}
	m := c.victim()
	if !m.member() {
		return
	}
	if _, err := c.Admin(some(members, 1)[0], 5*time.Second, "machine.remove", map[string]string{"machine": m.name()}); err != nil {
		c.report("move: %s was not removed: %v", m.name(), err)
	} else {
		c.report("move: %s leaves", m.name())
	}
	for ctx.Err() == nil {
		rows := c.rows(ctx)
		if rows == nil {
			return
		}
		r := rows[m.name()]
		if r != nil && r["state"] != "leaving" {
			return
		}
		if r == nil {
			// It still runs for a while and is asked like the others, to see that it doesn't answer with old data.
			nap(ctx, span(0, 5*time.Second))
			m.gone()
			c.report("move: %s is out", m.name())
			m.wipe()
			return
		}
		nap(ctx, 500*time.Millisecond)
	}
}

// leave waits until the machines that were told to leave are out.
func (c *Cluster) leave() {
	ctx, stop := context.WithTimeout(context.Background(), 2*time.Minute)
	defer stop()
	for {
		rows := c.rows(ctx)
		if rows == nil {
			c.fail("a machine that should leave is still there after two minutes")
			return
		}
		waits := false
		for _, m := range c.Members() {
			if r := rows[m.name()]; r == nil {
				c.report("move: %s is out", m.name())
				m.gone()
			} else if r["state"] == "leaving" {
				waits = true
			}
		}
		if !waits {
			return
		}
		nap(ctx, time.Second)
	}
}

func (m *Machine) wipe() {
	old, _ := filepath.Glob(filepath.Join(m.dir, "disk*"))
	for _, d := range old {
		os.RemoveAll(d)
	}
}

func (c *Cluster) healthy() bool {
	v, err := c.Admin(some(c.Members(), 1)[0], 5*time.Second, "status", nil)
	return err == nil && v["health"] == "ok"
}

package main

import (
	"context"
	"fmt"
	"math/rand/v2"
	"sync"
	"syscall"
	"time"
)

// Upgrade moves the cluster from the program `old` to the new one and back, machine by machine, and once more to the new
// one. Then a day passes, so the new formats go on, and everything has to start from them. The clients work all the time.
func (w *Work) Upgrade(ctx context.Context, old string) {
	w.fill(ctx)
	// Without much to write, a checkpoint waits for a minute.
	nap(ctx, 65*time.Second)
	for i, to := range []string{w.binary, old, w.binary} {
		for _, m := range some(w.Members(), 99) {
			if !w.replace(m, to, i == 2) {
				return
			}
			w.fill(ctx)
		}
		w.report("upgrade: all run %s, level %v", to, w.upgraded()["level"])
	}
	for end := time.Now().Add(30 * time.Second); ; nap(ctx, 200*time.Millisecond) {
		if at, _ := w.upgraded()["new_formats_at_ms"].(float64); at > 0 {
			break
		}
		if time.Now().After(end) {
			w.fail("no deadline for the new formats: %v", w.upgraded())
			return
		}
	}
	from := w.upgraded()["level"]
	w.pass(25 * time.Hour)
	for end := time.Now().Add(30 * time.Second); w.upgraded()["level"] == from; nap(ctx, 200*time.Millisecond) {
		if time.Now().After(end) {
			w.fail("a day later the level is still %v: %v", from, w.upgraded())
			return
		}
	}
	w.report("upgrade: a day later the level went from %v to %v", from, w.upgraded()["level"])
	w.fill(ctx)
	w.fill(ctx)
	for _, m := range some(w.Members(), 99) {
		if !w.replace(m, w.binary, false) {
			return
		}
		w.fill(ctx)
	}
	for _, m := range w.Members() {
		m.Kill()
	}
	for _, m := range w.Members() {
		if err := w.Start(m); err != nil {
			w.fail("start of %s: %v", m.Name, err)
		}
	}
	if _, err := w.Ready(time.Minute); err != nil {
		w.fail("the cluster does not start from the new formats: %v", err)
		return
	}
	w.report("upgrade: all were killed and are back")
	w.fill(ctx)

	m := w.Members()[0]
	m.Kill()
	m.binary, m.leaves = old, true
	if err := w.Start(m); err != nil {
		w.fail("start of %s: %v", m.Name, err)
		return
	}
	select {
	case <-m.ended:
		if s, ok := m.cmd.ProcessState.Sys().(syscall.WaitStatus); !ok || s.ExitStatus() != 2 {
			w.fail("the old program ended on new formats with %v instead of status 2", m.cmd.ProcessState)
		}
	case <-time.After(20 * time.Second):
		w.fail("the old program runs on new formats")
		m.Kill()
	}
	m.binary, m.leaves = w.binary, false
	if err := w.Start(m); err != nil {
		w.fail("start of %s: %v", m.Name, err)
	}
	w.report("upgrade: the old program refused to start on %s", m.Name)
}

// replace stops one machine as an operator does, starts it with another program and waits until the cluster is fine.
func (w *Work) replace(m *Machine, to string, force bool) bool {
	from := time.Now()
	m.leaves = true
	asked := !force && rand.IntN(2) == 0
	if force {
		m.Kill()
	} else {
		if asked {
			if _, err := w.Admin(some(w.Members(), 1)[0], 5*time.Second, "machine.stop", map[string]string{"machine": m.name()}); err != nil {
				w.report("upgrade: machine stop %s: %v", m.Name, err)
			}
			time.Sleep(rand.N(2 * time.Second))
		}
		if !m.Stop(30 * time.Second) {
			w.fail("%s did not stop within 30 s", m.Name)
			m.Kill()
		}
	}
	stopped := time.Since(from)
	if asked {
		time.Sleep(4 * time.Second) // back within 3 s, it would count as stopping for a minute
	}
	m.binary, m.leaves = to, false
	if err := w.Start(m); err != nil {
		w.fail("start of %s: %v", m.Name, err)
		return false
	}
	if _, err := w.Ready(time.Minute); err != nil {
		w.fail("%s does not come back with %s: %v", m.Name, to, err)
		return false
	}
	for !w.healthy() {
		if time.Since(from) > 2*time.Minute {
			v, err := w.Admin(m, 5*time.Second, "status", nil)
			w.fail("not healthy two minutes after %s got %s: %v %v", m.Name, to, v, err)
			return false
		}
		time.Sleep(200 * time.Millisecond)
	}
	w.report("upgrade: %s runs %s, stopped in %v (killed: %v), healthy after %v", m.Name, to, stopped.Round(time.Millisecond), force, time.Since(from).Round(time.Millisecond))
	return true
}

func (m *Machine) Stop(limit time.Duration) bool {
	m.mu.Lock()
	cmd, ended := m.cmd, m.ended
	m.wanted = false
	m.mu.Unlock()
	cmd.Process.Signal(syscall.SIGTERM)
	select {
	case <-ended:
		return true
	case <-time.After(limit):
		return false
	}
}

func (c *Cluster) upgraded() map[string]any {
	v, _ := c.Admin(some(c.Members(), 1)[0], 5*time.Second, "upgrade.status", nil)
	return v
}

// pass moves all clocks on together.
func (c *Cluster) pass(d time.Duration) {
	c.passed.Add(int64(d))
	for _, m := range c.machines {
		m.SetShift(0)
	}
}

// fill writes enough small objects for at least one checkpoint.
func (w *Work) fill(ctx context.Context) {
	var all sync.WaitGroup
	n := w.next.Add(1)
	for who := range 12 {
		all.Add(1)
		go func() {
			defer all.Done()
			for i := 0; i < 130 && ctx.Err() == nil; i++ {
				w.put(w.machine(), plain, fmt.Sprintf("fill/%d/%d/%d", n, who, i), Any, "", 14_000)
			}
		}()
	}
	all.Wait()
}

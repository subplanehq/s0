// Attacks a real s0 cluster from outside, as Jepsen does, and checks every answer that its clients got. Needs root.
//
//	go run . -binary PATH [-machines 3] [-time 60s] [-moves] [-faults kill,split]
//	go run . -binary PATH -from OLDER -faults none      upgrades machine by machine
//	go run . -check FOLDER      checks the history of an earlier run again
//
// All machines are processes on this computer, each in a network namespace of its own. So it can't show what real
// networks, disks and power cuts do: a killed process loses nothing that it has written, even if it never synced it.
package main

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"
)

func main() {
	binary := flag.String("binary", "", "the s0 program")
	out := flag.String("out", "", "folder for the data, logs and history (default: a new one in /tmp)")
	machines := flag.Int("machines", 3, "machines at the start")
	disks := flag.Int("disks", 1, "disks in each")
	moves := flag.Bool("moves", false, "machines also join and leave")
	long := flag.Duration("time", time.Minute, "how long to attack")
	encrypt := flag.Bool("encrypt", false, "encrypt all objects")
	kinds := flag.String("faults", "", "only these, or none (default: all)")
	clients := flag.Int("clients", 8, "clients that overwrite the same few keys")
	single := flag.Bool("single", false, "never two faults at once")
	from := flag.String("from", "", "an older s0 program: upgrade from it, back, and up again, instead of -time")
	check := flag.String("check", "", "only check the history in this folder")
	keep := flag.Bool("keep", false, "keep the data of a run without findings")
	flag.Parse()

	if *check != "" {
		b, err := os.ReadFile(filepath.Join(*check, "history.json"))
		if err != nil {
			fatal(err)
		}
		var h History
		if err := json.Unmarshal(b, &h); err != nil {
			fatal(err)
		}
		os.Exit(judge(h, nil))
	}
	var chosen []string
	for k := range faults {
		if *kinds == "" || strings.Contains(","+*kinds+",", ","+k+",") {
			chosen = append(chosen, k)
		}
	}
	sort.Strings(chosen)
	if *kinds != "" && *kinds != "none" && len(chosen) != strings.Count(*kinds, ",")+1 {
		fatal(fmt.Errorf("unknown fault in %s", *kinds))
	}
	if *out == "" {
		d, err := os.MkdirTemp("", "attack-")
		if err != nil {
			fatal(err)
		}
		*out = d
	}
	dir, _ := filepath.Abs(*out)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		fatal(err)
	}
	path, err := filepath.Abs(*binary)
	if err != nil || *binary == "" {
		fatal(fmt.Errorf("-binary is missing"))
	}
	shim := filepath.Join(dir, "clock.so")
	if err := os.WriteFile(filepath.Join(dir, "clock.c"), clockSource, 0o644); err != nil {
		fatal(err)
	}
	if b, err := exec.Command("cc", "-shared", "-fPIC", "-O2", "-o", shim, filepath.Join(dir, "clock.c")).CombinedOutput(); err != nil {
		fatal(fmt.Errorf("%w %s", err, b))
	}
	spare := 0
	if *moves {
		spare = 2
	}
	c, err := NewCluster(path, shim, dir, *machines, spare, *disks)
	if err != nil {
		fatal(err)
	}
	c.encrypt = *encrypt
	if err := os.WriteFile(filepath.Join(dir, "keys"), []byte("s0-keys 1\ns0 1 raw "+base64.StdEncoding.EncodeToString(content(1, 32))+"\n"), 0o600); err != nil {
		fatal(err)
	}
	w := &Work{Cluster: c, began: time.Now(), limit: 4 * time.Second}
	var mu sync.Mutex
	var found []string
	c.report = func(f string, a ...any) {
		fmt.Printf("%8.3f %s\n", time.Since(w.began).Seconds(), fmt.Sprintf(f, a...))
	}
	c.fail = func(f string, a ...any) {
		mu.Lock()
		defer mu.Unlock()
		s := fmt.Sprintf(f, a...)
		found = append(found, s)
		if len(found) < 30 {
			c.report("WRONG: %s", s)
		}
	}
	if *from != "" {
		*long = 15 * time.Minute
		for _, m := range c.machines {
			if m.binary, err = filepath.Abs(*from); err != nil {
				fatal(err)
			}
		}
	}
	for _, m := range c.machines[:c.first] {
		if err := c.Start(m); err != nil {
			fatal(err)
		}
	}
	took, err := c.Ready(time.Minute)
	if err != nil {
		fatal(fmt.Errorf("the cluster did not start: %w. See %s", err, dir))
	}
	c.report("ready after %v, data in %s", took.Round(time.Millisecond), dir)
	if err := w.Prepare(); err != nil {
		fatal(err)
	}

	ctx, stop := context.WithTimeout(context.Background(), *long)
	defer stop()
	ended := make(chan struct{})
	go func() { w.Run(ctx, *clients); close(ended) }()
	if *from != "" {
		go func() { w.Upgrade(ctx, w.machines[0].binary); stop() }()
	}
	c.Attack(ctx, chosen, *moves, *single)
	<-ended
	c.report("attack over after %d requests, %d locks ended", w.count.Load(), w.unlocked.Load())
	if took, err = c.Ready(90 * time.Second); err != nil {
		c.fail("the cluster doesn't recover: %v", err)
	} else {
		c.report("all answer again after %v", took.Round(time.Millisecond))
		if *moves {
			c.leave()
		}
		w.Finish()
		c.settle()
	}
	for _, m := range c.machines {
		m.Kill()
	}
	c.ReadLogs()
	c.pauses(w.h)
	b, _ := json.Marshal(w.h)
	os.WriteFile(filepath.Join(dir, "history.json"), b, 0o644)
	status := judge(w.h, found)
	if status == 0 && !*keep {
		os.RemoveAll(dir)
	} else {
		fmt.Println("kept", dir)
	}
	os.Exit(status)
}

// settle waits until the cluster calls itself healthy, now that nothing is broken any more.
func (c *Cluster) settle() {
	from := time.Now()
	var v map[string]any
	var err error
	for time.Since(from) < 90*time.Second {
		v, err = c.Admin(some(c.Members(), 1)[0], 5*time.Second, "status", nil)
		if err == nil && v["health"] == "ok" {
			c.report("healthy after %v", time.Since(from).Round(time.Millisecond))
			return
		}
		time.Sleep(500 * time.Millisecond)
	}
	c.fail("not healthy again: %v %v", v, err)
}

func judge(h History, found []string) int {
	n := map[string]int{}
	for _, o := range h.Ops {
		n[o.Do+" "+o.Out]++
	}
	fmt.Println(n, "pages", len(h.Pages))
	from := time.Now()
	wrong, unsure := Check(h)
	for _, s := range wrong {
		fmt.Println("WRONG:", s)
	}
	for _, s := range unsure {
		fmt.Println("UNDECIDED:", s)
	}
	fmt.Printf("%d requests checked in %v: %d wrong, %d undecided, %d seen during the run\n", len(h.Ops), time.Since(from).Round(time.Millisecond), len(wrong), len(unsure), len(found))
	if len(wrong)+len(found) > 0 {
		return 1
	}
	if len(unsure) > 0 {
		return 2
	}
	return 0
}

func fatal(err error) {
	fmt.Fprintln(os.Stderr, "attack:", err)
	os.Exit(3)
}

// pauses reports the longest stretches in which no machine that was probed confirmed a write.
func (c *Cluster) pauses(h History) {
	var ends []int64
	for _, o := range h.Ops {
		if o.Do == "put" && o.Out == Ok && strings.HasPrefix(o.Key, "probe/") {
			ends = append(ends, o.End)
		}
	}
	slices.Sort(ends)
	type gap struct{ from, long int64 }
	var gaps []gap
	for i := 1; i < len(ends); i++ {
		gaps = append(gaps, gap{ends[i-1], ends[i] - ends[i-1]})
	}
	slices.SortFunc(gaps, func(a, b gap) int { return int(b.long - a.long) })
	said := "longest pauses of all writes:"
	for _, g := range gaps[:min(5, len(gaps))] {
		said += fmt.Sprintf(" %.1f s at %.1f,", float64(g.long)/1e9, float64(g.from)/1e9)
	}
	c.report("%s", strings.TrimSuffix(said, ","))
}

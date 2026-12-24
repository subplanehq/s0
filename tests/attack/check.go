package main

import (
	"fmt"
	"math"
	"sort"
	"time"

	"github.com/anishathalye/porcupine"
)

// Op is one request and what came of it, as the client saw it. A value is a number that stands for a body; 0 is no object.
type Op struct {
	Do      string `json:"do"`
	On      string `json:"on"` // the machine
	Bucket  string `json:"bucket,omitempty"`
	Key     string `json:"key,omitempty"`
	Val     int64  `json:"val,omitempty"` // written, or seen by a read
	If      int64  `json:"if"`            // the condition: Any, 0 for "no object there", or a value
	Out     string `json:"out"`
	Version string `json:"version,omitempty"`
	Start   int64  `json:"start"`
	End     int64  `json:"end"`
	Why     string `json:"why,omitempty"`
	tag     string
	skewed  bool
}

const (
	Any = -1

	Ok      = "ok"
	Missing = "missing" // no such object, bucket
	Refused = "refused" // the condition did not hold
	Unknown = "unknown" // no answer or 5xx: it may happen at any time after its start, or never
	Void    = "void"    // refused before it could do anything, and says nothing about the state
)

// Page is one page of a listing.
type Page struct {
	On     string   `json:"on"`
	Bucket string   `json:"bucket"`
	Prefix string   `json:"prefix"`
	After  string   `json:"after"`
	More   bool     `json:"more"`
	Keys   []string `json:"keys"`
	Vals   []int64  `json:"vals"`
	Start  int64    `json:"start"`
	End    int64    `json:"end"`
	why    string
}

// Version is one row of the final listing of versions, newest first within a key.
type Version struct {
	Key, ID string
	Val     int64
	Latest  bool
}

type History struct {
	Ops      []Op
	Pages    []Page
	Versions map[string][]Version // by bucket
}

func object(v int64, o Op) (bool, int64) {
	holds := o.If == Any || o.If == v
	switch o.Do {
	case "put", "delete":
		to := o.Val
		if o.Do == "delete" {
			to = 0
		}
		switch o.Out {
		case Ok:
			return holds, to
		case Refused:
			return !holds, v
		case Missing:
			return v == 0 && !holds, v
		}
		if holds {
			return true, to
		}
		return true, v
	case "get":
		if o.Out == Missing {
			return v == 0, v
		}
		return v == o.Val, v
	case "differs":
		return v != o.Val, v
	}
	panic(o.Do)
}

const (
	exists = 1 << iota
	versioned
	full
)

func bucket(v int64, o Op) (bool, int64) {
	there := v&exists != 0
	if o.Out == Missing {
		return !there, v
	}
	known := o.Out != Unknown
	switch o.Do {
	case "make bucket":
		if o.Out == Refused {
			return there, v
		}
		if there { // again is fine for the owner, as in us-east-1
			return true, v
		}
		return true, exists
	case "drop bucket":
		if o.Out == Refused {
			return v&full != 0, v
		}
		if !there || v&full != 0 {
			return !known, v
		}
		return true, 0
	case "see bucket":
		return there, v
	case "see versioning":
		return there && (v&versioned != 0) == (o.Val == 1), v
	case "set versioning":
		if !there {
			return !known, v
		}
		return true, v | versioned
	case "put in bucket": // "null" also comes if the bucket was versioned, and was dropped and made again meanwhile
		if !there {
			return !known, v
		}
		return !known || (v&versioned != 0) == (o.Version != "" && o.Version != "null"), v | full
	}
	panic(o.Do)
}

// user is a user with or without a policy that allows reading.
func user(v int64, o Op) (bool, int64) {
	switch o.Do {
	case "allow":
		return true, 1
	case "forbid":
		return true, 0
	case "try":
		return (o.Out == Ok) == (v == 1), v
	}
	panic(o.Do)
}

func kindOf(do string) (string, func(int64, Op) (bool, int64)) {
	switch do {
	case "put", "delete", "get", "differs":
		return "object", object
	case "allow", "forbid", "try":
		return "user", user
	}
	return "bucket", bucket
}

func linear(ops []Op, step func(int64, Op) (bool, int64), limit time.Duration) porcupine.CheckResult {
	calls := make([]porcupine.Operation, len(ops))
	for i, o := range ops {
		end := o.End
		if o.Out == Unknown {
			end = math.MaxInt64
		}
		calls[i] = porcupine.Operation{ClientId: i, Input: o, Call: o.Start, Return: end}
	}
	return porcupine.CheckOperationsTimeout(porcupine.Model{
		Init: func() any { return int64(0) },
		Step: func(s, in, _ any) (bool, any) {
			ok, next := step(s.(int64), in.(Op))
			return ok, next
		},
	}, calls, limit)
}

// decide first leaves out requests without an answer: all of them, then only the writes whose value nobody saw. An
// order that works without them works with them too, because they may come after everything else. Each of them doubles
// the search.
func decide(ops []Op, step func(int64, Op) (bool, int64), limit time.Duration) porcupine.CheckResult {
	seen := map[int64]bool{}
	for _, o := range ops {
		if o.Do == "get" {
			seen[o.Val] = true
		}
		seen[o.If] = true
	}
	without := func(drop func(Op) bool) porcupine.CheckResult {
		var few []Op
		for _, o := range ops {
			if o.Out != Unknown || !drop(o) {
				few = append(few, o)
			}
		}
		return linear(few, step, limit)
	}
	if without(func(Op) bool { return true }) == porcupine.Ok || without(func(o Op) bool { return o.Do == "put" && !seen[o.Val] }) == porcupine.Ok {
		return porcupine.Ok
	}
	return linear(ops, step, limit)
}

// core leaves out answers that aren't needed to see the mistake, but keeps all changes. Then it cuts what is far from it.
func core(ops []Op, step func(int64, Op) (bool, int64)) []Op {
	sort.Slice(ops, func(i, j int) bool { return ops[i].Start < ops[j].Start })
	changes := func(o Op) bool {
		return o.Do != "get" && o.Do != "differs" && o.Do != "try" && (o.Out == Ok || o.Out == Unknown) && o.Do[:3] != "see"
	}
	stop := time.Now().Add(20 * time.Second)
	for size := len(ops) / 2; size > 0; size /= 2 {
		for i := 0; i < len(ops) && time.Now().Before(stop); {
			rest := append([]Op{}, ops[:i]...)
			for _, o := range ops[i:min(i+size, len(ops))] {
				if changes(o) {
					rest = append(rest, o)
				}
			}
			kept := len(rest)
			rest = append(rest, ops[min(i+size, len(ops)):]...)
			if len(rest) < len(ops) && decide(rest, step, 2*time.Second) == porcupine.Illegal {
				ops, i = rest, kept
			} else {
				i += size
			}
		}
	}
	var out []Op
	for i, o := range ops {
		for j := max(0, i-6); j < min(len(ops), i+4); j++ {
			if !changes(ops[j]) {
				out = append(out, o)
				break
			}
		}
	}
	if len(out) == 0 {
		return ops
	}
	return out
}

func text(o Op) string {
	end := "never answered"
	if o.Out != Unknown {
		end = fmt.Sprintf("%.6f", float64(o.End)/1e9)
	}
	s := fmt.Sprintf("  %.6f - %s on %s: %s %s/%s", float64(o.Start)/1e9, end, o.On, o.Do, o.Bucket, o.Key)
	if o.Val != 0 {
		s += fmt.Sprintf(" value %d", o.Val)
	}
	if o.If != Any {
		s += fmt.Sprintf(" if it is %d", o.If)
	}
	return s + " -> " + o.Out + " " + o.Version + " " + o.Why
}

// Check returns what is wrong with a history, or nothing. It never guesses: what it can't decide is in the second list.
func Check(h History) (wrong, unsure []string) {
	type subject struct{ kind, bucket, key string }
	parts := map[subject][]Op{}
	add := func(o Op) {
		if o.Out == Void || o.Out == Unknown && (o.Do == "get" || o.Do == "differs" || o.Do == "try" || o.Do == "see bucket" || o.Do == "see versioning") {
			return
		}
		kind, _ := kindOf(o.Do)
		s := subject{kind, o.Bucket, o.Key}
		if kind == "bucket" {
			s.key = ""
		}
		parts[s] = append(parts[s], o)
	}
	keys := map[string]map[string]bool{}
	for _, o := range h.Ops {
		add(o)
		if kind, _ := kindOf(o.Do); kind == "object" {
			if keys[o.Bucket] == nil {
				keys[o.Bucket] = map[string]bool{}
			}
			keys[o.Bucket][o.Key] = true
		}
	}
	sorted := map[string][]string{}
	for b, ks := range keys {
		for k := range ks {
			sorted[b] = append(sorted[b], k)
		}
		sort.Strings(sorted[b])
	}
	for _, p := range h.Pages {
		wrong = append(wrong, checkPage(p, keys[p.Bucket])...)
		for _, o := range reads(p, sorted[p.Bucket]) {
			add(o)
		}
	}
	for s, ops := range parts {
		_, step := kindOf(ops[0].Do)
		switch decide(ops, step, 20*time.Second) {
		case porcupine.Illegal:
			t := fmt.Sprintf("no order explains what clients saw of %s %s/%s. The answers that show it, and the changes around them:\n", s.kind, s.bucket, s.key)
			for _, o := range core(ops, step) {
				t += text(o) + "\n"
			}
			wrong = append(wrong, t)
		case porcupine.Unknown:
			unsure = append(unsure, fmt.Sprintf("%s %s/%s with %d requests is too hard to decide", s.kind, s.bucket, s.key, len(ops)))
		}
	}
	wrong = append(wrong, checkSnapshots(h)...)
	for b, vs := range h.Versions {
		wrong = append(wrong, checkVersions(b, vs, h.Ops)...)
	}
	sort.Strings(wrong)
	return wrong, unsure
}

func within(p Page, k string) bool {
	if len(k) < len(p.Prefix) || k[:len(p.Prefix)] != p.Prefix || k <= p.After {
		return false
	}
	return !p.More || len(p.Keys) > 0 && k <= p.Keys[len(p.Keys)-1]
}

func checkPage(p Page, known map[string]bool) (wrong []string) {
	last := p.After
	for _, k := range p.Keys {
		if k <= last || !within(p, k) {
			wrong = append(wrong, fmt.Sprintf("a page of %s after %q has %q out of order", p.Bucket, p.After, k))
		}
		if !known[k] {
			wrong = append(wrong, fmt.Sprintf("a page of %s has %q, which nobody ever wrote", p.Bucket, k))
		}
		last = k
	}
	if p.More && len(p.Keys) == 0 {
		wrong = append(wrong, fmt.Sprintf("a page of %s after %q is empty and says that there is more", p.Bucket, p.After))
	}
	return
}

// reads turns a page into what it says about each key.
func reads(p Page, keys []string) (out []Op) {
	there := map[string]int64{}
	for i, k := range p.Keys {
		there[k] = p.Vals[i]
	}
	for i := sort.SearchStrings(keys, max(p.After, p.Prefix)); i < len(keys); i++ {
		k := keys[i]
		if k > p.Prefix+"\xff" {
			break
		}
		if !within(p, k) {
			continue
		}
		o := Op{Do: "get", On: p.On, Bucket: p.Bucket, Key: k, If: Any, Out: Missing, Start: p.Start, End: p.End, Why: "in a listing"}
		if v, ok := there[k]; ok {
			o.Out, o.Val = Ok, v
		}
		out = append(out, o)
	}
	return
}

// checkSnapshots looks across keys: a page that has a key must have all that were confirmed before that one was begun.
func checkSnapshots(h History) (wrong []string) {
	type life struct{ start, end, gone int64 }
	lives := map[string]life{}
	for _, o := range h.Ops {
		k := o.Bucket + "/" + o.Key
		l, ok := lives[k]
		if !ok {
			l = life{0, math.MaxInt64, math.MaxInt64}
		}
		if o.Do == "put" && o.Out != Refused && o.Out != Void && o.Out != Missing {
			if l.start == 0 || o.Start < l.start {
				l.start = o.Start
			}
			if o.Out == Ok {
				l.end = min(l.end, o.End)
			}
		}
		if o.Do == "delete" && o.Out != Refused && o.Out != Void {
			l.gone = min(l.gone, o.Start)
		}
		lives[k] = l
	}
	byBucket := map[string][]string{}
	for k := range lives {
		for _, o := range []string{plain, version} {
			if len(k) > len(o) && k[:len(o)+1] == o+"/" {
				byBucket[o] = append(byBucket[o], k[len(o)+1:])
			}
		}
	}
	for _, p := range h.Pages {
		there := map[string]bool{}
		var newest int64
		var why string
		for _, k := range p.Keys {
			there[k] = true
			if l := lives[p.Bucket+"/"+k]; l.start > newest {
				newest, why = l.start, k
			}
		}
		for _, k := range byBucket[p.Bucket] {
			l := lives[p.Bucket+"/"+k]
			if !there[k] && l.end < newest && l.gone > p.End && within(p, k) {
				wrong = append(wrong, fmt.Sprintf("a page of %s on %s at %.6f has %s but not %s, which was confirmed before %s was begun", p.Bucket, p.On, float64(p.Start)/1e9, why, k, why))
			}
		}
	}
	return
}

func checkVersions(b string, vs []Version, ops []Op) (wrong []string) {
	say := func(f string, a ...any) { wrong = append(wrong, "versions of "+b+": "+fmt.Sprintf(f, a...)) }
	type id struct{ key, id string }
	type write struct {
		key string
		val int64
	}
	at := map[id]int{}
	count := map[write]int{}
	last := ""
	for i, v := range vs {
		if _, ok := at[id{v.Key, v.ID}]; ok {
			say("%s has version %s twice", v.Key, v.ID)
		}
		at[id{v.Key, v.ID}] = i
		if v.Latest != (v.Key != last) {
			say("%s version %s has the wrong mark for the latest one", v.Key, v.ID)
		}
		last = v.Key
		count[write{v.Key, v.Val}]++
	}
	tried, sure := map[write]int{}, map[string][]Op{}
	for _, o := range ops {
		if o.Bucket != b || o.Do != "put" && o.Do != "delete" || o.Out != Ok && o.Out != Unknown {
			continue
		}
		tried[write{o.Key, o.Val}]++
		if o.Out != Ok {
			continue
		}
		i, ok := at[id{o.Key, o.Version}]
		if !ok {
			say("a confirmed one is lost:\n%s", text(o))
		} else if vs[i].Val != o.Val {
			say("a confirmed one now holds %d:\n%s", vs[i].Val, text(o))
		} else {
			sure[o.Key] = append(sure[o.Key], o)
		}
	}
	for w, n := range count {
		if n > tried[w] {
			say("%s has value %d %d times, but it was written at most %d times", w.key, w.val, n, tried[w])
		}
	}
	for k, os := range sure {
		sort.Slice(os, func(i, j int) bool { return at[id{k, os[i].Version}] > at[id{k, os[j].Version}] })
		// From the oldest version to the newest, none may have ended before one below it began.
		var begun int64
		var by Op
		for _, o := range os {
			if o.End < begun {
				say("these two are in the wrong order:\n%s\n%s", text(by), text(o))
			}
			if o.Start > begun {
				begun, by = o.Start, o
			}
		}
	}
	return
}

package main

import (
	"bytes"
	"context"
	"encoding/xml"
	"fmt"
	"math/rand/v2"
	"net/url"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

const (
	plain   = "attack-plain"
	version = "attack-versioned"
)

type Work struct {
	*Cluster
	began    time.Time
	mu       sync.Mutex
	h        History
	next     atomic.Int64
	tags     sync.Map // ETag to value
	hot      [5]hotKey
	count    atomic.Int64
	limit    time.Duration
	reader   Key
	unlocked atomic.Int64
}

type hotKey struct {
	bucket, key  string
	used, doubts int
	last         int64 // a value that was there not long ago
	tag          string
}

func (w *Work) now() int64 { return int64(time.Since(w.began)) }

func (w *Work) add(o Op) {
	w.mu.Lock()
	w.h.Ops = append(w.h.Ops, o)
	w.mu.Unlock()
}

func (w *Work) machine() *Machine {
	m := w.Members()
	return m[rand.IntN(len(m))]
}

// try sends a request and fills in when it began and ended, and what came of it. Half of the changes are sent again if
// there is no answer, as the SDKs do, with an ID that tells s0 that it is the same request. They must happen once at most.
func (w *Work) try(m *Machine, k Key, o *Op, c Call) Answer {
	if (o.Do != "put" && o.Do != "delete") || rand.IntN(2) == 0 {
		return w.once(m, k, o, c)
	}
	if c.Head == nil {
		c.Head = map[string]string{}
	}
	c.Head["amz-sdk-invocation-id"] = fmt.Sprintf("%016x%016x", rand.Uint64(), rand.Uint64())
	a := w.once(m, k, o, c)
	on := m.Name
	for i := 0; i < 3 && o.Out == Unknown; i++ {
		time.Sleep(rand.N(300 * time.Millisecond))
		m = w.machine()
		a = w.once(m, k, o, c)
		on += " " + m.Name
		if o.Out == Void {
			o.Out = Unknown
			break
		}
	}
	o.On = on
	return a
}

func (w *Work) once(m *Machine, k Key, o *Op, c Call) Answer {
	limit := w.limit
	if len(c.Body) > 1<<20 {
		limit *= 3
	}
	return w.within(limit, m, k, o, c)
}

func (w *Work) within(limit time.Duration, m *Machine, k Key, o *Op, c Call) Answer {
	ctx, stop := context.WithTimeout(context.Background(), limit)
	defer stop()
	o.On = m.Name
	if o.Start == 0 {
		o.Start = w.now()
	}
	clock := m.clock()
	a, err := m.Do(ctx, k, c)
	o.End = w.now()
	switch {
	case err != nil:
		o.Out, o.Why = Unknown, err.Error()
	case a.Status < 300:
		o.Out, o.Why = Ok, ""
	case a.Status == 404:
		o.Out = Missing
	case a.Status == 412:
		o.Out = Refused
	case a.Status == 409 && a.Code == "ConditionalRequestConflict":
		o.Out = Void
	case a.Status == 409:
		o.Out = Refused
	default:
		o.Out, o.Why = Void, fmt.Sprintf("status %d %s", a.Status, a.Code)
		// The clock may jump between signing and checking.
		o.skewed = a.Status == 403 && (a.Code == "RequestTimeTooSkewed" || clock != m.clock())
		if !o.skewed && (a.Status != 403 || k == w.root && o.Do != "unlock") {
			w.fail("%s %s on %s: status %d %.300s", c.Method, c.Path, m.Name, a.Status, a.Body)
		}
	}
	if a.Head != nil {
		o.Version = a.Head.Get("X-Amz-Version-Id")
	}
	w.count.Add(1)
	return a
}

func (w *Work) value(size int) (int64, []byte) {
	v := w.next.Add(1)
	b := content(v, size)
	w.tags.Store(tagOf(b), v)
	return v, b
}

func (w *Work) tagged(tag string) int64 {
	if v, ok := w.tags.Load(bare(tag)); ok {
		return v.(int64)
	}
	w.fail("ETag %s belongs to no value", tag)
	return -2
}

func size() int {
	switch n := rand.IntN(100); {
	case n < 70:
		return 16 + rand.IntN(2000)
	case n < 80:
		return 15000 + rand.IntN(3000) // around the limit where bodies leave the log
	case n < 96:
		return 20_000 + rand.IntN(200_000)
	}
	return 1<<20 + rand.IntN(5<<20)
}

func condition(c *Call, o *Op, tag string) {
	switch {
	case o.If == 0:
		c.Head["If-None-Match"] = "*"
	case o.If > 0:
		c.Head["If-Match"] = `"` + tag + `"`
	}
}

func (w *Work) put(m *Machine, bucket, key string, iff int64, tag string, n int) Op {
	v, body := w.value(n)
	o := Op{Do: "put", Bucket: bucket, Key: key, Val: v, If: iff}
	c := Call{Method: "PUT", Path: "/" + bucket + "/" + key, Body: body, Head: map[string]string{}}
	condition(&c, &o, tag)
	a := w.try(m, w.root, &o, c)
	o.tag = tagOf(body)
	if o.Out == Ok && bare(a.Head.Get("ETag")) != tagOf(body) {
		w.fail("put of %d on %s answered with ETag %s", v, m.Name, a.Head.Get("ETag"))
	}
	w.add(o)
	return o
}

func (w *Work) delete(m *Machine, bucket, key string, iff int64, tag string) Op {
	o := Op{Do: "delete", Bucket: bucket, Key: key, If: iff}
	c := Call{Method: "DELETE", Path: "/" + bucket + "/" + key, Head: map[string]string{}}
	condition(&c, &o, tag)
	w.try(m, w.root, &o, c)
	w.add(o)
	return o
}

func (w *Work) get(m *Machine, bucket, key, id string) Op {
	o := Op{Do: "get", Bucket: bucket, Key: key, If: Any}
	c := Call{Method: "GET", Path: "/" + bucket + "/" + key}
	if id != "" {
		c.Query = map[string]string{"versionId": id}
	}
	if id == "" && rand.IntN(4) == 0 {
		c.Method = "HEAD"
	}
	a := w.try(m, w.root, &o, c)
	if o.Out == Ok {
		o.tag = bare(a.Head.Get("ETag"))
		o.Val = w.tagged(o.tag)
		if c.Method == "GET" {
			v, err := valueOf(a.Body)
			if err == nil && v != o.Val {
				err = fmt.Errorf("the body is value %d, the ETag that of %d", v, o.Val)
			}
			if err != nil {
				w.fail("get %s/%s on %s at %.6f: %v", bucket, key, m.Name, float64(o.Start)/1e9, err)
			}
		}
	}
	if id == "" {
		w.add(o)
	}
	return o
}

// multipart writes a value in two parts, each perhaps through another machine.
func (w *Work) multipart(bucket, key string, iff int64) Op {
	v := w.next.Add(1)
	body := content(v, 5<<20+16+rand.IntN(300_000))
	parts := [][]byte{body[:5<<20], body[5<<20:]}
	path := "/" + bucket + "/" + key
	o := Op{Do: "put", Bucket: bucket, Key: key, Val: v, If: iff}
	step := Op{If: Any}
	a := w.try(w.machine(), w.root, &step, Call{Method: "POST", Path: path, Query: map[string]string{"uploads": ""}})
	var made struct{ UploadId string }
	xml.Unmarshal(a.Body, &made)
	if step.Out != Ok {
		o.Out = Void
		return o
	}
	var sums []byte
	list := "<CompleteMultipartUpload>"
	for i, p := range parts {
		step = Op{If: Any}
		a = w.try(w.machine(), w.root, &step, Call{Method: "PUT", Path: path, Query: map[string]string{"uploadId": made.UploadId, "partNumber": fmt.Sprint(i + 1)}, Body: p})
		if step.Out != Ok {
			if step.Out == Missing {
				w.fail("part %d of %s through %s: the upload is gone at %.6f", i+1, path, step.On, float64(step.Start)/1e9)
			}
			o.Out = Void
			return o
		}
		s, _ := hexBytes(tagOf(p))
		sums = append(sums, s...)
		list += fmt.Sprintf("<Part><PartNumber>%d</PartNumber><ETag>%s</ETag></Part>", i+1, a.Head.Get("ETag"))
	}
	tag := tagOf(sums) + "-2"
	w.tags.Store(tag, v)
	c := Call{Method: "POST", Path: path, Query: map[string]string{"uploadId": made.UploadId}, Body: []byte(list + "</CompleteMultipartUpload>"), Head: map[string]string{}}
	condition(&c, &o, tag)
	a = w.try(w.machine(), w.root, &o, c)
	o.tag = tag
	if a.Code == "NoSuchUpload" {
		w.fail("complete of %s through %s: the upload is gone at %.6f", path, o.On, float64(o.Start)/1e9)
	}
	w.add(o)
	return o
}

// copy is a read of one key and a write of another.
// Those written in parts are left out, because a copy of one gets another ETag.
func (w *Work) copy(from, to *hotKey) Op {
	v := from.last
	o := Op{Do: "put", Bucket: to.bucket, Key: to.key, Val: v, If: Any}
	w.try(w.machine(), w.root, &o, Call{Method: "PUT", Path: "/" + to.bucket + "/" + to.key, Head: map[string]string{
		"X-Amz-Copy-Source": "/" + from.bucket + "/" + from.key, "X-Amz-Copy-Source-If-Match": `"` + from.tag + `"`}})
	if o.Out != Ok && strings.Contains(o.On, " ") {
		// Sent again, it finds the source as it is by then, whatever the first one did.
		o.Out = Unknown
		w.add(o)
		return o
	}
	source := Op{Do: "get", On: o.On, Bucket: from.bucket, Key: from.key, Val: v, If: Any, Out: o.Out, Start: o.Start, End: o.End, Why: "as the source of a copy"}
	switch o.Out {
	case Ok:
		w.add(source)
	case Missing:
		source.Val, o.Out = 0, Void
		w.add(source)
	case Refused:
		source.Do, o.Out = "differs", Void
		w.add(source)
	}
	w.add(o)
	return o
}

func (w *Work) deleteMany(keys []hotKey) {
	b := "<Delete>"
	for _, k := range keys {
		b += "<Object><Key>" + k.key + "</Key></Object>"
	}
	body := []byte(b + "</Delete>")
	o := Op{Do: "delete", Bucket: keys[0].bucket, If: Any}
	a := w.try(w.machine(), w.root, &o, Call{Method: "POST", Path: "/" + o.Bucket, Query: map[string]string{"delete": ""}, Body: body, Head: map[string]string{"Content-MD5": md5Of(body)}})
	var said struct {
		Deleted []struct{ Key, DeleteMarkerVersionId string }
	}
	xml.Unmarshal(a.Body, &said)
	for _, k := range keys {
		x := o
		x.Key, x.Out = k.key, Unknown
		for _, d := range said.Deleted {
			if d.Key == k.key && o.Out == Ok {
				x.Out, x.Version = Ok, d.DeleteMarkerVersionId
			}
		}
		w.add(x)
	}
}

func (w *Work) pick(i int) hotKey {
	w.mu.Lock()
	defer w.mu.Unlock()
	h := &w.hot[i]
	if h.key == "" || h.used > 150 || h.doubts > 10 {
		*h = hotKey{bucket: plain, key: fmt.Sprintf("hot/%05d", w.next.Add(1))}
		if i%2 == 1 {
			h.bucket = version
		}
	}
	h.used++
	return *h
}

func (w *Work) done(i int, k hotKey, o Op) {
	w.mu.Lock()
	defer w.mu.Unlock()
	h := &w.hot[i]
	if h.key != k.key {
		return
	}
	if o.Out == Unknown && o.Do != "get" {
		h.doubts++
	}
	if o.Out == Ok && o.Val > 0 && o.tag != "" {
		h.last, h.tag = o.Val, o.tag
	}
}

// overwrite keeps a few keys busy with everything that changes or reads an object.
func (w *Work) overwrite(ctx context.Context) {
	for ctx.Err() == nil {
		i := rand.IntN(len(w.hot))
		k := w.pick(i)
		m := w.machine()
		var o Op
		switch n := rand.IntN(100); {
		case n < 20:
			o = w.put(m, k.bucket, k.key, Any, "", size())
		case n < 30:
			o = w.put(m, k.bucket, k.key, 0, "", size())
		case n < 42 && k.last > 0:
			o = w.put(m, k.bucket, k.key, k.last, k.tag, size())
		case n < 50:
			o = w.delete(m, k.bucket, k.key, Any, "")
		case n < 54 && k.last > 0:
			o = w.delete(m, k.bucket, k.key, k.last, k.tag)
		case n < 56:
			o = w.multipart(k.bucket, k.key, []int64{Any, 0}[rand.IntN(2)])
		case n < 60 && k.last > 0 && !strings.Contains(k.tag, "-"):
			j := (i + 1 + rand.IntN(len(w.hot)-1)) % len(w.hot)
			to := w.pick(j)
			o = w.copy(&k, &to)
			w.done(j, to, o)
			o = Op{Out: Void}
		case n < 62:
			j := (i + 2) % len(w.hot)
			if (i+j)%2 == 0 {
				if x := w.pick(j); x.bucket == k.bucket {
					w.deleteMany([]hotKey{k, x})
				}
			}
			o = Op{Out: Void}
		default:
			o = w.get(m, k.bucket, k.key, "")
		}
		w.done(i, k, o)
		if o.Out == Ok && o.Version != "" && o.Do == "put" && rand.IntN(2) == 0 {
			x := w.get(w.machine(), k.bucket, k.key, o.Version)
			if x.Out == Missing || x.Out == Ok && x.Val != o.Val {
				w.fail("version %s of %s holds %d (%s) on %s at %.6f, but %d was confirmed", o.Version, k.key, x.Val, x.Out, x.On, float64(x.Start)/1e9, o.Val)
			}
		}
		time.Sleep(rand.N(20 * time.Millisecond))
	}
}

// collect writes keys once, in order, and deletes some. Every one that was confirmed has to stay.
func (w *Work) collect(ctx context.Context, who int) {
	for i := 0; ctx.Err() == nil; i++ {
		b := []string{plain, version}[i%2]
		key := fmt.Sprintf("set/%d/%06d", who, i)
		n := size()
		if n > 1<<20 {
			n = 100
		}
		w.put(w.machine(), b, key, []int64{Any, Any, 0}[rand.IntN(3)], "", n)
		if rand.IntN(5) == 0 {
			w.delete(w.machine(), b, key, Any, "")
		}
		time.Sleep(rand.N(20 * time.Millisecond))
	}
}

// probe writes through one machine only and doesn't wait long, to see for how long that one can't confirm a write.
func (w *Work) probe(ctx context.Context, m *Machine) {
	for i := 0; ctx.Err() == nil; i++ {
		if m.member() {
			v, body := w.value(100)
			o := Op{Do: "put", Bucket: plain, Key: fmt.Sprintf("probe/%s/%06d", m.Name, i), Val: v, If: Any}
			w.within(time.Second, m, w.root, &o, Call{Method: "PUT", Path: "/" + plain + "/" + o.Key, Body: body})
			w.add(o)
		}
		nap(ctx, 100*time.Millisecond)
	}
}

func (w *Work) page(m *Machine, b, prefix, after string, most int) (Page, bool) {
	o := Op{Do: "list"}
	q := map[string]string{"list-type": "2", "max-keys": fmt.Sprint(most), "prefix": prefix}
	if after != "" {
		q["start-after"] = after
	}
	a := w.try(m, w.root, &o, Call{Method: "GET", Path: "/" + b, Query: q})
	p := Page{On: m.Name, Bucket: b, Prefix: prefix, After: after, Start: o.Start, End: o.End, why: o.Why}
	if o.Out != Ok {
		if o.Out != Unknown && !o.skewed {
			w.fail("listing %s on %s: %s", b, m.Name, o.Out)
		}
		return p, false
	}
	var said struct {
		IsTruncated bool
		Contents    []struct{ Key, ETag string }
	}
	if err := xml.Unmarshal(a.Body, &said); err != nil {
		w.fail("listing %s on %s: %v", b, m.Name, err)
		return p, false
	}
	p.More = said.IsTruncated
	for _, c := range said.Contents {
		p.Keys = append(p.Keys, c.Key)
		p.Vals = append(p.Vals, w.tagged(c.ETag))
	}
	w.mu.Lock()
	w.h.Pages = append(w.h.Pages, p)
	w.mu.Unlock()
	return p, true
}

func (w *Work) list(ctx context.Context) {
	for ctx.Err() == nil {
		b, prefix := []string{plain, version}[rand.IntN(2)], []string{"", "hot/", "set/", "set/1/"}[rand.IntN(4)]
		after := ""
		if last, ok := w.page(w.machine(), b, prefix, after, 1+rand.IntN(100)); ok && last.More {
			for i := 0; i < 3 && last.More && ok; i++ {
				last, ok = w.page(w.machine(), b, prefix, last.Keys[len(last.Keys)-1], 1+rand.IntN(200))
			}
		}
		time.Sleep(50*time.Millisecond + rand.N(200*time.Millisecond))
	}
}

func (w *Work) buckets(ctx context.Context, turn *atomic.Int64) {
	for ctx.Err() == nil {
		b := fmt.Sprintf("attack-b%d", turn.Add(1)/150)
		o := Op{Bucket: b, If: Any}
		c := Call{Path: "/" + b}
		switch n := rand.IntN(100); {
		case n < 25:
			o.Do, c.Method = "make bucket", "PUT"
		case n < 40:
			o.Do, c.Method = "drop bucket", "DELETE"
		case n < 60:
			o.Do, c.Method = "see bucket", "HEAD"
		case n < 75:
			o.Do, c.Method, c.Query = "see versioning", "GET", map[string]string{"versioning": ""}
		case n < 85:
			o.Do, c.Method, c.Query = "set versioning", "PUT", map[string]string{"versioning": ""}
			c.Body = []byte("<VersioningConfiguration><Status>Enabled</Status></VersioningConfiguration>")
		case n < 88 || turn.Load()%150 > 75:
			o.Do, c.Method, c.Path, c.Body = "put in bucket", "PUT", "/"+b+"/x", content(1, 100)
		default:
			continue
		}
		a := w.try(w.machine(), w.root, &o, c)
		if o.Out == Unknown {
			turn.Add(40) // too many of these are hard to check, so on to the next bucket
		}
		if o.Do == "see versioning" && bytes.Contains(a.Body, []byte("Enabled")) {
			o.Val = 1
		}
		if o.Do != "put in bucket" {
			o.Version = ""
		}
		w.add(o)
		time.Sleep(rand.N(30 * time.Millisecond))
	}
}

func (w *Work) iam(m *Machine, o *Op, form map[string]string) Answer {
	v := url.Values{"Version": {"2010-05-08"}}
	for k, x := range form {
		v.Set(k, x)
	}
	a := w.try(m, w.root, o, Call{Service: "iam", Method: "POST", Path: "/", Body: []byte(v.Encode()), Head: map[string]string{"Content-Type": "application/x-www-form-urlencoded"}})
	if a.Status == 409 {
		o.Out, o.Why = Void, a.Code
	}
	return a
}

// rights gives and takes the right to read, and looks whether every machine obeys at once.
func (w *Work) rights(ctx context.Context) {
	for ctx.Err() == nil {
		o := Op{Do: "try", Bucket: "reader", If: Any}
		switch rand.IntN(6) {
		case 0:
			o.Do = "allow"
			w.iam(w.machine(), &o, map[string]string{"Action": "PutUserPolicy", "UserName": "reader", "PolicyName": "p", "PolicyDocument": `{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"s3:GetObject","Resource":"*"}]}`})
		case 1:
			o.Do = "forbid"
			w.iam(w.machine(), &o, map[string]string{"Action": "DeleteUserPolicy", "UserName": "reader", "PolicyName": "p"})
			if o.Out == Missing {
				o.Out = Ok
			}
		default:
			a := w.try(w.machine(), w.reader, &o, Call{Method: "GET", Path: "/" + plain + "/fixed"})
			if a.Status == 403 && !o.skewed {
				o.Out = Refused
				if a.Code != "AccessDenied" {
					w.fail("reader on %s: %.200s", o.On, a.Body)
				}
			}
		}
		w.add(o)
		time.Sleep(rand.N(60 * time.Millisecond))
	}
}

const locked = "attack-locked"

// lock writes versions that nobody may delete for a while, and tries. The clocks of a minority may be ahead.
func (w *Work) lock(ctx context.Context, who int) {
	for i := 0; ctx.Err() == nil; i++ {
		key := fmt.Sprintf("/%s/%d/%d", locked, who, i)
		body := content(1, 100+rand.IntN(100_000))
		o := Op{Do: "lock"}
		m := w.machine()
		until := w.Now().Add(span(5*time.Second, 12*time.Second)).Truncate(time.Second)
		if m.Shift() > 0 {
			continue
		}
		w.try(m, w.root, &o, Call{Method: "PUT", Path: key, Body: body, Head: map[string]string{"Content-MD5": md5Of(body),
			"X-Amz-Object-Lock-Mode": "COMPLIANCE", "X-Amz-Object-Lock-Retain-Until-Date": until.UTC().Format("2006-01-02T15:04:05Z")}})
		if o.Out != Ok {
			continue
		}
		id := o.Version
		for ctx.Err() == nil {
			nap(ctx, span(100*time.Millisecond, 3*time.Second))
			d := Op{Do: "unlock"}
			m := w.machine()
			w.try(m, w.root, &d, Call{Method: "DELETE", Path: key, Query: map[string]string{"versionId": id}, Head: map[string]string{"X-Amz-Bypass-Governance-Retention": "true"}})
			early := w.began.Add(time.Duration(d.End + w.passed.Load())).Before(until)
			if d.Out == Ok {
				if early {
					w.fail("a lock on %s until %s ended %v early on %s", key, until.Format("15:04:05"), time.Until(until), m.Name)
				}
				w.unlocked.Add(1)
				break
			}
		}
	}
}

// Prepare makes what the workload needs.
func (w *Work) Prepare() error {
	m := w.machines[0]
	for _, b := range []string{plain, version} {
		o := Op{}
		if w.try(m, w.root, &o, Call{Method: "PUT", Path: "/" + b}); o.Out != Ok {
			return fmt.Errorf("making %s: %s %s", b, o.Out, o.Why)
		}
	}
	o := Op{}
	if w.try(m, w.root, &o, Call{Method: "PUT", Path: "/" + locked, Head: map[string]string{"X-Amz-Bucket-Object-Lock-Enabled": "true"}}); o.Out != Ok {
		return fmt.Errorf("making %s: %s %s", locked, o.Out, o.Why)
	}
	o = Op{}
	if w.try(m, w.root, &o, Call{Method: "PUT", Path: "/" + version, Query: map[string]string{"versioning": ""}, Body: []byte("<VersioningConfiguration><Status>Enabled</Status></VersioningConfiguration>")}); o.Out != Ok {
		return fmt.Errorf("versioning: %s %s", o.Out, o.Why)
	}
	if o := w.put(m, plain, "fixed", Any, "", 100); o.Out != Ok {
		return fmt.Errorf("first object: %s %s", o.Out, o.Why)
	}
	w.iam(m, &Op{}, map[string]string{"Action": "CreateUser", "UserName": "reader"})
	o = Op{}
	a := w.iam(m, &o, map[string]string{"Action": "CreateAccessKey", "UserName": "reader"})
	var made struct {
		Result struct {
			AccessKey struct{ AccessKeyId, SecretAccessKey string }
		} `xml:"CreateAccessKeyResult"`
	}
	xml.Unmarshal(a.Body, &made)
	w.reader = Key{made.Result.AccessKey.AccessKeyId, made.Result.AccessKey.SecretAccessKey}
	if w.reader.Access == "" {
		return fmt.Errorf("no key for the reader: %s %.300s", o.Out, a.Body)
	}
	return nil
}

func (w *Work) Run(ctx context.Context, clients int) {
	var all sync.WaitGroup
	var turn atomic.Int64
	run := func(f func()) { all.Add(1); go func() { defer all.Done(); f() }() }
	for range clients {
		run(func() { w.overwrite(ctx) })
	}
	for _, m := range w.machines {
		run(func() { w.probe(ctx, m) })
	}
	for i := range 3 {
		run(func() { w.collect(ctx, i) })
	}
	for i := range 2 {
		run(func() { w.list(ctx) })
		run(func() { w.rights(ctx) })
		run(func() { w.lock(ctx, i) })
	}
	for range 3 {
		run(func() { w.buckets(ctx, &turn) })
	}
	all.Wait()
}

// Finish reads everything once more through every machine.
func (w *Work) Finish() {
	w.limit = 20 * time.Second
	for _, b := range []string{plain, version} {
		for _, m := range w.Members() {
			after := ""
			for {
				p, ok := w.page(m, b, "", after, 1000)
				// A machine whose role just changed drops its connections for a moment.
				for i := 0; i < 20 && !ok; i++ {
					time.Sleep(500 * time.Millisecond)
					p, ok = w.page(m, b, "", after, 1000)
				}
				if !ok {
					w.fail("the last listing of %s on %s got no answer: %s", b, m.Name, p.why)
				}
				if !ok || !p.More {
					break
				}
				after = p.Keys[len(p.Keys)-1]
			}
		}
	}
	type name struct{ bucket, key string }
	seen := map[name]bool{}
	var names []name
	for _, o := range w.h.Ops {
		if n := (name{o.Bucket, o.Key}); (o.Do == "put") && !seen[n] {
			seen[n] = true
			names = append(names, n)
		}
	}
	jobs := make(chan func())
	var all sync.WaitGroup
	for range 16 {
		all.Add(1)
		go func() {
			defer all.Done()
			for f := range jobs {
				f()
			}
		}()
	}
	read := func(b, k, id string, want int64) {
		for i := 0; ; i++ {
			o := w.get(w.machine(), b, k, id)
			if o.Out == Unknown && i < 5 {
				time.Sleep(200 * time.Millisecond)
				continue
			}
			if o.Out == Unknown {
				w.fail("%s/%s %s can't be read in the end: %s", b, k, id, o.Why)
			} else if id != "" && (o.Out != Ok || o.Val != want) {
				w.fail("%s/%s version %s is %d (%s) in the end, listed as %d", b, k, id, o.Val, o.Out, want)
			}
			return
		}
	}
	for _, n := range names {
		jobs <- func() { read(n.bucket, n.key, "", 0) }
	}
	w.h.Versions = map[string][]Version{version: w.versions(version)}
	for _, v := range w.h.Versions[version] {
		if v.Val != 0 {
			jobs <- func() { read(version, v.Key, v.ID, v.Val) }
		}
	}
	close(jobs)
	all.Wait()
}

func (w *Work) versions(b string) (out []Version) {
	key, id := "", ""
	for {
		o := Op{}
		q := map[string]string{"versions": "", "max-keys": "1000"}
		if key != "" {
			q["key-marker"], q["version-id-marker"] = key, id
		}
		var a Answer
		for i := 0; i < 20 && o.Out != Ok; i++ {
			time.Sleep(time.Duration(min(i, 1)) * 500 * time.Millisecond)
			o = Op{}
			a = w.try(w.machine(), w.root, &o, Call{Method: "GET", Path: "/" + b, Query: q})
		}
		if o.Out != Ok {
			w.fail("the list of versions got no answer: %s", o.Why)
			return
		}
		var said struct {
			IsTruncated                        bool
			NextKeyMarker, NextVersionIdMarker string
			Rows                               []struct {
				XMLName              xml.Name
				Key, VersionId, ETag string
				IsLatest             bool
			} `xml:",any"`
		}
		if err := xml.Unmarshal(a.Body, &said); err != nil {
			w.fail("the list of versions: %v", err)
			return
		}
		for _, r := range said.Rows {
			v := Version{Key: r.Key, ID: r.VersionId, Latest: r.IsLatest}
			if r.XMLName.Local == "Version" {
				v.Val = w.tagged(r.ETag)
			} else if r.XMLName.Local != "DeleteMarker" {
				continue
			}
			out = append(out, v)
		}
		if !said.IsTruncated {
			return
		}
		key, id = said.NextKeyMarker, said.NextVersionIdMarker
	}
}

func hexBytes(s string) ([]byte, error) {
	var b []byte
	_, err := fmt.Sscanf(strings.ToLower(s), "%x", &b)
	return b, err
}

// Spike 01 load generator: signed (SigV4) 4 KB PUT and GET over plain HTTP/1.1, closed loop, one
// request in flight per connection. Disposable. It speaks raw HTTP so that it costs little CPU,
// and it checks every GET body and every PUT ETag it is told to check.
package main

import (
	"bufio"
	"bytes"
	"crypto/hmac"
	"crypto/md5"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"math/rand/v2"
	"net"
	"os"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

var (
	addr     = flag.String("addr", "127.0.0.1:9000", "server host:port")
	bucket   = flag.String("bucket", "bench", "bucket")
	op       = flag.String("op", "put", "mkbucket | put | get | badsig")
	conns    = flag.Int("conns", 16, "connections")
	warm     = flag.Duration("warm", 2*time.Second, "warm-up, not counted")
	dur      = flag.Duration("dur", 10*time.Second, "measured time")
	size     = flag.Int("size", 4096, "object size in bytes")
	prefix   = flag.String("prefix", "", "key prefix; %d parts are filled from the key number")
	start    = flag.Uint64("start", 0, "first key number")
	keys     = flag.Uint64("keys", 0, "put: stop after this many keys (0 = until time is up). get: size of the key space")
	once     = flag.Bool("once", false, "get: read each key once in random order, then stop (for cold reads)")
	keyList  = flag.String("keylist", "", "get: read exactly the key numbers in this file, once each")
	ackFile  = flag.String("ack", "", "put: write every confirmed key number to this file")
	checkTag = flag.Int("checktag", 64, "put: check the ETag against MD5 on one request in this many (0 = never)")
	seed     = flag.Uint64("seed", 1, "random seed")
	access   = flag.String("access", "spikeaccess", "access key")
	secret   = flag.String("secret", "spikesecret123", "secret key")
	region   = flag.String("region", "us-east-1", "region")
	pids     = flag.String("pids", "", "comma-separated server process ids, for CPU use")
	disk     = flag.String("disk", "vda", "block device, for write counts")
	label    = flag.String("label", "", "label copied to the output")
	tolerate = flag.Bool("tolerate", false, "a lost connection ends that connection quietly (for kill tests)")
)

const emptyHash = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

func mac(key []byte, s string) []byte {
	h := hmac.New(sha256.New, key)
	h.Write([]byte(s))
	return h.Sum(nil)
}

func signingKey(day string) []byte {
	return mac(mac(mac(mac([]byte("AWS4"+*secret), day), *region), "s3"), "aws4_request")
}

// body fills b with bytes that depend only on the key number, so any reader can check them.
func body(n uint64, b []byte) {
	x := n*0x9E3779B97F4A7C15 + 0x1234567
	i := 0
	for ; i+8 <= len(b); i += 8 {
		x ^= x << 13
		x ^= x >> 7
		x ^= x << 17
		binary.LittleEndian.PutUint64(b[i:], x)
	}
	for ; i < len(b); i++ {
		b[i] = byte(n) + byte(i)
	}
}

func keyName(n uint64) string {
	p := *prefix
	if strings.Contains(p, "%d") {
		p = strings.Replace(p, "%d", strconv.FormatUint(n%64, 10), 1)
		p = strings.Replace(p, "%d", strconv.FormatUint(n/64%64, 10), 1)
	}
	return fmt.Sprintf("%sobj-%010d", p, n)
}

type client struct {
	c      net.Conn
	r      *bufio.Reader
	out    []byte
	resp   []byte
	day    string
	key    []byte
	badSig bool
}

func dial() (*client, error) {
	c, err := net.Dial("tcp", *addr)
	if err != nil {
		return nil, err
	}
	return &client{c: c, r: bufio.NewReaderSize(c, 16384), resp: make([]byte, 0, 8192)}, nil
}

// do sends one signed request and returns the status, the ETag and the body.
func (cl *client) do(method, path string, payload []byte) (int, string, []byte, error) {
	now := time.Now().UTC()
	stamp := now.Format("20060102T150405Z")
	day := stamp[:8]
	if day != cl.day {
		cl.day, cl.key = day, signingKey(day)
	}
	ph := emptyHash
	if payload != nil {
		s := sha256.Sum256(payload)
		ph = hex.EncodeToString(s[:])
	}
	canon := method + "\n" + path + "\n\nhost:" + *addr + "\nx-amz-content-sha256:" + ph + "\nx-amz-date:" + stamp +
		"\n\nhost;x-amz-content-sha256;x-amz-date\n" + ph
	cs := sha256.Sum256([]byte(canon))
	scope := day + "/" + *region + "/s3/aws4_request"
	sig := hex.EncodeToString(mac(cl.key, "AWS4-HMAC-SHA256\n"+stamp+"\n"+scope+"\n"+hex.EncodeToString(cs[:])))
	if cl.badSig {
		sig = strings.Repeat("0", 64)
	}
	o := cl.out[:0]
	o = append(o, method...)
	o = append(o, ' ')
	o = append(o, path...)
	o = append(o, " HTTP/1.1\r\nHost: "...)
	o = append(o, *addr...)
	o = append(o, "\r\nX-Amz-Date: "...)
	o = append(o, stamp...)
	o = append(o, "\r\nX-Amz-Content-Sha256: "...)
	o = append(o, ph...)
	o = append(o, "\r\nAuthorization: AWS4-HMAC-SHA256 Credential="...)
	o = append(o, *access...)
	o = append(o, '/')
	o = append(o, scope...)
	o = append(o, ", SignedHeaders=host;x-amz-content-sha256;x-amz-date, Signature="...)
	o = append(o, sig...)
	if method == "PUT" {
		o = append(o, "\r\nContent-Length: "...)
		o = strconv.AppendInt(o, int64(len(payload)), 10)
	}
	o = append(o, "\r\n\r\n"...)
	o = append(o, payload...)
	cl.out = o
	if _, err := cl.c.Write(o); err != nil {
		return 0, "", nil, err
	}
	line, err := cl.r.ReadSlice('\n')
	if err != nil {
		return 0, "", nil, err
	}
	if len(line) < 12 {
		return 0, "", nil, fmt.Errorf("short status line %q", line)
	}
	status, err := strconv.Atoi(string(line[9:12]))
	if err != nil {
		return 0, "", nil, err
	}
	length, etag, chunked := 0, "", false
	for {
		line, err = cl.r.ReadSlice('\n')
		if err != nil {
			return 0, "", nil, err
		}
		line = bytes.TrimRight(line, "\r\n")
		if len(line) == 0 {
			break
		}
		k, v, _ := bytes.Cut(line, []byte(":"))
		v = bytes.TrimSpace(v)
		switch {
		case len(k) == 14 && bytes.EqualFold(k, []byte("content-length")):
			if length, err = strconv.Atoi(string(v)); err != nil {
				return 0, "", nil, err
			}
		case len(k) == 4 && bytes.EqualFold(k, []byte("etag")):
			etag = strings.Trim(string(v), `"`)
		case len(k) == 17 && bytes.EqualFold(k, []byte("transfer-encoding")):
			chunked = true
		}
	}
	if chunked {
		return 0, "", nil, fmt.Errorf("chunked response not supported (status %d)", status)
	}
	if cap(cl.resp) < length {
		cl.resp = make([]byte, length)
	}
	cl.resp = cl.resp[:length]
	if _, err = io.ReadFull(cl.r, cl.resp); err != nil {
		return 0, "", nil, err
	}
	return status, etag, cl.resp, nil
}

type usage struct {
	cpu            float64 // seconds, user + system
	writes, sector uint64
	reads          uint64
	flushes        uint64
	client         float64
}

func procCPU(pid string) float64 {
	b, err := os.ReadFile("/proc/" + pid + "/stat")
	if err != nil {
		return 0
	}
	f := strings.Fields(string(b[bytes.LastIndexByte(b, ')')+1:]))
	u, _ := strconv.ParseFloat(f[11], 64)
	s, _ := strconv.ParseFloat(f[12], 64)
	return (u + s) / 100
}

func snapshot() (u usage) {
	for _, p := range strings.Split(*pids, ",") {
		if p != "" {
			u.cpu += procCPU(p)
		}
	}
	u.client = procCPU("self")
	b, _ := os.ReadFile("/proc/diskstats")
	for _, l := range strings.Split(string(b), "\n") {
		f := strings.Fields(l)
		if len(f) > 18 && f[2] == *disk {
			u.reads, _ = strconv.ParseUint(f[3], 10, 64)
			u.writes, _ = strconv.ParseUint(f[7], 10, 64)
			u.sector, _ = strconv.ParseUint(f[9], 10, 64)
			u.flushes, _ = strconv.ParseUint(f[18], 10, 64)
		}
	}
	return
}

func fatal(a ...any) { fmt.Fprintln(os.Stderr, a...); os.Exit(1) }

func main() {
	flag.Parse()
	if *op == "mkbucket" || *op == "badsig" {
		cl, err := dial()
		if err != nil {
			fatal(err)
		}
		cl.badSig = *op == "badsig"
		path := "/" + *bucket
		var p []byte
		if cl.badSig {
			path, p = "/"+*bucket+"/badsig", []byte("x")
		}
		st, _, b, err := cl.do("PUT", path, p)
		fmt.Println(*op, st, err, string(b))
		return
	}

	var order []uint64
	if *keyList != "" {
		b, err := os.ReadFile(*keyList)
		if err != nil {
			fatal(err)
		}
		for _, l := range strings.Fields(string(b)) {
			n, err := strconv.ParseUint(l, 10, 64)
			if err != nil {
				fatal(err)
			}
			order = append(order, n)
		}
	} else if *once {
		order = make([]uint64, *keys)
		for i := range order {
			order[i] = *start + uint64(i)
		}
		rand.New(rand.NewPCG(*seed, 7)).Shuffle(len(order), func(i, j int) { order[i], order[j] = order[j], order[i] })
	}

	var next, errs, bad, notOK atomic.Uint64
	var firstErr sync.Once
	note := func(a ...any) { firstErr.Do(func() { fmt.Fprintln(os.Stderr, a...) }) }
	var phase atomic.Int32 // 0 warm-up, 1 measuring, 2 stop
	lat := make([][]uint32, *conns)
	acks := make([][]uint64, *conns)
	var wg sync.WaitGroup
	put := *op == "put"
	for i := range *conns {
		cl, err := dial()
		if err != nil {
			fatal(err)
		}
		lat[i] = make([]uint32, 0, 1<<16)
		wg.Add(1)
		go func() {
			defer wg.Done()
			defer cl.c.Close()
			rng := rand.New(rand.NewPCG(*seed, uint64(i)))
			want := make([]byte, *size)
			for phase.Load() < 2 {
				var n uint64
				switch {
				case order != nil:
					j := next.Add(1) - 1
					if j >= uint64(len(order)) {
						return
					}
					n = order[j]
				case put:
					j := next.Add(1) - 1
					if *keys > 0 && j >= *keys {
						return
					}
					n = *start + j
				default:
					n = *start + rng.Uint64N(*keys)
				}
				path := "/" + *bucket + "/" + keyName(n)
				body(n, want)
				method, payload := "GET", []byte(nil)
				if put {
					method, payload = "PUT", want
				}
				t0 := time.Now()
				before := phase.Load()
				st, tag, got, err := cl.do(method, path, payload)
				d := time.Since(t0)
				if err != nil {
					if !*tolerate {
						errs.Add(1)
						note("request failed:", err)
					}
					return
				}
				if st != 200 {
					notOK.Add(1)
					note("status", st, path, string(got))
					continue
				}
				if put {
					if *ackFile != "" {
						acks[i] = append(acks[i], n)
					}
					if *checkTag > 0 && n%uint64(*checkTag) == 0 {
						if m := md5.Sum(want); hex.EncodeToString(m[:]) != tag {
							bad.Add(1)
							note("wrong ETag", tag, "for", path)
						}
					}
				} else if !bytes.Equal(got, want) {
					bad.Add(1)
					note("wrong body for", path)
				}
				if before == 1 && phase.Load() == 1 {
					lat[i] = append(lat[i], uint32(d.Microseconds()))
				}
			}
		}()
	}
	allDone := make(chan struct{})
	go func() { wg.Wait(); close(allDone) }()
	wait := func(d time.Duration) bool {
		select {
		case <-allDone:
			return false
		case <-time.After(d):
			return true
		}
	}
	running := *warm == 0 || wait(*warm)
	u0, t0 := snapshot(), time.Now()
	phase.Store(1)
	if running {
		wait(*dur)
	}
	phase.Store(2)
	el := time.Since(t0).Seconds()
	u1 := snapshot()
	<-allDone

	if *ackFile != "" {
		f, err := os.Create(*ackFile)
		if err != nil {
			fatal(err)
		}
		w := bufio.NewWriter(f)
		for _, a := range acks {
			for _, n := range a {
				fmt.Fprintln(w, n)
			}
		}
		w.Flush()
		f.Close()
	}
	var all []uint32
	for _, l := range lat {
		all = append(all, l...)
	}
	slices.Sort(all)
	q := func(p float64) float64 {
		if len(all) == 0 {
			return 0
		}
		return float64(all[min(len(all)-1, int(p*float64(len(all))))]) / 1000
	}
	n := float64(max(len(all), 1))
	r := func(x float64, d int) float64 {
		v, _ := strconv.ParseFloat(strconv.FormatFloat(x, 'f', d, 64), 64)
		return v
	}
	res := map[string]any{
		"label": *label, "op": *op, "conns": *conns, "size": *size, "seconds": r(el, 2), "ops": len(all), "ops_per_s": r(float64(len(all))/el, 0),
		"p50_ms": q(.5), "p99_ms": q(.99), "p999_ms": q(.999), "max_ms": q(1),
		"server_cores": r((u1.cpu-u0.cpu)/el, 2), "server_cpu_us_per_op": r((u1.cpu-u0.cpu)*1e6/n, 1),
		"client_cores": r((u1.client-u0.client)/el, 2), "client_procs": runtime.GOMAXPROCS(0),
		"disk_reads_per_op": r(float64(u1.reads-u0.reads)/n, 3), "disk_writes_per_op": r(float64(u1.writes-u0.writes)/n, 3), "disk_bytes_per_op": r(float64(u1.sector-u0.sector)*512/n, 0), "disk_flushes_per_s": r(float64(u1.flushes-u0.flushes)/el, 0),
		"errors": errs.Load(), "not_200": notOK.Load(), "wrong_data": bad.Load(), "issued": next.Load(),
	}
	out, _ := json.Marshal(res)
	fmt.Println(string(out))
	if errs.Load()+notOK.Load()+bad.Load() > 0 {
		os.Exit(2)
	}
}

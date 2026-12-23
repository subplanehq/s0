// Command aiload generates and replays S3 traffic shaped like AI work.
package main

import (
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

// phases lists the traces in the order a full run replays them.
var phases = []string{
	"put-shards", "put-images", "put-records", "list-records",
	"read-shards", "read-ranges", "read-images", "read-records",
	"save-checkpoint", "restore-checkpoint",
	"put-model", "load-model-8", "load-model-32", "load-model-4x8",
	"steady-reads", "steady-reads-during-save",
}

type sample struct {
	bg         bool
	start      time.Duration
	took, ttfb time.Duration
	bytes      int64
	err        error
}

type result struct {
	System, Phase string
	Run           int
	Ops, Errors   int
	Mismatches    int
	Seconds       float64
	MBps, OpsPerS float64
	P50, P99, Max float64 // milliseconds, from the scheduled start
	TTFB50        float64
	TTFB99        float64
	BgSeconds     float64 // how long background work ran
	BgMBps        float64
	ServerCPU     float64 // seconds
	ClientCPU     float64
	DiskReadMB    float64
	DiskWriteMB   float64
	SyncSeconds   float64 // flushing what the server left unwritten
	FirstError    string  `json:",omitempty"`
}

func replay(c *client, ops []op) []sample {
	lanes := map[int][]op{}
	for _, o := range ops {
		lanes[o.Lane] = append(lanes[o.Lane], o)
	}
	var mu sync.Mutex
	var all []sample
	var wg sync.WaitGroup
	begin := time.Now()
	for lane, ops := range lanes {
		wg.Add(1)
		go func() {
			defer wg.Done()
			buf := make([]byte, 256<<10)
			out := make([]sample, 0, len(ops))
			for _, o := range ops {
				at := time.Since(begin)
				if o.AtUS >= 0 {
					at = time.Duration(o.AtUS) * time.Microsecond
					time.Sleep(at - time.Since(begin))
				}
				s := sample{bg: lane >= background, start: at, bytes: o.Len}
				switch o.Verb {
				case "GET":
					s.ttfb, s.err = c.get(o, buf)
				case "PUT":
					_, s.err = c.put(o.Key, nil, contentOf(o.Key, 0, o.Len), o.Len)
				case "MPUT":
					s.err = c.multipart(o)
				case "LIST":
					s.bytes, s.err = 0, c.list(o.Key, o.Len)
				default:
					s.err = fmt.Errorf("unknown verb %q", o.Verb)
				}
				s.took = time.Since(begin) - at
				out = append(out, s)
			}
			mu.Lock()
			all = append(all, out...)
			mu.Unlock()
		}()
	}
	wg.Wait()
	return all
}

func ms(d time.Duration) float64 { return float64(d) / 1e6 }

func summarize(all []sample) result {
	var r result
	var bgEnd, end time.Duration
	var bgBytes, bytes int64
	for _, s := range all {
		if s.bg {
			bgEnd = max(bgEnd, s.start+s.took)
			bgBytes += s.bytes
		}
	}
	var took, ttfb []time.Duration
	for _, s := range all {
		if s.err != nil {
			r.Errors++
			if errors.Is(s.err, errMismatch) {
				r.Mismatches++
			}
			if r.FirstError == "" {
				r.FirstError = s.err.Error()
			}
		}
		// With background work, only count reads that were due while it ran.
		if s.bg || (bgEnd > 0 && s.start > bgEnd) {
			continue
		}
		r.Ops++
		if s.err == nil {
			bytes += s.bytes
			took = append(took, s.took)
			ttfb = append(ttfb, s.ttfb)
		}
		end = max(end, s.start+s.took)
	}
	r.Seconds = end.Seconds()
	r.MBps = float64(bytes) / 1e6 / r.Seconds
	r.OpsPerS = float64(len(took)) / r.Seconds
	if bgEnd > 0 {
		r.BgSeconds, r.BgMBps = bgEnd.Seconds(), float64(bgBytes)/1e6/bgEnd.Seconds()
	}
	slices.Sort(took)
	slices.Sort(ttfb)
	if n := len(took); n > 0 {
		r.P50, r.P99, r.Max = ms(took[n/2]), ms(took[n*99/100]), ms(took[n-1])
		r.TTFB50, r.TTFB99 = ms(ttfb[n/2]), ms(ttfb[n*99/100])
	}
	return r
}

type usage struct{ cpu, read, written float64 }

// usageOf reads a process's CPU seconds and the megabytes it moved to and from
// disk. Reads served by the page cache are not counted.
func usageOf(pid int) usage {
	var u usage
	if pid == 0 {
		return u
	}
	stat, err := os.ReadFile(fmt.Sprintf("/proc/%d/stat", pid))
	if err != nil {
		log.Fatal(err)
	}
	f := strings.Fields(string(stat[strings.LastIndexByte(string(stat), ')')+2:]))
	ut, _ := strconv.ParseFloat(f[11], 64)
	st, _ := strconv.ParseFloat(f[12], 64)
	u.cpu = (ut + st) / 100
	stats, err := os.ReadFile(fmt.Sprintf("/proc/%d/io", pid))
	if err != nil {
		log.Fatal(err)
	}
	for _, l := range strings.Split(string(stats), "\n") {
		k, v, _ := strings.Cut(l, ": ")
		n, _ := strconv.ParseFloat(v, 64)
		switch k {
		case "read_bytes":
			u.read = n / 1e6
		case "write_bytes":
			u.written = n / 1e6
		}
	}
	return u
}

func selfCPU() float64 {
	var ru syscall.Rusage
	syscall.Getrusage(syscall.RUSAGE_SELF, &ru)
	return float64(ru.Utime.Sec+ru.Stime.Sec) + float64(ru.Utime.Usec+ru.Stime.Usec)/1e6
}

// settle flushes dirty pages and empties the page cache.
func settle() float64 {
	start := time.Now()
	syscall.Sync()
	took := time.Since(start).Seconds()
	if err := os.WriteFile("/proc/sys/vm/drop_caches", []byte("3"), 0); err != nil {
		log.Fatal(err)
	}
	return took
}

func main() {
	if len(os.Args) < 2 {
		log.Fatal("usage: aiload gen|replay|null [flags]")
	}
	fs := flag.NewFlagSet(os.Args[1], flag.ExitOnError)
	dir := fs.String("traces", "traces", "trace directory")
	switch os.Args[1] {
	case "gen":
		seed := fs.Int64("seed", 20261223, "random seed")
		records := fs.Int("records", tinyCount, "number of 4 KiB records")
		fs.Parse(os.Args[2:])
		if err := writeTraces(*dir, generate(*seed, *records)); err != nil {
			log.Fatal(err)
		}
	case "replay":
		endpoint := fs.String("endpoint", "http://127.0.0.1:9000", "S3 endpoint")
		access := fs.String("access", "s0bench", "access key")
		secret := fs.String("secret", "s0benchsecret", "secret key")
		system := fs.String("system", "", "label for the results")
		run := fs.Int("run", 1, "repeat number")
		pid := fs.Int("pid", 0, "server process to measure")
		out := fs.String("out", "results.jsonl", "file to append results to")
		only := fs.String("phases", strings.Join(phases, ","), "phases to replay")
		fs.Parse(os.Args[2:])
		c, err := newClient(*endpoint, "aibench", *access, *secret)
		if err != nil {
			log.Fatal(err)
		}
		if resp, err := c.do("PUT", "", nil, 0, 0, nil, 0); err != nil {
			log.Printf("create bucket: %v", err)
		} else {
			finish(resp)
		}
		f, err := os.OpenFile(*out, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
		if err != nil {
			log.Fatal(err)
		}
		defer f.Close()
		for _, name := range strings.Split(*only, ",") {
			ops, err := readTrace(filepath.Join(*dir, name+".tsv"))
			if err != nil {
				log.Fatal(err)
			}
			settle()
			before, cpu := usageOf(*pid), selfCPU()
			samples := replay(c, ops)
			clientCPU := selfCPU() - cpu
			after := usageOf(*pid)
			flush := settle()
			r := summarize(samples)
			r.System, r.Phase, r.Run = *system, name, *run
			r.ServerCPU, r.ClientCPU = after.cpu-before.cpu, clientCPU
			r.DiskReadMB, r.DiskWriteMB = after.read-before.read, after.written-before.written
			r.SyncSeconds = flush
			line, err := json.Marshal(r)
			if err != nil {
				log.Fatal(err)
			}
			fmt.Fprintf(f, "%s\n", line)
			fmt.Printf("%-14s %-25s %7.2fs %8.0f MB/s %8.0f op/s p50 %7.2f p99 %8.2f err %d srv %.1f cli %.1f %s\n",
				*system, name, r.Seconds, r.MBps, r.OpsPerS, r.P50, r.P99, r.Errors, r.ServerCPU, r.ClientCPU, r.FirstError)
		}
	case "null":
		addr := fs.String("addr", "127.0.0.1:9900", "listen address")
		fs.Parse(os.Args[2:])
		log.Fatal(http.ListenAndServe(*addr, http.HandlerFunc(null)))
	default:
		log.Fatalf("unknown command %q", os.Args[1])
	}
}

// null answers like S3 but stores nothing. It shows the most this client can do.
func null(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	key := strings.TrimPrefix(strings.TrimPrefix(r.URL.Path, "/aibench"), "/")
	switch {
	case r.Method == "PUT":
		io.Copy(io.Discard, r.Body)
		w.Header().Set("ETag", `"0"`)
	case r.Method == "POST" && q.Has("uploads"):
		io.WriteString(w, "<InitiateMultipartUploadResult><UploadId>1</UploadId></InitiateMultipartUploadResult>")
	case r.Method == "POST":
		io.WriteString(w, "<CompleteMultipartUploadResult/>")
	case q.Has("list-type"):
		io.WriteString(w, "<ListBucketResult/>")
	default:
		off, n := int64(0), nullSize(key)
		if h := r.Header.Get("Range"); h != "" {
			var last int64
			fmt.Sscanf(h, "bytes=%d-%d", &off, &last)
			n = last - off + 1
			w.Header().Set("Content-Length", fmt.Sprint(n))
			w.WriteHeader(http.StatusPartialContent)
		} else {
			w.Header().Set("Content-Length", fmt.Sprint(n))
		}
		c := contentOf(key, off, n)
		for c.left > 0 {
			if _, err := w.Write(c.next(256 << 10)); err != nil {
				return
			}
		}
	}
}

var nullSizes = sync.OnceValue(func() map[string]int64 {
	m := map[string]int64{}
	for _, ops := range generate(20261223, tinyCount) {
		for _, o := range ops {
			if o.Verb == "PUT" || o.Verb == "MPUT" {
				m[o.Key] = o.Len
			}
		}
	}
	return m
})

func nullSize(key string) int64 { return nullSizes()[key] }

// Command slow holds many slow uploads open at once, and meanwhile times small reads from other clients.
package main

import (
	"bufio"
	"crypto/hmac"
	"crypto/md5"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"math/rand"
	"net"
	"net/http"
	"os"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

var (
	addr   = flag.String("addr", "127.0.0.1:9000", "server host:port")
	bucket = flag.String("bucket", "bench", "bucket, which must exist")
	access = flag.String("access", os.Getenv("AWS_ACCESS_KEY_ID"), "access key")
	secret = flag.String("secret", os.Getenv("AWS_SECRET_ACCESS_KEY"), "secret key")
	conns  = flag.Int("conns", 2000, "slow uploads at once")
	rate   = flag.Int("rate", 64<<10, "bytes a second for each upload")
	size   = flag.Int("size", 1280<<10, "bytes in each upload")
	reads  = flag.Int("reads", 500, "4 KB reads a second, sent on a fixed schedule")
	pid    = flag.Int("pid", 0, "server process, for its memory")
	label  = flag.String("label", "", "copied to the output")
)

func mac(key []byte, s string) []byte {
	h := hmac.New(sha256.New, key)
	io.WriteString(h, s)
	return h.Sum(nil)
}

// head returns a signed request head for a body that isn't covered by the signature.
func head(method, key string, length int) string {
	path := "/" + *bucket + "/" + key
	stamp := time.Now().UTC().Format("20060102T150405Z")
	scope := stamp[:8] + "/us-east-1/s3/aws4_request"
	const signed = "host;x-amz-content-sha256;x-amz-date"
	canon := method + "\n" + path + "\n\nhost:" + *addr + "\nx-amz-content-sha256:UNSIGNED-PAYLOAD\nx-amz-date:" + stamp +
		"\n\n" + signed + "\nUNSIGNED-PAYLOAD"
	sum := sha256.Sum256([]byte(canon))
	k := mac(mac(mac(mac([]byte("AWS4"+*secret), stamp[:8]), "us-east-1"), "s3"), "aws4_request")
	sig := hex.EncodeToString(mac(k, "AWS4-HMAC-SHA256\n"+stamp+"\n"+scope+"\n"+hex.EncodeToString(sum[:])))
	return fmt.Sprintf("%s %s HTTP/1.1\r\nHost: %s\r\nX-Amz-Date: %s\r\nX-Amz-Content-Sha256: UNSIGNED-PAYLOAD\r\n"+
		"Authorization: AWS4-HMAC-SHA256 Credential=%s/%s,SignedHeaders=%s,Signature=%s\r\nContent-Length: %d\r\n\r\n",
		method, path, *addr, stamp, *access, scope, signed, sig, length)
}

// answer reads one response and returns its body and ETag.
func answer(r *bufio.Reader) ([]byte, string, error) {
	resp, err := http.ReadResponse(r, nil)
	if err != nil {
		return nil, "", err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err == nil && resp.StatusCode != 200 {
		err = fmt.Errorf("%s %.200s", resp.Status, body)
	}
	return body, strings.Trim(resp.Header.Get("ETag"), `"`), err
}

// upload sends body at the chosen rate, ten pieces a second, and checks the ETag.
func upload(key string, body []byte, wait time.Duration, tag string) error {
	time.Sleep(wait)
	c, err := net.Dial("tcp", *addr)
	if err != nil {
		return err
	}
	defer c.Close()
	if _, err := io.WriteString(c, head("PUT", key, len(body))); err != nil {
		return err
	}
	begin := time.Now()
	for sent := 0; sent < len(body); {
		n := min(*rate/10, len(body)-sent)
		if _, err := c.Write(body[sent : sent+n]); err != nil {
			return err
		}
		sent += n
		time.Sleep(time.Duration(sent)*time.Second/time.Duration(*rate) - time.Since(begin))
	}
	_, got, err := answer(bufio.NewReader(c))
	if err == nil && got != tag {
		err = fmt.Errorf("wrong ETag %q", got)
	}
	return err
}

func rss() float64 {
	b, err := os.ReadFile(fmt.Sprintf("/proc/%d/status", *pid))
	if err != nil {
		return 0
	}
	var kb float64
	_, rest, _ := strings.Cut(string(b), "VmRSS:")
	fmt.Sscan(rest, &kb)
	return kb / 1024
}

func main() {
	flag.Parse()
	body := make([]byte, *size)
	rand.New(rand.NewSource(1)).Read(body)
	sum := md5.Sum(body)
	tag := hex.EncodeToString(sum[:])
	small := body[:4096]

	c, err := net.Dial("tcp", *addr)
	if err != nil {
		log.Fatal(err)
	}
	io.WriteString(c, head("PUT", "small", len(small)))
	c.Write(small)
	if _, _, err := answer(bufio.NewReader(c)); err != nil {
		log.Fatal(err)
	}
	c.Close()

	// Reads run alone first, then with the uploads. Each lane has one connection, and times count from when a read was due.
	const lanes = 16
	var done atomic.Bool
	var failed atomic.Int64
	var first sync.Once
	fail := func(err error) { failed.Add(1); first.Do(func() { log.Print(err) }) }
	read := func(until func() bool) []float64 {
		var mu sync.Mutex
		var all []float64
		var wg sync.WaitGroup
		begin := time.Now()
		for lane := range lanes {
			wg.Add(1)
			go func() {
				defer wg.Done()
				c, err := net.Dial("tcp", *addr)
				if err != nil {
					fail(err)
					return
				}
				defer c.Close()
				r := bufio.NewReader(c)
				var took []float64
				for n := lane; !until(); n += lanes {
					due := time.Duration(n) * time.Second / time.Duration(*reads)
					time.Sleep(due - time.Since(begin))
					io.WriteString(c, head("GET", "small", 0))
					got, _, err := answer(r)
					if err == nil && string(got) != string(small) {
						err = fmt.Errorf("wrong body")
					}
					if err != nil {
						fail(err)
						return
					}
					took = append(took, float64(time.Since(begin)-due)/1e6)
				}
				mu.Lock()
				all = append(all, took...)
				mu.Unlock()
			}()
		}
		wg.Wait()
		slices.Sort(all)
		return all
	}
	quiet := time.Now().Add(5 * time.Second)
	alone := read(func() bool { return time.Now().After(quiet) })

	before := rss()
	peak := before
	var bad atomic.Int64
	var wg sync.WaitGroup
	for i := range *conns {
		wg.Add(1)
		go func() {
			defer wg.Done()
			// The starts are spread over two seconds.
			if err := upload(fmt.Sprintf("slow-%d", i), body, 2*time.Second*time.Duration(i)/time.Duration(*conns), tag); err != nil {
				bad.Add(1)
				first.Do(func() { log.Print(err) })
			}
		}()
	}
	go func() { wg.Wait(); done.Store(true) }()
	go func() {
		for !done.Load() {
			peak = max(peak, rss())
			time.Sleep(200 * time.Millisecond)
		}
	}()
	during := read(done.Load)
	time.Sleep(300 * time.Millisecond)

	at := func(v []float64, q float64) float64 {
		if len(v) == 0 {
			return 0
		}
		return v[int(q*float64(len(v)))]
	}
	json.NewEncoder(os.Stdout).Encode(map[string]any{
		"label": *label, "uploads": *conns, "uploads_failed": bad.Load(), "reads_failed": failed.Load(),
		"alone_p50_ms": at(alone, .5), "alone_p99_ms": at(alone, .99), "p50_ms": at(during, .5), "p99_ms": at(during, .99),
		"rss_before_mb": before, "rss_peak_mb": peak,
	})
}

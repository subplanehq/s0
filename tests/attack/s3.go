package main

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/md5"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/xml"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"sort"
	"strings"
)

type Key struct{ Access, Secret string }

func mac(key []byte, s string) []byte {
	h := hmac.New(sha256.New, key)
	h.Write([]byte(s))
	return h.Sum(nil)
}

func sum(b []byte) string {
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}

func escape(s string) string { return strings.ReplaceAll(url.QueryEscape(s), "+", "%20") }

type Answer struct {
	Status int
	Code   string // the S3 error code
	Head   http.Header
	Body   []byte
}

type Call struct {
	Service, Method, Path string
	Query                 map[string]string
	Head                  map[string]string
	Body                  []byte
}

const port = 9000

func newClient(p *Port) *http.Client {
	return &http.Client{Transport: &http.Transport{
		DialContext:         func(context.Context, string, string) (net.Conn, error) { return p.Dial(port) },
		MaxIdleConnsPerHost: 64, DisableCompression: true,
	}}
}

// Do sends one request to one machine, signed with that machine's clock. An error means that nobody knows what it did.
func (m *Machine) Do(ctx context.Context, k Key, c Call) (Answer, error) {
	var a Answer
	names := []string{}
	for q := range c.Query {
		names = append(names, q)
	}
	sort.Strings(names)
	for i, q := range names {
		names[i] = escape(q) + "=" + escape(c.Query[q])
	}
	query := strings.Join(names, "&")
	r, err := http.NewRequestWithContext(ctx, c.Method, "http://127.0.0.1:9000"+c.Path+"?"+query, bytes.NewReader(c.Body))
	if err != nil {
		panic(err)
	}
	service := c.Service
	if service == "" {
		service = "s3"
	}
	stamp := m.Now().UTC().Format("20060102T150405Z")
	r.Header.Set("X-Amz-Date", stamp)
	r.Header.Set("X-Amz-Content-Sha256", sum(c.Body))
	for n, v := range c.Head {
		r.Header.Set(n, v)
	}
	signed := []string{"host"}
	for n := range r.Header {
		signed = append(signed, strings.ToLower(n))
	}
	sort.Strings(signed)
	canon := c.Method + "\n" + c.Path + "\n" + query + "\n"
	for _, n := range signed {
		v := r.Header.Get(n)
		if n == "host" {
			v = r.URL.Host
		}
		canon += n + ":" + v + "\n"
	}
	list := strings.Join(signed, ";")
	canon += "\n" + list + "\n" + sum(c.Body)
	scope := stamp[:8] + "/us-east-1/" + service + "/aws4_request"
	key := mac(mac(mac(mac([]byte("AWS4"+k.Secret), stamp[:8]), "us-east-1"), service), "aws4_request")
	r.Header.Set("Authorization", "AWS4-HMAC-SHA256 Credential="+k.Access+"/"+scope+", SignedHeaders="+list+
		", Signature="+hex.EncodeToString(mac(key, "AWS4-HMAC-SHA256\n"+stamp+"\n"+scope+"\n"+sum([]byte(canon)))))
	w, err := m.client.Do(r)
	if err != nil {
		return a, err
	}
	defer w.Body.Close()
	a.Status, a.Head = w.StatusCode, w.Header
	if a.Body, err = io.ReadAll(w.Body); err != nil {
		return a, err
	}
	// CompleteMultipartUpload and CopyObject may say 200 and then fail in the body.
	if a.Status >= 300 || bytes.Contains(a.Body[:min(200, len(a.Body))], []byte("<Error>")) {
		var e struct{ Code string }
		xml.Unmarshal(a.Body, &e)
		a.Code = e.Code
		if a.Status < 300 {
			a.Status = 500
		}
	}
	if a.Status >= 500 {
		return a, fmt.Errorf("status %d %s", a.Status, a.Code)
	}
	return a, nil
}

// content is the whole body of a value: anybody who sees 16 bytes of it knows what the rest must be.
func content(val int64, size int) []byte {
	b := make([]byte, max(size, 16))
	binary.LittleEndian.PutUint64(b, uint64(val))
	binary.LittleEndian.PutUint64(b[8:], uint64(len(b)))
	x := uint64(val)*0x9E3779B97F4A7C15 + 1
	for i := 16; i < len(b); i++ {
		if i%8 == 0 {
			x ^= x << 13
			x ^= x >> 7
			x ^= x << 17
		}
		b[i] = byte(x >> (i % 8 * 8))
	}
	return b
}

func valueOf(b []byte) (int64, error) {
	if len(b) < 16 {
		return 0, fmt.Errorf("a body of %d bytes", len(b))
	}
	v, n := int64(binary.LittleEndian.Uint64(b)), binary.LittleEndian.Uint64(b[8:])
	if n != uint64(len(b)) {
		return 0, fmt.Errorf("value %d has %d bytes instead of %d", v, len(b), n)
	}
	if want := content(v, len(b)); !bytes.Equal(want, b) {
		at := 0
		for want[at] == b[at] {
			at++
		}
		return 0, fmt.Errorf("value %d of %d bytes is wrong from byte %d on", v, n, at)
	}
	return v, nil
}

func tagOf(b []byte) string  { s := md5.Sum(b); return hex.EncodeToString(s[:]) }
func md5Of(b []byte) string  { s := md5.Sum(b); return base64.StdEncoding.EncodeToString(s[:]) }
func bare(tag string) string { return strings.Trim(tag, `"`) }

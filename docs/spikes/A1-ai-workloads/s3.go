package main

import (
	"bytes"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/xml"
	"errors"
	"fmt"
	"hash/fnv"
	"io"
	"math/rand"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"
)

// Every object's bytes follow from its key, so any range can be checked
// without keeping a copy. The bytes are random and do not compress.
const patternLen = 16<<20 - 3

var pattern = func() []byte {
	b := make([]byte, patternLen+1<<20)
	rand.New(rand.NewSource(1)).Read(b[:patternLen])
	copy(b[patternLen:], b)
	return b
}()

type content struct {
	pos  int64
	left int64
}

func contentOf(key string, off, n int64) *content {
	h := fnv.New64a()
	io.WriteString(h, key)
	return &content{(int64(h.Sum64()%patternLen) + off) % patternLen, n}
}

// next returns up to n expected bytes and moves past them.
func (c *content) next(n int) []byte {
	n = int(min(int64(n), c.left, 1<<20))
	b := pattern[c.pos : c.pos+int64(n)]
	c.pos = (c.pos + int64(n)) % patternLen
	c.left -= int64(n)
	return b
}

func (c *content) Read(p []byte) (int, error) {
	if c.left == 0 {
		return 0, io.EOF
	}
	return copy(p, c.next(len(p))), nil
}

var errMismatch = errors.New("content mismatch")

type client struct {
	http           *http.Client
	base, host     string
	bucket         string
	access, secret string
}

func newClient(endpoint, bucket, access, secret string) (*client, error) {
	u, err := url.Parse(endpoint)
	if err != nil {
		return nil, err
	}
	tr := &http.Transport{MaxIdleConnsPerHost: 512, DisableCompression: true, WriteBufferSize: 256 << 10, ReadBufferSize: 256 << 10}
	return &client{&http.Client{Transport: tr}, endpoint, u.Host, bucket, access, secret}, nil
}

func mac(key []byte, s string) []byte {
	h := hmac.New(sha256.New, key)
	io.WriteString(h, s)
	return h.Sum(nil)
}

// do sends one SigV4 request. Bodies are sent as UNSIGNED-PAYLOAD.
func (c *client) do(method, key string, q url.Values, off, n int64, body io.Reader, size int64) (*http.Response, error) {
	path := "/" + c.bucket
	if key != "" {
		path += "/" + key
	}
	query := strings.ReplaceAll(q.Encode(), "+", "%20")
	req, err := http.NewRequest(method, c.base+path, body)
	if err != nil {
		return nil, err
	}
	req.URL.RawQuery = query
	req.ContentLength = size
	if size == 0 {
		req.Body = nil
	}
	now := time.Now().UTC()
	stamp, day := now.Format("20060102T150405Z"), now.Format("20060102")
	const signed = "host;x-amz-content-sha256;x-amz-date"
	canon := method + "\n" + path + "\n" + query + "\nhost:" + c.host +
		"\nx-amz-content-sha256:UNSIGNED-PAYLOAD\nx-amz-date:" + stamp + "\n\n" + signed + "\nUNSIGNED-PAYLOAD"
	scope := day + "/us-east-1/s3/aws4_request"
	sum := sha256.Sum256([]byte(canon))
	k := mac(mac(mac(mac([]byte("AWS4"+c.secret), day), "us-east-1"), "s3"), "aws4_request")
	sig := hex.EncodeToString(mac(k, "AWS4-HMAC-SHA256\n"+stamp+"\n"+scope+"\n"+hex.EncodeToString(sum[:])))
	req.Header.Set("X-Amz-Content-Sha256", "UNSIGNED-PAYLOAD")
	req.Header.Set("X-Amz-Date", stamp)
	req.Header.Set("Authorization", "AWS4-HMAC-SHA256 Credential="+c.access+"/"+scope+",SignedHeaders="+signed+",Signature="+sig)
	if n > 0 {
		req.Header.Set("Range", fmt.Sprintf("bytes=%d-%d", off, off+n-1))
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode/100 != 2 {
		msg, _ := io.ReadAll(io.LimitReader(resp.Body, 500))
		resp.Body.Close()
		return nil, fmt.Errorf("%s %s: %s %s", method, path, resp.Status, msg)
	}
	return resp, nil
}

// finish reads the rest of a response, so its connection can be reused.
func finish(resp *http.Response) ([]byte, error) {
	defer resp.Body.Close()
	return io.ReadAll(resp.Body)
}

func (c *client) put(key string, q url.Values, from *content, size int64) (etag string, err error) {
	resp, err := c.do("PUT", key, q, 0, 0, from, size)
	if err != nil {
		return "", err
	}
	_, err = finish(resp)
	return resp.Header.Get("ETag"), err
}

// get reads a range and compares every byte. It returns the time to first byte.
func (c *client) get(o op, buf []byte) (time.Duration, error) {
	start := time.Now()
	n := o.Len
	if o.Off == 0 && !strings.HasPrefix(o.Key, "models/") && !strings.HasPrefix(o.Key, "ckpt/") {
		n = 0 // whole object
	}
	resp, err := c.do("GET", o.Key, nil, o.Off, n, nil, 0)
	if err != nil {
		return 0, err
	}
	defer resp.Body.Close()
	want := contentOf(o.Key, o.Off, o.Len)
	var first time.Duration
	for {
		m, err := resp.Body.Read(buf)
		if first == 0 {
			first = time.Since(start)
		}
		for got := buf[:m]; len(got) > 0; {
			w := want.next(len(got))
			if len(w) == 0 || !bytes.Equal(got[:len(w)], w) {
				return first, errMismatch
			}
			got = got[len(w):]
		}
		if err == io.EOF {
			break
		}
		if err != nil {
			return first, err
		}
	}
	if want.left != 0 {
		return first, errMismatch
	}
	return first, nil
}

type partTag struct {
	PartNumber int
	ETag       string
}

func (c *client) multipart(o op) error {
	resp, err := c.do("POST", o.Key, url.Values{"uploads": {""}}, 0, 0, nil, 0)
	if err != nil {
		return err
	}
	body, err := finish(resp)
	if err != nil {
		return err
	}
	var init struct{ UploadId string }
	if err := xml.Unmarshal(body, &init); err != nil {
		return err
	}
	parts := make([]partTag, (o.Len+o.Part-1)/o.Part)
	errs := make([]error, len(parts))
	slots := make(chan struct{}, o.Inflight)
	var wg sync.WaitGroup
	for i := range parts {
		slots <- struct{}{}
		wg.Add(1)
		go func() {
			defer wg.Done()
			off := int64(i) * o.Part
			n := min(o.Part, o.Len-off)
			q := url.Values{"partNumber": {fmt.Sprint(i + 1)}, "uploadId": {init.UploadId}}
			etag, err := c.put(o.Key, q, contentOf(o.Key, off, n), n)
			parts[i], errs[i] = partTag{i + 1, etag}, err
			<-slots
		}()
	}
	wg.Wait()
	if err := errors.Join(errs...); err != nil {
		return err
	}
	done, err := xml.Marshal(struct {
		XMLName xml.Name  `xml:"CompleteMultipartUpload"`
		Part    []partTag `xml:"Part"`
	}{Part: parts})
	if err != nil {
		return err
	}
	resp, err = c.do("POST", o.Key, url.Values{"uploadId": {init.UploadId}}, 0, 0, bytes.NewReader(done), int64(len(done)))
	if err != nil {
		return err
	}
	body, err = finish(resp)
	if err == nil && bytes.Contains(body, []byte("<Error>")) {
		err = fmt.Errorf("complete %s: %s", o.Key, body)
	}
	return err
}

// list walks a prefix 1,000 keys at a time and checks the number of keys.
func (c *client) list(prefix string, want int64) error {
	q := url.Values{"list-type": {"2"}, "prefix": {prefix}, "max-keys": {"1000"}}
	var got int64
	for {
		resp, err := c.do("GET", "", q, 0, 0, nil, 0)
		if err != nil {
			return err
		}
		body, err := finish(resp)
		if err != nil {
			return err
		}
		var page struct {
			Contents              []struct{ Key string }
			IsTruncated           bool
			NextContinuationToken string
		}
		if err := xml.Unmarshal(body, &page); err != nil {
			return err
		}
		got += int64(len(page.Contents))
		if !page.IsTruncated {
			break
		}
		q.Set("continuation-token", page.NextContinuationToken)
	}
	if got != want {
		return fmt.Errorf("list %s: %d keys, want %d", prefix, got, want)
	}
	return nil
}

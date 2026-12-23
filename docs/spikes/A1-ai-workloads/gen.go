package main

import (
	"bufio"
	"crypto/sha256"
	"fmt"
	"io"
	"math"
	"math/rand"
	"os"
	"path/filepath"
)

// An op is one line of a trace: lane, start time in microseconds (-1 means
// "as soon as the lane is free"), verb, key, offset, length, part size, and
// the number of parts a multipart upload keeps in flight.
//
// Lanes run at the same time. Ops within a lane run in order. A lane number of
// 1000 or more marks background work, which is reported separately.
type op struct {
	Lane     int
	AtUS     int64
	Verb     string
	Key      string
	Off, Len int64
	Part     int64
	Inflight int
}

const (
	kib        = int64(1) << 10
	mib        = int64(1) << 20
	background = 1000
)

// The scale of one run. See ../A1-ai-workloads.md for where each shape comes from.
const (
	shardCount = 16
	shardSize  = 128 * mib
	smallCount = 12000
	tinyCount  = 20000
	tinySize   = 4 * kib
	rangeCount = 20000
	ranks      = 8
	rankSize   = 256 * mib
	modelSize  = 2048 * mib
	partSize   = 16 * mib
	loadChunk  = 8 * mib
	stReadRate = 505 // samples per second one accelerator asks for
	stReads    = 5050
)

func shardKey(i int) string { return fmt.Sprintf("train/shards/shard-%05d.bin", i) }
func smallKey(i int) string { return fmt.Sprintf("train/images/%03d/img-%07d.bin", i%100, i) }
func tinyKey(i int) string  { return fmt.Sprintf("train/records/%03d/rec-%07d.bin", i%100, i) }

const modelKey = "models/llm/model-00001-of-00001.safetensors"

// smallSizes draws JPEG-like sizes: log-normal with a mean near 115 KB.
func smallSizes(r *rand.Rand, n int) []int64 {
	const sigma = 0.5
	mu := math.Log(115000) - sigma*sigma/2
	out := make([]int64, n)
	for i := range out {
		v := int64(math.Exp(mu + sigma*r.NormFloat64()))
		out[i] = min(max(v, 4*kib), 2*mib)
	}
	return out
}

func generate(seed int64, tinyN int) map[string][]op {
	r := rand.New(rand.NewSource(seed))
	sizes := smallSizes(r, smallCount)
	t := map[string][]op{}

	for i := range shardCount {
		t["put-shards"] = append(t["put-shards"], op{i % 4, -1, "MPUT", shardKey(i), 0, shardSize, partSize, 2})
	}
	for i, s := range sizes {
		t["put-images"] = append(t["put-images"], op{i % 64, -1, "PUT", smallKey(i), 0, s, 0, 0})
	}
	for i := range tinyN {
		t["put-records"] = append(t["put-records"], op{i % 64, -1, "PUT", tinyKey(i), 0, tinySize, 0, 0})
	}
	t["list-records"] = []op{{0, -1, "LIST", "train/records/", 0, int64(tinyN), 0, 0}}

	for lane, i := range r.Perm(shardCount) {
		t["read-shards"] = append(t["read-shards"], op{lane % 8, -1, "GET", shardKey(i), 0, shardSize, 0, 0})
	}
	// Parquet column chunks: 6,144 rows of 1, 2, 4 or 8 bytes.
	for i := range rangeCount {
		n := int64(6144) << r.Intn(4)
		t["read-ranges"] = append(t["read-ranges"], op{i % 32, -1, "GET", shardKey(r.Intn(shardCount)), r.Int63n(shardSize - n), n, 0, 0})
	}
	for n, i := range r.Perm(smallCount) {
		t["read-images"] = append(t["read-images"], op{n % 64, -1, "GET", smallKey(i), 0, sizes[i], 0, 0})
	}
	for n, i := range r.Perm(tinyN) {
		t["read-records"] = append(t["read-records"], op{n % 64, -1, "GET", tinyKey(i), 0, tinySize, 0, 0})
	}

	rankKey := func(step, rank int) string { return fmt.Sprintf("ckpt/step-%06d/rank-%05d.pt", step, rank) }
	for k := range ranks {
		t["save-checkpoint"] = append(t["save-checkpoint"], op{k, -1, "MPUT", rankKey(1000, k), 0, rankSize, partSize, 4})
		for c := range rankSize / loadChunk {
			t["restore-checkpoint"] = append(t["restore-checkpoint"], op{k*4 + int(c%4), -1, "GET", rankKey(1000, k), c * loadChunk, loadChunk, 0, 0})
		}
	}

	t["put-model"] = []op{{0, -1, "MPUT", modelKey, 0, modelSize, partSize, 8}}
	// Tensor data starts after the safetensors header, so chunks are unaligned.
	const header = 8 + 40000
	load := func(name string, lanes, copies int) {
		for c := range copies {
			i := 0
			for off := int64(header); off < modelSize; off += loadChunk {
				t[name] = append(t[name], op{c*lanes + i%lanes, -1, "GET", modelKey, off, min(loadChunk, modelSize-off), 0, 0})
				i++
			}
		}
	}
	load("load-model-8", 8, 1)
	load("load-model-32", 32, 1)
	load("load-model-4x8", 8, 4)

	perm := r.Perm(smallCount)
	steady := func(name string, from int) {
		for n, i := range perm[from : from+stReads] {
			at := int64(n) * 1000000 / stReadRate
			t[name] = append(t[name], op{n % 64, at, "GET", smallKey(i), 0, sizes[i], 0, 0})
		}
	}
	steady("steady-reads", 0)
	steady("steady-reads-during-save", stReads)
	for step := range 2 {
		for k := range ranks {
			t["steady-reads-during-save"] = append(t["steady-reads-during-save"], op{background + k, -1, "MPUT", rankKey(2000+step, k), 0, rankSize, partSize, 4})
		}
	}
	return t
}

func writeTraces(dir string, traces map[string][]op) error {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	for _, name := range phases {
		f, err := os.Create(filepath.Join(dir, name+".tsv"))
		if err != nil {
			return err
		}
		h := sha256.New()
		w := bufio.NewWriter(io.MultiWriter(f, h))
		for _, o := range traces[name] {
			fmt.Fprintf(w, "%d\t%d\t%s\t%s\t%d\t%d\t%d\t%d\n", o.Lane, o.AtUS, o.Verb, o.Key, o.Off, o.Len, o.Part, o.Inflight)
		}
		if err := w.Flush(); err != nil {
			return err
		}
		if err := f.Close(); err != nil {
			return err
		}
		fmt.Printf("%x  %s.tsv\n", h.Sum(nil), name)
	}
	return nil
}

func readTrace(path string) ([]op, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	var ops []op
	s := bufio.NewScanner(f)
	for s.Scan() {
		var o op
		if _, err := fmt.Sscan(s.Text(), &o.Lane, &o.AtUS, &o.Verb, &o.Key, &o.Off, &o.Len, &o.Part, &o.Inflight); err != nil {
			return nil, fmt.Errorf("%s: %w", path, err)
		}
		ops = append(ops, o)
	}
	return ops, s.Err()
}

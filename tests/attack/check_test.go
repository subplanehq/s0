package main

import (
	"strings"
	"testing"
)

func history(ops ...Op) History {
	for i := range ops {
		if ops[i].Bucket == "" {
			ops[i].Bucket = plain
		}
		if ops[i].Key == "" {
			ops[i].Key = "k"
		}
	}
	return History{Ops: ops}
}

func put(val, iff int64, out string, start, end int64) Op {
	return Op{Do: "put", Val: val, If: iff, Out: out, Start: start, End: end}
}
func get(val int64, start, end int64) Op {
	o := Op{Do: "get", Val: val, If: Any, Out: Ok, Start: start, End: end}
	if val == 0 {
		o.Out = Missing
	}
	return o
}
func del(out string, start, end int64) Op {
	return Op{Do: "delete", If: Any, Out: out, Start: start, End: end}
}
func as(o Op, bucket, key, version string) Op {
	o.Bucket, o.Key, o.Version = bucket, key, version
	return o
}
func page(start, end int64, keys []string, vals ...int64) Page {
	return Page{Bucket: plain, Keys: keys, Vals: vals, Start: start, End: end}
}

func TestCheck(t *testing.T) {
	two := []Op{as(put(1, Any, Ok, 1, 2), plain, "a", ""), as(put(2, Any, Ok, 3, 4), plain, "b", "")}
	pages := func(ops []Op, p ...Page) History { h := history(ops...); h.Pages = p; return h }
	rows := func(ops []Op, v ...Version) History {
		h := history(ops...)
		h.Versions = map[string][]Version{version: v}
		return h
	}
	kept := []Op{as(put(1, Any, Ok, 1, 2), version, "a", "v1"), as(put(2, Any, Ok, 3, 4), version, "a", "v2")}
	bucketOps := func(ops ...Op) History {
		for i := range ops {
			ops[i].Bucket, ops[i].If = "b", Any
		}
		return History{Ops: ops}
	}
	for _, c := range []struct {
		name  string
		h     History
		wrong string // "" for a history that is fine
	}{
		{"plain use", history(put(1, Any, Ok, 1, 2), get(1, 3, 4), del(Ok, 5, 6), get(0, 7, 8)), ""},
		{"a confirmed write is lost", history(put(1, Any, Ok, 1, 2), get(0, 3, 4)), "no order"},
		{"an old value is read", history(put(1, Any, Ok, 1, 2), put(2, Any, Ok, 3, 4), get(1, 5, 6)), "no order"},
		{"reads go back in time during a write", history(put(1, Any, Ok, 1, 2), put(2, Any, Ok, 3, 20), get(2, 4, 5), get(1, 6, 7)), "no order"},
		{"either value may be read during a write", history(put(1, Any, Ok, 1, 2), put(2, Any, Ok, 3, 20), get(1, 4, 5), get(2, 6, 7)), ""},
		{"a deleted object comes back", history(put(1, Any, Ok, 1, 2), del(Ok, 3, 4), get(1, 5, 6)), "no order"},
		{"a refused write is seen", history(put(1, Any, Ok, 1, 2), put(2, 0, Refused, 3, 4), get(2, 5, 6)), "no order"},
		{"a write without an answer may come late", history(put(1, Any, Ok, 1, 2), put(2, Any, Unknown, 3, 4), get(1, 5, 6), get(2, 7, 8)), ""},
		{"it happens once at most", history(put(1, Any, Unknown, 1, 2), put(2, Any, Ok, 3, 4), get(1, 5, 6), put(3, Any, Ok, 7, 8), get(1, 9, 10)), "no order"},
		{"two win the same condition", history(put(1, 0, Ok, 1, 5), put(2, 0, Ok, 2, 6)), "no order"},
		{"nobody wins a condition that holds", history(put(1, 0, Refused, 1, 2)), "no order"},
		{"an unseen write explains a refusal", history(put(1, 0, Unknown, 1, 2), put(2, 0, Refused, 3, 4)), ""},
		{"a condition on an old value holds", history(put(1, Any, Ok, 1, 2), put(2, Any, Ok, 3, 4), put(3, 1, Ok, 5, 6)), "no order"},
		{"a listing is fine", pages(two, page(5, 6, []string{"a", "b"}, 1, 2)), ""},
		{"a listing misses a key", pages(two, page(5, 6, []string{"b"}, 2)), "no order"},
		{"a listing has an old value", pages(append(two, as(put(3, Any, Ok, 5, 6), plain, "a", "")), page(7, 8, []string{"a", "b"}, 1, 2)), "no order"},
		{"a listing is no snapshot", pages(two, page(1, 6, []string{"b"}, 2)), "confirmed before"},
		{"a listing invents a key", pages(two, page(5, 6, []string{"a", "aa", "b"}, 1, 7, 2)), "nobody ever wrote"},
		{"a listing is out of order", pages(two, page(5, 6, []string{"b", "a"}, 2, 1)), "out of order"},
		{"versions are fine", rows(kept, Version{"a", "v2", 2, true}, Version{"a", "v1", 1, false}), ""},
		{"a version is lost", rows(kept, Version{"a", "v2", 2, true}), "lost"},
		{"versions are in the wrong order", rows(kept, Version{"a", "v1", 1, true}, Version{"a", "v2", 2, false}), "wrong order"},
		{"a write made two versions", rows(kept, Version{"a", "v3", 2, true}, Version{"a", "v2", 2, false}, Version{"a", "v1", 1, false}), "at most 1"},
		{"a bucket with objects is dropped", bucketOps(Op{Do: "make bucket", Out: Ok, Start: 1, End: 2}, Op{Do: "put in bucket", Out: Ok, Start: 3, End: 4}, Op{Do: "drop bucket", Out: Ok, Start: 5, End: 6}), "no order"},
		{"versioning starts late", bucketOps(Op{Do: "make bucket", Out: Ok, Start: 1, End: 2}, Op{Do: "set versioning", Out: Ok, Start: 3, End: 4}, Op{Do: "put in bucket", Out: Ok, Start: 5, End: 6}), "no order"},
		{"a right outlives its end", bucketOps(Op{Do: "allow", Out: Ok, Start: 1, End: 2}, Op{Do: "forbid", Out: Ok, Start: 3, End: 4}, Op{Do: "try", Out: Ok, Start: 5, End: 6}), "no order"},
	} {
		wrong, unsure := Check(c.h)
		if len(unsure) > 0 || (c.wrong == "") != (len(wrong) == 0) || !strings.Contains(strings.Join(wrong, "\n"), c.wrong) {
			t.Errorf("%s: wrong %q, unsure %q", c.name, wrong, unsure)
		}
	}
}

func TestBodies(t *testing.T) {
	for _, n := range []int{16, 17, 1000, 70_001} {
		b := content(7, n)
		if v, err := valueOf(b); v != 7 || err != nil {
			t.Fatal(v, err)
		}
		if _, err := valueOf(b[:n-1]); err == nil {
			t.Fatal("a short body passes")
		}
		b[n-1] ^= 1
		if _, err := valueOf(b); err == nil {
			t.Fatal("a wrong byte passes")
		}
	}
}

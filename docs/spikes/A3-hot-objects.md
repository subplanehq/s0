# Spike A3: hot objects

**Date:** 2026-12-23

**Question:** can thousands of clients read one model file without overloading its machines, and without stale reads?

**Answer:** yes at the size s0 targets first, with two design rules. Spread each large object over many placement groups, and let waiting reads share one freshness check. Two of six marks were missed: throughput per machine drops at 1,000 machines, and at 16 machines 49% of line rate reaches clients against a mark of 50%.

Everything here is **modelled**. No cluster was run.

## Setup

- 2,000 clients read one 16 GB object in 8 MiB ranges. Each GET goes through a random gateway. 25 GbE, 8+4 code, 64 MiB blobs, seed 1.
- [`hot.py`](A3-hot-objects/hot.py) adds up outgoing bytes per machine. The busiest one sets the speed. It leaves out CPU, queueing and client limits, and assumes full bandwidth between racks.
- [`fresh.py`](A3-hot-objects/fresh.py) searches every reachable state of one key, one gateway, one leader change, 4 GETs and 3 writes.
- [Marks](A3-hot-objects/pass-marks.md) were committed before the first run. The owner has not approved them.

```sh
cd docs/spikes/A3-hot-objects
python3 fresh.py    # 3 s
python3 hot.py      # 40 s, needs numpy
```

## Result

Share of line rate that reaches clients ([full output](A3-hot-objects/hot.txt)):

| Design | 16 machines | 64 | 100 | 1,000 |
|---|---|---|---|---|
| Whole object in one placement group | 35% | 11% | 7% | 1% |
| **One group per 64 MiB, no cache** (recommended) | **49%** | **41%** | **41%** | **22%** |
| Plus 2 GB cache, clients start together | 99% | 95% | 93% | 39% |
| Plus 2 GB cache, starts spread over one load time | 56% | 48% | 48% | 26% |

The recommended design delivers 25 GB/s at 16 machines, 82 at 64 and 127 at 100. With one placement group the cluster stops at about 23 GB/s, however many machines it has.

| Mark | Result, recommended design | |
|---|---|---|
| H1 Per machine at least 80% of 16 machines | 84% at 100, **45% at 1,000** | **Missed** at 1,000 |
| H2 At least 50% of line rate | **49%, 41%, 22%** at 16, 100, 1,000 | **Missed** |
| H3 Checks at most 25% of the leader at 64 machines | 24.6% with sharing, 302% without (27 KB ranges) | Pass, no margin |
| H4 Never stale | No wrong read in 236,169 states. 6 of 6 planted bugs caught | Pass |
| H5 One of 16 machines dead: at least 80% | 94% | Pass |
| H6 At most 2 GiB of cache | None used | Pass |

### Why the marks were missed

- **About half is the ceiling without a cache.** Most bytes leave a machine twice: once from storage to the gateway, once to the client.
- **At 1,000 machines, 16 GB is too few pieces.** Its 239 blobs load some machines several times more than others. A 160 GB model, run with 500 clients, reaches 35%. Blobs of 8 MiB reach 36%, but need eight times the metadata, so 64 MiB stays.
- **A cache doubles speed only in lockstep.** If starts are spread out, a cache helps only once it holds a large part of the model.

## The two rules

1. **One placement group per blob, and blobs of at most 64 MiB.** The core design already does this.
2. **A gateway has one leader check in flight. It carries every key waiting at that moment.** A GET may join only a check that has **not been sent yet**. Bytes leave only after the check returns, and cached bytes are found by blob ID.

This needs no leases or invalidation. H3 assumes a 200 µs round trip, which is a guess. A faster network allows more checks: at 100 µs the ceiling doubles.

The model broke in 8 to 12 steps when a GET joined a check already sent, trusted the previous answer, looked up bytes by key, asked a deposed leader, met a reused blob ID, or sent bytes early.

## Decision

- Build the two rules, and share identical fetches that are already in flight.
- **No data cache in the gateway at first.** The gain is at most about 2x, and only for clients in lockstep. It can be added later with no format change.
- For very large fleets, spread the model between clients. Meta's Owl served [about 95% of bytes from peers and caches](https://www.cs.princeton.edu/courses/archive/fall22/cos418/papers/owl.pdf).

**Rejected:** extra copies of hot objects (a second placement rule for the same 2x), time-based leases, and redirecting clients to storage machines.

## Limits

- An early version of `hot.py` overstated the cache by counting how long chunks stay in memory wrongly. Fixed before these numbers.
- The freshness model has one key and one gateway. It takes Raft's own leadership check as correct ([spike 3](03-protocol-models.md) covers that).
- A client that reads a file in several ranges while someone overwrites it can mix versions, on S3 too. Loaders should send `If-Match`.

**Reopen if:** s0 targets more than about 100 machines, clients in lockstep prove common, or a cluster test disagrees.

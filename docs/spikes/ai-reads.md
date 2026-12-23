# AI read path checks

**Date:** 2026-12-23

**Question:** can s0 protect reads during a checkpoint, and what causes the extra disk reads seen in [spike A1](A1-ai-workloads.md)?

**Answer:** low thread priority for upload work removes the processor half of the delay at no cost. **The disk half is not solved:** this cloud disk stalls reads for 10 to 30 ms whenever something writes. Read-ahead is not the cause of A1's extra reads.

## Setup

- Cloud VM, 4 virtual Xeon cores at 2.1 GHz, 15 GB memory, one virtual disk, ext4 with `nobarrier`.
- [`mix.c`](ai-reads/mix.c) does one storage machine's disk and CPU work, with no network or S3. It is C, so it tests a mechanism and is not an s0 result.
- Reads: 505 per second of 128 KiB on a fixed schedule. Writes: 8 streams doing MD5, CRC32, 8+4 coding, and direct disk writes with syncs.
- [Marks](ai-reads/pass-marks.md) were committed first. The owner has not approved them. Raw output is in [results/](ai-reads/results/).

```sh
cd docs/spikes/ai-reads      # needs libisal-dev, libssl-dev, 11 GB
gcc -O3 -march=native mix.c -lisal -lcrypto -lpthread -o /tmp/mix
./run.sh DIR /tmp/mix "alone free nice+small nice+paced"
python3 ra.py DIR/r          # root
python3 budget.py            # arithmetic only
```

## Result (measured)

Processor only, disk writes switched off, two runs:

| | Read p99 | Upload work done |
|---|---|---|
| Normal priority | 4.25, 4.25 ms | 2,532, 2,559 MB/s |
| **Upload threads at nice 19** | **0.50, 0.56 ms** | **2,621, 2,515 MB/s** |

With disk writes, the three rounds of `mix3.txt`:

| | Read p50 | Read p99 | Checkpoint speed |
|---|---|---|---|
| Reads alone | 0.4 ms | 0.65 to 0.84 ms | |
| No limits | 3 ms | 26 to 34 ms | 1,605 to 1,620 MB/s |
| Nice 19, one 256 KiB write at a time | 0.3 to 0.4 ms | 22 to 27 ms | 610 to 824 MB/s |
| Nice 19, write rate falls when reads slow down | 0.35 to 0.37 ms | 7.5 to 17 ms | 284 to 416 MB/s |

- **Small, limited writes fix the typical read, not the slowest 1%.** Stalls remained without syncs, without CPU work, and at a quarter of the speed. The likely cause is the shared cloud disk (guess).
- **Writes through the page cache were far worse:** read p99 of 2.8 to 3.8 s. Blob writes should use direct I/O.
- "No limits" ranged from 412 to 1,620 MB/s between sessions, so compare only within one table.

| Mark | Result | |
|---|---|---|
| R1 Read p99 at most 3x its value alone | 12x at best | **Missed** |
| R2 At least 70% of free checkpoint speed | 23% with that setting | **Missed** |
| R3 Read-ahead off gives at most 1.5x | 1.11x, but the **default is already 1.14x** | Pass, but the theory is wrong |

A1 saw 4.7x on RustFS and SeaweedFS and guessed at read-ahead. Plain random reads don't show it, so the cause is probably in those servers or their file layout. It is still unknown.

## Decision

- Run upload hashing and coding on low-priority threads, write blobs with direct I/O in pieces of 256 KiB or less, and limit writes in flight per disk.
- Rebuild a late chunk from other shards. If each disk stalls 3% of the time independently (a guess), late reads fall from 3% to under 0.001% (derived). If a checkpoint stalls all disks at once, this helps much less.
- Don't slow writes down based on read delay yet. It cost three quarters of the speed here and still missed.

**Architecture changes:** see [the AI performance page](../ai-performance.md).

**Reopen if:** a real NVMe drive is available. Run this first on it: it decides whether R1 is reachable.

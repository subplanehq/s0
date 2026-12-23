# 02 Data plane: getting bytes onto redundant media and back

Lens: dataplane. Date: 2026-12-23. Design analysis only: no cluster, hard disk or power-loss NVMe was available.
Labels: **[source]** opened, see section 7. **[derived]** arithmetic. **[measured]** a script I ran (a model or simulation, not hardware). **[judgment]** opinion.

## 1. Verdict

1. Append-only segments and data-then-metadata commit are right. The per-object reservation is not: it adds a round trip, and as written it does not close the cleanup race.
2. "Copy to an SSD log, then erasure code" writes 5.4 bytes per logical byte on 12+ machines before any compaction. That already fails spike 3's own 3x limit (3.9x the protected size).
3. Choose **gateway-owned segments with variable-width coded rows**: one write path for all sizes, with 4 to 11 shards per row.
4. Add a **parallel staged commit** for bodies up to about 1 MiB only after the plain protocol is modelled.
5. 128 KB is an NVMe number. Hard disk pools should send objects up to about 8 MiB through SSD.

## 2. Flaws found

| # | Flaw and failing scenario | Severity | Fix |
|---|---|---|---|
| F1 | **The fence is not checked where the commit happens.** G1 reserves R, writes shards, pauses 10 minutes. The cleaner sees R expired, finds no metadata reference, frees the bytes. G1 resumes and commits in key range K. K does not know R expired, so it accepts. The object is confirmed and its bytes are gone (promises 1, 6). Storing R in range K fixes this but costs a Raft commit per PUT | Fatal as written | Deny-on-collect (section 3, B) |
| F2 | **Expiry needs a clock.** 5.2 says clocks never decide, but 5.5 lets one | Serious | Fence by writer number, never by time |
| F3 | **The small-object path breaks its own pass mark.** Surviving 3 losses at confirmation needs 4 log copies, not "several". 4 + 1.375 = 5.375 bytes per logical byte, or 3.9x the protected size **[derived]**. On 4+2: (3 + 1.5) / 1.5 = 3.0x, still not "under 3x" | Serious | Code directly in rows; restate the mark |
| F4 | **No one owns offsets.** Gateways A and B append to one placement group. A gets [0, 1 MB), B gets [1, 2 MB). B commits, A dies. Shard files now have holes and different tails, and recovery cannot tell a hole from a torn write. A shared allocator adds a hop and a failover path | Serious | One writer per segment |
| F5 | **Compaction does rewrite metadata.** Repair does not, but moving an object means a conditional metadata write. For a 4 KB object: about 5.8 KB of data I/O, against 150 B x 7 copies = 1 KB of Raft log, or 11.5 KB if the key store amplifies 10x (assumed) **[derived]**. Metadata I/O can exceed data I/O | Serious | Stable slot addresses (section 3) |
| F6 | **Waiting for all 11 shards.** If each node is slow 1% of the time, 10.5% of PUTs are slow. Confirming at 10 of 11 breaks promise 1, because only 2 losses are survivable | Serious | One spare: any 11 of 12 gives 0.6% **[measured, binomial model]** |
| F7 | **5 KB objects coded alone on 8+3** become 11 shards of 640 B, each a 4 KB page: 45 KB, 9x, 11 device writes **[derived]** | Serious if reached | Never split below the chunk size |
| F8 | **HDD cut.** A 128 KB object coded straight to HDD costs 11 seeks for 16 KB each: 133 disk-ms, 0.5% transfer efficiency **[derived]** | Serious on HDD | SSD first up to about 8 MiB |
| F9 | **A failed sync can look healthy.** On ext4 and XFS, the page is marked clean and keeps the new content in memory **[source: fsync]**. A buffered scrub then reads good data from RAM while the disk holds old bytes. `SimFs` documents a fault that drops the pages, not this one **[source: std/sim/fs.blood:9-14]** | Serious | Evict the disk on first error; scrub with direct I/O |
| F10 | **`sendfile` skips verification.** Bytes go from page cache to socket unchecked | Serious if used to clients | Use it only node to gateway; the gateway verifies |
| F11 | **"Compaction waits for running reads"** needs a cluster-wide reader list, and a slow 5 GB download can block it for hours | Minor | Readers hold pins on storage nodes. A lost pin aborts the read; it never returns wrong bytes |

**Is the reservation worth it?** No. It costs 50 µs if held in memory, 140 µs if Raft-durable, on a 235 µs floor: 21% or 60% extra **[derived]**. Tectonic does send reservations, but for a different reason: it asks 19 nodes and writes to the first 15 that accept, to dodge slow nodes, for 72 MB blocks **[source]**. For small blob appends it uses a single appender per block, as proposed here **[source]**.

## 3. Architecture options

### A. Replicated log, then erasure code (README, hardened)
Append to m+1 copies, seal, code the whole segment later.

- **Evidence:** the industry default. Azure keeps 3 copies until an extent seals, Apple's McQueen 5. Tectonic replicates small appends because coding each would take 14 I/Os instead of 3 **[source]**.
- **Cost:** 5.4x bytes before compaction, a second trip over the network, two formats and a conversion state machine.
- **Fails when:** SSD bandwidth or wear is the limit. **Blood fit:** good.

Morph (SOSP'24) keeps one replica plus a coded stripe and reports 50-60% less ingest and conversion I/O **[source]**. It is the best upgrade of A if B fails.

### B. Gateway-owned segments with coded rows (recommended)

- **Ownership.** A gateway opens segments under a writer number fenced by storage nodes. It assigns offsets from memory. Opening is paid once per segment, not per object.
- **Rows.** Each flush is one row: *n* data chunks (1 to 8) plus 3 parity, on n+3 machines. Missing data chunks count as zero, so any *n* of the n+3 rebuild the row. A lone 4 KB object uses 4 machines, exactly like four copies. Under load rows fill up.

| Data chunks in row | 1 | 2 | 4 | 8 |
|---|---|---|---|---|
| Bytes stored per logical byte | 4.0 | 2.5 | 1.75 | 1.375 |

- **No timer.** Requests that arrive during one flush form the next. On power-protected NVMe (about 130 µs), a gateway needs roughly 50,000 PUT/s to average 6-7 objects per row, and at 10,000 it stays near 1 **[derived]**. **So for tiny objects at modest load B writes 4x, the same as A, and repacks later.** B's large gain is at 32 KB and up, on slow-sync SSDs, and on busy gateways.
- **Objects are not split below a chunk.** On HDD, use 1 MiB chunks: a 1 MiB GET costs 16 disk-ms in one shard against 100 disk-ms in eight, about 6x more GETs per disk **[derived]**. f4 uses 1 GB blocks for the same reason **[source]**. On flash, chunks of 16-64 KB let mid-size objects fill a row alone.
- **HDD pools.** Rows land on SSD. After sealing, each machine copies its own shard file to its own disk: no network, no re-encoding.
- **Slow nodes.** Segments open with 12 members. If one chunk is late, send that chunk to the spare. Confirm when all n+3 distinct chunks are durable. On a 12-machine cluster with one machine down there is no spare, so the tail returns.
- **Large-object memory.** Send data chunks as they arrive and accumulate only parity: 3 chunks per upload, not 11. For 2,000 uploads at 256 KiB: 1.5 GiB against 5.4 GiB **[derived]**.
- **Deny-on-collect replaces reservations:**
  1. A live gateway, when it seals a segment, lists blobs it never tried to commit. Those are free. Commits with an unknown outcome go through step 3.
  2. If a gateway is gone, storage nodes first fence its writer number.
  3. For each remaining unreferenced blob, the cleaner proposes `Deny(blob)` to the range named in the blob's header.
  4. Raft order decides. Commit first: Deny returns "live". Deny first: the late commit fails and the client gets a retryable error.
  5. Denials can be dropped once that range has applied the closure of that writer number.

  Cost: nothing per PUT, one small commit per orphan. Condition: a blob belongs to one key, so `CopyObject` must copy bytes.
- **Stable addresses.** Metadata stores `(segment, slot, blob ID)` plus a physical hint. Compaction keeps the slot and changes one segment record. A stale hint fails the blob ID check and costs one extra read. The price is a slot index per segment, and forwarding records when segments merge.
- **Segment table.** 100 machines x 100 TB is 0.85 million segments of 1 GiB shards; 1,000 x 200 TB is 17 million, or 3.4 GB at 200 B each **[derived]**. Keep it in ordinary metadata ranges, not the single control group.

**What fails B:** a slot index or row descriptors that prove too heavy, or a degraded read of a small object needing up to 8 reads rather than 1. I found no production object store that publishes this exact row design, so it carries more risk than A.
**Blood fit:** needs a Reed-Solomon encoder with zero-filled inputs; otherwise the same as A.

### C. Parallel staged commit (add-on to A or B)
Send data and a `STAGED` metadata record together. The object exists when the record **and** all listed chunks are durable. A later record makes it explicit. CockroachDB does this to cut commit from two consensus rounds to one **[source]**.

- **Buys:** 235 to 140 µs on power-protected NVMe; 5.8 to 2.9 ms on a consumer SSD **[derived]**.
- **Costs:** a reader that meets `STAGED` must ask the storage nodes. Recovery must block missing chunks from arriving late before it aborts. One more background commit per PUT.
- **Limit:** checksum and ETag must be known first, so small bodies only.
- **Fails when:** the recovery path has a bug. It is the hardest piece here.

### D. Data in the consensus record
One commit, one place.

- **Buys:** the same 1-commit PUT as C, and a GET with no data read: about 100 µs against 230 **[derived]**.
- **Costs:** 7 full copies on 12+ machines, in the log and again in the key store. A 4 KB object uses 28 KB of permanent SSD, against 5.5 KB.
- **Limit:** about 1 KB on 7 copies, 4 KB on 3 copies **[judgment]**.
- **Variant:** CRaft sends coded fragments through Raft, but still needs full copies to stay available **[source]**.

### E. Per-object extents, metadata beside data (MinIO, BlueStore)
Each object gets its own shards in place, with no log. MinIO inlines shards up to 128 KiB in `xl.meta`, or 16 KiB when versioned. Crimson prefers in-place allocation on fast NVMe because log-structured updates "aren't worth the overhead" **[source]**.

- **Buys:** no compaction, instant space reuse. **This is the strongest rival on all-NVMe with objects of 32 KB and up.**
- **Costs:** 9x for 5 KB objects, one index update per shard, poor on HDD.
- **What B takes from it:** when a row holds one object, deleting it frees the row by punching a hole. ByteDance cut logical write amplification 32% by mixing discard with compaction **[source]**.
- **Warning:** MinIO's write quorum is only *k* shards when parity is below *k* **[source: erasure-object.go:1336-1341]**. If drives fail mid-write, a PUT can succeed with no spare shard. Disclose that when benchmarking.

### Cost per operation
12+ machines, 8+3, 7 metadata copies. Bytes exclude the client leg. RT = serial round trips inside the cluster.

| PUT | RT | Bytes on the wire | Device writes before confirming | Syncs | Total bytes stored + rewritten |
|---|---|---|---|---|---|
| README, under 128 KB | 4 (5 if Raft-durable) | 4x, then ~1.25x | 4 + 7 | 11 (18) | 5.4x |
| README, 128 KB and up | 4 (5) | 1.375x | 11 + 7 | 18 (25) | 1.375x |
| B, lone small object | 3 | 4x | 4 + 7 | 11 | 4x, 5.4x if repacked |
| B, full row or large object | 3 | 1.375x | (11 + 7) shared by row | 18 per row | 1.375x |
| B + C | 2 | same as B | same, + 7 later | same | same as B |
| D | 2 | 7x | 7 | 7 | 7x, times key-store rewriting |
| E, MinIO-style 8+3 | 2+ (lock, then write) | 1.375x | 11 (inline) or 22 | 11 or 22 | 9x at 5 KB, 1.375x from 32 KB |

Every GET is 3 RT: two to confirm the leader, one for data. **Issue the data read in parallel, using a cached location.** Blobs never change, so a wrong guess is discarded safely. This makes it 2.

| Latency floor | 4 KB | 128 KB | 1 MB | 64 MB | 1 GB |
|---|---|---|---|---|---|
| PUT README, reservation in memory | 285 µs | 338 µs | 741 µs | 29.8 ms | 473 ms |
| PUT README, reservation in Raft | 375 µs | 428 µs | 831 µs | 29.9 ms | 473 ms |
| PUT B | 235 µs | 288 µs | 691 µs | 29.8 ms | 473 ms |
| PUT B + C | 140 µs | 148 µs | 551 µs | (n/a) | (n/a) |
| PUT B, consumer SSD | 5.8 ms | 5.8 ms | 6.2 ms | 35 ms | 478 ms |
| Data phase only, direct to HDD | 12 ms | 12 ms | 12.6 ms | 46 ms | 549 ms |
| MD5 alone, one core | 5 µs | 168 µs | 1.3 ms | 86 ms | 1.38 s |
| GET NVMe, serial / speculative | 231 / 131 µs | 274 / 174 µs | 580 / 480 µs | 21.7 ms | 344 ms |
| GET HDD, one shard / eight | 12 / 12 ms | 13 / 12 ms | 16 / 13 ms | 281 / 46 ms | 4.3 / 0.55 s |

**[derived]** from: 50 µs round trip and 12 ms seek + rotation **[judgment]**; 40 µs for a 16 KB write + `fdatasync` on an Intel P5520, 2.78 ms `fdatasync` on a Samsung 990 Pro **[source]**; 250 MB/s HDD (Exos X20: 285 maximum **[source]**); 25 GbE as 3.125 GB/s. CPU and queueing are excluded, so real numbers will be higher.

**Reading the table:** protocol choice matters below 1 MB. From 1 MB, MD5 (0.78 GB/s, README) costs more than disk and network together, and no storage design fixes that.

### Compaction
Greedy cleaning, uniform random overwrites **[measured, simulation]**. Bytes per *protected* byte:

| Space in use | 50% | 70% | 80% | 90% | 95% |
|---|---|---|---|---|---|
| Rows (B, full) | 1.25 | 1.9 | 2.7 | 5.1 | 10.0 |
| README (4 copies, then code) | 4.2 | 4.8 | 5.6 | 8.0 | 12.9 |

- The "under 3x" mark is reachable only by B with mostly full rows, and only up to about 80% full. Lone 4 KB objects miss it in B too. Multiply by the SSD's own amplification.
- Skewed overwrites without hot/cold separation were slightly worse (5.8 at 90%). Separate segments by age and expiry date.
- One shard cannot be compacted alone, because parity covers its neighbours. Compaction reads live data, re-encodes and writes a new segment.
- FDP drives keep device amplification near 1 when lifetimes are separated **[source]**. Support them later as a hint.

### Reads, checksums, I/O mode
- **Checksum block:** 16 KiB CRC32C for objects over a chunk, 4 B each (0.02%). Whole-chunk checksums below that. Mix the blob ID and block number into the CRC to catch misplaced writes.
- **Hedged reads:** ask for the data shards, add a parity read after about p95. Any 8 of 9 cuts slow reads from 7.7% to 0.34% at 1% slow nodes **[measured, model]**.
- **Cache:** use the page cache on storage nodes, plus a small gateway cache keyed by blob ID, which needs no invalidation.
- **Direct I/O:** start buffered on preallocated files with `fdatasync` (Blood has both). Move the *write and scrub* paths to `O_DIRECT` through a small `ffi` package. The reason is error semantics and avoiding memory pressure, not speed. Direct I/O still needs the flush.

### Durability at confirmation, stated exactly
At confirmation, n+3 chunks of the object's row are durable on n+3 different machines, and its metadata is durable on at least 4 of 7. Any 3 machine losses leave at least *n* chunks and one metadata copy. If fewer than n+3 machines are healthy, confirm only with at least n+1, flag it, and repair it first. A *slow* node is not an excuse to confirm early.

## 4. Recommendation

| Workload | Fastest |
|---|---|
| Up to 1 KB | D |
| 1 KB to 1 MB PUT | B + C |
| 32 KB and up, all-NVMe, heavy overwrite | E, closely followed by B with hole punching |
| Over 1 MB | B, or the README path: equal, network- or MD5-bound |
| Anything on HDD | B through SSD |

**Choose B**, with D up to 1 KB and hole punching for single-object rows. Design the metadata record so C can be added, and ship C only if its model passes. A stays the fallback: "always one data chunk, code at seal" turns B into A without changing ownership, commit or cleanup.

**Reject:** per-object reservations; confirming at 10 of 11; a shared allocator per placement group; CRaft; ZNS-only design; encoding on a storage node, which adds a hop and re-sends the body.

## 5. Spikes

| Spike | Smallest experiment | Pass mark | Needs | Flips |
|---|---|---|---|---|
| **2a. Cleanup race** (change spike 2) | Model README reservations against deny-on-collect, with a paused gateway, range split and dead writer | README version yields F1; the other has no violation; removing any one step is caught | This machine | Reservation or not |
| **2b. Staged commit** (new) | Add `STAGED`, reader resolution, late chunks, competing conditional writes | No violation, all mutants caught | This machine | C ships or not |
| **3a. Row engine** (split from 3) | 12 directories, A and B at 4, 32, 128 KB and 1, 16, 64 clients. Count bytes, writes, syncs | B writes at most 60% of A's bytes at 32 KB, and never more than A | This machine (counts, not cluster latency) | B or A |
| **3b. Address stability** | Compact 10 million 4 KB objects with slots and with per-object updates | Slots write under 20% of the metadata bytes, and at most 5% of reads need a second lookup | This machine | Slot index or not |
| **3c. HDD cut** | Mixed PUT/GET, SSD-first limit 128 KB to 32 MB | Choose the limit where HDD busy time stops falling | One spare machine with an HDD | 8 MiB default |
| **3d. Failed sync** | Inject write errors under ext4 and XFS in a VM; buffered then direct scrub | Direct scrub finds every bad block | This machine, QEMU | Direct I/O package |
| **5a. Slow node** (add to 5) | `SimNet` with 1% slow nodes: 11/11, 11 of 12 | p99 within 1.5x of p50 with a spare | Simulation, then 12 machines | Spare member |

- **Spike 1:** test on a power-protected SSD as well. This machine's consumer drive may make sync dominate every small PUT.
- **Order:** 2a before everything. 3a and 3b before spike 4, because they set metadata write volume.
- **Drop:** memory mapping from spike 3. I/O errors arrive as signals, and page faults block Blood's threads **[judgment]**.

## 6. Challenges to fixed decisions

- Decision 5 ("small writes go to SSD") should define "small" per pool: about 8 MiB for HDD, not 128 KB.
- **Pass marks (owner's approval needed):** spike 3's "under 3x" must name the space utilization. Suggested: under 3x at 75% full, counting bytes written by s0, excluding the drive's own amplification.
- **Promise 6** and clock-free safety conflict for a paused reader. Suggested wording: a running read either finishes with correct bytes or is cut off, never wrong.

## 7. Sources

**Papers opened (none read in full; most by searching the text for the relevant passages):** [ShardStore](https://www.cs.utexas.edu/%7Ebornholt/papers/shardstore-sosp21.pdf), [Haystack](https://www.usenix.org/legacy/event/osdi10/tech/full_papers/Beaver.pdf), [f4](https://www.usenix.org/system/files/conference/osdi14/osdi14-paper-muralidhar.pdf), [Tectonic](https://www.usenix.org/system/files/fast21-pan.pdf) §5, [Azure Storage](https://sigops.org/s/conferences/sosp/2011/current/2011-Cascais/printable/11-calder.pdf) §4, [Azure LRC](https://www.usenix.org/system/files/conference/atc12/atc12-final181_0.pdf), [Ambry](https://dprg.cs.uiuc.edu/data/files/2016/ambry.pdf), [fsync failures](https://www.usenix.org/system/files/atc20-rebello.pdf), [LFS](https://people.eecs.berkeley.edu/~brewer/cs262/LFS.pdf), [CRaft](https://www.usenix.org/system/files/fast20-wang_zizhong.pdf), [Morph](https://par.nsf.gov/servlets/purl/10571864), [McQueen, FAST'26](https://www.usenix.org/system/files/fast26-baron.pdf), [DisCoGC, FAST'26](https://www.usenix.org/system/files/fast26-bian.pdf), [FDP on real drives, 2026](https://arxiv.org/pdf/2610.02676).

**Code and docs:** [MinIO](https://github.com/minio/minio) (`erasure-object.go`, `xl-storage.go:60`, `storage-class.go:275`; archived), [3FS design notes](https://raw.githubusercontent.com/deepseek-ai/3FS/main/docs/design_notes.md), [Crimson SeaStore](https://docs.ceph.com/en/latest/dev/crimson/seastore/), [BlueStore settings](https://docs.ceph.com/en/latest/rados/configuration/bluestore-config-ref/), [SeaweedFS erasure coding](https://github.com/seaweedfs/seaweedfs/wiki/Erasure-Coding-for-warm-storage), [CockroachDB parallel commit RFC](https://raw.githubusercontent.com/cockroachdb/cockroach/master/docs/RFCS/20180324_parallel_commit.md), [Colossus stateful protocol](https://cloud.google.com/blog/products/storage-data-transfer/how-the-colossus-stateful-protocol-benefits-rapid-storage), [Brooker on coding and tails](https://brooker.co.za/blog/2023/01/06/erasure/), [SSD sync latency tests](https://smalldatum.blogspot.com/2026/01/ssds-power-loss-protection-and-fsync.html), [Exos X20 data sheet](https://www.seagate.com/files/www-content/datasheets/pdfs/exos-x20-channel-DS2080-2111US-en_US.pdf). Blood 0.0.19: `std/os.blood:283-290`, `std/sys/advise.blood`, `std/sys/fs/os.blood:32`.

**Scripts:** `model.py` and `gc.py` in the session scratchpad (`.../scratchpad/dataplane/`), run with `nice -n 19 python3 -I <file>`. That directory is temporary.

**Not verified:** Colossus internals beyond Google's blog; the BlueStore SOSP'19 paper (download failed); BlobSeer (not read); current RustFS internals; real NVMe, HDD or network latency on s0's target hardware; the 10x key-store amplification in F5; every number for B, C and slot addressing, which are arithmetic, not a prototype.

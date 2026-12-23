# 03: Metadata

Lens: metadata. Date: 2026-12-23. `N` = one network round trip, `F` = one disk sync, `m` = machine losses survived.

## 1. Verdict

1. Range partitioning is right. **One full Raft group per range is not the best way to replicate it.**
2. Recommended: **sealed-log tablets**. Each key range has one owner, a small quorum log makes writes durable, and sorted tables live in s0's own data plane. Only the control group runs consensus.
3. Commit cost equals Raft (2N + 1F). SSD writes fall about 2.7–4×, stored copies fall from 7 to about 2.4, and idle ranges cost nothing.
4. Tolerating `m` losses needs `m+1` synced copies, not `2m+1`. The extra copies buy unaided availability, not durability.
5. Runner-up: multi-Raft with 4–10 GB ranges, log-only replicas and machine-level heartbeats. Spike 2 should decide between them.

## 2. Flaws found in the README

| # | Flaw and scenario | Severity | Fix |
|---|---|---|---|
| 1 | **The size check hides the worst case.** The README only divides by 1,000 machines. At 100 machines, 100B × 400 B × 7 copies is 10,938 replicas and 2.8 TB of metadata SSD each. At 40 machines it is 27,344 replicas and 7 TB [derived]. YugabyteDB documents 0.4 vCPU and 800 MiB per 1,000 replicas [source: Y1], so that is about 4.4 vCPU and 8.5 GiB while idle [derived]. | Serious | Bigger ranges, no per-range heartbeats, fewer full copies |
| 2 | **Seven full copies multiply writes.** With an assumed LSM write amplification of 10, a 500 B record costs 7 × (1 log + 10 LSM) × 500 = 38.5 KB of SSD writes [derived]. | Serious | Replicate the log, erasure code the tables |
| 3 | **A small object costs up to three metadata commits**: the PUT, the move from SSD log to packed segment, then each compaction move (5.3). | Serious | Put the body in the same log record. Write the table entry only after packing, so it holds the final location |
| 4 | **Spike 3's write budget is already spent.** For a 4 KB object at 8+3, four log copies plus 1.375 coded is 5.4× raw. The limit, 3 × 1.375, is 4.1×, before compaction or metadata [derived]. Option A misses it too, at 6.4× with five log copies. | Serious | Restate the mark for small objects, or erasure code log batches |
| 5 | **Deletes break the listing target.** Delete 10M keys under `logs/`, then list `logs/`. The LSM scans up to 10M tombstones to return nothing, far over 50 ms. Old versions do the same. | Serious | Separate "current" and "history" keyspaces inside a range. Cap scan work per request and return a short page with a token. S3 allows fewer keys than asked for [source: S2] |
| 6 | **"All versions of one key stay in one range" makes an unsplittable range.** 10M versions × 400 B is 4 GB in a 256 MB range [derived]. AWS itself throttles buckets holding objects with millions of versions [source: S3]. | Serious | Let history split by (key, version). Only the current record must be on one owner |
| 7 | **Retried conditional writes lie.** PUT `If-None-Match: *` commits, the leader dies before replying, the gateway retries internally and gets 412. The client is told it lost a race it won. | Serious | Store a request nonce in the record. A retry that finds its own nonce returns success. If it can't tell, it reports "unknown", never 412 |
| 8 | **The control group's copy count is never stated.** Every object pointer resolves through its placement map. With 3 voters at the 12+ tier, 3 losses can destroy the map, and with it access to everything. | Serious | At least 3/5/7 voters by tier. Also write placement group and epoch on every disk, so the map can be rebuilt by scanning |
| 9 | **Growing a tier copies all metadata.** Going from 5 to 7 copies with 10B objects writes 8 TB [derived]. | Minor | In option A only the next log segment gets wider |
| 10 | **Listing across ranges is undefined.** | Minor | See 3.4 |

**Is 400 B realistic?** Yes as a mean, not as a limit. My field count gives about 200 B for a lean record with a 90 B key, and about 460 B with a 150 B key, wrapped encryption key and SHA-256 [derived]. I found no published key-length data. Tags push the maximum to about 20 KB [derived from S4, S5], and a 10,000-part list is about 450 KB at an assumed 45 B per part. Plan for 300–900 B, or 30–90 TB before copies.

**Is 256 MB sensible?** It is TiKV's current default, raised from 96 MiB in v8.4 [source: T1]. Others are larger: CockroachDB 512 MiB [source: C1], YugabyteDB 10 GiB in its high phase [source: Y2]. Small ranges mainly make moves quick. If a move copies no tables, 4 GB is fine, and 100B objects need about 10,000 ranges.

**What others learned about idle groups**
- TiKV hibernates idle regions by default [source: T1], and warns that a busy Raftstore adds hundreds of milliseconds of wait [source: T2].
- CockroachDB moved to machine-level "store liveness", specified in TLA+ [source: C2]. Its older single liveness range could cause an indefinite outage [source: C3].
- Spike 4's mark (1,000 idle groups under 5% of a core) is 8× better than YugabyteDB documents, so it needs machine-level heartbeats.

## 3. Architecture options

### 3.1 Option A: sealed-log tablets (recommended)

**Mechanism**
- The **control group** (one Raft group, 1/3/5/7 voters, state in RAM) holds members, placement and, per range, `{owner, epoch, manifest pointer, log segments}`. At 10,000–25,000 ranges this is megabytes.
- Each machine is an **owner** of some ranges. It appends all their changes to one shared **owner log**. A record goes to `Qw = m+2` machines and is confirmed after `Qa = m+1` have synced it.
- Memtables flush to sorted tables stored on **SSD placement groups in the data plane** (3 copies, 4+2 or 8+3). The owner keeps a local SSD cache.
- **Failover:** control picks a new owner. It fences the old log on `Qw−Qa+1 = 2` replicas, copies any surviving tail entries to `Qa` replicas, closes the segment by compare-and-swap in control, and replays the tail.
- **Split, merge and move** change manifests and copy no tables.

**Precedent.** Azure Storage runs range partitions over sealed three-copy extents, erasure codes sealed extents, and splits by copying pointers. It replaces a failed extent in 20 ms on average [source: W1]. Bigtable shares one commit log per tablet server [source: B1], and Colossus keeps its file metadata there [source: B2]. FoundationDB, Vertical Paxos and BookKeeper all survive `f` failures with `f+1` copies plus a reconfiguration authority [source: F1, V1, K1].

| Tier | m | Raft copies / ack | Log `Qw` / `Qa` | Table storage |
|---|---|---|---|---|
| 3–6 | 1 | 3 / 2 | 3 / 2 | 3× |
| 7–11 | 2 | 5 / 3 | 4 / 3 | 1.5× + cache |
| 12+ | 3 | 7 / 4 | 5 / 4 | 1.38× + cache |

**What it buys** [derived, LSM amplification 10]
- SSD writes per 500 B record: 9.4 KB, or 14.4 KB if the cache is filled by compaction, against 38.5 KB.
- SSD space at 100B × 400 B: about 95 TB including the cache, against 280 TB.
- No idle cost per range. Liveness is one heartbeat per machine.
- A small PUT needs one sync, because body and metadata share a record. The README path needs two in sequence.

**What it costs**
- *Slow replicas.* If each machine is independently slow 1% of the time, 4-of-5 stalls 0.1% of the time and Raft's 4-of-7 about 3×10⁻⁷ [derived]. A slow owner or leader (1%) dominates in both.
- *Control dependency.* Failover and log changes need the control group. Existing owners keep serving without it until they must flush or replace a replica.
- *Layering.* Tables depend on placement and repair, which must therefore never depend on object metadata. Metadata tables are repaired first.
- *Cold cache* after failover.

**What would make it fail:** recovery bugs. Apache BookKeeper, a mature system with this shape, had a hole found by TLA+ only in 2021: recovery reads did not fence, so a confirmed write could be lost [source: K2].

I rebuilt that case in a small exhaustive model [measured: `python3 -I sealmodel.py` in my work directory, up to 277,175 states, 1–2 entries]:

| Setup, for (Qw,Qa) = (3,2), (4,3), (5,4) | Result |
|---|---|
| Recovery reads don't fence | Confirmed write lost, every size |
| Recovery reads fence | No violation. Two competing recoverers were checked at (3,2) only |
| Old owner confirms reads with `Qa` unfenced replies | No stale read |
| With `Qa−1` replies | Stale read possible |
| Fencing only 1 replica at (5,4) | Confirmed write lost |

It leaves out replica replacement, disk loss, trimming and range moves, so it is a start, not a proof.

**Fit with Blood:** good. It needs one consensus group, append-only files and an LSM. `std.sim` and `pkg/verify` suit the modelling.

### 3.2 Option B: improved multi-Raft (runner-up)

**Mechanism:** the README design with 4–10 GB ranges, one shared log per machine, machine-level liveness, and at the top tier 4 full replicas plus 3 log-only replicas. DynamoDB runs millions of Paxos groups this way, and adds a log replica in seconds to restore a quorum [source: D1].

- **Buys:** each range fails over alone, with a well-known protocol. It masks 3 slow replicas.
- **Costs:** 23.5 KB of SSD writes per record and 4 full copies [derived]. It needs splits, merges, membership changes and snapshots inside consensus. Moving a range copies it.
- **Fails if:** split, merge and membership interactions prove too hard to model.
- **Fit with Blood:** no Raft exists in the source tree. LogCabin, a single-group Raft store, is 27,000 lines of C++ without tests [source: L1].

### 3.3 Option C: no metadata service (MinIO style)

**Mechanism:** metadata sits beside the shards on every drive of a set, guarded by a distributed lock. Conditional PUT takes the lock, reads the metadata, then writes [source: O1].

- **Buys:** nothing separate to run. Shards up to 128 KiB are inlined [source: O2].
- **Costs:** reads take a lock and read the set's drives. Listing asks every drive in a set by default [source: O3], and must merge all sets.
- **Fails if:** a lock holder pauses, loses its lock, then resumes writing. Stopping it needs fencing on every drive.
- **Fit:** simplest for one machine. Unlikely to meet the listing target at scale [judgment].

### 3.4 Decision matrix

Metadata step only. Message counts are derived from the cited designs.

| | PUT, DELETE, conditional PUT | GET, HEAD | LIST 1000 | Owner or replica loss | Hot prefix, rising keys | Clocks | Must be correct |
|---|---|---|---|---|---|---|---|
| **A. Sealed log** | 2N+1F | 2N, second hidden for GET | 2N per range touched | Owner: about 3–5 s. One replica: none | One owner until split. Splits copy nothing | Timeouts only | One consensus group, seal protocol, manifests |
| **B. Multi-Raft** | 2N+1F | 2N, or 1N with leases | 2N per range | Leader: seconds (TiKV default about 10 s [T1]). Replica: none | Same, splits run through consensus | None with quorum reads | Multi-group Raft, splits, merges, snapshots |
| **C. No service** | About 3N+2F, conditional +1N | 2N and many disk reads | All drives, all sets | None, but locks must expire | Spread by hash | Lock expiry | Locks, healing, quorum merging |
| **D. Hash groups + ordered index** | About 4N+2F for an atomic two-group commit | 2N | 2N | As B | Data spread, index still hot | As B | B plus two-phase commit |
| **E. Per-key CASPaxos** | 1N+1F through one proposer, else 2N+2F | 1–2N | Quorum merge of all shards | None | Spread | None | Small core, but deletes need multi-step cleanup |
| **F. Chain / CRAQ** | 1N + m hops | 1N plus a membership check | 2N | Stall until reconfigured | One chain | Usually leases | Chain repair plus an outside master |
| **G. Global log (FoundationDB)** | About 4N+1F, conditional +3N | 3N | 3N | **All writes** pause: median 3.1 s, p90 5.3 s [F1] | Spread | None for order | Many roles, all critical |

**Why not the others**
- **D:** Ceph hashes its bucket index. In a 2019 list thread, an operator reported that one page from 4,096 shards read about 1 GB to return about 300 KB, and the reply agreed [source: R1].
- **E:** a delete writes a tombstone, then a background job must reach every replica and update proposers [source: P1]. Listing has no natural home. EPaxos is riskier: its specification and code shared a flaw that broke linearizability [source: P2]. I did not review Accord.
- **F:** option A with a slower commit.
- **G:** one failure pauses every write, and s0 needs no cross-key transactions.

**What S3 itself does.** AWS kept its metadata cache and persistence tier, then added an in-memory **witness** told of every write. Reads ask it whether the cached entry is stale [source: S1]. Option A's fence check plays the same role. AWS documents conditional write results (412, 409, 404) [source: S6], but I found nothing public on how it implements them.

**What listing must promise.** S3 says any GET or LIST *initiated after* a successful PUT response returns that write, and offers no atomic updates across keys [source: S7]. So a snapshot across ranges is not required. The rule for `invariants.md`: *each range is read linearizably, at a moment after the request arrived*. A listing that runs during two ordered writes may show the later without the earlier. Each reply states the key interval it covered, and the gateway resumes from there, so a split cannot hide keys.

### 3.5 Reads: quorum or leases?

Keep quorum confirmation, and hide it.
- etcd's published figures: one client reads in 0.7 ms linearizable against 0.3 ms from one member. At 1,000 clients it is 141,578 against 185,758 reads/s [source: E1].
- **Batch** one confirmation round per machine pair, not per range. An append reply with `Qa` acknowledgements also proves the owner is current.
- **Overlap** it. The owner returns the location at once, marked tentative. The gateway starts reading data, and releases the first byte only after confirmation. Added latency is `max(0, confirm − data read)`, near zero for GET. HEAD, LIST and error replies wait the full round.
- **Leases** stay off. etcd warns they are unsafe if clock drift is unbounded [source: E2], which the README's failure list includes.
- **Follower reads** need the same confirmation, so they do not cut latency. Leave them out at first.

### 3.6 One log for everything

One interface, `append / fence / read / trim`, can serve metadata, small bodies and the single-node case, where "replicas" are disks. Delos takes this route: its log segments need no fault-tolerant consensus because a small separate store handles reconfiguration. Its production version took under four months [source: L2]. **The control group cannot use the sealed log**, because the log relies on control to close segments. Control needs real consensus.

- **Bootstrap:** `s0 init` creates a one-voter control group. Machines join, then voters grow to 3, 5 and 7.
- **Single machine:** the same code, with `Qw` = disks up to 3 and one voter whose state is on each of those disks.

### 3.7 Is `pkg/kv` usable?

Good for parts and for spikes, not as the metadata store. From the source at commit b834134:

| Finding | Where |
|---|---|
| `get` takes `mut db`, so point reads need exclusive access. One handle cannot serve concurrent GETs | `db.blood:715` |
| Flush and all due compaction run inside the write that fills the memtable, so that PUT stalls | `db.blood:772, 828, 926` |
| Every flush rewrites the whole manifest. At 280 GB that is about 4.3 MB per 16 MB flushed [derived]. The cap is 64 MB | `manifest.blood:12, 299` |
| One private WAL per directory, so 1,000 ranges would mean 1,000 sync streams | `db.blood:52` |
| No table import, checkpoint or range delete. Raft snapshots and splits need them | README and search |

**Reuse:** block and filter format, merge iterator, memtable, WAL torn-tail logic, and the crash, fault and model tests. It already poisons the handle after a failed sync. Option A replaces its WAL, manifest and file layer.

## 4. Recommendation

Adopt **option A**, subject to spikes M1 and M2:

1. Ranges split by load, or at about 4 GB.
2. `Qw = m+2`, `Qa = m+1`. Recovery reads fence. Fences are synced to disk.
3. Reads confirm with `Qa` replies, batched and overlapped. No leases.
4. Small bodies travel in the owner log, and are packed before the table entry is written.
5. Control is one Raft group with 3/5/7 voters, rebuildable from disk headers.
6. Unflushed log per owner is capped (512 MB to start) to bound failover.

**Switch to option B if any of these happens**
- The full seal model, with replica replacement and range moves, stays broken after two redesigns.
- Failover exceeds 5 s at p99 with a 512 MB tail.
- Spike M5 fails.
- Placement and repair cannot run without object metadata.

**Reject** C, D, E, F and G, for the reasons in 3.3 and 3.4.

## 5. Spikes

| Question | Smallest experiment | Pass mark | Needs | Decision it flips |
|---|---|---|---|---|
| **M1. Is the seal protocol safe?** | `pkg/verify` model: two owners, two recoverers, replica replacement, trim, range move, nonces. Seed 10 bugs, including non-fencing recovery reads | All 10 caught, no violation | This machine | A or B |
| **M2. Can A fail over fast?** | Owner log, control and 100 ranges in `std.sim`. Kill owners at random points | p99 under 5 s simulated, no stale read or lost write in 1M schedules | This machine | A or B |
| **M3. What does confirmation cost?** | One owner, four echo peers on loopback, batched rounds | 100k confirmed reads/s under one core | This machine for CPU cost, 3+ machines for latency | Leases or not |
| **M4. Do listings survive deletes?** | 10M keys, delete all, list. Then 1 key with 1M versions | Page or token within 50 ms | This machine, about 5 GB of disk | Key layout |
| **M5. Do slow disks hurt 4-of-5?** | One throttled disk | p99 within 2× of 4-of-7 | 7 machines | `Qw`, or A or B |

**README spike changes**
- **Spike 2:** move M1 here. It decides the architecture, so it must come first. Add internal retries of conditional writes.
- **Spike 4:** split it. Run M2 and M4 before loading 1 billion keys. Build multi-Raft only if M1 or M2 fails. Test 10,000 idle ranges, not 1,000. Add delete-heavy listing.
- **Spike 3:** restate the 3× write limit separately for small objects.
- **Spike 5:** add control-map loss and rebuild, and metadata tables repaired first.

## 6. Challenges to fixed decisions

None of section 3 needs to change. Two promises in section 4 need sharper wording, which is the owner's call:

- **Promise 9** says an uncertain write returns an error the client can "safely retry". That is false for conditional writes. If the first try committed, a retry gets 412. Suggested: "an error that says the outcome is unknown". The nonce fixes internal retries only.
- **Promise 3** says "every listing". Suggested: "every listing that *starts* after the confirmation". This matches S3.

## 7. Sources

All opened on 2026-12-23.

- **S1** [Vogels, S3 consistency](https://www.allthingsdistributed.com/2021/04/s3-strong-consistency.html) · **S2** [ListObjectsV2](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html) · **S3** [versioning troubleshooting](https://docs.aws.amazon.com/AmazonS3/latest/userguide/troubleshooting-versioning.html) · **S4** [metadata limits](https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingMetadata.html) · **S5** [tags](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-tagging.html) · **S6** [conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html) · **S7** [consistency model](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html)
- **W1** [Azure Storage, SOSP'11](https://www.sigops.org/s/conferences/sosp/2011/current/2011-Cascais/11-calder-online.pdf) · **B1** [Bigtable](https://static.googleusercontent.com/media/research.google.com/en//archive/bigtable-osdi06.pdf) · **B2** [Colossus](https://cloud.google.com/blog/products/storage-data-transfer/a-peek-behind-colossus-googles-file-system) · **F1** [FoundationDB](https://www.foundationdb.org/files/fdb-paper.pdf) · **V1** [Vertical Paxos](https://lamport.azurewebsites.net/pubs/vertical-paxos.pdf) · **D1** [DynamoDB, ATC'22](https://www.usenix.org/system/files/atc22-elhemali.pdf)
- **K1** [BookKeeper protocol](https://bookkeeper.apache.org/docs/development/protocol/) · **K2** [BookKeeper issue 2614](https://github.com/apache/bookkeeper/issues/2614) · **L1** [LeaseGuard](https://arxiv.org/pdf/2512.15659) · **L2** [Delos, OSDI'20](https://www.usenix.org/system/files/osdi20-balakrishnan.pdf) · **P1** [CASPaxos](https://arxiv.org/pdf/1802.07000) · **P2** [EPaxos correctness](https://arxiv.org/abs/1906.10917)
- **C1** [CockroachDB zones](https://www.cockroachlabs.com/docs/stable/configure-replication-zones) · **C2** [store liveness source](https://github.com/cockroachdb/cockroach/blob/master/pkg/kv/kvserver/storeliveness/doc.go) · **C3** [replication layer](https://www.cockroachlabs.com/docs/stable/architecture/replication-layer.html) · **T1** [TiKV configuration](https://docs.pingcap.com/tidb/stable/tikv-configuration-file) · **T2** [massive regions](https://docs.pingcap.com/best-practices/massive-regions-best-practices/) · **Y1** [YugabyteDB checklist](https://docs.yugabyte.com/stable/deploy/checklist/) · **Y2** [tablet splitting](https://docs.yugabyte.com/stable/architecture/docdb-sharding/tablet-splitting/)
- **E1** [etcd performance](https://etcd.io/docs/v3.6/op-guide/performance/) · **E2** [etcd raft.go](https://github.com/etcd-io/raft/blob/main/raft.go) · **R1** [Ceph developer list](https://lists.ceph.io/hyperkitty/list/dev@ceph.io/message/5JQMNDNR2GUPG3YIF3ZDVB4H5RW4R2LR/) · MinIO source: **O1** [erasure-object.go](https://github.com/minio/minio/blob/master/cmd/erasure-object.go), **O2** [storage-class.go](https://github.com/minio/minio/blob/master/internal/config/storageclass/storage-class.go), **O3** [api.go](https://github.com/minio/minio/blob/master/internal/config/api/api.go)

**Not verified**
- PacificA, Viewstamped Replication and Corfu were not opened. Kafka's KIP-966 and CRAQ were only skimmed. None of them carries a claim above.
- WarpStream was not checked. SlateDB and turbopuffer were skimmed and are not used as evidence.
- No latency was measured. Option A's 3–5 s failover is an estimate: 2–3 s of detection plus up to 1 s of replay, plus fencing.
- LSM write amplification of 10, 1% slow machines and independent slowness are assumptions.

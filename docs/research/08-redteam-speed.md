# 08: Red team, speed and simplicity

Target: `candidate.md`, "Tablets over blobs". Date: 2026-12-23.
Model: `docs/research/models/redteam-speed/`. `cost.py` covers cost, `tail.py` covers latency and cleaning, and `loc.py` counts code. Outputs are in the `.txt` files. "N" is the machine count.
Unlabelled numbers are **[derived]** from that model. CPU cost per byte is **[measured]** in report 01. Fixed CPU costs are **[judgment]**: 25 µs per request, 5 µs per message, 10 µs per log record. No cluster was run.

## 1. Verdict

1. **The data path holds.** For large objects every design is NIC-bound. For 4 KB PUTs the candidate beats MinIO-style layouts about 3 to 8 times per CPU core.
2. **The replication design is too complex for its market.** At 1 to 5 machines the sealed log writes 3 copies and waits for 2, exactly like Raft. It saves nothing there and adds a second replication protocol.
3. **The biggest speed break is cleaning a log on top of a log.** At 75% full it can turn 2.2x cleaning into about 16x.
4. **The commonest install, one machine with one disk, is missing from the protection table.**
5. Build one Raft log, one index and one blob store, with formats that let a sealed log come later.

## 2. Cost model results

PLP means power-loss-protected NVMe. Profile: 25 GbE, 16 cores, 4 drives per machine, MD5 and CRC32 on, no SHA-256. Each cell shows PUTs per second per machine and what runs out first.

| PUT | Candidate | Multi-Raft | MinIO-style | Coded rows (full) | Volumes |
|---|---|---|---|---|---|
| 4 KB, N=3, PLP | 110k NIC | 136k CPU | 17k CPU | 141k CPU | 143k CPU |
| 4 KB, N=12, PLP | 80k NIC | 75k NIC | 15k CPU | 117k CPU | 101k CPU |
| 4 KB, N=12, consumer | 32k SSD | 20k SSD | 8k SSD | 74k SSD | 43k SSD |
| 32 KB, N=12, PLP | 34k CPU | 32k CPU | 13k CPU | 38k NIC | 19k NIC |
| 1 MB, N=12, PLP | 1.3k NIC | 1.3k NIC | 1.2k NIC | 1.3k NIC | 0.6k NIC |
| 64 MB, N=4, PLP | 1.25 GB/s NIC | 1.25 | **1.56** | 1.25 | 1.14 |

- **Weaker promises.** Volumes keep one metadata copy here. MinIO-style can confirm with fewer shards.
- **GET.** At 4 KB the CPU limits every design: about 283k/s per machine for the candidate and 37k for MinIO-style at N=12. From 128 KB up all are NIC-bound and within 5%.
- **100 GbE.** For the candidate's PUTs, CPU limits up to 32 KB and the NIC from 128 KB.
- **Consumer SSDs and HDD.** SSD writes limit every PUT size. On HDD, 1 MB PUTs coded straight to disk reach only 83 MB/s per 12-disk machine, against 1,244 MB/s at 64 MB. Staging is justified, but see break 7.

## 3. Breaks, ranked

### 1. Two logs, each cleaning itself (serious)
The LSM cleans packs. Their shards then sit in an append-only shard store that compacts again.

- Under uniform overwrites at 75% full, one level writes 2.2x. Two levels sharing the same free space write 4.0 × 4.0 = **16x**. At 80% it is 2.7x against 25x.
- A 4 KB object at N=12 then costs 32 bytes written per user byte. The claimed 6.5 is really **9.1 before GC**, counting framing and key tables, and 10.9 with one cleaning level.

**Fix:** store shards of 64 KB and up as extents, freed by hole punching. Only packs get cleaned.

### 2. The sealed log buys nothing at small sizes (serious, complexity)

| Tier | Sealed log copies / wait for | Raft copies / wait for | Body bytes saved |
|---|---|---|---|
| 3–5 | 3 / 2 | 3 / 2 | **0** |
| 6–11 | 4 / 3 | 5 / 3 | 1 copy |
| 12+ | 5 / 4 | 7 / 4 | 2 copies |

Report 03's main saving, shared coded tables instead of a full LSM per replica, doesn't need a sealed log. A Raft leader can write tables to the blob store and log the manifest change.

### 3. The single-machine case is wrong (serious)
- With one disk, the table offers only 4+4 on that disk, which protects against no disk loss. A 4 KB PUT writes 7.9 bytes per user byte. One log copy plus uncoded data writes 3.4.
- Bodies of 32 KB and up pay two syncs in a row: p50 **10.7 ms** on a consumer SSD. Writing the data and its log record together, then checking recent blobs at recovery, gives 5.9 ms. This is safe locally, because no remote writer can race.
- A small GET makes two calls between processes, about 20 of its 52 µs. One "location plus data" reply removes half.

**Fix:** add a 1+0 code, a joint local commit and a combined read.

### 4. The per-disk blob index is a second metadata system (serious)
At 160 TB on 4 machines, 40 bytes per shard (report 04's assumption) means **98 GB of index per machine** at a 128 KB mean, or 12 GB at 1 MB. When it isn't in memory, each cold shard read costs an extra disk read.

**Fix:** store a physical hint of about 8 bytes per shard in the object record. Use the index only when the hint is stale, and build it from the same table code as the main LSM.

### 5. The hot owner, and the 32 KB limit (serious at 12+)
One key prefix with rising names lands on one owner, and splitting doesn't help. The owner sends 5.5 to 8 bytes per body byte.

| Body | Hot prefix, 25 GbE | Hot prefix, consumer SSD |
|---|---|---|
| 4 KB | 99k PUT/s | 64k/s |
| 16 KB | 32k/s | 18k/s |
| 32 KB | 17k/s (552 MB/s) | 9k/s |

With direct coding, that owner handles only metadata and could take about 329k/s.

**Is 32 KB right?** It depends on what is scarce, at N=12:

- *CPU:* the log route is cheaper up to about 50 KB.
- *SSD bytes:* the log route loses above about 8 KB, if direct shards are padded to 4 KB.
- *NIC bytes:* it always loses. At 32 KB it sends 210 KB against 53 KB.
- *Reads:* one disk read against eight.

**Fix:** default to 16 KB on clusters and 32 to 64 KB on one machine. Let a busy owner answer "send it direct". Both paths already end in the same commit, so this needs no new protocol.

### 6. Failover and restarts (serious)
- 3 to 5 s pauses 33% of keys at N=3 and 8% at N=12, **reads included**. MinIO-style designs have no owner to lose.
- Planned restarts pay the same, because no graceful handoff is described.
- Replay needs 0.6 s of network time at 16 machines, which fits. At 100 it needs 4 s.

**Fix:** hot followers (section 5), a planned handoff, and gateways that hold requests during the change.

### 7. SSD endurance (serious)
Years until two SSDs per machine reach their rated writes: 1,200 TB for a 2 TB consumer drive **[source: Samsung]**, then 7,000 TB for a 3.84 TB data-center drive **[search result only]**. Rates are for the whole cluster, with uniform overwrites, 75% full and one cleaning level.

| Workload | Candidate | Multi-Raft | MinIO-style | Rows (full) | Volumes |
|---|---|---|---|---|---|
| N=3, 1,500 PUT/s of 4 KB | 3.6 / 21 | 3.2 / 19 | 1.0 / 6 | 5.1 / 30 | 5.8 / 34 |
| N=12, 12,000 PUT/s of 16 KB | **0.5 / 3.0** | 0.4 / 2.3 | 0.5 / 3.0 | 1.2 / 7 | 0.6 / 3.6 |

HDD clusters send everything under 8 MiB through SSD. At only 10% of line rate that is 2.2 to 2.8 drive writes per day on two such drives. They are rated for about one.

### 8. Slow machines, and waiting for all shards (serious)
With 1% slow machines, waiting for every shard hits one 3.9% of the time at N=4 and 10.5% at N=11. The candidate skips a straggler only at 12+.

I enumerated the layouts. **4+4 on 4 or 5 machines can also confirm with one whole machine missing** and keep its promise, which cuts 3.9% to about 1%. So can 8+4 at 11 machines, but not at 4 or 5. That is the real price of its lower overhead (1.5x against 2.0x).

### 9. Flushes need the control group (serious at scale)
Each flush moves a manifest pointer held in control, and bodies in the log make flushes far more frequent.

- At 400 MB/s and 100 ranges per owner on 12 machines, that is about 940 control commits/s.
- During a control outage, an owner taking 20,000 PUT/s runs for 51 s on 500-byte records, but only 5.6 s with 4 KB bodies.

**Fix:** log manifest edits in the range's own log, and only checkpoint them in control.

### 10. The default costs more disk than MinIO (owner's choice)
At 4 machines with 4 drives, 4+4 stores 2.0 bytes per user byte and MinIO's 12+4 stores 1.33. Its PUT bandwidth is also 25% higher. I'd offer 8+4 (1.5x) as the capacity choice at install time.

## 4. What held

- **Overlapped reads work.** For a 4 KB read from NVMe, confirmation adds 0 µs at p50 and p99. It shows only for hits in the owner's memory (51 to 106 µs at N=12), HEAD and LIST.
- **4-of-5 quorums are fine.** With 1% slow machines, 1.09% of small PUTs exceed 5 ms, against 1.01% for Raft. The owner itself is the tail, and hedging can't avoid it.
- **Bodies in the log are right for small objects.** On consumer SSDs, p99 without slow machines is 7 ms at N=3, against 14 ms for any design with two serial syncs.
- **Two processes** cost about 0.2 core-seconds per GB. Isolating a crash is worth that.

### Targets in report 06, section 2.4

| Target | Model | Status |
|---|---|---|
| 4 KB GET, 10k/s per core | 17.7k at N=12. **7.6k without message batching** | At risk on lightly loaded clusters. The 20k stretch goal is unlikely |
| 4 KB PUT, 3k/s per core | 3.0k to 9.5k, depending on message and commit cost | Likely |
| 4 KB PUT, p99 ≤ 8 ms | 8.1 ms at 64 writers, 14.8 ms at 256 **[measured, report 01, consumer SSD]** | **At risk** on consumer SSDs |
| 1.6 GiB/s of 32 MiB PUT on 4 cores | Needs 4.5 cores, or 8.5 with SHA-256. MD5 in 8 SIMD lanes: 2.7 | **Missed** without lanes. Consumer SSDs also can't sustain it |
| 85% of the link, PUT | 25 GbE: about 4 cores. 100 GbE: 15 to 17, or 25 to 27 with SHA-256 | Fine at 25, at risk at 100 |

## 5. The smaller architecture I'd build

**One Raft implementation, one index, one blob store**, for 1 to 16 machines:

1. **One Raft group** holds the control state, object keys and bodies up to 16 KB. It has 1, 3, 5 or 7 voters by tier. If one leader becomes the limit, add groups, at most one per machine, and assign ranges to them.
2. **Followers keep the memtable, not the tables.** The leader writes tables and packs to the blob store and logs each manifest edit. Storage matches the candidate, and failover needs no replay: about 1 to 2 s **[judgment]**.
3. **The blob store** uses 8+4 and 4+4, plus 1+0 for one disk. Drop 2+4 and 1+3, and refuse writes in those rare states.
4. **Keep** session fences, sealed placement epochs, overlapped reads and pure state machines.
5. **Leave out for now** the sealed log, log-replica replacement, split and merge, and stacked cleaning.

**Is one leader enough?** At N=3 on 25 GbE its NIC allows about 147k PUT/s of 4 KB and 50k/s of 16 KB.

**The nine promises** rest on the same arguments as in the candidate, with fewer protocols to prove. The cost at 12+ machines is two more log copies: 11.4 bytes written per 4 KB byte instead of 9.1.

**Growth without a format change.** Fix these on day one: a log record of `(group, range, epoch, sequence, nonce, kind, body)`, blob IDs, tables, packs, manifests and the placement map. To adopt sealed logs later, freeze a group, flush it and open a sealed segment. Only the short-lived log tail changes format.

### Size of each design
Thousands of lines, without tests, S3 API or console. My estimates are **[judgment]**.

| Part | Candidate | Small design | Multi-Raft | MinIO-style |
|---|---|---|---|---|
| Consensus or locks | 5 | 5 | 13 | 3 |
| Second log and its recovery | 6 | 0 | 0 | 0 |
| Control and placement | 7 | 5 | 7 | 5 |
| Index, packs, moves | 14 | 11 | 14 | 14 |
| Shard store, coding, client | 14 | 10 | 14 | 5 |
| Repair, fences, staging | 9 | 7 | 9 | 8 |
| **Total** | **55** | **38** | **57** | **35** |
| **Protocols to prove** | 7 | 4 | 6 | 4, and locks need fencing |

Real sizes, code lines without tests **[measured: `loc.txt`]**: etcd's Raft library 4.6k, BookKeeper's client 16.6k, Blood's `pkg/kv` 10.6k, MinIO's erasure and disk files 17.5k, SeaweedFS volumes 26k, filer 29k and S3 layer 88k. **The S3 layer will likely outweigh the storage core**, so keep the core small. All four designs can share coding and much of the shard store. All but MinIO-style can share Raft and the index.

## 6. Revised spike order

The proposed list isn't minimal. This order is my judgment of information per unit of effort. All five run on this machine.

| Order | Spike | Effort | Stop or redirect if |
|---|---|---|---|
| **1** | **Small objects end to end** (S4, with S3's crash test). Signed 4 KB PUT and GET on one disk, one and two processes, against RustFS strict and SeaweedFS with sync on | Medium | **Stop** if slower than RustFS strict after one tuning round: s0 has no speed case in Blood. **Redirect** under 2x, or under 10k GET/s per core |
| **2** | **Upload path** (S7, with S5's CRC and MD5 kernels). 5 GiB streams, 2,000 slow clients, 8 hours | Medium | **Stop and ask the owner** on corruption, growing memory or crashes that trace to Blood |
| **3** | **Commit, cleanup and nonce model** (S1), against a plain ordered log | Small, partly done | **Redirect** if no version survives with all deliberate bugs caught |
| **4** | **Three-node skeleton with one Raft group** (S0, with S3's hung disk). Kill leaders, measure pause and idle cost | Large | **Redirect** if the pause exceeds 5 s or runs don't replay exactly |
| **5** | **Shard store** (new). 100M index entries, churn at 75% full, hints on and off | Medium | **Redirect** if total cleaning exceeds 3x, or a hinted read needs 2 disk reads |

- **Before the format freezes:** S8 (disk faults) and S10 (metadata loss).
- **Postpone S2** (seal protocol) until measurements justify a sealed log. If you keep the candidate, move S2 to second, because it is the part most likely to fail.
- **Redundant as spikes:** S5 alone, S6 (mostly answered by enumeration) and S11 (a test for the finished index). S9 is paperwork to run alongside.
- **Can't be settled here:** PLP latency, 25 GbE limits, slow disks in a real quorum, HDD and power cuts.

## 7. Least certain

- **Fixed CPU costs.** Doubling message cost and quadrupling commit cost drops 4 KB PUT from 6.7k to 3.0k per core. Spike 1 settles this.
- **16x cleaning** assumes uniform overwrites and evenly split free space. Skewed or expiring data will do better.
- **Assumed inputs:** LSM amplification of 10, 10 ms slow nodes, 40-byte index entries, and MinIO-style file costs (8 KB of file system metadata, 40 µs).
- **Followers holding only a memtable** is my proposal. Nobody has modelled it.

**Sources opened:** reports 01 to 06, [Samsung 990 PRO data sheet](https://download.semiconductor.samsung.com/resources/data-sheet/Samsung_NVMe_SSD_990_PRO_Datasheet_Rev.1.0_10129514072296.pdf), [Solidigm P5520 brief](https://www.solidigm.com/products/data-center/product-briefs/d7-p5520-p5620-product-brief.html) (no endurance figure), and the source of [etcd raft](https://github.com/etcd-io/raft), [MinIO](https://github.com/minio/minio), [SeaweedFS](https://github.com/seaweedfs/seaweedfs) and [BookKeeper](https://github.com/apache/bookkeeper). The 7,000 TB rating comes from [retailer and Lenovo listings](https://lenovopress.lenovo.com/lp2077.pdf) seen only in search results.

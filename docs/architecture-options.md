# s0: architecture options and spike plan

**Date:** 2026-12-23
**Status:** history. This page chose the direction. **[architecture.md](architecture.md) is the current design, and wins where the two differ.** Its section 12 lists the open decisions. The spike list in section 6 is still in use.

**Changed since:**
- Metadata holds no location hints, because 55% were stale. Each disk keeps a memory index.
- The leader judges conditions and logs the verdict.
- More than one Raft group means about 8 per machine, not at most one.
- The rules in section 4 have grown. The full list is in architecture.md, sections 4, 6 and 7.

Six researchers studied the README's design separately. The lead combined their findings into one candidate, and two red teams attacked it. This page is the result. The evidence is in [research/](research/).

`m` is the number of machine losses s0 promises to survive. Performance numbers come from cost models unless marked *measured*.

---

## 1. Answer

1. **The README's write path loses confirmed objects.** A model shows it in 9 steps. The fix is known, and it removes a round trip.
2. **Go with "few logs over a blob store".** A small number of Raft logs hold keys and small objects. Everything else is an immutable, erasure-coded blob.
3. **Design for 1 to 16 machines first.** That is where MinIO's users seem to be. The formats still allow growth.
4. **Two early spikes can stop the project:** small-object speed against RustFS, and long uploads in Blood. Both run on this machine.

---

## 2. What breaks in the README's design

| Problem | What happens | Fix |
|---|---|---|
| **Cleanup races commit** (5.5) | A gateway pauses after sending its commit. Its reservation expires, cleanup sees no reference and frees the data, and the commit still applies | No reservations. The key's own log decides, and clocks only choose when to try cleanup |
| **Repair misses uploads in flight** (5.3) | Repair lists objects from metadata, so it skips one that commits a moment later. That object stays under-protected | Block the old placement version first, then take inventory from the disks |
| **Degraded writes break promise 1** (5.4) | With 4+2 and two machines down, an accepted write can later be lost to two failures | Switch to a shorter code (section 4) |
| **3 copies on 3–6 machines** | Costs 3× where MinIO's default costs 1.33×. MinIO users more than 44% full can't move to the same disks | Erasure code across disks, limiting shards per machine |
| **8+3 with three racks** | Losing one rack loses 67% of the data | 8+4 |
| **Separate log for small objects** | 5.4 bytes written per byte stored, which already fails spike 3's limit | Put small objects in the metadata log |
| **A plain thread pool** (section 7) | With 300 blocked calls, all other work in the process stopped (*measured*) | Socket reactors, and a fixed limit per disk |
| **Rebuilding metadata from segment headers** | Brings back deleted objects and drops locks | Snapshots and logs stored as blobs. Headers are for salvage only |

"Failure testing that anyone can replay" is no longer unique either. RustFS published [seeded simulation](https://github.com/rustfs/DST) and [Jepsen](https://github.com/rustfs/Jepsen) suites. Still open are simulating the whole production binary, publishing real power-cut results, and an outside audit.

---

## 3. The options

| Architecture | Best at | Main problem | Decision |
|---|---|---|---|
| **Few Raft logs over a blob store** | Small PUTs, one commit path, little to prove | At 12+ machines, writes 25% more than a sealed log | **Go** |
| **Raft group per range, tables on every replica** (README, repaired) | Well-understood failover | Every replica stores and compacts everything. Splits and merges happen inside consensus | Fallback |
| **Sealed quorum log** (Azure and BookKeeper style) | Fewest copies at 12+ machines | Saves nothing at 1–5 machines, and adds a second replication protocol | Later, if measurements justify it |
| **Metadata beside the data** (MinIO, RustFS) | Simplest, and reads survive more failures | 3–8× fewer 4 KB PUTs per core. Weak on listing and conditional writes | No, but copy its several shards per machine |
| **Coded rows of small objects at the gateway** | Least SSD wear on busy clusters | Needs about 50,000 PUT/s per gateway to pay off for tiny objects | Revisit if SSD wear limits us |
| **Thread per core with `io_uring` for files** | All-flash above about 1 million IOPS | Saves about 0.6 core at 300,000 reads/s. Blood lacks core pinning and file rings | Later |

Also rejected: per-key consensus, chain replication, hashed keys with a separate index, and one global log. The reasons are in [03-metadata.md](research/03-metadata.md).

### Why this one

The red teams disagreed: one preferred the sealed log, the other a single Raft group. Both wanted the same simplification, **few logs, with each key range belonging to exactly one**. Using Raft for those logs keeps that and needs only one replication protocol.

[TiDB X](https://docs.pingcap.com/tidbcloud/tidb-x-architecture/) is a precedent. Its Raft log stays on local disk, and each range's leader uploads its tables to shared object storage. s0 would use its own blob store for that.

---

## 4. The recommended design

```text
S3 clients ── TLS proxy ── Gateway process (signing, checksums, coding)
                              │                    │
                 keys and small objects       large objects
                              ▼                    ▼
                      Raft logs (few) ── tables ─► Blob store
                      control + key ranges         immutable, coded, on every disk
```

### Blob store
- Blob IDs are never reused. Every shard's checksum covers its blob ID and shard number.
- Metadata stores the placement group and blob ID, ~~plus a location hint that may be out of date~~.
- Shards of 64 KB and up get their own space on disk, which is freed directly. Smaller shards go into a log that each disk compacts itself. **Only one layer ever cleans a given byte.** Cleaning a log on top of a log could write about 16× instead of 2.2×.

### Raft logs
- Start with one group holding cluster state, keys and small object bodies. If its leader becomes the limit, add groups, ~~at most one per machine~~.
- Leaders write sorted tables and packs of small objects to the blob store. Followers keep only recent writes in memory, so nobody copies tables.
- Cleaning up packs is part of normal table compaction. It needs no separate commit per object.

### Writes
- **Small objects**, up to about 16 KB on clusters: one log commit, two round trips, one sync.
- **Large objects:** write all shards, sync, then make one log commit. That is three round trips and two syncs.
- **One machine:** large objects write data and log together, which roughly halves sync time.
- **Hard disk clusters:** objects under about 8 MB go to SSD first.

### Reads
- Data is fetched while the leader confirms it is still leader. The first byte goes out only after that. There are no time-based leases.

### Protection

| Machines | Code | Promise `m` | Raft voters | Storage used |
|---|---|---|---|---|
| 1 | Across disks. With one disk, a plain copy | Disk losses only | 1 | 1–2× |
| 3 | 4+4 | 1 | 3 | 2.0× |
| 4–5 | 4+4, or 8+4 chosen at install | 1 | 3 | 2.0× or 1.5× |
| 6–11 | 8+4 | 2 | 5 | 1.5× |
| 12+ | 8+4 | 3 | 7 | 1.5× |

- **Degraded writes are solved.** I checked every size from 3 to 64 machines. With up to `m` machines down, either 8+4 or 4+4 still survives `m` more losses. So s0 can confirm at full strength or refuse.
- One coding kernel serves both, because 4+4 is 8+4 with four empty data shards.
- Machines need enough disks: up to 4 each for 4+4 on 3 machines with one down. Machines with one or two disks use 3 copies.

### Rules that must not be lost
The red team broke the draft by ignoring these. Each one becomes a deliberate bug that the models must catch.

1. Fence, then check for references, then delete. Tables and packs are checked against the manifest, not the key.
2. Delete a blob only after the entry removing its last reference is committed.
3. When a key range splits, each table reference keeps its own key bounds, and a merge never widens them.
4. Remember applied requests per gateway session, not in the object. Otherwise a retry can bring back a deleted object.
5. Confirm a write when the shards *already synced* survive any `m` losses. Never use a fixed count.
6. A corrupt log entry means "unknown", never "absent".
7. Reserve space so that deletes and cleanup work on a full cluster.

### Runtime
- One binary, two processes. A crash while parsing a request then can't take down storage.
- Every role is a pure state machine: an event goes in, a new state and actions come out. This is what lets a whole cluster run in the simulator, and it is hard to add later.
- Start with ordinary file I/O. No kernel package is needed yet.

---

## 5. Speed: what to expect

| | Finding |
|---|---|
| **Large objects** | The network is the limit in almost every design. No architecture wins here |
| **Small PUTs** | The opening. One shared sync per batch, where RustFS syncs several directories per drive |
| **Hashing** | The CPU limit. With every step on: 0.24 GB/s per core. With only CRC64NVME and coding: 1.9 GB/s (calculated from *measured* step speeds) |
| **CRC64NVME** | Blood reaches 11% of C, or 16% when built for the exact CPU (*measured*). The cheapest thing to fix |
| **Blood overall** | Random reads run at 91–98% of C, and `sendfile` matches it (*measured*) |

**Targets to beat** (proposed): 10,000 GETs and 3,000 synced PUTs of 4 KB per second per core, and 85% of the network limit for large objects.

**At risk:** 4 KB PUT p99 under 8 ms on consumer SSDs, and large uploads on 100 GbE.

---

## 6. Spikes

These replace the README's order. The marks are proposals, to be agreed before each run.

### First: can stop or redirect the project

| # | Spike | Pass | If it fails |
|---|---|---|---|
| **1** | **Small objects, end to end.** Signed 4 KB PUT and GET on one disk, with one and two processes, against RustFS in `strict` mode | At least 2× RustFS PUTs, and 10,000 GET/s per core | **Stop** if slower than RustFS after one round of tuning. Under 2×, rethink the design |
| **2** | **Uploads.** 5 GiB streams, 2,000 slow clients, 8 hours. Includes fast CRC64NVME, CRC32, MD5 and 8+4 kernels | 70% of C for *each* step, flat memory, no corruption | **Stop and ask the owner** if the cause is Blood |
| **3** | **Protocol models.** (a) commit, cleanup, retries, multipart. (b) flush, compaction, range moves, blob deletion, followers without tables | Every planted bug is caught, and the real design holds | After two failed redesigns, use the fallback |

Run all three in parallel. Part (a) has a head start: [two Blood models](research/models/) already work.

### Next: shapes the design

| # | Spike | Pass | Decides |
|---|---|---|---|
| **4** | **Three simulated machines, one Raft group.** Kill leaders, hang a disk | Same seed gives the same run every time. Failover under 5 s | Code structure, and whether followers can skip tables |
| **5** | **Shard store.** 100 million index entries, constant overwrites at 75% full | Cleaning writes under 3×. One disk read per GET | Disk layout |

### Before the disk format is fixed

| # | Spike | Pass |
|---|---|---|
| **6** | **Disks that lie.** Add bit rot, lost writes and misplaced writes to the simulator, plus real ext4 behavior after a failed sync | Every planted fault is caught |
| **7** | **Lose all metadata.** Restore from snapshots and logs | Every confirmed object returns, no deleted one does, and locks hold |

### Alongside
- **8. S3 compatibility:** a named Ceph test list, and an unmodified MinIO compose file. Test what AWS returns for repeated requests.
- **9. Security:** one test for each type of flaw published against RustFS, SeaweedFS and MinIO.

### Needs hardware
- **10. Real cluster,** at least 4 machines: slow disks, repair under load, hard disk cut-off, power cuts, 25 GbE.

This computer can run spikes 1 to 9, at reduced scale where needed. It can't show data-center SSD latency.

### Changes to the README's spikes

| README spike | Change |
|---|---|
| 1 Upload path | Now 1 and 2. Its 70% mark hid a gap: slow hashes made Blood look close to C |
| 2 Commit protocol | Now 3 |
| 3 Storage engine | Now 5 and 6. Drop memory mapping |
| 4 Metadata at scale | Now 4. Postpone the billion-key test until more than one Raft group is needed |
| 5 Placement and repair | Mostly answered by calculation. The rest is 10 |
| 6 S3 and 7 Security | Start now, as 8 and 9. Migration stays in 6 |
| 8 Several sites | No change. Not studied in this round |

---

## 7. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| 1 | Design for 1–16 machines first, keeping 1,000 as the limit? | **Yes** |
| 2 | Default at 4–5 machines: 4+4 (2.0×, data survives two machines) or 8+4 (1.5×, one machine and one disk)? | **4+4**, with 8+4 offered at install |
| 3 | Reword four promises? See below | **Yes.** They can't hold as written |
| 4 | Replace three pass marks? See below | **Yes** |
| 5 | Two machines: decision 4 says "1 to 1,000", but 5.4 refuses 2 | Say "1, or 3 and more" |

**Promises**
- **3, consistency:** "every listing that *starts* after the confirmation". S3 promises the same.
- **6, no early deletion:** "a running read returns the right bytes or visibly fails". Otherwise one stuck download blocks cleanup forever.
- **7, locks:** state that it assumes most machine clocks are right.
- **9, uncertainty:** "reported as unknown", not "safe to retry". A retried conditional write can get a 412 caused by its own success.

**Pass marks**
- **Eleven nines:** replace it with an exact check that no allowed set of failures loses data. Racks, bad disk batches and bugs hold every layout to between 3.6 and 5 nines under our assumptions, whatever the code.
- **"Under 3×" writes:** state how full the disks are, and set a separate mark for small objects. In the model, a 4 KB object on 12+ machines costs about 11 bytes written per byte before cleaning.
- **"70% of reference":** apply it to each step, and add the targets in section 5.

---

## 8. What we don't know

- **Followers without tables** haven't been modelled or built. Spikes 3 and 4 test this first.
- **The final design hasn't been attacked as a whole.** The red teams attacked the draft, and this version applies their fixes.
- **Speed figures** rest partly on guessed CPU costs per request. With pessimistic guesses, 4 KB PUTs drop from 6,700 to 3,000 per second per core.
- **Durability figures** depend on guessed rates for machine loss and shared failures. Trust the ranking more than the totals.
- **"Most MinIO users have 1–4 machines"** comes from forum and issue text, not a census.
- **The models are small:** one or two keys, and few failures at a time.
- **Not studied:** several sites, migration, encryption keys, and moving objects between SSD and hard disk.

---

## 9. Evidence

| Report | Covers |
|---|---|
| [01 Runtime](research/01-runtime.md) | Blood's speed and limits, with [benchmarks](research/bench/) |
| [02 Data plane](research/02-dataplane.md) | Write paths, small objects, cleaning |
| [03 Metadata](research/03-metadata.md) | Consensus options, listing, reads |
| [04 Correctness](research/04-correctness.md) | Broken promises, with Blood models |
| [05 Durability](research/05-durability.md) | Codes, placement, repair |
| [06 Rivals](research/06-rivals.md) | RustFS, SeaweedFS, Ceph and others, and targets |
| [07 Red team: safety](research/07-redteam-safety.md) | 16 ways to break the draft |
| [08 Red team: speed](research/08-redteam-speed.md) | Cost model, and the smaller design |

Reports 07 and 08 attack the [draft candidate](research/draft-candidate.md), not this page.

Run the Blood models:

```sh
cd docs/research/models
~/.blood/bin/blood test commit_cleanup_tests.blood placement_change_tests.blood
```

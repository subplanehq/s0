# s0 architecture

**Date:** 2026-12-23
**Status:** design. The code is being built by the [build plan](build-plan.md). This page replaces README section 5 and section 4 of the [options page](architecture-options.md).

s0 stores S3 objects on 1 to about 64 machines as one binary, with no outside services. This page says how the core works, why, and how sure we are. Two pages go with it: [AI workloads](ai-performance.md) and [running s0](operations.md).

**How sure we are.** Each claim carries one of these labels:

| Label | Meaning |
|---|---|
| **Measured** | We ran it. The linked spike says on what |
| **Modelled** | A program tried every order of events within small bounds, or simulated many random runs |
| **Derived** | Arithmetic from measured or published numbers |
| **Unproven** | Our judgment. Nothing has tested it |

`m` is the number of machine losses that never cost a confirmed object.

---

## 1. The design in one page

```text
S3 clients ── TLS proxy ── Gateway process: signatures, policy, checksums, coding
                              │                        │
                   keys, bodies up to 16 KB      bigger bodies
                              ▼                        ▼
                       One Raft group ── tables ─► Blob store
                       keys, small bodies,          immutable coded blobs
                       cluster state                on every disk
```

1. **One log decides everything.** An object exists once its entry is confirmed in the Raft log. Nothing else can create or remove one.
2. **Everything big is an immutable blob** with an ID that is never reused. A blob is coded across disks as 8+4 or 4+4, or copied on very small clusters.
3. **The leader writes its own tables into the blob store.** The other voters keep only the log and recent writes in memory. So a new voter copies almost nothing, and a new leader serves at once.
4. **Each disk looks after itself.** It keeps a memory index from blob ID to place, and cleans its own space. Metadata never names a place on a disk.
5. **It starts with one Raft group.** All formats already carry group and range numbers, so groups can be added later without rewriting data.

**What one group can do:** about 65,000 PUT/s and 1.3 million GET/s at 4 KB for the whole cluster, however many machines it has. Objects of 1 MB and up aren't limited by it up to at least 64 machines. *Derived, [A2](spikes/A2-scale-out.md): 81,000 PUT/s before med chose the extra log copy in section 4, which costs about a fifth.* The likeliest reason to need more is AI jobs that read small ranges from many files: about 6 of the most demanding GPUs could use up the GETs.

**Why this one:** it has one commit path and one replication protocol. The [protocol models](spikes/03-protocol-models.md) broke no promise in it, and [spike 1](spikes/01-small-objects.md) measured 28 to 31 times RustFS's synced small PUTs, though with a server that does far less.

---

## 2. Parts of a machine

One binary, two processes:

| Process | Does | Why separate |
|---|---|---|
| **Gateway** | HTTP, signatures, policy, checksums, coding | A crash while parsing a request can't take down storage. Costs 10% of small PUTs and 6% of small GETs (*measured*, spike 1) |
| **Storage** | Raft, tables, disks, repair | |

- Both talk through the same protocol as remote machines, so there is one path to test.
- **Every role is a pure function:** an event goes in, a new state and actions come out. That lets a whole cluster run from one seed. 1,000 of 1,000 seeds replayed exactly (*measured*, [spike 4](spikes/04-three-machines.md)).
- Sockets use one event loop per core. Each disk has one writer that syncs for everyone waiting, and a fixed number of readers. A hung disk can then block only its own readers.
- **Three priority classes** cover disk, network and CPU: (a) reads, log and metadata, (b) uploads, and repair of data with no margin left, (c) all other background work.

---

## 3. Protection

| Machines | Code | Promise `m` | Voters | Bytes stored per byte |
|---|---|---|---|---|
| 1 | 8+4 or 4+4 across disks. A plain copy on one disk | Disk losses only | 1 | 1–2 |
| 3 | 4+4 | 1 | 3 | 2.0 |
| 4–5 | 4+4, or 8+4 chosen at install | 1 | 3 | 2.0 or 1.5 |
| 6–11 | 8+4 | 2 | 5 | 1.5 |
| 12 and up | 8+4 | 3 | 7 | 1.5 |

- **The cluster picks the code:** the cheapest one whose placement keeps `m` on the disks that are present. If machines have only one or two disks, that is `m`+1 plain copies.
- **Full promise or refusal.** A write is confirmed only when the shards *already synced* survive any `m` machine losses. It is never a fixed count, and there are no weaker "degraded" writes. With up to `m` machines down, 8+4 or 4+4 still fits at every size from 3 to 64, given enough disks (*derived*, by trying every case).
- **Placement groups** are lists of 12 or 8 disks with a limit per machine, about 100 groups per disk. The map lives in cluster state and has a version.
- **Growth never lowers protection.** The published promise rises only when the voters and every old blob meet it. If machines differ in size, that can cut usable space, so it then waits for the operator.
- 4+4 is 8+4 with four empty data shards, so one coding kernel serves both.

---

## 4. Writing

### Small objects, up to 16 KB

1. The gateway checks the signature, policy and checksum, then sends the body with its metadata to the leader.
2. The leader appends one entry and sends it to the voters at once, without waiting for its own sync.
3. Each voter syncs the entry, then its disk note (section 7), then answers.
4. At the same time, the leader writes the same batch of entries to the blob store as a coded **log piece**.
5. With a majority of voters *and* the piece synced, the object exists. The client gets 200.

That is two round trips and one commit. The note adds one small sync, and the piece adds one sync on each disk that holds a shard of it. All of them serve the whole batch. Neither has been timed.

### Why every write waits for a log piece

Med chose on 2026-12-23 that nothing confirmed may be lost, even if every voter's log disk dies at once. The voters alone can't promise that.

- **An entry is confirmed** up to the lower of two positions: what a voter majority has, and what the synced pieces hold.
- **A piece's shards** must survive any `m` machine losses, and also the loss of every voter's log disk at once. So enough of them go on other disks: off the note disks too where that is possible, otherwise only off the log disks. A note holds nothing that a restore needs.
- **A new leader** first writes one piece with everything since the last checkpoint, through its own first entry. It counts as one unit, and nothing is confirmed or served before it is synced. Continuing where the old leader's pieces end looks cheaper, but a slow old leader can then replace a confirmed entry. The model found that.
- **Each piece carries its term and start position.** A later piece counts only when all earlier ones have arrived.
- **A restore** is the newest checkpoint plus the pieces after it, applied by term. Pieces are freed only when no kept checkpoint needs them.
- **The price at failover:** up to 512 MB is sent again, about 0.3 s at 25 Gbit/s and 0.7 s at 10 (*derived*). On slower links the leader flushes earlier, so that this never takes more than about half a second (*unproven*).
- **What is survived:**

  | Lost at once | Two or more disks in each machine | One disk in each machine |
  |---|---|---|
  | Every log disk | Nothing confirmed is lost, also while up to `m` machines are down | Not with 3 machines. With 4, 6 or 7 not while the machines without a voter are down |
  | Every log disk *and* every note disk | Only if there are enough other disks. With 3 machines of 2 disks, that is every disk there is | The same disks |

  Checked for 3 to 12 machines with 1 to 4 disks each, on the placement rules alone. `status` says when there is no extra copy. Whether writes should stop then is open: today they go on.

Both the parallel write and the restore held in models with three voters and two or three entries, and all their planted bugs were caught (*modelled*, [spike 7](spikes/07-lose-all-metadata.md)). The added delay is not measured.

### Larger objects

1. The gateway cuts the body into blobs of at most 64 MiB, each in its own placement group. It codes each blob as data arrives, with fixed memory per upload.
2. Before confirming, it checks that the stored block checksums add up to the client's checksum, and that the parity is right.
3. Storage machines sync their shards and answer.
4. One log entry commits the object, as above. **This is the moment it exists.**

That is three round trips and two syncs in a row. On a single machine, data and log are written together and recovery checks the recent blobs (*unproven*).

### How one blob is laid out

| Object | Layout |
|---|---|
| Up to 16 KB | In the log first. At a flush, packed into a 64 MiB blob, with each object whole inside one shard, so a read touches one disk |
| 16 KB to 1 MiB | 8 equal data shards (4 with 4+4), rounded up to 4 KiB |
| Above 1 MiB | Stripes of 128 KiB per shard. A 6–49 KB range usually touches one disk |

The shard size and code are fields in the blob header, so they can change later.

### Conditions, retries and multipart

- **The leader judges conditions** such as "only if absent", and writes the answer and the resulting rows into the entry. It judges only when no earlier write to that key is still unapplied. Followers can't judge, because they have no tables.
- **Refusals are remembered like successes.** Otherwise a late copy of a refused PUT could succeed after its data was freed.
- **Each gateway start is a session** with a number from the log. Blob IDs are `session.sequence`, so creating one asks nobody. The number includes a restore generation, so IDs don't repeat after a restore.
- **Client retries** that carry the same request ID (`amz-sdk-invocation-id`) take effect once and get the first answer, for 5 minutes. The window is *unproven*. At 65,000 writes/s it costs about 470 MB of memory (*derived* at 24 bytes each).
- **Parts of an upload** are records under the destination key. Complete reads the part list from the log, not from the gateway. Repeating it returns 200 while that object is still current, then 404.

### What a client is told

A header or condition that s0 doesn't support is refused, never ignored. An upload with an RDMA header, for example, has an empty body, so ignoring the header would replace the object with an empty one.

| What happened | Answer |
|---|---|
| Entry confirmed | 200 or 204 |
| Condition false | 412, final |
| Timeout, leader change, power cut or fenced gateway | 503, "unknown". Never "it didn't happen" |

---

## 5. Reading

1. The gateway asks the leader where the object is. The answer names blobs, or holds the body if it is still in memory.
2. It starts fetching data at once, while the leader confirms with a majority that it still leads.
3. The first byte goes out only after that confirmation, and only for a confirmed entry. HEAD, LIST, 404, 304 and 412 follow the same rule.

- **No time-based leases.** Wrong clocks can't cause a stale read.
- **Checks are shared.** Each gateway keeps one leader check in flight, carrying every waiting key. A read may join only a check that hasn't been sent yet.
- **Every block is verified** at the gateway against its checksum. A bad or slow shard is replaced by any other, and a bad one is repaired.
- **A read that finds a blob gone** looks the key up again. A long download that loses its data fails visibly.
- **A late shard** is not waited for. The gateway rebuilds it from the others.
- **Two readers of the same blocks** on one gateway share the fetch. There is no gateway data cache in the first build.

Numbers for AI jobs are in [AI workloads](ai-performance.md).

---

## 6. Metadata

- **Order:** `(bucket ID, key)` holds the current version, and `(bucket ID, key, version)` holds history. They are separate, so old versions don't slow a listing. Bucket IDs are never reused.
- **Keys are plain bytes.** `a` and `a/b` can both exist, and `/a` is not `a`.
- **Flush:** when recent writes reach 256 MB, or 60 seconds after the first one (both *unproven*; 512 MB took too much memory, because the log holds the same bytes), the leader writes sorted tables and packs of small bodies as blobs. One log entry then publishes them.
- **Compaction** merges tables and rewrites packs with many dead bodies. It is the only thing that cleans packs.
- **Listing** stops after a fixed amount of work and returns a short page with a token. So a prefix with millions of fresh deletes can't stall it (*unproven*).
- **Leader cache:** tables are cached on its SSD. After a failover the cache is cold. With 100 million objects per machine on 16 machines, refilling it takes about 13 minutes (*derived*). A follower may keep a warm copy. It is only a cache, so it can't cause wrong answers.

### Cluster state

It sits in the same log, apart from object keys: the cluster ID and restore generation, each machine's public key, zone and version, each disk's ID and state, hashed join tokens, the group map, and one record per running job such as a drain or replacement. How machines join and leave is in [running s0](operations.md).

### Rules for the log and tables

Each one lost data, or got stuck, when we broke it on purpose ([spike 3](spikes/03-protocol-models.md), [spike 4](spikes/04-three-machines.md)).

1. On a flush entry, a voter drops recent writes only up to the flushed position.
2. Retry records are saved as of that position, not as of the entry that announces the flush.
3. The log is trimmed only up to the last flush, after the table list is saved.
4. A new leader cleans up and serves only after its own first entry is confirmed.
5. A compaction that skips the oldest table keeps its delete marks.
6. Tables and packs belong to the table list. Cleanup asks that list, never the keys.

### Freeing data

**Fence, then check, then delete.** Clocks only decide when to try. Nothing is freed while a metadata restore is running.

- **Uploads that never committed:** the log first refuses that gateway session for good. Then the key is checked for a reference, open uploads included. Only then is the blob freed. A refusal caused by the fence frees nothing by itself.
- **Replaced and deleted objects:** a plain PUT doesn't look up what it replaces, so its entry can't name the old blob. A background job on the leader finds it soon after. Compaction finds whatever the job missed. A blob is given up only after the entry that replaced it is confirmed.
- **Checkpoints:** each flush saves the table list, retry records and cluster state as a blob. Old checkpoints are kept for 24 hours and expire oldest first. A blob's bytes go only when no kept checkpoint names it. That gives a day to undo a bad cleanup. When disks pass 75% full, checkpoints expire sooner.
- **Copies copy bytes.** Two keys never share a blob, except inside packs.

---

## 7. Disks

A disk is a directory on ext4 or XFS.

| Area | Holds | Space is freed by |
|---|---|---|
| **Raft log**, on SSD | Entries, in files written in advance and reused | Trimming after a flush |
| **Shard log** | Shards under 64 KB, and the record of every large shard | Cleaning the emptiest segments |
| **Large shards** | Shards of 64 KB and up, one piece each | Marking the space free. They never move |

Blobs are written with direct I/O, in pieces of 256 KiB or less. Through the page cache, checkpoint writes pushed read p99 to about 3 seconds (*measured* on a cloud disk, [read path checks](spikes/ai-reads.md)).

**Memory index.** Each disk maps blob ID to place in memory, at 10.7 bytes per shard with one disk read per shard (*measured*, [spike 5](spikes/05-shard-store.md)). Metadata holds no location hint: spike 5 found 55% of hints stale. A billion objects of 16 KB and up on 16 machines need about 8 GB per machine (*derived*). Smaller objects need almost none, because they are packed. The heavy case is few machines with much data: 160 TB of 128 KB objects on 4 machines needs about 26 GB each.

**Cleaning cost:** 2.21 bytes written per byte at 75% full (*measured*). It passes 3 between 80% and 85%, so 80% counts as full.

**Hard disks:** objects under about 8 MB land on an SSD in the same machine and placement group, then move to that machine's hard disk. Metadata doesn't change, so there is no second commit (*unproven*).

### Rules for the shard log

1. Sync records before writing the footer that lists them.
2. Clean only segments sealed before the last completed checkpoint of the index.
3. Land an overwrite before reusing the space of what it replaced.
4. Keep moved data apart from new data. Mixed, the cost was 3.35 under skewed load.
5. **While recovering, clean all or nothing.** Fill one spare segment, and count it only once its footer is synced. This fixes the open flaw in spike 5, where repeated crashes left a store that couldn't start ([spike 11](spikes/11-core-gaps.md)).

### Disks that lie

[Spike 6](spikes/06-disks-that-lie.md) planted 80,520 faults. None went unseen with these rules.

- **Every checksum covers the blob ID and shard number,** so a misplaced write is caught.
- **Every shard carries checksums of all the blob's data blocks:** 4 KiB blocks for its own data, 16 KiB blocks for the rest. Together about 0.3% of space (*derived*). Data rebuilt from parity is checked against them.
- **Block checksums use the CRC the client sent** (CRC32 by default in AWS SDKs). They combine into the checksum of the whole object, so bytes are read once. CRC64NVME is computed only when a client asks, because Blood runs it at 25% of C.
- **Scrubbing** recomputes parity. Reading each shard's checksum isn't enough.
- **After a failed sync the disk is out** until it is rewritten. Syncing again reports success falsely.
- **A damaged log entry means "unknown", never "absent".**

**The voter's note.** A disk that loses its last log write, or an old disk put back, looks just like a slow voter. So each voter keeps a small note on a *second* disk: term, vote, and the length and last term of its log. The order is log, note, answer. After a restart:

- If the log doesn't match the note, the voter is in doubt and doesn't vote. The doubt itself is written in the note.
- Doubt ends when the current leader has given it that leader's own entry, and everything it had confirmed to that same leader.
- When a new leader overrules unconfirmed entries, the note is lowered first, and only to the point where both logs agree. Lowering it to zero lost a confirmed write in the model.

This answers the question spike 3 left open, and needs no operator (*modelled*, [spike 11](spikes/11-core-gaps.md)). It does **not** cover a machine with one disk, or a whole machine restored from a backup. The first gets a health warning. The second must rejoin as a new machine.

**Changing voters.** One voter is added or removed at a time, so replacing one takes two steps, and so does growing from 1 to 3. A leader starts a change only once its own first entry and the last change are confirmed. A blank log disk always gets a new voter number, never the old one (*modelled*, spike 11).

---

## 8. When things fail

| Failure | What s0 does | Evidence |
|---|---|---|
| Leader dies, freezes or is cut off | New leader. Writes pause about 1.7 s, worst 4.0 s, plus up to about 0.5 s to send the log tail again (section 4) | Modelled, 52,000 runs. The extra is derived |
| Planned restart | Leadership is handed over first. About 0.1 s, worst 2.2 s | Modelled |
| Voter dies | No pause. After 15 minutes another machine takes its place, copying only the table list, retry records and recent log | Pause modelled. Changing voters modelled, copying unproven |
| Leader's disk hangs | No election needed: the other voters are a majority | Modelled |
| Old log disk returned, or last write lost | Voter in doubt until repaired | Modelled |
| Data disk or machine dies | The group map moves to a new version. Machines refuse the old version, report every shard they hold, committed or not, then repair starts. Least margin first | Order modelled in Blood. Speed unproven |
| Bit rot, lost or misplaced write | Caught by checksum or parity check, rebuilt from other shards | Measured, spike 6 |
| Full power cut | Voters restart from their own disks and elect. Nothing waits for the cluster to be up first | Modelled |
| Cluster full | New data is refused at 80%, counting the declared size of uploads still running: in spike 2, half-written uploads alone filled a disk. Log and blob space for at least one full flush is reserved, so deletes still work | Reserve modelled. The 80% derived |
| More than `m` whole machines lost | Reads and writes stop. An operator can open what is left read-only | Unproven |
| All voter disks lost | An operator starts a restore: the newest checkpoint found by scanning disks, plus the log pieces after it. It first seals a majority of the old voter machines, so two clusters can't both be live | Modelled, [spike 7](spikes/07-lose-all-metadata.md). No code yet |
| Clocks wrong | No effect on order or reads. A lock ends only when the lowest clock of a majority says so | Modelled, one wrong clock of three |
| Gateway dies mid-upload | Client retries. Its blobs are freed after its session is fenced | Modelled |

**A bucket is deleted** by closing it in the log first, then checking that it is empty.

---

## 9. Growing past one group

Add a group when the leader stays above about 70% of its network, CPU or log limit, or past about 64 machines (*unproven* trigger).

| Fixed from day one | Left out until needed |
|---|---|
| Group, range, epoch and sequence in every log record | Splitting, merging and moving ranges |
| Tables belong to ranges, each with its own key bounds | Balancing load between groups |
| Lookups go through a range table, even with one range | Several groups sharing one disk log |
| Cluster state is kept apart from object keys | |
| Cluster state lists which ranges name each table and pack | |
| Objects name a placement group, never a machine | |

**How a range will move:** freeze it, flush it, then cluster state alone decides the next owner. Retry records travel along. Each owner accepts an epoch once, and the old group never frees the range's tables. This held in the model with two groups and up to three moves, though the largest run was cut off by its time limit.

**The path to 1,000 machines** is about 8 groups led per machine. The model reaches 63 million 4 KB PUT/s. It misses its mark on 4 KB GETs, keeping 78% per machine where the mark is 80%. s0 advertises only the largest cluster it has tested.

---

## 10. The promises, and what keeps each

| README promise | Kept by | Still open |
|---|---|---|
| 1. No lost writes | Confirm by surviving shards. Log, note, answer. A log piece in the blob store. Version change before repair | Nothing combines a voter change with a lying disk |
| 2. No partial objects | One entry makes the whole object visible | — |
| 3. Strong consistency | One log. Reads confirm the leader | — |
| 4. Correct conditions | Leader judges and logs the verdict | — |
| 5. No silent corruption | Checksums tied to the client's, parity check before confirming | Two faults at once |
| 6. No early deletion | Fence, check, delete. Never-reused IDs. Kept checkpoints | — |
| 7. Locks hold | Judged at the log, lowest clock of a majority | Most clocks wrong together |
| 8. No access by default | One authorization point for every request. Machine identities. No default secrets | Protocol between machines not chosen |
| 9. Honest uncertainty | 503 "unknown". Retries by request ID | — |

"Modelled" always means small bounds: one or two keys, a few requests, one or two faults. No single model combines all parts.

---

## 11. What the numbers say so far

| Target (proposed) | Now | Label |
|---|---|---|
| 3,000 synced 4 KB PUT/s per core | 24,800 with one process, on a disk where syncs are nearly free | Measured, spike 1 |
| 10,000 4 KB GET/s per core | 55,000 with an index in memory | Measured, spike 1 |
| 4 KB PUT p99 under 8 ms | 2.4 ms at 16 connections, 9 ms at 64, 24 ms at 256 | Measured. **Missed above 16** |
| Uploads at 70% of a C server | 83–96% with disk writes on | Measured, [spike 2](spikes/02-uploads.md) |
| Each upload step at 70% of C | MD5 100%, CRC32 71%, 8+4 71%, **CRC64NVME 25%** | Measured. **Missed for CRC64NVME** |
| Failover under 5 s | Worst 4.0 s, plus up to about 0.5 s for the log tail | Modelled, extra derived |
| Cleaning under 3x | 2.21x at 75% full | Measured |
| Reads during a checkpoint: p99 at most 3 times its value alone | 8 ms against 0.7 ms, about 11 times, on a shared cloud disk | Measured. **Missed** |

**MD5 is the largest CPU cost of an upload,** at 1.6 core-seconds per GB against about 0.3 for CRC32 and coding together (*derived* from spike 2). S3 clients expect it as the ETag of a plain PUT, so it stays on by default.

**Uploads for hours are still open.** With 2,000 slow clients for 30 minutes, the event-loop server cut off no upload, and its peak memory grew 2.3% (*measured*, spike 2). The planned 8 hours were not run. If memory turns out to grow, only the gateway's upload code changes, not this design.

---

## 12. Choices only med can make

We go on with the recommendation until med says otherwise.

| # | Choice | Recommendation |
|---|---|---|
| 1 | Default at 4–5 machines: 4+4 stores 2.0 bytes per byte, 8+4 stores 1.5 but then survives only one machine and one disk | **4+4**, with 8+4 offered at install |
| 2 | Two machines: the README says "1 to 1,000", but two can't outvote each other | Say **"1, or 3 and more"** |
| 3 | Reword four promises that can't hold as written | **Yes.** 3: every listing that *starts* after the confirmation. 6: a running read returns the right bytes or visibly fails. 7: assumes most clocks are right. 9: "reported as unknown", not "safe to retry" |
| 4 | Pass marks. None is approved yet | **Approve the spikes' marks**, and replace "eleven nines" with an exact check that no allowed set of failures loses data |
| 5 | The [AI targets](ai-performance.md#proposed-targets), such as 1.5 GB/s of large reads per core | **Approve as goals.** Two are missed so far and need a real NVMe drive |
| 6 | CRC64NVME misses its mark because of Blood | **Go on.** Compute it only on request, and ask Blood for a 128-bit multiply |
| 7 | S3 access lists (97 tests) and the AWS-style user API (68 tests) | **Leave access lists out.** Decide the user API with the security work |
| 8 | A small paid AWS test, and at least 4 real machines for spike 10 | **Yes to both** before any speed claim is published |

**Already settled by med:**
- Start simple with one Raft group, and keep the way open to scale later.
- Lose nothing even if every metadata disk dies at once, at the price of an extra copy that every write and delete waits for: at least one more round trip and one more disk sync. Both run beside the Raft round, which should hide most of the delay.

---

## 13. Not designed or not tested

- **No real hardware:** no NVMe with real flushes, hard disk, real network or power cut has been used.
- **Protecting reads while a checkpoint is saved** works for the processor but not yet for the disk. Test this first on a real NVMe drive.
- **Upgrades with mixed versions** have no model.
- **Placing shards of 16 to 64 KB directly,** outside the shard log. It would cut both cleaning and index memory, for up to 25% padding. Worth a test before the format is fixed.
- **Encryption at rest** has its own page: [encryption.md](encryption.md).
- **Several sites**, two-way replication and event notifications.
- **The protocol between machines** and how machines prove who they are to each other. [Running s0](operations.md) covers joining.
- **The whole design** hasn't been attacked by a red team since these changes.

**Reopen this design if** small PUTs fall under twice RustFS on a drive with real flushes, one group orders fewer than 10,000 commits/s, a real failover takes over 5 s, or real workloads keep disks above 80% full.

# 04. Correctness: where the protocol breaks, and how to know it doesn't

Labels: **[measured]** I ran it. **[source]** I opened it (list in section 7). **[derived]** arithmetic shown or follows from a trace. **[judgment]** opinion. Paths like `std/sim/fs.blood` are inside the Blood checkout.

## 1. Verdict

- The write path in README 5.5 loses committed objects. A 9-step trace shows it **[measured]**. The cause: the reservation and the commit are judged in different places.
- Four promises can't hold as written: 1 (degraded writes), 6 (unlimited running reads), 7 (wrong clocks) and 9 (retrying conditional writes).
- Never-reused data IDs, a fence inside the key's own Raft log, and machine-local compaction remove most of the races below as a class.
- `pkg/verify` works outside Blood's repository and is good enough for spike 2. `std.sim` is not yet good enough to test disks or a whole cluster.

## 2. Flaws found

### F1. Cleanup races commit (fatal, promises 1 and 6)

README 5.5 doesn't say who judges expiry. If the reservation lives with storage, the metadata range can't see it. Counterexample from the model **[measured]**:

1. Gateway reserves. 2. It writes. 3. Storage syncs and confirms.
4. Gateway checks the reservation: still valid. 5. It sends the commit, then pauses, or the message is delayed.
6. The reservation expires. 7. Cleanup asks metadata for a reference: none.
8. The commit applies, so the client will be told 200. 9. Cleanup reclaims the data. **The object exists and its bytes are gone.**

Judging expiry by the metadata leader's clock gives the same 9 steps, because two clocks can disagree. Amazon found the same shape inside one machine: reclamation dropped a chunk just before compaction published a pointer to it **[source: S1, issue 14]**.

**Fix:** clocks may decide *when* to try cleanup, never *whether* it is safe. Cleanup first writes a fence into the log that would apply the commit, then looks for references in that log, then reclaims.

### F2. Placement changes between sync and commit (fatal, promise 1)

Model of 2+1 coding **[measured]**: all three pieces are synced on machines 0, 1, 2. The commit is in flight. Machine 0 dies. Repair lists the group's objects from metadata, doesn't see this one, and declares the group healthy. The commit applies. The object stays one piece short, and nothing knows.

Two obvious repairs also fail in the model:

- Taking inventory from storage while machines still accept the old epoch (8 steps).
- Letting a writer combine confirmations from two epochs (12 steps). Piece 0 was confirmed by a machine that has since died.

**Fix, which passes:** machines first refuse the old epoch, then report what they hold *including uncommitted pieces*. A writer that meets a new epoch confirms every piece again.

### F3. Degraded writes contradict promise 1 (serious)

Seven machines, 4+2: the table promises 2 losses. Two are down, and a 4+1 write is accepted because it survives "one more loss". Both machines return. Before repair reaches the object, two machines holding its pieces die. Three pieces remain and four are needed. **Two losses destroyed a confirmed write** **[derived]**.

**Fix:** when a full stripe doesn't fit, change the code and not the tolerance: 3 copies for the 2-loss tier, 4 copies for the 3-loss tier. Those objects use 3× or 4× space until converted.

### F4. Compaction (serious)

- **Copies.** If a server-side copy shares data, the segment header names the original key. Compaction finds that key deleted and drops bytes the copy still uses. Copy the bytes instead: reference counts across ranges need cross-group transactions.
- **Paused reader.** A gateway resolves segment 7, pauses, then reads. Storage can't know about that read. If the location was reused, the reader gets another object's bytes with a valid checksum: 12 steps in the model **[measured]**.
- **Range split.** Compaction asks the old parent range, which answers "not referenced" unless it refuses keys it no longer owns.

### F5. Retries (serious, promise 9)

| Request whose reply was lost | What the retry sees | Can the client tell? |
|---|---|---|
| Plain PUT | Writes again. If another client wrote in between, that write is overwritten | No |
| PUT with `If-None-Match: *` | 412, because its own object is there | No. AWS defines 412 as "there's an existing object" **[source: S5]** |
| CompleteMultipartUpload | `NoSuchUpload`, which AWS says may mean "aborted or completed" **[source: S6]** | No |
| DELETE | Deletes again, possibly a newer object | No |

**Fix:** Cloudflare has clients attach a write ID and compare it after a 412 **[source: S7]**. s0 can do better: remember results by request ID in the key's range, in the same log entry as the commit. AWS SDKs can supply the ID: botocore sends `amz-sdk-invocation-id`, and its tests check that every retry carries the same one **[source: S8]**. Scope the ID to the credential, bucket and key, and keep results for a stated time. Without an ID, the 412 stays ambiguous.

A timeout means 503 and "unknown", never "it didn't happen". The model breaks that shortcut in 6 steps **[measured]**.

### F6. Disk and identity faults

| Case | Failing sequence | Fix |
|---|---|---|
| **Corrupt Raft log** (fatal) | Replica 1 finds a bad checksum and truncates. The other two holders crash. Replica 1 and two lagging replicas elect a leader, and committed entries disappear. The paper found this in ZooKeeper and LogCabin **[source: S2]** | A bad entry is "unknown", not "absent". Recover it from peers. Truncate only an unfinished tail |
| **Old disk returned** (fatal) | A and B hold entry 101, C lags. A comes back with last week's disk. A and C elect C. Entry 101 is lost with no machine lost. Raft forbids rejoining under the old identity after losing state **[source: S4]** | Every boot takes a new, higher epoch from the control group. A lower epoch may join only as a new, empty member |
| **Cloned identity** (fatal) | Both copies vote in one term, so there can be two leaders | The same boot epoch: the second boot shuts out the first |
| **Failed sync, then process restart** (fatal) | ext4 and XFS keep the new data in memory and mark it clean **[source: S3]**. The restarted process reads it back, trusts it, and confirms it. Power fails | Record "disk failed" in the control group, not only in the process. Recover by reading the device and not the page cache |
| **Lost or misdirected write** (serious) | An old metadata page with a valid checksum is served as current | Bind checksums to identity (data ID, offset). Store each block's checksum in its parent |

Reading around the page cache needs `O_DIRECT`, which README section 7 says Blood lacks. That argues for the small kernel package.

### F7. Rebuilding metadata from segment headers (serious)

Headers can't know what happened later. A rebuild would:

- bring back deleted objects, because deletes and delete markers leave no data
- publish uploads that failed or were refused with 412
- lose retention extensions, legal holds and tags, which breaks promise 7

**Fix:** treat it as salvage into a separate read-only bucket. For real recovery, store metadata snapshots and logs as erasure-coded data. For the README's 40 TB, one snapshot is 40 × 11/8 = 55 TB across the cluster **[derived]**.

### F8. Object lock and clocks (serious, promise 7)

A leader's clock jumps ten years ahead, and a permanent delete passes the retention check. No clock-free fix exists, because retention is a date. **Fix:** stamp time into log entries and never let it go backwards. Allow expiry only when a majority of machines agree the date has passed, and refuse if clocks disagree beyond a limit. Check locks when the delete *applies*. Lifecycle, bucket deletion and replication must use the same path.

### F9. Smaller flaws

- **Listing.** A listing that crosses ranges can show a later write and miss an earlier one, if both overlap the listing. Promise 3 still holds for writes confirmed *before* the listing starts. Say that, and don't promise a snapshot.
- **Multipart.** Upload state must live in the destination key's range, so one log orders abort against complete. An abort that loses must not free parts.
- **Tier changes.** At the seventh machine the table says "2 losses", but metadata groups still have 3 members and lose their majority after 2. Report the minimum over all objects and groups, not a number derived from machine count.
- **One machine, two disks.** Two Raft copies need both to form a majority, so one disk failure stops writes.
- **Delete under partition.** The client gets 503, still reads the object, and the delete applies later. Legal, but document it.
- **Upgrades.** Old and new binaries that apply one log entry differently will diverge. Keep a cluster version in the control group. New entry types wait until it is raised, and rollback ends there.
- **Encryption keys.** Losing the master key loses everything. It needs the metadata's protection plus an operator export.

## 3. Architecture options

| Option | How it works | Buys | Costs | Fails if |
|---|---|---|---|---|
| **A. Intent in the key's log** (README, repaired) | A record is written to the key's range before any data. Commit consumes it. Cleanup deletes it | Handles late, duplicate and lost commits | 2 Raft commits per PUT instead of 1. The first must finish *before* data is sent: starting both together loses data (8-step trace) **[measured]** | The abort isn't replicated |
| **B. Session fences, no reservations** | Each gateway process has a session ID. Data IDs are `session.sequence`. Cleanup of a dead session writes a fence to the key's range, then looks for references | 1 Raft commit per PUT. No expiry clocks. Fence writes grow with gateway crashes, not with requests | A fenced gateway loses all its running uploads. Orphans wait until the session is fenced | A commit is applied twice. The model then brings back a deleted object in 7 steps **[measured]**. A split must copy the fences |
| **C. Small objects in the log** | The bytes travel inside the metadata commit | No orphans, no placement race, no cleanup race | Raft writes the bytes to every metadata copy: 3, 5 or 7 times | The size limit is too high |
| **D. Machine-local compaction** | Metadata stores group and data ID, never an offset. Each machine maps ID to location | Compaction touches no metadata, so F4's split and stale-map cases vanish | A local index: 100 billion large objects × 11 pieces × 40 bytes / 1,000 machines = 44 GB per machine on SSD **[derived; 40 bytes assumed]** | That index is corrupted. It can be rebuilt from local segments |

ShardStore already works like D **[source: S1]**. Two of its 16 listed bugs (10 and 15) involved identifiers wrongly assumed unique, so ID allocation needs its own test.

**Strongest rival:** storage groups that own small ranges outright, so data and metadata commit in one log. It removes F1 completely. I'd reject it for large objects, whose full stream would pass through consensus **[judgment]**.

## 4. Recommendation

**Choose B + C + D**, with these rules:

1. Data IDs are never reused, and every block carries its ID in its checksum.
2. The key's Raft log is the only judge of whether an object exists.
3. Fence, then check, then reclaim. The check uses a linearizable read, never a replica that may lag.
4. A gateway sends each commit once, or the range removes duplicates by data ID.
5. A placement change seals, takes inventory, then repairs.
6. A read that finds nothing looks the key up again.
7. Boot epochs protect machines and disks from cloned or old identities.

I modelled "send once" for B, but **not** duplicate removal by data ID. That comes next. The fallback is A, whose model already survives duplicates.

**Reject:** expiry times as a safety rule, "compaction waits for readers", header rebuild as recovery, and any success at reduced tolerance.

### Evidence built

Two models are in `docs/research/models/`:

```sh
cd /home/sam/Documents/s0/docs/research/models
nice -n 19 taskset -c 0,1 ~/.blood/bin/blood test --show-output commit_cleanup_tests.blood placement_change_tests.blood
```

All 21 tests pass in 10 to 20 seconds. The first run downloads `verify`, pinned in `package.lock` **[measured]**.

| Protocol | Bounds | Result |
|---|---|---|
| README 5.5, either clock | 2 uploads | **Loses data, 9 steps** |
| A, duplicated commits | 2 uploads | Holds: 6,262 states, 24,963 edges |
| A, duplicated commits | 3 uploads | Holds: 340,696 states, 1,910,826 edges |
| B, commit sent once | 2 uploads | Holds: 12,736 states, 58,736 edges |
| B, commit sent once | 3 uploads | Holds: 937,792 states, 6,025,008 edges |
| README placement change (F2) | 1 object, 1 change | **Under-protected, 8 steps** |
| Placement change, fixed | 1 object, 1 change | Holds: 855 states, 2,394 edges |

- The upload rows also include one power loss, one delete and a reader that may pause.
- With 2 uploads, A and B also always remove garbage eventually, even if writers stop forever.
- Twelve deliberate mistakes, on top of the three README designs above, are all caught with the expected failure.
- **Not modelled:** conditions, versions, multipart, compaction, range splits as such, more than one key, and Raft itself. "Holds" means within these bounds only.

### What Blood's tools can do today

| Tool | Can | Can't |
|---|---|---|
| `pkg/verify` state search | Exhaustive breadth-first search with shortest counterexample, liveness with weak and strong fairness, refinement against real code, mutation checks | Use several cores or disk. I measured about 63,000 states/s and 328 bytes per state, so roughly 37 million states in 12 GB **[derived]**. Symmetry reduction stops at 32,768 states |
| `pkg/verify` schedules | DPOR and DFS, with defaults of 2 preemptions and 10,000 schedules | Run real threads. It replays a hand-written harness |
| `pkg/verify` linearizability | Per-key partitioning and unknown outcomes, up to 1 million configurations by default | Split a listing by key, since a listing joins them all |
| `SimFs` | Drops unsynced bytes, tears at sector or byte level, fails one chosen sync. Each node can have its own disk **[measured]** | Bit rot, lost or misdirected writes, stale reads, slow disks. `mkdir` is durable at once |
| `SimNet` | Drops, delays, resets, one-way partitions | Duplicate messages. Partitions ignore IPv6 traffic |
| Deterministic tasks | Seeded schedules in the test VM | Control native locks and channels: the native scheduler isn't connected to `std.sync` |

After a failed sync, `SimFs` shows the *old* bytes at once **[measured]**. That matches Btrfs, not ext4 or XFS, so it can't show the restart bug in F6.

`segstore_spec_tests.blood` (990 lines) is a good template: safety, liveness, refinement of a byte-level implementation, linearizability and four mutants. But it checks a reference copy written in the test file, not the shipped store.

### Verification strategy

1. **Write every role as a pure state machine**: event in, new state and effects out, with no threads, clock or I/O inside. FoundationDB and TigerBeetle can simulate a whole cluster because of this **[source: S9, S10]**. It's the most important decision here, it's hard to add later, and it works in Blood now.
2. **Models** for each protocol, with mutants, before code.
3. **Refinement**: replay model steps against that same state machine with `verify.Sut`. ShardStore needed only 450 lines of reference models for 44,048 lines of code **[source: S1]**.
4. **Cluster simulation** like VOPR: random faults, a seed for every run, and a linearizability check per key.
5. **Schedule testing** for the few threaded parts. A Shuttle equivalent needs `std.sync` connected to the native scheduler. Even then, a pass isn't a proof **[source: S11]**.
6. **Outside checks on real machines**: Jepsen-style runs with Porcupine, plus power cuts. Simulation can't find a wrong belief about the kernel, and FoundationDB reports bugs from exactly that **[source: S9]**. Elle checks transactions, which s0 doesn't have. Antithesis is a paid service, so it's the owner's call **[judgment]**.

## 5. Spikes

| Change | Question and smallest experiment | Pass mark | Needs | Decision it flips |
|---|---|---|---|---|
| **2a (new, partly done)** | Does B hold with duplicate removal and splits? Extend the model here | 3 uploads, all mutants caught | This machine | B or A |
| **2b (split from 2)** | Conditions, multipart and request IDs: one key, 3 clients, lost replies | Every history linearizes. No false success or failure when an ID is sent | This machine | Wording of promise 9 |
| **2c (split from 2)** | Compaction and repair with sealed inventory, 4+2, two losses | No silent under-protection | This machine | Option D |
| **2d (new, before 3)** | Can the simulator lie like a real disk? Add lost, misdirected, stale and bit-rot faults, plus ext4 behavior after a failed sync | Planted bugs from F6 are all caught | This machine | Whether we trust simulation, and the need for `O_DIRECT` |
| **2e (new, first)** | One pure state machine per role, three nodes, one seed, run in Blood | Same seed gives identical output 1,000 times. At least 100 times faster than real time | This machine | The code structure of all of s0 |
| **4 (change)** | Add old disk, cloned identity and corrupt log entries | None loses a committed entry | This machine | The Raft storage format |

The new pass marks are proposals. Also replace spike 4's "1 million simulated schedules", because a count says nothing about coverage. Require that every planted bug is found, and that each rare event, such as a fence during a split, is shown to have happened. `ReachTracker` in `pkg/verify` does this.

**Order:** 2e and 2a first, then 2b, 2c and 2d, then 3 and 4.

## 6. Challenges to fixed decisions

These need the owner. No fixed decision in section 3 is challenged, but four promises can't be kept as worded.

1. **Promise 1.** It conflicts with the degraded-write rule in 5.4 (F3). Adopt the fix, or add "unless the write was marked degraded".
2. **Promise 6.** A 5 GB download at 1 MB/s takes 83 minutes **[derived]**. One stuck client could block cleanup forever. Proposed: "A running read returns the right bytes or visibly fails."
3. **Promise 7.** It can't hold if most clocks are wrong together. State that assumption.
4. **Promise 9.** "Safely retry" isn't achievable for conditional writes from a client that sends no request ID. Proposed: "An unknown outcome is reported as unknown. A retry carrying the same request ID takes effect at most once within a stated time."

## 7. Sources

- **S1** [ShardStore, SOSP 2021](https://www.cs.utexas.edu/%7Ebornholt/papers/shardstore-sosp21.pdf): sections 2, 5, 6, figures 5 and 6
- **S2** [Protocol-Aware Recovery, FAST 2018](https://www.usenix.org/system/files/conference/fast18/fast18-alagappan.pdf): figure 2, section 3.3.3. Also [Redundancy Does Not Imply Fault Tolerance, FAST 2017](https://www.usenix.org/system/files/conference/fast17/fast17-ganesan.pdf)
- **S3** [Can Applications Recover from fsync Failures?, ATC 2020](https://www.usenix.org/system/files/atc20-rebello.pdf): table 1
- **S4** [Raft dissertation](https://github.com/ongardie/dissertation): section 3.8 on lost state, chapter 6 on client sessions
- **S5** [S3 conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html), [consistency model](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html), [Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html)
- **S6** [CompleteMultipartUpload](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CompleteMultipartUpload.html), [AbortMultipartUpload](https://docs.aws.amazon.com/AmazonS3/latest/API/API_AbortMultipartUpload.html)
- **S7** [Cloudflare R2 conditional operations](https://developers.cloudflare.com/r2/api/s3/conditional-operations/)
- **S8** botocore [`handlers.py`](https://github.com/boto/botocore/blob/develop/botocore/handlers.py) and [`test_retry.py`](https://github.com/boto/botocore/blob/develop/tests/functional/test_retry.py)
- **S9** [FoundationDB, SIGMOD 2021](https://www.foundationdb.org/files/fdb-paper.pdf): section 4
- **S10** [TigerBeetle VOPR](https://github.com/tigerbeetle/tigerbeetle/blob/main/docs/internals/vopr.md)
- **S11** [Shuttle](https://github.com/awslabs/shuttle), [Porcupine](https://github.com/anishathalye/porcupine)
- **Blood** at `b834134`: `pkg/verify/{space,liveness,conc,linear,segstore_spec_tests}.blood`, `std/sim/{fs,net,env}.blood`, `std/rt/det.blood`, `std/rt/det/runtime.blood`, `std/tasks.blood`

**Not verified**

- "Systems Correctness Practices at AWS" (ACM) returned 403, so I don't rely on it.
- Whether other AWS SDKs reuse the invocation ID on retry. I opened only botocore's code. Test each one.
- What AWS actually returns when a successful CompleteMultipartUpload is repeated. The documentation is ambiguous, so test it.
- Elle's and Antithesis's own pages. My remarks about them are general knowledge.
- The disk and identity cases in F6 are traces from papers or on paper. I haven't modelled them.

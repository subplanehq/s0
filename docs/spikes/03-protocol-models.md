# Spike 03: protocol models

**Date:** 2026-12-23
**Question:** Does the design in [`architecture-options.md`](../architecture-options.md) keep its promises when anything can stop at any point, and would our models notice if it didn't?

**Answer:** Yes, within the bounds below, and without a redesign. The options page is not enough to build from, though: it leaves out rules that lose data when ignored. The ones we found are listed under [Rules to add](#rules-to-add). One fix in report 07 (B14) is not safe as written.

## Setup

- **Method:** eight TLA+ models checked with TLC 2.19 (tla2tools v1.7.4). TLC tries every order of events within the stated bounds, so there are no random seeds. TLA+ is a design tool here, not part of s0.
- **Hardware:** cloud VM, 4 virtual cores (Xeon 2.1 GHz), 15 GB memory, OpenJDK 21.
- **Also rerun:** the repo's Blood models on Blood 0.0.19 (`#5e13f0cd`). All 21 tests pass. They cover the race between repair and a late commit (F2), which is not modelled again here.
- **Pass marks:** the ones in the options page, section 6, which the owner has not approved. Each planted bug had to break the promise named in [`plan.py`](03-models/plan.py).

```sh
cd docs/spikes/03-models
curl -LO https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar
python3 run.py --jar tla2tools.jar --bugs --reach   # about 2 minutes
python3 run.py --jar tla2tools.jar --holds          # about 29 minutes
```

| Model | Covers |
|---|---|
| `Commit` | (a) PUT, conditional PUT, DELETE, multipart, lost replies, retries through a second gateway, orphan cleanup, a stalled reader |
| `Bucket` | (a) Deleting a bucket spread over two ranges, and creating it again |
| `Tables` | (b) One Raft group: flush, compaction, log trimming, blob deletion, followers without tables |
| `Ranges` | (b) Split, merge, and moving a range between two Raft groups |
| `Raft` | The log itself: damaged entries, an old disk put back, a full restart, reads |
| `Protect` | When a write may be confirmed, and when the promise may go up after growth |
| `Space` | Deleting on a full cluster |
| `Locks` | Object lock with a wrong clock, and restoring from snapshots |

## Result (measured)

| Pass mark | Result |
|---|---|
| Every planted bug is caught | **Pass: 63 of 63.** This includes all seven rules of the options page, and B6, B12 and B14 |
| The real design holds | **Pass: no promise broken in 31 scenarios.** 29 were searched to the end. 2 were stopped by the time limit, with no break up to there |
| Rare events really happen in the models | **Pass: 23 of 23** events reached, such as a commit racing a fence or a range moving while it shares a table |
| Every failed or uncertain write has a defined answer (README spike 2) | **Pass,** see [Answers to clients](#answers-to-clients) |

**One suspected bug is not a bug here.** Report 07 says a flush must never include unconfirmed entries. We planted that and nothing broke. The manifest record sits behind those entries in the same log, so it can't be confirmed without them. This stops being true if manifests move out of the log. It is listed as `harmless` in the results and not counted above.

**Two runs were changed after their first result:**
- The planted bug `old_attempt_finishes` (bucket deletion) was not caught with two deleters, because it needs three. We enlarged the bounds for the bug and for the real design.
- The first check that all garbage is removed failed. It allowed leaders to change for ever without confirming anything. It now assumes that a leader sometimes lasts long enough to confirm an entry.

### The real design

| Model | Scenario | States | Search |
|---|---|---|---|
| `Commit` | `put_inm_del` | 8,350,506 | complete |
| `Commit` | `put_put_reader` | 2,439,275 | complete |
| `Commit` | `inm_inm_del_no_request_id` | 9,055,912 | complete |
| `Commit` | `part_part_complete` | 2,254,309 | complete |
| `Commit` | `part_complete_abort` | 842,361 | complete |
| `Commit` | `garbage_always_reclaimed` | 16,978 | complete |
| `Tables` | `flush_unconfirmed` (the suspected bug) | 13,259,558 | complete |
| `Tables` | `two_puts_three_leaders` | 233,507 | complete |
| `Tables` | `restart_and_compact` | 178,056 | complete |
| `Tables` | `resent_requests` | 1,231,858 | complete |
| `Tables` | `conditions` | 397,625 | complete |
| `Tables` | `three_replicas` | 69,256 | complete |
| `Tables` | `packs` | 29,467 | complete |
| `Tables` | `power_cut` | 21,209 | complete |
| `Tables` | `deep_two_replicas` | 16,493,003 | stopped after 300 s, 4,340,568 states still queued |
| `Tables` | `deep_three_replicas` | 3,432,572 | complete |
| `Tables` | `deep_packs` | 15,517,426 | complete |
| `Raft` | `damaged_entry` | 601,724 | complete |
| `Raft` | `old_disk` | 2,250,464 | complete |
| `Raft` | `reads` | 3,423,858 | complete |
| `Raft` | `power_cut_boot` | 126,845 | complete |
| `Ranges` | `split_merge` | 85,118 | complete |
| `Ranges` | `moves` | 536,764 | complete |
| `Ranges` | `split_and_move` | 210,349 | complete |
| `Ranges` | `split_move_merge` | 102,655 | complete |
| `Ranges` | `deep` | 15,299,684 | stopped after 300 s, 4,320,969 states still queued |
| `Protect` | `3_grows_to_6` | 57 | complete |
| `Protect` | `6_grows_to_12` | 390 | complete |
| `Protect` | `12` | 6,158 | complete |
| `Space` | `reserve` | 38,590 | complete |
| `Bucket` | `three_deleters` | 1,804,574 | complete |
| `Locks` | `clocks_and_restore` | 418,676 | complete |

## Rules to add

The options page does not state any of these. Each one, when broken on purpose, breaks a promise or gets stuck in the model.

**One Raft group (needed for the first build)**

1. **The leader judges conditions, not the followers.** Followers have no tables, so they can't tell whether a key exists. The leader judges against its own log, including unconfirmed entries, and writes the verdict into the entry. README 5.2 says conditions are checked when applied, which can't work here. Spike 4 found the same thing separately.
2. **On a flush record, drop recent writes only up to the flushed position.** Newer ones exist nowhere else.
3. **Save retry records as of the flushed position,** not as of the record that announces the flush. Otherwise a restart skips writes that it takes for repeats.
4. **Trim the log only up to the last flush,** after saving the manifest.
5. **A new leader cleans up and serves only after its own first entry is confirmed.** After that its manifest is final for all older tables, so deleting them is safe even if it is deposed.
6. **A compaction that skips the oldest table keeps its tombstones.**
7. **Remember refusals as well as successes.** Otherwise a late copy of a refused PUT can succeed after its data was freed.
8. **A refusal caused by a fence never frees data.** Only the check for references does, because the commit may have landed before the fence.
9. **Complete reads the part list from the log,** and an abort or a part that arrives after Complete changes nothing.
10. **No cleanup until a metadata restore has finished.**

**A voter's old disk (replaces B14's fix)**

11. Report 07 says to refuse a voter whose disk is older than a peer remembers. That fails if the peer that remembers is cut off: the old voter and a lagging one elect a leader, and a confirmed entry is gone (14 steps). A voter whose disk may be old must hear from **every** other voter, or be approved by an operator.
    - **The cost:** with one voter dead, such a voter can't rejoin by itself.
    - **Not solved:** how a voter knows its disk may be old. Keeping a boot number on a second device in the same machine would limit the question to real cases. That is an idea, not something we modelled.

**Several groups (needed before the disk format is frozen)**

12. **Control lists which ranges may name each table.** A range is added before any log lets it use the table. A split checks that no new table appeared in between. A table is deleted when its list is empty.
13. **To move a range:** freeze it, flush it, then let control alone decide who owns the next epoch. Cancelling a move is also control's decision. Retry records travel with the range.
14. **Each owner accepts an epoch once,** so a late copy of the move order does nothing. The old group never frees the tables of a range that left.

With 12 to 14, moving a range is safe in the model, even with tables shared by two ranges. The [scale-out spike](A2-scale-out.md) depends on this.

**Full clusters**

15. **Reserve blob space, not only log space.** In the model, a log reserve alone still gets stuck. About one full flush of blob space was enough. The real amount depends on real sizes.

## Answers to clients

"Request ID" means an ID that stays the same when the client retries, such as `amz-sdk-invocation-id`.

| What happened | Answer | Then |
|---|---|---|
| Entry confirmed | 200 or 204 | The change is durable |
| Condition false, or upload closed | 412 or 404 | Final. Late copies are refused too |
| Gateway fenced before the commit landed | 503, "unknown" | Safe to retry with the same request ID |
| Timeout, leader change or power cut | 503, "unknown" | It may have happened. A retry with the same request ID takes effect at most once and gets the first answer |
| Retry without a request ID | Judged as a new request | A conditional PUT can get a 412 caused by its own success |

The last row is why the options page asks to reword promise 9.

## What this does not show

- **"Holds" means within small bounds:** one or two keys, two or three requests, up to three leaders, one or two faults of each kind.
- **Each model takes its neighbours as correct.** `Tables` assumes Raft keeps confirmed entries, and `Ranges` assumes each group's log works. No run combines them all.
- **These are models of the design, not of code.** Spike 4 is the first check of real code.
- **Not modelled:** versioned objects, changing Raft members, rack loss, several sites, mixed software versions, when retry records may be forgotten in a session that never ends, and finding the old blob of an overwritten large object. For that last one, the leader must look it up, because followers can't (derived from rule 1).
- **Liveness** was checked for garbage removal and for deleting on a full cluster, not for failover.

## Decision

Keep "few Raft logs over a blob store", with followers that hold no tables. The fallback is not needed on this evidence. The rules above should go into the design before spike 4's code grows.

**Rejected:** checking conditions on every replica (rule 1), and B14's fix as written (rule 11).

**Architecture changes:** rules 1 to 15. The options page and README 5.2 are not edited here.

**Reopen if:** manifests move out of the log, followers begin to serve reads, a second log type is added, or conditional writes span two keys.

## Planted bugs

Steps are the shortest way TLC found to break the promise.

| Model | Planted bug | Steps |
|---|---|---|
| `Commit` | README 5.5: cleanup looks for references without fencing first | 7 |
| `Commit` | Rule 1: cleanup trusts a fence that is not yet quorum-confirmed | 9 |
| `Commit` | B7: parts of an open upload don't count as references | 9 |
| `Commit` | Rule 2, B8: old blob deleted before the entry that replaces it is confirmed | 9 |
| `Commit` | Rule 4, B5: the request number lives in the object, so a delete erases it | 11 |
| `Commit` | New: a refused commit is not remembered, so a late copy of it applies after its blob is freed | 17 |
| `Commit` | New: a duplicate commit is treated as refused and its blob freed | 8 |
| `Commit` | New: a late copy refused by the fence frees a blob that is live | 10 |
| `Commit` | Storage confirms before its sync | 5 |
| `Commit` | Client told 200 before the log entry has a quorum | 5 |
| `Commit` | A timeout is reported as 'it did not happen' | 7 |
| `Commit` | Multipart: Complete uses the gateway's part list instead of the log's | 16 |
| `Commit` | Multipart: an abort that loses to Complete still frees the parts | 15 |
| `Commit` | Multipart: a part is accepted after Complete | 16 |
| `Commit` | B10: a read returns a value only the leader has | 7 |
| `Commit` | A stalled read finds its blob gone and answers 404 instead of looking again | 14 |
| `Tables` | Rule 2, B8: old tables deleted before the new manifest is confirmed | 15 |
| `Tables` | New: on a flush record, a follower forgets newer writes too | 7 |
| `Tables` | New: the log is trimmed up to what was applied, not what was flushed | 6 |
| `Tables` | New: retry records saved with a flush include later requests, so replay skips those writes | 11 |
| `Tables` | B5: a checkpoint keeps tables but not retry records | 13 |
| `Tables` | New: conditions are checked when applied, but followers have no tables to check | 7 |
| `Tables` | New: the leader judges a condition without its own unconfirmed entries | 4 |
| `Tables` | Compacting only newer tables drops a tombstone that an older one still needs | 13 |
| `Tables` | Rule 1: a new leader cleans up before its own first entry is confirmed | 7 |
| `Tables` | Cleanup deletes a table whose manifest record is still on its way | 6 |
| `Tables` | Rule 1, B7: cleanup of tables asks the keys, not the manifest | 8 |
| `Tables` | Rule 1: a pack is deleted with its first table although a newer table still uses it | 15 |
| `Tables` | The manifest names a table that is not synced yet | 5 |
| `Tables` | A leader that lost and regained its role finishes an old compaction | 8 |
| `Raft` | Rule 6, B9: a damaged log entry is treated as absent | 11 |
| `Raft` | B9: a voter with last week's disk rejoins and votes | 11 |
| `Raft` | B14's own fix: refuse an old disk only if a peer that can be reached remembers more | 14 |
| `Raft` | B14: after a full power cut every voter waits for a number from a leader | 1 |
| `Raft` | B10: a read counts replies to a round that began before it arrived | 14 |
| `Raft` | A new leader answers before its own first entry is confirmed | 12 |
| `Raft` | B10: a read returns an entry that has no quorum | 10 |
| `Ranges` | B1: after a split, one range's compaction deletes a table the other still uses | 5 |
| `Ranges` | Rule 3, B2: table references keep no key bounds, so a merge brings back a deleted object | 9 |
| `Ranges` | Rule 4, B5: a split copies tables but not retry records | 4 |
| `Ranges` | New: new ranges name shared tables before control knows they hold them | 6 |
| `Ranges` | New: a flush lands between preparing a split and applying it | 6 |
| `Ranges` | B3: the old group goes on accepting writes after control moved the range | 3 |
| `Ranges` | B4: a range moves while the old group holds unflushed writes | 4 |
| `Ranges` | Rule 4, B5: a move copies tables but not retry records | 6 |
| `Ranges` | New: the old group cancels a move without asking control | 4 |
| `Ranges` | New: a late copy of the move order resets a range that has moved on | 5 |
| `Ranges` | New: the old group treats a moved range's tables as garbage | 8 |
| `Protect` | Rule 5, B6: confirm at 11 of 12 shards, with one of 12 machines down | 11 |
| `Protect` | B6, growth: the promise goes from 2 to 3 machines before old blobs are converted | 10 |
| `Protect` | B6, growth: the promise goes up before the voters do | 10 |
| `Protect` | B15: voters drop to 5 while the promise stays at 3 | 13 |
| `Space` | Rule 7, B16: nothing is reserved, so a full cluster can't delete | 13 |
| `Space` | Rule 7: log space is reserved for deletes but blob space is not | 14 |
| `Bucket` | B12: ranges are checked one by one without closing the bucket first | 7 |
| `Bucket` | New: a stalled deleter finishes after the bucket was reopened and is being deleted again | 17 |
| `Bucket` | B12: the new bucket gets the old one's ID | 9 |
| `Locks` | B12: one machine's clock decides when a lock ends | 4 |
| `Locks` | The lock is checked before the commit, and an extension lands in between | 7 |
| `Locks` | B12: restoring an old snapshot undoes later deletes and lock extensions | 3 |
| `Locks` | B12: restoring in place although the end of the log is missing | 3 |
| `Locks` | B12: cleanup deletes blobs that only a snapshot still names | 4 |
| `Locks` | New: cleanup runs while metadata is only partly restored | 5 |

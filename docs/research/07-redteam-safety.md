# 07. Red team: safety of "Tablets over blobs"

Lens: redteam-safety. Date: 2026-12-23. Target: the lead's candidate draft.
Labels: **[measured]** I ran a model. **[derived]** follows from the trace or arithmetic shown. **[judgment]** opinion. `m` = promised machine losses.

## 1. Verdict

- **Survives with changes.** As written, it loses confirmed objects and brings back deleted ones, in two cases with no failure at all.
- Every break has a local fix. None needs a new consensus protocol.
- The seams are the weak part, not the seal protocol: blobs shared across ranges, one log shared by ranges whose owners differ, and how long nonces and fences live.
- Several breaks come from rules the reports stated and the candidate dropped.

Models (about 260 lines of Python) run with:

```sh
cd docs/research/models/redteam && for f in share_split_merge shared_owner_log nonce_and_fence read_release confirm_count; do nice -n 19 python3 $f.py; done
```

## 2. Breaks, worst first

### Fatal

**B1. Pack GC deletes a sibling's objects.** No failure needed. **[measured: 3 steps]**
1. Range [a–z] splits. Both children reference pack 0. 2. Child [a] compacts, swaps its manifest and deletes pack 0. 3. Child [z] still points at pack 0. Its objects are gone.

*Fix:* control records which ranges reference each shared blob. A blob is deleted only when that set is empty.

**B2. A merge brings back a deleted object.** No failure needed. **[measured: 4 steps]**
1. The range splits. Both children share table 0, which holds `a`. 2. `a` is deleted. 3. Child [a] compacts, drops the tombstone and stops using table 0. 4. The ranges merge. Child [z] still references table 0, so `a` is visible again.

*Fix:* every table reference carries its own key bounds. A split narrows them and a merge never widens them. With both fixes the model holds (139,677 states).

**B3. Fencing a log is not the same as losing a range.** The log belongs to a machine, ownership to a range. **[measured: 5 steps]**
1. Control moves range A from O to P. P fences and closes O's log segment.
2. O still owns other ranges, so it opens a new segment through control.
3. O, still believing it owns A, writes A there and gets its quorum. The client sees 200.
4. P never reads that segment. The write is lost.

Checking only the owner's *name* also fails: if A moves to P and quickly back, O serves its old memory (stale read, 6 steps) **[measured]**.

*Fix:* opening a segment is a control transaction that returns the machine's `(range, epoch)` list. The machine drops everything else and reloads any range whose epoch changed.

**B4. Log trimming loses a moved range.** **[measured: 6 steps]**
1. O confirms A=v1. 2. Control moves A to P. 3. O learns this and drops A.
4. All of O's *remaining* ranges are flushed, so O trims the segment. 5. P replays, and v1 isn't there.

*Fix:* control decides trimming, over every range with records in the segment. With both fixes the model holds (191,631 states). A larger run hit its 3-million-state limit with no break.

**B5. A retried PUT brings back a deleted object.** If the nonce lives in the object record, as report 03 proposes, a delete erases it. **[measured: 3 steps]**
1. The commit applies and its reply is lost. 2. Another client deletes the key and gets 204. 3. The retry finds no nonce and applies again.

Keeping nonces per session still fails if a split copies only tables and not this state (4 steps).

*Fix:* each range keeps, per gateway session, both the fence and the applied commit numbers. They are saved with the manifest, copied on split, united on merge, and dropped only once the range refuses that session for good.

**B6. "Confirm at 11 of 12" loses data when a machine holds two shards.** **[measured: confirm_count.py]**

| Case | Shards left after the loss (8 needed) |
|---|---|
| 12 machines up, 11/12 confirmed, 3 lost | 8, safe |
| **12 machines, 1 already down, 11/12 confirmed, 3 lost** | **7, lost** |
| **3 racks, 11/12 confirmed, one rack lost** | **7, lost** |
| Written on 6 machines, cluster grows to 12 and promises 3 | 6, lost |

`degraded.py` assumed every shard was confirmed.

*Fix:* replace the count with a rule: confirm when the shards *already synced* survive any `m` machine losses. Raise the published promise only after all old blobs, log segments and voters meet it. Include racks if rack loss is promised.

**B7. Orphan cleanup asks the wrong judge.** **[derived]** Rule 2.4 looks for references in "the key's range log". Table and pack blobs are referenced by the *manifest*, not by a key.
Owner O crashes, so its session is dead. The cleaner finds O's pack, sees no key that names it, and deletes it with every small object inside.

Parts of an open multipart upload are lost the same way unless part records count as references.

*Fix:* each blob header names its class and its judge.
- Object and part blobs: the key's range, including open uploads.
- Tables, packs and manifests: control. Raise the range epoch first, read the manifest second, delete third.
- "No such range" and "owner is down" mean wait, never "unreferenced".

**B8. A blob is deleted because of something not yet durable.** **[derived]**
- *Overwrite:* O applies k→B2 in memory and deletes B1, then dies before the entry reaches its quorum. Recovery restores k→B1, but B1 is gone.
- *Lost reply:* O swaps its manifest and gets a timeout. It assumes failure and deletes its new pack, which is live.
- *Copy:* `CopyObject` shares B1 with a key in another range. Deleting the original destroys the copy.

*Fix, one rule for all deletions:* delete only after the entry that removed the *last possible* reference is quorum-confirmed or accepted by control. On an unknown result, read again. Copies copy bytes.

### Serious

**B9. A corrupt or outdated log copy is taken as "entry absent".** Log 5/4: the entry is on O, X, Y, Z. O dies and X's copy has a flipped bit. Recovery asks W and X, counts two "absent" and truncates, while Y and Z hold good copies. It also happens at 4/3 **[measured: read_release.py]**. An old disk returned to X does the same **[derived]**.
*Fix:* a corrupt copy answers "unknown" and doesn't count. Every log *disk* has its own incarnation number in control. A disk with an old number answers nothing. Fences are synced before they are acknowledged.

**B10. The read release rule is too loose.** **[measured]**
- Replies to a round started *before* the read arrived can be counted, giving a stale read in 7 steps. Report 03's append-reply shortcut has this flaw.
- Ownership alone isn't enough. O returns a value held only in its memory, then dies, and the value vanishes (5 steps).

*Fix:* the round must start after the read arrives, *and* the record read must be quorum-confirmed. The rule covers HEAD, LIST, 404, 304 and 412 too.

**B11. Wrong parity has a valid checksum.** **[derived]** A memory error corrupts a parity block before its checksum is computed. All 12 shards verify. "Any 8 of 9" uses parity in ordinary reads, so a healthy cluster returns wrong bytes.
*Fix:* store the checksums of all data blocks in every shard, 32 bytes per 128 KiB stripe at 16 KiB blocks. Check reconstructed blocks against them.

**B12. Locks have three ways around them.** **[derived]**
- *Clock:* one owner alone decides expiry. Its clock jumps ten years and a DELETE of a locked version passes. *Fix:* use the lowest clock among the quorum's replies, and never let it go backwards.
- *Bucket deletion:* the check finds range 1 empty, then range 2. Meanwhile a locked PUT commits in range 1. The bucket is then removed. *Fix:* mark the bucket "closing" in all its ranges first, then check, then delete. Key ranges by a bucket ID that is never reused.
- *Snapshot restore:* Monday's snapshot undoes Tuesday's lock extensions and deletes, and its packs may be gone. *Fix:* snapshots hold blob references. Restore replays the log to its end, or goes to a separate read-only bucket.

### Stuck, or stuck until manual surgery

**B13. Recovery can't finish at exactly `m` losses.** Of `m+2` log replicas, two are left. Closing needs the tail on `m+1`. That works for m=1, but not at 4/3 or 5/4 **[derived]**. `sealmodel.py` never kills a replica, so it could not show this.
*Fix:* recovery adds new replicas through control, copies the tail there, then closes. I haven't modelled this. The fence count must be `Qw−Qa+1` per segment, not a constant 2.

**B14. Cold start deadlock.** Report 04 says every boot gets a new epoch *from control*. After a full power cut, voters need epochs to vote and need votes to issue epochs. **[derived]**
*Fix:* voters restart on their own synced Raft state. Only non-voters wait for control. A voter whose disk is older than a peer remembers is refused.

**B15. Shrinking control breaks the promise.** `degraded.py` allows m=3 writes on 5 or even 4 healthy machines. If control shrinks to 5 voters, a commit is on only 3, and losing those 3 loses the newest manifest pointers. Promise `m` needs at least `2m` voters **[measured: confirm_count.py]**. If it keeps 7 voters and 4 are down, it has no quorum.
*Fix:* include control in the "confirm or refuse" rule. Document a forced recovery that consults all survivors.

**B16. A full cluster can't delete.** DELETE needs log space, trimming needs a flush, and a flush needs blob space. With SSDs full and the log at its cap, nothing can free anything. **[derived]**
*Fix:* reserve space that only deletes, flushes and compaction may use.

## 3. What held

| Tested | Result |
|---|---|
| **One set of `m` machines holds owner, log copies, voters and shards** | Holds at every tier if everything is fully placed. Any `m` losses leave 1 of `m+1` log copies, 1 of `m+1` copies of each control commit, and enough shards (12/12 on 6 machines: 8 left; 4+4 on 3: 5 left). Each item survives every such set, so all of them do together. A total power cut adds nothing, because it was all synced **[derived]** |
| **Cold start order** | No cycle except B14: control, then shard stores, then tablets. Repair uses inventories, not tablets |
| **Deposed owner's compaction** | Its manifest swap fails if control checks range epoch *and* manifest version. |
| **Late deletes** | Safe after any delay under B8's rule, because an unreferenced blob never becomes referenced again |
| **Read holding an old location** | IDs are never reused, so it gets "not found" and looks up again. A long download can be cut off, so promise 6 needs the rewording already proposed |
| **Two owners in quick succession** | Safe if control refuses segment opens and manifest swaps from old epochs (B3) |
| **Shortened codes when machines return** | Safe. Tolerance depends on where shards were placed |
| **Placement change** | Works with 11/12 if enough members are sealed that the old epoch can't confirm |

One more rule: flush only quorum-confirmed entries. Otherwise the manifest can run ahead of the recovered log, and replay may skip new entries at those positions.

## 4. Which spike must catch what

| Spike | Must catch |
|---|---|
| **S1** commit, cleanup, dedup, split | B5, B7, B8, multipart, copy, bucket deletion |
| **S1b (new)** tablets: split, merge, flush, compaction, blob deletion | B1, B2, snapshots |
| **S2** seal | B3, B4, B9, B10, B13. It must model a log shared by several ranges, or it will pass and miss B3 and B4 |
| **S6** placement | B6, B15: check actual acknowledged sets, with machines already down and after growth |
| **S8** disk faults | B9, B11, unsynced fences |
| **S0/S10** cluster skeleton and drills | B12 restore, B14, B16 |

Seed each break as a deliberate bug. **Run S1b beside S2, before any storage code.**

## 5. Not examined

- Moving objects from SSD to HDD. It changes `(PG, blob ID)`, so per-object conditional commits return.
- Splitting one key's version history across ranges (report 03, fix 6). An overwrite would touch two logs.
- Gateways with stale bucket settings, such as versioning just turned on.
- Deletes that miss a machine that is down, which leak space.
- Torn last entries on all replicas after a power cut. B9's fix answers "unknown" everywhere, so this needs its own rule.
- Partial compaction, control's own Raft, mixed versions, several sites, and encryption keys.
- Anything beyond my models' bounds: two keys or two ranges, atomic control steps, and a perfect seal protocol in B3 and B4.

## 6. Sealed log or hardened multi-Raft?

**Sealed log, with moderate confidence, if ownership is simplified. [judgment]**

**For multi-Raft:** with local tables on each replica, B1, B2, B4 and B13 mostly disappear. After `m` losses it still has a quorum. Its core protocol is published and well studied, though report 03 found no Raft in Blood's source tree.

**For the sealed log:** s0 needs one Raft group anyway. Multi-Raft adds splits, merges, membership changes and snapshots *inside* consensus, for thousands of groups, and that is where the state space grows most. The sealed log's core is four operations, small enough to search exhaustively. These breaks fell out of models under 100 lines each. Small bodies are logged on `m+2` machines, then coded. Multi-Raft keeps 5 or 7 copies, or brings back a separate small-object path with its own cleanup race.

**The simplification that makes it the better bet:** make the *log* the unit of ownership.
- A machine owns several logs, and each range belongs to exactly one.
- Failover moves a whole log. All its ranges go to one new owner.
- A planned move of one range flushes it first, so no unflushed tail is ever shared between owners.

This removes most of B3 and B4 by construction. It costs a short write pause on planned moves and less even spreading after a failure. I haven't modelled it, so S2 should compare both forms.

**Switch to multi-Raft if** S1b and S2 still find breaks after two redesigns, or if blob repair turns out to need tablets.

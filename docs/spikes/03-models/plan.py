"""What each run checks and what it must do. Written before the runs; see the decision record."""
RUNS = []
LONG = ["holds", "cut off"]  # these may hit their time limit; "cut off" means no break up to there


def add(kind, model, name, what, consts, want, inv=(), prop=(), **kw):
    RUNS.append(dict(kind=kind, model=model, name=name, what=what, consts=consts, want=want, inv=list(inv), prop=list(prop), **kw))


def q(s):
    return f'"{s}"'


def ops(*kinds):
    """Ops 1..n and the kind of each."""
    return {"Ops": f"1..{len(kinds)}", "KindOf": "<<" + ", ".join(q(k) for k in kinds) + ">>"}


# ---------------------------------------------------------------- Commit
CI = ["NoLostData", "HonestYes", "HonestNo", "OncePerTry", "OncePerReq", "ReadRight"]


def commit(kinds, bug="none", reqid=True, tail=1, power=1, reads=False):
    return {**ops(*kinds), "ReqId": str(reqid).upper(), "MaxTail": str(tail), "MaxPower": str(power),
            "Reads": str(reads).upper(), "Bug": q(bug)}


for bug, kinds, want, what, kw in [
    ("check_without_fence", ["put"], "NoLostData", "README 5.5: cleanup looks for references without fencing first", {}),
    ("fence_in_memory", ["put"], "NoLostData", "Rule 1: cleanup trusts a fence that is not yet quorum-confirmed", {}),
    ("parts_not_references", ["part1"], "NoLostData", "B7: parts of an open upload don't count as references", {}),
    ("delete_before_quorum", ["put", "del"], "NoLostData", "Rule 2, B8: old blob deleted before the entry that replaces it is confirmed", {}),
    ("nonce_in_record", ["put", "del"], "OncePerTry", "Rule 4, B5: the request number lives in the object, so a delete erases it", {"reqid": False}),
    ("refusal_not_remembered", ["put", "inm", "del"], "NoLostData", "New: a refused commit is not remembered, so a late copy of it applies after its blob is freed", {"reqid": False}),
    ("duplicate_frees_blob", ["put"], "NoLostData", "New: a duplicate commit is treated as refused and its blob freed", {}),
    ("fenced_reply_frees_blob", ["put"], "NoLostData", "New: a late copy refused by the fence frees a blob that is live", {}),
    ("ack_before_sync", ["put"], "NoLostData", "Storage confirms before its sync", {}),
    ("reply_before_quorum", ["put"], "HonestYes", "Client told 200 before the log entry has a quorum", {}),
    ("timeout_means_no", ["put"], "HonestNo", "A timeout is reported as 'it did not happen'", {}),
    ("complete_trusts_gateway", ["part1", "part1", "complete"], "NoLostData", "Multipart: Complete uses the gateway's part list instead of the log's", {}),
    ("losing_abort_frees_parts", ["part1", "complete", "abort"], "NoLostData", "Multipart: an abort that loses to Complete still frees the parts", {}),
    ("late_part_accepted", ["part1", "part1", "complete"], "NoLostData", "Multipart: a part is accepted after Complete", {}),
    ("read_unconfirmed", ["put"], "ReadRight", "B10: a read returns a value only the leader has", {"reads": True}),
    ("missing_blob_is_404", ["put", "put"], "ReadRight", "A stalled read finds its blob gone and answers 404 instead of looking again", {"reads": True}),
]:
    add("bug", "Commit", bug, what, commit(kinds, bug, **kw), want, CI)

for inv, kinds, what, kw in [
    ("Never_FenceBeatsCommit", ["put"], "A stalled upload is fenced and cleaned while its commit is in flight", {}),
    ("Never_CommitBeatsFence", ["put"], "A commit lands before the fence and the object stays", {}),
    ("Never_RetryDeduped", ["put"], "A client retry through another gateway is recognised", {}),
    ("Never_ReaderLooksAgain", ["put", "put"], "A reader sees the object change twice and still succeeds", {"reads": True}),
    ("Never_MultipartDone", ["part1", "part1", "complete"], "An upload completes after one of its parts was replaced", {}),
]:
    add("reach", "Commit", inv, what, commit(kinds, **kw), inv, [inv])

for name, kinds, kw in [
    ("put_inm_del", ["put", "inm", "del"], {}),
    ("put_put_reader", ["put", "put"], {"reads": True, "tail": 2}),
    ("inm_inm_del_no_request_id", ["inm", "inm", "del"], {"reqid": False}),
    ("part_part_complete", ["part1", "part1", "complete"], {}),
    ("part_complete_abort", ["part1", "complete", "abort"], {"reads": True}),
]:
    add("holds", "Commit", name, "Real design: " + ", ".join(kinds), commit(kinds, **kw), "holds", CI)
add("holds", "Commit", "garbage_always_reclaimed", "Real design: every orphan is removed in the end, even if gateways stop for ever",
    commit(["put", "del"], power=0), "holds", [], ["NoLeak"], spec="Fair")

# ---------------------------------------------------------------- Tables
TI = ["NoLostData", "Reads", "Conditions"]


def tables(reqs, bug="none", rep=2, terms=2, blobs=2, flushes=1, compacts=0, restarts=0, power=0, resend=False, packs=False):
    """reqs: kind and key number of each request."""
    return {"Rep": f"1..{rep}", "Reqs": f"1..{len(reqs)}", "KeyOf": "<<" + ", ".join(str(k) for _, k in reqs) + ">>",
            "KindOf": "<<" + ", ".join(q(k) for k, _ in reqs) + ">>", "MaxTerm": str(terms), "MaxBlobs": str(blobs),
            "MaxFlush": str(flushes), "MaxCompact": str(compacts), "MaxRestart": str(restarts), "MaxPower": str(power),
            "Resend": str(resend).upper(), "Packs": str(packs).upper(), "Bug": q(bug)}


P, D, I = "put", "del", "inm"
LOST = ["NoLostData", "Reads"]
for bug, reqs, want, what, kw in [
    ("delete_before_edit_confirmed", [(P, 1), (P, 1)], "NoLostData", "Rule 2, B8: old tables deleted before the new manifest is confirmed", dict(blobs=3, flushes=2, compacts=1)),
    ("follower_drops_all_memory", [(P, 1), (P, 1)], "Reads", "New: on a flush record, a follower forgets newer writes too", {}),
    ("trim_by_applied", [(P, 1)], "Reads", "New: the log is trimmed up to what was applied, not what was flushed", dict(restarts=1)),
    ("sessions_as_of_edit", [(P, 1), (P, 1)], "Reads", "New: retry records saved with a flush include later requests, so replay skips those writes", dict(restarts=1)),
    ("sessions_not_saved", [(P, 1), (D, 1)], "Reads", "B5: a checkpoint keeps tables but not retry records", dict(restarts=1, resend=True, flushes=2)),
    ("follower_judges_condition", [(P, 1), (I, 1)], "Reads", "New: conditions are checked when applied, but followers have no tables to check", {}),
    ("condition_ignores_tail", [(I, 1), (I, 1)], "Conditions", "New: the leader judges a condition without its own unconfirmed entries", {}),
    ("partial_compaction_drops_tombstones", [(P, 1), (D, 1)], "Reads", "Compacting only newer tables drops a tombstone that an older one still needs", dict(blobs=3, flushes=2, compacts=1)),
    ("ready_before_noop", [(P, 1)], "NoLostData", "Rule 1: a new leader cleans up before its own first entry is confirmed", {}),
    ("deletes_own_work", [(P, 1)], "NoLostData", "Cleanup deletes a table whose manifest record is still on its way", {}),
    ("orphan_check_asks_keys", [(P, 1)], "NoLostData", "Rule 1, B7: cleanup of tables asks the keys, not the manifest", {}),
    ("pack_dies_with_table", [(P, 1), (P, 2)], "NoLostData", "Rule 1: a pack is deleted with its first table although a newer table still uses it", dict(blobs=5, flushes=2, compacts=1, packs=True)),
    ("edit_before_sync", [(P, 1)], "NoLostData", "The manifest names a table that is not synced yet", dict(power=1)),
    ("no_version_check", [(P, 1), (P, 1), (P, 1)], LOST, "A leader that lost and regained its role finishes an old compaction", dict(terms=3, blobs=5, flushes=3, compacts=2)),
]:
    add("bug", "Tables", bug, what, tables(reqs, bug, **kw), want, TI)

add("harmless", "Tables", "flush_unconfirmed", "Report 07 asks that a flush never includes unconfirmed entries. Planted as a bug, it breaks nothing here: "
    "the manifest record sits behind those entries in the same log, so it can't be confirmed without them",
    tables([(P, 1), (P, 1), (D, 1)], "flush_unconfirmed", terms=3, flushes=2, restarts=1), LONG, TI, timeout=300)

for inv, reqs, what, kw in [
    ("Never_InheritedEdit", [(P, 1)], "A new leader inherits and confirms the old leader's manifest record", {}),
    ("Never_OrphanDeleted", [(P, 1)], "A table whose record never landed is cleaned up", {}),
    ("Never_SnapshotLeader", [(P, 1), (P, 1)], "A replica leads after restarting from a checkpoint plus newer log entries", dict(restarts=1)),
    ("Never_DeposedDeletes", [(P, 1), (P, 1)], "A deposed leader still deletes blobs while a new one serves", dict(blobs=3, flushes=2, compacts=1)),
]:
    add("reach", "Tables", inv, what, tables(reqs, **kw), inv, [inv])

for name, reqs, kw in [
    ("two_puts_three_leaders", [(P, 1), (P, 1)], dict(terms=3, blobs=3, flushes=2, compacts=1)),
    ("restart_and_compact", [(P, 1), (D, 1)], dict(blobs=3, flushes=2, compacts=1, restarts=1)),
    ("resent_requests", [(P, 1), (D, 1)], dict(resend=True, flushes=2, restarts=1)),
    ("conditions", [(I, 1), (D, 1), (I, 1)], dict(flushes=2, restarts=1)),
    ("three_replicas", [(P, 1), (P, 1)], dict(rep=3, restarts=1)),
    ("packs", [(P, 1), (P, 2)], dict(blobs=5, flushes=2, compacts=1, packs=True)),
    ("power_cut", [(P, 1), (D, 1)], dict(flushes=2, power=1)),
    ("deep_two_replicas", [(P, 1), (D, 1), (P, 1)], dict(terms=3, blobs=3, flushes=2, compacts=1, restarts=1)),
    ("deep_three_replicas", [(P, 1), (D, 1)], dict(rep=3, blobs=3, flushes=2, compacts=1, restarts=1)),
    ("deep_packs", [(P, 1), (P, 2), (D, 1)], dict(blobs=5, flushes=2, compacts=1, packs=True, restarts=1, power=1)),
]:
    add("holds", "Tables", name, "Real design: " + ", ".join(f"{k} key {n}" for k, n in reqs) + "; " + ", ".join(f"{k}={v}" for k, v in kw.items()),
        tables(reqs, **kw), LONG if name.startswith("deep") else "holds", TI, timeout=300)

# ---------------------------------------------------------------- Raft
RI = ["NoLostEntry", "Kept", "ReadCurrent", "ReadStays", "CanBoot"]


def raft(bug="none", terms=2, log=3, bad=0, old=0, down=0, reads=0, appends=1):
    return {"MaxTerm": str(terms), "MaxLog": str(log), "MaxBad": str(bad), "MaxOld": str(old), "MaxDown": str(down),
            "MaxReads": str(reads), "MaxAppend": str(appends), "Bug": q(bug)}


for bug, want, what, kw in [
    ("corrupt_means_absent", ["NoLostEntry", "Kept"], "Rule 6, B9: a damaged log entry is treated as absent", dict(bad=1)),
    ("old_disk_trusted", ["NoLostEntry", "Kept"], "B9: a voter with last week's disk rejoins and votes", dict(old=1)),
    ("ask_reachable_peers", ["NoLostEntry", "Kept"], "B14's own fix: refuse an old disk only if a peer that can be reached remembers more", dict(old=1, down=1)),
    ("boot_needs_control", ["CanBoot"], "B14: after a full power cut every voter waits for a number from a leader", {}),
    ("round_before_read", ["ReadCurrent"], "B10: a read counts replies to a round that began before it arrived", dict(reads=1, log=4)),
    ("read_before_own_entry", ["ReadCurrent"], "A new leader answers before its own first entry is confirmed", dict(reads=1)),
    ("read_uncommitted", ["ReadStays"], "B10: a read returns an entry that has no quorum", dict(reads=1)),
]:
    add("bug", "Raft", bug, what, raft(bug, **kw), want, RI)
for inv, what, kw in [
    ("Never_Repaired", "A damaged entry is repaired from the leader", dict(bad=1)),
    ("Never_OldRefused", "A voter with an old disk is refused", dict(old=1, down=1)),
    ("Never_ReadAcrossTerms", "A read succeeds under the second leader", dict(reads=1)),
]:
    add("reach", "Raft", inv, what, raft(**kw), inv, [inv])
for name, what, kw in [
    ("damaged_entry", "one damaged entry, one voter may drop out", dict(bad=1, down=1)),
    ("old_disk", "one old disk put back, one voter may drop out", dict(old=1, down=1)),
    ("reads", "one read, two leaders", dict(reads=1)),
    ("power_cut_boot", "everyone restarts from synced state", dict(bug="boot_needs_control_fixed")),
]:
    add("holds", "Raft", name, "Real design: " + what, raft(**kw), "holds", RI)

# ---------------------------------------------------------------- Ranges
GI = ["NoLostData", "Reads", "OneOwner", "Once"]


def ranges(reqs, bug="none", ids=1, blobs=2, moves=0, compacts=0):
    return {"Reqs": f"1..{len(reqs)}", "KeyOf": "<<" + ", ".join(str(k) for _, k in reqs) + ">>",
            "KindOf": "<<" + ", ".join(q(k) for k, _ in reqs) + ">>", "MaxIds": str(ids), "MaxBlobs": str(blobs),
            "MaxMoves": str(moves), "MaxCompact": str(compacts), "Bug": q(bug)}


for bug, reqs, want, what, kw in [
    ("owner_deletes_inputs", [(P, 1), (P, 2)], "NoLostData", "B1: after a split, one range's compaction deletes a table the other still uses", dict(ids=3, compacts=1, blobs=3)),
    ("bounds_not_kept", [(P, 1), (D, 1)], "Reads", "Rule 3, B2: table references keep no key bounds, so a merge brings back a deleted object", dict(ids=4, blobs=3, compacts=1)),
    ("split_forgets_sessions", [(P, 1), (D, 1)], "Once", "Rule 4, B5: a split copies tables but not retry records", dict(ids=3)),
    ("holders_added_late", [(P, 1), (P, 2)], "NoLostData", "New: new ranges name shared tables before control knows they hold them", dict(ids=3, compacts=1, blobs=3)),
    ("new_table_not_registered", [(P, 1), (P, 2)], "NoLostData", "New: a flush lands between preparing a split and applying it", dict(ids=3, compacts=1, blobs=3)),
    ("move_without_freeze", [(P, 1), (P, 1)], ["Reads", "OneOwner"], "B3: the old group goes on accepting writes after control moved the range", dict(moves=1)),
    ("move_forgets_unflushed", [(P, 1)], "Reads", "B4: a range moves while the old group holds unflushed writes", dict(moves=1)),
    ("move_forgets_sessions", [(P, 1), (D, 1)], "Once", "Rule 4, B5: a move copies tables but not retry records", dict(moves=1)),
    ("old_group_unfreezes_itself", [(P, 1), (P, 1)], ["Reads", "OneOwner"], "New: the old group cancels a move without asking control", dict(moves=1)),
    ("install_repeats", [(P, 1), (P, 1)], ["Reads", "OneOwner"], "New: a late copy of the move order resets a range that has moved on", dict(moves=2)),
    ("old_group_frees_tables", [(P, 1)], "NoLostData", "New: the old group treats a moved range's tables as garbage", dict(moves=1)),
]:
    add("bug", "Ranges", bug, what, ranges(reqs, bug, **kw), want, GI)
for inv, what, kw in [
    ("Never_MovedWithShared", "A range moves while it shares a table with one that stays", dict(ids=3, moves=1)),
    ("Never_MovedBack", "A range moves away and back while old move orders are still in flight", dict(moves=2)),
    ("Never_Merged", "Two ranges merge after a split and still name tables", dict(ids=4)),
]:
    add("reach", "Ranges", inv, what, ranges([(P, 1), (P, 2)], **kw), inv, [inv])
for name, reqs, kw in [
    ("split_merge", [(P, 1), (D, 1), (P, 2)], dict(ids=4, blobs=3, compacts=1)),
    ("moves", [(P, 1), (D, 1), (P, 1)], dict(moves=3, blobs=3, compacts=1)),
    ("split_and_move", [(P, 1), (D, 1)], dict(ids=3, moves=2, blobs=3, compacts=1)),
    ("split_move_merge", [(P, 1), (D, 1)], dict(ids=4, moves=2, blobs=2, compacts=0)),
    ("deep", [(P, 1), (D, 1), (P, 2)], dict(ids=4, moves=2, blobs=3, compacts=1)),
]:
    add("holds", "Ranges", name, "Real design: " + ", ".join(f"{k} key {n}" for k, n in reqs) + "; " + ", ".join(f"{k}={v}" for k, v in kw.items()),
        ranges(reqs, **kw), LONG if name.startswith("deep") else "holds", GI, timeout=300)

# ---------------------------------------------------------------- Protect
LAYOUTS = {  # name: machines, after growth, shards needed of total, promise before and after, voters before and after
    "3_grows_to_6": (3, 6, 4, 8, 1, 2, 3, 5),
    "6_grows_to_12": (6, 12, 8, 12, 2, 3, 5, 7),
    "12": (12, 12, 8, 12, 3, 3, 7, 7),
}


def protect(layout, bug="none", shrink=False):
    m, m2, need, total, p, p2, v, v2 = LAYOUTS[layout]
    return {"M": str(m), "M2": str(m2), "Need": str(need), "Total": str(total), "Promise": str(p), "Promise2": str(p2),
            "Need2": str(need), "Voters": str(v), "Voters2": str(v2), "MayShrink": str(shrink).upper(), "Bug": q(bug)}


XI = ["DataSafe", "VotersSafe"]
for bug, layout, want, what, kw in [
    ("fixed_count", "12", "DataSafe", "Rule 5, B6: confirm at 11 of 12 shards, with one of 12 machines down", {}),
    ("promise_raised_early", "6_grows_to_12", "DataSafe", "B6, growth: the promise goes from 2 to 3 machines before old blobs are converted", {}),
    ("voters_lag_promise", "6_grows_to_12", "VotersSafe", "B6, growth: the promise goes up before the voters do", {}),
    ("voters_shrink", "12", "VotersSafe", "B15: voters drop to 5 while the promise stays at 3", dict(shrink=True)),
]:
    add("bug", "Protect", bug, what, protect(layout, bug, **kw), want, XI)
for inv, layout, what in [
    ("Never_ConfirmedShort", "12", "A write is confirmed before every shard is synced"),
    ("Never_Grown", "6_grows_to_12", "The promise goes up with a confirmed blob present"),
    ("Never_ConfirmedOneDown", "12", "A write is confirmed with a machine down"),
]:
    add("reach", "Protect", inv, what, protect(layout), inv, [inv])
for layout in LAYOUTS:
    add("holds", "Protect", layout, "Real rule on " + layout.replace("_", " ") + " machines, every set of losses", protect(layout, shrink=True), "holds", XI)

# ---------------------------------------------------------------- Space


def space(log=3, blob=9, keep_log=1, keep_blob=3):
    return {"LogCap": str(log), "BlobCap": str(blob), "KeepLog": str(keep_log), "KeepBlob": str(keep_blob)}


add("bug", "Space", "no_reserve", "Rule 7, B16: nothing is reserved, so a full cluster can't delete", space(keep_log=0, keep_blob=0), "NotStuck", ["NotStuck"])
add("bug", "Space", "log_reserve_only", "Rule 7: log space is reserved for deletes but blob space is not", space(keep_blob=0), "NotStuck", ["NotStuck"])
add("reach", "Space", "Never_Full", "PUTs are refused because the cluster is full", space(), "Never_Full", ["Never_Full"])
add("holds", "Space", "reserve", "Real rule: reserve one log entry and one full flush of blob space; everything can be deleted and freed",
    space(), "holds", ["NotStuck"], ["Drains"], spec="Fair")

# ---------------------------------------------------------------- Bucket
BI = ["NoLostObject", "NoStrayObject"]


def bucket(bug="none", puts=2, tries=2, deleters=2):
    return {"Puts": f"1..{puts}", "Deleters": f"1..{deleters}", "MaxTry": str(tries), "Bug": q(bug)}


for bug, want, what, kw in [
    ("check_without_closing", "NoLostObject", "B12: ranges are checked one by one without closing the bucket first", {}),
    ("old_attempt_finishes", "NoLostObject", "New: a stalled deleter finishes after the bucket was reopened and is being deleted again", dict(tries=4, deleters=3)),
    ("bucket_id_reused", "NoStrayObject", "B12: the new bucket gets the old one's ID", {}),
]:
    add("bug", "Bucket", bug, what, bucket(bug, **kw), want, BI)
for inv, what in [("Never_SecondBucketUsed", "The name is used again and takes a PUT"), ("Never_ReopenedPut", "A bucket is reopened after a failed delete and takes PUTs")]:
    add("reach", "Bucket", inv, what, bucket(tries=3), inv, [inv])
add("holds", "Bucket", "three_deleters", "Real design: 3 PUTs, three deleters, bucket created again", bucket(puts=3, tries=4, deleters=3), "holds", BI)

# ---------------------------------------------------------------- Locks
LI = ["LocksHold", "RestoredExactly", "RestoredBytes", "SnapshotWhole", "LiveBytes"]


def locks(bug="none", time=2, log=3):
    return {"MaxTime": str(time), "MaxLog": str(log), "Bug": q(bug)}


for bug, want, what in [
    ("one_clock", "LocksHold", "B12: one machine's clock decides when a lock ends"),
    ("lock_checked_at_gateway", "LocksHold", "The lock is checked before the commit, and an extension lands in between"),
    ("restore_snapshot_only", "RestoredExactly", "B12: restoring an old snapshot undoes later deletes and lock extensions"),
    ("restore_with_missing_tail", "RestoredExactly", "B12: restoring in place although the end of the log is missing"),
    ("snapshot_holds_nothing", "SnapshotWhole", "B12: cleanup deletes blobs that only a snapshot still names"),
    ("cleanup_during_restore", ["RestoredBytes"], "New: cleanup runs while metadata is only partly restored"),
]:
    add("bug", "Locks", bug, what, locks(bug), want, LI)
for inv, what in [("Never_UnlockedInTime", "A lock ends normally although one clock runs ahead"), ("Never_RestoredAfterDelete", "A restore replays a delete made after the snapshot")]:
    add("reach", "Locks", inv, what, locks(), inv, [inv])
add("holds", "Locks", "clocks_and_restore", "Real design: one wrong clock of three, one metadata loss", locks(), "holds", LI)

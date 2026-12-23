"""What each run checks and what it must do. Written before the runs. Run with ../03-models/run.py's method, see run.sh."""
RUNS = []


def add(kind, model, name, what, consts, want, inv):
    RUNS.append(dict(kind=kind, model=model, name=name, what=what, consts=consts, want=want, inv=list(inv),
                     **({"extra": {"CONSTANT": "N = {m1, m2, m3}", "SYMMETRY": "Alike"}, "timeout": 900} if model in ("Restore", "Ship") else {})))


def restore(bug="none", log=2, loss=3, first=False):
    return {"ShipFirst": str(first).upper(), "MaxLog": str(log), "MaxLoss": str(loss), "Bug": f'"{bug}"'}


RI = ["Honest", "LocksKept", "Bytes", "Salvage", "OneCluster", "OldIsDead", "IdsOnce"]
for bug, want, what in [
    ("assume_complete", "Honest", "The restore reports the shipped log as everything there was"),
    ("notes_prove_complete", "Honest", "Notes of the highest confirmed entry, kept on data disks, are taken as proof that nothing is missing"),
    ("one_log_is_enough", "Honest", "One surviving log out of three is taken as complete"),
    ("stale_stop_mark", "Honest", "The mark of a planned stop is left in place when the cluster starts again"),
    ("lock_not_shipped", "LocksKept", "A lock is confirmed before it is in the blob store"),
    ("free_before_shipped", "Bytes", "Rule 2 as written: a blob is deleted once the entry that replaces it is confirmed, but not yet shipped"),
    ("clean_before_accept", "Salvage", "Cleanup runs after an incomplete restore, before the operator has accepted the loss"),
    ("one_machine_restores", ["OneCluster", "OldIsDead", "Honest"], "The restore command needs only the machine it runs on"),
    ("ignore_earlier_restore", "OneCluster", "A second restore ignores what the first one already chose"),
    ("no_seal", ["OldIsDead", "Honest"], "The restore reads the logs without stopping the old cluster"),
    ("ids_restart", "IdsOnce", "Blob numbers continue from the restored state, without a new generation"),
]:
    add("bug", "Restore", bug, what, restore(bug), want, RI)
for inv, what in [
    ("Never_Incomplete", "An incomplete restore that really misses something"),
    ("Never_CompleteAfterAllLost", "A complete restore after every log is lost (planned stop)"),
    ("Never_CompleteFromTwoLogs", "A complete restore from two of three logs, with entries that were never shipped"),
    ("Never_SecondRestoreAdopts", "A second restore takes over the first one's choice"),
    ("Never_DeletedReturns", "An incomplete restore brings back a deleted object"),
]:
    add("reach", "Restore", inv, what, restore(), inv, [inv])
add("holds", "Restore", "real_design", "Shipping every second: three voters, up to three lost logs, two restores", restore(), "holds", RI)

# Added after the owner chose "Never lose anything" (2026-12-23): every change is shipped before it is confirmed.
for bug, want, what in [
    ("confirm_before_shipped", "Honest", "A change is confirmed when only the voters have it"),
    ("one_machine_restores", ["OneCluster", "OldIsDead", "Honest"], "The restore command needs only the machine it runs on"),
    ("ignore_earlier_restore", "OneCluster", "A second restore ignores what the first one already chose"),
    ("no_seal", ["OldIsDead", "Honest"], "The restore reads the logs without stopping the old cluster"),
    ("ids_restart", "IdsOnce", "Blob numbers continue from the restored state, without a new generation"),
]:
    add("bug", "Restore", "first_" + bug, what, restore(bug, first=True), want, RI)
add("reach", "Restore", "first_after_all_lost", "A complete restore after every log is lost, with no planned stop", restore(first=True), "Never_AllLostNoStop", ["Never_AllLostNoStop"])
add("holds", "Restore", "first_real_design", "The owner's choice: every change shipped before it is confirmed", restore(first=True), "holds", RI)


def ship(bug="none", term=3, ids=3, whole=True):
    return {"Whole": str(whole).upper(), "MaxTerm": str(term), "MaxId": str(ids), "Bug": f'"{bug}"'}


SI = ["NothingLost", "RaftAgrees"]
for bug, want, what in [
    ("confirm_before_shipped", "NothingLost", "Confirmed by the voters alone"),
    ("ship_is_enough", "RaftAgrees", "Confirmed by the blob store alone"),
    ("arrival_order", "NothingLost", "A restore applies pieces in the order they landed, not by term"),
    ("start_at_own_end", "NothingLost", "A new leader ships only its new entries, without looking at what was shipped"),
    ("first_piece_in_parts", "NothingLost", "A new leader's first piece is split, so its start replaces entries whose end has not landed"),
    ("ignore_gaps", "NothingLost", "A later piece landing counts although an earlier one has not"),
]:
    add("bug", "Ship", bug, what, ship(bug), want, SI)
for inv, what in [("Never_LatePiece", "An old leader's piece lands after a newer leader's"), ("Never_Replaced", "A newer leader's piece replaces an unconfirmed old one")]:
    add("reach", "Ship", inv, what, ship(), inv, [inv])
# First expected to hold, and it did with two terms, and with three terms and two entries. Three of each broke it.
add("bug", "Ship", "read_then_continue", "A new leader reads where the shipped log ends and goes on from there; a slower, older leader then replaces what it confirmed", ship(whole=False), "NothingLost", SI)
add("holds", "Ship", "ship_whole_tail", "A new leader ships its whole unflushed log again. Two terms, three entries", ship(term=2), "holds", SI)
add("holds", "Ship", "whole_deep", "The same as ship_whole_tail, three terms and three entries", ship(), "holds", SI)
add("holds", "Ship", "whole_three_terms", "The same as ship_whole_tail, three terms and two entries", ship(ids=2), "holds", SI)


def migrate(bug="none", writes=5):
    return {"MaxWrites": str(writes), "Bug": f'"{bug}"'}


MI = ["ReadsRight", "CutoverRight", "RollbackRight"]
for bug, want, what in [
    ("copy_overwrites", ["ReadsRight", "CutoverRight"], "The background copy writes over newer data"),
    ("delete_leaves_no_mark", ["ReadsRight", "CutoverRight"], "A delete in s0 leaves nothing behind, so the old object shows again"),
    ("old_store_still_writable", ["ReadsRight", "CutoverRight", "RollbackRight"], "Slow requests can still change the old store after the switch"),
    ("trust_early_copy", "ReadsRight", "A copy made before the switch is served without asking the old store"),
    ("no_final_compare", "CutoverRight", "Cutover without comparing keys copied early"),
    ("roll_back_early", "RollbackRight", "Going back before the old store has caught up"),
]:
    add("bug", "Migrate", bug, what, migrate(bug), want, MI)
for inv, what in [("Never_DeleteBeatsCopy", "A delete in s0 wins although the old store still has the object"),
                  ("Never_LateRequestRefused", "A slow request reaches the old store after the switch")]:
    add("reach", "Migrate", inv, what, migrate(), inv, [inv])
add("holds", "Migrate", "real_design", "One key, five writes, a slow request, copy, switch, cutover or rollback", migrate(), "holds", MI)

"""What each run checks and what it must do. Written before the runs. Run with ../03-models/run.py's method, see run.sh."""
RUNS = []


def add(kind, model, name, what, consts, want, inv):
    RUNS.append(dict(kind=kind, model=model, name=name, what=what, consts=consts, want=want, inv=list(inv)))


def restore(bug="none", log=2, loss=3):
    return {"MaxLog": str(log), "MaxLoss": str(loss), "Bug": f'"{bug}"'}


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
add("holds", "Restore", "real_design", "Three voters, up to three lost logs, two restores", restore(), "holds", RI)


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

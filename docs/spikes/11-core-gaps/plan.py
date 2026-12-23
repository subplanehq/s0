"""What each run checks and what it must do. Written before the runs."""
RUNS = []


def add(kind, model, name, what, consts, want, inv, timeout=600, **kw):
    RUNS.append(dict(kind=kind, model=model, name=name, what=what, consts=consts, want=want, inv=list(inv), timeout=timeout, **kw))


VI = ["NoLostEntry", "Kept", "OneLeader", "NoFalseDoubt"]


def voter(bug="none", lie="lost_write", terms=2, log=3, appends=1, lies=1, down=0, cuts=0):
    return {"MaxTerm": str(terms), "MaxLog": str(log), "MaxAppend": str(appends), "MaxLies": str(lies), "Lie": f'"{lie}"', "MaxDown": str(down),
            "MaxCuts": str(cuts), "Bug": f'"{bug}"'}


SAFE = ["NoLostEntry", "Kept"]
for bug, want, what, kw in [
    ("no_note", SAFE, "no note: a lost last write goes unnoticed", {}),
    ("note_without_vote", ["OneLeader"] + SAFE, "the note holds no term and vote, so an old disk votes twice", dict(lie="old_disk")),
    ("note_compares_length", SAFE, "the note is compared by length only", dict(terms=3, log=2, appends=0, lie="old_disk")),
    ("note_beside_log", ["NoFalseDoubt"], "the note is written beside the log entry and lands first in a power cut", dict(lies=0, cuts=1)),
    ("note_lowered_late", ["NoFalseDoubt"], "entries are thrown away before the note stops claiming them", dict(lies=0, cuts=1)),
    ("doubt_ends_early", SAFE, "doubt ends before the voter has back what it had confirmed to this leader", {}),
    ("both_disks_old", SAFE + ["OneLeader"], "known limit: a whole machine restored from a backup", dict(lie="old_disk")),
]:
    add("bug", "Voter", bug, what, voter(bug, **kw), want, VI)
add("reach", "Voter", "Never_Doubt", "a voter with a lying disk finds out", voter(), "Never_Doubt", ["Never_Doubt"])
add("reach", "Voter", "Never_DoubtCleared", "that voter is repaired and counts again", voter(), "Never_DoubtCleared", ["Never_DoubtCleared"])
for name, what, kw in [
    ("lost_write", "the last log write is lost, one voter may drop out", dict(down=1)),
    ("old_disk", "last week's log disk is put back, one voter may drop out", dict(lie="old_disk", down=1)),
    ("lost_write_and_power_cut", "the last log write is lost, and a full power cut", dict(cuts=1)),
    ("honest_power_cut", "no lie, a full power cut, one voter may drop out", dict(lies=0, cuts=1, down=1)),
]:
    add("holds", "Voter", name, "Real design: " + what, voter(**kw), "holds", VI)
for lie in ["lost_write", "old_disk"]:
    add("holds", "Voter", "three_leaders_" + lie, "Real design: three leaders, one lie", voter(terms=3, lie=lie), ["holds", "cut off"], VI, timeout=300)

RI = ["LiveBytes", "RightObject", "CheckpointWhole"]


def reclaim(bug="none", log=4, leads=1, ckpt=2, restore=1):
    return {"MaxLog": str(log), "MaxLeads": str(leads), "MaxCkpt": str(ckpt), "MaxRestore": str(restore), "Bug": f'"{bug}"'}


for bug, want, what, prop in [
    ("sweep_before_confirmed", "LiveBytes", "the old blob is given up before the entry that replaces it is confirmed", []),
    ("ignore_checkpoints", "CheckpointWhole", "a dead blob is deleted while a kept checkpoint still needs it", []),
    ("compaction_forgets", "liveness", "only the background job reports old blobs, so a leader change leaks them", ["AllFreed"]),
]:
    add("bug", "Reclaim", bug, what, reclaim(bug, log=3, ckpt=1), want, [] if prop else RI, prop=prop)
add("reach", "Reclaim", "Never_SweptThenLeaderLost", "a blob is freed and the leader changes", reclaim(), "Never_SweptThenLeaderLost", ["Never_SweptThenLeaderLost"])
add("holds", "Reclaim", "safe", "Real design: 5 writes, 2 leader changes, 2 checkpoints, 1 restore", reclaim(log=5, leads=2), "holds", RI)
add("holds", "Reclaim", "all_freed", "Real design: every replaced blob is freed in the end", reclaim(log=3), "holds", [], prop=["AllFreed"])

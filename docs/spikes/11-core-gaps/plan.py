"""What each run checks and what it must do. Written before the runs."""
RUNS = []
LONG = ["holds", "cut off"]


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
    ("note_lowered_to_zero", SAFE, "the note forgets entries that both logs share when a new leader overrules later ones", dict(terms=3, log=2, lie="old_disk")),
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
add("holds", "Voter", "short_log", "Real design in the setting of note_lowered_to_zero", voter(terms=3, log=2, lie="old_disk"), "holds", VI)
for lie in ["lost_write", "old_disk"]:
    add("holds", "Voter", "three_leaders_" + lie, "Real design: three leaders, one lie", voter(terms=3, lie=lie), LONG, VI, timeout=1200)

RI = ["LiveBytes", "RightObject", "CheckpointWhole"]


def reclaim(bug="none", log=4, leads=1, ckpt=2, restore=1):
    return {"MaxLog": str(log), "MaxLeads": str(leads), "MaxCkpt": str(ckpt), "MaxRestore": str(restore), "Bug": f'"{bug}"'}


for bug, want, what, prop in [
    ("sweep_before_confirmed", "LiveBytes", "the old blob is given up before the entry that replaces it is confirmed", []),
    ("ignore_checkpoints", "CheckpointWhole", "a dead blob is deleted while a kept checkpoint still needs it", []),
    ("compaction_forgets", "liveness", "only the background job reports old blobs, so a leader change leaks them", ["AllFreed"]),
    ("drop_any_checkpoint", "liveness", "checkpoints need not expire oldest first, so one can hold garbage for ever", ["AllFreed"]),
]:
    add("bug", "Reclaim", bug, what, reclaim(bug, log=3, ckpt=2 if bug == "drop_any_checkpoint" else 1), want, [] if prop else RI, prop=prop)
add("reach", "Reclaim", "Never_SweptThenLeaderLost", "a blob is freed and the leader changes", reclaim(), "Never_SweptThenLeaderLost", ["Never_SweptThenLeaderLost"])
add("holds", "Reclaim", "safe", "Real design: 5 writes, 2 leader changes, 2 checkpoints, 1 restore", reclaim(log=5, leads=2), "holds", RI)
add("holds", "Reclaim", "all_freed", "Real design: every replaced blob is freed in the end", reclaim(log=3), "holds", [], prop=["AllFreed"])

EARLY = dict(first="{1, 2, 3, 4}", n=5, leads="{1, 2}", moves="{{1, 2, 3, 4, 5}, {2, 3, 4}}", terms=3, changes=2)
TWICE = dict(n=5, leads="{1, 2}", moves="{{1, 2, 3, 4}, {1, 2, 3, 4, 5}}", changes=2)
MI = ["NoLostEntry", "LeaderHasAll", "OneLeader"]


def members(bug="none", n=4, first="{1, 2, 3}", leads="M", moves="SUBSET (1..{n})", terms=2, log=3, changes=1, wipes=0):
    return {"N": str(n), "First": first, "Leads": f"1..{n}" if leads == "M" else leads, "Moves": moves.replace("{n}", str(n)), "Whole": str(n == 5).upper(), "MaxTerm": str(terms), "MaxLog": str(log), "MaxChanges": str(changes), "MaxWipes": str(wipes), "Bug": f'"{bug}"'}


for bug, what, kw in [
    ("change_before_own_entry", "a new leader changes the voters before its own first entry is confirmed", EARLY),
    ("two_changes_at_once", "a second change starts before the first is confirmed", TWICE),
    ("swap_in_one_step", "two voters are swapped in one entry", dict()),
    ("blank_disk_keeps_number", "a blank disk rejoins under the old voter's number", dict(n=3, wipes=1, changes=0)),
]:
    add("bug", "Members", bug, what, members(bug, **kw), MI, MI)
add("reach", "Members", "Never_Replaced", "a voter is replaced by another in two steps", members(log=3, changes=2), "Never_Replaced", ["Never_Replaced"])
add("reach", "Members", "Never_NewLeader", "the machine that joined becomes leader", members(), "Never_NewLeader", ["Never_NewLeader"])
add("holds", "Members", "one_change", "Real design: one voter added or removed, two leaders", members(), "holds", MI)
add("holds", "Members", "small_groups", "Real design: 1 voter grows, up to two changes, three leaders", members(first="{1}", n=3, terms=3, log=4, changes=2), LONG, MI, timeout=200)
add("holds", "Members", "replace", "Real design: replace a voter in two steps, two leaders", members(log=4, changes=2), LONG, MI, timeout=200)
add("holds", "Members", "early_change", "Real design in the setting of change_before_own_entry", members(**EARLY), LONG, MI, timeout=200)
add("holds", "Members", "two_in_a_row", "Real design in the setting of two_changes_at_once", members(**TWICE), LONG, MI, timeout=200)

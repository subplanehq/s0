# Spike 11: gaps in the core design

**Date:** 2026-12-23
**Question:** Can the four holes that earlier spikes left in the core design be closed?

| Hole | Left by | Result |
|---|---|---|
| A store that crashes again and again can run out of spare segments and refuse to start | [Spike 5](05-shard-store.md) | **Fixed.** Reproduced with the old code, gone in the same seeds with the new |
| A voter can't tell that its log disk is old, or lost its last write | [Spike 3](03-protocol-models.md), rule 11, and [spike 6](06-disks-that-lie.md) | **Closed** for machines with a second disk |
| Nothing says how the old blob of an overwritten large object is found | Spike 3 | **Closed.** No lookup on the write path |
| Adding and replacing voters was never modelled | Spikes 3 and 4 | **Closed** within small bounds |

## Setup

- **Machine:** cloud VM, 4 virtual cores, 15 GB of memory. Blood 0.0.19 (`#5e13f0cd`), TLC 2.19 (tla2tools v1.7.4).
- **Shard store:** the spike 5 code on Blood's disk simulator, seeded.
- **The rest:** three TLA+ models in [11-core-gaps/](11-core-gaps/), checked over every order of events within small bounds.
- **Pass mark, set beforehand:** every planted bug is caught, and the design holds. It is Claude's proposal, not approved by the owner. [plan.py](11-core-gaps/plan.py) says what each run must do.

```sh
cd docs/spikes/05-shard-store && ./run_tests.sh > crash_tests.txt
cd ../11-core-gaps && python3 run.py --jar tla2tools.jar
```

**Result: passed.** 16 of 16 planted bugs in the models were caught, and the rare events they need all happen. The design held in all 14 runs, each searched to the end. That took one correction, in part 2.

## 1. The store that wouldn't start

**Cause:** each crash leaves two part-filled segments behind. Recovery then opened another one for the data it moved, so a crash during recovery cost one more, until none was free.

**Fix:** recovery cleans all or nothing. It fills one spare segment with live records from the emptiest segments. That copy counts only once its footer is synced. A crash before that leaves the old segments as they were, and the spare free again. Each finished round frees at least as many segments as it uses.

| Test | Old recovery | New recovery |
|---|---|---|
| Seeds 100–351 of spike 5's test | "disk full" in **1 of 252** | **0 of 252** |
| Crash loops: 60 lives a seed, most cut within 60 writes | "disk full" in **1 of 24** | **0 of 100**, same 24 seeds included |

A copy that is trusted without its footer brings the flaw back, and the tests catch it.

**Limit:** it needs one free segment. Normal work never takes the last one, by the order of its steps. That is an argument, not a proof.

## 2. The voter's note

Each voter keeps a note on a second disk: term, vote, and the length and last term of its log. It syncs the log, then the note, then answers. After a restart, a log that doesn't match its note puts the voter **in doubt**. It doesn't vote until the current leader has given it that leader's own entry, and everything the voter had confirmed to that same leader.

| Run of the real design | States | Result |
|---|---|---|
| Last log write lost, one voter down | 1,981,808 | Holds |
| Old log disk put back, one voter down | 8,759,916 | Holds |
| Last log write lost, and a full power cut | 2,083,140 | Holds |
| Honest disks, full power cut, one voter down | 2,861,192 | Holds |
| Three leaders, last log write lost | 3,767,338 | Holds |
| Three leaders, old log disk | 23,287,817 | Holds |
| The same with a shorter log, where the first rule broke | 3,244,753 | Holds |

All 8 planted bugs were caught, among them "both disks old", a known limit.

**The model broke my first rule.** When a new leader overruled an unconfirmed entry, the voter reset its note to zero. That also forgot confirmed entries that both logs shared, so an old disk went unnoticed and a confirmed write was lost, after 21 steps and three leaders. Every run with two leaders had passed. The rule is fixed below, and the old one is now a planted bug.

**Two rules that weren't obvious:**
- **Write the note after the log, not beside it.** Written together, the note can land first in a power cut. Then honest voters are all in doubt, and nobody can elect.
- **When a new leader overrules entries, lower the note first, then cut the log.** Lower it exactly to the point where both logs agree. In the other order, a crash in between causes a false alarm.

**Limits:** a machine with one disk has no second place for the note. A whole machine restored from a backup has an old log *and* an old note, and the model shows that this breaks the cluster. Such a machine must join as a new one.

**Not measured:** the cost of the extra sync.

## 3. Freeing what was overwritten

A plain PUT doesn't look up what it replaces, and followers couldn't. So two things find the old blob later: a background job on the leader, whose list is lost with the leader, and compaction, which sees the old and new record together. A blob is given up only after the entry that replaced it is confirmed. Its bytes go only when no kept checkpoint names it.

The design held over 6,022,989 states: 5 writes, 2 leader changes, 2 checkpoints, 1 restore. A smaller run showed that every replaced blob is freed in the end. All 4 planted bugs were caught.

**The model corrected the plan once:** kept checkpoints must expire oldest first. If any one may go, a single old checkpoint can hold garbage for ever. That is now a planted bug.

## 4. Changing voters

One voter is added or removed at a time. A machine uses the newest set of voters in its log, even before it is confirmed. A leader starts a change only when its own first entry and the last change are confirmed. A blank disk always gets a new voter number.

| Run of the real design | States | Result |
|---|---|---|
| One voter added or removed, two leaders | 716,442 | Holds |
| One voter grows to three, three leaders | 252,998 | Holds |
| A voter replaced in two steps, two leaders | 11,717,347 | Holds |
| Five machines, a change before and after a leader is cut off | 11,566,872 | Holds |
| Five machines, two changes in a row | 1,529,111 | Holds |

All 3 rules were tested by breaking them, and so was swapping two voters in one step. Each break was caught.

**The model was wrong at first.** A leader that was cut off could never stand again, so it missed the best-known bug here: a new leader changing the voters too early. With that fixed, the bug appears after 17 steps.

## What this does not show

- **Small bounds:** three to five machines, two or three leaders, one fault. The flaw in part 2 showed only with three leaders, so a larger model could still find more.
- **Models are not code,** except the shard store.
- The models are separate. None combines a changing set of voters with a lying disk.
- The extra log piece that every write waits for is modelled with the [self-hosting design](../operations.md), not here.

## Decision

All four go into [architecture.md](../architecture.md), sections 6, 7 and 8.

**Rejected:** asking every other voter before rejoining (spike 3's rule 11), because one dead voter would block it. Mirroring the whole log on two disks, because it doubles log writes.

**Reopen if:** the log format changes, voters change more than one at a time, or real disks show the extra sync to be too slow.

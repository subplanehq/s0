# Spike 04: three simulated machines, one Raft group

**Date:** 2026-12-23
**Question:** Can a Blood program run three machines, their disks and their network from one seed, and repeat the run exactly? How long is the pause when the leader fails or its disk hangs? Can followers do without tables?
**Status:** all three marks pass, in simulation only. No real disk or network was used.

## Answer

1. **Runs replay exactly.** 1,000 of 1,000 seeds gave the same hash in two runs in one process, a second process, and debug and release builds.
2. **Failover takes about 1.7 s, and never reached 5 s** in 52,000 runs with one fault each. The slowest was 4.0 s, when the leader could send but not receive.
3. **Followers can skip tables.** 28,000 runs with overlapping faults broke no promise. A new leader serves at once, because it already holds the recent writes.
4. **One rule in the README has to change.** Followers without tables can't check conditions such as "only if absent" when an entry is applied. The leader has to judge, and log its verdict.

## Setup

- **Machine:** cloud VM, 4 virtual cores (Xeon, 2.1 GHz), 15 GB of memory. Blood 0.0.19 (`#5e13f0cd, store vintage #c0ae8ad1`), clang 18.1.3.
- **Code:** [04-three-machines/](04-three-machines/), about 2,800 lines, all Blood. Each machine is a pure function: an event goes in, a new state and a list of actions come out.
- **Disks:** Blood's `std.sim.SimFs`, which keeps, loses or tears unsynced bytes at a power cut. A sync takes 0.5 to 2 ms, and 1 in 100 up to 30 ms more.
- **Network:** 0.1 to 0.5 ms each way, and 1 message in 100 up to 20 ms more.
- **Load:** 4 clients, 60 keys, a mix of writes, conditional writes, deletes, reads and listings. A flush every 150 entries, a merge at 4 tables.
- **Settings, chosen before the first run:** heartbeat 100 ms, election timeout 1 to 2 s, client retry after 400 ms.
- **Judge:** a separate model checks every applied entry, every answer and every synced shard. Each answer names the log position it was true at, so stale and wrong answers both show.

```sh
cd docs/spikes/04-three-machines
blood build -o three && blood test --release
./par.sh KillLeader None 1 4000        # same for each fault below
./par.sh Chaos None 100001 28000       # overlapping faults, about 95 s
./three hash Chaos None 1 1000         # one hash per seed
./three trace KillLeader None 1        # the story of one run
```

## Pass marks, fixed before any run

The marks "same seed gives the same run" and "failover under 5 s" come from `docs/architecture-options.md` section 6. The rest are this spike's own. Neither the marks nor the timing settings were changed afterwards.

| # | Mark | How it is measured | Result |
|---|---|---|---|
| 1 | Same seed, same run | A hash covers every event, message, disk write and reply. It must match across two runs in one process, a second process, and debug and release builds, for 1,000 seeds with overlapping faults | **Pass:** 1,000 of 1,000 |
| 2 | Failover under 5 s | One fault per run, at least 1,000 runs per fault type. In **every** run, not at p99: the longest stretch with no confirmed write, the longest with no confirmed read, and the slowest single request are each under 5 s | **Pass:** worst 4.03 s in 52,000 runs |
| 3 | Followers can skip tables | No broken promise in any run with overlapping faults, and every planted bug is caught | **Pass:** 0 of 28,000 broken, 15 of 15 bugs caught. One needed a hand-written test |

The hash takes in log bytes in full. For messages and shard files it takes in their main fields, not every byte.

## Failover

4,000 runs per fault, all measured in simulated time. Clocks ran up to 5% fast or slow. "Gap" is the longest stretch with no confirmed write. With no fault it is already about 90 ms, because the load is light.

| Fault | Write gap, median | p99 | Longest | Slowest request |
|---|---|---|---|---|
| Leader loses power | 1.7 s | 2.2 s | 3.1 s | 3.0 s |
| Leader freezes for 10 s | 1.7 s | 2.2 s | 3.0 s | 3.0 s |
| Leader cut off | 1.4 s | 2.0 s | 2.8 s | 2.8 s |
| Leader can receive but not send | 1.4 s | 2.0 s | 3.6 s | 3.6 s |
| **Leader can send but not receive** | 2.3 s | 3.0 s | **4.0 s** | 4.0 s |
| Leader's disk hangs | 0.09 s | 0.17 s | 2.1 s | 2.1 s |
| Leader's syncs take 200 ms longer | 0.09 s | 0.14 s | 0.18 s | 0.06 s |
| Planned restart, with a handover | 0.09 s | 0.15 s | 2.0 s | 2.2 s |
| All three lose power (counted from its return) | 1.2 s | 1.9 s | 2.0 s | 2.0 s |
| A follower loses power, hangs, freezes or is cut off (4 faults) | 0.09 s | 0.15 s | 0.20 s | 0.06 s |

Median and p99 are the highest of four batches of 1,000 runs.

- **A hung leader disk barely matters, because entries go to followers before the leader's own sync finishes.** Two followers are a majority without it.
- **Handing over from a hung disk didn't help here.** Without the handover the longest gap was 0.18 s, against 2.1 s with it, because a handover sometimes fails and waits for an election. This test ran for 10 s, with a small cached table set. A leader that needs its own disk for longer may still have to hand over.
- **The deaf leader has the least margin.** Its followers keep hearing from it, so they wait until it gives up. That adds one more timeout.
- With overlapping faults and clocks at half to one and a half times real speed, 1 of 28,000 recoveries had a request over 5 s (5.03 s, seed 109914). That is outside mark 2, but it shows that the margin depends on clocks being roughly right.

## What followers without tables need

These rules are needed for correctness. Each one was removed on purpose, and runs broke.

1. **The leader judges conditions, and the entry carries the verdict.** It judges only when its log holds no unapplied write to that key. A refused condition is logged too, so a retry gets the same answer.
2. **A table edit carries the retry records as of the flushed position.** Otherwise a restarted follower applies an old request again.
3. **On a table edit, drop recent writes up to the flushed position,** not all of them.
4. **A new leader sweeps unlisted blobs only after its first own entry is applied.** From then on no older edit can commit. This makes the Raft term the fence, so cleanup needs no other one.
5. **Delete old tables only after the edit commits.**
6. **Count shards by which machines hold them.** With 4+4 on 3 machines, a flush that can't reach one machine must give its shards to the other two.

A follower that fell far behind needs only the table list and retry records, then the log. No tables are copied.

## Planted bugs

1,000 seeds each unless noted, on the final version.

| Bug | Runs that broke |
|---|---|
| Each replica judges conditions itself | 1,000 |
| Follower drops all recent writes on a table edit | 1,000 |
| Old tables deleted before the edit commits (B8) | 961 |
| Follower cuts its log on a late message | 947 |
| Blob confirmed at a fixed 6 of 8 shards (B6) | 740 |
| Shard acknowledged before its sync | 603 |
| New leader serves before its first entry is applied | 235 |
| Entries acknowledged before their sync | 72 |
| New leader sweeps blobs too early (B7) | 46 |
| Retry records lost at a flush (B5) | 25 |
| Vote not written to disk | 7 |
| Flush includes uncommitted entries | 5 |
| Reads not confirmed with a follower | 2 |
| Older-term entries committed by counting | 4 of 12,000 |
| Older confirmation round used for a new read (B10) | 0. Caught by a test that sends the messages in that order |

The last four rows show how rare some orders are at random. I strengthened the faults (crashes aimed at table edits and new leaders, very late messages, wrong clocks) until the bugs showed. The settings of the design under test stayed the same.

**One real mistake was caught too.** My disk code synced a new log file but not its name in the directory. After a power cut the whole log could vanish, and two leaders appeared in one term. 11 of the first 100 seeds with overlapping faults showed it.

## What this says about Blood

- **The compiler enforces most of the determinism.** A machine's code lists no services, so a call to the clock is refused when compiling.
- **There is one hole.** `std.sync.next_unique_id()` is a counter shared by the whole process, and needs no service. The compiler accepts it. The replay hash caught it in 97 of 100 seeds.
- **It is fast enough.** One 46-second cluster run takes about 13 ms of one core, so an hour on this machine covers about a million runs.
- I hit no compiler or library bug in this work.

## Not tested

- Real disks, networks or CPU time. A real failover also spends time on work the simulator counts as free
- Changing members, replacing a machine, more than three machines, or more than one group
- Damaged data and failed syncs, which are in [spike 06](06-disks-that-lie.md)
- The coding arithmetic. Each shard file carries the whole table, and readers insist on 4 different shards
- Large state. Followers held at most 60 recent writes, and there were 60 keys
- Reads during a long time without a flush, and memory use if the blob store can't take tables

## Decision

- **Go on with followers that hold no tables,** under the six rules above.
- **Keep one pure function per machine** as the code structure. It cost nothing here and gives exact replay.
- **Send entries to followers without waiting for the leader's own sync.**
- **Keep the election timeout at 1 to 2 s** until real hardware says otherwise.

**Rejected:** judging conditions on every replica, which needs tables everywhere. Shorter timeouts, which risk needless elections when a disk stalls, and aren't needed to pass.

**Architecture changes** (proposed, the README is unchanged)
- README 5.2, "Conditions are checked when the commit is applied": change to "the leader checks conditions against applied state, with no unapplied write to that key, and logs the verdict".
- Options page section 4: add rules 1, 2 and 4 above to "Rules that must not be lost".

**Reopen if:** spike 3's models contradict one of the six rules, a real three-machine cluster pauses for more than 5 s, or a flush can't keep up and followers run out of memory.

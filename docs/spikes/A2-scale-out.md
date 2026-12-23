# Spike A2: scale-out to 1,000 machines

**Date:** 2026-12-23
**Question:** How does metadata grow from 16 to 100 and 1,000 machines: more Raft groups, moving ranges, or sealed logs? What would designing for more machines from the start cost?
**Status:** a model, not a measurement. Two of nine proposed pass marks are missed. The owner has not approved the marks. The direction was set by the owner on 2026-12-23 (see Decision).

## Answer

1. **Grow by adding Raft groups, about 8 led by each machine.** Tables stay in the blob store, so adding a machine moves no metadata tables. The model reaches 1,000 machines at 94% or more of the 16-machine speed per machine, except for 4 KB GETs.
2. **4 KB GETs miss the mark.** They keep 78% per machine, and the mark was 80%. With pessimistic CPU costs it is 70%.
3. **One Raft group is too small well before 1,000 machines.** At 12 to 16 machines it allows about a tenth of the small PUTs the hardware could do. So the small-object limit arrives inside the 1 to 16 machine range, not after it.
4. **Building for many groups from the start costs about 20% more storage code** (roughly 45,000 lines against 38,000, an estimate) and up to 1.8% more SSD writes. It costs no speed in the model.
5. **Sealed logs aren't needed to reach 1,000.** They would add about 22% to 4 KB PUTs, for a second replication protocol.

## Setup

- Pure arithmetic and small simulations in Python 3.13, seed 1. No cluster and no s0 code was run. Python follows the repo's existing cost models. Nothing here counts as a Blood result.
- Blood 0.0.19 is installed on this machine (4 virtual cores), but this spike did not need it.
- Machine profile from report 08: 16 cores, 25 GbE, four data-center NVMe drives.
- Per-byte CPU costs are **measured** (report 01). Per-message and per-commit costs are **guesses** from report 08. New guesses are marked `J` in the scripts.
- [Pass marks](A2-scale-out/pass-marks.md) were committed before the first run and not changed.

```sh
cd docs/spikes/A2-scale-out
python3 capacity.py; python3 spread.py; python3 control.py     # about 10 s
```

**Designs compared**

| Name | Meaning |
|---|---|
| One group | One Raft group for all keys. The options page's starting point |
| **Few logs** | 8 groups led per machine, tables in the blob store. The options page's design, grown |
| README | One Raft group per 256 MB range, 7 full copies of the tables |
| Sealed log | Report 03's design, 5 log copies |

## Result

Few logs, the design to grow into, against each mark. All figures are derived from the model.

| Mark | Result | |
|---|---|---|
| **P1** At least 80% of 16-machine speed per machine | PUT 94–96%. GET 97% at 16 KB and up. **4 KB GET 78%** | **Missed** |
| **P2** Control leader under 25% of a machine, state under 1 GB | Under 0.1%, and 31 MB. Holds only if table lists stay in each range's own log | Pass |
| **P3** Busiest survivor at most 1.25x after one death | 1.14 on average, 1.25 worst. Needs the least loaded voter to take over | Pass, no margin |
| **P4** One death pauses at most 1% of keys | 0.1% | Pass |
| **P5** No format change | None found on paper, if the rules below are kept | Pass on paper |
| **P6** Idle groups under 5% of a core | 0.2% | Pass |
| **P7** 1% of machines die: at most 1% chance a group loses its majority | 0.005% with fixed voter sets, 0.14% with random ones | Pass |
| **P8** Busiest machine at most 1.25x under Zipf load | 1.02 with fresh load data. 1.16 (worst 1.20) with 30% error, if ranges split early. **1.40 with 60% error** | Pass only while load data is fresh |
| **P9** P1 and P2 hold with pessimistic CPU costs | P2 holds. **4 KB GET drops to 70%** | **Missed** |

### Where one group runs out

Share of the hardware's speed that one group allows:

| | 3 machines | 6 | 12 | 16 | 100 | 1,000 |
|---|---|---|---|---|---|---|
| PUT 4 KB | 27% | 18% | 10% | 8% | 1% | under 1% |
| PUT 16 KB | 51% | 23% | 11% | 8% | 1% | under 1% |
| GET 4 KB | 100% | 91% | 43% | 33% | 6% | 1% |
| PUT 1 MB | 100% | 100% | 100% | 100% | 84% | 8% |
| GET 1 MB | 100% | 100% | 100% | 100% | 100% | 66% |
| 64 MB, both | 100% | 100% | 100% | 100% | 100% | 100% |

- For small PUTs the limit is the leader's network, or its ordered log on small clusters. For small GETs it is the leader's CPU.
- **Large objects barely need groups.** One group is enough for 1 MB objects up to at least 64 machines.
- One group has a second problem. At 16 machines its leader serves about 0.8 TB of metadata (100 million objects per machine). A new leader starts with a cold cache, which takes about 13 minutes to refill at 1 GB/s. With 8 groups per machine it takes about 6 seconds.

### Cluster totals at 1,000 machines

| | One group | **Few logs** | README | Sealed log |
|---|---|---|---|---|
| PUT 4 KB | 0.08M/s | **63M/s** | 48M/s | 77M/s |
| GET 4 KB | 1.0M/s | **195M/s** | 86M/s | 212M/s |
| PUT 1 MB | 0.10M/s | **1.19M/s** | 1.19M/s | 1.19M/s |
| Raft replicas per machine | under 1 | **56** | 1,094 | none for keys |
| Metadata tables copied to add a machine | 0 | **0** | 280 GB | 0 |

These totals assume a network with full bandwidth between racks.

### Why 4 KB GETs miss

With 16 machines, many small messages between the same two machines share a packet. With 1,000, each gateway talks to 1,000 leaders and most messages travel alone. The rate at 1,000 is still 195,000 per second per machine, or 12,200 per core, above the 10,000 target. With pessimistic costs it is 6,800, below it.

The result depends on a guess: how long messages may wait to share a packet. At 300 µs the share is 86%, at 50 µs it is 79%.

### Limits that adding machines doesn't fix

One key, or one prefix with rising names, stays on one group. The model allows about 76,000 PUT/s at 4 KB. That rests on a guessed 100,000 ordered commits per second per group. Meta's Tectonic [capped each metadata shard at 10,000 queries/s](https://www.cs.princeton.edu/~wlloyd/papers/tectonic-fast21.pdf), so the real figure could be far lower. AWS promises [at least 3,500 writes and 11,000 reads per second per prefix](https://docs.aws.amazon.com/AmazonS3/latest/userguide/optimizing-performance.html).

If a group manages only 10,000 commits/s, 1,000 machines need about 6,300 groups. Eight per machine still covers that.

## What designing for more machines costs

| | One group | **Many groups, sealed log later** | Sealed log now |
|---|---|---|---|
| Storage code, thousand lines (report 08's estimates, my split) | 38 | **about 45** | 55 |
| Protocols to prove | 4 | **about 6** | 7 |
| Extra SSD bytes for reserved fields | 0 | **0.4–1.8%** | similar |
| Small PUTs at 16 machines | 81,000/s | **1.06M/s** | 1.30M/s |
| Loss of the busiest metadata machine pauses | all keys | **1/N of keys** | 1/N of keys |

- **The extra 7,000 lines** are splitting, merging and moving ranges, balancing load, and telling gateways where ranges live.
- **The two extra protocols** are range moves and split/merge. The red team's worst bugs (B1 and B2 in report 07) live there, so this is the real risk.
- **Changing later costs more than fields.** One group needs none of this, so its first real test would come during a customer's growth.
- **What still waits:** a real test above 16 machines. The README says to advertise only the largest cluster tested.

## Decision

The owner asked for "a system that it simple yet solid but architecture allow us to add or scale later" (med, 2026-12-23). Read as:

**Build one Raft group first. Fix the formats and boundaries now so that groups can be added without rewriting data.**

| Build now | Leave out until needed |
|---|---|
| One group for keys, small objects and cluster state | Moving, splitting and merging ranges |
| The day-one rules below, tested in the format | Load balancing between groups |
| Every key lookup goes through a range table, even with one range | Two voter sets, handing leadership by load |
| | Sealed logs |

**Accepted cost:** about 81,000 PUT/s and 1.3 million GET/s at 4 KB for the whole cluster, however many machines it has. Large objects are not affected up to at least 64 machines.

**Before the disk format is fixed:** a model must show a range moving from one group to two on that format. Without it, "scale later" is only a claim.

**Add groups when** the leader stays above about 70% of its network, CPU or ordered-log limit (a proposed trigger), or when users need more than about 64 machines.

This spike first recommended many groups from the start, for small-object speed. The owner preferred simplicity.

## Rejected

- **Many groups from the start.** About 10 times the small PUT speed at 12 to 16 machines, for about 7,000 more lines and two more protocols. This is the growth path, not the first build.
- **One group per machine**, the options page's current limit. When a machine dies, one survivor's load doubles (2.0x). With 8 groups it is 1.14x.
- **One Raft group per range (README).** 156,000 groups at 1,000 machines, 44% of 4 KB GET speed, 280 GB copied per added machine, and a 2.7% chance that a group loses its majority when 1% of machines die.
- **Sealed logs now.** Useful gain, but not needed for scale.
- **Random voter sets.** They cut 4 KB GETs from 78% to 57% of the 16-machine rate.

## Architecture changes

Item 4 applies now. The others apply when groups are added.

1. Replace "at most one group per machine" with about 8 led per machine, sharing one physical log and one sync.
2. Give each machine two fixed sets of voters instead of random ones.
3. Hand leadership to the least loaded voter. Plain Raft elections reached 1.37x to 1.50x.
4. Keep each range's table list in its own group's log. Kept in control, it would need 56,000 commits/s at 1,000 machines, 56% of what one log can order, or 225% with pessimistic costs.
5. Split a range at about a quarter of a group's load, and rebalance on recent data.

**Fixed on day one, so growth rewrites nothing**
- Every log record carries group, range, epoch and sequence.
- Table lists belong to ranges, not groups. Each table reference has its own key bounds.
- Cluster state is separate from object keys, even when one group holds both.
- Control tracks which ranges share each table and pack (red-team fix B1).
- Blob IDs are created without asking control. Objects name a placement group, never a machine.

## Not shown

- **Correctness.** Spike 3 must prove range moves between groups, split and merge. This spike assumes them.
- **Pause length.** Only the share of keys is modelled. Spike 4 measures the time.
- **Networks with less bandwidth between racks**, mixed hardware, and several failures during a rebalance.
- **Repair traffic and hot objects.** Report 05 and spike A3 cover those.
- **Shifting hot spots.** Load error is a random factor, not a replayed trace.

## Reopen if

- Spike 1 shows CPU cost per message above 5 µs, or spike 4 shows one group ordering under 10,000 commits/s.
- Spike 3 can't prove range moves after two redesigns.
- Small GETs at hundreds of machines become a main goal. Then test ways to cut gateway-to-leader messages first.

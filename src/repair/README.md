# Repair

**What it is:** the actor for `Role.Repair`. It brings back shards that are lost or damaged, moves shards when the map changes, and checks what is stored. Design: [architecture](../../docs/architecture.md) §7, §8, [operations](../../docs/operations.md).

| File | Holds |
|---|---|
| `repair.blood` | The actor, and what it knows of the cluster |
| `work.blood` | On every machine: build one shard, or scrub one blob |
| `lead.blood` | On the leader: find what is missing, and in which order to fix it |
| `rules.blood` | Pure rules: how close a blob is to being lost, and how to get the right bytes |

## Rules

1. **Nothing unchecked is written.** A new shard is worked out from data that fits the checksums that most shards agree on. A shard that lies with fitting checksums is worked around. The one exception is a parity shard copied from its old disk: only its own checksums are checked, and the next scrub compares it with the data.
2. **A wrong shard is freed only** when its replacement is ready in memory.
3. **New map first, then the lists.** Every disk refuses writes under older maps before the leader asks what it holds.
4. **Least margin first.** The first pass over all disks fixes only blobs that can't lose another machine. Those are done without a speed limit.
5. **A group is settled** when a whole pass has found or built everything, and no disk that may return could hold something unseen.
6. **An old copy is freed** only in a later pass that sees the group settled and every shard of the blob in place.
7. **A disk that says nothing** holds nobody up for more than 5 seconds, but its groups aren't settled. A build that has enough without it goes on after half a second, and later builds don't wait for it at all for 30 seconds. The leader looks again after 10 seconds, then ever more rarely.

## For the parts around it

- **`Control`** passes on `LogEv.Led` and `LogEv.Lost`, and gets `Settled` and `JobAt` every 3 seconds until the state shows them.
- **Dead machines and disks** must be marked in the state. Repair only acts on what the state says.
- **A scrub** is a `Job` of kind `scrub`. Its `note` is where to go on after a change of leader, so store it with `done`. `total` is 0 until the end, when it equals `done`. Nobody starts scrubs by themselves: that is for `control`.
- **A job `promise`** (`place.RAISE`) asks whether everything is whole. It comes with a new map version, so the usual sweep follows. If that finds or builds every shard, and no disk is away, `JobAt` says that the job is over, with the map version as `done`.
- **`Build` and `Scrub`** can be sent by any actor and repeated. The same work isn't done twice at once.
- **A blob freed while it is repaired** can leave one shard behind. `Gc` finds it like any other blob that nobody names.
- **Old copies** stay where a group used to be until the next sweep, and a blob that is freed in between leaves them behind, because `Blob` frees only where the map says. If such a rest is damaged, it can't be moved.
- **`Meta`** on the leader's machine is asked `Named` about blobs of which too few good shards are left, once every disk has answered. What nothing names doesn't hold up its group. What is named does, and `Control` hears of it every 3 seconds (`Beyond`), so that `s0 status` can say so. Everything else holds up its group too while metadata doesn't answer, a machine is away or a restore runs.

| Setting | Meaning |
|---|---|
| `repair-limit` | Bytes per second that each machine reads for unhurried work. Default 780 MB/s, a guess: a quarter of a 25 GbE link. 0 stops it |
| `rebalance-limit` | The same while shards are copied from their old disk. Never more than `repair-limit` |
| `rebalance-paused` | `1` stops moves of data that has its full protection. Repairs go on |

## What was tested

Real `Repair` actors on every machine and a real `Blob`, with disks in memory (2026-12-24).

- **Storms:** machines go away and return, disks die or leave, the lead changes, mail is lost and doubled, and uploads run with a writer that learns late of new maps. 300 random runs, each with three such events, ended with every confirmed blob whole. The tests repeat 16.
- **One event each:** wiped disk, dead disk, dead machine, new machine, drain, growth from one machine to three, a disk that hangs.
- **Shards:** lost, damaged or wrong with fitting checksums, for 8+4, 4+4 and copies.
- **Model:** when an old place may be forgotten and freed, searched to the end for one blob on three disks.
- **Planted mistakes:** each kind of check has at least one that it catches.

The random runs are samples, not a proof.

## Limits

- **Speed is only measured on one VM:** three server processes with two folders each, one of which was replaced by an empty one (2026-12-24, one run each). 1,347 shards of small objects took about 2 s, and 3,469 about 3 s. Before, builds waited for the disk that was gone, and only 32 a second were done.
- **Real disks and a real network are untested.** The time to rebuild a machine is still the estimate in operations.md.
- **A sweep lists every blob in the cluster**, once per level of danger. With a billion blobs that is slow (not measured).
- **A build holds one shard in memory,** 64 MiB in all per machine. One larger shard is allowed when nothing else runs.
- Blobs with too few shards left can't be told from uploads that never finished. Both are counted as `repair_short`.

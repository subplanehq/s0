# Restore

**What it is:** `Restore` brings the metadata back from the blob store after a majority of the voters' log disks is lost. `Rescue` runs it: as a trial every week, and for real when an operator asks. Design: [architecture](../../docs/architecture.md) §4, [operations](../../docs/operations.md).

```text
seal ─► scan ─► checkpoint ─► pieces ─► (again, if they name other voters or disks)
                                 └────► write ─► check ─► save ─► done
```

| File | Holds |
|---|---|
| `rescue.blood` | The actor for `Role.Restore`: weekly trials and the operator's commands |
| `restore.blood` | One restore: its phases, its mail, its report |
| `scan.blood`, `fetch.blood` | What the disks hold, and reading one blob straight from them |
| `rules.blood` | Pure rules: numbers, majorities, what may be missing, what the new log is |
| `open.blood` | Writing the new generation |
| `seal.blood` | The promise that every machine keeps |

## Rules

1. **A new generation gets a number that nobody else has.** A machine promises a number to one restore only, and gives up everything older for good. More than half of the voters' machines that still exist must promise. Gone machines never count as a yes: two restores could then both win.
2. **Fence, then look.** Every disk refuses the old cluster's writes before it says what it holds. Otherwise a piece could land just after the look, and the old leader would confirm a change that the restore never saw.
3. **The log says who counts.** If it names other voters or disks than this machine knew, those are sealed and read as well, and everything is read again.
4. **The restored log goes into the blob store before anyone uses it.** From then on every other restore finds it.
5. **Ask again before opening.** If the machines still stand by their promise, no other restore came in between.
6. **If something confirmed may be missing, it stops and says why.** Only the operator can accept that. It never guesses.
7. **A dry run sends nothing but reads.**

| Number | Is |
|---|---|
| Term of generation `g` | `g << 28` and up |
| Lowest map version | `g << 32` |
| First voter | `g << 20 \| 1`, or above every voter in the log |

## For the parts around it

- **Server, normal start:** run `Rescue.new(addr, state, false, seed)` as `Role.Restore` on every machine. Pass it `State`, `AdminReq` with names that begin with `restore.`, and all answers to its mail. Call `confirmed` with what Raft has confirmed.
- **Server, log lost:** a voter that finds its log disk empty although its label knows a cluster starts with `lost` set: with `Control`, `Blob`, `Disk` and a `Wal` just opened in **empty** folders, without Raft, `Meta` and gateways. It waits for `restore.start`.
- **Afterwards:** when `Rescue.finished()` gives a state and a voter, save both with the promise and restart. Raft then opens the log that is already on the log disk.
- **`Control`:** keeps one `Seal` on disk and answers `ControlMsg.Seal` only once it is saved. On news of a newer generation it calls `Seal.learn`, and stops the old Raft **before** `Blob` hears of the new map. It drops the job `restore` once every machine is back, and adds the other voters.
- **Cleanup** frees nothing while the job `restore` is there.
- **All machines restart** with a new generation, so that no gateway goes on with an old session.
- **Answers to commands:** 200 with a report when it is done, 202 while it runs, 409 if it can't go on or something may be missing.

## Limits

1. It needs a majority of the old voters' **machines**. For machines that are gone for good the operator has to say so. If such a machine comes back with its old log, the old cluster could go on there: wipe it first.
2. If all voters are gone, more than half of the other machines decide.
3. The log after the checkpoint is held in memory.
4. A trial compares what it finds with what this machine's Raft had confirmed when it began. The real restore has no such number to compare with.
5. Checkpoints that come faster than a trial can read make the trial fail, though nothing is wrong. It tries again after 6 hours.
6. With few disks per machine, some groups may lie on log disks only. A restore then can't be sure that no log piece was there, and asks the operator. On three machines with two disks each, that is so whenever all log disks are lost.
7. At most 4,095 restores in a cluster's life.
8. A restored cluster begins with one voter. Until others join, only that machine's clock decides when a lock ends. If it is ahead, a lock can end early by as much. Check the clock before a restore.

## What was tested

- **A searched model** (`model_tests.blood`): two restores at once against an old leader, with mail and shards on their way, fenced disks, machines that are gone, and fights over numbers. No failure within the bounds. It catches 13 planted mistakes. The largest search, run once, had two old entries and two generations: 29.6 million states. The model uses the real `Seal`, `judges` and `is_most`. The rest of it is apart from the code.
- **Whole clusters** (`cluster_tests.blood`): the real Raft, blob store and restore on simulated disks and a network that loses, repeats and reorders mail. All logs are lost at a random moment. Every confirmed entry is back and no other entry takes its place, also with two restores at once, a crash, a second disaster, lost log disks, a dead machine, a restore started while the old cluster still works, and a piece of the old cluster that lands just after the look. With two of four machines dead it mostly refuses, and it never loses anything silently. 1,350 seeded runs each time. Six planted mistakes are caught.
- **Trials** beside a working cluster with changing voters, checkpoints and cleanup: more than 200 trials in 60 runs, all complete. 360 more runs held once.
- **Nonsense** in place of answers from disks, blob store and machines: no crash.
- **Not tested:** real disks and machines, a restore through the real server, large logs, speed, and the target of 5 minutes.

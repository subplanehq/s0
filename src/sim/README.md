# The failure simulator

**What it is:** a whole cluster in one process: the real log, Raft, metadata, blob, disk, repair, restore and S3 parts of every machine, on simulated disks, a simulated network and simulated clocks. One seed decides everything, so any run can be repeated exactly. The rules it checks are in [invariants.md](../../docs/invariants.md), and which failures it causes in [failure-matrix.md](../../docs/failure-matrix.md).

```sh
blood build src/sim --release -o /tmp/sim
/tmp/sim 1 1000                 # seeds 1 to 1000. Ends with 1 at the first broken promise and names it
blood build src/sim --dev -o /tmp/sim-dev
/tmp/sim-dev 17 1 1             # seed 17 alone, telling every message, start, stop and fault
/tmp/sim 1 100 0 StaleReads 4   # with a planted mistake, and only one kind of fault (`fault` in world.blood)
```

A seed means the same run only on the same commit. So report a broken seed with its commit.

| File | Holds |
|---|---|
| `world.blood` | Virtual time, the network, faults, planted mistakes, and the story of one run |
| `rack.blood` | The disks of all machines. One machine can lose power alone, in the middle of a write. Disks that lie, tear and rot |
| `machine.blood` | One machine: the crews, folders and labels of `src/server`, started from its disks |
| `desk.blood` | The clients: signed S3 requests through real gateways, sent again elsewhere when no answer comes |
| `judge.blood` | Sees every machine's log. All must agree, and `fake.Meta` must give the same answer to every change |

## One run

1. 1, 3, 4 or 5 machines start. Buckets, a user and a policy are made.
2. For 12 seconds of virtual time, clients read, write, delete, list and lock while faults happen.
   Meanwhile an operator adds machines, removes them, and replaces burnt ones and broken disks (`Chore` in `world.blood`). In half of the seeds the metadata is saved, merged and cleaned up every few seconds (`brisk`). In some of the others, all voters lose their logs at the same moment, and as many of them as machines may be lost also lose that disk with its objects. The operator then restores the metadata (`Ruin`).
3. Everything heals, every client must get an answer, and the cluster must finish all its jobs.
4. As many machines as was promised are lost for good. Every key and every locked object must still be readable, from every gateway left.
5. All that clients were told must fit one store that does one thing after another (`proof.History`).

At most as many machines as was promised ever have lying or rotting disks, and at most one clock is ahead, because the design promises nothing beyond that. Two more things are kept out for the same reason: no disk lies before all logs are lost, and the restore isn't run on the machine whose clock is ahead. A restored cluster begins with one voter, and then a lock ends by that machine's clock alone.

If no group could take new blobs without the lost machines, they lose their data disks instead, and stay. The count `dead` says how often they were lost whole.

## What it found

| Found | State |
|---|---|
| With 5 voters and one lost for good, a gateway could ask every second voter for ever and miss the leader | Fixed in `s3`, #71 |
| With one of three machines down, no group could take a log piece. So nothing was confirmed or read, and `control` couldn't change that either | Fixed in `place`, #81 |
| Voters that once led keep old hints. When those form a circle, a gateway follows them for ever | Fixed in `s3`, #94 |
| A machine was marked up before it had heard that it was let in, and a leader that had been paused marked itself down | Fixed in `control`, #129 |
| After an outage, machines marked down were never used again, so nothing could be written | Fixed in `blob`, #131 |
| A leader died just after confirming a new group map. The next one could store no log piece, because the disks refused its older map, and so never led | Fixed in `blob`, `control` and `raft`, #138, #140, #142 |
| Metadata saved twice at one place in the log: the log kept naming the first save, which was freed a day later. Any restart after that couldn't load the metadata | Fixed in `raft` and `wal`, #146 |
| One machine died while another was paused and marked down. The paused one came back, but the blob store kept waiting for the dead one, so nothing was confirmed any more | Fixed in `blob`, #151 |
| A machine that was no longer wanted as a voter stopped voting while Raft was just making it one. Nothing could be confirmed again | Fixed in `control` and `raft`, #148 |
| The promise rose to one lost machine while a blob written before was still short of shards. Losing one machine then lost a confirmed object (seed 952) | Fixed in `control` and `repair`, #154 |
| A machine died while its voter was moving to another disk. The change waited for the dead machine, and the operator couldn't remove it either (seed 1180) | Fixed in `control`, #155 |
| A machine's log named a metadata save that had been freed. It missed no entries, so nobody sent it a newer save. Once it led, nothing was confirmed any more (seeds 2076 and 2697) | Fixed in `raft` and `meta`, #157 |
| A deleted blob left shards on disks that its group had moved away from. Repair couldn't complete it and couldn't let go of it, so a machine could never be removed (seed 10366) | Fixed in `repair`, #158 |
| A machine loaded a metadata save so late that it had been freed. Then it led, but `control` asked for that save for ever and decided nothing (seed 21838) | Fixed in `control`, #166 |
| The disk with a voter's log failed a sync. The log fell silent, but nobody told `control`, so the voter was never replaced (seed 23938, and 3 of 100 more once the simulator looked for it) | Fixed in `wal`, `raft` and `control`, #167 |

## Limits

- **Not in it yet:** encryption, uploads in parts and lifecycle rules.
- **Not `server`'s own threads.** `machine.blood` passes mail between the crews by itself, so mistakes in how threads hand it on don't show here. `wire` isn't in it either: mail arrives whole or not at all.
- **Last long run:** 10,161 seeds on 24 December 2026, on several states of main: 10,155 held. The runs were seeds 10,001 to 11,274, 11,300 to 12,645, 12,700 to 13,891 and 14,000 to 15,050 without a restore, and 20,001 to 25,299 with one in some of them. Of the other six, three were bugs (the last three rows above), two were a mistake in the simulator, and in 24901 the answers were too tangled to check. Seeds give other runs after each change, so these numbers hold for those states only.
- **Runs are samples, not a proof.** A mistake in the parts that needs a rare order of events can stay unseen. Of the mistakes that can be planted in Raft (`raft.Flaw`), `ForgetVote`, `IgnoreDoubt` and `CountOldTerms` weren't noticed in 400 seeds. The model and the runs in `src/raft` cover those.

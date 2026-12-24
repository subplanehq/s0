# The failure simulator

**What it is:** a whole cluster in one process: the real log, Raft, metadata, blob, disk, repair and S3 parts of every machine, on simulated disks, a simulated network and simulated clocks. One seed decides everything, so any run can be repeated exactly. The rules it checks are in [invariants.md](../../docs/invariants.md), and which failures it causes in [failure-matrix.md](../../docs/failure-matrix.md).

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
| `machine.blood` | One machine: starts the real parts from its disks and passes mail among them |
| `desk.blood` | The clients: signed S3 requests through real gateways, sent again elsewhere when no answer comes |
| `judge.blood` | Sees every machine's log. All must agree, and `fake.Meta` must give the same answer to every change |
| `keeper.blood` | **Stand-in** for `src/control`: creates the cluster and passes its state on |

## One run

1. 1, 3, 4 or 5 machines start. Buckets, a user and a policy are made.
2. For 12 seconds of virtual time, clients read, write, delete, list and lock while faults happen.
3. Everything heals, and every client must get an answer.
4. As many machines as was promised are lost for good. Every key and every locked object must still be readable, from every gateway left.
5. All that clients were told must fit one store that does one thing after another (`proof.History`).

At most as many machines as was promised ever have lying or rotting disks, and at most one clock is ahead, because the design promises nothing beyond that.

If no group could take new blobs without the lost machines, they lose their data disks instead, and stay. The count `dead` says how often they were lost whole.

## What it found

| Found | State |
|---|---|
| With 5 voters and one lost for good, a gateway could ask every second voter for ever and miss the leader | Fixed in `s3`, #71 |
| With one of three machines down, no group could take a log piece. So nothing was confirmed or read, and `control` couldn't change that either | Fixed in `place`, #81 |
| Voters that once led keep old hints. When those form a circle, a gateway follows them for ever | Fixed in `s3`, #94 |

## Limits

- **Not in it yet:** the real `control`, so no joining, leaving, voter changes, growth or replaced disks. Cleanup, restore, checkpoints, encryption, uploads in parts and lifecycle rules.
- **Not `server`'s own loop.** `machine.blood` passes mail by itself, so mistakes in how the server connects parts don't show here. `wire` isn't in it either: mail arrives whole or not at all.
- **Last long run,** 2026-12-24: seeds 1 to 10,000 on main `85cc314`, no broken promise.
- **Runs are samples, not a proof.** A mistake in the parts that needs a rare order of events can stay unseen. Of the mistakes that can be planted in Raft (`raft.Flaw`), `ForgetVote`, `IgnoreDoubt` and `CountOldTerms` weren't noticed in 400 seeds. The model and the runs in `src/raft` cover those.

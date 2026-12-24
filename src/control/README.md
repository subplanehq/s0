# Running the cluster

**What it is:** who is in the cluster, who votes, and which jobs run. `Control` is an actor for `Role.Control` on every machine. The one on the leader decides, and publishes each decision through the log. Where data goes is decided by [`place`](../place/README.md). Design: [architecture](../../docs/architecture.md) §3, [operations](../../docs/operations.md).

| File | Holds |
|---|---|
| `control.blood` | Every machine: keeps cluster state, passes it on, reports to the leader, joins |
| `step.blood` | The leader: the next change to make |
| `admin.blood`, `status.blood` | Operator commands, their refusals and what they show |
| `ticket.blood` | Join tokens as text |

## Rules

1. **One change at a time.** The leader proposes, waits until everything is confirmed, and looks again. So no decision is based on something that may not happen.
2. **All progress is in cluster state.** A new leader goes on with the jobs that it finds there. Whoever waited for an answer from the old one is told that nobody knows, with status 503.
3. **Numbers are never used twice,** for machines, disks and voters. The settings `next-node`, `next-disk` and `next-voter` hold the next ones.
4. **The promise rises last and never falls by itself.** Before it rises, a job `promise` makes new writes keep the higher one and has `Repair` look through everything older, because a blob written while a machine was away may still lack shards. Commands that would break it are refused, and the answer names the setting that lowers it.
5. **A machine or disk goes only when nothing names it any more:** no group, also not as an old place, and no voter.
6. **Voters change through a job** that holds the new set. A new log disk gets a new voter number, and on the same machine the old voter leaves first. Before the job changes or ends, Raft is told to forget the old choice, so no voter comes in behind a choice that doesn't name it. That is why a machine may stop its voter as soon as neither the voters nor the job name it.
7. **Silence:** after 10 s a machine is down. After 15 minutes its data is rebuilt elsewhere. A disk that hasn't answered for 60 s on a machine that does is out, but only if everything can be read without it. A disk on which a write of the log or its note failed is out at once, even if it still answers, because its voter is silent until a restart. If the log stopped but no disk is at fault, because one is full or the log got a wrong request, the disk stays in and only the voter is replaced, on another machine if there is one. If the next one there stops as well, that waits until a minute after the start. No second machine may stop while another one is silent for 2 s, or is stopping and not yet marked down. If the leader itself stood still, like a paused virtual machine, that time counts as nobody's silence.
8. **Joining:** a machine is known by its key. If it asks again, it hears its number again. Tokens are stored as hashes, and used ones are dropped.
9. **New formats** go on a day after the last machine was upgraded, unless held back.
10. **Every shard is read again** 30 days after the last scrub ended (`scrub-days`, 0 is never).
11. **Objects that are damaged beyond repair** and hold up a move are named in `status`, with what to do. `Repair` on the leader repeats them every 3 seconds (`ControlMsg.Beyond`), and after 10 seconds of silence they are forgotten. They are never in cluster state.
12. **A new leader's first log pieces** go by the state that its log leads to, though it isn't confirmed yet. Otherwise the disks could refuse them for ever after a change of the group map. Only `Blob` on the same machine hears of that state, and only for these pieces.
13. **After a restore** the old cluster is over for every machine that promised so. It takes in no older state, doesn't vote and doesn't lead. The job `restore` stays until every machine reports the new generation, and only then come more voters.

## For the server

- **First start:** `found(id, node, disks)` gives the first changes and the first voter, and `create(ops, expect)` takes them. With names in `expect`, it waits for those machines and takes them in at once.
- **After each step,** poll:
  - `take_saved()`: state and log position, to write to every data folder. Index 0 means that it came from the leader. Both go into `Control.resume` at the next start.
  - `take_joined()`: this machine is a member now. Start again with this number.
  - `wipes()`: disks to erase and `offer` again, with a new serial number.
  - `take_seal()`, before `take_saved()`: a promise that an older cluster is over. Write it to every data folder, sync, then call `seal_saved()`, which lets the answer go. At each start, put it back into the field `seal`.
  - `sealed()`: stop Raft and the S3 lanes at once, and don't start them while it is true.
  - `restored()`: this machine has heard of the restored cluster, and `sealed()` has been true since. The other actors don't hear of it in this process, because the old Raft could still confirm something with the new map. Start everything again from `take_saved`.
  - If the log of the voter here is gone and the cluster still has a majority, call `log_lost(voter)`. The leader drops that voter and adds one with a new number, on the same disks if they are still good.
  - `should_stop()` and `take_notices()`.
- **Joining:** `Control.new` with `base.NO_NODE` and an empty state, then `join(Wish)`. It asks every second by itself. The addresses and keys for the first connection come from `read_ticket`.
- **Set** `lanes`, `level` and `release`, and give `mix` 32 random bytes. Without them no token is made.
- **At each start,** call `here(node)` with the present address, zone and name. If they are new, the cluster is told.
- **Voting:** run Raft only while `sealed()` is false and `voter_on(c, node)` gives a voter. `may_run(c, release, level)` says whether this build may start on that state.

## Tested

- **14 scripted lives** of a cluster of real `Control` actors, with a stand-in for the log, disks, repair and blobs: growing 1, 3, 4, 6, 12 and back with a check every half second, a dead machine at 3, failed disks, voters, upgrades, scrubs, a changed address, a restore in the middle of a voter change, and most refusals.
- **Random lives** (`random_tests.blood`, 40 in each run): machines join, die, return and leave, disks fail, leaders change, and mail is lost and repeated. After each second, every loss that the promise allows is tried on every blob, and some group must still take writes. Three planted mistakes are caught.
- **A model** of joining and of two commands at once, searched to the end, with three planted mistakes.

These runs are samples, except for the model, and that one is small. The real log, repair and blob store aren't in them: that is for the server and the failure simulator.

## Limits

- With one voter after a restore, the cluster waits for that machine alone until all others are back or removed.
- Each change sends the whole cluster state to every machine. That is a few hundred KB with a thousand disks, so settled groups are reported in batches.
- With three machines, one that is lost for good needs a replacement if the others have fewer than four disks each. With four, its data is rebuilt on those two.

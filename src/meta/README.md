# Object metadata

**What it is:** the actor for `Role.Meta`. It holds every key, version, bucket, upload and document, and decides every change. Design: [architecture](../../docs/architecture.md) §4 and §6.

| File | Holds |
|---|---|
| `meta.blood` | The actor: following the log, requests, fetching blocks, starting from a checkpoint |
| `judge.blood` | What a change does. Runs on the leader only |
| `query.blood` | Lookups, listings, and what cleanup asks |
| `gate.blood` | Changes to one key wait for each other, all others go side by side |
| `effect.blood`, `state.blood` | What a judged change says in the log, and how every voter applies it |
| `keys.blood` | How rows are named and sorted |
| `store.blood` | Reading recent writes and tables as one, and the block cache |
| `flush.blood` | Background work: flushes, merges, emptying packs, expiring checkpoints |
| `speed.blood` | The measurement behind the numbers below. Run `src/meta/speed.sh` |

## How it works

- **The leader decides, voters apply.** An entry holds the resulting rows, so a voter never needs a table to follow the log.
- **An answer goes out** only after its entry is confirmed. A question is answered only after the log confirms that this machine still leads. Many questions share one such round.
- **A flush** starts with the entry `Freeze`, so every voter sets the same rows aside. The leader looks up what they replaced, writes packs, tables and a checkpoint, then publishes all with one `Edit`.
- **A blob is dead** once the entry that replaced it is confirmed. If the replaced row was in a table, the next flush finds it. So `Usage` can lag by one flush.
- **A dead blob is listed for cleanup** once no kept checkpoint names it. Checkpoints are kept for 24 hours.

## For the parts around it

- **Tests:** set `meta.tune` to small numbers to see flushes and merges soon.
- **Server:** call `on_time` about every 10 ms. That is what drives the background work.
- **Cleanup:** `Garbage` lists blobs in the order they died. Report them with `Freed` only when their bytes are gone. `Named` errs on the side of keeping. It keeps everything that the present leader wrote itself, so what a leader left behind can only be found after the next one takes over.
- **Restore:** `State.load(checkpoint, blob)` gives the state as of `checkpoint.at`. Then `State.apply` each later entry.
- **Repeats** are remembered for 5 minutes, or less if their answers take more than 16 MiB. An older repeat is answered with `Unknown`, never done again.
- **Session 0** is s0's own work: never remembered, never fenced.

## What was tested

Everything on 2026-12-24, with stand-ins for the log and the blob store.

- **Random sessions:** up to three real actors on one log, with small flushes, merges, failed writes, restarts, new leaders and cleanup. All 240 sessions of 250 steps gave the answers of `fake.Meta`. At the end, all voters hold the same state, every blob is either used or listed as dead, and every kept checkpoint can still be read. Another 300 sessions run without tables.
- **Histories:** three clients on one key, a slow log, lost leaders and repeated requests. `proof.History` finds an order for all 200.
- **Planted mistakes:** one for each of the six rules in architecture §6, and five others. All are caught. The test of rule 5 also found a real bug: a merge dropped a delete mark that still hid an older row.

These runs are samples, not proofs.

**In the real server** on one machine, with the real log and disks:

- **Kills:** 55,896 confirmed writes and deletes from 8 clients, three `kill -9` under load and one after the last flush. All 3,200 keys were right afterwards, and so was the listing.
- **Memory** levels off: 1.1 GB at most after 602,000 PUTs of 4 KiB. The first read after `kill -9` came after 1.4 s.
- **Not tried there:** more than one voter, power cuts, checkpoints that expire.

**Speed** on one core of a cloud machine (Xeon, 2.1 GHz), without a real log, disk or network:

| What | Result |
|---|---|
| PUT of 4 KiB, 64 at a time, flushes included | 79,000 to 89,000 a second |
| Lookups from tables in memory, 200,000 keys | 369,000 to 388,000 a second (102,000 to 107,000 before blocks were searched by halving, same machine, runs in turn) |
| Listing, pages of 1,000 keys | 1,200 to 1,300 pages a second |
| Longest pause caused by a flush | 35 to 40 ms |
| Start from a 5 MB checkpoint | 50 ms |

## Limits

- **Lookups are slower than the design assumes:** 1.3 million GETs a second need about 3.5 times more than one leader answers here. Finding the row is no longer the main cost. Decoding the object and passing it on is.
- **A block's checksum is checked when it arrives, not on every read.** So memory that goes bad later isn't noticed in a cached block.
- **No table cache on the SSD.** Blocks are cached in memory, 256 MiB of them. After a failover the cache is cold.
- **A checkpoint must fit in one blob** of 64 MiB: all buckets, documents, open sessions and remembered answers, and the lists of tables and packs. With 4 KiB objects, the list of packs alone gets there at a few billion objects.
- **A voter that was down** for more than a day while nothing was written may need a checkpoint that is gone. It recovers with the next flush.
- **Checkpoints don't expire sooner** when disks fill up. `Tune.keep_ms` is there for that, but nothing changes it yet.
- **A bucket's quota** isn't enforced.

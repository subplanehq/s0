# Cleanup and expiry

**What it is:** `Gc` frees blobs that nothing needs. [`Lifecycle`](../lifecycle/lifecycle.blood) deletes objects that a bucket's rules say are due, and `Gc` then frees their blobs. Both run on every machine, and only the leader's do anything. Design: [architecture](../../docs/architecture.md) §6.

| File | Holds |
|---|---|
| `gc.blood` | The actor, and **garbage**: replaced or deleted, so metadata has a list of it |
| `sweep.blood` | **Orphans**: written and never committed, so only the disks know of them |
| `../lifecycle/rules.blood` | What a rule covers and when an object is due |
| `../lifecycle/lifecycle.blood` | The actor that runs the rules. Its own rules are at the top of the file |

## Rules

1. **Garbage goes when metadata says so:** no key and no kept checkpoint names it, and that is confirmed. It leaves the list only after every disk answered. Freeing twice does no harm.
2. **Orphans: fence, check, delete.** First the session that wrote the blob is refused for good, and that is confirmed. Only then is metadata asked whether anything names the blob. What isn't named goes.
3. **Clocks only choose when to try.** A session is fenced a day after it was opened. If a clock is wrong, a live gateway has to open a new session, and nothing is lost.
4. **A session is swept in a later round than it was fenced in,** so that shards still on their way have landed. A round starts every 6 hours.
5. **A session counts as swept** only if every disk answered and every blob was freed.
6. **A leader's own blobs aren't fenced.** Its log pieces go once every kept checkpoint is past them. Its tables, packs and checkpoints are looked at once a piece of a *newer* leader is on a disk: the old one can't name anything after that.
7. **Session 0 is s0's own work and is never fenced.**
8. **Nothing is freed while a job of kind `restore` runs.**
9. **All blobs are looked at again every 30 days,** for shards that turn up late.

Progress is kept in the document `setting/gc`. If it is lost, everything is fenced and swept again.

## For the parts around it

- **Gateways:** commit a blob with the session that wrote it. After `Fenced`, open a new session. A gateway that opens a new one once a day never sees that answer.
- **Restore:** keep a job of kind `restore` in the cluster state until metadata is complete. All machines must restart, so that no gateway goes on with a session of the old generation.
- **Stats:** `gc_freed`, `gc_orphans`, `gc_rounds`.

## Limits

1. A shard that lands more than a round after its session was fenced stays until the 30-day look.
2. The same goes for a blob that a gateway starts with a session that was already fenced.
3. A failed flush of the present leader stays until the next leader.
4. If `Repair` is rebuilding or moving a shard while its blob is freed, that shard can come back or stay in its old place. It wastes space until the 30-day look.
5. While a disk is away and not declared out, sessions aren't counted as swept, so each round looks at them again.

## What was tested

- **Two models, searched to the end** (`model_tests.blood`): late and repeated commits against cleanup, and garbage with new leaders, checkpoints and a restore. In both, nothing needed is lost and all garbage goes. They catch the 7 mistakes of spike 3 about cleanup and the 4 of spike 11's `Reclaim`. The bounds are small (one key; four log entries), and the models are apart from the code.
- **The real actor** with the real `Blob`, on disks and metadata in memory: 400 random runs with silent disks, new leaders, lost and repeated mail. 3,000 ran once without a failure. All 5 planted mistakes are caught.
- **Not tested:** real disks, the real metadata actor, large clusters, and speed.

# Spike 07: plan, written before the first run

Date: 2026-12-23. The owner has not approved these marks.

This is the design and model half of spike 7. A result in TLA+ does not pass the spike: that still needs Blood code, real formats and a wiped cluster.

## Restore model (`Restore.tla`)

Situation: some or all voters lose their log disks, and the data disks survive. The restore sees only what is on the disks that answer. It never sees the truth.

The options page's mark is "every confirmed object returns, no deleted one does, locks hold". I split it, because confirmed entries that existed only on lost log disks can't come back:

1. If the restore says **complete**, every confirmed entry is in it.
2. If the restore can't know that, it says **incomplete**, and never the other way round.
3. A confirmed lock is in every restore, complete or not.
4. Every object the restored state names still has its data.
5. Objects written in the lost period stay on disk until the operator accepts the loss.
6. Two restores, or a restore and the old cluster, never both go live with different contents.
7. A blob ID is never used twice, across a restore too.

Pass: each planted bug breaks the promise named for it in `plan.py`, the real design holds, and the rare events are reached.

## Migration model (`Migrate.tla`)

One key, an old store and s0. Clients switch one at a time. The background copy and reads that fall through run at any moment.

1. A write or delete confirmed by s0 is never undone by the copy.
2. After cutover, s0 has the last confirmed state of the key, whichever side confirmed it.
3. After a rollback, the old store has it too.

Pass: as above.

## MinIO facts (`minio/probe.sh`)

Questions, answered on MinIO's last release: does listing hide objects that a copy would miss, and which details of an object (ETag, version ID, dates, locks, users and their secrets) can an outside copier read?

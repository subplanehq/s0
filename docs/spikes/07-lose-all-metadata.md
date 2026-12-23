# Spike 07: losing all metadata, and moving in from MinIO

**Date:** 2026-12-23
**Question:** If every metadata disk dies, can the cluster return every confirmed object, no deleted one, and hold its locks? And can a move from another S3 store lose anything?
**Status:** design and models only. **Spike 7 is not passed.** That needs Blood code, real formats and a wiped cluster.

## Answer

1. **Yes, if every change is copied to the blob store before it is confirmed.** The owner chose this on 2026-12-23, over losing up to about a second. In the models, no confirmed write, delete or lock is lost, even with every voter's log gone.
2. **Without that copy, the options page's pass mark can't hold.** Snapshots plus a log copied now and then always miss the last moments, and nothing left on the disks can prove whether something is missing.
3. **The copy can travel at the same time as the Raft round,** under three rules listed below.
4. **A move from another store is safe for one key** if the old store stops taking writes before clients switch, and deletes leave a mark.
5. **MinIO's listing hides some objects,** so a copier that trusts it loses them without an error (measured).

## Setup

- **Models:** TLA+ with TLC 2.19, on a cloud VM with 4 virtual cores and 15 GB memory. TLC tries every order of events within the bounds.
- **Pass marks:** [committed before the first run](07-lose-all-metadata/PLAN.md). The owner has not approved them.
- **MinIO:** RELEASE.2025-10-15T17-29-55Z and a current `mc`, both built from source. One process, 4 folders as disks.

```sh
cd docs/spikes/07-lose-all-metadata
python3 run.py --jar tla2tools.jar               # about 12 minutes; the jar is the one spike 3 uses
BIN=<minio and mc> DIR=<empty folder> minio/probe.sh      # and minio/hidden.sh
```

| Model | Covers |
|---|---|
| `Ship` | Copying the log to the blob store beside Raft: leader changes, late and missing pieces |
| `Restore` | Losing log disks, two operators restoring at once, the old cluster still running, cleanup afterwards |
| `Migrate` | One key, clients switching, early copies, slow requests, cutover and going back |

## Result

| Mark | Result |
|---|---|
| Planted bugs are caught | **29 of 29** (7 in `Ship`, 16 in `Restore`, 6 in `Migrate`). Four `Restore` bugs appear twice, once for each version of the design |
| The real design holds | **Yes, in every run,** and every run searched all states |
| Rare events really happen in the models | **10 of 10** |

| Model | The real design, within these bounds | States |
|---|---|---|
| `Ship` | 2 terms, 3 entries | 72,037 |
| `Ship` | 3 terms, 2 entries | 99,467 |
| `Ship` | 3 terms, 3 entries | 2,146,616 |
| `Restore` | The owner's choice: 2 entries, up to 3 lost logs, 2 restores | 3,446,100 |
| `Restore` | Rejected: log copied every second. Same bounds | 5,935,594 |
| `Migrate` | 1 key, 5 writes, a slow request | 3,024 |

**What changed after the first runs**
- `Restore` was cut from 3 log entries to 2, because runs were too slow. Three planted bugs had already been caught at 3. The real design was never finished at 3.
- `Ship` was written after the owner's choice, so its marks were not committed beforehand.
- **One of our own ideas failed.** A new leader was to read where the shipped log ended and carry on from there, to send less. That held in two smaller runs. With 3 terms and 3 entries, a slower and older leader replaced an entry that was already confirmed. It is now listed as a planted bug. It also shows that small bounds can miss real flaws.

## Rules for the design

**Copying the log (`Ship`)**
1. A change is confirmed only when a majority of voters have it **and** its piece is safe in the blob store. Neither alone is enough.
2. Every piece carries its leader's term and its start position. A restore applies pieces by term, not by arrival. A piece replaces everything from its start on.
3. A new leader's first piece reaches to the end of the log it inherited, starting at the last checkpoint, as one unit. Nothing is confirmed or served before that. Up to 512 MB may have to be sent after a failover, and the time this takes was not measured.
4. A later piece counts only when all earlier ones have arrived.
5. Pieces must not sit on the voters' own log disks. Machines with one disk each can't have this protection.

**Restoring (`Restore`)**

6. A restore seals a majority of the old voter machines before it reads anything. A sealed machine refuses the old cluster.
7. A majority must accept the restore's choice. A second restore takes over the first one's choice, so starting again after a crash is safe.
8. Blob IDs carry a restore generation, so none is used twice.

How one old or blank log disk returns while the cluster is up is part of the core design. It replaces rule 11 of [spike 3](03-protocol-models.md) with a note on a second disk.

**Moving in (`Migrate`)**

9. The old store refuses client writes before the first client switches. Otherwise a slow request can still change it.
10. A delete in s0 leaves a mark until the move ends. The background copy never writes over a key that s0 has touched.
11. What was copied before the switch isn't trusted until compared again.
12. Going back waits until the old store has caught up.

## What the copy costs

- **Speed:** the core design estimates 65,000 instead of 81,000 small PUTs per second at 16 machines (derived). [growth.py](../operations/growth.py) gives a similar drop when the leader's network is the limit: to 83% at 16 machines, 79% at 8 and 67% at 3.
- **Delay:** a write waits for the slower of two rounds that run together. Not measured.
- **Writes to disk:** 1.5 to 2 extra bytes per byte of log.

## MinIO findings (measured)

| Tried with `a`, `a/b`, `a/c/d` and `e/f` stored | Shown |
|---|---|
| List all, by either way of paging through names | `a`, `e/f` |
| List all versions | `a`, `e/f` |
| List prefix `a/`, with and without a delimiter, or its versions | nothing |
| `mc mirror` (with `a` and `a/b`) | copied `a`, reported success |
| Read `a/b` by name | works |
| Search one disk for metadata files | all four |

- Version IDs, dates, ETags including multipart ones, and lock dates are readable from outside.
- `mc admin cluster iam export` contains users' and access keys' secrets in readable form.

## Decision

- Confirm after shipping (owner, 2026-12-23).
- Moves from MinIO include a check of its disks for hidden objects.

**Rejected**
- *A new leader continuing where the shipped log ends:* loses a confirmed write, see above.
- *Copying the log every second:* cheaper, and it holds in the model for what it promises. But a restore can miss changes, bring deleted objects back, and must wait for the operator to accept that. The owner said no.
- *Notes on data disks as proof that nothing is missing:* a note can lag behind, so it can only prove a loss.
- *Rebuilding from blob headers:* returns deleted objects.

**Architecture changes:** rules 1 to 8, sent to the core design.

## What this does not show

- **Small bounds:** three voters, two or three log entries, up to three terms, two restores.
- **The models are separate.** `Restore` assumes `Ship` works. `Ship` copies a follower's whole log in one step, and assumes a piece is either safe or absent.
- **Checkpoints, chunked large objects, several Raft groups and changing voters** are not in these models.
- **Losing data disks as well,** beyond the promise, still loses objects.
- **The move** covers one key, without versions, locks or multipart uploads.
- MinIO was tested with one process and four folders, not a real cluster. The disk search was tried on four objects.

**Reopen if:** checkpoints or log pieces change format, reads are served before a change is confirmed, or s0 has a server to wipe.

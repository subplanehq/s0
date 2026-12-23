# Spike 05, model part: definitions fixed before the first run

Written and committed before any result existed. The pass marks are the ones in `architecture-options.md` section 6
(still proposals, not approved by the owner). Only their reading is defined here.

**Layout under test** (options page, section 4). Per disk: shards of 64 KB and up are extents, freed directly.
Smaller shards go into an append-only log that the disk cleans itself. Object records carry a location hint.

| Term | Meaning here |
|---|---|
| 75% full | Live shard bytes / bytes the log may use. The cleaner's own reserve comes out of the free 25% |
| Cleaning writes | (new shard bytes + bytes moved by the cleaner) / new shard bytes, in steady state |
| Total writes | Cleaning writes plus record headers, padding and index writes. Drive-internal amplification excluded |
| Disk reads per GET | Reads to fetch **one shard**, with its location hint. Objects split over k disks are reported separately |

**Judged case:** uniform random overwrites, 100 million entries, 75% full, simplest cleaner (emptiest segment first).
**Pass:** cleaning writes under 3x, total writes also reported against 3x. One disk read for a hinted GET.
**Redirect:** above 3x, or a hinted read needs 2 disk reads.
The read mark has no stated tolerance, so the share of reads that need more than one is reported as is.

**Also varied, not judged:** fullness 50-95%, skew (90/10, Zipf 0.99), grouped deletes (checkpoints), mixed sizes,
cleaner policy, number of write streams, segment count, hint refresh, extent fragmentation, log/extent cutoff.

**Checks:** the uniform case must agree with the closed form for oldest-first cleaning,
u = exp(-(1-u)/fullness), writes = 1/(1-u), and with the earlier `gc.py`. Results must not depend on the scale.

A C model does not pass a Blood spike. It can only fail the layout early, or say what the Blood run must show.

---

## Added before the Blood run (the compiler arrived after the model was started)

**Build:** a disposable shard log in Blood 0.0.19 on `std.sys.Fs`: 32 MB segments, records carrying blob ID, sequence and
CRC32C, group commit with `fdatasync`, a cleaner, an in-memory index with 8-byte entries, index checkpoints, recovery.
Reads and writes use `O_DIRECT`, so each read counted by the program is a disk read. The kernel's disk counters are the cross-check.

**Scale:** 100 million live records on a real file, 75% of record slots live, uniform random overwrites, 4 turnovers after the fill.
Judged on the mean of the last 2. Records are only **256 bytes**, because 100 million realistic shards (2-64 KB) don't fit in 60 GB.
Entry count, segment count and fullness decide the cleaning ratio, so that part is measured directly.
Per-record overhead (header, index, checkpoint) is counted in bytes per put, then **derived** for real shard sizes.

| Judged | Pass |
|---|---|
| Bytes appended (new + moved) / bytes new, last 2 turnovers | under 3 |
| Same, plus header, footer, padding and checkpoint, at a 4 KB shard | under 3 (derived from measured counts) |
| Disk reads per GET of one shard with a hint, no refresh | 1.00. Anything more is reported as a miss of the mark |
| Disk reads per GET going through the in-memory index | 1.00 |

**Crash safety:** the same code on `std.sys.SimFs` with seeded power loss. Every confirmed record must come back with the right bytes.
Planted bugs, each must be caught: (1) free a cleaned segment before the moved copies are synced; (2) free it while the overwrite
that killed a record is still only in memory; (3) clean a segment written since the last checkpoint; (4) trust a hint without checking the blob ID.

**Not judged, reported:** index memory, recovery time, read latency on this virtual disk.

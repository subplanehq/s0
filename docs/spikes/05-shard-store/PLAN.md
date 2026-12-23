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

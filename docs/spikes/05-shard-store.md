# Spike 05: shard store

**Date:** 2026-12-23

**Question:** does the per-disk layout hold with 100 million index entries and constant overwrites at 75% full? Pass: cleaning writes under 3x, and one disk read per GET.

**Answer:** the writes pass, at **2.21x**. The read mark **fails as designed**: a GET that trusts its location hint needs **1.55** disk reads on average, because the cleaner has moved 55% of the shards. An in-memory index fixes that, at **1.00** read and 10.7 bytes of memory per shard.

## Setup

- **Machine:** cloud VM, 4 virtual Xeon cores at 2.3 GHz, 15 GB memory, one virtual disk (`/dev/vda`). Not a known NVMe, so latency means little.
- **Blood** 0.0.19 (`#5e13f0cd`, store vintage `#c0ae8ad1`). Models in C and C++, gcc 13.3.
- **Definitions** were committed before each run: [PLAN.md](05-shard-store/PLAN.md). The pass marks are still proposals that the owner has not approved.
- **Real run:** 100 million live records, 1,113 segments of 32 MB, 75% of slots live, uniform overwrites, 4 turnovers, seed 12345, `O_DIRECT`, one thread.
- **Records were 256 bytes** (64 header, 192 payload). 100 million real shards don't fit on this disk. Totals for real sizes are derived.

```sh
cd docs/spikes/05-shard-store
./run_model.sh                      # model.txt, extents.txt, about 9 minutes
./run_tests.sh > crash_tests.txt    # simulated power cuts, about 1 minute
cd blood && blood build -o /tmp/shardlog
/tmp/shardlog FILE 100000000 119824 75 4 500000   # run100m.txt, 40 GB, about 20 minutes
```

## Result

| Mark | Result | |
|---|---|---|
| Cleaning writes under 3x | **2.21x** [measured]. The model says 2.20x at the same scale, theory 2.21x | Pass |
| All shard-store writes under 3x, 4 KB shards | **2.28x** with headers, footers and index checkpoints [derived from measured counts]. 2.35x at 2 KB | Pass |
| One disk read per hinted GET | **1.55** [measured]. 54.9% of hints were out of date | **Fail** |
| One disk read per GET through the memory index | **1.00** over 500,000 GETs [measured] | Pass |

- The kernel's own counters agree: 500,000 reads for 500,000 indexed GETs, and written bytes within 0.4%.
- The test's own 256-byte records cost 3.7x their payload in total, because about 140 bytes of footer and checkpoint per write weigh heavily on them. Don't store tiny shards this way.
- Recovery took 13 s with all 100 million entries back. The test dropped the store without a last checkpoint and reopened the file. The disk was not under load.
- These are reads per **shard**. An object split 8 ways needs at least 8, one on each of 8 disks.

### How far the writes result stretches [model]

| Fullness, uniform overwrites | 50% | 70% | 75% | 80% | 85% | 90% | 95% |
|---|---|---|---|---|---|---|---|
| Cleaning writes | 1.25x | 1.88x | 2.20x | 2.69x | 3.52x | 5.19x | 10.2x |

| At 75% full | New and moved data mixed | Kept apart | Apart, by number of moves (4 streams) |
|---|---|---|---|
| Uniform | 2.20x | 2.20x | 2.21x |
| 90% of writes to 10% of shards | 2.98x | 2.65x | 2.52x |
| Zipf 0.99 | **3.35x, over the mark** | 2.69x | 2.39x |
| Checkpoint-style groups | 1.99x | 1.82x | 1.82x |

- The margin ends between 80% and 85% full.
- Skewed overwrites break the mark unless moved data goes to its own segments.
- The textbook cost-benefit cleaner, as I wrote it, did worse than "emptiest first" in most cases, up to 4.0x.
- **Padding every small record to 4 KB would fail:** 4.4x for 4 KB shards [derived].
- **Large shards stay in one piece.** With shards of 64 KB and up placed directly, none was split at 75-95% full. At 75%, 97% of free space was in runs of 16 MB or more.

### Refreshing hints doesn't rescue them [model]

After a full refresh, 6% are out of date once 5% of the data has been overwritten, 11% after 10% and 27% after 25%.

### Crash safety [measured in Blood's simulator]

- 350 seeds and about 8,000 power cuts inside operations or recovery lost **no confirmed record**. The saved output covers seeds 0-99. Seeds 100-349 were a separate, longer run of the same test.
- All four planned bugs were caught. Two of them were easy. "Reusing a segment while the overwrite is still in memory" was caught by only 1 seed in 25.
- The simulator also found **two real bugs in my first version**, now fixed and kept as planted bugs:
  1. The segment footer could land before the records it lists, so recovery trusted records that weren't there. Sync first.
  2. A segment that filled up exactly at a checkpoint could be cleaned and reused, and recovery then believed its old footer. Compare checkpoint numbers, not record numbers.
- **Open flaw:** in 1 seed of 350, repeated crashes used up the spare segments and the store refused to start with "disk full". Each restart abandons two part-filled segments. The test disk had only 14. **Fixed on 2026-12-23** in [spike 11](11-core-gaps.md). `store.blood` and `crash_tests.txt` here hold the fixed version and its tests.
- **Not shown:** I also forbade reusing segment numbers. Removing that rule was never caught in 275 seeds, so it is untested.

## Decision

Keep the layout, and change how reads find a shard. The spike's own rule says to redirect when a hinted read needs a second disk read, and it does.

## Rejected

- **Hints alone, or hints with an index on disk:** a wrong hint costs an extra read, and a cold index one more.
- **Padding small records to 4 KB.**

## Architecture changes

Proposals for `architecture-options.md` section 4, not made there:

1. Keep an in-memory index for shards in the log. Hints remain valid only for large shards, which never move.
2. Always separate moved data from new data.
3. Treat 80% of the log's space as full.
4. Add to "rules that must not be lost": sync records before the footer that lists them; clean only segments sealed before the last completed checkpoint; land overwrites before reusing the space of what they replaced.
5. Consider lowering the 64 KB limit to 16 KB. Such shards would be written about 1.25x instead of 2.2x, never move, and need no memory index [derived]. The price is up to 25% padding and one disk write per shard. **Not tested.**

**Memory check:** report 08's example of 160 TB on 4 machines with 128 KB objects needed 98 GB of index per machine at 40 bytes an entry. At 10.7 bytes it is about 26 GB [derived]. That is still a lot, and the reason to look at change 5.

## Not covered

- Real shard sizes on a real NVMe, reads while cleaning runs, several threads, and hard disks
- Large shards in Blood. Only the model covers them
- Real power cuts. The simulator covers power loss, and spike 06 covers disks that lie
- The drive's own write amplification, which multiplies all of these numbers
- Low load: a lone small write is padded to 4 KB. The run committed 1 MB at a time

## Reopen if

- Real workloads keep the log above 80% full, or are more skewed than Zipf 0.99.
- The 16 KB limit is adopted.
- The disk format gains anything that recovery trusts.

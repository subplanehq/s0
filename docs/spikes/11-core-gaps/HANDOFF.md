# Paused 2026-12-23: core architecture work

Work in progress. `docs/architecture.md` is not started; README and options page are not updated.

**Done**
- Shard store restart flaw (spike 05): recovery now cleans all or nothing (`squeeze` in `store.blood`). Old code: "disk full" in 1 of 252 seeds (100-351). New code: 0 of the same 252, plus 0 of 100 crash-loop seeds (at 560 objects; the loop tests were since raised to 680 objects and not rerun).
- `Voter.tla`: a note on a second disk tells a voter its log disk is old or lost a write. 7 of 7 planted bugs caught, 2 of 2 rare events reached. `lost_write` held (1,985,216 states). The other `--holds` runs were stopped.
- `Reclaim.tla`: freeing the blob of an overwritten large object. 3 of 3 planted bugs caught, 1 rare event reached. `--holds` not run.

**To do**
- Two planted tests in `store_tests.blood` currently fail to catch their bug: "freeing before the overwrite is synced" (needs more seeds than 0-24) and "trusting an unfinished recovery copy" (may be harmless).
- Rerun `run.py --holds`, rerun `run_tests.sh`, write the spike 11 record, then the design.

**Settled for the design**
- One Raft group, range-aware formats, no location hints, memory index per disk. Bodies up to 16 KB in the log.
- Blobs of at most 64 MiB, one placement group each, 128 KiB chunks. Objects from 16 KB to 1 MiB: 8 equal shards rounded up to 4 KiB.
- Each shard: 4 KiB checksums for its own data, 16 KiB checksums for all data blocks (combined from the 4 KiB ones).
- Log sync, then note sync, then answer. A doubtful voter doesn't vote until a leader has repaired it.
- Leader judges a condition only when no unapplied write to that key exists (spike 4's form; spike 3's also holds).
- Old blobs are found by a background sweep and by compaction, and deleted once no kept checkpoint names them.
- Hard disk clusters: SSD first within the same placement group and machine, so metadata doesn't change (design only).
- From the AI thread: shared leader checks per gateway, no gateway data cache at first, three priority classes covering CPU too, hedged reads, CRC checked once at the gateway, MD5 in SIMD lanes.
- Spike 2: the 224 dropped uploads came from a full test disk (coordinator's note). The CRC64NVME miss stands.

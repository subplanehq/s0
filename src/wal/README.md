# The write-ahead log

**What it is:** the Raft log on one disk, and the voter's note on a second one. Design: [architecture](../../docs/architecture.md) §7.

| File | Holds |
|---|---|
| `format.blood` | The bytes on both disks |
| `log.blood` | Every decision, without I/O: what a batch writes, and what a start makes of both disks |
| `wal.blood` | `open`, `Wal.save` and `layer LogStore.Live`. All the I/O |

## Rules

1. **Order:** log, sync, note, sync, answer. If a batch throws away entries that the note claims, the note is lowered first, exactly to the cut.
2. **The note says how far the log was synced,** besides term, vote and last entry. If a start can't reach that place, the voter is in doubt.
3. **Bytes after that place prove nothing.** No answer had left for them, so a torn write there is no reason for doubt.
4. **A start writes again whatever the note didn't cover,** in a new segment that follows the last *synced* place. After a failed sync, such entries can still be read but may not be on the disk.
5. **After a failed write or sync,** every answer is `Broken` until a restart, or `NoteBroken` if it was the note's disk. Raft passes on which disk it was, so that `Control` takes it out and replaces the voter. If no disk is at fault, because it is full or a request was wrong, the answer is `Stopped`: the voter is replaced and the disk stays in.
6. **Both disks hold the log's start,** so a new checkpoint survives the loss of either write. That includes a newer checkpoint at the same place.
7. **Dropped segments are reused.** Each record's CRC covers the one before it, so old records in a reused file don't count.
8. **Files from a newer version** are refused, not overwritten. Damage to just the version byte looks the same, so that voter doesn't start either.
9. **A failed `open` names the disk.** The error's path is always the log folder, the note folder or a file in one of them.

## What was tested

All on Blood's disk simulator, on 2026-12-23:

- **Power cuts:** 200 voters with 25 lives each, cut at random writes and syncs, starts included. Nothing confirmed was lost, and there was no false doubt.
- **Lies:** 13 kinds, such as a lost, torn or misplaced write and a sync that fails, at every position in three lives of 12 voters. Also old disks put back, and every byte of a synced log changed. The result was always right or in doubt.
- **Model** (`model_tests.blood`): three terms and three entries, searched to the end. The real code agrees with it on all 2,895 edges of a smaller one, with two terms and two entries.
- **Failures while starting:** every call of `open` on either disk failed once, except reads, which count as damage. The error always named the right disk (2026-12-24).
- **Planted mistakes:** 3 in how files are synced and 4 in the model are part of the tests. Another 12 were put into the code by hand, and 10 were caught. The two others each switch off a check that the synced place in the note also covers.

**One bug found this way:** after a failed sync, a start used to follow on from a place that was in memory only. A later power cut then put an honest voter in doubt.

## Speed

One cloud VM with 4 cores. Log and note were on the *same* virtual disk, so this shows the code's cost, not that of real disks. Time for one `save`:

| Batch | p50 | p99 | p50 in memory (tmpfs) |
|---|---|---|---|
| 1 entry of 200 B | 0.13 ms | 0.9 ms | 5 µs |
| 1 entry of 4 KB | 0.16 ms | 1.7 ms | 9 µs |
| 64 entries of 4 KB | 0.9 ms | 3.3 ms | 0.15 ms |
| 64 entries of 16 KB | 2.0 ms | 4.5 ms | 0.8 ms |

On that disk, writing 4 KB and syncing took 0.06 ms in place and 0.12 to 0.2 ms when the file grew.

## Not covered

- Real disks and real power cuts.
- A machine with one disk: a lie can go unnoticed. The same holds for a machine whose two disks are both restored from a backup.
- Two processes on one log. The server has to prevent that.

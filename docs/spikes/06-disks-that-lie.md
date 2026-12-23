# Spike 06: disks that lie

**Date:** 2026-12-23
**Question:** Are bit rot, lost writes, misplaced writes, wrong parity and ext4's behavior after a failed sync all caught?

**Answer:** Yes, with three rules the options page doesn't have. Without the first one, a single lost log write plus one lost machine silently drops a confirmed object.

## Setup

- **Hardware:** cloud VM, 4 virtual cores (Xeon 2.3 GHz), 15 GB memory, one virtual disk.
- **Versions:** Blood 0.0.19 (`#5e13f0cd`), Linux 6.18.44, e2fsprogs 1.47.0.
- **Under test:** a disposable store in Blood, [`06-disks-that-lie/`](06-disks-that-lie/). It has 8+4 shards on 6 disks, three log copies, and 8 requests that reuse every shard place.
- **Simulator:** a new layer, `lying_fs.blood`, over Blood's `std.sim` disk. It tells one lie per run, and every position is tried, so there are no random seeds.
- **Real file systems:** the same store on ext4, on a loop device backed by a small FUSE program in C that refuses, drops or shifts writes. This replaces device-mapper, which this kernel lacks. The C program is test equipment, not part of s0.
- **Pass marks:** committed [before the first run](06-disks-that-lie/PLAN.md). The owner has not approved them.

```sh
cd docs/spikes/06-disks-that-lie
blood test --release   # 19 tests, 20 s
./run.sh               # simulator, about 3 min
sudo ext4/run.sh       # real file systems, 17 s; needs libfuse3-dev and xfsprogs
```

## Result (measured)

| # | Pass mark | Result |
|---|---|---|
| 1 | No silent damage | **Pass.** 0 in 80,520 planted faults, 65,786 + 1,238 of which hit bytes still in use |
| 2 | Every fault is reported | **Pass.** All of those were reported. The rest hit unused or later overwritten bytes, or changed nothing |
| 3 | One fault alone never costs an object | **Pass.** Every object stayed readable and was repaired |
| 4 | One fault plus 2 lost disks or 1 lost log copy is never silent | **Pass.** 0 silent in 89,784 cases. Some objects were lost, always visibly. For bit rot, 1 position in 61 was tried with losses |
| 5 | Removing any one defence shows silent damage | **Miss: 5 of 7.** See below |
| 6 | Real ext4: never confirm what isn't on the device | **Pass.** With the device refusing data during each of the 8 requests in turn, the store refused every time. The version that retries the sync confirmed every time. An object was then lost in 4 of the 8 runs, once silently. In the other 4, later requests had rewritten the same places |

The same store on real ext4 with lost or shifted 4 KB blocks: 264 lies, 129 still mattered at the end, all 129 were reported, and none was silent.

### Mark 5: which defences matter alone

| Removed | Silent damage? |
|---|---|
| All payload checksums | Yes |
| Block checksums of all data in every shard (B11) | Yes, from wrong parity |
| Link from those to the client's checksum | Yes, from data that went wrong in memory before any checksum |
| "Corrupt means unknown" (B9) | Yes, with one log copy lost |
| Note of how far each log copy got | Yes, with one log copy lost |
| **Blob ID and shard number** | **No.** The block checksums already catch a wrong shard. With both removed, yes |
| **Never reuse a disk after a failed sync** | **Not in the simulator,** because one disk fails and the other eleven shards or two logs cover it. On real ext4, where everything shares one device, yes |

Keep both. The first saves needless reconstruction and names the fault. The second is the only protection on a one-disk machine.

### After a failed sync

| File system | 1st sync | 2nd sync | Reading back at once | After mounting again |
|---|---|---|---|---|
| ext4, overwrite | error | **ok** | new bytes | **old bytes** |
| ext4, new space | error | **ok** | new bytes | **zeros** |
| ext4 `data_err=abort`, overwrite | error | **ok** | new bytes | **old bytes** |
| ext4 `data_err=abort`, new space | error | **ok** | new bytes | file too short |
| ext4 `data=journal`, overwrite | read-only | read-only | new bytes | old bytes |
| XFS, overwrite | error | **ok** | new bytes | **old bytes** |
| XFS, new space | error | **ok** | new bytes | file too short |

- The error is reported **once**. Reading back doesn't help, because memory still shows the new bytes.
- Blood's own `drop_dirty_on_sync_eio` fault drops the bytes at once. That is kinder than the real kernel, so a store that checks by reading back would pass there and fail here. Use `SyncForgets` in `lying_fs.blood`.

## Findings

1. **A lost final log write is invisible to the disk it happened on.** The log looks one entry shorter, which is also what a slow copy looks like. With one copy behind and the good one lost, the two left agree the entry never existed. Without the note, 26 object reads were silently wrong this way: 4 lost writes, 2 misplaced, 4 misdirected reads and 16 old disks returned. The rule "corrupt means unknown" can't help, because nothing is corrupt.
2. **Wrong parity uses up the safety margin unseen.** A plain checksum pass misses it (16 of 16). The object then survived losing two disks only when one of them held the bad shard: 160 of 240 cases lost it, visibly. Recomputing the parity before confirming caught 28 of 28.
3. **Block checksums can be tied to the client's checksum for free.** CRCs of the blocks combine into the CRC of the whole object, so no byte is read twice. Tested with CRC32C. CRC64NVME has the same property *(derived)*.

## Decision

Add these to the rules in the options page, section 4 (proposed, needs the owner's approval):

1. Each log copy keeps a **synced-up-to note on a different disk**, synced before it acknowledges. An entry below the note that can't be read is unknown, never absent.
2. Every shard carries the **checksums of all data blocks**. They must combine into the client's checksum before the write is confirmed, and reconstructed blocks are checked against them.
3. **Check parity before confirming**, and have scrubbing recompute it. A per-shard checksum pass is not a scrub.
4. After a failed sync, the disk is out until it is rewritten. Never retry the sync, and never trust a read-back.

**Rejected**
- *ext4 `data_err=abort`:* the second sync still succeeded.
- *ext4 `data=journal`:* it fails safely, but the whole file system turns read-only and data is written twice.
- *Parity checks only while scrubbing:* the object is unprotected until the scrub reaches it.

**Architecture changes:** the log format needs the note, and the shard header needs the eight block checksums (32 bytes at 8+4 with CRC32C).

## Limits

- After the first run I changed how the test counts, not the store or the pass marks. A failed sync the store acted on while running now counts as reported (24 of 90 had not), and a misdirected read counts as a fault only if it returned different bytes.
- The note costs one more sync per log copy. Its effect on 4 KB PUT speed is **not measured**. Writing it alongside the log entry needs its own rule for power cuts. Spikes 1 and 3 should cover both.
- A machine with **one disk** can't catch a drive that loses its last writes together with the note, or is restored to an older state. Only another machine can.
- One lie at a time. Two lies together, such as a lost log write and its lost note, were not tried.
- The log is three copies and a counting rule, not Raft. Votes and terms were not tested, and a lost vote is the same kind of fault as finding 1.
- Objects had one stripe. With several, the link to the client's checksum needs every stripe's checksums, or a per-stripe one in metadata.
- No real power cuts and no real failing drive. That is spike 10.

**Reopen if:** the log format, shard header or coding layout changes, or s0 moves to direct I/O or another file system.

Raw results: [simulated](06-disks-that-lie/results/simulated.txt), [real file systems](06-disks-that-lie/results/real-fs.txt).

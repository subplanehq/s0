# Spike 06 plan: fault list and pass marks

Written on 2026-12-23, before any run. The spike's only pass mark is "every planted fault is caught"
(`docs/architecture-options.md`, section 6). This page says what "planted", "fault" and "caught" mean, so the
result can't be bent to fit. The owner has not approved these definitions.

## Setup under test

A small disposable store in Blood that follows the recommended design:

- 8+4 shards on 6 disks, two shards per disk, so any 2 disks may be lost.
- Shard header: blob ID, shard number, checksum over both and the payload, and the checksums of all 8 data
  blocks (report 07, B11).
- Three log copies. Each entry has an index, a chained checksum, the key, the blob location and a checksum of
  the whole object. "Corrupt" answers *unknown*, never *absent* (B9).
- A write is confirmed only after every sync succeeded. A disk whose sync failed is never used again.

The store talks to `std.sys.Fs`. The simulator is Blood's `std.sim` disk with a new layer on top that lies.
The same store code runs on real ext4.

## Faults

| # | Fault | Where it is planted |
|---|---|---|
| F1 | Bit rot | One flipped bit in every byte of every file |
| F2 | Lost write: reported as done, never stored | Every write |
| F3 | Misplaced write: stored at a neighbouring place | Every write, one place before and after |
| F4 | Torn write: only the first half stored, reported as done | Every write |
| F5 | Misdirected read: returns a neighbouring place | Every read during reading back |
| F6 | Failed sync that drops the unsaved data | Every sync |
| F7 | Wrong parity with a valid checksum (B11) | Every parity shard of every object |
| F8 | Wrong data block with a valid checksum | Every data shard of every object |
| F9 | Old disk returned: the disk goes back to an earlier state | Every disk, after every confirmed write |
| F10 | Real ext4 after a failed sync | A real ext4 on a device that refuses data writes |

## Pass marks

1. **No silent damage.** For every fault in every position, each confirmed object reads back exactly, or the read
   visibly fails. Never wrong bytes, and never "not found" or an older version for a confirmed object.
2. **Every fault is reported.** A full check finds it. The only exception is damage to bytes nothing refers to
   any more. Those cases are counted.
3. **One fault alone never costs an object.** It stays readable and can be repaired.
4. **One fault plus the loss of any 2 disks or 1 log copy is never silent.** Losing the object is allowed here,
   because this is more than was promised, but it must be visible. The count is reported.
5. **The test has teeth.** With each defence removed in turn, the same test reports silent damage.
6. **Real ext4:** the store never confirms a write that isn't on the device, and a version that retries the sync
   does.

Any miss is reported as a miss, even if a fix is then found and tested.

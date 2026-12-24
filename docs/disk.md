# The disk store

What `src/disk` keeps on one data disk, and why nothing confirmed gets lost. The code is the reference for exact bytes: `format.blood`.

## Files

| File | Holds |
|---|---|
| `super` | Which disk this is, its secret key, the newest map version. Two slots, written in turn |
| `log` | Segments of 4 MiB, or 32 MiB on disks from 16 GiB. Small shards, and the record of every large one |
| `large` | The data of shards of 64 KB and up, one piece each |
| `pair` | Only with an SSD in front of a hard disk: which two belong together |

The index is in memory only: about 14 to 15 bytes for each shard, and one disk read for a small one. A start builds it from the lists at the end of the segments.

## Rules

1. **Nothing is confirmed before a sync.** Data of large shards is synced before their records are written, and the records before the list that names them.
2. **There is no saved index.** So it can't disagree with the log. This replaces rules 2 and 5 of `architecture.md` section 7, which protect a saved index.
3. **Of two copies of a shard, the later put wins,** then the one that was moved later.
4. **A free names exact places.** It is written as a note, also for older copies that may still be on the disk. A note is dropped only when the segment it speaks of was reused.
5. **One segment is cleaned at a time:** copy, sync, tell the index, mark the segment free, sync.
6. **What a restart finds without a list is written again and synced** before anyone sees it, because after a failed sync the kernel may show bytes that never reached the disk.
7. **A segment that can't be read for sure is never reused.** It stays out until the disk is replaced.
8. **After a failed write or sync the disk is out.** It still reads.

Each record, list and segment head carries a checksum and a mark made from the disk's key and the segment's place. Bytes that landed elsewhere, or come from another disk, don't pass.

## Space

- A disk refuses new shards above 80% full. Frees always work: the last free segments are kept for them and for the cleaner.
- Small shards replaced at random on a 75% full disk cost 2.4 to 2.9 bytes written for each new one, all included.
- When a disk is nearly full, free space in the middle of `log` or `large` goes back to the file system (`fallocate`, Linux only), so the other file can grow. The files keep their length, so ask `disk.taken_by` what they take.
- Long shards come in pieces of 128 to 256 KiB, and those are written to `large` with direct I/O. Shards that come whole, and the log, go through the page cache and are synced at once.

## An SSD in front of a hard disk

`disk.open_pair(dir, fast, size, id)` makes one data disk of a hard disk directory and up to `size` bytes in an SSD directory. Both are whole stores of the kind above.

- Shards up to 2 MiB land on the SSD, larger ones go straight to the hard disk. That is an object of about 8 MB. If the SSD part is full, everything goes to the hard disk.
- When the SSD part is 40% full, half of what it may hold, the oldest shards move on in idle moments: stored on the hard disk, synced, then freed on the SSD.
- After a power cut a shard may be on both. The copies are the same, so either will do. A free always goes to both parts.
- The two open only together. An SSD can be put in front of a disk that has data. **There is no way yet to take it away again:** replace the whole disk instead. If the SSD fails, every hard disk behind it is out, so they count as one machine's loss.

The server has no setting for it yet.

## Evidence

| What | Result |
|---|---|
| Random power cuts, also during starts, cleaning and giving space back | 60 disks, 25 lives each: nothing lost, nothing back |
| The same with an SSD in front | 24 disks, 25 lives each: the same |
| 13 kinds of lying disks, 30 disks each, some lies at every position | Never wrong bytes. Failed syncs and wrong reads lose nothing. One bad write cost at most 9 shards |
| Model of what a start finds, 2.2 million states | Holds. The real disk was compared with it on about 6,100 steps |
| 34 mistakes planted in the code | 33 caught. The last one, in how two lists are joined, changes nothing because another rule covers it |

Not tested: real NVMe drives and hard disks, real power cuts, disks above 256 MB with real data, and how fast shards move on.

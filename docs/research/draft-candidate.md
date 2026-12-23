# Candidate architecture "Tablets over blobs" (draft for red team)

Synthesized by the lead from the six reports in `docs/research/0*.md`. The combination in section 3 (small objects as LSM values) is new: no single researcher proposed or checked it. Nothing here has been prototyped.

## 1. Layers
1. **Control**: one Raft group (1/3/5/7 voters). State in RAM: members, boot epochs, versioned placement-group (PG) map, and per key range `{owner, epoch, manifest pointer, log segments}`. The only consensus in the system.
2. **Blob plane**: immutable blobs, IDs `session.sequence`, never reused. Each blob is erasure coded alone (its parity covers only itself), so every shard is self-contained. Metadata stores `(PG, blob ID)`, never an offset. Each disk has an append-only shard store with a local `blob ID -> offset` index and compacts locally, as ShardStore does. Every shard checksum binds blob ID, shard number and block number. Ops: put, get, seal epoch, inventory, delete.
3. **Tablets**: each key range has one owner machine. The owner appends to a shared per-machine quorum log: written to Qw = m+2 machines, confirmed after Qa = m+1 synced it (3/2, 4/3, 5/4). Memtables flush to sorted tables stored as blobs in the blob plane on SSD. Failover: control picks a new owner, which fences 2 log replicas, recovers the tail, seals the segment through control, replays.
4. **Gateway**: stateless, separate process from storage+tablets, same binary.

## 2. Large objects (about 32 KB and up on NVMe, limit set by a spike)
1. Gateway streams body, codes it, sends shards into a blob. No reservation.
2. Shards synced on all required machines.
3. One commit to the range owner: key -> blob ID, with conditions checked at apply time and a request nonce.
4. Orphan cleanup: a dead gateway session is fenced in the key's range log, THEN the range is checked for a reference, THEN the blob is deleted. Clocks only decide when to try.
On HDD clusters objects under about 8 MiB land on SSD first.

## 3. Small objects (below the limit)
- The body travels inside the owner-log record: one commit, one sync, no orphan, no separate SSD log.
- At memtable flush the owner writes values into **pack** blobs and keys into table blobs (key-value separation, like WiscKey/BlobDB), and publishes both with one manifest update.
- Pack garbage collection is part of the owner's own LSM compaction: read live values, write a new pack, swap in one manifest update. No per-object conditional commits, no cluster-level compaction race.
- Range split/merge copies manifests, and tables/packs are shared by reference until rewritten.

## 4. Protection
One Reed-Solomon 8+4 kernel. Shortened codes from the same kernel when fewer machines are healthy: 4+4, 2+4, 1+3. Shards go to distinct disks with a cap per machine.

| Machines | Promise (m) | Data code | Log Qw/Qa | Control voters |
|---|---|---|---|---|
| 1 | disks only | 8+4 or 4+4 across disks | disks | 1 |
| 3 | 1 | 4+4 | 3/2 | 3 |
| 4-5 | 1 | 4+4 default, 8+4 capacity option | 3/2 | 3 |
| 6-11 | 2 | 8+4 | 4/3 | 5 |
| 12+ | 3 | 8+4, confirm at 11 of 12 | 5/4 | 7 |

Enumeration (`docs/research/models/durability/degraded.py`) shows a shortened code always exists that keeps the promise until most machines are gone, so a write is confirmed at full tolerance or refused. No "degraded" writes.
Placement change: raise epoch, seal old epoch on members, take inventory including uncommitted shards, then repair. A writer that sees a new epoch re-confirms every shard.

## 5. Reads
Owner returns the location at once; the gateway starts the data read while the owner confirms it is still owner with Qa replies (batched per machine pair). First byte is released only after confirmation. No leases. Hedged reads: any 8 of 9. Small hot objects are served from the owner's memtable/cache.

## 6. Runtime
Reactor per core for sockets; one group-commit writer and a bounded reader pool per disk; prewritten reused log files; buffered IO first behind a block-IO service; O_DIRECT for scrub and post-fsync-failure recovery. CPU steps of at most 256 KiB. All roles written as pure state machines `(state, event) -> (state, effects)` so a whole cluster runs in one simulated process.

## 7. Claimed numbers (derived, not measured)
- Small PUT: 2 round trips, 1 sync. Large PUT: 3 round trips, 2 serial syncs.
- GET: 2 round trips with overlap. HEAD/LIST: 2.
- Idle ranges cost nothing; one heartbeat per machine.
- Small-object bytes written at 12+: 5 (log) + 1.5 (pack) = 6.5x user bytes, before pack GC.
- Failover of an owner: 3-5 s (estimate).

## 8. Known runners-up
- **Multi-Raft** per range (README, hardened: 4-10 GB ranges, machine-level heartbeats) in place of the sealed log.
- **MinIO/RustFS-style**: no metadata service, metadata beside shards, locks.
- **Coded rows** across small objects at the gateway (report 02, option B) in place of bodies in the owner log.
- **Thread per core** with io_uring for files, for all-flash.

## 9. Proposed spike order
S0 deterministic three-node pure-state-machine skeleton. S1 commit/cleanup/dedup/split model (extend existing). S2 seal protocol model with replica replacement, trim, range move. S3 hung disk and crash isolation. S4 small synced PUT against RustFS strict and SeaweedFS on one NVMe. S5 kernels: 8+4, CRC64NVME, CRC32, MD5. S6 placement solver at 1, 3, 4, 6, 12. S7 upload path 5 GiB. S8 disk-fault simulator. S9 S3 compatibility list. S10 total metadata loss drill. S11 listing after mass delete. Later, needing hardware: slow disk in the log quorum, repair vs client latency, HDD cut-off, real power cuts. Drop: 1B-key multi-Raft load unless S2 fails; mmap; eleven nines mark.

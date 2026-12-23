# 01: Runtime and IO architecture

Lens: runtime. Date: 2026-12-23. Blood 0.0.19; source paths are inside the Blood checkout (commit b834134).
Machine: i5-10500T (6 cores, 12 threads, AVX2, no SHA instructions), one 256 GB consumer NVMe (BC711, 85% full), ext4, Linux 7.0.
Labels: **[measured: X]** I ran `bench/X`, raw output in `bench/results/`. **[source]** opened. **[derived]** arithmetic. **[judgment]** opinion.

## 1. Verdict

1. Blood can move the bytes. Socket and `sendfile` speed match C, and random reads reach 91–98% of C. No kernel package is needed to start.
2. **"Start with a thread pool" is unsafe as written.** About 250 blocked calls freeze the whole process, and one trap ends it.
3. Use socket reactors per core, small bounded pools per disk, one group-commit writer per log, and two processes from one binary.
4. Hashing sets the speed limit: about 0.24 GB/s per core with every step on, against 1.9 GB/s with CRC64NVME and 8+3 coding only.

## 2. Flaws found

| # | Flaw and failing scenario | Severity | Fix |
|---|---|---|---|
| F1 | **Blocked calls exhaust the process.** The pool stops at `max(256, 16 × CPUs)` threads (`std/rt/sync.blood:1405`). With 240 tasks stuck in a system call, another task still ran. With 300, it never ran [measured: stall]. A disk that hangs with 300 reads queued also stops Raft, the healthy disks and health checks. So do 300 slow clients, if each has a blocking task | Fatal if built that way | Reactors for sockets. A hard limit on calls in flight per disk, so one disk can't use up the pool |
| F2 | **One trap ends the process.** An out-of-range index in one task exited with code 101, although the caller joined that task for its result [measured: trap]. A request that triggers a parser bug kills gateway, storage and Raft on that machine. The client retries on the next machine | Serious | Run the gateway as its own process. Limit internal retries |
| F3 | **A 5 GB upload can't pass through `pkg/http`.** Its streaming body refuses lengths above 4,294,967,295 with 413 (`pkg/http/h1/conn.blood:1140`). 4 GiB was refused, one byte less was accepted [measured: upsrv]. S3 allows 5 GiB per part [source: A3] | Serious, blocks spike 1 | Parse the head with `pkg/http`, frame the body ourselves, and report it upstream |
| F4 | **Spike 1's 70% mark depends on the steps chosen.** With CRC64NVME and 8+3 coding, one connection gets 35% of C (1.6 against 4.5 GB/s) [measured: run3]. Add SHA-256 and MD5 and the expected ratio is 87%, because slow hashes hide the gap [derived, section 2.2] | Serious | Set a mark per step and per combination |
| F5 | **One sync per write doesn't scale.** 64 writers with their own syncs: 2,629 durable 4 KB writes/s, p99 45 ms. With one leader syncing for all: 13,310/s, p99 8 ms [measured: run_disk] | Serious | Make group commit part of the design for data logs and Raft logs |
| F6 | **Two syncs in a row use up the latency target.** Data must be durable before metadata commits. At 64 writers one sync has p50 4.6 ms and p99 8.1 ms here, before any network. Spike 4 wants commit p99 under 10 ms | Serious on consumer SSDs | Put small bodies in the metadata log record. State the drive class in the pass mark |
| F7 | **Plain HTTP endpoints cost a SHA-256.** botocore signs the body hash unless the endpoint is HTTPS and a checksum is set [source: B1]. A TLS proxy keeps the client on HTTPS. A user on `http://` drops to about 0.43 GB/s per stream | Serious | Recommend HTTPS endpoints and document the cost |
| F8 | **No streaming MD5.** `std.crypto.md5` takes the whole input at once (`std/crypto/md5.blood:126`) | Minor | Write an incremental version |
| F9 | **The checksum list is out of date.** S3 now also accepts SHA-512, MD5, XXHASH64, XXHASH3 and XXHASH128 [source: A2] | Minor | Update the scope |

### 2.1 Corrections to README section 7

| README says | Finding |
|---|---|
| The HTTP server hands over the whole body in memory | True for the handler API. The lower-level `Conn` can stream: `begin_body_stream` and `take_body_chunk` (`h1/conn.blood:1122, 1190`), up to 4 GiB. No server code in the package calls them, only tests |
| `io_uring` covers sockets, not files | Correct (`std/sys/uring.blood:74-85`) |
| No `O_DIRECT` support | Overstated. `std.os.open` passes raw flags (`std/sys/fs/os.blood:149`). Direct 4 KB reads worked from plain Blood with no bad data [measured: run3]. The only aligned allocator found returns raw addresses (`std/arena.blood:476`) |
| No CRC64NVME, erasure coding or Raft | Correct |
| `std.sim` covers power loss, torn sectors and failed syncs | Correct. `SimFs` has no slow or hung disk, and `SimNet` refuses `SO_REUSEPORT` (`std/sim/net.blood:835`) |

Not in the README, but useful: `SO_REUSEPORT` server shards (`pkg/http/app/routes.blood:1758`), kernel TLS (`std/os/ktls.blood`), preallocation and `posix_fadvise`. Missing: core pinning and `RWF_DSYNC`. `parallel_for` runs at most 64 tasks at once (`std/tasks.blood:2183`).

### 2.2 Speed of each step, one core

256 MiB of input, larger than cache [measured: run_cpu, run2]. MB/s, middle of the runs.

| Step | C or OpenSSL | Blood default | Blood `BLOOD_CPU=native` |
|---|---|---|---|
| 8+3 coding | 7,800 | 6,700 | 6,300 |
| 4+2 coding | 13,500 | 11,500 | 11,000 |
| CRC64NVME | 16,500 | 1,820 | 2,650 |
| CRC32C | 8,900 | 3,250 | 3,250 |
| SHA-256 | 462 | 433 | 427 |
| MD5 | 755 | 748 | 735 |
| MD5, 8 streams in AVX2 lanes, total | not run | 3,500 | 3,500 |
| SHA-256, 8 streams in lanes, total | not run | 1,400 | 1,390 |
| AES-256-GCM | 4,220 | 2,900 | not run |

- **All steps on one core:** 1 / (1/427 + 1/735 + 1/2650 + 1/6300) = 236 MB/s for Blood and 272 for C, so 87% [derived].
- **CRC64NVME and coding only:** 1,866 against 5,300 MB/s, so 35% [derived]. The server test gave the same ratio.
- **CRC64NVME is the cheapest win.** Blood's `clmul` returns only the low 64 bits (`std/bits.blood:260`). A 128-bit version, like the one Blood already has for CRC32, could approach C.
- Bounds checks don't stop SIMD code from reaching 80–86% of C.

### 2.3 Ways around MD5 and SHA-256

One stream can't be split across cores for either hash, so one upload is limited to about 0.43 GB/s with SHA-256 and 0.75 GB/s with MD5.

| Option | Effect | Limit |
|---|---|---|
| HTTPS endpoint, unsigned body with a checksum trailer | Removes SHA-256 | Plain HTTP clients still sign |
| Hash several uploads together in SIMD lanes | MD5 4.7×, SHA-256 3.2× per core. My lanes match the standard digests [measured: cpub tests] | Each stream runs at 437 MB/s for MD5, slower than alone. Helps only with 2 or more uploads on a core |
| Multipart | Parts hash in parallel | The client decides |
| ETag that isn't MD5 | Removes MD5 | AWS does this for SSE-KMS and SSE-C. For plaintext or SSE-S3 single PUTs its ETag is the MD5 [source: A1] |

**Recommendation:** compute MD5 by default for plaintext and SSE-S3 single PUTs, always when `Content-MD5` is sent, and never for SSE-KMS or SSE-C ETags. A per-bucket opt-out is for spike 6 to test. SDKs now send CRC32 or CRC64NVME by default [source: A4], so make those two fast.

## 3. Architecture options

| | A. Shared pool, one blocking task per connection | B. Socket reactors, bounded disk pools | C. Thread per core, nothing shared |
|---|---|---|---|
| Mechanism | A task reads the socket, hashes, codes and writes | One reactor per core owns connections. Work goes to per-disk queues. Completions wake the reactor | Each core owns sockets, disk ring, key ranges and memory |
| Buys | Simplest. 98% of C receiving on one connection [measured: run2] | Thousands of connections. A hung disk stays contained | `io_uring` saves about 1.9 µs CPU per read, or 0.6 core at 300,000 IOPS |
| Costs | Stops near 250 blocked calls (F1) | A state machine for uploads, and handoffs between threads (not measured) | Pinning, plus a new ring for sockets and files. Hot keys overload one core |
| Fails when | Slow clients or a hung disk | CPU work is done in large steps on the reactor | One slow step stalls every connection on that core |
| Fits Blood today | Yes | Mostly. `Poll`, `Waker` and shards exist, but upload streaming is ours to write | Poorly. Simulation can't share a port |

**The best case for C.** It removes locks and thread switches, and it is the likely winner above roughly 1 million IOPS or 100 Gb/s per machine [judgment]. Hashing is what limits s0 before that. One MiB with every step takes 4.4 ms [derived], and on a strict per-core design that delays everything else on the core.

**One process or two?** A local hop costs about 0.2 core-seconds per GB: 0.08 to receive [measured: run2] and about 0.12 to send [judgment]. Hashing and coding cost 0.5 to 4.2. On 12 machines most shards leave the machine anyway, so the extra cost is small. On one machine it is the full amount. In return, a crash in request parsing can't take down storage or Raft.

**Buffered or direct?**

| | Buffered | Direct |
|---|---|---|
| CPU to write, 4 threads | 0.36 s/GB | 0.05 s/GB |
| 4 KB commit p50, prewritten file | 1.9 ms | 1.7 ms |
| 4 KB random reads from disk, 128 deep | not run | 312,000 IOPS with threads, 313,500 with `io_uring` |
| 4 KB reads already in memory | 2.5 million IOPS in C, 1.1–2.4 million in Blood on a busy machine | none, needs our own cache |

The table shows the C reference [measured: run_disk].

- Writing the log file in advance halves commit time: 3.5 to 3.9 ms becomes 1.7 to 1.9 ms. Reserving space with `fallocate` alone doesn't help [measured: run_disk].
- A linked `io_uring` write and sync was no faster than `std.sys.Fs`: p50 1.95–2.03 against 1.77–1.84 ms [measured: run2].

**Kernel package.** I built one in about 150 lines: file `io_uring`, `O_DIRECT`, aligned buffers, and a linked write and sync. The code calling it sits behind a small service. The same caller passed 64 simulated power-loss seeds on `SimFs` [measured: kio tests]. The ring code itself is not simulated, so it needs real-disk tests. User packages can't get `std.Unsafe`, so raw memory goes through `memcpy` calls.

## 4. Recommendation

1. **Two processes, one binary:** a gateway, and storage with metadata. They talk through the same protocol as remote machines, so there is one path to test.
2. **Reactor shards** for client sockets, one per core. In simulation, run a single shard, because `SimNet` can't share a port. Do CPU work in steps of 256 KiB or less, about 1.1 ms at worst [derived].
3. **Per disk:** one writer that commits for everyone waiting, and a fixed number of reader threads. When the queue is full, refuse or try another copy. Keep the total across all disks well below the thread limit.
4. **Fixed memory per upload:** two stripe buffers. Stop reading the socket when both are full.
5. **Prewritten, reused log files.**
6. **Buffered reads and writes first,** behind a small block-IO service. Add direct writes for bulk segments when spike 3 shows page cache cost or stalls. Add `io_uring` for files last.
7. **Build with `BLOOD_CPU=native` or ask upstream for a 128-bit `clmul`.** A native build may not run on older CPUs.

**Rejected:** option A because of F1 and F2. Option C for now, because its gain is under one core on this machine and it needs the most missing pieces. Memory-mapped reads, because a disk error arrives as a signal rather than an error value [judgment].

**Reopen this if** handoffs cost more than 10% of CPU, or a target machine needs over 1 million IOPS.

## 5. Spikes

| Spike | Question and smallest experiment | Pass mark | What it changes |
|---|---|---|---|
| **1a. Kernels** (split from 1) | Can CRC64NVME reach C? Write a 128-bit folding version | 70% of C for each step | Whether an upstream change is a blocker |
| **1b. Upload path** (split from 1) | Reactor plus own body framing, 5 GiB PUT, 2,000 slow clients | 70% of C for CRC64NVME with coding, memory flat | B or C |
| **1c. Hung disk** (new, first) | 2 disks, one that never answers, using a device-mapper test disk | Other disk and heartbeats within 20% of normal p99 | Pool limits, one process or two |
| **1d. Crash isolation** (new) | Trap the gateway under load | No failed storage or Raft request, gateway back within 1 s | One process or two |
| **3** (change) | Add buffered against direct writes, with reads running | Choose direct if read p99 improves by 25% or CPU by 10% | Whether to add the kernel package |
| **4** (change) | State the drive class, and measure data and metadata syncs together | Owner sets it per drive class | Small bodies in the log |

- Run 1c and 1a before 1b. Both take little code.
- Drop memory mapping from spike 3. Keep the 8-hour run, but after 1b passes.
- 1c needs root for the test disk. All others run on this machine, but spike 4 needs a data-center SSD.

## 6. Challenges to fixed decisions

- **Decision 1 (pure Blood) holds.** Nothing here needs C. The largest gap, CRC64NVME, has a Blood fix.
- **Decision 6 (always synced) holds,** but s0 should publish latency per drive class.
- **"One binary" should not mean one process.** The README doesn't say which it means.

## 7. Sources and limits

**Opened:**
- A1: [S3 Object and ETag](https://docs.aws.amazon.com/AmazonS3/latest/API/API_Object.html)
- A2: [S3 upload checksums](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html)
- A3: [S3 multipart limits](https://docs.aws.amazon.com/AmazonS3/latest/userguide/qfacts.html)
- A4: [SDK default checksums](https://docs.aws.amazon.com/sdkref/latest/guide/feature-dataintegrity.html)
- B1: botocore `develop`, `auth.py:507-546` and `httpchecksum.py:386-394`
- [minio/md5-simd](https://github.com/minio/md5-simd), which reports a similar gain for AVX2 lanes

**Could not open:** the AWS page on SigV4 streaming returned only a title.

**How to repeat:** `bench/build.sh`, then `bench/run_*.sh`, `run2.sh` and `run3.sh`. They expect a 2 GiB file in `~/.cache/s0-bench/g` and a 256 MiB file at `/dev/shm/s0f`. Timed runs used the exclusive CPU lock shared with other work on this machine, but the machine was not otherwise guaranteed idle. About 20 GB was written, and the test data is deleted.

**Treat with care:**
- **Large sequential disk speed is not usable.** The drive swung between 84 and 1,597 MB/s with its internal cache state. Only the CPU cost per GB is meaningful.
- With 16 connections the load generator competes for the same cores, so those rows say little about scaling.
- The first C server result for CRC and coding was wrong, because the compiler removed the coding step. Rows in `run2.txt` are marked invalid, and `run3.txt` replaces them.
- F1 used silent sockets in place of a hung disk. Both block in a system call, but the disk case is untested.

**Skipped:** the full upload path with hashes and disk together, 2,000 connections, slow clients, the 8-hour run, pinning, registered buffers, kernel TLS speed, hard disks, SHA hardware, thread handoff cost, and any real multi-machine test.

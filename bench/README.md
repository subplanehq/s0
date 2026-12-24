# s0 speed against its rivals

**Measured 2026-12-24.** `run.sh` runs the loads of spikes [1](../docs/spikes/01-small-objects.md), [2](../docs/spikes/02-uploads.md) and [A1](../docs/spikes/A1-ai-workloads.md) against s0, RustFS and SeaweedFS on one machine. `report.py` sets the results against the targets of [the architecture](../docs/architecture.md#11-what-the-numbers-say-so-far) and [the AI page](../docs/ai-performance.md#proposed-targets). med hasn't approved those targets yet.

## Answer

- **Small objects: s0 is far ahead.** About 5.8 times RustFS on synced 4 KB PUTs and 8 times on GETs, best setting of each.
- **Large objects: s0 is ahead on many requests at once, and behind on some reads.** It saves a checkpoint 14% faster than RustFS and loads a model 13% faster, both close to the noise of this machine. RustFS reads whole 128 MiB objects 46% faster.
- **Slow clients:** with 2,000 slow uploads open, small reads keep a p99 of 2 ms. RustFS takes 3.4 s and SeaweedFS 7.3 s.
- **9 of the 13 targets pass** after a second pass on the misses, see [below](#the-second-pass-on-the-misses). Still missed are PUT p99 at 64 and 256 connections, CPU per byte for large reads, and reads during a checkpoint.
- **After a crash s0 is slower to start than RustFS:** 1.6 s against 0.2 s, after about 300,000 small writes.

"s0 before" is the first full run on the same day (commit `237044b`). "s0" is commit `ca10123`, after the fixes that this run led to: MD5 of several uploads at once, fewer copies, four readers for each disk, small requests before uploads, metadata in tables, and direct writes.

## Results

### Against the targets

| Target | Mark | s0 | | s0 before | RustFS strict | SeaweedFS synced |
|---|---|---|---|---|---|---|
| 4 KB PUT/s per core, synced | ≥ 3,000 | 9,300 | pass | 10,466 | 1,603 | 1,480 |
| 4 KB GET/s per core | ≥ 10,000 | 37,583 | pass | 39,120 | 4,606 | 3,820 |
| 4 KB PUT p99, 16 connections, ms | ≤ 8 | 3.52 | pass | 2.13 | 11.4 | 14.8 |
| 4 KB PUT p99, 64 connections, ms | ≤ 8 | 8.65 | **MISS** | 14.4 | 32.8 | 47.6 |
| 4 KB PUT p99, 256 connections, ms | ≤ 8 | 39.4 | **MISS** | 23.5 | 112 | 143 |
| Uploads of 64 MiB against the C server, 1 at once | ≥ 0.7 | 0.92 | pass | 0.77 | 0.95 | 0.31 |
| Uploads of 64 MiB against the C server, 16 at once | ≥ 0.7 | 1.01 | pass | 0.52 | 0.91 | 0.41 |
| Large reads, GB per CPU-second | ≥ 1.5 | 1.10 | **MISS** | 0.88 | 1.08 | 0.88 |
| Large uploads, 8 parts at once, GB per CPU-second | ≥ 0.5 | 0.47 | **MISS** | 0.31 | 0.33 | 0.15 |
| Read p99 during a checkpoint, times its value alone | ≤ 3 | 7.65 | **MISS** | 103 | 87.9 | 1,709 |
| Checkpoint speed with reads going on, against without | ≥ 0.7 | 0.94 | pass | 0.91 | 0.80 | 0.94 |
| Bytes read from disk per byte asked for, 6 to 49 KB ranges | ≤ 1.2 | 1.18 | pass | 1.22 | 4.68 | 4.70 |
| List 20,000 keys, s | ≤ 0.5 | 0.16 | pass | 0.15 | 1.26 | 0.37 |

### Small objects, 4 KB

| Load | s0 | s0 before | RustFS strict | SeaweedFS synced |
|---|---|---|---|---|
| PUT/s, 1 connections | 2,144 | 2,343 | 780 | 360 |
| PUT/s, 16 connections | 11,377 | 13,083 | 3,089 | 2,031 |
| PUT/s, 64 connections | 17,645 | 16,465 | 3,206 | 2,675 |
| PUT/s, 256 connections | 18,601 | 20,931 | 2,829 | 2,960 |
| PUT p99 ms, 1 connections | 0.86 † | 0.83 | 1.79 † | 3.26 |
| PUT p99 ms, 16 connections | 3.52 | 2.13 † | 11.4 | 14.8 |
| PUT p99 ms, 64 connections | 8.65 | 14.4 † | 32.8 † | 47.6 |
| PUT p99 ms, 256 connections | 39.4 | 23.5 | 112 | 143 |
| GET/s, 16 connections | 64,491 | 66,687 | 8,178 | 6,656 |
| GET/s, 64 connections | 72,970 | 75,466 | 8,300 | 7,639 |
| GET/s, 256 connections | 75,166 | 78,239 | 9,213 | 7,391 |
| GET p99 ms, 16 connections | 0.49 | 0.49 | 5.81 | 5.60 |
| GET p99 ms, 64 connections | 1.87 | 2.10 † | 15.3 | 19.4 |
| GET p99 ms, 256 connections | 6.32 | 6.17 | 67.9 | 67.0 |
| Server CPU per PUT, µs, 64 connections | 84.8 | 85.6 | 612 | 570 |
| Server CPU per GET, µs, 64 connections | 23.9 | 22.8 | 241 | 259 |
| First read after `kill -9`, ms | 1,646 | 4,304 | 236 | 14,707 † |
| Peak memory, MB | 1,238 | 2,097 | 439 | 682 |

### AI loads

| Load | s0 | s0 before | RustFS strict | SeaweedFS synced |
|---|---|---|---|---|
| Write 128 MiB shards, MB/s | 674 | 467 | 661 | 256 |
| Write 115 KB images, per s | 3,252 | 4,305 | 1,596 | 1,161 |
| Write 4 KB records, per s | 18,357 | 19,882 | 3,059 | 2,463 |
| List 20,000 keys, s | 0.16 | 0.15 | 1.26 | 0.37 |
| Read whole shards, 8 readers, MB/s | 1,398 | 786 | 2,048 | 1,366 |
| Random 6 to 49 KB ranges, 32 readers, per s | 20,518 | 6,944 | 3,055 | 4,445 |
| Read images in random order, 64 readers, per s | 9,828 | 5,361 | 4,133 | 3,359 |
| Read 4 KB records, 64 readers, per s | 54,092 | 54,357 † | 6,344 | 6,519 |
| Save checkpoint, 8 writers, MB/s | 720 | 423 | 632 | 274 |
| Restore checkpoint, MB/s | 1,378 | 885 | 1,490 | 1,259 |
| Load 2 GiB model, 8 requests at once, MB/s | 1,548 | 861 | 1,368 | 1,109 |
| Load model, 32 requests at once, MB/s | 1,667 | 847 | 1,347 | 1,064 |
| 4 clients load the same model, MB/s | 2,506 | 1,574 | 1,746 † | 1,429 |
| 505 image reads/s alone, p99 ms | 2.35 | 2.00 | 3.20 | 3.50 |
| The same during a checkpoint, p50 ms | 5.23 † | 40.4 † | 51.7 | 2,935 † |
| The same during a checkpoint, p99 ms | 18.0 | 207 | 281 † | 5,979 † |
| That checkpoint, MB/s | 677 | 387 | 505 | 257 |
| Large reads, MB per CPU-second | 1,101 | 877 | 1,079 | 880 |
| Large writes, MB per CPU-second | 473 | 311 | 332 | 153 |
| Small ranges, bytes from disk per byte asked for | 1.18 | 1.22 | 4.68 | 4.70 |
| Peak memory, MB | 624 | 595 | 1,060 † | 2,036 |

### Uploads

| Load | s0 | s0 before | RustFS strict | SeaweedFS synced | C upload server |
|---|---|---|---|---|---|
| 64 MiB objects, 1 at once, MB/s | 325 | 270 | 335 | 111 | 352 |
| 64 MiB objects, 16 at once, MB/s | 721 | 368 | 646 | 289 | 713 † |
| One 5 GiB object, MB/s | 330 | 269 | 389 | 307 | 369 |
| Read it back, MB/s | 1,224 | 538 | 1,416 | 2,248 | – |
| Peak memory, MB | 202 | 151 | 378 | 1,402 | 15.0 |

| Load | s0 | s0 before | RustFS strict | SeaweedFS synced |
|---|---|---|---|---|
| Small read p99 alone, ms | 1.44 | 1.36 | 1.79 | 1.90 |
| Small read p99 with 2,000 slow uploads, ms | 1.82 | 2.16 | 3,414 † | 7,260 |
| Peak memory with 2,000 slow uploads, MB | 648 | 880 | 4,358 | 5,842 |

**†** The three rounds differ by more than 20%. **‡** The load tool was near its own limit, so the server may do more. No request failed and no byte was wrong in these runs.

## The second pass on the misses

The tables above are from before this pass. Here both versions of s0 ran in turns between 06:20 and 06:30 UTC, three rounds each, medians. "Before" is commit `b5b2e98` and "after" is `314e81e`, which also holds the work of other parts from those hours.

| Miss | Target | Before | After | |
|---|---|---|---|---|
| Large uploads, GB per CPU-second | ≥ 0.5 | 0.47 | 0.52 | pass |
| Large reads, GB per CPU-second | ≥ 1.5 | 1.15 | 1.38 | **MISS** |
| Reads during a checkpoint, p99 ms (three rounds) | ≤ 6.2, three times 2.06 | 14.2, 16.9, 21.2 | 9.2, 12.4, 15.3 | **MISS** |
| The same, p50 ms | – | 4.61 | 2.18 | |
| PUT p99, 64 connections, ms | ≤ 8 | 9.32 | 8.67 | **MISS** |
| PUT p99, 256 connections, ms | ≤ 8 | 38.3 | 38.2 | **MISS** |

What changed, and what is known about the rest:

- **Large uploads.** A third of the CPU time was memory copies. While the disk is the slow part, each piece was joined to a buffer and cut out again. Now it waits as it came (PR 141).
- **Large reads.** The gateway asks a disk for 256 KiB instead of 128, and data that isn't encrypted is copied once less. What is left is the system's own reading and sending, three checksums, and changing between threads. A bare program that only reads the file and sends it got 1.75 GB per CPU-second in a slow hour and 2.2 to 2.7 in a fast one, so there is room above the target. Reading past the page cache would save a copy, but then a model that many clients load comes from the disk each time.
- **Reads during a checkpoint.** A gateway coded and copied a stripe for every disk answer that had come in, so a small read waited for long turns. Those answers now wait behind short work (PR 134). The kernel's trace shows what is left: a gateway often works for 4 to 5 ms without a pause, and now and then for 45, and the threads that read the disk wait up to 6 ms for a core. Shorter pieces of MD5 and socket work, and lower priority for the gateways, made no clear difference.
- **PUT p99, 64 connections.** Close to the mark, and the rounds differ by more than the gap. Fewer log pieces at a time gained about 4%, too little to tell from chance, so it stays as it was.
- **PUT p99, 256 connections.** A PUT costs 85 µs of CPU time, so two cores do at most 23,500 a second, and 256 waiting requests then take 11 ms on average. 8 ms needs a much cheaper PUT or more cores. No thread is busy all the time, so the rest is waiting for each other.

Images of 115 KB are written 23% faster than before (3,553 to 4,385 per second), because short shards go through the page cache again (PR 135). GETs of 4 KB came out 3 to 7% slower. That is within the noise, but it points the same way at each number of connections.

## What this doesn't show

- **Real hardware.** This is a cloud VM with 4 virtual cores (Xeon, 2.3 GHz), 15 GB of memory and one virtual disk. The file system is mounted `nobarrier`, so a sync costs little, which flatters synced writes of all systems. Trust gaps of 2 times or more, not small ones.
- **Several machines.** One machine, one disk, one copy of the data for every system. s0's erasure coding and its links between machines aren't in these numbers. The C upload server does do 8+4 coding, so its comparison is generous to s0.
- **TLS and encryption.** Plain HTTP over loopback, client on the same machine.
- **A finished s0.** Some parts aren't joined to the server yet, and rivals do more for each request.
- **Equal conditions in time.** The rivals ran between 04:06 and 04:36 UTC, the last s0 runs about 05:10.
- **Not measured at all:** failover under 5 s and cleaning under 3 times (targets of the architecture page), and long runs.

## How it was run

- The server has cores 0 and 1, the load tools cores 2 and 3. One system at a time, fresh data for each part, page cache emptied before each AI and upload load, three rounds in changing order, medians.
- Every system syncs before it confirms: RustFS 1.1.0 in `strict` mode, SeaweedFS 4.59 with `-fsync` on the bucket path. For s0, `strace` showed the syncs of the log and the data for each PUT.
- SeaweedFS runs with its default volume size. With spike A1's 1 GB volumes it ran out of volumes here and refused writes.
- "C upload server" is the reference of spike 2. It takes uploads only, without signatures.
- Raw results: [results/2026-12-24](results/2026-12-24/), and [the second pass](results/2026-12-24-second/).

## Run it again

Needs Linux, root, 4 cores, 25 GB of free disk, Blood, Docker, Go, gcc, `libisal-dev` and `libssl-dev`.

```sh
bench/setup.sh /tmp/b                            # builds everything, once for each version of s0
for r in 1 2 3; do
  for s in s0 rustfs seaweedfs; do bench/run.sh /tmp/b out $r $s; done    # 3 to 5 minutes each
  bench/run.sh /tmp/b out $r c upload
done
bench/report.py out
```

One part alone, about a minute: `bench/run.sh /tmp/b out 1 s0 small`. The parts are `small`, `ai`, `upload` and `slow`. To see what a change did, copy an earlier result folder, rename its system `s0` to `s0-before`, and append the new results.

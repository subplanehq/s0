# Spike A1: AI workloads

**Date:** 2026-12-23

**Question:** what do training reads, random ranges in large files, many small samples, checkpoint bursts and model loading demand from storage, and how do RustFS and SeaweedFS do?

**Pass marks, fixed before the measured runs** (proposed by Claude, not yet approved by the owner)

1. The same seed gives byte-identical traces.
2. Every workload finishes on every system with no errors, and every byte read is correct.
3. Over 3 rounds, throughput varies by at most 20% of the median. A result that varies more is marked unreliable.
4. The load generator can do at least 2x each measured result against a server that stores nothing. Otherwise the result is marked as limited by the client.

## Answer

- **Processor time is the limit, not this disk.** RustFS used 1 CPU-second to send about 720 MB, or to store about 250 MB. One NVIDIA B200 training 3D-UNet needs 6.3 GB/s, so about 9 cores of RustFS (derived).
- **Checkpoints hurt training reads badly.** While one was being saved, the slowest 1% of small reads went from 5 ms to 230 ms on RustFS, and from 7 ms to about 520 ms on SeaweedFS with sync.
- **Neither rival leads everywhere.** With sync on, RustFS writes 1.5x to 2.2x faster. SeaweedFS lists 3x to 4x faster.
- **s0's design pages don't cover any of this yet.** They set targets for 4 KB objects and whole large objects, but none for ranges, checkpoint interference or listing under load.

## What AI jobs ask for

Rates are per accelerator. They are derived from batch size, sample size and compute time in the [MLPerf Storage](https://github.com/mlcommons/storage) configurations (commit `c97cda2`).

| Job | Shape | Demand |
|---|---|---|
| 3D-UNet, B200 | Whole objects of about 147 MB | 6.3 GB/s |
| DLRM, B200 | Parquet column chunks of 6 to 49 KB, 40 of 200 columns | 5.2 GB/s. Up to 213,000 ranges/s if none are merged |
| ResNet-50, H100 | 115 KB samples packed into large files | 205 MB/s |
| RetinaNet, B200 | One 323 KB object per sample | 163 MB/s, 505 GET/s |
| FLUX, B200 | 2.2 MB records | 77 MB/s |
| Llama 3 8B checkpoint | 8 writers at once, synced | 105 GiB per save |
| Llama 3 1T checkpoint | 1,024 writers at once, synced | 18 TiB per save |
| Model loading | 8 MiB ranges, the [Run:ai streamer](https://github.com/run-ai/runai-model-streamer) default for S3 | As fast as possible |

## Setup

- **Machine:** cloud VM, 4 virtual cores (Xeon 2.1 GHz), 15 GB memory, one virtual disk, ext4, Linux 6.18. The client ran on the same 4 cores.
- **Disk, measured with fio 3.36:** 2.9 GB/s sequential read, 2.6 GB/s write, 79,000 random 16 KB reads/s, 9,000 synced 4 KB writes/s. The file system is mounted with `nobarrier`, so a sync is cheaper here than on a normal server. **Synced write results are optimistic.**
- **RustFS 1.1.0**, one disk, `strict` mode. Image `sha256:2b7ab5b97481…`.
- **SeaweedFS 4.59**, one process, with its default (no sync) and with `-fsync` on the bucket path. Image `sha256:99e4fa17c0e5…`.
- **Sync calls, counted with strace for 4 KB PUTs at 3 folders deep:** RustFS makes exactly 6 per PUT. SeaweedFS with `-fsync` syncs its data, index and metadata log, about 2.6 calls per PUT. SeaweedFS by default makes almost none, so it can lose confirmed writes in a power cut.
- **Method:** fresh data directory each round, page cache emptied before each workload, 3 rounds in mixed order, seed `20261223`. Requests are signed, over plain HTTP, without a payload hash or TLS.

## Results

Median of 3 rounds. **†** means the rounds varied by more than 20%, so don't rely on the number.

| Workload | RustFS strict | SeaweedFS synced | SeaweedFS default |
|---|---|---|---|
| Write 128 MiB shards | 725 MB/s | 327 MB/s | 317 MB/s |
| Write 115 KB images | 1,704/s | 1,162/s | 1,724/s |
| Write 4 KB records | 3,076/s | 1,727/s † | 2,627/s † |
| List 20,000 keys | 2.10 s † | 0.54 s | 0.57 s |
| Read whole shards, 8 readers | 1,874 MB/s † | 1,743 MB/s | 1,627 MB/s |
| Random 6 to 49 KB ranges, 32 readers | 3,186/s † | 4,118/s | 3,902/s |
| Read images in random order, 64 readers | 3,495/s † | 3,174/s | 2,974/s |
| Read 4 KB records, 64 readers | 6,513/s † | 5,697/s | 5,951/s |
| Save checkpoint, 8 writers, 2 GiB | 797 MB/s † | 356 MB/s | 403 MB/s |
| Restore checkpoint | 1,407 MB/s | 1,288 MB/s | 1,329 MB/s |
| Load 2 GiB model, 8 requests at once | 1,351 MB/s | 1,123 MB/s † | 1,158 MB/s |
| Load model, 32 requests at once | 1,423 MB/s | 1,035 MB/s † | 1,050 MB/s |
| 4 clients load the same model | 2,130 MB/s | 1,481 MB/s † | 1,470 MB/s |

### Reads during a checkpoint

505 image reads per second (one accelerator's RetinaNet rate, with the 115 KB images), sent on a fixed schedule. Times count from when each read was due.

| | RustFS strict | SeaweedFS synced | SeaweedFS default |
|---|---|---|---|
| Alone: p50 / p99 | 2.5 / 5.3 ms | 2.4 / 6.5 ms | 2.4 / 6.6 ms |
| During 4 GiB of checkpoint writes: p50 / p99 | 47 / 230 ms | 93 / 523 ms | 86 / 391 ms |
| Checkpoint write speed | 621 MB/s | 310 MB/s | 347 MB/s |

All 4 cores were busy during the save, and the client shares them. Against the server that stores nothing, the same test gave a p99 of 73 ms, so **part of this delay comes from the test setup**.

### Cost per CPU-second of the server

| | RustFS strict | SeaweedFS synced |
|---|---|---|
| Large reads | 721 MB | 641 MB |
| Large writes | 247 MB | 117 MB |
| 4 KB reads | 1,967 | 1,862 |
| 4 KB writes | 893 | 705 |
| Small ranges | 959 | 1,346 |

s0's proposed targets are 10,000 GETs and 3,000 PUTs of 4 KB per second per core. That is about 5x and 3.4x RustFS here. The two aren't measured quite the same way, because this load is 64 parallel clients sharing the server's cores.

### Other findings

- **Small ranges read 4.7x more from disk than was asked for** on both systems. The likely cause is Linux read-ahead, because the figure is the same for both (guess, not tested).
- **4 KB writes cost about 3.2x in disk traffic** on both synced systems.
- **Ten times more records (200,000, one round) didn't slow reads or writes.** RustFS wrote 3,040/s and read 6,459/s. SeaweedFS with sync wrote 2,022/s and read 6,294/s. Listing time grew with the number of keys: 16.7 s on RustFS and 5.5 s on SeaweedFS.

## Result against the pass marks

| Mark | Result |
|---|---|
| 1. Repeatable traces | **Pass.** Two generations gave identical hashes ([traces.sha256](A1-ai-workloads/results/traces.sha256)) |
| 2. No errors, correct bytes | **Pass.** No errors or wrong bytes on RustFS or SeaweedFS. The server that stores nothing fails the listing test by design |
| 3. Rounds within 20% | **Fail.** 11 of the 48 results varied more, marked †. The shared cloud machine is the likely cause |
| 4. Client is not the limit | **Pass.** The client reached at least 3.4x every full-speed result. This doesn't apply to the fixed-rate reads or listing |

**Decision:** the load set is ready to run against s0. The baselines are good for large gaps, such as 2x, but not for small ones. Repeat them on a dedicated machine with a separate client before publishing anything.

**Rejected:**
- MLPerf Storage itself: its rules need datasets several times larger than memory, and hundreds of gigabytes for checkpoints.
- Recorded production traces: none were available.

**Architecture changes** (proposals for the owner, not made)
1. Add a target for small ranges in large objects, and check that a 6 to 49 KB range touches one data shard and little extra data.
2. Give reads priority over checkpoint writes, and add a pass mark: read p99 during a checkpoint. The options page has no such rule.
3. Budget CPU per byte as a first-class target. At 0.24 GB/s per core with every hashing step on (the options page's figure), one 3D-UNet accelerator would take 26 cores.
4. Add a target for listing, since a training job may list its whole dataset before starting.

**Not covered:** TLS, several machines, real accelerators, more than 200,000 small objects, and inference cache (KV cache) or vector search traffic, which MLPerf Storage now also includes.

**Reopen if:** s0 has a server to test, a dedicated machine is available, or RustFS or SeaweedFS ships a major release.

## Run it again

Needs Linux, root, Go 1.24 or later, and `rustfs` and `weed` binaries from the images above in `$BIN`.

```sh
cd docs/spikes/A1-ai-workloads
go build -o $BIN/aiload .
$BIN/aiload gen                      # writes traces/, prints the hashes
sudo BIN=$BIN ./run.sh rustfs 1      # also: seaweedfs, seaweedfs-fsync, null
python3 report.py results.jsonl
```

`aiload replay -endpoint URL -access KEY -secret KEY` works against any S3 server. For the larger test, use `aiload gen -records 200000` and `-phases put-records,list-records,read-records`. Raw results are in [results/](A1-ai-workloads/results/).

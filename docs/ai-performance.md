# s0 for AI workloads

**Date:** 2026-12-23
**Status:** proposal for the owner. s0 has no server yet, so nothing here was measured on s0.

This page covers how s0 should serve AI jobs. The core design is on its own page. Labels: **measured** on a cloud VM, **modelled** or **derived** by calculation, **guess**.

## Answer

1. **The core design suits AI reads.** Large objects are spread over many machines, so a popular model file gets faster as machines are added (modelled).
2. **Processor time is the main cost, and s0 can be cheap.** The estimate is about 3 cores for one GPU training 3D-UNet, where RustFS needs about 9.
3. **Protecting reads during a checkpoint is only half solved.** The processor half works. The disk half failed its mark and needs a real NVMe drive.
4. **No direct-to-GPU transfer for now, and no gateway cache in the first build.**

## The five workloads

### 1. Training reads (whole objects)

| Path | GB/s per core | Cores for 6.3 GB/s (one B200, 3D-UNet) |
|---|---|---|
| RustFS (measured, [A1](spikes/A1-ai-workloads.md)) | 0.72 | 8.7 |
| **s0, checksum checked once at the gateway** (derived) | **2.4** | **2.6** |
| s0, checked at storage and again at the gateway (derived) | 1.5 | 4.1 |
| s0 with a TLS proxy on the same machine (derived) | 1.0 | 6.1 |

- s0's figures add up single steps, some measured and some guessed. **Trust them to about 30%**, and expect a finished server to be slower.
- **TLS more than doubles the cost.** NVIDIA's AIStore team measured a larger gap: [0.09 CPU-seconds per GiB for plain HTTP, 0.95 with TLS](https://docs.nvidia.com/aistore/blog/ktls.md) at 64 MiB.
- Use CRC32 for disk blocks when the client sends it. It runs 2.8x faster than CRC64NVME in Blood (measured, [spike 2](spikes/02-uploads.md)).

### 2. Small ranges in large files

- **Use 4 KiB checksum blocks instead of 16 KiB.** A 6 to 49 KB range then reads 1.15x its size, not 1.58x. That is about 20% more throughput when the network is the limit, for 0.1% of disk space (derived).
- With 128 KiB chunks, 79% of these ranges touch one shard.
- **Share freshness checks.** Each gateway sends the leader one check at a time, carrying every waiting key. Without it, one hot file read in 27 KB ranges would need 3x what the leader can do at 64 machines. With it, about 25% (modelled, [A3](spikes/A3-hot-objects.md)).
- One B200 on DLRM can ask for 213,000 ranges per second. **Spread over many files, about 6 of them reach the single Raft group's limit** of 1.3 million GETs, unless ranges share checks (derived). This is the likeliest reason to add groups early.

### 3. Many small samples

- **Cut objects of 16 KB to 1 MiB into 8 equal shards,** rounded up to 4 KiB. With fixed 128 KiB chunks, a 115 KB image fills one data shard and takes 5x its size on disk instead of 1.5x.
- The price is 8 disk reads per GET and about half the GETs per core: 5,600 against 11,700 (derived). That is cheap on SSD and poor on hard disks.
- **Listing:** a job may list its whole dataset first. Keys are stored in order, so this should be a strength.

### 4. Checkpoints without slow reads

Rivals do badly here: read p99 went from 5 to 230 ms on RustFS (measured, A1).

| Class | What |
|---|---|
| a | Reads, log commits, metadata |
| b | Uploads, and repair of data one loss from gone |
| c | Other repair, scrubbing, compaction, lifecycle |

- Classes apply to disk, network **and processor**. A lower class always keeps a small share, so uploads never stop.
- **Processor (measured, [read path checks](spikes/ai-reads.md)):** hashing uploads on low-priority threads cut read p99 from 4.3 to 0.5 ms at the same upload speed.
- **Disk (measured, mark missed):** the best setting reached 8 ms p99 against 0.7 ms alone, and cost three quarters of the write speed. This disk is a shared cloud disk. A real drive may behave differently.
- Write blobs with direct I/O in pieces of 256 KiB or less. Rebuild a late chunk from other shards instead of waiting.
- **MD5 is the largest upload cost.** Hashing several parts together roughly doubles upload speed per core, from 0.42 to 0.95 GB/s (derived), and keeps standard ETags. It needs several uploads or parts at once, which checkpoints have.

### 5. Model loading and hot files

- One placement group per 64 MiB blob. Modelled speed for one 16 GB file at 25 GbE: 25 GB/s with 16 machines, 127 GB/s with 100. In a single group it stops at 23 GB/s.
- **No gateway cache at first.** It helps up to 2x when clients start together, and little otherwise. Adding it later changes no format.
- Do share identical fetches that are already in flight.

## Direct-to-GPU transfer

[Not now](spikes/A5-direct-to-gpu.md). It needs NVIDIA's proprietary library, and mainly saves processor time on fast networks. s0 must refuse such requests clearly, because ignoring the header could overwrite an object with an empty one.

## Proposed targets

For the owner to approve. All are for s0 on real hardware.

| Measure | Target | Basis |
|---|---|---|
| Large reads, plain HTTP | 1.5 GB/s per core | 2x RustFS, below the 2.4 estimate |
| Large uploads with MD5, 8 parts at once | 0.5 GB/s per core | 2x RustFS |
| Read p99 during a checkpoint | At most 3x its value alone | **Missed so far** |
| Checkpoint speed while reads are protected | At least 70% of unprotected | **Missed so far** |
| Random 6 to 49 KB ranges | At most 1.2x bytes read from disk | Derived 1.15x |
| One hot file | At least 45% of total line rate at 16 machines | Modelled 49% |
| List 20,000 keys | 0.5 s | SeaweedFS measured 0.54 s |

## What Blood needs

- Thread priority. `std` has none, so it takes a small `ffi` call
- MD5 over several streams at once. A prototype exists in the [runtime benchmarks](research/bench/cpub/)
- A faster CRC64NVME (spike 2), for clients that ask for it

## What we don't know

- **Checkpoint protection on a real drive.** Test this first when hardware is available. If it fails there, consider separate disks for uploads.
- **Everything about a real cluster:** network queues, slow machines, and whether stalls hit all disks at once.
- **Why RustFS and SeaweedFS read 4.7x too much** on small ranges. It is not Linux read-ahead, so s0 should check its own figure early.
- The speed of 4 KiB checksum blocks in Blood.
- **Not studied:** inference (KV) caches and vector search. RustFS keeps KV cache entries without redundancy. s0's promise that confirmed means durable rules that out.

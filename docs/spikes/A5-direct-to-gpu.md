# Spike A5: direct-to-GPU transfer

**Date:** 2026-12-23. Paper study. No RDMA hardware was available and nothing was run.

**Question:** can s0 send objects straight into GPU memory (S3 over RDMA) under the pure Blood rule?

**Answer: no, not now.** The common route needs NVIDIA's own library, which breaks fixed decision 1. Writing our own driver in Blood is possible in principle but not worth it yet. Nothing in the disk format stands in the way of adding it later.

## How it works

The client sends a normal signed S3 request with an extra header describing its memory. The server then [writes into that memory for a GET, or reads from it for a PUT](https://docs.nvidia.com/gpudirect-storage/cuobject/index.html). S3 carries the control messages, RDMA carries the bytes.

## Who has it

| Project | Support |
|---|---|
| MinIO AIStor | [Stable builds since August 2026](https://docs.min.io/aistor/operations/rdma/), proprietary |
| RustFS | [Two optional build features](https://rustfs.com/knowledge-center/s3-over-rdma-explained/), merged November 2026. No published speed |
| Versity Gateway | [NVIDIA's library, plus an experimental mode for AMD](https://github.com/versity/versitygw/wiki/S3-RDMA) |

## What it would bring

MinIO's [own benchmark](https://www.min.io/blog/introducing-s3-over-rdma-in-aistor-object-storage-at-the-speed-of-memory), one 400 GbE link into GPU memory: 42.4 GB/s with RDMA against 39.4 GB/s with tuned HTTP. CPU use fell from 68 cores to under 1.

- **The network gets little faster. The gain is processor time.** The page doesn't clearly say so, but those cores look like the GPU client's, not the storage server's (my reading).
- The same page reports much larger gains for checkpoints, 0.65 s against 12.2 s for 16 GiB. No independent test was found.
- At 25 GbE, the network s0 targets first, one link carries 3 GB/s. s0's estimated cost for that is under 2 cores (derived).

## Why not now

| Obstacle | Detail |
|---|---|
| **Licence and language** | The server library is separate, C++, and [under the CUDA licence](https://docs.nvidia.com/gpudirect-storage/cuobject/index.html) |
| **Hardware** | [ConnectX-5 or later](https://docs.nvidia.com/gpudirect-storage/cuobject/cuobject-server-release-notes/index.html), and a transport called DC that the library requires |
| **No open standard** | NVIDIA's pages name the header but don't specify its contents. RustFS calls the draft unofficial |
| **Integrity** | The pages I read don't say how the client checks bytes that land in its memory. Promise 5 needs an answer |
| **Access** | The header hands the server a key to the client's memory |
| **Testing** | No hardware, and `std.sim` has no RDMA |

**In pure Blood:** Linux lets a program drive an RDMA card through device files and mapped memory. That means a card-specific driver, written and maintained by us. I found no RDMA code in Blood. AMD's mode uses a more standard transport (RC), so it would be the easier start.

## Decision

- **Leave RDMA out.** Spend the effort on plain HTTP cost, which helps every client.
- **Keep three things true,** at no cost today: the step that sends bytes is separate from the step that authorizes and checks freshness, buffers are fixed and page-aligned, and large objects are checked in blocks.
- **Refuse, never ignore, RDMA headers.** An upload that uses them has an empty body. A server that ignores the header would store a 0-byte object over the real one ([RustFS warns about this](https://rustfs.com/knowledge-center/s3-over-rdma-explained/)). Answer 501 and change nothing.
- If a user needs it sooner, a separate gateway in front of s0 can offer it without touching s0's own binary.

**Reopen if:** the wire format is published as a standard, a user with 100 GbE or faster and GPUs asks, or test hardware is available.

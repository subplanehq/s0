<h1><img src="logo/logo.svg" alt="s0" height="120"></h1>

An S3-compatible object store in one binary, written in [Blood](https://github.com/anomalyco/blood). It runs on one machine, or on three or more as a cluster, and needs no other services.

**s0 is a preview.** It hasn't been tested on separate machines: every cluster test ran as several processes on one computer. Encryption at rest is a preview too, because nobody outside has audited Blood's cryptography or s0.

## How it works

```text
S3 clients ─► gateway: signatures, policies, checksums, coding
                 │ keys, bodies up to 16 KB     │ larger bodies
                 ▼                              ▼
              Raft log ── tables, log ──► blob store, on every disk
```

- **One Raft log decides everything.** An object exists once its entry in the log is confirmed.
- **Larger bodies are immutable blobs,** spread over the disks with erasure coding: 4 data + 4 parity shards below 6 machines, 8 + 4 from there on. With few disks, s0 keeps full copies.
- **A write is confirmed once it is synced to disk.** The blob store also gets a copy of the log. With two or more disks in each machine, metadata survives the loss of every log disk.
- **Machines that may be lost:** one of 3 to 5, two of 6 to 11, three from 12 on.
- **Repair runs by itself.** s0 checks what it stores, rebuilds lost or damaged shards, and moves data when machines or disks change.

The code is the source of truth. Each folder in `src/` is one part, and its tests hold the models that the design was checked with.

## Try it

Needs Linux and Blood 0.0.19.

```sh
blood pkg fetch && blood build server.main -o s0
mkdir -p /tmp/s0
MINIO_ROOT_USER=admin MINIO_ROOT_PASSWORD=change-this ./s0 server --data /tmp/s0 --listen 127.0.0.1:9000
```

[deploy/](deploy/README.md) installs s0 with systemd, containers or Kubernetes. `s0 help` lists the commands. `./check.sh` runs the unit tests and [tests/run.py](tests/README.md) the S3, security and client tests.

## Benchmarks

![s0 against RustFS on small objects: 5.5 times the 4 KB writes and 8.8 times the 4 KB reads per second, with 3.8 to 16 times lower p99 latency](bench/chart.svg)

Measured on 2026-12-24 on one shared cloud machine: 2 cores for the server, one virtual disk, one copy of the data, no TLS. **Only gaps of 2 times or more count.** Every system synced each write before confirming it.

Large transfers are about level with RustFS, which restarts faster after a crash and uses less memory.

<details>
<summary>All 13 results, with SeaweedFS</summary>

| | s0 | RustFS 1.1.0 | SeaweedFS 4.59 |
|---|---|---|---|
| 4 KB PUT/s, 64 connections | **17,645** | 3,206 | 2,675 |
| 4 KB PUT p99 | **8.7 ms** | 32.8 ms | 47.6 ms |
| 4 KB GET/s, 64 connections | **72,970** | 8,300 | 7,639 |
| 4 KB GET p99 | **1.9 ms** | 15.3 ms | 19.4 ms |
| Random ranges of 6 to 49 KB, per second | **20,518** | 3,055 | 4,445 |
| List 20,000 keys | **0.16 s** | 1.26 s | 0.37 s |
| Read whole 128 MiB objects | 1,398 MB/s | 2,048 MB/s | 1,366 MB/s |
| Save a checkpoint, 8 writers | 720 MB/s | 632 MB/s | 274 MB/s |
| Load a 2 GiB model | 1,548 MB/s | 1,368 MB/s | 1,109 MB/s |
| Small read p99 during a checkpoint | **18 ms** | 281 ms | 5,979 ms |
| Small read p99 with 2,000 slow uploads open | **1.8 ms** | 3,414 ms | 7,260 ms |
| First read after a crash | 1.6 s | **0.2 s** | 14.7 s |
| Peak memory, 4 KB load | 1,238 MB | **439 MB** | 682 MB |

Bold marks a lead of 2 times or more over both others, or over s0. Not measured: several machines, TLS, encryption, real drives, long runs.

</details>

To run it again you need root, 4 cores, 25 GB of free disk, Docker, Go, gcc, `libisal-dev` and `libssl-dev`:

```sh
bench/setup.sh /tmp/b
for r in 1 2 3; do
  for s in s0 rustfs seaweedfs; do bench/run.sh /tmp/b out $r $s; done
  bench/run.sh /tmp/b out $r c upload
done
bench/report.py out
```

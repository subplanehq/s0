<h1><img src="logo/logo.svg" alt="s0" height="120"></h1>

Fast S3-compatible object store in one binary, written in [Blood](https://github.com/anomalyco/blood). It runs on one machine, or on three or more as a cluster, and needs no other services.

![s0, RustFS and SeaweedFS compared on speed, waiting time, memory and size. s0 is best on small reads and writes, tail latency, idle memory, memory under AI loads and slow uploads, and size. RustFS is best on large files, restart, and memory under small files](bench/chart.svg)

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

[deploy/](deploy/README.md) installs s0 with systemd, containers or Kubernetes. `s0 help` lists the commands. `./check.sh` runs the unit tests and [tests/run.py](tests/run.py) the S3, security and client tests.

## Benchmarks

Measured on 2026-12-24 on one shared cloud machine: 2 cores for the server, one virtual disk, one copy of the data, no TLS. **Only gaps of 2 times or more count.** Every system synced each write before confirming it.

RustFS was 13 to 47% faster on large transfers. It also restarts faster after a crash and uses less memory under 4 KB requests.

<details>
<summary>All 13 results, with SeaweedFS</summary>

| | s0 | RustFS 1.1.0 | SeaweedFS 4.59 |
|---|---|---|---|
| 4 KB PUT/s, 64 connections | **13,797** | 1,865 | 1,383 |
| 4 KB PUT p99 | **13.7 ms** | 63.7 ms | 84.0 ms |
| 4 KB GET/s, 64 connections | **57,680** | 4,629 | 4,916 |
| 4 KB GET p99 | **2.8 ms** | 28.2 ms | 30.4 ms |
| Random ranges of 6 to 49 KB, per second | **16,556** | 2,093 | 3,332 |
| List 20,000 keys | **0.20 s** | 2.08 s | 0.56 s |
| Read whole 128 MiB objects | 1,050 MB/s | 1,541 MB/s | 1,116 MB/s |
| Save a checkpoint, 8 writers | 442 MB/s | 501 MB/s | 217 MB/s |
| Load a 2 GiB model | 967 MB/s | 1,096 MB/s | 745 MB/s |
| Small read p99 during a checkpoint | **25 ms** | 352 ms | 5,398 ms |
| Small read p99 with 2,000 slow uploads open | **9.8 ms** | 4,965 ms | 11,061 ms |
| First read after a crash | 0.72 s | **0.34 s** | 14.9 s |
| Peak memory, 4 KB load | 609 MB | 393 MB | 622 MB |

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

## License

[Apache 2.0](LICENSE)

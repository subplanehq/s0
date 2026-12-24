<h1><img src="logo/logo.svg" alt="s0" height="120"></h1>

Fast S3-compatible object store in one binary, written in [Blood](https://github.com/anomalyco/blood). It runs on one machine, or on three or more as a cluster, and needs no other services.

![s0, RustFS and SeaweedFS compared on speed, waiting time, memory and size. s0 is best in all of them](bench/chart.svg)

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

s0 led in all 13 results, by 2 times or more in 12 of them. The other one is reading whole 128 MiB objects, at 1.8 times the speed of RustFS.

<details>
<summary>All 13 results, with SeaweedFS</summary>

| | s0 | RustFS 1.1.0 | SeaweedFS 4.59 |
|---|---|---|---|
| 4 KB PUT/s, 64 connections | **17,472** | 2,395 | 2,320 |
| 4 KB PUT p99 | **7.1 ms** | 49.8 ms | 54.1 ms |
| 4 KB GET/s, 64 connections | **71,182** | 6,120 | 6,189 |
| 4 KB GET p99 | **2.0 ms** | 21.9 ms | 23.0 ms |
| Random ranges of 6 to 49 KB, per second | **22,485** | 2,613 | 3,282 |
| List 20,000 keys | **0.14 s** | 1.45 s | 0.50 s |
| Read whole 128 MiB objects | 2,964 MB/s | 1,634 MB/s | 1,149 MB/s |
| Save a checkpoint, 8 writers | **1,298 MB/s** | 591 MB/s | 240 MB/s |
| Load a 2 GiB model | **2,719 MB/s** | 1,196 MB/s | 830 MB/s |
| Small read p99 during a checkpoint | **26 ms** | 383 ms | 3,065 ms |
| Small read p99 with 2,000 slow uploads open | **2.5 ms** | 3,775 ms | 8,585 ms |
| First read after a crash | **0.17 s** | 0.59 s | 18.5 s |
| Peak memory, 4 KB load | **155 MB** | 408 MB | 671 MB |

Medians of three rounds in turns. Bold marks a lead of 2 times or more over both others. Not measured: several machines, TLS, encryption, real drives, long runs.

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

# Spike 01: small objects, end to end

**Date:** 2026-12-23
**Question:** can signed 4 KB PUT and GET in Blood beat RustFS in `strict` mode on one disk, with one and two processes?
**Status:** passed on this machine. The marks in section 1 were committed before the Blood server was built, and have not changed since.

**Answer:** yes, by a wide margin. No tuning round was needed.

| Mark | Needed | One process | Two processes |
|---|---|---|---|
| PUT/s against RustFS (1,593/s) | 2x | **31x** (49,589/s) | **28x** (44,785/s) |
| GET/s per core | 10,000 | **55,000** | **51,500** |

The size of the PUT lead does not carry over to a finished s0 or to other disks. The spike server does far less than RustFS, and syncs are cheap on this disk (section 4).

## 1. Marks, fixed before the run

The marks come from `docs/architecture-options.md` section 6. The owner has not approved them yet. The page leaves some terms open, so this is how this spike reads them:

| Term | Meaning here |
|---|---|
| Load | SigV4-signed 4 KB PUT and GET over plain HTTP/1.1. The PUT signature covers the body hash. Closed loop, one request in flight per connection |
| Machine split | Server on cores 0-1, load generator on cores 2-3 |
| RustFS | 1.1.0, one directory on one disk, `RUSTFS_DURABILITY_MODE=strict`, otherwise default |
| "2x RustFS PUTs" | Best median PUT/s of each system over 16, 64 and 256 connections, unique keys, flat names |
| "10,000 GET/s per core" | Best median GET/s over the same connection counts, divided by the 2 server cores. Uniform random keys, data in the page cache for both systems |
| One and two processes | Both must meet the marks. Two processes share the same 2 cores |
| Stop | Slower than RustFS after one round of tuning |

The s0 server must also do what a real one has to do per request: check the signature, the clock and the body hash, return an MD5 ETag, sync before confirming, check a checksum on every read, and copy each full log segment to a second file in the background, as the design's table flush would.

Reported but not judged: latency, reads that miss the cache, one connection, and keys with a prefix.

## 2. Setup

- **Machine:** cloud VM, 4 virtual cores (Xeon 2.1 GHz, SHA instructions), 15 GB memory, one virtual disk, ext4 mounted `nobarrier`, Linux 6.18.44.
- **Versions:** Blood 0.0.19 (`#5e13f0cd`), default release build for x86-64-v3. RustFS 1.1.0, binary from the official Docker image `sha256:2b7ab5b9...`, run without Docker. Go 1.27.5 for the load generator.
- **Runs:** three rounds with fresh data, one system at a time, in a different order each round. 6 s per PUT run and 4 s per GET run, after a warm-up. GETs choose from 20,000 keys. Seed 1.
- **RustFS really was strict:** `strace` showed one `fdatasync` and two `fsync` calls per PUT.

**The Blood server** ([code](01-small-objects/server/), about 1,000 lines) has two reactor threads that own the sockets. PUTs go to one log writer, which writes and syncs whatever has gathered, updates an index in memory and only then lets the reactors answer. GETs read the log. With two processes, a gateway does HTTP, signatures and hashes, and a storage process owns the log. They talk over TCP on the same machine.

## 3. Results

All numbers are measured. Medians of three rounds, with the lowest and highest round in brackets.

| Test | Connections | RustFS strict | One process | Two processes |
|---|---|---|---|---|
| PUT/s | 16 | 1,494 (1,181-1,562) | 22,848 (22,843-23,981) | 19,198 (17,684-19,938) |
| | 64 | 1,593 (1,543-1,813) | 37,249 (32,990-37,494) | 33,949 (32,909-34,326) |
| | 256 | 1,552 (1,543-1,626) | 49,589 (48,694-53,363) | 44,785 (44,532-47,071) |
| PUT p99, ms | 16 / 64 / 256 | 24 / 77 / 248 | 2.4 / 9.0 / 24 | 3.1 / 9.2 / 24 |
| GET/s | 16 | 3,955 (3,415-3,988) | 67,720 (65,748-79,186) | 58,652 (57,716-66,246) |
| | 64 | 3,885 (3,786-4,311) | 110,107 (102,129-110,463) | 83,323 (75,628-83,471) |
| | 256 | 4,222 (3,845-4,662) | 88,405 (87,788-95,029) | 102,979 (97,571-103,792) |
| Server CPU per PUT, us | 64 | 1,219 | 34 | 40 |
| Server CPU per GET, us | 64 | 506 | 14 | 19 |

One round only, not judged:

| Test | RustFS strict | One process | Two processes |
|---|---|---|---|
| PUT/s, one connection (p50) | 293 (3.3 ms) | 1,605 (0.58 ms) | 1,669 (0.54 ms) |
| PUT/s, keys two folders deep, 64 connections | 1,430 | 37,260 | 32,361 |
| GET/s after dropping the page cache, 64 connections | 3,007 | 35,644 | 23,142 |

**Correctness**
- No failed request, wrong status or wrong body in any judged run. Every GET body was compared, and one PUT ETag in 64.
- `kill -9` under load: 149,172 confirmed PUTs over three rounds with one process and 84,520 over two rounds with two processes. All came back intact after restart. This tests recovery, not power loss.
- `strace` showed write, then sync, then answer for each PUT.
- Bad signatures, a body that doesn't match its hash and a 20-minute-old request are refused. The signature check also passes the example AWS publishes.

**Is the RustFS baseline fair?** Its numbers looked low, so I checked:
- MinIO's own client, `warp` 1.8.2, got about the same: 1,332 PUT/s and 4,089 GET/s at 64 connections.
- RustFS used both of its cores fully, so it was limited by CPU, not by the disk or the client.
- Its glibc build, its object cache, turning off its scanner and its experimental shared sync did not help beyond run-to-run noise. `relaxed` mode gave 2,570 PUT/s.
- Published figures are higher: 3,723 PUT/s and 60,780 GET/s on 4 CPUs (report 06). Given 4 cores shared with the client here, it reached 2,544 and 10,928. I have not explained the GET gap. Even the published GET figure is about 15,000 per CPU.

## 4. What this does not show

- **A slow sync.** The disk is mounted `nobarrier` and recorded no flushes, so a sync here costs little more than a write. Real drives will lower both systems' PUT numbers. The shared sync should help s0 more there, but that is a guess until it is measured.
- **A finished server.** The spike has no buckets, versions, policies, listing, deletes, TLS, metrics or replication, and its index lives in memory. RustFS has most of these. A sorted-table index and the rest will cost CPU that is not in these numbers. The table flush is only imitated, by copying each full 64 MB log segment.
- **The latency target.** Report 06 wants PUT p99 within 8 ms. That held at 16 connections, but 64 gave about 9 ms and 256 gave 24 ms, on 2 cores with an imitated flush in the background.
- **The top speed of s0.** The load generator used up to 1.8 of its 2 cores on GETs, so those are lower bounds.
- **A hung disk.** Reactors read the disk directly. The design needs separate, limited readers per disk.
- **Damage in the middle of the log.** Recovery stops at the first bad frame. The design must tell a torn end from damage, and must not treat damaged entries as absent.
- **The link between the two processes** is not authenticated, which the README requires.

## 5. Decision

- **Continue with one shared log for small objects.** The stop and redirect conditions were not met.
- **Two processes are affordable:** 10% fewer PUTs at the best setting, and 6% fewer GETs.
- **Blood is fast enough** for this path. About 14 us of CPU per signed GET leaves room under the 100 us that 10,000 GET/s per core allows.

**Rejected:** nothing. Only this design was built.
**Architecture changes:** none.
**Reopen if:** PUTs fall under 2x RustFS on a drive with real flushes, or adding the sorted-table index takes GETs under 10,000/s per core.

**Next:** repeat on a real NVMe drive with flushes on, and again once spike 5 has an index on disk.

## 6. How to repeat

Results are in [results/](01-small-objects/results/). `bench.sh` needs root, 25 GB of disk and nothing else running.

```sh
cd docs/spikes/01-small-objects
W=/tmp/spike01; mkdir -p $W
(cd loadgen && go build -o $W/loadgen .)
(cd server && blood pkg fetch && blood test && blood build -o $W/smallobj)
c=$(docker create rustfs/rustfs:1.1.0); docker cp $c:/usr/bin/rustfs $W/rustfs; docker rm $c
./bench.sh $W $W/main.jsonl 1 main rustfs s0-1p s0-2p
./bench.sh $W $W/extra.jsonl 1 extra rustfs s0-1p s0-2p
python3 summary.py $W/*.jsonl
```

`check.py PORT` sends the requests that must be refused, signed by separate code.

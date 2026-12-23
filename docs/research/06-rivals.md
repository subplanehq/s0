# 06: Rivals, benchmarks and what "best replacement" requires

Checked 23 December 2026. I ran no benchmarks. Every performance number is somebody else's, with the publisher named.
Labels: **[source]** page opened, link given here or in section 7. **[measured]** my own count. **[derived]** arithmetic shown. **[judgment]** opinion.

## 1. Verdict

- The best opening is a *trustworthy* Apache 2.0 store for **1 to 8 machines**. MinIO's successor is free on a single node only, and RustFS, the one close rival, has a poor safety record. The README optimizes for 12 or more machines and uses over twice MinIO's disk space at 4.
- "Failure testing that anyone can replay" is no longer unclaimed. RustFS published seeded simulation and Jepsen suites in November 2026.
- No open rival is fast at both 4 KB and large objects. A synced log plus direct erasure coding can be, and that is the performance position to take.
- Security is the field's weakest point: 53 published advisories for RustFS and 58 for SeaweedFS.

## 2. Flaws found

| # | Flaw and failing scenario | Severity | Fix |
|---|---|---|---|
| F1 | **3 copies at 3–6 machines.** On 4 machines with 4 drives each, MinIO-style 12+4 stores 120 TB in 160 TB raw and survives one machine. s0 needs 360 TB for the same one-machine guarantee. [derived: 120×16/12; 120×3] | Serious | Erasure code across drives, capping shards per machine: 4+2 with at most 2 per machine, or 8+4 with at most 3. Both are 1.5× (180 TB) and survive one machine. Keep 3 copies for metadata and the small-object log only |
| F2 | **The position is already claimed.** A launch post saying "replayable failure testing" is answered with a link to `rustfs/DST` and `rustfs/Jepsen`. | Serious | Claim what they lack (section 2.2) |
| F3 | **Security is treated as an audit at the end.** Rivals' repeated flaws are design flaws: unauthenticated internal RPC, object keys used as file paths, trusted proxy headers, per-route authorization gaps, object lock bypass. | Serious | One authorization point every request must pass, keys never become paths, mutual machine identity, object lock enforced where metadata commits |
| F4 | **Quorum loss stops reads.** With 2 of 4 machines down, [MinIO still served reads and RustFS stopped](https://vonng.com/en/db/rustfs-ga/) [source]. s0's quorum reads would also stop. | Serious | Document it, and design an explicit operator-run, read-only recovery mode that is labelled as possibly stale |
| F5 | **Speed marks are relative.** Spike 1 can pass at 70% of a slow reference and still lose to RustFS. Section 13 says "fastest rival" without naming sizes, sync mode or hardware. | Serious | Use the numbers in section 2.4 |
| F6 | **Shard identity must be checked on read.** RustFS returned [HTTP 200 with wrong bytes](https://github.com/rustfs/rustfs/issues/9820) when a valid shard from another object was swapped in. Its fix is [off by default](https://github.com/rustfs/rustfs/blob/main/docs/operations/shard-integrity-rollout.md) [source]. | Serious | Bind object version, part and shard index into each shard checksum from format version 1 |
| F7 | **"Passes as many Ceph tests as each rival" is undefined.** RustFS lists 458 tests implemented, 21 not, and 275 excluded [source]. | Minor | Publish a named list with a reason for every exclusion |
| F8 | **S3 details are stale.** The checksum list lacks SHA-512, MD5, XXHASH64, XXHASH3 and XXHASH128. Maximum object size is now 48.8 TiB. [source] | Minor | Update the scope |
| F9 | **A TLS proxy weakens "one binary, 10 minutes".** RustFS and Silo start from an unchanged MinIO compose file [source]. Measured later: true for one machine, but RustFS 1.1.0 fails on MinIO's own 4-machine file ([spike 08](../spikes/08-s3-compatibility.md)). | Minor | Ship one image and compose file with the proxy preconfigured |

F1 caveat: with exactly 3 machines and one down, only four 4+2 shards can be placed, so new writes would have no parity. The design must pick a fallback, such as temporary mirroring on the two survivors.

### 2.1 README section 2, claim by claim

| README claim | Finding [source] |
|---|---|
| MinIO archived | **Correct.** Last tag is 2025-10-15. Seven advisories were published in 2026 with no upstream community release fixing them. [AIStor Free is single-node only](https://www.min.io/pricing); multi-node is paid |
| RustFS 1.1, Apache 2.0, CVE-2025-68926 | **Correct but understated.** 1.1.0 shipped 2026-12-18 and 1.0.0 on 2026-09-16. The CVE is CVSS 9.8. There are 53 published advisories, including object lock compliance bypass |
| SeaweedFS metadata in a separate store | **Needs nuance.** The default is LevelDB embedded in the filer; external stores are optional, mainly for high availability |
| SeaweedFS background erasure coding | **Correct.** 10+4, once a volume is full and quiet. Custom ratios are Enterprise-only |
| Garage gaps | **Correct, but misses the largest:** conditional writes are ["structurally impossible"](https://garagehq.deuxfleurs.fr/documentation/reference-manual/known-issues/) without consensus. `If-None-Match: *` silently overwrites |
| Ceph RGW | No version given. Current is Umbrella 21.2.2 (2026-12-21). Crimson is still a tech preview |

### 2.2 Who has tested what

| Project | Evidence [source] |
|---|---|
| RustFS | [DST](https://github.com/rustfs/DST) replays from a seed, but its README says it verifies "standalone behavioral models" and does not yet link production crates. In-tree tests do run some production lock, heal and scanner code. A [Jepsen suite](https://github.com/rustfs/Jepsen) has 13 fault types. Its last 12 nightly workflow runs all concluded "failure" [measured via GitHub API; cause not investigated] |
| Tigris | Used Antithesis and found three cache coherence bugs |
| Garage | Own Jepsen work; fails linearizable registers, as its design expects |
| MinIO, SeaweedFS, Ceph RGW | I found no independent Jepsen analysis of any S3 store |

**Still open:** the whole production binary under simulation, public seeds, an outside analysis, and published power-cut results. Rivals' published tests used `kill -9`, which does not test lost disk caches.

### 2.3 Who matters

| System | Design and metadata | Consistency and protection | License, health, incidents |
|---|---|---|---|
| **RustFS** 1.1.0 | MinIO layout: metadata file per object on every drive | Quorum locks; inline erasure coding | Apache 2.0, very active. [Deletes resurrecting](https://github.com/rustfs/rustfs/issues/10543) during rebalance |
| **Silo**, Chainguard fork | MinIO code, fixes only | As MinIO | AGPL; the safe short-term choice |
| **SeaweedFS** 4.59 | Volumes hold packed objects; filer holds paths | Per-key owner filer; replicas, later 10+4 | Apache 2.0, active. [Bad-checksum data served](https://github.com/seaweedfs/seaweedfs/issues/11459) |
| **Garage** 2.6 | Dynamo-style tables on LMDB | Read-after-write, no consensus; copies only | AGPL. [781k objects hit by a power cut](https://me.bertof.net/post/garage-s3-lmdb-corruption-postmortem/) |
| **Ceph RGW** | Bucket index in RADOS | Strong; copies or erasure coding | Mostly LGPL, strongest record [judgment]. At least [12 device writes per PUT](https://shuwens.github.io/assets/pdf/sun2025_zstore.pdf) |
| **Versity Gateway** 1.12 | S3 over a POSIX filesystem | Whatever is underneath | Apache 2.0; 13 advisories. Real rival on one machine |
| **FractalBits** | Radix-tree metadata, io_uring, thread per core | Needs etcd or DynamoDB | Beta. Engine source appears absent from the repo [judgment] |
| **AIStor** | MinIO successor, RDMA | Inline erasure coding | Proprietary |

Less relevant: Ozone (Java), CloudServer (Node.js), Alarik (small). 3FS is not S3. JuiceFS and Curvine sit on top of S3. Tigris, R2, B2 and S3 Express are hosted services; R2 also commits metadata last. I could not identify an S3 store called Hafnia.

### 2.4 Benchmarks and the numbers to beat

| Test | Result |
|---|---|
| [Aleinikov](https://www.alekseialeinikov.com/en/blog/topics/devops/minio-alternatives-rustfs-garage-seaweedfs), independent, Dec 2026. One container, 4 CPU, Docker Desktop, cached reads | 4 KiB PUT/s: SeaweedFS 12,974, Versity 5,300, RustFS 3,723, Silo 1,184. 4 KiB GET/s: RustFS 60,780, Silo 40,989. 32 MiB PUT MiB/s: Silo 1,598, RustFS 1,392, SeaweedFS 436 |
| [RustFS #9413](https://github.com/rustfs/rustfs/issues/9413), contributor, 1 node, 8 drives | 4K PUT/s: RustFS 1,534 (p50 10.6 ms), MinIO 2,085 (5.7 ms). 1 MiB PUT/s: 450 against 637 |
| [Ceph/IBM](https://www.ceph.io/en/news/blog/2025/benchmarking-object-part2/), **vendor**, 12 nodes, 24 NVMe each, 100 GbE, 2+2 | Per node: GET 9.25 GiB/s, PUT 5.5 GiB/s, network-limited. 64 KiB: 32.6K GET/s, 7.2K PUT/s |
| AIStor/Solidigm, **vendor**, 8 nodes, 24 NVMe, 400G clients | Per node: GET 31.2 GiB/s, PUT 16 GiB/s |
| FractalBits, **vendor**, 136 vCPU in total, 4 KiB | GET 1.3M/s, p99 3.4 ms. PUT 280K/s, p99 8.5 ms. Per vCPU: 9.6K and 2.1K [derived] |

**Sync settings differ, so 4 KB PUT rankings mislead.** RustFS defaults to [`strict`](https://github.com/rustfs/rustfs/blob/main/docs/operations/durability-modes.md). SeaweedFS syncs before acknowledging only [where a path rule asks for it](https://github.com/seaweedfs/seaweedfs/wiki/Path-Specific-Configuration). Garage's [`metadata_fsync`](https://garagehq.deuxfleurs.fr/documentation/reference-manual/configuration/) is off by default [source]. SeaweedFS's 12,974 is therefore probably not a synced figure [judgment]. Every s0 comparison must state the sync mode and test rivals both ways.

**RustFS's opening is structural.** A strict small PUT costs one metadata sync plus d+2 directory syncs per drive, where d is prefix depth [source]. A shared log needs one sync per batch per copy.

**Which resource runs out first** [derived], assuming one full-duplex NIC per node, the gateway on a storage node, and headers ignored:

- PUT with 4+2 or 8+3 receives 1 + 1.25 = 2.25 bytes per client byte. GET sends 1 + 0.875 = 1.875 for 8+3.
- Large objects: the **NIC** runs out first. Eight Gen4 drives read about 48 GB/s against 12.5 GB/s of network.
- Hashing is next. MD5 at the README's 0.78 GB/s needs about 7 cores for 5.5 GB/s of PUT, and SHA-256 without SHA-NI about 12.
- 4 KB GET: the **CPU**. The wire allows about 2.6M/s at 100 GbE.
- 4 KB PUT: **sync latency and commit batching**, then CPU. SHA-256 plus MD5 alone cost about 14 µs per object.

Upper limits per node, at 8+3:

| Object | 25 GbE GET / PUT | 100 GbE GET / PUT |
|---|---|---|
| 128 KiB | 12.7K / 10.6K per s | 51K / 42K per s |
| 1 MiB | 1.6K / 1.3K per s | 6.4K / 5.3K per s |
| 64 MiB | 1.67 / 1.39 GB/s | 6.7 / 5.6 GB/s |

Ceph's per-node figures exceed this 100 GbE model. I could not explain the difference from its published NIC description, so check it before using either as a promise.

**Proposed pass marks** [judgment, from the rows above]:

| Measure | Must reach | Stretch |
|---|---|---|
| Large objects and 1 MiB, per node | 85% of the limits above | 95% |
| 4 KB GET per core, signed | 10K/s, p99 ≤ 3 ms | 20K/s |
| 4 KB PUT per core, synced | 3K/s, p99 ≤ 8 ms | 5K/s |
| 4-CPU single node, Aleinikov's setup (no network hop, cached reads) | 3,800 synced 4 KB PUT/s, 61K GET/s, 1.6 GiB/s 32 MiB PUT | 13K synced PUT/s |
| Idle memory, single node | 200 MiB (RustFS 174, Garage 27) | 100 MiB |

I found no independent 100 GbE cluster test with 4 KB p99 for any open rival.

### 2.5 What the fastest share

| Trait | Seen in | Hurts standard clients? |
|---|---|---|
| Ordered metadata separate from data, index mostly in memory | FractalBits, Tigris, 3FS, ZStore | No |
| Small objects packed or logged, not one file each | SeaweedFS, ZStore | No |
| Direct IO, io_uring or SPDK, thread per core | FractalBits, ZStore | No |
| Cached signing keys | S3 Express goes further with sessions | No, if sessions are optional |
| Skipping MD5 | S3 Express (random ETags) | **Yes.** [rclone](https://rclone.org/s3/) checks single-part ETags as MD5. Make it a per-bucket choice, default on |
| Parallel ranges and multipart | All large-object results | No |
| Append and rename | S3 Express; SeaweedFS has rename | No, optional extension |
| RDMA | AIStor, Cloudian, RustFS, Versity | Needs special clients and NVIDIA's C++ library. **Reject for now** |

### 2.6 S3 behavior that shapes the design [source]

- `If-None-Match: *` and `If-Match` apply to PutObject, CompleteMultipartUpload and CopyObject. Deletes support `If-Match`. Concurrent conflicts return 409. This needs one atomic decision per key, so s0's Raft ranges fit.
- Most AWS SDKs send **CRC32** by default, not CRC64NVME. CRC64NVME is the C++ SDK's default, and S3 computes it when the client sends nothing. Optimize CRC32 and trailing checksums on `aws-chunked` bodies first.
- Listing is in UTF-8 byte order. SeaweedFS's directory tree cannot do this and it patches the Ceph test. s0's ordered keys can.
- ETags are not MD5 for multipart, SSE-C or SSE-KMS. Returning the plaintext MD5 for SSE-C leaks information, and RustFS had an advisory for it.
- RustFS stores keys as paths and rejects `.`, `..` and `//`. s0 can accept them.

### 2.7 What people leaving MinIO need

- **Size: mostly 1 to 4 machines** [judgment, strong indication, not a census]. RustFS issue searches return 299 for "single node", 323 for "4-node" and 222 for "3-node", against 82 for "12 nodes" and 39 for "16 nodes" [measured, overlapping]. Capacities quoted are mostly 60 to 160 TB.
- **Reasons:** in 1,347 Hacker News comments, license and trust terms appear 238 times, Docker images 133, performance 49, console 38, notifications 1 [measured, keyword counts].
- **Adoption gates** [judgment]: maintained Docker image accepting MinIO's variables; Helm chart; restic, rclone, Loki and Harbor working; versioning, expiry, object lock and conditional writes; policies with OIDC; console; Prometheus metrics; migration with rollback. RustFS already migrates unencrypted MinIO disks in place.

## 3. Architecture options

| | A. Small-cluster MinIO killer | B. All-flash, low latency | C. Large-capacity HDD |
|---|---|---|---|
| Mechanism | 1–8 machines. Coding across drives with a per-machine cap. Synced shared log for small objects; large objects coded once, directly | Thread per core, direct IO, in-memory index, minimal copies | 12+ machines, 8+3 or wider, SSD metadata and log, HDD segments |
| Buys | 1.5× instead of 3× storage; one sync per batch instead of d+2 directory syncs per drive | 10–20K GET/s per core; link full at 64 KB objects | 1.38× storage, three-machine loss |
| Costs | Two placement rules; harder writes when a machine is down | Large runtime work; little visible gain at 25 GbE | Slow repair, large test clusters, few early users |
| Fails if | RustFS's reliability improves quickly, or MinIO forks prove good enough | Blood cannot reach the per-core marks | Ceph users will not move, which I expect |
| Blood today | Best fit: coding measured at 6.4–7.0 GB/s per core; needs file IO work | Worst fit: io_uring covers sockets only, no direct IO, server buffers bodies | Coding fits; scale is unproven |

**Strongest rival to the README design:** MinIO's layout, with no metadata service and a metadata file beside each shard. It needs no Raft, keeps reading with only k shards, and any drive explains itself. It loses on 4 KB PUT syncs, listing, and atomic conditional writes. Copy one idea: make segments self-describing so metadata can be rebuilt.

## 4. Recommendation

**Let A drive the design.** Where options conflict:

1. A beats C on defaults. Tune for 1, 3 and 4 machines first. Keep C possible by recording the coding layout per segment.
2. Take B's log, packing and per-core marks, because they also win A's 4 KB case. Defer kernel bypass and RDMA.
3. Write large objects once. Sending them through the log first would double disk writes.

**Positions really open:**

1. A free Apache 2.0 multi-machine store with inline erasure coding, strong consistency and object lock that *holds under attack and failure*. RustFS offers the features but not yet the record, and plans an open/commercial split according to one blog author.
2. Published evidence: production binary in simulation, power-cut results, outside audit.
3. Fast at both synced 4 KB writes and large objects.

**Reject:** 3 copies for large objects at 3–6 machines; dropping MD5 ETags by default; keys as file paths; the current position statement; comparisons that omit sync mode.

## 5. Spikes

| Spike | Change | Pass mark | Decision it flips |
|---|---|---|---|
| **New, first: small PUT** | One NVMe, 4 cores. Shared log with group commit against RustFS `strict` and SeaweedFS with sync on and off | At least 2× RustFS `strict` on the same machine, p99 ≤ 8 ms. Target 3K/s per core | If missed, the log design loses its main advantage |
| **5, split and move earlier** | Simulate 1, 3 and 4 machines with drive-level 4+2 and 8+4, including writes with a machine down. Do 100 and 1,000 later | Survives one machine at 1.5× and never acknowledges an unprotected write | Failing at 3 machines means mirroring there, coding from 4 |
| **1** | Replace "70% of reference" with section 2.4 marks. Add 4 KB and 64 KB. Report cores used by each hash | 85% of link; 10K GET/s per core | Failing means B's runtime work comes first |
| **6, run early** | Named Ceph test list, unchanged MinIO compose file, rclone and restic | Matches RustFS's 458, plus byte-order listing and odd keys | API scope |
| **7** | Table of rivals' advisory classes, each with a design answer and a test | No class without a test | Authorization structure |
| **2** | Run the RustFS Jepsen workloads against s0 | No violations | Commit protocol |
| **4, reorder** | Idle memory on 1–4 machines before 1,000 groups | ≤ 200 MiB idle | One Raft group per range, or fewer groups at small scale |

Needs: one NVMe machine for the first; four 25 GbE machines to confirm A.

## 6. Challenges to fixed decisions

- **One complete release (2).** RustFS and SeaweedFS ship constantly, and Silo already covers urgent cases. Trust in storage comes from time in production. Keep the bar for 1.0 but consider public previews marked unsafe for real data.
- **1 to 1,000 machines (4).** Keep it as a limit, not a design target. Say "1 to 16" until larger clusters are tested.
- **Pure Blood (1).** This is the largest adoption cost: unaudited TLS and cryptography in a market leaving rivals over trust. It also rules out NVIDIA's RDMA library. Fund the audit early.
- **Synced writes only (6).** Evidence supports keeping it. Expect to lose naive benchmarks and publish the sync mode every time.

## 7. Sources and what I could not verify

Main sources beyond the links above: GitHub repositories, releases and advisories for each project; [RustFS 1.0 announcement](https://rustfs.com/blog/announcing-rustfs-1-0-0-ga/); [NVD CVE-2025-68926](https://nvd.nist.gov/vuln/detail/CVE-2025-68926); [Ceph releases](https://docs.ceph.com/en/latest/releases/); [Ceph test setup](https://www.ceph.io/en/news/blog/2025/benchmarking-object-part1/); [SDK checksum defaults](https://docs.aws.amazon.com/sdkref/latest/guide/feature-dataintegrity.html); AWS S3 API reference; SeaweedFS wiki.

Not verified:

- **Per-core targets** rest on one small Docker test and vendor cloud results with unequal sync settings.
- **Typical cluster size** comes from issue and forum text, not telemetry.
- **p99 at 128 KB, 1 MB and 64 MB**: no comparable published figures found. Targets there cover throughput only.
- **WEKA and VAST:** I found no published S3 latency or IOPS figures and did not open their documents. Cloudian and AIStor RDMA claims are vendor-only.
- **RustFS's "2.3× faster at 4 KB"**: no supporting data found.
- **Advisory counts** also reflect how much scrutiny a project gets, so they do not rank security directly.
- **S3 announcements in December 2026** were not checked exhaustively.

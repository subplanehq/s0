# s0: vision and handoff

**Goal: when production-ready, be the best option for replacing MinIO, SeaweedFS and Ceph's object storage.**

s0 is a distributed, S3-compatible object store. It ships as one binary, is written in pure Blood and is licensed under Apache 2.0.

> **Status, 2026-12-23:** the build has started, on med's decision. [docs/build-plan.md](docs/build-plan.md) lists the parts, and replaces sections 1 and 12 below.
> `src/` holds the shared types and stand-ins. There is no working server yet.
> The design is in [docs/architecture.md](docs/architecture.md). The first spikes are in [docs/spikes/](docs/spikes/).
> Text marked *target* is a goal. Text marked *hypothesis* is a proposed design that the spikes must test.

---

## 1. Your job

You are the agent taking this over. Do two things:

1. **Run the spikes** in section 8.
2. **Harden the architecture** in section 5: find where it breaks, fix it, and record why.

You are not building the product yet. Spike code is disposable and must not grow into the engine.

### What you may change

| | Examples | Rule |
|---|---|---|
| **Fixed** | Section 3 | Don't change. If evidence shows one is wrong, stop and ask the owner |
| **Hypothesis** | Everything in section 5 and docs/architecture.md except the promises in section 4 | Attack it. Replace it when evidence supports something better |
| **Open** | Section 9 | Decide from spike results, and record the decision |

### Ask the owner before you

- change a fixed decision, a promise in section 4 or a pass mark
- spend money, create cloud resources or rent machines
- publish anything, or open issues or pull requests in other projects
- run power-cut or disk-failure tests on a machine holding real data

### What to deliver

- One decision record per spike, using the template in section 10
- `architecture.md`: the hardened design, replacing section 5
- `invariants.md`: each promise in section 4 as a checkable rule, with the test or model that covers it
- `failure-matrix.md`: every failure in section 6, what the system does, and the evidence
- `threat-model.md`: attackers, entry points and defenses
- A list of Blood bugs and missing features, each with a workaround or marked as a blocker

### Start here

1. Read this whole document.
2. Load the Blood skill at `~/.claude/skills/blood`. The compiler is Blood 0.0.19 at `~/.blood/bin/blood`.
3. Confirm that `blood new`, `blood test` and `blood run` work in a scratch directory.
4. Spend the first session trying to break section 5 on paper. List the flaws before writing code.
5. Start spikes 1 and 2.

---

## 2. Why build it

MinIO's repository is archived and says it is [no longer maintained](https://github.com/minio/minio). Its users need somewhere to go, but good options exist, so being S3-compatible is not enough.

| Project | Strength | Gap we can target |
|---|---|---|
| [RustFS](https://github.com/rustfs/rustfs) | Closest to MinIO, Apache 2.0, version 1.1 | Young, with serious security flaws on record, including a [hardcoded internal token](https://nvd.nist.gov/vuln/detail/CVE-2025-68926) |
| [SeaweedFS](https://github.com/seaweedfs/seaweedfs) | Mature, very good with small files, broad S3 API | Directory metadata lives in a separate store. Erasure coding is applied later, in the background |
| [Garage](https://garagehq.deuxfleurs.fr/documentation/reference-manual/s3-compatibility/) | Simple, works well across sites | No erasure coding, versioning, object lock or bucket policies |
| Ceph RGW | Complete, with years of production use | Complex to operate (our judgment, not a measurement) |

These notes come from public documentation in December 2026. Check them again before publishing any comparison.

**Our position:** strong consistency, one binary, and failure testing that anyone can replay.

This approach has a precedent. Amazon checked an S3 storage node with reference models and [reports stopping 16 issues before production](https://asatarin.github.io/talks/2022-02-formal-methods-at-amazon-s3). Read the [paper](https://www.cs.utexas.edu/%7Ebornholt/papers/shardstore-sosp21.pdf) before spike 3.

---

## 3. Fixed decisions

1. **Pure Blood.** No C, C++ or Rust libraries beyond what the Blood runtime needs. A small, isolated Blood package may call the kernel through `ffi` if a spike proves the need.
2. **One complete release.** The full scope ships together, with no reduced first version. Spikes settle decisions; they are not product phases.
3. **Apache 2.0**, with the web console and all admin tools included.
4. **For organizations running their own storage.** Designed for 1 to 1,000 machines. We advertise only the largest cluster we have tested.
5. **SSD and hard disk.** Metadata and new small writes always go to SSD. Bulk data may use either.
6. **Confirmed means durable.** Every confirmed write is synced to disk. There is no faster, unsafe mode.
7. **No outside services required** to run a cluster: no database, no coordinator.
8. **An outside security audit is a release gate.**
9. **Separate from NormaDB.** NormaDB uses it only through the public S3 API. The projects may share signing code, the simulator and log code.

### In scope

- Objects, multipart uploads, range reads, copies, tags and user metadata
- Versioning, conditional writes and deletes, object lock and legal hold
- Lifecycle rules, bucket and user policies, temporary credentials, presigned URLs, CORS
- Encryption at rest with server, customer and external keys
- S3 checksums: CRC64NVME, CRC32, CRC32C, SHA-1, SHA-256
- Event notifications, and replication between clusters
- Live migration from any S3 service
- Web console, command-line tool, metrics, audit logs, quotas, Kubernetes support and rolling upgrades

### Not in scope

- Block devices and shared file systems, so we replace Ceph's object storage only
- POSIX mounts, S3 Tables and S3 Vectors, which SeaweedFS offers
- S3 Select

---

## 4. Promises

These hold at all times, including during failures, upgrades and repairs. Every design choice must preserve them.

1. **No lost writes.** A confirmed write survives the machine losses listed in section 5.4.
2. **No partial objects.** Readers see the old object or the new one, never a mix.
3. **Strong consistency.** After a write or delete is confirmed, every read, listing and conditional request in that cluster reflects it.
4. **Correct conditions.** Of several competing conditional writes on the same key and state, at most one succeeds.
5. **No silent corruption.** Bad data is never returned as good. It is repaired from redundancy, or the read fails.
6. **No early deletion.** Cleanup never removes data that a live object, version or running read needs.
7. **Locks hold.** Nobody, including an administrator using the API, can remove an object under a compliance lock early.
8. **No access by default.** Every request, including those between machines, is authenticated and authorized.
9. **Honest uncertainty.** If the outcome of a write is unknown, the client gets an error it can safely retry. It never gets a false success.

---

## 5. Architecture

**The design is now [docs/architecture.md](docs/architecture.md).** It replaces the first draft that stood in 5.1 to 5.7, which the spikes and reviews found unsafe in places. In short:

- One Raft log holds cluster state, keys and small bodies. Larger bodies are immutable coded blobs spread over the disks.
- It starts with one Raft group. The formats let more groups be added without rewriting data.
- There are no reservations and no expiry times. The log alone decides whether an object exists.

The numbering below is kept, because other pages refer to it.

### 5.4 Protection

| Machines | Data | Metadata copies | Machine losses survived | Storage used |
|---|---|---|---|---|
| 1 | Coded across disks, or one plain copy on a single disk | 1 voter | None, disk failures only | 1–2× |
| 2 | Not supported | | | |
| 3–5 | 4 data + 4 parity (8+4 optional from 4 machines) | 3 | 1 | 2.0× (1.5×) |
| 6–11 | 8 data + 4 parity | 5 | 2 | 1.5× |
| 12+ | 8 data + 4 parity | 7 | 3 | 1.5× |

- Status: proposed, waiting for the owner (architecture.md, section 12). The first draft kept 3 copies on 3 to 6 machines, 4+2 on 7 to 11 and 8+3 from 12.
- A write is confirmed with this full protection or refused. There are no weaker writes.
- **Keeping data and staying online are different.** Metadata needs a majority of its copies to accept requests.

### 5.8 Several sites

- One cluster can span zones with low latency between them.
- Distant clusters replicate asynchronously, so losing a site can lose its most recent writes. The console shows the delay.
- If two clusters change the same key, both must reach the same result without coordination. The method is open.

### 5.9 Migration

1. Point the new cluster at the old S3 endpoint.
2. Clients switch to the new cluster. It serves objects it doesn't have from the old one.
3. A background copy moves everything else and verifies checksums.
4. A report lists anything that differs or can't be copied, such as version history the source doesn't expose.
5. The operator cuts over. Rollback must be possible until then.

### 5.10 Security

- **TLS:** a separate proxy handles client and outgoing HTTPS traffic until Blood's TLS is audited. It must keep the `Host` header, because S3 signatures cover it. The client address and TLS status it reports are trusted only from that proxy.
- **Between machines:** each machine has its own identity. There are no shared default secrets. Until the audit, this traffic must also run on a private or separately encrypted network.
- **What a proxy cannot solve:** request signing and encryption at rest still use Blood's own unaudited cryptography.
- Rejected signatures, policy denials and admin actions go to the audit log. Secrets never go to any log.

---

## 6. Failures the design must handle

Use this as the starting list for `failure-matrix.md`, and add to it.

| Area | Cases |
|---|---|
| **Machines** | Crash, reboot loop, permanent loss, pause for minutes then resume, slow but not dead |
| **Disks** | Loss, bad sectors, silent bit flips, torn writes, full, very slow, a failed sync |
| **Power** | Loss of one machine, a rack or everything at once |
| **Network** | Partition, one-way partition, delay, duplicated and reordered messages |
| **Clocks** | Jumps forward or back, drift, clocks that disagree |
| **Clients** | Disconnect mid-upload, wrong length or checksum, retry after a lost reply, hostile input |
| **Operators** | Wrong disk removed, two machines with one identity, a mixed-version upgrade, a rollback, an old disk returned |
| **Combinations** | A failure during repair, compaction, a range split, a membership change or an upgrade |

**After a failed sync, treat the disk as failed.** The operating system may already have dropped the unsaved data, so retrying the sync can report success falsely.

---

## 7. What we know about Blood

### Measured

One core of an Intel i5-10500T with AVX2 and no SHA instructions. The 1 MB of input fits in CPU cache, so these are upper limits for real use. They came from a quick test, so spike 1 must repeat them.

| Work | Blood | Native reference |
|---|---|---|
| Erasure coding, 8 data + 4 parity | 6.4–7.0 GB/s | 7.4 GB/s (C, AVX2) |
| CRC32C | About 4.1 GB/s | Not measured |
| BLAKE3 | About 3.3 GB/s | Not measured |
| SHA-256 | 0.45 GB/s | 0.50 GB/s (OpenSSL) |
| MD5 | 0.78 GB/s | 0.80 GB/s (OpenSSL) |

The Blood and C versions produced the same parity checksum. The planned 8+3 layout was not measured.

**Hashing is the likely limit, not erasure coding.** One upload stream that needs MD5 can't fill a 10 Gb/s link on this CPU. Blood uses SHA instructions where the CPU has them, so SHA-256 should be faster on newer machines.

### Available

- `std.sim`: simulated disks with power loss, torn sectors and failed syncs, and simulated networks with delays, drops and partitions
- `pkg/verify`: model checking, liveness and linearizability tests. `segstore_spec_tests.blood` models a log and segment store, and is a good example to study
- `pkg/http`, `pkg/xml`, `pkg/kv`, `pkg/bitmap`, `pkg/metrics`, `pkg/otel`
- Positioned reads and writes, `sendfile`, SHA, HMAC, AES-GCM, CRC32 and CRC32C

### Missing or limited

| Gap | Effect |
|---|---|
| No erasure coding, Raft, S3 API, S3 signing or CRC64NVME found | We write them |
| The HTTP/1.1 server hands a handler the whole body in memory, with a 1 MiB default limit | Large uploads need a streaming path |
| `io_uring` covers sockets, not files, and Linux `O_DIRECT` has no standard library support | Start with a thread pool. Measure before adding a kernel package |
| `requires` and `ensures` are runtime checks, not proofs | Don't describe them as proofs |
| TLS and cryptography are [unaudited, with a warning against production use](https://github.com/anomalyco/blood/blob/HEAD/.github/SECURITY.md) | Blocks a production release |
| The ownership checker accepts some unsafe programs | Fuzz all input parsing. Don't claim complete memory safety |
| Pre-alpha, with breaking changes | Pin the compiler version |

---

## 8. Spikes

**Rules:** agree on pass marks before running, and don't adjust them to fit. Record hardware, versions, seeds and commands. Report failures as clearly as successes. All numbers below are proposed targets.

| # | Spike | Depends on | Can stop the project? |
|---|---|---|---|
| 1 | [Upload and download path](#spike-1-upload-and-download-path) | None | Yes |
| 2 | [Commit protocol](#spike-2-commit-protocol) | None | Yes |
| 3 | [Storage engine](#spike-3-storage-engine) | 1, 2 | No |
| 4 | [Metadata at scale](#spike-4-metadata-at-scale) | 1, 2 | Yes |
| 5 | [Placement and repair](#spike-5-placement-and-repair) | 2, 3 | No |
| 6 | [S3 compatibility and migration](#spike-6-s3-compatibility-and-migration) | None | No |
| 7 | [Security](#spike-7-security) | 6 | Yes |
| 8 | [Several sites](#spike-8-several-sites) | 2, 4 | No |

Run 1, 2 and 6 first, in parallel if possible.

> **Replaced.** The list actually being run is in [architecture-options.md](docs/architecture-options.md), section 6. Results are in [docs/spikes/](docs/spikes/).

### Spike 1: upload and download path

**Question:** can a Blood server stream large objects fast and reliably on many cores?

**Test**
- Stream 5 GB uploads through HTTP, SHA-256, CRC64NVME, MD5, 8+3 coding and synced disk writes. Send the shards to local files.
- Turn each step on separately to see its cost. Repeat for downloads, including range reads.
- Test 1, 16, 256 and 2,000 connections, with slow clients and sudden disconnects.
- Build the same path in C, or use an existing server, as a reference.
- Run under load for at least 8 hours.

**Pass**
- Throughput is at least 70% of the reference with the same steps turned on.
- Memory per upload is limited and doesn't depend on object size.
- Memory stays flat over the full run, with no crashes or corrupted bytes.

**If it fails:** list the blockers in Blood. Ask the owner whether to work around them or wait.

**Shared with NormaDB:** its [Blood server spike](../normadb/docs/spikes/README.md#2-blood-server) asks a similar question. Reuse the server and load tests.

### Spike 2: commit protocol

**Question:** does the write path keep every promise when anything can stop at any point?

**Test**
- Model reserve, write, sync, commit, delete, overwrite, compact, repair and clean up in `pkg/verify`.
- Include multipart completion, retries after lost replies, paused writers and expired reservations.
- Check the results against a simple in-memory S3 model for linearizability.
- Break the protocol on purpose in at least 10 ways. The model must catch every one.

**Pass**
- No promise in section 4 that the model covers is broken in any explored state. The limits of the exploration are recorded.
- All deliberate mistakes are caught.
- Every failed or uncertain write has a defined client response.

**If it fails:** fix the protocol before starting spikes 3, 4 or 5.

### Spike 3: storage engine

**Question:** do packed segments work for both tiny and huge objects, on SSD and hard disk?

**Test**
- Store 100 million objects of 4 KB, then mixed sizes up to 1 GB.
- Overwrite and delete 50% at random, then measure compaction and space used.
- Run crash tests in `SimFs`, then real power cuts on spare hardware.
- Compare thread pool reads with memory mapping. Consider direct I/O only if these fall short.
- Measure the crossover between copying and coding small objects.

**Pass**
- A 4 KB read needs one data disk read when its location is known.
- Total bytes written to disk stay under 3× the protected data size under steady overwrites.
- Recovery after a crash takes under 30 seconds per 10 TB of data on the machine.
- No confirmed write is lost in any crash test.

**If it fails:** change segment size, the small object limit or compaction policy before the format is fixed.

### Spike 4: metadata at scale

**Question:** can many Raft groups in Blood hold billions of keys and stay consistent?

**Test**
- Build a minimal multi-group Raft with splits, merges, membership changes and snapshots.
- Load 1 billion keys, using realistic key names. Extrapolate to 100 billion and state the assumptions.
- Run 1,000 groups per machine, mostly idle, and measure the background cost.
- Write heavily to one key prefix, to one key and to keys in rising order.
- Check linearizability in simulation with partitions, pauses and clock jumps.

**Pass**
- No consistency violation in at least 1 million simulated schedules.
- p99 commit latency under 10 ms on SSDs in one zone.
- Listing returns 1,000 keys in under 50 ms at p99.
- A failed leader is replaced within 5 seconds.
- 1,000 idle groups use under 5% of one core.

**If it fails:** consider fewer, larger groups, or separating consensus from key storage.

### Spike 5: placement and repair

**Question:** are the protection tiers right, and is repair fast enough to make them safe?

**Test**
- Simulate 1, 3, 4, 7, 12, 100 and 1,000 machines with mixed disk sizes.
- Estimate the yearly chance of data loss, with single and correlated failures. State the assumed failure rates.
- Compare 8+3 with other codes, including ones that read less data during repair.
- Lose a machine during heavy traffic, during another repair and on a 95% full cluster.
- Grow across each tier boundary, and remove machines.

**Pass**
- Estimated durability is at least eleven nines a year for 12 or more machines, with the model published.
- On 12 machines, repair uses all healthy ones and doesn't depend on a single disk.
- Client p99 latency rises less than 50% during repair.
- Adding a machine moves no more than its fair share of data.

**If it fails:** change the codes, the tier boundaries or the number of placement groups.

### Spike 6: S3 compatibility and migration

**Question:** what does "S3-compatible" really require, and can users move without downtime?

**Test**
- List every S3 operation, header and error that real clients use. Mark each one as required, optional or refused.
- Run Ceph's S3 test suite against MinIO, RustFS, SeaweedFS and Ceph RGW to set a baseline. The suite now lives in the [Ceph repository](https://github.com/ceph/ceph).
- Record traffic from the AWS CLI, current AWS SDKs, rclone, restic, Spark and Terraform.
- Prototype migration from each rival while clients keep writing.

**Pass**
- A complete compatibility table, with a test for each required item.
- The migration design loses no write, including overwrites and deletes made during the move.
- Every feature that can't be migrated is listed.

**If it fails:** narrow the migration promise. Never leave a gap undocumented.

### Spike 7: security

**Question:** what must be true before anyone should trust this with real data?

**Test**
- Write the threat model. Include a stolen disk, one hostile machine, a hostile tenant and a stolen admin key.
- Implement S3 signing and test it against published vectors and real clients.
- Test policy evaluation against AWS's documented rules, including explicit denials.
- Fuzz HTTP, XML, signing, policies and the internal protocol.
- Review public security flaws in MinIO and RustFS. Show how our design avoids each type.
- Define the audit scope, and list what auditors need.

**Pass**
- Every threat has a defense or is documented as accepted by the owner.
- No known crash or bypass remains after at least 72 hours of fuzzing per parser.
- The audit scope is ready to send out for quotes.

**If it fails:** don't expose any prototype to an untrusted network. Ask the owner whether to relax pure Blood for cryptography.

### Spike 8: several sites

**Question:** how do distant clusters stay in agreement when both accept writes?

**Test**
- Compare one-way replication with two-way replication.
- Model conflicts between writes, deletes, versions, tags and object locks.
- Test long disconnections, replication loops, wrong clocks and a site restored from old data.

**Pass**
- All sites reach the same state once connected, in every explored case.
- A lock is never weakened by replication.
- The amount of data at risk is visible to operators.

**If it fails:** support one-way replication only, after asking the owner.

---

## 9. Open questions

| Question | Decided by |
|---|---|
| Whether MD5 ETags can be made optional per bucket without breaking clients | 6 |
| Protocol between machines: custom, HTTP/2 or gRPC | 1, 7 |
| How keys for encryption at rest are stored and rotated | 7 |
| Two-way replication, and how conflicts resolve | 8 |

**Answered since** (see [architecture.md](docs/architecture.md)): small object limit (16 KB, in the log), blob and block sizes, no time-based leases, 8+4 and 4+4 codes. No kernel package is needed for disk reads and writes so far, but thread priority needs a small one.

**Only the owner can answer**
- Where the repository is hosted
- The budget for the audit and test hardware
- Whether this or NormaDB is built first. The current plan is NormaDB first

---

## 10. Decision record

Save each one as `docs/spikes/NN-name.md`:

```markdown
# Spike NN: name

**Date:**
**Question:**
**Setup:** hardware, versions, data, seeds, commands
**Result:** measurement against each pass mark
**Decision:**
**Rejected:** other options, and why
**Architecture changes:**
**Reopen if:**
```

---

## 11. Hardware needed

The current computer has 6 cores, 15 GB of memory and one 256 GB SSD with about 60 GB free. It has no hard disk.

| Work | Enough? |
|---|---|
| Spikes 1, 2, 6 and 7 at small scale, and all simulation | Yes |
| 100 million small objects, or 1 billion metadata keys | No, needs far more disk space |
| Hard disk tests and real power cuts | No, needs a spare machine |
| Real cluster speed and repair | No, needs at least 3 machines, ideally 12 |

If hardware is missing, run a smaller test and say so. Don't present an extrapolation as a measurement.

---

## 12. Before implementation starts

- [ ] All eight decision records are written
- [ ] Every missed pass mark has a response approved by the owner
- [ ] `architecture.md`, `invariants.md`, `failure-matrix.md` and `threat-model.md` are complete
- [ ] Each promise in section 4 has a model or test
- [ ] No open question in section 9 remains
- [ ] The on-disk format, internal protocol and S3 scope are specified
- [ ] No unresolved Blood blocker remains
- [ ] The owner has approved the final design

## 13. Before calling it production-ready

On the same hardware as MinIO's last release, RustFS, SeaweedFS and Ceph RGW:

1. **Safety:** no lost confirmed write or stale read, in simulation and in real power-cut tests
2. **Compatibility:** passes at least as many Ceph S3 tests as each rival, and works with every client in spike 6
3. **Speed:** matches or beats the fastest rival on 4 KB, 1 MB and 1 GB objects, and on listing
4. **Recovery:** rebuilds a failed machine faster than Ceph
5. **Simplicity:** a working cluster in under 10 minutes
6. **Trust:** audit findings fixed, and at least 6 months of real pilots without data loss

Two conditions are outside our control: Blood must be stable enough to depend on, and its cryptography must pass an audit. Until both are true, describe the product as a preview.

# Build plan

**Date:** 2026-12-23
**Status:** the foundation is on main. It builds and its tests pass, but no part below is built yet.

This page splits s0 into parts that threads can build at the same time. The design is in [architecture.md](architecture.md) (A), [operations.md](operations.md) (O) and [ai-performance.md](ai-performance.md) (P). Where section 12 of the architecture leaves a choice to med, build on its recommendation.

## Start here

1. Install Blood 0.0.19 and read its skill:

   ```sh
   GIT_LFS_SKIP_SMUDGE=1 git clone --depth 1 https://github.com/anomalyco/blood ~/blood-src
   sh ~/blood-src/tools/install/install.sh --version 0.0.19
   export PATH="$HOME/.blood/bin:$PATH"      # then read ~/.blood/toolchains/v0.0.19/share/skill/SKILL.md
   ```

2. Read `src/base/mail.blood`, then the `src/base` file for your part. The comments there are the contract.
3. Run `./check.sh`. While working, `./check.sh PART` runs only the tests of one folder.

## How the parts fit

- **Every role is an actor.** `on_mail` and `on_time` take mail and send mail. They have no clock, files, sockets or random numbers. Seeds and settings come in through `new`.
- **Only a few parts do I/O:** `web`, `wire`, `wal`, `disk`, `server`, and small workers in `notify`, `replicate`, `migrate`, `observe` and `cli`.
- **`src/fake` stands in for everything else.** `fake.Bench` runs your actor against metadata, blobs, a log and disks in memory. You never need to wait for another part.
- **`src/proof` checks things:** histories, and a network that misbehaves. It is part of the foundation, like `fake`.
- **Some folders already hold a working stand-in** (`coding`, `place`, `table`, `wire`, `auth`, `crypt`, `bucket`, `listing`, `iam`). Keep the names and signatures, and replace the insides.

```text
 web ─HttpEv/HttpAct─ s3 ─MetaReq─► meta ─LogReq/LogEv─ raft ─WalReq─► wal
                      │              │                   │
                      └──BlobReq──► blob ◄───────────────┘   (tables, packs, log pieces)
                                     └─DiskReq─► disk        control, repair, gc, restore use the same mail
```

## Use Blood's effects and verification

Med asked for this on 2026-12-23. It is part of "done" for every part, and the foundation has a working example of each.

### Effects

| Do | Example in the foundation |
|---|---|
| Keep decisions in functions without `needs`. An actor that asks for a clock or a file doesn't compile, because the trait `base.Actor` allows none (checked) | `src/base/mail.blood` |
| Do I/O through a service, and name the narrowest one in `needs`: `base.Drives`, `base.LogStore`, `base.Outbound`, or Blood's `Fs`, `Net`, `Poll`, `Clock`, `Random` | `src/base/io.blood` |
| Give each service a real layer and one in memory. Choose the layer only in `main` and in tests, with `provide` | `src/fake/io.blood` |
| Name every failure in `fails`. Handle each at the edge, and never drop one with `_` | `base.decode` |
| Test files and sockets on `std.sim`, which cuts power, tears writes, fails syncs and splits networks from a seed | Spikes 4 to 6 |

### Verification

| Tool | Use it for | Example in the foundation |
|---|---|---|
| `requires` and `ensures` | What a public function expects and promises. **They run in release builds too**, so keep them cheap. They are checks, not proofs. Never use them on input from outside: that needs a `fails` | `coding.locate`, `place.safe` |
| `verify.property` | Rules that hold for any input. Failures shrink, and print a token that repeats them | `src/coding/coding_tests.blood` |
| `t.draw<T>()` | Random values of any `base` type, all of which derive `std.Draw` | `src/proof/codec_tests.blood` |
| `verify.compare` | A fast version against the simple one. Copy the stand-in's code into your tests as the simple one | |
| `verify.spec(..).explore`, `.conform`, `.liveness` | A small model of a protocol, searched to the end. Then your real code against that model | `docs/research/models`, `pkg/verify/segstore_spec_tests.blood` in the Blood repository |
| `proof.History` | Whether recorded answers could come from one correct store | `src/proof/proof_tests.blood` |
| `proof.Chaos` | Lost, doubled, late and reordered mail for one or several actors, from a `std.Tape` | the same |
| `verify.breaks(..).assert_caught()` | **Every check needs one planted mistake that it catches** | `src/place/place_tests.blood` |

Say which result you got: only `Proved` means every state was tried. `Sampled` and `Bounded` are evidence.

### Which part uses what

| Part | At least |
|---|---|
| coding, table | `verify.compare` against the stand-in. Contracts on sizes and offsets |
| wal, disk | Real layers for `base.LogStore` and `base.Drives`. Power cuts at every write on `std.sim`. A model of recovery, and `conform` |
| raft | An explored model of doubt, pieces and changing voters, with three leaders. Seeded `Chaos` runs of the real actor |
| blob, repair | `Chaos` with `fake.Disks`. The property "no `Stored` unless `place.safe`" |
| meta | `conform` or `compare` against `fake.Meta`. `proof.History` for conditions and retries |
| control | Property: no step breaks the promise. A model of joining and of two jobs at once |
| cleanup, restore, migrate, events | An explored model each, from the TLA+ ones of the spikes, with their planted bugs |
| wire, web, auth, s3, buckets, crypt | `verify.property` on every parser with random and changed input. Published test vectors |
| tools, console | `base.Outbound` and `Stdio.Capture`, so commands are tested without a server |
| server, sim | One actor code path under two sets of layers: real, and `std.sim`. `proof.History` on whole-cluster runs |

### Limits of Blood 0.0.19

- **Contracts are not allowed** on trait, `impl`, service or layer functions, only on free ones. Their clauses must be pure.
- **A layer's `let` needs its type written out**, as in `src/fake/io.blood`.
- **`explore` covers small models only.** It gives up folding symmetries after 32,768 states. Keep to one or two keys and few requests, as the spikes did.
- **`Bounded`, `Sampled` and "no trial ran" are not proofs.** Assert the verdict, because `try_*`, `simulate` and `campaign` assert nothing themselves.
- **Tests that take a tape or use fibers** run on the slower VM engine. `verify.property` inside a plain test runs natively.
- **`verify.Model.step`, `http.Handler.handle` and `http.TickHook.on_tick`** clash with methods of the same name, so avoid those names on public traits.
- **The ownership checker accepts some unsafe programs** (README §7), so parsers need random input even when they compile.

## Rules

1. **Each file belongs to one part.** Don't edit another part's folder. If it has a bug, message its thread.
2. **`src/base` is shared.** You may *add* a function, or a variant at the *end* of an enum, in a small pull request of its own that you merge at once. Changing or removing anything goes through the thread "Lay the foundation for building s0", because it breaks others. Message it with the change you need. It decides, merges and tells the threads concerned.
3. **`src/fake` and `src/proof`** follow the same rule. If a stand-in is wrong, fix it, and say so to that same thread.
4. **`package.lock` and `workspace.blood`:** every outside package is already in place (`http`, `xml`, `verify`). Don't add others.
5. **Merge early and often. There is no CI**, on med's decision: every thread checks on its own machine, then merges directly. Commit, then run this one command:

   ```sh
   ./check.sh --main && git push -u origin HEAD
   ```

   It brings in the latest main, checks types, runs all tests and builds the binary, in about 20 seconds today. If it passes, merge your pull request yourself, right away. If main moved meanwhile in a part you use, run it again first. If it fails, don't merge. Whoever finds main broken tells the thread that broke it. Put the *first slice* below on main as soon as it works.
6. **Tests:** at least one for each rule of the design that your part keeps, written as described above. Keep a full run of your folder under a minute. Longer runs go behind a command, and stay under 10 minutes.
7. **Formats on disk and on the wire** start with a magic number and a version, and carry a checksum. Bad input is refused, never trapped on. Never allocate a size that input claims without checking it.
8. **Report honestly:** say what was measured, on what, and what wasn't tested.
9. **No server may listen beyond the machine itself** until the real `auth` is on main. Don't spend money, create cloud resources or contact other projects.

Blood tips:
- A method name that several packages use must be written in full, as in `base.Actor.on_mail(mut a, ..)`.
- Blood has no trait objects. Use an `enum` or a generic.
- `region` is a keyword.

## Parts

All of these can start at once, except the last one. "Needs" lists parts whose real version it wants *at the end*. Until then the stand-ins do.

### Storage

| Part | Builds | Must export | Done when |
|---|---|---|---|
| **coding** `src/coding` | Fast 8+4, 4+4, CRC32, CRC32C, CRC64NVME, MD5 for one and for several streams, block checksums. A §3, §4 "layout", §7 "lie", §11. P "checkpoints" | The present names, plus `Md5Many` | Same results as the stand-in on random input. At least the speeds of spike 2, on one core |
| **wal** `src/wal` | The Raft log's files, the voter's note, recovery. A §7 "voter's note" | `open(log_dir, note_dir) -> (Wal, base.Found)`, and `layer LogStore.Live(move w: Wal): base.LogStore` | Power cuts and lying disks at every write in `std.sim`: nothing confirmed is lost, and damage gives "doubt", never "absent" |
| **raft** `src/raft` | The Raft actor: elections with a pre-vote, confirmed reads, log pieces, doubt, handoff, changing voters, catching up. A §4 "log piece", §5, §7, §8 | `Raft.new(me: base.Voter, found: base.Found, state: base.Cluster, seed: u64)`, an `Actor` for `Role.Log` | Spike 4's faults and bugs, spike 11's `Voter` and `Members` rules and spike 7's `Ship` rules hold in seeded runs of 3 and 5 voters, with three leaders in a row |
| **disk** `src/disk` | One data disk: shard log, large shards, memory index, cleaning, direct I/O, priorities, checking. Then: landing on SSD and moving to hard disk. A §7, P "checkpoints" | `open(dir, id: u32) -> Disk`, and `layer Drives.Live(move disks: Vec<Disk>): base.Drives` | Spike 5's crash tests and spike 6's faults pass on the real code. Cleaning under 3x at 75% full |
| **blob** `src/blob` | Writing and reading coded blobs: groups, streaming, "safe" by surviving shards, late shards, repair on read, moved groups. A §3, §4 "larger", §5 | `Blob.new(me: base.Addr, state: base.Cluster, seed: u64)`, an `Actor` for `Role.Blob` | Against `fake.Disks`: any `m` machines lost, hung or lying never gives wrong bytes or a false `Stored`. Memory per upload is fixed |
| **table** `src/table` | Sorted tables: blocks, index, filter, merging, packs. A §6 | The present names, plus a merge that keeps delete marks unless the oldest table is included | Random tables agree with a sorted list. Every flipped byte is noticed |

### Metadata and cluster

| Part | Builds | Must export | Done when |
|---|---|---|---|
| **meta** `src/meta` | Keys, versions, buckets, documents, conditions, uploads, retries, listing, events, usage. Flush, merge, checkpoints, table cache. A §4 "conditions", §6, §9 | `Meta.new(me: base.Addr, seed: u64)`, an `Actor` for `Role.Meta` on every voter | Agrees with `fake.Meta` on random requests, across flushes, merges, restarts and new leaders. The six rules of A §6 each have a test |
| **control** `src/place`, `src/control` | Groups, code and promise, spread over zones and sizes. Joining, tokens, voters, drain, replace, rebalance, upgrades, bootstrap list, operator commands. A §3, §6 "cluster state", O all | `place`: the present names. `Control.new(me: base.Addr, state: base.Cluster, seed: u64)`, an `Actor` for `Role.Control` on every machine | Growing 1→3→4→6→12 and back keeps the promise at every step, by trying every loss. Each refusal in O has a test |
| **repair** `src/repair` | Rebuilding, moving and scrubbing shards, least margin first, with limits. A §7 "scrubbing", §8, O "replace" | `Repair.new(me: base.Addr, state: base.Cluster, seed: u64)`, an `Actor` for `Role.Repair` on every machine | Wipe any disk or machine in `fake.Disks`: all shards return, while a commit races the repair |
| **cleanup** `src/gc`, `src/lifecycle` | Freeing blobs by "fence, check, delete". Lifecycle rules. A §6 "freeing data" | `Gc.new(me)`, `Lifecycle.new(me)`, both `Actor`s on the leader | The planted bugs of spike 3's `Commit` about cleanup, and of spike 11's `Reclaim`, are caught. Lifecycle tests of the required list |
| **restore** `src/restore` | Finding the newest checkpoint and pieces by scanning disks, sealing the old voters, starting the next generation, the weekly trial run. A §4 "restore", O "losing the metadata" | `Restore.new(me, state: base.Cluster, dry: bool)`, an `Actor`, and `Restore.report(r) -> str` | All log disks lost at any moment in a seeded run: every confirmed change is back, no deleted one is |
| **wire** `src/wire` | Links between machines: identity by Ed25519 key, join handshake, version check, encryption, three classes, credit, reconnecting. A §2, §13, O "identity" | See "Sockets" below | Lost, cut and hostile input never traps or gets past the handshake. A copied identity is refused. Bulk mail never delays class `Read` by more than one piece |

### S3

| Part | Builds | Must export | Done when |
|---|---|---|---|
| **web** `src/web` | The HTTP/1.1 server: one loop per core, streaming both ways, limits, slow clients, proxy headers. A §2, spike 2 | See "Sockets" below | 2,000 slow clients with fixed memory. Hostile framing is refused. Speed of spike 1's gateway within 20% |
| **auth** `src/auth`, `src/iam` | Signature V4 (header, query, chunked, trailers, POST form), policies, bucket policy, public-access block. Users, groups, keys, temporary credentials. A §10 no. 8, spike 9 | The present names | Published AWS vectors pass. Every flaw in [the catalog](spikes/09-security-flaw-catalog.md) that touches it has a test. Parsers survive random input |
| **s3** `src/s3` | Routing, the one call to `auth`, uploads, downloads, ranges, copies, checksums, ETags, conditions, error answers, sessions, finding the leader, retrying | `S3.new(me: base.Addr, dir: auth.Directory, ring: crypt.Ring, seed: u64)`, an `Actor` for `Role.S3`. `route(h: base.Head, domain: str) -> Result<base.S3Req, base.Fault>` | Every operation in `base.S3Op` goes somewhere, and unknown headers and queries that change meaning are refused. Object tests of the required list pass in the suite |
| **buckets** `src/bucket`, `src/listing` | Buckets and all their settings. Listings, multi-delete, multipart control, tags, retention, legal hold, attributes | The present `answer` functions | Those tests of the required list pass in the suite. No access lists: only `private` is accepted |
| **crypt** `src/crypt` | Encryption at rest: a short design first (`docs/encryption.md`), then server, customer and external keys. The CRC of stored bytes stays the blob's | The present names | Ranges, parts and copies decrypt right. Changed bytes fail. Encryption tests of the required list, except those that need Vault |
| **events** `src/notify`, `src/replicate` | Event notifications (webhook first). One-way copy to another cluster, with `docs/replication.md` | An `Actor` each on the leader. `jobs(mut a) -> Vec<Job>`, `work(j: Job) -> Done needs { base.Outbound }`, `finished(mut a, now, d: Done, mut out)`. Also `layer notify.Outbound.Live: base.Outbound`, which `migrate`, `crypt` and `cli` use too | Each event arrives at least once across failures. A copied lock is never weaker. Both sides agree once connected |

### Around it

| Part | Builds | Done when |
|---|---|---|
| **tools** `src/cli`, `src/observe` | Every command in O, over `/s0/admin/v1/`. Metrics for Prometheus, health addresses, audit log | Each command works against a fake server. No secret reaches a log |
| **console** `src/console` | Web console: buckets, objects, users, health, jobs. Static files built into the binary: `file(path: str) -> Option<(str, Vec<u8>)>` | Works in Chromium against a recorded API, and uses no outside address |
| **migrate** `src/migrate` | Moving in from MinIO and other S3 services, the hidden-object scan, checks, going back. O "moving from MinIO" | The planted mistakes of spike 7's `Migrate` are caught. A real MinIO with `a` and `a/b` moves completely |
| **deploy** `deploy/` | Image with a TLS proxy, Compose, Kubernetes files, systemd unit, install script. O "install" | One machine and three machines start from the files on one VM. Until the server exists, use its stub |

### Joining and testing

| Part | Builds | Done when |
|---|---|---|
| **server** `src/server` | The binary: threads, loops, mail between them, settings, start and stop, gateway and storage processes. **It starts now** with stand-ins and swaps in each real part as it lands | See "Milestones" |
| **sim** `src/sim` | A whole cluster in one process from a seed, with lost mail, power cuts, bad disks, wrong clocks, growth. A checker against `fake.Meta`. `docs/invariants.md` and `docs/failure-matrix.md` | Every promise in README §4 has a check that a planted mistake trips. 10,000 seeds without a break |
| **suite** `tests/` | Runs the [560 required S3 tests](spikes/08-s3-compatibility/required-tests.txt), the [security tests](spikes/code/09-security/) and real clients against a server. `docs/threat-model.md` | One command prints passed, failed and new failures. The goal is all 560, and RustFS passes 495 |
| **speed** `bench/` — **waits for milestone 2** | The load tests of spikes 1, 2 and A1 against s0 and rivals on one VM | A table against the targets in A §11 and P, with misses shown as clearly as passes |

## Worth reading

| Part | Spike code and tests |
|---|---|
| coding | `docs/spikes/02-uploads/blood/kern.blood`, `docs/research/bench/cpub` |
| wal, disk | `docs/spikes/05-shard-store/blood`, `docs/spikes/06-disks-that-lie`, `docs/research/bench/kio`, [spike 11](spikes/11-core-gaps.md) part 1 |
| raft, sim | `docs/spikes/04-three-machines`, `docs/spikes/11-core-gaps/*.tla`, `docs/spikes/07-lose-all-metadata/Ship.tla` |
| meta, cleanup | [spike 3](spikes/03-protocol-models.md) with `Tables.tla`, `Commit.tla`, `Bucket.tla`, and `11-core-gaps/Reclaim.tla` |
| control, repair, blob | `docs/research/models/placement_change_tests.blood`, `docs/operations/growth.py`, `03-models/Protect.tla` |
| restore, migrate | [spike 7](spikes/07-lose-all-metadata.md) and its folder |
| web, s3, auth | `docs/spikes/01-small-objects/server`, `docs/spikes/02-uploads/blood/srv.blood`, [spike 9](spikes/09-security.md) |
| suite, speed | `docs/spikes/08-s3-compatibility`, `docs/spikes/A1-ai-workloads`, `docs/spikes/01-small-objects/loadgen` |
| tools, deploy | [operations.md](operations.md), [spike A4](spikes/A4-self-hosting.md) |

## First slices

Others gain most from these, so put them on main first, within the first hour if you can:

1. **web:** one connection at a time, whole requests, correct `HttpEv` and `HttpAct`.
2. **s3:** `route`, then PUT, GET, HEAD and DELETE of an object, with `auth.Directory.for_tests()`.
3. **buckets:** create, list and delete a bucket. `ListObjectsV2`.
4. **auth:** the Signature V4 header check.
5. **server:** `s0 server --memory`, with `fake.Meta` and `fake.Blob` behind the real `web` and `s3`.

## Milestones of the server

| # | What runs | Needs |
|---|---|---|
| 1 | `s0 server --memory`: S3 over stand-ins. The suite starts counting | web, s3, buckets, auth |
| 2 | One machine that keeps data across restarts | coding, wal, raft, disk, blob, table, meta |
| 3 | Three machines on one VM: kill one, nothing confirmed is lost | wire, control, repair |
| 4 | Everything: cleanup, restore, encryption, events, commands, console, migration | the rest |

## Sockets

`server` owns one `std.sys.Poller` per core. `web` and `wire` add their sockets to it and share this shape, for `T` = `Web` or `Wire`:

```blood
fn T.start(mut t: T, mut poll: std.sys.Poller)              // listens
fn T.owns(t: T, token: std.sys.Token) -> bool               // web: bit 62 set. wire: bit 61 set. The server keeps bit 60
fn T.ready(mut t: T, mut poll: std.sys.Poller, e: std.sys.PollEvent, now: base.Now, mut out: base.Out)
fn T.send(mut t: T, mut poll: std.sys.Poller, m: base.Mail) // HttpAct for web, mail to another machine for wire
fn T.on_time(mut t: T, mut poll: std.sys.Poller, now: base.Now, mut out: base.Out)
```

## Names that several parts share

**Document spaces** (`PutDoc`): `user`, `group`, `key` (access keys), `policy`, `session` (temporary credentials), `sse-key` (wrapped encryption keys), `target` (addresses for events and replication), `setting`.

**Admin commands.** The CLI sends `POST /s0/admin/v1/NAME` with a JSON object of strings, signed like any S3 request. `s3` authorizes it as action `s0:NAME` and sends `AdminReq` to `Control`:

`status`, `token.create`, `token.list`, `token.drop`, `machine.list`, `machine.remove`, `machine.replace`, `machine.stop`, `disk.list`, `disk.wipe`, `disk.replace`, `rebalance.pause`, `rebalance.resume`, `rebalance.limit`, `scrub.start`, `upgrade.check`, `upgrade.status`, `upgrade.hold`, `restore.check`, `restore.start`, `job.list`, `job.cancel`, `migrate.check`, `migrate.start`, `migrate.status`, `migrate.cutover`, `migrate.back`, `config.get`, `config.set`

Every command that changes something takes `dry-run`.

## Not covered

- Real hardware, power cuts, a real network and long runs (A §13). One VM can't show them.
- Two-way replication, several Raft groups, a Kubernetes operator.
- The outside security audit, which README §3 makes a condition for release. Until then s0 is a preview.

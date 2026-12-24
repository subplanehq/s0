# Running s0: install, grow, repair, upgrade, move in

**Date:** 2026-12-23
**Status:** design proposal, waiting for the owner. Nothing here was measured on s0. The commands exist, and `s0 help` shows them as they are.

Labels: **measured**, **modelled** (a TLA+ model within small bounds), **derived** (arithmetic in [growth.py](operations/growth.py)), **proposed** (judgment). Steps and commands are proposed unless marked otherwise.

## Answer

1. **Compete on day two, not on install.** Rivals already install in seconds (measured, [spike A4](spikes/A4-self-hosting.md)). They stumble when a machine is added or a disk is swapped.
2. **No settings file per machine.** A machine needs a data folder and, once, a join token. Everything else is cluster state, changed with one command.
3. **Any job that could lower protection or stop the cluster is checked first and refused with a reason,** while everything is still running.
4. **Losing every metadata disk at once loses nothing confirmed.** The owner chose this on 2026-12-23. It makes small writes slower, because each one waits for an extra copy. See [spike 7](spikes/07-lose-all-metadata.md).
5. **Copying out of MinIO by listing can miss objects without an error** (measured). Moving in needs a check of MinIO's own disks.

## Rules behind every job

| Rule | Why |
|---|---|
| The operator says what should be true, and s0 does the steps | A half-finished job continues after a restart |
| Each job has `--dry-run`, showing data to move, time, and protection before and after | Nobody should learn this from an outage |
| One risky job at a time. A second one waits or is refused | Two safe steps can be unsafe together |
| A refused machine leaves the others running | RustFS 1.1.0's refused expansion left the cluster down until undone (measured, A4) |
| `s0 status` gives one line on health, then what to do about it | "Disk failed" without a next step isn't help |

## Install

**One machine**

```sh
s0 server --data /mnt/disk1 --data /mnt/disk2
```

First start creates the cluster, makes a random admin key and prints it once. It listens on this machine only, until the operator chooses an address with TLS or declares the network private.

**A cluster**

```sh
# machine 1                                    # machines 2 and 3
s0 server --data /mnt/disk1 ... \              s0 server --data /mnt/disk1 ... \
  --internal <its address>:9001                  --internal <its address>:9001 --join <token>
s0 token create --count 2
```

**Compose and Kubernetes** start every machine at once, so they need a list instead: `--bootstrap s0-1,s0-2,s0-3` and a shared one-time secret. Only the first name may create the cluster, and only after every listed machine answers that its disks are blank. After that, the list is ignored. This prevents two half-clusters.

**Two machines can't form a safe cluster.** The second one joins as "waiting" and holds no data until a third arrives.

### Identity

- Each machine makes its own key pair at first start. The private key never leaves it.
- A token holds the cluster's ID, the fingerprints of its members and a secret. It works once per machine, for one hour. The cluster stores only its hash.
- Joining adds the machine's public key to the member list. **Removing the key removes the machine.** There is no shared password and no certificate authority to look after.
- A copied virtual machine has the same key. The second one to connect is refused.

### Safe defaults

| Area | Default |
|---|---|
| Admin key | Random. Well-known ones such as `minioadmin` are refused |
| New buckets | Private |
| Between machines | Refused over public addresses. Needs a private network, or an encrypted one such as WireGuard, until Blood's TLS is audited |
| Clients | The official image includes a preconfigured TLS proxy, since Blood's own TLS isn't audited |
| Plain HTTP for clients | Allowed on a network declared private. Useful for GPU clusters, where TLS costs about 2.3x the processor time on large reads (derived, [AI page](ai-performance.md)). SDKs may then hash uploads with SHA-256, which is slower |
| Client address | Believed only from the configured proxy ([spike 9](spikes/09-security.md)) |
| Disks | Refused if the folder is on the system disk, is not empty, or shares a device with another data folder. A test flag allows it |
| Almost full | Warns at 75% of the small-object log, treats 80% as full ([spike 5](spikes/05-shard-store.md)). Deletes always work |

The proxy means "one binary" is not quite true until the audit. The image hides that. A bare-metal install has to run two programs.

## Grow

```sh
s0 token create        # then start the new machine with --internal and --join
s0 rebalance pause | resume | --limit 30%
```

1. The machine joins with no data and no vote. Its disks are tested first.
2. New writes may use it at once.
3. Old data moves in the background, only its fair share.
4. Voters are added when the size calls for it: 3, then 5 at 6 machines, then 7 at 12. A voter needs no copied tables, only a table list and recent log ([spike 4](spikes/04-three-machines.md), modelled).
5. **The promise rises last,** when every old object and the voters meet it.

**One machine of any size works.** In 2,880 mixes of sizes, adding one never reduced usable space while the promise stayed the same (derived). The space gained can be small if the new machine is much larger:

| Equal machines, size 1.0 each | Usable now | Add 0.25 | Add 1.0 | Add 4.0 |
|---|---|---|---|---|
| 3 | 1.50 | 1.62 | 2.67 | 2.67 |
| 4, at 1.5x storage | 2.67 | 2.83 | 3.33 | 3.56 |
| 8 | 5.33 | 5.50 | 6.00 | 6.40 |
| 12 | 8.00 | 8.17 | 8.67 | 8.73 |

**Raising the promise can cost space.** At 6 and at 12 machines, fewer shards may share a machine. With equal machines that costs nothing, but with mixed sizes usable space can fall, to 44% and 33% in the worst mixes tried (derived). So s0 raises it by itself only if usable space doesn't shrink. Otherwise it keeps the old promise and shows the choice.

**From 1 machine to 3:** both new machines must be in before anything moves. Then voters go from 1 to 3, one at a time, and data spreads. Until that ends, the promise is still "disk failures only", and `status` says so. Changing voters one at a time holds in a model ([spike 11](spikes/11-core-gaps.md)).

## Remove a machine

`s0 machine remove m4` moves its data away, then its vote, then its key. It is refused if the rest would not have room or could not keep the promise. A dead machine is removed with `--dead`, which rebuilds from the others instead. Its key is dropped at once, so it can't come back with old data.

**An object that is damaged beyond repair stops the removal,** because the machine may hold the last readable bytes of it. The same goes for emptying a disk. `s0 status` then says "trouble" and names the object. Save what can still be read, then write the object again from a copy or delete it. In a versioned bucket, delete the damaged version. The move goes on by itself about a day later, when no saved metadata names the old data any more. `s0 job cancel ID` keeps the machine instead.

## Replace a disk

1. A failed sync, bad reads or a very slow disk takes the disk out. `status` names the machine, the folder, the serial number and what is at risk.
2. Repair starts at once on other disks, if there is room. Objects closest to being lost come first.
3. The operator swaps the disk and mounts it at the same path. **s0 sees a blank disk and refills it, with no command.** RustFS does this today, in 53 s in our small test (measured, A4).

| What s0 finds at the path | What it does |
|---|---|
| Blank file system | Takes it as a new disk |
| Nothing mounted, so the folder is on the system disk | Refuses. Otherwise it would fill the system disk |
| A disk from this cluster that was already replaced | Refuses, and offers `s0 disk wipe` |
| A disk from another cluster, or other files | Refuses, and never erases |
| A blank disk where the metadata log was | Removes the old voter and joins the machine as a new one. Needs a majority of voters up, but no approval |
| An old or damaged metadata log | Notices it by a note kept on a second disk, and the leader repairs it. A machine with one disk can't notice, so `status` warns about it |

## Replace a machine

Start the new machine with a token, then `s0 machine replace m2 --with m5`. If `m2` still works, data is copied from it. If not, it is rebuilt from the others.

- **After 15 minutes down, repair starts.** A machine that returns later keeps its valid shards.
- **At 3, 4, 6 and 12 machines, a dead machine must be replaced** to get the full promise back at the same storage cost. At 5, 8 and 16, the rest can heal by themselves if they are at most 80%, 88% and 94% full (derived, equal machines). `status` shows whether the cluster can heal.
- **Rebuilding a full machine takes long:** about 157 hours at 4 machines and 43 at 12, for 12 NVMe disks of 15 TB (derived from guessed speeds, a quarter of a 25 GbE link). At 4 machines, a second loss in that week loses data at the 1.5x setting.

That last figure is the strongest argument for 4+4 at four machines, or a faster repair limit when an object is one loss from gone.

## Upgrade

```sh
s0 upgrade check 1.5        # run first
s0 machine stop m1          # hands over, then stops. Replace the binary, start, repeat
s0 upgrade status
```

1. **Check:** versions are at most one step apart, all machines are healthy, no object is short of shards.
2. **Stop** is refused while another machine is down, or if confirmed data would become unreadable. It hands leadership over first. In simulation that paused writes 0.09 s in the median and 2.0 s at worst (modelled, spike 4), before the new log copy was added.
3. Other gateways hold and retry requests during that pause, so their clients see no error.
4. A new binary asks the cluster if it may run **before touching its disks**. If not, it says why and stops, without a restart loop.
5. **New formats stay off until every machine runs the new version.** Then s0 waits 24 hours and turns them on. `--hold` delays that. Going back is possible only until then, and `status` shows the deadline.

In Kubernetes, allow one machine down at a time. A machine reports ready only when the next one may stop.

**One machine alone** has a pause. There is no way around it.

## Losing the metadata

| Lost | What happens |
|---|---|
| A minority of voters | Nothing visible. Replace them |
| A majority, or all, of the voters' log disks | `s0 restore`, below |
| More data disks than the promise allows | Objects are lost. `status` lists them by name |

```sh
s0 restore --dry-run      # finds the newest checkpoint and the log after it
s0 restore                # needs a majority of the old voter machines to answer
```

- **Every confirmed write, delete and lock comes back,** because none was confirmed before its copy was in the blob store (modelled).
- Restoring needs a majority of the old voter **machines**, not their log disks. Otherwise an old cluster that is only cut off could go on beside the restored one. If a machine is gone for good, the operator must say so by name.
- Check the clock of the machine on which you restore. Until other voters join, it alone decides when a retention lock ends, so a clock that is ahead could end one early.
- s0 tests a restore by itself every week, without changing anything.

**Which clusters get this.** The extra copy must not sit on the voters' own log disks. Machines with a single disk each have nowhere else to put it. They keep only the normal promise, and install and `status` must say so plainly.

**What it costs.** Small PUTs for the whole cluster drop from about 81,000 to 65,000 per second at 16 machines (derived by the core design). Copies are sent at the same time as the Raft round, which should hide most of the added delay. That delay isn't measured, and neither is the extra pause after a failover, when a new leader first copies the log it inherited.

## Moving from MinIO

**What we found on MinIO's last release** (measured, [probes](spikes/07-lose-all-metadata/minio/)):

- **Listing hides some objects.** With `a`, `a/b` and `a/c/d` stored, no listing we tried shows the last two, not even one of versions or of the prefix `a/`. Reading them by name works.
- **`mc mirror` skipped `a/b` and reported success.** Any copier that relies on listing has the same problem.
- The files on MinIO's disks do show them. A scan of one disk found both.
- Version IDs, dates, ETags and lock dates can be read from outside.
- `mc admin cluster iam export` includes users **and their secret keys,** so clients can keep their credentials. The file is as sensitive as the keys themselves.

### Steps

Built in [src/migrate](../src/migrate/) and part of `s0 server --data`. Tried with a real MinIO, into one s0 server and into a cluster of three on one computer, also with the leader killed during the copy. Not tried yet: s0 on several computers, an old server behind HTTPS, and objects with customer keys.

1. **Check:** `s0 migrate check --from http://minio:9000` lists the settings that can't move. Its key comes from `S0_FROM_ACCESS_KEY` and `S0_FROM_SECRET_KEY`. What can't move among the objects shows up in `s0 migrate status` during the first copy.
2. **Copy early:** `s0 migrate start --from http://minio:9000`, while clients still use MinIO. s0 keeps comparing and copying.
3. **Stop all writes to MinIO.** Reads may go on. Then run [hidden.sh](../src/migrate/hidden.sh) on MinIO's machine. It lists the objects that MinIO hides. Store the list on MinIO.
4. **Compare everything again:** `s0 migrate freeze --hidden BUCKET/hidden.txt`. When `s0 migrate status` says `ready`, nothing differs any more. Writes stop until then, so for at least one comparison of all names.
5. **Switch clients to s0.** Its own writes and deletes always win. If a client asks for something that is missing, s0 asks MinIO for it.
6. **Going back:** stop clients, then `s0 migrate back --frozen`. s0 has repeated its writes on MinIO, and sends the last ones.
7. **The end:** `s0 migrate cutover --yes`. After this there is no way back.

What can't move stops the move at step 4, with a reason for each. `--accept` goes on without it.

A model of one key, searched to the end, found no lost write or wrong read in this order. All six mistakes planted in [spike 7](spikes/07-lose-all-metadata.md) were caught. The code itself went through 1,500 random stories with crashes and lost answers against a pretend MinIO.

**Limits**
- s0 needs its own free space. Converting MinIO's disks in place is not offered.
- Users and their keys don't move by themselves. Create them on s0 with the same keys.
- Objects encrypted with customer keys can't move, because s0 doesn't have the keys. Objects that MinIO encrypted itself need an encryption key on s0.
- Of a hidden object only the newest version moves. MinIO doesn't list the older ones.
- Notification and replication settings don't move, as they name other servers.
- Going back brings the newest state of each object, with new version IDs. Changes of only tags or locks don't go back.
- While both servers are in use, a version that was deleted by its ID on s0 can come back, if it was the only one.

**MinIO settings on one machine:** proposed, s0 accepts `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`, `server /data` and MinIO's health addresses. MinIO's multi-machine compose files are not accepted, as they rely on a fixed list of machines and disks. The list must be translated once.

## Proposed targets

For the owner to approve, and to test when s0 has a server.

| Job | Target |
|---|---|
| Install 3 machines | Under 5 minutes by hand, no file edited (README: 10 minutes) |
| Add, replace, upgrade | No client errors on other machines, no file edited |
| Blank disk | Refill starts within 60 s, with no command |
| Refused change | Nothing restarts, and the message says what to do |
| Restore of lost metadata | Serving within 5 minutes, with nothing confirmed missing |

## Not decided or not known

- **For the owner:** whether to leave out S3 access lists (ACLs), and whether to test against AWS. This page depends on neither. If ACLs stay out, `migrate check` must list buckets that use them.
- **Changing voters** is modelled within small bounds only ([spike 11](spikes/11-core-gaps.md)). Joining, replacing and growing from 1 to 3 all depend on it.
- **Mixed versions** have no model or test.
- WireGuard's processor cost was not measured.
- Not studied: a Kubernetes operator, moving from Ceph or SeaweedFS, several sites, encryption keys during a restore.

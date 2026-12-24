# Replication to another cluster

s0 copies the changes of a bucket to a bucket of another cluster, one way. The code is in `src/replicate`.

**State on 2026-12-24:** it runs in the server, but not with `--memory`.

## Set it up

1. **At the destination,** make the bucket, with versioning on. If the source has object lock, the destination needs it too.
2. **At the source,** name the destination. Only operators may, so a bucket's owner can't send data to an address of their choice:
   `S0_TARGET_ACCESS_KEY=.. S0_TARGET_SECRET_KEY=.. s0 target set far --kind s3 --url https://far.example.com`. Add `--inside` for private addresses or plain HTTP.
3. **On the source bucket,** put a normal S3 replication configuration, with `arn:s0:replication::far:BUCKET` as the destination's bucket. `Role` may be empty.

The key at the destination needs these permissions:

| For | Permission |
|---|---|
| Copying | `GetObject`, `PutObject`, `PutObjectTagging`, `AbortMultipartUpload` |
| Deletes and old versions | `GetObjectVersion`, `DeleteObject`, `DeleteObjectVersion`, `ListBucketVersions`, `PutObjectVersionTagging`, `DeleteObjectTagging`, `DeleteObjectVersionTagging` |
| Locks | `GetObjectRetention`, `GetObjectLegalHold`, `PutObjectRetention`, `PutObjectLegalHold`, `BypassGovernanceRetention` |

`BypassGovernanceRetention` is used only to turn a governance lock into a stricter compliance lock.

## What is promised

1. **Every change is copied at least once.** It is tried again until it works, its rule is gone, or the operator drops the target.
2. **A copy's lock is never weaker than its source's.** It is sent in the same request as the data, and read back afterwards. If the destination has no locks, nothing is copied there and the change stays waiting.
3. **A lock is never shortened.** If somebody with the right to do so shortens or removes a retention at the source, the copy keeps the longer one. Only a legal hold follows both ways.
4. **Both sides agree** once the clusters can reach each other and the source has been quiet for long enough, except for what is listed under [Limits](#limits).
5. **A write by somebody else at the destination is never replaced unseen.** Every write has a condition on what was there. The next change at the source does replace it, and it stays as an old version.

It works after the fact: a client's write doesn't wait for the copy. **If the source is lost, the changes that still waited are lost with it.** `replicate_oldest_ms` says how far behind the copy is.

## What is copied

| Change | Copied |
|---|---|
| New objects and versions | Yes: data, headers, tags, locks, and a checksum if there is a full one |
| Tags, retention, legal hold | Yes, also of old versions |
| Delete markers | If the rule says so (`DeleteMarkerReplication`), or has no `Filter`. Never by a rule with tags |
| Deletes of one version | If the rule says so (`DeleteReplication`). If the copy is locked, it stays, and is counted as skipped |
| Objects with a customer's key | No. s0 doesn't have the key. They are counted as skipped |
| Objects encrypted by s0 | Yes. They are opened here and sent through TLS. The destination encrypts them its own way |
| Objects that were there before the rule | No |
| Copies that arrived from another cluster | No, so two clusters may copy to each other's buckets without a loop |

ETags stay the same, except for large objects that were uploaded in one piece or in parts above 64 MiB, and where either side encrypts.

## How it works

- **Events.** `Meta` stores an event with each change, in the same log entry. The leader reads them and tells `Meta` how far all of them are done. A new leader starts from there.
- **One key, one line.** Changes of a key go to a destination one after another. Up to 8 keys are copied at once to each target.
- **The present counts.** For an event, the actor looks up the version as it is now, asks the destination with `HEAD`, and decides. So repeating an event is harmless.
- **The mark.** Each copy has the header `x-amz-meta-s0-source`: the source bucket, the version's place in the source's log, the bucket and key it was made for, and the version ID. An older change never replaces a newer copy. After a metadata restore, all new copies count as newer.
- **Conditions.** `If-None-Match: *` for a new key, otherwise `If-Match` with the ETag that `HEAD` gave. If it fails, the actor looks again.
- **Requests without an answer** may still arrive. A key waits 90 seconds after one, and a new leader waits as long before its first request. A condition alone isn't enough here: content may repeat, and with it the ETag.
- **Large objects** go in parts, those of the source if possible. At most 64 MiB of bodies are in memory, or one part if it is larger.

## Limits

- **One way.** Two clusters may copy to each other, but if both change the same key, they may end up different.
- **After a new leader, an old state may show for a moment** if the destination's key was deleted meanwhile: the older change is copied again, and then the delete.
- **A version may be there twice** at the destination after a lost answer with an old version of the same key, and its version IDs differ from the source's.
- **A version that is deleted at the source while its copy is locked stays** at the destination, also after the lock ends.
- **A write by somebody else at the destination stays the newest** until the source changes that key again.
- **An upload may stay unfinished** at the destination if the source's leader changes in the middle. A lifecycle rule there (`AbortIncompleteMultipartUpload`) removes it.
- **Headers have a limit of 2 KB.** An object whose own metadata fills it can't take the mark. It is tried again without end, once a minute.
- **The reason of a failure isn't shown to operators yet.** They see `replicate_failed` and `replicate_waiting` rise. The actor keeps the last reason in `trouble`.
- **50,000 waiting changes** are in memory. The others wait in `Meta`, also those for other targets. So one change that never works holds up the rest after 50,000 more.

## For the server

```blood
let a = replicate.Replicate.new(base.at(node, .Replicate), ring, state)   // the real `base.Cluster`. Send it `State` mail when that changes
for j in replicate.jobs(mut a) { .. }          // after each turn. Give each job to a thread that may wait
let d = replicate.work(j)                      // on that thread: up to 60 seconds and 64 MiB. Signs, so it uses the CPU too
replicate.finished(mut a, now, d, mut out)     // back on the actor's thread. `d` is a `notify.Done`
```

It needs the same layers as [event notifications](../src/notify/README.md), and `Meta`, `Blob` and `Log` on its own machine. `state.id` must be the cluster's real ID, because every copy is marked with it. A lost job is tried again after three minutes.

It reports `replicate_copied`, `_copied_bytes`, `_deleted`, `_failed`, `_skipped`, `_dropped`, `_waiting` and `_oldest_ms` once a second.

## What was tested

On 2026-12-24:

- **A model** (`model_tests.blood`): one key, four changes, late and lost requests, lost answers, new leaders, and a stranger who writes at the destination. Every state was tried. Nothing was lost, no copy went back or lacked its lock, and both sides agree in the end. All six planted mistakes are caught.
- **Two clusters in one process** (`replicate_tests.blood`): the real actor and the real S3 front ends, with stand-ins for metadata and blobs. This includes 60 random runs with lost, late and unanswered requests and new leaders. Four planted mistakes are caught. These runs are samples, not proofs.
- **A real s0 server** over HTTP on the same machine, by hand: 400 changes to 23 keys, with objects of up to 20 MB, locks, tags and deletes. Once undisturbed, and twice with the server killed (`kill -9`) four times. Data, ETags, types, locks and the number of tags were the same afterwards. The source's metadata and blobs were stand-ins.

- **A real source of three `s0` processes** on one machine, by the server's authors: 120 changes, with a process killed in between. All 40 keys were identical at the destination after about 90 seconds.

**Not tested:** real networks between machines or clusters, destinations over HTTPS, and destinations other than s0. Speed wasn't measured.

# Spike 08: S3 compatibility

**Date:** 2026-12-23

**Question:** Which Ceph S3 tests must s0 pass, does an unmodified MinIO compose file work on a rival, and how do rivals answer repeated requests?

**Status:** the rivals part is done. The AWS part has not started: it needs an account and the owner's approval.

## Result

**The named list is [required-tests.txt](08-s3-compatibility/required-tests.txt): 560 tests.** No rival passes all of them.

| Server | Required tests passed | Not tested |
|---|---|---|
| RustFS 1.1.0 | **495 of 560 (88%)** | 0 |
| Ceph RGW 20.2.0 | 424 of 523 (81%) | 37, encryption keys that need Vault |
| SeaweedFS 4.59 | 420 of 559 (75%) | 1 |
| MinIO 2025-10-15, its last release | 360 of 559 (64%) | 1 |
| Garage 2.6.0 | 220 of 559 (39%) | 1 |

*Measured.* The suite is newer than every server here, so some failures are features added since. Ceph 20.2.0 is also not Ceph's newest release. Don't publish these as a ranking.

- 298 tests pass on RustFS, Ceph, SeaweedFS and MinIO. **Those are the real baseline for s0's first server.**
- 21 required tests pass nowhere. They stay on the list, marked "check on AWS".
- Passes that needed a repeat or extra setup: Ceph 39, RustFS 47, SeaweedFS 30, MinIO 16, Garage 0. Most come from encryption setup.

### Where rivals are weak

| Area | RustFS | Ceph | SeaweedFS | MinIO | Garage |
|---|---|---|---|---|---|
| Listing | 77/77 | 77/77 | 75/77 | 71/77 | 63/77 |
| Object lock | 59/60 | 60/60 | 58/60 | 32/60 | 0/60 |
| Versioning | 31/32 | 27/32 | 29/32 | 27/32 | 0/32 |
| Conditional writes | 6/17 | 0/17 | 17/17 | 7/17 | 0/17 |
| Checksums | 19/19 | 9/19 | 8/19 | 3/19 | 0/19 |
| Bucket policy | 18/34 | 30/34 | 13/34 | 12/34 | 0/34 |
| Encryption | 111/130 | 49/93 | 59/130 | 50/130 | 34/130 |

Many MinIO object lock failures are only a different error code (400 where the suite wants 403). [results.tsv](08-s3-compatibility/results.tsv) has every test and server.

### Repeated requests

| Request sent again | Ceph | MinIO | RustFS | SeaweedFS | Garage |
|---|---|---|---|---|---|
| Complete a multipart upload | 200 | **404** | 200 | 200 | **404** |
| The same, after someone overwrote the object | 500 | 404 | 404 | 404 | 404 |
| The same, after someone deleted it | 500 | 404 | 404 | 404 | 404 |
| Abort a multipart upload | 404 | 204 | 404 | 404 | 404 |
| Create-only PUT (`If-None-Match: *`) | 412 | 412 | 412 | 412 | **200** |
| Replace PUT (`If-Match`) | 412 | 412 | 412 | 412 | **200** |
| DELETE | 204 | 204 | 204 | 204 | 204 |

- No server brought back old data or a deleted object.
- **A retried conditional write gets 412 even when the first try succeeded.** This supports rewording promise 9 to "reported as unknown".
- AWS [documents 404 `NoSuchUpload`](https://docs.aws.amazon.com/AmazonS3/latest/API/API_CompleteMultipartUpload.html) for an upload that was already completed. The Ceph suite expects 200 and isn't marked as failing on AWS. Only a real AWS test settles it.

### Races

40 rounds of 8 writers on one key. "Broken" means more than one writer was told it won.

| | Ceph | MinIO | RustFS | SeaweedFS | Garage |
|---|---|---|---|---|---|
| Create-only PUT | ok | ok | ok | ok | **broken, 40 of 40** |
| Replace-if-match PUT | not usable, see below | ok | ok | ok | **broken, 40 of 40** |
| Create-only multipart | **broken, 40 of 40** | ok | ok | ok | **broken, 25 of 40** |

These servers accept the condition and ignore it. That is worse than refusing it, because the client believes it is protected.

### Other surprises

- **MinIO hides objects.** With both `a` and `a/b` stored, both can be read but a listing shows only `a`.
- **Ceph 20.2.0 stored data that didn't match its CRC32, SHA-256 or CRC64NVME checksum** and returned 200. The other four refused it (SHA-256 tried on Ceph only).
- **Ceph 20.2.0 refuses `If-Match` with a quoted ETag**, which is the form it returns itself. Without quotes it works.
- **Ceph 20.2.0 crashes on a malformed form POST that carries no signature.** The suite already has a test for this (`test_post_action_malformed_attributes`), so Ceph knows. Useful for spike 9.
- **Ceph and MinIO ignore `If-Match` on DELETE** and delete the object anyway. So does Garage.
- **Four servers rename keys.** All but Ceph drop a leading slash, so `/lead` and `lead` are the same object. SeaweedFS also stores `a//b` as `a/b`.
- **Long names:** S3 allows keys of 1,024 bytes. Only Ceph and Garage accept that as one name with no slashes.
- **SeaweedFS edits the Ceph suite** in its own CI to accept its listing order for encoded names. The unedited tests fail here.

### MinIO compose files on RustFS

| File, unchanged | MinIO | RustFS 1.1.0 |
|---|---|---|
| Single machine, with a setup job that uses `mc` | Works | **Works**, including users, a public bucket and health checks. Metrics return 403 even with MinIO's "public" setting |
| [MinIO's own 4-machine file](https://github.com/minio/minio/blob/master/docs/orchestration/docker-compose/docker-compose.yaml) | Works | **Does not start** |

For both servers I removed one IPv6 line from the file's nginx settings, because this machine has no IPv6. RustFS stopped before that mattered.

The 4-machine file needed four changes, found one at a time:

1. Blank out `RUSTFS_VOLUMES`. The image adds its default `/data` to the command, which stops startup.
2. Set your own credentials. With the defaults, RustFS won't start more than one machine.
3. Turn off the check that disks are separate, for a test on one disk. MinIO doesn't stop here.
4. Run as root, or change the volumes' owner. The image runs as user 10001 and can't write to them.

After that it stored data on 8 disks, but Docker still reported it unhealthy, because the file's health check runs `mc`, which the image lacks. This corrects report 06, which says RustFS starts from an unchanged MinIO file. That holds for one machine only.

## Setup

- **Machine:** cloud VM, 4 virtual cores (Xeon 2.1 GHz), 15 GB memory, one virtual disk. No speed was measured.
- **Suite:** `ceph/ceph` at `b28cdfb7f19b`, folder `src/test/rgw/s3-tests`, with boto3 1.45.7 and Python 3.13.
- **Servers**, one machine each:
  - RustFS `sha256:2b7ab5b97481`, SeaweedFS `sha256:99e4fa17c0e5` and Garage `v2.6.0`, from Docker Hub
  - MinIO `RELEASE.2025-10-15T17-29-55Z`, built from source because Docker Hub no longer serves the image
  - Ceph 20.2.0 from Ubuntu 26.04, storing in memory. `quay.io`, which has the newest Ceph, is blocked here
- **Rules:** [RULES.md](08-s3-compatibility/RULES.md) was committed before the first full run. It also lists what I changed afterwards.
- **Randomness:** the suite uses random bucket names and has no seed.

To repeat it, start the servers, write a config for each (`setup/mkconf.py`), then:

```sh
run_suite.sh rustfs <suite folder> <config folder> <log folder>
summarize.py <log folder>
probe.py rustfs http://127.0.0.1:8002 rustfs.conf
```

`setup/` keeps the scripts as I ran them, with paths from this machine. The MinIO, RustFS, SeaweedFS and Garage start commands were typed by hand and are not all saved.

### How the tests were sorted

| Group | Tests | Meaning |
|---|---|---|
| Required | 560 | In README section 3 |
| Owner's choice | 168 | Standard S3 that the README doesn't mention |
| Out | 406 | Outside scope, Ceph-only, old signatures, or marked by the suite as failing on AWS |
| Later | 37 | Temporary credentials and web identity, which need more setup |
| Dropped | 7 | Can't work with today's boto3. s0 needs its own raw HTTP tests for these |

The sorting is automatic, by name and source. I read by hand only the tests that no server passed, so a few of the others may be in the wrong group.

## Decision

Proposed. The owner has not approved these.

1. Use `required-tests.txt` as s0's compatibility gate, with the 298 shared tests as the first milestone.
2. Replace "passes at least as many Ceph tests as each rival" (README section 13) with "passes every test on the named list". Counts depend on which tests are chosen.
3. Never accept a condition or checksum header and ignore it. Refuse what isn't supported.
4. Answer a repeated multipart completion with 200 while that upload's object is still current, and 404 after that. Three of five rivals do the first part, and clients retry it.
5. Treat keys as plain bytes: `a` and `a/b` can both exist, `/a` is not `a`, and names can fill all 1,024 bytes. Check on AWS what `..` should do.

**Rejected:** using RustFS's own list of implemented tests. It matches what RustFS supports, not what s0 promises.

**Architecture changes:** none to the layout. Decision 4 means the log must remember finished upload IDs for a while, which fits rule 4 in section 4 of the options page.

## Open questions

**For the owner**
- **ACLs:** 97 tests need them. AWS turns them off by default on new buckets, and MinIO supports almost none. I suggest leaving them out.
- **AWS-style IAM API:** 68 tests. I suggest deciding this with spike 9.

**For AWS** (small, needs approval)
- The tests marked "check on AWS" in the list
- Repeated multipart completion: right away, after an overwrite and after a delete
- A part number past the end: Ceph, RustFS and Garage say 400, MinIO and SeaweedFS say 416

**Not done:** recorded traffic from the AWS CLI, rclone, restic, Spark and Terraform, and migration from rivals. Both are in the README's original spike 6.

**Reopen if:** AWS disagrees with the list, or a rival ships a major release.

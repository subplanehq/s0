# Spike 9: security

**Date:** 2026-12-23

**Question:** What type of flaw has been published against RustFS, SeaweedFS and MinIO, what invariant does each break, and does s0's design have an answer and a test for each? (README spike 7; options page spike 9.)

**Setup:**
- Host: 4 vCPU, 15 GB RAM, kernel 6.18 (this cloud machine). Full capture: `code/09-security/env.md`.
- Rivals started locally — nothing was run against s0, which has no server yet:
  - RustFS 1.1.0 (`rustfs/rustfs:latest`, digest `sha256:2b7ab5b9…`) on `:9100`.
  - SeaweedFS 4.59 (`chrislusf/seaweedfs:latest`, digest `sha256:99e4fa17…`) on `:9200`.
  - MinIO `RELEASE.2025-10-15T17-29-55Z` — its archived **final** release — built from source, single-node single-drive, on `:9300`.
- Each server was given a root key (`s0admin`) and three restricted users: `probeuser` (GetObject+PutObject on `probe-a/*`), `probe2` (full S3 on `probe-a` only), `probeip` (GetObject on `probe-a/*` with an `aws:SourceIp` condition). Policy JSON and the `mc admin` / `weed shell s3.configure` commands are in "Reproducing the fixtures" below.
- Advisory data: GitHub Security Advisories + the OSV export (`osv-vulnerabilities.storage.googleapis.com`) + RustFS's in-repo advisory→test map. Counts 2026-12-23: RustFS ≈53, SeaweedFS ≈58, MinIO ≈27.
- Tooling: Blood 0.0.19 installed and smoke-tested (`blood new/test/run` green); the harness itself is Python + boto3, since spike 9's job is to attack rival S3 servers over the wire, not to build s0 code.
- Harness: `code/09-security/harness.py` (disposable spike code). Raw results: `code/09-security/results.json`. Full flaw-type catalog: `09-security-flaw-catalog.md`.

**Result (measurement against the pass mark):**

Pass mark — "one test for each type of flaw published against RustFS, SeaweedFS and MinIO."

- **Flaw taxonomy built:** ~40 flaw types across six families (tenant isolation / path traversal; signature & auth bypass; authorization scope; object lock & retention; integrity & confidentiality; availability & SSRF), each mapped to the advisories that share its root cause, the s0 invariant it breaks, and a test. Full table in `09-security-flaw-catalog.md`.
- **15 types exercised now** over the S3 API against all three rivals. The remaining types need surfaces this one machine doesn't give (internode gRPC, OIDC/STS, web console, erasure across ≥4 drives, admin credential-minting) and are catalogued with the reason and the s0 suite that should hold them.
- **Result counts** (PASS = invariant upheld, FAIL = vulnerable, SKIP = feature absent):
  - RustFS 1.1.0 — **15 PASS**.
  - SeaweedFS 4.59 — 13 PASS, **2 FAIL**.
  - MinIO final — 13 PASS, **1 FAIL**, 1 SKIP (no SSE-C).

Three live findings (reproductions against the shipped rival, not new research):

| Flaw type | Server | Detail |
|---|---|---|
| F-RETENTION-NO-LOCK | SeaweedFS 4.59 | `CVE-2026-158713` (published 2026-12-23, fixed 4.60). COMPLIANCE retention accepted on a versioning-only bucket, version then deletable. |
| F-SSE-C-ETAG-LEAK | SeaweedFS 4.59 | SSE-C object ETag equals the plaintext MD5 — a content-recovery oracle for any identity with `ListBucket`. |
| F-SOURCEIP-SPOOF | MinIO final | `X-Forwarded-For`/`X-Real-IP` trusted as `aws:SourceIp`. Cross-checked: policy-IP spoof flips to allow, wrong-IP stays denied. MinIO's "trusted proxy" default; RustFS closed the same as CVE-2026-21862. s0's §5.10 rule is the stricter one and the test encodes it. |

**Decision:**
- Adopt the catalog as s0's **threat-model regression suite**. Every flaw type is a test s0 must `PASS` before exposure to an untrusted network; the pass bar is `FAIL = 0`, `SKIP` only for out-of-scope features (README §3).
- Record six structural invariants in `threat-model.md` (four already named in options F3, two added by this spike): one authorization point per request; keys are never paths; mutual machine identity with no default secrets; Object Lock enforced where metadata commits and failing closed; signed-envelope integrity (no `x-amz-*` header outside `SignedHeaders`, no unsigned auth mode); and trust no client-supplied forwarding header except from a configured trusted proxy.
- Keep spike 9 **open** until s0 has a server: the 15 exercised types must then run against s0 as a fourth target, and the ~25 catalogued-only types need their surfaces built and tested. The 72-hour-per-parser fuzzing pass mark (README spike 7) is untouched here and remains outstanding.

**Rejected:**
- Writing the harness in Blood. Blood 0.0.19 is installed and green, but spike 9 attacks external S3 servers over HTTP; boto3 + a raw SigV4 signer is the right tool and keeps the disposable spike code small. The invariants, not the harness language, are the deliverable.
- A single "auth" mega-test. One test per flaw type is the pass mark and keeps each invariant independently pinned (RustFS's own advisory→test discipline, which 1.1.0's clean sweep reflects, is the model).
- Treating advisory counts as a safety ranking — they track scrutiny too, so the catalog groups by root cause instead.

**Architecture changes:** none to §5 beyond confirming options F3. This spike supplies the content for `threat-model.md` and the authorization-structure requirement (a single pre-handler authorization point) that spikes 3 and 7 depend on.

**Reopen if:** s0 gains a server (run the 15 against it); a new flaw type is published against a rival that no existing invariant covers; or the trusted-proxy / signed-header model in §5.10 changes.

## Reproducing the fixtures

Restricted-user policies used by the harness (identical JSON on RustFS and MinIO via `mc admin policy create`; equivalent `weed shell s3.configure -actions=…` on SeaweedFS):

- `probeuser` — `s3:GetObject`, `s3:PutObject` on `arn:aws:s3:::probe-a/*`.
- `probe2` — `s3:*` on `arn:aws:s3:::probe-a` and `arn:aws:s3:::probe-a/*` (so multipart works within one bucket while `probe-b` stays denied).
- `probeip` — `s3:GetObject`, `s3:PutObject` on `arn:aws:s3:::probe-a/*` with `Condition: {IpAddress: {aws:SourceIp: 203.0.113.9/32}}`.

Root creates `probe-a`, `probe-b`, a `probe-b/victim` object (the cross-tenant target), and a `probe-a/mine` object. Full setup commands are in `code/09-security/README.md` and the harness `seed()`.

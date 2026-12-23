# Spike 9 — Rival security-flaw catalog and regression tests

**Date:** 2026-12-23
**Scope:** spike 9 / README spike 7. "One test for each type of flaw published against RustFS, SeaweedFS and MinIO," plus the design answer s0 owes each type (options page F3, README §4 promises, §5.10).

This catalog is the **threat-model regression suite**. Each row is a *type* of flaw, not a single CVE: the published advisories that share a root cause are grouped, the invariant they broke is stated as a checkable rule, and a test guards it. Fifteen types are exercised now by `docs/spikes/code/09-security/harness.py` against locally started rivals (spike code, disposable). The rest are catalogued with why they can't run on this one machine and what s0 must do to test them.

All advisory facts were taken from GitHub Security Advisories and the OSV export (`osv-vulnerabilities.storage.googleapis.com`, GIT/Go/crates.io/Bitnami feeds, 2026-12-23) plus RustFS's own in-repo advisory-to-test map (`.agents/skills/security-advisory-lessons`, `docs/testing/security-regressions.md`). Counts checked 2026-12-23: **RustFS ≈53**, **SeaweedFS ≈58**, **MinIO ≈27** published advisories. Advisory counts track scrutiny as much as safety, so they do not rank the projects.

## How to read a result

A test is an **attack attempt**. `PASS` = the server upheld the invariant (attack blocked); `FAIL` = the invariant is broken on the running version (vulnerable); `SKIP` = the feature is absent or not exercisable on a single node. These are **s0's** regression tests: s0 must `PASS` every one before it is exposed to an untrusted network. Running them against rivals validates that the test actually fires, and records which rival versions still carry the flaw.

Versions under test: RustFS 1.1.0 (`:9100`), SeaweedFS 4.59 (`:9200`), MinIO `RELEASE.2025-10-15T17-29-55Z`, its archived final release, built from source (`:9300`, single-node single-drive). See `code/09-security/env.md`.

## Flaw-type families and the s0 invariant each one tests

### A. Tenant isolation / path traversal — *keys never become paths* (options F3)

| ID | Flaw type | Representative advisories | Invariant s0 must hold | Test | Result R / S / M |
|---|---|---|---|---|---|
| F-COPYSRC-TRAVERSAL | `..` in `X-Amz-Copy-Source` resolves into another bucket | SeaweedFS CVE-2026-55874 | A copy source is `(bucket, key)` evaluated against the caller's grant on the **source** bucket; `..` is a literal key byte, never a path step | `a_copysrc_traversal` | PASS / PASS / PASS |
| F-DELETE-BODY-TRAVERSAL | `..` in `DeleteObjects` **request-body** keys deletes across buckets (URL middleware only checked the path) | SeaweedFS CVE-2026-58372 | Body keys pass the same authorization and normalization as URL keys | `a_delete_body_traversal` | PASS / PASS / PASS |
| F-URL-PATH-TRAVERSAL | `..` in the request URL survives routing (`SkipClean(true)`) and lands in another bucket | SeaweedFS CVE-2026-54917/58372; MinIO CVE-2023-28433 (`\` on Windows) | The object key the router captures is the key the authorizer sees and the store writes | `a_get_url_traversal` | PASS / PASS / PASS |
| F-UPLOADPARTCOPY-CROSS | `UploadPartCopy` / `CopyObject` copies from a source bucket the caller cannot read | RustFS CVE-2026-39360, CVE-2026-45042 | Copy-source read is authorized against the source bucket, independently of destination write | `a_uploadpartcopy_cross` | PASS / PASS / PASS |
| F-SNOWBALL-TRAVERSAL †| tar/zip auto-extract writes entries with `..` across buckets | RustFS CVE-2026-49991; MinIO CVE-2026-40344 (snowball) | Extracted entry names are validated as object keys before placement; wildcard IAM matches the cleaned key | not run — needs snowball/extract API | — |

### B. Signature & authentication bypass — *every request authenticated* (README §4.8)

| ID | Flaw type | Representative advisories | Invariant | Test | R / S / M |
|---|---|---|---|---|---|
| F-SIG-UNSIGNED-TRAILER | `STREAMING-UNSIGNED-PAYLOAD-TRAILER` path skips signature verification; a valid access key + any/no secret writes objects | MinIO CVE-2025-31489, CVE-2026-40344, CVE-2026-41145 | Every mutating request carries a signature that verifies against the secret; the unsigned-trailer mode still authenticates the request envelope | `b_unsigned_trailer` (resigns with the **wrong** secret) | PASS / PASS / PASS |
| F-SIG-UNSIGNED-HEADER | An `x-amz-*` header absent from `SignedHeaders` is honored; an unsigned `x-amz-copy-source` turns a presigned PUT into a cross-bucket copy | MinIO CVE-2026-97731; RustFS GHSA-g8w9-qw9q-fghr, GHSA-xm99-m3gq-83g8 | Any `x-amz-*` header that arrives but is not in `SignedHeaders` is rejected, never applied | `b_unsigned_extra_header` | PASS / PASS / PASS |
| F-SOURCEIP-SPOOF | `X-Forwarded-For` / `X-Real-IP` is trusted as `aws:SourceIp`, so a client spoofs an IP-allowlist | RustFS CVE-2026-21862 | Client address for policy is the observed peer; forwarding headers are trusted **only** from a configured trusted proxy (README §5.10) | `b_sourceip_spoof` (policy-IP spoof flips to allow, wrong-IP stays denied) | PASS / PASS / **FAIL** |
| F-HARDCODED-TOKEN †| Internode/gRPC auth uses a hardcoded or default-fallback shared secret | RustFS CVE-2025-68926, CVE-2026-45039 | Each machine has its own identity; internode auth fails closed with no default secret (README §5.10) | not run — needs the internode protocol, not the S3 API | — |
| F-JWT-ALGCONF †| OIDC JWT algorithm confusion / shared-secret signing lets a token be forged | MinIO CVE-2026-33322; RustFS GHSA-m77q (by-design, pinned) | Token signature algorithm is pinned; STS tokens are not signed with a guessable shared secret | not run — needs OIDC/STS wiring | — |
| F-OIDC-TRUST †| `AssumeRoleWithWebIdentity` ignores the role trust policy (`defaultEffect: Allow`) | SeaweedFS CVE-2026-77298, GHSA-5vhw-52xr-8x4j | A web-identity assumption is denied unless a trust policy explicitly allows it | not run — needs OIDC IdP | — |
| F-SFTP-AUTH †| SFTP accepts an empty password, or trusts an SSH key when the user has none set | SeaweedFS CVE-2026-133464; MinIO CVE-2025-27414 | Alternate-protocol logins fail closed when no credential is configured | not run — SFTP frontend off | — |

### C. Authorization scope & policy evaluation — *one authorization point every request passes* (options F3)

| ID | Flaw type | Representative advisories | Invariant | Test | R / S / M |
|---|---|---|---|---|---|
| F-VERSION-ACTION-READ | A version-specific read authorizes the non-version action (`s3:GetObject` instead of `s3:GetObjectVersion`) | RustFS CVE-2026-73265, GHSA-cfg2-xgc3-f74c | Version and current-object actions are distinct; a `?versionId=` read requires the version action | `c_version_action` | PASS / PASS / PASS |
| F-BUCKETCONFIG-VIA-WRITE | An object-scoped Write grant changes bucket configuration (versioning/CORS/policy) via a query parameter | SeaweedFS GHSA-8rrx-349w-6396 | Bucket-configuration actions require their own bucket-level grant, never an object-write grant | `c_bucketconfig_via_write` | PASS / PASS / PASS |
| F-ANON-LIST-FALLBACK | Anonymous `ListObjectVersions` falls back to an `s3:ListBucket` path that skips `RestrictPublicBuckets` | RustFS CVE-2026-73290 | Every list variant reaches the same public-access gates as a direct grant | `c_anon_list` | PASS / PASS / PASS |
| F-POST-POLICY †| POST Object form uploads skip bucket-policy / POST-policy-condition evaluation | SeaweedFS CVE-2026-133463; RustFS CVE-2026-27607; MinIO CVE-2026-156782 | POST uploads pass the identical policy check as PUT, and enforce `content-length-range`, `starts-with`, `Content-Type` | partial — see note 1 | — |
| F-COND-KEY-SPOOF †| Request headers populate server-derived IAM condition keys (`userid`, `groups`, `jwt:*`) | RustFS CVE-2026-73286, CVE-2026-73289 (negated-condition transpose) | Server-derived condition keys come only from the authenticated identity, never from request headers | not run — needs condition-keyed policies per server | — |
| F-PRIVESC-INHERIT †| New access keys / service accounts inherit admin, or are parented to root, or a session sub-policy is bypassed via a "deny-only" check | MinIO CVE-2024-24747, CVE-2024-55949, CVE-2025-62506; RustFS CVE-2026-22042/22043, CVE-2026-73284 | A derived credential's effective policy is the intersection of parent and session policy; it can never exceed the parent | not run — needs admin credential-minting APIs | — |
| F-ENDPOINT-AUTH †| Admin endpoints (metrics, profiling, notification targets) require only authentication, not admin authorization | RustFS CVE-2026-55838 (metrics), CVE-2026-45044 (profiling), CVE-2026-40937 (webhooks) | Every admin route is gated by a specific admin action, not by authentication alone | not run — admin API surface | — |

### D. Object lock, retention & versioning — *locks hold; no early deletion* (README §4.6, §4.7)

| ID | Flaw type | Representative advisories | Invariant | Test | R / S / M |
|---|---|---|---|---|---|
| F-GOVERNANCE-DELETE | A GOVERNANCE-retained version is deleted without the bypass header / permission | MinIO CVE-2023-25812 | A retained version is deletable only with both the bypass header and the bypass permission | `d_governance_delete` | PASS / PASS / PASS |
| F-RETENTION-NO-LOCK | COMPLIANCE retention is accepted on a versioning-only bucket (no Object Lock config) and then **not** enforced | SeaweedFS CVE-2026-158713 (published 2026-12-23) | Retention is refused unless Object Lock is configured, or, if accepted, is fully enforced | `d_retention_without_lock` | PASS / **FAIL** / PASS |
| F-LOCK-FORCE-DELETE †| Force-deleting a bucket destroys COMPLIANCE-retained objects | RustFS GHSA-28w4-rp2p-636w | Bucket deletion refuses while any retained object remains | not run — see note 2 | — |
| F-LOCK-FAIL-OPEN †| Object Lock is treated as absent when bucket metadata can't be read | RustFS CVE-2026-73288 | Unreadable lock state fails **closed** (deny), never open | not run — needs fault injection | — |
| F-VERSION-OVERWRITE †| `PutObject ?versionId=` overwrites an existing version without `DeleteObjectVersion` | RustFS GHSA-gjph-xcgw-4p7w; SeaweedFS CVE-2026-158712 (multipart part keys) | A write never silently replaces a historical version without the version-delete grant | not run — needs versioned-overwrite fixtures | — |

### E. Data integrity & confidentiality — *no silent corruption; honest metadata* (README §4.5)

| ID | Flaw type | Representative advisories | Invariant | Test | R / S / M |
|---|---|---|---|---|---|
| F-SSE-C-ETAG-LEAK | An SSE-C object's ETag is the plaintext MD5, a content-recovery oracle for anyone with `ListBucket` | RustFS GHSA-wqmc-vjgv-jrpw; noted for s0 in report 06 §2.6 | SSE-C / SSE-KMS ETags are never the plaintext MD5 | `e_sse_c_etag` | PASS / **FAIL** / SKIP (no SSE-C) |
| F-ANON-COND-INFOLEAK | Anonymous conditional GET (`If-Modified-Since`) leaks existence / `Last-Modified` / ETag before the anon-access check | MinIO CVE-2024-36107 | Conditional headers are evaluated only after access is authorized | `e_anon_cond_infoleak` | PASS / PASS / PASS |
| F-SSE-METADATA-INJECT | Client-supplied internal SSE / replication headers are mapped to server metadata, making objects permanently unreadable | MinIO CVE-2026-34204 | Internal (`x-*-internal-*`) metadata is never populated from a client header | `e_sse_metadata_inject` | PASS / PASS / PASS |
| F-SHARD-SWAP †| A valid shard from another object is served as 200 with wrong bytes | RustFS rustfs#9820 (report 06 F6) | Object version, part and shard index are bound into every shard checksum from format v1 | not run — needs erasure coding across ≥4 drives | — |
| F-SECRET-IN-LOG †| Shared secrets / signatures / session tokens written to logs | RustFS CVE-2026-22782, CVE-2026-45040 | Secrets never reach any log (README §5.10) | not run — code-level / log inspection | — |

### F. Availability & SSRF †(not run here)

| ID | Flaw type | Representative advisories | Invariant | Why not run |
|---|---|---|---|---|
| F-CSV-OOM | S3 Select CSV reads an unbounded line into memory | MinIO CVE-2026-39414 | Parser inputs are bounded; a line/row cap is enforced | S3 Select out of scope (README §3); would risk an OOM on the shared host |
| F-GRPC-PANIC | Malformed gRPC body panics the handler (DoS) | RustFS CVE-2025-69255 | Internode decoders return errors, never panic, on malformed input | needs the internode gRPC port |
| F-SSRF-FETCH | A server-side fetch RPC reaches loopback / cloud metadata and reads the response back | SeaweedFS CVE-2026-73080 | No RPC fetches a caller-supplied URL without authentication + SSRF allowlist | needs the volume-server RPC |
| F-STORED-XSS | Console preview modal / response-header override stores XSS | RustFS CVE-2026-27822; SeaweedFS GHSA-54j8-2gxc-wr9h | Console escapes stored values; response-override headers are not applied to anonymous requests | needs the web console |
| F-KEEPALIVE-DOS | Anonymous keep-alive connections exhaust the server | MinIO CVE-2022-31028 | Anonymous connections are bounded | load-shape test, needs a stable 8 h window |

† = catalogued, not exercised by the current harness.

## Notes

1. **F-POST-POLICY** is partly covered: the baseline (`probeuser` restricted to `probe-a`) already proves POST-to-a-denied-bucket is refused on all three. The *advisory-specific* form — a POST that satisfies a top-level allow but names a denied key, or skips `content-length-range` — needs per-server presigned-POST construction and is left for the s0 implementation suite. SeaweedFS CVE-2026-133463 (POST skips bucket policy entirely) is fixed in the 4.59 under test.
2. **F-LOCK-FORCE-DELETE** needs an admin "force delete bucket" path that the standard S3 API does not expose; it belongs in the s0 admin-API test suite.

## The three live findings (rival versions under test)

These are reproductions against the running rival, not new research. They show the tests fire and that recent advisories are still open in shipped builds.

- **SeaweedFS 4.59 — F-RETENTION-NO-LOCK** (`CVE-2026-158713`, published 2026-12-23, fixed in 4.60): COMPLIANCE retention is accepted on a versioning-only bucket and the version is then deletable. Reproduced: `put_object_retention(COMPLIANCE)` succeeded on a bucket with no Object Lock config, and `delete_object(VersionId=…)` then removed it.
- **SeaweedFS 4.59 — F-SSE-C-ETAG-LEAK** (RustFS-class GHSA-wqmc): the ETag returned for an SSE-C object equals the plaintext MD5, usable as a content-recovery oracle by any identity with `ListBucket`.
- **MinIO `RELEASE.2025-10-15` — F-SOURCEIP-SPOOF**: MinIO's default trusts `X-Forwarded-For`/`X-Real-IP` as `aws:SourceIp`. Cross-checked: a request from loopback spoofing the policy's allowed IP is **allowed**, while a wrong spoofed IP stays denied — so the header, not the peer, decides. This is MinIO's documented "behind a trusted proxy" default rather than a filed CVE; RustFS closed the same behavior as CVE-2026-21862. **s0's invariant (README §5.10) is the stricter one** and the test encodes it: forwarding headers are trusted only from a configured trusted proxy.

RustFS 1.1.0 upheld all 15 — consistent with its published advisory-to-regression-test discipline.

## What s0 owes (design answers, for `threat-model.md`)

Every family above reduces to the four structural answers the options page (F3) already names, plus two this spike adds:

1. **One authorization point** every request passes, before any handler — covers families A, B, C, and the alternate-protocol and endpoint-auth bypasses.
2. **Keys are never paths.** Object keys are opaque bytes; `..`, `//`, `\`, and dot-segments are literal key content, validated once, never resolved against a filesystem — covers family A.
3. **Mutual machine identity, no default secrets** — covers F-HARDCODED-TOKEN, F-SECRET-IN-LOG, and the internode families.
4. **Object Lock enforced where metadata commits**, failing closed on unreadable state — covers family D.
5. **Signed-envelope integrity** (added): every `x-amz-*` header that affects the request must be inside `SignedHeaders`; no "unsigned" mode skips request authentication — covers family B's signature rows.
6. **Trust no client-supplied forwarding header** unless it arrives from a configured trusted proxy; derive identity/IP condition keys only from the authenticated peer — covers F-SOURCEIP-SPOOF, F-COND-KEY-SPOOF.

## Running the suite

```sh
# start the three rivals locally (Docker for RustFS/SeaweedFS; MinIO single-drive from source), then:
cd docs/spikes/code/09-security
python3 harness.py            # prints a PASS/FAIL/SKIP line per flaw per server
python3 -c "import json,harness; json.dump(harness.run_all(),open('results.json','w'),indent=1)"
```

The harness is spike code and is intentionally disposable. When s0 has a server, point `SERVERS` at it and add it as a fourth target; the pass bar is **FAIL = 0, SKIP only for out-of-scope features**.

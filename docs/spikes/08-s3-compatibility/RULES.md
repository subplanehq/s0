# Spike 08 rules, fixed before the first full run

Written 2026-12-23, after three smoke tests per server and before any full run. The owner has not approved these marks.

1. **Suite:** `src/test/rgw/s3-tests` in ceph/ceph at `b28cdfb7f19b`, unchanged. One plugin (`s0plug.py`) lets cleanup work on servers without `ListObjectVersions`.
2. **Servers:** the newest release I could get of MinIO, RustFS, SeaweedFS, Garage and Ceph RGW, each on one machine.
3. **Scope:** `classify.py` assigns each test to a group from its markers and source, never from results.
   - `required`: named in README section 3.
   - `choice`: standard S3, but the README doesn't say whether s0 has it. The owner decides.
   - `later`: in scope, but needs a service that isn't set up here.
   - `out`: outside README scope, specific to Ceph, or marked by the suite as failing on AWS.
4. **Pass:** the test passes in the parallel run, or in one rerun alone. Tests that needed the rerun are reported as unstable. Cleanup errors after a passed test do not count as failures, but are reported.
5. **Setup problems** (missing key server, account or fast clock) are "not tested", never a pass or a failure.
6. **A required test no server passes** must be read by hand before it stays on the list.
7. **Marks I propose:** every required test is run on at least one server, and each one no rival passes has a written reason. Rival scores are measurements and have no pass mark.

## Changed after the first attempt

I saw partial results before making these changes. None of them edits a test or its assertions.

- **New bucket prefix for every test.** On MinIO, one bucket that couldn't be deleted made 219 later tests fail during setup.
- **Browser upload tests that sign with HMAC-SHA1** moved to `out`, with the other Signature V2 tests.
- **Second servers with keys set up:** MinIO with TLS and a key, RustFS and SeaweedFS with local keys. MinIO refuses customer keys without TLS.
- **Fresh servers for the Ceph and SeaweedFS repeats.** SeaweedFS had run out of volumes, and a failed Ceph test had left a policy that blocked a test user. These repeats ran three at a time, not alone.
- **Hand review** of required tests no server passed (rule 6). `hand-review.tsv` lists each decision.

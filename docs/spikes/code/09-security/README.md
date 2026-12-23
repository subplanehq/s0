# Spike 9 security harness — DISPOSABLE spike code

Defensive S3 regression tests for spike 9. Each check in `harness.py` is an attack
attempt that encodes an invariant a published RustFS / SeaweedFS / MinIO flaw broke;
`PASS` = invariant upheld, `FAIL` = vulnerable, `SKIP` = feature absent. See
`../../09-security-flaw-catalog.md` for the full flaw-type catalog and the s0 design
answers. This code is a spike: it is not part of the engine and must not grow into it.

## Set up the three rivals locally (nothing runs against s0 — it has no server yet)

    # RustFS 1.1.0 and SeaweedFS 4.59 via Docker:
    docker run -d --name rfs -p 127.0.0.1:9100:9000 \
      -e RUSTFS_ACCESS_KEY=s0admin -e RUSTFS_SECRET_KEY=s0-local-test-secret rustfs/rustfs:latest
    printf '%s' '{"identities":[{"name":"admin","credentials":[{"accessKey":"s0admin","secretKey":"s0-local-test-secret"}],"actions":["Admin","Read","Write","List","Tagging"]}]}' > /tmp/s3.json
    docker run -d --name sw -p 127.0.0.1:9200:8333 -v /tmp/s3.json:/etc/s3.json \
      chrislusf/seaweedfs:latest server -s3 -s3.config=/etc/s3.json -dir=/data -ip.bind=0.0.0.0
    # MinIO: build its final release from source and run single-node single-drive on :9300
    # (RELEASE.2025-10-15T17-29-55Z; the repo is archived).

Then create the restricted users each test needs — `probeuser` (GetObject+PutObject on
`probe-a/*`), `probe2` (full S3 on `probe-a` only), `probeip` (GetObject on `probe-a/*`
with an `aws:SourceIp` condition) — with `mc admin` (RustFS, MinIO) and `weed shell`
`s3.configure` (SeaweedFS). Policy JSON and commands are in the spike decision record
`../../09-security.md`.

## Run

    python3 harness.py                 # one line per flaw per server
    python3 harness.py rustfs          # single server
    python3 -c "import json,harness; json.dump(harness.run_all(),open('results.json','w'),indent=1)"

Needs: `pip install boto3 requests`.

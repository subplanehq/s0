# Tests from the outside

They start a real `s0 server --memory` on this machine and use it as clients do. Nothing here talks to AWS or to any other server.

```sh
tests/run.py                   # everything
tests/run.py s3 -k versioning  # only tests or areas with this in their name
tests/run.py --data               # with the data on disk instead of in memory
tests/run.py --cluster            # against three processes that form a cluster on this machine
tests/run.py --help
```

The first run fetches the Python packages and the Ceph suite into `~/.cache/s0-tests`. Later runs of everything take a few minutes. Logs of the last run are in `~/.cache/s0-tests/last`; `s3-failures.md` there gives each failure with its reason.

| Part | What it does | Must be |
|---|---|---|
| `s3` | The [560 required tests](../docs/spikes/08-s3-compatibility/required-tests.txt) of the Ceph suite, unchanged | No failure that isn't in [known-failures.txt](s3/known-failures.txt) |
| `security` | Attacks that worked on RustFS, SeaweedFS or MinIO, and a few more. Each has a control that shows the attack would have been seen. See [threat-model.md](../docs/threat-model.md) | No failure |
| `planted.py` | Not a part of `run.py`: breaks s0 on purpose and checks that `security` notices | Every mistake caught |
| `clients` | aws, mc, rclone, restic, s3cmd and boto3 doing their usual work | No failure |

The exit status is 0 only if that holds, the server survived, and its log holds neither a trap nor the root secret.

## Known failures

A test in `known-failures.txt` may fail. If one starts to pass, the run says "fixed". After fixing or accepting something, write the list again with `tests/run.py s3 --accept` and commit it.

## How failures are counted

- A failed test gets a second try, as other servers did in spike 8. "Passed only when repeated" counts as passed and is printed, because for s0 it points to a race.
- `test_list_buckets_paginated` wants an account without buckets, so it gets a server of its own.
- The runner is in Python because the Ceph suite and most clients are.

`clients` uses the programs it finds in `~/.cache/s0-tests/bin` and in the path, and says which ones it skipped.

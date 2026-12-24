# Watching s0: health, metrics and the audit log

**Date:** 2026-12-24
**Status:** works in `s0 server`. Tried on one machine and on four processes of one machine, not on a real network.

## Health

No key is needed. The answer is `yes` or `no`, and nothing more.

| Address | 200 when | Otherwise |
|---|---|---|
| `/s0/health/live` | the process answers | no answer |
| `/s0/health/ready` | this machine can serve clients: its gateway reports, its log is sound, and it is a member | 503 |
| `/s0/health/cluster` | a majority of the voters is up | 503 |
| `/s0/health/cluster?maintenance=true` | one more machine may stop: all are up, none was told to stop, and no data is moving | 412 |

`/minio/health/live`, `/ready` and `/cluster` answer the same.

**"Ready" ignores other machines on purpose.** `operations.md` says that a machine is ready only when the next one may stop. If `ready` meant that, one dead machine would make a load balancer or Kubernetes take all the others out of service too. For upgrades, ask `cluster?maintenance=true`, or use `s0 machine stop`, which refuses when it isn't safe.

**A machine that dies counts as up for 10 more seconds.** Scripts that stop machines without `s0 machine stop` have to wait at least that long before they ask about the next one.

`s0 health [live|ready|cluster]` asks from a container that has no `curl`.

## Metrics

`/s0/metrics`, in the text format of Prometheus. It needs the bearer token that the server got in `S0_METRICS_TOKEN`. **Without that setting, everybody is refused.**

```yaml
scrape_configs:
  - job_name: s0
    metrics_path: /s0/metrics
    authorization: { credentials_file: /etc/prometheus/s0-token }
    static_configs: [{ targets: ["s0-1:9000", "s0-2:9000", "s0-3:9000"] }]
```

Each machine reports for itself. Worth an alert:

| Metric | When |
|---|---|
| `s0_ready` | 0 |
| `s0_raft_broken`, `s0_raft_doubt` | 1 |
| `s0_raft_checkpoint_gone` | 1 for over a minute: this machine has no metadata to work with. If all voters say so, nobody can lead, and the cluster needs a [restore](operations.md) |
| `s0_cluster_machines{state="down"}`, `s0_cluster_disks{state="out"}` | above 0 |
| `s0_cluster_groups_moving` | above 0 for hours |
| `s0_repair_unreadable_blobs_total` | goes up: objects can't be read until disks come back |
| `s0_blob_wrong_shards_total`, `s0_repair_bad_shards_total` | goes up |
| `s0_events_oldest_milliseconds` | keeps growing: a target is down, see `s0 target list` |
| `s0_report_age_seconds` | above 30: a part of s0 hangs |

There are no latency metrics yet, because no part reports times.

## Audit log

One JSON object per line, in `audit/audit.log` in the first data folder. Only the owner can read it.

```json
{"at":"2026-12-24T03:59:00.123Z","who":"ann","action":"GetObject","resource":"/b/k","status":403,"peer":"10.0.0.9"}
```

- It holds operator commands, user and key changes, and refused requests. Ordinary reads and writes are not in it.
- **No query, header or body is ever written,** because secrets are there. A signature that a broken client puts into the path is cut off.
- At most 200 refusals a second get a line. The rest are counted in a line `audit.skipped`, so a flood can't hide what was done.
- A file turns over at 64 MiB, and 10 are kept. Copy them elsewhere to keep more.
- Lines are written once a second, so a crash can lose the last second.
- `peer` is the proxy's address if a proxy is in front and s0 doesn't know it as trusted.

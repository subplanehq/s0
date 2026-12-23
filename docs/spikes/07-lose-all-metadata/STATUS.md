Paused 2026-12-23 at the owner's request. Unfinished, no result yet.

- `Restore.tla`: with 3 log entries, 3 planted bugs were caught before the time limit (assume_complete, notes_prove_complete, one_log_is_enough). The rest and the real design have not finished. The bound was being cut to 2 entries because runs were slow.
- `Migrate.tla`: never run.
- `minio/probe.sh`: MinIO was not reachable, so `mc` wrote to a local folder. Its output says nothing about MinIO. Check the server log (perhaps it refuses disks on the root drive). It needs MinIO RELEASE.2025-10-15T17-29-55Z and mc built from source.
- The self-hosting page is not started. The core architecture thread waits for: operator steps, machine identity and joining, what to refuse before a restart, and new cluster state.

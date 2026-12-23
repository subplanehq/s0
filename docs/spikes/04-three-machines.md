# Spike 04: three simulated machines, one Raft group

**Status:** plan. The marks below were written before the first run.

## Pass marks, fixed before any run

The marks "same seed gives the same run" and "failover under 5 s" come from `docs/architecture-options.md` section 6. This page only says how they are measured. The rest are this spike's own.

| # | Mark | How it is measured |
|---|---|---|
| 1 | Same seed, same run | A hash covers every event, message, disk write and reply. It must match across two runs in one process, a second process, and debug and release builds, for 1,000 seeds with overlapping faults |
| 2 | Failover under 5 s | One fault per run, at least 1,000 runs per fault type. In **every** run, not at p99: the longest stretch with no confirmed write, the longest with no confirmed read, and the slowest single request are each under 5 s |
| 3 | Followers can skip tables | No broken promise in any run with overlapping faults, and every planted bug is caught |

Settings chosen in advance: heartbeat every 100 ms, election timeout 1 to 2 s, client retry after 400 ms.

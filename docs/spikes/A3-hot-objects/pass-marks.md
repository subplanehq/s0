# Spike A3: pass marks, written before the first run

**Date:** 2026-12-23. Proposed by the thread running the spike. The owner has not approved them. Not edited after the first run; changes go in the result, with a reason.

Setting: 2,000 clients read one large model file in 8 MiB ranges, each GET through a random gateway. Machines have 25 GbE. Codes and one Raft group as in `docs/architecture-options.md`. Python arithmetic, simulation and exhaustive state search; no cluster.

| # | Mark |
|---|---|
| H1 | **Grows with machines.** Delivered bytes per machine at 100 and 1,000 machines are at least 80% of the 16-machine figure |
| H2 | **Uses the network.** At least 50% of line rate reaches clients at 16, 100 and 1,000 machines, whether clients start together or spread over the whole load time |
| H3 | **Leaves the leader free.** Freshness checks for the hot object use at most 25% of one Raft leader's 1.3 million GET/s (spike A2) at 64 machines, also when ranges are 27 KB |
| H4 | **Never stale.** No read returns a version older than the last one confirmed before it arrived, in every state explored. At least 5 planted bugs are all caught |
| H5 | **A lost machine costs its share.** With 1 of 16 machines dead, throughput stays at least 80% of the healthy figure |
| H6 | **Bounded memory.** At most 2 GiB of cache per machine |

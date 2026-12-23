# Spike A2: pass marks, written before the first run

**Date:** 2026-12-23. Proposed by the thread running the spike. The owner has not approved them.
They must not be edited after the first model run. Changes go in the result, with a reason.

Starting mark from the spike list: *a model holds at 1,000 machines, with no change to the disk format*.
"Holds" means all of these, for the design in `docs/architecture-options.md`, section 4:

| # | Mark |
|---|---|
| P1 | **Throughput scales.** PUT and GET per machine at 1,000 machines are at least 80% of the 16-machine figure, at 4 KB, 16 KB, 1 MB and 64 MB |
| P2 | **Control stays small.** At 1,000 machines the control group's leader uses under 25% of one machine's CPU, network and SSD writes, and its state fits in 1 GB |
| P3 | **Failures spread out.** After one machine dies, no survivor carries more than 1.25x the average load of leading Raft groups |
| P4 | **Small blast radius.** One machine loss pauses writes for at most 1% of keys at 1,000 machines |
| P5 | **No format change.** Nothing already on disk is rewritten when growing from 1 Raft group to the number 1,000 machines need |
| P6 | **Cheap when idle.** Raft groups on an idle machine use under 5% of one core |
| P7 | **Survives bursts.** If 1% of 1,000 machines die together, the chance that any Raft group loses its majority is at most 1% |
| P8 | **Skew is absorbed.** With Zipf(1.0) load over key ranges, the busiest machine leads at most 1.25x the average load. One key or one rising prefix is reported apart, not graded |
| P9 | **Not an artifact of guesses.** P1 and P2 still pass with message CPU cost doubled and commit cost times four (report 08's pessimistic case) |

The same model runs the README's design (one Raft group per range), one Raft group for everything, and the sealed log.

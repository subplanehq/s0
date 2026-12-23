# Spike A1: AI workloads

**Date:** 2026-12-23

**Question:** what do training reads, random ranges in large files, many small samples, checkpoint bursts and model loading demand from storage, and how do RustFS and SeaweedFS do?

**Pass marks, fixed before the measured runs** (proposed by Claude, not yet approved by the owner)

1. The same seed gives byte-identical traces.
2. Every workload finishes on every system with no errors, and every byte read is correct.
3. Over 3 rounds, throughput varies by at most 20% of the median. A result that varies more is marked unreliable.
4. The load generator can do at least 2x each measured result against a server that stores nothing. Otherwise the result is marked as limited by the client.

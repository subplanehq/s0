# AI read path checks: marks, written before the first run

**Date:** 2026-12-23. Proposed, not approved by the owner. Not edited after the first run.

A small C program (`mix.c`) does the disk and CPU work of one storage machine, without a network or S3. It tests a mechanism; it is not an s0 result.

| # | Question | Mark |
|---|---|---|
| R1 | Does giving reads priority protect them from a checkpoint? | With the chosen setting, read p99 during the checkpoint is at most 3x its value alone |
| R2 | At what price? | Checkpoint speed stays at least 70% of the free-for-all |
| R3 | Is Linux read-ahead the cause of A1's 4.7x extra disk reads? | Turning it off brings disk bytes to at most 1.5x the bytes asked, on random 6 to 49 KB ranges |

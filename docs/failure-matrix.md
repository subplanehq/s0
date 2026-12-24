# Which failures are tested, and where

The list from [README §6](../README.md#6-failures-the-design-must-handle). "Simulator" means whole clusters of the real parts in [`src/sim`](../src/sim/README.md), under many failures at once. Other names are the tests of that part alone. **No** means that nothing tests it yet.

| Area | Failure | Simulator | Elsewhere |
|---|---|---|---|
| Machines | Crash and restart, one or all at once | Yes | `raft`, `wal`, `disk` |
| | Lost for good | Yes, during a run and at its end | `control`, `repair`, `blob` |
| | Frozen for seconds, then goes on | Yes, leaders most often | |
| | Paused for minutes | No, 6 s at most | |
| | Slow, not dead | Disks that take up to 1.5 s, and slow links | `blob` |
| Disks | A write that is reported and lost | Yes | `wal`, `raft` |
| | Torn write | Yes | `wal`, `disk` |
| | Failed sync | Yes, also of a voter's log, whose disk is then replaced | `wal`, `disk` |
| | A changed byte | Yes, in shards | `disk` |
| | All data disks of a machine lost | Yes | `repair` |
| | Full | No | `disk` |
| Power | Off in the middle of a write, a sync or a rename | Yes, one machine | `wal`, `disk`, at every write |
| | Off everywhere at once | Yes, between writes | |
| Network | Cut off, both ways or one way | Yes | `raft`, `wire` |
| | Lost, repeated, late and reordered mail | Yes | `raft`, `blob`, `s3` |
| Clocks | Behind by up to 100 s, any machine | Yes | `raft` |
| | Ahead by up to 100 s, one machine | Yes | |
| | Ahead on a majority of voters | Not promised | |
| Clients | Connection breaks, retry elsewhere with the same ID | Yes | `s3` |
| | Gives up after some seconds | Yes | `s3` |
| | Wrong checksum or length, hostile input | No | `web`, `s3`, `auth` |
| Operators | Joining, leaving, voter changes, growth from 1 to 3 machines and up to 8, swapped disks | Yes, while other failures happen | `control`, `place`, `raft` |
| | Two machines with one identity | No | `wire` |
| | Old log disk returned | A log that lost its last writes | `raft`, `wal` |
| | Mixed versions, rollback | No | Refusals and the order of an upgrade: `wire`, `control` |
| Combinations | Failures during failover and retries | Yes | |
| | Failures during repair | Yes, while a lost machine or disk is rebuilt | `repair` |
| | Failures during compaction or a voter change | Yes | `meta`, `raft` |
| | Failures during an upgrade | No | |
| Metadata | Every log disk lost at once | Yes, then restored with `restore.start` | |

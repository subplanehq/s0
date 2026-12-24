# The Raft log

**What it is:** the actor for `Role.Log`. It puts every change to the metadata in one order, and confirms a change once a majority of the voters *and* the blob store hold it. Design: [architecture](../../docs/architecture.md) §4, §5, §7, §8.

| File | Holds |
|---|---|
| `raft.blood` | The state, starting, saving and time |
| `vote.blood` | Elections, with a pre-vote |
| `follow.blood` | A follower's log, and doubt |
| `lead.blood` | The leader: appends, reads, confirming, handoff |
| `ship.blood` | Log pieces on their way to the blob store |
| `member.blood` | Who the voters are, and trimming |
| `piece.blood` | What a piece's owner says, and `join`, which rebuilds the log from pieces |
| `slots.blood` | The log in memory |

## Rules

1. **Nothing leaves before it is saved.** Mail waits for the write-ahead log's answer.
2. **A leader confirms an entry** when a majority has synced it, the entry or a later one is from the leader's own term, and the leader's pieces reach it.
3. **A leader's pieces** start where its log starts and have no gaps. They count from its own first entry on.
4. **A voter in doubt** neither votes nor stands, and its copies don't count. Doubt ends when its log holds an entry of the current leader and everything it had confirmed to that leader.
5. **A read** waits for answers to a round of messages that began after it. Its clock is the lowest one in that majority.
6. **Voters change one at a time,** and only once the leader's own first entry and the last change are confirmed. New ones join first, when they have caught up. The leader leaves last.
7. **The newest set in the log counts,** confirmed or not. A voter that isn't in it can still stand until that is confirmed, or a cluster could get stuck.
8. **The log always names the voters.** Before a trim that would drop the last such entry, the leader writes it again.
9. **A late message never cuts the log.** Only an entry with another term does.
10. **A new leader first tells `Control` what its log holds:** every `Cluster` and `Voters` entry that isn't confirmed yet, as `Ahead`. The disks may already refuse an older group map than the newest one in the log, and no piece could be stored by the old one.
11. **At one place in the log, the checkpoint sent last counts.** `Meta` can save itself twice at the same place, and frees the older one some day.
12. **A voter whose checkpoint was freed** hears it from `Meta` as `Gone`. It keeps its log and still votes, and asks the leader for a newer checkpoint by saying once a second that it has nothing. Its own parts then begin again from the new one. A leader in that state hands over to a voter that has everything confirmed and a checkpoint. If there is none it stays, `s0_raft_checkpoint_gone` is 1 on every voter, and the cluster needs a restore. `Control` reads its own copy, so it can be late: if it asks for a checkpoint that the log has left behind already, it alone gets a new `Start`, and the changes since.

## For the parts around it

- **Voter IDs** start at 1 and are never used twice. A replaced log disk means a new ID.
- **`Propose`:** the mail's `id` is the term from `Led`, or 0. With any other term it is dropped, and so is everything before `Led`. `Voters` in a proposal is ignored: use `SetVoters`.
- **`SetVoters` with nobody in it** ends the steps towards the last set. Send it before the entry that says whom the cluster wants instead. A machine stops being a voter once it hears that nobody wants it, and one that came in after that would be waited for for ever.
- **`SetVoters`** is forgotten when the leader changes, so repeat it until `Voters` says it is done. Wipe a voter's disk only after its removal is confirmed. The same `Voters` can come more than once.
- **Starting a cluster:** only a machine whose `state.voters` is itself alone starts by itself. All others start empty and wait to be asked.
- **Pieces** are needed as soon as placement groups exist. Until then a single voter confirms on its own, up to the first `SetGroups`.
- **`Ahead`** comes after every `Committed` that was sent before it. After a restart it covers everything since the checkpoint. It leaves before the leader's first piece, but `Blob` hears of it through `Control`, so the piece can get there first.
- **`Trim`** must come in the order in which the checkpoints were confirmed. Raft can't tell which of two at the same place is newer.
- **Pieces' owner** is an encoded `Span`. A piece can go once no kept checkpoint is older than `last`.
- **Mail between voters** has the ID `to_voter << 32 | from_voter`, so mail for a replaced voter is dropped.
- **Tests** can start with several voters by passing `raft.first(voters)`.

## What was tested

Everything on 2026-12-23.

**A model of the rules** (`model_tests.blood`): every state is searched, so within its bounds this is a proof. It holds for:

| Machines | Leaders in a row | Log entries | Lying log disk | Pieces | Voters change | States |
|---|---|---|---|---|---|---|
| 4 | 3 | 3 | yes | yes | yes | 14.7 million |
| 3 | 3 | 4 | yes | yes | no | 5.6 million |
| 4 | 3 | 4 | no | no | yes | 1.7 million |
| 3 | 4 | 4 | yes | no | no | 0.8 million |

These four take a minute and a half together, behind a command that the file names. A plain test run searches three smaller ones. All nine planted mistakes are caught. The model covers rules 2, 3, 4, 6 and 7, but it is separate from the code: only the runs below test that.

**Random runs of the real actor** (`cluster_tests.blood`). Mail is lost, doubled, delayed and reordered. Machines crash and are cut off, pieces fail, voters change and logs are trimmed. Every run then has to recover, and `join` has to rebuild everything confirmed from the pieces alone.

- **Sound runs:** none of 21,000 broke a rule, with 1, 3 and 5 voters, a log disk that lost its last writes, and an old log disk put back. The tests repeat 5,000 of them. Most runs have three leaders or more in a row.
- **Planted mistakes:** 15, all caught. Random runs find 12 of them. Three need an order of events too rare for that, so `raft_tests.blood` writes it out by hand.
- **Nonsense from the network:** 2,000 runs of random messages. None made the actor stop.

These runs are samples, not a proof.

**Bugs found this way:** a piece retried after a trim read before the log's start, a leader stopped sending pieces after a trim, a machine that was joining kept raising the term of a one-voter cluster, and a cluster got stuck when the only voter with the newest log was the one being removed.

## Limits

- The write-ahead log, network and blob store in these runs are models.
- Speed hasn't been measured.
- The log since the last checkpoint is kept in memory. Whoever writes checkpoints decides how large it gets.

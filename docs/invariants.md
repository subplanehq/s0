# What must always be true

The nine promises of [README §4](../README.md#4-promises), as rules that a program can check. The [failure simulator](../src/sim/README.md) checks them in every run. For each promise, a mistake is planted on purpose in a test (`src/sim/sim_tests.blood`), and the test fails if nobody notices it.

| Promise | Rule | Checked by | Planted mistake that is noticed |
|---|---|---|---|
| 1. No lost writes | Every machine confirms the same entries in the same order. A leader has all of them. After the promised machines are lost for good, or all logs at once and a restore, everything confirmed can still be read | `Judge.on_log`, the last reads | Syncs that do nothing. One more machine lost than promised. Changes confirmed without storing their piece of the log, before all logs are lost |
| 2. No partial objects | A body is byte for byte one that some client wrote, or the connection breaks | `Desk`, for every read | One wrong bit on the way from the blob store to the gateway |
| 3. Strong consistency | All answers fit one store that does one thing after another. Listings count as reads of each key | `proof.History` | An old leader that answers reads without asking the others |
| 4. Correct conditions | The same, with `If-None-Match: *`. Each change gets the answer that `fake.Meta` gives | `proof.History`, `Judge` | A condition that is ignored |
| 5. No silent corruption | As for 2, while disks rot, lose writes and tear them | `Desk` | As for 2 |
| 6. No early deletion | As for 1: whatever a key names can be read at the end | The last reads | A blob that is freed while its object is being written |
| 7. Locks hold | A version under a compliance lock is never deleted before its date by the true clock. The leader never trusts a time that is still to come | `Desk`, `Judge` | A leader that trusts its own clock |
| 8. No access by default | No signature, a wrong secret, or a key deleted before the request began: always 403 | `Desk` | The leader isn't told how old a gateway's list of users is |
| 9. Honest uncertainty | A 200 stands for a change that happened, once. An unanswered change may have happened or not, and the history allows both | `proof.History` | An unknown outcome called a success. A retry that counts twice |

## What these checks don't cover

- **Requests between machines** (promise 8) are tested in `src/wire`, not here.
- **`If-Match`, copies, uploads in parts and version listings** aren't used by the simulated clients.
- **Cleanup** (promise 6) runs with shorter times than in a real cluster: old states of the metadata are kept for 8 seconds and sessions for 4, both instead of a day.
- **A restore** (promise 1) is run with all machines there, honest disks and one operator. Restores that meet lost machines, crashes in the middle or each other are tested in `src/restore`. Until the restored cluster has more voters, a lock (promise 7) ends by one machine's clock.
- **Governance locks and legal holds** aren't used by the simulated clients.

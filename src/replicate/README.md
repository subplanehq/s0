# Replication

**What it is:** the actor for `Role.Replicate`, which copies changes to another cluster. What it promises, how it works, how the server starts it, its limits and its tests are in [docs/replication.md](../../docs/replication.md).

| File | Holds |
|---|---|
| `replicate.blood` | The actor, and `work`, which signs and sends |
| `routes.blood` | Pure rules: what goes where, the mark on a copy, and what to do with what is there |
| `reader.blood` | Reads a stretch of an object from the blob store, checks it and opens its encryption |

Events come from `notify.Feed`, which `src/notify` uses too.

# Where data goes

**What it is:** pure functions over `base.Cluster`. `control` on the leader runs them and publishes the result through the log. Design: [architecture](../../docs/architecture.md) §3, [operations](../../docs/operations.md).

| File | Holds |
|---|---|
| `place.blood` | `apply` and `set_voters`, which every machine runs on confirmed changes. `safe` and `kept`, which judge protection |
| `layout.blood` | `plan`: promise, code, groups. `choose_voters` |

## Rules

1. **Nobody but `control` changes groups.** Everyone else reads them.
2. **A plan changes as little as it can:** first shards on lost disks, on machines that leave, or too many on one machine. Then shards that even out the disks.
3. **While a shard moves, `from` keeps naming its old place.** The old copy stays until the whole group has settled, so both places keep the promise by themselves.
4. **A shard on its way isn't sent elsewhere,** unless its new disk is lost. Blobs written meanwhile would have it in a third place.
5. **A disk never gets two shards of a group,** also not while one of them is only still there.
6. **`from` can name a lost disk or `NOWHERE`.** Then the shard has to be rebuilt.
7. **A group never changes its code,** because its blobs can't. A new code means new groups, and the last group in the list has the current code. The one exception: a `Copies` group can get more copies, and then all its blobs do.
8. **The promise in force is never lowered here.** If it can't be kept with what is left, the plan is `short`: it heals what it can and waits for machines. Only the setting `promise` lowers it.
9. **The promise rises last,** once `kept` says that every group has it and the voters are there. If that would cost usable space, the plan says `could` and the operator decides.
10. **`map_ver` goes up when `disks` change,** not when a group settles, so that uploads aren't interrupted for nothing.

## Settings it reads

| Name | Meaning |
|---|---|
| `promise` | Highest promise to go for, 0 to 3. Also a yes to a higher one that costs space |
| `code` | `4+4` or `8+4`. Without it: 4+4 below 6 machines, 8+4 from there on |

## Tested

- Growing 1, 3, 4, 6, 12 machines and back, with 12 disks each, and 1 to 12 with one disk each. The promise in force is checked before, during and after each step by losing every set of machines.
- 400 random clusters with mixed zones, sizes, dead and leaving machines, and new plans while shards are still moving. These are samples, not a proof. Three planted mistakes are caught.
- Usable space matches the table in `docs/operations.md`, and disks of two sizes fill evenly.

## Limits

- A group can't be recoded. So a cluster with 8+4 groups can't shrink below 12 disks, and one with 4+4 can't below 8.
- Groups are evened out by number of shards, not by bytes.
- Zones are used for spreading. The promise counts machines only.

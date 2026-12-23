#!/usr/bin/env python3
"""Arithmetic behind docs/operations.md. Derived numbers only; nothing here was measured.
Shards per machine follow architecture-options.md section 4 and report 05 section 7."""
import itertools

NVME, HDD, NET = 0.5, 0.05, 25 / 8 * 0.25        # GB/s for repair per disk, and a quarter of 25 GbE (report 05, judgment)


def promise(n):
    return 1 if n < 6 else 2 if n < 12 else 3


def layout(n, m, code):
    """Shards in all, data shards, most shards per machine. None if the code can't keep promise m."""
    total, data = {"8+4": (12, 8), "4+4": (8, 4)}[code]
    cap = (total - data) // m
    if m == 1:
        cap = min(cap, 3)                       # one more disk may fail beside the machine
    return (total, data, cap) if n * cap >= total else None


def usable(sizes, m, code):
    """Most user data that fits: every stripe puts at most `cap` shards on one machine."""
    l = layout(len(sizes), m, code)
    if not l:
        return 0
    total, data, cap = l
    lo, hi = 0.0, sum(sizes)
    for _ in range(60):
        t = (lo + hi) / 2                       # t = raw size of one shard column
        if sum(min(s, cap * t) for s in sizes) >= total * t:
            lo = t
        else:
            hi = t
    return lo * data


def best(sizes, m):
    return max((usable(sizes, m, c), c) for c in ("8+4", "4+4"))


print("1. Add one machine of any size to equal machines of 1.0 (usable space, promise kept as it was)")
for n in (3, 4, 5, 8, 12):
    b, c = best([1.0] * n, promise(n))
    row = [f"{best([1.0] * n + [s], promise(n))[0]:.2f}" for s in (0.25, 1, 2, 4)]
    print(f"  {n:2} machines {c}: {b:.2f} now; adding 0.25x {row[0]}, 1x {row[1]}, 2x {row[2]}, 4x {row[3]}")

print("2. Every mix of sizes 1, 2, 4, 8 on 3 to 8 machines, plus one more machine of size 0.5 to 16")
bad = tried = 0
for n in range(3, 9):
    for mix in itertools.combinations_with_replacement((1, 2, 4, 8), n):
        m, was = promise(n), best(mix, promise(n))[0]
        for s in (0.5, 1, 2, 4, 8, 16):
            tried += 1
            bad += best(mix + (s,), m)[0] < was - 1e-6
print(f"  usable space fell in {bad} of {tried} cases, with the old promise kept")

print("3. Raising the promise can cost space")
worst = []
for n in (5, 11):
    fell = total = 0
    low = (9, None)
    for mix in itertools.combinations_with_replacement((1, 2, 4, 8), n + 1):
        keep, up = best(mix, promise(n))[0], best(mix, promise(n + 1))[0]
        total += 1
        fell += up < keep - 1e-6
        low = min(low, (up / keep, mix))
    print(f"  {n} to {n + 1} machines, m {promise(n)} to {promise(n + 1)}: usable space is lower in {fell} of {total} mixes; worst keeps {low[0]:.0%} at sizes {low[1]}")

print("4. Can the cluster heal a dead machine without a new one? (equal machines)")
for n in (3, 4, 5, 6, 8, 12, 16):
    m = promise(n)
    b, c = best([1.0] * n, m)
    after = usable([1.0] * (n - 1), m, c)
    print(f"  {n:2} machines {c}, m={m}: " + (f"yes, if at most {after / b:.0%} full" if after else "not back to the full promise"))

print("5. Hours to refill or move (4 machines and more, 80% full, 12 disks per machine)")
for name, bw, disk in (("NVMe 15.36 TB", NVME, 15.36), ("hard disk 24 TB", HDD, 24.0)):
    for n in (4, 8, 12, 16):
        data = 0.8 * disk * 12 * 1000                                  # GB on one machine
        read = data * 8 / ((n - 1) * min(12 * bw, NET)) / 3600              # 8 shards read per lost shard
        write = data / ((n - 1) * min(12 * bw, NET)) / 3600
        add = data * n / (n + 1) / min(12 * bw, NET) / 3600                   # fair share into one new machine
        print(f"  {name}, {n:2} machines: rebuild a lost machine {read + write:6.0f} h, fill an added machine {add:5.0f} h")

print("6. Sending every log batch to the blob store as well: bytes the leader sends per byte of log")
for n, voters, code in ((3, 3, 2.0), (8, 5, 1.5), (16, 7, 1.5)):       # followers + coded packs, then the extra coded copy
    was = voters - 1 + code
    print(f"  {n:2} machines: {was:.1f} before, {was + code:.1f} after; if the leader's network is the limit, small PUTs fall to {was / (was + code):.0%}")

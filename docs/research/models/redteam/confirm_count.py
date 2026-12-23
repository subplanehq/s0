"""Does "confirm at 11 of 12" keep the promise when a machine holds two shards?
For N machines with d down: spread the shards evenly over the h healthy ones, drop the worst
`late` unconfirmed shards, then lose the worst m machines. Survives if k shards are left."""
from itertools import combinations
def left(n, h, m, late):
    s = [n//h + (i < n % h) for i in range(h)]
    w = n
    for miss in combinations([i for i in range(h) for _ in range(s[i])], late):
        t = s[:]
        for i in miss: t[i] -= 1
        w = min(w, sum(sorted(t)[:h-m]))
    return w, max(s)
print("RS 8+4, needs 8 shards")
for N, d in ((14,0),(13,0),(13,1),(12,0),(12,1),(12,2)):
    for late in (0, 1):
        w, c = left(12, N-d, 3, late)
        print(f"  {N} machines, {d} down, confirm at {12-late}/12, max {c} per machine: {w} shards left after 3 losses -> {'ok' if w >= 8 else 'LOST'}")
print("rack loss, 12 machines in 3 racks, 4 shards per rack: 12/12 leaves 8 (ok), 11/12 leaves", 12-1-4, "(LOST)")
print("old blobs after growth, all shards present:")
for what, n, k, h, m in (("8+4 written on 6 machines, promise raised to 3 at 12", 12, 8, 6, 3),("8+4 capacity option written on 4, promise raised to 2 at 6", 12, 8, 4, 2),("4+4 written on 3, promise raised to 2 at 6", 8, 4, 3, 2)):
    w, _ = left(n, h, m, 0); print(f"  {what}: {w} left, needs {k} -> {'ok' if w >= k else 'LOST'}")
print("log recovery at exactly m losses of the m+2 replicas: survivors 2, needs Qa=m+1 in the same set")
for m in (1, 2, 3): print(f"  m={m}: Qa={m+1} -> {'can close' if m+1 <= 2 else 'CANNOT CLOSE without new replicas'}")
print("control: a commit survives m losses only if majority(v) >= m+1")
for m in (1, 2, 3): print(f"  m={m}: " + ", ".join(f"{v} voters {'ok' if v//2+1 > m else 'LOSES COMMITS'}" for v in range(2, 8)))

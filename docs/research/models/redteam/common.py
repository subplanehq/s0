"""Breadth-first search with a shortest trace. No dependencies."""
from collections import deque
def explore(init, steps, check, limit=3_000_000):
    seen = {init: None}; q = deque([init])
    while q:
        s = q.popleft()
        bad = check(s)
        if bad:
            tr = []; c = s
            while seen[c]: c, a = seen[c]; tr.append(a)
            return len(seen), bad, tr[::-1]
        for a, n in steps(s):
            if n not in seen:
                seen[n] = (s, a); q.append(n)
        if len(seen) > limit: return len(seen), "LIMIT REACHED", []
    return len(seen), None, []
def report(name, r):
    n, bad, tr = r
    if bad == "LIMIT REACHED": print(f"no break, search cut off: {name}: {n} states", flush=True); return
    print(f"{'BROKEN ' if bad else 'holds  '} {name}: {n} states" + (f" -> {bad}, {len(tr)} steps" if bad else ""), flush=True)
    for i, a in enumerate(tr): print(f"      {i+1}. {a}")

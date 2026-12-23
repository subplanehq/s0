"""Model 3: small clusters, several shards per machine.

A stripe of n shards is spread as evenly as possible over N machines, each
shard on its own disk. State = failed disks per machine, or machine down.
Failed disks are rebuilt inside the cluster. A dead machine is rebuilt onto
the others if that keeps the guarantee, else it waits REPLACE_H for a person.
"""
from common import *

REPLACE_H = 72.0


def spread(n, N):
    return tuple(sorted((n // N + (1 if i < n % N else 0) for i in range(N)), reverse=True))


def tolerance(counts, m):
    """(machines lost, further disks lost) guaranteed: list of maximal pairs."""
    out, s = [], 0
    for M in range(len(counts) + 1):
        if s > m:
            break
        out.append((M, m - s))
        s += counts[M] if M < len(counts) else 0
    return out


def loss(k, m, N, disk, lm=MACHINE_LOSS, afr=None):
    n = k + m
    counts = spread(n, N)
    afr = disk['afr'] if afr is None else afr
    ld, lmach = afr / YEAR_H, lm / YEAR_H
    dpm = disk['per_machine']
    td, _ = rebuild_hours(disk['cap'] * FILL, k, N, disk)
    spare = N > 1 and sum(spread(n, N - 1)[:1]) <= m
    tm, _ = rebuild_hours(disk['cap'] * FILL * dpm, k, max(N - 1, 1), disk)
    if not spare:
        tm += REPLACE_H
    start = tuple((c, 0) for c in counts)           # (shards, failed) ; failed == -1 is machine down
    rates, todo = {}, [start]

    def lost(st):
        return sum(c if f < 0 else f for c, f in st)

    def norm(st):
        return tuple(sorted(st, reverse=True))
    start = norm(start)
    todo = [start]
    while todo:
        st = todo.pop()
        if st in rates:
            continue
        out = {}
        for i, (c, f) in enumerate(st):
            moves = []
            if f >= 0:
                if c > f:
                    moves.append(((c, f + 1), (c - f) * ld))
                moves.append(((c, -1), lmach))
                if f > 0:
                    moves.append(((c, 0), 1 / (DETECT_H + td)))
            else:
                moves.append(((c, 0), 1 / (DETECT_H + tm)))
            for new, r in moves:
                t = norm(st[:i] + (new,) + st[i + 1:])
                if lost(t) > m:
                    t = 'LOST'
                out[t] = out.get(t, 0) + r
                if t != 'LOST' and t not in rates:
                    todo.append(t)
        rates[st] = out
    return YEAR_H / mean_time_to_absorb(rates, start, {'LOST'}), counts


CASES = [  # machines, k, m, note
    (1, 4, 2, ''), (1, 8, 4, ''), (2, 1, 1, '2 copies'), (2, 4, 4, ''),
    (3, 1, 2, 'README: 3 copies'), (3, 2, 1, ''), (3, 4, 2, ''), (3, 4, 4, ''), (3, 5, 4, ''), (3, 8, 4, ''),
    (4, 1, 2, 'README: 3 copies'), (4, 2, 2, 'Ceph default EC'), (4, 4, 4, ''), (4, 5, 3, ''), (4, 8, 4, ''), (4, 12, 4, 'MinIO 4x4 default'),
    (5, 1, 2, 'README: 3 copies'), (5, 8, 4, ''), (6, 1, 2, 'README: 3 copies'), (6, 4, 2, ''), (6, 8, 4, ''),
    (7, 4, 2, 'README: 4+2'), (7, 8, 4, ''), (8, 4, 2, 'README: 4+2'), (8, 8, 4, ''), (8, 12, 4, 'MinIO 8x2'), (11, 4, 2, 'README: 4+2'), (11, 8, 4, ''),
    (12, 8, 3, 'README: 8+3'), (12, 8, 4, ''), (13, 8, 4, ''),
]

if __name__ == '__main__':
    print(f'{"mach":>4} {"code":6}{"raw/usable":>11} {"shards per machine":22}{"survives (machines+disks)":28}{"one machine down, new writes":32}{"p/yr":>9}{"nines":>6}{"disks only":>11}  note')
    for N, k, m, note in CASES:
        p, counts = loss(k, m, N, HDD)
        pd = loss(k, m, N, HDD, lm=1e-12)[0]
        tol = tolerance(counts, m)
        s = ' or '.join(f'{a}+{b}' for a, b in tol if a > 0) or f'0+{m}'
        after = '-'
        if N > 1:
            c2 = spread(min(k + m, (N - 1) * HDD["per_machine"]), N - 1) if k > 1 or m > 1 else (1,)
            if k == 1:
                live = min(N - 1, m + 1)
                after = f'{live} copies, survive {live - 1}+0'
            else:
                t2 = tolerance(c2, m)
                after = 'survive ' + (' or '.join(f'{a}+{b}' for a, b in t2 if a > 0) or f'0+{m} (disks only)')
        print(f'{N:4} {f"{k}+{m}":6}{(k + m) / k:11.2f} {str(counts if N < 9 else (max(counts), "..", min(counts))):22}{s:28}{after:32}{p:9.1e}{nines(p):6.1f}{nines(pd):11.1f}  {note}')

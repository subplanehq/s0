"""Model 4: placement groups, scatter width, repair time and burst loss."""
import random
from common import *


def build(N, d, n, per_disk, rng, racks=None):
    """Balanced random groups: each round is a shuffle of all machines cut into groups."""
    groups, load = [], [[0] * d for _ in range(N)]
    want = N * d * per_disk // n
    order = []
    while len(groups) < want:
        if len(order) < n:
            rest = [x for x in range(N) if x not in order]
            rng.shuffle(rest)
            order += rest
        ms, order = order[:n], order[n:]
        g = []
        for x in ms:
            i = min(range(d), key=lambda j: (load[x][j], rng.random()))
            load[x][i] += 1
            g.append((x, i))
        groups.append(tuple(g))
    return groups


def disk_failure(N, d, groups, k, disk, rng, trials=15):
    """Hours to rebuild one disk. Each lost group reads k random survivors, writes one new disk.
    Time = busiest disk's bytes / repair bandwidth."""
    on = {}
    for g in groups:
        for x in g:
            on.setdefault(x, []).append(g)
    times, peers = [], []
    for _ in range(trials):
        dead = (rng.randrange(N), rng.randrange(d))
        mine = on.get(dead, [])
        if not mine:
            continue
        size = disk['cap'] * FILL / len(mine)
        load, seen = {}, set()
        for g in mine:
            alive = [x for x in g if x != dead]
            seen.update(alive)
            alive.sort(key=lambda x: (load.get(x, 0), rng.random()))
            for x in alive[:k]:
                load[x] = load.get(x, 0) + size
            used = {x[0] for x in g}
            best = None
            for _ in range(8):  # best of 8 random targets on unused machines
                c = (rng.randrange(N), rng.randrange(d))
                if c[0] in used:
                    continue
                if best is None or load.get(c, 0) < load.get(best, 0):
                    best = c
            if best:
                load[best] = load.get(best, 0) + size
        times.append(max(load.values()) / disk['bw'] / 3600)
        peers.append(len(seen))
    return sum(times) / len(times), sum(peers) / len(peers)


def burst(N, groups, n, m, share):
    """P(at least one group is lost) and expected share of groups lost."""
    F = max(m + 1, round(N * share))
    p = hyper_tail(N, F, n, m)
    distinct = len({frozenset(x[0] for x in g) for g in groups})
    return F, 1 - (1 - p) ** distinct, p, distinct


if __name__ == '__main__':
    rng = random.Random(7)
    for name, k, n, m in (('RS 8+3', 8, 11, 3), ('RS 8+4', 8, 12, 4)):
        print(f'\n{name}, 12 HDD x 24 TB per machine. Burst = this many whole machines destroyed together')
        print(f'{"mach":>5}{"groups/disk":>12}{"groups":>8}{"peers":>7}{"disk rebuild h":>15}{"machine sets":>13} | {"1% (min m+1)":>14}{"P(any loss)":>12}{"share lost":>12} | {"5%":>4}{"P(any loss)":>12}{"share lost":>12}')
        for N in (12, 100, 1000):
            for pd in (10, 30, 100, 300):
                if N == 1000 and pd > 100:
                    continue
                g = build(N, 12, n, pd, rng)
                t, peers = disk_failure(N, 12, g, k, HDD, rng, 15 if N < 1000 else 5)
                a, b = burst(N, g, n, m, 0.01), burst(N, g, n, m, 0.05)
                print(f'{N:5}{pd:12}{len(g):8}{peers:7.0f}{t:15.2f}{a[3]:13} | {a[0]:14}{a[1]:12.1e}{a[2]:12.1e} | {b[0]:4}{b[1]:12.1e}{b[2]:12.1e}')

"""Check model 1 against an event simulation at accelerated failure rates.

One cluster of N machines, d disks each, random placement groups, repair of
fixed length that starts with the most degraded groups. Reported: groups lost
per group-year, next to the chain's answer with the same rates.
"""
import heapq
import random
import sys
from common import *
import independent


def simulate(code, N, disk, afr, lm, groups, years, seed):
    k, n, m, rd = independent.CODES[code]
    rng = random.Random(seed)
    d = disk['per_machine']
    pg = [[(x, rng.randrange(d)) for x in rng.sample(range(N), n)] for _ in range(groups)]
    on = {}
    for g, disks in enumerate(pg):
        for x in disks:
            on.setdefault(x, []).append(g)
    td, _ = rebuild_hours(disk['cap'] * FILL, rd, N - 1, disk)
    tm, _ = rebuild_hours(disk['cap'] * FILL * d, rd, N - 1, disk)
    lost = [dict() for _ in range(groups)]   # group -> {shard: 'd' or 'm'}
    ev, seq = [], 0
    horizon = years * YEAR_H
    total_rate = N * d * afr / YEAR_H + N * lm / YEAR_H
    t, losses, ver = 0.0, 0, [0] * groups
    nxt = rng.expovariate(total_rate)
    while True:
        while ev and ev[0][0] <= nxt:
            t, _, g, x, v = heapq.heappop(ev)
            if v == ver[g] and x in lost[g]:
                del lost[g][x]
        t = nxt
        if t > horizon:
            break
        nxt = t + rng.expovariate(total_rate)
        if rng.random() < N * lm / (N * lm + N * d * afr):
            mach = rng.randrange(N)
            hit, kind = [(mach, i) for i in range(d)], 'm'
        else:
            hit, kind = [(rng.randrange(N), rng.randrange(d))], 'd'
        for x in hit:
            for g in on.get(x, ()):
                if x in lost[g]:
                    continue
                lost[g][x] = kind
                if len(lost[g]) > m:
                    losses += 1
                    lost[g] = {}
                    ver[g] += 1
                    continue
                L = len(lost[g])
                f = 1.0
                for i in range(1, L):
                    f *= (n - i) / (N - i)
                seq += 1
                base = td if kind == 'd' else tm
                heapq.heappush(ev, (t + DETECT_H + base * f, seq, g, x, ver[g]))
    return losses / (groups * years)


if __name__ == '__main__':
    print(f'{"code":10}{"mach":>5}{"AFR":>6}{"mach/yr":>9}{"simulated":>12}{"chain":>12}')
    for code, N, afr, lm, g, y in (('3 copies', 6, 1.0, 1.0, 300, 4000), ('RS 4+2', 7, 0.5, 0.5, 300, 4000), ('RS 8+3', 12, 0.5, 0.5, 200, 6000)):
        s = [simulate(code, N, HDD, afr, lm, g, y, seed) for seed in (1, 2, 3)]
        c = independent.stripe_loss(code, N, HDD, afr=afr, lm=lm)[0]
        print(f'{code:10}{N:5}{afr:6}{lm:9}{sum(s) / 3:12.2e}{c:12.2e}   seeds: {", ".join(f"{x:.1e}" for x in s)}')

#!/usr/bin/env python3
"""Spike A2, part 2: failures, bursts and skew, by simulation.  Run: python3 spread.py  (seed 1)"""
import random
from math import comb
from capacity import voters

def sets_shuffled(N, v, P, rng, racks):
    """P shuffles of all machines, cut into voter sets with at most ceil(v/racks) voters on one rack."""
    cap = -(-v//racks); out = []
    for _ in range(P):
        pool = list(range(N)); rng.shuffle(pool)
        while pool:
            s = []; used = {}
            def take(ms):
                for m in ms:
                    if len(s) == v: return
                    if m not in s and used.get(m % racks, 0) < cap: s.append(m); used[m % racks] = used.get(m % racks, 0)+1
            take(list(pool)); pool = [m for m in pool if m not in s]
            take(rng.sample(range(N), N))           # last sets of a shuffle borrow machines
            assert len(s) == v
            out.append(s)
    return out

def sets_random(N, v, G, rng):
    return [rng.sample(range(N), v) for _ in range(G)]

def rebalance(groups, lead, load, alive, limit_moves=10**9):
    """Move leadership between voters while it lowers the busiest machine. Returns moves made."""
    by = {}
    for i, m in enumerate(lead): by.setdefault(m, []).append(i)
    moves = 0; improved = True
    while improved and moves < limit_moves:
        improved = False
        for m in sorted(load, key=load.get, reverse=True)[:max(5, len(load)//20)]:
            for i in list(by.get(m, [])):
                t = min((x for x in groups[i] if x in alive), key=load.get)
                if load[t]+1 < load[m]:
                    by[m].remove(i); by.setdefault(t, []).append(i); lead[i] = t; load[m] -= 1; load[t] += 1; moves += 1; improved = True
    return moves

def place(N, g, P, rng, racks):
    v = voters(N)
    if P:
        cs = sets_shuffled(N, v, P, rng, racks); groups = [cs[i % len(cs)] for i in range(g*N)]
    else: groups = sets_random(N, v, g*N, rng)
    lead = [None]*len(groups); load = {m: 0 for m in range(N)}
    for i in rng.sample(range(len(groups)), len(groups)):
        t = min(groups[i], key=lambda m: (load[m], rng.random())); lead[i] = t; load[t] += 1
    rebalance(groups, lead, load, set(range(N)))
    return groups, lead, load

def kill(N, groups, lead, load, dead, rng, mode):
    """mode 'plain': a random surviving voter wins. 'aware': the least loaded one does."""
    dead = set(dead); L = {m: c for m, c in load.items() if m not in dead}; stuck = 0; mean = sum(load.values())/len(L)
    for i, m in enumerate(lead):
        if m in dead:
            c = [x for x in groups[i] if x not in dead]
            if len(c) <= len(groups[i])//2: stuck += 1; continue
            t = rng.choice(c) if mode == 'plain' else min(c, key=lambda x: (L[x], rng.random()))
            L[t] += 1
    return max(L.values())/mean, stuck

def p_burst(N, v, dead, nsets):
    q = v//2+1
    p = sum(comb(v, i)*comb(N-v, dead-i) for i in range(q, v+1) if dead >= i)/comb(N, dead)
    return 1-(1-p)**nsets

def skew(N, g, per_machine, split, rng, drift, s=1.0):
    """Zipf(s) load over ranges. Ranges above `split` x the mean load of a group are cut (unevenly)."""
    R = per_machine*N; z = [1/(i+1)**s for i in range(R)]; tot = sum(z); mean_g = 1/(g*N); q = [x/tot for x in z]; out = []; cuts = 0
    while q:
        x = q.pop()
        if split and x > split*mean_g:
            a = rng.uniform(.3, .7); q += [x*a, x*(1-a)]; cuts += 1
        else: out.append(x)
    out.sort(reverse=True)
    import heapq
    h = [(0., i) for i in range(g*N)]; true = [0.]*(g*N)     # assign by measured load, judge by drifted load
    for x in out:
        l, i = heapq.heappop(h); heapq.heappush(h, (l+x, i)); true[i] += x*rng.lognormvariate(0, drift)
    order = sorted(range(g*N), key=lambda i: -true[i])        # leaders are spread by count, not load
    rng.shuffle(order); m = [sum(true[i] for i in order[k*g:k*g+g]) for k in range(N)]
    return max(m)/(sum(m)/N), len(out), cuts

if __name__ == '__main__':
    rng = random.Random(1)
    print('## 1. Mark P3: busiest survivor, as a multiple of the average leader load (mean of trials / worst)')
    print(f'{"N":>5} {"groups per machine":>19} {"voter sets":>12} | {"1 dies, plain":>14} {"1 dies, aware":>14} | {"rack dies, aware":>17} {"stuck groups":>13}')
    for N, racks in ((12, 4), (16, 4), (100, 10), (1000, 50)):
        for g in (1, 2, 4, 8, 16):
            for P in ((2, 4) if N < 1000 or g > 1 else (2,)):
                gr, le, lo = place(N, g, P, rng, racks); T = 30
                a = [kill(N, gr, le, lo, [rng.randrange(N)], rng, 'plain')[0] for _ in range(T)]
                b = [kill(N, gr, le, lo, [rng.randrange(N)], rng, 'aware')[0] for _ in range(T)]
                r = [kill(N, gr, le, lo, [m for m in range(N) if m % racks == k], rng, 'aware') for k in range(racks)]
                f = lambda x: f'{sum(x)/len(x):.2f} / {max(x):.2f}'
                print(f'{N:>5} {g:>19} {P:>4} shuffle | {f(a):>14} {f(b):>14} | {f([x[0] for x in r]):>17} {max(x[1] for x in r):>13}')
    print('\n## 2. Mark P7: chance that some group loses its majority when this many random machines die together')
    print(f'{"N":>5} {"layout":>34} {"voter sets":>11} {"1% die":>9} {"2%":>9} {"5%":>9}')
    for N in (100, 1000):
        v = voters(N)
        for name, n in (('few-8, 1 shuffle', N//v), ('few-8, 2 shuffles', 2*N//v), ('few-8, 4 shuffles', 4*N//v), ('few-8, random sets', 8*N), ('README, 256 MB ranges (100M obj/mach)', 156*N)):
            print(f'{N:>5} {name:>34.34} {n:>11} ' + ' '.join(f'{p_burst(N, v, max(1, round(N*x)), n):>9.1e}' for x in (.01, .02, .05)))
    print('\n## 3. Mark P8: busiest machine / mean, Zipf(1.0) over ranges, drift = lognormal error in measured load (mean of 10 / worst)')
    print(f'{"N":>5} {"ranges/machine":>15} {"split above":>12} {"no drift":>15} {"drift 0.3":>15} {"drift 0.6":>15} {"ranges after":>13} {"splits":>7}')
    for N in (16, 100, 1000):
        for split in (0, 1., .5, .25):
            r = [[skew(N, 8, 12, split, rng, d) for _ in range(10)] for d in (0, .3, .6)]
            f = lambda q: f'{sum(x[0] for x in q)/10:.2f} / {max(x[0] for x in q):.2f}'
            print(f'{N:>5} {12:>15} {("never" if not split else f"{split}x group"):>12} {f(r[0]):>15} {f(r[1]):>15} {f(r[2]):>15} {r[1][0][1]:>13} {r[1][0][2]:>7}')

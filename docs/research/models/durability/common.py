"""Shared pieces for the s0 durability models. Pure Python, no dependencies.

Every number in PARAMS is an assumption. Its origin is given beside it.
"""
from math import comb, log10, exp

YEAR_H = 8766.0
TB = 1e12

# name: AFR, capacity bytes, disks/machine, repair bandwidth per disk (bytes/s)
HDD = dict(afr=0.0130,  # Backblaze Q3 2026 fleet quarterly AFR 1.30%
           cap=24 * TB, per_machine=12,
           bw=50e6)     # ~1/5 of sustained rate given to repair (assumption)
NVME = dict(afr=0.0090,  # Backblaze boot SSD lifetime AFR to mid-2023 (search summary of report)
            cap=15.36 * TB, per_machine=12, bw=500e6)
FILL = 0.80
NET = 25e9 / 8 * 0.25     # a quarter of one 25 GbE port per machine for repair
MACHINE_LOSS = 0.01       # per machine-year: the whole machine's data is gone (assumption)
DETECT_H = 0.25           # Google waits 15 min before recovery (Ford 2010, sec 2)


def nines(p):
    """-log10 of an annual per-object loss probability."""
    return 99.0 if p <= 0 else -log10(p)


def mean_time_to_absorb(rates, start, absorbing):
    """Mean time to absorption of a CTMC by state elimination.

    Uses additions, multiplications and divisions only, so results such as
    1e30 hours keep their relative precision. rates: {s: {t: rate}}.
    """
    q = {s: dict(t) for s, t in rates.items() if s not in absorbing}
    reward = {s: 1.0 for s in q}
    pred = {}
    for s, out in q.items():
        for t in out:
            pred.setdefault(t, set()).add(s)
    order = [s for s in q if s != start]
    order.sort(key=lambda s: str(s), reverse=True)
    for s in order:
        out = q.pop(s)
        total = sum(out.values())
        for u in list(pred.get(s, ())):
            if u == s or u not in q:
                continue
            r = q[u].pop(s, 0.0)
            if r == 0.0:
                continue
            f = r / total
            reward[u] += f * reward[s]
            for t, rate in out.items():
                if t == u:
                    continue
                q[u][t] = q[u].get(t, 0.0) + f * rate
                pred.setdefault(t, set()).add(u)
    out = {t: r for t, r in q[start].items() if t != start}
    return reward[start] / sum(out.values())


def rebuild_hours(lost_bytes, read_per_byte, machines_up, disk):
    """Declustered rebuild: every surviving disk and link shares the work."""
    disks = machines_up * disk['per_machine']
    disk_s = lost_bytes * (read_per_byte + 1) / (disks * disk['bw'])
    net_s = lost_bytes * read_per_byte / (machines_up * NET)
    return max(disk_s, net_s) / 3600, ('disk' if disk_s > net_s else 'network')


def binom_tail(n, p, more_than):
    return sum(comb(n, i) * p**i * (1 - p)**(n - i) for i in range(more_than + 1, n + 1))


def hyper_tail(N, F, n, more_than):
    """P(a random n-subset of N contains more than `more_than` of F failed)."""
    return sum(comb(F, i) * comb(N - F, n - i) for i in range(more_than + 1, min(F, n) + 1)
               if n - i <= N - F) / comb(N, n)

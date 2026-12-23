"""Model 1: independent failures only. One shard per machine (README tiers)."""
from common import *

CODES = {  # name: (k, width, tolerance, bytes read per repaired byte)
    '3 copies': (1, 3, 2, 1.0),
    'RS 4+2': (4, 6, 2, 4.0),
    'RS 8+3': (8, 11, 3, 8.0),
    'RS 8+4': (8, 12, 4, 8.0),
    'RS 10+4': (10, 14, 4, 10.0),
    'LRC 12,2,2 (as 3-tolerant)': (12, 16, 3, 6.75),
}


def stripe_loss(code, N, disk, afr=None, lm=MACHINE_LOSS):
    k, n, m, rd = CODES[code]
    afr = disk['afr'] if afr is None else afr
    ld, lmach = afr / YEAR_H, lm / YEAR_H
    up = max(N - 1, 1)
    td, _ = rebuild_hours(disk['cap'] * FILL, rd, up, disk)
    tm, limit = rebuild_hours(disk['cap'] * FILL * disk['per_machine'], rd, up, disk)
    if N <= n:  # no spare machine: wait for a person
        tm += 72.0
    states, rates = [(a, b) for a in range(m + 1) for b in range(m + 1 - a)], {}
    for a, b in states:
        L = a + b
        frac = 1.0  # share of the lost data that is this degraded (worst first)
        for i in range(1, L):
            frac *= (n - i) / (N - i)
        out = {}
        for s, r in (((a + 1, b), (n - L) * ld), ((a, b + 1), (n - L) * lmach)):
            if s[0] + s[1] > m:
                s = 'LOST'
            out[s] = out.get(s, 0) + r
        d = disk['per_machine']  # two given disks share far fewer stripes than two machines
        if a:
            out[(a - 1, b)] = 1 / (DETECT_H + td * frac / d**(a - 1))
        if b:
            out[(a, b - 1)] = 1 / (DETECT_H + tm * frac / d**a)
        rates[(a, b)] = out
    mttdl = mean_time_to_absorb(rates, (0, 0), {'LOST'})
    return YEAR_H / mttdl, td, tm, limit


if __name__ == '__main__':
    rows = [('3 copies', 4), ('3 copies', 6), ('RS 4+2', 7), ('RS 4+2', 11), ('RS 8+3', 12), ('RS 8+3', 100),
            ('RS 8+3', 1000), ('RS 8+4', 13), ('RS 8+4', 100), ('RS 8+4', 1000),
            ('LRC 12,2,2 (as 3-tolerant)', 100), ('RS 10+4', 100)]
    for label, disk in (('HDD 12x24TB', HDD), ('NVMe 12x15.36TB', NVME)):
        print(f'\n{label}, {FILL:.0%} full. Per-object annual loss, independent failures only')
        print(f'{"code":28}{"mach":>5}{"disk rebuild h":>15}{"machine rebuild h":>18} {"limit":8}{"p/yr":>10}{"nines":>7}{"AFR 4.75%":>10}{"mach 5%":>9}{"mach 0":>8}')
        for c, N in rows:
            p, td, tm, lim = stripe_loss(c, N, disk)
            p2 = stripe_loss(c, N, disk, afr=0.0475)[0]
            p3 = stripe_loss(c, N, disk, lm=0.05)[0]
            p4 = stripe_loss(c, N, disk, lm=1e-9)[0]
            print(f'{c:28}{N:5}{td:15.2f}{tm:18.1f} {lim:8}{p:10.1e}{nines(p):7.1f}{nines(p2):10.1f}{nines(p3):9.1f}{nines(p4):8.1f}')

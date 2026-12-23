"""Model 2: add shared-cause events to the independent result.

loss/yr per object = independent + sum(event rate x fraction of objects lost).
Rates are judgement, given as low / mid / high. The point is the ordering and
the break-even values, not the exact totals.
"""
from common import *
from independent import stripe_loss, CODES

RACK_M = 3  # machines per rack used when racks >= 4


def rack_loss_fraction(N, racks, n, m):
    """Fraction of stripes lost if one rack is destroyed, spread evenly over racks."""
    per = N // racks
    if N % racks or N < n:
        raise ValueError
    if N > n * 2:                       # room to choose: even spread is possible
        return 1.0 if -(-n // racks) > m else 0.0
    return hyper_tail(N, per, n, m)     # stripe uses almost every machine


SHOCK = {'low': (0.02, 0.001), 'mid': (0.1, 0.005), 'high': (0.5, 0.01)}  # site power events/yr, P(machine data gone)
BATCH = {'low': (1e-5, 0.33), 'mid': (1e-4, 0.33), 'high': (1e-3, 0.33)}   # firmware time bomb: rate/yr, share of disks in batch
RACK = {'low': 1e-5, 'mid': 1e-4, 'high': 1e-3}                            # rack destroyed, per rack-year
SOFT = {'low': (1e-4, 1e-3), 'mid': (1e-3, 1e-2), 'high': (1e-2, 1e-2)}    # bug or operator: events/yr, share destroyed


def parts(code, N, racks, level, disk=HDD):
    k, n, m, _ = CODES[code]
    r, q = SHOCK[level]
    br, bq = BATCH[level]
    sr, sf = SOFT[level]
    return dict(independent=stripe_loss(code, N, disk)[0],
                power=r * binom_tail(n, q, m),
                batch=br * binom_tail(n, bq, m),
                rack=RACK[level] * racks * rack_loss_fraction(N, racks, n, m) / 1.0
                if racks > 1 else RACK[level],
                software=sr * sf)


if __name__ == '__main__':
    cases = [('3 copies', 3, 1), ('3 copies', 6, 3), ('RS 4+2', 8, 1), ('RS 4+2', 9, 3), ('RS 8+3', 12, 1), ('RS 8+3', 12, 3), ('RS 8+3', 12, 4),
             ('RS 8+4', 12, 1), ('RS 8+4', 12, 3), ('RS 8+4', 12, 4), ('RS 8+3', 100, 10), ('RS 8+4', 100, 10), ('RS 8+3', 1000, 50), ('RS 8+4', 1000, 50),
             ('LRC 12,2,2 (as 3-tolerant)', 100, 10)]
    for level in ('low', 'mid', 'high'):
        print(f'\n{level}: annual loss probability per object, by cause (HDD)')
        print(f'{"code":28}{"mach":>5}{"racks":>6}' + ''.join(f'{x:>13}' for x in ('independent', 'power', 'batch', 'rack', 'software')) + f'{"hw nines":>10}{"all nines":>10}')
        for c, N, racks in cases:
            p = parts(c, N, racks, level)
            hw = sum(v for a, v in p.items() if a != 'software')
            print(f'{c:28}{N:5}{racks:6}' + ''.join(f'{v:13.1e}' for v in p.values()) + f'{nines(hw):10.1f}{nines(sum(p.values())):10.1f}')
    print('\nBreak-even: largest P(machine data gone) in a once-a-decade power event that still leaves 1e-11/yr')
    for c in ('3 copies', 'RS 4+2', 'RS 8+3', 'RS 8+4'):
        k, n, m, _ = CODES[c]
        lo, hi = 1e-8, 0.5
        for _ in range(80):
            mid = (lo * hi) ** 0.5
            lo, hi = (mid, hi) if 0.1 * binom_tail(n, mid, m) < 1e-11 else (lo, mid)
        print(f'  {c:10} {lo:.2%}')
    print('Break-even software/operator: rate x share <= 1e-11, e.g. one event losing 1% of data every 1e9 cluster-years')

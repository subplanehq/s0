"""Model 5: metadata, scrubbing, sector errors, full clusters, growth, tails, uneven machines, code table."""
from common import *


def meta(N, copies, lose_at, afr, lm=MACHINE_LOSS, bytes_=280e9, fixed_h=None):
    """Raft range replicas on one SSD per machine. lose_at = replicas gone that count as loss."""
    r = (afr + lm) / YEAR_H
    t = DETECT_H + (fixed_h if fixed_h is not None else bytes_ / (min(N - 1, 100) * NET) / 3600)
    rates = {i: {} for i in range(lose_at)}
    for i in range(lose_at):
        rates[i][i + 1 if i + 1 < lose_at else 'LOST'] = (copies - i) * r
        if i:
            rates[i][i - 1] = 1 / t
    return YEAR_H / mean_time_to_absorb(rates, 0, {'LOST'}), t


print('Metadata, SSD AFR 0.9%, 280 GB per machine, 1% machine loss per year')
print(f'{"mach":>5}{"copies":>7}{"rebuild h":>10}{"quorum lost /yr":>17}{"all copies lost /yr":>20}')
for N, c in ((4, 3), (12, 3), (12, 5), (12, 7), (100, 3), (100, 5), (100, 7), (1000, 5), (1000, 7)):
    q, t = meta(N, c, c // 2 + 1, 0.009)
    a, _ = meta(N, c, c, 0.009)
    print(f'{N:5}{c:7}{t:10.2f}{q:17.1e}{a:20.1e}')
print('Ranges: 1,100 replicas x 1,000 machines / 7 copies = %d ranges, each about %d objects' % (1100 * 1000 / 7, 256e6 / 400))
print('Power event 0.1/yr, 0.5%% of machines lost: quorum lost 5 copies %.1e, 7 copies %.1e; all lost %.1e, %.1e' % (
    0.1 * binom_tail(5, .005, 2), 0.1 * binom_tail(7, .005, 3), 0.1 * .005**5, 0.1 * .005**7))

print('\nScrub and single-disk limits')
for tb in (20, 24, 30):
    print(f'  {tb} TB: full read or write at 275 MB/s {tb * 1e12 / 275e6 / 3600:.0f} h (at 200 MB/s average {tb * 1e12 / 200e6 / 3600:.0f} h); '
          + '; '.join(f'every {d} d = {tb * 1e12 / d / 86400 / 1e6:.0f} MB/s ({tb * 1e12 / d / 86400 / 200e6:.0%} of 200 MB/s)' for d in (7, 14, 30, 60)))

print('\nSector errors met when no redundancy is left (datasheet limit 1 sector per 1e15 bits)')
mach = 12 * 24e12 * FILL
for name, N, n, k, m in (('RS 4+2', 7, 6, 4, 2), ('RS 4+2', 11, 6, 4, 2), ('RS 8+3', 12, 11, 8, 3), ('RS 8+3', 100, 11, 8, 3), ('RS 8+4', 13, 12, 8, 4)):
    # data in stripes that lost m shards when m machines died = N*mach/n * P(all m dead machines in stripe)
    share = 1.0
    for i in range(m):
        share *= (n - i) / (N - i)
    stripes_bytes = N * mach / n                 # bytes per shard position
    read = stripes_bytes * share * k
    print(f'  {name} on {N}: {m} machines dead, {share:.1%} of stripes have no margin; must read {read / 1e12:,.0f} TB; expected bad sectors {read * 8 / 1e15:.1f}')

print('\nSelf-heal limit: highest fill at which one lost machine can be rebuilt without new hardware')
for N in (4, 7, 12, 13, 20, 50, 100):
    f = 0.95
    print(f'  {N:4} machines: {1 - 1 / N:.1%}. At 95% full, {min(1, (N - 1) * (1 - f) / f):.0%} of the lost machine fits')

print('\nTier change versus fair share')
for a, b, old, new in ((6, 7, 3.0, 1.5), (11, 12, 1.5, 1.375)):
    print(f'  {a} -> {b} machines: fair share moves {1 / b:.1%} of raw data; re-encoding all data reads 1.00x and writes {new:.3f}x the user data '
          f'= {new / (old / b):.0f} times the fair-share bytes')

print('\nTail: chance a write waits for a slow machine, each slow 1% of the time')
for n, need in ((3, 3), (3, 2), (6, 6), (11, 11), (11, 10), (12, 12), (12, 11), (14, 14)):
    print(f'  wait for {need} of {n}: {binom_tail(n, 0.01, n - need):.2%}')


def usable(caps, n, per_machine=1):
    """Raw bytes usable when each stripe puts at most per_machine shards on a machine."""
    lo, hi = 0.0, sum(caps)
    for _ in range(100):
        t = (lo + hi) / 2                        # number of stripes x shard
        lo, hi = (t, hi) if sum(min(c, per_machine * t) for c in caps) >= n * t else (lo, t)
    return lo * n


print('\nUneven machines: raw capacity that a code can really use')
for caps, label in (([100] * 11 + [400], '11x100 + 1x400'), ([100] * 6 + [288] * 6, '6x100 + 6x288')):
    for n, c, name in ((11, 1, '8+3'), (12, 1, '8+4 one per machine'), (12, 2, '8+4 up to two per machine'), (6, 1, '4+2')):
        print(f'  {label:16} {name:26} {usable(caps, n, c) / sum(caps):.0%}')

print('\nCode table (repair = shards read to rebuild one)')
print(f'{"code":26}{"raw/usable":>11}{"tolerates":>16}{"repair reads":>13}{"degraded read":>14}')
for name, k, n, tol, rep, deg in (
        ('3 copies', 1, 3, '2', 1, 1), ('RS 2+2', 2, 4, '2', 2, 2), ('RS 4+2', 4, 6, '2', 4, 4), ('RS 4+4', 4, 8, '4', 4, 4), ('RS 8+3', 8, 11, '3', 8, 8), ('RS 8+4', 8, 12, '4', 8, 8),
        ('RS 10+4', 10, 14, '4', 10, 10), ('LRC (12,2,2)', 12, 16, '3, 86% of 4', (14 * 6 + 2 * 12) / 16, 6),
        ('Clay 8+4 d=11', 8, 12, '4', 11 / 4, 11 / 4), ('Clay 10+4 d=13', 10, 14, '4', 13 / 4, 13 / 4), ('Hitchhiker 10+4', 10, 14, '4', 6.5, 6.5),
        ('Uniform Cauchy 96+9', 96, 105, 'not computed', 25.18, 25.18)):
    print(f'{name:26}{n / k:11.2f}{tol:>16}{rep:13.2f}{deg:14.2f}')

print('\nAverage repair traffic against scrub traffic, 12 x 24 TB per machine')
for N in (12, 100, 1000):
    disks = N * 12
    lost = disks * HDD['afr'] + 0.01 * disks      # disks per year, machine losses included
    rep = lost * HDD['cap'] * FILL * 9 / (YEAR_H * 3600)
    scrub = disks * HDD['cap'] * FILL / (30 * 86400)
    print(f'  {N:5} machines: repair (8 reads + 1 write) {rep / 1e6:8.1f} MB/s average; 30-day scrub {scrub / 1e6:10.0f} MB/s ({scrub / rep:.0f}x)')

print('\nSmall objects through a replicated SSD log, bytes written per user byte before compaction')
for tier, copies, code in (('4+2 tier', 3, 1.5), ('8+3 tier', 4, 1.375), ('8+4 tier', 4, 1.5)):
    print(f'  {tier}: log {copies} + coded {code} = {copies + code:.2f}; limit in spike 3 is 3 x {code} = {3 * code:.2f}')

"""Check that one RS(8,4) kernel serves 8+4 and 4+4, and that two 4+4 stripes merge by XOR of parity."""
import random
from itertools import combinations

EXP, LOG = [0] * 512, [0] * 256
x = 1
for i in range(255):
    EXP[i], LOG[x] = x, i
    x = (x << 1) ^ (0x11d if x & 0x80 else 0)
for i in range(255, 512):
    EXP[i] = EXP[i - 255]
mul = lambda a, b: 0 if not a or not b else EXP[LOG[a] + LOG[b]]
inv = lambda a: EXP[255 - LOG[a]]
CAUCHY = [[inv((8 + r) ^ c) for c in range(8)] for r in range(4)]


def parity(data, first=0):
    out = [0] * 4
    for r in range(4):
        for i, d in enumerate(data):
            out[r] ^= mul(CAUCHY[r][first + i], d)
    return out


def rank(rows):
    rows, rk = [r[:] for r in rows], 0
    for c in range(len(rows[0])):
        p = next((i for i in range(rk, len(rows)) if rows[i][c]), None)
        if p is None:
            continue
        rows[rk], rows[p] = rows[p], rows[rk]
        f = inv(rows[rk][c])
        rows[rk] = [mul(f, v) for v in rows[rk]]
        for i in range(len(rows)):
            if i != rk and rows[i][c]:
                g = rows[i][c]
                rows[i] = [a ^ mul(g, b) for a, b in zip(rows[i], rows[rk])]
        rk += 1
    return rk


def survives_all(first, k):
    rows = [[int(i == j) for j in range(k)] for i in range(k)] + [CAUCHY[r][first:first + k] for r in range(4)]
    sets = list(combinations(range(k + 4), k))
    return sum(rank([rows[i] for i in s]) == k for s in sets), len(sets)


print('8+4 decodable erasure sets: %d of %d' % survives_all(0, 8))
print('4+4 (columns 0-3): %d of %d' % survives_all(0, 4))
print('4+4 (columns 4-7): %d of %d' % survives_all(4, 4))
rng, ok = random.Random(1), 0
for _ in range(10000):
    a, b = [rng.randrange(256) for _ in range(4)], [rng.randrange(256) for _ in range(4)]
    ok += parity(a + b) == [p ^ q for p, q in zip(parity(a, 0), parity(b, 4))]
print(f'merge by XOR of parities equals full encode: {ok} of 10000')

"""Draws chart.svg for the README. The numbers are in the row() calls.
Needs: pip install fonttools brotli; npm pack @fontsource/dm-mono, unpacked.
Usage: python3 bench/chart.py package/files bench/chart.svg
Text is outlined, because GitHub shows README images without web fonts."""
import math, random, sys
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

fonts, out = sys.argv[1], sys.argv[2]
RED, BG, WHITE, GREY, DIM = '#d13d47', '#0c0c0c', '#ececec', '#a3a3a3', '#8a8a8a'
F = {w: TTFont(f'{fonts}/dm-mono-latin-{w}-normal.woff2') for w in (400, 500)}
W, H, SIZE = 1060, 424, 14.6
random.seed(7)
defs, body, seen = [], [], set()

def text(x, y, s, fill, size=SIZE, weight=400, right=False, track=0):
    f = F[weight]; cmap = f.getBestCmap(); gs = f.getGlyphSet()
    k = size / f['head'].unitsPerEm
    adv = gs[cmap[ord('a')]].width * k + track
    if right: x -= adv * len(s) - track
    p = SVGPathPen(gs, ntos=lambda v: f'{v:.1f}'.rstrip('0').rstrip('.'))
    for i, c in enumerate(s):
        gs[cmap[ord(c)]].draw(TransformPen(p, (k * 1, 0, 0, -k, x + i * adv, y)))
    body.append(f'<path fill="{fill}" d="{p.getCommands()}"/>')
    return x + adv * len(s)

def rough(x, y, w, h, j):
    """A block with slightly torn edges, like a marker stroke."""
    n = max(4, int(w / 9)); r = lambda: random.uniform(-j, j)
    top = [(x + w * i / n + (r() if 0 < i < n else 0), y + r()) for i in range(n + 1)]
    bot = [(x + w * i / n, y + h + r()) for i in range(n, -1, -1)]
    pts = ' '.join(f'{a:.1f},{b:.1f}' for a, b in top + bot)
    body.append(f'<polygon fill="{RED}" points="{pts}"/>')

BX, BW, BH, PX = 482, 208, 12, 1
BAYER = [[0,8,2,10],[12,4,14,6],[3,11,1,9],[15,7,13,5]]
def bar(y, share, seed):
    """Dithered red for s0, hatching up to RustFS at 100%."""
    w = max(2, round(BW * share)); d = ''
    for j in range(BH):
        run = None
        for i in range(w + 1):
            on = False
            if i < w:
                v = .66 + .2 * math.sin(i / 17 + j / 5 + seed * 2.1) + .2 * math.sin(i / 9 - j / 4 + seed)
                if i > w - 7: v += (i - w + 7) / 10
                on = v > (BAYER[j % 4][i % 4] + .5) / 16
            if on and run is None: run = i
            if not on and run is not None:
                d += f'M{BX+run} {y+j}h{i-run}v1h{run-i}z'; run = None
    body.append(f'<rect x="{BX+w}" y="{y}" width="{BW-w}" height="{BH}" fill="url(#h)"/>')
    body.append(f'<path fill="{RED}" shape-rendering="crispEdges" d="{d}"/>')

def heading(y, s):
    end = text(290, y, s, WHITE, track=.6)
    rough(290, y + 10, end - 290, 2.4, .7)

L, R1, R2, R3 = 290, 814, 916, 1032
# left column
text(28, 50, 'FAST ON SMALL OBJECTS', WHITE, 16, track=.3)
rough(28, 71, 58, 22, 1.1)
text(44, 87, '12×', BG, weight=500)
text(95, 87, 'more small', GREY)
text(28, 111, 'reads per second than', GREY)
text(28, 135, 'RustFS on the same machine.', GREY)
text(28, 183, 'Bars show time,', RED)
text(28, 207, 'so shorter is better.', RED)
text(28, 372, '2 cores, 1 disk, 1 copy,', DIM, 13)
text(28, 393, 'no TLS, every write synced.', DIM, 13)

def head(y, unit):
    text(L, y, unit, DIM); text(BX, y, 's0', RED)
    text(BX + BW, y, 'RustFS (100%)', DIM, right=True)
    text(R2, y, 's0', DIM, right=True); text(R3, y, 'RustFS', DIM, right=True)

def row(y, label, a, b, unit, higher, seed):
    share = b / a if higher else a / b
    x = 1 / share
    bar(y - 11, share, seed)
    text(L, y, label, WHITE)
    text(R1, y, (f'{x:.0f}' if x >= 10 else f'{x:.1f}') + '× faster', RED, right=True)
    text(R2, y, f'{a:,}{unit}', WHITE, right=True)
    text(R3, y, f'{b:,}{unit}', GREY, right=True)

heading(50, 'THROUGHPUT')
head(96, 'per second')
row(132, '4 KB writes', 13797, 1865, '', True, 1)
row(168, '4 KB reads', 57680, 4629, '', True, 3)
heading(230, 'TAIL LATENCY')
head(276, 'p99')
row(312, '4 KB writes', 13.7, 63.7, ' ms', False, 5)
row(348, '4 KB reads', 2.8, 28.2, ' ms', False, 2)
row(384, 'reads mid-checkpoint', 25, 352, ' ms', False, 4)

desc = ('4 KB writes: s0 13,797 per second, RustFS 1,865. 4 KB reads: 57,680 and 4,629. '
        '4 KB write p99: 13.7 ms and 63.7 ms. 4 KB read p99: 2.8 ms and 28.2 ms. '
        'Small read p99 during a checkpoint: 25 ms and 352 ms.')
open(out, 'w').write(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">
<title id="t">s0 against RustFS on small objects</title>
<desc id="d">{desc}</desc>
<defs><pattern id="h" width="6" height="6" patternUnits="userSpaceOnUse"><path d="M-1 7L7 -1M-1 1L1 -1M5 7L7 5" stroke="#4a4a4a" stroke-width=".8"/></pattern></defs>
<rect width="{W}" height="{H}" rx="6" fill="{BG}"/>
''' + '\n'.join(body) + '\n</svg>\n')

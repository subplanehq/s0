"""Draws chart.svg for the README. The numbers are in the panel() calls.
Needs fonttools and brotli, and the font from npm's @fontsource/dm-mono, unpacked.
Usage: python3 bench/chart.py package/files bench/chart.svg
Text is outlined, because GitHub shows README images without web fonts."""
import math, random, sys
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

fonts, out = sys.argv[1], sys.argv[2]
RED, BG, WHITE, GREY, DIM = '#d13d47', '#0c0c0c', '#ececec', '#a3a3a3', '#8a8a8a'
F = {w: TTFont(f'{fonts}/dm-mono-latin-{w}-normal.woff2') for w in (400, 500)}
W, H, SIZE = 1060, 748, 14.6
random.seed(7)
body, desc = [], []

def width(s, size): return len(s) * F[400]['hmtx']['a'][0] * size / F[400]['head'].unitsPerEm

def text(x, y, s, fill, size=SIZE, weight=400, right=False):
    f = F[weight]; cmap = f.getBestCmap(); gs = f.getGlyphSet()
    k = size / f['head'].unitsPerEm; adv = gs[cmap[ord('a')]].width * k
    if right: x -= adv * len(s)
    p = SVGPathPen(gs, ntos=lambda v: f'{v:.1f}'.rstrip('0').rstrip('.'))
    for i, c in enumerate(s):
        gs[cmap[ord(c)]].draw(TransformPen(p, (k, 0, 0, -k, x + i * adv, y)))
    body.append(f'<path fill="{fill}" d="{p.getCommands()}"/>')
    return x + adv * len(s)

def rough(x, y, w, h, j):
    n = max(4, int(w / 9)); r = lambda: random.uniform(-j, j)
    top = [(x + w * i / n + (r() if 0 < i < n else 0), y + r()) for i in range(n + 1)]
    bot = [(x + w * i / n, y + h + r()) for i in range(n, -1, -1)]
    body.append(f'<polygon fill="{RED}" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in top + bot)}"/>')

BAYER = [[0,8,2,10],[12,4,14,6],[3,11,1,9],[15,7,13,5]]
BW, BH = 200, 11
def bar(x, y, w, system, seed=0):
    w = max(2, round(w))
    if system == 1: body.append(f'<rect x="{x}" y="{y}" width="{w}" height="{BH}" fill="#858585"/>'); return
    if system == 2: body.append(f'<rect x="{x+.5}" y="{y+.5}" width="{w-1}" height="{BH-1}" fill="url(#h)" stroke="#5c5c5c"/>'); return
    d = ''
    for j in range(BH):
        run = None
        for i in range(w + 1):
            v = .74 + .2 * math.sin(i / 17 + j / 5 + seed * 2.1) + .2 * math.sin(i / 9 - j / 4 + seed) + max(0, i - w + 7) / 10
            on = i < w and v > (BAYER[j % 4][i % 4] + .5) / 16
            if on and run is None: run = i
            if not on and run is not None: d += f'M{x+run} {y+j}h{i-run}v1h{run-i}z'; run = None
    body.append(f'<path fill="{RED}" shape-rendering="crispEdges" d="{d}"/>')

NAMES = 's0', 'RustFS', 'SeaweedFS'
def panel(x, y, title, note, more, rows):
    end = text(x, y, title, WHITE); rough(x, y + 10, end - x, 2.4, .7)
    text(x + 484, y, note, RED, 13, right=True)
    for n, (label, sub, unit, *v) in enumerate(rows):
        top = y + 34 + n * 62
        text(x, top + 16, label, WHITE); text(x, top + 34, sub, DIM, 12)
        best = max(v) if more else min(v)
        for i, a in enumerate(v):
            by = top + i * 15
            w = BW * a / max(v)
            bar(x + 196, by, w, i, n + x)
            text(x + 196 + max(2, round(w)) + 8, by + 10, f'{a:,}{unit}', WHITE if a == best else GREY, 12.5, 500 if a == best else 400)
        desc.append(f'{label}, {sub}: ' + ', '.join(f'{s} {a:,}{unit}' for s, a in zip(NAMES, v)) + '.')

text(28, 44, 'SIZE, SPEED AND MEMORY', WHITE, 16)
lx = 1032 - (3 * 34 + 2 * 24 + width('s0RustFSSeaweedFS', SIZE))
for i, s in enumerate(NAMES):
    bar(round(lx), 34, 26, i, 2); lx = text(lx + 34, 44, s, RED if i == 0 else GREY) + 24
A, B = 28, 548
panel(A, 96, 'SPEED', 'longer is better', True, [
    ('Small writes', '4 KB, per second', '', 17472, 2395, 2320),
    ('Small reads', '4 KB, per second', '', 71182, 6120, 6189),
    ('Read big files', '128 MiB objects', ' MB/s', 2964, 1634, 1149),
    ('Save checkpoint', '8 writers', ' MB/s', 1298, 591, 240),
    ('Load a model', '2 GiB', ' MB/s', 2719, 1196, 830)])
panel(A, 482, 'WAITING', 'shorter is better', False, [
    ('Small write', 'slowest 1%', ' ms', 7.1, 49.8, 54.1),
    ('Read during save', 'slowest 1%', ' ms', 26, 383, 3065),
    ('Restart', 'after a crash', ' s', .17, .59, 18.5)])
panel(B, 96, 'MEMORY', 'shorter is better', False, [
    ('Idle', 'after start', ' MB', 25, 150, 115),
    ('Small files', '4 KB load, peak', ' MB', 155, 408, 671),
    ('AI loads', 'peak', ' MB', 131, 1009, 2166),
    ('2,000 slow uploads', 'peak', ' MB', 116, 4315, 5866)])
panel(B, 420, 'SIZE', 'shorter is better', False, [
    ('Download', 'container image', ' MB', 24.7, 286, 301),
    ('Program', 'one file', ' MB', 8.4, 754, 249)])
text(B, 630, 'White marks the best of the three.', GREY, 13)
for i, s in enumerate(('One shared cloud machine: 2 cores, 1 disk, 1 copy,', 'no TLS, every write synced. Gaps under 2× may be',
                       'noise. RustFS 1.1.0, SeaweedFS 4.59, 2026-12-24.')):
    text(B, 654 + i * 20, s, DIM, 13)

open(out, 'w').write(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">
<title id="t">s0, RustFS and SeaweedFS compared on size, speed and memory</title>
<desc id="d">{' '.join(desc)}</desc>
<defs><pattern id="h" width="6" height="6" patternUnits="userSpaceOnUse"><path d="M-1 7L7 -1M-1 1L1 -1M5 7L7 5" stroke="#6a6a6a" stroke-width=".9"/></pattern></defs>
<rect width="{W}" height="{H}" rx="6" fill="{BG}"/>
''' + '\n'.join(body) + '\n</svg>\n')

"""Draws logo.svg for the README and the web console's icon.svg.
Same lettering, red, dither and hatching as bench/chart.svg.
Needs: pip install fonttools brotli numpy scipy pillow; npm pack @fontsource/dm-mono, unpacked.
Usage: python3 logo/make.py package/files, then src/console/embed.sh"""
import io, sys
from pathlib import Path
import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage as nd

src, root = sys.argv[1], Path(__file__).resolve().parent.parent
RED, BG = '#d13d47', '#0c0c0c'
f = TTFont(f'{src}/dm-mono-latin-500-normal.woff2'); f.flavor = None
b = io.BytesIO(); f.save(b); b.seek(0)
S = 10                                    # samples per cell
font = ImageFont.truetype(b, 88 * S)
BAYER = np.array([[0,8,2,10],[12,4,14,6],[3,11,1,9],[15,7,13,5]])

def glyph(c):
    im = Image.new('L', (90 * S, 110 * S)); ImageDraw.Draw(im).text((18 * S, 0), c, 255, font)
    m = np.array(im) > 127
    m = nd.distance_transform_edt(~m) < 1.7 * S          # a little heavier than Medium
    return m[S//2::S, S//2::S]

def crop(m):
    x = np.where(m.any(0))[0]; return m[:, x[0]:x[-1] + 1]

s, z = crop(glyph('s')), crop(glyph('0'))
gap = 7
m = np.hstack([s, np.zeros((s.shape[0], gap), bool), z])
ys = np.where(m.any(1))[0]; m = m[ys[0]:ys[-1] + 1]
H, W = m.shape
hole = nd.binary_fill_holes(m) & ~m
hole[:, :s.shape[1] + gap] = False
edge = m & ~nd.binary_erosion(m, np.ones((3, 3)))
Y, X = np.mgrid[:H, :W]
v = .74 + .22 * np.sin(X / 11 + Y / 8) + .16 * np.sin(X / 6 - Y / 10 + 1)
red = m & (edge | (v > (BAYER[Y % 4, X % 4] + .5) / 16))

def path(a, ox, oy):
    d = ''
    for y in range(H):
        x = 0
        while x < W:
            if a[y, x]:
                e = x
                while e < W and a[y, e]: e += 1
                d += f'M{x+ox} {y+oy}h{e-x}v1h{x-e}z'; x = e
            else: x += 1
    return d

def hatch(a, ox, oy):
    """Diagonal lines across the cells of `a`. No SVG pattern: the console refuses files with url()."""
    d = ''
    for c in range(3 - (ox + oy) % 4, H + W, 4):
        x = max(0, c - H + 1)
        while x < W and x <= c:
            e = x
            while e < W and e <= c and a[c - e, e]: e += 1
            if e > x: d += f'M{x+ox} {c-x+1+oy}l{e-x} {x-e}'
            x = max(e, x + 1)
    return d

def svg(name, w, h, ox, oy, bg):
    tile = f'<rect width="{w}" height="{h}" rx="{round(w*.16)}" fill="{BG}"/>' if bg else ''
    grey = '#5a5a5a' if bg else '#8a8a8a'
    (root / name).write_text(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w*2}" height="{h*2}" role="img" aria-label="s0">
{tile}<path stroke="{grey}" stroke-width=".7" d="{hatch(hole, ox, oy)}"/>
<path fill="{RED}" shape-rendering="crispEdges" d="{path(red, ox, oy)}"/>
</svg>
''')

svg('logo/logo.svg', W + 4, H + 4, 2, 2, False)
q = max(W, H) + 26
svg('src/console/site/icon.svg', q, q, (q - W) // 2, (q - H) // 2, True)

"""Read the ProWORX ladder printout (image-only PDF) back into a character grid.

The printout is a fixed grid: 4.2 pt per column, 7.08 pt per row, first column at x=4.2 pt and
first row at y=3.96 pt. Rendered at 600 dpi that is exactly 35 x 59 pixels per character cell,
so each cell can be classified by nearest match against labelled glyph templates.
"""
import os, re, subprocess, tempfile
import numpy as np
from PIL import Image

DPI = 600
CW, CH = 35, 59
X0, Y0 = 35, 33
CROP = (6, 56)          # rows of the cell used for matching (skips ink spilling from rows above/below)
THR = 140


def render(pdf, page):
    with tempfile.TemporaryDirectory(dir=os.environ.get('OCR_TMP')) as td:
        subprocess.run(['pdftoppm', '-r', str(DPI), '-gray', '-f', str(page), '-l', str(page), pdf,
                        os.path.join(td, 'p')], check=True)
        f = [x for x in os.listdir(td) if x.endswith('.pgm')][0]
        return np.array(Image.open(os.path.join(td, f))) < THR


def cells(b):
    """Yield (row, col, crop) for every non-blank cell."""
    nrows = (b.shape[0] - Y0) // CH
    ncols = (b.shape[1] - X0) // CW
    g = b[Y0:Y0 + nrows * CH, X0:X0 + ncols * CW].reshape(nrows, CH, ncols, CW).transpose(0, 2, 1, 3)
    for r in range(nrows):
        for c in range(ncols):
            cell = g[r, c]
            if cell[CROP[0]:CROP[1]].any():
                yield r, c, cell


def feature(cell):
    a = cell[CROP[0]:CROP[1]].astype(np.float32)
    # 2x2 pooling smooths the half-pixel phase difference between even and odd columns
    a = a[:(a.shape[0] // 2) * 2, :(a.shape[1] // 2) * 2]
    return a.reshape(a.shape[0] // 2, 2, a.shape[1] // 2, 2).mean((1, 3)).reshape(-1)


class Reader:
    def __init__(self, glyph_file=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'glyphs.pkl')):
        import pickle
        self.C, self.lab = pickle.load(open(glyph_file, 'rb'))

    def page_text(self, b, max_dist=40.0):
        """Return (list of text lines, list of (row, col, distance) for doubtful cells)."""
        nrows = (b.shape[0] - Y0) // CH
        ncols = (b.shape[1] - X0) // CW
        grid = [[' '] * ncols for _ in range(nrows)]
        doubt = []
        items = list(cells(b))
        if items:
            Fm = np.array([feature(c) for _, _, c in items])
            for k in range(0, len(Fm), 2000):
                D = np.abs(Fm[k:k + 2000, None, :] - self.C[None, :, :]).sum(2)
                j = D.argmin(1); dist = D[np.arange(len(j)), j]
                for (r, c, cell), jj, dd in zip(items[k:k + 2000], j, dist):
                    ch = self.lab[jj]
                    if ch in '0O':      # zero has a centre dot, the letter O doesn't
                        ch = '0' if cell[26:36, 13:23].sum() > 10 else 'O'
                    grid[r][c] = ch
                    if dd > max_dist:
                        doubt.append((r, c, float(dd)))
        lines = [''.join(row).rstrip() for row in grid]
        # contacts always print as ]x[ (x = space, \\, P or N); ']' and 'l' look alike
        lines = [re.sub(r'([─])l([ \\PN])\[', r'\1]\2[', ln) for ln in lines]
        lines = [ln.replace('Segment·', 'Segment:') for ln in lines]
        return lines, doubt

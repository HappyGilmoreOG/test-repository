"""Parse ProWORX ladder printout pages (as recovered by gridocr) into 984-style networks.

Grid facts (from the printout):
  * a network is up to 7 rows x 11 columns
  * the element line of row r starts with the row digit then the rail ('1┼', '2├', ...)
  * rows are 5 text lines apart; the line after the element line holds addresses / node values
  * column j (1..11) occupies characters [2+15(j-1), 2+15j-1); the character at 15j+1 is the
    boundary to the right of column j, where vertical links are drawn
"""
import re

COLW = 15


def col_span(j):
    a = 2 + COLW * (j - 1)
    return a, a + COLW - 1          # [a, b) - excludes the boundary character


def bnd(j):
    return COLW * j + 1             # boundary right of column j


def ch(line, i):
    return line[i] if i < len(line) else ' '


ADDR = re.compile(r'([0134])(\d{5})')
CONTACT = re.compile(r'[\]l]([ \\PN])\[')
COIL = re.compile(r'\(([ LMS/RN])\)')


class Element:
    def __init__(self, kind, **kw):
        self.kind = kind
        self.__dict__.update(kw)

    def __repr__(self):
        d = {k: v for k, v in self.__dict__.items() if k != 'kind'}
        return '%s%s' % (self.kind, d)


class Network:
    def __init__(self, number, segment, title, page):
        self.number, self.segment, self.title, self.page = number, segment, title, page
        self.cells = {}          # (row, col) -> Element
        self.vlinks = set()      # (row, j): link between row and row+1 at boundary right of column j
        self.blocks = []         # Element('block', name, col, rows, nodes, inputs, outputs)
        self.problems = []


def parse_page(lines, page_no):
    """Return a Network, or None if the page holds no network."""
    title = lines[0].split('  ')[0].strip() if lines else ''
    if re.match(r'^\d\d[·:]\d\d', title):
        title = ''
    hdr = None
    for i, l in enumerate(lines[:8]):
        m = re.search(r'NETWORK\s+(\d+)\s+Segment[:·]\s*(\d+)', l)
        if m:
            hdr = (int(m.group(1)), int(m.group(2)), i)
    if not hdr:
        return None
    net = Network(hdr[0], hdr[1], title, page_no)
    # OCR clean-up: stray '═' inside drawn lines, 'T1 0' for 'T1.0'
    lines = [re.sub(r'(?<=[─┬┌])═|═(?=[─┬┐])', '─', l) for l in lines]
    lines = [re.sub(r'\bT1 0\b', 'T1.0', l) for l in lines]
    rowline = {}
    for i, l in enumerate(lines):
        m = re.match(r'^([1-7])[├┼┤│]', l)
        if m and i > hdr[2]:
            rowline[int(m.group(1))] = i
    if not rowline:
        net.problems.append('no rows found')
        return net
    get = lambda i: lines[i] if 0 <= i < len(lines) else ''
    rows = sorted(rowline)

    # ---- function blocks: find box tops '┬────' / '┌───' starting at a column's first character
    for r in rows:
        L = get(rowline[r])
        for j in range(1, 12):
            a, b = col_span(j)
            seg = L[a:b] if a < len(L) else ''
            # a block's top edge: box corner at column start, 12 '─' then corner
            if len(seg) >= 14 and seg[0] in '┬┌' and seg[13] in '┬┐' and set(seg[1:13]) <= {'─'}:
                # walk down: find the bottom edge '└───...───┘' on an address line
                blk_rows = [r]
                rr = r
                nodes = []
                while True:
                    addr_line = get(rowline[rr] + 1)
                    val = addr_line[a:b].replace('│', ' ').replace('└', ' ').replace('┘', ' ').replace('─', ' ').strip()
                    nodes.append(val)
                    if ch(addr_line, a) == '└':
                        break
                    rr += 1
                    if rr not in rowline:
                        net.problems.append('block at col %d row %d has no bottom' % (j, r))
                        break
                    blk_rows.append(rr)
                name = get(rowline[blk_rows[-1]])[a:b].replace('┤', ' ').replace('├', ' ').replace('│', ' ').strip()
                inputs = [ch(get(rowline[x]), a) in '┤┬┼' or ch(get(rowline[x]), a - 1) in '─┴┬┼' for x in blk_rows]
                outputs = [ch(get(rowline[x]), b - 1) in '├┬┼' and ch(get(rowline[x]), b) in '─┬┴┼·' for x in blk_rows]
                descs = [[get(rowline[x] - k)[a + 1:a + 13].replace('│', ' ').strip() for k in (3, 2, 1)]
                         for x in blk_rows]
                blk = Element('block', name=name, col=j, rows=blk_rows, nodes=nodes, inputs=inputs, outputs=outputs,
                              descs=descs)
                net.blocks.append(blk)
                for x in blk_rows:
                    net.cells[(x, j)] = blk

    # ---- contacts, coils, shorts
    for r in rows:
        L = get(rowline[r]); A = get(rowline[r] + 1)
        for j in range(1, 12):
            if (r, j) in net.cells:
                continue
            a, b = col_span(j)
            seg = L[a:b] if a < len(L) else ''
            aseg = A[a:b] if a < len(A) else ''
            if not seg.strip():
                continue
            m = CONTACT.search(seg)
            if m:
                am = ADDR.search(aseg)
                kind = {' ': 'NO', '\\': 'NC', 'P': 'POS', 'N': 'NEG'}[m.group(1)]
                net.cells[(r, j)] = Element('contact', type=kind, addr=am.group(0) if am else None,
                                            desc=[get(rowline[r] - k)[a + 1:a + 13].strip() for k in (3, 2, 1)])
                if not am:
                    net.problems.append('contact without address at row %d col %d' % (r, j))
                continue
            m = COIL.search(seg)
            if m:
                am = ADDR.search(aseg)
                net.cells[(r, j)] = Element('coil', type=m.group(1), addr=am.group(0) if am else None,
                                            desc=[get(rowline[r] - k)[a + 1:a + 13].strip() for k in (3, 2, 1)])
                if not am:
                    net.problems.append('coil without address at row %d col %d' % (r, j))
                continue
            core = seg.strip(' ')
            if core and set(core) <= set('─·┬┴┼├┤'):
                # a short only if it runs across the cell (both ends drawn)
                if seg[0] in '─·' and seg[-1] in '─·┬┴┼':
                    net.cells[(r, j)] = Element('short')
                continue
            net.problems.append('unrecognised cell row %d col %d: %r' % (r, j, seg))

    # ---- vertical links: '│' or a junction on the line under row r at a boundary, continuing to row r+1
    for r in rows:
        if r + 1 not in rowline:
            continue
        for j in range(0, 11):
            x = bnd(j) if j else 1
            if j == 0:
                continue  # left rail powers every row
            below = [ch(get(i), x) for i in range(rowline[r] + 1, rowline[r + 1])]
            if all(c in '│┼' for c in below) and ch(get(rowline[r]), x) in '┬┼├┤│' and ch(get(rowline[r + 1]), x) in '┴┼├┤│':
                net.vlinks.add((r, j))
    return net

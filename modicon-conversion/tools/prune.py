"""Find (and optionally remove) converted PET11210 rungs whose results nothing uses.

usage: python3 prune.py <merged .L5X> <mode> [<out .L5X> <removed-rungs csv>]
mode:
  link    keep only what feeds the PXRF link (Modicon_Link reads), the blocks still to rebuild (MSTR / PID2 ...) and
          anything they depend on
  safe    as 'link', plus every coil (could be a field output) and every documented register
          (has a descriptor in the printout: HMI / other PLCs may read it)
Without an output file it only reports.

Works per rung: a rung is kept if anything it writes is read by a kept rung or is a root. Scratch tags
(MathT*, Idx, BM_*) are rung-local. Indexed table references are given their full possible range.
"""
import csv
import re
import sys

src, mode = sys.argv[1], sys.argv[2]
out_l5x = sys.argv[3] if len(sys.argv) > 3 else None
out_csv = sys.argv[4] if len(sys.argv) > 4 else None
raw = open(src, 'rb').read()
bom = raw.startswith(b'\xef\xbb\xbf')
s = raw.decode('utf-8-sig')
p0 = s.find('<Program Name="PET11210"')
p1 = s.find('</Program>', p0)
prog = s[p0:p1]

SIZE = {}
for nm, dim in re.findall(r'<Tag Name="(Mod_\w+)" TagType="Base" DataType="\w+" Dimensions="(\d+)"', s):
    SIZE[nm] = int(dim)
SCRATCH = {'MathT1', 'MathT2', 'MathT3', 'Idx', 'BM_Src', 'BM_Dst', 'BM_K', 'BM_B', 'BM_W'}
desc_addr = set()
for nm, body in re.findall(r'<Tag Name="(Mod_\w+)" .*?<Comments>(.*?)</Comments>', s, re.S):
    for i in re.findall(r'Operand="\[(\d+)\]"', body):
        desc_addr.add((nm, int(i)))

routines = {}
for name, body in re.findall(r'<Routine Name="(\w+)" Type="RLL">(.*?)</Routine>', prog, re.S):
    rungs = []
    for m in re.finditer(r'<Rung Number="\d+" Type="N">(?:<Comment>(<!\[CDATA\[.*?\]\]>)</Comment>)?<Text>(<!\[CDATA\[.*?\]\]>)</Text></Rung>',
                         body, re.S):
        rungs.append((m.group(0), (m.group(1) or '')[9:-3], m.group(2)[9:-3]))
    routines[name] = rungs


def split_args(a):
    out, d, cur = [], 0, ''
    for ch in a:
        if ch in '([':
            d += 1
        elif ch in ')]':
            d -= 1
        if ch == ',' and d == 0:
            out.append(cur.strip())
            cur = ''
        else:
            cur += ch
    out.append(cur.strip())
    return out


def instrs(t):
    i = 0
    while True:
        m = re.compile(r'([A-Z][A-Z0-9_]*)\(').search(t, i)
        if not m:
            return
        j, d = m.end(), 1
        while d:
            d += {'(': 1, ')': -1}.get(t[j], 0)
            j += 1
        yield m.group(1), split_args(t[m.end():j - 1])
        i = j


def refs(expr, bounds):
    """element keys an operand / expression touches; None = unknown"""
    keys = set()
    for m in re.finditer(r'([A-Za-z_]\w*)(\[([^\]]*)\])?', expr):
        nm, idx = m.group(1), m.group(3)
        if nm in SCRATCH or re.fullmatch(r'[A-Z]{2,4}', nm) or nm in ('MOD', 'AND', 'OR', 'XOR', 'NOT', 'ABS', 'ALL'):
            continue
        if expr[m.end():m.end() + 1] == '(':      # function name in an expression
            continue
        if idx is None:
            keys.add(nm)
        elif idx.isdigit():
            keys.add((nm, int(idx)))
        else:
            lo, hi = bounds(nm, idx)
            if lo is None:
                return None
            keys.update((nm, k) for k in range(lo, hi + 1))
    return keys


def analyse(t):
    """-> (reads, writes, unknown_write)"""
    lims = {a[1]: int(a[2]) for n, a in instrs(t) if n == 'LIM' and a[0] == '0' and a[2].isdigit()}
    cptidx = re.search(r'CPT\(Idx,\(MathT1-MathT2\)/16\+(\d+)\)', t)
    movs = {a[1]: int(a[0]) for n, a in instrs(t) if n == 'MOV' and a[0].isdigit()}

    def bounds(nm, idx):
        size = SIZE.get(nm, 0)
        m = re.fullmatch(r'Idx\+(\d+)', idx)
        if m and 'Idx' in lims:
            return int(m.group(1)), int(m.group(1)) + lims['Idx']
        if m:                                          # pointer * length: anything from the base up
            return int(m.group(1)), size - 1
        if idx == 'Idx' and cptidx:
            lo = int(cptidx.group(1))
            return lo, lo + lims.get('MathT1', 16 * 64) // 16
        m = re.fullmatch(r'(\w+)\.POS\+(\d+)', idx)
        if m:
            ln = re.search(r'FSC\(%s,(\d+)' % m.group(1), t)
            return int(m.group(2)), int(m.group(2)) + int(ln.group(1)) if ln else size - 1
        return None, None

    reads, writes, unk = set(), set(), False

    def R(e):
        nonlocal reads
        k = refs(e, bounds)
        if k is None:
            reads |= {'*ALL*'}
        else:
            reads |= k

    def W(e):
        nonlocal unk
        k = refs(e, bounds)
        if k is None:
            unk = True
        else:
            writes.update(k)
    for n, a in instrs(t):
        if n in ('XIC', 'XIO', 'GRT', 'GEQ', 'LES', 'LEQ', 'EQU', 'NEQ', 'LIM', 'CMP', 'JSR', 'NOP', 'AFI'):
            for x in a:
                R(x)
        elif n in ('OTE', 'OTL', 'OTU', 'RES', 'CLR'):
            W(a[0])
        elif n == 'ONS':
            R(a[0])
            W(a[0])
        elif n in ('TON', 'RTO', 'CTU', 'CTD'):
            R(a[0])
            W(a[0])
        elif n == 'CPT':
            W(a[0])
            R(a[1])
        elif n in ('MOV', 'ABS', 'NOT'):
            R(a[0])
            W(a[1])
        elif n in ('ADD', 'SUB', 'MUL', 'DIV', 'MOD', 'AND', 'OR', 'XOR'):
            R(a[0])
            R(a[1])
            W(a[2])
        elif n == 'COP':
            ln = int(a[2]) if a[2].isdigit() else None
            for e, f in ((a[0], R), (a[1], W)):
                m = re.fullmatch(r'(\w+)\[(\d+)\]', e)
                if m and ln:
                    for k in range(ln):
                        (reads if f is R else writes).add((m.group(1), int(m.group(2)) + k))
                elif re.fullmatch(r'(\w+)\[Idx\+(\d+)\]', e) and ln:
                    m = re.fullmatch(r'(\w+)\[Idx\+(\d+)\]', e)
                    rng = range(int(m.group(2)), SIZE.get(m.group(1), 0))
                    (reads.update if f is R else writes.update)((m.group(1), k) for k in rng)
                else:
                    f(e)
        elif n == 'FSC':
            R(a[0])
            W(a[0])
            R(a[4])
        elif n == 'FOR':
            h, cnt = a[0], int(a[3]) + 1
            a_, b_ = movs.get('BM_Src'), movs.get('BM_Dst')
            if a_ is None or b_ is None:
                unk = True
                reads.add('*ALL*')
                continue
            if h == 'Words_To_Coils':
                reads.update(('Mod_HR', a_ + k) for k in range((cnt + 15) // 16))
                writes.update(('Mod_Coil', b_ + k) for k in range(cnt))
            else:
                arr = 'Mod_Coil' if h == 'Coils_To_Words' else 'Mod_DI'
                reads.update((arr, a_ + k) for k in range(cnt))
                writes.update(('Mod_HR', b_ + k) for k in range((cnt + 15) // 16))
        elif n == 'SUB' or n == 'MOD':
            pass
        else:
            for x in a:                     # unknown instruction: read everything, write unknown
                R(x)
            unk = True
    return reads, writes, unk


def addr_key(text):
    """984 addresses named in a NOT CONVERTED comment -> keys (with table length)"""
    out = set()
    for m in re.finditer(r'\b([0134])(\d{5})\b', text):
        nm = {'0': 'Mod_Coil', '1': 'Mod_DI', '3': 'Mod_IR', '4': 'Mod_HR'}[m.group(1)]
        out.add((nm, int(m.group(2))))
    ln = re.search(r'#0*(\d+)', text)
    if ln:
        for nm, i in list(out):
            out.update((nm, i + k) for k in range(min(int(ln.group(1)), 256)))
    return out


# ---------------------------------------------------------------- build the rung list
items = []      # (routine, index, reads, writes, unknown, fixed)
for rt, rungs in routines.items():
    for k, (xml, com, t) in enumerate(rungs):
        # the FOR helpers are accounted for at each FOR call
        r, w, u = (set(), set(), False) if rt.endswith(('_To_Coils', '_To_Words')) else analyse(t)
        fixed = rt in ('MainRoutine', 'IO_Map', 'Modicon_Link', 'Words_To_Coils', 'Coils_To_Words', 'Inputs_To_Words')
        roots = set()
        if 'NOT CONVERTED' in com:
            fixed = True
            roots = addr_key(com.split('NOT CONVERTED')[0])
        items.append([rt, k, r | roots, w, u, fixed])

need = set()
if mode == 'safe':
    need |= {('Mod_Coil', i) for i in range(SIZE['Mod_Coil'])}
    need |= {x for x in desc_addr if x[0] in ('Mod_HR', 'Mod_IR')}
keep = [bool(it[5] or it[4]) for it in items]
writers = {}
for k, it in enumerate(items):
    for key in it[3]:
        writers.setdefault(key, []).append(k)
all_reads = False
work = [k for k in range(len(items)) if keep[k]]


def needs(keys):
    for key in keys:
        for k in writers.get(key, ()):
            if not keep[k]:
                keep[k] = True
                work.append(k)


needs(need)
seen = set(need)
while work:
    k = work.pop()
    r = items[k][2]
    if '*ALL*' in r and not all_reads:
        all_reads = True
        for j in range(len(items)):
            if not keep[j]:
                keep[j] = True
    new = r - seen - {'*ALL*'}
    seen |= new
    needs(new)

seg = [k for k, it in enumerate(items) if it[0].startswith('Seg')]
kept = [k for k in seg if keep[k]]
print('mode %s: converted logic rungs %d, kept %d, removable %d (%.0f%%)%s' % (
    mode, len(seg), len(kept), len(seg) - len(kept), 100.0 * (len(seg) - len(kept)) / len(seg),
    '  [an unbounded read kept everything]' if all_reads else ''))
per = {}
for k in seg:
    per.setdefault(items[k][0], [0, 0])[keep[k]] += 1
print('  per segment (removed / kept): ' + ', '.join('%s %d/%d' % (r, a, b) for r, (a, b) in sorted(per.items())))

if out_l5x:
    removed = []
    newprog = prog
    for rt, rungs in routines.items():
        if not rt.startswith('Seg'):
            continue
        idx = [k for k, it in enumerate(items) if it[0] == rt]
        new, carry = [], ''
        for k in idx:
            xml, com, t = rungs[items[k][1]]
            if keep[k]:
                if carry:      # a removed rung carried the network header: move it to the next kept rung
                    com = carry + ('\n' + com if com else '')
                    carry = ''
                new.append((com, t))
            else:
                removed.append([rt, items[k][1], com.replace('\n', ' | '), t])
                if com.startswith('NETWORK'):
                    head = com.split('\n')[0]
                    carry = (carry + '\n' if carry else '') + head + ' (some rungs of this network removed: unused)'
        if not new:
            new = [((carry + '\n' if carry else '') + 'All rungs of this segment were removed as unused.', 'NOP();')]
        body = '\n'.join('<Rung Number="%d" Type="N">%s<Text><![CDATA[%s]]></Text></Rung>'
                         % (n, ('<Comment><![CDATA[%s]]></Comment>' % c) if c else '', t) for n, (c, t) in enumerate(new))
        m = re.search(r'(<Routine Name="%s" Type="RLL">.*?<RLLContent>).*?(</RLLContent>)' % rt, newprog, re.S)
        newprog = newprog[:m.start()] + m.group(1) + '\n' + body + '\n' + m.group(2) + newprog[m.end():]
    # program tags nothing references any more
    texts = ' '.join(re.findall(r'<Text><!\[CDATA\[(.*?)\]\]></Text>', newprog, re.S))
    used = set(re.findall(r'[A-Za-z_]\w*', texts))
    dropped = []

    def droptag(m):
        if m.group(1) in used or m.group(1) in SCRATCH:
            return m.group(0)
        dropped.append(m.group(1))
        return ''
    tags_start = newprog.find('<Tags>')
    tags_end = newprog.find('</Tags>')
    tags = re.sub(r'<Tag Name="(\w+)" TagType="Base" DataType="(?:TIMER|COUNTER|CONTROL)".*?</Tag>\n?', droptag,
                  newprog[tags_start:tags_end], flags=re.S)
    newprog = newprog[:tags_start] + tags + newprog[tags_end:]
    out = s[:p0] + newprog + s[p1:]
    open(out_l5x, 'wb').write((b'\xef\xbb\xbf' if bom else b'') + out.encode('utf-8'))
    with open(out_csv, 'w', newline='') as f:
        cw = csv.writer(f)
        cw.writerow(['Routine', 'Original rung number', 'Rung comment', 'Rung text'])
        cw.writerows(removed)
    print('removed %d rungs, %d timer/counter/control tags' % (len(removed), len(dropped)))

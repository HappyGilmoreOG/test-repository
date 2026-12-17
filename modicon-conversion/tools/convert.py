"""Convert OCR'd ProWORX 984 ladder pages into a Studio 5000 project (.L5X) that uses only
built-in Logix instructions: no Add-On Instructions and no user-defined data types.

Usage: python3 convert.py <ocr dir> <output dir> [controller] [firmware major]
       e.g. python3 convert.py printout_text studio5000 1756-L83E 32

Writes:
  PET11210.L5X                  full controller project (open with File > Open)
  PET11210_Review_List.csv      blocks that need engineering review
  PET11210_Address_Descriptors_From_Printout.csv   descriptor text harvested from the printout
  conversion_report.txt         statistics

Modicon memory becomes four controller-scope arrays indexed by the Modicon address number:
  Coil[n] = 0n (0x)   DI[n] = 1n (1x)   IR[n] = 3n (3x)   HR[n] = 4n (4x)   (IR / HR are DINT)
"""
import collections, csv, glob, os, re, sys, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ladder as L

NAME = 'PET11210'
ocr_dir, out_dir = sys.argv[1], sys.argv[2]
CPU = sys.argv[3] if len(sys.argv) > 3 else '1756-L83E'
REV = int(sys.argv[4]) if len(sys.argv) > 4 else 32
os.makedirs(out_dir, exist_ok=True)

# ================================================================ load networks and short comments
nets, short, bodies, dupes = [], {}, {}, 0
for f in sorted(glob.glob(os.path.join(ocr_dir, 'page_*.txt'))):
    page = int(re.search(r'(\d+)\.txt$', f).group(1))
    lines = open(f, encoding='utf-8').read().split('\n')
    if any('Reference Short Comment' in l for l in lines[:6]):
        for half in (slice(0, 60), slice(60, None)):
            cur = None
            for l in lines[5:]:
                l = l[half]
                m = re.match(r'^ (N\d{4}|[0134]\d{5})\s+(.*)$', l)
                if m:
                    cur = m.group(1)
                    short[cur] = [m.group(2).strip()]
                elif cur and l.strip():
                    short[cur].append(l.strip())
                elif cur:
                    cur = None
        continue
    n = L.parse_page(lines, page)
    if n:
        body = '\n'.join(lines[2:])
        if bodies.get((n.segment, n.number)) == body:
            dupes += 1                  # the printout repeats the last network after each comment section
            continue
        bodies[(n.segment, n.number)] = body
        nets.append(n)
short = {k: ' '.join(v) for k, v in short.items()}

KIND = {'0': 1, '1': 2, '3': 3, '4': 4}
ARR = {1: 'Coil', 2: 'DI', 3: 'IR', 4: 'HR'}


def node(v):
    """node text -> (kind, index); '#00500' -> (0, 500); '407266' -> (4, 7266)"""
    v = (v or '').strip()
    m = re.fullmatch(r'#(\d{1,5})', v)
    if m:
        return 0, int(m.group(1))
    m = re.fullmatch(r'([0134])(\d{5})', v)
    if m:
        return KIND[m.group(1)], int(m.group(2))
    return None


def ref(addr):
    k, i = node(addr)
    return '%s[%d]' % (ARR[k], i)


def unique(xs):
    seen, out = set(), []
    for x in xs:
        if id(x) not in seen:
            seen.add(id(x))
            out.append(x)
    return out


# ================================================================ descriptors and memory sizes
desc = collections.defaultdict(collections.Counter)
maxidx = collections.Counter()
for n in nets:
    for e in unique(n.cells.values()):
        if e.kind in ('contact', 'coil') and e.addr:
            t = ' '.join(x for x in e.desc if x)
            if t:
                desc[e.addr][t] += 1
            vals = [e.addr]
        elif e.kind == 'block':
            for v, d in zip(e.nodes, e.descs):
                t = ' '.join(x for x in d if x)
                if t and node(v) and node(v)[0]:
                    desc[v][t] += 1
            vals = e.nodes
        else:
            vals = []
        for v in vals:
            nd = node(v)
            if nd and nd[0]:
                maxidx[nd[0]] = max(maxidx[nd[0]], nd[1])


def rup(x, m=32):
    return (x + m) // m * m


SIZE = {1: rup(max(30000, maxidx[1] + 512)), 2: rup(max(960, maxidx[2] + 64)),
        3: max(600, maxidx[3] + 64) + 1, 4: max(32000, maxidx[4] + 256) + 1}

# ================================================================ boolean power-flow expressions
TRUE, FALSE = ('T',), ('F',)


def AND(*xs):
    out = []
    for x in xs:
        if x == FALSE:
            return FALSE
        if x == TRUE:
            continue
        out.extend(x[1] if x[0] == 'and' else [x])
    return TRUE if not out else out[0] if len(out) == 1 else ('and', out)


def OR(*xs):
    out = []
    for x in xs:
        if x == TRUE:
            return TRUE
        if x == FALSE:
            continue
        for y in (x[1] if x[0] == 'or' else [x]):
            if y not in out:
                out.append(y)
    return FALSE if not out else out[0] if len(out) == 1 else ('or', out)


def size(x):
    return 1 if x[0] in ('lit', 'T', 'F') else sum(size(y) for y in x[1])


def rll(x):
    if x == TRUE:
        return ''
    if x == FALSE:
        return 'AFI()'
    if x[0] == 'lit':
        return x[1]
    if x[0] == 'and':
        return ''.join(rll(y) for y in x[1])
    return '[' + ','.join(rll(y) for y in x[1]) + ']'


def lit(s):
    return ('lit', s)


def branch(legs):
    legs = [l for l in legs if l]
    return '' if not legs else legs[0] if len(legs) == 1 else '[' + ','.join(legs) + ']'


# ================================================================ tag bookkeeping
review, stats = [], collections.Counter()
counters = collections.Counter()           # Edge / Pwr / Q array sizes
qcomment = {}                              # Q[k] -> comment
pwrcomment = {}
timers, ctrs, ctrls = {}, {}, {}           # tag name -> (preset, comment)
helpers_used = set()


def alloc(arr, comment=None):
    k = counters[arr]
    counters[arr] += 1
    if comment and arr == 'Q':
        qcomment[k] = comment
    if comment and arr == 'Pwr':
        pwrcomment[k] = comment
    return '%s[%d]' % (arr, k)


def tagname(base):
    """unique Logix tag name"""
    nm, i = base, 2
    while nm in timers or nm in ctrs or nm in ctrls:
        nm = '%s_%d' % (base, i)
        i += 1
    return nm


UNIT = {'T1.0': 1000, 'T0.1': 100, 'T.01': 10}
WORD = {3, 4}          # node kinds that are registers


# ================================================================ one network
def convert(net):
    parent = {}

    def find(a):
        while parent.get(a, a) != a:
            a = parent[a]
        return a
    for (r, j) in net.vlinks:
        a, b = find((r, j)), find((r + 1, j))
        if a != b:
            parent[a] = b
    members = collections.defaultdict(list)
    for r in range(1, 8):
        for j in range(0, 12):
            members[find((r, j))].append((r, j))

    def consumed(r, j):
        """is the node right of column j in row r used by anything further right?"""
        return any(net.cells.get((rr, jj + 1)) is not None for (rr, jj) in members[find((r, j))])

    memo, out_expr, rungs, edge_pre, pending = {}, {}, [], [], []
    where = 'seg %d net %d p%d' % (net.segment, net.number, net.page)

    def flag(block, why):
        review.append((net.page, net.segment, net.number, block, why))

    def contact_lit(e):
        if e.type == 'NO':
            return lit('XIC(%s)' % ref(e.addr))
        if e.type == 'NC':
            return lit('XIO(%s)' % ref(e.addr))
        k = counters['Edge']
        counters['Edge'] += 1
        ins = 'XIC' if e.type == 'POS' else 'XIO'
        edge_pre.append(('Transitional contact %s %s: one-scan pulse' % ('-]P[-' if e.type == 'POS' else '-]N[-', e.addr),
                         '%s(%s)ONS(EdgeMem[%d])OTE(Edge[%d]);' % (ins, ref(e.addr), k, k)))
        return lit('XIC(Edge[%d])' % k)

    def power(r, j):
        if j == 0:
            return TRUE
        key = find((r, j))
        if key in memo:
            return memo[key]
        memo[key] = FALSE
        terms = []
        for (rr, jj) in members[key]:
            e = net.cells.get((rr, jj))
            if e is None:
                continue
            if e.kind == 'contact':
                terms.append(AND(power(rr, jj - 1), contact_lit(e)))
            elif e.kind == 'short':
                terms.append(power(rr, jj - 1))
            elif e.kind == 'block':
                terms.append(out_expr.get((id(e), e.rows.index(rr)), FALSE))
        x = OR(*terms)
        if size(x) > 24:
            p = alloc('Pwr', 'power node %s row %d col %d' % (where, r, j))
            pending.append(('', '%sOTE(%s);' % (rll(x), p)))
            stats['intermediate power bits'] += 1
            x = lit('XIC(%s)' % p)
        memo[key] = x
        return x

    def as_bit(x, what):
        """a boolean expression usable inside a rung: constant, a single contact, or a Pwr bit"""
        if x in (TRUE, FALSE) or (x[0] == 'lit' and re.fullmatch(r'XI[CO]\([^()]*\)', x[1])):
            return x
        p = alloc('Pwr', what)
        pending.append(('', '%sOTE(%s);' % (rll(x), p)))
        return lit('XIC(%s)' % p)

    def neg(x):
        if x == TRUE:
            return FALSE
        if x == FALSE:
            return TRUE
        s = x[1]
        return lit(('XIO' if s.startswith('XIC') else 'XIC') + s[3:])

    def emit(comment, text):
        rungs.extend(pending)
        pending.clear()
        rungs.append((comment, text))

    # ---------------------------------------------------------------- blocks
    def do_block(b, j):
        nm = b.name
        nodes = [node(v) for v in b.nodes]
        if None in nodes:
            flag(nm, 'unreadable node value %r' % b.nodes)
            return
        ins = [power(x, j - 1) for x in b.rows]
        while len(ins) < 3:
            ins.append(FALSE)
        en = ins[0]
        cond = rll(en)
        use = [consumed(x, j) for x in b.rows] + [False] * 3
        title = '984 %s  %s  (top / %sbottom)' % (nm, ' / '.join(b.nodes), 'middle / ' if len(b.nodes) > 2 else '')
        stats['block ' + nm] += 1

        def op(k):
            kind, i = nodes[k]
            return str(i) if kind == 0 else '%s[%d]' % (ARR[kind], i)

        def nxt(k, d=1):
            kind, i = nodes[k]
            return '%s[%d]' % (ARR[kind], i + d)

        def q(k, what):
            """Q bit for output k (0-based) if something uses it"""
            if not use[k]:
                return None
            bit = alloc('Q', '%s %s: %s (%s)' % (nm, b.nodes[0], what, where))
            out_expr[(id(b), k)] = lit('XIC(%s)' % bit)
            return bit

        def word_ok(*ks):
            for k in ks:
                if nodes[k][0] not in WORD and nodes[k][0] != 0:
                    flag(nm, 'bit table used as a register operand - check')
                    return False
            return True

        if nm in UNIT:                                          # ---- timers
            unit = UNIT[nm]
            kind_acc, acc = nodes[1]
            t = tagname('T4%05d' % acc)
            pre_const = nodes[0][0] == 0
            timers[t] = (nodes[0][1] * unit if pre_const else 0,
                         '%s timer, acc in %s, preset %s (%s)' % (nm, b.nodes[1], b.nodes[0], where))
            if not pre_const:
                emit('', 'MUL(%s,%d,%s.PRE);' % (op(0), unit, t))
            in2 = ins[1]
            if in2 == en or rll(in2) == rll(en):
                emit(title + '\nTop and middle inputs are tied together: on-delay timer (TON).',
                     '%sTON(%s,%d,0);' % (cond, t, timers[t][0]))
            elif in2 == TRUE:
                emit(title + '\nMiddle (reset) input always on: retentive timer (RTO).', '%sRTO(%s,%d,0);' % (cond, t, timers[t][0]))
            else:
                c2 = as_bit(in2, '%s %s reset input (%s)' % (nm, b.nodes[1], where))
                emit(title + '\nRetentive timer: runs while the top input is on, resets while the middle input is off.',
                     '%sRTO(%s,%d,0);' % (cond, t, timers[t][0]))
                emit('', '%sRES(%s);' % (rll(neg(c2)), t))
            emit('Copy the timer accumulator into %s (whole %d ms counts) for the rest of the logic' % (b.nodes[1], unit),
                 'CPT(%s,(%s.ACC-(%s.ACC MOD %d))/%d);' % (op(1), t, t, unit, unit))
            out_expr[(id(b), 0)] = lit('XIC(%s.DN)' % t)
            out_expr[(id(b), 1)] = lit('XIO(%s.DN)' % t)
            stats['native timers'] += 1
            return
        if nm in ('UCTR', 'DCTR'):                              # ---- counters
            acc = nodes[1][1]
            c = tagname('C4%05d' % acc)
            pre_const = nodes[0][0] == 0
            ctrs[c] = (nodes[0][1] if pre_const else 0, '%s counter, count in %s, preset %s (%s)' % (nm, b.nodes[1], b.nodes[0], where))
            if not pre_const:
                emit('', 'MOV(%s,%s.PRE);' % (op(0), c))
            emit(title + ('\nUp counter (CTU), reset while the middle input is off.' if nm == 'UCTR' else
                          '\n984 down counter done as CTU: %s holds preset minus counts.' % b.nodes[1]),
                 '%sCTU(%s,%d,0);' % (cond, c, ctrs[c][0]))
            if ins[1] != TRUE:
                c2 = as_bit(ins[1], '%s %s reset input (%s)' % (nm, b.nodes[1], where))
                emit('', '%sRES(%s);' % (rll(neg(c2)), c))
            emit('', ('MOV(%s.ACC,%s);' if nm == 'UCTR' else 'CPT(%s,%s.PRE-%s.ACC);' % (op(1), c, c)) %
                 ((c, op(1)) if nm == 'UCTR' else ()))
            out_expr[(id(b), 0)] = lit('XIC(%s.DN)' % c)
            out_expr[(id(b), 1)] = lit('XIO(%s.DN)' % c)
            if nm == 'DCTR':
                flag(nm, 'down counter rebuilt as CTU - confirm preset reload')
            stats['native counters'] += 1
            return
        if nm in ('NCBT', 'NOBT', 'SENS'):                      # ---- bit sense: pure contacts
            if nm == 'SENS':
                pk, p = nodes[0]
                tk, tb = nodes[1]
                if pk != 0 or tk not in WORD:
                    flag(nm, 'variable bit pointer - rebuild by hand')
                    out_expr[(id(b), 0)] = FALSE
                    return
                bitref = '%s[%d].%d' % (ARR[tk], tb + (p - 1) // 16, 15 - (p - 1) % 16)
                out_expr[(id(b), 0)] = AND(en, lit('XIC(%s)' % bitref))
                out_expr[(id(b), 1)] = AND(en, ins[1])
                if ins[1] != FALSE or ins[2] != FALSE:
                    flag(nm, 'pointer increment/reset inputs are wired but the pointer is a constant')
            else:
                rk, r = nodes[0]
                pk, p = nodes[1]
                if pk != 0 or not 1 <= p <= 16:
                    flag(nm, 'variable bit number - rebuild by hand')
                    out_expr[(id(b), 0)] = FALSE
                    return
                out_expr[(id(b), 0)] = AND(en, lit('%s(%s.%d)' % ('XIO' if nm == 'NCBT' else 'XIC', op(0), 16 - p)))
            stats['blocks folded into contacts'] += 1
            return

        A, B = (op(0), op(1)) if len(nodes) > 2 else (None, None)
        D = op(2) if len(nodes) > 2 else None
        echo = en
        if nm == 'ADD':
            word_ok(0, 1, 2)
            q1 = q(0, 'sum over 9999')
            body = branch(['CMP(%s+%s>9999)OTE(%s)' % (A, B, q1) if q1 else '',
                           'ADD(%s,%s,%s)GRT(%s,9999)SUB(%s,10000,%s)' % (A, B, D, D, D, D)])
        elif nm in ('SUB', 'SU16'):
            word_ok(0, 1, 2)
            legs = ['%s(%s,%s)OTE(%s)' % (ins_, A, B, bit) for ins_, bit in
                    (('GRT', q(0, 'top > middle')), ('EQU', q(1, 'top = middle')), ('LES', q(2, 'top < middle'))) if bit]
            if nm == 'SU16':
                val = 'SUB(%s,%s,MathT1)AND(MathT1,65535,%s)' % (A, B, D)
            elif B == '0':
                val = 'MOV(%s,%s)' % (A, D)
            elif A == '0':
                val = 'MOV(%s,%s)' % (B, D)
            else:
                val = 'CPT(%s,ABS(%s-%s))' % (D, A, B)
            body = branch(legs + [val])
        elif nm == 'AD16':
            word_ok(0, 1, 2)
            q1 = q(0, 'sum over 65535')
            body = 'ADD(%s,%s,MathT1)' % (A, B) + branch(['GRT(MathT1,65535)OTE(%s)' % q1 if q1 else '',
                                                            'AND(MathT1,65535,%s)' % D])
        elif nm == 'MULT':
            word_ok(0, 1, 2)
            body = 'MUL(%s,%s,MathT1)MOD(MathT1,10000,%s)CPT(%s,(MathT1-%s)/10000)' % (A, B, nxt(2), D, nxt(2))
        elif nm == 'MU16':
            word_ok(0, 1, 2)
            body = 'MUL(%s,%s,MathT1)AND(MathT1,65535,%s)CPT(%s,(MathT1-%s)/65536)' % (A, B, D, nxt(2), D)
            flag(nm, 'result word order (low word first) - confirm')
        elif nm in ('DIV', 'DV16'):
            word_ok(0, 1, 2)
            lim, base = (9999, 10000) if nm == 'DIV' else (65535, 65536)
            if nodes[0][0] == 0:
                load = 'MOV(%s,MathT1)' % A
            elif nm == 'DIV':
                load = 'CPT(MathT1,%s*10000+%s)' % (A, nxt(0))
            else:
                load = 'CPT(MathT1,%s+%s*65536)' % (A, nxt(0))
            q1, q2, q3 = q(0, 'divide ok'), q(1, 'quotient overflow'), q(2, 'divide by zero')
            whole = 'MOV(MathT2,%s)' % nxt(2)
            frac = 'CPT(%s,(MathT2*10000-(MathT2*10000 MOD MathT3))/MathT3)' % nxt(2)
            m2 = ins[1]
            if m2 == TRUE:
                rem = whole
            elif m2 == FALSE:
                rem = frac
            else:
                c2 = as_bit(m2, '%s %s remainder mode (%s)' % (nm, b.nodes[0], where))
                rem = '[%s%s,%s%s]' % (rll(c2), whole, rll(neg(c2)), frac)
            ok = 'LEQ(MathT1,%d)%sMOV(MathT1,%s)%s' % (lim, 'OTE(%s)' % q1 if q1 else '', D, rem)
            div = 'NEQ(MathT3,0)MOD(MathT1,MathT3,MathT2)CPT(MathT1,(MathT1-MathT2)/MathT3)' + \
                branch(['GRT(MathT1,%d)OTE(%s)' % (lim, q2) if q2 else '', ok])
            body = load + 'MOV(%s,MathT3)' % B + branch(['EQU(MathT3,0)OTE(%s)' % q3 if q3 else '', div])
            flag(nm, 'middle input taken as ON = whole remainder, OFF = fraction x10000' +
                 ('; 32-bit dividend low word first' if nm == 'DV16' else ''))
        elif nm == 'BLKM':
            sk, si = nodes[0]
            dk, di = nodes[1]
            ln = nodes[2][1]
            if sk in WORD and dk in WORD:
                body = 'COP(%s,%s,%d)' % (op(0), op(1), ln)
            else:
                helper = {(1, 4): 'Coils_To_Words', (2, 4): 'Inputs_To_Words', (4, 1): 'Words_To_Coils'}.get((sk, dk))
                if not helper:
                    flag(nm, 'unsupported table kinds - rebuild by hand')
                    body = 'NOP()'
                else:
                    helpers_used.add(helper)
                    body = 'MOV(%d,BM_Src)MOV(%d,BM_Dst)FOR(%s,BM_K,0,%d,1)' % (si, di, helper, ln * 16 - 1)
                    stats['bit-table moves (FOR loop routine)'] += 1
        elif nm == 'XOR':
            word_ok(0, 1)
            ln = nodes[2][1]
            body = ''.join('XOR(%s[%d],%s[%d],%s[%d])' % (ARR[nodes[0][0]], nodes[0][1] + i, ARR[nodes[1][0]],
                                                           nodes[1][1] + i, ARR[nodes[1][0]], nodes[1][1] + i)
                           for i in range(ln))
        elif nm in ('T->R', 'BLKT', 'TBLK'):
            word_ok(0, 1)
            tbl, p, ln = nodes[0][1], nodes[1][1], nodes[2][1]
            P = op(1)
            if ins[2] not in (FALSE,):
                emit('%s pointer reset (bottom input)' % nm, '%sCLR(%s);' % (rll(ins[2]), P))
            if nm == 'T->R':
                q3 = q(2, 'pointer out of range')
                step = '' if ins[1] == TRUE else 'ADD(%s,1,%s)' % (P, P) if ins[1] == FALSE else \
                    '%sADD(%s,1,%s)' % (rll(neg(as_bit(ins[1], 'T->R %s freeze (%s)' % (b.nodes[1], where)))), P, P)
                body = 'MOV(%s,Idx)' % P + branch([
                    'LIM(0,Idx,%d)MOV(HR[Idx+%d],%s)%s' % (ln - 1, tbl, nxt(1), step),
                    'GEQ(Idx,%d)OTE(%s)' % (ln, q3) if q3 else ''])
                out_expr[(id(b), 1)] = AND(en, lit('EQU(%s,%d)' % (P, ln)))
            elif nm == 'BLKT':
                body = 'MUL(%s,%d,Idx)COP(%s,HR[Idx+%d],%d)' % (P, ln, op(0), p + 1, ln)
                flag(nm, 'pointer is not advanced; confirm table layout')
            else:
                body = 'MUL(%s,%d,Idx)COP(HR[Idx+%d],%s,%d)' % (P, ln, tbl, nxt(1), ln)
                flag(nm, 'pointer is not advanced; confirm table layout')
        elif nm == 'SRCH':
            word_ok(0, 1)
            ctl = tagname('SRCH4%05d' % nodes[1][1])
            ctrls[ctl] = (nodes[2][1], 'search control for SRCH %s (%s)' % (' / '.join(b.nodes), where))
            q2 = q(1, 'value found')
            body = ('RES(%s)FSC(%s,%d,0,ALL,HR[%s.POS+%d]=%s)' % (ctl, ctl, nodes[2][1], ctl, nodes[0][1], nxt(1)) +
                    branch(['XIC(%s.FD)ADD(%s.POS,1,%s)%s' % (ctl, ctl, op(1), 'OTE(%s)' % q2 if q2 else ''),
                            'XIO(%s.FD)CLR(%s)' % (ctl, op(1))]))
            if ins[1] != FALSE:
                flag(nm, '"continue from last match" input not converted')
        elif nm == 'MBIT':
            word_ok(1)
            tk, tb = nodes[1]
            ln = nodes[2][1]
            c2 = as_bit(ins[1], 'MBIT set/clear (%s)' % where)
            target = '%s[Idx].[MathT2]' % ARR[tk]
            body = ('MOV(%s,MathT1)SUB(MathT1,1,MathT1)LIM(0,MathT1,%d)MOD(MathT1,16,MathT2)'
                    'CPT(Idx,(MathT1-MathT2)/16+%d)SUB(15,MathT2,MathT2)' % (op(0), ln * 16 - 1, tb) +
                    branch(['%sOTL(%s)' % (rll(c2), target), '%sOTU(%s)' % (rll(neg(c2)), target)]))
            if ins[2] != FALSE and nodes[0][0] != 0:
                emit('', '%sADD(%s,1,%s);' % (rll(AND(en, ins[2])), op(0), op(0)))
            out_expr[(id(b), 1)] = AND(en, ins[1])
        else:                                                    # ---- not converted
            what = {'MSTR': 'MSG instruction (communications)', 'PID2': 'PID / PIDE loop', 'EMTH': 'CPT / native math',
                    'FTOI': 'REAL to DINT conversion (MOV / TRN)', 'CMPR': 'compare of two register tables'}.get(nm, 'native logic')
            flag(nm, 'NOT CONVERTED - rebuild as %s' % what)
            emit('%s\nNOT CONVERTED: rebuild as %s. Outputs of this block are treated as OFF (top output follows the '
                 'top input).' % (title, what), '%sNOP();' % cond if cond else 'NOP();')
            out_expr[(id(b), 0)] = en
            stats['not converted'] += 1
            return
        out_expr.setdefault((id(b), 0), echo)
        emit(title, '%s%s;' % (cond, body))

    for j in range(1, 12):
        for r in range(1, 8):
            e = net.cells.get((r, j))
            if e is None:
                continue
            if e.kind == 'block' and e.rows[0] == r:
                do_block(e, j)
            elif e.kind == 'coil':
                p = power(r, j - 1)
                if not e.addr:
                    flag('coil', 'coil address unreadable')
                    continue
                if e.type != ' ':
                    flag('coil (%s)' % e.type, 'special coil type')
                emit('', rll(p) + 'OTE(%s);' % ref(e.addr))
                stats['coils'] += 1
    return edge_pre + rungs


by_seg = collections.defaultdict(list)
for n in nets:
    by_seg[n.segment].append((n, convert(n)))
    stats['networks'] += 1

# ================================================================ helper routines (FOR loops) for bit tables
HELPERS = {
    'Words_To_Coils': ('BLKM from registers to coils: 16 coils per register, first coil = MSB (bit 15).',
                       ['MOD(BM_K,16,BM_B)CPT(BM_W,(BM_K-BM_B)/16+BM_Src)SUB(15,BM_B,BM_B)'
                        '[XIC(HR[BM_W].[BM_B])OTL(Coil[BM_Dst+BM_K]),XIO(HR[BM_W].[BM_B])OTU(Coil[BM_Dst+BM_K])];']),
    'Coils_To_Words': ('BLKM from coils to registers: 16 coils per register, first coil = MSB (bit 15).',
                       ['MOD(BM_K,16,BM_B)CPT(BM_W,(BM_K-BM_B)/16+BM_Dst)SUB(15,BM_B,BM_B)'
                        '[XIC(Coil[BM_Src+BM_K])OTL(HR[BM_W].[BM_B]),XIO(Coil[BM_Src+BM_K])OTU(HR[BM_W].[BM_B])];']),
    'Inputs_To_Words': ('BLKM from discrete inputs to registers: 16 inputs per register, first input = MSB (bit 15).',
                        ['MOD(BM_K,16,BM_B)CPT(BM_W,(BM_K-BM_B)/16+BM_Dst)SUB(15,BM_B,BM_B)'
                         '[XIC(DI[BM_Src+BM_K])OTL(HR[BM_W].[BM_B]),XIO(DI[BM_Src+BM_K])OTU(HR[BM_W].[BM_B])];']),
}

# ================================================================ L5X writer
now = datetime.datetime(2026, 12, 17, 12, 0, 0).strftime('%a %b %d %H:%M:%S %Y')
X = []
w = X.append


def cdata(s):
    return '<![CDATA[%s]]>' % s.replace(']]>', ']]]]><![CDATA[>')


def best_desc(addr):
    c = desc.get(addr)
    return c.most_common(1)[0][0] if c else ''


def tag(name, dt, d, dim=None, data=None, comments=None, radix=True):
    a = '<Tag Name="%s" TagType="Base" DataType="%s"%s%s Constant="false" ExternalAccess="Read/Write">' % (
        name, dt, ' Dimensions="%d"' % dim if dim else '', ' Radix="Decimal"' if radix else '')
    w(a)
    if d:
        w('<Description>%s</Description>' % cdata(d))
    if comments:
        w('<Comments>')
        for op_, t in comments:
            w('<Comment Operand="%s">%s</Comment>' % (op_, cdata(t)))
        w('</Comments>')
    if data:
        w('<Data Format="L5K">%s</Data>' % cdata(data))
    w('</Tag>')


def rungs_xml(rungs):
    for k, (c, t) in enumerate(rungs):
        w('<Rung Number="%d" Type="N">%s<Text>%s</Text></Rung>' % (k, ('<Comment>%s</Comment>' % cdata(c)) if c else '', cdata(t)))


w('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>')
w('<RSLogix5000Content SchemaRevision="1.0" SoftwareRevision="%d.00" TargetName="%s" TargetType="Controller" '
  'ContainsContext="false" ExportDate="%s" ExportOptions="NoRawData L5KData DecoratedData ForceProtectedEncoding AllProjDocTrans">'
  % (REV, NAME, now))
w('<Controller Use="Target" Name="%s" ProcessorType="%s" MajorRev="%d" MinorRev="11" ProjectCreationDate="%s" '
  'LastModifiedDate="%s" SFCExecutionControl="CurrentActive" SFCRestartPosition="MostRecent" SFCLastScan="DontScan" '
  'ProjectSN="16#0000_0000" MatchProjectToController="false" CanUseRPIFromProducer="false" InhibitAutomaticFirmwareUpdate="0" '
  'PassThroughConfiguration="EnabledWithAppend" DownloadProjectDocumentationAndExtendedProperties="true" '
  'DownloadProjectCustomProperties="true" ReportMinorOverflow="false">' % (NAME, CPU, REV, now, now))
w('<Description>%s</Description>' % cdata('Converted from Modicon 984 program %s (ProWORX printout)' % NAME))
w('<RedundancyInfo Enabled="false" KeepTestEditsOnSwitchOver="false" IOMemoryPadPercentage="90" DataTablePadPercentage="50"/>')
w('<Security Code="0" ChangesToDetect="16#ffff_ffff_ffff_ffff"/>')
w('<SafetyInfo/>')
w('<DataTypes/>')
w('<Modules>')
w('<Module Name="Local" CatalogNumber="%s" Vendor="1" ProductType="14" ProductCode="166" Major="%d" Minor="11" '
  'ParentModule="Local" ParentModPortId="1" Inhibited="false" MajorFault="true">' % (CPU, REV))
w('<EKey State="ExactMatch"/>')
w('<Ports><Port Id="1" Address="0" Type="ICP" Upstream="false"><Bus Size="10"/></Port>'
  '<Port Id="2" Type="Ethernet" Upstream="false"><Bus/></Port></Ports>')
w('</Module>')
w('</Modules>')
w('<AddOnInstructionDefinitions/>')

# controller tags: Modicon memory
comments = {k: [] for k in ARR}
for addr in [a for a in short if not a.startswith('N')]:
    desc.setdefault(addr, collections.Counter())
desc_rows = []
for addr in sorted(desc, key=lambda a: node(a)):
    t = best_desc(addr)
    if addr in short:
        t = (t + ' - ' if t else '') + short[addr]
    if not t:
        continue
    k, i = node(addr)
    comments[k].append(('[%d]' % i, t))
    desc_rows.append((addr, ref(addr), t, sum(desc[addr].values())))
w('<Tags>')
for k, dt, d in ((1, 'BOOL', '984 coils 0x: Coil[n] = 0n'), (2, 'BOOL', '984 discrete inputs 1x: DI[n] = 1n'),
                 (3, 'DINT', '984 input registers 3x: IR[n] = 3n'), (4, 'DINT', '984 holding registers 4x: HR[n] = 4n')):
    tag(ARR[k], dt, d, dim=SIZE[k], comments=comments[k])
w('</Tags>')

# program
w('<Programs>')
w('<Program Name="%s" TestEdits="false" MainRoutineName="MainRoutine" Disabled="false" UseAsFolder="false">' % NAME)
w('<Description>%s</Description>' % cdata('Modicon 984 logic, one routine per 984 segment'))
w('<Tags>')
for arr, d in (('Edge', 'one-scan pulses for transitional contacts'), ('EdgeMem', 'ONS storage for transitional contacts'),
               ('Pwr', 'intermediate power-flow / input bits'), ('Q', 'outputs of converted 984 blocks')):
    cnt = counters['Edge' if arr == 'EdgeMem' else arr]
    cm = [('[%d]' % k, v) for k, v in sorted((qcomment if arr == 'Q' else pwrcomment if arr == 'Pwr' else {}).items())]
    tag(arr, 'BOOL', d, dim=rup(max(cnt, 1) - 1), comments=cm)
for nm, d in (('MathT1', 'scratch for converted math blocks'), ('MathT2', 'scratch for converted math blocks'),
              ('MathT3', 'scratch for converted math blocks'), ('Idx', 'table index for converted table blocks'),
              ('BM_Src', 'bit-table move: source start'), ('BM_Dst', 'bit-table move: destination start'),
              ('BM_K', 'bit-table move: loop index'), ('BM_B', 'bit-table move: bit number'),
              ('BM_W', 'bit-table move: register index')):
    tag(nm, 'DINT', d, data='0')
for t, (pre, d) in sorted(timers.items()):
    tag(t, 'TIMER', d, data='[0,%d,0]' % pre, radix=False)
for c, (pre, d) in sorted(ctrs.items()):
    tag(c, 'COUNTER', d, data='[0,%d,0]' % pre, radix=False)
for c, (ln, d) in sorted(ctrls.items()):
    tag(c, 'CONTROL', d, data='[0,%d,0]' % ln, radix=False)
w('</Tags>')
w('<Routines>')
w('<Routine Name="MainRoutine" Type="RLL"><RLLContent>')
main = [('Map the new I/O cards into DI / IR before the logic and Coil / HR out to the cards after it: fill in IO_Map.',
         'JSR(IO_Map,0);')] + [('', 'JSR(Seg%02d,0);' % s) for s in sorted(by_seg)]
rungs_xml(main)
w('</RLLContent></Routine>')
w('<Routine Name="IO_Map" Type="RLL"><RLLContent>')
rungs_xml([('PLACEHOLDER: copy the new input cards into DI[] / IR[] and Coil[] / HR[] to the output cards. '
            'The 984 I/O map (traffic cop) is not in the printout.', 'NOP();')])
w('</RLLContent></Routine>')
for h in sorted(helpers_used):
    d, body = HELPERS[h]
    w('<Routine Name="%s" Type="RLL">' % h)
    w('<Description>%s</Description>' % cdata('Called by FOR from converted BLKM blocks'))
    w('<RLLContent>')
    rungs_xml([(d + ' Runs once per bit, BM_K = bit number.', body[0])])
    w('</RLLContent></Routine>')
for seg in sorted(by_seg):
    w('<Routine Name="Seg%02d" Type="RLL">' % seg)
    w('<Description>%s</Description>' % cdata('984 segment %d' % seg))
    w('<RLLContent>')
    allr = []
    for n, rungs in by_seg[seg]:
        head = 'NETWORK %04d (segment %d, printout page %d)%s' % (n.number, n.segment, n.page, (' - ' + n.title) if n.title else '')
        if 'N%04d' % n.number in short:
            head += '\n' + short['N%04d' % n.number]
        if not rungs:
            rungs = [('', 'NOP();')]
        c, t = rungs[0]
        allr.append((head + ('\n' + c if c else ''), t))
        allr.extend(rungs[1:])
    stats['rungs'] += len(allr)
    rungs_xml(allr)
    w('</RLLContent>')
    w('</Routine>')
w('</Routines>')
w('</Program>')
w('</Programs>')
w('<Tasks>')
w('<Task Name="MainTask" Type="CONTINUOUS" Priority="10" Watchdog="500" DisableUpdateOutputs="false" InhibitTask="false">')
w('<ScheduledPrograms><ScheduledProgram Name="%s"/></ScheduledPrograms>' % NAME)
w('</Task>')
w('</Tasks>')
w('</Controller>')
w('</RSLogix5000Content>')

# Studio 5000 rejects long descriptions ("Text may be too long"): keep descriptions and element comments short
LIMIT = 120
truncated = [0]


def clip(m):
    t = m.group(2)
    if len(t) > LIMIT:
        truncated[0] += 1
        t = t[:LIMIT - 3].rstrip() + '...'
    return m.group(1) + t + m.group(3)


X = [re.sub(r'(<(?:Description|Comment Operand="[^"]*")><!\[CDATA\[)(.*?)(\]\]></(?:Description|Comment)>)', clip, x) for x in X]
stats['descriptions shortened to %d characters' % LIMIT] = truncated[0]
open(os.path.join(out_dir, NAME + '.L5X'), 'w', encoding='utf-8').write('\n'.join(X) + '\n')

with open(os.path.join(out_dir, NAME + '_Review_List.csv'), 'w', newline='') as f:
    cw = csv.writer(f)
    cw.writerow(['Printout page', 'Segment', 'Network', 'Block', 'Why review'])
    cw.writerows(review)
with open(os.path.join(out_dir, NAME + '_Address_Descriptors_From_Printout.csv'), 'w', newline='') as f:
    cw = csv.writer(f)
    cw.writerow(['Modicon address', 'Logix tag', 'Descriptor (as printed) and short comment', 'Times printed'])
    cw.writerows(desc_rows)
rep = ['networks per segment: ' + ', '.join('%d: %d' % (s, len(v)) for s, v in sorted(by_seg.items()))]
rep += ['%s: %d' % kv for kv in sorted(stats.items())]
rep += ['repeated network pages skipped: %d' % dupes, 'short comments: %d' % len(short),
        'transitional contacts: %d' % counters['Edge'], 'Q bits: %d' % counters['Q'], 'Pwr bits: %d' % counters['Pwr'],
        'timers: %d, counters: %d' % (len(timers), len(ctrs)), 'review items: %d' % len(review),
        'array sizes: Coil %d, DI %d, IR %d, HR %d' % (SIZE[1], SIZE[2], SIZE[3], SIZE[4]),
        'addresses with descriptors: %d' % len(desc_rows)]
open(os.path.join(out_dir, 'conversion_report.txt'), 'w').write('\n'.join(rep) + '\n')
print('\n'.join(rep))

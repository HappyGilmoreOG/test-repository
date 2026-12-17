"""Best-effort mapping of the PXRF <-> Modicon ProSoft points onto the PET11210 program.

The ProSoft card (see ../integration/README.md) moved data between the PXRF ControlLogix and Modicon addresses
005000-005319 / 008000-008319 / 409200-409399. Those addresses are not in the PET11210 printout (the running
Modicon program is newer), so each point is matched by name to the PET11210 address that serves the same purpose.

Usage: python3 link.py <PXRF .L5X> <PXRF_ProSoft_Modicon_Map.csv> <PET11210 descriptors csv> <out csv>

Confidence: HIGH   = one PET11210 point with the same equipment tag and function
            MEDIUM = a likely match, but several candidates or the value's scaling is unknown
            LOW    = weak match (name only)
            NONE   = nothing found; the link keeps the old ProSoft address and must be mapped by hand
"""
import csv, re, sys, collections
import xml.etree.ElementTree as ET

l5x, map_csv, desc_csv, out_csv = sys.argv[1:5]
c = ET.parse(l5x).getroot().find('Controller')
points = list(csv.DictReader(open(map_csv)))
desc = {r['Modicon address']: r['Descriptor (as printed) and short comment']
        for r in csv.DictReader(open(desc_csv))}

# ---------------------------------------------------------------- PXRF rungs, for context
rungs = []
for p in c.find('Programs'):
    for r in p.find('Routines'):
        for g in r.iter('Rung'):
            t = g.find('Text')
            rungs.append((p.get('Name'), r.get('Name'), g.get('Number'), (t.text or '').strip() if t is not None else ''))
OPER = re.compile(r'[A-Za-z_][\w]*(?:\[[\d,]+\])*(?:\.[A-Za-z_]\w*)*(?:\.\d+)?')


def related(name, hops=2):
    """operands that appear in PXRF rungs together with name (outside MODICON_COMMS), up to 2 hops"""
    seen, frontier = set(), {name}
    for _ in range(hops):
        nxt = set()
        for (pg, rt, n, t) in rungs:
            if rt == 'MODICON_COMMS':
                continue
            for k in frontier:
                if re.search(r'(?<![\w.])' + re.escape(k) + r'(?![\w\[])', t):
                    nxt.update(o for o in OPER.findall(t) if o not in seen)
                    break
        seen |= frontier
        frontier = nxt - seen
        if len(seen) > 60:
            break
    return seen | frontier


def ids_in(names):
    out = []
    for n in names:
        u = n.upper()
        for m in re.finditer(r'(?<![A-Z])(AV|PP|WV|ST|CC|VG|TS|LS|AG|CS|HS|CV|UV|CO)_?(\d{3,4})(?!\d)', u):
            out.append(m.group(1) + m.group(2))
        for m in re.finditer(r'TANK_(\d{3})(?!\d)', u):
            out.append('ST' + m.group(1))
    return list(dict.fromkeys(out))


def norm(s):
    s = s.upper()
    s = re.sub(r'\b([A-Z]{2,3}) (\d{3,4})\b', r'\1\2', s)          # 'ST 101' -> 'ST101'
    return s


WORD_BAD = re.compile(r'RAW|OFFSET|RANGE|SPAN|ADJUST|SCALING|COUNTS|\bOLD\b|HOLD REG|POINTER|TIMER|SETPOINT|\bSET\b')
BIT_BAD = re.compile(r'PULSE|SELECTED|\bPB\b|\bPL\b|RESET|\bHMI\b|ALARM|FAULT')


def candidates(ids, kws, word, kinds):
    out = []
    for a, d in desc.items():
        if a[0] not in kinds:
            continue
        nd = norm(d)
        if not all(re.search(r'(?<![A-Z0-9])' + i + r'(?![0-9])', nd) for i in ids):
            continue
        if not all(k in nd for k in kws):
            continue
        out.append((a, d))
    return out


def rank(cands, ids, word):
    bad = WORD_BAD if word else BIT_BAD
    good = [x for x in cands if not bad.search(norm(x[1]))]
    pool = good or cands
    # prefer descriptors that start with the equipment tag (the device's own coil / register)
    pool.sort(key=lambda x: (0 if ids and norm(x[1]).startswith(ids[0]) else 1, len(x[1]), x[0]))
    return pool, bool(good)


# ---------------------------------------------------------------- semantic rules per point
def rule(p):
    el = p['ProSoft element']
    m = re.match(r'MNET\.DATA\.(ReadData|WriteData)\[(\d+)\](?:\.(\d+))?', el)
    arr, w, b = m.group(1), int(m.group(2)), m.group(3)
    word = b is None
    clx = p['PXRF logic or tag']
    if len(set(re.findall(r'MNET\.DATA\.\w+\[\d+\](?:\.\d+)?', clx))) > 1:     # several points in one rung: use this leg
        leg = re.search(r'((?:XI[CO]\([^()]*\)\s*)+)(?:OTE|OTL)\(%s\)' % re.escape(el), clx)
        mv = re.search(r'([^\[,]*?MOV\(\w[^,()]*,%s\))' % re.escape(el), clx)
        clx = leg.group(0) if leg else mv.group(0) if mv else clx
    alias = re.match(r'alias tag (\S+)', clx)
    names = [alias.group(1)] if alias else [o for o in OPER.findall(clx) if not o.startswith('MNET') and
                                             o not in ('XIC', 'XIO', 'OTE', 'MOV', 'CPT', 'COP', 'AFI')]
    what, kws, cap = '', [], 'HIGH'
    ids = ids_in(names)
    if arr == 'ReadData' and word:
        if 100 <= w <= 109:
            ids, kws, what, cap = ['ST1%02d' % (w - 99)], ['LEVEL'], 'level of ST1%02d' % (w - 99), 'MEDIUM'
        elif 150 <= w <= 159:
            ids, kws, what, cap = ['ST2%02d' % (w - 149)], ['LEVEL'], 'level of ST2%02d' % (w - 149), 'MEDIUM'
        elif 130 <= w <= 139:
            ids, kws, what, cap = ['ST1%02d' % (w - 129)], ['TEMP'], 'temperature of ST1%02d' % (w - 129), 'MEDIUM'
        elif 180 <= w <= 189:
            ids, kws, what, cap = ['ST2%02d' % (w - 179)], ['TEMP'], 'temperature of ST2%02d' % (w - 179), 'MEDIUM'
        elif 160 <= w <= 166:
            ids, kws, what, cap = ['ST2%02d' % (w - 149)], ['LEVEL'], 'Culture_Tk_Modicon_Values for ST2%02d (meaning not clear)' % (w - 149), 'LOW'
        elif w == 191:
            ids, kws, what, cap = [], ['OJ', 'WATER', 'FLOW'], 'OJ water addition flow rate', 'MEDIUM'
        elif w == 192:
            ids, kws, what, cap = [], ['OJ', 'CONC', 'FLOW'], 'OJ concentrate flow rate', 'MEDIUM'
        elif w == 193:
            ids, kws, what, cap = ['VG2'], ['OPTICAL'], 'HTST2 VG2 optical sensor', 'MEDIUM'
        elif w in (194, 195):
            ids, kws, what, cap = [], ['OJ', 'COUNT'], 'OJ meter count', 'LOW'
    elif arr == 'ReadData':
        rel = related(names[-1]) if names else set()
        if 6 <= w <= 13:
            # follow this bit one rung: XIC(bit)OTE(Raw_Tank_101.CIP) names the tank
            tgt = [o for (pg, rt, n, t) in rungs if rt != 'MODICON_COMMS' and names
                   and any(t.startswith('XIC(%s)' % nm) for nm in names) for o in re.findall(r'OTE\(([^)]+)\)', t)]
            ids = ids_in(tgt)[:1]
            kws, what, cap = ['AT', 'ACTIVE'], 'tank cleaning (CIP) status' + (' for ' + ids[0] if ids else ''), 'MEDIUM'
            if not ids:
                cap = 'NONE'
        elif w == 7 or w == 0:
            pass
        if names and w == 0:
            n = names[-1].upper()
            table = {'CIPAACTIVE': ([], ['CIP A', 'ACTIVE']), 'OPTICAL_DRAIN': (['VG2'], ['DRAIN']),
                     'PASTLINECLEANING': ([], ['PAST', 'CIP']), 'SANITIZE': ([], ['SANIT']), '_TOV': (ids, ['TOV'])}
            for key, (i2, k2) in table.items():
                if key in n:
                    ids, kws, what, cap = i2, k2, names[-1], 'MEDIUM'
        if w == 7:
            ids, kws, what, cap = [], [], 'drives an HTST remote solenoid valve output (valve not named in PXRF)', 'NONE'
    else:   # WriteData
        if word and 111 <= w <= 116:
            ids, kws, what = ['ST2%02d' % (w - 100)], ['AGIT', 'SPEED'], 'agitator speed for ST2%02d' % (w - 100)
        elif word and w == 101:
            ids, kws, what, cap = [], ['OJ', 'WATER'], 'OJ water addition valve position', 'MEDIUM'
        elif word and w == 102:
            ids, kws, what, cap = [], ['OJ', 'CONC', 'SPEED'], 'OJ concentrate pump speed', 'MEDIUM'
        elif alias:
            what = 'PXRF request for ' + alias.group(1)
        else:
            n = names[0] if names else ''
            mm = re.match(r'(ST2\d\d)_Modicon_Outputs\.(\d+)', n)
            lv = re.search(r'Tank_(\d{3})\.Bit\[2\]\.([124])\)', clx)
            co = re.search(r'Tank_(\d{3})\.Ammonia_Cooling_Solnoid', clx)
            if lv:
                kw = {'1': ['LOW', 'LEVEL'], '2': ['HIGH', 'LEVEL'], '4': ['AGIT', 'LEVEL']}[lv.group(2)]
                ids, kws, cap = ['ST' + lv.group(1)], kw, 'MEDIUM'
                what = 'ST%s %s from the PXRF level transmitter (PXRF bit = %s; check polarity)' % (
                    lv.group(1), {'1': 'low level', '2': 'high level', '4': 'agitator-on level'}[lv.group(2)],
                    {'1': 'level below LoLevel', '2': 'level at/above HiLevel', '4': 'level above agitator-on level'}[lv.group(2)])
            elif co:
                ids, kws, cap = ['ST' + co.group(1)], ['COOLING'], 'MEDIUM'
                what = 'ST%s ammonia cooling solenoid request from PXRF' % co.group(1)
            elif mm:
                ids, kws, what, cap = [mm.group(1)], ['AGIT'] if mm.group(2) == '1' else [], 'culture tank %s output bit %s' % mm.groups(), 'LOW'
            else:
                ids, what, cap = [], 'from %s (no device name in PXRF)' % n, 'NONE'
    return arr, w, b, word, ids, kws, what, cap


ORDER = ['NONE', 'LOW', 'MEDIUM', 'HIGH']
rows = []
for p in points:
    if p['Direction / ProSoft command'] == '(alias)':
        continue
    arr, w, b, word, ids, kws, what, cap = rule(p)
    kinds = ('4', '3') if word else (('0', '1') if arr == 'ReadData' else ('0',))
    chosen, conf, alts = '', 'NONE', []
    if cap != 'NONE' and (ids or kws):
        cands = candidates(ids, kws, word, kinds)
        if not cands and kws:
            cands = candidates(ids, [], word, kinds) if ids else []
            cap = 'LOW' if cands else cap
        pool, clean = rank(cands, ids, word)
        if pool:
            chosen = pool[0][0]
            conf = 'HIGH' if len(pool) == 1 and clean else 'MEDIUM' if clean else 'LOW'
            conf = min(conf, cap, key=ORDER.index)
            alts = pool[1:6]
    rows.append({
        'Direction': 'Modicon -> PXRF' if arr == 'ReadData' else 'PXRF -> Modicon',
        'ProSoft element': p['ProSoft element'],
        'Old Modicon address (ProSoft)': p['Modicon address'],
        'What it is (from PXRF logic)': what or p['PXRF logic or tag'][:80],
        'Matched PET11210 address': chosen,
        'Matched descriptor': desc.get(chosen, ''),
        'Confidence': conf,
        'Other candidates': '; '.join('%s %s' % x for x in alts),
        'PXRF logic': p['PXRF logic or tag'],
        'Where in PXRF': p['Where in PXRF'],
    })
# one row per ProSoft element (an element used by several PXRF rungs keeps the first match)
seen, uniq = set(), []
for r in rows:
    if r['ProSoft element'] in seen:
        continue
    seen.add(r['ProSoft element'])
    uniq.append(r)
with open(out_csv, 'w', newline='') as f:
    wr = csv.DictWriter(f, fieldnames=list(uniq[0].keys()))
    wr.writeheader()
    wr.writerows(uniq)
print(len(uniq), 'points;', dict(collections.Counter(r['Confidence'] for r in uniq)))

"""Cut the MNET.DATA middle man out of the merged project.

usage: python3 direct.py <merged .L5X> <out .L5X> <changes csv>

Modicon -> PXRF   every PXRF rung / alias that read MNET.DATA.ReadData[..] now reads the Modicon tag itself
                  (Mod_Coil[..] / Mod_HR[..]) and the Modicon_Link rung that filled ReadData is deleted.
PXRF -> Modicon   the copies to the old ProSoft addresses (0080xx / 4093xx) are deleted: nothing in PET11210 reads them.
                  Where a matched rung drove a Modicon point from MNET.DATA.WriteData, it now uses the PXRF
                  condition directly, and the MODICON_COMMS rung that only fed WriteData is deleted.
                  Alias tags into WriteData become ordinary BOOL tags (same name, same description).
Every touched rung gets a comment with the confidence and what it used to be.
"""
import csv
import re
import sys

src, out_path, out_csv = sys.argv[1:4]
raw = open(src, 'rb').read()
bom = raw.startswith(b'\xef\xbb\xbf')
s = raw.decode('utf-8-sig')
changes = []

RUNG = re.compile(r'<Rung Number="\d+" Type="N">(.*?)</Rung>', re.S)
CTEXT = re.compile(r'<Text>\s*<!\[CDATA\[(.*?)\]\]>\s*</Text>', re.S)
CCOM = re.compile(r'<Comment>\s*<!\[CDATA\[(.*?)\]\]>\s*</Comment>', re.S)


def parse_rungs(body):
    out = []
    for m in RUNG.finditer(body):
        t = CTEXT.search(m.group(1))
        c = CCOM.search(m.group(1))
        out.append([c.group(1) if c else '', t.group(1) if t else ''])
    return out


def rung_xml(rungs):
    return '\n'.join('<Rung Number="%d" Type="N">%s\n<Text>\n<![CDATA[%s]]>\n</Text>\n</Rung>'
                     % (k, ('\n<Comment>\n<![CDATA[%s]]>\n</Comment>' % c) if c else '', t) for k, (c, t) in enumerate(rungs))


def esc(e):
    return re.escape(e) + r'(?![\d\]])'


# ---------------------------------------------------------------- locate the pieces
p0 = s.find('<Program Name="PET11210"')
p1 = s.find('</Program>', p0)
pet = s[p0:p1]
lm = re.search(r'(<Routine Name="Modicon_Link" Type="RLL">.*?<RLLContent>)(.*?)(</RLLContent>)', pet, re.S)
link = parse_rungs(lm.group(2))

# Modicon -> PXRF sources and write rungs, by MNET element
read_src, write_rungs, copy_rungs = {}, {}, []
for k, (c, t) in enumerate(link):
    m = re.search(r'(MNET\.DATA\.ReadData\[\d+\](?:\.\d+)?)\);$', t)
    if m and ('OTE(' + m.group(1)) in t or m and t.startswith('MOV('):
        e = m.group(1)
        if t.startswith('MOV('):
            srcx = t[4:t.index(',')]
        elif t.startswith('[XIC('):          # LOW: [XIC(old) ,AFI() XIC(guess) ]OTE(E)
            srcx = re.match(r'\[XIC\(([^)]+)\)', t).group(1)
        else:
            srcx = re.match(r'XIC\(([^)]+)\)OTE', t).group(1)
        read_src[e] = (srcx, c, k)
        continue
    m = re.search(r'XIC\((MNET\.DATA\.WriteData\[\d+\](?:\.\d+)?)\)|MOV\((MNET\.DATA\.WriteData\[\d+\])', t)
    if m:
        e = m.group(1) or m.group(2)
        if c.startswith('PXRF -> Modicon: same write the ProSoft card made'):
            copy_rungs.append(k)
        else:
            write_rungs[e] = k

# ---------------------------------------------------------------- PXRF side (everything except PET11210)
pre, post = s[:p0], s[p1:]


def fix_pxrf(txt):
    """apply the read substitutions to one PXRF rung; return new text and the elements replaced"""
    hit = []
    for e in sorted(read_src, key=len, reverse=True):
        if re.search(r'\b(?:COP|CPS|FLL|FAL|FSC|BTD|FFL|FFU|SQO|AVE|SIZE)\((?:[^()]|\([^()]*\))*' + esc(e), txt):
            continue        # array copies stay on ReadData (byte copies of DINT into INT would scramble)
        if re.search(esc(e), txt):
            txt = re.sub(esc(e), read_src[e][0].replace('\\', r'\\'), txt)
            hit.append(e)
    return txt, hit


def short(c):
    c = c.replace('\n', ' ')
    return c[:200] + ('...' if len(c) > 200 else '')


def top_split(s, sep=','):
    out, d, cur = [], 0, ''
    for ch in s:
        if ch in '([':
            d += 1
        elif ch in ')]':
            d -= 1
        if ch == sep and d == 0:
            out.append(cur)
            cur = ''
        else:
            cur += ch
    out.append(cur)
    return out


WEL = r'MNET\.DATA\.WriteData\[\d+\](?:\.\d+)?'
COND = r'(?:AFI\(\)\s*)?(?:XI[CO]\([^()]*\)\s*)+'


def drivers(t):
    """WriteData elements this rung drives in a liftable way -> (kind, condition or source, leg index or None)"""
    out = {}
    m = re.fullmatch(r'(%s)OTE\((%s)\);' % (COND, WEL), t.strip())
    if m:
        out[m.group(2)] = ('bit', m.group(1).strip(), None)
    m = re.fullmatch(r'MOV\(([^,()]+),(%s)\);' % WEL, t.strip())
    if m:
        out[m.group(2)] = ('mov', m.group(1), None)
    m = re.fullmatch(r'CPT\((%s),(.*)\);' % WEL, t.strip())
    if m and 'MNET' not in m.group(2):
        out[m.group(1)] = ('cpt', m.group(2), None)
    m = re.fullmatch(r'\[(.*)\];', t.strip(), re.S)
    if m and len(top_split(m.group(1))) > 1:
        for i, leg in enumerate(top_split(m.group(1))):
            mm = re.fullmatch(r'\s*(%s)OTE\((%s)\)\s*' % (COND, WEL), leg)
            if mm:
                out[mm.group(2)] = ('bit', mm.group(1).strip(), i)
    return out


rung_store = {}     # (program, routine) -> rungs (after read substitution)


def do_routines(part, progname):
    def one(m):
        name, head, body, tail = m.group(1), m.group(2), m.group(3), m.group(4)
        rungs = parse_rungs(body)
        for k, (c, t) in enumerate(rungs):
            if 'AOI56MNET(' in t:
                continue
            nt, hit = fix_pxrf(t)
            if hit:
                notes = []
                for e in hit:
                    sx, lc, _ = read_src[e]
                    conf = lc.split(':')[0]
                    notes.append('%s now reads %s directly (was %s). %s' % (conf, sx, e, short(lc.split(':', 1)[1] if ':' in lc else lc)))
                    changes.append(['Modicon -> PXRF', '%s / %s rung %d' % (progname, name, k), e, sx, conf, t, nt])
                rungs[k] = [('\n'.join(notes) + ('\n' + c if c else '')), nt]
        rung_store[(progname, name)] = rungs
        return m.group(0)
    return re.sub(r'<Routine Name="(\w+)"([^>]*>\s*<RLLContent>)(.*?)(</RLLContent>)', one, part, flags=re.S)


def per_program(part, fn):
    return re.sub(r'(<Program Name="(\w+)".*?</Program>)', lambda m: fn(m.group(1), m.group(2)), part, flags=re.S)


per_program(pre, do_routines)

all_writes, drv_at = {}, {}
for key, rungs in rung_store.items():
    for k, (c, t) in enumerate(rungs):
        for e in re.findall(r'(?:OTE|OTL|OTU|CLR)\((%s)\)|,(%s)\)|CPT\((%s),' % (WEL, WEL, WEL), t):
            e = [x for x in e if x][0]
            all_writes[e] = all_writes.get(e, 0) + 1
        for e, d in drivers(t).items():
            drv_at.setdefault(e, []).append((key, k) + d)

# alias tags into ReadData -> point at the Modicon tag; into WriteData -> plain BOOL tags
alias_of = {}


def alias(m):
    name, a, e, rest = m.group(1), m.group(2), m.group(3), m.group(4)
    if e.startswith('MNET.DATA.ReadData') and e in read_src:
        changes.append(['Modicon -> PXRF', 'alias tag ' + name, e, read_src[e][0], read_src[e][1].split(':')[0], e, read_src[e][0]])
        return '<Tag Name="%s" TagType="Alias"%sAliasFor="%s"%s' % (name, a, read_src[e][0], rest)
    if e.startswith('MNET.DATA.WriteData') and re.search(r'\.\d+$', e):
        alias_of[e] = name
        changes.append(['PXRF -> Modicon', 'alias tag ' + name, e, 'base BOOL tag', '', 'alias for ' + e, 'BOOL'])
        if rest.startswith('/>'):
            return ('<Tag Name="%s" TagType="Base" DataType="BOOL" Radix="Decimal">\n<Data>00</Data>\n<Data Format="Decorated">'
                    '<DataValue DataType="BOOL" Radix="Decimal" Value="0"/>\n</Data>\n</Tag>' % name) + rest[2:]
        return '<Tag Name="%s" TagType="Base" DataType="BOOL" Radix="Decimal"%s' % (name, rest)
    return m.group(0)


pre = re.sub(r'<Tag Name="(\w+)" TagType="Alias"( Radix="\w+" )AliasFor="(MNET\.DATA\.\w+\[\d+\](?:\.\d+)?)"(/>|>)',
             alias, pre)

# ---------------------------------------------------------------- Modicon_Link: rebuild
keep = [True] * len(link)
for k in copy_rungs:
    keep[k] = False
texts_now = ' '.join(t for rs in rung_store.values() for (c, t) in rs if 'AOI56MNET(' not in t) + ' ' + \
    ' '.join(re.findall(r'AliasFor="([^"]*)"', pre))
remaining_reads = set(re.findall(r'MNET\.DATA\.ReadData\[\d+\](?:\.\d+)?', texts_now))
for n, ln in re.findall(r'COP\(MNET\.DATA\.ReadData\[(\d+)\],(?:[^,\[]|\[[^\]]*\])+,(\d+)\)', texts_now):   # whole ranges
    remaining_reads.update('MNET.DATA.ReadData[%d]' % i for i in range(int(n), int(n) + int(ln)))
for e, (sx, c, k) in read_src.items():
    if e not in remaining_reads:
        keep[k] = False
edit = {}       # (key, rung) -> {leg or None: (element, new output text, disabled, comment)}
for e, k in write_rungs.items():
    c, t = link[k]
    d = drv_at.get(e, [])
    if e in alias_of:
        nt = t.replace('XIC(%s)' % e, 'XIC(%s)' % alias_of[e])
        link[k] = ['%s\nNow driven directly from %s instead of %s.' % (c, alias_of[e] + ' (now a plain BOOL tag)', e), nt]
        changes.append(['PXRF -> Modicon', 'Modicon_Link', e, 'alias %s' % alias_of[e], c.split(':')[0], t, nt])
        continue
    if not (len(d) == 1 and all_writes.get(e, 0) == 1):
        changes.append(['PXRF -> Modicon', 'Modicon_Link', e, '(left as is: written in several places)', c.split(':')[0], t, t])
        continue
    key, idx, kind, x, leg = d[0]
    off = t.startswith('AFI()')
    if kind == 'bit':
        dst = re.search(r'(OT[EL]\([^)]+\));$', t).group(1)
        new = dst
    else:
        dd = re.search(r'MOV\(%s,([^)]+)\)' % re.escape(e), t).group(1)
        new = dd
    edit.setdefault((key, idx), {})[leg] = (e, kind, new, off, c)
    keep[k] = False
    changes.append(['PXRF -> Modicon', '%s / %s rung %d' % (key[0], key[1], idx), e, 'writes %s directly%s' % (new, ' (disabled with AFI)' if off else ''), c.split(':')[0], '', ''])

# WriteData points nothing in PET11210 uses
unused_w = set()
for k in copy_rungs:
    e = re.search(r'(%s)' % WEL, link[k][1]).group(1)
    if e not in write_rungs and e not in alias_of:
        unused_w.add(e)

newlink = [r for k, r in enumerate(link) if keep[k]]
newlink[0][0] = ('MODICON LINK - what is left between the PXRF logic and the converted Modicon logic. Reads go straight '
                 'from Mod_ tags into the PXRF rungs (see their comments); these rungs drive Modicon points from PXRF '
                 'conditions. Search for "CHECK".')
pet = pet[:lm.start(2)] + '\n' + '\n'.join(
    '<Rung Number="%d" Type="N"><Comment><![CDATA[%s]]></Comment><Text><![CDATA[%s]]></Text></Rung>' % (k, c, t)
    for k, (c, t) in enumerate(newlink)) + '\n' + pet[lm.end(2):]

# ---------------------------------------------------------------- write the PXRF routines back
deleted = [0]


def rebuild(part, progname):
    def one(m):
        name = m.group(1)
        key = (progname, name)
        rungs = [list(r) for r in rung_store[key]]
        out = []
        for k, (c, t) in enumerate(rungs):
            for e in sorted(unused_w):
                if re.search(r'(?:OTE|OTL|OTU)\(%s\)|,%s\)|CPT\(%s,' % ((esc(e),) * 3), t):
                    c = ('CHECK - NOT FOUND: %s (old Modicon coil/register) is not in the PET11210 printout, so nothing '
                         'uses it now. Map it to the right Modicon point or delete.' % e) + ('\n' + c if c else '')
                    changes.append(['PXRF -> Modicon', '%s / %s rung %d' % (progname, name, k), e, 'nothing', 'NOT FOUND', t, t])
            ed = edit.get((key, k))
            if ed:
                notes = []

                def apply(txt, e, kind, new, off):
                    if kind == 'bit':
                        txt = txt.replace('OTE(%s)' % e, new)
                    elif kind == 'mov':
                        txt = txt.replace(',%s)' % e, ',%s)AND(%s,65535,%s)' % (new, new, new))
                    else:
                        txt = re.sub(r'CPT\(%s,(.*)\);$' % re.escape(e),
                                     lambda mm: 'CPT(%s,%s)AND(%s,65535,%s);' % (new, mm.group(1), new, new), txt)
                    return ('AFI()' + txt) if off else txt
                if None in ed:
                    e, kind, new, off, lc = ed[None]
                    t = apply(t, e, kind, new, off)
                    notes.append(lc.replace('PXRF request ->', 'drives Modicon') + ' (was %s)' % e)
                else:
                    inner = top_split(re.fullmatch(r'\[(.*)\];', t.strip(), re.S).group(1))
                    for i, (e, kind, new, off, lc) in sorted(ed.items()):
                        inner[i] = ' ' + apply(inner[i].strip(), e, kind, new, off) + ' '
                        notes.append('Branch %d: %s (was %s)' % (i + 1, lc.replace('PXRF request ->', 'drives Modicon'), e))
                    t = '[' + ','.join(x.strip() + ' ' for x in inner).rstrip() + '];'
                    t = t.replace(' ];', ' ];')
                old_t = rung_store[key][k][1]
                c = '\n'.join(notes) + ('\n' + c if c else '')
                changes.append(['PXRF -> Modicon', '%s / %s rung %d' % (progname, name, k), '', 'now writes the Modicon tag directly', '', old_t, t])
            out.append([c, t])
        if out == parse_rungs(m.group(3)):
            return m.group(0)
        if not out:
            out = [['All rungs moved to PET11210 / Modicon_Link.', 'NOP();']]
        return m.group(0)[:m.start(3) - m.start(0)] + '\n' + rung_xml(out) + '\n' + m.group(4)
    return re.sub(r'<Routine Name="(\w+)"([^>]*>\s*<RLLContent>)(.*?)(</RLLContent>)', one, part, flags=re.S)


pre = per_program(pre, rebuild)
gone = range(deleted[0])

out = pre + pet + post
# aliased WriteData tags in Modicon_Link that survived as XIC(MNET...) of an alias: fine, memory still exists
open(out_path, 'wb').write((b'\xef\xbb\xbf' if bom else b'') + out.encode('utf-8'))
with open(out_csv, 'w', newline='') as f:
    cw = csv.writer(f)
    cw.writerow(['Direction', 'Where', 'MNET element', 'Now uses', 'Confidence', 'Before', 'After'])
    cw.writerows(changes)
print('Modicon_Link rungs %d -> %d; PXRF rungs now writing Modicon tags directly %d; PXRF read rungs/aliases redirected %d; '
      'write aliases made BOOL %d; ReadData still used: %d'
      % (len(link), len(newlink), len(edit), sum(1 for c in changes if c[0].startswith('Modicon')),
         len(alias_of), len(remaining_reads)))

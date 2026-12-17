"""Merge the converted PET11210 Modicon program into the PXRF ControlLogix project.

usage: python3 merge.py <PXRF .L5X> <PET11210.L5X from convert.py> <PXRF_Link_BestMatch.csv> <out .L5X> <out review csv>

What it does
  * adds controller tags Mod_Coil / Mod_DI / Mod_IR / Mod_HR (the 984 memory, renamed so they cannot clash)
  * adds program PET11210 (all converted segments) in a new periodic task Modicon_984
  * adds routine Modicon_Link to that program: it fills MNET.DATA.ReadData from the converted Modicon memory and
    copies MNET.DATA.WriteData into it, replacing the ProSoft card.  Every rung says how sure the match is.
  * disables the ProSoft AOI rung (MODICON_COMMS rung 0) with AFI() so it no longer overwrites ReadData
The PXRF file is otherwise copied byte for byte.
"""
import csv
import re
import sys

pxrf_path, pet_path, link_csv, out_path, out_review = sys.argv[1:6]
TASK, PROG, RATE = 'Modicon_984', 'PET11210', 50

raw = open(pxrf_path, 'rb').read()
bom = raw.startswith(b'\xef\xbb\xbf')
px = raw.decode('utf-8-sig')
pet = open(pet_path, encoding='utf-8').read()
link = list(csv.DictReader(open(link_csv)))
problems = []


def cdata(s):
    return '<![CDATA[%s]]>' % s.replace(']]>', ']]]]><![CDATA[>')


# ------------------------------------------------------------------ rename the 984 memory arrays
RENAME = re.compile(r'(?<![\w.])(Coil|DI|IR|HR)\[')


def ren(s):
    return RENAME.sub(r'Mod_\1[', s)


ARR = {'0': 'Mod_Coil', '1': 'Mod_DI', '3': 'Mod_IR', '4': 'Mod_HR'}


def mref(addr):
    return '%s[%d]' % (ARR[addr[0]], int(addr[1:]))


# controller tags from the converted file
ctags = []
for nm in ('Coil', 'DI', 'IR', 'HR'):
    m = re.search(r'<Tag Name="%s" .*?</Tag>' % nm, pet, re.S)
    t = m.group(0).replace('<Tag Name="%s"' % nm, '<Tag Name="Mod_%s"' % nm, 1)
    t = t.replace('<Description><![CDATA[984', '<Description><![CDATA[Modicon PET11210 984', 1)
    ctags.append(t)

# program
m = re.search(r'<Program Name="%s".*?</Program>' % PROG, pet, re.S)
prog = m.group(0)
prog = prog.replace(' UseAsFolder="false"', '')


def hexbytes(vals):
    b = b''.join(v.to_bytes(4, 'little', signed=True) for v in vals)
    return ' '.join('%02X' % x for x in b)


MEMBERS = {'TIMER': ['PRE', 'ACC', 'EN', 'TT', 'DN'], 'COUNTER': ['PRE', 'ACC', 'CU', 'CD', 'DN', 'OV', 'UN'],
           'CONTROL': ['LEN', 'POS', 'EN', 'EU', 'DN', 'EM', 'ER', 'UL', 'IN', 'FD']}


def v17data(m):
    """L5K data from convert.py -> the raw + decorated pair a v17 export carries"""
    head, dt, body = m.group(1), m.group(2), m.group(3)
    d = re.search(r'<Data Format="L5K"><!\[CDATA\[(.*?)\]\]></Data>', body)
    if not d:
        return m.group(0)
    if dt == 'DINT':
        new = '<Data>00 00 00 00</Data>\n<Data Format="Decorated"><DataValue DataType="DINT" Radix="Decimal" Value="0"/></Data>'
    else:
        ctl, a, b = [int(x) for x in d.group(1).strip('[]').split(',')]
        mem = MEMBERS[dt]
        new = '<Data>%s</Data>\n<Data Format="Decorated"><Structure DataType="%s">' % (hexbytes([ctl, a, b]), dt)
        for k, n in enumerate(mem):
            if k < 2:
                new += '\n<DataValueMember Name="%s" DataType="DINT" Radix="Decimal" Value="%d"/>' % (n, (a, b)[k])
            else:
                new += '\n<DataValueMember Name="%s" DataType="BOOL" Value="0"/>' % n
        new += '\n</Structure></Data>'
    return head + body.replace(d.group(0), new)


prog = re.sub(r'(<Tag Name="[^"]*" TagType="Base" DataType="(\w+)"[^>]*>)(.*?</Tag>)', v17data, prog, flags=re.S)
prog = ren(prog)
# v17 tags carry neither attribute
V17 = lambda x: x.replace(' Constant="false"', '').replace(' ExternalAccess="Read/Write"', '')
prog = V17(prog)
ctags = [V17(t) for t in ctags]

# ------------------------------------------------------------------ what the converted logic writes
texts = re.findall(r'<Text><!\[CDATA\[(.*?)\]\]></Text>', prog, re.S)
coil_drv = {}          # Mod_Coil index -> set of output instructions
for t in texts:
    for ins, i in re.findall(r'\b(OTE|OTL|OTU)\(Mod_Coil\[(\d+)\]\)', t):
        coil_drv.setdefault(int(i), set()).add(ins)


def split_args(s):
    out, depth, cur = [], 0, ''
    for ch in s:
        if ch in '([':
            depth += 1
        elif ch in ')]':
            depth -= 1
        if ch == ',' and depth == 0:
            out.append(cur)
            cur = ''
        else:
            cur += ch
    out.append(cur)
    return [x.strip() for x in out]


hr_written = set()
for t in texts:
    for ins, a in re.findall(r'\b(MOV|CPT|ADD|SUB|MUL|DIV|MOD|AND|OR|XOR|NOT|CLR|COP|FLL|TOD|FRD)\(([^;]*?)\)(?=[A-Z\[,\] ;]|$)', t):
        args = split_args(a)
        if ins in ('COP', 'FLL') and len(args) == 3:
            mm = re.match(r'Mod_HR\[(\d+)\]$', args[1])
            if mm and args[2].isdigit():
                hr_written.update(range(int(mm.group(1)), int(mm.group(1)) + int(args[2])))
            elif args[1].startswith('Mod_HR[') or args[1].startswith('Mod_HR'):
                hr_written.add('indexed')
            continue
        mm = re.match(r'Mod_HR\[(\d+)\]$', args[-1])
        if mm:
            hr_written.add(int(mm.group(1)))
        elif args[-1].startswith('Mod_HR['):
            hr_written.add('indexed')

# ------------------------------------------------------------------ Modicon_Link routine
rungs, review = [], []
rungs.append(('MODICON LINK - replaces the ProSoft MVI56E-MNET card (slot 16) that polled the Modicon at 10.100.56.220. '
              'Modicon -> PXRF: fills MNET.DATA.ReadData from Mod_ memory. PXRF -> Modicon: copies MNET.DATA.WriteData into '
              'the coils / registers the ProSoft card used to write (0080xx, 4093xx). '
              'The running Modicon program was NEWER than the PET11210 printout: the ProSoft addresses are not in it, so every '
              'point was matched by name. Each rung says HIGH / MEDIUM / LOW / NOT FOUND. Search this routine for "CHECK".',
              'NOP();'))


def note(r):
    alt = r['Other candidates']
    return ('ProSoft used %s. PXRF: %s.' % (r['Old Modicon address (ProSoft)'], r['What it is (from PXRF logic)'])
            + (' Other candidates: %s.' % alt[:160] if alt else ''))


counts = {}
for r in link:
    el = r['ProSoft element']
    old = r['Old Modicon address (ProSoft)']
    conf = r['Confidence']
    hit = r['Matched PET11210 address']
    md = r['Matched descriptor']
    m = re.match(r'MNET\.DATA\.(ReadData|WriteData)\[(\d+)\](?:\.(\d+))?$', el)
    arr, wd, bit = m.group(1), int(m.group(2)), m.group(3)
    word = bit is None
    action = ''
    if arr == 'ReadData':
        src_old = mref(old)
        if conf == 'NONE' or not hit:
            src, tagc = src_old, 'CHECK - NOT FOUND'
            txt = ('MOV(%s,%s);' % (src, el)) if word else 'XIC(%s)OTE(%s);' % (src, el)
            c = ('%s: no PET11210 address found for this point. Reads the old ProSoft address %s, which nothing in the '
                 'converted logic writes, so it stays 0 / OFF. Find the right Modicon address and edit. %s'
                 % (tagc, old, note(r)))
            action = 'reads old address %s (always 0 / OFF) - find the right address' % old
        elif conf == 'LOW':
            src = mref(hit)
            tagc = 'CHECK - LOW'
            if word:
                txt = 'MOV(%s,%s);' % (src_old, el)
                c = ('%s: guess is %s "%s" but not used. Still reads old address %s (0). To use the guess change the MOV '
                     'source to %s. %s' % (tagc, hit, md, old, src, note(r)))
            else:
                txt = '[XIC(%s) ,AFI() XIC(%s) ]OTE(%s);' % (src_old, src, el)
                c = ('%s: guess is %s "%s" (branch disabled with AFI). Still reads old address %s (OFF). Delete the AFI '
                     'once checked. %s' % (tagc, hit, md, old, note(r)))
            action = 'guess %s %s NOT active - enable after checking' % (hit, md)
        else:
            src = mref(hit)
            tagc = conf if conf == 'HIGH' else 'CHECK - MEDIUM'
            txt = ('MOV(%s,%s);' % (src, el)) if word else 'XIC(%s)OTE(%s);' % (src, el)
            c = '%s: reads %s "%s". %s' % (tagc, hit, md, note(r))
            action = 'reads %s %s (active)' % (hit, md)
        rungs.append((c, txt))
    else:
        dst_old = mref(old)
        # 1. always replicate what the ProSoft card wrote (the old address), so nothing is lost
        if word:
            txt = 'MOV(%s,%s)AND(%s,65535,%s);' % (el, dst_old, dst_old, dst_old)
        else:
            txt = 'XIC(%s)OTE(%s);' % (el, dst_old)
        rungs.append(('PXRF -> Modicon: same write the ProSoft card made (%s). Nothing in the PET11210 printout uses %s; '
                      'the next rung (if any) feeds the matched PET11210 point. %s' % (old, old, note(r)), txt))
        action = 'copied to old address %s' % old
        if conf != 'NONE' and hit:
            dst = mref(hit)
            if word:
                n = int(hit[1:])
                if hit[0] != '4':
                    tagc, en = 'CHECK - matched an input register', False
                elif n in hr_written or 'indexed' in hr_written and conf != 'HIGH':
                    tagc, en = 'CHECK - PET11210 logic also writes %s' % hit, False
                else:
                    tagc, en = conf if conf == 'HIGH' else 'CHECK - ' + conf, conf == 'HIGH'
                txt = '%sMOV(%s,%s)AND(%s,65535,%s);' % ('' if en else 'AFI()', el, dst, dst, dst)
            else:
                n = int(hit[1:])
                drv = coil_drv.get(n, set()) if hit[0] == '0' else {'input'}
                if hit[0] != '0':
                    tagc, en, out = 'CHECK - matched a discrete input', False, 'OTE'
                elif drv & {'OTL', 'OTU', 'input'}:
                    tagc, en, out = 'CHECK - %s is latched/unlatched in PET11210 logic' % hit, False, 'OTL'
                elif drv:
                    tagc, en, out = conf if conf == 'HIGH' else 'CHECK - ' + conf, conf == 'HIGH', 'OTL'
                else:
                    tagc, en, out = conf if conf == 'HIGH' else 'CHECK - ' + conf, conf == 'HIGH', 'OTE'
                txt = '%sXIC(%s)%s(%s);' % ('' if en else 'AFI()', el, out, dst)
            how = ('ACTIVE' if en else 'DISABLED with AFI - delete the AFI once checked')
            extra = ''
            if not word and out == 'OTL':
                extra = (' %s is also driven by an OTE in PET11210 logic; this OTL ORs the PXRF request in at the end of '
                         'the scan (the PET11210 rung clears it again next scan when the request drops).' % hit)
            rungs.append(('%s: PXRF request -> %s "%s". %s.%s ADDED - VERIFY interlocks before running.'
                          % (tagc, hit, md, how, extra), txt))
            action += '; feeds %s %s (%s)' % (hit, md, 'active' if en else 'disabled - check')
            tagc_final = tagc
        else:
            tagc_final = 'CHECK - NOT FOUND'
            action += '; no PET11210 point found - the Modicon will not react to this until mapped'
        tagc = tagc_final
    counts[tagc.split(':')[0]] = counts.get(tagc.split(':')[0], 0) + 1
    review.append([arr.replace('Data', ''), el, old, r['What it is (from PXRF logic)'], hit, md, conf, tagc, action,
                   r['Other candidates'], r['Where in PXRF']])

rxml = ['<Routine Name="Modicon_Link" Type="RLL">',
        '<Description>%s</Description>' % cdata('Replaces the ProSoft Modbus link: Modicon memory <-> MNET.DATA'),
        '<RLLContent>']
for k, (c, t) in enumerate(rungs):
    rxml.append('<Rung Number="%d" Type="N">%s<Text>%s</Text></Rung>' % (k, '<Comment>%s</Comment>' % cdata(c), cdata(t)))
rxml += ['</RLLContent>', '</Routine>']
prog = prog.replace('</Routines>', '\n'.join(rxml) + '\n</Routines>', 1)

# MainRoutine: read the link inputs before the logic? WriteData -> Modicon first, then logic, then Modicon -> ReadData.
# Simplest correct order: run the link after the segments (one scan of lag either way, as with the ProSoft card).
mr = re.search(r'(<Routine Name="MainRoutine" Type="RLL"><RLLContent>)(.*?)(</RLLContent></Routine>)', prog, re.S)
last = len(re.findall(r'<Rung ', mr.group(2)))
add = ('<Rung Number="%d" Type="N"><Comment>%s</Comment><Text>%s</Text></Rung>'
       % (last, cdata('Modicon <-> PXRF link (replaces the ProSoft card)'), cdata('JSR(Modicon_Link,0);')))
prog = prog.replace(mr.group(0), mr.group(1) + mr.group(2) + '\n' + add + mr.group(3), 1)

# ------------------------------------------------------------------ collisions
names_px = set(re.findall(r'<Tag Name="([^"]+)"', px[:px.find('<Programs>')]))
for t in ('Mod_Coil', 'Mod_DI', 'Mod_IR', 'Mod_HR'):
    if t in names_px:
        problems.append('controller tag %s already exists in PXRF' % t)
if re.search(r'<Program Name="%s"' % PROG, px):
    problems.append('program %s already exists' % PROG)
if re.search(r'<Task Name="%s"' % TASK, px):
    problems.append('task %s already exists' % TASK)
if problems:
    sys.exit('\n'.join(problems))

# ------------------------------------------------------------------ splice
out = px
ctl_tags_end = out.rfind('</Tags>', 0, out.find('<Programs>'))
out = out[:ctl_tags_end] + '\n'.join(ctags) + '\n' + out[ctl_tags_end:]
pe = out.rfind('</Programs>')
out = out[:pe] + prog + '\n' + out[pe:]
te = out.find('</Tasks>')
out = out[:te] + ('<Task Name="%s" Type="PERIODIC" Rate="%d" Priority="10" Watchdog="500" DisableUpdateOutputs="false" '
                  'InhibitTask="false">\n<ScheduledPrograms>\n<ScheduledProgram Name="%s"/>\n'
                  '</ScheduledPrograms>\n</Task>\n' % (TASK, RATE, PROG)) + out[te:]

# disable the ProSoft AOI
m = re.search(r'<Routine Name="MODICON_COMMS".*?</Routine>', out, re.S)
r0 = re.search(r'<Rung Number="0" Type="N">(.*?)</Rung>', m.group(0), re.S)
body = r0.group(1)
tx = re.search(r'<Text>\s*<!\[CDATA\[(.*?)\]\]>\s*</Text>', body, re.S)
if 'AOI56MNET(' not in tx.group(1):
    sys.exit('MODICON_COMMS rung 0 is not the ProSoft AOI: ' + tx.group(1))
newtext = body.replace(tx.group(0), '<Text>%s</Text>' % cdata('AFI()' + tx.group(1)))
cm = ('DISABLED (AFI) when the Modicon logic was moved into this PLC: program PET11210 / routine Modicon_Link now fills '
      'MNET.DATA.ReadData. Remove the AFI only to go back to the real Modicon.')
oc = re.search(r'<Comment>\s*<!\[CDATA\[(.*?)\]\]>\s*</Comment>', newtext, re.S)
if oc:
    newtext = newtext.replace(oc.group(0), '<Comment>%s</Comment>' % cdata(cm + '\n' + oc.group(1)))
else:
    newtext = '<Comment>%s</Comment>\n' % cdata(cm) + newtext
newroutine = m.group(0).replace(r0.group(0), '<Rung Number="0" Type="N">%s</Rung>' % newtext, 1)
out = out.replace(m.group(0), newroutine, 1)

open(out_path, 'wb').write((b'\xef\xbb\xbf' if bom else b'') + out.encode('utf-8'))

with open(out_review, 'w', newline='') as f:
    cw = csv.writer(f)
    cw.writerow(['Direction', 'ProSoft element', 'Old Modicon address (ProSoft)', 'What it is (from PXRF logic)',
                 'Matched PET11210 address', 'Matched descriptor', 'Match confidence', 'Rung comment tag',
                 'What Modicon_Link does', 'Other candidates', 'Where in PXRF'])
    cw.writerows(review)
print('Modicon_Link rungs:', len(rungs))
for k, v in sorted(counts.items()):
    print('  %-55s %d' % (k, v))
print('Mod_HR registers written by PET11210 logic:', len([x for x in hr_written if x != 'indexed']),
      '(indexed writes present)' if 'indexed' in hr_written else '')

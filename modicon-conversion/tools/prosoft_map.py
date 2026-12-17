"""List every MNET.DATA point the PXRF project uses, with the Modicon address the ProSoft card reached.

usage: python3 prosoft_map.py <PXRF .L5X> <PET11210 descriptors csv> <out csv>
Card layout (from prosoftcardhtst.ppf): ReadData[w].b = coil 005000+16w+b (w 0-19), ReadData[100+n] = 409200+n,
WriteData[w].b = coil 008000+16w+b (w 0-19), WriteData[100+n] = 409300+n.
"""
import csv
import re
import sys
import xml.etree.ElementTree as ET

l5x, desc_csv, out = sys.argv[1:4]
root = ET.fromstring(open(l5x, 'rb').read())
c = root.find('Controller')
desc = {r['Modicon address']: r['Descriptor (as printed) and short comment'] for r in csv.DictReader(open(desc_csv))}
EL = re.compile(r'MNET\.DATA\.(ReadData|WriteData)\[(\d+)\](?:\.(\d+))?(?![\d\[])')


def addr(arr, w, b):
    if b is not None and w < 20:
        return '%06d' % ((5000 if arr == 'ReadData' else 8000) + 16 * w + int(b)), \
            'Modicon -> CLX (cmd 0, FC1 read coils 005000-005319)' if arr == 'ReadData' else \
            'CLX -> Modicon (cmd 1, FC15 write coils 008000-008319)'
    if b is None and 100 <= w <= 199:
        return ('4%05d' % ((9200 if arr == 'ReadData' else 9300) + w - 100),
                'Modicon -> CLX (cmd 2, FC3 read 409200-409299)' if arr == 'ReadData' else
                'CLX -> Modicon (cmd 3, FC16 write 409300-409399)')
    return '', 'NOT IN ANY PROSOFT COMMAND'


rows = []
for t in c.find('Tags'):
    a = t.get('AliasFor') or ''
    for m in EL.finditer(a):
        ad, d = addr(m.group(1), int(m.group(2)), m.group(3))
        rows.append([d, m.group(0), ad, desc.get(ad, ''), 'alias tag ' + t.get('Name'), 'controller alias'])
for p in c.find('Programs'):
    for r in p.find('Routines'):
        for g in r.iter('Rung'):
            tx = (g.find('Text').text or '').strip() if g.find('Text') is not None else ''
            if 'AOI56MNET(' in tx:
                continue
            for el in dict.fromkeys(m.group(0) for m in EL.finditer(tx)):
                m = EL.fullmatch(el)
                ad, d = addr(m.group(1), int(m.group(2)), m.group(3))
                where = '%s rung %s' % (r.get('Name'), g.get('Number')) if p.get('Name') == 'MainProgram' else \
                    '%s / %s rung %s' % (p.get('Name'), r.get('Name'), g.get('Number'))
                rows.append([d, el, ad, desc.get(ad, ''), tx, where])


def key(r):
    m = EL.fullmatch(r[1])
    return (m.group(1), int(m.group(2)), int(m.group(3) or -1))


rows.sort(key=key)
with open(out, 'w', newline='') as f:
    cw = csv.writer(f)
    cw.writerow(['Direction / ProSoft command', 'ProSoft element', 'Modicon address', 'Modicon descriptor (PET11210 printout)',
                 'PXRF logic or tag', 'Where in PXRF'])
    cw.writerows(rows)
print(len(rows), 'rows,', len({r[1] for r in rows}), 'points')

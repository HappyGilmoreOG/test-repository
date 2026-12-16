"""Cross-check OCR'd addresses: the descriptor printed above each contact/coil must match the
descriptor file (.DDF) entry for that address. Usage: validate.py <ocr dir> <descriptors.csv>"""
import csv, glob, os, re, sys, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ladder as L

ocr, desc_csv = sys.argv[1], sys.argv[2]
D = {}
for row in csv.DictReader(open(desc_csv)):
    D[row['Modicon Address']] = [row['Line %d' % i].strip() for i in range(1, 6)]
norm = lambda s: re.sub(r'\s+', ' ', s).strip().upper()
stats = collections.Counter(); bad = []
for f in sorted(glob.glob(os.path.join(ocr, 'page_*.txt'))):
    p = int(re.search(r'(\d+)\.txt$', f).group(1))
    n = L.parse_page(open(f).read().split('\n'), p)
    if not n:
        continue
    for (r, c), e in n.cells.items():
        if e.kind not in ('contact', 'coil') or not e.addr:
            continue
        printed = [x for x in e.desc if x]
        if not printed:
            stats['no printed descriptor'] += 1
            continue
        ref = D.get(e.addr)
        if ref is None:
            stats['address has no descriptor in .DDF'] += 1
            bad.append((p, r, c, e.addr, printed, None)); continue
        # printout shows the last lines of the descriptor that fit above the element
        refl = [x for x in ref if x]
        if norm(' '.join(printed)) in norm(' '.join(refl)) or norm(' '.join(refl)).startswith(norm(' '.join(printed))):
            stats['match'] += 1
        else:
            stats['MISMATCH'] += 1
            bad.append((p, r, c, e.addr, printed, refl))
print(dict(stats))
for b in bad[:25]:
    print(b)

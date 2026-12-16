"""OCR every page of the printout to text files: python3 run_ocr.py <pdf> <outdir> <first> <last>"""
import os, sys, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gridocr as G
pdf, out, a, b = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
os.makedirs(out, exist_ok=True)
R = G.Reader()
for p in range(a, b + 1):
    f = os.path.join(out, 'page_%04d.txt' % p)
    if os.path.exists(f):
        continue
    lines, doubt = R.page_text(G.render(pdf, p))
    while lines and not lines[-1]:
        lines.pop()
    open(f + '.tmp', 'w').write('\n'.join(lines) + '\n')
    if doubt:
        json.dump(doubt, open(os.path.join(out, 'page_%04d.doubt.json' % p), 'w'))
    os.replace(f + '.tmp', f)

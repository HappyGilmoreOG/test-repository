"""Extract address descriptors from a ProWORX (Modicon) documentation set.

Usage: python3 proworx_docs.py <folder with NAME.DDF and NAME.DPF> <NAME> <output.csv>

How the files fit together (worked out from PET11210):
  .DPF  pointer table: 3-byte cells (0x00, uint16 LE). Cell index = linear address slot,
        value = descriptor record number.
  .DDF  descriptor records, 78 bytes each starting at offset 0x60 (record n at 0x60 + (n-3)*78):
        60 chars of text (5 lines x 12 chars), then the slot number the record belongs to
        (bytes 61-62 LE + byte 60 << 16, = cell index + 1). Pointers whose record names a
        different slot are stale and skipped.
  Linear address space (sizes from the .DDF header: 30000 / 960 / 600 / 32000):
        0x coils 25323.., 1x inputs 55323.., 3x input regs 56283.., 4x holding regs 56883..
"""
import csv, struct, sys, os

folder, name, out = sys.argv[1:4]
ddf = open(os.path.join(folder, name + '.DDF'), 'rb').read()
dpf = open(os.path.join(folder, name + '.DPF'), 'rb').read()
R, BASE = 78, 0x60
n0, n1, n3, n4 = struct.unpack('<HHHH', ddf[0x18:0x20])   # 0x, 1x, 3x, 4x sizes
START0 = 25323
SECTIONS = [('0x', 0, START0, n0), ('1x', 1, START0 + n0, n1), ('3x', 3, START0 + n0 + n1, n3),
            ('4x', 4, START0 + n0 + n1 + n3, n4)]


def record(v):
    o = BASE + (v - 3) * R
    return ddf[o:o + R] if 0 <= o and o + R <= len(ddf) else None


rows, stale, other = [], 0, []
for c in range(1, len(dpf) // 3):
    v = dpf[3 * c + 1] | dpf[3 * c + 2] << 8
    if not v:
        continue
    r = record(v)
    if r is None:
        continue
    slot = (r[61] | r[62] << 8) | (r[60] << 16)
    if slot != c + 1:
        stale += 1
        continue
    lines = [r[i:i + 12].decode('latin-1').strip() for i in range(0, 60, 12)]
    text = ' '.join(l for l in lines if l)
    for sec, pre, start, size in SECTIONS:
        if start <= c < start + size:
            rows.append((sec, '%d%05d' % (pre, c - start + 1), text, *lines))
            break
    else:
        other.append((c, text))

with open(out, 'w', newline='') as f:
    w = csv.writer(f)
    w.writerow(['Type', 'Modicon Address', 'Descriptor', 'Line 1', 'Line 2', 'Line 3', 'Line 4', 'Line 5'])
    w.writerows(rows)
counts = {}
for r in rows:
    counts[r[0]] = counts.get(r[0], 0) + 1
print('sizes 0x/1x/3x/4x =', n0, n1, n3, n4)
print('descriptors written:', len(rows), counts, '| stale pointers skipped:', stale,
      '| outside the four sections:', len(other))
for c, t in other[:8]:
    print('   slot', c, t[:60])

import gzip, re, sys, json

def load(path):
    raw = gzip.open(path).read()
    dec = bytes(b ^ 0xEA for b in raw)
    start = dec.index(b'[Application]')  # plain-text header precedes this
    return raw[:33], dec[start:]

KV = re.compile(rb'^([A-Za-z_][A-Za-z0-9_ \-]*)=(.*)$', re.S)

def macro_line(rec):
    # bytes 0-3: record header/opcode; source text starts at byte 4
    return rec[4:].split(b'\x00')[0].decode('latin-1').rstrip()

def parse(body):
    pos = 0; n = len(body)
    sections = []; cur = None; unknown = []
    while pos < n:
        e = body.find(b'\r\n', pos)
        if e < 0: e = n
        line = body[pos:e]; pos = e + 2
        if line.startswith(b'[') and line.endswith(b']'):
            cur = {'_type': line[1:-1].decode(), '_kv': []}
            sections.append(cur); continue
        m = KV.match(line)
        if not m:
            if line.strip(b'\x00 '): unknown.append((pos, line[:60]))
            continue
        k = m.group(1).decode(); v = m.group(2)
        if re.fullmatch(r'w[A-Za-z]*Len[\d\-]*', k):
            ln = int(v); txt = body[pos:pos+ln]; pos += ln + 2
            val = txt.decode('utf-16le', 'replace').rstrip('\x00').strip()
        elif k.endswith('MacroLen'):
            cnt = int(v); lines = []
            for _ in range(cnt):
                t = macro_line(body[pos:pos+304]); pos += 306
                if t: lines.append(t)
            val = lines
        else:
            val = v.decode('latin-1')
        if cur is None:
            cur = {'_type': '_pre', '_kv': []}; sections.append(cur)
        cur['_kv'].append((k, val))
    return sections, unknown

if __name__ == '__main__':
    h, b = load(sys.argv[1])
    secs, unk = parse(b)
    print(h.decode('latin-1').strip(), len(secs), 'sections')
    print('unparsed lines:', len(unk))
    for u in unk[:20]: print(u)

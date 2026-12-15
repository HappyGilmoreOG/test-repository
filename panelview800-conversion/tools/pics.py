import struct, sys, os
d = open(sys.argv[1], 'rb').read(); d = bytes(x ^ 0xEA for x in d)
outdir = sys.argv[2] if len(sys.argv) > 2 else None
i = d.find(b'[Picture]\r\nSize=') + len(b'[Picture]\r\nSize=')
j = d.find(b'\r\n', i); size = int(d[i:j]); p = j + 2; end = p + size
n = 0
while p < end:
    hs, w, h, pl, bpp, comp, si, xr, yr, cu, ci = struct.unpack('<IiiHHIIiiII', d[p:p+40])
    if hs != 40: print('stop at', p, repr(d[p:p+32])); break
    pal = (cu or (1 << bpp)) * 4 if bpp <= 8 else (12 if comp == 3 else 0)
    stride = ((w * bpp + 31) // 32) * 4
    pix = si or stride * abs(h)
    n += 1
    print('HMI%03d' % n, 'w', w, 'h', h, 'bpp', bpp, 'comp', comp, 'si', si, 'calc', stride * abs(h))
    dib = d[p:p + 40 + pal + pix]
    if outdir:
        fh = b'BM' + struct.pack('<IHHI', 14 + len(dib), 0, 0, 14 + 40 + pal)
        open(os.path.join(outdir, 'HMI%03d.bmp' % n), 'wb').write(fh + dib)
    p += 40 + pal + pix
print('end', p, end, repr(d[p:p+30]))

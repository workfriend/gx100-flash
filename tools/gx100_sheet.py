#!/usr/bin/env python3
"""Tile mockup PNGs written by gx100_osd.to_png (8-bit RGB, filter 0) into one contact sheet. No PIL needed.

  python3 -I tools/gx100_sheet.py OUT.png COLS a.png b.png ..."""
import sys, struct, zlib

def read(path):
    d = open(path, 'rb').read(); i = 8; idat = b''
    while i < len(d):
        n = struct.unpack('>I', d[i:i + 4])[0]; t = d[i + 4:i + 8]
        if t == b'IHDR':
            w, h, bd, ct = struct.unpack('>IIBB', d[i + 8:i + 18]); assert (bd, ct) == (8, 2), path
        elif t == b'IDAT': idat += d[i + 8:i + 8 + n]
        i += 12 + n
    raw = zlib.decompress(idat); st = w * 3
    assert all(raw[y * (st + 1)] == 0 for y in range(h)), f'{path}: not filter 0'
    return w, h, [raw[y * (st + 1) + 1:(y + 1) * (st + 1)] for y in range(h)]

def sheet(out, cols, paths, gap=8, bg=(60, 60, 64)):
    ims = [read(p) for p in paths]; w, h = ims[0][0], ims[0][1]
    assert all(im[0] == w and im[1] == h for im in ims)
    rows_n = (len(ims) + cols - 1) // cols
    W, H = cols * w + (cols + 1) * gap, rows_n * h + (rows_n + 1) * gap
    canvas = [bytearray(bytes(bg) * W) for _ in range(H)]
    for k, (_, _, rows) in enumerate(ims):
        x0, y0 = gap + (k % cols) * (w + gap), gap + (k // cols) * (h + gap)
        for y, r in enumerate(rows): canvas[y0 + y][x0 * 3:(x0 + w) * 3] = r
    def ch(t, b): return struct.pack('>I', len(b)) + t + b + struct.pack('>I', zlib.crc32(t + b) & 0xffffffff)
    open(out, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0))
                          + ch(b'IDAT', zlib.compress(b''.join(b'\0' + bytes(r) for r in canvas))) + ch(b'IEND', b''))

if __name__ == '__main__':
    sheet(sys.argv[1], int(sys.argv[2]), sys.argv[3:])

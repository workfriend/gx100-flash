#!/usr/bin/env python3
"""Contact sheet: one stock JPEG through the camera's 10 film looks. Needs ffmpeg.

  python3 tools/gx100_preview.py photo.jpg gx100/mockups/looks_contact_sheet.png

A SIMULATION, not camera output: it applies each look's tone map and then its colour matrix to the finished JPEG.
Give it a photo taken with no film look set."""
import os, struct, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gx100_looks as LK, gx100_cfw_looks as F

W, H = 640, 426
BAR, PAD, BG = 36, 4, bytes((24, 24, 24))
COLS = 4
FONT = {  # 5x7, one row per 5-bit number
 'A':(14,17,17,31,17,17,17),'C':(14,17,16,16,16,17,14),'D':(30,17,17,17,17,17,30),'E':(31,16,16,30,16,16,31),
 'F':(31,16,16,30,16,16,16),'G':(14,17,16,23,17,17,15),'H':(17,17,17,31,17,17,17),'I':(14,4,4,4,4,4,14),
 'K':(17,18,20,24,20,18,17), 'N':(17,25,21,19,17,17,17),'L':(16,16,16,16,16,16,31),'O':(14,17,17,17,17,17,14),'P':(30,17,17,30,16,16,16),
 'R':(30,17,17,30,20,18,17),'S':(15,16,16,14,1,1,30),'T':(31,4,4,4,4,4,4),'U':(17,17,17,17,17,17,14),
 'V':(17,17,17,17,17,10,4),'X':(17,17,10,4,10,17,17),'0':(14,17,19,21,25,17,14),'1':(4,12,4,4,4,4,14),
 '2':(14,17,1,2,4,8,31),'4':(2,6,10,18,31,2,2),'5':(31,16,30,1,1,17,14),'-':(0,0,0,31,0,0,0),
 '(':(2,4,8,8,8,4,2),')':(8,4,2,2,2,4,8),' ':(0,)*7}

def tile(label, px):
    """Picture with a border and its name underneath."""
    tw = W + 2 * PAD
    rows = [bytearray(BG * tw) for _ in range(H + BAR + PAD)]
    for y in range(H): rows[PAD + y][3 * PAD:3 * (PAD + W)] = px[3 * W * y:3 * W * (y + 1)]
    for n, ch in enumerate(label):
        for gy, bits in enumerate(FONT[ch]):
            for gx in range(5):
                if bits >> (4 - gx) & 1:
                    x = 12 + (n * 6 + gx) * 3
                    for dy in range(3): rows[PAD + H + 8 + gy * 3 + dy][3 * x:3 * (x + 3)] = b'\xf0' * 9
    return rows

def matrix(col):
    w = struct.unpack('>13I', col)
    v = [LK.un12(x) / 1024 for x in w[1:10]]
    return v[0::3], v[1::3], v[2::3]                       # Y, Cb, Cr rows over (R, G, B)

def apply(rgb, tone, col):
    Y, Cb, Cr = matrix(col)
    px = rgb.translate(tone); out = bytearray(len(px)); memo = {}
    for i in range(0, len(px), 3):
        k = px[i:i + 3]
        v = memo.get(k)
        if v is None:
            r, g, b = k
            y = Y[0]*r + Y[1]*g + Y[2]*b
            cb = Cb[0]*r + Cb[1]*g + Cb[2]*b
            cr = Cr[0]*r + Cr[1]*g + Cr[2]*b
            v = memo[k] = bytes(max(0, min(255, int(n + .5))) for n in
                                (y + 1.402*cr, y - 0.344136*cb - 0.714136*cr, y + 1.772*cb))
        out[i:i + 3] = v
    return bytes(out)

def main(src, dst):
    rgb = subprocess.run(['ffmpeg', '-v', 'error', '-i', src, '-vf', f'scale={W}:{H}', '-f', 'rawvideo',
                          '-pix_fmt', 'rgb24', '-'], capture_output=True, check=True).stdout
    by = {n: (m, c) for n, m, c in LK.build()}
    tiles = [('STOCK', rgb)] + [(F.LABELS[n], apply(rgb, *by[n])) for n in F.TRIAL]
    done = [tile(label, px) for label, px in tiles]
    nrow = (len(done) + COLS - 1) // COLS
    blank = [BG * (W + 2 * PAD)] * len(done[0])
    done += [blank] * (nrow * COLS - len(done))
    sheet = b''.join(bytes(b''.join(t[y] for t in done[i:i + COLS])) for i in range(0, len(done), COLS) for y in range(len(blank)))
    size = f'{COLS * (W + 2 * PAD)}x{nrow * len(blank)}'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', size, '-i', '-',
                    '-frames:v', '1', dst], input=sheet, check=True)
    print('wrote', dst)

if __name__ == '__main__':
    main(*sys.argv[1:3])

#!/usr/bin/env python3
"""Paint every entry of every GX100 CFW v3 popup from the BUILT SLAUNCH3 with the firmware's own painters (row lists
0x180d3b04 + popup 0x180d3788 / 0x180d3490, quick popup 0x180b82f4). Run from m32r-cam/work:
    python3 -I ../tools/gx100_cfw_mockups.py ../gx100/cfw/build/SLAUNCH3
Writes gx100/mockups/v3_menu_popups.png and v3_quick_popups.png (contact sheets, camera screens only, no photos) and
fails if any entry makes the painter fault or leaves the highlighted entry unpainted."""
import os, sys, struct, tempfile, subprocess, concurrent.futures as cf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gx100_emu as G, gx100_osd as O, gx100_cfw as C

PATH = sys.argv[1] if len(sys.argv) > 1 else '../gx100/cfw/build/SLAUNCH3'
OUT = '../gx100/mockups'
CS = G.camera_segments(PATH)
G.fw_segments = lambda path=None: CS            # every renderer call now loads the built image
P, SEG, INFO = C.patches()
QPOP, QPAINT = 0x18109f10, 0x180b82f4
def img(addr, n):
    for l, b in CS:
        if l <= addr and addr + n <= l + len(b): return bytes(b[addr - l: addr - l + n])
    raise KeyError(hex(addr))
st = img(C.PINS['MENU_STATE'][0], 0x44)
def rowlist(tab): return struct.unpack_from('>I', st, 8 + 4 * tab)[0], st[0x34 + tab]
def menu(tab, row, popcur=None):
    """All rows at cur 1 where the image has junk (new rows before init), popup open on popcur."""
    lst, n = rowlist(tab); pk = {}
    for r in range(n):
        if r + 1 == row and popcur: pk[lst + 12 * r + 9] = bytes([popcur])
        elif not img(lst + 12 * r + 9, 1)[0] and img(lst + 12 * r + 8, 1)[0]: pk[lst + 12 * r + 9] = b'\1'
    parts = (O.TABS, O.ROWS) + ((O.POPUP, 0x180d3490) if popcur else ())
    px, _ = O.menu_parts(1, tab, row, popup=3 if popcur else 0, popcur=popcur or 1, parts=parts, pokes=pk, state=st)
    return px
def quick(kind, pos):
    p = bytearray(img(QPOP, 16)); p[0], p[8], p[9] = kind, pos, pos
    ram, _ = G.call(0, seq=O.INIT_SEQ + [(QPAINT, {4: 2, 5: QPOP, 6: 0})], pokes={QPOP: bytes(p), O.LANG: b'\1'},
                    code=O._init(None), allow_print=True, timeout=60, os_stub=True)
    return O.unpack(ram, 2)
JOBS_M = [('rows', 0, r, None) for r in (1, 6, 11)] + [('IMG SET', 0, 5, k) for k in range(1, C.NIMG + 1)] + \
         [('FOCUS', 0, 2, k) for k in range(1, C.NF5 + 1)] + [('FOCUS no MF', 3, 2, k) for k in range(1, C.NF4 + 1)] + \
         [('FOCUS movie', 1, 3, k) for k in (4, 9)] + \
         [('MIN SHUTTER', 0, 15, k) for k in range(1, 6)] + \
         [(f'tab {t} IMG', t, 4 if t == 6 else 5, k) for t in (6, 7, 8, 9) for k in (8, 17)] + \
         [(f'tab {t} rows', t, rowlist(t)[1] - d, 2) for t in (6, 7, 8, 9) for d in (0, 1)]
JOBS_Q = [(5, k) for k in range(1, C.NIMG + 1)] + [(6, k) for k in range(1, C.NF5 + 1)] + [(15, k) for k in range(1, C.NF4 + 1)]

def sheet(name, shots, cols, bg, crop):
    """shots -> one contact sheet: crop = (x, y, w, h) of the 360 x 240 screen, 1:1."""
    x, y, w, h = crop; rows = (len(shots) + cols - 1) // cols; W, H = cols * (w + 4), rows * (h + 4)
    buf = bytearray(b'\x20\x20\x20' * (W * H))
    for i, px in enumerate(shots):
        ox, oy = (i % cols) * (w + 4) + 2, (i // cols) * (h + 4) + 2
        for r in range(h):
            for c in range(w):
                j = (y + r) * O.W + x + c; col = O.PALA[px[j]]; under = bg[j] if bg else O.LIVE
                k = ((oy + r) * W + ox + c) * 3; buf[k:k + 3] = bytes(O._over(col[:3], col[3], under))
    with tempfile.NamedTemporaryFile(suffix='.rgb', delete=False) as t: t.write(buf)
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-i', t.name, f'{OUT}/{name}.png'], check=True)
    os.unlink(t.name); print('wrote', f'{OUT}/{name}.png', len(shots), 'screens')

if __name__ == '__main__':
    with cf.ThreadPoolExecutor(6) as ex:
        m = list(ex.map(lambda j: menu(*j[1:]), JOBS_M)); q = list(ex.map(lambda j: quick(*j), JOBS_Q))
    # every entry must look different from every other entry of the same popup (a missing or garbled label would repeat)
    groups = {}
    for (n, *_), px in zip(JOBS_M, m): groups.setdefault(n, []).append(bytes(px))
    for (k, _), px in zip(JOBS_Q, q): groups.setdefault(f'quick {k}', []).append(bytes(px))
    bad = [n for n, v in groups.items() if len(set(v)) != len(v)]
    print({n: len(v) for n, v in groups.items()}, 'duplicates:', bad)
    sheet('v3_menu_popups', m, 7, O.menu_bg(1, 0), (0, 0, 360, 240))
    sheet('v3_quick_popups', q, 9, None, (0, 30, 250, 180))
    sys.exit(1 if bad else 0)

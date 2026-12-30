#!/usr/bin/env python3
"""GX100 CFW shooting menus in all 9 camera languages, on the BUILT SLAUNCH3 (run from m32r-cam/work):
    python3 -I ../tools/cfw_tests/gx100_test_languages.py [SLAUNCH3] [--sheet=out.png]

1 labels  every row title and option of every moved list has 9 readable strings; labels the CFW added are the same
          (English) text in all 9; the RESTORE DEFAULTS entry is stock's own, with its translations.
2 paint   the firmware's own row and popup painters, per language: no fault, the new rows are drawn, and the page with
          RESTORE DEFAULTS + MIN. SHUTTER on tab 8 is pixel-identical to the same page on tab 0.
--sheet writes that page in every language to a PNG (menu screens only)."""
import os, sys, struct, concurrent.futures as cf
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, '..'))
import gx100_emu as G, gx100_cfw as C

PATH = next((a for a in sys.argv[1:] if not a.startswith('-')), '../gx100/cfw/build/SLAUNCH3')
SHEET = next((a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--sheet=')), None)
CS = G.camera_segments(PATH)
G.fw_segments = lambda path=None: CS            # every renderer call loads the built image
import gx100_osd as O
P, SEG, INFO = C.patches()
NLANG = 9
N = F = 0
def check(ok, msg):
    global N, F
    N += 1
    if not ok:
        F += 1; print('FAIL', msg)

def img(addr, n):
    for l, b in CS:
        if l <= addr and addr + n <= l + len(b): return bytes(b[addr - l: addr - l + n])
    raise KeyError(hex(addr))
def word(a): return struct.unpack('>I', img(a, 4))[0]
def text(a):
    """Glyph codes at a, up to the single 0 byte; None if it does not end within 40 glyphs."""
    out = []
    for _ in range(40):
        if img(a, 1) == b'\0': return tuple(out)
        out.append(struct.unpack('>H', img(a, 2))[0]); a += 2
    return None
state = img(C.PINS['MENU_STATE'][0], 0x44)
def rows(tab): return struct.unpack_from('>I', state, 8 + 4 * tab)[0], state[0x34 + tab]
def in_slot(a): return any(s <= a < s + 0x400 for s in C.SLOT_DATA)
stock_restore = img(C.LISTS[0][0] + 12 * (C.RESTORE_ROW - 1), 12)

# ---- 1
added = stock = 0
for tab in C.LISTS:
    lst, n = rows(tab)
    for r in range(n):
        title, opts, cnt = struct.unpack('>IIB', img(lst + 12 * r, 9))
        labels = [title] + [word(opts + 4 * i) for i in range(cnt)]
        for k, lab in enumerate(labels):
            strs = [text(word(lab + 4 * i)) for i in range(NLANG)]
            tag = f'tab {tab} row {r + 1} label {k}'
            check(all(s is not None for s in strs) and strs[1], f'{tag}: unreadable or empty English string')
            if in_slot(lab):
                added += 1; check(len(set(strs)) == 1, f'{tag}: added label differs between languages')
            else: stock += 1
    if tab in C.RESTORE_TABS:
        check(img(lst + 12 * (C.RESTORE_ROW - 1), 12) == stock_restore, f'tab {tab}: restore entry differs from stock')
r_title = struct.unpack_from('>I', stock_restore)[0]
check(len({text(word(r_title + 4 * i)) for i in range(NLANG)}) > 1, 'restore title has no translations')
print(f'1 labels: {stock} stock and {added} added labels, {NLANG} languages each')

# ---- 2
def cur_one(tab):
    """cur = 1 on every row with options (rows the camera sets at init hold junk in the file)."""
    lst, n = rows(tab)
    return {lst + 12 * r + 9: b'\1' for r in range(n) if img(lst + 12 * r + 8, 1)[0]}
def paint(a):
    tab, row, lang, pop = a
    parts = (O.TABS, O.ROWS) + ((O.POPUP, 0x180d3490) if pop else ())
    px, _ = O.menu_parts(1, tab, row, popup=3 if pop else 0, popcur=1, lang=lang, parts=parts, pokes=cur_one(tab), state=state)
    return a, bytes(px)
last = {t: rows(t)[1] for t in C.LISTS}
jobs = [(tab, last[tab], lang, pop) for tab in C.LISTS for lang in range(NLANG) for pop in (0, 1)]
with cf.ThreadPoolExecutor(6) as ex: out = dict(ex.map(paint, jobs))
for (tab, row, lang, pop), px in out.items():
    check(len(set(px)) > 2, f'tab {tab} language {lang} popup {pop}: screen is blank')
    if pop: check(px != out[(tab, row, lang, 0)], f'tab {tab} language {lang}: popup not drawn')
def body(px): return px[O.W * 40:]          # below the tab icons, which differ between tabs
for lang in range(NLANG):
    for t in C.RESTORE_TABS:
        check(body(out[(t, last[t], lang, 0)]) == body(out[(0, last[0], lang, 0)]), f'language {lang}: tab {t} page differs from tab 0')
check(len({out[(8, last[8], lang, 0)] for lang in range(NLANG)}) > 1, 'language setting had no effect')
print(f'2 paint: {len(jobs)} screens, {NLANG} languages')

if SHEET:
    import zlib
    W, H = O.W, O.H
    shots = [out[(8, last[8], lang, 0)] for lang in range(NLANG)]
    bg = O.menu_bg(1, 0); lines = []
    for gy in range(3):
        for y in range(H):
            line = bytearray(b'\0')
            for gx in range(3):
                px = shots[3 * gy + gx]
                for x in range(W):
                    c = O.PALA[px[y * W + x]]; line += bytes(O._over(c[:3], c[3], bg[y * W + x]))
                line += b'\x20\x20\x20' * 4
            lines.append(bytes(line))
        lines += [b'\0' + b'\x20\x20\x20' * (3 * (W + 4))] * 4
    def ch(t, b): return struct.pack('>I', len(b)) + t + b + struct.pack('>I', zlib.crc32(t + b) & 0xffffffff)
    open(SHEET, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', 3 * (W + 4), len(lines), 8, 2, 0, 0, 0))
                            + ch(b'IDAT', zlib.compress(b''.join(lines))) + ch(b'IEND', b''))
    print('wrote', SHEET)

print(f'\n{N} checks, {F} FAIL', 'ALL PASS' if not F else '')
sys.exit(1 if F else 0)

#!/usr/bin/env python3
"""GX100 CFW regression suite, run on the BUILT SLAUNCH3 (its own segments are loaded, not the generator's idea of
them). Run from m32r-cam/work:  python3 -I ../tools/cfw_tests/gx100_test_cfw.py ../gx100/cfw/build/SLAUNCH3

1 container   firmware checksum routine 0x1803490c over the built body == stored; header type/name == stock.
2 init        SETUP init 0x181c8c50(r4=2) stock vs CFW for many settings: rows 1..27 cur (new list) == stock (old
              list); new rows cur == mapping; every other RAM byte equal (outside list copies, patched code, stack).
3 apply       SETUP apply 0x181c9838 with identical row values (valid + junk) on both: settings block equal except
              +0x800/+0x801/+0x802 == cur-1 (junk -> 0 and cur repaired to 1); rows 1..27 repairs identical to stock.
4 popup       menu engine 0x180bf704 keys Down(30)/Up(29) with the popup open (state+66 = 3): cursor stays within
              1..nopt for the new rows (MIN. SHUTTER, FILM LOOK, LOOK STRENGTH); stock 13-option row behaves the same on stock and CFW.
5 minshut     Tv copy + zoom on the CFW image: Auto values == stock, 1..4 -> 79/95/111/127 at every zoom.
"""
import sys, os, struct, random
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import gx100_emu as G, gx100_cfw as C, ricoh_file as K

PATH = sys.argv[1] if len(sys.argv) > 1 else '../gx100/cfw/build/SLAUNCH3'
RAW = K.load(PATH); STOCK = K.load(G.FW)
CS = G.camera_segments(PATH); SS = G.camera_segments(G.FW)       # only what the camera loads
def _has_looks(raw):      # look slots (0x180ab400..) grown in the built file?
    for i in range(0x20, 0x160, 20):
        off, load, size, _, _ = struct.unpack_from('>5I', raw, i)
        if load == 0x180ab400: return any(raw[0x200 + off + 0x10:0x200 + off + 0x400])
    return False
LOOKS_BUILT = _has_looks(RAW)
P, SEG, INFO = C.patches(with_looks=LOOKS_BUILT)
NEW, OLD = INFO['new_list'], C.PINS['SETUP_LIST'][0]
fails = 0; n = 0
def check(ok, msg):
    global fails, n
    n += 1
    if not ok: fails += 1; print('FAIL', msg)

def excl_ranges():
    r = [(OLD, OLD + 12 * 27), (NEW, NEW + 12 * C.NROWS), (0x187E0000, 0x187F0000)]     # list copies, harness stack
    r += [(a, a + len(nw) // 2) for a, _, nw in P] + [(0x181c924c, 0x181c9250)]
    r += [(l, l + 0x400) for l in (0x1807f400,) + tuple(0x180aac00 + 0x400 * k for k in range(9))]
    return [(a - G.RAM_LO, b - G.RAM_LO) for a, b in r]
EX = excl_ranges()
def ramdiff(a, b):
    """Byte offsets (RAM-relative) that differ, outside the excluded ranges."""
    out = []
    for k in range(0, len(a), 4):
        if a[k:k + 4] == b[k:k + 4]: continue
        for j in range(k, k + 4):
            if a[j] != b[j] and not any(lo <= j < hi for lo, hi in EX): out.append(j)
    return out

def img(segs, addr, n):
    for l, by in segs:
        if l <= addr and addr + n <= l + len(by): return bytes(by[addr - l: addr - l + n])
    raise KeyError(hex(addr))

# ---- 1 container
body = bytes(RAW[0x200:]); BUF = 0x18400000
ram, _ = G.call(0, seq=[(0x1803490c, {4: BUF, 5: 0, 6: len(body)})], pokes={BUF: body}, timeout=300, segs=SS)
fs = G.rd(ram, G.SEQ_RESULTS, '>I')
check(fs == K.stored_sum(RAW), f'firmware checksum {fs:#x} != stored {K.stored_sum(RAW):#x}')
check(RAW[:0x20] == STOCK[:0x20] and RAW[0x10:0x18] == STOCK[0x10:0x18], 'header name/type changed')
check(len(RAW) == len(STOCK), 'file length changed')
print(f'1 container: firmware checksum {fs:#x} {"MATCH" if fs == K.stored_sum(RAW) else "MISMATCH"}')

# ---- 2 init
# EMULATION-ONLY harness patch, applied identically to stock and CFW: after the row-value stores (and the CFW
# hook at 0x181c9248) init makes three UI calls (0x180b9cc8, job-43 post 0x180b9db4, 0x180b9ef0) that fault on
# uninitialised UI state in the simulator; 0x181c924c 'seth r5,#0x1810' -> 'bra 0x181c9290' (its own epilogue).
import m32asm as A
INIT_STOP = [(0x181c924c, 'd5c01810', A.asm('bra 0x181c9290', 0x181c924c)[0].hex())]
def run_init(segs, s_ms, s_fl, seed, s_st=0):
    rnd = random.Random(seed); st = bytearray(G.SETTINGS_SZ)
    for i in range(0, 470): st[i] = rnd.randrange(0, 4)       # stock rows' settings: plausible small values
    st[0x800] = s_ms; st[0x801] = s_fl; st[0x802] = s_st
    ram, _ = G.call(0x181c8c50, r4=2, settings=st, os_stub=True, segs=segs, allow_print=True, timeout=120, code=INIT_STOP)
    return ram
cases = [(0, 0, 0), (1, 1, 1), (4, 3, 3), (5, 4, 4), (255, 255, 255), (2, 9, 2), (127, 0, 5), (3, 2, 0)]
for k, (ms, fl, sg) in enumerate(cases):
    rs = run_init(SS, ms, fl, k, sg); rc = run_init(CS, ms, fl, k, sg)
    st_cur = [rs[OLD + 12 * i + 9 - G.RAM_LO] for i in range(27)]
    cf_cur = [rc[NEW + 12 * i + 9 - G.RAM_LO] for i in range(27)]
    check(st_cur == cf_cur, f'init {ms},{fl}: rows 1..27 cur differ {st_cur} vs {cf_cur}')
    NM, NL, NS = len(C.MINSHUT_OPTS), len(C.LOOK_OPTS), len(C.STRENGTH_OPTS)
    want = (ms + 1 if ms < NM else 1, fl + 1 if fl < NL else 1, sg + 1 if sg < NS else 1)
    got = (rc[INFO['cur_ms'] - G.RAM_LO], rc[INFO['cur_fl'] - G.RAM_LO], rc[INFO['cur_st'] - G.RAM_LO])
    check(got == want, f'init {ms},{fl},{sg}: new rows cur {got} want {want}')
    d = ramdiff(rs, rc)
    check(not d, f'init {ms},{fl}: other RAM differs at ' + ' '.join(hex(G.RAM_LO + x) for x in d[:8]))
print(f'2 init: {len(cases)} settings cases')

# ---- 3 apply
def run_apply(segs, list_addr, curs, ms, fl, seed, sg=1):
    rnd = random.Random(seed); st = bytearray(G.SETTINGS_SZ)
    for i in range(0, 470): st[i] = rnd.randrange(0, 4)
    pk = {}
    lst = bytearray(img(SS, OLD, 12 * 27))
    for i, c in enumerate(curs): lst[12 * i + 9] = c
    if list_addr == NEW:
        full = bytearray(img(CS, NEW, 12 * C.NROWS)); full[:12 * 27] = lst
        full[12 * 27 + 9] = ms; full[12 * 28 + 9] = fl; full[12 * 29 + 9] = sg; pk[NEW] = bytes(full)
    else:
        pk[OLD] = bytes(lst)
    ram, _ = G.call(0x181c9838, settings=st, pokes=pk, os_stub=True, segs=segs, allow_print=True, timeout=120)
    return ram
nopt = [img(SS, OLD + 12 * i + 8, 1)[0] for i in range(27)]
for k in range(8):
    rnd = random.Random(100 + k)
    curs = [rnd.choice([0, 1, max(1, nopt[i]), rnd.randint(1, max(1, nopt[i])), 99, 255]) for i in range(27)]
    ms, fl = rnd.choice([(0, 0), (1, 1), (5, 4), (6, 5), (3, 2), (99, 200), (2, 3), (4, 17)])
    sg = [0, 1, 2, 3, 4, 5, 200, 4][k]
    rs = run_apply(SS, OLD, curs, ms, fl, k, sg); rc = run_apply(CS, NEW, curs, ms, fl, k, sg)
    S0 = rs[G.SETTINGS - G.RAM_LO: G.SETTINGS - G.RAM_LO + G.SETTINGS_SZ]
    S1 = rc[G.SETTINGS - G.RAM_LO: G.SETTINGS - G.RAM_LO + G.SETTINGS_SZ]
    dif = [i for i in range(G.SETTINGS_SZ) if S0[i] != S1[i] and i not in (0x800, 0x801, 0x802)]
    check(not dif, f'apply case {k}: settings differ at {dif[:8]}')
    NM, NL, NS = len(C.MINSHUT_OPTS), len(C.LOOK_OPTS), len(C.STRENGTH_OPTS)
    want = tuple((v - 1) if 1 <= v <= nmax else 0 for v, nmax in ((ms, NM), (fl, NL), (sg, NS)))
    got3 = (S1[0x800], S1[0x801], S1[0x802])
    check(got3 == want, f'apply case {k}: new settings {got3} want {want}')
    rep = (rc[INFO['cur_ms'] - G.RAM_LO], rc[INFO['cur_fl'] - G.RAM_LO], rc[INFO['cur_st'] - G.RAM_LO])
    check(rep == tuple(v if 1 <= v <= nmax else 1 for v, nmax in ((ms, NM), (fl, NL), (sg, NS))), f'apply case {k}: cur repair {rep}')
    st_cur = [rs[OLD + 12 * i + 9 - G.RAM_LO] for i in range(27)]; cf_cur = [rc[NEW + 12 * i + 9 - G.RAM_LO] for i in range(27)]
    check(st_cur == cf_cur, f'apply case {k}: stock-row repairs differ')
    check(G.rd(rs, G.RESULT, '>I') == G.rd(rc, G.RESULT, '>I'), f'apply case {k}: return value differs')
print('3 apply: 8 random cases (valid + junk values)')

# ---- 4 popup engine
STATE = C.PINS['MENU_STATE'][0]
def popup(segs, list_addr, row, cur, key):
    """Menu key engine 0x180bf704(r4=key). It picks the list from state+48 and the count from state+62 when
    state[1] != 1 (SETUP; init sets state[1] = 2). The image's own state bytes are used (the CFW image carries the
    re-pointed list word and count); popup open = state+66 = 3, row = +64, popup cursor = +65."""
    st = bytearray(img(segs, STATE, 0x44)); st[1] = 2; st[64] = row; st[65] = cur; st[66] = 3
    assert struct.unpack_from('>I', st, 48)[0] == list_addr
    pk = {0x1839597c: struct.pack('>I', STATE), STATE: bytes(st)}
    ram, _ = G.call(0x180bf704, r4=key, pokes=pk, os_stub=True, segs=segs, allow_print=True, timeout=60)
    return ram[STATE + 65 - G.RAM_LO]
for segs, la, row, nn, tag in ((CS, NEW, 28, 5, 'MIN. SHUTTER'), (CS, NEW, 29, len(C.LOOK_OPTS), 'FILM LOOK'),
                               (CS, NEW, 30, len(C.STRENGTH_OPTS), 'LOOK STRENGTH'),
                               (CS, NEW, 16, 13, 'FNCTN (CFW)'), (SS, OLD, 16, 13, 'FNCTN (stock)')):
    seqs = []
    for start in (1, nn - 1, nn):
        dn = popup(segs, la, row, start, 30); up = popup(segs, la, row, start, 29)
        seqs.append((start, dn, up))
        check(dn == min(start + 1, nn), f'{tag}: Down from {start} -> {dn}, want {min(start + 1, nn)}')
        check(up == max(start - 1, 1), f'{tag}: Up from {start} -> {up}, want {max(start - 1, 1)}')
    print(f'4 popup {tag:14} nopt={nn}: (start, down, up) {seqs}')

# ---- 5 minshut on the built image
def lotv(segs, s, z, flag):
    st = bytearray(G.SETTINGS_SZ); st[0x800] = s
    ram, _ = G.call(0, os_stub=True, settings=st, segs=segs, pokes={0x1845642a: bytes([z]), 0x18456428: bytes([flag, 0])},
                    seq=[(0x18245f8c, {}), (0x18245bac, {4: 0})])
    return ram
for flag in (0, 1):
    for z in (0, 8, 16, 18):
        for s in (0, 5, 255):
            a, b = lotv(SS, s, z, flag), lotv(CS, s, z, flag)
            check(not ramdiff(a, b), f'minshut Auto s={s} z={z} f={flag}: RAM differs')
        for s, tv in zip((1, 2, 3, 4), C.TV):
            r = lotv(CS, s, z, flag)
            got = (G.rd(r, G.ADJ + 128, 'B'), G.rd(r, G.ADJ + 129, 'B'), G.rd(r, 0x18455e76, '>h'))
            check(got == (tv,) * 3, f'minshut s={s} z={z} f={flag}: {got}')
# stock rows: every row, a few cursor values, both keys -> CFW == stock
eq = 0
for row in range(1, 28):
    nn = img(SS, OLD + 12 * (row - 1) + 8, 1)[0]
    for start in sorted({1, max(1, nn - 1), max(1, nn)}):
        for key in (29, 30):
            a, b = popup(SS, OLD, row, start, key), popup(CS, NEW, row, start, key)
            check(a == b, f'popup row {row} start {start} key {key}: stock {a} CFW {b}'); eq += 1
print(f'4 popup stock rows 1..27: {eq} key presses, CFW == stock')
def rownav(segs, row, key):
    st = bytearray(img(segs, STATE, 0x44)); st[1] = 2; st[64] = row; st[63] = (row - 1) // 5 + 1; st[65] = 0; st[66] = 2
    ram, _ = G.call(0x180bf704, r4=key, pokes={0x1839597c: struct.pack('>I', STATE), STATE: bytes(st)},
                    os_stub=True, segs=segs, allow_print=True, timeout=60)
    return ram[STATE + 64 - G.RAM_LO], ram[STATE + 63 - G.RAM_LO]
nav_c = {r: rownav(CS, r, 30) for r in (26, 27, 28, 29, 30)}; nav_s = {r: rownav(SS, r, 30) for r in (26, 27)}
check(nav_s[27] == (1, 1), f'stock Down from row 27 -> {nav_s[27]} (expected wrap to row 1, page 1)')
check(nav_c[27] == (28, 6) and nav_c[28] == (29, 6) and nav_c[29] == (30, 6) and nav_c[30] == (1, 1), f'CFW Down rows 27..30 -> {nav_c}')
check(nav_c[26] == nav_s[26], 'Down from 26 differs')
up_c = rownav(CS, 1, 29); up_s = rownav(SS, 1, 29)
check(up_c == up_s, f'Up from row 1: CFW {up_c} != stock {up_s}')   # stock: focus goes to the tab bar (0x180bf988), no wrap
print(f'4 rows: CFW Down 27->{nav_c[27]} 28->{nav_c[28]} 29->{nav_c[29]} 30->{nav_c[30]} (row, page); stock 27->{nav_s[27]}; Up from 1: CFW {up_c}, stock {up_s}')
print('5 minshut: Auto == stock, 1..4 exact, both copy paths, 4 zooms')

print(f'\n{n} checks, {fails} FAIL', 'ALL PASS' if not fails else '')
sys.exit(1 if fails else 0)

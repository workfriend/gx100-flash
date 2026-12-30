#!/usr/bin/env python3
"""GX100 Film Look hook tests (run from m32r-cam/work):  python3 -I ../tools/cfw_tests/gx100_test_looks.py
Runs the REAL still-develop setup 0x181ec518 (tone 17, sharpness, colour 19, id 20 writers) in the simulator with
REAL adjust data (default image + stock SLAUNCH7), stock firmware vs firmware + tools/gx100_cfw_looks.py.

EMULATION-ONLY harness patches (not CFW): gx100_dev_emu.STOP_AFTER_PARAMS (0x181ec63c -> normal exit, skips the
image-engine start/semaphore that never answers in the simulator) and capture state 0x182d8a8c = 2 (BASE_POKES).
Helpers at 0x187C0000 (emulator RAM only) poke bytes / fill IO between develops in one simulator run.

Checks: [code] objdump decode; [fit] curve error; [off] Off == stock (whole RAM + all IO pages); [ident] identity
look == stock flush; [look] each look's registers exact; [switch] look-only changes, look->Off, mono; [skip] second
develop skips (poison test) like stock; [str] a leftover LOOK STRENGTH byte (+0x802) changes nothing;
[ram] look runs change RAM only in own slots / patch sites / stack; [mut]
mutations are caught.
2026-12-30: a look is IMG SET code 7 + k (settings+40). In run(): look = k sets the byte to 7 + k, look = 0 uses img.
[code8] proves that stock develop treats every look code (and junk) exactly like NORMAL."""
import os, sys, struct, itertools, concurrent.futures as cf
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import gx100_emu as G, gx100_dev_emu as D, gx100_cfw_looks as F, gx100_looks as LK, m32asm as A

DEV, STRUCT, HELP = D.DEVELOP, D.STRUCT, 0x187C0000
HSRC = '''
pokeb:
    stb r5,@r4
    jmp lr
fill:
    st r6,@r4
    addi r4,#4
    addi r5,#-1
    bnez r5,fill
    jmp lr
'''
HCODE, HL = A.asm(HSRC, HELP)
FLAT, BASE = G.flat()
TABLES = [FLAT[F.PINS['TONE_TABLES'][0] - BASE + 0x1000 * k:][:0x1000] for k in range(6)]
SET = G.SETTINGS
LUT_HW, COL_HW = 0x9000, 0xB800            # offsets in the 0xF0340000 page
POISON = 0xA5A5A5A5
STACK_WIN = (G.STACK - 0x800, G.STACK + 0x10)

def segs_for(seg):
    """Harness: grow each slot segment to 0x400 = its 16 stock stub bytes + the CFW body (zero padded)."""
    out = []
    for l, b in G.fw_segments():
        body = seg.get(l + F.HDR) if seg else None
        if body is not None:
            assert len(b) == F.HDR and len(body) <= 0x400 - F.HDR
            b = b + body + bytes(0x400 - F.HDR - len(body))
        out.append((l, b))
    return out

class Build:
    def __init__(self, **kw):
        self.names = kw.get('names')
        self.sel = F.selected(self.names)
        self.patches, self.seg, self.labels = F.build(**kw)
        assert all((a & 0x3ff) >= F.HDR for a in self.seg), 'SEG data inside a module stub'
        self.segs = segs_for(self.seg)
        self.slots = {l: b for l, b in self.segs if l in F.SLOTS}
STOCK = None

def run(build, img=1, levels=(3, 3, 3, 3, 3, 3), mono=0, look=0, steps=('dev',), cache_ff=False, strength=0, scene=0, extra=None):
    G.IO_PAGES = list(D.DEV_IO)
    st = bytearray(G.SETTINGS_SZ); st[40] = (7 + look if look else img); st[41:47] = bytes(levels); st[0x801] = 3; st[0x802] = strength   # +0x801 is retired: must not matter
    sb = bytearray(0x800); sb[34] = mono
    pokes = dict(D.BASE_POKES); pokes[STRUCT] = bytes(sb); pokes[HELP] = HCODE
    if cache_ff: pokes.update({0x182dbc64: b'\xff', 0x182dbc5e: b'\xff\xff'})
    st[121] = scene; pokes.update(extra or {})
    seq = []
    for s in steps:
        if s == 'dev': seq.append((DEV, {4: STRUCT}))
        elif s == 'poison':
            seq.append((HL['fill'], {4: 0xF0340000 + LUT_HW, 5: 1024, 6: POISON}))
            seq.append((HL['fill'], {4: 0xF0340000 + COL_HW, 5: 13, 6: POISON}))
        else:
            k, v = s
            addr = {'look': SET + 40, 'str': SET + 0x802, 'img': SET + 40, 'mono': STRUCT + 34}[k]
            if k == 'look': v = 7 + v if v else 1
            seq.append((HL['pokeb'], {4: addr, 5: v}))
    code = list(D.STOP_AFTER_PARAMS) + (list(build.patches) if build and not getattr(build, 'prepatched', False) else [])
    ram, io = G.call(0, seq=seq, settings=st, pokes=pokes, code=code, os_stub=True,
                     segs=build.segs if build else None, timeout=120)
    pg = {p: io[i * G.IO_SZ:(i + 1) * G.IO_SZ] for i, p in enumerate(G.IO_PAGES)}
    return ram, pg

def lut(pg): return pg[0xF0340000][LUT_HW:LUT_HW + 0x1000]
def col(pg): return pg[0xF0340000][COL_HW:COL_HW + 52]
def table_index(l):
    m = [k for k, t in enumerate(TABLES) if t == l]
    return m[0] if m else None

def excluded(build):
    ex = [(0x180ab400, 0x180ac400)]
    for a, o, n in build.patches: ex.append((a, a + len(bytes.fromhex(n))))
    for lo, hi in getattr(build, 'extra_ex', []): ex.append((lo, hi))
    return ex

def use_built(B, path):
    """--built PATH: run on the combined SLAUNCH3's own segments. First prove the file carries exactly this look
    build (every look patch's new bytes, each look slot == harness slot); the file's other CFW changes (menu rows,
    Min. Shutter, from gx100_cfw.patches) are added to the RAM-diff exclusions."""
    import gx100_cfw as C
    segs = G.camera_segments(path)              # only what the camera loads
    def at(a, n):
        for l, b in segs:
            if l <= a and a + n <= l + len(b): return bytes(b[a - l:a - l + n])
        raise KeyError(hex(a))
    for a, o, nw in B.patches:
        assert at(a, len(nw) // 2) == bytes.fromhex(nw), f'built file lacks look patch at {a:#x}'
    for l in F.SLOTS:
        assert at(l, 0x400) == (B.slots[l] + bytes(0x400))[:0x400], f'built look slot {l:#x} differs from the harness'
    P, SEG, _ = C.patches(with_looks=True)
    B.extra_ex = [(a, a + len(nw) // 2) for a, _, nw in P] + [(a, a + len(d)) for a, d in SEG.items()] + \
                 [(0x1807f400, 0x1807f800), (0x180aac00, 0x180ad000)]
    B.segs = segs; B.prepatched = True          # the file already contains the look patches
    return B
def ram_diff(r0, r1, ex):
    d = []
    for i in range(0, len(r0), 0x1000):
        if r0[i:i + 0x1000] == r1[i:i + 0x1000]: continue
        for j in range(i, i + 0x1000):
            if r0[j] != r1[j]:
                a = G.RAM_LO + j
                if not any(lo <= a < hi for lo, hi in ex): d.append(a)
    return d

FAILS, N, LOG = [0], [0], []
MUTE = [False]
def emit(line):
    LOG.append(line)
    if not MUTE[0]: print(line, flush=True)
def check(ok, msg, quiet=False):
    N[0] += 1
    if not ok: FAILS[0] += 1; emit('FAIL ' + msg)
    elif not quiet: emit('ok   ' + msg)

def expect_lut(k, idx, rec_curves):
    q = rec_curves[k - 1]
    return bytes(F.interp(q, b) for b in TABLES[idx])

def curves():
    out = []
    for n, m, c in LK.build(): out.append(F.fit(m)[0])
    return out

def suite(B, tag='', quick=False):
    """Returns number of failures for this build."""
    f0 = FAILS[0]
    CUR = [F.fit(m)[0] for _, m, _ in B.sel]; LOOKC = [c for _, _, c in B.sel]; NL = len(B.sel)
    L = lambda i: (i - 1) % NL + 1                       # map the 16-look test plan onto a smaller build
    pool = cf.ThreadPoolExecutor(8)
    # ---- [off] Off == stock: whole RAM + IO, 1 and 2 develops, both cache states
    cases = []
    imgs = [(i, (3,) * 6) for i in range(7)] + [(4, (1, 5, 2, 3, 3, 3)), (5, (3, 3, 3, 5, 1, 4))]
    for (img, lv), mono, lk, cff, steps in itertools.product(imgs if not quick else imgs[:3], (0, 1, 2) if not quick else (0,),
                                                             (0, NL + 1, 248) if not quick else (0, 248),
                                                             (False, True), (('dev',), ('dev', 'dev'))):
        if lk and img != 1: continue                      # a junk code replaces img: one row is enough
        cases.append(dict(img=img, levels=lv, mono=mono, look=lk, cache_ff=cff, steps=steps))
    def off_case(c):
        r0, p0 = run(None, **c); r1, p1 = run(B, **c)
        d = ram_diff(r0, r1, excluded(B))
        return c, d, all(p0[p] == p1[p] for p in p0)
    bad = 0
    for c, d, io_ok in pool.map(off_case, cases):
        ok = not d and io_ok
        bad += not ok
        check(ok, f'[off]{tag} {c} RAM diff {[hex(a) for a in d[:4]]} IO equal {io_ok}', quiet=True)
    emit(f'[off]{tag} {len(cases)} cases (whole RAM + {len(D.DEV_IO)} IO pages vs stock): {len(cases) - bad} equal')
    # ---- [look] each look, Normal and Hard (different table), cache boot and 0xFF
    def look_case(a):
        k, img, cff = a
        r0, p0 = run(None, img=img, look=k, cache_ff=cff); r1, p1 = run(B, img=img, look=k, cache_ff=cff)   # stock: unknown code = NORMAL
        idx = table_index(lut(p0))
        el = expect_lut(k, idx, CUR)
        w0 = col(p0)[:4]
        ec = w0 + LOOKC[k - 1][4:]
        exact = bytes(B.sel[k - 1][1][b] for b in TABLES[idx])
        dmax = max(abs(x - y) for x, y in zip(lut(p1), exact))
        others = all(p0[p] == p1[p] for p in p0 if p != 0xF0340000) and \
            all(p0[0xF0340000][i] == p1[0xF0340000][i] for i in range(G.IO_SZ) if not (LUT_HW <= i < LUT_HW + 0x1000 or COL_HW <= i < COL_HW + 52))
        d = ram_diff(r0, r1, excluded(B) + [STACK_WIN])
        return a, idx, lut(p1) == el, col(p1) == ec, dmax, others, d
    ks = range(1, NL + 1) if not quick else sorted({L(1), L(6), L(12)})
    for a, idx, lok, cok, dmax, others, d in pool.map(look_case, [(k, 1, cff) for k in ks for cff in (False, True)]):
        check(lok and cok and dmax <= 1 and others and not d,
              f'[look]{tag} look {a[0]:2} img {a[1]} cacheFF {a[2]}: table {idx}, LUT exact {lok}, colour exact {cok}, '
              f'max|LUT-exact map| {dmax}, other regs == stock {others}, RAM outside own space {[hex(x) for x in d[:4]]}', quiet=quick)
    # ---- [switch] look-only changes reach the hardware; look -> Off restores stock; mono wins
    r0, p0 = run(None)
    idx = table_index(lut(p0)); w0 = col(p0)[:4]
    a, b2, c3, d4, e5, f6, g7, h9, k11 = (L(x) for x in (3, 9, 5, 7, 2, 4, 6, 9, 11))
    if b2 == a: b2 = a % NL + 1                          # a look change must change the look
    seqs = [
        (f'look {a} -> {b2} (only settings+40 changes)', dict(look=a, steps=('dev', ('look', b2), 'dev')), ('look', b2)),
        (f'look {h9} -> Off', dict(look=h9, steps=('dev', ('look', 0), 'dev')), ('stock',)),
        (f'Off -> {c3} -> Off', dict(look=0, steps=('dev', ('look', c3), 'dev', ('look', 0), 'dev')), ('stock',)),
        (f'look {d4} -> 200 (invalid = Off)', dict(look=d4, steps=('dev', ('look', 200), 'dev')), ('stock',)),
        (f'look {e5} -> B&W', dict(look=e5, steps=('dev', ('img', 3), ('mono', 1), 'dev')), ('mono', dict(img=3, mono=1))),
        (f'look {e5} -> SEPIA', dict(look=e5, steps=('dev', ('img', 6), ('mono', 2), 'dev')), ('mono', dict(img=6, mono=2))),
        (f'look {f6} -> B&W -> look {f6}', dict(look=f6, steps=('dev', ('img', 3), ('mono', 1), 'dev', ('look', f6), ('mono', 0), 'dev')), ('look', f6)),
        (f'look {k11} -> Hard', dict(look=k11, steps=('dev', ('img', 0), 'dev')), ('mono', dict(img=0))),
        (f'Hard -> look {k11}', dict(img=0, steps=('dev', ('look', k11), 'dev')), ('look', k11)),
        (f'Setting 1 (levels 1..) -> look {k11}', dict(img=4, levels=(1, 5, 2, 3, 3, 3), steps=('dev', ('look', k11), 'dev')), ('look', k11)),
    ]
    for name, kw, want in seqs:
        r1, p1 = run(B, **kw)
        if want[0] == 'look':
            ok = lut(p1) == expect_lut(want[1], idx, CUR) and col(p1) == w0 + LOOKC[want[1] - 1][4:]
        elif want[0] == 'lookimg':
            rs, ps = run(None, img=want[2]); i2 = table_index(lut(ps))
            ok = lut(p1) == expect_lut(want[1], i2, CUR) and col(p1) == col(ps)[:4] + LOOKC[want[1] - 1][4:]
        else:
            ref = p0 if want[0] == 'stock' else run(None, **want[1])[1]
            ok = all(ref[p] == p1[p] for p in ref)
        check(ok, f'[switch]{tag} {name}: hardware == {want[0]} {want[1] if len(want) > 1 else ""}')
    # ---- [scene] the style getter answers NORMAL in scene modes 1..6: a look code must not reach the hardware there
    for sc in (1, 2, 3, 4, 5, 6) if not quick else (1,):
        ex = {0x183b07bc: b'\x01'}
        rs, ps = run(None, look=a, scene=sc, extra=ex); r1, p1 = run(B, look=a, scene=sc, extra=ex)
        check(all(ps[p] == p1[p] for p in ps), f'[scene]{tag} look {a} with scene {sc}: hardware == stock')
    # ---- [skip] second develop: poison the LUT/colour regs in between; skipped writers leave the poison
    for name, kw, b in (('stock', dict(), None), ('CFW Off', dict(), B), (f'CFW look {g7}', dict(look=g7), B)):
        r1, p1 = run(b, steps=('dev', 'poison', 'dev'), **kw)
        poisoned = lut(p1) == struct.pack('>I', POISON) * 1024 and col(p1) == struct.pack('>I', POISON) * 13
        check(poisoned, f'[skip]{tag} {name}: 2nd develop skipped tone + colour flush (poison kept) {poisoned}')
    x, y = L(6), L(10) if L(10) != L(6) else L(11)
    r1, p1 = run(B, look=x, steps=('dev', 'poison', ('look', y), 'dev'))
    check(lut(p1) == expect_lut(y, idx, CUR) and col(p1) == w0 + LOOKC[y - 1][4:], f'[skip]{tag} look {x} -> {y} after poison: flushed')
    r2, p2 = run(B, look=x, steps=('dev',)); r3, p3 = run(B, look=x, steps=('dev', 'dev'))
    check(all(p2[p] == p3[p] for p in p2), f'[skip]{tag} look {x}: 2 develops == 1 develop (all IO)')
    # ---- [ram] stock tables / mono buffer / stock colour buffer intact after look use
    x13 = L(13); y1 = L(1) if L(1) != x13 else x13 % NL + 1
    kw = dict(look=x13, steps=('dev', ('look', y1), 'dev', ('look', 0), 'dev'))
    rr, pr = run(None, **kw); r1, p1 = run(B, **kw)
    t_ok = all(bytes(r1[F.PINS['TONE_TABLES'][0] - G.RAM_LO + 0x1000 * k:][:0x1000]) == TABLES[k] for k in range(6))
    d = ram_diff(rr, r1, excluded(B) + [STACK_WIN])
    io_ok = all(pr[p] == p1[p] for p in pr)
    check(t_ok and not d and io_ok, f'[ram]{tag} look {x13} -> {y1} -> Off: stock tables intact {t_ok}; RAM vs stock (same steps) outside own space {[hex(x) for x in d[:6]]}; final IO == stock {io_ok}')
    # ---- [str] LOOK STRENGTH is gone: whatever an older build left at settings+0x802, a look is full strength
    sx = L(4); _, pf = run(B, look=sx)
    for g in (1, 2, 3, 9):
        _, p1 = run(B, look=sx, strength=g)
        check(all(p1[p] == pf[p] for p in pf), f'[str]{tag} look {sx}: leftover strength byte {g} == full strength', quiet=quick)
    pool.shutdown()
    return FAILS[0] - f0

def main():
    names = [n for n, _, _ in LK.L.LOOKS] if '--all16' in sys.argv else list(F.TRIAL)
    emit(f'build: ' + (f'TRIAL looks {names}' if names else 'all looks (16 shared, no Ricoh-style)'))
    # [code] decode check
    B = Build(names=names)
    if '--built' in sys.argv:
        B = use_built(B, sys.argv[sys.argv.index('--built') + 1]); emit(f'running on BUILT file {sys.argv[sys.argv.index("--built") + 1]}')
    c = B.slots[0x180ab400][F.HDR:]; n = B.labels['recptr'] + 44 - F.CODE
    dis = A.disasm(c[:n], F.CODE)
    bad = [l for l in dis if '(bad)' in l or '.word' in l or '.long' in l]
    check(not bad and any(' sub\t' in l or 'sub r7,r3' in l for l in dis), f'[code] {len(dis)} words decode with m32r-objdump, sub r7,r3 present, no (bad): {bad[:2]}')
    c2 = F.code2()[0]; o2 = F.CODE2 - 0x180ac000
    dis2 = A.disasm(B.slots[0x180ac000][o2:o2 + len(c2)], F.CODE2)
    bad2 = [l for l in dis2 if '(bad)' in l or '.word' in l or '.long' in l]
    check(B.slots[0x180ac000][o2:o2 + len(c2)] == c2 and not bad2 and any('cmpu' in l for l in dis2),
          f'[code] colour-blend routine at {F.CODE2:#x}: {len(dis2)} words decode, cmpu present, no (bad): {bad2[:2]}')
    check(not any(B.slots[0x180ac000][F.HDR + 0x150:o2]), '[code] gap between run-time data and the blend routine is zero')
    for a, o, nw in B.patches:
        check(bytes.fromhex(o) == FLAT[a - BASE:a - BASE + 8], f'[code] stock bytes at {a:#x} == {o}')
    hdr_ok = all(B.slots[s][:16] == dict(G.fw_segments())[s] for s in F.SLOTS)
    check(hdr_ok, '[code] each slot keeps its 16 stock bytes')
    # [fit]
    worst = 0
    for nm, m, _ in B.sel:
        q, e = F.fit(m); worst = max(worst, e)
        assert max(q) <= 300 and max(F.interp(q, v) for v in range(256)) <= 255
    qi, ei = F.fit(bytes(range(256)))
    check(worst <= 1 and ei == 0, f'[fit] 33-point curves: max |interp - exact map| = {worst} over {len(B.sel)} looks x 256; identity exact {ei == 0}')
    # [code8] stock firmware: every look code and junk codes develop exactly like NORMAL
    rn, pn = run(None, img=1)
    for c in list(range(7, 26)) + [127, 255]:
        r1, p1 = run(None, img=c); d = [a for a in ram_diff(rn, r1, []) if a != SET + 40]
        check(all(pn[p] == p1[p] for p in pn) and all(r1[a - G.RAM_LO] == c for a in d), f'[code8] stock develop with IMG SET code {c}: hardware == NORMAL, RAM differs only in copies of the code byte {[hex(x) for x in d[:4]]}', quiet=True)
    # [ident] identity looks == stock flush
    BI = Build(identity=True, names=names)
    for k in sorted({1, len(B.sel)}):
        for img in (1,):
            r0, p0 = run(None, img=img, look=k); r1, p1 = run(BI, img=img, look=k)   # same settings both sides
            d = ram_diff(r0, r1, excluded(BI) + [STACK_WIN])
            check(all(p0[p] == p1[p] for p in p0) and not d, f'[ident] identity look {k} img {img}: all IO == stock, RAM outside own space/stack {[hex(x) for x in d[:4]]}')
    suite(B)
    # [mut] mutations must be caught
    emit('--- mutations (each must produce failures) ---')
    for name, kw in (('tone cache address +1 (0x182dbc65)', dict(cache=0x182dbc65)), ('look codes start at 9 instead of 8', dict(style_base=9)),
                     ('strength byte read again (+0x802)', dict(str_off=0x802))):
        f_before, n_before, log_before = FAILS[0], N[0], len(LOG)
        MUTE[0] = True
        k = suite(Build(names=names, **kw), tag=' MUT', quick=True)
        MUTE[0] = False
        del LOG[log_before:]; FAILS[0], N[0] = f_before, n_before
        N[0] += 1
        if k == 0: FAILS[0] += 1; emit(f'FAIL [mut] {name}: NOT caught')
        else: emit(f'ok   [mut] {name}: caught ({k} failing checks)')
    emit(f'TOTAL {N[0]} checks, {FAILS[0]} FAIL' + ('  ALL PASS' if not FAILS[0] else ''))
    sys.exit(1 if FAILS[0] else 0)

if __name__ == '__main__':
    main()

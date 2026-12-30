#!/usr/bin/env python3
"""GX100 CFW v3 regression suite on the BUILT SLAUNCH3 (camera-loaded sections only). Run from m32r-cam/work:
    python3 -I ../tools/cfw_tests/gx100_test_cfw.py [../gx100/cfw/build/SLAUNCH3]

1 container  the firmware's own checksum routine 0x1803490c over the built body == stored; header name/type == stock.
2 setup      SETUP is stock: no patch inside its list or its init / apply code; init + apply give the same RAM as stock.
3 init       every shooting tab x every IMG SET code (stock, looks, junk) x FOCUS code x distance: cur of the stock rows ==
             stock except the remapped ones; new rows' cur; no other RAM byte differs.
4 commit     init -> commit with nothing touched leaves every setting as stock does (looks and distance survive);
             a changed new row in one list is stored and copied to the other four; junk cur ignored and repaired.
5 quick      quick popups: opening position, live update at every entry (IMG SET, FOCUS with / without MF, AF/MF),
             an update is posted for every move incl. distance-only ones, commit, out-of-range cursor.
6 snap       the three readers of the snap word and the lens position, every distance, real adjust dump; other modes.
7 defaults   the stock default routine also zeroes the three new settings; everything else as stock.
8 minshut    Tv copy + zoom: AUTO == stock, 1..4 -> 79/95/111/127 at every zoom.
"""
import glob
import os, sys, random
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gx100_shoot import *
import ricoh_file as K
check = Checks()
RAW, STOCK = K.load(PATH), K.load(G.FW)
SLOTSPAN = (0x180aac00, 0x180ad000)
EX = [(a, a + len(nw) // 2) for a, _, nw in P] + [SLOTSPAN, (0x187B0000, 0x187F1000)] + \
     [(TABS[t][2], TABS[t][2] + 12 * TABS[t][3]) for t in MOVED]
import gx100_shoot as H
def ramdiff(a, b, extra=()): return H.ramdiff(a, b, EX + list(extra))
def eff(d): return d if 1 <= d <= 5 else 4

IMGS = list(range(0, 20)) + [128, 255]
IMGPOS = {c: p for p, c in enumerate(C.IMG_CODES) if p}
def want_focus(tab, foc, dist, stock):
    if tab == 3: return {0: 1, 6: 2, 2: eff(dist) + 2}.get(foc, 8)
    return {0: 1, 6: 2, 1: 3, 2: eff(dist) + 3}.get(foc, 9)

# ---- 1
if part(1):
    body = bytes(RAW[0x200:]); BUF = 0x18400000
    ram, _ = G.call(0, seq=[(0x1803490c, {4: BUF, 5: 0, 6: len(body)})], pokes={BUF: body}, timeout=120, segs=SS)
    fs = G.rd(ram, G.SEQ_RESULTS, '>I')
    check(fs == K.stored_sum(RAW), f'firmware checksum {fs:#x} != stored {K.stored_sum(RAW):#x}')
    check(RAW[:0x20] == STOCK[:0x20] and len(RAW) == len(STOCK), 'header name/type or length changed')
    print(f'1 container: firmware checksum {fs:#x} {"MATCH" if fs == K.stored_sum(RAW) else "MISMATCH"}')

# ---- 2
if part(2):
    bad = [hex(a) for a, _, _ in P if 0x181c8c50 <= a < 0x181c9f60 or 0x18109cc4 <= a < 0x18109e08 or a in (0x18109e38, 0x18109e46)]
    check(not bad, f'patches inside SETUP: {bad}')
    INIT_STOP = [(0x181c924c, 'd5c01810', A.asm('bra 0x181c9290', 0x181c924c)[0].hex())]     # emulation only: 3 UI calls after init
    for seed in range(4):
        rnd = random.Random(seed); st = bytearray(G.SETTINGS_SZ)
        for i in range(470): st[i] = rnd.randrange(4)
        st[0x800:0x804] = bytes([3, 7, 2, 5]); r = []
        for segs in (SS, CS):
            ram, _ = G.call(0, seq=[(0x181c8c50, {4: 2}), (0x181c9838, {})], settings=st, os_stub=True, segs=segs, allow_print=True, code=INIT_STOP)
            r.append(ram)
        check(not ramdiff(*r), f'SETUP seed {seed}: RAM differs {ramdiff(*r)[:6]}')
    print('2 setup: list, init and apply untouched; same RAM as stock')

# ---- 3
if part(3):
    G.IO_PAGES = list(COMMIT_IO)
    def init_case(a):
        tab, img, foc, dist, ms, sg = a
        st = settings(tab, img=img, focus=foc, dist=dist, ms=ms, sg=sg)
        rs, _, _ = drive(0, tab, [], st, commit=False); rc, _, _ = drive(1, tab, [], st, commit=False)
        fr = TABS[tab][7]; ex = [(TABS[tab][2] + 12 * fr - 12, TABS[tab][2] + 12 * fr)] if fr and tab not in MOVED else []
        n = TABS[tab][3]
        return a, [cur(rs, 0, tab, r) for r in range(1, n + 1)], [cur(rc, 1, tab, r) for r in range(1, n + 1)], \
            {t: cur(rc, 1, t, msrow(t)) for t in MOVED}, ramdiff(rs, rc, ex)
    jobs = []
    for tab in TABS:
        for img in (IMGS if TABS[tab][8] else [1]): jobs.append((tab, img, 0, 0, img % 7, img % 6))
        for foc in ((0, 6, 1, 2, 3) if tab != 3 else (0, 6, 2, 3)):
            for dist in (range(0, 8) if foc == 2 else (0, 3)): jobs.append((tab, 1, foc, dist, 0, 0))
    for (tab, img, foc, dist, ms, sg), rs, rc, nw, d in pmap(init_case, jobs):
        n = TABS[tab][3]; fr, ir = TABS[tab][7:]; tag = f'init tab {tab} img {img} focus {foc} dist {dist}'
        for row in range(1, n + 1):
            s, c = rs[row - 1], rc[row - 1]
            if row == ir: check(c == IMGPOS.get(img, 1) and (img > 6 or c == s), f'{tag}: IMG SET row {c}, stock {s}')
            elif row == fr: check(c == want_focus(tab, foc, dist, s), f'{tag}: FOCUS row {c}, stock {s}')
            else: check(c == s, f'{tag}: row {row} cur {c} stock {s}')
        if tab in MOVED:
            for t in MOVED:
                got = nw[t]
                check(got == (ms + 1 if ms < 5 else 1), f'{tag}: new row of list {t} = {got}')
        check(not d, f'{tag}: RAM differs {d[:6]}')
    print(f'3 init: {len(jobs)} cases over tabs {list(TABS)}')

# ---- 4
if part(4):
    G.IO_PAGES = list(COMMIT_IO)
    def commit_case(a):
        tab, img, foc, dist, ms, sg, edits = a
        st = settings(tab, img=img, focus=foc, dist=dist, ms=ms, sg=sg)
        rs, _, _ = drive(0, tab, [], st)
        tail = []
        if edits:                                    # change cur bytes between init and commit
            tail = [(HL['pokeb'], {4: lst(1, tab) + 12 * (msrow(tab) - 1 + k) + 9, 5: v}) for k, v in edits] + [(TABS[tab][1], {4: 0})]
        rc, _, _ = drive(1, tab, [], st, commit=not edits, tail=tail)
        return a, sett(rs), sett(rc), {t: cur(rc, 1, t, msrow(t)) - 1 for t in MOVED}
    jobs = []
    for tab in TABS:
        for img in ([0, 1, 2, 3, 4, 5, 6] + list(range(8, 18)) if TABS[tab][8] else [1]):
            jobs.append((tab, img, 0, img % 6, img % 5, img % 4, ()))
        for foc in ((0, 6, 1, 2, 3) if tab != 3 else (0, 6, 2, 3)):
            for dist in (range(0, 6) if foc == 2 else (0, 3)): jobs.append((tab, 1, foc, dist, 2, 1, ()))
        if tab in MOVED:
            for ms in range(5):
                for k in range(1, 6): jobs.append((tab, 9, 2, 3, ms, 2, ((0, k),)))
            jobs += [(tab, 9, 2, 3, 2, 1, ((0, v),)) for v in (0, 6, 99, 255)]
    for (tab, img, foc, dist, ms, sg, edits), rs, rc, nw in pmap(commit_case, jobs):
        a, b = bytearray(rs), bytearray(rc); tag = f'commit tab {tab} img {img} focus {foc} dist {dist} ms {ms} sg {sg} edits {edits}'
        if TABS[tab][8]: check(b[40] == img, f'{tag}: IMG SET code became {b[40]}'); a[40] = b[40] = 0
        if foc == 2 and TABS[tab][7]: check(b[C.SET_DIST] == eff(dist), f'{tag}: distance became {b[C.SET_DIST]}')
        else: check(b[C.SET_DIST] == dist, f'{tag}: distance changed to {b[C.SET_DIST]}')
        w_ms = dict(edits).get(0, 0)
        want = w_ms - 1 if 1 <= w_ms <= 5 else ms
        check((b[0x802], b[C.SET_MINSHUT]) == (sg, want), f'{tag}: +0x802, min shutter {(b[0x802], b[C.SET_MINSHUT])} want {(sg, want)}')
        if tab in MOVED:
            for t in MOVED:
                got = nw[t]; check(got == want, f'{tag}: list {t} shows {got}')
        a[0x800:0x804] = b[0x800:0x804] = bytes(4)
        d = [hex(i) for i in range(len(a)) if a[i] != b[i]]; check(not d, f'{tag}: other settings differ {d[:6]}')
    # commit(2) must do nothing; a commit before any init must not touch the new settings
    for tab in MOVED:
        st = settings(tab, ms=3, sg=2, dist=1); G.IO_PAGES = list(COMMIT_IO)
        for r4 in (0, 2):
            r, _ = G.call(0, seq=[(ROWIDX, {}), (TABS[tab][1], {4: r4})], settings=st, pokes={MODE: bytes([TABS[tab][4]]), SUB: bytes([TABS[tab][6]])},
                          os_stub=True, segs=CS, allow_print=True)
            check(sett(r)[0x800:0x803] == st[0x800:0x803], f'commit({r4}) before init on tab {tab}: {sett(r)[0x800:0x804].hex()}')
    print(f'4 commit: {len(jobs)} cases')

# ---- 5
if part(5):
    G.IO_PAGES = []; cnt = 0
    F5, F4, IM = C.FOCUS5, C.FOCUS4, C.IMG_CODES
    def qcheck(kind, pk, table, mode, scene, mv, foc0=0, dist0=0):
        global cnt
        st = settings(0, focus=foc0, dist=dist0); st[121] = scene
        outs, posts, r = quick(1, kind, mv, st, pk, mode); prev, dprev, np = foc0, eff(dist0), 0
        for i, p in enumerate(mv):
            tag = f'quick kind {pk} moves {mv[:i + 1]} from focus {foc0}/{dist0}'; o = outs[i]; v = table[p]; cnt += 1
            if kind == 8: check(o[40] == v, f'{tag}: code {o[40]} want {v}'); np += 1
            else:
                code, dd = v & 15, v >> 4
                check(o[83] == code and (not dd or o[C.SET_DIST] == dd), f'{tag}: focus {o[83]} dist {o[C.SET_DIST]} want {code}/{dd}')
                changed = code != prev or (code == 2 and dd != dprev); np += changed
                prev = code; dprev = dd or dprev
            check(posts[i] == np, f'{tag}: {posts[i]} updates posted, want {np}')
        s = sett(r); v = table[mv[-1]]
        if kind == 8: check(s[40] == v, f'quick commit img {s[40]}')
        elif mode != 1: check((s[83], s[C.SET_DIST] if v >> 4 else 0) == (v & 15, v >> 4), f'quick commit focus {s[83]}/{s[C.SET_DIST]}')
    qcheck(8, 5, IM, 0, 0, list(range(1, 18)) + [17, 1, 17, 8, 7, 9])
    up = list(range(1, 10))
    qcheck(7, 6, F5, 0, 0, up + up[::-1]); qcheck(7, 15, F4, 1, 1, list(range(1, 9)) + list(range(8, 0, -1)))
    for a in range(4, 9):
        for b in range(4, 9): qcheck(7, 6, F5, 0, 0, [a, b], 2, a - 3)
        qcheck(7, 6, F5, 0, 0, [a], 2, 0); qcheck(7, 6, F5, 0, 0, [a, 3, a, 9, a, 1], 0, 0)
    for mv in ([1, 2], [2, 1], [1, 1]): qcheck(7, 16, [0, 0, 1], 1, 10, mv)
    # opening position (the function that fills the popup struct; push + redraw calls return at once)
    NOP = [(0x180b9db4, seg_at(SS, 0x180b9db4, 4).hex(), '1fce7000'), (0x180b9ef0, seg_at(SS, 0x180b9ef0, 4).hex(), '1fce7000')]
    def qopen(cfw, fn, st, mode=0):
        r, _ = G.call(fn, settings=st, pokes={MODE: bytes([mode])}, code=NOP, os_stub=True, segs=CS if cfw else SS, allow_print=True)
        return rd(r, 0x18109f10, 16)
    for img in IMGS:
        a, b = (qopen(x, 0x181ab034, settings(0, img=img)) for x in (0, 1))
        check(b[8] == b[9] == IMGPOS.get(img, 1) and b[0] == 5 and (img > 6 or a == b), f'quick IMG SET opens on {b[9]} for code {img}'); cnt += 1
    for mode, sc, tab in ((0, 0, 0), (1, 1, 3)):
        for foc in (0, 6, 1, 2, 3):
            if tab == 3 and foc == 1: continue
            for dist in range(0, 8):
                st = settings(0, focus=foc, dist=dist); st[121] = sc; b = qopen(1, 0x181aac38, st, mode); a = qopen(0, 0x181aac38, st, mode)
                check(b[8] == b[9] == want_focus(tab, foc, dist, 0) and a[0] == b[0] == (6 if tab == 0 else 15), f'quick FOCUS opens on {b[9]} for {foc}/{dist} (kind {b[0]})'); cnt += 1
    # junk cursor at commit -> entry 1, like stock
    for kind, pk, tb, bad in ((7, 6, F5, (0, 10, 200)), (8, 5, IM, (0, 18, 255))):
        for p in bad:
            pop = bytearray(seg_at(SS, 0x18109f10, 16)); pop[0], pop[9] = pk, p
            r, _ = G.call(QCOMMIT[kind], settings=settings(0, img=9, focus=2, dist=3), pokes={0x18109f10: bytes(pop)}, code=NOP, os_stub=True, segs=CS, allow_print=True)
            check(sett(r)[40 if kind == 8 else 83] == tb[1], f'quick commit with cursor {p}: {sett(r)[40]}, {sett(r)[83]}'); cnt += 1
    print(f'5 quick: {cnt} positions / openings')

# ---- 6
if part(6):
    G.IO_PAGES = []
    # your camera's own adjust dump if you made one (never in the repo), else Ricoh's defaults + SLAUNCH7 values
    dumps = sorted(glob.glob('../gx100/recovery/adj_dump_*/ADJROM.DAT'))
    if dumps:
        dump = open(dumps[-1], 'rb').read(); adj = bytearray(G.ADJ_SZ); adj[:len(dump)] = dump
    else: adj = G.default_adj()
    W892 = struct.unpack_from('>H', adj, 0x892)[0]; WORDS = {1: 1024, 2: 683, 3: 512, 4: W892, 5: 205}
    lens = {}
    RCODE, RL = A.asm('''
    r1st:
        li32 r1,#0x187C0900
        st r4,@r1
        jmp lr
    r2nd:
        li32 r1,#0x187C0904
        st r4,@r1
        jmp lr
    ''', HELP + 0x200)
    REC = [(a, seg_at(SS, a, 4).hex(), A.asm(f'bra {RL[t]:#x}', a)[0].hex()) for a, t in ((0x18085668, 'r1st'), (0x180855e4, 'r2nd'))] + \
          [(a, seg_at(SS, a, 4).hex(), '1fce7000') for a in (0x180855b8, 0x18081ad8)]
    def word(segs, fn, dist, mode, scene=0, a=adj, seq=None):
        st = settings(0, focus=2, dist=dist)
        r, _ = G.call(0, seq=seq or [(fn, {})], adj=bytearray(a), settings=st, segs=segs, os_stub=True, allow_print=True, pokes={0x1843fd70: bytes([mode]), 0x1843fd89: bytes([scene])})
        return G.rd(r, G.SEQ_RESULTS, '>i')
    for dist in list(range(0, 8)) + [255]:
        w = WORDS[eff(dist)]
        got = word(CS, 0x1822660c, dist, 2); check(got == w, f'snap word getter, distance {dist}: {got} want {w}')
        ref = word(SS, 0, 0, 2, seq=[(0x180801bc, {4: w})])                                       # stock distance -> lens position
        got = word(CS, 0x18083960, dist, 2); check(got == ref, f'capture lens target, distance {dist}: {got} want {ref}'); lens[eff(dist)] = got
        # 0x18081ed4 (apply on mode start): record what it hands to the focus driver; the driver itself is not run
        r = []
        for segs, ds in ((SS, None), (CS, dist)):
            a2 = bytearray(adj)
            if ds is None: struct.pack_into('>H', a2, 0x892, w)                                # stock carrying that word itself
            x, _ = G.call(0x18081ed4, adj=a2, settings=settings(0, focus=2, dist=ds or 0), segs=segs, os_stub=True, allow_print=True,
                          pokes={0x1843fd70: b'\x02', HELP + 0x200: RCODE}, code=REC)
            r.append((G.rd(x, 0x187C0900, '>i'), G.rd(x, 0x187C0904, '>i')))
        check(r[0] == r[1] == (w, ref), f'apply 0x18081ed4 distance {dist}: CFW {r[1]} stock {r[0]} want {(w, ref)}')
    for mode in (0, 1, 3, 4, 6):
        for sc in (0, 3, 4):
            for fn in (0x1822660c, 0x18083960):
                a, b = word(SS, fn, 1, mode, sc), word(CS, fn, 1, mode, sc); check(a == b, f'{fn:#x} mode {mode} scene {sc}: {b} stock {a}')
    check(len(set(lens.values())) == 5 or lens[1] != lens[5], f'lens positions {lens}')
    print(f'6 snap: words {WORDS}, lens targets {lens}; other focus modes == stock')

# ---- 7
if part(7):
    # the whole routine 0x1817fff0 ends in flash / OS work that cannot run here: enter it at its IMG SET block 0x181802b4
    # with the same stack frame, and let its last four calls return at once (same for stock and CFW)
    TR = A.asm('addi sp,#-8\npush r8\npush lr\nbra 0x181802b4', HELP + 0x300)[0]
    STOPS = [(a, seg_at(SS, a, 4).hex(), '1fce7000') for a in (0x181c8a38, 0x18179c98, 0x1817db90, 0x1817f2a0)]
    def dflt(segs):
        st = settings(0, img=9, focus=2, ms=3, sg=2, dist=1); st[0x801] = 5
        G.IO_PAGES = list(COMMIT_IO)
        r, _ = G.call(HELP + 0x300, settings=st, segs=segs, os_stub=True, allow_print=True, code=STOPS, pokes={HELP + 0x300: TR}, timeout=20); return r
    a, b = dflt(SS), dflt(CS); sa, sb = bytearray(sett(a)), sett(b); sa[0x800] = sa[0x803] = 0
    check(bytes(sa) == sb and sb[40] == 1 and sb[0x801] == 5, f'defaults: {[hex(i) for i in range(4096) if sa[i] != sb[i]][:8]}')
    d = ramdiff(a, b, [(SET + 0x800, SET + 0x804)]); check(not d, f'defaults: other RAM {d[:6]}')
    print('7 defaults: min shutter, distance reset with IMG SET; rest as stock')

# ---- 8
if part(8):
    G.IO_PAGES = []
    def lotv(a):
        cfw, s, z, flag = a; st = bytearray(G.SETTINGS_SZ); st[0x800] = s
        r, _ = G.call(0, os_stub=True, settings=st, segs=CS if cfw else SS, pokes={0x1845642a: bytes([z]), 0x18456428: bytes([flag, 0])}, seq=[(0x18245f8c, {}), (0x18245bac, {4: 0})])
        return r
    for flag in (0, 1):
        for z in (0, 8, 16, 18):
            r = pmap(lotv, [(c, s, z, flag) for s in (0, 5, 255) for c in (0, 1)] + [(1, s, z, flag) for s in (1, 2, 3, 4)])
            for i in range(3): check(not ramdiff(r[2 * i], r[2 * i + 1]), f'minshut AUTO case {i} z={z} f={flag}: RAM differs')
            for tv, x in zip(C.TV, r[6:]):
                got = (G.rd(x, G.ADJ + 128, 'B'), G.rd(x, G.ADJ + 129, 'B'), G.rd(x, 0x18455e76, '>h')); check(got == (tv,) * 3, f'minshut z={z} f={flag}: {got}')
    print('8 minshut: AUTO == stock, 1..4 exact, both copy paths, 4 zooms')
check.done()

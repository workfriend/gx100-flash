#!/usr/bin/env python3
"""GX100 CFW end-to-end menu flow on the BUILT SLAUNCH3 (run from m32r-cam/work):
    python3 -I ../tools/cfw_tests/gx100_test_menu_flow.py [../gx100/cfw/build/SLAUNCH3]

Each scenario is ONE simulator run of the real firmware code, in camera order:
  SETUP init 0x181c8c50 (settings -> row values)  ->  key presses through the real menu key engine 0x180bf704
  (Down 30 / Up 29 / Right 15 opens the popup / OK 50 confirms / 16 cancels)  ->  SETUP apply 0x181c9838
  (row values -> settings)  ->  output: Tv copy 0x18245f8c + zoom 0x18245bac (Min. Shutter) or the still-develop
  setup 0x181ec518 (Film Look / Look Strength: tone LUT + colour registers).
The menu state is snapshotted after every key press (helper code in emulator-only RAM at 0x187C0000).

1 walk      Down / Up through all rows: row + page after every press; CFW == stock on rows 1..27;
            rows 28..30 on page 6; wrap after row 30 like stock after 27.
2 pages     page strip (mode 1) Up/Down x8: CFW == stock (both have 6 pages).
3 select    every (start value, target option) on MIN. SHUTTER, FILM LOOK and LOOK STRENGTH, with extra presses past both ends:
            popup opens on the saved value, cursor clamps, OK writes the row, apply writes settings = option-1,
            nothing else in settings changes, and the output equals the direct-settings output.
4 cancel    open, move, cancel: row value and settings unchanged.
5 stock     rows 1..27 (popup rows): open, Down, OK, apply -> whole settings block CFW == stock.
6 tabs      cursor left on row 28..30 (CFW) vs row 27 (stock), then tab keys 12/13 + Up/Down: same mode/page and
            same clamp/wrap as stock (the outer handler that may also reset the row is not run here).
EMULATION-ONLY harness patches: INIT_STOP (skip 3 UI calls after init, same as gx100_test_cfw.py) and, for the
develop runs, gx100_dev_emu.STOP_AFTER_PARAMS. Both are applied to stock and CFW alike.
"""
import sys, os, struct
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import gx100_emu as G, gx100_cfw as C, gx100_dev_emu as D, m32asm as A, ricoh_file as K

PATH = sys.argv[1] if len(sys.argv) > 1 else '../gx100/cfw/build/SLAUNCH3'
CS = G.camera_segments(PATH); SS = G.camera_segments(G.FW)       # only what the camera loads
STATE, ENGINE, INIT, APPLY = 0x18109e08, 0x180bf704, 0x181c8c50, 0x181c9838
DOWN, UP, OPEN, OK, CANCEL = 30, 29, 15, 50, 16
HELP, SNAP, PRE = 0x187C0000, 0x187B0000, 0x187CF000
HCODE, HL = A.asm('''
copy:
    ldub r7,@r4
    stb r7,@r5
    addi r4,#1
    addi r5,#1
    addi r6,#-1
    bnez r6,copy
    jmp lr
''', HELP)
INIT_STOP = [(0x181c924c, 'd5c01810', A.asm('bra 0x181c9290', 0x181c924c)[0].hex())]
SET = G.SETTINGS
NEW = 0x180aac10; OLD = 0x18109cc4
def seg_at(segs, a, n):
    for l, b in segs:
        if l <= a and a + n <= l + len(b): return bytes(b[a - l:a - l + n])
    raise KeyError(hex(a))
NM, NL, NS = len(C.MINSHUT_OPTS), len(C.LOOK_OPTS), len(C.STRENGTH_OPTS)
LAST = C.NROWS                                   # 30
NEWROWS = [(28, NM, 0x800), (29, NL, 0x801), (30, NS, 0x802)]
NEWOFFS = (0x800, 0x801, 0x802)
STR_LOOK = 1                                     # look used for the strength outputs (setting 1 = first look)

fails = [0]; n = [0]
def check(ok, msg):
    n[0] += 1
    if not ok: fails[0] += 1; print('FAIL', msg, flush=True)

check([seg_at(CS, NEW + 12 * (r - 1) + 8, 1)[0] for r, _, _ in NEWROWS] == [x for _, x, _ in NEWROWS],
      'option counts in the built rows != label lists')
check(seg_at(CS, STATE + 62, 1)[0] == LAST, 'SETUP row count byte != 30')
check(seg_at(CS, 0x18109e38, 4) == struct.pack('>I', NEW), 'SETUP list word not re-pointed')

def base_settings(seed=7):
    st = bytearray(G.SETTINGS_SZ)
    for i in range(470): st[i] = (i * 7 + seed) % 3      # plausible small values for the stock rows
    return st

def drive(segs, keys, ms=0, fl=0, sg=0, mode=2, page=1, row=1, tail=(), dev=False, zoom=0):
    """init -> set (mode, page, row) -> keys (snap after each) -> tail calls. Returns ram, io pages, snaps."""
    st = base_settings(); st[0x800] = ms; st[0x801] = fl; st[0x802] = sg
    pre = bytes([page, row, 1, mode])                     # state +63 page, +64 row, +65 popup cur, +66 mode
    seq = [(INIT, {4: 2}), (HL['copy'], {4: PRE, 5: STATE + 63, 6: 4})]
    seq.append((HL['copy'], {4: STATE, 5: SNAP, 6: 68}))
    for i, k in enumerate(keys):
        seq += [(ENGINE, {4: k}), (HL['copy'], {4: STATE, 5: SNAP + 80 * (i + 1), 6: 68})]
    seq += list(tail)
    assert not (D.STRUCT <= SNAP + 80 * len(keys) + 68 and SNAP < D.STRUCT + 0x800), 'snapshots overlap the develop struct'
    pokes = {0x1839597c: struct.pack('>I', STATE), HELP: HCODE, PRE: pre, 0x1845642a: bytes([zoom])}
    code = list(INIT_STOP)
    if dev:
        G.IO_PAGES = list(D.DEV_IO); pokes.update(D.BASE_POKES); pokes[D.STRUCT] = bytes(0x800)
        code += list(D.STOP_AFTER_PARAMS)
    else:
        G.IO_PAGES = []
    ram, io = G.call(0, seq=seq, settings=st, pokes=pokes, os_stub=True, segs=segs, allow_print=True,
                     timeout=300, code=code)
    snaps = []
    for i in range(len(keys) + 1):
        s = ram[SNAP + 80 * i - G.RAM_LO: SNAP + 80 * i - G.RAM_LO + 68]
        snaps.append(dict(mode=s[66], page=s[63], row=s[64], pop=s[65]))
    pg = {p: io[i * G.IO_SZ:(i + 1) * G.IO_SZ] for i, p in enumerate(G.IO_PAGES)}
    return ram, pg, snaps

def settings_of(ram): return bytes(ram[SET - G.RAM_LO: SET - G.RAM_LO + G.SETTINGS_SZ])
def cur(ram, lst, row): return ram[lst + 12 * (row - 1) + 9 - G.RAM_LO]
TAIL_APPLY = [(APPLY, {})]
TAIL_TV = [(APPLY, {}), (0x18245f8c, {}), (0x18245bac, {4: 0})]
TAIL_DEV = [(APPLY, {}), (D.DEVELOP, {4: D.STRUCT})]
def lut_col(pg): p = pg[0xF0340000]; return bytes(p[0x9000:0xA000]), bytes(p[0xB800:0xB834])

# ---- 1 walk
_, _, wc = drive(CS, [DOWN] * (LAST + 1)); _, _, ws = drive(SS, [DOWN] * (LAST + 1))
rows_c = [(s['row'], s['page']) for s in wc]; rows_s = [(s['row'], s['page']) for s in ws]
check(rows_c[:LAST] == [(r, (r - 1) // 5 + 1) for r in range(1, LAST + 1)], f'walk Down CFW {rows_c}')
check(all(s['mode'] == 2 for s in wc[:LAST]), 'walk Down left row mode before the last row')
check(rows_s[:27] == [(r, (r - 1) // 5 + 1) for r in range(1, 28)], f'walk Down stock {rows_s}')
check(wc[LAST:LAST + 2] == ws[27:29], f'wrap after the last row: CFW {wc[LAST:LAST + 2]} stock {ws[27:29]}')   # same wrap
_, _, uc = drive(CS, [UP] * (LAST - 1), row=LAST, page=6); _, _, us = drive(SS, [UP] * 26, row=27, page=6)
check([(s['row'], s['page']) for s in uc] == [(r, (r - 1) // 5 + 1) for r in range(LAST, 0, -1)], f'walk Up CFW {uc}')
check([(s['row'], s['page']) for s in us] == [(r, (r - 1) // 5 + 1) for r in range(27, 0, -1)], 'walk Up stock')
_, _, u1c = drive(CS, [UP], row=1); _, _, u1s = drive(SS, [UP], row=1)
check(u1c[1] == u1s[1], f'Up from row 1: CFW {u1c[1]} stock {u1s[1]}')
print(f'1 walk: Down {[r for r, _ in rows_c]}\n         Up from {LAST} ok; Up from row 1 -> {u1c[1]} (stock {u1s[1]})', flush=True)

# ---- 2 page strip
for keys in ([DOWN] * 8, [UP] * 8):
    _, _, pc = drive(CS, keys, mode=1, page=1, row=1); _, _, ps = drive(SS, keys, mode=1, page=1, row=1)
    # the only allowed difference: Up from the tab bar lands on the LAST row (30 CFW, 27 stock), then walks up
    exp = [dict(x) for x in ps]
    if keys[0] == UP:
        k = next(i for i, x in enumerate(ps) if x['mode'] == 2)
        for j in range(k, len(exp)):
            r = LAST - (j - k); exp[j]['row'] = r; exp[j]['page'] = (r - 1) // 5 + 1
    check(pc == exp, f'page strip {keys[0]}: CFW {pc} expected {exp}')
    print(f'2 pages key {keys[0]}: pages {[s["page"] for s in pc]} rows {[s["row"] for s in pc]} modes {[s["mode"] for s in pc]}', flush=True)
for p in range(1, 7):                       # leave the strip on each page -> row must exist
    _, _, sc = drive(CS, [OPEN], mode=1, page=p, row=1); _, _, ss = drive(SS, [OPEN], mode=1, page=p, row=1)
    check(sc[1] == ss[1] and 1 <= sc[1]['row'] <= LAST, f'strip page {p} -> rows: CFW {sc[1]} stock {ss[1]}')

# ---- reference outputs from settings alone (no keys): what each option must produce
ref_tv = {}
for s in range(NM):
    for z in (0, 18):
        r, _, _ = drive(CS, [], ms=s, tail=[(0x18245f8c, {}), (0x18245bac, {4: 0})], zoom=z)
        ref_tv[s, z] = (G.rd(r, G.ADJ + 128, 'B'), G.rd(r, G.ADJ + 129, 'B'), G.rd(r, 0x18455e76, '>h'))
ref_dev = {}
for s in range(NL):
    _, pg, _ = drive(CS, [], fl=s, tail=[(D.DEVELOP, {4: D.STRUCT})], dev=True)
    ref_dev[s] = lut_col(pg)
check(len(set(ref_dev.values())) == NL, 'film looks do not all differ in output')
check(len({c for _, c in ref_dev.values()}) == NL, 'film looks do not all differ in colour registers')
check(len({l for l, _ in ref_dev.values()}) >= NL - 1, 'film looks: tone LUTs not distinct')
_, pgs, _ = drive(SS, [], tail=[(D.DEVELOP, {4: D.STRUCT})], dev=True)
check(ref_dev[0] == lut_col(pgs), 'FILM LOOK OFF output != stock firmware output')
ref_str = {}
for g in range(NS):
    _, pg, _ = drive(CS, [], fl=STR_LOOK, sg=g, tail=[(D.DEVELOP, {4: D.STRUCT})], dev=True)
    ref_str[g] = lut_col(pg)
check(ref_str[0] == ref_dev[STR_LOOK], 'LOOK STRENGTH FULL != the look as it was before strength existed')
check(len(set(ref_str.values())) == NS, 'look strengths do not all differ in output')
for g in range(1, NS):
    _, pg, _ = drive(CS, [], fl=0, sg=g, tail=[(D.DEVELOP, {4: D.STRUCT})], dev=True)
    check(lut_col(pg) == lut_col(pgs), f'FILM LOOK OFF + strength {g}: output != stock')
print('ref Tv (adj128, adj129, LoTv) zoom 0 / 18:', {s: (ref_tv[s, 0], ref_tv[s, 18]) for s in range(NM)}, flush=True)

# ---- 3 select every option from every start value
def path_to(row, start, target, nopt, over=2):
    keys = [DOWN] * (row - 1) + [OPEN]
    if target >= start: keys += [DOWN] * (target - start + (over if target == nopt else 0))
    else: keys += [UP] * (start - target + (over if target == 1 else 0))
    return keys + [OK]
cnt = 0
for row, nopt, off in NEWROWS:
    for s0 in range(nopt):
        for tgt in range(1, nopt + 1):
            keys = path_to(row, s0 + 1, tgt, nopt)
            kw = {0x800: dict(ms=s0), 0x801: dict(fl=s0), 0x802: dict(fl=STR_LOOK, sg=s0)}[off]
            dev = off != 0x800
            ram, pg, sn = drive(CS, keys, tail=TAIL_DEV if dev else TAIL_TV, dev=dev, **kw)
            opened = sn[row]          # snapshot right after OPEN
            check(opened['mode'] == 3 and opened['pop'] == s0 + 1 and opened['row'] == row,
                  f'row {row} start {s0}: popup open state {opened}')
            pops = [x['pop'] for x in sn[row:-1]]
            check(all(1 <= p <= nopt for p in pops), f'row {row} {s0}->{tgt}: popup cursor left 1..{nopt}: {pops}')
            check(sn[-2]['pop'] == tgt, f'row {row} {s0}->{tgt}: popup cursor before OK {sn[-2]["pop"]}')
            check(sn[-1]['mode'] == 2 and sn[-1]['row'] == row and sn[-1]['page'] == 6,
                  f'row {row} {s0}->{tgt}: after OK {sn[-1]}')
            S = settings_of(ram); B = base_settings()
            check(S[off] == tgt - 1, f'row {row} {s0}->{tgt}: settings[{off:#x}] = {S[off]}')
            want_o = {0x800: kw.get('ms', 0), 0x801: kw.get('fl', 0), 0x802: kw.get('sg', 0)}
            for other in NEWOFFS:
                if other != off: check(S[other] == want_o[other], f'row {row} {s0}->{tgt}: other new setting {other:#x} changed to {S[other]}')
            if off == 0x801:
                check(lut_col(pg) == ref_dev[tgt - 1], f'FILM LOOK {s0}->{tgt}: develop output != look {tgt - 1}')
            elif off == 0x802:
                check(lut_col(pg) == ref_str[tgt - 1], f'LOOK STRENGTH {s0}->{tgt}: develop output != strength {tgt - 1}')
            else:
                got = (G.rd(ram, G.ADJ + 128, 'B'), G.rd(ram, G.ADJ + 129, 'B'), G.rd(ram, 0x18455e76, '>h'))
                check(got == ref_tv[tgt - 1, 0], f'MIN. SHUTTER {s0}->{tgt}: Tv {got} want {ref_tv[tgt - 1, 0]}')
            cnt += 1
print(f'3 select: {cnt} key-driven selections (every start x every option, overshoot at both ends)', flush=True)
# same selections against a stock-row-only settings check: settings outside the new bytes == apply with no keys
r0, _, _ = drive(CS, [], tail=TAIL_APPLY); base_apply = settings_of(r0)
for row, nopt, off in NEWROWS:
    r, _, _ = drive(CS, path_to(row, 1, nopt, nopt), tail=TAIL_APPLY)
    S = settings_of(r)
    d = [i for i in range(G.SETTINGS_SZ) if S[i] != base_apply[i] and i != off]
    check(not d, f'row {row}: selecting changed other settings bytes {d[:10]}')

# ---- 4 cancel
for row, nopt, off in NEWROWS:
    for s0 in range(nopt):
        kw = {0x800: dict(ms=s0), 0x801: dict(fl=s0), 0x802: dict(sg=s0)}[off]
        moves = [DOWN] * 2 if s0 + 1 < nopt else [UP] * 2
        r, _, sn = drive(CS, [DOWN] * (row - 1) + [OPEN] + moves + [CANCEL], tail=TAIL_APPLY, **kw)
        check(sn[-1]['mode'] == 2 and cur(r, NEW, row) == s0 + 1, f'cancel row {row} s{s0}: {sn[-1]} cur {cur(r, NEW, row)}')
        check(settings_of(r)[off] == s0, f'cancel row {row} s{s0}: settings {settings_of(r)[off]}')
print('4 cancel: value kept for every start value', flush=True)

# ---- 5 stock rows through the moved list: open, Down, OK, apply -> settings CFW == stock
eq = 0
for row in range(1, 28):
    if seg_at(SS, OLD + 12 * (row - 1) + 10, 1)[0]: continue          # not a popup row
    keys = [DOWN] * (row - 1) + [OPEN, DOWN, OK]
    rc, _, sc = drive(CS, keys, tail=TAIL_APPLY); rs, _, ss = drive(SS, keys, tail=TAIL_APPLY)
    Sc, Ss = settings_of(rc), settings_of(rs)
    d = [i for i in range(G.SETTINGS_SZ) if Sc[i] != Ss[i] and i not in NEWOFFS]
    check(not d and sc == ss, f'stock row {row}: settings differ {d[:8]} or states differ')
    check(cur(rc, NEW, row) == cur(rs, OLD, row), f'stock row {row}: cur CFW {cur(rc, NEW, row)} stock {cur(rs, OLD, row)}')
    eq += 1
print(f'5 stock rows: {eq} popup rows select + apply identical to stock', flush=True)

# ---- 6 tab switch with the cursor on the last rows
def norm(sn, r_old):
    return [(x['mode'], x['page'], 'OLD' if x['row'] == r_old else x['row']) for x in sn]
t6 = 0
for keys in ([12, 30], [13, 30], [12, 29], [12, 30, 30, 30], [12, 13, 29], [12, 13, 30]):
    _, _, ss = drive(SS, keys, mode=0, row=27, page=6)
    for r in (28, 29, 30):
        _, _, sc = drive(CS, keys, mode=0, row=r, page=6)
        check(norm(sc, r) == norm(ss, 27), f'tabs {keys} from row {r}: CFW {norm(sc, r)} stock {norm(ss, 27)}'); t6 += 1
print(f'6 tabs: {t6} tab-switch sequences from rows 28..30 behave like stock from row 27', flush=True)

print(f'\n{n[0]} checks, {fails[0]} FAIL', 'ALL PASS' if not fails[0] else '')
sys.exit(1 if fails[0] else 0)

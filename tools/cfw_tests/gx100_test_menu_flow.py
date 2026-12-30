#!/usr/bin/env python3
"""GX100 CFW v3 end-to-end menu flow on the BUILT SLAUNCH3 (run from m32r-cam/work):
    python3 -I ../tools/cfw_tests/gx100_test_menu_flow.py [SLAUNCH3] [--part=1,2]

Each scenario is ONE simulator run of the real firmware code, in camera order: shooting-menu init (settings -> row
values) -> key presses through the real key engine 0x180bf704 (Down 30 / Up 29 / Right 15 opens / OK 50 / 16 cancels)
-> the menu's own commit (row values -> settings) -> where it matters the still-develop setup 0x181ec518.
1 walk     every shooting tab: Down past the end, Up past the start. Stock rows == stock, the new row last, wrap as stock.
2 pages    page strip (mode 1) up / down on every tab; tab keys 12 / 13 from the last rows.
3 IMG SET  every start x every option (17 x 17), overshoot at both ends; popup opens on the saved value; settings+40.
4 FOCUS    every start x every option with MF (9 x 9) and without (8 x 8): settings+83 and +0x803, nothing else.
5 new row  MIN. SHUTTER, every start x option on tab 0, first / last option on the other tabs.
6 cancel   open, move, cancel on every new or extended row: settings as with no keys.
7 stock    every other popup row of every tab: open, Down, OK, commit -> whole settings block CFW == stock.
8 develop  look picked with the keys -> tone LUT + colour registers == same value set directly; IMG SET codes 0..6 ==
           stock firmware; all looks differ; a leftover LOOK STRENGTH byte (+0x802) changes nothing.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gx100_shoot import *
import gx100_dev_emu as D
check = Checks()
F5, F4, IM = C.FOCUS5, C.FOCUS4, C.IMG_CODES
NM = len(C.MINSHUT_OPTS)
def base(tab, **kw): return settings(tab, **kw)
def pageof(r): return (r - 1) // 5 + 1
def pick(cfw, tab, row, start, target, nopt, st, **kw):
    keys = [OPEN] + ([DOWN] * (target - start + (2 if target == nopt else 0)) if target >= start else [UP] * (start - target + (2 if target == 1 else 0))) + [OK]
    return drive(cfw, tab, keys, st, row=row, **kw)
def popup_ok(sn, row, start, target, nopt, tag):
    check(sn[1]['mode'] == 3 and sn[1]['pop'] == start and sn[1]['row'] == row, f'{tag}: opened as {sn[1]}, want entry {start}')
    pops = [x['pop'] for x in sn[1:-1]]
    check(all(1 <= p <= nopt for p in pops) and pops[-1] == target, f'{tag}: popup cursor {pops}, want to end on {target} of {nopt}')
    check(sn[-1]['mode'] == 2 and sn[-1]['row'] == row, f'{tag}: after OK {sn[-1]}')
def others(st, got, plain, allowed, tag):
    """Settings outside `allowed` must equal the same commit with no keys pressed."""
    d = [hex(i) for i in range(G.SETTINGS_SZ) if got[i] != plain[i] and i not in allowed]
    check(not d, f'{tag}: other settings changed {d[:6]}')

if part(1):
    for tab in TABS:
        ns, nc = nrows(0, tab), nrows(1, tab); st = base(tab)
        _, _, a = drive(0, tab, [DOWN] * (ns + 1), st, commit=False); _, _, b = drive(1, tab, [DOWN] * (nc + 1), st, commit=False)
        ra, rb = [(x['row'], x['page'], x['mode']) for x in a], [(x['row'], x['page'], x['mode']) for x in b]
        check(ra[:ns] == [(r, pageof(r), 2) for r in range(1, ns + 1)], f'tab {tab} stock walk {ra}')
        check(rb[:nc] == [(r, pageof(r), 2) for r in range(1, nc + 1)], f'tab {tab} CFW walk {rb}')
        check(a[ns:] == b[nc:], f'tab {tab} past the end: CFW {b[nc:]} stock {a[ns:]}')
        _, _, a = drive(0, tab, [UP] * (ns + 1), st, row=ns, commit=False); _, _, b = drive(1, tab, [UP] * (nc + 1), st, row=nc, commit=False)
        check([(x['row'], x['page']) for x in b[:nc]] == [(r, pageof(r)) for r in range(nc, 0, -1)], f'tab {tab} walk up {b}')
        def nz(x, n): return (x['mode'], 'LAST' if x['row'] == n and n > 1 else x['row'])
        check([nz(x, ns) for x in a[ns:]] == [nz(x, nc) for x in b[nc:]], f'tab {tab} above the top: CFW {b[nc:]} stock {a[ns:]}')
    for tab in MOVED:          # the camera runs RESTORE DEFAULTS from row 14 by number: only that entry may sit there
        r14 = seg_at(SS, TABS[0][2] + 12 * 13, 4)
        ram, _, _ = drive(1, tab, [], base(tab), commit=False)
        check(msrow(tab) != 14 and (nrows(1, tab) < 14 or rd(ram, lst(1, tab) + 12 * 13, 4) == r14), f'tab {tab}: row 14 is not RESTORE DEFAULTS')
    print('1 walk: tabs', list(TABS), {t: nrows(1, t) for t in TABS})
if part(2):
    k = 0
    for tab in TABS:
        ns, nc = nrows(0, tab), nrows(1, tab); PRE1 = [(HL['pokeb'], {4: PRE + 3, 5: 1})]                # PRE+3 = mode: page strip
        for keys in ([DOWN] * 8, [UP] * 8, [DOWN, OPEN], [DOWN, DOWN, OPEN]):
            _, _, b = drive(1, tab, keys, base(tab), commit=False, pre=PRE1); k += 1
            check(all(1 <= x['row'] <= nc and 1 <= x['page'] <= pageof(nc) for x in b), f'strip tab {tab} {keys}: {b}')
            if pageof(ns) == pageof(nc):
                _, _, a = drive(0, tab, keys, base(tab), commit=False, pre=PRE1)
                check([(x['mode'], x['page']) for x in a] == [(x['mode'], x['page']) for x in b] or keys[0] == UP, f'strip tab {tab} {keys}: CFW {b} stock {a}')
        if tab in MOVED:
            # on the strip Down / Up step by page and land on that page's first row, wrapping at the ends
            for keys in ([12, 30], [13, 30], [12, 29], [12, 13, 30]):
                for c, n, rows in ((0, ns, (ns,)), (1, nc, (nc,))):
                    for r in rows:
                        _, _, x = drive(c, tab, keys, base(tab), row=r, commit=False); k += 1
                        pg = pageof(r) + (1 if keys[-1] == DOWN else -1); pg = 1 if pg > pageof(n) else pg or pageof(n)
                        check([y['mode'] for y in x] == [2] + [1] * len(keys) and x[-2]['row'] == r and x[-1]['row'] == 5 * pg - 4,
                              f'tab keys {keys} tab {tab} row {r} {"CFW" if c else "stock"}: {x}')
    print(f'2 pages: {k} strip / tab-key sequences')
if part(3):
    n = C.NIMG; plain = {t: sett(drive(1, t, [], base(t))[0]) for t in MOVED}
    def f(a):
        tab, s, t = a; st = base(tab, img=IM[s]); r, _, sn = pick(1, tab, TABS[tab][8], s, t, n, st); return a, sett(r), sn
    jobs = [(0, s, t) for s in range(1, n + 1) for t in range(1, n + 1)] + [(tab, s, t) for tab in MOVED if tab for s, t in ((1, n), (n, 1), (n, 8), (2, 8), (8, 7))]
    for (tab, s, t), S, sn in pmap(f, jobs):
        tag = f'IMG SET tab {tab} {s}->{t}'; popup_ok(sn, TABS[tab][8], s, t, n, tag)
        check(S[40] == IM[t], f'{tag}: settings+40 = {S[40]} want {IM[t]}'); others(None, S, plain[tab], (40,), tag)
    print(f'3 IMG SET: {len(jobs)} selections')
if part(4):
    def f(a):
        tab, s, t = a; T = F4 if tab == 3 else F5; v = T[s]
        st = base(tab, focus=v & 15, dist=v >> 4 or 3); r, _, sn = pick(1, tab, TABS[tab][7], s, t, len(T) - 1, st)
        r0, _, _ = drive(1, tab, [], st); return a, sett(r), sett(r0), sn
    jobs = [(tab, s, t) for tab, T in ((0, F5), (3, F4)) for s in range(1, len(T)) for t in range(1, len(T))] + \
           [(tab, s, t) for tab in (1, 6, 8, 9) for s, t in ((1, 9), (9, 1), (4, 8), (8, 4), (3, 6), (6, 7))]
    for (tab, s, t), S, S0, sn in pmap(f, jobs):
        T = F4 if tab == 3 else F5; v = T[t]; tag = f'FOCUS tab {tab} {s}->{t}'; popup_ok(sn, TABS[tab][7], s, t, len(T) - 1, tag)
        keep = T[s] >> 4 or 3
        check((S[83], S[C.SET_DIST]) == (v & 15, v >> 4 or keep), f'{tag}: focus {S[83]} distance {S[C.SET_DIST]} want {v & 15} {v >> 4 or keep}')
        others(None, S, S0, (83, 122, 431, C.SET_DIST), tag)
        # the stock setter mirrors the code to +431 / +122: the mirrors must hold a stock code, never a distance nibble
        check(S[431] <= 6 and S[122] <= 6, f'{tag}: mirror bytes {S[431]} {S[122]}')
    print(f'4 FOCUS: {len(jobs)} selections')
if part(5):
    def f(a):
        tab, s, t = a; st = base(tab, img=9, ms=s - 1, sg=2); r, _, sn = pick(1, tab, msrow(tab), s, t, NM, st)
        r0, _, _ = drive(1, tab, [], st); return a, sett(r), sett(r0), sn
    jobs = [(0, s, t) for s in range(1, NM + 1) for t in range(1, NM + 1)] + \
           [(tab, s, t) for tab in MOVED if tab for s, t in ((1, NM), (NM, 1), (2, 3))]
    for (tab, s, t), S, S0, sn in pmap(f, jobs):
        tag = f'MIN. SHUTTER tab {tab} {s}->{t}'
        popup_ok(sn, msrow(tab), s, t, NM, tag)
        check(S[C.SET_MINSHUT] == t - 1, f'{tag}: stored {S[C.SET_MINSHUT]}'); others(None, S, S0, (C.SET_MINSHUT,), tag)
    print(f'5 new row: {len(jobs)} selections')
if part(6):
    k = 0
    for tab in TABS:
        rows = [r for r in (TABS[tab][7], TABS[tab][8]) if r] + ([msrow(tab)] if tab in MOVED else [])
        for row in rows:
            for mv in ([DOWN], [DOWN, DOWN, DOWN]):
                st = base(tab, img=8, focus=2, dist=1, ms=1, sg=1)
                a, _, _ = drive(1, tab, [], st); b, _, sn = drive(1, tab, [OPEN] + mv + [CANCEL], st, row=row); k += 1
                check(sett(a) == sett(b) and sn[-1]['mode'] == 2 and sn[-2]['pop'] != sn[1]['pop'], f'cancel tab {tab} row {row}: {sn}')
    print(f'6 cancel: {k}')
if part(7):
    def f(a):
        tab, row = a; st = base(tab)
        return a, *[(sett(r), sn) for r, _, sn in (drive(c, tab, [OPEN, DOWN, OK], st, row=row) for c in (0, 1))]
    jobs = [(tab, row) for tab in TABS for row in range(1, TABS[tab][3] + 1) if row not in TABS[tab][7:] and not seg_at(SS, TABS[tab][2] + 12 * (row - 1) + 10, 1)[0]]
    for (tab, row), (a, sa), (b, sb) in pmap(f, jobs):
        d = [hex(i) for i in range(len(a)) if a[i] != b[i]]; check(not d and sa == sb, f'stock row {row} tab {tab}: settings {d[:6]} states {sa} {sb}')
    print(f'7 stock rows: {len(jobs)} popup rows same as stock')
if part(8):
    IO8 = tuple(D.DEV_IO) + tuple(p for p in COMMIT_IO if p not in D.DEV_IO)
    pk = dict(D.BASE_POKES); pk[D.STRUCT] = bytes(0x800)
    assert D.STRUCT > SNAP + 80 * 40 or D.STRUCT + 0x800 < SNAP, 'snapshots overlap the develop struct'
    kw = dict(tail=[(D.DEVELOP, {4: D.STRUCT})], code=list(D.STOP_AFTER_PARAMS), io=IO8, pokes=pk)
    def lc(pg): p = pg[0xF0340000]; return bytes(p[0x9000:0xA000]), bytes(p[0xB800:0xB834])
    imgref = pmap(lambda p: lc(drive(1, 0, [], base(0, img=IM[p]), **kw)[1]), range(1, C.NIMG + 1))
    stk = pmap(lambda p: lc(drive(0, 0, [], base(0, img=IM[p]), **kw)[1]), range(1, 8))
    for p in range(7): check(imgref[p] == stk[p], f'IMG SET entry {p + 1}: develop output != stock')
    check(len(set(imgref[7:] + [imgref[1]])) == C.NIMG - 6, 'looks do not all differ')
    got = pmap(lambda t: lc(pick(1, 0, 5, 2, t, C.NIMG, base(0), **kw)[1]), range(1, C.NIMG + 1))
    for t, g in enumerate(got, 1): check(g == imgref[t - 1], f'IMG SET entry {t} picked with keys: develop output differs from setting it directly')
    got = pmap(lambda g: lc(drive(1, 0, [], base(0, img=8, sg=g), **kw)[1]), (1, 2, 3, 255))
    for g, x in zip((1, 2, 3, 255), got): check(x == imgref[7], f'leftover strength byte {g}: look is not full strength')
    print(f'8 develop: {C.NIMG} IMG SET entries, leftover strength ignored')
check.done()

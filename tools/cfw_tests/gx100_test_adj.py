#!/usr/bin/env python3
"""GX100 CFW v3: the ADJ lever menu, end to end on the BUILT SLAUNCH3 (run from m32r-cam/work):
    python3 -I ../tools/cfw_tests/gx100_test_adj.py [SLAUNCH3]
One simulator run per case, all firmware code: SETUP init -> ADJ LEVER SET.n row (1..4) set to an option -> SETUP apply
-> ADJ pressed with the lever menu on slot n (0x1819dcc4: slot settings+89 -> assignment settings+192 / +88 / +429 / +430
-> popup state 0x182d8464 -> opener) -> cursor moves through the live handler -> the popup's commit.
1 every slot x every one of the 11 assignable items: same popup state, kind and cursor as stock (stock settings).
2 IMG SET in every slot: opens on the saved entry for all 17 codes; every entry can be picked and is stored.
3 FOCUS in every slot: opens on the saved entry for every focus mode and distance; every entry picked and stored.
4 the openers of the FOCUS / IMG SET popups have exactly one call site, shared by ADJ lever and Fn button.
EMULATION-ONLY: OSD push / redraw, sound / message calls return at once (ui_stubs + STOPS), same for stock and CFW."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gx100_shoot import *
check = Checks(); G.IO_PAGES = list(COMMIT_IO)
SETUP, INIT, APPLY, PRESS, PSTATE, POP = 0x18109cc4, 0x181c8c50, 0x181c9838, 0x1819dcc4, 0x182d8464, 0x18109f10
ITEMS = ['OFF', 'EXPO.CMP', 'WHT.BAL.', 'ISO', 'QUALITY', 'FOCUS', 'IMG SET', 'AE METER', 'CONT MDE', 'AUTO BKT', 'WITH SND']
STOPS = [(a, seg_at(SS, a, 4).hex(), c) for a, c in ((0x18191dd8, '1fce7000'), (0x1817ffd8, '1fce7000'), (0x18180e70, '60001fce'), (0x180b9db4, '1fce7000'))] + \
        [(0x181c924c, 'd5c01810', A.asm('bra 0x181c9290', 0x181c924c)[0].hex())] + ui_stubs()
def adj(cfw, slot, item, st, moves=(), kind=None):
    seq = [(ROWIDX, {}), (INIT, {4: 2}), (HL['pokeb'], {4: SETUP + 12 * (9 + slot) + 9, 5: item + 1}), (APPLY, {}),
           (HL['pokeb'], {4: SET + 89, 5: slot - 1}), (PRESS, {}), (HL['copy'], {4: POP, 5: SNAP, 6: 20}), (HL['copy'], {4: PSTATE, 5: SNAP + 32, 6: 4})]
    for p in moves: seq += [(HL['pokeb'], {4: POP + 9, 5: p}), (LIVE, {})]
    if moves: seq.append((QCOMMIT[kind], {}))
    r, _ = G.call(0, seq=seq, settings=st, pokes={HELP: HCODE, HELP + 0x100: PCODE, MODE: b'\0', SUB: b'\0'}, os_stub=True,
                  segs=CS if cfw else SS, allow_print=True, timeout=60, code=STOPS)
    return rd(r, SNAP, 20), G.rd(r, SNAP + 32, '>I'), sett(r)
def base(**kw): return settings(0, **kw)

# 1
def f1(a):
    slot, item = a; return a, adj(0, slot, item, base()), adj(1, slot, item, base())
seen = {}
for (slot, item), (pa, sa, xa), (pb, sb, xb) in pmap(f1, [(s, i) for s in range(1, 5) for i in range(11)]):
    seen.setdefault(ITEMS[item], set()).add((sb, pb[0]))
    check((sa, pa) == (sb, pb), f'slot {slot} {ITEMS[item]}: CFW state {sb} popup {pb.hex()} stock {sa} {pa.hex()}')
    d = [hex(i) for i in range(len(xa)) if xa[i] != xb[i]]; check(not d, f'slot {slot} {ITEMS[item]}: settings differ {d[:6]}')
check(seen['FOCUS'] == {(7, 6)} and seen['IMG SET'] == {(8, 5)}, f'FOCUS / IMG SET open {seen["FOCUS"]} {seen["IMG SET"]}')
print('1 item -> {(state, popup kind)}, all 4 slots:', seen)
# 2
IM, F5 = C.IMG_CODES, C.FOCUS5
def f2(a):
    slot, s, t = a; return a, adj(1, slot, 6, base(img=IM[s]), [t], 8)
jobs = [(slot, s, (s + 4 * slot) % C.NIMG + 1) for slot in range(1, 5) for s in range(1, C.NIMG + 1)]
for (slot, s, t), (p, st, x) in pmap(f2, jobs):
    check((st, p[0], p[8], p[9]) == (8, 5, s, s), f'ADJ {slot} IMG SET code {IM[s]}: opens on {p[9]} want {s}')
    check(x[40] == IM[t], f'ADJ {slot} IMG SET pick entry {t}: stored {x[40]} want {IM[t]}')
check({t for _, _, t in jobs} == set(range(1, C.NIMG + 1)), 'not every IMG SET entry was picked')
print(f'2 IMG SET on ADJ: {len(jobs)} cases')
# 3
def f3(a):
    slot, s, t = a; v = F5[s]; return a, adj(1, slot, 5, base(focus=v & 15, dist=v >> 4), [t], 7)
jobs = [(slot, s, (s + 2 * slot - 1) % C.NF5 + 1) for slot in range(1, 5) for s in range(1, C.NF5 + 1)]
for (slot, s, t), (p, st, x) in pmap(f3, jobs):
    v = F5[t]
    check((st, p[0], p[8], p[9]) == (7, 6, s, s), f'ADJ {slot} FOCUS entry {s}: opens on {p[9]}')
    check(x[83] == v & 15 and (not v >> 4 or x[C.SET_DIST] == v >> 4), f'ADJ {slot} FOCUS pick {t}: stored {x[83]}/{x[C.SET_DIST]}')
check({t for _, _, t in jobs} == set(range(1, C.NF5 + 1)), 'not every FOCUS entry was picked')
print(f'3 FOCUS on ADJ: {len(jobs)} cases')
# 4
t, _ = C.dis(); d, b = C.flat()
for fn in (0x181aac38, 0x181ab034):
    refs = [a for a, s in t.items() if (m := C.re.match(r'or3 (\w+),\1,#0x([0-9a-f]+)', s)) and int(m[2], 16) == fn & 0xffff and (sa := C.seth_of(a, m[1])) and struct.unpack_from('>H', d, sa + 2 - b)[0] == fn >> 16]
    ptr = d.count(struct.pack('>I', fn)); check(len(refs) == 1 and 0x1819dd34 <= refs[0] < 0x1819decc and not ptr, f'opener {fn:#x}: refs {[hex(x) for x in refs]} pointers {ptr}')
print('4 one opener call site each, in the state switch 0x1819dd34')
check.done()

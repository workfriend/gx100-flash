#!/usr/bin/env python3
"""Shared harness for the GX100 v3 CFW tests: the shooting menus driven through the firmware's own init functions, key
engine and commit functions on a built SLAUNCH3 (only the sections the camera loads). Not a test by itself."""
import sys, os, struct, concurrent.futures as cf
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import gx100_emu as G, gx100_cfw as C, m32asm as A

# --part 3,4 : run only these sections (sections are independent; run them as separate processes to save time)
PARTS = next((set(a.split('=')[1].split(',')) for a in sys.argv[1:] if a.startswith('--part=')), None)
def part(k): return PARTS is None or str(k) in PARTS
PATH = next((a for a in sys.argv[1:] if not a.startswith('-')), '../gx100/cfw/build/SLAUNCH3')
CS, SS = G.camera_segments(PATH), G.camera_segments(G.FW)
P, SEG, INFO = C.patches()
STATE, ENGINE, ROWIDX = 0x18109e08, 0x180bf704, 0x1817c70c
DOWN, UP, OPEN, OK, CANCEL = 30, 29, 15, 50, 16
SET, MODE, SUB = G.SETTINGS, 0x183b07bc, 0x183b07dd      # shooting mode byte (0x18181d6c), sub mode byte (0x18181cf0)
COMMIT_IO = (0xF0210000,)                   # the stock commit touches one I/O page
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
pokeb:
    stb r5,@r4
    jmp lr
''', HELP)
# tab: (init, commit, stock list, stock rows, mode byte, scene, sub mode, FOCUS row, IMG SET row)
TABS = {
    0: (0x181a91f4, 0x181ac6ac, 0x18109818, 14, 0, 0, 0, 2, 5),
    1: (0x181a9088, 0x181a73dc, 0x181098c0, 4, 2, 0, 0, 3, None),
    3: (0x181a83d4, 0x181a7678, 0x181098f0, 7, 1, 1, 0, 2, None),
    6: (0x181a83d4, 0x181a7678, 0x18109a10, 10, 1, 9, 0, 2, 4),
    7: (0x181a83d4, 0x181a7678, 0x18109a88, 12, 1, 10, 0, None, 5),
    8: (0x181a9840, 0x181ace0c, 0x18109b18, 13, 4, 0, 0, 2, 5),
    9: (0x181a9840, 0x181ace0c, 0x18109bb4, 12, 4, 0, 2, 2, 5),
}
MOVED = tuple(INFO['lists'])
def seg_at(segs, a, n):
    for l, b in segs:
        if l <= a and a + n <= l + len(b): return bytes(b[a - l:a - l + n])
    raise KeyError(hex(a))
def lst(cfw, tab): return INFO['lists'][tab] if cfw and tab in MOVED else TABS[tab][2]
def msrow(tab): return TABS[tab][3] + (2 if tab in C.RESTORE_TABS else 1)          # CFW row of MIN. SHUTTER
def nrows(cfw, tab): return msrow(tab) if cfw and tab in MOVED else TABS[tab][3]
def rd(ram, a, n=1): return bytes(ram[a - G.RAM_LO:a - G.RAM_LO + n])
def cur(ram, cfw, tab, row): return rd(ram, lst(cfw, tab) + 12 * (row - 1) + 9)[0]

def settings(tab, img=1, focus=0, ms=0, sg=0, dist=0, seed=None):
    st = bytearray(G.SETTINGS_SZ)
    if seed is not None:
        for i in range(470): st[i] = (i * 7 + seed) % 3
    sc = TABS[tab][5]
    st[121], st[40], st[83] = sc, img, focus
    st[C.SET_MINSHUT], st[0x802], st[C.SET_DIST] = ms, sg, dist   # +0x802: retired strength byte
    return st

def drive(cfw, tab, keys, st, row=1, tail=(), commit=True, code=(), io=COMMIT_IO, pokes=None, pre=(), segs=None):
    """row indexes -> init -> menu state (row) -> keys -> commit(0) -> tail. Returns (ram, io, snapshots)."""
    init, com, _, _, m, _, sub, _, _ = TABS[tab]
    page = (row - 1) // 5 + 1
    seq = list(pre) + [(ROWIDX, {}), (init, {4: 0}), (HL['pokeb'], {4: STATE, 5: tab}), (HL['pokeb'], {4: STATE + 1, 5: 1}),
           (HL['copy'], {4: PRE, 5: STATE + 63, 6: 4})]
    seq.append((HL['copy'], {4: STATE, 5: SNAP, 6: 68}))
    for i, k in enumerate(keys):
        seq += [(ENGINE, {4: k}), (HL['copy'], {4: STATE, 5: SNAP + 80 * (i + 1), 6: 68})]
    if commit: seq.append((com, {4: 0}))
    pk = {0x1839597c: struct.pack('>I', STATE), HELP: HCODE, PRE: bytes([page, row, 1, 2]), MODE: bytes([m]), SUB: bytes([sub])}
    pk.update(pokes or {})
    assert G.IO_PAGES == list(io) or not BUSY[0], 'IO_PAGES is global: do not mix page sets in parallel'
    G.IO_PAGES = list(io)
    ram, pg = G.call(0, seq=seq + list(tail), settings=st, pokes=pk, os_stub=True, segs=segs or (CS if cfw else SS),
                     allow_print=True, timeout=120, code=list(code))
    sn = []
    for i in range(len(keys) + 1):
        s = rd(ram, SNAP + 80 * i, 68); sn.append(dict(mode=s[66], page=s[63], row=s[64], pop=s[65]))
    return ram, {p: pg[i * G.IO_SZ:(i + 1) * G.IO_SZ] for i, p in enumerate(io)}, sn
def sett(ram): return rd(ram, SET, G.SETTINGS_SZ)

BUSY = [0]
def ramdiff(a, b, ex, limit=16):
    """Addresses that differ outside the excluded [lo, hi) ranges (first `limit`)."""
    a, b = bytearray(a), bytearray(b)
    for lo, hi in ex: z = bytes(hi - lo); a[lo - G.RAM_LO:hi - G.RAM_LO] = z; b[lo - G.RAM_LO:hi - G.RAM_LO] = z
    out = []
    if a == b: return out
    for k in range(0, len(a), 0x1000):
        if a[k:k + 0x1000] != b[k:k + 0x1000]:
            out += [hex(G.RAM_LO + j) for j in range(k, k + 0x1000) if a[j] != b[j]]
            if len(out) >= limit: break
    return out[:limit]
class Checks:
    def __init__(self): self.n = self.f = 0
    def __call__(self, ok, msg):
        self.n += 1
        if not ok:
            self.f += 1
            if self.f <= 40: print('FAIL', msg, flush=True)
    def done(self):
        print(f'\n{self.n} checks, {self.f} FAIL', 'ALL PASS' if not self.f else ''); sys.exit(1 if self.f else 0)
def pmap(f, jobs, workers=6):
    with cf.ThreadPoolExecutor(workers) as p: return list(p.map(f, jobs))

# ---- quick popup: live handler (runs on every cursor move) and commit. EMULATION-ONLY: the message post 0x18193670
# is replaced by a counter and three OSD redraw calls return at once (their OS objects do not exist in the simulator).
POSTS = 0x187C0800
PCODE, PL = A.asm(f'''
post:
    li32 r1,#{POSTS:#x}
    ld r0,@r1
    addi r0,#1
    st r0,@r1
    ldi r0,#0
    jmp lr
''', HELP + 0x100)
def ui_stubs():
    out = []
    for a in (0x18193ef4, 0x181975e4, 0x180b3d88, 0x180b9ef0):
        out.append((a, seg_at(SS, a, 4).hex(), '1fce7000'))
    out.append((0x18193670, seg_at(SS, 0x18193670, 4).hex(), A.asm(f'bra {PL["post"]:#x}', 0x18193670)[0].hex()))
    return out
LIVE, QCOMMIT = 0x1819e8c4, {7: 0x181aae10, 8: 0x181ab174}      # popup state 7 = FOCUS, 8 = IMG SET
def quick(cfw, kind, moves, st, popkind, mode=0, commit=True):
    """moves = popup cursor positions, the live handler runs after each. Returns (settings after each step, post counts, ram)."""
    pop = bytearray(seg_at(SS, 0x18109f10, 16)); pop[0] = popkind; pop[8] = pop[9] = moves[0]
    pk = {0x182d8464: struct.pack('>I', kind), 0x18109f10: bytes(pop), MODE: bytes([mode]), HELP: HCODE, HELP + 0x100: PCODE}
    seq = []; 
    for i, p in enumerate(moves):
        seq += [(HL['pokeb'], {4: 0x18109f19, 5: p}), (LIVE, {}), (HL['copy'], {4: SET, 5: SNAP + 0x900 * i, 6: 0x810}),
                (HL['copy'], {4: POSTS, 5: SNAP + 0x900 * i + 0x880, 6: 4})]
    if commit: seq.append((QCOMMIT[kind], {}))
    ram, _ = G.call(0, seq=seq, settings=st, pokes=pk, os_stub=True, segs=CS if cfw else SS, allow_print=True, timeout=60, code=ui_stubs())
    outs = [rd(ram, SNAP + 0x900 * i, 0x810) for i in range(len(moves))]
    posts = [G.rd(ram, SNAP + 0x900 * i + 0x880, '>I') for i in range(len(moves))]
    return outs, posts, ram

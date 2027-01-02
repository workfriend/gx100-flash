#!/usr/bin/env python3
"""GX100 (fw 1.51) CFW patch generator, v3 (2026-12-30): film looks in IMG SET, five snap distances in FOCUS, and
MIN. SHUTTER as an extra row of the shooting menus. SETUP is stock again. (LOOK STRENGTH removed 2026-12-30: looks are
always full strength; +0x802 is no longer read or written.)

patches() -> (P, SEG, info):  P = [(addr, old_hex, new_hex)] stock-verified patches inside loaded segments,
SEG = {addr: bytes} data written into the empty module slots (each slot keeps its own 16-byte stub untouched).
Every GX100 address used is in PINS / the site tables below with its evidence (gx100/NOTES.md "Shooting-menu CFW").

IMG SET  settings+40. Stock codes 0..6; looks = codes 8..17, list positions 8..17 (code == position for looks).
- Options 7 -> 17 (stock 7 labels + 10 looks) in the five IMG SET rows and the quick popup (kind 5, 0x18109ea8).
- Position -> code table 0x182d85c9 extended (IMG_TAB), all 6 users re-pointed. Quick commit bound 8 -> 18.
- Code -> position: the 4 switches' default (`ldi r8,#1`) calls lookpos: 8 <= r3 < 18 -> r8 = r3, else 1 as stock.
- Live update while the quick popup scrolls (0x1819f3c4 default): livelook, same idea.
- Menu popup painter 0x180d3490: the arrow beside SETTING2 moves up one line (it assumed the last line of the popup).
- Quick popup painter 0x180b82f4 reads a 12-byte-per-entry button hint table 0x181254fc (7 entries, no bounds check)
  for kind 5: hintguard skips the hint for entries past the 7 stock ones (GX200 trap, same fix in code).
FOCUS    settings+83 keeps the stock codes (0 MULTI, 6 SPOT, 1 MF, 2 SNAP, 3 INF); the distance is settings+0x803:
  1 = 1M, 2 = 1.5M, 3 = 2M, 4 = 2.5M, 5 = 5M; 0 (zeroed block) or junk = 2.5M.
- Lists: MULTI SPOT MF 1M 1.5M 2M 2.5M 5M INF (9) / without MF (8). AF/MF-only rows are untouched.
- Position -> value tables carry the distance in the high nibble (0x12 = SNAP at 1M ..); the one setter 0x1817e354
  splits it (setfocus). Raw stock codes have a zero nibble and pass through unchanged.
- Code -> position: the SNAP case of each switch goes to snappos, the INF default is 9 (8 without MF).
- Live update: livefocus maps positions 4..8 to stock's SNAP case after storing the distance, 9 to INF; a change of
  distance only makes the saved old focus mode (r10) differ so stock's "focus unchanged -> no update" skip is not taken.
- Lens: the four loads of the snap word adj+0x892 (1024 / metres) call snapword; 2.5M = the camera's own adj value.
ROWS     MIN. SHUTTER (settings+0x800) after the last row of the five lists that have
  IMG SET. The lists are moved to slot space; list words and counts at 0x18109e10 / 0x18109e3c updated, every fixed base
  address re-pointed (base refs only: stock computes row values as base + 12*row - 12 + 9).
- Init hooks (first word of the three init functions' first call): sync = settings -> cur in all five lists.
- Commit hooks (first word after the r4 = 0/1 test of the three commit functions): commitrows stores a value the user
  changed in any list (cur != settings), then syncs all lists. Junk is ignored and repaired.
- RESTORE DEFAULTS: the stock default routine's IMG SET store also zeroes +0x800, +0x803.
MIN. SHUTTER hook: see minshut_stub(). Settings bytes +0x800.. are free (highest stock offset 462; whole 0x1000 block is
  saved with a checksum). +0x801 (old Film Look byte) is no longer read.
"""
import os, sys, struct, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m32asm as A
import gx100_cfw_looks as LK
import cfw_shutter_cap as SC

PINS = {   # GX100 symbol: (address, evidence)
    'ADJ_PTR':      (0x1806cf8c, 'xmap: GX200 0x2007f388 x326 aligned uses; *=0x18011000'),
    'SETTINGS_PTR': (0x1806cf94, 'xmap: GX200 0x2007f390 x139; *=0x18015000, size word *0x1806cf98=0x1000'),
    'TV_COPY':      (0x18245f8c, 'copy routine adj+128/129 <- 1109/1110|1126/1127 (emulated both paths)'),
    'SPLICE':       (0x18246124, 'end of the Tv copy; branch target of 0x182460f4/0x18246100'),
    'MENU_STATE':   (0x18109e08, 'menu state; +8+4*tab list words, +0x34+tab counts, +64 row, +65 popup cursor'),
    'FOCUS_SET':    (0x1817e354, 'the FOCUS setter: stb r8 -> settings+83 (+431, +122)'),
    'FOCUS_MODE':   (0x1843fd70, 'develop/shoot mode struct +4: 2 = SNAP, 3 = INF'),
    'HINT_CONT':    (0x180b8a20, 'quick popup painter: hint code after the replaced load'),
    'HINT_SKIP':    (0x180b8c14, 'quick popup painter: next row (branch target of 0x180b89e0 / 0x180b8a30)'),
}
SET_IMG, SET_FOCUS = 40, 83
SET_MINSHUT, SET_DIST = 0x800, 0x803
TV = (79, 95, 111, 127)
CAP_HOOK, STEP_HOOK = 0x18245c1c, 0x18244c1c       # the two reads of the per-aperture shutter cap (cfw_shutter_cap.py)

SLOT_CODE, SLOT_CODE2 = 0x180ac400, 0x180acc00   # NOT 0x1807f400: section 1, never loaded (NOTES, 'The hang')
SLOT_DATA = (0x180aac00, 0x180ab000, 0x180ac800)
def body(slot): return (slot + 0x10, slot + 0x400)   # keep each slot's 16-byte module stub untouched

GLYPH = {' ': 0x102, '!': 0x103, '&': 0x104, "'": 0x105, '(': 0x106, ')': 0x107, '+': 0x108, '-': 0x109,
         '.': 0x10a, '/': 0x10b, ':': 0x116}
for _k in range(10): GLYPH[str(_k)] = 0x10c + _k
for _k in range(26): GLYPH[chr(65 + _k)] = 0x117 + _k
def enc(s): return b''.join(struct.pack('>H', GLYPH[c]) for c in s) + b'\0'

MINSHUT_OPTS = ['AUTO', '1/30', '1/60', '1/125', '1/250']
LOOK_OPTS = [LK.LABELS[n] for n in LK.TRIAL]
NEW_ROWS = [('MIN. SHUTTER', MINSHUT_OPTS, SET_MINSHUT)]
DISTS = [('1M', 1024), ('1.5M', 683), ('2M', 512), ('2.5M', None), ('5M', 205)]    # word = 1024 / m; None = adj+0x892
DIST_DEFAULT = 4                               # settings+0x803 = 1..5; anything else = this one
LOOK0 = LK.STYLE_BASE                          # first look: IMG SET code and list position (8)
NIMG = 7 + len(LOOK_OPTS)                      # 17 list entries
IMG_CODES = [0, 0, 1, 2, 3, 6, 4, 5] + list(range(LOOK0, LOOK0 + len(LOOK_OPTS)))          # by position 0..17
SNAPV = [0x02 | (k + 1) << 4 for k in range(5)]
FOCUS5 = [0, 0, 6, 1] + SNAPV + [3]            # position -> setter value (with MF)
FOCUS4 = [0, 0, 6] + SNAPV + [3]               # without MF
NF5, NF4 = len(FOCUS5) - 1, len(FOCUS4) - 1    # 9, 8
assert LOOK0 == 8 and len(IMG_CODES) == NIMG + 1 and (NF5, NF4) == (9, 8)
assert all(len(x) <= 8 for x in MINSHUT_OPTS + LOOK_OPTS + [n for n, _ in DISTS])

# ---- stock menu data
LISTS = {0: (0x18109818, 14), 6: (0x18109a10, 10), 7: (0x18109a88, 12), 8: (0x18109b18, 13), 9: (0x18109bb4, 12)}  # moved
OPT_IMG, OPT_F5, OPT_F4 = 0x18106c64, 0x18106b44, 0x18106b58              # stock option arrays (7 / 5 / 4)
INPLACE_FOCUS = ((0x181098d8, 5), (0x181098fc, 4))                        # movie (tab 1) row 3, tab 3 row 2: not moved
QUICK = ((0x18109ea8, OPT_IMG, 7), (0x18109eb0, OPT_F5, 5), (0x18109ef8, OPT_F4, 4))      # kinds 5, 6, 15
# Right on row 14 runs RESTORE DEFAULTS in the menu kinds that use it, whatever the row says (predicate 0x1819c3f4:
# row == byte 0x183b095d = 14; seen on camera 2026-12-30). Tab 8 has 13 stock rows, so it gets the real item as row 14.
RESTORE_ROW = 14
RESTORE_TABS = (8,)
# ---- code sites (or3 of a seth/or3 pair) of the position -> code tables
IMG_TAB, F5_TAB, F4_TAB = 0x182d85c9, 0x182d8580, 0x182d8586
IMG_SITES = (0x181a7b30, 0x181a7d88, 0x181ab1d8, 0x181ac8f0, 0x181ad038, 0x181ad304)
F5_SITES = (0x181a7474, 0x181a7c34, 0x181aae94, 0x181ac7c8, 0x181acf0c, 0x181ad1e0)
F4_SITES = (0x181a7eb4,)
IMG_DEFAULT = (0x181a977c, 0x181a8ccc, 0x181a9fd4, 0x181ab0bc)            # `ldi r8,#1`, code in r3
# (SNAP case word, INF default word, continue address, register, with MF)
FOCUS_CASES = ((0x181a9188, 0x181a918c, 0x181a9190, 2, 1), (0x181a94b4, 0x181a94b8, 0x181a94bc, 8, 1),
               (0x181a897c, 0x181a8980, 0x181a8984, 8, 1), (0x181a89f8, 0x181a89fc, 0x181a8a00, 8, 0),
               (0x181a9b68, 0x181a9b6c, 0x181a9b70, 8, 1), (0x181aac80, 0x181aac84, 0x181aac88, 8, 1),
               (0x181aad60, 0x181aad64, 0x181aad68, 8, 0))
SNAP_LOADS = ((0x18081ee8, 4), (0x18081efc, 4), (0x1808398c, 4), (0x182266b0, 0))         # lduh rN,@(2194,r0)
INIT_HOOKS = ((0x181a91f8, 0x1817), (0x181a83d8, 0x1817), (0x181a9844, 0x1818))           # replaced `seth r0,#hi`
COMMIT_HOOKS = ((0x181ac6c4, 1, 0x183b), (0x181a7690, 0, 0x1818), (0x181ace24, 0, 0x1818)) # replaced `seth rN,#hi`
DEFAULTS_HOOK = 0x181802c0                     # stb r1,@(40,r2) in the default routine (r2 = settings)

STOCK_PATH = None                              # stock SLAUNCH3; build() sets it, tests use work/fw/

def flat():
    """(image, base): the stock file's main segments (load >= 0x10000000) laid out at their RAM addresses."""
    d = open(STOCK_PATH or 'fw/gx100_3.bin', 'rb').read()
    segs = []
    for i in range(0x20, 0x160, 20):
        off, load, size = struct.unpack_from('>3I', d, i)
        if size in (0, 0xffffffff) or off > len(d): break
        if load >= 0x10000000: segs.append((off, load, size))
    base = min(l for _, l, _ in segs); img = bytearray(max(l + s for _, l, s in segs) - base)
    for off, load, size in segs: img[load - base:load - base + size] = d[0x200 + off:0x200 + off + size]
    return bytes(img), base

class Alloc:
    def __init__(self, ranges): self.r = [[lo, hi, bytearray()] for lo, hi in ranges]; self.lab = {}
    def put(self, b, align=1):
        for s in self.r:
            lo, hi, buf = s
            pad = (-(lo + len(buf))) % align
            if lo + len(buf) + pad + len(b) <= hi:
                buf += b'\0' * pad; a = lo + len(buf); buf += b; return a
        raise SystemExit('slot space full')
    def label(self, s):
        if s not in self.lab:
            a = self.put(enc(s)); self.lab[s] = self.put(struct.pack('>9I', *[a] * 9), 4)
        return self.lab[s]
    def seg(self): return {lo: bytes(buf) for lo, hi, buf in self.r if buf}

# seth/or3 pairs that load each moved table: address -> ((seth_addr, or3_addr, reg), ...). Found once in the
# binutils listing (pair_sites below, re-checked by tools/cfw_tests/gx100_test_sites.py) so that building needs
# no toolchain: only addresses here, the instruction bytes are read and checked from the stock file.
SITES = {
    0x18109818: (
        (0x181a92d0, 0x181a92d4, 0), (0x181a9340, 0x181a9344, 2), (0x181a946c, 0x181a9470, 0),
        (0x181a94cc, 0x181a94d0, 0), (0x181a9524, 0x181a9528, 2), (0x181a9578, 0x181a957c, 2),
        (0x181a9614, 0x181a9618, 0), (0x181a966c, 0x181a9670, 1), (0x181a96a8, 0x181a96ac, 0),
        (0x181a96f0, 0x181a96f4, 2), (0x181a9794, 0x181a9798, 0), (0x181a97d8, 0x181a97dc, 0),
        (0x181a9828, 0x181a982c, 1), (0x181ac6d0, 0x181ac6d4, 9), (0x181ac954, 0x181ac958, 1),
    ),
    0x18109a10: (
        (0x181a7b5c, 0x181a7b60, 8), (0x181a7d04, 0x181a7d08, 0), (0x181a7d38, 0x181a7d3c, 3),
        (0x181a84f4, 0x181a84f8, 3), (0x181a861c, 0x181a8620, 2), (0x181a8810, 0x181a8814, 0),
        (0x181a8998, 0x181a899c, 3), (0x181a8a74, 0x181a8a78, 3), (0x181a8b34, 0x181a8b38, 3),
        (0x181a8be0, 0x181a8be4, 2), (0x181a8cf0, 0x181a8cf4, 0), (0x181a8e98, 0x181a8e9c, 4),
        (0x181a8f70, 0x181a8f74, 0),
    ),
    0x18109a88: (
        (0x181a7864, 0x181a7868, 8), (0x181a7aac, 0x181a7ab0, 1), (0x181a7ae0, 0x181a7ae8, 5),
        (0x181a852c, 0x181a8530, 0), (0x181a8658, 0x181a865c, 1), (0x181a884c, 0x181a8850, 0),
        (0x181a8918, 0x181a891c, 2), (0x181a8aac, 0x181a8ab0, 1), (0x181a8b68, 0x181a8b6c, 4),
        (0x181a8c20, 0x181a8c24, 1), (0x181a8d28, 0x181a8d2c, 0), (0x181a8ebc, 0x181a8ec0, 8),
        (0x181a8f9c, 0x181a8fa0, 8), (0x181a901c, 0x181a9024, 1), (0x181a906c, 0x181a9070, 1),
    ),
    0x18109b18: (
        (0x181a992c, 0x181a9930, 0), (0x181a99d8, 0x181a99dc, 1), (0x181a9b1c, 0x181a9b20, 8),
        (0x181a9bc0, 0x181a9bc4, 2), (0x181a9c48, 0x181a9c4c, 2), (0x181a9cd8, 0x181a9cdc, 8),
        (0x181a9dac, 0x181a9db0, 1), (0x181a9e48, 0x181a9e4c, 8), (0x181a9ec8, 0x181a9ecc, 1),
        (0x181a9f48, 0x181a9f4c, 8), (0x181aa020, 0x181aa024, 2), (0x181aa0a8, 0x181aa0ac, 2),
        (0x181aa134, 0x181aa138, 1), (0x181ad0dc, 0x181ad0e0, 8), (0x181ad370, 0x181ad374, 0),
    ),
    0x18109bb4: (
        (0x181a99b0, 0x181a99b4, 0), (0x181a9af8, 0x181a9afc, 8), (0x181a9b98, 0x181a9b9c, 2),
        (0x181a9c24, 0x181a9c28, 4), (0x181a9cb0, 0x181a9cb4, 0), (0x181a9d88, 0x181a9d8c, 1),
        (0x181a9e1c, 0x181a9e20, 1), (0x181a9ea0, 0x181a9ea4, 8), (0x181a9f24, 0x181a9f28, 8),
        (0x181a9ff8, 0x181a9ffc, 0), (0x181aa07c, 0x181aa080, 1), (0x181aa10c, 0x181aa110, 2),
        (0x181ace44, 0x181ace48, 8), (0x181ad0a4, 0x181ad0a8, 0),
    ),
    0x182d85c9: (
        (0x181a7b2c, 0x181a7b30, 0), (0x181a7d84, 0x181a7d88, 1), (0x181ab1d4, 0x181ab1d8, 0),
        (0x181ac8e0, 0x181ac8f0, 1), (0x181ad024, 0x181ad038, 2), (0x181ad2f8, 0x181ad304, 1),
    ),
    0x182d8580: (
        (0x181a7470, 0x181a7474, 0), (0x181a7c30, 0x181a7c34, 0), (0x181aae8c, 0x181aae94, 8),
        (0x181ac7c4, 0x181ac7c8, 0), (0x181acf08, 0x181acf0c, 0), (0x181ad1dc, 0x181ad1e0, 4),
    ),
    0x182d8586: (
        (0x181a7eb0, 0x181a7eb4, 4),
    ),
}

_DIS = {}
def dis():
    """{addr: text} of the stock code (binutils listing) plus the set of all branch targets."""
    if not _DIS:
        t, br = {}, set()
        for l in open('dis/gx100.s'):
            m = re.match(r'([0-9a-f]{8}):\t(?:[0-9a-f]{2} )+\s*\t(.*)$', l.rstrip('\n'))
            if not m: continue
            t[int(m[1], 16)] = m[2]
            for x in re.findall(r'\bb[a-z]*(?:\.[sl])? [^|]*?(?:0x)?([0-9a-f]{8})\b', m[2]): br.add(int(x, 16))
        _DIS['t'], _DIS['b'] = t, br
    return _DIS['t'], _DIS['b']

def pair_sites(lo_addr, hi_addr):
    """All seth/or3 pairs in the listing whose value lies in [lo_addr, hi_addr): [(seth, or3, reg, value)]."""
    t, _ = dis(); out = []
    for a, s in t.items():
        m = re.match(r'or3 (r\d+|fp|lr),\1,#0x([0-9a-f]+)', s)
        if not m or not (lo_addr & 0xffff) <= int(m[2], 16) < (lo_addr & 0xffff) + (hi_addr - lo_addr): continue
        sa = seth_of(a, m[1])
        if sa and int(re.search(r'#0x([0-9a-f]+)', t[sa])[1], 16) == lo_addr >> 16:
            out.append((sa, a, A.REG[m[1]], (lo_addr & 0xffff0000) | int(m[2], 16)))
    return sorted(out)

def seth_of(oa, reg):
    """Address of the seth that serves the or3 at oa: same register, nothing between touches it, no branch lands between."""
    t, br = dis()
    for back in range(4, 40, 4):
        a = oa - back
        if a + 4 in br: return None
        s = t.get(a, '')
        if re.match(rf'seth {reg},', s): return a
        if re.search(rf'\b{reg}\b', s): return None
    return None

# ---------- stubs ----------
SP, AP = PINS['SETTINGS_PTR'][0], PINS['ADJ_PTR'][0]
def minshut_stub(org, set_off=SET_MINSHUT):
    src = f'''
        li32 r1,#{SP:#x}
        ld r1,@r1
        ldub r2,@({set_off},r1)
        addi r2,#-1
        cmpui r2,#4
        bnc done
        li32 r1,#tvtab
        add r1,r2
        ldub r2,@r1
        li32 r1,#{AP:#x}
        ld r1,@r1
        stb r2,@(128,r1)
        stb r2,@(129,r1)
    done:
        seth r0,#0x1806
        or3 r0,r0,#0xcf94
        jmp lr
        .align 4
    tvtab:
        .byte {','.join(str(t) for t in TV)}
        .align 4
    '''
    return A.asm(src, org)[0]

def rows_stubs(org, curtab):
    """curtab = address of a 0-ended table of MIN. SHUTTER cur addresses."""
    nm = len(MINSHUT_OPTS)
    norm = lambda r, n, l: f'''
        cmpui {r},#{n}
        bc {l}
        ldi {r},#0
    {l}:'''
    src = f'''
    sync:                                   ; settings -> cur in every list; clobbers r0..r3
        li32 r1,#{SP:#x}
        ld r1,@r1
        ldub r3,@({SET_MINSHUT},r1){norm('r3', nm, 's2')}
        addi r3,#1
        li32 r1,#{curtab:#x}
    sl:
        ld r0,@r1
        beqz r0,sd
        stb r3,@(0,r0)
        addi r1,#4
        bra sl
    sd:
        jmp lr
    commitrows:                             ; a cur that differs from settings = changed by the user; clobbers r0..r3
        push lr
        push r4
        push r5
        push r6
        li32 r4,#{SP:#x}
        ld r4,@r4
        ldub r6,@({SET_MINSHUT},r4){norm('r6', nm, 'c2')}
        li32 r1,#{curtab:#x}
    cl:
        ld r0,@r1
        beqz r0,cd
        ldub r2,@(0,r0)
        addi r2,#-1
        cmpui r2,#{nm}
        bnc c4
        beq r2,r6,c4
        stb r2,@({SET_MINSHUT},r4)
    c4:
        addi r1,#4
        bra cl
    cd:
        bl sync
        pop r6
        pop r5
        pop r4
        pop lr
        jmp lr'''
    for i, (_, hi) in enumerate(INIT_HOOKS): src += f'''
    init{i}:
        push lr
        bl sync
        pop lr
        seth r0,#{hi:#x}
        jmp lr'''
    for i, (_, rn, hi) in enumerate(COMMIT_HOOKS): src += f'''
    commit{i}:
        push lr
        bl commitrows
        pop lr
        seth r{rn},#{hi:#x}
        jmp lr'''
    src += f'''
    defaults:                               ; r2 = settings, r1 = 1 (IMG SET NORMAL)
        stb r1,@({SET_IMG},r2)
        ldi r1,#0
        stb r1,@({SET_MINSHUT},r2)
        stb r1,@({SET_DIST},r2)
        ldi r1,#1
        jmp lr
    '''
    return A.asm(src, org)

def option_stubs(org, words):
    """IMG SET and FOCUS stubs. words = address of the 5 x u16 distance words (0 = use adj+0x892)."""
    look_hi = LOOK0 + len(LOOK_OPTS)
    src = f'''
    lookpos:                                ; r3 = IMG SET code not known to stock -> r8 = position
        ldi r8,#1
        cmpui r3,#{LOOK0}
        bc lp1
        cmpui r3,#{look_hi}
        bnc lp1
        mv r8,r3
    lp1:
        jmp lr
    livelook:                               ; r4 = quick popup position -> r3 = code (stock default 5 = SETTING2)
        ldi r3,#5
        cmpui r4,#{LOOK0}
        bc ll1
        cmpui r4,#{look_hi}
        bnc ll1
        mv r3,r4
    ll1:
        jmp lr
    hintguard:                              ; replaces `ld r10,@(40,sp)`; [sp+36] scroll + [sp+52] row = entry index
        ld r3,@(52,sp)
        ld r0,@(36,sp)
        add r3,r0
        cmpui r3,#7
        bnc hg1
        ld r10,@(40,sp)
        bra {PINS['HINT_CONT'][0]:#x}
    hg1:
        bra {PINS['HINT_SKIP'][0]:#x}
    getdist:                                ; r0 = effective distance 1..5; clobbers r0 only
        li32 r0,#{SP:#x}
        ld r0,@r0
        ldub r0,@({SET_DIST},r0)
        addi r0,#-1
        cmpui r0,#5
        bc gd1
        ldi r0,#{DIST_DEFAULT - 1}
    gd1:
        addi r0,#1
        jmp lr
    setfocus:                               ; setter entry after `push r8 ; mv r8,r4`: high nibble = distance
        push lr
        mv r0,r8
        srli r0,#4
        and3 r8,r8,#15
        addi r0,#-1
        cmpui r0,#5
        bnc sf1
        addi r0,#1
        li32 r1,#{SP:#x}
        ld r1,@r1
        stb r0,@({SET_DIST},r1)
    sf1:
        bra {PINS['FOCUS_SET'][0] + 8:#x}
    livefocus:                              ; r3 = position in the 9-entry list -> stock position 1..5; r10 = old focus code
        cmpui r3,#4
        bc lf9
        cmpui r3,#9
        bc lf1
        ldi r3,#5
        bra lf9
    lf1:
        push lr
        bl getdist
        pop lr
        addi r3,#-3
        beq r0,r3,lf2
        ldi r10,#-1
    lf2:
        li32 r1,#{SP:#x}
        ld r1,@r1
        stb r3,@({SET_DIST},r1)
        ldi r3,#4
    lf9:
        ldi r1,#2
        ldi r0,#1
        jmp lr
    snapload4:                              ; replaces `lduh r4,@(2194,r0)`; keeps r1..r3
        push lr
        push r0
        bl getdist
        addi r0,#-1
        slli r0,#1
        li32 r4,#{words:#x}
        add r4,r0
        lduh r4,@r4
        pop r0
        bnez r4,sn1
        lduh r4,@(2194,r0)
    sn1:
        pop lr
        jmp lr
    snapload0:                              ; replaces `lduh r0,@(2194,r0)`; also reached for other focus modes: stock then
        push r4
        li32 r4,#{PINS['FOCUS_MODE'][0]:#x}
        ldub r4,@r4
        addi r4,#-2
        bnez r4,so1
        push lr
        bl snapload4
        pop lr
        mv r0,r4
        pop r4
        jmp lr
    so1:
        pop r4
        lduh r0,@(2194,r0)
        jmp lr'''
    for i, (_, _, cont, rn, mf) in enumerate(FOCUS_CASES):
        src += f'''
    snapcase{i}:                             ; position of the current distance: 4..8 with MF, 3..7 without
        push r0
        bl getdist
        addi r0,#{3 if mf else 2}
        mv r{rn},r0
        pop r0
        bra {cont:#x}'''
    return A.asm(src, org)

# ---------- everything together ----------
def patches(with_looks=True):
    """with_looks=False: menus only, develop hooks left out (IMG SET looks then render as NORMAL); for isolating tests."""
    d, base = flat()
    def w32(a): return struct.unpack_from('>I', d, a - base)[0]
    P = []
    def word(a, new, old=None):
        o = '%08x' % w32(a)
        if old: assert o == old, f'{a:#x}: stock word {o}, expected {old}'
        P.append((a, o, new if isinstance(new, str) else '%08x' % new))
    def byte(a, old, new):
        assert d[a - base] == old, f'{a:#x}: stock byte {d[a - base]}, expected {old}'; P.append((a, '%02x' % old, '%02x' % new))
    def br_to(a, op, tgt, old=None): word(a, A.asm(f'{op} {tgt:#x}', a)[0].hex(), old)
    def is_word(a, w): assert w32(a) == w, f'{a:#x}: stock word {w32(a):08x}, expected {w:08x}'
    def repoint(site, old_v, new_v):
        sa, oa, rn = site
        assert w32(sa) == 0xD0C00000 | rn << 24 | old_v >> 16, f'{sa:#x}: not the seth of {old_v:#x}'
        assert w32(oa) == 0x80E00000 | rn << 24 | rn << 16 | old_v & 0xffff, f'{oa:#x}: not the or3 of {old_v:#x}'
        word(sa, (w32(sa) & 0xffff0000) | new_v >> 16); word(oa, (w32(oa) & 0xffff0000) | new_v & 0xffff)
    pool = Alloc([body(s) for s in SLOT_DATA])
    # ---- moved lists (reserved first, filled once the option arrays exist)
    st = PINS['MENU_STATE'][0]; new_list, curs = {}, []
    for tab, (old, cnt) in LISTS.items():
        assert w32(st + 8 + 4 * tab) == old and d[st + 0x34 + tab - base] == cnt
        extra = 1 if tab in RESTORE_TABS else 0
        assert cnt + extra + 1 != RESTORE_ROW, f'tab {tab}: MIN. SHUTTER would sit on the restore row'
        assert not extra or cnt + 1 == RESTORE_ROW
        new_list[tab] = pool.put(bytes(12 * (cnt + extra + len(NEW_ROWS))), 4)
        curs.append(new_list[tab] + 12 * (cnt + extra) + 9)
    # ---- option arrays
    def stock_opts(a, n): return [w32(a + 4 * i) for i in range(n)]
    img, f5, f4 = stock_opts(OPT_IMG, 7), stock_opts(OPT_F5, 5), stock_opts(OPT_F4, 4)
    dist = [pool.label(n) for n, _ in DISTS]
    arr = lambda v: pool.put(struct.pack(f'>{len(v)}I', *v), 4)
    o_img = arr(img + [pool.label(s) for s in LOOK_OPTS])
    o_f5 = arr(f5[:3] + dist + f5[4:]); o_f4 = arr(f4[:2] + dist + f4[3:])
    swap = {OPT_IMG: (7, o_img, NIMG), OPT_F5: (5, o_f5, NF5), OPT_F4: (4, o_f4, NF4)}
    rows_new = b''
    for title, opts, _ in NEW_ROWS:
        o = arr([pool.label(s) for s in opts]); rows_new += struct.pack('>IIBBBB', pool.label(title), o, len(opts), 0, 0, 0)      # cur 0 = junk until the first init: a commit before it is ignored
    seen = {OPT_IMG: 0, OPT_F5: 0}
    for tab, (old, cnt) in LISTS.items():
        lst = bytearray(d[old - base: old + 12 * cnt - base])
        for i in range(cnt):
            o = struct.unpack_from('>I', lst, 12 * i + 4)[0]
            if o in swap:
                n0, no, nn = swap[o]; assert lst[12 * i + 8] == n0; seen[o] += 1
                struct.pack_into('>I', lst, 12 * i + 4, no); lst[12 * i + 8] = nn
        if tab in RESTORE_TABS:                    # tab 0's own RESTORE DEFAULTS entry
            r0 = LISTS[0][0] + 12 * (RESTORE_ROW - 1) - base; assert d[r0 + 8] == 0, 'restore entry has options'
            lst += d[r0:r0 + 12]
        lst += rows_new
        for r in pool.r:
            if r[0] <= new_list[tab] < r[1]: k = new_list[tab] - r[0]; r[2][k:k + len(lst)] = lst
        word(st + 8 + 4 * tab, new_list[tab]); byte(st + 0x34 + tab, cnt, len(lst) // 12)
    assert seen == {OPT_IMG: 5, OPT_F5: 4}, seen
    # ---- list base references: every pair into a moved list must be its base
    nref = {}
    for tab, (old, cnt) in LISTS.items():
        for site in SITES[old]: repoint(site, old, new_list[tab])
        nref[tab] = len(SITES[old])
    assert nref == {0: 15, 6: 13, 7: 15, 8: 15, 9: 14}, nref
    # ---- FOCUS rows that stay in place, quick popup definitions
    for a, n0 in INPLACE_FOCUS:
        o = {5: OPT_F5, 4: OPT_F4}[n0]; word(a + 4, swap[o][1], '%08x' % o); byte(a + 8, n0, swap[o][2])
    for a, o, n0 in QUICK: word(a, swap[o][1], '%08x' % o); byte(a + 4, n0, swap[o][2])
    # ---- position -> code tables
    t_img, t_f5, t_f4 = pool.put(bytes(IMG_CODES)), pool.put(bytes(FOCUS5)), pool.put(bytes(FOCUS4))
    assert d[IMG_TAB + 1 - base:IMG_TAB + 8 - base] == bytes(IMG_CODES[1:8])
    assert d[F5_TAB + 1 - base:F5_TAB + 6 - base] == bytes([0, 6, 1, 2, 3]) and d[F4_TAB + 1 - base:F4_TAB + 5 - base] == bytes([0, 6, 2, 3])
    for sites, old, new in ((IMG_SITES, IMG_TAB, t_img), (F5_SITES, F5_TAB, t_f5), (F4_SITES, F4_TAB, t_f4)):
        assert sorted(oa for _, oa, _ in SITES[old]) == sorted(sites), hex(old)
        for site in SITES[old]: repoint(site, old, new)
    words = pool.put(struct.pack('>5H', *[w or 0 for _, w in DISTS]), 2)
    curtab = pool.put(struct.pack(f'>{len(curs) + 1}I', *curs, 0), 4)
    # ---- code
    c1, c2 = Alloc([body(SLOT_CODE)]), Alloc([body(SLOT_CODE2)])
    a_ms = body(SLOT_CODE)[0]; c1.put(minshut_stub(a_ms), 4)
    a_cap = a_ms + len(c1.r[0][2])                 # 1/250 at the widest apertures: the program's 1/128 s cap follows the setting
    cb, cl = A.asm(SC.src(SP, SET_MINSHUT, len(MINSHUT_OPTS), 'captab', 0x1845) + f'''
        .align 4
    captab:
        .byte {','.join(str(t) for t in (0,) + TV)}
        .align 4
    ''', a_cap); assert c1.put(cb, 4) == a_cap
    br_to(CAP_HOOK, 'bl', cl['capmax'], 'd0c01845'); br_to(STEP_HOOK, 'bl', cl['capstep'], SC.STEP_OLD)
    a_rows = a_ms + len(c1.r[0][2]); rb, rl = rows_stubs(a_rows, curtab); assert c1.put(rb, 4) == a_rows
    a_opt = body(SLOT_CODE2)[0]; ob, ol = option_stubs(a_opt, words); assert c2.put(ob, 4) == a_opt
    P.append((PINS['SPLICE'][0], 'd0c0180680e0cf94', A.asm(f'bl {a_ms:#x}\nnop', PINS['SPLICE'][0])[0].hex()))
    for i, (a, hi) in enumerate(INIT_HOOKS): br_to(a, 'bl', rl[f'init{i}'], 'd0c0%04x' % hi)
    for i, (a, rn, hi) in enumerate(COMMIT_HOOKS): br_to(a, 'bl', rl[f'commit{i}'], 'd%xc0%04x' % (rn, hi))
    br_to(DEFAULTS_HOOK, 'bl', rl['defaults'], 'a1020028')
    # IMG SET
    for a in IMG_DEFAULT: is_word(a, 0x6801f000); br_to(a, 'bl', ol['lookpos'])              # ldi r8,#1
    is_word(0x1819f3c4, 0x6305f000); br_to(0x1819f3c4, 'bl', ol['livelook'])
    word(0x181ab1b4, 0x80500000 | NIMG + 1, '80500008')                       # quick commit bound: cmpui r0,#8 -> #18
    br_to(0x180b8a1c, 'bra', ol['hintguard'], 'aacf0028')                     # ld r10,@(40,sp)
    # menu popup painter: the 'more' arrow of SETTING2 (entry 7) used the y of the bottom line; with 17 entries the
    # highlighted entry sits on line 4, so use the position struct of SETTING1 (y 147 instead of 179)
    assert w32(0x1815c7bc) == 147 and w32(0x1815c7cc) == 179
    word(0x180d370c, '81e1c7bc', '81e1c7cc')
    # FOCUS
    word(0x181aae54, 0x80500000 | NF5 + 1, '80500006')                        # quick commit bound: cmpui r0,#6 -> #10
    br_to(PINS['FOCUS_SET'][0] + 4, 'bra', ol['setfocus'], '2e7ff000')        # push lr
    for i, (snap, inf, cont, rn, mf) in enumerate(FOCUS_CASES):
        w = w32(snap); assert w >> 16 == 0x6000 | rn << 8 | (4 if mf else 3) and (w >> 8 & 0xff) == 0x7f, hex(snap)
        assert snap + 4 == inf and cont == inf + 4 == snap + ((w & 0xff) << 2), hex(snap)
        br_to(snap, 'bra', ol[f'snapcase{i}'])
        w = w32(inf); assert w == 0x6000f000 | rn << 24 | (5 if mf else 4) << 16, hex(inf)
        word(inf, 0x6000f000 | rn << 24 | (NF5 if mf else NF4) << 16)
    is_word(0x1819eafc, 0x61026001)                                           # ldi r1,#2 -> ldi r0,#1
    br_to(0x1819eafc, 'bl', ol['livefocus'])
    # list without MF: r3 = position + 1 for every position past SPOT (stock: 3 -> 4, else 5)
    is_word(0x1819eae8, 0x63047f05); is_word(0x1819eaec, 0x63057f04)             # ldi r3,#4 / #5
    br_to(0x1819eadc, 'bra', 0x1819eae8)
    word(0x1819eae8, A.asm('add3 r3,r2,#1', 0)[0].hex()); br_to(0x1819eaec, 'bra', 0x1819eafc)
    for a, rn in SNAP_LOADS: br_to(a, 'bl', ol[f'snapload{rn}'], 'a%xb00892' % rn)
    SEG = {}
    for al in (pool, c1, c2): SEG.update(al.seg())
    info = dict(lists=new_list, curs=curs, curtab=curtab, minshut=a_ms, cap=cl, rows=rl, opts=ol, words=words,
                tab_img=t_img, tab_f5=t_f5, tab_f4=t_f4, o_img=o_img, o_f5=o_f5, o_f4=o_f4, looks=bool(with_looks),
                code_len={SLOT_CODE: len(c1.r[0][2]), SLOT_CODE2: len(ob)},
                free={hex(r[0]): r[1] - r[0] - len(r[2]) for a in (pool, c1, c2) for r in a.r})
    if with_looks:
        lp, lseg, _ = LK.build(names=LK.TRIAL)   # str_off=None: full strength
        assert not set(lseg) & set(SEG); P += lp; SEG.update(lseg)
    P.sort()
    assert all(P[i][0] + len(P[i][1]) // 2 <= P[i + 1][0] for i in range(len(P) - 1)), 'overlapping patches'
    assert all(len(o) == len(n) for _, o, n in P)
    return P, SEG, info

if __name__ == '__main__':
    P, SEG, info = patches()
    print(len(P), 'patches;', {hex(k): len(v) for k, v in SEG.items()})
    print({k: v for k, v in info.items() if k in ('free', 'lists', 'code_len')})

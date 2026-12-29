#!/usr/bin/env python3
"""GX100 (fw 1.51) CFW patch generator: SETUP rows "MIN. SHUTTER" + "FILM LOOK" + "LOOK STRENGTH", Min. Shutter AE hook, and (when
tools/gx100_cfw_looks.py is present) the Film Look develop hooks.

patches() -> (P, SEG, info):  P = [(addr, old_hex, new_hex)] stock-verified patches inside loaded segments,
SEG = {addr: bytes} data written into the empty module slots (each slot keeps its own 16-byte stub untouched).
Every GX100 address used is in PINS with its evidence.

MENU (gx100/NOTES.md, results/menu_engine_2026-12-25.txt):
- SETUP list 0x18109cc4 (27 x 12-byte items {title tbl*, option array*, nopt, cur, 0, 0}) is followed directly by
  the menu state 0x18109e08, so the list is MOVED to slot space with three rows appended (rows 28..30 = page 6, the
  last of the 6 pages the page strip 0x180d3f4c supports; 30 rows max, now full). Re-pointed: list word state+48 (0x18109e38, the
  only reference) and the 85 fixed-address `seth r,#0x1810 ; or3 r,r,#lo` row-value sites in init 0x181c8c50 /
  apply 0x181c9838 (each seth serves only its or3; no branch lands between them; all hit item+9). Count byte
  state+62 (0x18109e46) 27 -> 30.
- Popup cursor bound = the row's own nopt (engine 0x180bf188: Down at 0x180bf8f0 needs cur < item+8, Up at
  0x180bfa04 needs cur >= 2), so 5 / 9 / 4 options are bounded by their own counts.
- Init hook 0x181c9248 (`ldi r4,#2 || nop`, reached by both init paths, lr saved at 0x181c8c54): `bl initstub`;
  the stub writes the new rows' cur from settings (v < nopt -> v+1, junk -> 1), then `ldi r4,#2`, returns.
  Saves/restores r0..r3.
- Apply hook 0x181c9f48 (`pop lr -> pop r8`, the function's final pops, not a branch target): `bra applystub`;
  the stub repairs cur outside 1..nopt to 1 (like stock rows), stores settings+0x800/0x801/0x802 = cur-1, keeps r0 (the
  function's return value), then `pop lr ; pop r8 ; jmp lr`.
- Settings bytes +0x800 (Min. Shutter), +0x801 (Film Look), +0x802 (Look Strength: 0 FULL, 1 HIGH, 2 MEDIUM, 3 LOW): stock code's highest settings offset is 462; the
  whole 0x1000 block is loaded/saved with a checksum at +0xffc (0x180287e0 / 0x18028870); zeroed block = Auto/Off/FULL.
MIN. SHUTTER hook: see minshut_stub().
"""
import os, sys, struct, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m32asm as A

PINS = {   # GX100 symbol: (address, evidence)
    'ADJ_PTR':      (0x1806cf8c, '*=0x18011000'),
    'SETTINGS_PTR': (0x1806cf94, '*=0x18015000, size word *0x1806cf98=0x1000'),
    'TV_COPY':      (0x18245f8c, 'copy routine adj+128/129 <- 1109/1110|1126/1127 (emulated both paths)'),
    'SPLICE':       (0x18246124, 'end of the Tv copy; branch target of 0x182460f4/0x18246100'),
    'SETUP_LIST':   (0x18109cc4, '27 items; FORMAT CARD .. CONVERSION LENS; only ref = word 0x18109e38'),
    'MENU_STATE':   (0x18109e08, 'menu state; +48 list ptr (0x18109e38), +62 SETUP count (0x18109e46)'),
    'INIT_HOOK':    (0x181c9248, 'ldi r4,#2 in SETUP init 0x181c8c50 (target of bne at 0x181c8c84)'),
    'APPLY_HOOK':   (0x181c9f48, 'final pop lr/pop r8 of SETUP apply 0x181c9838'),
    'INIT_FN':      (0x181c8c50, 'SETUP init: settings -> row cur (row-value sites)'),
    'APPLY_FN':     (0x181c9838, 'SETUP apply: row cur -> settings'),
}
SET_MINSHUT, SET_LOOK, SET_STRENGTH = 0x800, 0x801, 0x802
TV = (79, 95, 111, 127)

SLOT_CODE = 0x180ac400                     # NOT 0x1807f400: that is section 1, which the camera never loads (NOTES, 'The hang')
SLOT_LIST = 0x180aac00
SLOT_POOL = 0x180ab000
def body(slot): return (slot + 0x10, slot + 0x400)   # keep each slot's 16-byte module stub untouched

GLYPH = {' ': 0x102, '!': 0x103, '&': 0x104, "'": 0x105, '(': 0x106, ')': 0x107, '+': 0x108, '-': 0x109,
         '.': 0x10a, '/': 0x10b, ':': 0x116}
for _k in range(10): GLYPH[str(_k)] = 0x10c + _k
for _k in range(26): GLYPH[chr(65 + _k)] = 0x117 + _k
def enc(s): return b''.join(struct.pack('>H', GLYPH[c]) for c in s) + b'\0'

MINSHUT_OPTS = ['AUTO', '1/30', '1/60', '1/125', '1/250']
# settings+0x801: 0 Off, 1..8 = gx100_cfw_looks.TRIAL order; else Off. (User 2026-12-25: 3 looks, then 8.)
import gx100_cfw_looks as _LKN
LOOK_OPTS = ['OFF'] + [_LKN.LABELS[n] for n in _LKN.TRIAL]     # one label per look, setting order
STRENGTH_OPTS = list(_LKN.STRENGTH_LABELS)     # settings+0x802: 0 FULL (zeroed block = full look) .. 3 LOW
NEW_ROWS = [('MIN. SHUTTER', MINSHUT_OPTS, SET_MINSHUT), ('FILM LOOK', LOOK_OPTS, SET_LOOK),
            ('LOOK STRENGTH', STRENGTH_OPTS, SET_STRENGTH)]     # rows 28..30 = page 6 (30 = the page strip's max)
NROWS = 27 + len(NEW_ROWS)
assert NROWS <= 30
assert all(len(x) <= 8 for x in MINSHUT_OPTS + LOOK_OPTS + STRENGTH_OPTS)   # 11-px font, value column fits 8 glyphs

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
    def __init__(self, ranges): self.r = [[lo, hi, bytearray()] for lo, hi in ranges]
    def put(self, b, align=1):
        for s in self.r:
            lo, hi, buf = s
            pad = (-(lo + len(buf))) % align
            if lo + len(buf) + pad + len(b) <= hi:
                buf += b'\0' * pad; a = lo + len(buf); buf += b; return a
        raise SystemExit('slot space full')
    def label(self, s):
        a = self.put(enc(s)); return self.put(struct.pack('>9I', *[a] * 9), 4)
    def seg(self): return {lo: bytes(buf) for lo, hi, buf in self.r if buf}

def setup_sites(d, base):
    """The 85 (seth_addr, or3_addr, reg, lo) row-value sites in init/apply, re-derived from the image."""
    lo_a, hi_a = PINS['INIT_FN'][0], PINS['APPLY_HOOK'][0] + 8
    out = []
    # `or3 rX,rX,#lo` is one aligned 32-bit word: 0x80E0 | X<<8 | X, lo
    for a in range(lo_a + (-lo_a % 4), hi_a, 4):
        op, lo = struct.unpack_from('>HH', d, a - base)
        x = op & 15
        if op == (0x80E0 | x << 8 | x) and 0x9cc4 <= lo < 0x9e08: out.append((a, f'r{x}', lo))
    sites = []
    for a, r, lo in out:
        rn = int(r[1:])
        for back in (4, 8, 12, 16):
            w = struct.unpack_from('>I', d, a - back - base)[0]
            if (w & 0xFFFF0000) == (0xD0C00000 | rn << 24):            # seth rN,#hi
                if (w & 0xffff) == 0x1810: sites.append((a - back, a, rn, lo))
                break                                                   # other hi: a different address (e.g. 0x180b9cc8 = code)
        else:
            raise SystemExit(f"{a:#x}: no seth {r} within 4 words")
    return sites

def minshut_stub(org, set_off=SET_MINSHUT):
    src = f'''
        li32 r1,#{PINS['SETTINGS_PTR'][0]:#x}
        ld r1,@r1
        ldub r2,@({set_off},r1)
        addi r2,#-1
        cmpui r2,#4
        bnc done
        li32 r1,#tvtab
        add r1,r2
        ldub r2,@r1
        li32 r1,#{PINS['ADJ_PTR'][0]:#x}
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

def init_stub(org, rows):
    """rows = [(cur_addr, set_off, nopt)]: settings byte v -> cur = v+1 if v < nopt else 1. Saves r0..r3."""
    body = ''.join(f'''
        ldub r2,@({so},r1)
        cmpui r2,#{n}
        bnc bad{i}
        addi r2,#1
        bra put{i}
    bad{i}:
        ldi r2,#1
    put{i}:
        li32 r3,#{cur:#x}
        stb r2,@(0,r3)''' for i, (cur, so, n) in enumerate(rows))
    src = f'''
        push r0
        push r1
        push r2
        push r3
        li32 r1,#{PINS['SETTINGS_PTR'][0]:#x}
        ld r1,@r1{body}
        pop r3
        pop r2
        pop r1
        pop r0
        ldi r4,#2
        jmp lr
        .align 4
    '''
    return A.asm(src, org)[0]

def apply_stub(org, rows):
    """cur outside 1..nopt -> 1 (stored back); settings = cur-1, per row. Keeps r0. Ends with the replaced pops + jmp lr."""
    body = ''.join(f'''
        li32 r1,#{cur:#x}
        ldub r2,@(0,r1)
        addi r2,#-1
        cmpui r2,#{n}
        bc ok{i}
        ldi r2,#0
        ldi r3,#1
        stb r3,@(0,r1)
    ok{i}:
        li32 r1,#{PINS['SETTINGS_PTR'][0]:#x}
        ld r1,@r1
        stb r2,@({so},r1)''' for i, (cur, so, n) in enumerate(rows))
    src = f'''{body}
        pop lr
        pop r8
        jmp lr
        .align 4
    '''
    return A.asm(src, org)[0]

def menu_layout():
    d, base = flat()
    n0 = d[PINS['MENU_STATE'][0] + 62 - base]; assert n0 == 27, n0
    assert struct.unpack_from('>I', d, PINS['MENU_STATE'][0] + 48 - base)[0] == PINS['SETUP_LIST'][0]
    pool = Alloc([body(SLOT_LIST), body(SLOT_POOL)])
    new_list = body(SLOT_LIST)[0]
    lst_len = 12 * NROWS
    pool.r[0][2] += bytes(lst_len)                      # reserve the list at the start of SLOT_LIST
    old = PINS['SETUP_LIST'][0]
    lst = bytearray(d[old - base: old + 12 * 27 - base])
    for title, opts, _ in NEW_ROWS:
        t = pool.label(title)
        o = pool.put(struct.pack(f'>{len(opts)}I', *[pool.label(s) for s in opts]), 4)
        lst += struct.pack('>IIBBBB', t, o, len(opts), 1, 0, 0)
    pool.r[0][2][:lst_len] = lst
    return d, base, new_list, pool

def patches(with_looks=None):
    if with_looks is None: with_looks = os.environ.get('GX100_LOOKS', '1') != '0'
    d, base, new_list, pool = menu_layout()
    old = PINS['SETUP_LIST'][0]
    curs = [new_list + 12 * (27 + i) + 9 for i in range(len(NEW_ROWS))]
    rows = [(c, so, len(opts)) for c, (_, opts, so) in zip(curs, NEW_ROWS)]
    cur_ms, cur_fl = curs[0], curs[1]
    P = []
    def w32(a): return struct.unpack_from('>I', d, a - base)[0]
    # list pointer + count
    P.append((PINS['MENU_STATE'][0] + 48, '%08x' % old, '%08x' % new_list))
    P.append((PINS['MENU_STATE'][0] + 62, '1b', '%02x' % NROWS))
    # 85 row-value sites
    sites = setup_sites(d, base)
    assert len(sites) == 85, len(sites)
    for sa, oa, rn, lo in sites:
        tgt = 0x18100000 | lo
        assert (tgt - old) % 12 == 9 and 0 <= (tgt - old) // 12 < 27
        new = new_list + (tgt - old)
        P.append((sa, '%08x' % w32(sa), '%08x' % (0xD0C00000 | rn << 24 | (new >> 16))))
        P.append((oa, '%08x' % w32(oa), '%08x' % ((w32(oa) & 0xffff0000) | (new & 0xffff))))
    # code slot: minshut stub, init stub, apply stub
    code = Alloc([body(SLOT_CODE)])
    a_ms = body(SLOT_CODE)[0]; ms = minshut_stub(a_ms); code.put(ms, 4)
    a_in = a_ms + len(ms); ins = init_stub(a_in, rows); assert code.put(ins, 4) == a_in
    a_ap = a_in + len(ins); aps = apply_stub(a_ap, rows); assert code.put(aps, 4) == a_ap
    P.append((PINS['SPLICE'][0], 'd0c0180680e0cf94', A.asm(f'bl {a_ms:#x}\nnop', PINS['SPLICE'][0])[0].hex()))
    P.append((PINS['INIT_HOOK'][0], '%08x' % w32(PINS['INIT_HOOK'][0]), A.asm(f'bl {a_in:#x}', PINS['INIT_HOOK'][0])[0].hex()))
    assert '%08x' % w32(PINS['INIT_HOOK'][0]) == '6402f000'          # ldi r4,#2 || nop
    assert '%08x' % w32(PINS['APPLY_HOOK'][0]) == '2eef28ef'         # pop lr -> pop r8
    P.append((PINS['APPLY_HOOK'][0], '2eef28ef', A.asm(f'bra {a_ap:#x}', PINS['APPLY_HOOK'][0])[0].hex()))
    SEG = {}; SEG.update(pool.seg()); SEG.update(code.seg())
    info = dict(new_list=new_list, cur_ms=cur_ms, cur_fl=cur_fl, cur_st=curs[2], minshut=a_ms, init=a_in, apply=a_ap)
    if with_looks:
        import gx100_cfw_looks as LK
        r = LK.build(names=LK.TRIAL); lp, lseg = r[0], r[1]
        assert LOOK_OPTS[1:] == [LK.LABELS[n] for n in LK.TRIAL] and len(LOOK_OPTS) == 1 + len(LK.TRIAL)
        P += lp; SEG.update(lseg); info['looks'] = True
    # sanity: no overlapping patches
    spans = sorted((a, a + len(n) // 2) for a, _, n in P)
    assert all(spans[i][1] <= spans[i + 1][0] for i in range(len(spans) - 1)), 'overlapping patches'
    return P, SEG, info

if __name__ == '__main__':
    P, SEG, info = patches()
    print(len(P), 'patches;', {hex(k): len(v) for k, v in SEG.items()}, {k: (hex(v) if isinstance(v, int) else v) for k, v in info.items()})

#!/usr/bin/env python3
"""GX100 (fw 1.51) CFW: Film Look develop hooks (tone LUT + colour matrix). Generator only; tests in
tools/cfw_tests/gx100_test_looks.py. Look data: tools/gx100_looks.py (same 16 looks as the GX200).

  build() -> (code_patches [(addr, old_hex, new_hex)], seg {slot+0x10: body bytes}, labels)
  seg never covers a slot's first 16 bytes (module stub); bodies are <= 0x3f0. 0x180ac010 body = 0x150 zero bytes
  (map, colour buffer, state: run-time RAM).

Look = IMG SET code in force (stock getter 0x181815a8 = settings+40, Normal in the scene modes) - 7: codes 8..17 =
look 1..10 (TRIAL order), every stock code 0..6 or junk = no look ("Off" below). (Until 2026-12-30: settings+0x801.) Every GX100 address used is in PINS with its evidence.
LOOK STRENGTH (user 2026-12-25; REMOVED 2026-12-30, build() now defaults to str_off=None = always FULL; the rest of
this paragraph applies only with str_off=0x802): settings+0x802 0 FULL / 1 HIGH / 2 MEDIUM / 3 LOW = weight w 8/6/4/2
eighths (junk = FULL). Tone: map[v] = (8*curve(v)*w + 8*v*(8-w) + 32) >> 6 (look blended with identity, one rounding;
w = 8 is bit-identical to the old map). Colour: own words 1..12 = (look*w + stock*(8-w) + 4) >> 3, decoded from 12-bit
sign-magnitude into a +2048-biased domain and re-encoded, only for words whose bit is set in the record's u16 blend
mask at +66 (colour looks 0x0FFF; B&W looks 0x0249 = Y coefficients + Y offset, so they stay monochrome); stock = the words the hook has just refreshed from adj (so
the blend aims at this camera's own matrix); routine cblend at CODE2 (0x180ac190, run-time-RAM slot, after the data
+ a 0x30 gap); skipped when w = 8. The "hardware holds" keys LAST_T / LAST_C = look + 32*strength, so a strength-only
change re-sends both. Python models: interp_w(), blend_colour() (tests compare the emulated hardware to them).

TONE hook (tone writer 0x181f58e0, the only caller of driver id 17, pinned below):
  Stock at 0x181f5ac8: `seth r0,#0x182e ; ldub r0,@(-17308,r0)` (r0 = cache 0x182dbc64 = last table index), then
  `beq r0,r9,skip` (r9 = table index 0..6). Replaced by `bl tone ; nop`. The writer pushes lr at entry and pops it
  only at its exit; after 0x181f5ac8 r1..r7 are dead (rewritten before use), r8 = return value (0 unless flushed).
  - Off (look 0 / out of range), or a look while IMG SET is B&W/SEPIA (mono selector 0x1817f144 != 0):
      if the hardware does not hold a look (LAST_T == 0): r0 = cache, return  -> the EXACT stock instructions.
      else: LAST_T = 0, r0 = 0xFF (!= any index) -> stock flushes table r9 and stores the cache = back to stock.
  - Look k: if LAST_T == k and cache == r9: r0 = r9 (stock skip). Else expand the look's 33-point curve to a
    256-byte map, then send LUT[i] = map[stock_table_r9[i]] straight to the hardware: the stub repeats the
    dispatcher's id>=14 sequence (lock byte 0xFF600067 bit 3 set / restored) and handler 17's writes (0x80 ->
    0xF0348803, 1024 words to the base read through the dispatcher's own table 0x182e21cc, 0x41 -> 0xF0348803),
    mapping each stock-table word byte by byte. No 4 KB buffer (no contiguous 4 KB exists once the slot stubs are
    kept). cache = r9, r8 = 0, LAST_T = k, continue at 0x181f5afc. Stock tables are only read. Proven equivalent:
    an identity look gives the same IO state and RAM as the stock flush (test).
  The Off path uses r0..r3 and one stack word.
COLOUR hook (colour writer 0x181f5558, normal path only: reached only when struct+34 == 0, i.e. not B&W/SEPIA, not
  mode 8; Ricoh mono wins):
  Stock at 0x181f55a4: `seth r1,#0x182e ; lduh r1,@(-17314,r1)` (r1 = state 0x182dbc5e, 0 = normal written), then
  `beqz r1,exit`. Replaced by `bl colour ; nop`. r0 = 0 (skip-path return value) is preserved on Off/skip paths.
  - Off: LAST_C == 0 -> r1 = state (stock); else LAST_C = 0, r1 = 1 -> stock rebuilds from adj + flushes, state 0.
  - Look k: LAST_C == k and state == 0 -> r1 = 0 (skip). Else: refresh the stock buffer words 1..12 from adj exactly
    as the stock normal path does (so the stock buffer never goes stale, e.g. for mode 8), build own buffer =
    [stock word 0 (flag), look words 1..12], state = 0, driver(19, own buffer), LAST_C = k, exit via 0x181f57cc.
Space: four 16-byte module-stub segments grown to 0x400; the 16 stock bytes (nop/jmp lr stub + id words) stay at
each slot start, as the GX200 CFW does. 0x180ab410 code; 0x180ab810 looks 1-8, 0x180abc10 looks 9-16 (record =
33 x u16 curve + 2 pad + 13 x u32 colour = 120 B, colour at +68); 0x180ac010 map (256) + colour buffer (52) + state; 0x180ac190 colour-strength routine.
0x180ac400 / 0x180ac800 / 0x180acc00 are NOT used.
"""
import os, sys, re, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m32asm as A
import gx100_looks as LK

PINS = {
    'LOCK':         (0xFF600067, 'dispatcher 0x182a6e24: ld24 0x9fff99/neg; ids>=14 set bit 3 around the handler'),
    'TBL2_17':      (0x182e21cc, 'dispatcher arg table 0x182e2188[17] = 0x182d5e2c (*=0xF0349000), read by handler 17'),
    'LUTCTL':       (0xF0348803, 'handler 0x182a7780: 0x80 before, 0x41 after the 1024 LUT words'),
    'SETTINGS_PTR': (0x1806cf94, 'xmap GX200 0x2007f390 x139; *=0x18015000, size *0x1806cf98=0x1000'),
    'ADJ_PTR':      (0x1806cf8c, 'xmap GX200 0x2007f388 x326; colour writer reads adj+3248.. through it'),
    'TONE_SITE':    (0x181f5ac8, 'tone writer 0x181f58e0: cache load before `beq r0,r9` (stock bytes checked)'),
    'TONE_CONT':    (0x181f5afc, 'tone writer: `beqz r0` result check after the stock cache store'),
    'TONE_CACHE':   (0x182dbc64, 'refs: load @(-17308) 0x181f5acc, store 0x181f5af4 (tone writer only; other #0xbc64 hits are 0x1802bc64 code)'),
    'TONE_TABLES':  (0x182c8734, 'only code ref 0x181f5adc; 6 monotone 4 KB LUTs (+0x1000*k), index 0..6'),
    'DRIVER':       (0x182a6e24, 'dispatcher (id, data); id 17 handler 0x182a7780 copies 1024 words synchronously'),
    'STYLE_GET':    (0x181815a8, 'IMG SET in force: settings+40, or 1 (Normal) in the scene modes; stock develop reads it'),
    'MONO_SEL':     (0x1817f144, 'settings+40 -> 1 B&W / 2 SEPIA / 0; capture builder stores it as struct+34'),
    'COL_SITE':     (0x181f55a4, 'colour writer 0x181f5558 normal path: state load before `beqz r1,exit`'),
    'COL_EXIT':     (0x181f57cc, 'colour writer exit `pop lr -> jmp lr`'),
    'COL_STATE':    (0x182dbc5e, 'u16 state: 0 normal, 128 B&W, 129 SEPIA, 255 mode 8 (writer only)'),
    'COL_BUF1':     (0x182dbd70, 'COL_BUF word 1: colour writer 0x181f55c0 stores the first adj coefficient there'),
    'COL_BUF':      (0x182dbd6c, 'stock 13-word buffer; words 1..12 = adj+3248+4k (lduh) on the normal path'),
}
TONE_OLD = 'd0c0182ea090bc64'          # seth r0,#0x182e ; ldub r0,@(-17308,r0)
COL_OLD = 'd1c0182ea1b1bc5e'           # seth r1,#0x182e ; lduh r1,@(-17314,r1)

SLOTS = [0x180ab400, 0x180ab800, 0x180abc00, 0x180ac000]      # each keeps its 16 stock bytes (module stub + ids)
HDR = 0x10
CODE = 0x180ab400 + HDR                 # code, up to 0x180ab800
REC1, REC2 = 0x180ab800 + HDR, 0x180abc00 + HDR
REC = 120                               # 33 x u16 curve (66) + u16 blend mask + 13 x u32 colour (52); word aligned
MASKOFF = 66
COLOFF = 68
MAPBUF = 0x180ac000 + HDR               # 256-byte map (runtime)
CBUF = MAPBUF + 0x100                   # 52-byte own colour buffer (runtime, word aligned)
STATE = MAPBUF + 0x140                  # LAST_T, LAST_C (0 in the file = hardware holds stock)
CODE2 = MAPBUF + 0x180                  # colour-strength blend routine: same slot, after the run-time data + 0x30 gap
STRENGTH_W = (8, 6, 4, 2)               # settings+0x802: 0 FULL, 1 HIGH, 2 MEDIUM, 3 LOW (eighths); junk = FULL
STRENGTH_LABELS = ('FULL', 'HIGH', 'MEDIUM', 'LOW')
def weight(s): return STRENGTH_W[s] if 0 <= s < len(STRENGTH_W) else 8
LOCK = 0xFF600067                       # dispatcher lock byte (ld24 0x9fff99 ; neg)
TBL2_17 = 0x182e21cc                    # dispatcher arg table 0x182e2188 + 4*17 -> 0x182d5e2c -> 0xF0349000
LUTCTL = 0xF0348803                     # handler 17: 0x80 before the 1024 words, 0x41 after

# ---------- curve fit (33 x u16, points at v = 0, 8, .., 256) ----------
def interp(p, v):
    k, f = v >> 3, v & 7
    return (p[k] * (8 - f) + p[k + 1] * f + 4) >> 3

MASK_ALL = 0x0FFF                       # bit i = colour word i+1 may be blended toward stock at strength < FULL
MASK_MONO = 0x0249                      # B&W looks: Y coefficients (words 1, 4, 7) + Y offset (10) only; Cb/Cr words
                                        # stay at the look's 0, so every strength stays monochrome (user 2026-12-25)
def blend_mask(name):
    return MASK_MONO if dict((n, c) for n, _, c in LK.LOOKS + LK.STYLE_LOOKS)[name].get('mono') else MASK_ALL

def interp_w(p, v, w):
    """Tone value the hook sends at strength w/8: look curve (unrounded, x8) blended with identity, one rounding.
    w = 8 gives exactly interp()."""
    k, f = v >> 3, v & 7
    return ((p[k] * (8 - f) + p[k + 1] * f) * w + v * 8 * (8 - w) + 32) >> 6

def _dec(x): return 2048 - (x & 0x7ff) if x & 0x800 else 2048 + (x & 0x7ff)    # 12-bit sign-magnitude -> biased
def _enc(b): return b - 2048 if b >= 2048 else 0x800 | (2048 - b)
def blend_colour(look, stock, w, mask=MASK_ALL):
    """Own colour buffer at strength w: word 0 = stock flag, words 1..12 = (look*w + stock*(8-w) + 4) >> 3 in the
    biased domain (sign-magnitude decoded) where mask bit (i-1) is set, else the look word. w = 8 -> look words."""
    L = struct.unpack('>13I', look); S = struct.unpack('>13I', stock)
    if w == 8: return struct.pack('>13I', S[0], *L[1:])
    return struct.pack('>13I', S[0], *[_enc((_dec(l) * w + _dec(st) * (8 - w) + 4) >> 3) if mask >> i & 1 else l
                                        for i, (l, st) in enumerate(zip(L[1:], S[1:]))])

def fit(m):
    """Points start at the sampled map values; then coordinate descent on each point (+-3) minimises the max
    error over the two segments it touches (ties: smaller sum of errors). The endpoint (v = 256) is free."""
    q = [m[8 * k] for k in range(32)] + [min(300, m[255] + (m[255] - m[248]) // 7)]
    def seg_err(q, k):                      # errors of the segments that use point k
        vs = range(max(0, 8 * (k - 1)), min(256, 8 * (k + 1)))
        e = [abs(interp(q, v) - m[v]) for v in vs]
        return (max(e), sum(e))
    for _ in range(20):
        changed = False
        for k in range(33):
            best = (seg_err(q, k), q[k])
            for d in (-3, -2, -1, 1, 2, 3):
                t = q[k] + d
                if t < 0 or t > 300: continue
                q2 = q[:]; q2[k] = t
                if max(interp(q2, v) for v in range(max(0, 8 * (k - 1)), min(256, 8 * (k + 1)))) > 255: continue
                e = seg_err(q2, k)
                if e < best[0]: best = (e, t)
            if best[1] != q[k]: q[k] = best[1]; changed = True
        if not changed: break
    return q, max(abs(interp(q, v) - m[v]) for v in range(256))

# Looks on the camera, in IMG SET order. User: emulsion names only (2026-12-25: started with
# Velvia 50 / Portra 400 / Tri-X 400, then asked for more). Grouped: slide, colour negative, black and white.
# 2026-12-30: Acros out, Hi-Contrast / Positive / Negative in . Look k (1..10) = IMG SET code 7 + k.
TRIAL = ('Velvia 50', 'Provia 100F', 'Ektar 100', 'Portra 400', 'Gold 200', 'Tri-X 400', 'HP5 Plus', 'Hi-Contrast', 'Positive', 'Negative')
LABELS = {'Velvia 50': 'VELVIA50', 'Provia 100F': 'PROVIA', 'Ektar 100': 'EKTAR100', 'Portra 400': 'PORTRA',
          'Gold 200': 'GOLD200', 'Tri-X 400': 'TRI-X400', 'HP5 Plus': 'HP5 PLUS', 'Hi-Contrast': 'HI-CONTR', 'Positive': 'POSITIVE', 'Negative': 'NEGATIVE'}

def selected(names=None):
    all_ = LK.build()
    if not names: return all_
    by = {n: (n, m, c) for n, m, c in all_}
    missing = [n for n in names if n not in by]
    assert not missing, f'unknown looks {missing}'
    return [by[n] for n in names]

def records(identity=False, names=None):
    """identity=True (TEST ONLY): every look = identity map + stock colour, to prove the streamed flush and the
    colour path reproduce the stock hardware state exactly."""
    out = []
    sel = selected(names)
    looks = [(n, bytes(range(256)), LK.STOCK_COLOUR) for n, _, _ in sel] if identity else sel
    for name, m, col in looks:
        q, err = fit(m)
        assert err <= 1, (name, err)
        out.append(struct.pack('>33HH', *q, blend_mask(name)) + col)
        assert len(out[-1]) == REC
    return out

# ---------- assembler front end: adds sub / ldh (encodings checked by objdump in the test) ----------
R = A.REG
def pre(src):
    lines = []
    for l in src.splitlines():
        s = l.split(';')[0].strip()
        m = re.match(r'sub (\w+),(\w+)$', s)
        if m: lines.append('.byte ' + ','.join(str(b) for b in struct.pack('>HH', 0x0020 | R[m[1]] << 8 | R[m[2]], 0x7000))); continue
        lines.append(l)
    return '\n'.join(lines)

STYLE_BASE = 8                          # IMG SET codes 8.. = looks (stock codes are 0..6)
def code(nlook=16, str_off=None, style_base=STYLE_BASE):
    assert 1 <= nlook <= 16
    c2 = code2(style_base)[1]
    P = {k: v[0] for k, v in PINS.items()}
    lt, lc = STATE, STATE + 1
    # str_off None (the shipped build): strength is always FULL, whatever an older build left at settings+0x802
    load = lambda r: f'ldi {r},#0' if str_off is None else f'ldub {r},@({str_off},r1)'
    src = f'''
; ===================== TONE (entered by bl from 0x181f5ac8; r9 = table index) =====================
tone:
    push lr
    bl {c2['getlook']:#x}                ; r2 = look - 1 (clobbers r0, r1)
    pop lr
    cmpui r2,#{nlook}
    bc t_look
t_off:
    li32 r1,#{lt:#x}
    ldub r2,@r1
    beqz r2,t_stock
    ldi r2,#0
    stb r2,@r1
    ldi r0,#255
    jmp lr
t_stock:
    seth r0,#0x182e
    ldub r0,@(-17308,r0)
    jmp lr
t_look:
    push lr
    push r2
    li32 r0,#{P['MONO_SEL']:#x}
    jl r0
    pop r2
    pop lr
    bnez r0,t_off
    addi r2,#1                ; look k
    li32 r1,#{P['SETTINGS_PTR']:#x}
    ld r1,@r1
    {load('r3')}   ; strength 0..3, junk -> 0 (FULL)
    cmpui r3,#4
    bc t_sok
    ldi r3,#0
t_sok:
    slli r3,#5
    add r3,r2                 ; key = k + 32*strength (never 0)
    li32 r1,#{lt:#x}
    ldub r0,@r1
    bne r0,r3,t_build
    seth r0,#0x182e
    ldub r0,@(-17308,r0)
    bne r0,r9,t_build
    mv r0,r9
    jmp lr
t_build:
    stb r3,@r1
    mv r0,r3
    srli r0,#5
    slli r0,#1
    ldi r8,#8
    sub r8,r0                 ; r8 = weight w = 8 - 2*strength (r8 is rewritten before the writer resumes)
    mv r4,r2
    bl recptr                 ; r4 = record address of look r2
    li32 r5,#{MAPBUF:#x}
    ldi r6,#0
t_map:
    mv r0,r6
    srli r0,#3
    slli r0,#1
    add r0,r4
    lduh r1,@r0
    lduh r2,@(2,r0)
    and3 r3,r6,#7
    mul r2,r3
    ldi r7,#8
    sub r7,r3
    mul r1,r7
    add r1,r2                 ; r1 = 8 x curve value
    mul r1,r8
    ldi r7,#8
    sub r7,r8
    mul r7,r6
    slli r7,#3
    add r1,r7
    addi r1,#32
    srli r1,#6                ; (8c*w + 8v*(8-w) + 32) >> 6; w = 8: (8c + 4) >> 3 as before
    mv r0,r5
    add r0,r6
    stb r1,@r0
    addi r6,#1
    cmpui r6,#256
    bc t_map
; driver(17) streamed: dispatcher 0x182a6e24 id>=14 lock, handler 0x182a7780 write sequence, words mapped on the fly
    li32 r1,#{LOCK:#x}
    ldub r8,@r1
    ldub r0,@r1
    or3 r0,r0,#8
    and3 r8,r8,#8
    stb r0,@r1
    li32 r0,#{TBL2_17:#x}
    ld r6,@r0
    li32 r1,#{LUTCTL:#x}
    ldi r2,#-128
    stb r2,@r1
    li32 r4,#{P['TONE_TABLES']:#x}
    mv r0,r9
    slli r0,#12
    add r4,r0
    ldi r3,#0
t_lut:
    ld r7,@r4
    mv r0,r7
    srli r0,#24
    add r0,r5
    ldub r2,@r0
    slli r2,#8
    mv r0,r7
    srli r0,#16
    and3 r0,r0,#255
    add r0,r5
    ldub r0,@r0
    or r2,r0
    slli r2,#8
    mv r0,r7
    srli r0,#8
    and3 r0,r0,#255
    add r0,r5
    ldub r0,@r0
    or r2,r0
    slli r2,#8
    and3 r0,r7,#255
    add r0,r5
    ldub r0,@r0
    or r2,r0
    ld r1,@r6
    add r1,r3
    st r2,@r1
    addi r4,#4
    addi r3,#4
    cmpui r3,#4096
    bc t_lut
    li32 r1,#{LUTCTL:#x}
    ldi r0,#65
    stb r0,@r1
    ldi r0,#-9
    or r8,r0
    li32 r1,#{LOCK:#x}
    ldub r0,@r1
    and r0,r8
    stb r0,@r1
    ldi r0,#0                 ; dispatcher result on success
    li32 r1,#{P['TONE_CACHE']:#x}
    stb r9,@r1
    mv r8,r0
    li32 r1,#{P['TONE_CONT']:#x}
    jmp r1
; ===================== COLOUR (entered by bl from 0x181f55a4; r0 = 0 must survive Off/skip) =====================
colour:
    push lr
    bl {c2['getlook']:#x}
    pop lr
    mv r3,r2
    ldi r0,#0                 ; the writer's skip-path return value
    cmpui r3,#{nlook}
    bc c_look
    li32 r2,#{lc:#x}
    ldub r3,@r2
    beqz r3,c_stock
    ldi r3,#0
    stb r3,@r2
    ldi r1,#1
    jmp lr
c_stock:
    seth r1,#0x182e
    lduh r1,@(-17314,r1)
    jmp lr
c_look:
    addi r3,#1
    li32 r1,#{P['SETTINGS_PTR']:#x}
    ld r1,@r1
    {load('r1')}   ; strength 0..3, junk -> 0 (FULL)
    cmpui r1,#4
    bc c_sok
    ldi r1,#0
c_sok:
    slli r1,#5
    add r3,r1                 ; key = k + 32*strength
    li32 r2,#{lc:#x}
    ldub r1,@r2
    bne r1,r3,c_build
    seth r1,#0x182e
    lduh r1,@(-17314,r1)
    bnez r1,c_build
    ldi r1,#0
    jmp lr
c_build:
    stb r3,@r2
    mv r5,r3
    srli r5,#5
    slli r5,#1
    ldi r6,#8
    sub r6,r5                 ; r6 = weight w (kept through the copy loop)
    and3 r4,r3,#31
    bl recptr
    add3 r4,r4,#{COLOFF}            ; look colour words (word aligned)
    li32 r1,#{P['ADJ_PTR']:#x}
    ld r1,@r1
    add3 r1,r1,#3248          ; adj+3248+4k (lduh)
    li32 r2,#{P['COL_BUF']:#x}
    li32 r3,#{CBUF:#x}
    ld r0,@r2                 ; word 0 = stock flag (written by the writer before this point)
    st r0,@r3
    ldi r7,#12
c_copy:
    addi r2,#4
    addi r3,#4
    addi r4,#4
    lduh r0,@r1
    st r0,@r2                 ; stock buffer word, exactly as the stock normal path
    ld r0,@r4
    st r0,@r3                 ; own buffer word = look word
    addi r1,#4
    addi r7,#-1
    bnez r7,c_copy
    ldi r0,#8
    beq r6,r0,c_full
    lduh r1,@({MASKOFF - (COLOFF + 48)},r4)   ; r4 = record + COLOFF + 48 after the loop -> record + MASKOFF = blend mask
    bl {c2['cblend']:#x}            ; blend own words 1..12 toward the stock words (just refreshed from adj)
c_full:
    li32 r1,#{P['COL_STATE']:#x}
    ldi r0,#0
    sth r0,@r1
    ldi r4,#19
    li32 r5,#{CBUF:#x}
    li32 r0,#{P['DRIVER']:#x}
    jl r0
    li32 r1,#{P['COL_EXIT']:#x}
    jmp r1
; ===================== recptr: r4 = look 1..16 -> r4 = record address (clobbers r0, r1) =====================
recptr:
    addi r4,#-1
    mv r0,r4
    srli r0,#3
    slli r0,#10
    li32 r1,#{REC1:#x}
    add r0,r1
    and3 r4,r4,#7
    ldi r1,#{REC}
    mul r4,r1
    add r4,r0
    jmp lr
'''
    b, labels = A.asm(pre(src), CODE)
    assert CODE + len(b) <= 0x180ab800, f'code {len(b)} B overflows slot 0x180ab400'
    return b, labels

def code2(style_base=STYLE_BASE):
    """cblend (r6 = w 2..6, r1 = blend mask, bit i = word i+1): own buffer words 1..12 = blend(look, stock buffer
    word) where the bit is set, else left = look word. Clobbers r0..r5, r7."""
    src = f'''
cblend:
    li32 r2,#{PINS['COL_BUF'][0] + 4:#x}
    li32 r3,#{CBUF + 4:#x}
    ldi r7,#12
cb_loop:
    and3 r0,r1,#1
    srli r1,#1
    beqz r0,cb_next           ; masked: keep the look word (B&W looks: Cb/Cr stay 0)
    ld r0,@r2
    and3 r4,r0,#2047
    and3 r0,r0,#2048
    beqz r0,cb_p1
    ldi r0,#2048
    sub r0,r4
    mv r4,r0
    bra cb_d1
cb_p1:
    or3 r4,r4,#2048
cb_d1:
    ld r0,@r3
    and3 r5,r0,#2047
    and3 r0,r0,#2048
    beqz r0,cb_p2
    ldi r0,#2048
    sub r0,r5
    mv r5,r0
    bra cb_d2
cb_p2:
    or3 r5,r5,#2048
cb_d2:
    mul r5,r6
    ldi r0,#8
    sub r0,r6
    mul r4,r0
    add r5,r4
    addi r5,#4
    srli r5,#3
    ldi r0,#2048
    cmpu r5,r0
    bc cb_neg
    sub r5,r0
    bra cb_st
cb_neg:
    sub r0,r5
    or3 r5,r0,#2048
cb_st:
    st r5,@r3
cb_next:
    addi r2,#4
    addi r3,#4
    addi r7,#-1
    bnez r7,cb_loop
    jmp lr
; getlook: r2 = IMG SET code in force - {style_base} (>= nlook unsigned = no look); clobbers r0, r1
getlook:
    push lr
    li32 r0,#{PINS['STYLE_GET'][0]:#x}
    jl r0
    pop lr
    mv r2,r0
    addi r2,#-{style_base}
    jmp lr
'''
    b, labels = A.asm(pre(src), CODE2)
    assert CODE2 + len(b) <= 0x180ac400
    return b, labels

def stock_headers():
    import gx100_emu as G
    h = {l: b for l, b in G.fw_segments() if l in SLOTS}
    for l in SLOTS: assert len(h[l]) == HDR, hex(l)
    return h

def build(cache=None, identity=False, names=None, str_off=None, style_base=STYLE_BASE):
    """names: subset of look names in order (e.g. TRIAL); IMG SET code STYLE_BASE.. = look 1.., anything else = no look."""
    nlook = len(selected(names))
    """cache: override TONE_CACHE (mutation testing only)."""
    if cache is not None: PINS['TONE_CACHE'] = (cache, 'MUTATION')
    try:
        c, labels = code(nlook, str_off, style_base)
    finally:
        if cache is not None: PINS['TONE_CACHE'] = (0x182dbc64, 'restored')
    recs = records(identity, names)
    s1 = b''.join(recs[:8]); s2 = b''.join(recs[8:])
    seg = {}                                   # only slots actually used are listed                                   # keyed at slot + 0x10: the 16 stub bytes are never part of the output
    for base, body in ((0x180ab400, c), (0x180ab800, s1), (0x180abc00, s2), (0x180ac000, bytes(CODE2 - MAPBUF) + code2(style_base)[0])):
        if not body: continue                  # trial build: slot 0x180abc00 not needed
        assert len(body) <= 0x400 - HDR, (hex(base), len(body))
        seg[base + HDR] = body
    labels = dict(labels, **code2(style_base)[1])
    bl_t = A.asm(f'bl {labels["tone"]:#x}\nnop', PINS['TONE_SITE'][0])[0]
    bl_c = A.asm(f'bl {labels["colour"]:#x}\nnop', PINS['COL_SITE'][0])[0]
    patches = [(PINS['TONE_SITE'][0], TONE_OLD, bl_t.hex()), (PINS['COL_SITE'][0], COL_OLD, bl_c.hex())]
    return patches, seg, labels

if __name__ == '__main__':
    p, s, lab = build()
    print('patches', [(hex(a), o, n) for a, o, n in p])
    print('code bytes', len(A.asm(pre(''), 0)[0]), {k: hex(v) for k, v in lab.items()})
    for r in records()[:1]: print(r.hex())

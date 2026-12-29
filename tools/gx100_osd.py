#!/usr/bin/env python3
"""GX100 (fw 1.51) OSD text with the camera's own painter in the M32R simulator (run from m32r-cam/work).

DrawText 0x180afe78(r4 = layer n, r5 = text struct). Layer n surface = 0x183756dc + (n-1)*0xa8c0: 4 bpp,
180 bytes per line (360 x 240), high nibble = left pixel. Text struct (as built by the menu row painter
0x180d3b04): {u16 x; u16 y; u8 mode @4; char *s @8; u16 @12; colour bytes @13/@15/@17/@19}. Mode 2/7 = 1-byte
font (0x180b03c0), anything else = 2-byte glyph codes (0x180b14e0), e.g. menu labels (mode 1).
Strings: 2-byte big-endian glyph codes ended by ONE 0x00 byte."""
import os, sys, struct, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gx100_emu as G

DRAW = 0x180afe78
W, H, STRIDE = 360, 240, 180
def LAYER(n): return 0x183756dc + (n - 1) * 0xa8c0
TXT, STR = 0x18780000, 0x18790000

# Boot-time glyph layout: 0x180ae100 (font/icon init, run once at boot) fills the per-glyph bitmap offsets in
# the descriptor tables 0x1810e864 / 0x1810f864 (the image holds placeholders, mostly 10000, so icons drew noise).
# Its offset loops 0x180ae248..0x180ae54c (2-byte label font tables 0x1810fdf4.., then icons) make no calls; the tail (0x180ad96c etc.) hangs in the simulator, so
# we enter at the loop and return at 0x180ae54c. Every paint below runs this first.
GLYPH_INIT, GLYPH_INIT_RET = 0x180ae248, (0x180ae54c, 'd0c0180a', '1fcef000')
def _init(code): return [GLYPH_INIT_RET] + list(code or [])
INIT_SEQ = [(GLYPH_INIT, {})]

def render(items, layer=2, pokes=None, code=None):
    """items: [(x, y, s_addr_or_bytes, mode, (c13, c15, c17, c19))]. Returns W*H list of 4-bit pixel values."""
    pk = dict(pokes or {}); seq = []; sp = STR
    for i, (x, y, s, mode, cols) in enumerate(items):
        if isinstance(s, (bytes, bytearray)):
            pk[sp] = bytes(s) + b'\0\0'; addr = sp; sp += (len(s) + 4 + 3) & ~3
        else: addr = s
        st = bytearray(24); struct.pack_into('>HHB', st, 0, x, y, mode); struct.pack_into('>I', st, 8, addr)
        for off, c in zip((13, 15, 17, 19), cols): st[off] = c
        pk[TXT + 32 * i] = bytes(st); seq.append((DRAW, {4: layer, 5: TXT + 32 * i}))
    ram, _ = G.call(0, seq=INIT_SEQ + seq, pokes=pk, code=_init(code), allow_print=True, timeout=180)
    return unpack(ram, layer), ram

def unpack(ram, layer):
    o = LAYER(layer) - G.RAM_LO; fb = ram[o:o + STRIDE * H]; px = []
    for b in fb: px += [b >> 4, b & 15]
    return px

# OSD palette = the firmware's own table 0x1810d13c (32 x u32 0x0ARRGGBB, A = 0 transparent), copied to the OSD
# palette RAM 0x183752b4 by 0x180ade90 (entry setter 0x180ade64). Entry 15 is overridden at run time only by 0x180c2974 (RGB from 0x18395a60). Index 0 is
# transparent: drawn as a dark live-view stand-in.
LIVE = (68, 70, 71)          # stand-in for the live view behind transparent pixels (grey, as in a real GX100 photo)
# OSD palette = what the camera has loaded when a menu is up. Boot loads the base table 0x1810d13c (0x180ade90);
# the menu code then calls the colour-scheme loader 0x180b2490 with scheme 2 (all calls from the menu painters
# 0x180d0000.. pass 2), which rewrites entries 1..15 from the scheme tables at 0x18110ea8.. through the setter
# 0x180ade08 (which also trims each channel by 10). Entry format 0xAARRGGBB, A = opacity in eighths (8 opaque,
# 4 = 50 %, 0 transparent). Checked against a photo of a real GX100 menu (yellow cursor #f5f5b9, amber marker).
# Both functions run here in the simulator and the result is read back from palette RAM 0x183752b4.
MENU_SCHEME = 6              # SETUP: the menu commit path 0x180d4b18 loads scheme 6 (shooting tabs: 5, or 7 on tab 5)
def fw_palette_rgba(scheme=MENU_SCHEME):
    ram, _ = G.call(0, seq=[(0x180ade90, {}), (0x180b2490, {4: scheme})], allow_print=True, timeout=120, os_stub=True)
    out = {}
    for i in range(16):
        w = struct.unpack_from('>I', ram, 0x183752b4 - G.RAM_LO + 4 * i)[0]
        out[i] = ((w >> 16) & 255, (w >> 8) & 255, w & 255, min(8, w >> 24))
    return out
PALA = fw_palette_rgba()
def _over(c, a, under): return tuple(round((a * c[k] + (8 - a) * under[k]) / 8) for k in range(3))
PAL = {i: _over(c[:3], c[3], LIVE) for i, c in PALA.items()}    # flat version, over the live-view stand-in

# ---- menu background: a 320x240 JPEG in the image, on the video plane behind the OSD (navy panel, grey border,
# tab boxes with camera / playback / wrench icons). The menu commit path 0x180d4aa4 picks the id: shooting tabs
# (kind 1) -> table 0x1815c8e4[tab]; SETUP -> 8 if tab == 5 (opened from playback) else 2. 0x180b2ef8(id) maps the
# id through the jump table 0x180fa4a4 to 'seth r8 / or3 r8' = the JPEG address. Decoded with ffmpeg and stretched
# 320 -> 360 wide (both planes span the full LCD width).
_BG = {}
def menu_bg_id(kind, tab):
    d, base = G.flat()
    if kind == 1: return d[0x1815c8e4 - base + tab]
    return 8 if tab == 5 else 2
def menu_bg(kind=2, tab=0):
    import subprocess
    bid = menu_bg_id(kind, tab)
    if bid in _BG: return _BG[bid]
    d, base = G.flat()
    off = struct.unpack_from('>h', d, 0x180fa4a4 - base + 2 * (bid - 1))[0]; t = 0x180b2f34 + off - base
    lo = struct.unpack_from('>H', d, t + 6)[0]
    assert d[t:t + 2] == b'\xd8\xc0' and d[t + 4:t + 6] == b'\x88\xe8', f'bg id {bid}: not a JPEG pointer case'
    a = (struct.unpack_from('>H', d, t + 2)[0] << 16) | lo
    o = a - base; assert d[o:o + 3] == b'\xff\xd8\xff', hex(a)
    jpg = d[o: d.index(b'\xff\xd9', o) + 2]
    raw = subprocess.run(['ffmpeg', '-loglevel', 'error', '-i', '-', '-vf', f'scale={W}:{H}', '-f', 'rawvideo',
                          '-pix_fmt', 'rgb24', '-'], input=jpg, capture_output=True, check=True).stdout
    assert len(raw) == W * H * 3
    _BG[bid] = [tuple(raw[3 * k: 3 * k + 3]) for k in range(W * H)]
    return _BG[bid]
def to_png(path, px, scale=2, pal=None, bg=None):
    """bg: W*H RGB list (e.g. menu_bg()) shown through transparent / translucent pixels; else the live stand-in."""
    pal = pal or {}
    rows = []
    for y in range(H * scale):
        r = bytearray(b'\0')
        for x in range(W * scale):
            v = px[(y // scale) * W + x // scale]
            if v in pal: r += bytes(pal[v])
            elif bg is not None and y // scale < len(bg) // W:
                c = PALA[v]; r += bytes(_over(c[:3], c[3], bg[(y // scale) * W + x // scale]))
            else: r += bytes(PAL[v])
        rows.append(bytes(r))
    def ch(t, b): return struct.pack('>I', len(b)) + t + b + struct.pack('>I', zlib.crc32(t + b) & 0xffffffff)
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', W * scale, H * scale, 8, 2, 0, 0, 0))
                          + ch(b'IDAT', zlib.compress(b''.join(rows))) + ch(b'IEND', b''))

def fw_str(addr):
    d, base = G.flat(); o = addr - base; e = o
    while d[e] != 0: e += 2
    return d[o:e]

# ---- menus (state struct 0x18109e08: [0] tab, [1] kind (1 shooting tabs, 2 SETUP), +4.. list ptr table,
#      +0x34.. row counts (SETUP count = +62), +63 page, +64 cursor (1-based), +65 popup cursor, +66 popup mode)
MENU_STATE, MENU_PAINT, LANG = 0x18109e08, 0x180d3210, 0x181252ec

def menu(kind, tab, cursor, popup=0, popcur=1, lang=1, layer=2, code=None, pokes=None, state=None):
    d, base = G.flat()
    st = bytearray(state if state is not None else d[MENU_STATE - base: MENU_STATE - base + 0x44])
    st[0], st[1], st[64], st[63] = tab, kind, cursor, (cursor - 1) // 5 + 1
    st[65], st[66] = popcur, popup
    pk = {MENU_STATE: bytes(st), LANG: bytes([lang])}
    pk.update(pokes or {})
    ram, _ = G.call(0, seq=INIT_SEQ + [(MENU_PAINT, {4: layer, 5: MENU_STATE, 6: 0})], pokes=pk, code=_init(code),
                    allow_print=True, timeout=120, os_stub=True)     # trap #7 (RTOS svc, e.g. 404 at 0x1802a16c) -> E_OK
    return unpack(ram, layer), ram

ROWS, POPUP, TABS, FRAME = 0x180d3b04, 0x180d3788, 0x180d3f4c, 0x180d49a8
LIST_CUR = 0x18395d28      # current list pointer, set by the list picker 0x180d49a8

def menu_parts(kind, tab, cursor, popup=0, popcur=1, lang=1, layer=2, parts=(ROWS,), code=None, pokes=None, state=None,
               timeout=120):
    """Run selected sub-painters of 0x180d3210 directly (the full paint ends in an RTOS-locked commit/DMA wait
    that does not finish in the simulator). The list pointer is set as the picker 0x180d49a8 does."""
    d, base = G.flat()
    st = bytearray(state if state is not None else d[MENU_STATE - base: MENU_STATE - base + 0x44])
    st[0], st[1], st[64], st[63] = tab, kind, cursor, (cursor - 1) // 5 + 1
    st[65], st[66] = popcur, popup
    lst = struct.unpack_from('>I', st, 48 if kind != 1 else 8 + 4 * tab)[0]
    pk = {MENU_STATE: bytes(st), LANG: bytes([lang]), LIST_CUR: struct.pack('>I', lst)}
    pk.update(pokes or {})
    seq = [(p, {4: layer, 5: MENU_STATE, 6: 0}) for p in parts]
    ram, _ = G.call(0, seq=INIT_SEQ + seq, pokes=pk, code=_init(code), allow_print=True, timeout=timeout, os_stub=True)
    return unpack(ram, layer), ram

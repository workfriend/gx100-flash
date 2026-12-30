#!/usr/bin/env python3
"""GX100 film looks: data for the Film Look develop hooks (Ricoh effect names and film emulsions).

GX100 develop engine (gx100/NOTES.md "Develop / IMG SET engine"):
  tone   (driver id 17): 4 KB LUT, 4096 x 8-bit, chosen by the stock code from 6 tables (contrast level).
         A look is a 256-byte output map M: hardware LUT = M[stock LUT byte] for every byte (order-independent, so
         the LUT's reversed byte packing does not matter, and Hard/Soft/contrast still pick the base table).
  colour (driver id 19): 13 u32 words: [0] flag, [1..9] RGB->YCbCr matrix column by column (R: Y,Cb,Cr; G: ..;
         B: ..), [10..12] offsets Y/Cb/Cr; 12-bit sign-magnitude, 1.0 = 1024.
Stock words below are the real buffer 0x182dbd6c captured from a develop run (== registers 0xF034B800..B830).
Looks are built from the camera's own stock values, so neutral parameters reproduce stock exactly (asserted).
The emulsion looks approximate each film's published character; they are NOT measured film profiles.
"""
import math, os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def sm12(v):
    v = int(round(v)); m = min(abs(v), 2047)
    return (0x800 | m) if v < 0 and m else m

def un12(h): return -(h & 0x7ff) if h & 0x800 else h & 0x7ff

def smooth(u): return u * u * (3 - 2 * u)
def unsmooth(u): return 0.5 - math.sin(math.asin(max(-1, min(1, 1 - 2 * u))) / 3)


LOOKS = [
    # --- Ricoh's own effect names
    ('Pos. Film',     dict(contrast=0.30), dict(sat=1.30, warm=0.02)),
    ('Neg. Film',     dict(contrast=-0.20, black=8), dict(sat=0.80, warm=0.03, tone_cr=0.004)),
    ('Bleach Byp.',   dict(contrast=0.40, gamma=1.05), dict(sat=0.45, warm=-0.02)),
    ('Retro',         dict(contrast=-0.10, black=20, white=236), dict(sat=0.70, warm=0.06, tint=0.04)),
    ('Cross Proc.',   dict(contrast=0.30, black=6), dict(sat=1.25, warm=0.03, tint=0.06, tone_cb=-0.025)),
    ('Hi-Con B&W',    dict(contrast=0.65, gamma=1.12), dict(mono=(0.40, 0.50, 0.10))),
    ('Soft Mono',     dict(contrast=-0.25, black=12), dict(mono=(0.30, 0.59, 0.11))),
    ('Hard Mono',     dict(contrast=0.50), dict(mono=(0.30, 0.59, 0.11))),
    # --- film emulsions (approximate published character)
    ('Velvia 50',     dict(contrast=0.32, gamma=1.06), dict(sat=1.45, warm=-0.01)),
    ('Provia 100F',   dict(contrast=0.15), dict(sat=1.15)),
    ('Ektar 100',     dict(contrast=0.22), dict(sat=1.35, warm=0.02)),
    ('Portra 400',    dict(contrast=-0.15, black=6, shoulder=0.4), dict(sat=0.85, warm=0.03)),
    ('Gold 200',      dict(contrast=0.05, black=4), dict(sat=1.05, warm=0.06, tint=-0.01)),
    ('Tri-X 400',     dict(contrast=0.28, shoulder=0.3), dict(mono=(0.26, 0.60, 0.14))),
    ('HP5 Plus',      dict(contrast=0.10, black=4), dict(mono=(0.30, 0.59, 0.11))),
    ('Acros 100',     dict(contrast=0.22), dict(mono=(0.36, 0.54, 0.10))),
]

# Ricoh-style looks, stronger than the three above and clearly apart from the emulsions (described character, not
# Ricoh's own curves).
STYLE_LOOKS = [
    ('Hi-Contrast',   dict(clip=(0.13, 0.84), contrast=0.75), dict(mono=(0.45, 0.45, 0.10))),
    ('Positive',      dict(clip=(0.03, 0.98), contrast=0.60), dict(sat=1.10, warm=0.06, tone_cb=-0.022, tone_cr=0.004)),
    ('Negative',      dict(contrast=-0.30, black=16, white=242), dict(sat=0.75, tint=0.03, tone_cb=-0.008, tone_cr=-0.012)),
]

STOCK_COLOUR = bytes.fromhex('00000000 00000132 000008ad 00000200 00000259 00000952 000009ad 00000074 00000200'
                             ' 00000852 00000000 00000080 00000080'.replace(' ', ''))

def stock_rows():
    w = struct.unpack('>13I', STOCK_COLOUR)
    R, G, B = [un12(x) for x in w[1:4]], [un12(x) for x in w[4:7]], [un12(x) for x in w[7:10]]
    Y, Cb, Cr = [R[0], G[0], B[0]], [R[1], G[1], B[1]], [R[2], G[2], B[2]]
    return Y, Cb, Cr, w

def pack(Y, Cb, Cr, w0, offs):
    cols = []
    for i in range(3): cols += [sm12(Y[i]), sm12(Cb[i]), sm12(Cr[i])]
    return struct.pack('>13I', w0, *cols, *offs)

def tonemap(contrast=0.0, gamma=1.0, black=0, white=255, shoulder=0.0, clip=None):
    """256-byte map applied to the stock LUT's output (S-curve, gamma, fade, shoulder, clip)."""
    out = []
    for v in range(256):
        u = (v / 255.0) ** gamma
        if clip: u = max(0.0, min(1.0, (u - clip[0]) / (clip[1] - clip[0])))     # crush below / blow out above
        if contrast > 0: u = (1 - contrast) * u + contrast * smooth(u)
        elif contrast < 0: u = (1 + contrast) * u - contrast * unsmooth(u)
        if shoulder: u = u - shoulder * max(0.0, u - 0.7) ** 2 / 0.09 * 0.3 * 0.3
        out.append(black + (white - black) * u)
    t = [max(0, min(255, int(round(x)))) for x in out]
    for i in range(1, 256): t[i] = max(t[i], t[i - 1])
    return bytes(t)

def colour(sat=1.0, warm=0.0, tint=0.0, mono=None, tone_cb=0.0, tone_cr=0.0):
    Y, Cb, Cr, w = stock_rows(); offs = w[10:13]
    if mono:
        s = sum(mono); Y = [1024 * x / s for x in mono]
        return pack(Y, [tone_cb * y for y in Y], [tone_cr * y for y in Y], w[0], offs)
    gR, gG, gB = 1 + warm, 1 - tint * 0.5, 1 - warm
    Cb = [sat * Cb[0] * gR, sat * Cb[1] * gG, sat * Cb[2] * gB]
    Cr = [sat * Cr[0] * gR, sat * Cr[1] * gG, sat * Cr[2] * gB]
    Cb = [c + tone_cb * y for c, y in zip(Cb, Y)]; Cr = [c + tone_cr * y for c, y in zip(Cr, Y)]
    return pack(Y, Cb, Cr, w[0], offs)

def apply_map(lut, m): return bytes(m[b] for b in lut)

def build():
    """[(name, map256, colour52)]: the 16 LOOKS, then the three STYLE_LOOKS."""
    return [(n, tonemap(**t), colour(**c)) for n, t, c in LOOKS + STYLE_LOOKS]

if __name__ == '__main__':
    assert tonemap() == bytes(range(256)), 'neutral map must be identity'
    assert colour() == STOCK_COLOUR, colour().hex()
    for n, m, c in build():
        assert len(m) == 256 and all(m[i] <= m[i + 1] for i in range(255)) and len(c) == 52
        print(f'{n:12} map {m[:4].hex()}..{m[128]:3d}..{m[-4:].hex()}  colour {c[4:40].hex(" ", 4)}')

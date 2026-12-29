#!/usr/bin/env python3
"""GX100 IMG SET differential (run from m32r-cam/work): runs the real still develop setup 0x181ec518 for every
IMG SET code (settings+40) and reports which hardware registers change versus Normal.
Output: gx100/results/dev_imgset_diff_2026-12-25.txt"""
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gx100_dev_emu as D
NAMES = {0: 'HARD', 1: 'NORMAL', 2: 'SOFT', 3: 'B&W', 4: 'SETTING1', 5: 'SETTING2', 6: 'SEPIA'}
FORCE = {0x182dbc64: b'\xff', 0x182dbc5e: b'\xff\xff', 0x182dbc60: b'\xff'}   # "last written" caches -> force writes

def regs(img, struct_bytes=None, extra=None, levels=(3, 3, 3, 3, 3, 3)):
    p = dict(FORCE); p.update(extra or {})
    _, pages = D.run(img=img, struct_bytes=struct_bytes, pokes=p, levels=levels)
    out = {}
    for pg, b in pages.items():
        for i in range(0, len(b), 4):
            w = b[i:i + 4]
            if w != b'\0\0\0\0': out[pg + i] = struct.unpack('>I', w)[0]
    return out

def groups(addrs):
    g = []; 
    for a in sorted(addrs):
        if g and a - g[-1][1] <= 4: g[-1][1] = a
        else: g.append([a, a])
    return ', '.join(f'{x:#x}' + (f'-{y:#x}' if y != x else '') for x, y in g)

if __name__ == '__main__':
    lines = []
    base = regs(1)
    lines.append(f'NORMAL: {len(base)} nonzero register words: {groups(base)}')
    for c in (0, 2, 3, 6, 4, 5):
        r = regs(c); d = sorted(a for a in set(base) | set(r) if base.get(a) != r.get(a))
        lines.append(f'{NAMES[c]} (code {c}) vs NORMAL: {len(d)} words differ: {groups(d) if d else "-"}')
        for a in d[:16]: lines.append(f'    {a:#x}: {base.get(a, 0):08x} -> {r.get(a, 0):08x}')
    # struct+34 (mono selector seen in the colour writer 0x181f5558): 1 and 2
    for v in (1, 2):
        sb = bytearray(0x800); sb[34] = v
        r = regs(1, struct_bytes=sb); d = sorted(a for a in set(base) | set(r) if base.get(a) != r.get(a))
        lines.append(f'NORMAL with struct+34={v}: {len(d)} words differ: {groups(d) if d else "-"}')
        for a in d[:16]: lines.append(f'    {a:#x}: {base.get(a, 0):08x} -> {r.get(a, 0):08x}')
    out = '\n'.join(lines); print(out)
    os.makedirs('../gx100/results', exist_ok=True)
    open('../gx100/results/dev_imgset_diff_2026-12-25.txt', 'w').write(out + '\n')

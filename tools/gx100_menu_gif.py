#!/usr/bin/env python3
"""Animated GX100 CFW menu walk-through, every frame from the real firmware (run from m32r-cam/work):
    python3 -I ../tools/gx100_menu_gif.py [../gx100/cfw/build/SLAUNCH3]

Frame k = ONE simulator run of the BUILT image: SETUP init 0x181c8c50 (settings -> row values), the first k key presses
through the real key engine 0x180bf704, then the firmware's own painters (tab strip 0x180d3f4c, rows 0x180d3b04, and
popup 0x180d3788 + 0x180d3490 when the engine is in popup mode). Nothing about the menu state is poked after init:
row, page, popup cursor and the value written by OK all come from the engine. The caption strip under each frame
(key name) is drawn with the camera's own 1-byte font. Output: gx100/mockups/menu_walkthrough.gif (ffmpeg)."""
import os, sys, struct, subprocess, tempfile, shutil
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gx100_emu as G, gx100_osd as O, gx100_cfw as C, m32asm as A

PATH = sys.argv[1] if len(sys.argv) > 1 else '../gx100/cfw/build/SLAUNCH3'
OUT = '../gx100/mockups/menu_walkthrough.gif'
SEGS = G.camera_segments(PATH)
STATE, ENGINE, INIT, PTR = 0x18109e08, 0x180bf704, 0x181c8c50, 0x1839597c
DOWN, UP, OPEN, OK = 30, 29, 15, 50
HELP, PRE = 0x187C0000, 0x187CF000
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
INIT_STOP = [(0x181c924c, 'd5c01810', A.asm('bra 0x181c9290', 0x181c924c)[0].hex())]   # same as the tests
NAME = {DOWN: 'DOWN', UP: 'UP', OPEN: 'RIGHT', OK: 'OK'}

def seg_word(a):
    for l, b in SEGS:
        if l <= a < l + len(b): return struct.unpack_from('>I', b, a - l)[0]
LIST = seg_word(STATE + 48)

def settings(ms, fl):
    st = bytearray(G.SETTINGS_SZ)
    for i in range(470): st[i] = (i * 7 + 7) % 3
    st[0x800], st[0x801] = ms, fl
    return st

def frame(keys, ms, fl, page=6, row=26):
    seq = O.INIT_SEQ + [(INIT, {4: 2}), (HL['copy'], {4: PRE, 5: STATE + 63, 6: 4}),
           (HL['copy'], {4: PRE + 4, 5: O.LANG, 6: 1})]       # English UI (init loads the language from settings)
    seq += [(ENGINE, {4: k}) for k in keys]
    # first pass: where is the engine? (mode decides which painters run)
    pk = {PTR: struct.pack('>I', STATE), HELP: HCODE, PRE: bytes([page, row, 1, 2, 1]), O.LIST_CUR: struct.pack('>I', LIST)}
    code = O._init(INIT_STOP)
    ram, _ = G.call(0, seq=seq, settings=settings(ms, fl), pokes=pk, os_stub=True, segs=SEGS, allow_print=True,
                    timeout=300, code=code)
    s = ram[STATE - G.RAM_LO: STATE - G.RAM_LO + 68]
    parts = [O.TABS, O.ROWS] + ([O.POPUP, 0x180d3490] if s[66] == 3 else [])
    seq += [(p, {4: 2, 5: STATE, 6: 0}) for p in parts]
    ram, _ = G.call(0, seq=seq, settings=settings(ms, fl), pokes=pk, os_stub=True, segs=SEGS, allow_print=True,
                    timeout=300, code=code)
    s = ram[STATE - G.RAM_LO: STATE - G.RAM_LO + 68]
    vals = [ram[LIST + 12 * r + 9 - G.RAM_LO] for r in (27, 28, 29)]
    return O.unpack(ram, 2), dict(mode=s[66], page=s[63], row=s[64], pop=s[65], ms=vals[0], fl=vals[1], sg=vals[2])

def caption(text):
    px, _ = O.render([(8, 2, C.enc(text)[:-1], 1, (1, 16, 16, 16))], layer=3)   # 2-byte label font, as menu rows
    return px[:24 * O.W]                                      # top 24 lines of layer 3

def main():
    ms0, fl0 = 2, 0                                           # saved settings (= option - 1): MIN. SHUTTER 1/60, FILM LOOK OFF
    script = ([DOWN, DOWN, OPEN, DOWN, DOWN, OK, DOWN, OPEN] + [DOWN] * 4 + [OK] + [DOWN, OPEN, DOWN, DOWN, OK])
    tmp = tempfile.mkdtemp(dir=os.environ.get('TMPDIR'))
    caps = {}; frames = []
    for k in range(len(script) + 1):
        px, st = frame(script[:k], ms0, fl0)
        label = 'START' if k == 0 else 'PRESS ' + NAME[script[k - 1]]
        if label not in caps: caps[label] = caption(label)
        frames.append((px + caps[label], st, label))
        print(f'{k:2} {label:11} mode {st["mode"]} page {st["page"]} row {st["row"]:2} popup {st["pop"]} '
              f'MIN.SHUT cur {st["ms"]} FILM LOOK cur {st["fl"]} STRENGTH cur {st["sg"]}', flush=True)
    H2 = O.H + 24; BG = O.menu_bg(2, 0)   # decode at the real 240 lines, before the canvas grows
    n = 0
    for i, (px, st, label) in enumerate(frames):
        hold = 3 if i in (0, len(frames) - 1) else 1         # 0.8 s per frame, start/end held longer
        if script[i - 1:i] == [OK]: hold = 2
        for _ in range(hold):
            O.H = H2; O.to_png(f'{tmp}/f{n:03d}.png', px, scale=2, bg=BG); O.H = H2 - 24; n += 1
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-framerate', '1.25', '-i', f'{tmp}/f%03d.png',
                    '-vf', 'split[a][b];[a]palettegen=max_colors=32:reserve_transparent=0[p];[b][p]paletteuse=dither=none',
                    '-loop', '0', OUT], check=True)
    shutil.rmtree(tmp)
    print('wrote', OUT, os.path.getsize(OUT), 'bytes')
    return frames

if __name__ == '__main__':
    main()

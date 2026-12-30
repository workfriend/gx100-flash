#!/usr/bin/env python3
"""Animated walk-through of the GX100 CFW shooting menu, English and Japanese side by side (run from m32r-cam/work):
    python3 -I ../tools/gx100_menu_gif.py [../gx100/cfw/build/SLAUNCH3]

Frame k = one simulator run of the BUILT image: the menu's own init, the first k key presses through the real key engine,
then the firmware's own painters. Row, page, popup cursor and the value written by OK all come from the engine. The
caption under each panel is drawn with the camera's font. Output: gx100/mockups/menu_walkthrough.gif (needs ffmpeg)."""
import os, sys, struct, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, 'cfw_tests'))
import gx100_shoot as S                         # reads the SLAUNCH3 path from argv
import gx100_osd as O
G, C = S.G, S.C
G.fw_segments = lambda path=None: S.CS          # the background and palette come from the built image too

OUT = '../gx100/mockups/menu_walkthrough.gif'
LANGS = ((1, 'ENGLISH'), (0, 'JAPANESE'))
NAME = {S.DOWN: 'DOWN', S.UP: 'UP', S.OPEN: 'RIGHT', S.OK: 'OK'}
TAB, ROW0 = 0, 5                                # first shooting menu; start on IMG SET
D, U, R, K = S.DOWN, S.UP, S.OPEN, S.OK
SCRIPT = ([R] + [D] * 6 + [K]                   # IMG SET: NORMAL -> VELVIA50
          + [U] * 3 + [R] + [D] * 3 + [K]       # FOCUS -> a snap distance
          + [U] * 3 + [R] + [D] * 2 + [K])      # wraps to the last row, MIN. SHUTTER
SECONDS = 1.5                                   # per key press
H = O.H + 24

def settings():
    return S.settings(TAB, img=1, focus=0)

def state(k):
    _, _, sn = S.drive(True, TAB, SCRIPT[:k], settings(), row=ROW0, commit=False)
    return sn[-1]

def screen(job):
    k, lang, popup = job
    tail = [(S.HL['pokeb'], {4: O.LANG, 5: lang})]
    tail += [(p, {4: 2, 5: S.STATE, 6: 0}) for p in [O.TABS, O.ROWS] + ([O.POPUP, 0x180d3490] if popup else [])]
    ram, _, _ = S.drive(True, TAB, SCRIPT[:k], settings(), row=ROW0, commit=False, pre=O.INIT_SEQ, code=O._init([]),
                        tail=tail, pokes={O.LIST_CUR: struct.pack('>I', S.lst(True, TAB))})
    return O.unpack(ram, 2)

def caption(text):
    px, _ = O.render([(8, 2, C.enc(text)[:-1], 1, (1, 16, 16, 16))], layer=3)
    return px[:24 * O.W]

def rgb(px, bg):
    """One panel at 1:1: menu background under the OSD, dark strip under the caption."""
    out = bytearray()
    for i, v in enumerate(px):
        c = O.PALA[v]; under = bg[i] if i < len(bg) else (24, 24, 24)
        out += bytes(O._over(c[:3], c[3], under))
    return out

def main():
    states = S.pmap(state, range(len(SCRIPT) + 1))
    jobs = [(k, lang, s['mode'] == 3) for k, s in enumerate(states) for lang, _ in LANGS]
    shots = dict(zip(((k, lang) for k, lang, _ in jobs), S.pmap(screen, jobs)))
    bg = O.menu_bg(1, TAB); caps = {}; frames = []
    for k, s in enumerate(states):
        key = NAME[SCRIPT[k - 1]] if k else 'START'
        panels = []
        for lang, label in LANGS:
            text = f'{label}   {key}'
            if text not in caps: caps[text] = caption(text)
            panels.append(rgb(shots[k, lang] + caps[text], bg))
        gap = bytes(8 * 3)
        frame = b''.join(bytes(panels[0][y * O.W * 3:(y + 1) * O.W * 3]) + gap + bytes(panels[1][y * O.W * 3:(y + 1) * O.W * 3])
                         for y in range(H))
        hold = 2 if key in ('START', 'OK') else 1
        frames += [frame] * hold
        print(f'{k:2} {key:6} mode {s["mode"]} page {s["page"]} row {s["row"]:2} popup {s["pop"]}', flush=True)
    W = 2 * O.W + 8
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
                    '-framerate', f'{1 / SECONDS:.4f}', '-i', '-', '-vf',
                    f'scale={2 * W}:{2 * H}:flags=neighbor,split[a][b];[a]palettegen=max_colors=64:reserve_transparent=0[p];'
                    '[b][p]paletteuse=dither=none', '-loop', '0', OUT], input=b''.join(frames), check=True)
    print('wrote', OUT, os.path.getsize(OUT), 'bytes,', len(frames) * SECONDS, 's')

if __name__ == '__main__':
    main()

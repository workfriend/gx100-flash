#!/usr/bin/env python3
"""Paint GX100 CFW menus from the BUILT SLAUNCH3 (its own segments, list, labels and state bytes), with the firmware's
own sub-painters (tab strip 0x180d3f4c, rows 0x180d3b04, popup 0x180d3788 + option text 0x180d3490).
Run from m32r-cam/work:  python3 -I ../tools/gx100_cfw_mockups.py ../gx100/cfw/build/SLAUNCH3
Only the row values shown (cur bytes) and the menu cursor/popup state are poked; everything else is the image."""
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gx100_emu as G, gx100_osd as O, gx100_cfw as C

PATH = sys.argv[1] if len(sys.argv) > 1 else '../gx100/cfw/build/SLAUNCH3'
OUT = '../gx100/mockups'
CS = G.camera_segments(PATH)
G.fw_segments = lambda path=None: CS            # every renderer call now loads the built image
def img(addr, n):
    for l, b in CS:
        if l <= addr and addr + n <= l + len(b): return bytes(b[addr - l: addr - l + n])
    raise KeyError(hex(addr))
STATE = C.PINS['MENU_STATE'][0]
st = img(STATE, 0x44)
lst = struct.unpack_from('>I', st, 48)[0]; count = st[62]
print(f'built image: SETUP list {lst:#x}, count {count}')
def paint(name, cursor, popup=0, popcur=1, ms=3, fl=3, sg=2):
    pk = {lst + 12 * 27 + 9: bytes([ms]), lst + 12 * 28 + 9: bytes([fl]), lst + 12 * 29 + 9: bytes([sg])}
    parts = (O.TABS, O.ROWS) + ((O.POPUP, 0x180d3490) if popup == 3 else ())
    px, _ = O.menu_parts(2, 0, cursor, popup=popup, popcur=popcur, parts=parts, pokes=pk, state=st)
    O.to_png(f'{OUT}/{name}.png', px, scale=2, bg=O.menu_bg(2, 0)); print('  wrote', name)
paint('built_setup_p6', 26)
paint('built_setup_p6_filmlook', 29)
for pc in (1, 3, 5): paint(f'built_minshut_popup_{pc}', 28, popup=3, popcur=pc)
for pc in range(1, len(C.LOOK_OPTS) + 1): paint(f'built_filmlook_popup_{pc}', 29, popup=3, popcur=pc)
for pc in range(1, len(C.STRENGTH_OPTS) + 1): paint(f'built_strength_popup_{pc}', 30, popup=3, popcur=pc)

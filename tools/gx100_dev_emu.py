#!/usr/bin/env python3
"""GX100 develop-setup runner (wrapper over gx100_emu; adds only the IO pages the develop path touches).
Run from m32r-cam/work.  python3 -I ../tools/gx100_dev_emu.py  -> smoke run of 0x181ec518 (still develop setup)."""
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gx100_emu as G

DEV_IO = [0xF0340000, 0xFF600000, 0xF0350000]          # each added after the simulator reported an access there
DEVELOP = 0x181ec518                       # still develop setup: tone(17) sharp(18) colour(19) id20
STRUCT = 0x187D0000                        # capture-parameter struct passed in r4 (free RAM in the emu map)
# 0x182d8a8c = capture-path state; < 2 makes 0x181ec518 first run the sensor/capture config 0x181eb7e4 (RTOS waits,
# not develop). 2 = already configured, the state on a running camera's second and later shots.
BASE_POKES = {0x182d8a8c: b'\x02'}
# EMULATION-ONLY patch: after the four parameter writers (tone 17, sharpness 18, colour 19, id 20) and the 0xc0 ->
# 0xF0348800 kick, 0x181ec518 waits on a semaphore and starts the image engine (0x182abfc0), which never answers
# here. 0x181ec63c 'seth r0,#0x1801' -> 'bra 0x181ec6ac' (its own normal exit, r0=0). Register capture only.
STOP_AFTER_PARAMS = [(0x181ec63c, 'd0c01801', 'ff00001c')]

def run(img=1, levels=(3, 3, 3, 3, 3, 3), struct_bytes=None, pokes=None, adj=None, settings=None, seq=None, code=None, trace=None, timeout=60):
    G.IO_PAGES = list(DEV_IO)
    st = bytearray(settings if settings is not None else bytearray(G.SETTINGS_SZ))
    st[40] = img; st[41:47] = bytes(levels)
    p = dict(BASE_POKES); p[STRUCT] = bytes(struct_bytes if struct_bytes is not None else bytearray(0x800))
    p.update(pokes or {})
    ram, io = G.call(DEVELOP, r4=STRUCT, settings=st, pokes=p, adj=adj, seq=seq, code=STOP_AFTER_PARAMS + list(code or []), os_stub=True, trace=trace, timeout=timeout)
    pages = {pg: io[i * G.IO_SZ:(i + 1) * G.IO_SZ] for i, pg in enumerate(G.IO_PAGES)}
    return ram, pages

if __name__ == '__main__':
    ram, pages = run()
    pg = pages[0xF0340000]
    nz = [i for i in range(0, G.IO_SZ, 4) if pg[i:i+4] != b'\0\0\0\0']
    print('nonzero words in F034 page:', len(nz), 'ranges:', hex(0xF0340000+nz[0]) if nz else None, hex(0xF0340000+nz[-1]) if nz else None)

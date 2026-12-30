#!/usr/bin/env python3
"""GX100: does every CFW byte reach RAM through the CAMERA'S OWN section loader, and do the hooks run from there?
Run from m32r-cam/work:  python3 -I ../tools/cfw_tests/gx100_test_loaded_sections.py [SLAUNCH3]

The camera does not load all 16 sections of the main program: section 0 comes from the boot code, 0x1801c428 loads
section 15, and the component loader 0x1802b534 walks the table at 0x18071308 (28 B: name[16], section, init, start)
and loads each entry's section with 0x18035010. "Load every module" 0x18042850 has no caller. The first CFW put code
in sections nobody loads and hung the camera (gx100/NOTES.md, "The hang").
  1. boot: only sections 0 and 15 (loaded earlier, by 0x1801c428) are preloaded, the file sits in emulator RAM as "flash", all module slots hold 0xFF. The real
     component loader and the real section loader 0x18035010 run. EMULATION-ONLY patches: the two flash read calls
     0x18034db4 (sectors) / 0x18034df8 (header) copy from that RAM; the components' own init calls are skipped;
     the cache flush after each load (0x18035240) is skipped, as the simulator cannot read the cache word 0xFFFFFFFC.
  2. RAM afterwards: loaded flags 0x1807d9b8 == gx100_emu.LOADED; every loaded section == the file; every byte the
     generator placed == what is in RAM; the module slots nobody loads still hold 0xFF.
  3. still develop, the three live-view develop callers and the AE Tv copy run on THAT RAM, settings off / on / junk;
     with everything off the image-chip registers must equal stock.
Exit status 0 only if everything passes. NOT covered: the boot code (not in our files) and real flash hardware."""
import os, sys, multiprocessing
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import gx100_emu as G, gx100_dev_emu as D, gx100_build_cfw as B, gx100_cfw as F, ricoh_file as K, m32asm as A

CFW = sys.argv[1] if len(sys.argv) > 1 else '../gx100/cfw/build/SLAUNCH3'
FLASH, HDRCOPY = 0x18480000, 0x18478000
SLOTS = [0x1807f400] + [0x180aac00 + 0x400 * k for k in range(9)]
AE = 0x18245f8c
# live-view callers A/B: same emulation-only early exit as D.STOP_AFTER_PARAMS, at their own semaphore wait
RUNS = {'still 0x181ec518': (0x181ec518, D.STOP_AFTER_PARAMS),
        'live A 0x181ec708': (0x181ec708, [(0x181ec7f4, 'd0c01801', 'ff00000c')]),      # -> 0x181ec824, normal exit
        'live B 0x181ec834': (0x181ec834, [(0x181ec920, 'd0c01801', 'ff000015')]),      # -> 0x181ec974
        'live C 0x181f1080': (0x181f1080, []),
        'AE copy 0x18245f8c': (AE, [])}
SETS = {'all off': (1, 0, 0), 'on': (8, 4, 2), 'junk FF': (255, 255, 255)}       # IMG SET code, min shutter, strength

def patch(addr, src):
    c = A.asm(src, addr)[0]; d, base = G.flat()
    return (addr, d[addr - base:addr - base + len(c)].hex(), c.hex())

def boot(path):
    """Run the camera's loaders on `path`; return RAM (section 0 carries the three emulation patches)."""
    raw = bytes(K.load(path)); segs = G.fw_segments(path)
    copy = lambda src: src + '''
        beqz r6,done                  ; a section under 512 B asks for 0 whole sectors first
        ld r1,@r2
        st r1,@(0,r4)
        addi r2,#4
        addi r4,#4
        addi r6,#-4
        bra loop
    done:
        ldi r0,#0
        jmp lr
    '''
    code = [patch(0x18034db4, copy(f'slli r5,#9\nslli r6,#9\nli32 r2,#{FLASH:#x}\nadd r2,r5\nloop:\n')),
            patch(0x18034df8, copy(f'mv r6,r5\nli32 r2,#{HDRCOPY:#x}\nloop:\n')),
            (0x1802b570, 'a0c90014', '6000f000'), patch(0x18035240, 'bra 0x18035254')]
    body = raw[0x200:]; body += bytes(-len(body) % 512)
    pokes = {a: b'\xff' * 0x400 for a in SLOTS}
    pokes.update({FLASH: body, HDRCOPY: raw[:0x200]})
    G.IO_PAGES = []
    ram, _ = G.call(0, seq=[(0x1802b534, {})], code=code, pokes=pokes, os_stub=True, segs=[segs[0], segs[15]], timeout=100)
    return bytes(ram)

def after_boot(path, ram):
    """Segments for the later runs: section 0 and 15 from the file, everything else exactly as the loader left it."""
    f = G.fw_segments(path); out = [f[0], f[15]]
    lo = 0x1807f400; hi = f[14][0] + len(f[14][1])
    return out + [(lo, ram[lo - G.RAM_LO:hi - G.RAM_LO])]

def one(segs, run, sets):
    target, code = RUNS[run]
    st = bytearray(G.SETTINGS_SZ); st[40], st[0x800], st[0x802] = sets; st[41:47] = b'\3' * 6; st[0x803] = sets[0]
    G.IO_PAGES = [] if target == AE else list(D.DEV_IO)
    p = {} if target == AE else dict(D.BASE_POKES) | {D.STRUCT: bytes(0x800)}
    try: ram, io = G.call(target, r4=D.STRUCT, settings=st, pokes=p, code=code, os_stub=True, timeout=20, segs=segs)
    except RuntimeError as e: return 'FAULT ' + str(e)[:80], None
    return 'clean', (bytes(io) if target != AE else ram[G.ADJ + 128 - G.RAM_LO:G.ADJ + 130 - G.RAM_LO])

def main():
    bad = [0]
    def ck(ok, msg):
        bad[0] += not ok; print(('ok   ' if ok else 'FAIL ') + msg, flush=True)
    with multiprocessing.get_context('fork').Pool(5) as pool:
        rs, rc = pool.map(boot, [G.FW, CFW])
        for name, path, ram in (('stock', G.FW, rs), ('CFW', CFW, rc)):
            flags = ram[0x1807d9b8 - G.RAM_LO:][:16]
            got = [i for i in range(16) if flags[i]]
            ck(sorted(set(got) | {0, 15}) == list(G.LOADED), f'{name}: component loader loaded sections {got}')
            segs = G.fw_segments(path)
            for i in got:
                l, b = segs[i]
                ck(ram[l - G.RAM_LO:l - G.RAM_LO + len(b)] == b, f'{name}: section {i} {l:#x}+{len(b):#x} in RAM == file')
        P, SEG, _ = F.patches()
        want = {a: d for a, d in SEG.items()}; want.update({a: bytes.fromhex(n) for a, _, n in P})
        miss = [hex(a) for a, d in want.items() if rc[a - G.RAM_LO:a - G.RAM_LO + len(d)] != d]
        ck(not miss, f'CFW: all {len(P)} patches and {len(SEG)} code/data blocks ({sum(map(len, SEG.values()))} B) are in RAM; missing {miss or "none"}')
        ck(rc[0x1807f400 - G.RAM_LO:][:0x400] == b'\xff' * 0x400, 'CFW: slot 0x1807f400 (section 1) is not loaded, and nothing of ours is there')
        ss, sc = after_boot(G.FW, rs), after_boot(CFW, rc)
        jobs = [(w, r, k) for r in RUNS for k in SETS for w in ('stock', 'CFW')]
        res = dict(zip(jobs, pool.starmap(one, [(ss if w == 'stock' else sc, r, SETS[k]) for w, r, k in jobs])))
    for r in RUNS:
        for k in SETS:
            (a, oa), (b, ob) = res['stock', r, k], res['CFW', r, k]
            if k == 'on': ok, note = oa != ob, 'output differs from stock as it should'
            else: ok, note = oa == ob, 'output == stock'
            ck(a == b == 'clean' and ok, f'{r:20s} {k:8s} stock {a}, CFW {b}; ' + (note if ok else 'OUTPUT WRONG'))
    print('\nRESULT:', 'PASS' if not bad[0] else f'FAIL ({bad[0]})')
    return bad[0] != 0

if __name__ == '__main__': sys.exit(main())

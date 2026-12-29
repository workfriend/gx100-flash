#!/usr/bin/env python3
"""GX100 (fw 1.51) function runner on the GDB M32R simulator. 

  from gx100_emu import call
  ram, io = call(0x18245f8c, pokes={addr: bytes}, adj=bytearray(...))

- Firmware segments from work/fw/gx100_3.bin load unmodified, except the print routine 0x18022d0c = exit(42)
  (any firmware debug/error message fails the run unless allow_print=True, which turns it into a plain return).
- adj block (*0x1806cf8c = 0x18011000, 0x4000) defaults to the firmware's default adjust image (0x18075008, 8 KB,
  copied by the adjust reset 0x1803e2ec) overlaid with the stock SLAUNCH7 V/W values (REAL values).
- settings block (*0x1806cf94 = 0x18015000, 0x1000) defaults to zero.
- Raises RuntimeError on any non-clean exit (signal, fault, timeout, missing end marker).
ELF and instruction encoders are in m32elf.py. Run from work/."""
import os, sys, struct, subprocess, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m32elf as E
import ricoh_file

FW = 'fw/gx100_3.bin'
SLAUNCH7 = 'fw/gx100_7.bin'
RAM_LO, RAM_SZ = 0x18000000, 0x800000
# internal SRAM segment 0xF00400 lies inside the simulator's default 0..32 MB map (no extra region needed)
IO_PAGES = []                                    # add only when the simulator reports an access
IO_SZ = 0x10000
ADJ, ADJ_SZ = 0x18011000, 0x4000
SETTINGS, SETTINGS_SZ = 0x18015000, 0x1000
DEFAULT_ADJ_IMG, DEFAULT_ADJ_LEN = 0x18075008, 0x2000
PRINT = 0x18022d0c
STUB = 0x187F0000; STACK = 0x187EFFF0; RESULT = 0x187E1000; SEQ_RESULTS = 0x187E2000; MAGADDR = 0x187F8000

def fw_segments(path=FW):
    d = open(path, 'rb').read(); segs = []
    for i in range(0x20, 0x160, 20):
        off, load, size, _, _ = struct.unpack_from('>5I', d, i)
        if size in (0, 0xffffffff) or off > len(d): break
        segs.append((load, d[0x200 + off:0x200 + off + size]))
    return segs

LOADED = (0, 2, 3, 4, 13, 14, 15)      # sections the camera puts in RAM: 0 boot code, 15 0x1801c428, rest = component
                                       # table 0x18071308 (re-derived by cfw_tests/gx100_test_loaded_sections.py)
def camera_segments(path=FW):
    """Only what the camera loads. A module slot no loaded section covers is filled with 0xFF, so any use of it hangs
    or faults instead of passing by luck. CFW suites must use this, never fw_segments (which loads everything)."""
    allseg = fw_segments(path)
    out = [allseg[i] for i in LOADED]
    for i, (l, b) in enumerate(allseg):
        if i not in LOADED and not any(x <= l and l + 0x400 <= x + len(y) for x, y in out):
            out.append((l, b'\xff' * 0x400))
    return out

def flat():
    return open('dis/gx100.bin', 'rb').read(), int(open('dis/gx100.base').read().strip(), 0)

def slaunch7_values(path=SLAUNCH7):
    """{offset: u16} from the V/W records (comment lines skipped exactly as the firmware's handler does)."""
    toks = ricoh_file.records(open(path, 'rb').read())
    return {v0: v1 for (l0, v0), (l1, v1) in zip(toks, toks[1:]) if l0 == 'V' and l1 == 'W'}

def default_adj(slaunch7=SLAUNCH7):
    d, base = flat()
    a = bytearray(ADJ_SZ)
    a[:DEFAULT_ADJ_LEN] = d[DEFAULT_ADJ_IMG - base: DEFAULT_ADJ_IMG - base + DEFAULT_ADJ_LEN]
    if slaunch7:
        for off, val in slaunch7_values(slaunch7).items():
            if off + 2 <= ADJ_SZ: struct.pack_into('>H', a, off, val)
    return a

def build_stub(seq):
    c = E.li32(15, STACK)
    for i, (t, rg) in enumerate(seq):
        for r in (4, 5, 6, 7): c += E.li32(r, rg.get(r, 0) & 0xffffffff)
        c += E.li32(0, t) + E.pair(E.JL_R0)
        c += E.li32(1, SEQ_RESULTS + 4 * i) + E.pair(E.st(0, 1))
    c += E.li32(1, RESULT) + E.pair(E.st(0, 1))
    def write(addr, n): return E.pair(E.ldi8(0, 5), E.ldi8(1, 1)) + E.li32(2, addr) + E.li32(3, n) + E.pair(E.TRAP0)
    c += write(RAM_LO, RAM_SZ)
    for pg in IO_PAGES: c += write(pg, IO_SZ)
    c += write(MAGADDR, len(E.MAGIC))
    c += E.pair(E.ldi8(0, 1), E.ldi8(1, 0)) + E.pair(E.TRAP0)
    c += E.pair(E.ldi8(0, 1), E.ldi8(1, 99)) + E.pair(E.TRAP0)
    assert len(c) < 0x8000
    return c

def call(target, r4=0, r5=0, r6=0, r7=0, pokes=None, adj=None, settings=None, code=None, allow_print=False,
         timeout=60, seq=None, trace=None, os_stub=False, segs=None):
    segs = segs or fw_segments()
    trap = ('2e7ff000', '1fce7000') if allow_print else ('2e7ff000', '6001612a10f07000')
    todo = list(code or []) + [(PRINT,) + trap]
    out, done = [], set()
    for load, b in segs:
        b = bytearray(b)
        for addr, old, new in todo:
            if load <= addr < load + len(b):
                i = addr - load; ob, nb = bytes.fromhex(old), bytes.fromhex(new)
                if bytes(b[i:i + len(ob)]) != ob: raise SystemExit(f'patch {addr:#x}: expected {old} found {b[i:i+len(ob)].hex()}')
                b[i:i + len(nb)] = nb; done.add(addr)
        out.append((load, b))
    missing = [hex(a) for a, _, _ in todo if a not in done]
    if missing: raise SystemExit(f'patch outside every loaded segment: {missing[:8]}')
    loads = out + [(ADJ, adj if adj is not None else default_adj()),
                   (SETTINGS, settings if settings is not None else bytearray(SETTINGS_SZ))]
    if os_stub: loads.append((0x5c, bytes.fromhex('600010d6')))
    for addr, data in (pokes or {}).items(): loads.append((addr, bytes(data)))
    loads.append((STUB, build_stub(seq or [(target, {4: r4, 5: r5, 6: r6, 7: r7})])))
    loads.append((MAGADDR, E.MAGIC))
    with tempfile.NamedTemporaryFile(suffix='.elf', delete=False) as t:
        t.write(E.elf(STUB, loads)); path = t.name
    try:
        tr = ['--trace-insn=on', f'--trace-file={trace}'] if trace else []
        p = subprocess.run([E.SIM] + tr + [f'--memory-region={RAM_LO:#x},{RAM_SZ:#x}', ] +
                           [f'--memory-region={pg:#x},{IO_SZ:#x}' for pg in IO_PAGES] + [path], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError('timeout')
    finally:
        os.unlink(path)
    o, err, rc = p.stdout, p.stderr.decode(errors='replace').strip(), p.returncode
    if rc != 0 or err or not o.endswith(E.MAGIC) or len(o) != RAM_SZ + IO_SZ * len(IO_PAGES) + len(E.MAGIC):
        raise RuntimeError(f'rc={rc} err={err[:300]!r} len={len(o)} magic={o.endswith(E.MAGIC)}')
    return o[:RAM_SZ], o[RAM_SZ:-len(E.MAGIC)]

def rd(ram, addr, fmt): return struct.unpack_from(fmt, ram, addr - RAM_LO)[0]

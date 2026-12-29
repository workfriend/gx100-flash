#!/usr/bin/env python3
"""GX100 (fw 1.51) recovery proofs in the M32R simulator (run from m32r-cam/work):

  python3 -I ../tools/gx100_recovery_emu.py [backup_SLAUNCH7]

1. Checksum: the firmware routine 0x1803490c (sum b*((pos%6)+2), the one the updater's sum check 0x18041f54 runs)
   over the data region of the stock SLAUNCH3, stock SLAUNCH7 and the backup file; result == stored hdr+0x16c.
2. Header check 0x18034930(hdr, size) == 0 on the type-05 files. Type 05 rule (static): name 'R_GC1_REFLECTOR'
   (0x180343cc, high bit stripped), hdr+0x11 == 3, hdr+0x168 == file size; a copy with one name byte changed must fail (negative control).
3. Record commands: the save handlers R/P run with file ops, the adjust flash read and every flash-op entry
   replaced by counting stubs (must be: file writes, 0 flash ops); then the 'U' record handler 0x18036ffc is fed
   each record value with the five command handlers also stubbed, showing which handler each record reaches.
   (The generic executor 0x18022044 looks letters up in a table at 0x1833914c that boot code fills in, so in a
   bare emulator it returns -9 for every record; the 'U' entry is registered by 0x1803705c.)
Nothing here touches a camera."""
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gx100_emu as G
import ricoh_file as K
import m32asm

BUF = 0x18480000                     # free RAM above the firmware BSS (ends 0x1846c134), below the stub area
CNT = 0x187D0000                     # stub counters (one word each)
HANDLERS = {0x1803e3fc: 'UEE00 commit (0x1803e3fc)', 0x1803e8ec: "P save ADJRAM.DAT (0x1803e8ec)",
            0x1803e974: "Q load ADJRAM.DAT (0x1803e974)", 0x1803e9fc: "R save ADJROM.DAT (0x1803e9fc)",
            0x1803ea74: "S load ADJROM.DAT (0x1803ea74)"}
# every function pointer the ops selector 0x18041ba4 can hand out (all types); 0x18034bd0 = ADJM op+44 read
OPS = [0x180415dc, 0x18041678, 0x18041984, 0x18041ac0, 0x18034c24, 0x180344d0, 0x180415f4, 0x1804173c, 0x18041b54,
       0x18034bd0, 0x18041628, 0x180417d0, 0x1804194c, 0x18041a20, 0x18034ccc, 0x18034580, 0x180346e0, 0x18034630]
# stubs: (address, name, return value expression). File-op roles are inferred from the call pattern in the save
# core 0x1803e1a8 (path,2 -> handle -> write n bytes -> close) and the load core 0x1803e288 (path,0 -> read 8192);
# 0x18034e70 = ADJM (type 4) op +44 via the ops selector (proven static).
STUBS = [(0x18046b38, 'fs_0x18046b38(path,2)', 'ldi r0,#0'), (0x18047574, 'fs_open_0x18047574(path)', 'ldi r0,#3'),
         (0x18046810, 'fs_write_0x18046810', 'mv r0,r6'), (0x180465a4, 'fs_close_0x180465a4', 'ldi r0,#0'),
         (0x180463e0, 'fs_open_0x180463e0(path,0)', 'ldi r0,#3'), (0x180466c4, 'fs_read_0x180466c4', 'mv r0,r6'),
         (0x18034e70, 'adj_flash_read_512_0x18034e70', 'ldi r0,#0')]

def stub_code(addr, k, ret):
    src = f'li32 r1,#{CNT + 4 * k:#x}\nld r2,@r1\naddi r2,#1\nst r2,@(0,r1)\n'
    body = m32asm.asm(src, addr)[0]
    tail = {'ldi r0,#0': bytes.fromhex('60001fce'), 'ldi r0,#3': bytes.fromhex('60031fce'),
            'mv r0,r6': bytes.fromhex('10861fce')}[ret]          # '<ldi|mv> r0 -> jmp lr' (16-bit pair)
    return body + tail

def orig(addr, n):
    for load, b in G.fw_segments():
        if load <= addr < load + len(b): return b[addr - load:addr - load + n]

def checksum_fw(name, raw):
    data = bytes(raw[K.DATA:])
    ram, _ = G.call(0x1803490c, r4=BUF, r5=0, r6=len(data), pokes={BUF: data}, timeout=600)
    got = G.rd(ram, G.RESULT, '>I'); want = K.stored_sum(raw)
    print(f'  {name}: data {len(data)} B, firmware sum {got:#x}, stored {want:#x}, python {K.checksum(raw):#x} ->',
          'MATCH' if got == want == K.checksum(raw) else 'MISMATCH')
    return got == want

def header_fw(name, raw, expect_ok=True):
    hdr = bytes(raw[:K.DATA])
    ram, _ = G.call(0x18034930, r4=BUF, r5=len(raw), pokes={BUF: hdr})
    r = G.rd(ram, G.RESULT, '>i')
    ok = (r == 0) == expect_ok
    print(f'  {name}: header check returns {r} ({"accepted" if r == 0 else "rejected"}) ->', 'as expected' if ok else 'UNEXPECTED')
    return ok

MARKS = [(a, n, 'ldi r0,#0') for a, n in sorted(HANDLERS.items())] + [(a, f'flash-op {a:#x}', 'ldi r0,#0') for a in OPS]

def run_record(direct):
    """Call a save handler with counting stubs on the file ops, the adjust flash read (STUBS) and every flash op."""
    allst = STUBS + [m for m in MARKS if m[0] in OPS]
    starts = sorted(x[0] for x in allst)
    assert all(b - a >= 20 for a, b in zip(starts, starts[1:])), 'stub overlap'
    code = []
    for k, (a, nm, ret) in enumerate(allst):
        c = stub_code(a, k, ret); code.append((a, orig(a, len(c)).hex(), c.hex()))
    ram, _ = G.call(direct, pokes={CNT: bytes(4 * len(allst))}, code=code, timeout=60)
    cnt = {nm: G.rd(ram, CNT + 4 * k, '>I') for k, (_, nm, _) in enumerate(allst)}
    return G.rd(ram, G.RESULT, '>i'), {k: v for k, v in cnt.items() if v}

if __name__ == '__main__':
    stock3, stock7 = K.load('fw/gx100_3.bin'), K.load('fw/gx100_7.bin')
    files = [('stock SLAUNCH3', stock3), ('stock SLAUNCH7', stock7)]
    if len(sys.argv) > 1: files.append(('backup SLAUNCH7', K.load(sys.argv[1])))
    ok = True
    print('1. checksum routine 0x1803490c (firmware, emulated)')
    for n, r in files: ok &= checksum_fw(n, r)
    print('2. header check 0x18034930 (firmware, emulated)')
    for n, r in files:
        if r[0x10] == 0x05: ok &= header_fw(n, r)
        else: print(f'  {n}: type {r[0x10]:02x} (MAIN) not emulated: its rule reads the INSTALLED main header from flash'
                    ' (0x18034888/0x18034514, version window hdr+20/22); Ricoh file, not modified here')
    bad = bytearray(stock7); bad[5] ^= 0x01
    ok &= header_fw('stock SLAUNCH7, one name byte changed (negative control)', bad, expect_ok=False)
    bad = bytearray(stock7) + b'\r\n'
    ok &= header_fw('stock SLAUNCH7, 2 bytes appended, length fields stale (negative control)', bad, expect_ok=False)
    print('3a. save handlers called directly (file ops + adjust flash read + every flash op stubbed with counters)')
    for h, nm in ((0x1803e9fc, 'R'), (0x1803e8ec, 'P')):
        try:
            r, used = run_record(direct=h)
            fl = {k: v for k, v in used.items() if k.startswith('flash-op')}
            good = r == 0 and not fl and used.get('fs_write_0x18046810') and used.get('fs_close_0x180465a4')
            print(f'  {nm} {h:#x}: r0={r} calls={used} ->', 'OK: no flash erase/program' if good else 'CHECK')
            ok &= bool(good)
        except RuntimeError as e:
            print(f'  {nm} {h:#x}: emulation stopped: {e}'); ok = False
    print("3b. U-record dispatch: 'U' handler 0x18036ffc (registered by 0x1803705c: letter 85, range 0xEE00+256, via")
    print("    0x18022270) fed each record value; handlers, file ops, flash ops, console print 0x18029fac = counting stubs")
    expect = {0xEE52: 0x1803e9fc, 0xEE50: 0x1803e8ec, 0xEE51: 0x1803e974, 0xEE53: 0x1803ea74, 0xEE00: 0x1803e3fc}
    allst = STUBS + MARKS + [(0x18029fac, 'console_print', 'ldi r0,#0')]
    code = []
    for k, (a_, nm, ret) in enumerate(allst):
        c = stub_code(a_, k, ret); code.append((a_, orig(a_, len(c)).hex(), c.hex()))
    for v, h in expect.items():
        ram, _ = G.call(0x18036ffc, r4=v, pokes={CNT: bytes(4 * len(allst))}, code=code, timeout=60, os_stub=True)
        used = {nm: G.rd(ram, CNT + 4 * k, '>I') for k, (_, nm, _) in enumerate(allst)}
        used = {k: n for k, n in used.items() if n and k != 'console_print'}
        good = used == {HANDLERS[h]: 1}
        print(f'  U{v:04X}: {used} ->', 'OK' if good else 'UNEXPECTED'); ok &= good
    print('ALL OK' if ok else 'SOME CHECK FAILED')

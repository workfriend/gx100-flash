#!/usr/bin/env python3
"""GX100: does the camera accept the CFW SLAUNCH3 ON ITS OWN (no SLAUNCH7)? (run from m32r-cam/work)

  python3 -I ../tools/gx100_cfw_accept.py [cfw_SLAUNCH3]

Every check runs the camera's own code in the M32R simulator on the real file bytes.
1. Checksum routine 0x1803490c over the CFW data region == hdr+0x16c (the updater's sum check 0x18041f54).
2. MAIN header check 0x18034930(hdr, filesize) == 0 (accepted). The type-02 branch (table 0x18072df4 ->
   0x180349a4) sets sub-type 1 and the version-window flag, but hdr+20 == hdr+22 == 0 in Ricoh's header, so the
   installed-main read is never reached; run it with the installed-main probe 0x18034888 stubbed BOTH ways to
   show the result does not depend on it. Negative controls must be rejected.
3. Size check: ops selector 0x18041ba4(type 2) +24, called as the updater calls it (r4 = hdr+0x164) == 0.
4. File scanner 0x18042304 with the per-file check 0x18042054 stubbed (which slaunch<n> exists and its type):
   the three counters the updater reads must say found/valid/main.
5. Apply 0x18043660 with the per-file writer 0x180433ac counted: only the slots that exist are written.
Nothing here touches a camera."""
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gx100_emu as G
import ricoh_file as K
import m32asm

CFW = '../gx100/cfw/build/SLAUNCH3'
BUF, CNT = 0x18480000, 0x18490000
SEL, SIZEBUF = 0x18041ba4, 0x184a0000
RET0, RETm1 = '60001fce', '60ff1fce'          # 'ldi r0,#0 -> jmp lr' / 'ldi r0,#-1 -> jmp lr'

def orig(addr, n):
    for load, b in G.fw_segments():
        if load <= addr < load + len(b): return b[addr - load:addr - load + n]

def patch(addr, hexcode):
    return (addr, orig(addr, len(hexcode) // 2).hex(), hexcode)

def asmpatch(addr, src):
    c = m32asm.asm(src, addr)[0]
    return (addr, orig(addr, len(c)).hex(), c.hex())

def counter(addr, slot, ret=RET0):
    c = m32asm.asm(f'li32 r1,#{CNT + 4 * slot:#x}\nld r2,@r1\naddi r2,#1\nst r2,@(0,r1)\n', addr)[0]
    return (addr, orig(addr, len(c) + 4).hex(), c.hex() + ret)

def ck(name, ok, detail=''):
    print(f'  {"PASS" if ok else "FAIL"}  {name}{"  " + detail if detail else ""}')
    return bool(ok)

# ---------------------------------------------------------------- 1. checksum
def checksum(name, raw):
    data = bytes(raw[K.DATA:])
    ram, _ = G.call(0x1803490c, r4=BUF, r5=0, r6=len(data), pokes={BUF: data}, timeout=900)
    got, want, py = G.rd(ram, G.RESULT, '>I'), K.stored_sum(raw), K.checksum(raw)
    return ck(f'{name}: checksum routine', got == want == py, f'firmware {got:#x} == stored {want:#x} == python {py:#x}')

# ---------------------------------------------------------------- 2. header check
def header(name, raw, expect_ok, installed_valid):
    """0x18034930(hdr, size); 0x18034888 (installed main header valid? 0 = valid) stubbed either way."""
    code = [patch(0x18034888, RET0 if installed_valid else RETm1)]
    ram, _ = G.call(0x18034930, r4=BUF, r5=len(raw), pokes={BUF: bytes(raw[:K.DATA])}, code=code)
    r = G.rd(ram, G.RESULT, '>i')
    return ck(f'{name} (installed main {"valid" if installed_valid else "invalid"})', (r == 0) == expect_ok,
              f'returns {r} ({"accepted" if r == 0 else "rejected"}), expected {"accept" if expect_ok else "reject"}')

# ---------------------------------------------------------------- 3. size check op
def sizecheck(name, raw, sectors_per_block):
    """ops selector 0x18041ba4(type) +24, called as the updater calls it (r4 = hdr+0x164, r5 = ops struct).
    The op asks the flash driver for the block size (0x18061260 -> 0x1805f4ac, a hardware query that cannot run in
    the simulator), so that query is stubbed to report `sectors_per_block` 512-byte sectors.
    It then needs  blocks(+4) * blocksize + spare(+12) * 512  >=  the file's data length."""
    ram, _ = G.call(SEL, r4=raw[0x10], r5=SIZEBUF, pokes={SIZEBUF: bytes(64)})
    ops = G.rd(ram, SIZEBUF + 24, '>I')
    st = bytes(ram[SIZEBUF - G.RAM_LO:SIZEBUF - G.RAM_LO + 64])
    blocks, spare = struct.unpack_from('>I', st, 4)[0], struct.unpack_from('>I', st, 12)[0]
    n = struct.unpack_from('>I', raw, 0x164)[0]
    code = [asmpatch(0x18061260, f'li32 r0,#{sectors_per_block * 512:#x}\nst r0,@(0,r4)\nldi r0,#0\njmp lr')]
    ram, _ = G.call(ops, r4=n, r5=SIZEBUF, pokes={SIZEBUF: st}, code=code)
    r = G.rd(ram, G.RESULT, '>i')
    cap = blocks * sectors_per_block * 512 + spare * 512
    return ck(f'{name}: size check at {sectors_per_block} sectors/block', r == 0,
              f'op {ops:#x}, blocks {blocks}, spare {spare}, capacity {cap} vs data {n} '
              f'({cap - n:+d} B), returns {r}')

# ---------------------------------------------------------------- 4. scanner
def scan(name, present, expect):
    """present = {index: type byte that 0x18042054 reports}; type 0 = file there but a check failed."""
    src = ['ldi r0,#0', 'stb r0,@(0,r5)']
    for i, t in sorted(present.items()):
        src += [f'addi r4,#{-i}' if i else 'nop', f'bnez r4,skip{i}', f'ldi r0,#{t}', 'stb r0,@(0,r5)',
                'ldi r0,#0', 'jmp lr', f'skip{i}:', f'addi r4,#{i}' if i else 'nop']
    src += ['ldi r0,#-1', 'jmp lr']
    code = [asmpatch(0x18042054, '\n'.join(src)), patch(0x180424e4, RET0)]   # 0x180424e4 = abort poll
    ram, _ = G.call(0x18042304, r4=BUF, pokes={BUF: bytes(32)}, code=code)
    got = (G.rd(ram, G.RESULT, '>i'), G.rd(ram, BUF, '>I'), G.rd(ram, BUF + 4, '>I'), G.rd(ram, BUF + 8, '>I'))
    types = bytes(ram[BUF + 12 - G.RAM_LO:BUF + 22 - G.RAM_LO])
    return ck(f'scanner, {name}', got == expect,
              f'(ret, found, valid, main) = {got}, expected {expect}, type bytes {types.hex()}')

# ---------------------------------------------------------------- 5. apply
def apply(name, types, expect_calls):
    st = bytearray(32); st[12:12 + len(types)] = bytes(types)
    code = [counter(0x180433ac, 0), patch(0x180424e4, RET0)]
    ram, _ = G.call(0x18043660, r4=BUF, pokes={BUF: bytes(st), CNT: bytes(4)}, code=code)
    n, r = G.rd(ram, CNT, '>I'), G.rd(ram, G.RESULT, '>i')
    return ck(f'apply, {name}', (n, r) == (expect_calls, 0), f'writer called {n}x (expected {expect_calls}), returns {r}')

if __name__ == '__main__':
    path = sys.argv[1] if len(sys.argv) > 1 else CFW
    cfw, stock3, stock7 = K.load(path), K.load('fw/gx100_3.bin'), K.load('fw/gx100_7.bin')
    print(f'CFW: {path}  {len(cfw)} B  type {cfw[0x10]:02x} sub {cfw[0x11]:02x} '
          f'ver window {struct.unpack_from(">HH", cfw, 20)} checksum {K.stored_sum(cfw):#x}')
    ok = True
    print('1. checksum routine 0x1803490c (firmware, emulated)')
    ok &= checksum('CFW SLAUNCH3', cfw)
    print('2. MAIN header check 0x18034930 (firmware, emulated)')
    for inst in (True, False):
        ok &= header('CFW SLAUNCH3', cfw, True, inst)
        ok &= header('stock SLAUNCH3 (control)', stock3, True, inst)
    bad = bytearray(cfw); bad[5] ^= 0x01
    ok &= header('CFW with one model-name byte changed (negative control)', bad, False, True)
    bad = bytearray(cfw); bad[0x11] = 2
    ok &= header('CFW with sub-type byte 1 -> 2 (negative control)', bad, False, True)
    bad = bytearray(cfw); struct.pack_into('>I', bad, 0x168, len(cfw) - 2)
    ok &= header('CFW with a stale length field (negative control)', bad, False, True)
    bad = bytearray(cfw); struct.pack_into('>I', bad, 36, 0x18000000)
    ok &= header('CFW with segment 0 loading below the main area (negative control)', bad, False, True)
    print('3. size check (ops selector 0x18041ba4 +24, firmware, emulated; flash geometry query stubbed)')
    for spb in (126, 128, 256):
        ok &= sizecheck('CFW SLAUNCH3', cfw, spb)
        ok &= sizecheck('stock SLAUNCH3 (control)', stock3, spb)
    print(f'   (identical inputs: CFW and stock hdr+0x164 both {struct.unpack_from(">I", cfw, 0x164)[0]:#x}, '
          f'file length both {len(cfw)} B, so this check cannot tell them apart)')
    print('4. file scanner 0x18042304 (firmware, emulated; per-file check 0x18042054 stubbed)')
    #                                            (return, found, valid, main)
    ok &= scan('slaunch3 alone (type 2 MAIN)', {3: 2}, (0, 1, 1, 1))
    ok &= scan('slaunch7 alone (type 5 ADJC)', {7: 5}, (0, 1, 1, 0))
    ok &= scan('slaunch3 + slaunch7 (Ricoh pair)', {3: 2, 7: 5}, (0, 2, 2, 1))
    ok &= scan('slaunch3 present but failing a check', {3: 0}, (-1, 1, 0, 0))
    ok &= scan('slaunch3 good, slaunch7 failing a check', {3: 2, 7: 0}, (0, 2, 1, 1))
    ok &= scan('no update file', {}, (-1, 0, 0, 0))
    print('5. apply 0x18043660 (firmware, emulated; per-file writer 0x180433ac counted)')
    ok &= apply('slaunch3 alone', [0, 0, 0, 2, 0, 0, 0, 0, 0, 0], 1)
    ok &= apply('slaunch3 + slaunch7', [0, 0, 0, 2, 0, 0, 0, 5, 0, 0], 2)
    ok &= apply('nothing to write', [0] * 10, 0)
    print('ALL OK' if ok else 'SOME CHECK FAILED')
    sys.exit(0 if ok else 1)

#!/usr/bin/env python3
"""Build a GX100 CFW SLAUNCH3 from the stock 1.51 SLAUNCH3 + tools/gx100_cfw.py patches (run from m32r-cam/work).
Most people want patch.py at the top of the repo, which calls build() below.

  python3 -I ../tools/gx100_build_cfw.py fw/gx100_3.bin <out_SLAUNCH3>

Container (verified on stock): header 0x200; segment table at 0x20.. 20-byte records
(file_off, load, size, bss_addr, bss_size), file offsets 1 KB-aligned and relative to 0x200; checksum at 0x16c =
sum(raw[0x200+i]*((i%6)+2)), lengths at 0x164/0x168 (tools/ricoh_file.py).
Free-space data goes into the nine empty 16-byte module segments 0x180aac00..0x180acc00 (sections 4..12), each of
which already owns a zero-filled 1 KB slot in the file; their own 16 stub bytes are never written. The camera loads
sections on request and only ever asks for section 4 of these, so ONLY section 4's size field changes: 0x10 -> 0x2400,
which spans all nine slots (they are contiguous in the file and in RAM). No offset moves, file length unchanged.
Section 1 (0x1807f400) is never loaded and is not contiguous with the rest: never put anything there.

Checks: every in-segment patch's old bytes must match; stub slots must be zero where written; after building, the
file is re-parsed and its RAM image must equal stock + patches exactly, byte for byte, with nothing else changed."""
import os, struct, sys
sys.path.insert(0, os.path.dirname(__file__))
import ricoh_file as K
import gx100_cfw as F

STUBS = tuple(0x180aac00 + 0x400 * k for k in range(9))   # nine 16-byte module stubs, sections 4..12 (1 KB file slots)
SPAN = (STUBS[0], 0x400 * len(STUBS))                       # section 4 grown over all of them

def segtable(raw):
    segs = []
    for i in range(0x20, 0x160, 20):
        off, load, size, ba, bs = struct.unpack_from('>5I', raw, i)
        if size in (0, 0xffffffff) or off > len(raw): break
        segs.append([i, off, load, size, ba, bs])
    return segs

def ram_image(raw):
    img = {}
    for i, off, load, size, ba, bs in segtable(raw):
        img[load] = bytes(raw[0x200 + off:0x200 + off + size])
    return img

def locate(segs, addr, n, allow_slot=False):
    for i, off, load, size, ba, bs in segs:
        lim = 0x400 if (allow_slot and load in STUBS) else size
        if load <= addr and addr + n <= load + lim:
            return 0x200 + off + (addr - load)
    raise SystemExit(f'{addr:#x}: not inside any segment')

def build(stock_path, out_path):
    F.STOCK_PATH = stock_path
    raw = K.load(stock_path); stock = bytes(raw)
    assert K.checksum(raw) == K.stored_sum(raw), 'stock checksum bad'
    segs = segtable(raw)
    P, SEG, INFO = F.patches()
    for addr, old, new in P:
        o = locate(segs, addr, len(bytes.fromhex(old)))
        if raw[o:o + len(old) // 2].hex() != old: raise SystemExit(f'{addr:#x}: old bytes differ')
        raw[o:o + len(new) // 2] = bytes.fromhex(new)
    assert all(s[2] == SPAN[0] + 0x400 * k and s[1] == segs[4][1] + 0x400 * k and s[3] == 0x10
               for k, s in enumerate(segs[4:13])) and segs[13][2] == sum(SPAN), 'slots not contiguous'
    for addr, data in SEG.items():
        o = locate(segs, addr, len(data), allow_slot=True)
        stub0 = next(l for l in STUBS if l <= addr < l + 0x400)
        assert addr >= stub0 + 0x10, f'{addr:#x}: would overwrite the module stub bytes'
        assert raw[o:o + len(data)] == bytes(len(data)), f'{addr:#x}: stub slot not zero'
        raw[o:o + len(data)] = data
    for i, off, load, size, ba, bs in segs:
        if load == SPAN[0]: struct.pack_into('>I', raw, i + 8, SPAN[1])
    K.set_sum(raw)
    assert len(raw) == len(stock)
    # ---- round trip: RAM image of the new file == stock RAM image + patches, nothing else
    want = {k: bytearray(v) for k, v in ram_image(bytearray(stock)).items()}
    want[SPAN[0]] = bytearray(b''.join(bytes(want[s]) + bytes(0x3f0) for s in STUBS))      # stock stubs + zero slots
    for addr, old, new in P:
        for l, b in want.items():
            if l <= addr < l + len(b): b[addr - l:addr - l + len(new) // 2] = bytes.fromhex(new)
    for addr, data in SEG.items():
        for l, b in want.items():
            if l <= addr < l + len(b): b[addr - l:addr - l + len(data)] = data
    got = ram_image(raw)
    assert set(got) == set(want) and all(got[k] == bytes(want[k]) for k in got), 'round-trip mismatch'
    assert K.checksum(raw) == K.stored_sum(raw)
    hdr_diff = [i for i in range(0x200) if raw[i] != stock[i]]
    body_diff = sum(1 for i in range(0x200, len(raw)) if raw[i] != stock[i])
    open(out_path, 'wb').write(raw)
    return dict(patches=len(P), seg_bytes=sum(len(d) for d in SEG.values()), grow={hex(SPAN[0]): hex(SPAN[1])},
                header_bytes_changed=[hex(i) for i in hdr_diff], body_bytes_changed=body_diff,
                checksum=hex(K.stored_sum(raw)))

if __name__ == '__main__':
    print(build(sys.argv[1], sys.argv[2]))

#!/usr/bin/env python3
"""Build a GX100 SLAUNCH7-format script that copies the camera's adjust data to the SD card (run from m32r-cam/work).

  python3 -I ../tools/gx100_adjbackup.py fw/gx100_7.bin ../gx100/recovery/adj_backup/SLAUNCH7

The stock SLAUNCH7 (fw 1.51) is a record script: header type byte 0x05 (ADJC), sub-type hdr+0x11 = 3, read by the
updater as /ATA1/slaunch7 (scanner 0x18042304, names "%s%d" from "/ATA1/slaunch", digits 0..9). Record handler
0x18042e54 (skips '#'/';' lines) -> executor 0x18022044. Body records used here:
  X12C0         'X' handler 0x18037858: selects the adjust RAM block as the
                target of V/W records. Writes nothing.
  UEE52         'U' 0xEE.. -> command executor 0x18036644, cmd 0x52 'R' -> 0x1803e9fc: save core 0x1803e1a8 with
                source 0 = read the adjust flash block (ADJM op +44 via 0x18034e70), 16 x 512 B, into
                /ATA1/ADJROM.DAT (8192 B; fallback /IROM/ADJROM.DAT)  -- the persistent factory adjust data
  UEE50         cmd 0x50 'P' -> 0x1803e8ec: save core with source = adjust RAM (*0x1806cf8c), 8192 B, into
                /ATA1/ADJRAM.DAT (fallback /IROM/)
No V/W records and no UEE00 (cmd 0x00 -> 0x1803e3fc, the adjust commit = flash write of block 21).
Never use 0x51 'Q' (0x1803e974) / 0x53 'S' (0x1803ea74): they LOAD those files into adjust RAM.
Adjust data is 8 KB, adjust flash block 21, file name SLAUNCH7, model name R_GC1_REFLECTOR."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ricoh_file as K

RECORDS = ['X12C0', 'X12C0', 'UEE52', 'UEE50']
FORBIDDEN = {('U', 0xEE00), ('U', 0xEE51), ('U', 0xEE53), ('U', 0xEEF1)}   # commit / load-from-card / flash->RAM

def build(stock_path):
    stock = K.load(stock_path)
    assert K.checksum(stock) == K.stored_sum(stock), 'stock SLAUNCH7 checksum'
    assert bytes(c & 0x7f for c in stock[:15]) == b'R_GC1_REFLECTOR', 'not a GX100 update file'
    assert stock[0x10] == 0x05 and stock[0x11] == 0x03, 'stock SLAUNCH7 is not a type-05/3 record script'
    raw = bytearray(stock[:K.DATA]) + bytearray(''.join(r + '\r\n' for r in RECORDS).encode('ascii'))
    K.set_sum(raw)                                                    # lengths 0x164/0x168 + checksum 0x16c
    recs = K.records(raw)                                             # strict parse of what we wrote
    assert [f'{l}{v:04X}' for l, v in recs] == RECORDS
    assert not (set(recs) & FORBIDDEN) and not any(l in 'VW' for l, v in recs)
    assert raw[:0x164] == stock[:0x164] and raw[0x170:K.DATA] == stock[0x170:K.DATA], 'header must equal stock'
    assert K.checksum(raw) == K.stored_sum(raw)
    return bytes(raw)

if __name__ == '__main__':
    out = build(sys.argv[1])
    os.makedirs(os.path.dirname(os.path.abspath(sys.argv[2])), exist_ok=True)
    open(sys.argv[2], 'wb').write(out)
    print(f'{sys.argv[2]}: {len(out)} bytes, records {RECORDS}, checksum {K.stored_sum(out):#x}')

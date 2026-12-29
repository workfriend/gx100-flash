#!/usr/bin/env python3
"""Validate ADJROM.DAT / ADJRAM.DAT saved by gx100/recovery/adj_backup/SLAUNCH7 (run from m32r-cam/work).

  python3 -I ../tools/gx100_check_adjdump.py ADJROM.DAT [ADJRAM.DAT]
  python3 -I ../tools/gx100_check_adjdump.py --selftest

GX100 adjust data is 8192 bytes (save core 0x1803e1a8: 16 x 512-byte flash reads for ADJROM, one 8192-byte write
for ADJRAM). After the official 1.51 update the adjust flash block holds every V/W word the stock SLAUNCH7 wrote
(it ends with UEE00 = commit). So a genuine, complete ADJROM.DAT must match the stock SLAUNCH7 at every V offset.
Comment lines in SLAUNCH7 (one Shift-JIS '#' line, which also comments out V0EE3) are skipped exactly as the firmware
does (ricoh_file.records). Words SLAUNCH7 does not write are per-unit calibration: reported, not judged.
"""
import os, sys, random
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ricoh_file as K

SIZE = 0x2000

def vw(path='fw/gx100_7.bin'):
    r = K.records(K.load(path))
    return {v0: v1 for (l0, v0), (l1, v1) in zip(r, r[1:]) if l0 == 'V' and l1 == 'W'}

def check(d, words, strict, name='file'):
    ok = len(d) == SIZE
    print(f'{name}: {len(d)} bytes {"OK" if ok else f"!= {SIZE} (BAD)"}')
    if not ok: return False
    bad = [(a, w, int.from_bytes(d[a:a + 2], 'big')) for a, w in sorted(words.items())
           if a + 2 <= SIZE and int.from_bytes(d[a:a + 2], 'big') != w]
    print(f'  stock SLAUNCH7 words matching: {len(words) - len(bad)}/{len(words)}')
    for a, w, g in bad[:12]: print(f'    V{a:04X}: SLAUNCH7 {w:04x}, file {g:04x}')
    covered = set(x for a in words for x in (a, a + 1))
    unit = [i for i in range(SIZE) if i not in covered]
    blank = d in (b'\xff' * SIZE, b'\0' * SIZE)
    print(f'  per-unit bytes (not written by SLAUNCH7): {len(unit)}; 16-byte runs of FF: {d.count(b"\xff" * 16)},'
          f' of 00: {d.count(b"\x00" * 16)}; whole file blank: {blank}')
    good = not bad and not blank
    if not strict and bad: print('  (RAM copy: runtime may legitimately differ; compare with ADJROM instead)')
    return good if strict else True

def selftest():
    words = vw(); rnd = random.Random(1)
    img = bytearray(rnd.randrange(256) for _ in range(SIZE))            # random per-unit bytes
    for a, w in words.items(): img[a:a + 2] = w.to_bytes(2, 'big')
    res = {}
    res['good'] = check(bytes(img), words, True, 'simulated good dump')
    b1 = bytearray(img); a0 = sorted(words)[len(words) // 2]; b1[a0] ^= 0x01
    res['one word changed'] = not check(bytes(b1), words, True, 'simulated dump, one word changed')
    res['short'] = not check(bytes(img[:SIZE // 2]), words, True, 'simulated short dump')
    res['16 KB (wrong size)'] = not check(bytes(img) * 2, words, True, 'simulated 16 KB dump')
    res['blank'] = not check(b'\xff' * SIZE, words, True, 'simulated blank dump')
    print('SELFTEST:', 'PASS' if all(res.values()) else 'FAIL', res)
    return all(res.values())

if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']: sys.exit(0 if selftest() else 1)
    words = vw()
    a = open(sys.argv[1], 'rb').read()
    rom = check(a, words, strict=True, name=sys.argv[1])
    if len(sys.argv) > 2:
        b = open(sys.argv[2], 'rb').read()
        check(b, words, strict=False, name=sys.argv[2])
        if len(a) == len(b) == SIZE:
            diff = [i for i in range(SIZE) if a[i] != b[i]]
            print(f'ADJROM vs ADJRAM: {len(diff)} bytes differ' + (f' (first at {diff[0]:#x})' if diff else ''))
    print('VERDICT:', 'ADJROM backup looks genuine and complete' if rom else 'DO NOT PROCEED: backup does not check out')
    sys.exit(0 if rom else 1)

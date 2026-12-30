#!/usr/bin/env python3
"""gx100_cfw.SITES (what the toolchain-free builder patches) == every seth/or3 pair the disassembly shows.
Run from m32r-cam/work: python3 -I ../tools/cfw_tests/gx100_test_sites.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import gx100_cfw as C
ranges = [(o, o + 12 * c) for o, c in C.LISTS.values()] + [(x, x + 1) for x in (C.IMG_TAB, C.F5_TAB, C.F4_TAB)]
assert sorted(C.SITES) == sorted(lo for lo, _ in ranges), 'table and list of bases differ'
F = 0
for lo, hi in ranges:
    found = C.pair_sites(lo, hi)
    ok = [(a, b, r) for a, b, r, v in found] == list(C.SITES[lo]) and all(v == lo for *_, v in found)
    F += not ok
    print('ok  ' if ok else 'FAIL', f'{lo:#x}: {len(found)} sites')
print(f'{len(ranges)} checks, {F} FAIL')
sys.exit(1 if F else 0)

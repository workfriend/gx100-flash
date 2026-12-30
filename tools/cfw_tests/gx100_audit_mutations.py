#!/usr/bin/env python3
"""Prove gx100_audit_refs.py catches real mistakes (run from m32r-cam/work). GX100 port of audit_mutations.py.

  python3 -I ../tools/cfw_tests/gx100_audit_mutations.py SCRATCH_DIR [../gx100/cfw/build/SLAUNCH3]

Each case copies tools/ to SCRATCH_DIR, plants one mistake in the generator (gx100_cfw.py), rebuilds with the copied
builder and runs the copied audit on the result. A case passes only if the audit FAILS in the section named (or the
builder refuses). The control (no mutation) must PASS. Builds match the reference build's looks setting.
"""
import os, re, sys, shutil, subprocess, struct
TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.abspath(sys.argv[1])
REF = sys.argv[2] if len(sys.argv) > 2 else '../gx100/cfw/build/SLAUNCH3'

def ref_has_looks():
    raw = open(REF, 'rb').read()
    for i in range(0x20, 0x160, 20):
        off, load, size, _, _ = struct.unpack_from('>5I', raw, i)
        if load == 0x180ab400: return any(raw[0x200 + off + 0x10:0x200 + off + 0x400])
    return False

OFFS = 'SET_MINSHUT, SET_DIST = 0x800, 0x803'
CASES = [  # (name, old text in gx100_cfw.py, new text, section that must fail)
    ('control (unchanged)', None, None, None),
    ('settings pointer typo (0x1806cf94 -> 0x1806cf98, a real stock global)', "    sync:                                   ; settings -> cur in every list; clobbers r0..r3\n        li32 r1,#{SP:#x}", "    sync:\n        li32 r1,#0x1806cf98", '3'),
    ('Min Shutter byte moved onto a stock-used offset (0x800 -> 0x1c0)', OFFS, 'SET_MINSHUT, SET_DIST = 0x1c0, 0x803', '4'),
    ('snap distance byte moved onto a stock-used offset (0x803 -> 0x1c1)', OFFS, 'SET_MINSHUT, SET_DIST = 0x800, 0x1c1', '4'),
    ('snap distance byte onto the settings checksum word (0x803 -> 0xffd)', OFFS, 'SET_MINSHUT, SET_DIST = 0x800, 0xffd', '4'),
    ('new-row cur byte off by one (item+10)', 'curs.append(new_list[tab] + 12 * (cnt + extra) + 9)', 'curs.append(new_list[tab] + 12 * (cnt + extra) + 10)', '3'),
    ('moved lists re-pointed one byte off', 'for site in SITES[old]: repoint(site, old, new_list[tab])', 'for site in SITES[old]: repoint(site, old, new_list[tab] + 1)', '3'),
    ('two moved lists swapped (tab 6 references get list 7)', 'for site in SITES[old]: repoint(site, old, new_list[tab])', 'for site in SITES[old]: repoint(site, old, new_list[7 if tab == 6 else tab])', '3'),
    ('IMG SET position table re-pointed to the FOCUS table', '(IMG_SITES, IMG_TAB, t_img)', '(IMG_SITES, IMG_TAB, t_f5)', '3'),
    ('one IMG SET table site forgotten', '        for site in SITES[old]: repoint(site, old, new)', '        for site in SITES[old][:5]: repoint(site, old, new)', '3'),
    ('init hook target 4 bytes off', "br_to(a, 'bl', rl[f'init{i}'],", "br_to(a, 'bl', rl[f'init{i}'] + 4,", '3'),
    ('livefocus hook lands in snapload4', "br_to(0x1819eafc, 'bl', ol['livefocus'])", "br_to(0x1819eafc, 'bl', ol['livefocus'] + 4)", '3'),
    ('stub constant into the slot module-stub bytes (0x180aac04)', "        li32 r1,#{curtab:#x}\n    sl:", "        li32 r1,#0x180aac04\n    sl:", '3'),
    ('hook code back in section 1, which the camera never loads', 'SLOT_CODE, SLOT_CODE2 = 0x180ac400, 0x180acc00', 'SLOT_CODE, SLOT_CODE2 = 0x1807f400, 0x180acc00', '1'),
    ('GX200 adjust pointer injected (0x2007f388)', "        li32 r1,#{AP:#x}", "        li32 r1,#0x2007f388", '5'),
]

def run(name, old, new, want, looks):
    d = os.path.join(OUT, re.sub(r'\W+', '_', name)[:40]); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(TOOLS, os.path.join(d, 'tools'), ignore=shutil.ignore_patterns('__pycache__'))
    g = os.path.join(d, 'tools', 'gx100_cfw.py'); s = open(g).read()
    if old is not None:
        assert s.count(old) >= 1, f'{name}: mutation anchor not found'
        s = s.replace(old, new, 1); open(g, 'w').write(s)
    out = os.path.join(d, 'SLAUNCH3'); env = dict(os.environ, GX100_LOOKS='1' if looks else '0')
    b = subprocess.run([sys.executable, '-I', os.path.join(d, 'tools', 'gx100_build_cfw.py'), 'fw/gx100_3.bin', out],
                       capture_output=True, text=True, env=env)
    if b.returncode: return name, want, 'BUILD REFUSED', (b.stderr.strip().splitlines() or ['?'])[-1][:90], want is not None
    a = subprocess.run([sys.executable, '-I', os.path.join(d, 'tools', 'cfw_tests', 'gx100_audit_refs.py'), out],
                       capture_output=True, text=True, env=env)
    res = (a.stdout.strip().splitlines() or ['?'])[-1]
    if a.returncode not in (0, 1): res = 'AUDIT CRASHED: ' + (a.stderr.strip().splitlines() or ['?'])[-1][:80]
    failed = re.findall(r"'(\d)[^']*'", res) if 'FAIL' in res else []
    ok = (want is None and res.endswith('PASS')) or (want is not None and want in failed)
    return name, want, res, '', ok

def main():
    import concurrent.futures as cf
    os.makedirs(OUT, exist_ok=True)
    looks = ref_has_looks()
    print(f'reference build {REF}: looks {"included" if looks else "not included"}')
    allok = True
    with cf.ThreadPoolExecutor(5) as ex: results = list(ex.map(lambda c: run(*c, looks), CASES))   # own dir per case
    for name, want, res, note, ok in results:
        allok &= ok
        print(f'{"OK  " if ok else "MISS"} {name:82} expect {"PASS" if want is None else "FAIL in " + want:10} got {res} {note}')
    print('ALL MUTATIONS CAUGHT' if allok else 'SOME MUTATION NOT CAUGHT')
    return 0 if allok else 1

if __name__ == '__main__': sys.exit(main())

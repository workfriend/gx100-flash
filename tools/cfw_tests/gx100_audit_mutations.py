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

SP = "{PINS['SETTINGS_PTR'][0]:#x}"; AP = "{PINS['ADJ_PTR'][0]:#x}"
CASES = [  # (name, old text in gx100_cfw.py, new text, section that must fail)
    ('control (unchanged)', None, None, None),
    ('settings pointer typo in init stub (0x1806cf94 -> 0x1806cf98, a real stock global)',
     f"        push r3\n        li32 r1,#{SP}", "        push r3\n        li32 r1,#0x1806cf98", '3'),
    ('Film Look byte moved onto a stock-used offset (0x801 -> 0x1c0)', 'SET_MINSHUT, SET_LOOK, SET_STRENGTH = 0x800, 0x801, 0x802', 'SET_MINSHUT, SET_LOOK, SET_STRENGTH = 0x800, 0x1c0, 0x802', '4'),
    ('Look Strength byte moved onto a stock-used offset (0x802 -> 0x1c1)', 'SET_MINSHUT, SET_LOOK, SET_STRENGTH = 0x800, 0x801, 0x802', 'SET_MINSHUT, SET_LOOK, SET_STRENGTH = 0x800, 0x801, 0x1c1', '4'),
    ('Film Look byte onto the settings checksum word (0x801 -> 0xffd)', 'SET_MINSHUT, SET_LOOK, SET_STRENGTH = 0x800, 0x801, 0x802', 'SET_MINSHUT, SET_LOOK, SET_STRENGTH = 0x800, 0xffd, 0x802', '4'),
    ('new-row cur byte off by one (item+10)', 'curs = [new_list + 12 * (27 + i) + 9 ', 'curs = [new_list + 12 * (27 + i) + 10 ', '3'),
    ('re-pointed row-value sites off by one', '        new = new_list + (tgt - old)\n', '        new = new_list + (tgt - old) + 1\n', '3'),
    ('init hook target 4 bytes off', "A.asm(f'bl {a_in:#x}'", "A.asm(f'bl {a_in + 4:#x}'", '3'),
    ('stub constant into the slot module-stub bytes (0x180aac04)', "        li32 r3,#{cur:#x}", "        li32 r3,#0x180aac04", '3'),
    ('hook code back in section 1, which the camera never loads', 'SLOT_CODE = 0x180ac400', 'SLOT_CODE = 0x1807f400', '1'),
    ('wrong adjust pointer injected (0x2007f388)', f"        li32 r1,#{AP}", "        li32 r1,#0x2007f388", '3'),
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
    with cf.ThreadPoolExecutor(3) as ex: results = list(ex.map(lambda c: run(*c, looks), CASES))   # own dir per case
    for name, want, res, note, ok in results:
        allok &= ok
        print(f'{"OK  " if ok else "MISS"} {name:82} expect {"PASS" if want is None else "FAIL in " + want:10} got {res} {note}')
    print('ALL MUTATIONS CAUGHT' if allok else 'SOME MUTATION NOT CAUGHT')
    return 0 if allok else 1

if __name__ == '__main__': sys.exit(main())

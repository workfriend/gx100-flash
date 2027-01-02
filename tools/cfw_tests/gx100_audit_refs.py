#!/usr/bin/env python3
"""Audit every address the built GX100 CFW uses against the stock GX100 1.51 image (run from m32r-cam/work).
GX100 port of tools/cfw_tests/audit_refs.py (GX200).

  python3 -I ../tools/cfw_tests/gx100_audit_refs.py [../gx100/cfw/build/SLAUNCH3]

The source of truth is the BUILT file. The generators (tools/gx100_cfw.py and, when the build carries looks,
tools/gx100_cfw_looks.py) are only used to tell code from data and entry points, and are first proven to reproduce
the built file's diff exactly.
  0. built diff vs stock == generator patches + slot content (byte for byte; zero alignment padding accounted).
  1. layout: every slot object inside a slot body (slot+0x10..slot+0x400), no overlaps, grown segments overlap no
     segment/bss, no stock code reference or pointer-table word into the slot space (re-derived from the image).
  2. patch sites: old bytes == stock; code sites shown stock -> CFW (both must decode), data sites as words.
  3. 3a: an independent scan of the stock code (constants()) and image words finds EVERY reference into the five moved
     lists, the three position tables and the replaced option arrays; each must be re-pointed to the same offset in the
     new object (decoded from the built bytes), or be one of the four arrays of the unreferenced leftover menu set.
     3b/3c: every absolute address used by CFW code (seth/or3/add3 pairs, ld/st displacements, ld24, branch targets) and
     every pointer word in CFW data is INTERNAL (inside an allocated slot object), INHERITED (a label / option pointer
     copied from the stock rows or option arrays) or PINNED (PINS table or a stub's return address, shown with the stock
     instructions that use the same address). Hook branch targets must be generator entry points.
     3d: the row table (curtab) points at the cur bytes of the MIN. SHUTTER rows of the lists the menu state names.
     Unpinned addresses FAIL; pins that nothing uses (stale) FAIL.
  4. settings bytes owned by the CFW vs the stock max settings offset (register-tracked, tools/ptruse.py) and the
     block size read from the image (*0x1806cf98).
  5. contamination: no GX200 address constant (0x20000000..0x20800000) in CFW code/data/patches; no address named in
     gx200/NOTES.md used by the CFW.
Exit status 0 only if all sections pass.
"""
import os, re, sys, struct, subprocess, tempfile, collections, bisect, pickle
HERE = os.path.dirname(os.path.abspath(__file__)); TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import ricoh_file as K
import gx100_build_cfw as B
import gx100_cfw as F

OBJDUMP = os.path.join(TOOLS, 'bin', 'm32r-objdump')
STOCK = 'fw/gx100_3.bin'
CFW = sys.argv[1] if len(sys.argv) > 1 else '../gx100/cfw/build/SLAUNCH3'
RAM = (0x18000000, 0x18800000)
G200 = (0x20000000, 0x20800000)
STATE = F.PINS['MENU_STATE'][0]
NOWRITE = re.compile(r'(st|sth|stb|cmp|cmpi|cmpu|cmpui|b\w*|jmp|jl|push|nop|trap|rte|mvtc|mvtachi|mvtaclo)$')
DATAISH = re.compile(r'\*unknown\*|setpsw|clrpsw|lock |unlock |mvtc |mulwu1|machi|mulwhi')

def parse_s(path):
    ins = []
    for l in open(path):
        p = l.rstrip('\n').split('\t')
        if len(p) >= 3:
            try: ins.append((int(p[0].strip().rstrip(':'), 16), ' '.join(p[2:]).strip()))
            except ValueError: pass
    return ins

def objdump(data, org):
    with tempfile.NamedTemporaryFile(suffix='.bin', delete=False) as f: f.write(data); p = f.name
    try:
        out = subprocess.run([OBJDUMP, '-D', '-b', 'binary', '-m', 'm32r', '-EB', f'--adjust-vma={org:#x}', p],
                             capture_output=True, text=True, check=True).stdout
    finally: os.unlink(p)
    return [(int(m[1], 16), m[2].strip()) for m in
            (re.match(r'\s*([0-9a-f]+):\t[0-9a-f ]+\t(.*)$', l) for l in out.splitlines()) if m]

def constants(ins):
    """{address: [(insn addr, text)]}; a register holds a tracked address only until something else writes it."""
    out = collections.defaultdict(list); reg = {}
    for a, t in ins:
        for part in re.split(r'->|\|\|', t):
            part = part.strip(); mn = part.split(' ')[0]; ops = part[len(mn):].strip()
            dst = re.match(r'(r\d+|fp|lr|sp)\b', ops); dst = dst[1] if dst else None
            hit = None
            x = re.match(r'seth (\w+),#(0x[0-9a-f]+|\d+)$', part)
            if x: reg[x[1]] = (int(x[2], 0) << 16, a); continue
            x = re.match(r'(or3|add3) (\w+),(\w+),#(-?(?:0x[0-9a-f]+|\d+))$', part)
            if x and x[3] in reg and a - reg[x[3]][1] < 80:
                v = reg[x[3]][0] | (int(x[4], 0) & 0xffff) if x[1] == 'or3' else (reg[x[3]][0] + int(x[4], 0)) & 0xffffffff
                out[v].append((a, part)); reg[x[2]] = (v, a); continue
            x = re.match(r'(ld|st|ldh|lduh|sth|ldb|ldub|stb) (\w+),@\((-?(?:0x[0-9a-f]+|\d+)),(\w+)\)$', part)
            if x and x[4] in reg and a - reg[x[4]][1] < 80: hit = (reg[x[4]][0] + int(x[3], 0)) & 0xffffffff
            x = re.match(r'(ld|st|ldh|lduh|sth|ldb|ldub|stb) (\w+),@(\w+)$', part)
            if x and x[3] in reg and a - reg[x[3]][1] < 80: hit = reg[x[3]][0]
            if hit is not None: out[hit].append((a, part))
            x = re.match(r'ld24 (\w+),#?(0x[0-9a-f]+|\d+)$', part)
            if x: out[int(x[2], 0)].append((a, part)); reg[x[1]] = (int(x[2], 0), a); continue
            x = re.match(r'b\w*(?:\.\w)? (?:\w+,)*(?:0x)?([0-9a-f]{8})\b', part)
            if x: out[int(x[1], 16)].append((a, part))
            if dst and not NOWRITE.match(mn): reg.pop(dst, None)
    return out

def slot_body(a): return any(s + 0x10 <= a < s + 0x400 for s in B.STUBS)
def slot_any(a): return any(s <= a < s + 0x400 for s in B.STUBS)
def ascii4(w): return all(0x20 <= c < 0x7f or c in (9, 10, 13) for c in struct.pack('>I', w))

def has_looks(raw):
    for _, off, load, size, ba, bs in B.segtable(raw):
        if load == 0x180ab400: return any(raw[0x200 + off + 0x10:0x200 + off + 0x400])
    return False

def main():
    fails = []
    stock, cfw = K.load(STOCK), K.load(CFW)
    assert K.checksum(stock) == K.stored_sum(stock) and K.checksum(cfw) == K.stored_sum(cfw), 'checksum'
    S = {l: (bytes(stock[0x200 + o:0x200 + o + n]), ba, bs) for _, o, l, n, ba, bs in B.segtable(stock)}
    C = {l: (bytes(cfw[0x200 + o:0x200 + o + n]), ba, bs) for _, o, l, n, ba, bs in B.segtable(cfw)}
    assert list(S) == list(C), 'segment loads differ'
    looks = has_looks(cfw)
    P, SEG, INFO = F.patches(with_looks=looks)
    PINS = {a: f'gx100_cfw.{k}: {ev}' for k, (a, ev) in F.PINS.items()}
    entries = {INFO['minshut']: 'minshut stub', INFO['cap']['capmax']: 'shutter cap stub', INFO['cap']['capstep']: 'shutter cap stub, step'}
    entries.update({a: f'rows:{k}' for k, a in INFO['rows'].items() if re.match(r'(init|commit)\d|defaults', k)})
    entries.update({a: f'opts:{k}' for k, a in INFO['opts'].items() if re.match(r'lookpos|livelook|hintguard|setfocus|livefocus|snapload|snapcase', k)})
    code_ranges = [(F.body(sl)[0], F.body(sl)[0] + n) for sl, n in INFO['code_len'].items()]
    data_sites = {STATE + 8 + 4 * t for t in F.LISTS} | {STATE + 0x34 + t for t in F.LISTS} | {a + k for a, _ in F.INPLACE_FOCUS for k in (4, 8)} | \
                 {a + k for a, *_ in F.QUICK for k in (0, 4)}
    # return addresses of `bra` stubs: the stock instruction stream reaches each one right after the replaced code
    for snap, inf, cont, *_ in F.FOCUS_CASES: PINS[cont] = 'after the FOCUS position switch'
    PINS[F.PINS['FOCUS_SET'][0] + 8] = 'FOCUS setter after its first two words'
    PINS[0x1819eae8] = 'live FOCUS, list without MF: position + 1'; PINS[0x1819eafc] = 'live FOCUS: common switch'
    LK = None
    if looks:
        import gx100_cfw_looks as LK
        for k, v in LK.PINS.items():
            a, ev = (v if isinstance(v, tuple) else (v, ''))
            PINS[a] = PINS.get(a, '') + f' | gx100_cfw_looks.{k}: {ev}'
        r = LK.build(names=LK.TRIAL)
        if len(r) > 2 and isinstance(r[2], dict):
            for name, a in r[2].items():
                if isinstance(a, int) and slot_body(a): entries.setdefault(a, f'looks:{name}')
        cr = getattr(LK, 'CODE_RANGES', None)
        code_ranges += list(cr) if cr else [(LK.CODE, LK.SLOTS[0] + 0x400), (LK.CODE2, LK.SLOTS[3] + 0x400)]
        data_sites |= set(getattr(LK, 'DATA_SITES', ()))
    OBJ = [(old, 12 * n, INFO['lists'][t], f'list {t}') for t, (old, n) in F.LISTS.items()] + \
          [(F.IMG_TAB, 1, INFO['tab_img'], 'IMG SET table'), (F.F5_TAB, 1, INFO['tab_f5'], 'FOCUS table'), (F.F4_TAB, 1, INFO['tab_f4'], 'FOCUS table (no MF)')]
    RP = {a for o, n, *_ in OBJ for sa, oa, *_ in F.pair_sites(o, o + n) for a in (sa, oa)}
    print(f'stock {STOCK}  cfw {CFW}  (looks {"included" if looks else "not in this build"})')

    # ---------------- 0 ----------------
    expect = {}
    for addr, old, new in P:
        for i, b in enumerate(bytes.fromhex(new)): expect[addr + i] = b
    for addr, data in SEG.items():
        for i, b in enumerate(data): expect[addr + i] = b
    got = {}
    for l, (sd, *_) in S.items():
        cd = C[l][0]
        for i in range(len(cd)):
            if i < len(sd): same = cd[i] == sd[i]
            else: same = any(x <= l + i < x + len(y) and y[l + i - x] == cd[i] for x, (y, *_) in S.items())   # other stubs
            if not same: got[l + i] = cd[i]
    pad = [a for a, b in got.items() if a not in expect and b == 0 and slot_any(a)]
    extra = [a for a in got if a not in expect and a not in pad]
    def stock_byte(a):
        for l, (sd, *_) in S.items():
            if l <= a < l + len(sd): return sd[a - l]
        return None
    missing = [a for a, b in expect.items() if not ((a in got and got[a] == b) or stock_byte(a) == b)]
    ok0 = not extra and not missing
    print(f'\n== 0. built diff vs generator: {len(got)} changed bytes ({len(pad)} zero alignment padding in slots); '
          f'unexplained {len(extra)}, missing {len(missing)}  {"OK" if ok0 else "FAIL"}')
    for a in (extra + missing)[:8]: print(f'    {a:#x}')
    if not ok0: fails.append('0')

    # ---------------- 1 ----------------
    print('\n== 1. layout')
    objs = sorted((a, a + len(d)) for a, d in SEG.items())
    bad_obj = [(hex(a), hex(b)) for a, b in objs if not any(s + 0x10 <= a and b <= s + 0x400 for s in B.STUBS)]
    ovl = [(hex(x[0]), hex(y[0])) for x, y in zip(objs, objs[1:]) if y[0] < x[1]]
    print(f'  slot objects: {len(objs)}; outside a slot body (slot+0x10..+0x400): {bad_obj or "none"}; overlapping: {ovl or "none"}')
    if bad_obj or ovl: fails.append('1-objects')
    import gx100_emu as G
    lseg = [(l, l + len(C[l][0])) for i, l in enumerate(C) if i in G.LOADED]
    dead = [hex(a) for a, b in objs if not any(x <= a and b <= y for x, y in lseg)]
    print(f'  slot objects the camera never loads (loaded sections {G.LOADED}): {dead or "none"}')
    if dead: fails.append('1-never-loaded')
    rng = []
    for l, (cd, ba, bs) in C.items():
        if l in B.STUBS[1:]:                    # inside grown section 4: harmless only if both carry the same bytes
            o = l - B.SPAN[0]
            if C[B.SPAN[0]][0][o:o + len(cd)] != cd: fails.append('1-stub-bytes'); print(f'  {l:#x}: stub differs from section 4')
        else: rng.append((l, l + len(cd), f'seg {l:#x}'))
        if bs: rng.append((ba, ba + bs, f'bss {ba:#x}'))
        if len(cd) != len(S[l][0]):
            okg = (l, len(cd)) == B.SPAN
            print(f'  grown {l:#x}: {len(S[l][0]):#x} -> {len(cd):#x} ({"section 4 over all nine slots" if okg else "BAD"})')
            if not okg: fails.append('1-grow')
    rng.sort(); ov = [(x[2], y[2]) for x, y in zip(rng, rng[1:]) if y[0] < x[1]]
    print(f'  overlapping segment/bss ranges: {ov or "none"}')
    if ov: fails.append('1-overlap')
    stock_ins = parse_s('dis/gx100.s')
    base = int(open('dis/gx100.base').read(), 16); img = open('dis/gx100.bin', 'rb').read()
    SC = constants(stock_ins)
    words = collections.defaultdict(list)
    for i in range(0, len(img) - 3, 4): words[struct.unpack_from('>I', img, i)[0]].append(base + i)
    idx = {a: i for i, (a, _) in enumerate(stock_ins)}
    def dataish(a):
        i = idx.get(a & ~3, idx.get(a, None))
        return i is not None and sum(bool(DATAISH.search(t)) for _, t in stock_ins[max(0, i - 10):i + 10]) >= 5
    into = {v: u for v, u in SC.items() if slot_any(v)}
    real_into = {}
    for v, u in into.items():
        for a, p in u:
            d = dataish(a)
            print(f'  stock {a:#x} {p} -> {v:#x} (slot space): {"inside data decoded as code (ignored)" if d else "CODE REF"}')
            if not d: real_into.setdefault(v, []).append((a, p))
    def table_like(at):
        nb = [struct.unpack_from('>I', img, at - base + d)[0] for d in (-4, 4) if 0 <= at - base + d < len(img) - 3]
        return any(RAM[0] <= w < RAM[1] for w in nb)
    pw = {w: at for w, at in words.items() if slot_any(w) and not ascii4(w)}
    pw_real = {w: [a for a in at if table_like(a)] for w, at in pw.items()}
    for w, at in pw.items():
        print(f'      stock word {w:#x} at {[hex(a) for a in at][:4]}: '
              f'{"POINTER-TABLE-LIKE" if pw_real[w] else "isolated value (neighbours are not pointers)"}')
    print(f'  real stock code refs into the slot space: {len(real_into)}; pointer-table-like stock words into it: '
          f'{sum(1 for v in pw_real.values() if v)}')
    if real_into or any(pw_real.values()): fails.append('1-refs-into-slots')

    # ---------------- 2 ----------------
    print('\n== 2. patch sites')
    cfw_code = []; repoint = []; bad2 = []
    for addr, old, new in P:
        sb = bytes(b for b in (stock_byte(addr + i) for i in range(len(old) // 2)) if b is not None)
        if sb.hex() != old: bad2.append(hex(addr))
        if addr in data_sites:
            print(f'  {addr:#x} data  {old}  ->  {new}')
            continue
        si, ci = objdump(bytes.fromhex(old), addr), objdump(bytes.fromhex(new), addr)
        if any('*unknown*' in t for _, t in si + ci): bad2.append(f'{addr:#x} undecodable')
        txt = ' | '.join(f'{x} -> {y}' for (_, x), (_, y) in zip(si, ci))
        if addr in RP: repoint.append((addr, 0, new)); continue          # summarised below
        print(f'  {addr:#x} code  {txt}')
        cfw_code.append((addr, bytes.fromhex(new), addr))
    print(f'  re-pointed seth/or3 words: {len(repoint)} (checked in section 3)')
    print(f'  old bytes == stock: {"yes" if not bad2 else "NO " + str(bad2[:6])}')
    if bad2: fails.append('2')
    for lo, hi in code_ranges:
        for a, d in SEG.items():
            s, e = max(a, lo), min(a + len(d), hi)
            if s < e: cfw_code.append((s, d[s - a:e - a], s))

    # ---------------- 3 ----------------
    print('\n== 3. addresses used by CFW code and data')
    flags = []
    # 3a: independent reference scan
    def cb(a, n):
        for l, (cd, *_) in C.items():
            if l <= a and a + n <= l + len(cd): return cd[a - l:a - l + n]
    ptch = {a + i for a, o, _ in P for i in range(len(o) // 2)}
    bad3a = []; nre = 0
    for old, n, new, name in OBJ:
        k = 0
        for v in range(old, old + n):
            for a, p in SC.get(v, []):
                if p.startswith('b') or dataish(a): continue                      # data decoded as a branch
                lo = (a & ~3) - 64
                got = [w for w, u in constants(objdump(cb(lo, (a & ~3) + 4 - lo), lo)).items() if any(x == a for x, _ in u)]
                k += 1
                if got != [new + v - old]: bad3a.append(f'{name}: {a:#x} {p} -> {[hex(x) for x in got]}, want {new + v - old:#x}')
            for at in words.get(v, []):
                k += 1
                if at not in ptch or struct.unpack('>I', cb(at, 4))[0] != new + v - old:
                    if table_like(at): bad3a.append(f'{name}: pointer word at {at:#x}')
        nre += k; print(f'  3a. {name:20} {old:#x} -> {new:#x}: {k} references in stock code / tables')
        if not k: bad3a.append(f'{name}: no reference found, scan is blind')
    LEFT = {0x18108c08: 0x18108bf8, 0x181091cc: 0x181091bc, 0x181096c0: 0x181096b0, 0x18109278: 0x18109268}
    for o, name in ((F.OPT_IMG, 'IMG SET options'), (F.OPT_F5, 'FOCUS options'), (F.OPT_F4, 'FOCUS options (no MF)')):
        inlist = lambda at: any(l <= at < l + 12 * n for l, n in F.LISTS.values())
        left = [at for at in words[o] if at not in ptch and not inlist(at)]
        if SC.get(o) or [a for a in left if a not in LEFT]: bad3a.append(f'{name}: unpatched use {[hex(a) for a in left]} {SC.get(o)}')
        print(f'  3a. {name:20} {o:#x}: {len(words[o])} pointer words, {len(left)} in leftover arrays {[hex(a) for a in left]}')
    for at, arr in LEFT.items():                 # their containers must stay unreferenced (menu set of another model)
        holders = [h for h in words[arr]]
        # container = {list, bytes.., own sub-tables} from h to h+0x18; h-64..h are its handler words. A pointer to any of
        # it from outside itself, or a code reference other than to its count / cursor bytes (h+5, h+7: reset only), fails.
        used_by = [hex(c) for h in holders for c in range(h - 64, h + 0x18)
                   if [x for x in words.get(c, []) if not h - 64 <= x < h + 0x18]
                   or [p for a, p in SC.get(c, []) if not p.startswith('b') and c not in (h + 5, h + 7)]]
        if len(holders) != 1 or used_by: bad3a.append(f'leftover array {arr:#x}: holders {[hex(h) for h in holders]} used by {used_by}')
    print(f'  3a. {nre} references, {len(repoint)} re-pointed words, wrong: {bad3a[:6] or "none"}')
    if bad3a or len(repoint) != len(RP): flags.append('re-pointed sites')
    # 3d: curtab
    def cw(a): return struct.unpack('>I', cb(a, 4))[0]
    def text_of(lbl):
        e, t = cw(lbl), []; inv = {v: k for k, v in F.GLYPH.items()}
        while cb(e, 1) != b'\0': t.append(inv[struct.unpack('>H', cb(e, 2))[0]]); e += 2
        return ''.join(t)
    bad3d = []
    for k, (t, (old, n)) in enumerate(F.LISTS.items()):
        L = cw(STATE + 8 + 4 * t); c = cw(INFO['curtab'] + 4 * k); cnt = cb(STATE + 0x34 + t, 1)[0]
        x = 1 if t in F.RESTORE_TABS else 0
        r0 = F.LISTS[0][0] + 12 * (F.RESTORE_ROW - 1)          # stock RESTORE DEFAULTS entry (titles are not all ASCII)
        names = [text_of(cw(L + 12 * (n + i))) for i in range(x, cnt - n)]
        if x and cb(L + 12 * n, 12) != img[r0 - base:r0 - base + 12]: names.append('restore entry differs')
        if L != INFO['lists'][t] or c != L + 12 * (n + x) + 9 or names != ['MIN. SHUTTER']: bad3d.append((t, hex(L), hex(c), names))
    if cw(INFO['curtab'] + 4 * len(F.LISTS)): bad3d.append('table not terminated')
    print(f'  3d. row table: {len(F.LISTS)} lists, wrong: {bad3d or "none"}')
    if bad3d: flags.append('curtab')
    # 3b: constants in CFW code
    used = collections.defaultdict(list)
    for at, code, first in cfw_code:
        for v, u in constants(objdump(code, at)).items():
            u = [x for x in u if x[0] >= first]
            if u: used[v] += u
    # 3c: pointer words in CFW data (slot objects outside code ranges)
    inh = {struct.unpack_from('>I', img, a - base + 4 * i)[0] for a, n in [(l, 3 * k) for l, k in F.LISTS.values()] + [(F.OPT_IMG, 7), (F.OPT_F5, 5), (F.OPT_F4, 4)] for i in range(n)}
    def in_code(a): return any(lo <= a < hi for lo, hi in code_ranges)
    def seg_bytes(a, n):
        for b0, d in SEG.items():
            if b0 <= a and a + n <= b0 + len(d): return d[a - b0:a - b0 + n]
        return None
    text = []                                   # glyph strings referenced by CFW label tables (not pointers)
    for a, d in SEG.items():
        for o in range((-a) % 4, len(d) - 35, 4):
            if in_code(a + o): continue
            t = struct.unpack_from('>9I', d, o)
            if len(set(t)) == 1 and slot_body(t[0]):
                e = t[0]
                while True:
                    b2 = seg_bytes(e, 1)
                    if b2 is None: break
                    if b2 == b'\0': text.append((t[0], e + 1)); break
                    pr = seg_bytes(e, 2)
                    if pr is None or pr[0] != 0x01: break
                    e += 2
    def in_text(a, n=4): return any(lo < a + n and a < hi for lo, hi in text)
    inherited = 0
    for a, d in SEG.items():
        for o in range((-a) % 4, len(d) - 3, 4):
            if in_code(a + o) or in_text(a + o): continue
            w = struct.unpack_from('>I', d, o)[0]
            if not (RAM[0] <= w < RAM[1] or G200[0] <= w < G200[1]): continue
            if w in inh:
                inherited += 1; continue
            used[w].append((a + o, '.word'))
    objr = sorted((a, a + len(d)) for a, d in SEG.items())
    def internal(v): return any(lo <= v < hi for lo, hi in objr)
    hook_targets = {}
    for addr, old, new in P:
        if addr in data_sites or any(addr == r[0] for r in repoint): continue
        for x, t in objdump(bytes.fromhex(new), addr):
            m = re.match(r'(bl|bra) (?:0x)?([0-9a-f]{8})', t)
            if m: hook_targets[int(m[2], 16)] = (x, t)
    # DERIVED evidence: pinned addresses that stock code reaches without a literal. Each rule re-checks the STOCK
    # bytes; it is not a whitelist (a moved/typo'd address fails its rule).
    _flat = open('dis/gx100.bin', 'rb').read(); _fb = int(open('dis/gx100.base').read().strip(), 0)
    def _w(a): return struct.unpack_from('>I', _flat, a - _fb)[0]
    def derived(v):
        if v == 0x182e21cc:   # dispatcher 0x182a6e24: r4 = *(0x182e2188 + 4*id); tone id 17 -> 0x182e21cc
            ok = (_w(0x182a6ea4) == 0xd0c0182e and _w(0x182a6ea8) == 0x80e02188 and _w(0x182a6eac) & 0xffff0000 == 0x04a00000
                  and 0x182e2188 + 4 * 17 == v and _w(0x181f5aec) == 0x64111ec0)     # ldi r4,#17 -> jl r0 (tone writer)
            return 'dispatcher table 0x182e2188 (seth/or3 at 0x182a6ea4) + 4*id, id 17 passed at 0x181f5aec' if ok else None
        if v == 0x181f5afc:   # tone writer: instruction right after the stock cache store, `beqz r0,0x181f5b1c`
            ok = (_w(0x181f5af4) == 0x81e1bc64 and _w(0x181f5af8) == 0x18802901 and _w(0x181f5afc) >> 16 == 0xb080)
            return 'stock `beqz r0` after the cache store (or3 #0xbc64 at 0x181f5af4, stb r9,@r1 at 0x181f5af8)' if ok else None
        # stock instruction right after a word the CFW replaced by a branch to a stub: reached by falling through
        if any(a <= v - 4 < a + len(o) // 2 for a, o, _ in P) and not re.search(r'\b(bra|jmp)\b', dict(stock_ins).get(v - 4, 'bra')):
            return f'stock falls through from the replaced word {v - 4:#x} ({dict(stock_ins)[v - 4]})'
        return None
    rows, cnt = [], collections.Counter()
    for v in sorted(used):
        if not (RAM[0] <= v < RAM[1] or G200[0] <= v < G200[1] or 0xF0000000 <= v or v < 0x01000000): continue
        if v < 0x01000000 and not any(p.startswith(('b', 'ld24')) for _, p in used[v]): continue    # small immediates
        if slot_any(v):
            kind = 'INTERNAL' if internal(v) else 'FLAG'; ev = '' if kind == 'INTERNAL' else 'slot address outside any allocated object (stub bytes or gap)'
            if kind == 'INTERNAL' and v in hook_targets and v not in entries:
                kind, ev = 'FLAG', f'hook branch target is not a generator entry point {sorted(hex(e) for e in entries)}'
        else:
            nl = len(SC.get(v, [])); nw = len(words.get(v, []))
            if v in PINS:
                kind = 'PINNED'; ev = f'stock uses {nl} ptrwords {nw}; {PINS[v][:60]}'
                if nl == 0 and nw == 0 and not (0xF0000000 <= v):
                    dv = derived(v)
                    if dv: ev = f'derived: {dv}'
                    else: kind, ev = 'FLAG', 'pinned but NO stock evidence'
            else:
                kind = 'FLAG'; ev = f'NOT PINNED (stock uses {nl}, ptrwords {nw})'
        cnt[kind] += 1
        if kind == 'FLAG': flags.append(hex(v))
        if kind != 'INTERNAL':
            a, p = used[v][0]
            sev = ' ; '.join(f'{x:#x} {t}' for x, t in SC.get(v, [])[:2])
            rows.append(f'  {v:#010x} {kind:8} {ev:70} cfw {len(used[v]):2}x e.g. {a:#x} {p:<24} | stock: {sev[:70]}')
    print('\n'.join(rows))
    for t, (x, ins) in sorted(hook_targets.items()):
        local = not slot_any(t) and t in PINS and any(p.startswith('b') for _, p in SC.get(t, []))      # existing stock branch target
        print(f'  hook {x:#x} {ins:<22} -> {entries.get(t, "stock branch target: " + PINS[t] if local else "NOT AN ENTRY") }')
        if t not in entries and not local: flags.append(f'hook target {t:#x}')
    print(f'  inherited stock pointer words in lists / option arrays: {inherited}; glyph strings (text, skipped): {len(text)}; summary: {dict(cnt)}')
    # stale pins: used as a constant, is a patch site, contains a patch (function / data block), or is a re-point source
    patch_addrs = [a for a, _, _ in P]
    fn_starts = sorted(set(pickle.load(open('dis/gx100.fn.pkl', 'rb'))[0]))
    def fn_of(a):
        k = bisect.bisect_right(fn_starts, a) - 1
        return fn_starts[k] if k >= 0 else None
    stale = []
    for v in PINS:
        why = None
        if v in used: why = 'constant'
        elif v in patch_addrs: why = 'patch site'
        elif any(fn_of(a) == v for a in patch_addrs): why = 'function containing a patch'
        else:
            near = [a for a in patch_addrs if v <= a < v + 0x200 and max(p for p in PINS if p <= a) == v]
            if near: why = f'data block containing {len(near)} patch/re-point address(es)'
        print(f'  pin {v:#010x}: {why or "STALE (unused)"}')
        if not why: stale.append(hex(v))
    if stale: fails.append('3-stale-pin')
    if flags: fails.append('3'); print(f'  FLAGGED: {flags[:12]}')

    # ---------------- 4 ----------------
    own = sorted({F.SET_MINSHUT, F.SET_DIST})
    print(f'\n== 4. settings bytes owned by the CFW: {[hex(o) for o in own]}')
    r = subprocess.run([sys.executable, '-I', os.path.join(TOOLS, 'ptruse.py'), '0x1806cf94'], capture_output=True, text=True,
                       env=dict(os.environ, CAM='gx100'))
    m = re.search(r'(\d+) distinct offsets, max (\d+)', r.stdout); mx = int(m[2])
    taken = eval(re.search(r'addr-taken offsets: (\{.*\})', r.stdout)[1])
    worst = []
    for off, ss in taken.items():
        for s in ss:
            i = idx[int(s, 16)]; win = ' | '.join(t for _, t in stock_ins[i:i + 8])
            ln = [int(x, 0) for x in re.findall(r'ldi r6,#(0x[0-9a-f]+|\d+)', win) + re.findall(r'ld24 r6,#?(0x[0-9a-f]+)', win)]
            worst.append((off + (max(ln) if ln else 0), off, s, ln))
    reach = max(w[0] for w in worst) if worst else 0
    size = struct.unpack_from('>I', img, 0x1806cf98 - base)[0]
    print(f'  direct stock accesses: max offset {mx} (< {own[0]:#x}: {"yes" if mx < own[0] else "NO"})')
    print(f'  address-taken offsets: {len(worst)} sites; furthest offset+len(r6) = {reach} ({"below" if reach < own[0] else "REACHES"} {own[0]:#x})')
    for w in sorted(worst, reverse=True)[:3]: print(f'      off {w[1]} at {w[2]} len {w[3] or "none seen"} -> {w[0]}')
    print(f'  settings block size *0x1806cf98 = {size:#x}; owned bytes inside it and clear of the checksum word +0xffc: '
          f'{"yes" if own[-1] < size - 4 else "NO"}')
    if mx >= own[0] or reach >= own[0] or own[-1] >= size - 4: fails.append('4')

    # ---------------- 5 ----------------
    print('\n== 5. contamination')
    g2 = [hex(v) for v in used if G200[0] <= v < G200[1]]
    for addr, old, new in P:
        if addr not in data_sites: continue
        for o in range(0, len(new) - 7, 8):
            w = int(new[o:o + 8], 16)
            if G200[0] <= w < G200[1]: g2.append(f'{w:#x} in patch {addr:#x}')
    for a, d in SEG.items():
        for o in range((-a) % 4, len(d) - 3, 4):
            if in_code(a + o) or in_text(a + o): continue
            w = struct.unpack_from('>I', d, o)[0]
            if G200[0] <= w < G200[1]: g2.append(f'{w:#x} word at {a + o:#x}')
    other = '../gx200/NOTES.md'                  # the sister camera's notes, where present: none of its addresses may show up
    named = {int(m[1], 16) for m in re.finditer(r'0x([0-9a-fA-F]{8})', open(other).read())} if os.path.exists(other) else set()
    hits = [hex(v) for v in used if v in named]
    print(f'  GX200-range constants in CFW: {sorted(set(g2)) or "none"}')
    print(f'  addresses named in gx200/NOTES.md used by the CFW: {hits or "none"}')
    if g2 or hits: fails.append('5')

    print(f'\nRESULT: {"PASS" if not fails else "FAIL " + str(fails)}')
    return 0 if not fails else 1

if __name__ == '__main__': sys.exit(main())

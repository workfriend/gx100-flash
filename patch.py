#!/usr/bin/env python3
"""Patch Ricoh's official GX100 1.51 firmware. Needs only Python 3.8+ (no packages, no toolchain).

  python3 patch.py gx100-151.zip          (or the SLAUNCH3 file, or a folder holding it)

Writes:
  out/cfw/SLAUNCH3              the custom firmware: copy this ALONE to the card
  out/stock/SLAUNCH3 SLAUNCH7   Ricoh's untouched files, kept for going back (see README, "Back to stock")

The input and the output are checked against known SHA-256 values; anything else is refused.
Get the input from Ricoh (not included in this repo):
  https://www.ricoh-imaging.co.jp/english/r_dc/download/firmware/exe/gx100-151.zip
"""
import argparse, hashlib, os, pathlib, sys, tempfile, zipfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'tools'))

URL = 'https://www.ricoh-imaging.co.jp/english/r_dc/download/firmware/exe/gx100-151.zip'
STOCK = {'SLAUNCH3': 'bffa6f0ef5cefe94d49d1d6102bf216d2fa06150ca2ecade561ed2220e75bdb5',
         'SLAUNCH7': 'b5d505f69c6900a64024418027777147840fd7b868b859a61561959573cf24cb'}
CFW_SHA = 'c0d5172f518577f5e08a20eb22601cdcbcefd9758a2933b63f84a09d8e9712b2'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_stock(src):
    """{name: bytes} for whichever of SLAUNCH3 / SLAUNCH7 the input holds."""
    src = pathlib.Path(src)
    found = {}
    if src.is_dir():
        for p in src.rglob('*'):
            if p.name.upper() in STOCK and p.is_file():
                found[p.name.upper()] = p.read_bytes()
    elif zipfile.is_zipfile(src):
        with zipfile.ZipFile(src) as z:
            for info in z.infolist():
                name = info.filename.rsplit('/', 1)[-1].upper()
                if name in STOCK and '__MACOSX' not in info.filename:
                    found[name] = z.read(info)
    elif src.is_file():
        data = src.read_bytes()
        name = next((n for n, h in STOCK.items() if sha(data) == h), None)
        if name:
            found[name] = data
        elif data[:2] == b'MZ':
            sys.exit(f'{src.name} is the Windows self-extractor. Extract it first, or download the zip:\n  {URL}')
    else:
        sys.exit(f'{src}: not found. Download it from Ricoh:\n  {URL}')
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', help="Ricoh's gx100-151.zip, the stock SLAUNCH3, or a folder holding it")
    ap.add_argument('-o', '--out', default=str(HERE / 'out'), help='output folder (default: out/)')
    args = ap.parse_args()

    found = read_stock(args.input)
    if 'SLAUNCH3' not in found:
        sys.exit(f'No stock SLAUNCH3 in {args.input}. Use the official 1.51 download:\n  {URL}')
    for name, data in found.items():
        if sha(data) != STOCK[name]:
            sys.exit(f'{name} is not the official 1.51 file (sha256 {sha(data)[:16]}...). Nothing written.')

    import gx100_build_cfw as build
    out = pathlib.Path(args.out)
    for sub in ('stock', 'cfw'):
        (out / sub).mkdir(parents=True, exist_ok=True)
    for name, data in found.items():
        (out / 'stock' / name).write_bytes(data)

    # build into a temporary file; it only gets the real name once its hash is right
    fd, tmp = tempfile.mkstemp(dir=out / 'cfw')
    os.close(fd)
    try:
        build.build(str(out / 'stock' / 'SLAUNCH3'), tmp)
        got = sha(pathlib.Path(tmp).read_bytes())
        if got != CFW_SHA:
            sys.exit(f'Built file has sha256 {got}, expected {CFW_SHA}. Nothing written.')
        os.replace(tmp, out / 'cfw' / 'SLAUNCH3')
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

    print(f'Custom firmware: {out / "cfw" / "SLAUNCH3"}\n  sha256 {CFW_SHA}')
    print(f'Stock files for going back: {out / "stock"}')
    print('\nNext: format the card in the camera, copy ONLY the custom SLAUNCH3 to its root, then with the camera off\n'
          'turn the dial to Movie, hold Mode (up) and press Playback. Read README.md first.')


if __name__ == '__main__':
    main()

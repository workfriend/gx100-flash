"""Instruction and ELF encoders for the M32R simulator harnesses (tools/bin/m32r-run)."""
import os, struct

SIM = os.environ.get('SIM', os.path.join(os.path.dirname(__file__), 'bin', 'm32r-run'))
MAGIC = b'EMU-END\n'

def seth(r, v): return struct.pack('>HH', 0xD0C0 | r << 8, v >> 16)
def or3(r, v):  return struct.pack('>HH', 0x80E0 | r << 8 | r, v & 0xFFFF)
def li32(r, v): return seth(r, v) + or3(r, v)
def ldi16(r, v): return struct.pack('>Hh', 0x90F0 | r << 8, v)
NOP = 0x7000
def pair(a, b=NOP): return struct.pack('>HH', a, b)
JL_R0 = 0x1EC0
TRAP0 = 0x10F0
def st(src, dst): return 0x2040 | src << 8 | dst        # st src,@dst
def ldi8(r, v): return 0x6000 | r << 8 | (v & 0xFF)

def ldi8(r, v): return 0x6000 | r << 8 | (v & 0xFF)

# ---------- ELF writer ----------
def elf(entry, loads):
    loads = [(a, bytes(b)) for a, b in loads if b]
    ph, data = [], b''
    off = 52 + 32 * len(loads)
    off = (off + 15) & ~15
    for a, b in loads:
        ph.append(struct.pack('>8I', 1, off + len(data), a, a, len(b), len(b), 7, 4))
        data += b + b'\0' * (-len(b) % 16)
    # section headers: one PROGBITS (alloc+write+exec) per load, plus .shstrtab
    names = b'\0.shstrtab\0' + b''.join(b'.s%d\0' % i for i in range(len(loads)))
    strtab_off = off + len(data)
    data += names + b'\0' * (-len(names) % 4)
    shoff = off + len(data)
    sh = [b'\0' * 40, struct.pack('>10I', 1, 3, 0, 0, strtab_off, len(names), 0, 0, 1, 0)]
    noff, doff = 11, off
    for i, (a, b) in enumerate(loads):
        sh.append(struct.pack('>10I', noff, 1, 7, a, doff, len(b), 0, 0, 4, 0))
        noff += len(b'.s%d\0' % i); doff += len(b) + (-len(b) % 16)
    hdr = b'\x7fELF\x01\x02\x01' + b'\0' * 9
    hdr += struct.pack('>HHIIIIIHHHHHH', 2, 88, 1, entry, 52, shoff, 0, 52, 32, len(loads), 40, len(sh), 1)
    out = hdr + b''.join(ph)
    return out + b'\0' * (off - len(out)) + data + b''.join(sh)


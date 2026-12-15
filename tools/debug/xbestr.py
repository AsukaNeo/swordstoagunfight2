"""xbestr.py - print the string (ASCII or UTF-16) at guest addresses in default.xbe.

  py -3 tools/debug/xbestr.py 0x003CCCDE [0x...]
"""
import struct, sys
xbe = open('game/default.xbe', 'rb').read()
base = struct.unpack_from('<I', xbe, 0x104)[0]
nsec, shdr = struct.unpack_from('<II', xbe, 0x11C)
secs = []
for i in range(nsec):
    o = shdr - base + i * 56
    _, va, vsz, raw, rsz = struct.unpack_from('<IIIII', xbe, o)
    secs.append((va, vsz, raw, rsz))
def at(va):
    for sva, vsz, raw, rsz in secs:
        if sva <= va < sva + rsz:
            return raw + va - sva
for a in sys.argv[1:]:
    va = int(a, 16); o = at(va)
    if o is None:
        print('%08X: not in the file' % va); continue
    if xbe[o + 1] == 0 and xbe[o] != 0:
        e = o
        while xbe[e:e + 2] != b'\0\0': e += 2
        print('%08X: L"%s"' % (va, xbe[o:e].decode('utf-16le', 'replace')))
    else:
        e = xbe.index(b'\0', o)
        print('%08X: "%s"' % (va, xbe[o:e].decode('latin-1')))

"""stackstr.py - text and return addresses in a raw guest stack dump.

  py -3 tools/debug/stackstr.py cxx_throw_1.bin 0x00F7CEEC
"""
import re, struct, sys
data = open(sys.argv[1], 'rb').read()
base = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0
for m in re.finditer(rb'(?:[\x20-\x7e]\x00){4,}', data):
    print('%08X +%04X L"%s"' % (base + m.start(), m.start(), m.group().decode('utf-16le')))
for m in re.finditer(rb'[\x20-\x7e]{6,}', data):
    print('%08X +%04X  "%s"' % (base + m.start(), m.start(), m.group().decode()))
print('return-address-like words:')
for i in range(0, len(data) - 3, 4):
    w = struct.unpack_from('<I', data, i)[0]
    if 0x11000 <= w < 0x2C0000:
        print('  +%04X %08X' % (i, w))

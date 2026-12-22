import sys, struct, re
d = open(sys.argv[1], 'rb').read()
# directory entries: <len byte><path\0><u32 off><u32 size><u32 0>
ents = []
for m in re.finditer(rb'([\x05-\x7f])([A-Za-z0-9_\\\-\]\[ .]+\.(utx|usx|ukx|uax|u|ut2|unr|lin|uix|umx|lvl|ma))\x00', d[:0x10000]):
    L = m.group(1)[0]; s = m.group(2)
    if L != len(s) + 1: continue
    p = m.end()
    off, size, z = struct.unpack_from('<III', d, p)
    ents.append((m.start(), s.decode(), off, size, z))
for e in ents[:6] + ents[-4:]:
    print(hex(e[0]), e[1], hex(e[2]), hex(e[3]), e[4])
print(len(ents), "entries; last end", hex(ents[-1][2] + ents[-1][3]), "file", hex(len(d)))
base = ents[-1][0]
ok = sum(1 for a, b in zip(ents, ents[1:]) if a[2] + a[3] == b[2])
print("contiguous", ok, "of", len(ents) - 1)

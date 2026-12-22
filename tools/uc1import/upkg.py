import sys, struct
class R:
    def __init__(s, d, o): s.d, s.o = d, o
    def u32(s): v = struct.unpack_from('<I', s.d, s.o)[0]; s.o += 4; return v
    def i32(s): v = struct.unpack_from('<i', s.d, s.o)[0]; s.o += 4; return v
    def ci(s):
        b = s.d[s.o]; s.o += 1; neg = b & 0x80; v = b & 0x3F
        if b & 0x40:
            sh = 6
            while True:
                b = s.d[s.o]; s.o += 1; v |= (b & 0x7F) << sh; sh += 7
                if not b & 0x80: break
                if sh > 27: break           # 5 bytes at most; junk runs of 0xFF would grow forever
        return -v if neg else v
    def name(s):
        n = struct.unpack_from('<H', s.d, s.o)[0]; s.o += 2
        t = s.d[s.o:s.o+n].decode('latin1'); s.o += n + 1; return t
def read(d, base):
    r = R(d, base)
    tag, ver, lic, flags = r.u32(), None, None, None
    ver = struct.unpack_from('<HH', d, base+4); r.o += 4; flags = r.u32()
    nc, no, ec, eo, ic, io = [r.u32() for _ in range(6)]
    r.o = base + no; names = []
    for _ in range(nc): names.append(r.name()); r.u32()
    r.o = base + io; imps = []
    for _ in range(ic):
        cp, cn, pk, on = r.ci(), r.ci(), r.i32(), r.ci(); imps.append((names[cp], names[cn], pk, names[on]))
    r.o = base + eo; exps = []
    for _ in range(ec):
        cl, sup, pk, on, fl, sz = r.ci(), r.ci(), r.i32(), r.ci(), r.u32(), r.ci()
        of = r.ci() if sz > 0 else 0
        exps.append((cl, sup, pk, names[on], fl, sz, of))
    return ver, names, imps, exps
if __name__ == '__main__':
    d = open(sys.argv[1], 'rb').read(); base = int(sys.argv[2], 0)
    ver, names, imps, exps = read(d, base)
    def cname(i): return 'Class' if i == 0 else (imps[-i-1][3] if i < 0 else exps[i-1][3])
    print("version", ver, len(names), "names", len(imps), "imports", len(exps), "exports")
    from collections import Counter
    print(Counter(cname(e[0]) for e in exps).most_common(25))
    print("max export end", hex(max(e[6] + e[5] for e in exps)), "file", hex(len(d) - base))
    print("import packages:", sorted(set(i[3] for i in imps if i[1] == 'Package'))[:60])

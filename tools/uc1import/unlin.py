import sys, zlib, struct
src, dst = sys.argv[1], sys.argv[2]
d = open(src, 'rb').read(); o = 0; out = bytearray(); n = 0
while o + 8 <= len(d):
    usize, csize = struct.unpack_from('<II', d, o); o += 8
    out += zlib.decompress(d[o:o+csize]); o += csize; n += 1
open(dst, 'wb').write(out)
tag, ver, lic, flags, nn, no, en, eo, imn, imo = struct.unpack_from('<IHHIIIIIII', out, 0)
print(f"{n} chunks -> {len(out)} bytes; tag {tag:08X} version {ver} licensee {lic} names {nn} exports {en} imports {imn}")

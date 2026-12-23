"""Tables of an Unreal Championship 2 map (XboxMaps\\<map>.LIN).

A UC2 map file is a replay stream like UC1's .lin, but uncompressed and
holding only the map's own package: the package header (tag 9E2A83C1,
version 151, licensee 1), then the name table, the import table and the
export table back to back (the header's offsets are the original package's,
not the stream's), then the objects in load order.

  names:   i32 length (with the null), chars, u32 flags
  imports: i32 class package (name), i32 class name, i16 package, i32 name
  exports: i16 class, i16 super, i16 package, i16 (package again / group),
           i16 ?, i32 name, u32 flags, i32 serial size, i32 serial offset
           (26 bytes)

Per-map textures' pixels sit in XboxTextures\\<map>.xpr (+ _pb, _uma),
static mesh packages in XboxStaticMeshes. Reads your own copy of the game.

    python uc2lin.py <map.LIN>
"""
import struct, sys
from collections import Counter


def read(path):
    d = open(path, 'rb').read()
    tag, ver, lic, flags, nn, no, ne, eo, ni, io = struct.unpack_from('<IHHIiiiiii', d, 0)
    assert tag == 0x9E2A83C1, 'not a package'
    o, names = no, []
    for _ in range(nn):
        n = struct.unpack_from('<i', d, o)[0]
        names.append(d[o + 4:o + 3 + n].decode('latin1'))
        o += 8 + n
    imps = []
    for _ in range(ni):
        cp, cn, pk, on = struct.unpack_from('<iihi', d, o); o += 14
        imps.append(dict(class_package=names[cp], class_name=names[cn], package=pk, name=names[on]))
    exps = []
    for _ in range(ne):
        c, s, p, g, x = struct.unpack_from('<hhhhh', d, o)
        nm, fl, sz, off = struct.unpack_from('<iIii', d, o + 10); o += 26
        exps.append(dict(cls=c, super=s, package=p, group=g, unk=x, name=names[nm], flags=fl, size=sz, off=off))
    return dict(data=d, version=(ver, lic), names=names, imports=imps, exports=exps, objects_at=o)


def class_name(pkg, i):
    if i < 0: return pkg['imports'][-i - 1]['name']
    return pkg['exports'][i - 1]['name'] if i else 'Class'


if __name__ == '__main__':
    p = read(sys.argv[1])
    print(f"version {p['version']}, {len(p['names'])} names, {len(p['imports'])} imports, "
          f"{len(p['exports'])} exports; objects start at {p['objects_at']:#x} of {len(p['data']):#x}")
    for k, v in Counter(class_name(p, e['cls']) for e in p['exports']).most_common():
        print(f'{v:6} {k}')

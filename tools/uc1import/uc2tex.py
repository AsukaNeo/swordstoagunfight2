"""UC2 map textures: put a DDS (DXT1/3/5, as the UC1 recomp's dump writes
them) in place of one of a map's textures.

A map's textures live in XboxTextures\\<map>.xpr, one D3D resource header a
texture under its export name: (common, data offset, lock, format, size).
Format holds the dimension count (bits 4-7), the Xbox format (8-15: 0x0C
DXT1, 0x0E DXT3, 0x0F DXT5), mip count (16-19) and log2 width/height
(20-23, 24-27). DXT data is not swizzled: the mips follow one another as in
a DDS. The Texture export in the package carries Format (Unreal's: 3 DXT1,
7 DXT3, 8 DXT5), UBits/VBits, USize/VSize and UClamp/VClamp, which must
agree.

  python uc2tex.py <mod dir> <map> <texture export> <dds> [<mesh>]

edits <mod dir>\\XboxMaps\\<map>.unr and XboxTextures\\<map>.xpr (taken from
the game when the mod has none); with <mesh> (names joined by commas), each
mesh's first material becomes the texture.
"""
import os
import shutil
import struct
import sys

import uc2mesh
import uc2props
from uc2pkg import Package

FOURCC = {b'DXT1': (0x0C, 3, 8), b'DXT3': (0x0E, 7, 16), b'DXT5': (0x0F, 8, 16)}


def read_dds(path):
    d = open(path, 'rb').read()
    assert d[:4] == b'DDS '
    h, w = struct.unpack_from('<II', d, 12)
    mips = max(1, struct.unpack_from('<I', d, 28)[0])
    fourcc = d[84:88]
    xfmt, ufmt, block = FOURCC[fourcc]
    size, mw, mh = 0, w, h
    for _ in range(mips):
        size += max(1, mw // 4) * max(1, mh // 4) * block
        mw, mh = max(1, mw // 2), max(1, mh // 2)
    data = d[128:128 + size]
    assert len(data) == size, 'short DDS'
    return w, h, mips, xfmt, ufmt, data


def set_prop(p, tags, name, raw):
    t = uc2props.get(p, tags, name)
    assert t is not None and len(t.value) == len(raw), name
    t.value = raw


def replace(mod, m, tex, dds, mesh=None):
    unr = os.path.join(mod, 'XboxMaps', m + '.unr')
    xpr_path = os.path.join(mod, 'XboxTextures', m + '.xpr')
    if not os.path.exists(xpr_path):
        os.makedirs(os.path.dirname(xpr_path), exist_ok=True)
        game = os.path.join(os.path.dirname(__file__), '..', '..', 'game')
        shutil.copy(os.path.join(game, 'XboxTextures', m + '.xpr'), xpr_path)
    w, h, mips, xfmt, ufmt, data = read_dds(dds)
    ub, vb = w.bit_length() - 1, h.bit_length() - 1
    assert 1 << ub == w and 1 << vb == h, 'power-of-two sizes only'

    x = uc2mesh.Xpr(xpr_path)
    com, off, lock, fmt, sz = x.get(tex, 5)
    fmt = (fmt & 0xFF) | xfmt << 8 | mips << 16 | ub << 20 | vb << 24
    x.set(tex, [com, x.append(data, 128), lock, fmt, sz])

    p = Package(unr)
    i = p.find(tex, 'Texture')
    e = p.exports[i - 1]
    f, t, r = uc2props.read(p, e['data'], 0)
    set_prop(p, t, 'Format', bytes([ufmt]))
    set_prop(p, t, 'UBits', bytes([ub]))
    set_prop(p, t, 'VBits', bytes([vb]))
    for n, v in (('USize', w), ('VSize', h), ('UClamp', w), ('VClamp', h)):
        set_prop(p, t, n, struct.pack('<i', v))
    e['data'] = uc2props.write(f, t, r)

    for mesh in (mesh.split(',') if mesh else []):
        me = p.exports[p.find(mesh, 'StaticMesh') - 1]
        f, t, r = uc2props.read(p, me['data'], 0)
        mt = uc2props.get(p, t, 'Materials')
        v = bytearray(mt.value)
        # Materials: count, then a struct of tags; the Material tag is an
        # object (info 0x25) right after its name
        k = v.index(struct.pack('<i', p.name_index('Material')) + b'\x25')
        struct.pack_into('<i', v, k + 5, i)
        mt.value = bytes(v)
        me['data'] = uc2props.write(f, t, r)

    print('%s: %dx%d, %d mips, format 0x%02X; package %d, xpr %d' % (
        tex, w, h, mips, xfmt, p.write(unr, keep_layout=True), x.write(xpr_path)))


if __name__ == '__main__':
    replace(*sys.argv[1:6])

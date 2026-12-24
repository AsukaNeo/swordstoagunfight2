"""Read and write an ordinary Unreal Championship 2 package (version 151,
licensee 1): a map rebuilt by uc2unlin.py, or one the converter makes.

Layout (all little-endian):
  header  0x00 tag 9E2A83C1, u16 version 151, u16 licensee 1, u32 flags,
          i32 name count, name offset, export count, export offset,
          import count, import offset, 16-byte GUID, i32 generation count,
          then (export count, name count) per generation
  names   i32 length (with the null), chars, u32 flags
  objects each export's serial bytes
  imports i32 class package (name), i32 class name, i16 package, i32 name
  exports i16 class, i16 super, i16 package, i16 group, i16 unknown,
          i32 name, u32 flags, i32 serial size, i32 serial offset

Object references are 1-based export indices, negative import indices.
The writer lays the names out at 0x40, then the objects in the order given,
then imports and exports, as the game's own packages are. The GUID "STG
seekable pkg" marks a package this tool wrote.

    python uc2pkg.py <in.unr> <out.unr>   # read and write back (round trip)
"""
import struct, sys

SEEKABLE_GUID = b'STG seekable pkg'


class Package:
    def __init__(self, path=None):
        self.version, self.licensee, self.flags = 151, 1, 1
        self.guid = SEEKABLE_GUID
        self.names, self.name_flags = [], []
        self.imports, self.exports = [], []
        self.generations = None
        if path: self.read(open(path, 'rb').read())

    # ── reading ──
    def read(self, d):
        self.raw = d
        tag, self.version, self.licensee, self.flags, nn, no, ne, eo, ni, io = \
            struct.unpack_from('<IHHIiiiiii', d, 0)
        assert tag == 0x9E2A83C1, 'not a package'
        self.guid = d[0x24:0x34]
        ng = struct.unpack_from('<i', d, 0x34)[0]
        self.generations = [struct.unpack_from('<ii', d, 0x38 + 8 * i) for i in range(ng)]
        o = no
        for _ in range(nn):
            n = struct.unpack_from('<i', d, o)[0]
            self.names.append(d[o + 4:o + 3 + n].decode('latin1'))
            self.name_flags.append(struct.unpack_from('<I', d, o + 4 + n)[0])
            o += 8 + n
        o = io
        for _ in range(ni):
            cp, cn, pk, on = struct.unpack_from('<iihi', d, o); o += 14
            self.imports.append(dict(class_package=cp, class_name=cn, package=pk, name=on))
        o = eo
        for _ in range(ne):
            c, s, p, g, x = struct.unpack_from('<hhhhh', d, o)
            nm, fl, sz, off = struct.unpack_from('<iIii', d, o + 10); o += 26
            data = d[off:off + sz] if sz else b''
            self.exports.append(dict(cls=c, super=s, package=p, group=g, unk=x, name=nm,
                                     flags=fl, off=off, data=data, orig=(off, data)))

    # ── names and references ──
    def name(self, i): return self.names[i]

    # Stock names carry 0x04070010: RF_LoadForClient | RF_LoadForServer |
    # RF_LoadForEdit (0x70000). The loader makes a name only if it has the
    # flag for the context it loads in; in the game a name with only
    # LoadForEdit becomes None (property tags dropped, imports unresolved).
    def name_index(self, s, flags=0x04070010):
        try: return self.names.index(s)
        except ValueError:
            self.names.append(s); self.name_flags.append(flags)
            return len(self.names) - 1

    def obj_name(self, ref):
        if ref < 0: return self.names[self.imports[-ref - 1]['name']]
        if ref > 0: return self.names[self.exports[ref - 1]['name']]
        return 'None'

    def class_of(self, e): return self.obj_name(e['cls']) if e['cls'] else 'Class'

    def find(self, name, cls=None):
        for i, e in enumerate(self.exports):
            if self.names[e['name']] == name and (cls is None or self.class_of(e) == cls):
                return i + 1
        return 0

    # ── writing ──
    def write(self, path, order=None, keep_layout=False):
        """keep_layout: leave every unchanged object where the file read had
        it (Model, StaticMesh and TerrainSector hold absolute offsets of their
        own lazy arrays) and append changed and new objects, then the names
        and tables, after the old data."""
        offs = [0] * len(self.exports)
        kept = set()
        if keep_layout:
            # an object edited to the same size stays in place too
            for i, e in enumerate(self.exports):
                if 'orig' in e and len(e['data']) == len(e['orig'][1]):
                    kept.add(i)
                    offs[i] = e['orig'][0] if e['data'] else 0
            out = bytearray(self.raw[:max(e['orig'][0] + len(e['orig'][1])
                                          for e in self.exports if 'orig' in e)])
            for i in kept:
                e = self.exports[i]
                if e['data'] is not e['orig'][1]:
                    out[offs[i]:offs[i] + len(e['data'])] = e['data']
        else:
            out = bytearray(0x40)
        names_at = len(out)
        for s, f in zip(self.names, self.name_flags):
            b = s.encode('latin1') + b'\0'
            out += struct.pack('<i', len(b)) + b + struct.pack('<I', f)
        for i in (order if order is not None else
                  sorted(range(len(self.exports)), key=lambda i: self.exports[i].get('off', 1 << 40))):
            if i in kept: continue
            e = self.exports[i]
            offs[i] = len(out) if e['data'] else 0
            out += e['data']
        io = len(out)
        for m in self.imports:
            out += struct.pack('<iihi', m['class_package'], m['class_name'], m['package'], m['name'])
        eo = len(out)
        for i, e in enumerate(self.exports):
            out += struct.pack('<hhhhhiIii', e['cls'], e['super'], e['package'], e['group'],
                               e['unk'], e['name'], e['flags'], len(e['data']),
                               offs[i] if e['data'] else e.get('off', 0))
            e['off'] = offs[i] if e['data'] else e.get('off', 0)
        gens = [(len(self.exports), len(self.names))] if self.generations is None else \
            [(len(self.exports), len(self.names))] * max(1, len(self.generations))
        hdr = struct.pack('<IHHIiiiiii', 0x9E2A83C1, self.version, self.licensee, self.flags,
                          len(self.names), names_at, len(self.exports), eo, len(self.imports), io)
        hdr += self.guid + struct.pack('<i', len(gens))
        for g in gens: hdr += struct.pack('<ii', *g)
        assert len(hdr) <= 0x40, 'more than one generation needs a longer header'
        out[:len(hdr)] = hdr
        open(path, 'wb').write(out)
        return len(out)


if __name__ == '__main__':
    p = Package(sys.argv[1])
    src = open(sys.argv[1], 'rb').read()
    p.guid = src[0x24:0x34]
    n = p.write(sys.argv[2])
    dst = open(sys.argv[2], 'rb').read()
    diff = next((i for i in range(min(len(src), len(dst))) if src[i] != dst[i]), None)
    print(f'{n} bytes; identical: {src == dst}; first difference at {diff}')

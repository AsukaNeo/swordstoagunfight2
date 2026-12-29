"""Tagged properties of UC2 (version 151, licensee 1) objects.

An actor's bytes are a 22-byte state frame (exports with RF_HasStack,
0x02000000), then tags, each:
  u8 (0, or 1 at the end of the list; kept as read), i32 name, u8 info (type in the
  low 4 bits, size class in bits 4-6, bit 7 = array index follows, or a
  bool's value), [i32 struct name], [size: u8/u16/u32 for size classes
  5/6/7; classes 0-4 are 1, 2, 4, 12, 16 bytes], [u8 array index], value
and a last tag named None (with its leading byte). Object references are
i32 package indices, arrays an i32 count then the items.
"""
import struct

SIZES = {0: 1, 1: 2, 2: 4, 3: 12, 4: 16}
TYPES = {1: 'Byte', 2: 'Int', 3: 'Bool', 4: 'Float', 5: 'Object', 6: 'Name', 7: 'String',
         8: 'Class', 9: 'Array', 10: 'Struct', 11: 'Vector', 12: 'Rotator', 13: 'Str',
         14: 'Map', 15: 'FixedArray'}
STATE_FRAME = 22


class Tag:
    __slots__ = ('lead', 'name', 'type', 'struct', 'index', 'value', 'sc', 'sz')

    def __init__(self, name, type, value, struct=None, index=None, lead=0):
        self.lead, self.name, self.type, self.struct = lead, name, type, struct
        self.index, self.value = index, value
        self.sc = self.sz = None              # as read: kept while the value's length is

    def __repr__(self):
        return f'Tag({self.name}, {TYPES.get(self.type, self.type)}, {self.value!r:.40})'


def read(pkg, b, o=None):
    """Returns (state frame bytes, [Tag], bytes after the tags)."""
    if o is None: o = STATE_FRAME
    frame, tags, names = b[:o], [], pkg.names
    while True:
        lead = b[o]; n = struct.unpack_from('<i', b, o + 1)[0]; o += 5
        if lead == 1 or names[n] == 'None': break
        info = b[o]; o += 1
        t, sc, hi = info & 15, (info >> 4) & 7, info & 0x80
        st = None
        if t == 10: st = struct.unpack_from('<i', b, o)[0]; o += 4
        if sc < 5: sz = SIZES[sc]
        elif sc == 5: sz = b[o]; o += 1
        elif sc == 6: sz = struct.unpack_from('<H', b, o)[0]; o += 2
        else: sz = struct.unpack_from('<I', b, o)[0]; o += 4
        idx = None
        if hi and t != 3: idx = b[o]; o += 1
        if t == 3: val = bool(hi)
        else: val = b[o:o + sz]; o += sz
        tag = Tag(n, t, val, st, idx, lead); tag.sc, tag.sz = sc, sz
        tags.append(tag)
    tags.append(('None', lead, n))
    return frame, tags, b[o:]


def write(frame, tags, rest=b''):
    out = bytearray(frame)
    for t in tags:
        if isinstance(t, tuple):                 # the closing None
            out += bytes([t[1]]) + struct.pack('<i', t[2])
            continue
        v = b'' if t.type == 3 else bytes(t.value)
        sz = len(v)
        if t.sc is not None and (t.type == 3 or sz == t.sz):
            sc = t.sc
            if t.type == 3: sz = t.sz
        else:
            sc = {1: 0, 2: 1, 4: 2, 12: 3, 16: 4}.get(sz)
            if t.type == 3: sc = 0
        if sc is None: sc = 5 if sz < 0x100 else 6 if sz < 0x10000 else 7
        info = t.type | (sc << 4) | (0x80 if (t.index is not None or (t.type == 3 and t.value)) else 0)
        out += bytes([t.lead]) + struct.pack('<i', t.name) + bytes([info])
        if t.type == 10: out += struct.pack('<i', t.struct)
        if sc == 5: out += bytes([sz])
        elif sc == 6: out += struct.pack('<H', sz)
        elif sc == 7: out += struct.pack('<I', sz)
        if t.index is not None and t.type != 3: out += bytes([t.index])
        out += v
    return bytes(out) + rest


def get(pkg, tags, name):
    for t in tags:
        if not isinstance(t, tuple) and pkg.names[t.name] == name: return t
    return None

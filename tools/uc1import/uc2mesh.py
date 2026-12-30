"""UC2 static meshes: the per-map resource files and the mesh body.

A UC2 map's StaticMesh export holds bounds, sections and a collision tree;
what the GPU draws lives beside the map in XboxTextures:

  <map>_uma.xpr  vertex streams per mesh, <mesh>_VS / _CS / _AS / _UV0,
                 each resource header (u32 count, u32 offset into the data
                 block). VS is 10 bytes a vertex: three int16 positions,
                 (p - centre) / half-extent * 32767 against the section's
                 box, then a normal packed 11:11:10. CS and AS are 4 bytes
                 (D3DCOLOR, white in stock maps), UV0 two floats. Each
                 StaticMeshInstance has its own <instance>_CS, which must
                 match the mesh's vertex count.
  <map>_pb.xpr   one pushbuffer per section, <mesh>_<n>_pb, resource header
                 (u32 common, u32 size, u32 size, u32 offset); bit 31 of
                 common puts the data right after the header, else it is at
                 the offset in the data block. The buffer is BEGIN(prim),
                 index pairs (NV2A 0x1800, 2047 dwords a block), one 32-bit
                 index (0x1808) for an odd count, END, then one spare
                 dword that D3D overwrites with its JUMP back.

Neither file needs repacking: new data goes at the end of the data block
and the header is repointed.
"""
import math
import os
import struct


class Xpr:
    """An XPR1 bundle: header block with named resource headers, then data."""

    def __init__(self, path):
        d = bytearray(open(path, 'rb').read())
        magic, self.total, self.hs = struct.unpack_from('<4sII', d, 0)
        assert magic == b'XPR1', path
        self.d = d
        n = struct.unpack_from('<I', d, 12)[0]
        self.res = {}
        for i in range(n):
            a, b = struct.unpack_from('<II', d, 16 + 8 * i)
            name = d[12 + a:d.index(0, 12 + a)].decode('latin1')
            self.res[name] = 12 + b          # file offset of its header

    def get(self, name, n=2):
        return list(struct.unpack_from('<%dI' % n, self.d, self.res[name]))

    def set(self, name, vals):
        struct.pack_into('<%dI' % len(vals), self.d, self.res[name], *vals)

    def data(self, off, size):
        return bytes(self.d[self.hs + off:self.hs + off + size])

    def append(self, blob, align=16):
        """Add blob at the end of the data block; its offset in the block."""
        while len(self.d) % align:
            self.d.append(0)
        off = len(self.d) - self.hs
        self.d += blob
        return off

    def head(self, name, kind):
        """A resource's whole header: 20 bytes of a texture ('tex'), 8 of a
        vertex stream ('uma'), 16 of a pushbuffer ('pb') and its data if
        that follows."""
        o = self.res[name]
        n = {'tex': 20, 'uma': 8, 'pb': 16}[kind]
        if kind == 'pb' and self.get(name, 1)[0] & 0x80000000:
            n += (self.get(name, 2)[1] + 3) & ~3
        return bytes(self.d[o:o + n])

    def add(self, items, kind):
        """New resources, [(name, header)], after the ones here. The header
        block: a directory of (name, header) offsets, a 0, the names, the
        headers in the same order, -1, then 0xAD up to a page."""
        n = len(self.res)
        names = list(self.res)
        first, last = self.res[names[0]], self.res[names[-1]]
        heads = bytes(self.d[first:last]) + self.head(names[-1], kind)
        rel = [self.res[k] - first for k in names]
        for k, h in items:
            names.append(k)
            rel.append(len(heads))
            heads += h
        at, pool, where = 4 + 8 * len(names) + 4, b'', []
        for k in names:
            where.append(at + len(pool))
            pool += k.encode('latin1') + b'\0'
        while (at + len(pool)) % 16:
            pool += b'\0'
        base = at + len(pool)
        block = struct.pack('<I', len(names))
        block += b''.join(struct.pack('<II', w, base + r) for w, r in zip(where, rel))
        block += bytes(4) + pool + heads + b'\xff' * 4
        hs = (12 + len(block) + 4095) & ~4095
        block += b'\xad' * (hs - 12 - len(block))
        self.d = self.d[:12] + bytearray(block) + self.d[self.hs:]
        self.hs = hs
        struct.pack_into('<I', self.d, 8, hs)
        self.res = {k: 12 + base + r for k, r in zip(names, rel)}
        return len(names) - n

    def repack(self, size_of, n=2, align=16, off_i=1, skip=lambda h: False):
        """Rebuild the data block with only what the headers point at
        (size_of(name, header) gives each one's bytes); appended data
        leaves the old behind otherwise. Ranges shared by headers stay
        shared."""
        data, moved, size = bytearray(), {}, {}
        names = [k for k in self.res if not skip(self.get(k, n))]
        for name in names:                      # one copy an offset, the longest
            h = self.get(name, n)
            size[h[off_i]] = max(size.get(h[off_i], 0), size_of(name, h))
        for name in sorted(names, key=lambda k: self.get(k, n)[off_i]):
            h = self.get(name, n)
            if h[off_i] not in moved:
                while len(data) % align:
                    data.append(0)
                moved[h[off_i]] = len(data)
                data += self.data(h[off_i], size[h[off_i]])
            h[off_i] = moved[h[off_i]]
            self.set(name, h)
        before = len(self.d) - self.hs
        self.d = self.d[:self.hs] + data
        return before, len(data)

    def write(self, path):
        while len(self.d) % 16:
            self.d.append(0)
        struct.pack_into('<I', self.d, 4, len(self.d))
        open(path, 'wb').write(self.d)
        return len(self.d)


def copy_flags(donor, target):
    """The Capture the Flag flags' meshes and pictures, which each stock CTF
    map carries in its own files, from map path donor to map path target
    (both without .xpr). Without them the game draws from no buffer and
    crashes as the match starts."""
    for ext, kind in (('', 'tex'), ('_pb', 'pb'), ('_uma', 'uma')):
        a, b = Xpr(donor + ext + '.xpr'), Xpr(target + ext + '.xpr')
        offs = sorted({a.get(k)[1] for k in a.res} | {len(a.d) - a.hs}) if kind != 'pb' else []
        items = []
        for k in a.res:
            if 'CTF_' not in k or 'lag' not in k or k in b.res:
                continue
            h = bytearray(a.head(k, kind))
            if kind != 'pb':
                count, o = struct.unpack_from('<II', h)
                size = offs[offs.index(o) + 1] - o
                if kind == 'uma':
                    size = count * {'VS': 10, 'CS': 4, 'AS': 4, 'UV0': 8}[k.rsplit('_', 1)[1]]
                struct.pack_into('<I', h, 4, b.append(a.data(o, size), 128 if kind == 'tex' else 16))
            elif not h[3] & 0x80:
                raise ValueError('%s: its pushbuffer is not beside its header' % k)
            items.append((k, bytes(h)))
        print('flags%s: %d resources' % (ext, b.add(items, kind)))
        b.write(target + ext + '.xpr')


# ── geometry ──

def read_obj(path):
    """Vertices (pos, uv, normal) and triangles of a UC1 dump OBJ. The dump
    wrote V as 1 - v; this undoes it."""
    vs, vts, vns, tris, verts, index = [], [], [], [], [], {}
    for line in open(path):
        k = line.split()
        if not k:
            continue
        if k[0] == 'v':
            vs.append(tuple(map(float, k[1:4])))
        elif k[0] == 'vt':
            u, v = map(float, k[1:3])
            vts.append((u, 1.0 - v))
        elif k[0] == 'vn':
            vns.append(tuple(map(float, k[1:4])))
        elif k[0] == 'f':
            face = []
            for c in k[1:]:
                p = (c.split('/') + ['', ''])[:3]
                key = tuple(int(x) - 1 if x else -1 for x in p)
                if key not in index:
                    index[key] = len(verts)
                    verts.append((vs[key[0]],
                                  vts[key[1]] if key[1] >= 0 else (0.0, 0.0),
                                  vns[key[2]] if key[2] >= 0 else (0.0, 0.0, 1.0)))
                face.append(index[key])
            for i in range(1, len(face) - 1):
                tris.append((face[0], face[i], face[i + 1]))
    return verts, tris


def bounds(verts):
    lo = [min(v[0][i] for v in verts) for i in range(3)]
    hi = [max(v[0][i] for v in verts) for i in range(3)]
    # a box with no thickness is never in view: a sky's flat top stayed black
    for i in range(3):
        if hi[i] - lo[i] < 4:
            lo[i], hi[i] = lo[i] - 2, hi[i] + 2
    c = [(lo[i] + hi[i]) / 2 for i in range(3)]
    e = [max((hi[i] - lo[i]) / 2, 1e-3) for i in range(3)]
    r = max(math.dist(v[0], c) for v in verts)
    return lo, hi, c, e, r


def pack_normal(n):
    l = math.sqrt(sum(x * x for x in n)) or 1.0
    x, y, z = (a / l for a in n)
    q = lambda a, s, b: int(round(max(-1.0, min(1.0, a)) * s)) & ((1 << b) - 1)
    return q(x, 1023, 11) | (q(y, 1023, 11) << 11) | (q(z, 511, 10) << 22)


def streams(verts, c, e):
    vs = bytearray()
    for p, uv, n in (v[:3] for v in verts):
        q = [max(-32767, min(32767, int(round((p[i] - c[i]) / e[i] * 32767)))) for i in range(3)]
        vs += struct.pack('<3hI', *q, pack_normal(n))
    white = b'\xff' * 4 * len(verts)
    uv = b''.join(struct.pack('<2f', *v[1]) for v in verts)
    # the alpha stream: a terrain layer's weight at each corner
    alpha = b''.join(b'\xff\xff\xff' + bytes([int(255 * v[5] + 0.5) if len(v) > 5 else 255]) for v in verts)
    return bytes(vs), alpha, alpha, uv


def pushbuffer(tris):
    """BEGIN(triangles), the indices, END: what a section's _pb holds."""
    idx = [i for t in tris for i in t]
    out = bytearray(struct.pack('<II', 0x000417FC, 5))
    pairs = len(idx) // 2
    k = 0
    while k < pairs:
        n = min(2047, pairs - k)
        out += struct.pack('<I', 0x40000000 | (n << 18) | 0x1800)
        for j in range(k, k + n):
            out += struct.pack('<HH', idx[2 * j], idx[2 * j + 1])
        k += n
    if len(idx) % 2:
        out += struct.pack('<II', 0x00041808, idx[-1])
    out += struct.pack('<II', 0x000417FC, 0)
    # a spare last dword, as in every stock buffer: D3D's RunPushBuffer
    # writes its JUMP back to the ring over the buffer's last dword. Without
    # it the JUMP replaced END's parameter, the draw never ended and every
    # buffer D3D ran by jumping (the big ones) drew nothing.
    out += struct.pack('<I', 0)
    return bytes(out)


# ── the StaticMesh body (after its tagged properties) ──
# +0x00 FBox bounds (min, max; no valid byte)  +0x18 FSphere (centre, radius)
# +0x28 u32 ?, u32 section count, then per section: u32 first index,
# u16 max vertex, u16 triangles, u16 indices, FBox, half-extents, their
# inverses, ... centre. Only single-section meshes are handled so far.

def patch_body(b, o, verts, tris):
    """Rewrite bounds and section 0 of a one-section StaticMesh body at o."""
    lo, hi, c, e, r = bounds(verts)
    b = bytearray(b)
    assert struct.unpack_from('<I', b, o + 0x2C)[0] == 1, 'one section only'
    if os.environ.get('STG_SWAP_ALLBOXES'):
        # test aid: every other copy of the old box (collision tree nodes)
        ob = bytes(b[o:o + 24])
        nb = struct.pack('<6f', *lo, *hi)
        k = b.find(ob, o + 24)
        while k >= 0:
            b[k:k + 24] = nb
            k = b.find(ob, k + 24)
    struct.pack_into('<6f', b, o, *lo, *hi)
    struct.pack_into('<4f', b, o + 0x18, *c, r)
    if os.environ.get('STG_ORIGIN_CENTRE', '1') == '1':
        # positions encoded about the origin, not the box centre: collision
        # reads them without the centre (it put a UC1 level's floors far
        # below the drawn ones)
        c = [0.0, 0.0, 0.0]
        e = [max(abs(lo[i]), abs(hi[i]), 1e-3) for i in range(3)]
    s = o + 0x30
    struct.pack_into('<IHHH', b, s, 0, len(verts) - 1, len(tris), 3 * len(tris))
    struct.pack_into('<6f3f3f', b, s + 10, *lo, *hi, *e, *(1 / x for x in e))
    # the centre follows two u32s and two zero words
    cpos = s + 10 + 48 + 8 + 8
    old = struct.unpack_from('<3f', b, cpos)
    struct.pack_into('<3f', b, cpos, *c)
    return bytes(b), (lo, hi, c, e, r), old


# ---- collision ---------------------------------------------------------------
# After a one-section StaticMesh's section (body + 0xB6) comes its collision:
#   i32 CollisionModel (a Model, or 0: the triangles below are used)
#   u32 N, N box-tree nodes: 6f min/max, u32 leaf,
#       u16 left/right (inner) or u16 count, u16 first triangle (leaf)
#   u32 T, T triangles: u16 a, b, c (rendered vertex numbers), u16 material
#   8 bytes (0e 00 00 00 00 00 00 00 in every stock mesh)
COLL_AT = 0xB6
LEAF_TRIS = 4


def collision(verts, tris, pad=0.1):
    """The collision block (box tree + triangles) for one-material geometry."""
    import numpy as np
    P = np.array([v[0] for v in verts], np.float64)
    T = np.array(tris, np.int64)
    if not len(T):
        return empty_collision()
    corners = P[T]                       # (n, 3, 3)
    tlo, thi = corners.min(1), corners.max(1)
    nodes, order = [None], []
    mid = (tlo + thi) / 2

    def area(lo, hi):
        # (a trace carries the fighter's size with it, so thin boxes count too)
        d = hi - lo + 8
        return d[..., 0] * d[..., 1] + d[..., 1] * d[..., 2] + d[..., 2] * d[..., 0]

    def split(idx):
        """The cut that costs a trace least: each half's surface (its chance
        of being entered) times its triangles. (cost, order, where)"""
        best = None
        k = np.arange(1, len(idx))
        for axis in range(3):
            s = idx[np.argsort(mid[idx, axis], kind='stable')]
            r = s[::-1]
            left = area(np.minimum.accumulate(tlo[s]), np.maximum.accumulate(thi[s]))[:-1]
            right = area(np.minimum.accumulate(tlo[r]), np.maximum.accumulate(thi[r]))[::-1][1:]
            cost = left * k + right * (len(idx) - k)
            j = int(np.argmin(cost))
            if best is None or cost[j] < best[0]:
                best = float(cost[j]), s, j + 1
        return best

    def build(idx, at, depth=0):
        lo, hi = tlo[idx].min(0) - pad, thi[idx].max(0) + pad
        n = len(idx)
        if n > 1:
            cost, s, cut = split(idx)
        # a triangle costs about two boxes
        if n == 1 or n <= LEAF_TRIS and 2 * n <= 2 + 2 * cost / float(area(lo, hi)):
            nodes[at] = struct.pack('<6fIHH', *lo, *hi, 1, n, len(order))
            order.extend(idx.tolist())
            return
        if depth > 24:                  # (the game walks it by recursion)
            cut = n // 2
        left = len(nodes)
        nodes.extend([None, None])
        nodes[at] = struct.pack('<6fIHH', *lo, *hi, 0, left, left + 1)
        build(s[:cut], left, depth + 1)
        build(s[cut:], left + 1, depth + 1)

    build(np.arange(len(T)), 0)
    assert len(nodes) < 65536 and len(T) < 65536 and len(P) < 65536
    out = struct.pack('<iI', 0, len(nodes)) + b''.join(nodes)
    out += struct.pack('<I', len(T))
    out += b''.join(struct.pack('<4H', *T[k], 0) for k in order)
    return out


def empty_collision():
    """No collision at all: one empty leaf, no triangles, no model."""
    big = 3.4028234e38
    return (struct.pack('<iI', 0, 1) + struct.pack('<6fIHH', big, big, big, -big, -big, -big, 1, 0, 0)
            + struct.pack('<I', 0))


def collision_at(b, o):
    """Where the collision block of the StaticMesh body at o starts, and where
    it ends (the 8 closing bytes), or None if the layout isn't the known one."""
    def fits(at):
        if at + 12 > len(b):
            return None
        t_at = at + 8 + 32 * struct.unpack_from('<I', b, at + 4)[0]
        if t_at + 4 > len(b):
            return None
        end = t_at + 4 + 8 * struct.unpack_from('<I', b, t_at)[0]
        return (at, end) if end + 8 == len(b) else None
    nsec = struct.unpack_from('<I', b, o + 0x2C)[0]
    span = fits(o + 0x30 + 134 * nsec)
    if span:
        return span
    # some sections are longer: the one start that parses to the end
    spans = [s for s in (fits(a) for a in range(o + 0x30, len(b) - 12)) if s]
    return spans[0] if len(spans) == 1 else None


def set_collision(b, o, block):
    """The body with its collision block replaced."""
    span = collision_at(b, o)
    assert span, 'unknown StaticMesh layout'
    return bytes(b[:span[0]]) + block + bytes(b[span[1]:])

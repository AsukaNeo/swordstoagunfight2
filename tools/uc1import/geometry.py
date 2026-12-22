"""Pull a UC1 map's level geometry out of its decompressed .lin stream.

    python geometry.py <map.bin> <out.obj>

Writes the BSP (the level Model's node polygons) and the terrain grid as one
Wavefront OBJ, in Unreal units (Z up). Static meshes are not included yet.

Formats (version 119, licensee 30), all found by search rather than by
following the stream, since the walker can't place native objects reliably:

UModel
    None (empty property list)
    FBox BoundingBox (6 floats + byte IsValid), FSphere (4 floats)
    TArray<FVector> Vectors, TArray<FVector> Points      (compact count first)
    TArray<FBspNode> Nodes, each:
        FPlane (4 floats), u64 ZoneMask, u8 NodeFlags,
        7 compact ints: iVertPool, iSurf, iBack, iFront, iPlane,
                        iCollisionBound, iRenderBound
        FSphere (4 floats), u8 iZone[2], u8 NumVertices, 5 x i32
    TArray<FBspSurf> Surfs, each:
        compact Material, u32 PolyFlags, compact pBase, vNormal, vTextureU,
        vTextureV, iBrushPoly, Actor, FPlane (4 floats), float LightMapScale
    TArray<FVert> Verts, each: compact pVertex, compact iSide
    i32 NumSharedSides, i32 NumZones, ...

ATerrainInfo native data
    ... TArray<FVector> Vertices (HeightmapX * HeightmapY, row-major, world
    space), i32 SectorsX, i32 SectorsY, TArray<FVector> normals ...

The level Model is told apart from static meshes' collision Models (same
layout) by its surfaces: their Actor fields point at the map's Brush actors.
"""
import sys, struct
from linstream import tables
from upkg import R

PF_INVISIBLE = 0x1
PF_FAKEBACKDROP = 0x80          # skybox faces


def f(d, r, n):
    v = struct.unpack_from('<%df' % n, d, r.o); r.o += 4 * n; return v


def unit(d, o):
    x, y, z = struct.unpack_from('<3f', d, o)
    return abs(x * x + y * y + z * z - 1) < 1e-3


def node_at(d, p):
    """End of one FBspNode at p, or None if p doesn't look like one."""
    if not unit(d, p) or not -1e6 < struct.unpack_from('<f', d, p + 12)[0] < 1e6:
        return None
    r = R(d, p + 25)
    for _ in range(7): r.ci()
    r.o += 16
    if d[r.o] > 64 or d[r.o + 1] > 64 or d[r.o + 2] > 32:
        return None
    return r.o + 23


def node_runs(d, start, least=40):
    """(count position, node count) for every run of >= least nodes."""
    out = []; p = start
    while p < len(d) - 80:
        n, q = 0, p
        while True:
            try: e = node_at(d, q)
            except (struct.error, IndexError): e = None
            if not e: break
            n += 1; q = e
        if n >= least:
            out.append((p, n)); p = q
        else:
            p += 1
    return out


def model_header(d, nodes_at, back=400000):
    """Find the Model start whose Vectors and Points arrays end at nodes_at
    (the Nodes count)."""
    for h in range(max(0, nodes_at - back), nodes_at):
        if d[h] != 0: continue
        try:
            r = R(d, h + 42); nv = r.ci()
            if not 0 < nv < 200000: continue
            r.o += 12 * nv; npt = r.ci()
            if not 0 < npt < 200000: continue
            if r.o + 12 * npt == nodes_at: return h
        except IndexError:
            pass
    return None


def read_model(d, h):
    r = R(d, h + 1)
    M = {'box': f(d, r, 6)}; r.o += 1; f(d, r, 4)
    M['vectors'] = [f(d, r, 3) for _ in range(r.ci())]
    M['points'] = [f(d, r, 3) for _ in range(r.ci())]
    M['nodes'] = []
    for _ in range(r.ci()):
        pl = f(d, r, 4); r.o += 9
        vp, surf, back, front, cop, coll, rend = [r.ci() for _ in range(7)]
        r.o += 16; nv = d[r.o + 2]; r.o += 23
        M['nodes'].append(dict(plane=pl, vp=vp, surf=surf, nv=nv))
    M['surfs'] = []
    for _ in range(r.ci()):
        mat = r.ci(); pf = struct.unpack_from('<I', d, r.o)[0]; r.o += 4
        base, nrm, u, v, bp, act = [r.ci() for _ in range(6)]
        pl = f(d, r, 4); r.o += 4
        M['surfs'].append(dict(mat=mat, flags=pf, actor=act, plane=pl))
    M['verts'] = [(r.ci(), r.ci()) for _ in range(r.ci())]
    return M


def find_level_model(d, m):
    exps = m['exps']
    def cls(i):
        return m['imps'][-i - 1][3] if i < 0 else (exps[i - 1]['name'] if i else 'Class')
    brushes = {i + 1 for i, e in enumerate(exps) if cls(e['cls']) == 'Brush'}
    best = None
    for p, n in node_runs(d, 0):
        h = model_header(d, p - (1 if n < 64 else 2))
        if h is None: continue
        try: M = read_model(d, h)
        except (IndexError, struct.error): continue
        hits = sum(s['actor'] in brushes for s in M['surfs'])
        if M['surfs'] and (best is None or hits > best[0]):
            best = (hits, h, M)
    return best


def find_terrain(d, start=0):
    """Largest row-major grid of world-space vertices: a compact count n = w*w
    followed by n vectors whose rows step evenly in X."""
    best = None
    for w in (512, 256, 128, 64, 32):
        n = w * w
        b = bytearray(); v = n
        # encode n as a compact index
        first = v & 0x3F; v >>= 6
        b.append(first | (0x40 if v else 0))
        while v:
            b.append((v & 0x7F) | (0x80 if v >> 7 else 0)); v >>= 7
        o = d.find(bytes(b), start)
        while o >= 0:
            p = o + len(b)
            try:
                x0, y0, _ = struct.unpack_from('<3f', d, p)
                x1, y1, _ = struct.unpack_from('<3f', d, p + 12)
                xr, yr, _ = struct.unpack_from('<3f', d, p + 12 * w)
                step = x1 - x0
                if 1 < step < 10000 and y1 == y0 and xr == x0 and abs((yr - y0) - step) < 1e-2:
                    verts = [struct.unpack_from('<3f', d, p + 12 * i) for i in range(n)]
                    return w, p, verts
            except struct.error:
                pass
            o = d.find(bytes(b), o + 1)
    return best


def write_obj(path, M, terrain):
    with open(path, 'w') as out:
        out.write('# UC1 level geometry: BSP then terrain, Unreal units, Z up\n')
        P = M['points']
        for x, y, z in P: out.write('v %g %g %g\n' % (x, y, z))
        out.write('g bsp\n')
        faces = 0
        for nd in M['nodes']:
            s = M['surfs'][nd['surf']] if nd['surf'] < len(M['surfs']) else None
            if s and s['flags'] & (PF_INVISIBLE | PF_FAKEBACKDROP): continue
            idx = [M['verts'][k][0] + 1 for k in range(nd['vp'], nd['vp'] + nd['nv'])]
            if len(idx) >= 3:
                out.write('f ' + ' '.join(map(str, idx)) + '\n'); faces += 1
        tf = 0
        if terrain:
            w, _, V = terrain; base = len(P)
            for x, y, z in V: out.write('v %g %g %g\n' % (x, y, z))
            out.write('g terrain\n')
            for j in range(w - 1):
                for i in range(w - 1):
                    a = base + j * w + i + 1
                    out.write('f %d %d %d %d\n' % (a, a + 1, a + w + 1, a + w)); tf += 1
    return faces, tf


if __name__ == '__main__':
    d = open(sys.argv[1], 'rb').read()
    m = tables(d, 0x205d)
    lm = find_level_model(d, m)
    if not lm: sys.exit('no level model found')
    hits, h, M = lm
    print('level model at %#x: %d points, %d nodes, %d surfs (%d on brushes), %d verts'
          % (h, len(M['points']), len(M['nodes']), len(M['surfs']), hits, len(M['verts'])))
    t = find_terrain(d)
    if t: print('terrain %dx%d at %#x' % (t[0], t[0], t[1]))
    else: print('no terrain found')
    faces, tf = write_obj(sys.argv[2], M, t)
    print('wrote', sys.argv[2], faces, 'BSP faces,', tf, 'terrain quads')

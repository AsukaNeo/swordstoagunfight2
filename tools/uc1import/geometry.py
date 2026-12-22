"""Pull a UC1 map's level geometry out of its decompressed .lin stream.

    python geometry.py <map.bin> <out.obj> [walk.pkl]

Writes the BSP (the level Model's node polygons), the terrain grid and, given
linwalk.py's output, every placed static mesh, as one Wavefront OBJ in Unreal
units (Z up).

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

UStaticMesh
    None, FBox, FSphere (as UPrimitive)
    TArray<FStaticMeshSection>, each i32 IsStrip + u16 FirstIndex,
        MinVertexIndex, MaxVertexIndex, NumTriangles, NumPrimitives
    FBox again (same bytes as the first: the search key), 24 bytes (licensee)
    vertex stream: compact n, n x (FVector Position, FVector Normal), i32 rev
    color stream, alpha stream: compact n, n x 4 bytes, i32 rev
    TArray of UV streams: compact n, n x 2 floats, i32 coord index, i32 rev
    index buffer: compact n, n x u16, i32 rev; then wireframe indices ...

UStaticMeshInstance (one per placed mesh, in the map package)
    None, color stream (compact n = the mesh's vertex count, 4n, i32 rev),
    TArray of lights: compact actor, compact m, m = ceil(n/8) visibility
    bytes, i32 applied.
    Mesh blocks carry no name, so each mesh is matched through its actors'
    instance sizes (which give its vertex count) and the stream order: meshes
    are loaded in the order actors first reference them.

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


def mesh_headers(d, start=0):
    out = []
    for p in range(start, len(d) - 200):
        if d[p] != 0 or d[p + 25] != 1: continue
        r = R(d, p + 42)
        try: ns = r.ci()
        except IndexError: continue
        if 1 <= ns <= 64 and d[r.o + 14 * ns:r.o + 14 * ns + 25] == d[p + 1:p + 26]:
            out.append(p)
    return out


def read_mesh(d, p):
    r = R(d, p + 42); ns = r.ci(); r.o += 14 * ns + 25 + 24
    nv = r.ci(); V = [struct.unpack_from('<3f', d, r.o + 24 * k) for k in range(nv)]
    r.o += 24 * nv + 4
    for size in (4, 4):                        # color and alpha streams
        n = r.ci(); r.o += size * n + 4        # (r.ci() moves r.o: never r.o += r.ci())
    for _ in range(r.ci()):                    # UV streams
        n = r.ci(); r.o += 8 * n + 8
    ni = r.ci(); I = struct.unpack_from('<%dH' % ni, d, r.o)
    if ni % 3 or (I and max(I) >= nv): raise ValueError('bad mesh')
    return V, I


def _ci_len(v):
    return 1 if v < 64 else (2 if v < 8192 else 3)


def instance_fit(sizes, n):
    """How many StaticMeshInstance sizes fit a mesh of n vertices exactly."""
    nb = (n + 7) // 8; base = 1 + _ci_len(n) + 4 * n + 4; k = 0
    for S in sizes:
        if any(base + _ci_len(L) + L * (_ci_len(nb) + nb + 4 + w) == S
               for L in range(64) for w in (1, 2)):
            k += 1
    return k


def placed_meshes(d, m, walk):
    """[(mesh name, Location, Rotation, scale3)] for StaticMeshActors, and the
    mesh name -> instance sizes, in first-reference order."""
    from props119 import props
    names, exps, imps = m['names'], m['exps'], m['imps']
    def objname(i):
        if i > 0: return exps[i - 1]['name']
        im = imps[-i - 1]; s = im[3]; pk = im[2]
        while pk < 0: s = imps[-pk - 1][3] + '.' + s; pk = imps[-pk - 1][2]
        return s
    actors, sizes, order = [], {}, []
    for p, e in sorted(walk, key=lambda t: t[0]):
        r = R(d, p)
        if e['flags'] & 0x02000000:
            node = r.ci(); r.ci(); r.o += 12
            if node: r.ci()
        pr, _ = props(d, r.o, names)
        P = {t[0]: t for t in pr or []}
        if 'StaticMesh' not in P or P['StaticMesh'][1] != 'Object': continue
        name = objname(R(P['StaticMesh'][3], 0).ci())
        if name not in sizes: sizes[name] = set(); order.append(name)
        if not e['name'].startswith('StaticMeshActor'): continue
        if 'StaticMeshInstance' in P:
            sizes[name].add(exps[R(P['StaticMeshInstance'][3], 0).ci() - 1]['size'])
        loc = struct.unpack('<3f', P['Location'][3]) if 'Location' in P else (0, 0, 0)
        rot = struct.unpack('<3i', P['Rotation'][3]) if 'Rotation' in P else (0, 0, 0)
        sc = struct.unpack('<f', P['DrawScale'][3])[0] if 'DrawScale' in P else 1.0
        s3 = struct.unpack('<3f', P['DrawScale3D'][3]) if 'DrawScale3D' in P else (1, 1, 1)
        actors.append((name, loc, rot, tuple(sc * v for v in s3)))
    return actors, sizes, order


def match_meshes(d, sizes, order):
    """mesh name -> (V, I): the best instance-size fit, earliest in the stream
    after the previous mesh's block."""
    blocks = []
    for p in mesh_headers(d, 0x40000):
        try: blocks.append((p,) + read_mesh(d, p))
        except (ValueError, IndexError, struct.error): pass
    out, last, used = {}, 0, set()
    for name in order:
        if not sizes[name]: continue
        fits = [(instance_fit(sizes[name], len(V)), p, V, I) for p, V, I in blocks if p not in used]
        best = max((f[0] for f in fits), default=0)
        if not best: continue
        c = [f for f in fits if f[0] == best]
        after = [f for f in c if f[1] > last]
        _, p, V, I = min(after or c, key=lambda f: f[1])
        out[name] = (V, I); used.add(p); last = max(last, p)
    return out


def rot_matrix(pitch, yaw, roll):
    import math
    k = 2 * math.pi / 65536
    sp, cp = math.sin(pitch * k), math.cos(pitch * k)
    sy, cy = math.sin(yaw * k), math.cos(yaw * k)
    sr, cr = math.sin(roll * k), math.cos(roll * k)
    return ((cp * cy, cp * sy, sp),
            (sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, -sr * cp),
            (-(cr * sp * cy + sr * sy), cy * sr - cr * sp * sy, cr * cp))


def write_obj(path, M, terrain, meshes=(), actors=()):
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
            base += len(V)
        else:
            base = len(P)
        placed = 0
        for name, loc, rot, s3 in actors:
            if name not in meshes: continue
            V, I = meshes[name]; X, Y, Z = rot_matrix(*rot)
            out.write('g sm_%s\n' % name.replace('.', '_'))
            for x, y, z in V:
                x, y, z = x * s3[0], y * s3[1], z * s3[2]
                out.write('v %g %g %g\n' % tuple(loc[i] + x * X[i] + y * Y[i] + z * Z[i] for i in range(3)))
            for k in range(0, len(I), 3):
                out.write('f %d %d %d\n' % (base + I[k] + 1, base + I[k + 1] + 1, base + I[k + 2] + 1))
            base += len(V); placed += 1
    return faces, tf, placed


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
    meshes, actors = {}, []
    if len(sys.argv) > 3:
        import pickle
        walk, _ = pickle.load(open(sys.argv[3], 'rb'))
        actors, sizes, order = placed_meshes(d, m, walk)
        meshes = match_meshes(d, sizes, order)
        print('static meshes: %d of %d named, %d actors'
              % (len(meshes), sum(1 for n in order if sizes[n]), len(actors)))
    faces, tf, placed = write_obj(sys.argv[2], M, t, meshes, actors)
    print('wrote', sys.argv[2], faces, 'BSP faces,', tf, 'terrain quads,', placed, 'static meshes')

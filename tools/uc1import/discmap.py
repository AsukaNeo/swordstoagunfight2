"""A UC1 map from the disc, as the files the converter (uc1build.py) reads.

    python discmap.py <UC1 disc folder> <map> <out folder>

The same files that tools/uc1dump of the UC1 port writes from a snapshot of
the running game: properties.jsonl, materials.json, textures.json + textures/,
staticmeshes.json + staticmeshes/, staticmesh_instances.json and
level/<map>/{actors,bsp,terrain}.json + terrain<n>.obj.
"""
import json, os, struct, sys
import numpy as np
import lindisc, uc1pixels as px
from discvals import Values
from lindisc import MESH_TAGS, Bad, ci
from upkg import R

NATIVE = {'Level', 'Model', 'Polys', 'StaticMesh', 'StaticMeshInstance', 'TerrainSector', 'KMeshProps', 'ConvexVolume'}
FORMATS = {'TEXF_P8': 0, 'TEXF_RGBA7': 1, 'TEXF_RGB16': 2, 'TEXF_DXT1': 3, 'TEXF_RGB8': 4, 'TEXF_RGBA8': 5,
           'TEXF_NODATA': 6, 'TEXF_DXT3': 7, 'TEXF_DXT5': 8, 'TEXF_L8': 9, 'TEXF_G16': 10}
SHORT = {0: 'P8', 1: 'RGBA7', 2: 'RGB16', 3: 'DXT1', 4: 'RGB8', 5: 'RGBA8', 6: 'NODATA', 7: 'DXT3', 8: 'DXT5', 9: 'L8',
         10: 'G16'}
FACES = ('px', 'nx', 'py', 'ny', 'pz', 'nz')
LINKS = ('Diffuse', 'Material', 'Material1', 'Material2', 'SelfIllumination', 'Specular', 'Opacity', 'FallbackMaterial')
ACTOR_KEYS = ('Location', 'Rotation', 'DrawScale', 'DrawScale3D', 'PrePivot', 'StaticMesh', 'Skins', 'Mesh', 'Texture',
              'DrawType', 'Style', 'bHidden', 'Tag', 'Event', 'Group', 'LightType', 'LightEffect', 'LightBrightness',
              'LightHue', 'LightSaturation', 'LightRadius', 'bStatic', 'bNoDelete', 'bCollideActors', 'bBlockActors',
              'bBlockPlayers', 'CollisionRadius', 'CollisionHeight', 'Region')
TERRAIN_KEYS = ('Location', 'Rotation', 'TerrainScale', 'TerrainMap', 'Layers', 'DecoLayers', 'DecoLayerOffset',
                'Inverted', 'TerrainSectorSize', 'bKCollisionHalfRes', 'DrawScale', 'DrawScale3D')


def sized(n):
    """n as the packages write a count."""
    k = bytearray([n & 63 | (64 if n >> 6 else 0)]); n >>= 6
    while n: k.append(n & 127 | (128 if n >> 7 else 0)); n >>= 7
    return bytes(k)


def json_safe(v):
    if isinstance(v, float): return v if v == v and abs(v) != float('inf') else str(v)
    if isinstance(v, dict): return {k: json_safe(x) for k, x in v.items()}
    if isinstance(v, list): return [json_safe(x) for x in v]
    return v


def strings(v):
    if isinstance(v, str): yield v
    elif isinstance(v, dict):
        for x in v.values(): yield from strings(x)
    elif isinstance(v, list):
        for x in v: yield from strings(x)


class Export:
    def __init__(s, disc, name, values=None):
        s.map = m = lindisc.Map(disc, name)
        s.vals = v = values or Values(disc)
        v.packs, v.known, v.spell = m.packs, {}, {}
        s.disc, s.name, s.main = disc, name, m.main
        v.learn([name])
        # names are spelt as the first package to use them spells them
        files = [(lindisc.stem(f), f) for f, _, _ in m.files]
        for script in (True, False):
            for f, whole in files:
                if whole.lower().endswith('.u') != script: continue
                q = m.packs.get(f) or (disc.arc.package(f) if f in disc.arc.files else None)
                if q: v.learn([whole.replace('/', '\\').split('\\')[-1].rsplit('.', 1)[0]]); v.learn(q.names)
        s.bytes = {(f, i): b for f, i, b, _ in m.objects}
        s.index = {}
        s.objects = {}                                 # path -> (class, values, end of the tags, package, export)
        for f, i, b, _ in m.objects: s.load(m.packs[f], i)
        s.follow(); s.matrices()

    def data(s, q, i):
        if (q.name, i) in s.bytes: return s.bytes[q.name, i]
        e = q.exps[i - 1]
        return q.data[e['off']:e['off'] + e['size']] if q.data is not None and e['size'] else None

    def load(s, q, i):
        path = s.vals.path(q, i); c = q.cls(i)
        if path in s.objects: return
        b = s.data(q, i)
        if b is None: return
        if c in NATIVE: s.objects[path] = (c, None, 0, q, i); return
        v, end = s.vals.object_values(q, i, b); s.start(path, c, v)
        s.objects[path] = (c, v, end, q, i)

    def start(s, path, c, v):
        """What the game's script sets when a match starts: the team colours
        (the map saves only the team), and no owner for control points."""
        team = ('Red', 'Blue')[v['Team']] if v.get('Team') in (0, 1) else None
        skins = v['Skins'] = list(v['Skins']) if v.get('Skins') else v.get('Skins')      # (not the class's list)
        if skins is None: del v['Skins']
        if skins and s.vals.is_a(c, 'xDOMMonitor'):
            skins[2] = v['ActiveTeamShader']
            if len(skins) > 3 and c[-1] in 'AB': skins[3] = 'XGameTextures.superpickups.GreyScreen%sS' % c[-1]
        elif skins and team and v.get(team + 'TeamShader') and len(skins) > 2: skins[2] = v[team + 'TeamShader']
        elif skins and team and c == 'xTeamBanner': skins[0] = 'XGameShaders.%sBannerShader' % team
        elif skins and team and c == 'xBombDelivery':
            skins[1] = 'XGameTextures.superpickups.BombGateS%sS' % team
            v['LightHue'] = 170 * v['Team']
        p = path.lower()
        if p.startswith('xgameshaders.domshaders.'):
            p = p.rsplit('.', 1)[1]
            if p in ('domacombiner', 'dombcombiner'): v['Material1'] = 'UCGeneric.SolidColours.White'
            if p in ('pulseashader', 'pulsebshader'): v['Specular'] = 'XGameShaders.DomShaders.greygrid'

    def follow(s):
        """Load the materials and meshes that what is loaded refers to."""
        done = set()
        while True:
            todo = [p for p in s.objects if p not in done]
            if not todo: return
            for p in todo:
                done.add(p); c, v, _, q, i = s.objects[p]
                if v is None:
                    for r in s.refs_of(c, q, i): s.want(s.vals.path(q, r))
                else:
                    for t in strings(v): s.want(t)

    def refs_of(s, c, q, i):
        if c == 'StaticMesh': return s.mesh(q, i)['refs']
        if c == 'Model' and q is s.main and (q.name, i) in s.bytes: return [x[0] for x in s.model(i)['surfs']]
        return []

    def want(s, path):
        at = s.vals.known.get(path) or s.find(path) if path else None
        if at is None or path in s.objects: return
        c = at[0].cls(at[1])
        if c == 'StaticMesh' or s.vals.is_a(c, 'Material') or c == 'Palette': s.load(*at)

    def find(s, path):
        """An object of the disc's shared packages by its path."""
        f = path.split('.')[0].lower()
        if '.' not in path or path.startswith(s.name + '.') or f not in s.disc.arc.files: return None
        q = s.disc.arc.package(f)
        if f not in s.index: s.index[f] = {s.vals.path(q, i).lower(): i for i in range(1, len(q.exps) + 1)}
        i = s.index[f].get(path.lower())
        return (q, i) if i else None

    def matrices(s):
        """The texture matrix the game works out for each scaler."""
        for path, (c, v, *_) in s.objects.items():
            if c != 'TexScaler': continue
            t = s.objects.get(s.base_texture(path) or '', (0, {}))[1] or {}
            if not v['UScale'] or not v['VScale']: continue
            m = [[1 / v['UScale'], 0, 0, 0], [0, 1 / v['VScale'], 0, 0],
                 [v['UOffset'] / (t.get('USize') or 1), v['VOffset'] / (t.get('VSize') or 1), 1, 0], [0, 0, 0, 1]]
            v['M'] = {p + 'Plane': dict(zip('XYZW', map(float, r))) for p, r in zip('XYZW', m)}

    # -- level --------------------------------------------------------------
    def model(s, i):
        d = s.bytes[s.main.name, i]; r = R(d, 42)
        def vectors():
            n = r.ci(); a = np.frombuffer(d, '<f4', 3 * n, r.o).reshape(-1, 3); r.o += 12 * n; return a
        vecs, points = vectors(), vectors(); nodes, surfs = [], []
        for _ in range(r.ci()):
            flags = d[r.o + 24]; r.o += 25; k = [r.ci() for _ in range(7)]
            nodes.append((k[0], k[1], flags, d[r.o + 16], d[r.o + 17], d[r.o + 18])); r.o += 39
        for _ in range(r.ci()):
            mat = r.ci(); flags = r.u32(); k = [r.ci() for _ in range(6)]
            scale = struct.unpack_from('<f', d, r.o + 16)[0]; r.o += 20
            surfs.append((mat, flags, k, scale))
        verts = []
        for _ in range(r.ci()): verts.append(r.ci()); r.ci()
        r.i32()
        return dict(vecs=vecs, points=points, nodes=nodes, surfs=surfs, verts=verts, zones=r.i32())

    def base_texture(s, path, depth=0):
        o = s.objects.get(path)
        if o is None or depth > 8 or o[1] is None: return None
        if o[0] in ('Texture', 'Cubemap'): return path
        for k in LINKS:
            t = o[1].get(k)
            t = s.base_texture(t, depth + 1) if isinstance(t, str) else None
            if t: return t
        return None

    def bsp(s, i):
        m = s.model(i); P, V = m['points'], m['vecs']; surfs, polys = [], []; path = lambda x: s.vals.path(s.main, x)
        for mat, flags, k, scale in m['surfs']:
            name = path(mat)
            rec = dict(material=name, poly_flags=flags, base=P[k[0]].tolist(), normal=V[k[1]].tolist(),
                       texture_u=V[k[2]].tolist(), texture_v=V[k[3]].tolist(), brush_poly=k[4], actor=path(k[5]),
                       lightmap_scale=scale)
            t = s.base_texture(name)
            if t:
                q = s.objects[t][1]; rec.update(texture=t, usize=q.get('USize'), vsize=q.get('VSize'))
            surfs.append(rec)
        for n, (pool, surf, flags, z0, z1, count) in enumerate(m['nodes']):
            idx = m['verts'][pool:pool + count]
            if count < 3 or not all(0 <= x < len(P) for x in idx) or not 0 <= surf < len(surfs): continue
            a = P[idx]; q = surfs[surf]; base = np.array(q['base'])
            uv = np.stack([(a - base) @ np.array(q['texture_u']), (a - base) @ np.array(q['texture_v'])], 1)
            polys.append(dict(node=n, surf=surf, flags=flags, zone=[z0, z1], points=a.tolist(), uv_texels=uv.tolist()))
        return dict(model=path(i), surfs=surfs, polys=polys, num_zones=m['zones'])

    def write_bsp(s, fn, b):
        groups = {}
        for q in b['polys']: groups.setdefault(b['surfs'][q['surf']]['material'] or 'none', []).append(q)
        V, T, F = [], [], []
        for mat, polys in groups.items():
            F.append('usemtl %s\n' % mat)
            for q in polys:
                r = b['surfs'][q['surf']]; w, h = r.get('usize') or 1, r.get('vsize') or 1; a = len(V) + 1
                V += ['v %.3f %.3f %.3f\n' % tuple(x) for x in q['points']]
                T += ['vt %.6f %.6f\n' % (x / w, 1.0 - y / h) for x, y in q['uv_texels']]
                F += ['f {0}/{0} {1}/{1} {2}/{2}\n'.format(a, a + k, a + k + 1) for k in range(1, len(q['points']) - 1)]
        with open(fn, 'w', newline='\n') as f: f.writelines(['# %s: BSP polygons\n' % b['model']] + V + T + F)

    # -- meshes -------------------------------------------------------------
    def mesh(s, q, i):
        d = s.data(q, i); r = R(d, 0); refs = []; mats = []; saved = s.map.d; s.map.d = d
        try:
            while True:
                a = r.o; n, _ = ci(d, a)
                if not s.map.one_tag(q, r, [], MESH_TAGS): break
                if q.names[n] == 'Materials':
                    c = R(d, a); c.ci(); info = d[c.o]; c.o += 1; c.o += {5: 1, 6: 2, 7: 4}.get(info >> 4 & 7, 0)
                    for _ in range(c.ci()):
                        c.ci(); mats.append(s.vals.path(q, c.ci()))      # EnableCollision first
        finally: s.map.d = saved
        box = struct.unpack_from('<6f', d, r.o); r.o += 41
        secs = []
        for _ in range(r.ci()):
            strip, first, lo, hi, tris, prims = struct.unpack_from('<I5H', d, r.o); r.o += 14
            secs.append(dict(strip=bool(strip), first=first, vmin=lo, vmax=hi, triangles=tris, primitives=prims))
        r.o += 49
        def stream(kind, width, tail):
            n = r.ci(); a = np.frombuffer(d, kind, n * width, r.o).reshape(n, width) if n else None
            r.o += n * width * np.dtype(kind).itemsize + tail; return a
        v = stream('<f4', 6, 4); col = stream(np.uint8, 4, 4)
        col = None                                               # the game drops these
        stream(np.uint8, 4, 4)
        uvs = [stream('<f4', 2, 8) for _ in range(r.ci())]; idx = stream('<u2', 1, 4)
        return dict(refs=refs, materials=mats, bbox=list(box), sections=secs, verts=v, colors=col, uvs=uvs,
                    index=idx[:, 0] if idx is not None else np.zeros(0, '<u2'))

    def triangles(s, sec, idx):
        f, n = sec['first'], sec['primitives']
        if not sec['strip']: return idx[f:f + 3 * n][:len(idx[f:f + 3 * n]) // 3 * 3].reshape(-1, 3).tolist()
        out = []
        for k in range(n):
            t = idx[f + k:f + k + 3].tolist()
            if len(t) < 3: break
            a, b, c = t
            if a != b and b != c and a != c: out.append((a, b, c) if k % 2 == 0 else (b, a, c))
        return out

    def write_meshes(s, out):
        folder = os.path.join(out, 'staticmeshes'); os.makedirs(os.path.join(folder, 'instances'), exist_ok=True); index = []
        for path, (c, _, _, q, i) in s.objects.items():
            if c != 'StaticMesh': continue
            m = s.mesh(q, i); v = m['verts']; rec = dict(path=path, materials=m['materials'], use_vertex_color=False)
            index.append(rec)
            if v is None: rec['error'] = 'no vertices'; continue
            uvs = [u for u in m['uvs'] if u is not None and len(u) == len(v)]; col = m['colors']
            if col is not None and len(col) != len(v): col = None
            rec.update(bbox=m['bbox'], vertices=len(v), uv_streams=len(m['uvs']), vertex_colors=col is not None,
                       sections=m['sections'], obj='staticmeshes/%s.obj' % path)
            L = ['# %s  (Unreal units; Z up)\n' % path]
            if col is None: L += ['v %.4f %.4f %.4f\n' % tuple(p) for p in v[:, :3].tolist()]
            else: L += ['v %.4f %.4f %.4f %.4f %.4f %.4f\n' % (*p, b[2] / 255, b[1] / 255, b[0] / 255)
                        for p, b in zip(v[:, :3].tolist(), col.tolist())]
            if uvs: L += ['vt %.6f %.6f\n' % (a, 1.0 - b) for a, b in uvs[0].tolist()]
            L += ['vn %.4f %.4f %.4f\n' % tuple(p) for p in v[:, 3:].tolist()]
            face = 'f {0}/{0}/{0} {2}/{2}/{2} {1}/{1}/{1}\n' if uvs else 'f {0}//{0} {2}//{2} {1}//{1}\n'
            for k, sec in enumerate(m['sections']):
                mat = m['materials'][k] if k < len(m['materials']) and m['materials'][k] else 'section%d' % k
                L.append('g section%d\nusemtl %s\n' % (k, mat))
                L += [face.format(a + 1, b + 1, c + 1) for a, b, c in s.triangles(sec, m['index'])]
            with open(os.path.join(out, rec['obj']), 'w', newline='\n') as f: f.writelines(L)
            if len(uvs) > 1: np.save(os.path.join(folder, path + '.uv.npy'), np.stack(uvs))
        s.write_json(out, 'staticmeshes.json', index)
        rows = []
        for path, (c, v, _, q, i) in s.objects.items():
            if c != 'StaticMeshActor': continue
            name = v.get('StaticMeshInstance'); rec = dict(actor=path, mesh=v.get('StaticMesh'), instance=name); rows.append(rec)
            at = s.vals.known.get(name) if name else None; b = s.bytes.get((at[0].name, at[1])) if at else None
            n, o = ci(b, 1) if b else (0, 0)
            if not n: continue
            a = np.frombuffer(b, np.uint8, 4 * n, o).reshape(n, 4)[:, [2, 1, 0, 3]] if s.bgr else \
                np.frombuffer(b, np.uint8, 4 * n, o).reshape(n, 4)
            rec.update(vertices=n, colors='staticmeshes/instances/%s.npy' % path, mean_rgb=round(float(a[:, :3].mean()), 1),
                       all_black=bool(a[:, :3].max() == 0))
            np.save(os.path.join(out, rec['colors']), a)
        s.write_json(out, 'staticmesh_instances.json', rows)

    bgr = False                    # saved colours are red first

    # -- textures -----------------------------------------------------------
    def mips(s, path):
        """[(width, height, pixels or None, end offset)] of a texture."""
        c, v, end, q, i = s.objects[path]; d = s.data(q, i); r = R(d, end); out = []; f = FORMATS.get(v['Format'], 6)
        whole = (q.name, i) not in s.bytes
        for _ in range(r.ci()):
            stop = r.i32(); px_ = None
            if whole: n = r.ci(); px_ = d[r.o:r.o + n]; r.o += n
            w, h = r.i32(), r.i32(); r.o += 2; out.append((w, h, px_, stop))
        return f, out

    def map_mips(s, path, f, mips):
        """(first size, [pixels]) of a texture only the map has, or None: its
        sizes from the first the file holds (the ones too big for the console
        are empty), one after another later in the recording. Copies of the
        shared packages' pictures there are passed over; pictures alike in
        size were read in the order the level's polygons use them."""
        c, v, end, q, i = s.objects[path]; at = q.exps[i - 1]['off'] + end; first = 0
        while first < len(mips) and mips[first][3] - at < 20: at = mips[first][3]; first += 1
        sizes = [px.mip_bytes(f, w, h) for w, h, _, _ in mips]
        if first > len(sizes) - 3: return None
        d = s.map.d; key = f, first, sizes[0]
        if key not in s.chains:
            heads = [sized(n) for n in sizes[first:]]; found = s.chains[key] = []; x = d.find(heads[0], s.map.end)
            big = 4 * sizes[first]; before = len(sized(big)) + big
            while x >= 0:
                o = x; got = []
                for h, n in zip(heads, sizes[first:]):
                    if d[o:o + len(h)] != h: break
                    got.append(d[o + len(h):o + len(h) + n]); o += len(h) + n
                else:
                    if d[x - before:x - big] != sized(big) and got not in found and s.disc.arc.d.find(got[0]) < 0: found.append(got)
                x = d.find(heads[0], x + 1)
        return (first, s.chains[key].pop(0)) if s.chains[key] else None

    def used_order(s):
        """{texture: when the level's polygons first use it}"""
        out = {}
        for path, (c, v, _, q, i) in s.objects.items():
            if c != 'Model' or q is not s.map.main or (q.name, i) not in s.bytes: continue
            m = s.model(i)
            for n in m['nodes']:
                t = s.base_texture(s.vals.path(q, m['surfs'][n[1]][0])) if 0 <= n[1] < len(m['surfs']) else None
                if t: out.setdefault(t, len(out))
        return out

    def write_textures(s, out, largest=0):
        folder = os.path.join(out, 'textures'); os.makedirs(folder, exist_ok=True); recs = []; made = {}
        order = s.used_order(); s.chains = {}
        for path in sorted(s.objects, key=lambda p: order.get(p, len(order))):
            c, v, end, q, i = s.objects[path]
            if c not in ('Texture', 'Cubemap'): continue
            f, mips = s.mips(path) if end < len(s.data(q, i)) else (FORMATS.get(v['Format'], 6), [])
            rec = dict(path=path, cls=c, format=SHORT.get(f), usize=v.get('USize'), vsize=v.get('VSize'), source=None,
                       mips=[dict(w=w, h=h) for w, h, _, _ in mips]); recs.append(rec)
            data = [m for m in mips if m[2]]
            if not data and mips and f in (3, 5, 7, 8):
                got = s.map_mips(path, f, mips)
                if got: data = [(w, h, b, 0) for (w, h, _, _), b in zip(mips[got[0]:], got[1])]
            while largest and len(data) > 1 and max(data[0][:2]) > largest: data.pop(0)
            if not data or f not in (0, 3, 5, 7, 8, 9, 10) or len(data[0][2]) < px.mip_bytes(f, *data[0][:2]): continue
            w, h, b, _ = data[0]; pal = None
            if f == 0:
                pal = s.palette(v.get('Palette'))
                if pal is None: continue
            im = {0: lambda: px.p8(b, w, h, False, pal), 3: lambda: px.dxt(b, w, h, 1), 7: lambda: px.dxt(b, w, h, 3),
                  8: lambda: px.dxt(b, w, h, 5), 5: lambda: px.bgra8(b, w, h, False), 9: lambda: px.l8(b, w, h, False),
                  10: lambda: px.g16(b, w, h, False)}[f]()
            made[path] = im
            if c == 'Cubemap': continue
            rec.update(source='disc', w=w, h=h, png='textures/%s.png' % path); px.png(os.path.join(out, rec['png']), im)
            if f in (3, 7, 8):
                rec.update(dds='textures/%s.dds' % path, dds_mips=len(data))
                px.dds(os.path.join(out, rec['dds']), w, h, {3: b'DXT1', 7: b'DXT3', 8: b'DXT5'}[f],
                       b''.join(m[2] for m in data), len(data))
        for rec in recs:
            if rec['cls'] != 'Cubemap': continue
            faces = [made.get(x) for x in s.objects[rec['path']][1].get('Faces') or []]
            if len(faces) != 6 or any(x is None for x in faces): continue
            h, w = faces[0].shape[:2]; rec.update(source='disc', w=w, h=h, faces=[])
            for tag, im in zip(FACES, faces):
                fn = 'textures/%s_%s.png' % (rec['path'], tag); px.png(os.path.join(out, fn), im); rec['faces'].append(fn)
        s.write_json(out, 'textures.json', recs)

    def palette(s, path):
        o = s.objects.get(path)
        if not o: return None
        d = s.data(o[3], o[4]); n, a = ci(d, o[2]); c = np.zeros((256, 4), np.uint8)
        x = np.frombuffer(d, np.uint8, 4 * min(n, 256), a).reshape(-1, 4); c[:len(x)] = x[:, [0, 1, 2, 3]]
        return c

    # -- terrain ------------------------------------------------------------
    def blocks(s, w, h):
        """The w x h RGBA pictures only this map has, in the order read."""
        d = s.map.d; n = 4 * w * h; head = sized(n); x = d.find(head, s.map.end); out = []; seen = set()
        while x >= 0:
            b = d[x + len(head):x + len(head) + n]
            if len(b) == n and b not in seen and s.disc.arc.d.find(b) < 0:
                a = np.frombuffer(b, np.uint8).reshape(h, w, 4)
                # (grey with an alpha: other data can start like one)
                if (a[..., 0] == a[..., 1]).mean() > 0.97 and (a[..., 1] == a[..., 2]).mean() > 0.97: out.append((x, a))
                seen.add(b)
            x = d.find(head, x + 1)
        return out

    def write_terrain(s, folder, out):
        rows = []; taken = set()
        for path, (c, v, end, q, i) in s.objects.items():
            if c != 'TerrainInfo': continue
            tr = {k: v[k] for k in TERRAIN_KEYS if k in v}; tr['name'] = path; rows.append(tr)
            hm = s.objects.get(v['TerrainMap'])
            if not hm: continue
            w, h = hm[1]['USize'], hm[1]['VSize']; d = s.data(q, i); r = R(d, end)
            for _ in range(r.ci()): r.ci()
            n = r.ci(); fn = 'terrain%d.obj' % (len(rows) - 1)
            if n < w * h: continue
            a = np.frombuffer(d, '<f4', 3 * w * h, r.o).reshape(-1, 3); tr['obj'] = fn
            with open(os.path.join(folder, fn), 'w', newline='\n') as f:
                f.write('# %s: %dx%d %s\n' % (path, w, h, v['TerrainMap']))
                f.writelines('v %.3f %.3f %.3f\n' % tuple(p) for p in a.tolist())
            s.weights(tr, out, taken)
        s.write_json(folder, 'terrain.json', rows)

    def weights(s, tr, out, taken):
        """How much of each layer shows at each point: its alpha map times
        what the layers over it leave. (The game makes these as it starts.)
        The alpha maps come in layer order, but for the first layer's, which
        comes before them or, after the height map, last."""
        layers = [l for l in tr['Layers'] if l.get('AlphaMap') in s.objects and l.get('Texture')]
        if not layers: return
        used = [s.objects[l['AlphaMap']][1] for l in layers]; size = used[0]['USize'], used[0]['VSize']
        all_ = [b for b in s.blocks(*size) if b[0] not in taken]
        got = all_[:len(layers)]
        n = 2 * size[0] * size[1]; head = sized(n); base = 0
        if len(got) > 1:
            x = got[-1][0] - n - len(head)                # the height map, right before the last one
            if s.map.d[x:x + len(head)] == head and x == got[-2][0] + 2 * n + len(sized(2 * n)): base = len(got) - 1
        taken.update(b[0] for b in got); got = got[:base] + got[base + 1:]
        if len(got) < len(layers) - 1: print('%s: %d of %d layer maps found' % (tr['name'], len(got), len(layers) - 1))
        left = np.ones(size[::-1], np.float64)
        for k in range(len(layers) - 1, -1, -1):
            a = got[k - 1][1][..., 3] / 255 if 0 < k <= len(got) else np.ones_like(left)
            if k > len(got): continue
            w = np.clip(a * left * 255 + 0.5, 0, 255).astype(np.uint8); left = left * (1 - a)
            name = '%s.%s.Weight%d' % (s.vals.named(s.name), tr['name'].split('.')[-1], k)
            layers[k]['LayerWeightMap'] = name
            px.png(os.path.join(out, 'textures', name + '.png'), np.repeat(w[..., None], 4, 2))

    # -- all ------------------------------------------------------------------
    def write_json(s, folder, name, v):
        with open(os.path.join(folder, name), 'w', encoding='utf-8') as f: json.dump(json_safe(v), f, indent=1)

    def write(s, out, largest=0):
        name = s.vals.named(s.name); folder = os.path.join(out, 'level', name); os.makedirs(folder, exist_ok=True)
        with open(os.path.join(out, 'properties.jsonl'), 'w', encoding='utf-8', newline='\n') as f:
            for path, (c, v, _, _, _) in s.objects.items():
                if v is not None:
                    f.write(json.dumps(dict(name=path, **{'class': c}, props=json_safe(v)), ensure_ascii=False) + '\n')
        s.write_textures(out, largest)
        s.write_json(out, 'materials.json', [dict(name=p, cls=o[0], base_texture=s.base_texture(p), props=o[1])
                     for p, o in s.objects.items() if o[1] is not None and o[0] not in ('Texture', 'Cubemap', 'Palette')
                     and s.vals.is_a(o[0], 'Material')])
        s.write_meshes(out)
        s.write_json(folder, 'actors.json', [dict(name=p, cls=o[0], **{k: o[1][k] for k in ACTOR_KEYS if k in o[1]})
                     for p, o in s.objects.items() if o[1] is not None and 'Location' in o[1] and s.vals.is_a(o[0], 'Actor')])
        model = next(i for f, i, _, _ in s.map.objects if f == s.main.name and s.main.cls(i) == 'Model')
        b = s.bsp(model); s.write_json(folder, 'bsp.json', b); s.write_bsp(os.path.join(folder, 'bsp.obj'), b)
        s.write_terrain(folder, out)


if __name__ == '__main__':
    import time
    t = time.time(); d = lindisc.Disc(sys.argv[1]); e = Export(d, sys.argv[2]); e.write(sys.argv[3])
    print('%s: %d objects, %d lost, %.0f s' % (sys.argv[2], len(e.objects), len(e.map.lost), time.time() - t))
    if e.vals.odd: print('unread values', e.vals.odd[:6])

"""A UC1 map's level geometry as world-space triangles grouped by texture,
from the UC1 recomp's dump (dump\\maps\\<map>\\out):

  level\\<map>\\bsp.obj     the BSP polygons, one usemtl a material
  level\\<map>\\actors.json  every actor; StaticMeshActors place the meshes
  staticmeshes.json, staticmeshes\\*.obj   the meshes, g/usemtl sectionN
  materials.json            each material's base_texture
  textures.json, textures\\*.dds

  python uc1level.py <dump out dir> <map>     prints the groups

Transforms follow UE2: local -> minus PrePivot -> scale (DrawScale *
DrawScale3D) -> FRotationMatrix(Rotation) -> plus Location.
"""
import io
import json
import math
import os
import sys

import uc2mesh


def rotation(r):
    k = math.pi / 32768
    p, y, ro = r.get('Pitch', 0) * k, r.get('Yaw', 0) * k, r.get('Roll', 0) * k
    sp, cp, sy, cy, sr, cr = (math.sin(p), math.cos(p), math.sin(y), math.cos(y),
                              math.sin(ro), math.cos(ro))
    return ((cp * cy, cp * sy, sp),
            (sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, -sr * cp),
            (-(cr * sp * cy + sr * sy), cy * sr - cr * sp * sy, cr * cp))


def vec(d, default=0.0):
    return tuple(d.get(c, default) for c in 'XYZ') if d else (default,) * 3


class Level:
    def __init__(self, out, m):
        self.out, self.m = out, m
        self.mats = {x['name']: x for x in json.load(open(os.path.join(out, 'materials.json')))}
        self.texs = {x['path']: x for x in json.load(open(os.path.join(out, 'textures.json')))}
        self.meshes = {x['path']: x for x in json.load(open(os.path.join(out, 'staticmeshes.json')))}
        self.groups = {}           # texture path -> (verts, tris)
        # 0: no subdivision. Finer light costs triangles, and past about
        # 45,000 the game's command ring fills (1 s stalls, no HUD).
        self.edge = float(os.environ.get('UC1_EDGE', '0')) or float('inf')
        self.missing = {}

    def texture(self, mat):
        """The texture a material draws with: itself, or its base_texture."""
        seen = set()
        while mat and mat not in seen:
            seen.add(mat)
            if mat in self.texs and (self.texs[mat].get('dds') or self.texs[mat].get('png')):
                return mat
            m = self.mats.get(mat)
            if not m:
                return None
            pr = m['props']
            # WetTexture (procedural liquid): its source picture
            mat = m.get('base_texture') or pr.get('Material') or pr.get('SourceTexture')
        return None

    def add(self, mat, tris):
        """tris: [((pos, uv, normal) * 3)] in world space."""
        tex = self.texture(mat)
        if not tex:
            self.missing[mat] = self.missing.get(mat, 0) + len(tris)
            return
        if tex in os.environ.get('UC1_SKIP', '').split(','):
            return
        verts, out = self.groups.setdefault(tex, ([], []))
        # UC1 data turns its fronts counter-clockwise; UC2 (D3D) culls those
        # and keeps clockwise ones. Unflipped, the game showed only back
        # faces: cave and room walls gone from inside, sky through them.
        if os.environ.get('UC1_FLIP', '1') == '1':
            tris = [(t[0], t[2], t[1]) for t in tris]
        for t in tris:
            out.append(tuple(range(len(verts), len(verts) + 3)))
            verts.extend(t)

    def obj_groups(self, path, index=False):
        """{group: [(pos, uv, normal) * 3]} of an OBJ, V as the game reads it;
        with index, each corner also carries its OBJ vertex number (from 0)."""
        vs, vts, vns, groups, cur = [], [], [], {}, None
        for line in open(path):
            k = line.split()
            if not k:
                continue
            if k[0] == 'v':
                vs.append(tuple(map(float, k[1:4])))
            elif k[0] == 'vt':
                vts.append((float(k[1]), 1.0 - float(k[2])))
            elif k[0] == 'vn':
                vns.append(tuple(map(float, k[1:4])))
            elif k[0] == 'usemtl':
                cur = groups.setdefault(k[1], [])
            elif k[0] == 'f':
                face = []
                for c in k[1:]:
                    p = (c.split('/') + ['', ''])[:3]
                    face.append((vs[int(p[0]) - 1],
                                 vts[int(p[1]) - 1] if p[1] else (0.0, 0.0),
                                 vns[int(p[2]) - 1] if p[2] else None)
                                + ((int(p[0]) - 1,) if index else ()))
                for i in range(1, len(face) - 1):
                    cur.append(fix_normals((face[0], face[i], face[i + 1])))
        return groups

    def terrain(self):
        """Terrain meshes (the dump's terrain{k}.obj, world space) with
        their first layer's texture. UE2 maps a layer by world X/Y, one
        repeat per UScale x the texture's size in units."""
        path = os.path.join(self.out, 'level', self.m, 'terrain.json')
        if not os.path.exists(path):
            return
        for tr in json.load(open(path)):
            if not tr.get('obj'):
                print('terrain %s: no mesh in the dump' % tr.get('name'))
                continue
            layer = next((l for l in tr['Layers'] if l.get('Texture')), None)
            tex = self.texture(layer['Texture']) if layer else None
            if not tex:
                continue
            us = (layer.get('UScale') or 1.0) * self.texs[tex]['usize']
            vs = (layer.get('VScale') or 1.0) * self.texs[tex]['vsize']
            vs_, tris = [], []
            for line in open(os.path.join(self.out, 'level', self.m, tr['obj'])):
                if line.startswith('v '):
                    vs_.append(tuple(map(float, line.split()[1:4])))
            # a w x w grid, row by row; every step-th point (UC1_TERRAIN_STEP,
            # default 1: the whole grid)
            w = int(round(len(vs_) ** 0.5))
            step = int(os.environ.get('UC1_TERRAIN_STEP', '1'))
            at = lambda x, y: vs_[min(y, w - 1) * w + min(x, w - 1)]
            # which way (a, b, c) of the grid's quads turns from above
            nz = sum((at(x + 1, y)[0] - at(x, y)[0]) * (at(x, y + 1)[1] - at(x, y)[1])
                     - (at(x + 1, y)[1] - at(x, y)[1]) * (at(x, y + 1)[0] - at(x, y)[0])
                     for y in range(0, w - 1, 8) for x in range(0, w - 1, 8))
            up = nz > 0
            if os.environ.get('UC1_TERRAIN_FLIP') in ('0', '1'):
                up = os.environ['UC1_TERRAIN_FLIP'] == '1'
            for y in range(0, w - 1, step):
                for x in range(0, w - 1, step):
                    a, b = at(x, y), at(x + step, y)
                    c, d = at(x, y + step), at(x + step, y + step)
                    # counter-clockwise from above, like the rest of the UC1
                    # data (add() turns it round for UC2). The grid decides,
                    # in case a dump runs its rows the other way.
                    faces = ((a, b, c), (b, d, c)) if up else ((a, c, b), (b, c, d))
                    for face in faces:
                        t = tuple((q, (q[0] / us, q[1] / vs), None) for q in face)
                        tris.append(fix_normals(t))
            self.add(layer['Texture'], tris)

    def fluids(self, cache):
        """UC1 FluidSurfaceInfos (water sheets) as flat grids, drawn but not
        solid (their corners carry the passable flag, like the banners).
        A hexagonal grid of FluidXSize x FluidYSize points, FluidGridSpacing
        apart (rows sqrt(3)/2 of that), centred on the actor. UC2 static
        meshes draw opaque, so the texture is the shader's environment map
        (a cubemap's side face) mixed half and half with its Opacity
        texture's colour: UC1 draws the reflection at that opacity."""
        from PIL import Image
        props = {}
        fn = os.path.join(self.out, 'properties.jsonl')
        for line in open(fn):
            if '"FluidSurfaceInfo"' in line:
                d = json.loads(line)
                props[d['name']] = d['props']
        acts = json.load(open(os.path.join(self.out, 'level', self.m, 'actors.json')))
        for a in acts:
            if a['cls'] != 'FluidSurfaceInfo' or a.get('bHidden') or a['name'] not in props:
                continue
            pr = props[a['name']]
            skin = (a.get('Skins') or [None])[0]
            pr_ = pr
            sp = pr_.get('FluidGridSpacing') or 24.0
            hexa = pr_.get('FluidGridType', 'FGT_Hexagonal') == 'FGT_Hexagonal'
            w = ((pr_.get('FluidXSize') or 2) - 1) * sp
            h = ((pr_.get('FluidYSize') or 2) - 1) * sp * (math.sqrt(3) / 2 if hexa else 1.0)
            loc = vec(a.get('Location'))
            floor = self.floor_under(loc, w, h)
            tex = self.water_texture(skin, cache, floor)
            if not tex:
                self.missing[skin] = self.missing.get(skin, 0) + 1
                continue
            # one repeat per the floor texture's size in units (UC1 draws
            # the floor through the water); else the sheet's UTiles/VTiles
            if floor:
                us, vs_ = 1.0 / self.texs[floor]['usize'], 1.0 / self.texs[floor]['vsize']
            else:
                us = (pr.get('UTiles') or 1.0) / w
                vs_ = (pr.get('VTiles') or 1.0) / h
            # cells about 64 units, so the light bake has corners to work with
            nx, ny = max(1, int(round(w / 64))), max(1, int(round(h / 64)))
            pt = lambda i, j: ((loc[0] - w / 2 + w * i / nx, loc[1] - h / 2 + h * j / ny, loc[2]),
                               (i / nx * w * us, j / ny * h * vs_), (0.0, 0.0, 1.0), None, True)
            tris = []
            for j in range(ny):
                for i in range(nx):
                    a_, b_, c_, d_ = pt(i, j), pt(i + 1, j), pt(i, j + 1), pt(i + 1, j + 1)
                    # counter-clockwise from above, like the UC1 data
                    tris += [(a_, b_, c_), (b_, d_, c_)]
            self.add(tex, tris)
            print('water %s: %.0f x %.0f at %s, %s' % (a['name'], w, h,
                  ','.join('%.0f' % x for x in loc), tex))

    def floor_under(self, loc, w, h):
        """The texture with the most upward-facing area under a water sheet
        (within 300 units below it), or None."""
        area = {}
        for tex, (verts, tris) in self.groups.items():
            if tex.startswith('UC1Water.'):
                continue
            for t in tris:
                p = [verts[i][0] for i in t]
                cx, cy, cz = (sum(q[k] for q in p) / 3 for k in range(3))
                if abs(cx - loc[0]) > w / 2 or abs(cy - loc[1]) > h / 2 or not (loc[2] - 300 < cz < loc[2]):
                    continue
                ux, uy, uz = (p[1][k] - p[0][k] for k in range(3))
                vx, vy, vz = (p[2][k] - p[0][k] for k in range(3))
                nz = ux * vy - uy * vx
                area[tex] = area.get(tex, 0.0) + abs(nz) / 2
        best = max(area, key=area.get) if area else None
        return best if best and self.texs[best].get('png') and self.texs[best].get('usize') else None

    def water_texture(self, mat, cache, floor=None):
        """A texture entry for a water shader: its Diffuse environment map's
        cubemap side face mixed with its Opacity texture's colour; with a
        floor texture, half that colour over the floor, as UC1 blends the
        shader at half opacity over what lies under it."""
        m = self.mats.get(mat)
        if not m:
            return self.texture(mat)
        pr = m['props']
        env = self.mats.get(pr.get('Diffuse') or '', {})
        cube = env.get('props', {}).get('Material') or env.get('base_texture') or m.get('base_texture')
        ct = self.texs.get(cube or '')
        if not ct or not ct.get('faces'):
            return self.texture(mat)
        from PIL import Image
        face = Image.open(os.path.join(self.out, ct['faces'][0])).convert('RGB').resize((64, 64), Image.BILINEAR)
        op = self.texture(pr.get('Opacity'))
        if op and self.texs[op].get('png'):
            tint = Image.open(os.path.join(self.out, self.texs[op]['png'])).convert('RGB').resize((64, 64))
            face = Image.blend(face, tint, float(os.environ.get('UC1_WATER_TINT', '0.5')))
        name = 'UC1Water.' + mat
        if floor:
            fl = Image.open(os.path.join(self.out, self.texs[floor]['png'])).convert('RGB')
            fl = fl.resize((min(256, fl.size[0]), min(256, fl.size[1])), Image.LANCZOS)
            avg = face.resize((1, 1), Image.BOX).getpixel((0, 0))
            face = Image.blend(fl, Image.new('RGB', fl.size, avg), float(os.environ.get('UC1_WATER_MIX', '0.5')))
            name += '.' + floor
        os.makedirs(cache, exist_ok=True)
        png = os.path.join(os.path.abspath(cache), name + '.png')
        face.save(png)
        self.texs[name] = {'path': name, 'png': png, 'usize': face.size[0], 'vsize': face.size[1], 'format': 'RGB8'}
        return name

    def bsp(self):
        # The dump scales a surface's UVs by its texture's USize/VSize, or by
        # 1 when the material is not a texture (a TexPanner on a procedural
        # liquid): those are in texels, so scale them by the picture's size.
        surfs = json.load(open(os.path.join(self.out, 'level', self.m, 'bsp.json')))['surfs']
        sized = {s['material'] for s in surfs if s.get('usize')}
        # Zone portals and other invisible sheets (PF_Invisible 0x1,
        # PF_Portal 0x4000000) neither draw nor block in UC1; kept, they drew
        # as black panels and walled players and bots in. The obj groups by
        # material, so a material only such surfaces use is left out.
        hide = {}
        for s in surfs:
            inv = bool(s.get('poly_flags', 0) & 0x4000001)
            hide[s['material']] = hide.get(s['material'], True) and inv
        for mat, tris in self.obj_groups(os.path.join(
                self.out, 'level', self.m, 'bsp.obj')).items():
            if hide.get(mat):
                continue
            tex = self.texture(mat)
            if tex and mat not in sized:
                us, vs = self.texs[tex]['usize'], self.texs[tex]['vsize']
                tris = [tuple((v[0], (v[1][0] / us, v[1][1] / vs), v[2]) for v in t)
                        for t in tris]
            # BSP polygons are large: split them so vertex light has points
            # to land on
            out = []
            for t in tris:
                subdivide(t, self.edge, out)
            self.add(mat, out)

    def actors(self):
        acts = json.load(open(os.path.join(self.out, 'level', self.m, 'actors.json')))
        self.lights = [a for a in acts if a.get('LightType') not in (None, 'LT_None')
                       and a.get('Location')]
        # UC1's own light for each placed mesh: the StaticMeshInstance colour
        # stream it baked (with shadows), one RGBA per OBJ vertex
        baked = {}
        if os.environ.get('UC1_BAKED', '1') == '1':
            import numpy as np
            fn = os.path.join(self.out, 'staticmesh_instances.json')
            for r in (json.load(open(fn)) if os.path.exists(fn) else []):
                if r.get('colors') and not r.get('all_black'):
                    baked[r['actor']] = np.load(os.path.join(self.out, r['colors']))
        for a in acts:
            if a['cls'] != 'StaticMeshActor' or a.get('bHidden') or not a.get('StaticMesh'):
                continue
            sm = self.meshes.get(a['StaticMesh'])
            if not sm or not sm.get('obj'):
                self.missing[a['StaticMesh']] = self.missing.get(a['StaticMesh'], 0) + 1
                continue
            g = self.obj_groups(os.path.join(self.out, sm['obj']), index=True)
            cols = baked.get(a.get('name'))
            # banners and the like neither block nor collide in UC1: their
            # corners carry a fifth field, True, and collision leaves them out
            solid = a.get('bCollideActors', True) is not False and a.get('bBlockActors', True) is not False
            if cols is not None and len(cols) != sm.get('vertices'):
                cols = None
            rot = rotation(a.get('Rotation') or {})
            s = a.get('DrawScale', 1.0) or 1.0
            sc = tuple(s * x for x in vec(a.get('DrawScale3D'), 1.0))
            pp, loc = vec(a.get('PrePivot')), vec(a.get('Location'))
            mirror = sc[0] * sc[1] * sc[2] < 0
            skins = a.get('Skins') or []

            def xf(v):
                p = [(v[0][i] - pp[i]) * sc[i] for i in range(3)]
                w = tuple(loc[j] + sum(p[i] * rot[i][j] for i in range(3)) for j in range(3))
                n = [v[2][i] / (sc[i] or 1) for i in range(3)]
                wn = tuple(sum(n[i] * rot[i][j] for i in range(3)) for j in range(3))
                c = None if cols is None else tuple(x / 255.0 for x in cols[v[3]][:3])
                if c is None and solid:
                    return (w, v[1], wn)
                return (w, v[1], wn, c) + (() if solid else (True,))

            for gi, tris in g.items():
                i = int(gi.replace('section', ''))
                mat = (skins[i] if i < len(skins) and skins[i] else None) or \
                      (sm['materials'][i] if i < len(sm['materials']) else None)
                if not self.texture(mat):
                    # an environment map (chrome) has no picture of its own:
                    # draw it with the actor's other skin
                    mat = next((m for m in skins if self.texture(m)), mat)
                out = []
                for t in tris:
                    t = tuple(xf(v) for v in t)
                    out.append((t[0], t[2], t[1]) if mirror else t)
                self.add(mat, out)

    def chunks(self, max_tris=12000, max_verts=65000, cell=None):
        """[(texture, verts, tris)]: corners that are the same point,
        UV and normal are shared; each chunk under max_tris triangles and
        max_verts vertices. With cell, a texture's triangles are also cut
        by the cube of that size their middle is in."""
        out = []
        groups = []
        if cell and not hasattr(self, 'lo'):
            self.lo = [min(v[0][a] for vs, _ in self.groups.values() for v in vs)
                       for a in range(3)]
        for tex, (verts, tris) in sorted(self.groups.items()):
            if not cell:
                groups.append((tex, verts, tris))
                continue
            cut = {}
            for t in tris:
                k = tuple(int(((verts[t[0]][0][a] + verts[t[1]][0][a] + verts[t[2]][0][a])
                               / 3 - self.lo[a]) // cell) for a in range(3))
                cut.setdefault(k, []).append(t)
            for k in sorted(cut):
                groups.append((tex, verts, cut[k]))
        for tex, verts, tris in groups:
            cv, ct, index = [], [], {}
            for t in tris:
                if len(ct) >= max_tris or len(cv) + 3 > max_verts:
                    out.append((tex, cv, ct))
                    cv, ct, index = [], [], {}
                tri = []
                for i in t:
                    p, uv, n = verts[i][:3]
                    key = (tuple(round(x, 2) for x in p), tuple(round(x, 5) for x in uv),
                           tuple(round(x, 3) for x in n)) if DEDUPE else (len(cv),)
                    if key not in index:
                        index[key] = len(cv)
                        cv.append(verts[i])
                    tri.append(index[key])
                ct.append(tuple(tri))
            if ct:
                out.append((tex, cv, ct))
        return out

    def dds(self, tex, cache, opaque=False):
        """A DDS of the texture: the dump's, or (paletted textures, which
        the dump writes only as PNG) its PNG made DXT1 with mips in cache;
        opaque makes DXT1 of an alpha texture too."""
        t = self.texs[tex]
        if t.get('dds') and (t.get('format') == 'DXT1' or not opaque):
            return os.path.join(self.out, t['dds'])
        from PIL import Image
        os.makedirs(cache, exist_ok=True)
        path = os.path.join(cache, tex + '.dds')
        im = Image.open(os.path.join(self.out, t['png'])).convert('RGB')
        head, data, n = None, b'', 0
        while True:
            b = io.BytesIO()
            im.save(b, 'DDS', pixel_format='DXT1')
            d = b.getvalue()
            head = head or bytearray(d[:128])
            data += d[128:]
            n += 1
            if min(im.size) <= 4:
                break
            im = im.resize((im.size[0] // 2, im.size[1] // 2), Image.LANCZOS)
        head[28:32] = n.to_bytes(4, 'little')
        open(path, 'wb').write(bytes(head) + data)
        return path


# Shared corners draw wrongly in the game (cause not found yet), so each
# triangle keeps its own three vertices unless UC1_DEDUPE=1.
DEDUPE = os.environ.get('UC1_DEDUPE', '0') == '1'


def light_colour(hue, sat, bright):
    """UE2's FGetHSV: a light's colour from its hue, saturation (255 is
    white) and brightness."""
    b = bright * 1.4 / 255.0
    b = min(1.0, max(0.0, b * 0.70 / (0.01 + math.sqrt(b)))) if b > 0 else 0.0
    h = hue
    if h < 86:
        c = ((85 - h) / 85.0, h / 85.0, 0.0)
    elif h < 171:
        c = (0.0, (170 - h) / 85.0, (h - 85) / 85.0)
    else:
        c = ((h - 170) / 85.0, 0.0, (255 - h) / 84.0)
    return tuple((x + sat / 255.0 * (1 - x)) * b for x in c)


def _casters(lv):
    """Every drawn triangle of the level as an (n, 3, 3) array, for shadows."""
    import numpy as np
    if getattr(lv, '_casters', None) is None:
        tris = [[verts[i][0] for i in t] for verts, ts in lv.groups.values() for t in ts]
        lv._casters = np.array(tris, np.float32).reshape(-1, 3, 3)
    return lv._casters


def _lit(P, L, T):
    """Which points P (n, 3) see the light at L: no triangle of T (m, 3, 3)
    crosses the segment between (Moller-Trumbore, either face)."""
    import numpy as np
    seen = np.ones(len(P), bool)
    if not len(T) or not len(P):
        return seen
    e1, e2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    step = max(1, 4000000 // len(T))
    for k in range(0, len(P), step):
        O = P[k:k + step][:, None, :]                    # (b, 1, 3)
        D = L[None, None, :] - O                         # (b, 1, 3)
        h = np.cross(D, e2[None])                        # (b, m, 3)
        a = (e1[None] * h).sum(2)
        ok = np.abs(a) > 1e-6
        f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
        sv = O - T[None, :, 0]
        u = f * (sv * h).sum(2)
        q = np.cross(sv, e1[None])
        v = f * (D * q).sum(2)
        t = f * (e2[None] * q).sum(2)
        hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-3) & (t < 0.999)
        seen[k:k + step] = ~hit.any(1)
    return seen


def bake_light(lv, verts, scale=1.0):
    """Vertex light from the map's Light actors: falloff over UE2's world
    radius, 25 * (LightRadius + 1), times the facing, and shadows: a light
    hidden from a corner by any of the level's triangles adds nothing
    (UC1_SHADOWS=0 turns them off). Without them the lava's and the rooms'
    bright orange lights reached through the rock, and stone that UC1 draws
    dark grey drew salmon. Bytes B, G, R, A a vertex."""
    import numpy as np
    P = np.array([v[0] for v in verts], np.float32)
    N = np.array([v[2] for v in verts], np.float32)
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-6)
    # In UC1's baked units (the meshes' colour streams), fitted to them on
    # Gael and Molten (2026-12-24): falloff (1 - d/r) squared times the
    # facing beats the linear falloff, at about 1.5 x the light's colour,
    # over an ambient of about 0.03. The whole bake then takes the baked
    # meshes' scale (UC1_BAKED_SCALE), so BSP and meshes agree.
    bs = float(os.environ.get('UC1_BAKED_SCALE', '2.0'))
    gain = float(os.environ.get('UC1_LIGHT_FIT', '1.5'))
    power = float(os.environ.get('UC1_FALLOFF', '2'))
    acc = np.full((len(verts), 3), float(os.environ.get('UC1_AMBIENT', '0.03')), np.float32)
    # corners with UC1's baked light keep it (times UC1_BAKED_SCALE); the
    # rest (BSP, terrain) get the Light actors below
    has = np.array([len(v) > 3 and v[3] is not None for v in verts])
    shadows = os.environ.get('UC1_SHADOWS', '1') == '1'
    T = _casters(lv) if shadows else None
    for a in lv.lights:
        L = np.array(vec(a['Location']), np.float32)
        r = 25.0 * (a.get('LightRadius', 0) + 1)
        d = L - P
        dist = np.linalg.norm(d, axis=1)
        f = np.clip(1 - dist / r, 0, 1) ** power * np.clip((d * N).sum(1) / np.maximum(dist, 1e-3), 0, 1)
        if shadows:
            idx = np.nonzero((f > 0) & ~has)[0]
            if len(idx):
                # only triangles that reach into the light's sphere can cast
                near = (T.min(1) <= L + r).all(1) & (T.max(1) >= L - r).all(1)
                # each corner starts a little off its surface, so it does not
                # shadow itself
                f[idx[~_lit(P[idx] + N[idx] * 2.0, L, T[near])]] = 0
        acc += gain * f[:, None] * np.array(light_colour(a.get('LightHue', 0),
                                                   a.get('LightSaturation', 255),
                                                   a.get('LightBrightness', 64)), np.float32)
    acc *= bs
    if has.any():
        acc[has] = np.array([v[3] for v in verts if len(v) > 3 and v[3] is not None],
                            np.float32) * bs
    c = np.clip(acc * scale * 255, 0, 255).astype(np.uint8)
    out = np.full((len(verts), 4), 255, np.uint8)
    out[:, 0], out[:, 1], out[:, 2] = c[:, 2], c[:, 1], c[:, 0]
    return out.tobytes()


def subdivide(t, edge, out):
    """Halve a triangle's longest edge until none is longer than edge."""
    stack = [t]
    while stack:
        t = stack.pop()
        ls = [math.dist(t[i][0], t[(i + 1) % 3][0]) for i in range(3)]
        i = max(range(3), key=ls.__getitem__)
        if ls[i] <= edge:
            out.append(t)
            continue
        a, b, c = t[i], t[(i + 1) % 3], t[(i + 2) % 3]
        m = (tuple((a[0][k] + b[0][k]) / 2 for k in range(3)),
             tuple((a[1][k] + b[1][k]) / 2 for k in range(2)), a[2])
        stack.append((a, m, c))
        stack.append((m, b, c))


def fix_normals(t):
    """A face normal for corners the OBJ gave none."""
    if all(v[2] is not None for v in t):
        return t
    a, b, c = (v[0] for v in t)
    u = [b[i] - a[i] for i in range(3)]
    w = [c[i] - a[i] for i in range(3)]
    n = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
    return tuple((v[0], v[1], v[2] if v[2] is not None else n) + tuple(v[3:]) for v in t)


def load(out, m, cache=None):
    lv = Level(out, m)
    lv.bsp()
    if os.environ.get('UC1_TERRAIN', '1') == '1':
        lv.terrain()
    lv.actors()
    if os.environ.get('UC1_WATER', '1') == '1':
        lv.fluids(cache or '_uc1water')
    return lv


if __name__ == '__main__':
    lv = load(sys.argv[1], sys.argv[2])
    total = 0
    for tex, verts, tris in lv.chunks():
        lo, hi, c, e, r = uc2mesh.bounds(verts)
        total += len(tris)
        print('%-50s %6d tris  box %s..%s' % (tex, len(tris), [round(x) for x in lo],
                                               [round(x) for x in hi]))
    print('%d chunks, %d triangles; no texture for: %s' % (
        len(lv.chunks()), total, lv.missing))

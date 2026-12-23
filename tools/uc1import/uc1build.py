"""Build a UC1 map's level into a UC2 map as static meshes (first pass:
what it looks like; the host's collision stays).

  python uc1build.py <game dir> <host map .unr> <uc1 dump out dir> <uc1 map> <out mod dir>
        [--offset x,y,z]

The UC1 BSP and every StaticMeshActor are merged into one mesh a texture
(uc1level). Each goes in place of one of the host's single-section meshes;
every actor showing that mesh is moved to the first one's location with no
rotation or scale, so the mesh holds the level's own coordinates less that
location. The host's other meshes draw nothing (empty pushbuffers), its
BSP vertex streams (Model*_vs_*, 28 bytes a vertex) are zeroed, and one
host texture a chunk takes the UC1 texture. Sky meshes and the textures
they and the terrain use are left alone.
"""
import argparse
import json
import os
import shutil
import struct

import uc1level
import uc2mesh
import uc2props
import uc2tex
from uc2pkg import Package

SKY = ('SKY_', 'NK_Remnant_Sky')
EMPTY_PB = struct.pack('<IIII', 0x000417FC, 5, 0x000417FC, 0)


def refs(p, data, seen, depth=3):
    """Export indices an object's bytes could refer to, a few levels down."""
    if depth == 0:
        return
    n = len(p.exports)
    for k in range(0, len(data) - 3):
        i = struct.unpack_from('<i', data, k)[0]
        if 0 < i <= n and i not in seen:
            seen.add(i)
            cls = p.class_of(p.exports[i - 1])
            if cls not in ('Texture', 'StaticMesh', 'Level', 'Model'):
                refs(p, p.exports[i - 1]['data'], seen, depth - 1)


def set_tag(p, tags, name, type_, value, struct_name=None):
    t = uc2props.get(p, tags, name)
    if t is None:
        t = uc2props.Tag(p.name_index(name), type_, value,
                         p.name_index(struct_name) if struct_name else None)
        tags.insert(len(tags) - 1, t)
    else:
        t.value = value


def drop_tags(p, tags, names):
    tags[:] = [t for t in tags if isinstance(t, tuple) or p.names[t.name] not in names]


def build(game, host, dump, m1, out, offset=None):
    m = os.path.basename(host).split('.')[0]
    p = Package(host)
    xt = os.path.join(game, 'XboxTextures')
    uma = uc2mesh.Xpr(os.path.join(xt, m + '_uma.xpr'))
    pb = uc2mesh.Xpr(os.path.join(xt, m + '_pb.xpr'))
    os.makedirs(os.path.join(out, 'XboxMaps'), exist_ok=True)
    os.makedirs(os.path.join(out, 'XboxTextures'), exist_ok=True)
    xpr_path = os.path.join(out, 'XboxTextures', m + '.xpr')
    shutil.copy(os.path.join(xt, m + '.xpr'), xpr_path)
    tex_xpr = uc2mesh.Xpr(xpr_path)

    lv = uc1level.load(dump, m1)
    chunks = lv.chunks(int(os.environ.get('UC1_MAX_TRIS', '12000')))
    if offset is None:
        offset = (0.0, 0.0, 0.0)

    # actors by mesh
    actors = {}
    for a in p.exports:
        if p.class_of(a) == 'StaticMeshActor':
            f, t, r = uc2props.read(p, a['data'])
            sm = uc2props.get(p, t, 'StaticMesh')
            if sm:
                actors.setdefault(struct.unpack('<i', sm.value)[0], []).append(a)

    meshes = [(i + 1, p.name(e['name'])) for i, e in enumerate(p.exports)
              if p.class_of(e) == 'StaticMesh']
    sky = {i for i, n in meshes if n.startswith(SKY)}
    slots = [(i, n) for i, n in meshes if i not in sky and actors.get(i)
             and uc2swapless_single(p, pb, n)]
    if not MOVE_ACTORS:
        # The first actor stays and the mesh takes its inverse; plain host
        # meshes first (cla*, placed once, turned only about Z, not
        # mirrored), the biggest chunks into them.
        def zone(s):
            f, t, r = uc2props.read(p, actors[s[0]][0]['data'])
            reg = bytes(uc2props.get(p, t, 'Region').value)
            z = struct.unpack_from('<i', reg, 6)[0]
            return p.class_of(p.exports[z - 1]) if z > 0 else 'None'
        # an actor in the sky zone draws with the sky's camera, one in zone
        # 0 (outside) not at all
        slots = [s for s in slots if zone(s) == 'ZoneInfo']

        def rank(s):
            f, t, r = uc2props.read(p, actors[s[0]][0]['data'])
            rt = uc2props.get(p, t, 'Rotation')
            pr = struct.unpack('<3i', rt.value) if rt else (0, 0, 0)
            d3 = uc2props.get(p, t, 'DrawScale3D')
            d3 = struct.unpack('<3f', d3.value) if d3 else (1, 1, 1)
            return (not s[1].startswith('cla'), pr[0] != 0 or pr[2] != 0,
                    d3[0] * d3[1] * d3[2] < 0, len(actors[s[0]]) > 1)
        slots.sort(key=rank)
        chunks.sort(key=lambda c: -len(c[2]))
    assert len(slots) >= len(chunks), '%d chunks, %d slots' % (len(chunks), len(slots))
    # a mesh that will draw nothing, for the extra actors of a slot
    spare = next(i for i, n in meshes if i not in sky and i not in
                 {s[0] for s in slots[:len(chunks)]} and n + '_0_pb' in pb.res)
    spare_n = uma.get(p.name(p.exports[spare - 1]['name']) + '_VS')[0]
    spare_cs = uma.append(b'\xff' * 4 * spare_n, 4)

    # textures the sky and the terrain use stay
    keep = set()
    for i in sky:
        refs(p, p.exports[i - 1]['data'], keep)
    for e in p.exports:
        if p.class_of(e).startswith('Terrain') or p.class_of(e) == 'ZoneInfo' \
                or p.class_of(e) == 'SkyZoneInfo':
            refs(p, e['data'], keep)
    texslots = [i + 1 for i, e in enumerate(p.exports) if p.class_of(e) == 'Texture'
                and i + 1 not in keep and p.name(e['name']) in tex_xpr.res]
    assert len(texslots) >= len(chunks), '%d chunks, %d texture slots' % (
        len(chunks), len(texslots))

    used = set()
    cache = os.path.join(out, '_uc1dds')
    for (tex, verts, tris), (mi, mesh), ti in zip(chunks, slots, texslots):
        used.add(mi)
        group = actors[mi]
        f0, t0, r0 = uc2props.read(p, group[0]['data'])
        loc = struct.unpack('<3f', uc2props.get(p, t0, 'Location').value)
        region = bytes(uc2props.get(p, t0, 'Region').value)
        # level coordinates, moved by offset, less the actor's location
        if MOVE_ACTORS:
            lverts = [(tuple(v[0][k] + offset[k] - loc[k] for k in range(3)), v[1], v[2])
                      for v in verts]
        else:
            lverts, mirror = to_local(p, t0, loc, verts, offset)
            if mirror:                  # a mirrored actor turns the faces
                tris = [(a, c, b) for a, b, c in tris]
        e = p.exports[mi - 1]
        f, t, r = uc2props.read(p, e['data'], 0)
        o = len(e['data']) - len(r)
        e['data'], (lo, hi, c, ext, rad), _ = uc2mesh.patch_body(e['data'], o, lverts, tris)
        vs, cs, as_, uv = uc2mesh.streams(lverts, c, ext)
        n = len(lverts)
        vs_off, cs_off, uv_off = uma.append(vs, 4), uma.append(cs, 4), uma.append(uv, 4)
        as_off = uma.append(as_, 4) if os.environ.get('UC1_SHARE_AS') != '1' else cs_off
        for suffix, off in (('VS', vs_off), ('CS', cs_off), ('AS', as_off), ('UV0', uv_off)):
            uma.set('%s_%s' % (mesh, suffix), [n, off])
        # the instance's colours are added light (black in stock maps;
        # white washes the texture out)
        white = uma.append(uc1level.bake_light(lv, verts, float(
            os.environ.get('UC1_LIGHT', '1.0'))), 4)
        buf = uc2mesh.pushbuffer(tris)
        com = pb.get(mesh + '_0_pb', 4)[0] & 0x7FFFFFFF
        pb.set(mesh + '_0_pb', [com, len(buf), len(buf), pb.append(buf, 16)])

        for a in group:
            fa, ta, ra = uc2props.read(p, a['data'])
            if not MOVE_ACTORS:
                si = uc2props.get(p, ta, 'StaticMeshInstance')
                name = p.obj_name(struct.unpack('<i', si.value)[0])
                if a is not group[0]:
                    # the others show the spare (empty) mesh
                    uc2props.get(p, ta, 'StaticMesh').value = struct.pack('<i', spare)
                    a['data'] = uc2props.write(fa, ta, ra)
                    if name + '_CS' in uma.res:
                        uma.set(name + '_CS', [spare_n, spare_cs])
                elif name + '_CS' in uma.res:
                    uma.set(name + '_CS', [n, white])
                continue
            si = uc2props.get(p, ta, 'StaticMeshInstance')
            name = p.obj_name(struct.unpack('<i', si.value)[0])
            if name + '_CS' in uma.res:
                uma.set(name + '_CS', [n, white])
            set_tag(p, ta, 'Location', 10, struct.pack('<3f', *loc), 'Vector')
            set_tag(p, ta, 'Region', 10, region, 'PointRegion')
            drop_tags(p, ta, ('Rotation', 'DrawScale', 'DrawScale3D', 'PrePivot', 'Skins',
                              'bBlockActors', 'bBlockPlayers', 'bBlockKarma',
                              'bBlockCamera', 'CullDistance'))
            set_tag(p, ta, 'bCollideActors', 3, False)
            if os.environ.get('UC1_UNLIT', '1') == '1':
                set_tag(p, ta, 'bUnlit', 3, True)
            a['data'] = uc2props.write(fa, ta, ra)

        # the texture
        w, h, mips, xfmt, ufmt, data = uc2tex.read_dds(lv.dds(tex, cache, OPAQUE))
        ub, vb = w.bit_length() - 1, h.bit_length() - 1
        tname = p.name(p.exports[ti - 1]['name'])
        com, off, lock, fmt, sz = tex_xpr.get(tname, 5)
        fmt = (fmt & 0xFF) | xfmt << 8 | mips << 16 | ub << 20 | vb << 24
        tex_xpr.set(tname, [com, tex_xpr.append(data, 128), lock, fmt, sz])
        te = p.exports[ti - 1]
        f, t, r = uc2props.read(p, te['data'], 0)
        uc2tex.set_prop(p, t, 'Format', bytes([ufmt]))
        uc2tex.set_prop(p, t, 'UBits', bytes([ub]))
        uc2tex.set_prop(p, t, 'VBits', bytes([vb]))
        for nm, v in (('USize', w), ('VSize', h), ('UClamp', w), ('VClamp', h)):
            uc2tex.set_prop(p, t, nm, struct.pack('<i', v))
        te['data'] = uc2props.write(f, t, r)
        f, t, r = uc2props.read(p, e['data'], 0)
        mt = uc2props.get(p, t, 'Materials')
        v = bytearray(mt.value)
        k = v.index(struct.pack('<i', p.name_index('Material')) + b'\x25')
        struct.pack_into('<i', v, k + 5, ti)
        mt.value = bytes(v)
        e['data'] = uc2props.write(f, t, r)
        print('%-45s -> %-8s %-8s %6d tris  %dx%d' % (tex, mesh, tname, len(tris), w, h))

    # the rest of the host's meshes draw nothing
    hidden = 0
    for name in list(pb.res):
        mesh = name.rsplit('_', 2)[0]
        idx = p.find(mesh, 'StaticMesh') if mesh in {n for _, n in meshes} else 0
        if idx and idx not in used and idx not in sky:
            com = pb.get(name, 4)[0] & 0x7FFFFFFF
            pb.set(name, [com, len(EMPTY_PB), len(EMPTY_PB), pb.append(EMPTY_PB, 16)])
            hidden += 1
    # its player starts go to the UC1 map's
    starts = [a for a in json.load(open(os.path.join(dump, 'level', m1, 'actors.json')))
              if a['cls'] == 'PlayerStart']
    k = 0
    for a in p.exports:
        if p.class_of(a) == 'PlayerStart' and k < len(starts):
            f, t, r = uc2props.read(p, a['data'])
            l = dict(starts[k]['Location'])
            if os.environ.get('UC1_SPAWN_AT'):
                # every start in a row from one UC1 start: a known view
                j = int(os.environ['UC1_SPAWN_AT'])
                l = dict(starts[j]['Location'])
                l['X'] += float(os.environ.get('UC1_SPAWN_STEP', '70')) * k
                starts[k] = dict(starts[k], Rotation=starts[j].get('Rotation'))
            set_tag(p, t, 'Location', 10, struct.pack('<3f', l['X'] + offset[0],
                    l['Y'] + offset[1], l['Z'] + offset[2]), 'Vector')
            set_tag(p, t, 'Rotation', 10, struct.pack('<3i', 0,
                    (starts[k].get('Rotation') or {}).get('Yaw', 0), 0), 'Rotator')
            a['data'] = uc2props.write(f, t, r)
            k += 1
    print('%d player starts moved' % k)
    # its terrain: every quad a hole
    for e in p.exports:
        if p.class_of(e) == 'TerrainInfo' and os.environ.get('UC1_KEEP_TERRAIN') != '1':
            f, t, r = uc2props.read(p, e['data'])
            q = uc2props.get(p, t, 'QuadVisibilityBitmap')
            q.value = bytes(q.value[:4]) + bytes(len(q.value) - 4)
            e['data'] = uc2props.write(f, t, r)
    # and its BSP: every stream they no longer draw points at one block of
    # zeros (the BSP's vertices collapse to a point)
    stride = lambda name, h: h[0] * (10 if name.endswith('_VS') else 8 if name.endswith('_UV0')
                                     else 28 if '_vs_' in name else 4)
    keep_names = set()
    for i, nm in meshes:
        if i in used or i in sky:
            keep_names.update(nm + s for s in ('_VS', '_CS', '_AS', '_UV0', '_UV1'))
    for a in p.exports:
        if p.class_of(a) == 'StaticMeshActor':
            f, t, r = uc2props.read(p, a['data'])
            sm = struct.unpack('<i', uc2props.get(p, t, 'StaticMesh').value)[0]
            si = uc2props.get(p, t, 'StaticMeshInstance')
            if si and (sm in used or sm in sky):
                keep_names.add(p.obj_name(struct.unpack('<i', si.value)[0]) + '_CS')
    zeroed = 0
    if os.environ.get('UC1_ZERO_POOL', '1') == '1':
        dead = [k for k in uma.res if k not in keep_names]
        pool = uma.append(bytes(max(stride(k, uma.get(k)) for k in dead)), 16)
        for k in dead:
            cnt, off = uma.get(k)
            uma.set(k, [cnt, pool])
            zeroed += cnt if '_vs_' in k else 0
    else:
        for name in uma.res:
            if name.startswith('Model') and '_vs_' in name:
                cnt, off = uma.get(name)
                a = uma.hs + off
                uma.d[a:a + 28 * cnt] = bytes(28 * cnt)
                zeroed += cnt
    print('%d chunks; %d host sections hidden, %d BSP vertices zeroed' % (
        len(chunks), hidden, zeroed))
    print('package', p.write(os.path.join(out, 'XboxMaps', m + '.unr'), keep_layout=True))
    if os.environ.get('UC1_REPACK', '1') == '1':
        print('uma repacked: %d -> %d data bytes' % uma.repack(stride))
    print('uma', uma.write(os.path.join(out, 'XboxTextures', m + '_uma.xpr')))
    if os.environ.get('UC1_PB_REPACK', '0') == '1':
        # pushbuffers: (common, size, size, offset); bit 31 of common keeps
        # the data inline after the header
        print('pb repacked: %d -> %d data bytes' % pb.repack(
            lambda name, h: h[1], n=4, off_i=3, skip=lambda h: h[0] & 0x80000000))
    print('pb', pb.write(os.path.join(out, 'XboxTextures', m + '_pb.xpr')))
    print('xpr', tex_xpr.write(xpr_path))


# Every copy of the old box in a mesh body goes (the third, after the
# section, is what the engine culls by).
os.environ.setdefault('STG_SWAP_ALLBOXES', '1')
MOVE_ACTORS = os.environ.get('UC1_MOVE_ACTORS') == '1'
OPAQUE = os.environ.get('UC1_OPAQUE', '1') == '1'


def to_local(p, tags, loc, verts, offset):
    """World (level + offset) vertices into the space of an actor placed
    at loc with its Rotation, DrawScale, DrawScale3D and PrePivot."""
    def tag(name, fmt, default):
        t = uc2props.get(p, tags, name)
        return struct.unpack(fmt, t.value) if t is not None else default
    pitch, yaw, roll = tag('Rotation', '<3i', (0, 0, 0))
    ds = tag('DrawScale', '<f', (1.0,))[0]
    d3 = tag('DrawScale3D', '<3f', (1.0, 1.0, 1.0))
    pp = tag('PrePivot', '<3f', (0.0, 0.0, 0.0))
    rot = uc1level.rotation({'Pitch': pitch, 'Yaw': yaw, 'Roll': roll})
    sc = [ds * x for x in d3]
    out = []
    for pos, uv, nrm in verts:
        w = [pos[k] + offset[k] - loc[k] for k in range(3)]
        lp = tuple(sum(w[j] * rot[i][j] for j in range(3)) / sc[i] + pp[i] for i in range(3))
        ln = tuple(sum(nrm[j] * rot[i][j] for j in range(3)) * sc[i] for i in range(3))
        out.append((lp, uv, ln))
    return out, sc[0] * sc[1] * sc[2] < 0


def uc2swapless_single(p, pb, mesh):
    e = p.exports[p.find(mesh, 'StaticMesh') - 1]
    f, t, r = uc2props.read(p, e['data'], 0)
    o = len(e['data']) - len(r)
    return (struct.unpack_from('<I', e['data'], o + 0x2C)[0] == 1
            and mesh + '_0_pb' in pb.res and mesh + '_1_pb' not in pb.res)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    for a in ('game', 'host', 'dump', 'map', 'out'):
        ap.add_argument(a)
    ap.add_argument('--offset', default='0,0,0')
    a = ap.parse_args()
    build(a.game, a.host, a.dump, a.map, a.out, tuple(map(float, a.offset.split(','))))

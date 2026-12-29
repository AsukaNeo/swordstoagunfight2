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
import math
import os
import shutil
import struct

import bcn
import uc1level
import uc1nav
import uc1sheet
import uc1sound
import uc2mesh
import uc2props
import uc2tex
from uc2pkg import Package

SKY = ('SKY_', 'NK_Remnant_Sky')
# The UC1 level collides and the host's own collision goes (UC1_COLLIDE=0:
# the host's collision stays and the UC1 level has none).
COLLIDE = os.environ.get('UC1_COLLIDE', '1') == '1'
EMPTY_PB = struct.pack('<IIIII', 0x000417FC, 5, 0x000417FC, 0, 0)   # + D3D's JUMP-back dword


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


def tri_area(verts, t):
    """A triangle's area, from its corners' positions."""
    a, b, c = (verts[i][0] for i in t)
    u = [b[k] - a[k] for k in range(3)]
    v = [c[k] - a[k] for k in range(3)]
    x = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    return math.sqrt(sum(q * q for q in x)) / 2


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

    lv = uc1level.load(dump, m1, os.path.join(out, '_uc1dds'))
    max_tris = int(os.environ.get('UC1_MAX_TRIS', '12000'))
    chunks = lv.chunks(max_tris)
    lifts = lv.lifts() if os.environ.get('UC1_LIFTS', '1') == '1' else []
    movers = sum(1 for e in p.exports if p.class_of(e) == 'Mover')
    if len(lifts) > movers:
        # the longest rides get the host's movers; doors left over stay open
        lifts.sort(key=lambda l: -max(abs(x) for x in l['move']))
        for l in lifts[movers:]:
            print('mover %s: no host mover left, left out' % l['name'])
        lifts = lifts[:movers]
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
        # (a slot actor that moves takes the zone of where it goes, so any
        # zone's slots do then)
        if os.environ.get('UC1_SLOT_MOVE', '1') != '1':
            slots = [s for s in slots if zone(s) == 'ZoneInfo']

        def zone_no(s):
            f, t, r = uc2props.read(p, actors[s[0]][0]['data'])
            return bytes(uc2props.get(p, t, 'Region').value)[26]
        # the main zone (most slots) first: the camera is always in it once
        # the host BSP's solid space is, and a side zone draws only through
        # its portals
        counts = {}
        for sl in slots:
            counts[zone_no(sl)] = counts.get(zone_no(sl), 0) + 1
        main_zone = max(counts, key=counts.get)

        def rank(s):
            f, t, r = uc2props.read(p, actors[s[0]][0]['data'])
            rt = uc2props.get(p, t, 'Rotation')
            pr = struct.unpack('<3i', rt.value) if rt else (0, 0, 0)
            d3 = uc2props.get(p, t, 'DrawScale3D')
            d3 = struct.unpack('<3f', d3.value) if d3 else (1, 1, 1)
            return (zone_no(s) != main_zone, not s[1].startswith('cla'), pr[0] != 0 or pr[2] != 0,
                    d3[0] * d3[1] * d3[2] < 0, len(actors[s[0]]) > 1)
        slots.sort(key=rank)
        # The engine culls a static actor by where it stands, so a chunk
        # stays near its actor: textures are cut into cubes, the smallest
        # that leave a slot for every piece (UC1_CELL=0: no cutting).
        # The host has 40 slots; copies of them make as many as UC1_SLOTS (0:
        # the host's only, small textures then share sheets).
        more = int(os.environ.get('UC1_SLOTS', '96'))
        room = len(slots) - len(lifts)
        if more:
            room = max(room, more, len(lv.chunks(max_tris)) + 8)
        if len(lv.chunks(max_tris)) > room:
            # more textures than slots: the small ones share sheets, with a
            # few slots over to cut the level into pieces
            uc1sheet.pack(lv, lambda: sum(-(-len(g[1]) // max_tris) for g in lv.groups.values())
                          <= room - 3, os.path.join(out, '_uc1dds'))
            chunks = lv.chunks(max_tris)
        want = os.environ.get('UC1_CELL', 'auto')
        cell = None if want == 'auto' else (float(want) or None)
        if want == 'auto':
            cell = lv.smallest_cell(room, max_tris)
        if cell:
            chunks = lv.chunks(max_tris, cell=cell)
        if len(chunks) + len(lifts) > len(slots):
            add_slots(p, uma, pb, slots, actors, meshes, len(chunks) + len(lifts) - len(slots))
        print('%d chunks in %d slots (cubes of %s)' % (len(chunks), len(slots), cell))
        chunks.sort(key=lambda c: -len(c[2]))
        if os.environ.get('UC1_SLOT_REVERSE') == '1':
            # test aid: the same slots, chunks dealt to them the other way
            slots[:len(chunks)] = slots[:len(chunks)][::-1]
    assert len(slots) >= len(chunks) + len(lifts), '%d chunks, %d lifts, %d slots' % (
        len(chunks), len(lifts), len(slots))
    # a mesh that will draw nothing, for the extra actors of a slot
    spare = next(i for i, n in meshes if i not in sky and i not in
                 {s[0] for s in slots[:len(chunks) + len(lifts)]} and n + '_0_pb' in pb.res)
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
    # the host's own water keeps its shader, reflection and opacity texture
    fluid = host_fluid(p) if lv.sheet else None
    if fluid:
        keep.update(fluid.values())
        texslots = [i for i in texslots if i not in keep]
    fx = lv.emitters() if os.environ.get('UC1_EMITTERS', '1') == '1' else []
    glows = lv.coronas() if os.environ.get('UC1_CORONAS', '1') == '1' else []
    ntex = len({c[0] for c in chunks} | {l['tex'] for l in lifts} | {x[4] for x in fx} | {g[1] for g in glows})
    # (moving lava is a loop of pictures)
    ntex += sum(20 for c in {c[0] for c in chunks} if any(k == 'WetTexture' for k, _ in lv.texs[c].get('move') or ()))
    if len(texslots) < ntex and os.environ.get('UC1_SLOTS') != '0':
        texslots += add_textures(p, tex_xpr, texslots[0], ntex - len(texslots))
    assert len(texslots) >= len({c[0] for c in chunks}), '%d textures, %d texture slots' % (ntex, len(texslots))
    # one texture slot per UC1 texture, shared by its pieces
    tex_slot = {}
    for c in chunks:
        if c[0] not in tex_slot:
            tex_slot[c[0]] = texslots[len(tex_slot)]
    for t in [l['tex'] for l in lifts] + [x[4] for x in fx] + [g[1] for g in glows]:
        if t not in tex_slot:
            tex_slot[t] = texslots[len(tex_slot)]
    # materials that blend need a Shader: the host's own, unused once its
    # meshes are hidden, get the texture as Diffuse and Opacity
    shaders = [i + 1 for i, e in enumerate(p.exports) if p.class_of(e) == 'Shader' and i + 1 not in keep]
    need = 1 + sum(len(lv.texs[t].get('move') or ()) + bool(lv.texs[t].get('blend')) for t in {c[0] for c in chunks})
    while len(shaders) < need:
        shaders.append(uc1nav.clone(p, shaders[0], 'Shader%d' % (9000 + len(shaders))))
    material = {}
    wet = {}
    vcol = 0
    for tex, ti in tex_slot.items():
        t = lv.texs[tex]
        if t.get('blend') == 'vcol' and not vcol:
            # opacity from the corners: a spare Shader becomes a VertexColor
            vcol = shaders.pop()
            e = p.exports[vcol - 1]
            f, q, r = uc2props.read(p, e['data'], 0)
            e['cls'] = import_class(p, 'Engine', 'VertexColor')
            e['data'] = uc2props.write(f, [x for x in q if isinstance(x, tuple)], r)
        for cls, settings in reversed(t.get('move') or ()):
            if cls == 'WetTexture':
                wet[tex] = ti
            elif any(c[0] == tex for c in chunks):
                ti = mover_material(p, shaders.pop(0), ti, cls, settings)
                print('%s: %s %s' % (tex, cls, settings))
        material[tex] = ti
        if t.get('blend') and any(c[0] == tex for c in chunks):
            material[tex] = blend_shader(p, shaders.pop(), ti, t['blend'], t.get('two'), vcol)
            print('%s: %s, shader %s' % (tex, t['blend'], p.obj_name(material[tex])))

    used = set()
    cache = os.path.join(out, '_uc1dds')
    tex_done = set()
    # One leaf for every chunk: the one most of the level is in. A chunk
    # (up to UC1_CELL across) draws only while its actor's leaf is in view,
    # and with the leaf at its middle a big chunk vanished whenever that
    # small leaf left the view, even with the chunk on screen (Molten's
    # walkway floor blinked out). UC1_SLOT_ONE_LEAF=0: each its own leaf.
    main_leaf = None
    if os.environ.get('UC1_SLOT_ONE_LEAF', '1') == '1':
        allc = [tuple((v[t[0]][0][k] + v[t[1]][0][k] + v[t[2]][0][k]) / 3 + offset[k] for k in range(3))
                for x, v, ts in chunks if not x.endswith('@sky') for t in ts[::max(1, len(ts) // 200)]]
        zl = [z for z in bsp_leaves(p, allc) if z[1] >= 0]
        if zl:
            main_leaf = max(set(zl), key=zl.count)
            print('chunks all in zone %d leaf %d' % main_leaf)
            p.main_leaf = main_leaf[1]      # nocsg gives the host's solid space the same
    sky_at = sky_region = None
    for e in p.exports:
        if p.class_of(e) == 'SkyZoneInfo':
            f, t, r = uc2props.read(p, e['data'])
            sky_at = struct.unpack('<3f', uc2props.get(p, t, 'Location').value)
            sky_region = bytes(uc2props.get(p, t, 'Region').value)
    level_offset = offset
    sky_scale = sky_fit(p, sky_at, lv.sky, chunks)
    # surfaces that block and do not draw (the sky's backdrops) go into the
    # collision of the biggest chunk, whose box grows to take them in
    walls = next((k for k, c in enumerate(chunks) if not c[0].endswith('@sky')), None) if lv.walls else None
    for k, ((tex, verts, tris), (mi, mesh)) in enumerate(zip(chunks, slots)):
        in_sky = tex.endswith('@sky')
        # the UC1 sky keeps its place around its camera's spot, the host's here
        offset = tuple(sky_at[j] - lv.sky[j] for j in range(3)) if in_sky else level_offset
        extra = []
        if k == walls:
            verts = list(verts)
            for w in lv.walls:
                # drawn winding, as the chunk's own triangles have
                extra.append(tuple(range(len(verts), len(verts) + 3)))
                verts += [w[0], w[2], w[1]] if os.environ.get('UC1_FLIP', '1') == '1' else list(w)
            print('%d backdrop triangles block, on %s' % (len(extra), mesh))
        ti = tex_slot[tex]
        used.add(mi)
        group = actors[mi]
        f0, t0, r0 = uc2props.read(p, group[0]['data'])
        loc = struct.unpack('<3f', uc2props.get(p, t0, 'Location').value)
        region = bytes(uc2props.get(p, t0, 'Region').value)
        moved = False
        if in_sky:
            loc, region = sky_at, sky_region
            set_tag(p, t0, 'Location', 10, struct.pack('<3f', *loc), 'Vector')
            uc2props.get(p, t0, 'Region').value = region
            group[0]['data'] = uc2props.write(f0, t0, r0)
            f0, t0, r0 = uc2props.read(p, group[0]['data'])
        elif os.environ.get('UC1_SLOT_MOVE', '1') == '1' and not MOVE_ACTORS:
            # the actor goes to its chunk's middle (the engine culls a static
            # actor by where it stands, not by its mesh's bounds)
            wl = [min(v[0][k] for v in verts) + offset[k] for k in range(3)]
            wh = [max(v[0][k] for v in verts) + offset[k] for k in range(3)]
            mid = tuple((wl[k] + wh[k]) / 2 for k in range(3))
            if os.environ.get('UC1_SLOT_AT'):       # test: every actor at one spot
                mid = tuple(map(float, os.environ['UC1_SLOT_AT'].split(',')))
            if bsp_leaves(p, [mid])[0][1] >= 0:
                loc = mid
                moved = True
                set_tag(p, t0, 'Location', 10, struct.pack('<3f', *loc), 'Vector')
                group[0]['data'] = uc2props.write(f0, t0, r0)
                f0, t0, r0 = uc2props.read(p, group[0]['data'])
            else:
                print('slot %s: chunk middle is solid, actor not moved' % mesh)
        if os.environ.get('UC1_SLOT_LEAF', '1') == '1' and not in_sky:
            # A static actor draws while the leaf in its saved Region is in
            # view, so it takes the leaf most of its chunk is in (its spot
            # in the host level is far from the chunk it now draws).
            cen = [tuple((verts[a][0][k] + verts[b][0][k] + verts[c][0][k]) / 3 + offset[k]
                         for k in range(3)) for a, b, c in tris[::max(1, len(tris) // 2000)]]
            zl = bsp_leaves(p, [loc] if moved else cen)
            best = max(set(zl), key=zl.count)
            if main_leaf is not None and best[1] >= 0:
                best = main_leaf
            if best[1] >= 0 and (moved or best[0] == region[26]):
                region = bytearray(region)
                struct.pack_into('<i', region, 16, best[1])
                struct.pack_into('<i', region, 6, bsp_zone_refs(p)[best[0]])
                region[26] = best[0]
                region = bytes(region)
                uc2props.get(p, t0, 'Region').value = region
                group[0]['data'] = uc2props.write(f0, t0, r0)
            else:
                print('slot %s: chunk mostly in zone %d leaf %d, not moved' % (mesh, best[0], best[1]))
        if os.environ.get('UC1_SLOT_NOLEAF') == '1':
            # test: no leaf, so no host wall can hide it
            region = bytearray(region)
            struct.pack_into('<i', region, 16, -1)
            region = bytes(region)
            uc2props.get(p, t0, 'Region').value = region
            group[0]['data'] = uc2props.write(f0, t0, r0)
            f0, t0, r0 = uc2props.read(p, group[0]['data'])
        print('slot %s: zone %d leaf %d' % (mesh, region[26], struct.unpack_from('<i', region, 16)[0]))
        # level coordinates, moved by offset, less the actor's location
        if MOVE_ACTORS:
            lverts = [(tuple(v[0][k] + offset[k] - loc[k] for k in range(3)),) + tuple(v[1:])
                      for v in verts]
        else:
            at = verts
            if in_sky and sky_scale < 1:
                at = [(tuple(lv.sky[k] + (v[0][k] - lv.sky[k]) * sky_scale for k in range(3)),) + tuple(v[1:]) for v in verts]
            lverts, mirror = to_local(p, t0, loc, at, offset)
            if mirror:                  # a mirrored actor turns the faces
                tris = [(a, c, b) for a, b, c in tris]
                extra = [(a, c, b) for a, b, c in extra]
        e = p.exports[mi - 1]
        f, t, r = uc2props.read(p, e['data'], 0)
        o = len(e['data']) - len(r)
        e['data'], (lo, hi, c, ext, rad), _ = uc2mesh.patch_body(e['data'], o, lverts, tris)
        print('chunk %s: %d tris, %s, at %s, box %s..%s' % (
            mesh, len(tris), tex, ','.join('%.0f' % x for x in loc),
            ','.join('%.0f' % (lo[k] + loc[k]) for k in range(3)),
            ','.join('%.0f' % (hi[k] + loc[k]) for k in range(3))))
        if COLLIDE:
            # its own triangles (in the mesh's space, like the drawing), in
            # the UC1 winding: collision is one-sided the other way from
            # drawing, and with the drawn winding pawns fell through floors
            ctris = [] if in_sky else tris + extra
            if os.environ.get('UC1_FLIP', '1') == '1':
                ctris = [(a, c, b) for a, b, c in ctris]
            # (banners: UC1 meshes that neither collide nor block)
            ctris = [t for t in ctris if not any(len(verts[i]) > 4 for i in t)]
            # no zero-area triangles: their normal comes out NaN in the game,
            # and Lauren's hair (a simulated bone chain that checks the world)
            # took it and drew as spikes to infinity
            ctris = [t for t in ctris if tri_area(lverts, t) >= float(os.environ.get('UC1_COLL_MIN_AREA', '0.01'))]
            e['data'] = uc2mesh.set_collision(e['data'], o, uc2mesh.collision(lverts, ctris)
                                              if ctris else uc2mesh.empty_collision())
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
                if a is group[0]:
                    # the host's Skins would draw over the mesh's material;
                    # its glow (128 on cla169, the slot of the biggest
                    # chunk) lit the piece twice too bright, its
                    # CullDistance hid it from afar
                    drop_tags(p, ta, ('Skins', 'AmbientGlow', 'bUnlit', 'bSpecialLit', 'MaxLights',
                                      'CullDistance', 'ForcedVisibilityZoneTag', 'DetailLevel'))
                    a['data'] = uc2props.write(fa, ta, ra)
                if a is group[0] and COLLIDE:
                    # (bBlockCamera: else the camera behind the pawn goes
                    # through walls and shows the level from outside, all
                    # faces turned away). Not bWorldGeometry: no stock UC2
                    # map sets it, and it took effect only once added names
                    # loaded; with it Lauren blew up into spikes again in
                    # the portcullis room).
                    flags = ('bCollideActors', 'bBlockActors', 'bBlockPlayers',
                             'bBlockZeroExtentTraces', 'bBlockNonZeroExtentTraces', 'bBlockCamera')
                    if os.environ.get('UC1_WORLD_GEOMETRY') == '1':
                        flags += ('bWorldGeometry',)
                    for flag in flags:
                        set_tag(p, ta, flag, 3, not in_sky)
                    # (unlit, the game draws the plain picture and leaves the
                    # corners' light out: only for a sky with one light all over)
                    if in_sky and len({v[3] for v in verts}) == 1 and not isinstance(verts[0][3], str):
                        set_tag(p, ta, 'bUnlit', 3, True)
                    a['data'] = uc2props.write(fa, ta, ra)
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

        # the texture (once for all its pieces)
        w, h, mips, xfmt, ufmt, data = uc2tex.read_dds(lv.dds(tex, cache, OPAQUE))
        tname = p.name(p.exports[ti - 1]['name'])
        if tex not in tex_done:
            tex_done.add(tex)
            write_texture(p, tex_xpr, ti, w, h, mips, xfmt, ufmt, data)
        set_material(p, e, material[tex])
        print('%-45s -> %-8s %-8s %6d tris  %dx%d' % (tex, mesh, tname, len(tris), w, h))

    offset = level_offset
    solid = [c for c in chunks if not c[0].endswith('@sky')]
    lift_smi = place_lifts(p, lv, lifts, slots[len(chunks):], actors, spare, uma, pb, tex_xpr,
                           tex_slot, tex_done, cache, offset, (spare_n, spare_cs))
    used.update(s[0] for s in slots[len(chunks):len(chunks) + len(lift_smi)])

    for tex in {x[4] for x in fx} | {g[1] for g in glows}:
        if tex not in tex_done:
            tex_done.add(tex)
            w, h, mips, xfmt, ufmt, data = uc2tex.read_dds(lv.dds(tex, cache, OPAQUE))
            write_texture(p, tex_xpr, tex_slot[tex], w, h, mips, xfmt, ufmt, data)
    place_emitters(p, fx, tex_slot, offset)
    near = next(actors[m][0] for c, (m, _) in zip(chunks, slots) if not c[0].endswith('@sky'))
    glow_region = bytes(uc2props.get(p, uc2props.read(p, near['data'])[1], 'Region').value)
    # a WetTexture's loop: more texture slots, each the next one's AnimNext
    spare_tex = texslots[len(tex_slot):]
    for tex, ti in wet.items():
        n = min(int(os.environ.get('UC1_WET_FRAMES', '20')), len(spare_tex) // len(wet) + 1)
        ids = [ti] + [spare_tex.pop(0) for _ in range(n - 1)]
        for i, path in enumerate(lv.wet_frames(tex, n, cache)):
            write_texture(p, tex_xpr, ids[i], *uc2tex.read_dds(path))
            f, t, r = uc2props.read(p, p.exports[ids[i] - 1]['data'], 0)
            if i + 1 < n:
                set_tag(p, t, 'AnimNext', 5, struct.pack('<i', ids[i + 1]))
            rate = float(os.environ.get('UC1_WET_RATE', '20'))
            set_tag(p, t, 'MinFrameRate', 4, struct.pack('<f', rate))
            set_tag(p, t, 'MaxFrameRate', 4, struct.pack('<f', rate))
            p.exports[ids[i] - 1]['data'] = uc2props.write(f, t, r)
        print('%s: %d frames' % (tex, n))

    # the rest of the host's meshes draw nothing
    hidden = 0
    for name in list(pb.res):
        mesh = name.rsplit('_', 2)[0]
        idx = p.find(mesh, 'StaticMesh') if mesh in {n for _, n in meshes} else 0
        # (the host's sky too: a UC1 map brings its own, or has none)
        if idx and idx not in used and (idx not in sky or os.environ.get('UC1_SKY', '1') == '1'):
            com = pb.get(name, 4)[0] & 0x7FFFFFFF
            pb.set(name, [com, len(EMPTY_PB), len(EMPTY_PB), pb.append(EMPTY_PB, 16)])
            hidden += 1
    if COLLIDE:
        open_host(p, used, sky, {l['mover'] for l in lifts if 'mover' in l})
        # UC2 ignores KillZ (a test with it above every floor killed no one),
        # so lava hurts by volumes instead
        if os.environ.get('UC1_LAVA', '1') == '1':
            lava_volumes(p, solid, offset, kill_box(dump, m1, solid, offset))
    # pawns and pickups are lit by the lights of the BSP leaf they stand in
    if os.environ.get('UC1_PAWN_LIGHTS', '1') == '1':
        pawn_lights(p, dump, m1, solid, offset)
    if os.environ.get('UC1_FOG', '1') == '1' and lv.zone:
        zone_look(p, lv.zone, even_fog(lv), sky_scale)
    place_names(p, dump, m1)
    # its player starts go to the UC1 map's
    acts = json.load(open(os.path.join(dump, 'level', m1, 'actors.json')))
    starts = [a for a in acts if a['cls'] == 'PlayerStart']
    # One left at its host spot is outside the level: whoever starts there
    # falls until the game kills them. Any over UC1's number go to the path
    # spots farthest from the other starts.
    at = lambda a: tuple(a['Location'][c] for c in 'XYZ')
    free = [a for a in acts if a['cls'] == 'PathNode']
    want = sum(p.class_of(a) == 'PlayerStart' for a in p.exports)
    while starts and free and len(starts) < want:
        a = max(free, key=lambda a: min(math.dist(at(a), at(s)) for s in starts))
        free.remove(a)
        starts.append(a)
        print('extra player start at %s' % a['name'])
    # UC2's characters are wider than UC1's: on a start with things close by
    # (BR-Adrift, tubes 40 units off) one hung stuck until the game killed it.
    # Those go first, when there are enough others.
    room = {a['name']: elbow_room(solid, at(a)) for a in starts}
    ctf = m1.startswith('CTF-')
    need = want // 2 if ctf else want
    team_of = start_teams(dump) if ctf else {}
    for a in sorted(starts, key=lambda a: room[a['name']]):
        if room[a['name']] < 60 and sum(team_of.get(b['name'], 0) == team_of.get(a['name'], 0) for b in starts) > need:
            print('player start %s left out: %d units of room' % (a['name'], room[a['name']]))
            starts.remove(a)
    if ctf:
        # each team's own starts, half of the host's for each
        teams = []
        for team in (0, 1):
            rest = [a for a in starts if a['cls'] == 'PlayerStart' and team_of.get(a['name'], 0) == team]
            mine, rest = rest[:1], rest[1:]
            while rest and len(mine) < want // 2:
                a = max(rest, key=lambda a: min(math.dist(at(a), at(s)) for s in mine))
                rest.remove(a)
                mine.append(a)
            print('team %d: %d player starts, %d left out' % (team, len(mine), len(rest)))
            teams += mine
        starts = teams
        drop_game(p)
    # With more than the host has, the first ones can all be one team's base:
    # keep those farthest apart.
    if len(starts) > want and not os.environ.get('UC1_SPAWN_AT'):
        rest, starts = starts[1:], starts[:1]
        while len(starts) < want:
            a = max(rest, key=lambda a: min(math.dist(at(a), at(s)) for s in starts))
            rest.remove(a)
            starts.append(a)
        print('player starts: the %d farthest apart, %d left out' % (want, len(rest)))
    if len(starts) < want:
        print('WARNING: %d player starts left outside the level' % (want - len(starts)))
    k = 0
    for a in p.exports:
        if p.class_of(a) == 'PlayerStart' and k < len(starts):
            f, t, r = uc2props.read(p, a['data'])
            l = dict(starts[k]['Location'])
            if os.environ.get('UC1_SPAWN_POS'):
                # test aid: every start at one world spot (x,y,z, no lift)
                x, y, z = (float(v) for v in os.environ['UC1_SPAWN_POS'].split(','))
                l = {'X': x - offset[0], 'Y': y - offset[1], 'Z': z - offset[2] - 40}
            elif os.environ.get('UC1_SPAWN_AT'):
                # every start in a row from one UC1 start: a known view
                j = int(os.environ['UC1_SPAWN_AT'])
                l = dict(starts[j]['Location'])
                l['X'] += float(os.environ.get('UC1_SPAWN_STEP', '70')) * k
                starts[k] = dict(starts[k], Rotation=starts[j].get('Rotation'))
            # UC2's pawns stand taller than UC1's: a start at UC1 height is
            # in the floor once the floor collides, and nobody spawns
            lift = float(os.environ.get('UC1_START_LIFT', '40')) if COLLIDE else 0.0
            set_tag(p, t, 'Location', 10, struct.pack('<3f', l['X'] + offset[0],
                    l['Y'] + offset[1], l['Z'] + offset[2] + lift), 'Vector')
            yaw = (starts[k].get('Rotation') or {}).get('Yaw', 0)
            if os.environ.get('UC1_SPAWN_YAW'):
                yaw = int(os.environ['UC1_SPAWN_YAW'])   # test aid, 16384 = +Y
            set_tag(p, t, 'Rotation', 10, struct.pack('<3i', 0, yaw, 0), 'Rotator')
            if ctf:
                set_tag(p, t, 'TeamNumber', 1, bytes([team_of.get(starts[k]['name'], 0)]))
            a['data'] = uc2props.write(f, t, r)
            k += 1
    print('%d player starts moved' % k)
    if os.environ.get('UC1_PICKUPS', '1') == '1':
        move_pickups(p, dump, m1, offset)
    if os.environ.get('UC1_NAV', '1') == '1':
        uc1nav.build(p, dump, m1, chunks, offset, set_tag,
                     float(os.environ.get('UC1_START_LIFT', '40')) if COLLIDE else 0.0, lifts, import_class)
    if glows:
        place_coronas(p, glows, tex_slot, offset, glow_region)
    if fluid:
        place_fluid(p, lv, fluid, tex_xpr, cache, offset, main_leaf, shaders)
    if os.environ.get('UC1_SOUNDS', '1') == '1':
        place_sounds(p, game, dump, m1, out, offset, {spare} | {i for i, _ in meshes if i not in used and i not in sky})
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
    keep_names = set(lift_smi)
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
    size = tex_xpr.write(xpr_path)
    if m1.startswith('CTF-'):
        uc2mesh.copy_flags(os.path.join(game, 'XboxTextures', 'CTF-Aqueduct'), os.path.join(out, 'XboxTextures', m))
    print('xpr', size)


# Every copy of the old box in a mesh body goes (the third, after the
# section, is what the engine culls by).
os.environ.setdefault('STG_SWAP_ALLBOXES', '1')
MOVE_ACTORS = os.environ.get('UC1_MOVE_ACTORS') == '1'
OPAQUE = os.environ.get('UC1_OPAQUE', '1') == '1'


def write_texture(p, tex_xpr, ti, w, h, mips, xfmt, ufmt, data):
    """Texture export ti and its picture in the XPR become the DDS's."""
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
    # the host's detail texture is another slot, with another picture now
    drop_tags(p, t, ('Detail', 'DetailScale'))
    te['data'] = uc2props.write(f, t, r)


def bsp_zone_refs(p):
    """The ZoneInfo ref of each zone number in the level's BSP."""
    model = max((e for e in p.exports if p.class_of(e) == 'Model'), key=lambda e: len(e['data']))
    d = model['data']
    f, t, r = uc2props.read(p, d, 0)
    o = len(d) - len(r) + 40
    o += 4 + 12 * struct.unpack_from('<I', d, o)[0]      # vectors
    o += 4 + 12 * struct.unpack_from('<I', d, o)[0]      # points
    q = o + 4 + 82 * struct.unpack_from('<I', d, o)[0]
    q += 4 + 52 * struct.unpack_from('<I', d, q)[0]      # surfs
    q += 4 + 8 * struct.unpack_from('<I', d, q)[0]       # verts
    q += 4                                               # shared sides
    nz = struct.unpack_from('<I', d, q)[0]
    return struct.unpack_from('<%di' % nz, d, q + 4)


def bsp_leaves(p, pts):
    """[(zone, leaf)] of points in the level's BSP (leaf -1: solid)."""
    model = max((e for e in p.exports if p.class_of(e) == 'Model'), key=lambda e: len(e['data']))
    d = model['data']
    f, t, r = uc2props.read(p, d, 0)
    o = len(d) - len(r) + 40
    o += 4 + 12 * struct.unpack_from('<I', d, o)[0]      # vectors
    o += 4 + 12 * struct.unpack_from('<I', d, o)[0]      # points
    base = o + 4
    out = []
    for pt in pts:
        k = 0
        while True:
            n = base + 82 * k
            nx, ny, nz, w = struct.unpack_from('<4f', d, n)
            side = int(nx * pt[0] + ny * pt[1] + nz * pt[2] - w >= 0)
            child = struct.unpack_from('<h', d, n + 31 + 4 * side)[0]
            if child == -1:
                out.append((d[n + 51 + side], struct.unpack_from('<h', d, n + 72 + 2 * side)[0]))
                break
            k = child
    return out


LIGHT_EFFECTS = ('LE_None', 'LE_TorchWaver', 'LE_FireWaver', 'LE_WateryShimmer', 'LE_Searchlight',
                 'LE_SlowWave', 'LE_FastWave', 'LE_CloudCast', 'LE_StaticSpot', 'LE_Shock',
                 'LE_Disco', 'LE_Warp', 'LE_Spotlight', 'LE_NonIncidence', 'LE_Shell',
                 'LE_OmniBumpMap', 'LE_Interference', 'LE_Cylinder', 'LE_Rotor', 'LE_Negative',
                 'LE_Sunlight', 'LE_QuadraticNonIncidence')


def sky_fit(p, at, sky, chunks):
    """How much smaller the UC1 sky must be, round its camera, to stand inside
    the host's sky room (at is its camera): the game never draws a piece that
    is wholly outside (DOM-SepukkuGorge had a black square overhead). Seen
    from its one fixed spot, a smaller sky looks the same."""
    own = [[v[0][k] - sky[k] for k in range(3)] for t, vs, _ in chunks if t.endswith('@sky') for v in vs]
    if not own or at is None:
        return 1.0
    zone, scale = bsp_leaves(p, [at])[0][0], 1.0
    for k in range(3):
        for sign in (1, -1):
            room = 0
            for d in range(8, 4000, 8):
                if bsp_leaves(p, [tuple(at[j] + (sign * d if j == k else 0) for j in range(3))])[0][0] != zone:
                    break
                room = d
            far = max(sign * q[k] for q in own)
            if far > 0:
                scale = min(scale, 0.9 * room / far)
    print('sky drawn at %.3f of its size' % scale)
    return scale


def even_fog(lv):
    """UC1 fogs a sky polygon at its corners only, so clouds made of one huge
    square are as deep in fog overhead as at the horizon (CTF-Smote's: 0.24 of
    the way to a fog end of 8000, all over). Ours are cut up for their light
    and would clear overhead: give such a sky one amount of fog. A sky with
    meshes, which have corners of their own, keeps UC1's distances."""
    q = lv.sky_zone
    a, b = (q.get(k) or 0.0 for k in ('DistanceFogStart', 'DistanceFogEnd'))
    if not q.get('bDistanceFog') or lv.sky_meshes or not getattr(lv, 'sky_reach', 0) or b <= a:
        return q
    f = min(1.0, max(0.01, (0.93 * lv.sky_reach - a) / (b - a)))
    print('sky fog %.2f all over (corners %.0f off, fog %.0f..%.0f)' % (f, lv.sky_reach, a, b))
    return dict(q, DistanceFogStart=-1e6, DistanceFogEnd=1e6 * (1 / f - 1) + 1)


def zone_look(p, z, sky, sky_scale=1.0):
    """The host's zones take the UC1 zone's distance fog and ambient light
    (pawns take the ambient), its sky the UC1 sky room's fog. The ambient is at least
    UC1_PAWN_AMBIENT, what the stock map has: its fighters count on it. The
    map's own meshes are unlit, so only actors that move show it."""
    floor = float(os.environ.get('UC1_PAWN_AMBIENT', '0.045'))
    near, far = z.get('DistanceFogStart') or 0.0, z.get('DistanceFogEnd') or 0.0
    if z.get('bDistanceFog') and near < -2000:
        # A haze that is half there at arm's length, which UC1 keeps out of
        # its rooms by their own zones (BR-EyeOFJahan): the same at 8000
        # units, thin close by.
        z = dict(z, DistanceFogStart=-2000.0, DistanceFogEnd=10000.0 * (far - near) / (8000.0 - near) - 2000.0)
    h, s, b = (z.get(k) or 0 for k in ('AmbientHue', 'AmbientSaturation', 'AmbientBrightness'))
    for e in p.exports:
        cls = p.class_of(e)
        if cls not in ('ZoneInfo', 'SkyZoneInfo', 'LevelInfo'):
            continue
        f, t, r = uc2props.read(p, e['data'])
        q = sky if cls == 'SkyZoneInfo' else z
        c = q.get('DistanceFogColor') or {}
        set_tag(p, t, 'bDistanceFog', 3, bool(q.get('bDistanceFog')))
        set_tag(p, t, 'DistanceFogColor', 10, bytes(int(c.get(k, 0)) & 255 for k in 'BGRA'), 'Color')
        by = sky_scale if cls == 'SkyZoneInfo' else 1.0
        set_tag(p, t, 'DistanceFogStart', 4, struct.pack('<f', (q.get('DistanceFogStart') or 0.0) * by))
        set_tag(p, t, 'DistanceFogEnd', 4, struct.pack('<f', (q.get('DistanceFogEnd') or 0.0) * by))
        if cls != 'SkyZoneInfo':
            set_tag(p, t, 'AmbientVector', 10, struct.pack('<3f', *(max(floor, x) for x in uc1level.light_colour(h, s, b))),
                    'Vector')
            set_tag(p, t, 'AmbientBrightness', 1, bytes([int(b) & 255]))
            set_tag(p, t, 'AmbientHue', 1, bytes([int(h) & 255]))
            set_tag(p, t, 'AmbientSaturation', 1, bytes([int(s) & 255]))
        e['data'] = uc2props.write(f, t, r)
    print('fog %s %s..%s, colour %s; ambient %s,%s,%s' % (z.get('bDistanceFog'), z.get(
        'DistanceFogStart'), z.get('DistanceFogEnd'), [(z.get('DistanceFogColor') or {}).get(k) for k in 'RGB'], h, s, b))


def place_names(p, dump, m1):
    """Bots say where they are by the zone's or volume's LocationName, which
    is still the host's (Refinery Courtyard): the UC1 map's title for all.
    (Its own zones have names too, but it stands in one host zone.)"""
    title = ''
    for line in open(os.path.join(dump, 'properties.jsonl'), encoding='utf8'):
        if '"class": "LevelInfo"' in line[:200] and line.startswith('{"name": "%s.' % m1):
            title = json.loads(line)['props'].get('Title') or ''
    title = (title or m1.split('-', 1)[1]).replace('-', ' ').encode('latin1', 'replace') + b'\0'
    for e in p.exports:
        if p.class_of(e) in ('ZoneInfo', 'Volume'):
            f, t, r = uc2props.read(p, e['data'])
            set_tag(p, t, 'LocationName', 13, struct.pack('<i', len(title)) + title)
            e['data'] = uc2props.write(f, t, r)


def pawn_lights(p, dump, m1, chunks, offset):
    """Moving actors (pawns, weapons, pickups) take their light from the list
    of lights on the BSP leaf they are in (Model: leaves are (zone, first
    light), the lights list runs to a None). The UC1 map stands in host
    leaves whose lights are far off, so pawns there were unlit: Lilith's
    unlit skin drew as spikes. Spare host Light actors go to the UC1 lights'
    spots, colours and radii, and join the lists of the leaves the UC1 map
    is in."""
    lights = [a for a in json.load(open(os.path.join(dump, 'level', m1, 'actors.json')))
              if a['cls'] == 'Light' and a.get('Location')]
    host = [i + 1 for i, e in enumerate(p.exports) if p.class_of(e) == 'Light']
    host.sort(key=lambda i: 'bDirectional' in [p.names[t.name] for t in uc2props.read(p, p.exports[i - 1]['data'])[1]
                                              if hasattr(t, 'name') and isinstance(t.name, int)])
    # UC1 draws a fighter at ScaleGlow 2, twice its lights; UC2 has no such
    # property
    scale = float(os.environ.get('UC1_PAWN_LIGHT', '2.0'))
    used = []
    if len(lights) > len(host):
        more = [uc1nav.clone(p, host[0], 'Light%d' % (6000 + k)) for k in range(len(lights) - len(host))]
        uc1nav.add_actors(p, host[0], more)
        host += more
    for a, i in zip(lights, host):
        e = p.exports[i - 1]
        f, t, r = uc2props.read(p, e['data'])
        l = a['Location']
        set_tag(p, t, 'Location', 10, struct.pack('<3f', l['X'] + offset[0], l['Y'] + offset[1],
                                                l['Z'] + offset[2]), 'Vector')
        set_tag(p, t, 'LightBrightness', 4, struct.pack('<f', a.get('LightBrightness', 64) * scale))
        set_tag(p, t, 'LightHue', 1, bytes([int(a.get('LightHue', 0)) & 255]))
        set_tag(p, t, 'LightSaturation', 1, bytes([int(a.get('LightSaturation', 255)) & 255]))
        set_tag(p, t, 'LightRadius', 4, struct.pack('<f', a.get('LightRadius', 64)))
        fx = a.get('LightEffect', 'LE_None')
        set_tag(p, t, 'LightEffect', 1, bytes([LIGHT_EFFECTS.index(fx) if fx in LIGHT_EFFECTS else 0]))
        # AffectType: 0 is for static meshes (their light is baked, so the game
        # drops these as it loads: three in four never lit a fighter), 1 for
        # what moves, none for both
        set_tag(p, t, 'AffectType', 1, b'\x01')
        drop_tags(p, t, ('bDirectional', 'LightCone', 'bCorona', 'bSpecialLit'))
        e['data'] = uc2props.write(f, t, r)
        used.append(i)
    # the leaves the UC1 map stands in: its lights, starts and a spread of
    # its corners (a little inward along the normal, so off the surface)
    pts = [(l['Location']['X'] + offset[0], l['Location']['Y'] + offset[1],
            l['Location']['Z'] + offset[2]) for l in lights]
    for tex, verts, tris in chunks:
        for v in verts[::25]:
            n = v[2]
            m = math.sqrt(sum(x * x for x in n)) or 1.0
            pts.append(tuple(v[0][k] + offset[k] + 32 * n[k] / m for k in range(3)))
    targets = sorted({lf for _, lf in bsp_leaves(p, pts) if lf >= 0})
    model = max((e for e in p.exports if p.class_of(e) == 'Model'), key=lambda e: len(e['data']))
    d = bytearray(model['data'])
    f, t, r = uc2props.read(p, bytes(d), 0)
    q = len(d) - len(r) + 40
    q += 4 + 12 * struct.unpack_from('<I', d, q)[0]           # vectors
    q += 4 + 12 * struct.unpack_from('<I', d, q)[0]           # points
    q += 4 + 82 * struct.unpack_from('<I', d, q)[0]           # nodes
    q += 4 + 52 * struct.unpack_from('<I', d, q)[0]           # surfs
    q += 4 + 8 * struct.unpack_from('<I', d, q)[0]            # verts
    q += 4                                                    # shared sides
    q += 4 + 4 * struct.unpack_from('<I', d, q)[0]            # zones
    q += 4                                                    # polys
    q += 4 + 24 * struct.unpack_from('<I', d, q)[0]           # bounds
    q += 4 + 4 * struct.unpack_from('<I', d, q)[0]            # leaf hulls
    nl = struct.unpack_from('<I', d, q)[0]
    lq = q + 4
    q += 4 + 8 * nl
    nli = struct.unpack_from('<I', d, q)[0]
    lst = list(struct.unpack_from('<%di' % nli, d, q + 4))
    end = q + 4 + 4 * nli
    for lf in targets:
        zone, first = struct.unpack_from('<2i', d, lq + 8 * lf)
        old = []
        j = first
        while 0 <= j < len(lst) and lst[j] != 0:
            old.append(lst[j])
            j += 1
        struct.pack_into('<i', d, lq + 8 * lf + 4, len(lst))
        # only the UC1 lights: the host's own (its sunlights and spotlights
        # among them) reached fighters in the UC1 map, and by the lava pool
        # (host leaf 42 in Acid Rain) Lauren's skin blew up into spikes
        lst += (old if os.environ.get('UC1_KEEP_HOST_LIGHTS') == '1' else []) + used + [0]
    d[q:end] = struct.pack('<I%di' % len(lst), len(lst), *lst)
    model['data'] = bytes(d)
    print('pawn lights: %d host lights moved to the UC1 lights, in %d leaves %s' % (
        len(used), len(targets), targets[:12]))


# UC2 pickups (no weapon pickups: weapons come from the armory) and the UC1
# actors whose spots suit each, best first. A UC1 weapon base becomes ammo
# for its weapon's kind.
PICKUP_SPOTS = {
    'UCPickup_PowerUp_UDamage': ('UDamagePack',),
    'UCPickup_Health_Super': ('SuperHealthPack',),
    'UCPickup_Adrenaline_Super': ('UDamagePack', 'SuperHealthPack', 'AdrenalinePickup'),
    'UCPickup_Health_Medium': ('MiniHealthPack', 'xWeaponBase'),
    'UCPickup_Health_Small': ('MiniHealthPack', 'AdrenalinePickup'),
    'UCPickup_Adrenaline_Small': ('AdrenalinePickup',),
    'UCPickup_Ammo_Energy_Small': ('LinkGunPickup', 'ShockRiflePickup', 'LinkAmmoPickup',
                                   'ShockAmmoPickup'),
    'UCPickup_Ammo_Explosive_Small': ('RocketLauncherPickup', 'FlakCannonPickup', 'MinigunPickup',
                                      'RocketAmmoPickup', 'FlakAmmoPickup', 'MinigunAmmoPickup',
                                      'AssaultAmmoPickup'),
}


def move_pickups(p, dump, m1, offset):
    """The host's pickups to the UC1 map's pickup spots, by kind; the rest
    of the UC1 spots then take what is left; pickups with no spot go far
    below, out of play."""
    acts = json.load(open(os.path.join(dump, 'level', m1, 'actors.json')))
    kinds = {c for v in PICKUP_SPOTS.values() for c in v}
    spots = [a for a in acts if a['cls'] in kinds]
    # a weapon pickup sits on its base: one spot, not two
    spots = [a for a in spots if a['cls'] != 'xWeaponBase' or not any(
        b is not a and b['cls'].endswith('Pickup') and abs(b['Location']['X'] - a['Location']['X']) < 1
        and abs(b['Location']['Y'] - a['Location']['Y']) < 1 for b in spots)]
    free = list(spots)
    order = list(PICKUP_SPOTS)
    host = sorted((a for a in p.exports if p.class_of(a) in PICKUP_SPOTS),
                  key=lambda a: order.index(p.class_of(a)))
    placed, left = [], []
    for a in host:
        want = PICKUP_SPOTS[p.class_of(a)]
        s = next((s for c in want for s in free if s['cls'] == c), None)
        if s is None:
            left.append(a)
            continue
        free.remove(s)
        placed.append((a, s['Location']))
    for a in list(left):
        if free:
            placed.append((a, free.pop(0)['Location']))
            left.remove(a)
    for a, l in placed:
        f, t, r = uc2props.read(p, a['data'])
        set_tag(p, t, 'Location', 10, struct.pack('<3f', l['X'] + offset[0], l['Y'] + offset[1],
                                                  l['Z'] + offset[2]), 'Vector')
        a['data'] = uc2props.write(f, t, r)
    for a in left:
        f, t, r = uc2props.read(p, a['data'])
        set_tag(p, t, 'Location', 10, struct.pack('<3f', 0.0, 0.0, -60000.0), 'Vector')
        a['data'] = uc2props.write(f, t, r)
    print('%d pickups moved to UC1 spots, %d out of play, %d UC1 spots empty'
          % (len(placed), len(left), len(free)))


def model_points(p, model):
    """A Model's points (a brush's, in its own space)."""
    d = p.exports[model - 1]['data']
    f, t, r = uc2props.read(p, d, 0)
    o = len(d) - len(r) + 40
    o += 4 + 12 * struct.unpack_from('<I', d, o)[0]      # vectors
    n = struct.unpack_from('<I', d, o)[0]
    return [struct.unpack_from('<3f', d, o + 4 + 12 * k) for k in range(n)]


def model_box(p, model):
    """A Model's bounding box (min, max), in its own space."""
    d = p.exports[model - 1]['data']
    f, t, r = uc2props.read(p, d, 0)
    b = struct.unpack_from('<6f', d, len(d) - len(r))
    return list(b[:3]), list(b[3:])


def place_sounds(p, game, dump, m1, out, offset, blank):
    """The host's background sounds become UC1's: its AmbientSound actors go
    to UC1's places and their cues, in the map's own sound files, play UC1's
    recordings (uc1sound). Any over are silent; any short are made from
    actors showing one of the `blank` meshes. UC1's sounds come from its game
    folder, beside its dump (UC1_GAME says otherwise); without them the
    host's go silent. The host's other cues (its lifts') stay."""
    amb = [e for e in p.exports if p.class_of(e) == 'AmbientSound']
    tag = lambda e: uc2props.get(p, uc2props.read(p, e['data'])[1], 'AmbientSoundCue')
    cue_of = lambda e: p.name(struct.unpack('<i', bytes(tag(e).value)[:4])[0])
    bank = cue_of(amb[0]).split('.')[0]
    theirs = {cue_of(e).replace('.', '\\') for e in amb}
    paths = [os.path.join(game, 'Sounds', bank + x) for x in ('.xsb', '.xwb')]
    xsb, xwb = (open(x, 'rb').read() for x in paths)
    cues = uc1sound.read_bank(xsb, xwb)
    like = cues[next(n for n in cues if n in theirs and not cues[n][0][11] & 0xA)]
    want = uc1sound.places(dump, m1)
    root = os.environ.get('UC1_GAME') or os.path.join(dump, '..', '..', '..', '..', 'game')
    try:
        uc1 = uc1sound.Uc1Sounds(root)
    except OSError as err:
        print('sounds: UC1\'s not found (%s)' % err)
        want = []
    keep = {n: c for n, c in cues.items() if n not in theirs}
    waves, made, placed = {}, {}, []
    for sound, loc, *how in want:
        key = (sound.upper(), *how)
        if key not in made:
            if key[0] not in waves:
                waves[key[0]] = uc1.adpcm(sound)
            made[key] = 'UC1_%s_%d' % (sound.split('.')[-1], len(made))
            keep[bank + '\\' + made[key]] = uc1sound.cue(like, waves[key[0]], *how)
        placed.append((bank + '.' + made[key], loc))
    if len(placed) > len(amb):
        spare = []
        for e in p.exports:
            if p.class_of(e) == 'StaticMeshActor':
                sm = uc2props.get(p, uc2props.read(p, e['data'])[1], 'StaticMesh')
                if sm and struct.unpack('<i', sm.value)[0] in blank:
                    spare.append(e)
        for e in spare[len(amb) - len(placed):]:
            e['cls'], e['data'] = amb[0]['cls'], amb[0]['data']
            amb.append(e)
    for k, e in enumerate(amb):
        f, t, r = uc2props.read(p, e['data'])
        if k < len(placed):
            name, loc = placed[k]
            c = uc2props.get(p, t, 'AmbientSoundCue')
            c.value = struct.pack('<i', p.name_index(name)) + bytes(c.value)[4:]
            set_tag(p, t, 'Location', 10, struct.pack('<3f', *(loc[j] + offset[j] for j in range(3))), 'Vector')
        else:
            drop_tags(p, t, ('AmbientSoundCue',))
        e['data'] = uc2props.write(f, t, r)
    os.makedirs(os.path.join(out, 'Sounds'), exist_ok=True)
    xsb, xwb = uc1sound.write_bank(xsb, xwb, keep)
    for path, d in zip(paths, (xsb, xwb)):
        with open(os.path.join(out, 'Sounds', os.path.basename(path)), 'wb') as f:
            f.write(d)
    print('sounds: %d of UC1\'s in %d places, %d host cues kept, %d host places silent, %d KB' % (
        len(waves), min(len(placed), len(amb)), len(keep) - len(made), max(0, len(amb) - len(placed)),
        len(xwb) // 1024))


def add_slots(p, uma, pb, slots, actors, meshes, n):
    """n more places for a mesh: copies of the first slot's mesh, actor and
    StaticMeshInstance with resources of their own. The game finds those by
    the objects' names."""
    mi, mesh = slots[0]
    act = actors[mi][0]
    ai = next(i + 1 for i, e in enumerate(p.exports) if e is act)
    f, t, r = uc2props.read(p, act['data'])
    si = struct.unpack('<i', uc2props.get(p, t, 'StaticMeshInstance').value)[0]
    empty = pb.append(EMPTY_PB, 16)
    com = pb.get(mesh + '_0_pb', 1)[0] & 0x7FFFFFFF
    streams, buffers, new = [], [], []
    for k in range(n):
        name, inst = 'clz%d' % k, 'StaticMeshInstance%d' % (9000 + k)
        m2 = uc1nav.clone(p, mi, name)
        s2 = uc1nav.clone(p, si, inst)
        a2 = uc1nav.clone(p, ai, 'StaticMeshActor%d' % (9000 + k))
        f, t, r = uc2props.read(p, act['data'])
        uc2props.get(p, t, 'StaticMesh').value = struct.pack('<i', m2)
        uc2props.get(p, t, 'StaticMeshInstance').value = struct.pack('<i', s2)
        p.exports[a2 - 1]['data'] = uc2props.write(f, t, r)
        streams += [('%s_%s' % (name, x), uma.head('%s_%s' % (mesh, x), 'uma')) for x in ('VS', 'CS', 'AS', 'UV0')]
        streams.append((inst + '_CS', uma.head(p.obj_name(si) + '_CS', 'uma')))
        buffers.append((name + '_0_pb', struct.pack('<4I', com, len(EMPTY_PB), len(EMPTY_PB), empty)))
        slots.append((m2, name))
        meshes.append((m2, name))
        actors[m2] = [p.exports[a2 - 1]]
        new.append(a2)
    uma.add(streams, 'uma')
    pb.add(buffers, 'pb')
    uc1nav.add_actors(p, ai, new)
    print('mesh slots: %d added' % n)


def add_textures(p, tex_xpr, like, n):
    """n more Texture objects: copies of export like, with resources."""
    head = tex_xpr.head(p.obj_name(like), 'tex')
    new = [uc1nav.clone(p, like, 'clt%d' % k) for k in range(n)]
    tex_xpr.add([('clt%d' % k, head) for k in range(n)], 'tex')
    print('texture slots: %d added' % n)
    return new


def start_teams(dump):
    """{player start: team}, 0 red, 1 blue."""
    out = {}
    for line in open(os.path.join(dump, 'properties.jsonl'), encoding='utf8'):
        if '"class": "PlayerStart"' in line[:200]:
            d = json.loads(line)
            out[d['name']] = int(d['props'].get('TeamNumber') or 0)
    return out


def drop_game(p):
    """The host's own game type (deathmatch) off its LevelInfo: the stock
    Capture the Flag maps name none."""
    e = next(e for e in p.exports if p.class_of(e) == 'LevelInfo')
    f, t, r = uc2props.read(p, e['data'])
    t[:] = [x for x in t if isinstance(x, tuple) or p.names[x.name] not in ('DefaultGameType', 'PreCacheGame')]
    e['data'] = uc2props.write(f, t, r)


def import_class(p, package, cls):
    """The (negative) import ref of package.cls, added if missing."""
    names = p.names
    pk = next((-i - 1 for i, m in enumerate(p.imports) if names[m['name']] == package
               and names[m['class_name']] == 'Package'), None)
    if pk is None:
        p.imports.append(dict(class_package=p.name_index('Core'), class_name=p.name_index('Package'),
                              package=0, name=p.name_index(package)))
        pk = -len(p.imports)
    c = next((-i - 1 for i, m in enumerate(p.imports) if names[m['name']] == cls
              and m['package'] == pk), None)
    if c is None:
        p.imports.append(dict(class_package=p.name_index('Core'), class_name=p.name_index('Class'),
                              package=pk, name=p.name_index(cls)))
        c = -len(p.imports)
    return c


LAVA = ('Lava', 'Liquid')


def lava_steps(patches, tris, rise):
    """Boxes no box of which stands more than about rise above the lava in
    it: a patch that slopes (Molten's streams beside the bridge drop 240) is
    cut across the way it falls, each piece as high as its own lava."""
    out = []
    for b in patches:
        pts = []
        for t in tris:
            if not all(b[k] - 1 <= q[k] <= b[k + 3] + 1 for q in t for k in range(3)):
                continue
            n = 12
            pts += [tuple(sum(w * q[k] for w, q in zip((i / n, j / n, (n - i - j) / n), t)) for k in range(3))
                    for i in range(n + 1) for j in range(n + 1 - i)]
        def cut(axis, n):
            w = (b[axis + 3] - b[axis]) / n
            got = []
            for i in range(n):
                lo, hi = b[axis] + i * w, b[axis] + (i + 1) * w
                z = [q[2] for q in pts if lo - 1 <= q[axis] <= hi + 1]
                if z:
                    c = list(b)
                    c[axis], c[axis + 3], c[2], c[5] = lo, hi, min(z), max(z)
                    got.append(c)
            return got
        n = max(1, math.ceil((b[5] - b[2]) / rise))
        if n == 1 or not pts:
            out.append(b)
            continue
        # the way it falls is the one whose pieces are flattest
        out += min((cut(a, n) for a in (0, 1)), key=lambda c: sum(x[5] - x[2] for x in c) / len(c))
    return out


def elbow_room(chunks, at):
    """How near anything solid comes to a character standing at a player
    start, from the knees to the head, up to 100 units."""
    import numpy as np
    best = 100.0
    for _, verts, tris in chunks:
        if not tris:
            continue
        P = np.array([v[0] for v in verts], np.float32) - np.array(at, np.float32)
        T = P[np.array(tris)]
        T = T[(T.min(1) < 100).all(1) & (T.max(1) > -100).all(1)]
        # points all over each near triangle, 8 units apart or closer
        for t in T:
            n = int(max(np.linalg.norm(t[1] - t[0]), np.linalg.norm(t[2] - t[0]), np.linalg.norm(t[2] - t[1])) / 8) + 1
            n = min(n, 100)
            i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1))
            k = i + j <= n
            u, v = i[k][:, None] / n, j[k][:, None] / n
            q = t[0] + u * (t[1] - t[0]) + v * (t[2] - t[0])
            q = q[(q[:, 2] > -15) & (q[:, 2] < 60)]
            if len(q):
                best = min(best, float(np.hypot(q[:, 0], q[:, 1]).min()))
    return best


def kill_box(dump, m1, chunks, offset):
    """UC1's KillZ, which UC2 ignores, as a box under the whole level (only
    where the map uses it: the default, KILLZ_None, is for falls out of it)."""
    for line in open(os.path.join(dump, 'properties.jsonl'), encoding='utf8'):
        if '"class": "LevelInfo"' in line[:200] and line.startswith('{"name": "%s.' % m1):
            q = json.loads(line)['props']
            if q.get('KillZType', 'KILLZ_None') == 'KILLZ_None':
                return None
            z = q['KillZ'] + offset[2]
            pts = [v[0] for _, verts, _ in chunks for v in verts]
            lo = [min(q[k] for q in pts) + offset[k] - 2000 for k in (0, 1)]
            hi = [max(q[k] for q in pts) + offset[k] + 2000 for k in (0, 1)]
            return lo + [z - 1500] + hi + [z]
    return None


def lava_volumes(p, chunks, offset, kill=None):
    """UC1 lava: the host's spare BlockingVolumes become pain-causing
    PhysicsVolumes like the stock pain volumes (UC1_LAVA_CLASS and
    UC1_LAVA_DAMAGE pick others), their box brushes scaled (DrawScale3D)
    over each patch of the UC1 level's lava surfaces, from a little under
    them to 20 units above (UC1_LAVA_ABOVE)."""
    boxes, lava = [], []
    for tex, verts, tris in chunks:
        if not any(k in tex.split('.')[-1] for k in LAVA) or 'Cactus' in tex:
            # (CTF-Lavagiant2's LavaCactus is a tree)
            continue
        for tri in tris:
            ps = [[verts[i][0][k] + offset[k] for k in range(3)] for i in tri]
            lava.append(ps)
            boxes.append([min(q[k] for q in ps) for k in range(3)] + [max(q[k] for q in ps) for k in range(3)])
    # merge overlapping (64 units apart or less) boxes into patches
    merged = True
    while merged:
        merged, out = False, []
        for b in boxes:
            for o in out:
                if all(b[k] <= o[k + 3] + 64 and o[k] <= b[k + 3] + 64 for k in range(3)):
                    for k in range(3):
                        o[k] = min(o[k], b[k]); o[k + 3] = max(o[k + 3], b[k + 3])
                    merged = True
                    break
            else:
                out.append(list(b))
        boxes = out
    vols = [e for e in p.exports if p.class_of(e) == 'BlockingVolume']
    # as fine as the host has volumes for
    for rise in (30, 40, 60, 90, 130, 200, 1e9):
        steps = lava_steps(boxes, lava, rise)
        if len(steps) <= len(vols) - (kill is not None):
            break
    print('lava: %d patches in %d steps of %.0f, %d volumes to use' % (len(boxes), len(steps), rise, len(vols)))
    boxes = steps
    # Stock UC2 pain volumes (DM-DeepCore, DM-Azure, DM-Legacy...) are plain
    # PhysicsVolumes: bPainCausing, DamagePerSec and DamageType an object ref
    # to the class (Engine.fell or Engine.Suicided). Not GamePlay.LavaVolume,
    # a UT2003 leftover: a water volume whose FellLava skeletizes, and UC2
    # has no skeletons (a burning fighter drew as spikes).
    lc = os.environ.get('UC1_LAVA_CLASS', 'Engine.PhysicsVolume').split('.')
    dt = os.environ.get('UC1_LAVA_DAMAGE', 'Engine.fell').split('.')
    cls = import_class(p, lc[0], lc[1])
    dtype = import_class(p, dt[0], dt[1]) if dt[0] else None
    dps = float(os.environ.get('UC1_LAVA_DPS', '60'))
    below = float(os.environ.get('UC1_LAVA_BELOW', '300'))
    # how far above the lava's surface the pain reaches: 90 took in the
    # bridge over the lava by the side rooms (deck 33 above it)
    above = float(os.environ.get('UC1_LAVA_ABOVE', '20'))
    n = 0
    boxes = sorted(boxes, key=lambda b: -(b[3] - b[0]) * (b[4] - b[1]))
    if kill:
        boxes.insert(0, kill)
    for b, e in zip(boxes, vols):
        f, t, r = uc2props.read(p, e['data'])
        brush = struct.unpack('<i', uc2props.get(p, t, 'Brush').value)[0]
        # the brush's own bounding box: its point list keeps stray points the
        # polys don't use (some 262144 units out), which had shrunk volumes
        # to nothing or moved them off the lava
        lo, hi = model_box(p, brush)
        want_lo = [b[0], b[1], b[5] - below]
        want_hi = [b[3], b[4], b[5] + above]
        if b is kill:
            want_lo, want_hi = b[:3], b[3:]
        print('%s %s..%s' % ('fall death box' if b is kill else 'lava patch', ','.join('%.0f' % x for x in want_lo), ','.join('%.0f' % x for x in want_hi)))
        scale = [(want_hi[k] - want_lo[k]) / max(hi[k] - lo[k], 1.0) for k in range(3)]
        drop_tags(p, t, ('Touching', 'MaterialType', 'bBlockActors', 'bBlockPlayers',
                         'bBlockZeroExtentTraces', 'bBlockNonZeroExtentTraces', 'bBlockKarma'))
        # MainScale is the editor's brush builder setting: in the game a brush
        # keeps its built size, scaled only by DrawScale3D
        set_tag(p, t, 'DrawScale3D', 10, struct.pack('<3f', *scale), 'Vector')
        set_tag(p, t, 'PrePivot', 10, struct.pack('<3f', *[(lo[k] + hi[k]) / 2 for k in range(3)]), 'Vector')
        set_tag(p, t, 'Location', 10, struct.pack('<3f', *[(want_lo[k] + want_hi[k]) / 2 for k in range(3)]),
                'Vector')
        set_tag(p, t, 'bPainCausing', 3, True)
        set_tag(p, t, 'DamagePerSec', 4, struct.pack('<f', 2000.0 if b is kill else dps))
        if dtype is not None:
            set_tag(p, t, 'DamageType', 5, struct.pack('<i', dtype))
        # an orange view fog with the camera in the lava
        fog = [float(x) for x in os.environ.get('UC1_LAVA_FOG', '0.6,0.18,0.02').split(',')]
        if b is not kill:
            set_tag(p, t, 'ViewFog', 10, struct.pack('<3f', *fog), 'Vector')
        # the script state frame names the class twice (Node, StateNode):
        # left as BlockingVolume, the old class's script runs
        f = struct.pack('<2i', cls, cls) + bytes(f[8:])
        e['data'] = uc2props.write(f, t, r)
        e['cls'] = cls
        n += 1
    print('lava: %d boxes, %d %ss, %s' % (len(boxes), n, lc[1], '.'.join(dt)))


def mover_material(p, i, ti, cls, settings):
    """Shader export i becomes a TexPanner or TexOscillator over material ti."""
    e = p.exports[i - 1]
    f, t, r = uc2props.read(p, e['data'], 0)
    t[:] = [x for x in t if isinstance(x, tuple)]
    e['cls'] = import_class(p, 'Engine', cls)
    for k, v in settings:
        if isinstance(v, tuple):
            set_tag(p, t, k, 10, struct.pack('<3i', *(int(x) for x in v)), 'Rotator')
        else:
            set_tag(p, t, k, 4, struct.pack('<f', v))
    set_tag(p, t, 'Material', 5, struct.pack('<i', ti))
    e['data'] = uc2props.write(f, t, r)
    return i


def scaler_material(p, i, ti, settings, size, template):
    """Shader export i becomes a TexScaler over texture ti (size pixels). The
    game does not work its matrix out: it draws with the saved M (left out,
    every point takes the picture's corner). template: a stock TexScaler's
    M, four planes of W, X, Y, Z as tagged floats."""
    mover_material(p, i, ti, 'TexScaler', settings)
    k = dict(settings)
    row = [[1 / (k.get('UScale') or 1), 0, 0, 0], [0, 1 / (k.get('VScale') or 1), 0, 0],
           [k.get('UOffset', 0) / size[0], k.get('VOffset', 0) / size[1], 1, 0], [0, 0, 0, 1]]
    assert template and len(template) == 4 * 56 + 5
    m = bytearray(template)
    for a in range(4):
        for b, axis in enumerate((3, 0, 1, 2)):
            struct.pack_into('<f', m, 56 * a + 11 + 10 * b + 6, row[a][axis])
    e = p.exports[i - 1]
    f, t, r = uc2props.read(p, e['data'], 0)
    set_tag(p, t, 'M', 10, bytes(m), 'Matrix')
    e['data'] = uc2props.write(f, t, r)
    return i


def host_fluid(p):
    """The host's FluidSurfaceInfo and what draws it (export numbers): its
    skin, a Shader whose Diffuse leads to a TexEnvMap over a Cubemap, and
    whose Opacity is a texture; None if it has no such water."""
    def prop(i, name):
        f, t, r = uc2props.read(p, p.exports[i - 1]['data'],
                                None if p.class_of(p.exports[i - 1]) == 'FluidSurfaceInfo' else 0)
        v = uc2props.get(p, t, name)
        return struct.unpack('<i', bytes(v.value)[-4:])[0] if v is not None else 0
    for i, e in enumerate(p.exports):
        if p.class_of(e) != 'FluidSurfaceInfo':
            continue
        skin = prop(i + 1, 'Skins')
        if skin <= 0 or p.class_of(p.exports[skin - 1]) != 'Shader':
            continue
        env, opacity = prop(skin, 'Diffuse'), prop(skin, 'Opacity')
        if env > 0 and p.class_of(p.exports[env - 1]) == 'Combiner':
            env = prop(env, 'Material1')
        cube = prop(env, 'Material') if env > 0 and p.class_of(p.exports[env - 1]) == 'TexEnvMap' else 0
        if cube > 0 and opacity > 0:
            return dict(info=i + 1, skin=skin, env=env, cube=cube, opacity=opacity)
    return None


def place_fluid(p, lv, fluid, tex_xpr, cache, offset, leaf, shaders):
    """The UC1 water sheet on the host's FluidSurfaceInfo: UC1's grid, speed,
    damping and noise, its opacity texture, and its cubemap's faces in the
    host's (one cube resource: six faces, each with its mips, 128-aligned).
    A scaled opacity goes through a TexScaler, made from a spare Shader."""
    from PIL import Image
    s = lv.sheet
    name = p.name(p.exports[fluid['cube'] - 1]['name'])
    com, off, lock, fmt, sz = tex_xpr.get(name, 5)
    size, mips = 1 << (fmt >> 20 & 15), fmt >> 16 & 15
    alpha = (fmt >> 8 & 0xFF) == 0x0F
    data = b''
    for face in s['faces']:
        im = Image.open(os.path.join(lv.out, face)).convert('RGBA' if alpha else 'RGB')
        for k in range(mips):
            n = max(1, size >> k)
            data += bcn.encode(im.resize((n, n), Image.BICUBIC if n >= im.size[0] else Image.BOX))
        data += bytes(-len(data) % 128)
    tex_xpr.set(name, [com, tex_xpr.append(data, 128), lock, fmt, sz])
    w, h, m, xfmt, ufmt, data = uc2tex.read_dds(lv.dds(s['opacity'], cache))
    write_texture(p, tex_xpr, fluid['opacity'], w, h, m, xfmt, ufmt, data)
    e = p.exports[fluid['skin'] - 1]
    f, t, r = uc2props.read(p, e['data'], 0)
    opacity = fluid['opacity']
    matrix = None
    for x in p.exports:
        if p.class_of(x) == 'TexScaler' and not matrix:
            v = uc2props.get(p, uc2props.read(p, x['data'], 0)[1], 'M')
            matrix = v and bytes(v.value)
    if s.get('scale'):
        opacity = scaler_material(p, shaders.pop(), opacity, s['scale'], (w, h), matrix)
    set_tag(p, t, 'Diffuse', 5, struct.pack('<i', fluid['env']))
    set_tag(p, t, 'Opacity', 5, struct.pack('<i', opacity))
    e['data'] = uc2props.write(f, t, r)

    e = p.exports[fluid['info'] - 1]
    f, t, r = uc2props.read(p, e['data'])
    pr = s['props']
    loc = [s['loc'][k] + offset[k] for k in range(3)]
    grid = float(os.environ.get('UC1_FLUID_GRID', '1'))       # coarser: 2 is twice the spacing
    sp = pr.get('FluidGridSpacing', 24.0) * grid
    nx, ny = (int((pr.get(k, 2) - 1) / grid + 0.5) + 1 for k in ('FluidXSize', 'FluidYSize'))
    drop_tags(p, t, ('Rotation', 'AmbientGlow', 'DetailLevel', 'ShootEffect', 'TouchEffect'))
    set_tag(p, t, 'FluidGridType', 1, bytes([0 if pr.get('FluidGridType') == 'FGT_Square' else 1]))
    set_tag(p, t, 'FluidGridSpacing', 4, struct.pack('<f', sp))
    set_tag(p, t, 'FluidXSize', 2, struct.pack('<i', nx))
    set_tag(p, t, 'FluidYSize', 2, struct.pack('<i', ny))
    for k in ('FluidHeightScale', 'FluidSpeed', 'FluidDamping', 'FluidNoiseFrequency', 'UTiles', 'VTiles',
              'UOffset', 'VOffset', 'AlphaCurveScale', 'AlphaHeightScale', 'RippleVelocityFactor',
              'WarmUpTime', 'UpdateRate', 'CullDistance'):
        if pr.get(k) is not None:
            set_tag(p, t, k, 4, struct.pack('<f', pr[k]))
    if pr.get('AlphaMax') is not None:
        set_tag(p, t, 'AlphaMax', 1, bytes([pr['AlphaMax']]))
    color = int(os.environ.get('UC1_FLUID_COLOR', '0xFFFFFFFF'), 16)
    set_tag(p, t, 'FluidColor', 10, struct.pack('<I', color), 'Color')
    ns = uc2props.get(p, t, 'FluidNoiseStrength')
    lo, hi = (pr['FluidNoiseStrength'][k] * float(os.environ.get('UC1_FLUID_NOISE', '1.3'))
              for k in ('Min', 'Max'))
    v = bytearray(ns.value)                  # a Range as tags: name, info, float, ...
    struct.pack_into('<f', v, 6, lo)
    struct.pack_into('<f', v, 16, hi)
    ns.value = bytes(v)
    set_tag(p, t, 'Location', 10, struct.pack('<3f', *loc), 'Vector')
    z = leaf or bsp_leaves(p, [loc])[0]
    g = uc2props.get(p, t, 'Region')
    v = bytearray(g.value)
    struct.pack_into('<i', v, 6, bsp_zone_refs(p)[z[0]])
    struct.pack_into('<i', v, 16, z[1])
    v[26] = z[0]
    g.value = bytes(v)
    e['data'] = uc2props.write(f, t, r)
    # the host's ripple maker is somewhere else on the map
    for e in p.exports:
        if p.class_of(e) == 'FluidSurfaceOscillator':
            f, t, r = uc2props.read(p, e['data'])
            set_tag(p, t, 'Strength', 4, struct.pack('<f', 0.0))
            e['data'] = uc2props.write(f, t, r)
    print('water %s: %d x %d points %.0f apart at %s, on %s' % (
        s['name'], nx, ny, sp, ','.join('%.0f' % x for x in loc), p.obj_name(fluid['info'])))


def blend_shader(p, i, ti, blend, two, vcol=0):
    """Shader export i draws texture export ti see-through: by its alpha
    (Opacity), or added to what is behind it (OutputBlending Translucent) or
    multiplied with it (Modulate)."""
    e = p.exports[i - 1]
    f, t, r = uc2props.read(p, e['data'], 0)
    t[:] = [x for x in t if isinstance(x, tuple)]
    set_tag(p, t, 'Diffuse', 5, struct.pack('<i', ti))
    if blend == 'alpha':
        set_tag(p, t, 'Opacity', 5, struct.pack('<i', ti))
    elif blend == 'lit':
        # full bright where its alpha is
        set_tag(p, t, 'SelfIllumination', 5, struct.pack('<i', ti))
        set_tag(p, t, 'SelfIlluminationMask', 5, struct.pack('<i', ti))
    elif blend == 'vcol':
        set_tag(p, t, 'Opacity', 5, struct.pack('<i', vcol))
    else:
        set_tag(p, t, 'OutputBlending', 1, bytes([2 if blend == 'mod' else 3]))
    if two:
        set_tag(p, t, 'TwoSided', 3, True)
    e['data'] = uc2props.write(f, t, r)
    return i


def place_coronas(p, glows, tex_slot, offset, region):
    """UC1's light glows as Lights of their own that shed none: UC2 draws a
    Light with bCorona the same way, and has a couple in Acid Rain."""
    first = next(i + 1 for i, e in enumerate(p.exports) if p.class_of(e) == 'Light')
    new = []
    for k, (at, tex, q) in enumerate(glows):
        i = uc1nav.clone(p, first, 'Light%d' % (5000 + k))
        e = p.exports[i - 1]
        f, t, r = uc2props.read(p, e['data'])
        keep = ('Level', 'Tag', 'PhysicsVolume', 'Region', 'AffectType')
        t[:] = [x for x in t if isinstance(x, tuple) or p.names[x.name] in keep]
        uc2props.get(p, t, 'Region').value = region
        set_tag(p, t, 'bCorona', 3, True)
        for name, v in (('MinCoronaSize', q.get('MinCoronaSize', 0)), ('MaxCoronaSize', q.get('MaxCoronaSize', 1000)),
                        ('DrawScale', q.get('DrawScale', 1)), ('LightBrightness', 0), ('LightRadius', 1e6)):
            set_tag(p, t, name, 4, struct.pack('<f', v))
        for name in ('LightHue', 'LightSaturation'):
            set_tag(p, t, name, 1, bytes([int(q.get(name, 0)) & 255]))
        set_tag(p, t, 'Location', 10, struct.pack('<3f', *[at[j] + offset[j] for j in range(3)]), 'Vector')
        set_tag(p, t, 'Skins', 9, struct.pack('<2i', 1, tex_slot[tex]))
        set_tag(p, t, 'Style', 1, bytes([3]))
        e['data'] = uc2props.write(f, t, r)
        new.append(i)
    uc1nav.add_actors(p, first, new)
    print('light glows: %d, pictures %s' % (len(new), ', '.join(sorted({g[1].split('.')[-1] for g in glows}))))


def place_emitters(p, fx, tex_slot, offset):
    """UC1's xEmitters as UC2 SpriteEmitters on the host's Emitter actors.
    An actor holds several, each at its own StartLocationOffset, so close
    emitters share one when there are more than the host has. The host's own
    SpriteEmitters are rewritten, then new exports added. An emitter that is
    off longer than on, alone on its actor, puffs: it lets its particles out
    once and the actor resets it. The others run all the time at a lower rate."""
    host = [i + 1 for i, e in enumerate(p.exports) if p.class_of(e) == 'Emitter']
    groups = [[x] for x in fx]
    mid = lambda g: [sum(x[1][k] for x in g) / len(g) for k in range(3)]
    while len(groups) > len(host):
        a, b = min(((i, j) for i in range(len(groups)) for j in range(i)),
                   key=lambda ij: math.dist(mid(groups[ij[0]]), mid(groups[ij[1]])))
        groups[b] += groups.pop(a)
    subs = [i + 1 for i, e in enumerate(p.exports) if p.class_of(e) == 'SpriteEmitter']
    if not subs:
        return
    model = dict(p.exports[subs[0] - 1])
    none = lambda: ('None', 1, p.name_index('None'))

    def tags(items):
        t = [none()]
        for name, type_, value, st in items:
            set_tag(p, t, name, type_, value, st)
        return t
    fl = lambda v: struct.pack('<f', v)
    rng = lambda a, b: uc2props.write(b'', tags([('Min', 4, fl(min(a, b)), None), ('Max', 4, fl(max(a, b)), None)]))
    vrng = lambda r: uc2props.write(b'', tags([(c, 10, rng(*r[k]), 'Range') for k, c in enumerate('XYZ')]))
    most = float(os.environ.get('UC1_FX_MAX', '100'))
    n = 0
    for g, i in zip(groups, host):
        loc = [mid(g)[k] + offset[k] for k in range(3)]
        mine = []
        for name, at, rot, pr, tex in g:
            life = sorted(pr['mLifeRange'])
            on, off = sum(pr['mRegenOnTime']) / 2, sum(pr['mRegenOffTime']) / 2
            duty = on / (on + off) if on and off else 1.0
            puff = len(g) == 1 and duty < 0.5
            rate = sum(pr['mRegenRange']) / 2 * (1.0 if puff else max(duty, 0.5))
            # as many as are alive at once, at most UC1_FX_MAX an emitter
            count = max(2, min(most, pr.get('mMaxParticles') or most, rate * sum(life) / 2))
            if puff:
                count = max(2, min(most, rate * on))
            speed = sorted(pr['mSpeedRange'])
            dev = vec3(pr.get('mDirDev'))
            vel = [sorted((rot[0][k] * speed[0], rot[0][k] * speed[1])) for k in range(3)]
            vel = [(v[0] - dev[k] * speed[1], v[1] + dev[k] * speed[1]) for k, v in enumerate(vel)]
            pos = vec3(pr.get('mPosDev'))
            # UC1 draws a particle at its size times the actor's DrawScale
            size = [s * SPRITE * pr.get('DrawScale', 1.0) for s in sorted(pr['mSizeRange'])]
            ms = sum(pr['mSizeRange']) / 2
            grow = max(0.05, (ms + pr.get('mGrowthRate', 0) * sum(life) / 2) / ms)
            alpha = pr.get('Style') == 'STY_Alpha'
            # added sprites take their strength from their colour, not Opacity
            dim = 1.0 if alpha else FX_FLAME if pr.get('Style') == 'STY_Additive' else FX_SMOKE
            col = [int(sum(c[k] for c in pr['mColorRange']) / 2 * dim) for k in 'BGR'] + [255]
            mean = sum(life) / 2
            drag = max(0.0, pr.get('mAirResistance') or 0.0)
            scale = lambda rt, rs: uc2props.write(b'', tags([('RelativeTime', 4, fl(rt), None),
                                                            ('RelativeSize', 4, fl(rs), None)]))
            tint = lambda rt: uc2props.write(b'', tags([('RelativeTime', 4, fl(rt), None),
                                                       ('Color', 10, bytes(col), 'Color')]))
            items = [
                ('UseColorScale', 3, True, None), ('FadeOut', 3, True, None), ('FadeIn', 3, True, None),
                ('UniformSize', 3, True, None), ('bIsInstanced', 3, True, None),
                ('UseSizeScale', 3, True, None), ('UseRegularSizeScale', 3, False, None),
                ('Acceleration', 10, struct.pack('<3f', 0, 0, -FX_GRAVITY * sum(pr['mMassRange']) / 2), 'Vector'),
                ('ColorScale', 9, struct.pack('<i', 2) + tint(0.0) + tint(1.0), None),
                ('FadeOutStartTime', 4, fl(mean * 0.5), None),
                ('FadeInEndTime', 4, fl(mean * max(0.1, pr.get('mAttenKa') or 0.2)), None),
                ('Opacity', 4, fl(0.4 if alpha else 1.0), None),
                ('MaxParticles', 2, struct.pack('<i', int(count)), None),
                ('StartLocationOffset', 10, struct.pack('<3f', *[at[k] + offset[k] - loc[k] for k in range(3)]),
                 'Vector'),
                ('StartLocationRange', 10, vrng([(-pos[k], pos[k]) for k in range(3)]), 'RangeVector'),
                ('SizeScale', 9, struct.pack('<i', 2) + scale(0.0, 1.0) + scale(1.0, grow), None),
                ('StartSizeRange', 10, vrng([size] * 3), 'RangeVector'),
                ('DrawStyle', 1, bytes([1 if alpha else 3]), None),
                ('Texture', 5, struct.pack('<i', tex_slot[tex]), None),
                ('LifetimeRange', 10, rng(*life), 'Range'),
                ('StartVelocityRange', 10, vrng(vel), 'RangeVector'),
                ('VelocityLossRange', 10, vrng([(drag, drag)] * 3), 'RangeVector'),
            ]
            # UC1 draws a sprite as a diamond: an eighth of a turn from UC2's
            turn = (0, 1) if pr.get('mRandOrient') else (FX_TURN, FX_TURN)
            items += [('SpinParticles', 3, True, None),
                      ('StartSpinRange', 10, vrng([turn, (0, 0), (0, 0)]), 'RangeVector')]
            cols, rows = pr.get('mNumTileColumns') or 1, pr.get('mNumTileRows') or 1
            if cols * rows > 1:
                items += [('TextureUSubdivisions', 2, struct.pack('<i', cols), None),
                          ('TextureVSubdivisions', 2, struct.pack('<i', rows), None),
                          ('UseRandomSubdivision', 3, True, None)]
            if puff:
                items += [('RespawnDeadParticles', 3, False, None),
                          ('AutomaticInitialSpawning', 3, False, None),
                          ('InitialParticlesPerSecond', 4, fl(rate), None)]
                cycle = (min(pr['mRegenOnTime']) + min(pr['mRegenOffTime']),
                         max(pr['mRegenOnTime']) + max(pr['mRegenOffTime']))
            data = uc2props.write(b'', tags(items))
            if n < len(subs):
                k = subs[n]
                p.exports[k - 1]['data'] = data
            else:
                e = {q: v for q, v in model.items() if q not in ('orig', 'off')}
                e.update(name=p.name_index('SpriteEmitter%d' % (100 + n)), data=data)
                p.exports.append(e)
                k = len(p.exports)
            mine.append(k)
            n += 1
        e = p.exports[i - 1]
        f, t, r = uc2props.read(p, e['data'])
        drop_tags(p, t, ('Rotation', 'DrawScale3D', 'DetailLevel', 'AutoDestroy', 'AutoReset',
                         'TimeTillResetRange', 'bDirectional'))
        if puff:                        # the group's one emitter
            set_tag(p, t, 'AutoReset', 3, True)
            set_tag(p, t, 'TimeTillResetRange', 10, rng(*cycle), 'Range')
        set_tag(p, t, 'Emitters', 9, struct.pack('<i%di' % len(mine), len(mine), *mine))
        set_tag(p, t, 'Location', 10, struct.pack('<3f', *loc), 'Vector')
        (zone, leaf), = bsp_leaves(p, [loc])
        reg = uc2props.get(p, t, 'Region')
        if reg is not None and leaf >= 0:
            v = bytearray(reg.value)
            struct.pack_into('<i', v, 16, leaf)
            struct.pack_into('<i', v, 6, bsp_zone_refs(p)[zone])
            v[26] = zone
            reg.value = bytes(v)
        e['data'] = uc2props.write(f, t, r)
    # the host's other emitters (its clouds and sparks) go far below
    for i in host[len(groups):]:
        e = p.exports[i - 1]
        f, t, r = uc2props.read(p, e['data'])
        set_tag(p, t, 'Location', 10, struct.pack('<3f', 0.0, 0.0, -200000.0), 'Vector')
        e['data'] = uc2props.write(f, t, r)
    print('emitters: %d on %d host actors' % (n, len(groups)))


def vec3(d):
    return uc1level.vec(d)


# UC1's size is a sprite's middle to its corner, UC2's middle to edge. The
# strengths are matched by eye to UC1 from the same places (2026-12-25).
SPRITE = float(os.environ.get('UC1_FX_SIZE', '0.707'))
# a particle of mass 1 falls at this: fitted to how far the dump's oldest
# particles had fallen (Molten's drips, Gael's water and steam)
FX_GRAVITY = float(os.environ.get('UC1_FX_GRAVITY', '280'))
FX_TURN = float(os.environ.get('UC1_FX_TURN', '-0.125'))
FX_SMOKE = float(os.environ.get('UC1_FX_SMOKE', '0.5'))
FX_FLAME = float(os.environ.get('UC1_FX_FLAME', '0.5'))


def place_lifts(p, lv, lifts, slots, actors, spare, uma, pb, tex_xpr, tex_slot, tex_done,
                cache, offset, spare_cs):
    """UC1's lifts on the host's movers: each takes a free mesh slot for its
    shape and one of the host's movers, those with a LiftCenter (bots ride
    them) first. Sets l['mover'] on each lift placed; returns the colour
    stream names they use."""
    marked = {}
    for e in p.exports:
        if p.class_of(e) == 'LiftCenter':
            f, t, r = uc2props.read(p, e['data'])
            marked[struct.unpack('<i', uc2props.get(p, t, 'MyLift').value)[0]] = 1
    movers = []
    for i, e in enumerate(p.exports):
        if p.class_of(e) == 'Mover':
            f, t, r = uc2props.read(p, e['data'])
            if uc2props.get(p, t, 'StaticMeshInstance'):
                movers.append(i + 1)
    movers.sort(key=lambda i: i not in marked)
    stand = None                    # the InitialState the host's lifts have
    for i in movers:
        f, t, r = uc2props.read(p, p.exports[i - 1]['data'])
        s = uc2props.get(p, t, 'InitialState')
        if i in marked and s:
            stand = bytes(s.value)
    names = []
    for l, i, (mi, mesh) in zip(lifts, movers, slots):
        loc = tuple(l['loc'][k] + offset[k] for k in range(3))
        # the shape, about the mover's place at its first key
        lverts = [(tuple(v[0][k] - l['loc'][k] for k in range(3)), v[1], v[2]) for v in l['verts']]
        tris = l['tris']
        e = p.exports[mi - 1]
        f, t, r = uc2props.read(p, e['data'], 0)
        o = len(e['data']) - len(r)
        e['data'], (lo, hi, c, ext, rad), _ = uc2mesh.patch_body(e['data'], o, lverts, tris)
        ctris = [(a, c_, b) for a, b, c_ in tris] if os.environ.get('UC1_FLIP', '1') == '1' else tris
        ctris = [t_ for t_ in ctris if tri_area(lverts, t_) >= 0.01]
        e['data'] = uc2mesh.set_collision(e['data'], o, uc2mesh.collision(lverts, ctris))
        vs, cs, as_, uv = uc2mesh.streams(lverts, c, ext)
        n = len(lverts)
        for suffix, d in (('VS', vs), ('CS', cs), ('AS', as_), ('UV0', uv)):
            uma.set('%s_%s' % (mesh, suffix), [n, uma.append(d, 4)])
        white = uma.append(uc1level.bake_light(lv, l['verts'], float(os.environ.get('UC1_LIGHT', '1.0'))), 4)
        buf = uc2mesh.pushbuffer(tris)
        com = pb.get(mesh + '_0_pb', 4)[0] & 0x7FFFFFFF
        pb.set(mesh + '_0_pb', [com, len(buf), len(buf), pb.append(buf, 16)])
        # the slot's own actors show the empty mesh; the first one's
        # instance (made for this mesh) goes to the mover, and its for it
        me = p.exports[i - 1]
        fm, tm, rm = uc2props.read(p, me['data'])
        mine = uc2props.get(p, tm, 'StaticMeshInstance')
        for k, a in enumerate(actors[mi]):
            fa, ta, ra = uc2props.read(p, a['data'])
            si = uc2props.get(p, ta, 'StaticMeshInstance')
            if k == 0:
                si.value, mine.value = mine.value, si.value
                names.append(p.obj_name(struct.unpack('<i', mine.value)[0]) + '_CS')
                uma.set(names[-1], [n, white])
            nm = p.obj_name(struct.unpack('<i', si.value)[0]) + '_CS'
            if nm in uma.res:
                uma.set(nm, list(spare_cs))
            uc2props.get(p, ta, 'StaticMesh').value = struct.pack('<i', spare)
            a['data'] = uc2props.write(fa, ta, ra)
        uc2props.get(p, tm, 'StaticMesh').value = struct.pack('<i', mi)
        drop_tags(p, tm, ('DrawScale', 'DrawScale3D', 'PrePivot', 'Physics', 'RotationRate', 'bFixedRotationDir',
                          'bAlwaysRotate', 'bIgnoreEncroachers', 'bCollideActors', 'bBlockActors',
                          'bBlockPlayers', 'MoverEncroachType', 'AmbientGlow', 'DetailLevel', 'Touching',
                          'bDynamicLightMover', 'bSpecialLit', 'DelayTime'))
        zero = struct.pack('<3i', 0, 0, 0)
        for key in ('Rotation', 'BaseRot'):
            set_tag(p, tm, key, 10, zero, 'Rotator')
        for key in ('Location', 'BasePos'):
            set_tag(p, tm, key, 10, struct.pack('<3f', *loc), 'Vector')
        set_tag(p, tm, 'MoveTime', 4, struct.pack('<f', l['time']))
        set_tag(p, tm, 'StayOpenTime', 4, struct.pack('<f', l['stay']))
        if stand:
            set_tag(p, tm, 'InitialState', 6, stand)
        key = uc2props.get(p, tm, 'KeyPos')
        if key is None:
            set_tag(p, tm, 'KeyPos', 10, bytes(12), 'Vector')
            key = uc2props.get(p, tm, 'KeyPos')
            key.index = 1
        key.value = struct.pack('<3f', *l['move'])
        me['data'] = uc2props.write(fm, tm, rm)
        ti, tex = tex_slot[l['tex']], l['tex']
        w, h, mips, xfmt, ufmt, data = uc2tex.read_dds(lv.dds(tex, cache, OPAQUE))
        if tex not in tex_done:
            tex_done.add(tex)
            write_texture(p, tex_xpr, ti, w, h, mips, xfmt, ufmt, data)
        set_material(p, e, ti)
        l['mover'] = i
        print('lift %s: %s on %s, %d tris, %s, at %s, moves %s in %g s%s' % (
            l['name'], mesh, p.name(me['name']), len(tris), tex, ','.join('%.0f' % x for x in loc),
            ','.join('%.0f' % x for x in l['move']), l['time'], '' if i in marked else ' (no bot points)'))
    if len(names) < len(lifts):
        print('lifts: %d of %d placed' % (len(names), len(lifts)))
    return names


def set_material(p, e, ti):
    """A single-section mesh export's material becomes texture export ti."""
    f, t, r = uc2props.read(p, e['data'], 0)
    mt = uc2props.get(p, t, 'Materials')
    v = bytearray(mt.value)
    k = v.index(struct.pack('<i', p.name_index('Material')) + b'\x25')
    struct.pack_into('<i', v, k + 5, ti)
    mt.value = bytes(v)
    e['data'] = uc2props.write(f, t, r)


def open_host(p, used, sky, lifts=()):
    """Take the host's own collision away: its other meshes', its BSP's, its
    volumes', terrain's, water's and movers'."""
    n = 0
    for i, e in enumerate(p.exports):
        if p.class_of(e) == 'StaticMesh' and i + 1 not in used and i + 1 not in sky:
            f, t, r = uc2props.read(p, e['data'], 0)
            e['data'] = uc2mesh.set_collision(e['data'], len(e['data']) - len(r),
                                              uc2mesh.empty_collision())
            n += 1
    # The BSP: the engine finds a point's zone, and whether it is solid, by
    # walking the node tree from node 0. Node 0 gets a plane every point is
    # in front of and no children, so every point is in its front leaf: open
    # space in the main zone. (82-byte nodes after the vectors and points;
    # children as doubled i16s at 31, zones in bytes 51/52 and 69/70, leaves
    # as i16s at 72/74.)
    if os.environ.get('UC1_BSP_OPEN', '1') != '1':
        model = None
    else:
        model = max((e for e in p.exports if p.class_of(e) == 'Model'),
                    key=lambda e: len(e['data']))
    nodes = zone = 0
    leaf = None
    if model is not None and os.environ.get('UC1_BSP_MODE', 'nocsg') == 'nocsg':
        leaf = nocsg(p, model)
        model = None
    while model is not None:
        d = bytearray(model['data'])
        f, t, r = uc2props.read(p, bytes(d), 0)
        o = len(d) - len(r) + 40                     # bounding box + sphere
        o += 4 + 12 * struct.unpack_from('<I', d, o)[0]      # vectors
        o += 4 + 12 * struct.unpack_from('<I', d, o)[0]      # points
        nodes = struct.unpack_from('<I', d, o)[0]
        root = o + 4
        zone = d[root + 52]
        # its leaf: the one most actors in that zone are in (a leaf of -1
        # puts the camera outside the world and nothing draws)
        leaves = {}
        for a in p.exports:
            try:
                fa, ta, ra = uc2props.read(p, a['data'])
            except Exception:
                continue
            g = uc2props.get(p, ta, 'Region')
            if g is not None:
                v = bytes(g.value)
                if v[26] == zone:
                    lf = struct.unpack_from('<i', v, 16)[0]
                    leaves[lf] = leaves.get(lf, 0) + 1
        leaf = max((k for k in leaves if k >= 0), key=leaves.get)
        if os.environ.get('UC1_ROOT_LEAF'):
            leaf = int(os.environ['UC1_ROOT_LEAF'])
        struct.pack_into('<4f', d, root, 0.0, 0.0, 1.0, -1.0e6)
        struct.pack_into('<6h', d, root + 31, *([-1] * 6))
        d[root + 51] = d[root + 52] = d[root + 69] = d[root + 70] = zone
        struct.pack_into('<2h', d, root + 72, leaf, leaf)
        # and bounds round everything: the renderer culls the tree by them
        struct.pack_into('<4f', d, root + 53, 0.0, 0.0, 0.0, 1.0e7)
        rb = struct.unpack_from('<h', d, root + 49)[0]
        q = root + 82 * nodes
        q += 4 + 52 * struct.unpack_from('<I', d, q)[0]           # surfs
        q += 4 + 8 * struct.unpack_from('<I', d, q)[0]            # verts
        q += 4                                                    # shared sides
        q += 4 + 4 * struct.unpack_from('<I', d, q)[0]            # zones
        q += 4                                                    # polys
        nb = struct.unpack_from('<I', d, q)[0]
        if 0 <= rb < nb:
            struct.pack_into('<6f', d, q + 4 + 24 * rb, -1e6, -1e6, -1e6, 1e6, 1e6, 1e6)
        # static actors keep the Region they were saved with: all of them
        # into that leaf, or the ones elsewhere are never drawn
        zone_ref = None
        for a in p.exports:
            try:
                fa, ta, ra = uc2props.read(p, a['data'])
            except Exception:
                continue
            g = uc2props.get(p, ta, 'Region')
            if g is not None and bytes(g.value)[26] == zone:
                zone_ref = bytes(g.value)[6:10]
                break
        for a in p.exports:
            try:
                fa, ta, ra = uc2props.read(p, a['data'])
            except Exception:
                continue
            g = uc2props.get(p, ta, 'Region')
            if g is not None:
                v = bytearray(g.value)
                v[6:10] = zone_ref
                struct.pack_into('<i', v, 16, leaf)
                v[26] = zone
                g.value = bytes(v)
                a['data'] = uc2props.write(fa, ta, ra)
        model['data'] = bytes(d)
        break
    # volumes, terrain, water and movers go far below (not the UC1 lifts)
    moved = 0
    for i, e in enumerate(p.exports):
        c = p.class_of(e)
        if i + 1 in lifts:
            continue
        if c == 'TerrainInfo':
            # moving it leaves its sectors (drawing and collision) in place
            f, t, r = uc2props.read(p, e['data'])
            for flag in ('bBlockActors', 'bBlockPlayers', 'bBlockZeroExtentTraces',
                         'bBlockNonZeroExtentTraces'):
                set_tag(p, t, flag, 3, False)
            e['data'] = uc2props.write(f, t, r)
            continue
        if c in ('BlockingVolume', 'Volume', 'FluidSurfaceInfo', 'Mover'):
            f, t, r = uc2props.read(p, e['data'])
            for key in ('Location', 'BasePos'):
                g = uc2props.get(p, t, key)
                if g is not None:
                    x, y, z = struct.unpack('<3f', g.value)
                    g.value = struct.pack('<3f', x, y, z - 200000.0)
            e['data'] = uc2props.write(f, t, r)
            moved += 1
    print('host collision off: %d meshes, BSP root of %d nodes open (zone %d leaf %s), '
          '%d actors moved' % (n, nodes, zone, leaf if model else '-', moved))


def nocsg(p, model):
    """Keep the host's BSP for zones and drawing but take its solidity away.
    A line check only turns solid at a CSG node (one without NF_NotCsg,
    bit 0 of the flags), starting from RootOutside: every node gets the bit
    and RootOutside is set. Solid space (zone 0) gets the main zone, or the
    engine kills a pawn there as fallen out of the world; its leaf stays -1
    (giving it a real leaf, UC1_SOLID_FILL=1, stops much of the level
    drawing). UC1_ZONE_MERGE=1 also folds the side zones into the main one."""
    d = bytearray(model['data'])
    f, t, r = uc2props.read(p, bytes(d), 0)
    o = len(d) - len(r) + 40
    o += 4 + 12 * struct.unpack_from('<I', d, o)[0]      # vectors
    o += 4 + 12 * struct.unpack_from('<I', d, o)[0]      # points
    nodes = struct.unpack_from('<I', d, o)[0]
    base = o + 4
    zone = d[base + 52]
    # the leaf most actors of that zone are in
    leaves = {}
    for a in p.exports:
        try:
            fa, ta, ra = uc2props.read(p, a['data'])
        except Exception:
            continue
        g = uc2props.get(p, ta, 'Region')
        if g is not None and bytes(g.value)[26] == zone:
            lf = struct.unpack_from('<i', bytes(g.value), 16)[0]
            leaves[lf] = leaves.get(lf, 0) + 1
    leaf = int(os.environ.get('UC1_SOLID_LEAF', getattr(p, 'main_leaf', None)
                              or max((k for k in leaves if k >= 0), key=leaves.get)))
    # every zone but the sky's becomes the main one: a slot in a side zone is
    # otherwise drawn only when that zone's portals are in view
    q = base + 82 * nodes
    q += 4 + 52 * struct.unpack_from('<I', d, q)[0]           # surfs
    q += 4 + 8 * struct.unpack_from('<I', d, q)[0]            # verts
    q += 4                                                    # shared sides
    nz = struct.unpack_from('<I', d, q)[0]
    zref = struct.unpack_from('<%di' % nz, d, q + 4)
    keep = {0, zone} | {i for i, z in enumerate(zref)
                        if z > 0 and p.class_of(p.exports[z - 1]) == 'SkyZoneInfo'}
    on = lambda name: os.environ.get(name, '1') == '1'
    merge = os.environ.get('UC1_ZONE_MERGE', '0') == '1'
    for k in range(nodes if merge else 0):
        n = base + 82 * k
        for b in (51, 52, 69, 70):
            if d[n + b] not in keep:
                d[n + b] = zone
    # and actors saved in a merged zone (static ones keep the saved Region)
    zone_ref = struct.pack('<i', zref[zone])
    moved = 0
    for a in p.exports:
        try:
            fa, ta, ra = uc2props.read(p, a['data'])
        except Exception:
            continue
        g = uc2props.get(p, ta, 'Region')
        if g is not None and bytes(g.value)[26] not in keep and merge:
            v = bytearray(g.value)
            v[6:10] = zone_ref
            v[26] = zone
            g.value = bytes(v)
            a['data'] = uc2props.write(fa, ta, ra)
            moved += 1
    print('BSP: side zones merged into zone %d (%d actors)' % (zone, moved))
    for k in range(nodes):
        n = base + 82 * k
        if on('UC1_NOCSG_FLAGS'):
            d[n + 24] |= 0x01
        if os.environ.get('UC1_SOLID_FILL', 'zone') == '0':
            continue
        back, _, front, _ = struct.unpack_from('<4h', d, n + 31)
        for side, child in ((0, back), (1, front)):
            if child == -1:
                if d[n + 51 + side] == 0:
                    d[n + 51 + side] = d[n + 69 + side] = zone
                if struct.unpack_from('<h', d, n + 72 + 2 * side)[0] == -1 and \
                        os.environ.get('UC1_SOLID_FILL', 'zone') != 'zone':
                    struct.pack_into('<h', d, n + 72 + 2 * side, leaf)
    q = base + 82 * nodes
    q += 4 + 52 * struct.unpack_from('<I', d, q)[0]           # surfs
    q += 4 + 8 * struct.unpack_from('<I', d, q)[0]            # verts
    q += 4                                                    # shared sides
    q += 4 + 4 * struct.unpack_from('<I', d, q)[0]            # zones
    q += 4                                                    # polys
    q += 4 + 24 * struct.unpack_from('<I', d, q)[0]           # bounds
    q += 4 + 4 * struct.unpack_from('<I', d, q)[0]            # leaf hulls
    q += 4 + 8 * struct.unpack_from('<I', d, q)[0]            # leaves
    q += 4 + 4 * struct.unpack_from('<I', d, q)[0]            # lights
    assert struct.unpack_from('<I', d, q)[0] in (0, 1), 'RootOutside not where expected'
    if on('UC1_ROOT_OUTSIDE'):
        struct.pack_into('<I', d, q, 1)
    model['data'] = bytes(d)
    print('BSP: %d nodes not solid, solid space now zone %d leaf %d' % (nodes, zone, leaf))
    return leaf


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
    for pos, uv, nrm, *more in verts:
        w = [pos[k] + offset[k] - loc[k] for k in range(3)]
        lp = tuple(sum(w[j] * rot[i][j] for j in range(3)) / sc[i] + pp[i] for i in range(3))
        ln = tuple(sum(nrm[j] * rot[i][j] for j in range(3)) * sc[i] for i in range(3))
        out.append((lp, uv, ln, *more))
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

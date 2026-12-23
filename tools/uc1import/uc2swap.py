"""Put a UC1 static mesh (an OBJ from the UC1 recomp's dump) in place of one
of a UC2 map's own meshes: the mesh body, its vertex streams, its section's
pushbuffer and every instance's colour stream.

  python uc2swap.py <game dir> <map package .unr> <mesh> <obj> <out mod dir>

writes <out>\\XboxMaps\\<map>.unr and <out>\\XboxTextures\\<map>_uma.xpr,
<map>_pb.xpr. The mesh keeps its materials and its collision for now.
"""
import os
import struct
import sys

import uc2mesh
import uc2props
from uc2pkg import Package


def single_section(p, uma_pb, mesh):
    e = p.exports[p.find(mesh, 'StaticMesh') - 1]
    f, t, r = uc2props.read(p, e['data'], 0)
    o = len(e['data']) - len(r)
    return (struct.unpack_from('<I', e['data'], o + 0x2C)[0] == 1
            and mesh + '_0_pb' in uma_pb.res and mesh + '_1_pb' not in uma_pb.res)


def swap(game, unr, meshes, obj, out):
    """meshes: a name, names joined by commas, or * for every mesh with one
    section."""
    m = os.path.basename(unr).split('.')[0]
    p = Package(unr)
    verts, tris = uc2mesh.read_obj(obj)
    assert len(verts) < 65536
    xt = os.path.join(game, 'XboxTextures')
    uma = uc2mesh.Xpr(os.path.join(xt, m + '_uma.xpr'))
    pb = uc2mesh.Xpr(os.path.join(xt, m + '_pb.xpr'))
    if meshes == '*':
        meshes = [p.name(e['name']) for e in p.exports if p.class_of(e) == 'StaticMesh'
                  and single_section(p, pb, p.name(e['name']))]
    else:
        meshes = meshes.split(',')
    for mesh in meshes:
        swap_one(p, uma, pb, mesh, verts, tris)
    os.makedirs(os.path.join(out, 'XboxMaps'), exist_ok=True)
    os.makedirs(os.path.join(out, 'XboxTextures'), exist_ok=True)
    print('package', p.write(os.path.join(out, 'XboxMaps', m + '.unr'), keep_layout=True))
    print('uma', uma.write(os.path.join(out, 'XboxTextures', m + '_uma.xpr')))
    print('pb', pb.write(os.path.join(out, 'XboxTextures', m + '_pb.xpr')))


def swap_one(p, uma, pb, mesh, verts, tris):

    e = p.exports[p.find(mesh, 'StaticMesh') - 1]
    f, t, r = uc2props.read(p, e['data'], 0)
    o = len(e['data']) - len(r)
    if os.environ.get('STG_SWAP_FIT'):
        # test aid: scale the mesh uniformly into the old mesh's box
        olo = struct.unpack_from('<3f', e['data'], o)
        ohi = struct.unpack_from('<3f', e['data'], o + 12)
        nlo, nhi, nc, ne, _ = uc2mesh.bounds(verts)
        k = min((ohi[i] - olo[i]) / 2 / ne[i] for i in range(3))
        oc = [(olo[i] + ohi[i]) / 2 for i in range(3)]
        verts = [(tuple(oc[i] + (v[0][i] - nc[i]) * k for i in range(3)), v[1], v[2])
                 for v in verts]
    e['data'], (lo, hi, c, ext, rad), old = uc2mesh.patch_body(e['data'], o, verts, tris)
    print('%s: %d vertices, %d triangles, box %s..%s' % (
        mesh, len(verts), len(tris), [round(x) for x in lo], [round(x) for x in hi]))

    # the instances of this mesh, by their StaticMeshInstance objects
    idx = p.find(mesh, 'StaticMesh')
    inst = []
    for a in p.exports:
        if p.class_of(a) != 'StaticMeshActor':
            continue
        f2, t2, r2 = uc2props.read(p, a['data'])
        sm = uc2props.get(p, t2, 'StaticMesh')
        si = uc2props.get(p, t2, 'StaticMeshInstance')
        if sm and struct.unpack('<i', sm.value)[0] == idx and si:
            inst.append(p.obj_name(struct.unpack('<i', si.value)[0]))

    vs, cs, as_, uv = uc2mesh.streams(verts, c, ext)
    n = len(verts)
    for suffix, blob in (('VS', vs), ('CS', cs), ('AS', as_), ('UV0', uv)):
        uma.set('%s_%s' % (mesh, suffix), [n, uma.append(blob, 4)])
    white = uma.append(cs, 4)
    hit = 0
    for name in inst:
        if name + '_CS' in uma.res:
            uma.set(name + '_CS', [n, white])
            hit += 1
    print('instances: %d, colour streams repointed: %d' % (len(inst), hit))

    buf = uc2mesh.pushbuffer(tris)
    com = pb.get(mesh + '_0_pb', 4)[0] & 0x7FFFFFFF
    pb.set(mesh + '_0_pb', [com, len(buf), len(buf), pb.append(buf, 16)])


if __name__ == '__main__':
    swap(*sys.argv[1:6])

"""Bots' paths for a UC1 level built into a UC2 map.

The host's navigation points move onto the UC1 map's: each InventorySpot to
its (moved) pickup, PathNodes to the UC1 PathNodes, JumpSpots and pickup spots
left over. Points with no UC1 spot (and the host's lift points: its movers are
gone) leave the network. Then every pair of points closer than MAX_DIST that
a pawn could walk between (clear line, floor under the whole way, not too
steep) is joined by a ReachSpec, reusing the host's ReachSpec exports, and
each point's PathList is rewritten to its outgoing specs.

UC2 ReachSpec: Distance, Start, End, CollisionRadius, CollisionHeight,
reachFlags (1 walk, 9 walk + jump) tags; a NavigationPoint's PathList is an
array of ReachSpec refs.
"""
import json
import math
import os
import struct

import numpy as np

import uc2props

MAX_DIST = float(os.environ.get('UC1_NAV_DIST', '1000'))
EYE = 30.0            # line checks this far above the points
FLOOR = 170.0         # floor wanted within this far below the walked line
STEP = 48.0           # floor samples this far apart
SLOPE = 0.8           # rise over run at most
MAX_DROP = 500.0      # a one-way link may drop this far
PER_POINT = int(os.environ.get('UC1_NAV_LINKS', '4'))   # nearest links kept a point


class Tris:
    def __init__(self, chunks, offset):
        a, b, c = [], [], []
        for _, verts, tris in chunks:
            for i, j, k in tris:
                a.append(verts[i][0]); b.append(verts[j][0]); c.append(verts[k][0])
        off = np.array(offset, np.float64)
        self.a = np.array(a, np.float64) + off
        self.e1 = np.array(b, np.float64) + off - self.a
        self.e2 = np.array(c, np.float64) + off - self.a
        self.lo = np.minimum(self.a, np.minimum(self.a + self.e1, self.a + self.e2))
        self.hi = np.maximum(self.a, np.maximum(self.a + self.e1, self.a + self.e2))

    def hit(self, p, q):
        """Fraction along p->q of the first triangle hit, or None."""
        p = np.asarray(p, np.float64); q = np.asarray(q, np.float64)
        lo = np.minimum(p, q) - 1; hi = np.maximum(p, q) + 1
        m = np.all(self.hi >= lo, axis=1) & np.all(self.lo <= hi, axis=1)
        if not m.any():
            return None
        a, e1, e2 = self.a[m], self.e1[m], self.e2[m]
        d = q - p
        h = np.cross(d, e2)
        det = np.einsum('ij,ij->i', e1, h)
        ok = np.abs(det) > 1e-9
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        s = p - a
        u = np.einsum('ij,ij->i', s, h) * inv
        qv = np.cross(s, e1)
        v = (qv @ d) * inv
        t = np.einsum('ij,ij->i', e2, qv) * inv
        good = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6) & (t < 1)
        return float(t[good].min()) if good.any() else None


def walkable(tr, a, b):
    dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    run = math.hypot(dx, dy)
    if run < 1 or abs(dz) / run > SLOPE:
        return False
    if tr.hit((a[0], a[1], a[2] + EYE), (b[0], b[1], b[2] + EYE)) is not None:
        return False
    n = max(1, int(run // STEP))
    for k in range(1, n):
        f = k / n
        x, y, z = a[0] + dx * f, a[1] + dy * f, a[2] + dz * f
        if tr.hit((x, y, z + 10), (x, y, z - FLOOR)) is None:
            return False
    return True


def droppable(tr, a, b):
    """Walk off a ledge at a and land at b, lower down."""
    drop = a[2] - b[2]
    run = math.hypot(b[0] - a[0], b[1] - a[1])
    if not (40 < drop <= MAX_DROP) or run > 700:
        return False
    over = (b[0], b[1], a[2] + EYE)
    if tr.hit((a[0], a[1], a[2] + EYE), over) is not None or tr.hit(over, (b[0], b[1], b[2] + EYE)) is not None:
        return False
    return tr.hit((b[0], b[1], b[2] + 10), (b[0], b[1], b[2] - FLOOR)) is not None


def _f(p, t, name):
    v = uc2props.get(p, t, name)
    return struct.unpack('<3f', v.value) if v else None


def lift_points(p, acts, lifts, uc1, offset, lift, set_tag):
    """The LiftCenter and LiftExits of each UC1 lift placed on a host mover
    that has them: ({export: position}, [(distance, from, to)], centres).
    A host lift's points name their mover and tag already."""
    group = {}
    for i, e in enumerate(p.exports):
        c = p.class_of(e)
        if c in ('LiftCenter', 'LiftExit'):
            f, t, r = uc2props.read(p, e['data'])
            ml = uc2props.get(p, t, 'MyLift')
            kf = uc2props.get(p, t, 'SuggestedKeyFrame')
            key = c if c == 'LiftCenter' else kf.value[0] if kf else 0
            group.setdefault(struct.unpack('<i', ml.value)[0], {})[key] = i + 1
    pos, links, centres = {}, [], set()
    for l in lifts:
        g = group.get(l.get('mover'))
        if not g or 'LiftCenter' not in g:
            continue
        mine = [a for a in acts if a.get('LiftTag') == l['tag'] or a.get('MyLift') == l['name']]
        centre = next((a for a in mine if a['cls'] == 'LiftCenter'), None)
        if not centre:
            continue
        ci = g['LiftCenter']
        pos[ci] = uc1(centre)
        centres.add(ci)
        e = p.exports[ci - 1]
        f, t, r = uc2props.read(p, e['data'])
        rel = struct.pack('<3f', *[pos[ci][k] - l['loc'][k] - offset[k] for k in range(3)])
        for name in ('LiftOffset', 'RelativeLocation'):
            set_tag(p, t, name, 10, rel, 'Vector')
        rr = uc2props.get(p, t, 'RelativeRotation')
        if rr:
            rr.value = bytes(12)
        e['data'] = uc2props.write(f, t, r)
        n = 0
        for a in mine:
            x = g.get(int(a.get('SuggestedKeyFrame') or 0)) if a['cls'] == 'LiftExit' else None
            if x and x not in pos:
                pos[x] = uc1(a)
                d = math.dist(pos[x], pos[ci])
                links += [(d, x, ci), (d, ci, x)]
                n += 1
        print('lift %s: bot centre and %d exits' % (l['name'], n))
    return pos, links, centres


def build(p, dump, m1, chunks, offset, set_tag, lift=40.0, lifts=()):
    acts = json.load(open(os.path.join(dump, 'level', m1, 'actors.json')))
    off = offset
    uc1 = lambda a: (a['Location']['X'] + off[0], a['Location']['Y'] + off[1], a['Location']['Z'] + off[2] + lift)
    navc = ('PathNode', 'InventorySpot', 'PlayerStart', 'UCJumpSpot_CornerJump', 'LiftExit', 'LiftCenter')
    nav = [(i + 1, e) for i, e in enumerate(p.exports) if p.class_of(e) in navc]
    # the dump's actors.json has no lift tags: properties.jsonl does
    props = {}
    for line in open(os.path.join(dump, 'properties.jsonl'), encoding='utf8'):
        if '"Lift' in line:
            d = json.loads(line)
            if d['class'] in ('LiftExit', 'LiftCenter'):
                props.setdefault(d['name'], d['props'])
    lacts = [dict(props[a['name']], cls=a['cls'], name=a['name'], Location=a['Location'])
             for a in acts if a['name'] in props]
    pos, lift_links, centres = lift_points(p, lacts, lifts, uc1, offset, lift, set_tag)
    # InventorySpots follow their pickups; PlayerStarts are already moved
    for i, e in nav:
        f, t, r = uc2props.read(p, e['data'])
        c = p.class_of(e)
        if c == 'PlayerStart':
            pos[i] = _f(p, t, 'Location')
        elif c == 'InventorySpot':
            m = uc2props.get(p, t, 'markedItem')
            if m:
                it = struct.unpack('<i', m.value)[0]
                if it > 0:
                    ft, tt, rt = uc2props.read(p, p.exports[it - 1]['data'])
                    l = _f(p, tt, 'Location')
                    if l and l[2] > -50000:
                        pos[i] = l
    # PathNodes (then any spare points) take the UC1 path spots
    spots = [uc1(a) for a in acts if a['cls'] in ('PathNode', 'JumpSpot')]
    taken = list(pos.values())
    # (not one a player start stands on: uc1build gives spare starts some)
    spots = [s for s in spots if min((math.dist(s[:2], q[:2]) for q in taken if abs(s[2] - q[2]) < 64),
                                     default=1e9) > 8]
    spots += [uc1(a) for a in acts if a['cls'] == 'InventorySpot'
              and min((math.dist(uc1(a), q) for q in taken), default=1e9) > 64]
    spare = [i for i, e in nav if i not in pos and p.class_of(e) == 'PathNode'] + \
            [i for i, e in nav if i not in pos and p.class_of(e) not in ('PathNode', 'LiftExit', 'LiftCenter')]
    for i, s in zip(spare, spots):
        pos[i] = s
    tr = Tris(chunks, offset)
    ids = sorted(set(pos) - centres)
    edges = {i: [] for i in ids}
    for x in range(len(ids)):
        for y in range(x + 1, len(ids)):
            a, b = pos[ids[x]], pos[ids[y]]
            d = math.dist(a, b)
            if d > MAX_DIST:
                continue
            if walkable(tr, a, b) and walkable(tr, b, a):
                edges[ids[x]].append((d, ids[y]))
                edges[ids[y]].append((d, ids[x]))
            elif droppable(tr, a, b):
                edges[ids[x]].append((d, ids[y]))
            elif droppable(tr, b, a):
                edges[ids[y]].append((d, ids[x]))
    # a link stays if it is among either end's PER_POINT nearest, both ways
    # when it was two-way: no point loses its way in or out
    near = {i: {t for _, t in sorted(edges[i])[:PER_POINT]} for i in ids}
    kept = {i: [] for i in ids}
    for i in ids:
        for d, t in edges[i]:
            if t in near[i] or i in near[t]:
                kept[i].append((d, t))
    edges = kept
    specs = []
    for i, e in enumerate(p.exports):
        if p.class_of(e) == 'ReachSpec':
            f, t, r = uc2props.read(p, e['data'], 0)
            if uc2props.get(p, t, 'Distance') and uc2props.get(p, t, 'CollisionRadius'):
                specs.append(i + 1)
    # nearest neighbours first, so a cap on specs keeps short links
    # (and the lifts' own before any)
    want = [(d, s, t, 32) for d, s, t in lift_links] + \
        sorted((d, s, t, 1) for s in ids for d, t in edges[s])
    edges.update({c: [] for c in centres})
    for d, s, t in lift_links:
        edges[s].append((d, t))
    ids = sorted(pos)
    out = {i: [] for i, _ in nav}
    k = 0
    for d, s, t, how in want:
        if k >= len(specs):
            break
        e = p.exports[specs[k] - 1]
        f, tg, r = uc2props.read(p, e['data'], 0)
        for name, val in (('Distance', int(d)), ('Start', s), ('End', t), ('CollisionRadius', 120),
                          ('CollisionHeight', 120), ('reachFlags', how)):
            uc2props.get(p, tg, name).value = struct.pack('<i', val)
        e['data'] = uc2props.write(f, tg, r)
        out[s].append(specs[k])
        k += 1
    for i, e in nav:
        f, t, r = uc2props.read(p, e['data'])
        pl = uc2props.get(p, t, 'PathList')
        if pl is not None:
            pl.value = struct.pack('<i%di' % len(out[i]), len(out[i]), *out[i])
        if i in pos:
            if p.class_of(e) != 'PlayerStart':
                set_tag(p, t, 'Location', 10, struct.pack('<3f', *pos[i]), 'Vector')
        else:
            set_tag(p, t, 'Location', 10, struct.pack('<3f', 0.0, 0.0, -60000.0), 'Vector')
        e['data'] = uc2props.write(f, t, r)
    # how connected is it?
    seen, comps = set(), []
    for i in ids:
        if i in seen:
            continue
        st, n = [i], 0
        seen.add(i)
        while st:
            u = st.pop(); n += 1
            for _, v in edges[u]:
                if v not in seen:
                    seen.add(v); st.append(v)
        comps.append(n)
    comps.sort(reverse=True)
    print('paths: %d points on UC1 spots, %d out, %d links of %d wanted (%d specs), groups %s'
          % (len(pos), len(nav) - len(pos), k, len(want), len(specs), comps[:8]))

"""Several of a level's textures on one sheet, so they share a mesh slot.

The host map has some 40 mesh slots of one texture each, and some UC1 maps
use twice as many textures. A texture that repeats cannot go on a sheet as it
is, so its triangles are cut along the lines where it repeats: every piece
then lies inside one tile. The textures that need the fewest cuts go first.
Each tile has a border of its own wrapped picture, so filtering and the
smaller mips see what they would have seen."""
import math, os

EDGE = 16                       # the border, in texels: five mips deep
MIPS = 5
SIDE = 2048
EPS = 1e-3


def corner(a, b, t):
    """A corner on the edge from a to b (position, uv, normal, light, flags)."""
    def mix(x, y):
        if isinstance(x, str):          # 'bsp': its light comes later
            return x
        return None if x is None or y is None else tuple(p + (q - p) * t for p, q in zip(x, y))
    n = max(len(a), len(b))
    a, b = tuple(a) + (None,) * (n - len(a)), tuple(b) + (None,) * (n - len(b))
    return tuple(mix(a[i], b[i]) for i in range(min(n, 4))) + tuple(a[4:])


def cut(poly, axis, line, keep_low):
    """The part of a polygon on one side of uv[axis] = line."""
    out = []
    for i, a in enumerate(poly):
        b = poly[(i + 1) % len(poly)]
        da, db = a[1][axis] - line, b[1][axis] - line
        if not keep_low:
            da, db = -da, -db
        if da <= 0:
            out.append(a)
        if (da < 0 < db) or (db < 0 < da):
            out.append(corner(a, b, da / (da - db)))
    return out


def tiles(tri):
    """How many tiles of its texture a triangle's uv box covers."""
    n = 1
    for k in (0, 1):
        lo, hi = min(v[1][k] for v in tri), max(v[1][k] for v in tri)
        n *= max(1, math.ceil(hi - EPS) - math.floor(lo + EPS))
    return n


def pieces(tri):
    """[(triangle, its tile)], the triangle cut along its texture's repeats."""
    polys = [list(tri)]
    for k in (0, 1):
        lo, hi = min(v[1][k] for v in tri), max(v[1][k] for v in tri)
        for line in range(math.floor(lo + EPS) + 1, math.ceil(hi - EPS)):
            nxt = []
            for p in polys:
                if min(v[1][k] for v in p) < line - EPS and max(v[1][k] for v in p) > line + EPS:
                    nxt += [cut(p, k, line, True), cut(p, k, line, False)]
                else:
                    nxt.append(p)
            polys = [p for p in nxt if len(p) >= 3]
    out = []
    for p in polys:
        at = tuple(math.floor(sum(v[1][k] for v in p) / len(p)) for k in (0, 1))
        out += [((p[0], p[i], p[i + 1]), at) for i in range(1, len(p) - 1)]
    return out


def kind(name):
    """What a sheet must have in common, or None: not for a sheet."""
    base, _, look = name.partition('@')
    return look if look in ('', 'alpha', 'alpha2') else None


def place(sizes):
    """Tiles in rows on the smallest sheet: ({name: (x, y)}, (w, h)) or None."""
    order = sorted(sizes, key=lambda n: (-sizes[n][1], -sizes[n][0], n))
    for w, h in ((512, 512), (1024, 512), (1024, 1024), (2048, 1024), (SIDE, SIDE)):
        at, x, y, row = {}, 0, 0, 0
        for n in order:
            tw, th = sizes[n][0] + 2 * EDGE, sizes[n][1] + 2 * EDGE
            if x + tw > w:
                x, y, row = 0, y + row, 0
            if tw > w or y + th > h:
                break
            at[n], x, row = (x + EDGE, y + EDGE), x + tw, max(row, th)
        else:
            return at, (w, h)
    return None


def pack(lv, fits, cache):
    """Move textures onto sheets, cheapest first, until fits() is true."""
    from PIL import Image
    for g in [g for g, (v, t) in lv.groups.items() if not t]:
        del lv.groups[g]
    cost, sizes = {}, {}
    for name, (verts, tris) in lv.groups.items():
        t = lv.texs[name]
        if kind(name) is None or not t.get('png') or t.get('strength', 1.0) != 1.0 or t.get('move'):
            continue
        im = Image.open(os.path.join(lv.out, t['png']))
        s = max(im.size) / 512
        sizes[name] = im.size if s <= 1 else tuple(max(4, int(x / s)) for x in im.size)
        cost[name] = sum(tiles([verts[i] for i in t]) - 1 for t in tris)
    left = sorted(cost, key=lambda n: (cost[n], n))
    sheets = []                 # [kind, names, their groups as they were]
    cuts = 0
    while left and not fits():
        name = left.pop(0)
        for s in sheets:
            if s[0] == kind(name) and place({n: sizes[n] for n in s[1] + [name]}):
                break
        else:
            s = [kind(name), [], [], 'Sheet%d%s' % (len(sheets), '@' + kind(name) if kind(name) else '')]
            sheets.append(s)
        s[1].append(name)
        verts, tris = lv.groups.pop(name)
        s[4:] = [(verts, tris)]
        cut_up = [pieces([verts[i] for i in t]) for t in tris]
        cuts += sum(len(c) for c in cut_up) - len(tris)
        s[2].append((name, [p for c in cut_up for p in c]))
        # (its place on the sheet is known at the end; the count is what fits() asks)
        gv, gt = lv.groups.setdefault(s[3], ([], []))
        for c in cut_up:
            for p, _ in c:
                gt.append((len(gv), len(gv) + 1, len(gv) + 2))
                gv.extend(p)
    for s in [s for s in sheets if len(s[1]) == 1]:     # alone, it saves nothing
        del lv.groups[s[3]]
        lv.groups[s[1][0]] = s[4]
        sheets.remove(s)
    for look, names, parts, title, _ in sheets:
        at, (w, h) = place({n: sizes[n] for n in names})
        mode = 'RGBA' if look else 'RGB'
        sheet = Image.new(mode, (w, h))
        gv, gt = [], []
        for name, tris in parts:
            tw, th = sizes[name]
            im = Image.open(os.path.join(lv.out, lv.texs[name]['png'])).convert(mode)
            if im.size != (tw, th):
                im = im.resize((tw, th), Image.LANCZOS)
            x, y = at[name]
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    part = im.crop((tw - EDGE if dx < 0 else 0, th - EDGE if dy < 0 else 0,
                                    EDGE if dx > 0 else tw, EDGE if dy > 0 else th))
                    sheet.paste(part, (x - EDGE if dx < 0 else x + dx * tw, y - EDGE if dy < 0 else y + dy * th))
            for tri, (tu, tv) in tris:
                gt.append((len(gv), len(gv) + 1, len(gv) + 2))
                for c in tri:
                    u, v = (min(1.0, max(0.0, q - o)) for q, o in zip(c[1], (tu, tv)))
                    gv.append((c[0], ((x + u * tw) / w, (y + v * th) / h)) + tuple(c[2:]))
        os.makedirs(cache, exist_ok=True)
        path = os.path.abspath(os.path.join(cache, title + '.png'))
        sheet.save(path)
        first = lv.texs[names[0]]
        lv.texs[title] = dict(path=title, png=path, w=w, h=h, mips_max=MIPS,
                              **{k: first[k] for k in ('blend', 'two') if k in first})
        lv.groups[title] = (gv, gt)
        print('%s: %dx%d, %d textures, %d triangles: %s' % (title, w, h, len(names), len(gt), ', '.join(names)))
    if sheets:
        print('sheets: %d triangles more from cutting' % cuts)

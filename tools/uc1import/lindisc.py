"""Read a UC1 map's objects straight from the disc, with no running game.

    python lindisc.py <UC1 disc folder> <map> [out.pkl]

A map's System\\<map>.lin is a recording of every read the game's loader made,
one after another, with nothing to say what each piece is. Two facts make it
readable:

  * Textures, sounds and script packages are also stored whole in
    System\\XBoxGame.umd (a plain archive with a directory at its end), so
    only the map package and the static mesh packages have to come out of the
    recording.
  * The loader works through objects in the order they were first mentioned:
    the Level, its actors in list order, then whatever each object refers to
    as it is read. An object made inside a group has its group made first.
    A Model reads its Polys in the middle of itself.

So the reader keeps the same queue as the loader, reads each object with a
parser that must end exactly at the size the export table gives, and steps
over the pieces that belong to the archive's packages.
"""
import os, struct, sys, zlib
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upkg import R, read as read_package
from linstream import tables

TAG = b'\xc1\x83\x2a\x9e'
HAS_STACK = 0x02000000
MESH_TAGS = ('Materials', 'UseSimpleBoxCollision', 'UseSimpleKarmaCollision', 'UseSimpleLineCollision')
FOR_GAME = 0x30000                                      # load for client, for server
TAGS = {'Byte': 1, 'Int': 2, 'Bool': 3, 'Float': 4, 'Object': 5, 'Class': 5, 'Name': 6, 'Array': 9, 'Struct': 10, 'Str': 13}
PLAIN = {'Byte': 1, 'Int': 4, 'Bool': 4, 'Float': 4}
SIZES = {0: 1, 1: 2, 2: 4, 3: 12, 4: 16}


def ci(d, o):
    r = R(d, o); v = r.ci(); return v, r.o


def inflate(path):
    d = open(path, 'rb').read(); o = 0; out = []
    while o < len(d):
        u, c = struct.unpack_from('<II', d, o); o += 8
        b = zlib.decompress(d[o:o + c]); o += c
        if len(b) != u: raise ValueError('bad chunk in ' + path)
        out.append(b)
    return b''.join(out)


def file_list(d, o, plain_count=None):
    n, o = ci(d, o); out = []
    for _ in range(n):
        k, o = ci(d, o); s = d[o:o + k - 1].decode('latin1'); o += k
        off, size, _ = struct.unpack_from('<3I', d, o); o += 12
        out.append((s, off, size))
    return out, o


class Archive:
    """XBoxGame.umd: every package except the maps and most static meshes."""
    def __init__(s, path):
        s.d = open(path, 'rb').read()
        tag, off, size, ver, crc = struct.unpack_from('<5I', s.d, len(s.d) - 20)
        if tag != 0x9FE3C5A3: raise ValueError('not a umd archive')
        s.files = {}
        for name, o, n in file_list(s.d, off)[0]:
            s.files[stem(name)] = (o, n, name)
        s.cache = {}
        code = [(o, o + n) for o, n, f in s.files.values() if f.lower().endswith('.u')]
        s.code = (min(a for a, _ in code), max(b for _, b in code))

    def package(s, name):
        if name not in s.cache:
            o, n, _ = s.files[name]; p = s.d[o:o + n]
            v, names, imps, exps = read_package(p, 0)
            s.cache[name] = Package(name, names, imps, [dict(cls=c, sup=u, pkg=g, name=m, flags=f, size=z, off=x)
                                                        for c, u, g, m, f, z, x in exps], p)
        return s.cache[name]


def stem(path):
    return path.replace('/', '\\').split('\\')[-1].rsplit('.', 1)[0].lower()


class Package:
    def __init__(s, name, names, imps, exps, data=None):
        s.name, s.names, s.imps, s.exps, s.data = name, names, imps, exps, data
        s.find = {}
        for i, e in enumerate(exps): s.find.setdefault((s.cname(e['cls']).lower(), e['name'].lower()), []).append(i + 1)

    def cname(s, i):
        return 'Class' if i == 0 else s.imps[-i - 1][3] if i < 0 else s.exps[i - 1]['name']

    def cls(s, i): return s.cname(s.exps[i - 1]['cls'])

    def groups(s, i):
        """The names above object i, innermost first."""
        out = []; g = s.exps[i - 1]['pkg'] if i > 0 else s.imps[-i - 1][2]
        while g:
            out.append(s.cname(g).lower()); g = s.exps[g - 1]['pkg'] if g > 0 else s.imps[-g - 1][2]
        return out


class Types:
    """What each array and struct property holds, from the script packages."""
    def __init__(s, arc):
        s.arrays, s.structs, s.kinds = {}, {}, {}     # kinds: property name -> saved type numbers
        for f, (_, _, path) in arc.files.items():
            if not path.lower().endswith('.u'): continue
            p = arc.package(f)
            for i, e in enumerate(p.exps):
                c = p.cname(e['cls'])
                if c.endswith('Property'): s.kinds.setdefault(e['name'], set()).add(TAGS.get(c[:-8], 0))
                if c == 'ArrayProperty':
                    try: t = s.kind(p, i + 1)
                    except (IndexError, struct.error): continue
                    if t[1] not in s.arrays.setdefault(e['name'], []): s.arrays[e['name']].append(t[1])
                elif c == 'Struct' and e['size']:
                    s.structs[e['name']] = (p, i + 1)

    def prop(s, p, i):
        """next, count, the refs at the end."""
        e = p.exps[i - 1]; d = p.data; o = e['off']; end = o + e['size']
        n, o = ci(d, o)                       # no saved properties
        sup, o = ci(d, o); nxt, o = ci(d, o)
        dim, flags = struct.unpack_from('<HI', d, o); o += 6
        _, o = ci(d, o)
        if flags & 0x20: o += 2
        refs = []
        while o < end:
            v, o = ci(d, o); refs.append(v)
        if flags & 0x2000: dim = 0            # transient: never saved
        return nxt, dim, refs

    def kind(s, p, i):
        c = p.cls(i)[:-8]; nxt, dim, refs = s.prop(p, i)
        if c == 'Array': t = ('Array', s.kind(p, refs[0])[1])
        elif c == 'Struct': t = ('Struct', p.cname(refs[0]))
        else: t = (c,)
        return nxt, t, dim

    def members(s, name):
        v = s.structs[name]
        if isinstance(v, list): return v
        p, i = v; e = p.exps[i - 1]; r = R(p.data, e['off'])
        r.ci(); sup = r.ci(); r.ci(); r.ci(); k = r.ci()
        out = list(s.members(p.cname(sup))) if sup else []
        while k > 0:
            if not p.cls(k).endswith('Property'): break
            nxt, t, dim = s.kind(p, k); out += [t] * dim; k = nxt
        s.structs[name] = out
        return out

    def walk(s, t, r, refs):
        """Read one saved value of type t, collecting object references."""
        k = t[0]
        if k in PLAIN: r.o += PLAIN[k]
        elif k in ('Object', 'Class'): refs.append(r.ci())
        elif k == 'Name': r.ci()
        elif k in ('Str', 'String'):
            n = r.ci(); r.o += n if n >= 0 else -2 * n
        elif k == 'Array':
            n = r.ci()
            if not 0 <= n <= s.end - r.o: raise ValueError('array')
            for _ in range(n):
                s.walk(t[1], r, refs)
                if r.o > s.end: raise ValueError('array')
        elif k == 'Struct':
            if t[1] == 'Color': r.o += 4
            else:
                for m in s.members(t[1]): s.walk(m, r, refs)
        else: raise ValueError(k)


class Bad(Exception): pass


class Disc:
    def __init__(s, folder, arc=None, types=None):
        s.folder = folder; s.arc = arc or Archive(os.path.join(folder, 'System', 'XBoxGame.umd'))
        s.types = types or Types(s.arc)
        a, b = s.arc.code; g = np.frombuffer(s.arc.d[a:b], np.uint8).astype(np.uint64)
        s.code_grams = np.unique(sum(g[i:len(g) - 7 + i] << np.uint64(8 * i) for i in range(8)))

    def read(s, name): return Map(s, name)


class Map:
    """objects: [(package, export number, bytes, [(stream offset, length)])]"""
    def __init__(s, disc, name, log=None):
        s.disc, s.name, s.log = disc, name, log or (lambda *a: None)
        s.d = d = inflate(os.path.join(disc.folder, 'System', name + '.lin'))
        n, o = ci(d, 4); o += n + 20
        s.files, s.pos = file_list(d, o)
        s.sizes = {}
        for f, _, z in s.files: s.sizes.setdefault(z, []).append(f)
        s.packs, s.made, s.queue, s.objects, s.skipped, s.lost = {}, set(), [], [], [], []
        s.main = None; s.inner = []
        s.mark_code()
        s.read_tables()
        top = [i + 1 for i, e in enumerate(s.main.exps) if s.main.cname(e['cls']) == 'Level']
        for i in top: s.make(s.main, i)
        k = 0
        while k < len(s.queue):
            s.expect(k); k += 1
        s.end = s.pos

    # -- packages ---------------------------------------------------------
    def read_tables(s):
        """Package tables at the current position (each is stored twice)."""
        while s.d[s.pos:s.pos + 4] == TAG:
            t = tables(s.d, s.pos)
            h = struct.unpack_from('<9I', s.d, s.pos)
            # name table, then exports then imports, in file order
            tail = t['end'] - s.pos
            used = max(h[4], 0); f = None
            for cand in s.sizes_for(h, t): f = cand
            if f is None: raise Bad('unknown package at %#x' % s.pos)
            if f not in s.packs:
                p = s.packs[f] = Package(f, t['names'], t['imps'], t['exps'])
                if s.main is None: s.main = p
                s.log('tables', f, hex(s.pos))
            s.pos = t['end']

    def sizes_for(s, h, t):
        """The file whose size is where these tables say the package ends."""
        nc, no, ec, eo, ic, io = h[3:9]
        r = R(s.d, t['base'] + no)
        for _ in range(nc): r.name(); r.u32()
        a = r.o
        for _ in range(ic): r.ci(); r.ci(); r.i32(); r.ci()
        imps = r.o - a; exps = t['end'] - r.o
        end = max(eo + exps, io + imps)
        c = [f for f in s.sizes.get(end, [])]
        return [stem(f) for f in c]

    # -- the loader's queue -----------------------------------------------
    def make(s, p, i):
        """Object i of package p was mentioned: queue it if it is new."""
        if i == 0: return
        if i < 0:
            im = p.imps[-i - 1]; g = p.groups(i)
            if not g: return                              # a package itself
            f = g[-1]
            if f in s.disc.arc.files or f not in s.packs: return
            q = s.packs[f]
            for k in q.find.get((im[1].lower(), im[3].lower()), []):
                if q.groups(k) == g[:-1]: return s.make(q, k)
            s.log('no such object', f, im); return
        if (p.name, i) in s.made or p.name in s.disc.arc.files: return
        e = p.exps[i - 1]
        if not e['flags'] & FOR_GAME: return               # editor only (builder brushes)
        if e['pkg']: s.make(p, e['pkg'])
        s.made.add((p.name, i))
        if e['size'] > 1: s.queue.append((p, i))          # one byte is an empty object (groups)

    def expect(s, k):
        p, i = s.queue[k]
        if (p.name, i) in s.nested: return
        q = s.locate(p, i, s.pos)
        if q is None:
            s.lost.append((p.name, i)); s.log('LOST', p.name, i, p.cls(i), p.exps[i - 1]['name'], hex(s.pos)); return
        at, res = q
        if at > s.pos: s.skipped.append((s.pos, at - s.pos))
        s.take(p, i, res)

    nested = property(lambda s: s.__dict__.setdefault('_nested', set()))

    def take(s, p, i, res):
        pieces, refs, end = res
        s.objects.append((p.name, i, b''.join(s.d[a:a + n] for a, n in pieces), pieces))
        if p.cls(i) == 'Level': refs = refs[-1:] + refs[:-1]   # its Model is read at once
        for r in refs:
            if not isinstance(r, tuple): s.meet(p, r)
            if isinstance(r, tuple):                      # an object read inside this one
                s.nested.add((p.name, r[0])); s.made.add((p.name, r[0]))
                if r[1]: s.objects.append((p.name, r[0], s.d[r[1]:r[1] + r[2]], [(r[1], r[2])]))
            else: s.make(p, r)
        s.pos = end

    def locate(s, p, i, at, window=0x90000):
        """The first position from `at` where object i reads cleanly."""
        e = p.exps[i - 1]
        if p.cls(i) == 'StaticMesh' and not s.points_into(at, e['off'] + e['size']):
            return None                                   # never read: no pointer to its end anywhere
        parse = s.parser(p, i); d = s.d; spare = None; end = min(len(d), at + window); q = at
        while q < end:
            if d[q] == 0xC1 and d[q:q + 4] == TAG:
                s.pos = q; s.read_tables(); q = s.pos; continue
            if p.cls(i) == 'Level': return q, parse(q)     # always first: a failure is a real one
            try:
                res = parse(q)
                if all(isinstance(v, tuple) or -len(p.imps) <= v <= len(p.exps) for v in res[1]):
                    a, n = res[0][0]
                    k = code = 0
                    for a1, n1 in res[0]:
                        n1 = min(n1, 240 - k, len(d) - 8 - a1)
                        if n1 > 0: k += n1; code += int(s.code_sum[a1 + n1] - s.code_sum[a1])
                    if q > at and code > 0.6 * k: q += 1; continue        # script
                    if q == at or p.exps[i - 1]['flags'] & HAS_STACK or n < 100 or s.disc.arc.d.find(d[a:a + min(n, 4096)]) < 0: return q, res
                    spare = spare or (q, res)             # an archive package's object: same size, not ours
                q += 1
            except (Bad, IndexError, struct.error, KeyError, ValueError): q += 1
        return spare

    def points_into(s, at, end):
        """Is there a number just below `end` anywhere after `at`?"""
        if any(s.d.find(struct.pack('<I', end - k), at) >= 0 for k in range(6, 32)): return True
        for i in range(4):
            v = np.frombuffer(s.d, '<u4', (len(s.d) - at - i) // 4, at + i)
            if ((v >= end - 1200) & (v < end)).any(): return True
        return False

    # -- parsers: position -> (pieces, references, end) ---------------------
    def parser(s, p, i):
        e = p.exps[i - 1]; c = p.cls(i); z = e['size']
        f = getattr(s, 'x' + c, None)
        if f: return lambda q: f(p, e, q)
        if e['flags'] & HAS_STACK: return lambda q: s.tagged(p, e, q, True)
        return lambda q: s.tagged(p, e, q, False)

    def one_tag(s, p, r, refs, native=None):
        """One saved property; False at the end of the list."""
        d = s.d; n = r.ci()
        if not 0 <= n < len(p.names): raise Bad
        nm = p.names[n]
        if nm == 'None': return False
        info = d[r.o]; r.o += 1; t = info & 15; sc = info >> 4 & 7; arr = info & 0x80
        if not 1 <= t <= 13 or nm not in (native or ()) and t not in s.disc.types.kinds.get(nm, ()): raise Bad
        st = None
        if t == 10:
            k = r.ci()
            if not 0 <= k < len(p.names): raise Bad
            st = p.names[k]
        if sc < 5: z = SIZES[sc]
        elif sc == 5: z = d[r.o]; r.o += 1
        elif sc == 6: z = struct.unpack_from('<H', d, r.o)[0]; r.o += 2
        else: z = struct.unpack_from('<I', d, r.o)[0]; r.o += 4
        if t == 3: return True
        if arr:
            b = d[r.o]; r.o += 1
            if b & 0x80: r.o += 1 if not b & 0x40 else 3
        a = r.o; r.o += z
        if r.o > len(d) or z > 0x100000: raise Bad
        if t == 5 or t == 8:
            v, o = ci(d, a)
            if o != r.o or not -len(p.imps) <= v <= len(p.exps): raise Bad
            refs.append(v)
        elif t == 9 and not native and ('Array', ('Object',)) in s.disc.types.arrays.get(nm, []):
            # a list of objects: a class can be read after any of them
            got = s.object_list(p, a, z)
            if got: refs += got[0]; s.inner += got[1]; r.o = got[2]
            else: refs += s.typed(s.disc.types.arrays[nm], a, z, nm)
        elif t == 9: refs += s.typed(s.disc.types.arrays.get(nm, []), a, z, nm)
        elif t == 10: refs += s.typed([('Struct', st)] if st in s.disc.types.structs else [], a, z, st)
        return True

    def object_list(s, p, o, z):
        """A saved list of z bytes at o: references, script gaps, end."""
        r = R(s.d, o); refs = []; gaps = []; own = set(); n = r.ci(); left = z - (r.o - o)
        if not 0 <= n <= z: return None
        for _ in range(n):
            a = r.o; v = r.ci(); left -= r.o - a
            if left < 0 or not -len(p.imps) <= v <= len(p.exps): return None
            refs.append(v)
            if s.new_class(p, v) and p.cls(v) not in own:
                own.add(p.cls(v)); g = s.class_gap(p, v, r.o)
                if g: gaps.append((r.o, g)); r.o += g
        return (refs, gaps, r.o) if left == 0 else None

    def tag_names(s, p, q):
        """The property names saved at q."""
        r = R(s.d, q); out = []
        while True:
            n, _ = ci(s.d, r.o)
            if not s.one_tag(p, r, [], MESH_TAGS): return out
            out.append(p.names[n])

    unknown = property(lambda s: s.__dict__.setdefault('_unknown', {}))

    def typed(s, kinds, a, z, what):
        for t in kinds:
            r = R(s.d, a); refs = []; s.disc.types.end = a + z
            try: s.disc.types.walk(t, r, refs)
            except (IndexError, struct.error, KeyError, ValueError): continue
            if r.o == a + z: return [v for v in refs if v]
        s.unknown[what] = s.unknown.get(what, 0) + 1
        return []

    def tagged(s, p, e, q, stack, native=None):
        r = R(s.d, q); refs = []
        if stack:
            node = r.ci(); r.ci(); r.o += 12
            if node >= 0: raise Bad                       # the actor's own class, from a script package
            r.ci()
            if -node > len(p.imps): raise Bad
            im = p.imps[-node - 1]                        # or a state of it (scripted sequences)
            if im[1] == 'Class' and im[3] != p.cname(e['cls']): raise Bad
        t = s.tag_run(p, r.o, e['size'] - (r.o - q), frozenset(), native)
        if not t: raise Bad
        refs, gaps, end = t; pieces = []; a = q
        for o, g in gaps: pieces.append((a, o - a)); a = o + g
        pieces.append((a, end - a))
        return pieces, refs, end

    def tag_run(s, p, o, left, met, native=None):
        """Properties filling exactly `left` bytes, with script code possibly
        in between where a new class is first mentioned."""
        r = R(s.d, o); refs = []; tries = []; gaps = []
        try:
            while True:
                n = len(refs); a = r.o; s.inner = []
                more = s.one_tag(p, r, refs); left -= r.o - a - sum(g for _, g in s.inner); gaps += s.inner
                if left < 0: raise Bad
                if not more:
                    if native: native(r, refs, left); return refs, gaps, r.o + left
                    if left == 0: return refs, gaps, r.o
                    raise Bad
                fresh = [v for v in refs[n:] if s.new_class(p, v) and p.cls(v) not in met]
                if fresh:
                    met = met | {p.cls(v) for v in fresh}; tries.append((r.o, left, list(refs), met, list(gaps)))
        except (Bad, IndexError, struct.error): pass
        for o, left, refs, met, gaps in reversed(tries):
            for v in refs[-1:]:
                g = s.class_gap(p, v, o) if v > 0 else 0
                t = s.tag_run(p, o + g, left, met, native) if g else None
                if t: return refs + t[0], gaps + [(o, g)] + t[1], t[2]
        return None

    # Mentioning an object whose class is new makes the loader read that class
    # at once, so script can sit in the middle of a list of references. What
    # it reads last is the end of the class itself, which the archive has too.
    def new_class(s, p, v):
        if v <= 0: return False
        c = p.exps[v - 1]['cls']
        return c < 0 and p.imps[-c - 1][3] not in s.classes

    def class_gap(s, p, v, o):
        """Length of the script read at o for the class of object v, or 0."""
        c = p.exps[v - 1]['cls']; g = p.groups(c)
        if not g or g[-1] not in s.disc.arc.files: return 0
        begins = s.code_starts(o)
        q = s.disc.arc.package(g[-1])
        for i in q.find.get(('class', p.cname(c).lower()), []):
            e = q.exps[i - 1]
            if not begins and q.data[e['off']:e['off'] + 12] != s.d[o:o + 12]: continue
            end = q.data[e['off']:e['off'] + e['size']][-16:]
            x = s.d.find(end, o, o + 0x8000)
            if x >= 0 and s.in_code(o, x + len(end)): return x + len(end) - o
        return 0

    def meet(s, p, v):
        if v > 0: s.classes.add(p.cls(v))

    classes = property(lambda s: s.__dict__.setdefault('_classes', set()))

    def in_code(s, a, b):
        """Are the stream's bytes a..b script? Most of their 8-byte runs then
        occur in the script packages."""
        n = max(1, min(b - a, len(s.d) - 8 - a))
        return s.code_sum[min(a + 16, a + n)] > s.code_sum[a] and (s.code_sum[a + n] - s.code_sum[a]) * 3 > n

    def code_starts(s, x):
        """Does script begin exactly at x?"""
        c = s.code_sum
        return x > 4 and c[x] - c[x - 4] < 4 and c[x + 1] > c[x]

    def mark_code(s):
        g = np.frombuffer(s.d, np.uint8).astype(np.uint64)
        k = sum(g[i:len(g) - 7 + i] << np.uint64(8 * i) for i in range(8))
        c = s.disc.code_grams
        x = np.minimum(np.searchsorted(c, k), len(c) - 1)
        s.code_sum = np.concatenate([[0], np.cumsum((c[x] == k) & (k >> np.uint64(32) != k & np.uint64(0xFFFFFFFF)))]).tolist()

    def xLevel(s, p, e, q):
        d = s.d; size = e['size']; r = R(d, q)
        if r.ci(): raise Bad
        n, m = r.i32(), r.i32()
        if n < 1 or n > m or n > size: raise Bad

        def finish(k, o, used):                           # URL, then the Model
            left = size - used; end = o + left
            r = R(d, o)
            for _ in range(4):                            # protocol, host, map, portal
                k = r.ci()
                if not 0 <= k < 64 or k and d[r.o + k - 1]: return None
                r.o += k
            if r.ci() or not 0 < r.i32() < 65536: return None     # options, port
            r.o += 4; v = r.ci()
            return (v, end) if 0 < v <= len(p.exps) and p.cls(v) == 'Model' and r.o <= end else None

        k, o, used, vals, gaps, seen = 0, r.o, r.o - q, [], [], set()
        for k in range(n):
            v, x = ci(d, o); used += x - o; o = x; vals.append(v)
            if not v: continue
            if not 0 < v <= len(p.exps) or not p.exps[v - 1]['flags'] & HAS_STACK: raise Bad('actor %d of %d is %d' % (k, n, v))
            c = p.exps[v - 1]['cls']
            if c in seen: continue
            seen.add(c); g = s.class_gap(p, v, o)
            if g: gaps.append((o, g)); o += g
        t = finish(k, o, used)
        if not t: raise Bad('no URL after the actor list')
        model, end = t
        for v in vals: s.meet(p, v)
        pieces = []; a = q
        for o, g in gaps: pieces.append((a, o - a)); a = o + g
        pieces.append((a, end - a))
        return pieces, vals + [model], end

    def xTerrainInfo(s, p, e, q):
        def native(r, refs, left):
            """Sectors, a point per height, how many sectors each way, and the
            rest (normals and vertex colours per layer) by size."""
            end = r.o + left; n = r.ci(); own = r.o
            if not 0 < n <= 1024: raise Bad
            for _ in range(n):
                v = r.ci()
                if not 0 < v <= len(p.exps) or p.cls(v) != 'TerrainSector': raise Bad
                refs.append(v)
            k = r.ci(); r.o += 12 * k
            if k < 0 or r.i32() * r.i32() != n or r.o > end: raise Bad
            r.o = end - left
        return s.tagged(p, e, q, True, native)

    def xTerrainSector(s, p, e, q):
        r = R(s.d, q)
        if r.ci(): raise Bad
        v = r.ci()
        if not 0 < v <= len(p.exps) or p.cls(v) != 'TerrainInfo': raise Bad
        x, y, a, b = r.i32(), r.i32(), r.i32(), r.i32()
        if not (0 < x <= 64 and 0 < y <= 64 and 0 <= a < 4096 and 0 <= b < 4096) or e['size'] < 40: raise Bad
        return [(q, e['size'])], [v], q + e['size']

    def xTexture(s, p, e, q):
        """Properties, then each mip: where its pixels end, and its size. The
        pixels are lazy: they come later in the recording, if at all."""
        d = s.d; r = R(d, q); refs = []
        while s.one_tag(p, r, refs): pass
        if 'USize' not in s.tag_names(p, q): raise Bad
        n = r.ci(); a = q; pieces = []; end = e['off'] + e['size']
        if not 0 <= n <= 16: raise Bad
        for k in range(n):
            pos = r.i32()
            if not e['off'] < pos <= end - 10: raise Bad
            pieces.append((a, r.o - a)); a = r.o; w, h = r.i32(), r.i32(); u, v = d[r.o], d[r.o + 1]; r.o += 2
            if w != 1 << u or h != 1 << v: raise Bad
        if n and pos != end - 10: raise Bad
        pieces.append((a, r.o - a))
        return pieces, refs, r.o

    def xModel(s, p, e, q):
        d = s.d; size = e['size']; r = R(d, q); refs = []
        if d[q] or d[q + 25] > 1: raise Bad
        r.o = q + 42
        def count(least):
            n = r.ci()
            if n < 0 or n * least > size: raise Bad
            return n
        for _ in range(2): n = count(12); r.o += 12 * n
        points = n; nodes = count(60)
        if size > 600 and not nodes: raise Bad    # zeros read as an empty model
        for _ in range(nodes):
            x, y, z = struct.unpack_from('<3f', d, r.o)
            if not abs(x * x + y * y + z * z - 1) < 0.02: raise Bad     # not a plane
            r.o += 25
            for _ in range(7): r.ci()
            r.o += 39
        for _ in range(count(30)):
            refs.append(r.ci()); r.o += 4
            for _ in range(5): r.ci()
            refs.append(r.ci()); r.o += 20
        n = count(2); good = 0                            # a few unused ones point past the end
        for _ in range(n): good += 0 <= r.ci() < points; r.ci()
        if good * 3 < n: raise Bad
        r.i32(); nz = r.i32()
        if not 0 <= nz <= 64: raise Bad
        for _ in range(nz): refs.append(r.ci()); r.o += 20
        v = r.ci()
        if not 0 <= v <= len(p.exps) or v and p.cls(v) != 'Polys': raise Bad
        for x in refs:
            if not -len(p.imps) <= x <= len(p.exps): raise Bad
        a = b = r.o; left = size - (a - q)
        if left < 0: raise Bad
        inner = v and (p.name, v) not in s.made
        if inner: pe = p.exps[v - 1]; b = s.xPolys(p, pe, a)[2]
        t = R(d, b)                                       # collision bounds, then hulls
        n = t.ci(); t.o += 25 * n; k = t.ci() if t.o < len(d) else 0; t.o += 4 * k
        if not inner and (min(n, k) < 0 or t.o > b + left): raise Bad
        if inner:
            return [(q, a - q), (b, left)], [x for x in refs if x] + [(v, a, pe['size'])], b + left
        return [(q, size)], [x for x in refs if x], q + size

    def xPolys(s, p, e, q):
        r = R(s.d, q); end = q + e['size']
        if r.ci(): raise Bad
        n, m = r.i32(), r.i32()
        if n < 0 or n > m or n * 60 > e['size']: raise Bad
        for _ in range(n):
            k = r.ci()
            if not 0 <= k <= 64: raise Bad
            r.o += 48 + 12 * k + 4
            for _ in range(5): r.ci()
            r.o += 4
            if r.o > end: raise Bad
        if r.o != end: raise Bad
        return [(q, e['size'])], [], end

    def xStaticMeshInstance(s, p, e, q):
        d = s.d; r = R(d, q); end = q + e['size']; refs = []
        if r.ci(): raise Bad
        n = r.ci()
        if n < 0 or 4 * n > e['size']: raise Bad
        r.o += 4 * n + 4
        for _ in range(r.ci()):
            v = r.ci(); k = r.ci(); refs.append(v)        # a light, a bit per vertex
            if k != (n + 7) // 8 or not 0 < v <= len(p.exps) or not p.exps[v - 1]['flags'] & HAS_STACK: raise Bad
            r.o += k + 4
            if r.o > end: raise Bad
        if r.o != end: raise Bad('instance ends %d short' % (end - r.o))
        return [(q, e['size'])], refs, end

    def xConvexVolume(s, p, e, q):
        """Empty bounds, faces (planes first), ..., and a box at the end."""
        d = s.d; end = q + e['size']; b = struct.unpack_from('<6f', d, end - 25)
        if d[q] or d[end - 1] != 1 or any(d[q + 1:q + 42]) or not all(x < y for x, y in zip(b, b[3:])): raise Bad
        if not 0 < d[q + 42] < 64: raise Bad
        x, y, z = struct.unpack_from('<3f', d, q + 43)
        if not abs(x * x + y * y + z * z - 1) < 0.02: raise Bad
        return [(q, e['size'])], [], end

    def xKMeshProps(s, p, e, q):
        d = s.d; r = R(d, q); end = q + e['size']
        if r.ci(): raise Bad
        return [(q, e['size'])], [], end

    def xStaticMesh(s, p, e, q):
        d = s.d; r = R(d, q); size = e['size']
        while s.one_tag(p, r, [], MESH_TAGS): pass
        t = s.tag_names(p, q)
        if any(x not in MESH_TAGS for x in t) or len(set(t)) < len(t): raise Bad
        b0 = r.o; r.o += 41; n = r.ci()
        if d[b0 + 24] > 1 or not 0 <= n <= 256 or n and not d[b0 + 24] and size > 400: raise Bad
        r.o += 14 * n
        if d[r.o:r.o + 25] != d[b0:b0 + 25]: raise Bad
        r.o += 49
        def skip(z, tail=4):
            n = r.ci()
            if n < 0 or n * z > size: raise Bad
            r.o += n * z + tail; return n
        v = skip(24)
        if not n and v or not v and size > 400: raise Bad     # a few small ones are empty
        skip(4); skip(4)
        for _ in range(r.ci()): skip(8, 8)
        skip(2); skip(2)
        refs = [r.ci()]
        # The raw triangles are a lazy array: its end offset is read, the rest
        # is skipped, and the last few bytes follow.
        # the offset is the first value from here that points into the object
        for h in range(r.o, q + size - 3):
            x = struct.unpack_from('<I', d, h)[0] - e['off']
            if not size - 1200 <= x < size or h + 4 - q >= x: continue
            t = R(d, h + 4); t.o += 4; n = t.ci()         # version, some floats, KMeshProps
            if not 0 <= n < 256: continue
            t.o += 4 * n; v = t.ci()
            if t.o == h + 4 + size - x and 0 <= v <= len(p.exps):
                return [(q, h + 4 - q), (h + 4, size - x)], refs + [v], t.o
        raise Bad('mesh tail')


if __name__ == '__main__':
    import time, pickle
    from collections import Counter
    t0 = time.time(); disc = Disc(sys.argv[1]); t1 = time.time()
    m = Map(disc, sys.argv[2], print); t2 = time.time()
    print('%d objects, %d lost, %d bytes stepped over in %d places, read to %#x of %#x; %.1f s + %.1f s'
          % (len(m.objects), len(m.lost), sum(n for _, n in m.skipped), len(m.skipped), m.end, len(m.d), t1 - t0, t2 - t1))
    print(Counter(m.packs[f].cls(i) for f, i, _, _ in m.objects).most_common())
    if m.unknown: print('unread property types', m.unknown)
    if len(sys.argv) > 3: pickle.dump([(f, i, b, pc) for f, i, b, pc in m.objects], open(sys.argv[3], 'wb'))

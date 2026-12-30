"""Whole objects from the UC1 disc: what an object saves, laid over the
defaults of its class.

A package saves only the properties that differ from the class's defaults, and
a class saves only those that differ from its parent's. Both the property
lists and the defaults come from the script packages (.u) in XBoxGame.umd.
"""
import struct
from upkg import R
import lindisc
from lindisc import Bad, PLAIN, SIZES, TAGS, ci

ZERO = {'Byte': 0, 'Int': 0, 'Bool': False, 'Float': 0.0, 'Object': None, 'Class': None, 'Name': 'None', 'Str': '',
        'String': ''}


class Prop:
    __slots__ = ('name', 'kind', 'of', 'dim', 'flags')     # of: enum names, struct's or inner property


class Values:
    def __init__(s, disc):
        s.disc, s.arc = disc, disc.arc
        s.classes, s.structs, s.enums, s.defs, s.spell = {}, {}, {}, {}, {}
        s.packs, s.known = {}, {}             # the map's own packages; path -> (package, export)
        s.where = {}                       # class name -> (package, export)
        for f, (_, _, path) in s.arc.files.items():
            if path.lower().endswith('.u'):
                p = s.arc.package(f)
                for i, e in enumerate(p.exps):
                    if e['cls'] == 0 and e['size']: s.where.setdefault(e['name'].lower(), (p, i + 1))

    # -- script objects ---------------------------------------------------
    def object(s, p, i):
        """(package, export) a reference means, or None."""
        if i > 0: return p, i
        if i == 0: return None
        g = p.groups(i)
        if not g: return None
        q = s.arc.package(g[-1]) if g[-1] in s.arc.files else s.packs.get(g[-1])
        if q is None: return None
        im = p.imps[-i - 1]
        c = q.find.get((im[1].lower(), im[3].lower()), [])
        k = next((k for k in c if q.groups(k) == g[:-1]), c[0] if c else None)
        return (q, k) if k else None

    def fields(s, p, i, k):
        """The properties of class or struct i, in order; k: position of Children."""
        out = []; seen = set()
        while k > 0 and k not in seen:
            seen.add(k); e = p.exps[k - 1]; c = p.cls(k); r = R(p.data, e['off']); r.ci()
            r.ci(); nxt = r.ci()
            if c.endswith('Property'): out.append(s.prop(p, k))
            k = nxt
        return out

    def prop(s, p, i):
        e = p.exps[i - 1]; r = R(p.data, e['off']); end = e['off'] + e['size']
        r.ci(); r.ci(); r.ci()
        q = Prop(); q.name = e['name']; q.kind = p.cls(i)[:-8]
        q.dim, q.flags = struct.unpack_from('<HI', p.data, r.o); r.o += 6
        r.ci()
        if q.flags & 0x20: r.o += 2
        refs = []
        while r.o < end: refs.append(r.ci())
        q.of = None
        if q.kind == 'Byte' and refs and refs[-1]: q.of = s.enum(*s.object(p, refs[-1]))
        elif q.kind == 'Struct': q.of = s.object(p, refs[0])
        elif q.kind == 'Array': q.of = s.prop(*s.object(p, refs[0]))
        return q

    def enum(s, p, i):
        if (p.name, i) not in s.enums:
            r = R(p.data, p.exps[i - 1]['off']); r.ci(); r.ci(); r.ci()
            s.enums[p.name, i] = [p.names[r.ci()] for _ in range(r.ci())]
        return s.enums[p.name, i]

    def struct_props(s, p, i):
        if (p.name, i) not in s.structs:
            r = R(p.data, p.exps[i - 1]['off']); r.ci(); sup = r.ci(); r.ci(); r.ci(); k = r.ci()
            base = s.struct_props(*s.object(p, sup)) if sup else []
            s.structs[p.name, i] = s.fields(p, i, k) + base     # saved in this order: a Plane is W, X, Y, Z
        return s.structs[p.name, i]

    def class_props(s, name):
        """{lower name: Prop} of a class and its parents, base first."""
        name = name.lower()
        if name not in s.classes:
            p, i = s.where[name]; r = R(p.data, p.exps[i - 1]['off']); sup = r.ci(); r.ci(); r.ci(); k = r.ci()
            out = dict(s.class_props(s.parent(name))) if sup else {}
            for q in s.fields(p, i, k): out[q.name.lower()] = q
            s.classes[name] = out
        return s.classes[name]

    def parent(s, name):
        if name.lower() not in s.where: return None
        p, i = s.where[name.lower()]; sup, _ = ci(p.data, p.exps[i - 1]['off'])
        return p.cname(sup) if sup else None

    def is_a(s, name, base):
        while name:
            if name.lower() == base.lower(): return True
            name = s.parent(name)
        return False

    # -- values -----------------------------------------------------------
    def zero(s, q, one=False):
        if q.dim > 1 and not one: return [s.zero(q, True) for _ in range(q.dim)]
        if q.kind == 'Array': return []
        if q.kind == 'Struct': return {m.name: s.zero(m) for m in s.struct_props(*q.of)}
        if q.kind == 'Byte' and q.of: return q.of[0]
        return ZERO.get(q.kind)

    def value(s, p, d, r, q):
        """One saved value of property q in bytes d of package p."""
        k = q.kind
        if k == 'Byte':
            v = d[r.o]; r.o += 1
            return q.of[v] if q.of and v < len(q.of) else v
        if k == 'Int': return r.i32()
        if k == 'Bool': return bool(r.i32())
        if k == 'Float': v = struct.unpack_from('<f', d, r.o)[0]; r.o += 4; return v
        if k in ('Object', 'Class'): return s.path(p, r.ci())
        if k == 'Name': return s.named(p.names[r.ci()])
        if k in ('Str', 'String'):
            n = r.ci(); a = r.o
            if n >= 0: r.o += n; return d[a:a + max(0, n - 1)].decode('latin1')
            r.o -= 2 * n; return d[a:r.o - 2].decode('utf-16-le')
        if k == 'Array':
            n = r.ci()
            if not 0 <= n <= len(d) - r.o: raise Bad
            return [s.value(p, d, r, q.of) for _ in range(n)]
        if k == 'Struct':
            out = {}
            for m in s.struct_props(*q.of):
                if m.flags & 0x2000: out[m.name] = s.zero(m); continue
                v = [s.value(p, d, r, m) for _ in range(m.dim)]
                out[m.name] = v if m.dim > 1 else v[0]
            return out
        raise Bad(k)

    def saved(s, p, d, o, end, props, into, strict=False):
        """Read the tagged properties at o into a dict; the position after."""
        r = R(d, o)
        while True:
            n = r.ci()
            if not 0 <= n < len(p.names): raise Bad('name')
            nm = p.names[n]
            if nm == 'None': return r.o
            info = d[r.o]; r.o += 1; t = info & 15; sc = info >> 4 & 7; arr = info & 0x80
            q = props.get(nm.lower())
            if not 1 <= t <= 13 or strict and (q is None or TAGS.get(q.kind, 0) != t and not (q.kind == 'Class' and t == 5)):
                raise Bad(nm)
            if t == 10: r.ci()
            if sc < 5: z = SIZES[sc]
            else:
                w = {5: 1, 6: 2, 7: 4}[sc]; z = int.from_bytes(d[r.o:r.o + w], 'little'); r.o += w
            idx = 0
            if t != 3 and arr:
                idx = d[r.o]; r.o += 1
                if idx & 0x80:
                    if idx & 0x40: idx = (idx & 63) << 24 | d[r.o] << 16 | d[r.o + 1] << 8 | d[r.o + 2]; r.o += 3
                    else: idx = (idx & 127) << 8 | d[r.o]; r.o += 1
            a = r.o
            if t == 3: v = bool(arr)
            else:
                if a + z > end: raise Bad(nm)
                r.o = a + z
                if q is None: continue
                c = R(d, a)
                try:
                    v = s.value(p, d, c, q)
                    if c.o != a + z: raise Bad(nm)
                except (Bad, IndexError, struct.error, UnicodeDecodeError):
                    if strict: raise Bad(nm)
                    s.odd.append((nm, q.kind, z)); continue
            if q is None: continue
            if q.dim > 1:
                if idx >= q.dim: raise Bad(nm)
                into[q.name] = list(into[q.name]); into[q.name][idx] = v
            else: into[q.name] = v

    odd = []

    def defaults(s, name):
        """Every property of a class at its default."""
        name = name.lower()
        if name not in s.defs:
            up = s.parent(name); out = dict(s.defaults(up)) if up else {}
            props = s.class_props(name)
            for q in props.values():
                if q.name not in out: out[q.name] = s.zero(q)
            p, i = s.where[name]; e = p.exps[i - 1]; a, end = e['off'], e['off'] + e['size']
            # The list ends the class. Where it starts is not said: the
            # first place from which it reads cleanly to the end.
            for o in range(a + 20, end):
                new = dict(out)
                try:
                    if s.saved(p, p.data, o, end, props, new, True) == end: out = new; break
                except (Bad, IndexError, struct.error, KeyError): pass
            else: raise Bad('defaults of ' + name)
            s.defs[name] = out
        return s.defs[name]

    def object_values(s, p, i, b):
        """Every property of object i of package p, whose saved bytes are b."""
        c = p.cls(i); out = dict(s.defaults(c)); o = 0
        if p.exps[i - 1]['flags'] & lindisc.HAS_STACK:
            r = R(b, 0); r.ci(); r.ci(); r.o += 12; r.ci(); o = r.o
        end = s.saved(p, b, o, len(b), s.class_props(c), out)
        return out, end

    # -- names, spelt as the game first saw them --------------------------
    def learn(s, names):
        for n in names: s.spell.setdefault(n.lower(), n)

    def named(s, n): return s.spell.get(n.lower(), n)

    def path(s, p, i):
        if not i: return None
        parts = [p.cname(i)] + p.groups(i)
        if i > 0: parts.append(p.name)
        name = '.'.join(s.named(x) for x in reversed(parts))
        if name not in s.known:
            at = s.object(p, i)
            if at: s.known[name] = at
        return name

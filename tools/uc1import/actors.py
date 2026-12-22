"""List the gameplay actors linwalk.py placed: class, name, Location, and
object references by name. Usage: actors.py <map.bin> <linwalk.pkl>"""
import sys, struct, pickle
from collections import Counter
sys.path.insert(0, __file__.rsplit('/', 1)[0].rsplit('\\', 1)[0])
from linstream import tables
from props119 import props
from upkg import R
d = open(sys.argv[1], 'rb').read()
m = tables(d, 0x205d); names = m['names']; exps = m['exps']
log, gaps = pickle.load(open(sys.argv[2], 'rb'))
def obj(i):
    if i == 0: return None
    try:
        return m['imps'][-i-1][3] if i < 0 else exps[i-1]['name']
    except IndexError:
        return '?%d' % i      # out of range: a wrong placement
def decode(e, p):
    r = R(d, p)
    if e['flags'] & 0x02000000:
        node = r.ci(); r.ci(); r.o += 12
        if node: r.ci()
    pr, _ = props(d, r.o, names)
    out = {}
    for nm, ty, st, val, *_ in pr or []:
      try:
        if (st == 'Vector' or ty == 'Vector') and len(val) == 12: out[nm] = tuple(round(v, 1) for v in struct.unpack('<3f', val))
        elif (st == 'Rotator' or ty == 'Rotator') and len(val) == 12: out[nm] = struct.unpack('<3i', val)
        elif ty in ('Object', 'Class') and val: out[nm] = obj(R(val + b'\0\0\0\0', 0).ci())
        elif ty == 'Int' and len(val) == 4: out[nm] = struct.unpack('<i', val)[0]
        elif ty == 'Float' and len(val) == 4: out[nm] = round(struct.unpack('<f', val)[0], 3)
        elif ty == 'Name': out[nm] = names[R(val, 0).ci()]
        elif ty == 'Bool': out[nm] = val
      except IndexError:
        out[nm] = '?'
    return out
KEEP = ('PlayerStart', 'Pickup', 'WeaponBase', 'Charger', 'LevelInfo', 'ZoneInfo', 'Mover', 'Teleporter', 'JumpPad', 'LiftCenter', 'LiftExit')
rows = []
for p, e in log:
    cls = obj(e['cls'])
    if any(k in cls for k in KEEP):
        rows.append((cls, e['name'], decode(e, p)))
print(Counter(c for c, _, _ in rows).most_common())
for cls, nm, v in rows:
    keep = {k: v[k] for k in ('Location', 'Rotation', 'WeaponType', 'PowerUp', 'Title', 'Author', 'Tag', 'Event') if k in v}
    print(f"{cls:22} {nm:24} {keep}")

import sys, struct
sys.path.insert(0, __file__.rsplit('/',1)[0].rsplit('\\',1)[0])
from upkg import R
TAG = b'\xc1\x83\x2a\x9e'
def tables(d, base):
    nc, no, ec, eo, ic, io = struct.unpack_from('<6I', d, base + 12)
    r = R(d, base + no); names = []
    for _ in range(nc): names.append(r.name()); r.u32()
    imps = []
    for _ in range(ic):
        cp, cn, pk, on = r.ci(), r.ci(), r.i32(), r.ci(); imps.append((names[cp], names[cn], pk, names[on]))
    exps = []
    for _ in range(ec):
        cl, sup, pk, on, fl, sz = r.ci(), r.ci(), r.i32(), r.ci(), r.u32(), r.ci()
        of = r.ci() if sz > 0 else 0
        exps.append(dict(cls=cl, sup=sup, pkg=pk, name=names[on], flags=fl, size=sz, off=of))
    return dict(base=base, names=names, imps=imps, exps=exps, end=r.o)
def scan(d):
    pk = []; o = d.find(TAG)
    while o >= 0 and (not pk or o <= pk[-1]['end'] + 64):
        t = tables(d, o); pk.append(t); o = d.find(TAG, t['end'])
    return pk
if __name__ == '__main__':
    d = open(sys.argv[1], 'rb').read(); pk = scan(d)
    for t in pk:
        print(hex(t['base']), hex(t['end']), len(t['exps']), 'exports', sum(e['size'] for e in t['exps']), 'bytes; first', t['exps'][0]['name'])
    tot = sum(sum(e['size'] for e in t['exps']) for t in pk[::2])
    print('headers end', hex(pk[-1]['end']), 'data left', len(d) - pk[-1]['end'], 'sum unique exports', tot)

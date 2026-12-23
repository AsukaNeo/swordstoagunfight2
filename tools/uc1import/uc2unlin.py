"""Rebuild a stock UC2 map as an ordinary package from its .LIN and a seek
trace (STG_LIN_TRACE, src/recomp_manual.c).

The .LIN is a recording of every read made while loading the map; the trace
gives, for each Seek of a linker's file object, the target offset and how far
into the recording the reader was. Every stretch of the recording between two
Seeks belongs to the object that sought last, at its target; the stretches of
the map's own package make the package back. (Stretches of other packages --
script objects loaded along the way -- are skipped.)

    python uc2unlin.py <map.LIN> <trace.txt> <out.unr>

Reads your own copy of the game; the output stays on your machine.
"""
import os, struct, sys
import uc2lin


def unlin(lin_path, trace_path, out_path):
    name = os.path.basename(lin_path)
    stream = open(lin_path, 'rb').read()
    ev, on = [], False
    for ln in open(trace_path):
        f = ln.split()
        if f[0] == 'begin':
            if on: break
            on = f[1].lower() == name.lower()
            ev = []
        elif on and f[0] == 'seek':
            ev.append((int(f[3], 16), int(f[2], 16), f[1], f[4] if len(f) > 4 else ''))
    if not ev:
        sys.exit(f'no seeks for {name} in the trace')
    mine = {e[2] for e in ev if e[3].lower() == name.lower()}
    pkg = uc2lin.read(lin_path)
    exps = pkg['exports']
    d = pkg['data']
    nn, no, ne, eo, ni, io = struct.unpack_from('<iiiiii', d, 12)
    # The tables follow the objects: imports, then exports.
    size = max(max(e['off'] + e['size'] for e in exps), io + 14 * ni, eo + 26 * ne)
    out = bytearray(size)
    have = bytearray(size)
    out[:ev[0][0]] = stream[:ev[0][0]]           # the header, read before any seek
    have[:ev[0][0]] = b'\1' * ev[0][0]
    ev.sort(key=lambda e: e[0])
    for i, (pos, target, proxy, _) in enumerate(ev):
        end = ev[i + 1][0] if i + 1 < len(ev) else len(stream)
        if proxy not in mine or end <= pos: continue
        n = min(end - pos, size - target)
        out[target:target + n] = stream[pos:pos + n]
        have[target:target + n] = b'\1' * n
    missing = [e for e in exps if e['size'] and not all(have[e['off']:e['off'] + e['size']])]
    open(out_path, 'wb').write(out)
    print(f'{out_path}: {size} bytes, {len(ev)} seeks, {len(exps) - len(missing)} of {len(exps)} '
          f'exports complete')
    for e in missing[:10]:
        got = sum(have[e['off']:e['off'] + e['size']])
        print(f"  incomplete: {uc2lin.class_name(pkg, e['cls'])} {e['name']} {got}/{e['size']}")
    return missing


if __name__ == '__main__':
    unlin(*sys.argv[1:4])

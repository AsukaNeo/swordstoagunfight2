"""Give a finished import (uc1build.py's output) a map name of its own, so it
is an arena beside the game's instead of standing in for the host map:

  python uc1name.py <built> <mod folder> <UC1 map> [uc1 game folder]
                    [--title=..] [--players=4] [--max=8] [--about=..]

DM-Molten becomes DM-UC1Molten: the package, its three texture and mesh files,
a sound bank of its own (cues are looked up by bank name, so two maps cannot
share the host's), and DM-UC1Molten.int (.deu .fra .ita .spa) with the title
and description the menus show. That file's [Arena] section holds the player
counts; the game's exe reads it and adds the map to the lists (src/main.c,
stg_maps). Several maps can go in one mod folder.
"""
import os, shutil, struct, sys
import uc2pkg, uc1sound

HOST = 'AcidRain'


def bank_name(m1):
    """The new bank: as long as A_AcidRain, so the 16-byte fields keep their shape."""
    return 'A_U1' + m1.split('-', 1)[1][:6].ljust(6, '_')


def new_name(m1):
    kind, rest = m1.split('-', 1)
    # Bombing Run and Domination aren't in UC2: those maps are arenas
    return '%s-UC1%s' % ('CTF' if kind == 'CTF' else 'DM', rest)


def rename_bank(built, mod, bank):
    old = 'A_' + HOST
    src = os.path.join(built, 'Sounds', old)
    xsb, xwb = (open(src + e, 'rb').read() for e in ('.xsb', '.xwb'))
    cues = {bank + k[len(old):] if k.startswith(old) else k: v
            for k, v in uc1sound.read_bank(xsb, xwb).items()}
    field = bank.encode('latin1').ljust(16, b'\0')
    if xsb[40:56].rstrip(b'\0') != old.encode():
        raise ValueError('the cue file names bank %r' % xsb[40:56])
    o = struct.unpack('<I', xwb[8:12])[0] + 8
    if xwb[o:o + 16].rstrip(b'\0') != old.encode():
        raise ValueError('the wave bank is named %r' % xwb[o:o + 16])
    xsb = xsb[:40] + field + xsb[56:]
    xwb = xwb[:o] + field + xwb[o + 16:]
    out = uc1sound.write_bank(xsb, xwb, cues)
    os.makedirs(os.path.join(mod, 'Sounds'), exist_ok=True)
    for ext, data in zip(('.xsb', '.xwb'), out):
        with open(os.path.join(mod, 'Sounds', bank + ext), 'wb') as f:
            f.write(data)
    if set(uc1sound.read_bank(*out)) != set(cues):
        raise ValueError('the renamed bank does not read back')


def title_of(m1, game):
    """UC1's own title for the map, from its .int file."""
    try:
        text = open(os.path.join(game, 'System', m1 + '.int'), 'rb').read()
        text = text.decode('utf-16' if text[:2] in (b'\xff\xfe', b'\xfe\xff') else 'latin1')
        for l in text.splitlines():
            if l.startswith('Title='):
                return l[6:].strip().strip('"')
    except OSError:
        pass
    return m1.split('-', 1)[1]


def main(built, mod, m1, game='', title='', players='4', max='8',
         about='An arena from the first Unreal Championship.'):
    host, new, bank = 'DM-' + HOST, new_name(m1), bank_name(m1)
    for d in ('XboxMaps', 'XboxTextures'):
        os.makedirs(os.path.join(mod, d), exist_ok=True)
    p = uc2pkg.Package(os.path.join(built, 'XboxMaps', host + '.unr'))
    n = 0
    for i, s in enumerate(p.names):
        if s == host:
            p.names[i] = new
        elif s.split('.')[0] == 'A_' + HOST:
            p.names[i] = bank + s[len(bank):]
        n += p.names[i] != s
    p.write(os.path.join(mod, 'XboxMaps', new + '.unr'), keep_layout=True)
    for e in ('', '_pb', '_uma'):
        shutil.copyfile(os.path.join(built, 'XboxTextures', host + e + '.xpr'),
                        os.path.join(mod, 'XboxTextures', new + e + '.xpr'))
    rename_bank(built, mod, bank)
    title = title or title_of(m1, game)
    text = ('[LevelInfo]\r\nDescription=%s\r\n\r\n[LevelInfo0]\r\nTitle="%s"\r\n\r\n'
            '[LevelSummary]\r\nTitle="%s"\r\n\r\n[Arena]\r\nRecommendedPlayers=%s\r\nMaxPlayers=%s\r\n'
            % (about, title, title, players, max))
    for lang in ('int', 'deu', 'fra', 'ita', 'spa'):
        d = os.path.join(mod, 'System', 'Localization', lang)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, new + '.' + lang), 'wb') as f:
            f.write(text.encode('latin1'))
    print('%s: "%s", bank %s, %d names changed' % (new, title, bank, n))


if __name__ == '__main__':
    kw = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--'))
    main(*[a for a in sys.argv[1:] if not a.startswith('--')], **kw)

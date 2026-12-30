"""Unreal Championship's maps for Swords to a Gunfight 2, from your own disc.

  python uc1setup.py [UC1 disc image, folder or default.xbe] [options]

    --game=<folder>   Unreal Championship 2 (default: the port's own)
    --mods=<folder>   where the maps go (default: where the port reads mods)
    --maps=Molten,..  only these
    --jobs=<n>        maps at a time (default: what the PC can take)
    --redo            build maps that are already there again
    --remove          take the maps this tool made out again
    --list            the maps it knows

With no disc given it asks for one, or takes the one it was working on. Each map is read from the disc
(discmap.py), built in Acid Rain (uc2host.py, uc1build.py) and named
(uc1name.py) in a work folder, and moved into mods\\uc1-maps only when it is
whole, so stopping it loses nothing but the maps in hand: run it again and it
goes on. Nothing of either game is changed.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# Where in Acid Rain each map stands: open air for all of it, in one zone.
MAPS = {
    'BR-Adrift': (-7072, 6351, 8667),
    'BR-Anubis': (1986, 16408, 4063),
    'BR-Disclosure': (-6266, 8714, 12366),
    'BR-Endagra': (-2503, -3873, 8332),
    'BR-EyeOFJahan': (-7856, -8284, 15023),
    'BR-Kalendra': (-1340, 5767, 3998),
    'CTF-Chrome': (6996, -220, 12297),
    'CTF-Citadel': (-803, 5700, 6955),
    'CTF-Geothermal': (8632, 10456, 10221),
    'CTF-Lavagiant2': (-5839, 646, 9117),
    'CTF-LostFaith': (5004, 4530, 3796),
    'CTF-Maul': (6154, 3916, 4579),
    'CTF-Orbital2': (8000, -4050, 9796),
    'CTF-Smote': (8244, 3499, 4754),
    'DM-Antalus': (-1832, 6846, 3236),
    'DM-Asbestos': (7500, 5500, 3000),
    'DM-Compressed': (6500, 5645, 3119),
    'DM-Curse3': (8518, 10355, 2066),
    'DM-Flux2': (6500, 5645, 3119),
    'DM-Gael': (6500, 5645, 3119),
    'DM-Insidious': (6500, 5645, 3119),
    'DM-Molten': (7066, -2642, 2132),
    'DM-Osiris2': (6500, 5645, 3119),
    'DM-Vidona': (6500, 5645, 3119),
    'DOM-Deserted': (-6328, 5559, 7376),
    'DOM-Frigid': (5689, 3807, 5053),
    'DOM-ScorchedEarth': (7495, 5000, 6856),
    'DOM-SepukkuGorge': (-3797, -2178, 9016),
    'DOM-SunTemple': (-5676, 2912, 6600),
}
# The order: two quick ones, so there is something to show within half a minute,
# then those that take longest, so none is left to run alone at the end.
FIRST = ('DM-Gael', 'DM-Antalus', 'CTF-Lavagiant2', 'DOM-Deserted', 'DOM-ScorchedEarth', 'BR-EyeOFJahan', 'BR-Endagra',
        'BR-Disclosure', 'CTF-Geothermal', 'CTF-Chrome',
        'BR-Anubis', 'CTF-Orbital2', 'DM-Asbestos', 'BR-Adrift')
UMD_SHA1 = '3a7bd7dbff5e763231fdc4624c92afa014019f3c'   # System\XBoxGame.umd, the release tested
LONGEST = 110     # of the paths in the work folder; Windows takes 259 in all
FOLDER, LIST, WORK = 'uc1-maps', 'uc1-import.json', '_uc1-import'


class Stop(Exception):
    """Something the player has to put right."""


def say(text):
    print(text, flush=True)


# -- finding things ---------------------------------------------------------

def port_folder():
    """The folder the port is in: this tool's parent, or the checkout."""
    for up in ('..', os.path.join('..', '..')):
        d = os.path.abspath(os.path.join(HERE, up))
        if any(os.path.exists(os.path.join(d, x)) for x in
               ('swordstoagunfight2.exe', 'swordstoagunfight2.ini', os.path.join('game', 'default.xbe'))):
            return d
    return os.path.dirname(HERE)


def game_folder(port):
    """Unreal Championship 2: the folder the port remembers, or its own."""
    d = ''
    try:
        import configparser
        ini = configparser.ConfigParser(strict=False, interpolation=None, allow_no_value=True)
        with open(os.path.join(port, 'swordstoagunfight2.ini'), encoding='mbcs', errors='replace') as f:
            ini.read_string(f.read())
        d = ini.get('game', 'dir', fallback='')
    except (OSError, configparser.Error):
        pass
    for x in (d, os.path.join(port, 'game')):
        if x and os.path.exists(os.path.join(x, 'XboxMaps', 'DM-AcidRain.LIN')):
            return x
    raise Stop('Unreal Championship 2 was not found. Start Swords to a Gunfight 2 once and give it '
               'your disc, then run this again.')


def ask():
    """A file dialog for the disc; '' if it is closed."""
    import ctypes
    from ctypes import wintypes as w

    class Ofn(ctypes.Structure):
        _fields_ = [('size', w.DWORD), ('owner', w.HWND), ('inst', w.HINSTANCE), ('filter', w.LPCWSTR),
                    ('custom', w.LPWSTR), ('ncustom', w.DWORD), ('index', w.DWORD), ('file', w.LPWSTR),
                    ('nfile', w.DWORD), ('ftitle', w.LPWSTR), ('nftitle', w.DWORD), ('dir', w.LPCWSTR),
                    ('title', w.LPCWSTR), ('flags', w.DWORD), ('foff', w.WORD), ('fext', w.WORD),
                    ('ext', w.LPCWSTR), ('data', w.LPARAM), ('hook', ctypes.c_void_p), ('tmpl', w.LPCWSTR),
                    ('res', ctypes.c_void_p), ('dres', w.DWORD), ('flagsex', w.DWORD)]
    buf = ctypes.create_unicode_buffer(4096)
    o = Ofn(size=ctypes.sizeof(Ofn), index=1, file=ctypes.cast(buf, w.LPWSTR), nfile=4096,
            filter='Xbox disc image or default.xbe\0*.iso;*.xiso;default.xbe\0All files\0*.*\0',
            title='Your Unreal Championship (the first game): disc image, or default.xbe of its folder',
            flags=0x1000 | 0x800 | 0x8 | 0x80000)       # must exist, keep the folder, explorer
    return buf.value if ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(o)) else ''


def mods_folder(port, game):
    """Where the port reads mods: beside the game's folder if that is called
    game, else beside its exe (src/main.c, stg_mods)."""
    game = os.path.abspath(game)
    base = os.path.dirname(game) if os.path.basename(game).lower() == 'game' else port
    return os.path.join(base, 'mods')


def is_uc1(d):
    return os.path.exists(os.path.join(d, 'System', 'XBoxGame.umd'))


WRONG = ('%s is not the first Unreal Championship. This needs that game\'s disc (2002), not '
         'Unreal Championship 2.')


def open_disc(src, work, maps):
    """The disc's folder; from an image, the files needed are copied out."""
    if os.path.basename(src).lower() == 'default.xbe':
        src = os.path.dirname(os.path.abspath(src))
    if os.path.isdir(src):
        if not is_uc1(src):
            raise Stop(WRONG % src)
        return src
    if not os.path.exists(src):
        raise Stop('%s is not there.' % src)
    import xdvd
    try:
        im = xdvd.Image(src)
    except ValueError as e:
        raise Stop('%s: %s.' % (src, e))
    if 'system/xboxgame.umd' not in im.files:
        raise Stop(WRONG % src)
    want = ['system/xboxgame.umd'] + ['system/%s%s' % (m.lower(), x) for m in maps for x in ('.lin', '.int')]
    want = [x for x in want if x in im.files] + [x for x in im.files if x.startswith('sounds/')]
    need = sum(im.files[x][2] for x in want)
    to = os.path.join(work, 'disc')
    os.makedirs(to, exist_ok=True)
    if shutil.disk_usage(to).free < need + (4 << 30):
        raise Stop('Not enough room: this needs about 5 GB free on %s while it works.' % os.path.splitdrive(to)[0])
    say('Reading the disc image (%d MB)...' % (need >> 20))
    for x in want:
        name, _, size = im.files[x]
        path = os.path.join(to, *name.split('/'))
        if os.path.exists(path) and os.path.getsize(path) == size:
            continue                        # (from a run that was stopped)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            im.copy(x, path + '.partial')
        except ValueError as e:
            raise Stop('%s: %s.' % (src, e))
        os.replace(path + '.partial', path)
    return to


# -- the maps -----------------------------------------------------------------

def one(m, disc, game, host, work):
    """One map, whole, in work\\ready\\<map>. Runs in a process of its own."""
    import discmap
    import lindisc
    import uc1build
    import uc1name
    os.environ['UC1_GAME'] = disc
    d = os.path.join(work, 'maps', m)
    e = discmap.Export(lindisc.Disc(disc), m)
    e.write(os.path.join(d, 'read'))
    if e.map.lost:
        raise ValueError('%d objects of the map were not found on the disc' % len(e.map.lost))
    uc1build.build(game, host, os.path.join(d, 'read'), m, os.path.join(d, 'built'), MAPS[m])
    uc1name.main(os.path.join(d, 'built'), os.path.join(d, 'ready'), m, disc)


def files_in(d):
    return sorted(os.path.relpath(os.path.join(a, f), d) for a, _, fs in os.walk(d) for f in fs)


def install(ready, out, made, m):
    """The finished files into the mod folder, the map itself last: the game
    lists each map file it finds there."""
    files = files_in(ready)
    for f in sorted(files, key=lambda f: f.startswith('XboxMaps')):
        os.makedirs(os.path.dirname(os.path.join(out, f)), exist_ok=True)
        os.replace(os.path.join(ready, f), os.path.join(out, f))
    made[m] = files
    save(out, made)


def save(out, made):
    path = os.path.join(out, LIST)
    with open(path + '.partial', 'w', encoding='utf-8') as f:
        json.dump(dict(maps=made), f, indent=1)
    os.replace(path + '.partial', path)


def load(out):
    try:
        with open(os.path.join(out, LIST), encoding='utf-8') as f:
            return json.load(f)['maps']
    except (OSError, ValueError, KeyError):
        return {}


def remove(out):
    made = load(out)
    for m in list(made):
        # (the map itself first: one half gone must not be listed)
        for f in sorted(made[m], key=lambda f: not f.startswith('XboxMaps')):
            path = os.path.abspath(os.path.join(out, f))
            if path.startswith(os.path.abspath(out) + os.sep) and os.path.exists(path):
                os.remove(path)
        del made[m]
        save(out, made)
    if os.path.exists(os.path.join(out, LIST)):
        os.remove(os.path.join(out, LIST))
    for a, _, _ in sorted(os.walk(out), reverse=True):
        if not os.listdir(a):
            os.rmdir(a)


def jobs_for_pc():
    """Maps at a time: half the PC's threads, 3 GB of free memory each (a big
    one took 2.7)."""
    import ctypes

    class Mem(ctypes.Structure):
        _fields_ = [('size', ctypes.c_uint32), ('load', ctypes.c_uint32)] + \
                   [(k, ctypes.c_uint64) for k in ('total', 'free', 'a', 'b', 'c', 'd', 'e')]
    x = Mem(size=ctypes.sizeof(Mem))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(x))
    return max(1, min(8, (os.cpu_count() or 2) // 2, x.free // (3 << 30)))


def only_one(work):
    """Stops a second import at the same time, and has Windows end the maps
    in hand with this process, however it ends."""
    import ctypes
    import msvcrt
    only_one.lock = open(os.path.join(work, 'running'), 'w')
    try:
        msvcrt.locking(only_one.lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        raise Stop('The import is running already, in another window.')
    k = ctypes.WinDLL('kernel32')
    k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = ctypes.c_void_p
    job = ctypes.c_void_p(k.CreateJobObjectW(None, None))
    limits = (ctypes.c_uint64 * 18)()       # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    limits[2] = 0x2000                      # LimitFlags: KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(job, 9, limits, ctypes.sizeof(limits))
    k.AssignProcessToJobObject(job, ctypes.c_void_p(k.GetCurrentProcess()))


def build_all(todo, disc, game, host, work, out, made, jobs):
    """Every map, `jobs` at a time, at low priority: [(map, what went wrong)]."""
    env = dict(os.environ, PYTHONUTF8='1', OPENBLAS_NUM_THREADS='1',
               PYTHONHASHSEED='0')      # (the same files on every PC)
    env.setdefault('UC1_THREADS', '2')
    # uc1_maps.exe always runs this file; a Python has to be told
    me = [sys.executable] if 'python' not in os.path.basename(sys.executable).lower() else \
         [sys.executable, '-B', os.path.abspath(__file__)]
    logs = os.path.join(work, 'logs')
    os.makedirs(logs, exist_ok=True)
    left, running, failed, done, t0 = list(todo), {}, [], 0, time.time()
    try:
        while left or running:
            while left and len(running) < jobs:
                m = left.pop(0)
                d = os.path.join(work, 'maps', m)
                if os.path.exists(d):
                    shutil.rmtree(d)        # (from a run that was stopped)
                log = open(os.path.join(logs, m + '.txt'), 'w', encoding='utf-8')
                p = subprocess.Popen([*me, '--one', m, disc, game, host, work], stdout=log,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     env=env, creationflags=0x4000)     # below normal
                running[m] = p, log, time.time()
            time.sleep(0.2)
            for m in [m for m, (p, _, _) in running.items() if p.poll() is not None]:
                p, log, t = running.pop(m)
                log.close()
                done += 1
                d = os.path.join(work, 'maps', m)
                if p.returncode == 0:
                    install(os.path.join(d, 'ready'), out, made, m)
                    what = '%d s' % (time.time() - t)
                else:
                    with open(log.name, encoding='utf-8', errors='replace') as f:
                        why = ([x.strip() for x in f if x.strip()] or ['it stopped'])[-1]
                    failed.append((m, why))
                    what = 'FAILED: ' + why
                if os.path.exists(d):
                    shutil.rmtree(d, ignore_errors=True)
                say('[%d/%d] %s: %s' % (done, len(todo), m, what))
    finally:
        for p, log, _ in running.values():
            p.kill()
            p.wait()
            log.close()
    say('Built in %d min %02d s.' % divmod(int(time.time() - t0), 60))
    return failed


def main(args):
    opt = dict((a[2:].split('=', 1) + ['1'])[:2] for a in args if a.startswith('--'))
    bad = set(opt) - {'game', 'mods', 'maps', 'jobs', 'redo', 'remove', 'list'}
    if bad:
        raise Stop('Unknown option --%s.\n\n%s' % (bad.pop(), __doc__))
    if 'list' in opt:
        return say('\n'.join(MAPS))
    port = port_folder()
    game = os.path.abspath(opt['game']) if opt.get('game') else game_folder(port)
    mods = os.path.abspath(opt.get('mods') or mods_folder(port, game))
    out, work = os.path.join(mods, FOLDER), os.path.join(mods, WORK)
    if 'remove' in opt:
        n = len(load(out))
        remove(out)
        return say('%d maps taken out.' % n)
    maps = list(MAPS)
    if opt.get('maps'):
        names = {k.split('-', 1)[1].lower(): k for k in MAPS} | {k.lower(): k for k in MAPS}
        maps = []
        for x in opt['maps'].split(','):
            if x.strip().lower() not in names:
                raise Stop('There is no map %s. --list shows them.' % x)
            maps.append(names[x.strip().lower()])
    import uc1name
    import uc2host
    try:
        acid = uc2host.unpack(os.path.join(game, 'XboxMaps', 'DM-AcidRain.LIN'))
    except (OSError, ValueError) as e:
        raise Stop('Unreal Championship 2 in %s: %s.' % (game, e))
    made = load(out)
    todo = [m for m in dict.fromkeys(maps) if 'redo' in opt or not
            os.path.exists(os.path.join(out, 'XboxMaps', uc1name.new_name(m) + '.unr'))]
    if not todo:
        return say('All %d maps are there already.' % len(maps))
    todo.sort(key=lambda m: FIRST.index(m) if m in FIRST else len(FIRST))
    if len(work) + LONGEST > 259:
        raise Stop("This folder's path is too long for Windows once the maps' files are in it:\n%s\n"
                   'Move the game to a shorter one, such as C:\\Games\\Swords, and choose this again.' % port)
    asked = os.path.join(work, 'source.txt')
    src = next((a for a in args if not a.startswith('--')), '')
    if not src and os.path.exists(asked):       # an import that was stopped
        with open(asked, encoding='utf-8') as f:
            src = f.read()
        if not os.path.exists(src):
            os.remove(asked)
            src = ''
    src = src or ask()
    if not src:
        raise Stop('No disc was picked; nothing was changed.')
    os.makedirs(work, exist_ok=True)
    only_one(work)
    disc = open_disc(src, work, todo)
    with open(asked, 'w', encoding='utf-8') as f:
        f.write(os.path.abspath(src))
    with open(os.path.join(disc, 'System', 'XBoxGame.umd'), 'rb') as f:
        if hashlib.sha1(f.read()).hexdigest() != UMD_SHA1:
            say('Note: this is not the release of Unreal Championship this was tested with. Trying anyway.')
    host = os.path.join(work, 'DM-AcidRain.unr')
    with open(host, 'wb') as f:
        f.write(acid)
    jobs = max(1, int(opt['jobs'])) if opt.get('jobs') else jobs_for_pc()
    say('Building %d maps, %d at a time. This takes a while; you can stop it and go on later.'
        % (len(todo), min(jobs, len(todo))))
    failed = build_all(todo, disc, game, host, work, out, made, jobs)
    if failed:
        # what the disc gave stays for the next try, and the logs to report;
        # it asks for the disc again, in case that is what is wrong
        os.remove(asked)
        raise Stop('%d of %d maps failed: %s.\nWhat happened is in %s' % (
            len(failed), len(todo), ', '.join(m for m, _ in failed), os.path.join(work, 'logs')))
    only_one.lock.close()
    shutil.rmtree(work, ignore_errors=True)
    say('Done. Start the game: the maps are in its map lists, and in Classic Unreal Maps.')


if __name__ == '__main__':
    if sys.argv[1:2] == ['--one']:
        one(*sys.argv[2:])
    else:
        try:
            main(sys.argv[1:])
        except Stop as e:
            say(str(e))
            sys.exit(1)
        except KeyboardInterrupt:
            say('Stopped. Run it again to go on.')
            sys.exit(2)

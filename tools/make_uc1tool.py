"""The uc1tool folder a release carries for uc1_maps.exe: the import tools,
and as much of Python, numpy and Pillow as they use.

  python tools/make_uc1tool.py <out folder> [--python=<a Python 3.10 folder>]

Everything is copied from a python.org Python 3.10 with numpy and Pillow
installed (all three may be passed on; their licences go along). The standard
library goes in as one zip of compiled files. FreeType, WebP and the like in
Pillow stay out: nothing here uses them.
"""
import glob
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
PYTHON = os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs', 'Python', 'Python310')
# The import's own files; the first tools for looking into a .lin stay home.
TOOLS = ('bcn discmap discvals linstream lindisc props119 uc1build uc1level uc1name uc1nav uc1pixels uc1setup '
         'uc1sheet uc1sound uc2host uc2mesh uc2pkg uc2props uc2tex uc2lin upkg xdvd').split()
LIB_OUT = ('test', 'tests', 'idlelib', 'tkinter', 'turtledemo', 'ensurepip', 'lib2to3', 'site-packages',
           'distutils', 'venv', 'pydoc_data', 'curses', 'sqlite3', '__pycache__', 'msilib', 'dbm', 'wsgiref')
PYDS = ('_ctypes', '_hashlib', '_socket', 'select', '_bz2', '_lzma', '_decimal', '_queue')
DLLS = ('libffi-7', 'libcrypto-1_1')
NUMPY_OUT = ('tests', 'f2py', '__pycache__', 'distutils', '_pyinstaller', 'doc')
PIL_IN = ('_imaging.', '_imagingmath.')


def python():
    """The Python 3.10 this has to be run with."""
    return os.path.join(PYTHON, 'python.exe')


def put(src, *to):
    to = os.path.join(*to)
    os.makedirs(os.path.dirname(to), exist_ok=True)
    shutil.copyfile(src, to)


def tree(src, to, out, keep):
    for a, ds, fs in os.walk(src):
        ds[:] = sorted(d for d in ds if d not in out)
        for f in sorted(fs):
            if keep(f):
                put(os.path.join(a, f), to, os.path.relpath(os.path.join(a, f), src))


def make(out, python=PYTHON):
    site = os.path.join(python, 'Lib', 'site-packages')
    v = subprocess.run([os.path.join(python, 'python.exe'), '-c', 'import sys;print(sys.version_info[:2])'],
                       capture_output=True, text=True, check=True).stdout.strip()
    if v != '(3, 10)' or sys.version_info[:2] != (3, 10):
        sys.exit('run this with, and point --python at, Python 3.10 (compiled files are for one version)')
    if os.path.exists(out):
        sys.exit('%s is there already' % out)
    put(os.path.join(python, 'python310.dll'), out, 'python310.dll')
    for n in PYDS:
        put(os.path.join(python, 'DLLs', n + '.pyd'), out, n + '.pyd')
    for n in DLLS:
        put(os.path.join(python, 'DLLs', n + '.dll'), out, n + '.dll')
    for n in ('vcruntime140.dll', 'vcruntime140_1.dll'):
        put(runtime(python, n), out, n)
    lib = os.path.join(python, 'Lib')
    with tempfile.TemporaryDirectory() as tmp, \
            zipfile.ZipFile(os.path.join(out, 'python310.zip'), 'w', zipfile.ZIP_DEFLATED) as z:
        for a, ds, fs in os.walk(lib):
            ds[:] = sorted(d for d in ds if d not in LIB_OUT)
            for f in sorted(fs):
                if f.endswith('.py'):
                    rel = os.path.relpath(os.path.join(a, f), lib)
                    c = py_compile.compile(os.path.join(a, f), os.path.join(tmp, 'x.pyc'), rel, doraise=True,
                                           invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
                    z.write(c, rel + 'c')
    keep = lambda f: f.endswith(('.py', '.pyd', '.dll'))
    tree(os.path.join(site, 'numpy'), os.path.join(out, 'numpy'), NUMPY_OUT, keep)
    tree(os.path.join(site, 'numpy.libs'), os.path.join(out, 'numpy.libs'), (), keep)
    tree(os.path.join(site, 'PIL'), os.path.join(out, 'PIL'), ('__pycache__',),
         lambda f: f.endswith('.py') or f.endswith('.pyd') and f.startswith(PIL_IN))
    for t in TOOLS:
        put(os.path.join(ROOT, 'tools', 'uc1import', t + '.py'), out, 'uc1import', t + '.py')
    put(os.path.join(python, 'LICENSE.txt'), out, 'licenses', 'Python-LICENSE.txt')
    put(glob.glob(os.path.join(site, 'numpy-*.dist-info', 'LICENSE.txt'))[0], out, 'licenses', 'numpy-LICENSE.txt')
    put(glob.glob(os.path.join(site, 'pillow-*.dist-info', 'licenses', 'LICENSE'))[0],
        out, 'licenses', 'Pillow-LICENSE.txt')
    # The only places this Python looks in; no "import site", so no others.
    with open(os.path.join(out, 'python310._pth'), 'w', newline='\r\n') as f:
        f.write('python310.zip\n.\nuc1import\n')
    size = sum(os.path.getsize(os.path.join(a, f)) for a, _, fs in os.walk(out) for f in fs)
    print('%s: %.1f MB' % (out, size / 1048576))


def runtime(folder, n):
    """Microsoft's runtime DLL: Python's own copy, or the redistributable's."""
    p = os.path.join(folder, n)
    if os.path.exists(p):
        return p
    sys.path.insert(0, os.path.join(ROOT, 'tools'))
    import make_release
    return make_release.runtime_dlls()[n]


if __name__ == '__main__':
    kw = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--'))
    make(*[a for a in sys.argv[1:] if not a.startswith('--')], **kw)

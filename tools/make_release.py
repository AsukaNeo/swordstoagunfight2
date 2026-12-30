#!/usr/bin/env python3
"""make_release.py - build Swords to a Gunfight 2's downloadable zip. Run from the repo root.

  py -3 tools/make_release.py --version 0.9.0-beta [--xbe <default.xbe>]...
                              [--skip-build] [--allow-dirty]

Release builds can only be made on a machine with the game: the code inside
swordstoagunfight2.exe is lifted from the player's own default.xbe (src/recomp/gen,
never committed), so no CI can build it. Build from clean worktrees of the
tag (this folder and ../xboxrecomp at v0.19.0 with patches/ applied), with
src/recomp/gen copied in. This script:

  1. configures build-release/ with -DSTG_RELEASE=ON (no search of this
     machine's game folders; see CMakeLists.txt) and builds it;
  2. assembles dist/swordstoagunfight2-<version>/ from an allow-list: the game, a short
     player README, the licences (no ini: the first settings save writes one);
  3. zips it, then checks the zip holds exactly the allow-list, no game files,
     and no piece of the --xbe (the game's own program) inside the exe.

Nothing is published: upload the zip yourself (a GitHub release).
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_uc1tool

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TOOLKIT = os.path.abspath(os.path.join(ROOT, "..", "xboxrecomp"))
BUILD = os.path.join(ROOT, "build-release")
DIST = os.path.join(ROOT, "dist")


def runtime_dlls():
    """Published name -> source: Microsoft's Visual C++ runtime, beside the exe.

    The exe imports it and a clean Windows has none, so without these the game
    does not start there. They can't be linked in: the Vulkan SDK's glslang is
    built for the DLL runtime. From Build Tools' redistributable folder."""
    roots = [os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")]
    found = []
    for r in filter(None, roots):
        found += glob.glob(os.path.join(r, "Microsoft Visual Studio", "*", "*", "VC", "Redist",
                                        "MSVC", "*", "x64", "Microsoft.VC*.CRT"))
    if not found:
        sys.exit("no Visual C++ redistributable folder found (Build Tools' VC\\Redist)")
    newest = max(found, key=lambda p: [int(n) for n in
                                       os.path.basename(os.path.dirname(os.path.dirname(p))).split(".")
                                       if n.isdigit()])
    return {n: os.path.join(newest, n)
            for n in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")}


# Published name -> source. Nothing else may be in the zip.
def allow_list(game_exe, maps_exe, tool):
    return {
        "swordstoagunfight2.exe": game_exe,
        # The Unreal Championship map import and the Python that runs it.
        "uc1_maps.exe": maps_exe,
        **{"uc1tool/" + os.path.relpath(os.path.join(a, f), tool).replace(os.sep, "/"): os.path.join(a, f)
           for a, _, fs in os.walk(tool) for f in sorted(fs)},
        "README.txt": None,                     # generated
        # How RecompLauncher sets the game up; the game itself never reads it.
        "recomplauncher.json": os.path.join(ROOT, "recomplauncher.json"),
        **runtime_dlls(),
        # No vulkan.pipelist: its vertex shaders are translated from the game's own
        # vertex programs. Each player's PC builds its own in shadercache.
        "licenses/swordstoagunfight2-LICENSE.txt": os.path.join(ROOT, "LICENSE"),
        "licenses/swordstoagunfight2-NOTICE.txt": os.path.join(ROOT, "NOTICE"),
        "licenses/xboxrecomp-LICENSE.txt": os.path.join(TOOLKIT, "LICENSE"),
        "licenses/xboxrecomp-NOTICE.txt": os.path.join(TOOLKIT, "NOTICE"),
        "licenses/LGPL-2.1.txt": os.path.join(TOOLKIT, "LICENSES", "LGPL-2.1.txt"),
        # glslang is linked in for the Vulkan renderer (xboxrecomp NOTICE).
        "licenses/glslang-LICENSE.txt": os.path.join(ROOT, "licenses", "glslang-LICENSE.txt"),
    }


FORBIDDEN_EXT = (".xbe", ".iso", ".xiso", ".wma", ".xmv", ".bik", ".wav", ".bmp",
                 ".png", ".log", ".c", ".h", ".pdb", ".json", ".zal", ".geo", ".txr", ".pipelist")


def run(cmd):
    print(">", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True)


def probes_of(path):
    """The XBE's header and windows of varied bytes from across it."""
    data = open(path, "rb").read()
    probes = [data[:256]]
    for start in range(len(data) // 8, len(data), len(data) // 8):
        for o in range(start, min(start + 65536, len(data) - 128), 64):
            if len(set(data[o:o + 128])) >= 32:     # padding is in any exe
                probes.append(data[o:o + 128])
                break
    return probes


def verify(zip_path, names, exes, xbes):
    problems = []
    # Every Visual C++ runtime DLL an exe names has to be in the zip.
    for exe in exes:
        for dll in set(re.findall(rb"(?:msvcp|vcruntime|concrt|vcomp)[0-9a-z_]*\.dll",
                                  open(exe, "rb").read().lower())):
            if dll.decode() not in names:
                problems.append("%s needs %s, which the zip lacks" % (os.path.basename(exe), dll.decode()))
    with zipfile.ZipFile(zip_path) as z:
        listed = [i.filename for i in z.infolist() if not i.is_dir()]
    root = listed[0].split("/", 1)[0] + "/" if listed else ""
    rel = sorted(n[len(root):] for n in listed)
    if rel != sorted(names):
        problems.append("zip contents differ from the allow-list: %s" %
                        sorted(set(rel) ^ set(names)))
    for n in rel:
        if n.lower().endswith(FORBIDDEN_EXT) and n != "recomplauncher.json":
            problems.append("forbidden file type in zip: " + n)
    if not xbes:
        problems.append("no --xbe given: the exes were not checked for game code")
    for xbe in xbes:
        probes = probes_of(xbe)
        for exe in exes:
            data = open(exe, "rb").read()
            hits = sum(1 for p in probes if p and p in data)
            print("%s vs %s: %d of %d probes found" % (os.path.basename(exe), xbe, hits, len(probes)))
            if hits:
                problems.append("%d probes from %s found inside %s" % (hits, xbe, exe))
    for exe in exes:
        data = open(exe, "rb").read().lower()
        for marker in (ROOT, TOOLKIT):
            if marker.lower().encode() in data:
                print("warning: %s contains a path from this machine (%s)" % (exe, marker))
    return problems


def uncommitted(repo, paths):
    try:
        out = subprocess.run(["git", "status", "--short", "--"] + paths, cwd=repo,
                             capture_output=True, text=True, check=True)
        return out.stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        return ["(could not run git in %s)" % repo]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--version", required=True)
    ap.add_argument("--xbe", action="append", default=[],
                    help="a game's default.xbe to check the exes against (repeat)")
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="test build: allow uncommitted source changes")
    args = ap.parse_args()
    version = args.version

    dirty = ["game repo: " + l for l in uncommitted(ROOT, ["src", "tools/uc1import", "CMakeLists.txt", "patches", "seeds"])]
    if dirty:
        print("uncommitted source changes:\n  " + "\n  ".join(dirty))
        if not args.allow_dirty:
            sys.exit("commit them first, or pass --allow-dirty for a test build "
                     "that must not be published")
        version += "-dirty"

    if not args.skip_build:
        run(["cmake", "-S", ".", "-B", BUILD, "-A", "x64", "-DSTG_RELEASE=ON",
             "-DSTG_VERSION=" + version])
        run(["cmake", "--build", BUILD, "--config", "Release", "--target", "swordstoagunfight2",
             "uc1_maps", "--", "-m"])
    game = os.path.join(BUILD, "Release", "swordstoagunfight2.exe")
    if not os.path.isfile(game):
        sys.exit("no release exe at %s; build it first" % game)
    maps = os.path.join(BUILD, "Release", "uc1_maps.exe")
    if not os.path.isfile(maps):
        sys.exit("no %s; build it first" % maps)
    tool = os.path.join(BUILD, "uc1tool")
    if os.path.isdir(tool):
        shutil.rmtree(tool)
    run([make_uc1tool.python(), "-B", os.path.join("tools", "make_uc1tool.py"), tool])

    name = "swordstoagunfight2-%s" % version
    stage = os.path.join(DIST, name)
    if os.path.isdir(stage):
        shutil.rmtree(stage)
    os.makedirs(os.path.join(stage, "licenses"))
    files = allow_list(game, maps, tool)
    for dest, src in files.items():
        if src:
            if not os.path.isfile(src):
                sys.exit("missing %s (for %s)" % (src, dest))
            to = os.path.join(stage, *dest.split("/"))
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copyfile(src, to)
    readme = open(os.path.join(ROOT, "tools", "release_readme.txt"), encoding="utf-8").read()
    with open(os.path.join(stage, "README.txt"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(readme.replace("{version}", version))

    zip_path = os.path.join(DIST, name + "-windows-x64.zip")
    if os.path.exists(zip_path):
        os.remove(zip_path)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for dest in files:
            z.write(os.path.join(stage, *dest.split("/")), name + "/" + dest)

    problems = verify(zip_path, list(files), (game, maps), args.xbe)
    if problems:
        for p in problems:
            print("PROBLEM:", p)
        sys.exit("the zip failed its checks; do not publish it")
    print("ok: %s (%.1f MB)" % (zip_path, os.path.getsize(zip_path) / 1048576.0))


if __name__ == "__main__":
    main()

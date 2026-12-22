<p align="center">
  <img src="assets/stg-logo-byline.png" alt="Swords to a Gunfight 2" width="720">
</p>

<p align="center">
  <b>A recompilation of <i>Unreal Championship 2: The Liandri Conflict</i> for the original Xbox, running natively on Windows.</b><br>
  You bring your own copy of the game.
</p>

<p align="center">
  <a href="https://github.com/AsukaNeo/swordstoagunfight2/releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/AsukaNeo/swordstoagunfight2?include_prereleases&label=download&color=3cc8e6"></a>
  <img alt="Version: 0.9 beta" src="https://img.shields.io/badge/version-0.9%20beta-orange">
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-blue">
  <img alt="Original: Xbox" src="https://img.shields.io/badge/original-Xbox-107C10">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-lightgrey"></a>
</p>

<p align="center">
  <a href="https://decompbuddy.com/games/unreal-championship-2-the-liandri-conflict-swords-to-a-gunfight-2-xbox"><img alt="Listed on Decomp Buddy" src="https://decompbuddy.com/badge.svg"></a>
  <a href="https://decompbuddy.com/games/unreal-championship-2-the-liandri-conflict-swords-to-a-gunfight-2-xbox?install"><img alt="Install With Decomp Buddy" src="https://decompbuddy.com/install-button.svg"></a>
</p>

<p align="center">
  <a href="https://github.com/AsukaNeo/swordstoagunfight2/releases"><b>Download</b></a>
  &nbsp;·&nbsp; <a href="#getting-started">Getting started</a>
  &nbsp;·&nbsp; <a href="#controls">Controls</a>
  &nbsp;·&nbsp; <a href="#settings">Settings</a>
  &nbsp;·&nbsp; <a href="#if-something-goes-wrong">Troubleshooting</a>
  &nbsp;·&nbsp; <a href="https://github.com/AsukaNeo/swordstoagunfight2/issues">Report a bug</a>
  &nbsp;·&nbsp; <a href="#more-ports">More ports</a>
  &nbsp;·&nbsp; <a href="https://ko-fi.com/asukaneo">Support on Ko-fi</a>
</p>

> [!WARNING]
> **Beta (0.9).** Matches play from the menus to the scoreboard, with bots,
> weapons, effects and sound, at about 45-60 fps. Some things are still rough:
> see [Known problems](#known-problems). If something goes wrong, please
> [open an issue](https://github.com/AsukaNeo/swordstoagunfight2/issues)
> with `xbox_kernel.log` attached.

## About

*Unreal Championship 2: The Liandri Conflict* (2005) is the Xbox's arena shooter of
swords, guns and adrenaline moves. **Swords to a Gunfight 2** turns the game's own
Xbox code into C and compiles it for a modern PC, so it runs natively, with no
emulator, at higher resolutions. Nothing from the game is included here: it runs only with
your own copy, which it checks at start-up (see
[Getting started](#getting-started)).

## What you get

### Up to 16 fighters

The console fills most arenas with 2 to 6 fighters. Here you choose: **Settings
> Gameplay > Fighters**, from the game's own count up to **16**, you and the
bots together, in every arena. Pick it on the title screen before you play, or
in game (F10) and restart. The lobby lists eight; the rest drop in as the match
starts.

| | Xbox | Swords to a Gunfight 2 |
|---|---|---|
| Fighters per match | 2 to 6 by arena (8 at most) | **Up to 16** in every arena |
| Resolution | 640x480 | Up to 5120x3840 |
| Image options | None | Anisotropic filtering, sharpening, SMAA or FXAA, AMD FSR 1 upscaling, HUD upscaling |
| Display | Your TV | Windowed or fullscreen |
| Controls | Xbox pad | Xbox and PlayStation pads, or the keyboard |
| Saves | The console's hard drive | A `saves` folder next to the exe |

## Status

- ✅ The menus, single-player matches against bots, the HUD and the scoreboard
- ✅ GPU renderer (Direct3D 11) with characters, shadows, explosions and the screen effects
- ✅ Music, speech and sound effects
- ✅ A title screen and a settings menu (also over the game on F10) shared by every AsukaNeo port
- 🚧 See [Known problems](#known-problems) below

It has only been tested on an NVIDIA GeForce RTX 5080. Reports from other
graphics cards are very welcome.

### Known problems

- **Shadows can flicker** now and then.
- **Sound can sound a little garbled** at times.
- Rarely, the game **slows to a crawl in the menus before a match** and doesn't
  recover; restart it if that happens.
- The frame rate dips below 60 in busy moments, and there's a **short stutter**
  now and then.
- Now and then a **stretched shape flashes up** for a single frame.
- The Vulkan renderer plays matches but has had less testing; Direct3D 11 is the
  default.
- Online play (Xbox Live) and split-screen haven't been tried.

## Getting started

**What you need:**

- *Unreal Championship 2: The Liandri Conflict* for the original Xbox, as a disc image (`.iso`)
  or its files (`default.xbe` and the rest of the disc). Only one release works, because
  Swords to a Gunfight 2 is built from its exact program; check yours against
  the table below
- 64-bit Windows 10 or 11 and a graphics card that does Direct3D 11
- About 3 GB of free disk space if you start from a disc image, which is
  unpacked next to the exe

| | |
|---|---|
| Region | USA / Europe (one disc for both) |
| Title ID | 4D570021, version 1 |
| `default.xbe` SHA-1 | `1f6e3417b6a912b5d3503593fd54d9b7a92c4bd0` |

**Then:**

1. Grab the latest `swordstoagunfight2-…-windows-x64.zip` from
   [Releases](https://github.com/AsukaNeo/swordstoagunfight2/releases) and
   unzip it wherever you like (not Program Files).
2. Run `swordstoagunfight2.exe` and point it at your disc image or
   `default.xbe`, or drop either onto the exe. It checks that it's the right
   release first. A disc image is unpacked into a `game` folder next to the
   exe; a folder of game files is used where it is.
3. You'll land on the title card: Play, Settings or Exit.

To update, unzip the new version over the old one. Your saves and settings stay
put.

## Controls

Any Xbox-style controller works, and so do the DualShock 4 and DualSense, with
the game's own layout.

**Keyboard:** WASD or the keypad is the left stick, IJKL the right stick, the
arrow keys the D-pad, Z/X/C/V the A/B/X/Y buttons, 1 and 3 the triggers, Q and
E White and Black, Shift and Ctrl the stick clicks, Enter Start and Backspace
Back.

| Key | What it does |
|---|---|
| F10, or Back+Start | Settings menu |
| Alt+Enter or F11 | Windowed or fullscreen |
| F12 | Screenshot |

## Settings

Press **F10**, or **Back+Start** on the pad, at any time, or choose Settings on
the title card:

- **Fullscreen**, **VSync**, **Scale** (fit, integer or stretch) and the
  **Filter** used to scale the picture to your window
- **Renderer**: Direct3D 11 (the default) or Vulkan on the GPU, or the console's
  way on the CPU
- **Render resolution**: up to 8x the Xbox's (5120x3840)
- **Anisotropic filtering** up to 16x, **Sharpening** (AMD FidelityFX CAS),
  **Anti-aliasing** (SMAA or FXAA), **FSR 1** as the window filter, **HUD and
  menu upscaling** and **Brightness**
- **Rumble**, an extra **stick dead zone** and **square stick**
- **PlayStation pads**: DualShock 4 and DualSense work directly, by USB or
  Bluetooth
- **Master volume**, **Take screenshot**, **Save settings**, **Exit to Windows**
- **Fighters** per match, up to 16 (see [Up to 16 fighters](#up-to-16-fighters))

Everything is saved to `swordstoagunfight2.ini` next to the exe.

**Fighters** (Gameplay) works in every arena whose rules leave **Bots** on
Auto, the default. Your game files aren't changed: an edited copy of the arena
list goes into the cache folder. For a count the menu doesn't offer, put
`fighters=` with any number from 2 to 16 under `[game]` in
`swordstoagunfight2.ini`.

## If something goes wrong

**It froze, closed or slowed right down.** Please open an
[issue](https://github.com/AsukaNeo/swordstoagunfight2/issues) saying where
it happened (which menu or map, how long you'd been playing) and attach
`xbox_kernel.log`, next to the exe. Each start replaces the log, so grab it
before you run the game again. Please don't attach game files.

**Windows or my antivirus warns about the exe.** The exe isn't code signed, so
SmartScreen may say it's from an unknown publisher (More info → Run anyway).
Windows 11's Smart App Control blocks unsigned programs outright, so you'd have
to turn it off. You can always [build it yourself](#building-it-yourself).

**"Not the supported version".** Only the release in the table above works.

**I want to go back to the default settings.** Delete `swordstoagunfight2.ini`.

**Where are my saves?** In the `saves` folder next to the exe. Copy it along
when you move or update.

## Building it yourself

You need [Build Tools for Visual Studio 2022](https://visualstudio.microsoft.com/downloads/#build-tools-for-visual-studio-2022)
with **Desktop development with C++**, [CMake](https://cmake.org/download/),
[Python 3.8+](https://www.python.org/downloads/) with `capstone`
(`py -3 -m pip install capstone`) and [Git for Windows](https://git-scm.com/download/win).

1. Clone this repository, and next to it the toolkit at its supported version,
   with this project's patch (the toolkit folder must be called `xboxrecomp`):
   ```bash
   git clone --branch v0.19.0 https://github.com/sp00nznet/xboxrecomp.git
   cd xboxrecomp && git apply ../swordstoagunfight2/patches/xboxrecomp-local.patch
   ```
2. Put your game in `swordstoagunfight2/game` (`default.xbe` and the rest
   of the disc's files).
3. In Git Bash, in the repository: `./lift.sh` turns the game's code into C in
   `src/recomp/gen/` (a few minutes). It is made from your copy and never
   committed.
4. `cmake -S . -B build -A x64`, then
   `cmake --build build --config Release --target swordstoagunfight2`.
5. Run `build/Release/swordstoagunfight2.exe`.

For testing, `./run.sh <name>` runs the build with its log in
`logs/<name>.log`. Release zips come from `tools/make_release.py`, which builds
with `STG_RELEASE=ON` and checks that no piece of the game's program is inside
the exe.

## More ports

The other Xbox games I've recompiled to run natively on Windows. Each one
needs your own copy of the game.

| Port | Plays |
|---|---|
| [Exonerated](https://github.com/AsukaNeo/Exonerated) | *Deathrow* |
| [Aggro Royale](https://github.com/AsukaNeo/aggro-royale) | *Aggressive Inline* |
| [AgesGT Offline](https://github.com/AsukaNeo/agesgt-offline) | *Sega GT Online* |
| [Famous Biker 2](https://github.com/AsukaNeo/famous-biker-2) | *Dave Mirra Freestyle BMX 2* |
| [BMX After Dark](https://github.com/AsukaNeo/bmx-after-dark) | *BMX XXX* |
| [IronWing](https://github.com/AsukaNeo/ironwing) | *GunValkyrie* (beta) |
| [Titanium Legion](https://github.com/AsukaNeo/titanium-legion) | *Steel Battalion* (alpha in progress: the first mission plays) |

All of them, new ones included, are listed at
[github.com/AsukaNeo](https://github.com/AsukaNeo). In the game,
**Settings > About** has the same links.

## Credits

- **[xboxrecomp](https://github.com/sp00nznet/xboxrecomp)** by sp00nz and
  contributors, the base this project is built on
- **[xemu](https://github.com/xemu-project/xemu)**, the reference for Xbox
  hardware behaviour
- **[ClydeyEXE](https://github.com/ClydeyEXE)**, whose port of the same game
  contributed the reverb, the movie decoder speed-up and other fixes
- linuxopt's notes from their own port of the game, which pointed the way to
  the prebuilt-pushbuffer fix (ideas only, no code)
- aknavj's [xboxrecomp fork](https://github.com/aknavj/xboxrecomp), for the
  Direct3D 11 back end, and apexJCL's, for the square stick and lifter fixes
- AMD's FidelityFX CAS

Licences and details for all of these are in [NOTICE](NOTICE).

## Support

If you'd like to support this and the other ports, you can buy me a coffee on
[Ko-fi](https://ko-fi.com/asukaneo).

## AI assistance

AI (**Claude Opus 5.5**) was used as a development assistant for the intensely time-consuming recompilation work, to make this project a reality sooner. Human-made decompilation projects are the gold standard. View the use of AI in this project in whatever way feels most appropriate to you.

## Legal

Swords to a Gunfight 2 is an unofficial, free fan project. It isn't affiliated
with, endorsed by or sponsored by Epic Games, Midway or Microsoft. *Unreal
Championship 2: The Liandri Conflict* and Xbox belong to their owners and are
named only to say what this works with. No logo, box art or other artwork from
the game is used; the Swords to a Gunfight 2 logo was made for this project.

**This repo** holds no game code, data or assets: only original source, scripts
and a patch against xboxrecomp.

**The download** holds the program, which contains code translated from the
game's executable, and no textures, models, sound, music, movies, levels or disc
files. It does nothing without your own copy of the game, which it checks at
every start. Please don't ask for game files or disc images, and don't share them.

The MIT licence ([LICENSE](LICENSE), [NOTICE](NOTICE)) covers this project's own
code. The software comes as is, without warranty of any kind.

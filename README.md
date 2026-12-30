<p align="center">
  <img src="assets/stg-logo-byline.png" alt="Swords to a Gunfight 2" width="720">
</p>

<p align="center">
  <b><i>Unreal Championship 2: The Liandri Conflict</i> for the original Xbox, recompiled to run natively on Windows.</b><br>
  You bring your own copy of the game.
</p>

<p align="center">
  <a href="https://github.com/AsukaNeo/swordstoagunfight2/releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/AsukaNeo/swordstoagunfight2?include_prereleases&label=download&color=3cc8e6"></a>
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-blue">
  <img alt="Original: Xbox" src="https://img.shields.io/badge/original-Xbox-107C10">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-lightgrey"></a>
</p>

<p align="center">
  <a href="https://decompbuddy.com/games/unreal-championship-2-the-liandri-conflict-swords-to-a-gunfight-2-xbox"><img alt="Listed on Decomp Buddy" src="https://decompbuddy.com/badge.svg"></a>
  <a href="https://decompbuddy.com/games/unreal-championship-2-the-liandri-conflict-swords-to-a-gunfight-2-xbox?install"><img alt="Install With Decomp Buddy" src="https://decompbuddy.com/install-button.svg"></a>
</p>

<p align="center">
  <a href="#getting-started">Getting started</a>
  &nbsp;·&nbsp; <a href="#controls-and-settings">Settings</a>
  &nbsp;·&nbsp; <a href="#if-something-goes-wrong">Troubleshooting</a>
  &nbsp;·&nbsp; <a href="CHANGELOG.md">Changelog</a>
  &nbsp;·&nbsp; <a href="https://github.com/AsukaNeo/swordstoagunfight2/issues">Report a bug</a>
  &nbsp;·&nbsp; <a href="#more-from-me">More from me</a>
  &nbsp;·&nbsp; <a href="https://ko-fi.com/asukaneo">Support on Ko-fi</a>
</p>

> [!NOTE]
> **The maps from the first *Unreal Championship* are a beta feature.** All 29
> can be played with bots, but some of the scenery still differs from the
> original: see [In progress and known issues](#in-progress-and-known-issues).

## About

*Unreal Championship 2: The Liandri Conflict* (2005) is the Xbox's arena shooter of
swords, guns and adrenaline moves. **Swords to a Gunfight 2** turns the game's own
Xbox code into C and compiles it for a modern PC, so it runs natively, with no
emulator, at higher resolutions. Nothing from the game is included here: it runs only with
your own copy, which it checks at start-up (see
[Getting started](#getting-started)).

## What you get

Matches play from the menus to the scoreboard, with bots, weapons, effects,
music and speech.

### Play the first game's maps in the second (beta)

If you also own the first *Unreal Championship* (Xbox, 2002), Swords to a
Gunfight 2 can rebuild **29 of its maps** for *Unreal Championship 2*: Gael,
Antalus, Orbital 2, Lava Giant 2 and more, with UC2's fighters, swords and
adrenaline moves, and with bots. Choose **Add UC1 maps** on the title card and
point it at your copy; see [how](#adding-the-unreal-championship-maps-beta).

### Enhancements

- **Up to 15 bots** in every arena, where the console has 1 to 5. Set it in
  **Settings > Gameplay > Bots**; a change during a match adds or removes
  them at once
- Maps in the `mods` folder get their own places in the game's map lists
- Up to 5120x3840 instead of 640x480
- Anisotropic filtering, sharpening, SMAA or FXAA, AMD FSR 1 and HUD upscaling
- Windowed or fullscreen
- Xbox and PlayStation pads, or the keyboard
- Saves in a `saves` folder next to the exe

### In progress and known issues

- On the *Unreal Championship* maps (beta): some grass and signs are missing,
  fog and far lava can look different, the largest maps (Chrome, Adrift) run
  at about 50 fps, and Bombing Run and Domination maps play as deathmatch
- Shadows can flicker now and then
- Rarely, the game can freeze during a match while the controller rumbles
- Sound can be a little garbled at times
- Rarely, the game slows to a crawl in the menus before a match; restart it if that happens
- The frame rate dips below 60 in busy moments, with a short stutter now and then
- Now and then a stretched shape flashes up for a single frame
- The Vulkan renderer has had less testing; Direct3D 11 is the default
- Online play and split-screen haven't been tried
- It has only been tested on an NVIDIA GeForce RTX 5080. Reports from other graphics cards are very welcome.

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
3. You'll land on the title card: choose Play.

To update, unzip the new version over the old one. Your saves and settings stay
put.

## Adding the Unreal Championship maps (beta)

You need your own copy of the first *Unreal Championship* for the original
Xbox, as a disc image or its files, and about 5 GB of free disk space while it
works.

1. Choose **Add UC1 maps** on the title card, then your disc image or
   `default.xbe`.
2. The card counts the maps as they are built. All 29 take from a few minutes
   to half an hour, depending on your PC. Play stops it, and next time it
   carries on from there.
3. The maps are in the game's own map lists, and together under Classic.

The maps are built on your PC from your copy. None are included in the download.

## Controls and settings

Any Xbox-style controller works, and so do the DualShock 4 and DualSense, with rumble. The keyboard works too.

Press **F10** (or **Back+Start** on a pad) at any time for the settings menu. Everything is there, including the controls for your pad or keyboard, and it's saved in `swordstoagunfight2.ini` next to the game. **F11** switches between windowed and fullscreen, and **F12** takes a screenshot.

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

## More from me

All of my other ports are listed on my [GitHub page](https://github.com/AsukaNeo).
If you'd like to support them, you can buy me a coffee on
[Ko-fi](https://ko-fi.com/asukaneo).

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

<p align="center">
  <img src="assets/asukaneo-mark.png" alt="AsukaNeo" width="96">
</p>

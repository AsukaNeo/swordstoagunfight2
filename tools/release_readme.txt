SWORDS TO A GUNFIGHT 2 {version}
A recompilation of Unreal Championship 2: The Liandri Conflict for the
original Xbox, running natively on Windows.
https://github.com/AsukaNeo/swordstoagunfight2

If something goes wrong (see KNOWN PROBLEMS first), report it at
https://github.com/AsukaNeo/swordstoagunfight2/issues with xbox_kernel.log
from this folder. Never attach game files.

WHAT YOU NEED
  - Your own copy of Unreal Championship 2: The Liandri Conflict for the
    original Xbox: its disc image (.iso)
    or its files (default.xbe and the rest of the disc). Only one release
    works: title ID 4D570021 version 1 (USA / Europe), default.xbe SHA-1
    1f6e3417b6a912b5d3503593fd54d9b7a92c4bd0. Nothing from the game is
    included in this download.
  - Windows 10 or 11, 64-bit, and a graphics card with Direct3D 11.
  - An Xbox-style controller is recommended.

FIRST START
  1. Unzip this folder anywhere you like (not Program Files).
  2. Double-click swordstoagunfight2.exe and choose your copy when it
     asks (or drop the disc image or game folder onto the exe). It checks
     that this is the supported release. A disc image is unpacked into the
     "game" folder here (about 3 GB); a folder of game files is used where
     it is.
  3. Choose Play on the title card.

MAPS FROM THE FIRST UNREAL CHAMPIONSHIP (BETA, OPTIONAL)
  If you also own Unreal Championship (Xbox, 2002), this can rebuild 29 of
  its maps for this game, with bots.
  1. Choose ADD UC1 MAPS on the title card, then your copy: its disc image,
     or the default.xbe of its files.
  2. The card counts the maps as they are built. It needs about 5 GB free
     while it works, and takes from a few minutes to half an hour. Play stops
     it; choose it again another time and it goes on where it was.
  3. The maps join the game's own map lists. Bombing Run and Domination maps
     are played as deathmatch maps.
  This is a beta feature: some of the scenery still differs from the original.
  uc1_maps.exe does the same without the game; "uc1_maps.exe --remove" in a
  command window takes the maps out again.

CONTROLS
  - Xbox pads, DualShock 4 and DualSense work with the game's own layout.
  - Keyboard: WASD left stick, IJKL right stick, arrows D-pad, Z/X/C/V the
    A/B/X/Y buttons, 1 and 3 the triggers, Q/E White/Black, Shift/Ctrl the
    stick clicks, Enter Start, Backspace Back.

KNOWN PROBLEMS
  - Shadows can flicker now and then.
  - Rarely the game can freeze during a match while the controller rumbles.
  - Unreal Championship maps: some grass and signs are missing, and the
    largest (Chrome, Adrift) run at about 50 fps.
  - Sound can sound a little garbled at times.
  - Rarely the menus before a match slow to a crawl; restart if so.
  - The Vulkan renderer has had less testing; Direct3D 11 is
    the default.

SETTINGS AND SAVES
  - F10 or Back+Start: settings (render resolution, renderer, filtering),
    with Exit to Windows. F11 or Alt+Enter: windowed / full screen.
    F12: screenshot.
  - swordstoagunfight2.ini, written next to the exe when you close the settings,
    holds them. Deleting it goes back to the defaults.
  - Saves are kept in the "saves" folder here; copy it to keep them when you
    update.

LEGAL
  Swords to a Gunfight 2 is MIT-licensed open source (see the licenses
  folder). It is an independent fan project, not affiliated with Epic Games,
  Midway or Microsoft; the game and Xbox belong to their owners. It contains no game data and
  works only with your own copy. Parts of the xboxrecomp toolkit compiled
  into it are LGPL-2.1 (from xemu); their source is available at
  https://github.com/sp00nznet/xboxrecomp and this project's patch at
  https://github.com/AsukaNeo/swordstoagunfight2.
  uc1tool holds unmodified parts of Python, numpy and Pillow; their licences
  are in uc1tool\licenses.
  msvcp140.dll, vcruntime140.dll and vcruntime140_1.dll are Microsoft's Visual
  C++ runtime, included unmodified.

# Changelog

## 1.0.0 (2026-12-30)

The first full release. It takes in 0.9.2-beta, which was never published.

**New: the first game's maps (beta)**

- **Play 29 maps from the first Unreal Championship**, built on your PC from
  your own copy of that game: choose Add UC1 maps on the title card, then its
  disc image or files. They come with bots, and Capture the Flag maps play as
  that. This is a beta feature: some of the scenery still differs from the
  original.
- **Added maps show in the map lists.** A map in a mod folder that has a name
  of its own is listed beside the game's arenas, with its title, description
  and player counts, in the full list and under Classic.

**Playing**

- **Every fighter, costume and mutator is unlocked** from the start. Your
  profile isn't changed.
- **Bots, live.** Settings > Gameplay > Bots (none to 15) replaces Fighters.
  Change it with F10 during a match and bots join or leave at once. An old
  Fighters setting carries over. The ladder and Survival keep their own.
- **New menus.** The title card is a list on a slanted panel with the logo on
  the right: Play, Update (when there is one), Settings, More Ports and Exit
  to Windows. The settings tabs run across the top, so LB and RB move left and
  right along them. The text fits itself to the window, and the settings are
  regrouped.
- **F10 and Back+Start work on the title card** and open the settings there.
- **Update button.** The title card shows when a newer release is out and can
  download and install it for you, keeping your settings. Settings > System >
  Updates: Notify (the default), Auto or Off. This version is the last one you
  need to fetch by hand.
- Can be set up and updated by RecompLauncher. Started from there, the game
  leaves updates to it.

**Speed**

- **Faster in big arenas.** Getting shapes ready for the graphics card takes
  about a third less time (Direct3D 11; a little less with Vulkan).
- **Fewer stutters.** New shaders no longer hold up the frame, and the shader
  cache is saved in the background. Frames are paced more evenly.

**Fixes**

- Matches that could drop to a few frames a second, draw black walls or crash
  soon after starting.
- Objects flashing the wrong texture, or a wall vanishing, for a frame.
- The game crashing at start with Widescreen on.
- A rare freeze when a match starts, from a sound chip reset the game waited
  on for ever, and another possible one between the sound chip and the game's
  sound code.
- Loud moments with many sounds at once no longer crackle, and sound uses the
  game's own low-pass and equalizer settings.
- The title card being skipped when Enter or A was still held from starting
  the game, and keys pressed quickly in the menus getting lost.
- Changes made in game are saved when you close the menu.
- The About tab shows every row again; the last ones had been cut off.
- A damaged disc image is refused with a message, instead of leaving files out.
- On Intel graphics with Vulkan, a workaround for small light squares
  flickering on some surfaces. Not tested on an Intel card yet.
- The download includes the Visual C++ runtime the game needs, so it starts on
  a fresh Windows too.
- The last 20 plays' logs are kept in the `logs` folder, and the screen stays
  awake while you play.

Known: rarely, the game can freeze during a match while the controller
rumbles, or slow to a crawl in the menus before one.

## 0.9.1-beta (2026-12-22)

- **Up to 16 fighters** per match: Settings > Gameplay > Fighters, in every
  arena that has bots (the console allows 2 to 6, 8 at most).
- Fixed a crash or freeze in the sound code that hit about one match in three.
- Fixed the world flickering in busy scenes and large areas: parts of the level
  dropping out for a frame and showing black, white, coloured bands or the
  previous frame behind the fighters.
- Faster: shadow maps are drawn on the GPU, and the game's own code does about
  17% less work per frame.
- Known: short stutters now and then, a stretched shape that flashes up for a
  frame now and then, shadows that can flicker, sound that can be a little
  garbled at times, and rarely the menus before a match slowing to a crawl.

## 0.9.0-beta (2026-12-20)

The first public build.

- Matches against bots play from the menus to the scoreboard on the GPU
  (Direct3D 11), up to 8x the Xbox's resolution, with SMAA, FSR 1,
  sharpening and HUD upscaling.
- Fixed on the way: black and flickering frames, half-drawn scenes and the
  player's own character going missing (prebuilt pushbuffers), flat black
  characters, black boxes over explosions, the frame rate held near 30
  (now about 45-60), and several freezes.
- Sound: reverb and a better mixdown, from ClydeyEXE's port of the same game.
- Known: shadows can flicker, sound can be a little garbled at times, and
  rarely the menus before a match slow to a crawl.

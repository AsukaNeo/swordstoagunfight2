# Changelog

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

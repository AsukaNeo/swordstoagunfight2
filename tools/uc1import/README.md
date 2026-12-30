# UC1 map import tools (work in progress)

Offline tools for reading *Unreal Championship* (Xbox, 2002) maps so they
can be converted for Swords to a Gunfight 2. They read your own copy of UC1;
nothing from the game is included here, and outputs (`*.bin`, `*.pkl`) stay
out of git.

**`uc1setup.py [UC1 disc image, folder or default.xbe]` does all of it**: every
map, from the disc to the mod folder, several at a time, going on where it
stopped. It holds where each map stands in Acid Rain. Players get it as
`uc1_maps.exe` (`src/setup/uc1maps.c`) with a Python of its own in `uc1tool`
(`tools/make_uc1tool.py`). `uc2host.py` unpacks Acid Rain itself and `xdvd.py`
reads disc images. The same disc gives the same files on every PC.

| Tool | What it does |
|---|---|
| `unlin.py <map.lin> <out.bin>` | Inflates a `.lin` (zlib, 16 KiB chunks: `u32 size, u32 packed, data`) |
| `lindir.py <out.bin>` | Lists the file directory at the start of the stream |
| `linstream.py <out.bin>` | Lists the package tables in the stream (each block is there twice) |
| `upkg.py <out.bin> <offset>` | Names, imports and exports of one package table |
| `props119.py` | Tagged properties, UE2 package version 119 / licensee 30 |
| `linwalk.py <out.bin> [out.pkl]` | Places the map's objects in the stream by matching whole blocks |
| `uc1level.py <dump out> <map>` | A UC1 map (from the UC1 recomp's dump) as triangles grouped by texture: BSP plus every StaticMeshActor, with UC1's baked mesh light, Light actors baked into the BSP |
| `bcn.py` | DXT1/DXT5 encoder in numpy, used by the builder |
| `uc1sheet.py` | Used by `uc1build.py`: several textures on one sheet, for maps with too many |
| `uc1build.py <game> <host .unr> <dump out> <map> <mod dir> [--offset x,y,z]` | Builds that level into a UC2 map as static meshes, one per texture, in the host's own mesh slots; hides the host's meshes and BSP |

### Building a UC1 level into a UC2 map (first pass)

`uc1build.py` keeps the host's actors where they are and gives each chosen
mesh the inverse of its actor's placement, so the merged geometry lands at
the UC1 coordinates (plus `--offset`). What it has shown so far:

- Slots must be actors in an ordinary ZoneInfo: one in the sky zone draws
  with the sky's camera, one in zone 0 not at all.
- A StaticMeshInstance's colour stream is the light the texture is
  **multiplied** by, doubled (black draws black; white washes the texture
  out). UC1 placed meshes keep the light UC1 baked for them (the dump's
  `staticmesh_instances.json`, shadows included) at `UC1_BAKED_SCALE` 1,
  plus their zone's ambient light, which UC1 adds as it draws; BSP and
  terrain get the lights baked in (the dump has no lightmaps).
- Fighters and pickups are lit from the light list of the BSP leaf they
  stand in (Model leaves are (zone, first light); the list runs to a None).
  The UC1 map stands in host leaves whose lights are far off, so spare host
  Lights move to the UC1 lights and join those leaves' lists
  (`UC1_PAWN_LIGHTS=0` turns it off).
- Those lights need AffectType 1 (what moves) or none. 0 is for static meshes,
  whose light is baked: the game drops them as it loads, and Acid Rain has 185
  of them. Sun Temple's fighters stood nearly black with 74 of 239 lights left.
- Meshes keep the light UC1 baked into them; BSP and terrain get it from the
  Light actors by the engine's own rule, checked on UC1's baked corners on
  five maps (2026-12-28): the light's colour, straight by its brightness,
  times 1.98 (`UC1_LIGHT_FIT`; suns alike), the facing, and 2x^3 - 3x^2 + 1
  at x of its radius of 25 * (LightRadius + 1). A spotlight (LightCone)
  fades to nothing at its cone's edge, and a bSpecialLit light reaches only
  surfaces marked for it. Lights hidden by the level's triangles add nothing
  (`UC1_SHADOWS`). BSP, light-mapped in UC1, takes 0.86 of that
  (`UC1_BSP_SCALE`) plus 0.03 (`UC1_BSP_FLOOR`). Its polygons are split to
  256 units (`UC1_EDGE`): whole, a floor's few corners stood in the walls'
  shadow and all of it drew black.
- Every chunk's actor gets the one leaf most of the level is in
  (`UC1_SLOT_ONE_LEAF=0` gives each the leaf at its middle). A static
  actor draws only while its saved leaf is in view, and a big chunk in a
  small leaf vanished for a frame whenever that leaf left the view (the
  walkway floor blinked out). A leaf of -1 draws too, but lights the
  meshes differently.
- UC1 meshes that neither collide nor block (Molten's hanging banners) are
  left out of the collision, and so are zero-area triangles: the game
  gets a NaN normal from them, and Lauren's hair (a simulated bone chain
  that checks the world) drew as spikes to infinity near them.
- Lava is pain-causing PhysicsVolumes like the stock ones (DamageType
  Engine.fell), sized from the brush's bounding box by DrawScale3D, with
  the state frame's class refs set to the new class. UC2's own LavaVolume
  is a UT2003 leftover that sinks the camera like water. It hurts
  (`UC1_LAVA_DPS`, 60 a second) up to 20 units above the surface
  (`UC1_LAVA_ABOVE`; 90 reached a bridge's deck).
- Chunk actors don't set bWorldGeometry (`UC1_WORLD_GEOMETRY=1` does): no
  stock UC2 map sets it, and with it Lauren blew up into spikes in
  Molten's portcullis room (4 frames of 8; none in 32 without).
- **Names the build adds need the flags 0x04070010** (load for client,
  server and editor), as every stock name has. The loader makes a name
  only if it carries the flag for its context, so in the game a name with
  load-for-editor alone is None: property tags under it are dropped and
  imports under it don't resolve. uc2pkg.py had the bytes swapped
  (0x07040010) until 2026-12-24, which is why the lava didn't hurt in
  Acid Rain (bPainCausing, DamagePerSec and DamageType are new names there).
- `STG_SCRIPT_LOG=<file>[,<filter>...]` (src/script_log.c) logs the
  UnrealScript calls the game makes, as class, object and function, and
  shows whether a volume's Touch reaches CausePainTo.
- A section's `_pb` must end with one spare dword after END, as every
  stock one does: D3D's RunPushBuffer copies small buffers into the ring
  but runs big ones (somewhere between 4.6 and 4.9 KB) by jumping to them,
  and writes its JUMP back over the buffer's **last dword**. Without the
  spare dword the JUMP replaced END's parameter and every big chunk drew
  nothing. That was the "triangle budget" seen earlier: more triangles
  only meant more big buffers. Molten with full terrain (about 51,000
  triangles) now draws at 60 fps.
- Corners alike in everything drawn, light included, are one vertex
  (`UC1_DEDUPE=0`: three a triangle). The graphics thread fetches and copies
  each vertex of every draw, so their number sets the frame time: Asbestos
  went from 30 to 17 ms, Vidona from 32 to 22.
- Collision (on; `UC1_COLLIDE=0` turns it off): each chunk gets its own
  box tree and triangles (uc2mesh.collision; layout in its comments), the
  host's other meshes get none, its terrain stops blocking (moving a
  TerrainInfo leaves its sectors behind), and its volumes, water and movers
  go far below.
- The host's BSP stays, for zones and drawing, but stops being solid: every
  node gets NF_NotCsg (flags bit 0) and RootOutside is set, so a line check
  never turns solid. Its solid space gets the main zone, or the engine kills
  a pawn there as fallen out of the world; that space's leaf must stay -1
  (giving it a real leaf stops much of the level drawing, and so did
  opening node 0). Node layout: 82 bytes, children as doubled i16s at 31,
  zones at 51/52 and 69/70, leaves as i16s at 72/74.
- UC1 player starts go 40 units up: UC2's pawns are taller.
- Place the level in the host's open air (Molten: `--offset
  7066,-2642,2132` in Acid Rain, all in leaf 51 of zone 1). Each chunk's
  actor moves to its chunk's middle (`UC1_SLOT_MOVE`) and gets that spot's
  zone and leaf (`UC1_SLOT_LEAF`); the level is cut into cubes so the
  chunks fit the slots (`UC1_CELL`). Chunk actors block the camera
  (bBlockCamera, bWorldGeometry).
- UC1 terrain comes from the dump's `terrain0.obj` (`UC1_TERRAIN_STEP`
  thins the grid; default 1, full).
- Winding: UC1 data turns its fronts counter-clockwise; UC2 draws only
  clockwise ones, so every drawn triangle is turned round (`UC1_FLIP`,
  default 1). Unturned, the game showed only back faces (cave and room
  walls gone from inside, sky through them, black floors). Collision is
  one-sided the other way and keeps the UC1 winding: built from the drawn
  triangles, pawns fell through the floors.
- UC1 BSP surfaces that are invisible zone portals (PF_Invisible,
  PF_Portal) are left out: kept, they drew as black panels and walled
  players in.
- Pickups: the host's (UC2 has no weapon pickups) go to the UC1 map's
  pickup spots by kind (`UC1_PICKUPS`); ammo takes the weapon bases.
- Bots' paths (uc1nav.py, `UC1_NAV`) are UC1's own: a point for each of
  its navigation points and a ReachSpec for each of its links, from the
  dump. Forced jumps (UC1's jump spots) become walk-or-jump links when they
  go up 100 units at most (`JUMP_UP`) and are left out above that;
  proscribed ones too. Without links in the dump, or with `UC1_NAV_OWN=0`,
  the host's points are joined by what a pawn can walk or drop between
  (`UC1_NAV_LINKS`).
- The package can grow: `uc1nav.clone` copies an export under a new name,
  `add_actors` puts copies in the Level's actor list and `add_points` in
  the chain of navigation points too. Path points, links, teleporters, flag
  bases and light glows past the host's own number come from there.
- So do places for the level's pieces: the host has 40 single meshes, and
  `add_slots` copies one until there are 96 (`UC1_SLOTS`; 0: the host's only,
  small textures then share sheets). Texture slots grow as needed.
- Teleporters are UC2's Engine.Teleporter with UC1's URL, tag, size and
  speed, joined for the bots by links of 32.
- Lava (`UC1_LAVA`): see the PhysicsVolume note above. UC2 ignores
  KillZ: set above every floor, it killed no one. Maps that rely on it get
  a pain volume of 2000 a second under the level (`kill_box`).
- A CTF map stays one: UC1's flag bases become UCCTFRedFlagBase and
  UCCTFBlueFlagBase (tags REDFLAG, blueFLAG), each team keeps five of its
  own starts (TeamNumber), and the LevelInfo names no game type, like the
  stock CTF maps'. The flags' mesh and pictures are in every stock CTF map's
  own .xpr files (13 resources): `uc2mesh.copy_flags` copies them from
  CTF-Aqueduct, or the match crashes as it starts. Bombing Run and
  Domination aren't in UC2; those maps are deathmatch arenas.
- Light glows (`UC1_CORONAS`): a Light with bCorona and a picture draws the
  same way in both games. UC2 asks for a clear line from the glow to the
  eye, lamps included, and its LightRadius must be large (stock: 1000000).
  So small meshes round a glow don't collide (`LAMP`).
- A material lit through its own picture's alpha (`lit`) becomes a Shader
  with SelfIllumination and SelfIlluminationMask. A second picture laid
  over the first that way (a banner's symbol) is painted into it (`sign`).
- Banners and monitors (`DECOR`): xProcMesh cloth takes light from both
  sides, unshadowed, at half.
- Two-sided BSP sheets (PF_TwoSided) draw from both sides, and through their
  picture's alpha when they carry a plain alpha texture (floor grates).
- A mesh box with no thickness is never in view: a sky's flat top stayed
  black. `uc2mesh.bounds` gives it four units.
- Bots name places by the zone's LocationName: all of the host's become the
  UC1 map's title.
- UC2 ignores an actor's Style on static meshes, but the mesh's *material*
  blends. The host's Shaders, unused once its meshes are hidden, become
  one each for UC1 materials that blend: alpha (Diffuse and Opacity) or
  additive (OutputBlending 3), two-sided where UC1's are (`UC1_BLEND=0`
  turns it off).
- Water (UC1 FluidSurfaceInfo): the map's biggest sheet whose shader is an
  environment map over a cubemap goes on the host's own FluidSurfaceInfo
  (`UC1_FLUID`), so it ripples and reflects: UC1's grid, speed, damping and
  noise (x `UC1_FLUID_NOISE`), opacity picture and cubemap faces. A
  new TexScaler needs its matrix M saved, or every point takes the
  picture's corner. Antalus's moss layer is left out: a Combiner with a
  mask made the sheet invisible. Other
  sheets are flat, see-through grids (`UC1_WATER`).
- Moving textures (`UC1_MOTION`): a TexPanner or TexOscillator is made from
  a spare host Shader. A WetTexture (lava), which UC1 bends every frame,
  becomes a loop of `UC1_WET_FRAMES` pictures in spare texture slots, each
  the next one's AnimNext, and draws at the most light, as in UC1.
- The host actor's `Skins` and the host texture's `Detail` must go. Skins
  drew over the new material (orange ground on Antalus, wrong textures on
  some slots elsewhere), and Detail names another slot, with another
  picture in it now (moss on bare rock).
- Terrain: a layer's TerrainMatrix maps world to texture repeats. Each
  square draws solid with the last layer that covers it wholly; layers
  above that go over it as sheets blended by their weight at each corner:
  a Shader whose Opacity is a VertexColor, the weight in the mesh's alpha
  streams (`UC1_TERRAIN_BLEND=0`: whole squares, hard edges). A new
  object's property list needs its closing None, or the game reads on into
  the next object and crashes. Squares off in QuadVisibilityBitmap are
  left out.
- A host actor's own settings stay with its slot: cla169, which always
  gets the biggest chunk, has AmbientGlow 128 (Antalus's rocks were
  twice too bright); cla129 has a CullDistance. They are dropped, and
  UC1's own AmbientGlow goes into the vertex light.
- UC1's zone portals are hidden polygon by polygon: DM-Curse3 uses the
  same plain black texture on portals and on real surfaces.
- Fighters: UC1 draws them at ScaleGlow 2, so the lights that reach them
  are doubled (`UC1_PAWN_LIGHT`). A pawn in the host's solid space (leaf -1), or
  one of many small leaves, stays black whatever the lights: put the whole
  map in one open leaf (Gael at 6031,43,1175 was in nine).
- `bcn.py` compresses the textures: Pillow's encoder crashes Python on one
  of DM-Osiris2's, and is 0.4 to 23 dB worse on Molten's.
- Sky: UC1's sky zone (`UC1_SKY`) goes round the host's SkyZoneInfo, and
  the host's own sky draws nothing. Backdrop surfaces
  (PF_FakeBackdrop) only block. A loose sheet (PF_NotSolid) whose picture is
  mostly transparent (Antalus's clouds) draws by its alpha there. Which
  polygons are sky is settled before the big ones are split.
- A sky's light: a mesh there without `bUnlit`, and a BSP surface without
  PF_Unlit (0x400000), take UC1's baked light or the sky room's lamps, like
  the level (CTF-Citadel's clouds: three dim green lamps). Only a sky with one
  light all over gets `bUnlit` in UC2: with it the corners' light is ignored.
- Clouds of two pictures multiplied (a Combiner) are baked into one, so the
  layers drift together (CTF-Citadel, CTF-Smote, DM-Curse3).
- Bot links are at least 40 wide (`uc1nav.NARROW`): UC2's fighters are 28 to 36
  and take none narrower than themselves, and UC1's narrowest is 26. Bots stood
  at their starts until the game killed them ("Suicided"), all of them on
  CTF-Geothermal and half on CTF-Chrome.
- The sky is made smaller round its camera until it fits the host's sky room
  (216 up, 160 down, 760 to 960 across), its fog with it (`sky_fit`). The game
  does not draw a piece that is wholly outside.
- The host's SkyZoneInfo takes the UC1 sky room's own distance fog.
  A sky of polygons alone gets one amount of it all over (`even_fog`): UC1 fogs
  a polygon at its corners, so clouds on one huge square never clear overhead
  (CTF-Smote, CTF-Maul, DM-Curse3).
- "Shows the sky" (PF_FakeBackdrop) is settled for each surface, as others with
  the same picture can be real walls (CTF-Citadel was a closed room).
- FB_Brighten and OB_Brighten add the picture times its alpha, FB_Translucent
  all of it (Sun Temple's light shaft was solid white).
- The host's zones take the UC1 zone's distance fog and ambient light
  (`UC1_FOG`).
- Lifts (`UC1_LIFTS`): UC1 Movers go on the host's three StandOpenTimed
  lifts, with their LiftCenter and LiftExits, so bots use them; a fourth
  goes on a spinner, without bot points.
- Emitters (`UC1_EMITTERS`): UC1 sprite emitters become SpriteEmitters on
  the host's 13 Emitter actors, matched to UC1 from the same eye points
  (2026-12-25). A particle's size is times the actor's DrawScale (0.2 on
  Molten's fires, 0.01 on its drips: without it they were 5 and 100 times
  too big). UC1 draws a sprite as a diamond, so UC2's square is 0.707 of
  the size and an eighth of a turn round (`UC1_FX_SIZE`, `UC1_FX_TURN`);
  flames and water lie slanted otherwise. A particle of mass 1 falls at
  about 280 (`UC1_FX_GRAVITY`). A translucent sprite ignores Opacity, so
  its strength is in its ColorScale (`UC1_FX_FLAME`, `UC1_FX_SMOKE`). At
  most `UC1_FX_MAX` particles each. An emitter that is off longer than on
  puffs through the actor's AutoReset, if it has the actor to itself; the
  others run all the time.
- Offsets that put the whole level in one host leaf of Acid Rain: Molten
  7066,-2642,2132; Gael 6500,5645,3119; Antalus -1832,6846,3236;
  Curse3 8518,10355,2066; Osiris2 6500,5645,3119.
- A mesh actor's `UV2Texture` is shadows painted for the whole mesh, laid
  over it by its second coordinates; UC1 draws the mesh times twice that
  picture. It goes into the corners' light, the triangles split at edges
  over 64 units (`UC1_UV2_EDGE`) where the shadow bends (`UC1_UV2_TOL`):
  splitting them all cost 1 to 2 ms a frame. `UC1_UV2=0` leaves it out. Molten's tunnels have it, and
  one rock in Antalus.
- Background sounds are UC1's (`uc1sound.py`, `UC1_SOUNDS=0` leaves the
  host's). UC2 plays an AmbientSound actor's cue from the map's own XACT
  files, `Sounds/A_AcidRain.xsb` and `.xwb`; the build writes both again
  with UC1's recordings, one cue for each sound, volume, pitch and radius
  in use, moves the host's AmbientSound actors to UC1's places and silences
  any over. The host's lift cues stay. It reads UC1's `Everything.xsb` and
  wave banks from the player's own copy: the `game` folder of the tree the
  dump is in, or `UC1_GAME`. Volume v is 10 log10(v / 255) dB (UC2's byte
  counts 0.16 dB), pitch p is a speed of p / 64 (4096 an octave), and the
  radius is the distance the level starts to fall at, in both games. UC1
  stops a sound past ten radii; UC2 goes on, 20 dB down and falling.
- `uc1sheet.py`: a map with more textures than the host has mesh slots gets
  its small ones packed on shared sheets, those that repeat least first. A
  triangle over which a texture repeats is cut along the repeats, so each
  piece fits in one tile. Tiles have a wrapped border of 16 texels and the
  sheet five mips. Textures that move or add light stay on their own.
- `UV2Mode` tells what a mesh actor's second texture is: `UVM_LightMap` the
  painted shadows, `UVM_Skin` one picture for the whole mesh, in place of its
  sections' materials.
- The fog comes from the ZoneInfo most meshes stand in. A mesh with its origin
  in solid space counts as the LevelInfo's zone, which has no fog of its own.
- A mesh actor with `bUnlit` takes no light: its painted picture, if it has
  one, is all of it (Flux2's hangar).
- Terrain is drawn at 0.6 of the light its corners get (Flux2, Antalus).
- Terrain never goes black: a floor of 0.10, added in quadrature (seven maps).
- `bAlphaTexture` and `bMasked` make a texture see-through on meshes, not on
  BSP. A solid two-sided material gets back faces of its own.
- Reflections are left out, but Flux2's ice gets the constant light its
  reflection adds (`SHEEN`).
- Flux2's flat blue BSP is the shell behind its meshes: it blocks and casts
  shadows, and is not drawn (`SHELL`).
- A host player start with no UC1 start to go to takes the path spot farthest
  from the others. Left alone it is outside the level, and whoever spawns
  there falls until the game kills them (Insidious: 9 starts, host 10).
  With more starts than the host's, the ten farthest apart are kept.
- Lava that slopes gets its pain volumes in steps along the slope, each as
  high as its own lava (one box to the top reached Molten's bridge).
- With more movers than the host's, the longest rides are kept and the other
  doors stand open. Movers that go nowhere are walls.

## How a `.lin` works

A `.lin` is a recording of every read the engine made while loading a map:
the package tables, then each object's bytes in load order, from **every**
package touched (texture and mesh packages, and script packages whose tables
were read earlier, in `Common.lin`). In a release build, UC1's reader
(`ReaderLoadLinear`, vtable 0x3B1830 in `default.xbe`) just reads the next
bytes: there are no markers and Seek is ignored. So objects are found by
content:

- An object's bytes are stored whole, `SerialSize` long, as in a normal
  package.
- An actor is a script state frame (if the export has `RF_HasStack`, 0x02000000)
  plus its tagged properties, so its property list ends exactly at its size.
- The order is the loader's, not offset order.

On DM-Antalus the walker places 992 of the 2,886 objects (almost every actor).
Still to come: readers for the native classes (ReachSpec, Model, Polys,
TerrainInfo/TerrainSector, StaticMeshInstance, StaticMesh, Texture), then a
writer for UC2's version-151 packages.

## A name and a place in the map lists

`uc1build.py` writes a map that stands in for Acid Rain. `uc1name.py` turns
that output into an arena of its own; any number can share one mod folder:

    python uc1name.py <built> ..\..\mods\uc1-maps DM-Molten <UC1 game folder>

The package becomes `DM-UC1Molten.unr` with texture, mesh and sound files to
match (a CTF map becomes `CTF-UC1...`, a Bombing Run or Domination one
`DM-UC1...`; each needs its own sound bank: cues are found by bank name), plus
a `DM-UC1Molten.int` per language with the title, the description and an
`[Arena]` section with the player counts. At start the exe (`stg_maps` in
`src/main.c`) adds such maps to copies of `Maplists.ini` (each game type's
full and Classics lists: the menus' tabs are fixed in script, so a new list
would not show) and `Gametypes.ini`, and `stg_extend_table` in
`src/recomp_manual.c` adds their files to the table of files built into the
XBE, without which the game does not know they exist.

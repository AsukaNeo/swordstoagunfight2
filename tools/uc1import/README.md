# UC1 map import tools (work in progress)

Offline tools for reading *Unreal Championship* (Xbox, 2002) maps so they
can be converted for Swords to a Gunfight 2. They read your own copy of UC1;
nothing from the game is included here, and outputs (`*.bin`, `*.pkl`) stay
out of git.

| Tool | What it does |
|---|---|
| `unlin.py <map.lin> <out.bin>` | Inflates a `.lin` (zlib, 16 KiB chunks: `u32 size, u32 packed, data`) |
| `lindir.py <out.bin>` | Lists the file directory at the start of the stream |
| `linstream.py <out.bin>` | Lists the package tables in the stream (each block is there twice) |
| `upkg.py <out.bin> <offset>` | Names, imports and exports of one package table |
| `props119.py` | Tagged properties, UE2 package version 119 / licensee 30 |
| `linwalk.py <out.bin> [out.pkl]` | Places the map's objects in the stream by matching whole blocks |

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

# XVI XMDL Blender Addon

An addon for Blender to import XVI models found in PS2 games made by Genki

[Thanks to GreenTrafficLight for the original TXR Blender Addon](https://github.com/GreenTrafficLight/Tokyo-Xtreme-Racer-Blender-Addon)

## Installation

Requires Blender 5.0 or newer. Install as an extension: build a zip with
`blender --command extension build` in this folder (or zip the folder
contents, including `blender_manifest.toml`, yourself), then use
Preferences > Get Extensions > Install from Disk.

## Kaido Battle 2 (PS2) support

KB2 models ship inside **`.dat` containers** (`BUILD_OUT/*.dat`): a u32
subfile count, a u32 offset table, then 16-byte-aligned subfiles. The addon
now opens those containers directly:

- every embedded `0IVX` (XVI/XMDL_F2) model subfile is imported,
- embedded `TIM2` textures are decoded into Blender images — **one image
  per picture** (KB2 car textures are commonly multi-picture files with
  dozens of frames; pictures are chained by their total-size field, and the
  header byte at +6 is the picture count). Supported pixel formats are
  PSMT8/PSMT4 paletted and PSMCT32/PSMCT16 direct colour. Materials are
  linked by SFC texture group/index: group = TIM2 ordinal in the container,
  index = picture within that TIM2 (this fits 99.9% of KB2 SFCs; a
  cumulative `(0, global picture)` fallback covers the rest),
- OBJ local transforms (translation/rotation/scale at +0x20/+0x30/+0x40) and
  the parent-OBJ chain (flag bit 0, parent index at +0x10) are applied.

Standalone `.xvi`, `.tm2` and legacy `.mdl` files keep working as before.
When an imported picture actually contains transparency, its alpha is
wired into the material automatically (and the SFC alpha seeds the
material's Alpha default) — see the track section for the alpha-test
gate that applies to Genki materials.

## KB2 track (course) import

KB2 courses are split into many small section dats (Haruna: entries
5359–5593) that carry no textures themselves; the texture banks live in
separate dats around and inside the section range (positions vary per
course), and sections address bank pictures by SFC texture group/index.
Use the importer's **KB2 track range** mode: pick any dat in the course
folder, set the first/last section entries, and the importer resolves
each texture group to its bank dat in the range, decodes the bank
pictures once, and builds every section under one `track_<first>_<last>`
root (material/empty names are prefixed per section so they cannot
collide). Tiling UVs outside [0, 1] are preserved as-is. Bank pictures
are GS-swizzled in the file (PictFormat byte 16/48 instead of the car
TIM2s' 0); the decoder de-swizzles those automatically. Track import is
KB2-only for now and import-only (no track export). Each section dat
holds two `0IVX` models — the first is the section's high LOD, the
second its low LOD (same geometry, roughly half the triangles); the
importer's **LOD** option selects Both (default), High or Low (the
track root is then named `track_<first>_<last>_high`/`_low`).

Texture alpha: when a picture contains transparency and the SFC's GS
alpha test is enabled (the usual case for foliage/sign cutouts), the
texture's alpha output is automatically connected to the Principled
BSDF's Alpha input, so cutout parts render correctly with no manual
node work (rendering stays on Blender's default Dithered/cutout mode).
Materials whose SFC disables the alpha test — e.g. road textures whose
palettes carry graded alpha bytes the game ignores — stay opaque, as
in-game. Untextured materials take the SFC alpha as their Alpha default.

## Kaido Battle 1 / TXR Drift support

KB1 car dats keep the KB2 layout (versions, 160-byte SFC headers, `0x64`/`0x6D`
packets, texword at `+0xc`) but register container textures differently:
group = TIM2 ordinal + 1 (equivalently the container subfile index), and
group 0 is never assigned from the car dat (shared/runtime textures — those
parts import with material colour only). Strips carry no ADC joins, so
import with **Post Kaido Battle 2 Face Generation OFF**. Export with
**Target game = Kaido Battle 1 / TXR Drift** (KB2 packets, groups 1..N
TIM2s, no trailing zero subfile). The importer detects KB1-style containers
by `max(texGroup) == number of TIM2 subfiles` (`container.texture_group_mode`).

## Tokyo Xtreme Racer 3 support

TXR3 car dats use KB2 versions/headers and a single TIM2 subfile whose
pictures are addressed by global index (texture group always 0). Strip
chunks differ from KB2 in their VIF stream: first STCYCL is `0x0404`, the
attribute UNPACK slots are `0x8004`/`0x8005`/`0x8006` (colors `0xC007`),
and the `0x6C` packet is 4 vectors (64 bytes): rows 0/3 are markers holding
`0x8000|count`, the per-SFC constant X (`0x30164000 | (0x80000 if flags &
0x20) | (0x200000 if flags & 0x10)`), `0x412` and the winding sign
(`-1.0000001` bits `0xbf800001` for reversed strips), while rows 1/2 hold
bbox min/max with w=1.0. The SFC strip data still ends with the DMA RET tag
`0x60000000`. Light-part SFCs additionally
carry a GS CLAMP V window (SFC words 20/21) offset inside a taller buffer
(e.g. a 16px lamp picture in a 64px buffer at row 48) — the importer
applies that window (`tim2.clamp_v_transform`) and stamps it on the
material for export inversion. Strips carry no ADC joins, so import with
**Post Kaido Battle 2 Face Generation OFF** (join triangles remain, as in
KB1). Export with **Target game = Tokyo Xtreme Racer 3**.

## Kaido Battle 3 / TXR Drift 2 support

KB3 (JP) / Kaido Racer 2 (EU) / TXR Drift 2 (US) car dats use the all-`00.1`
layout: 208-byte SFC headers, textures as a bare picture stream (no TIM2
global header), and triangle strips glued across pieces with PS2 ADC flags
in the Y-coordinate LSB of each vertex (or in the `0x62` strip-flag byte for
meshes without normals).

- Import KB3 dats with **Post Kaido Battle 2 Face Generation** enabled —
  strip joins are then removed exactly as the game skips ADC triangles.
- Export with **Target game = Kaido Battle 3 / Drift 2** and a wrapped
  container: emits the all-`00.1` layout (short-UV / byte-normal packets,
  Y-LSB cleared, raw picture-stream textures). The 8 LOD dats of a car are
  consecutive archive entries; export replaces one LOD dat at a time.

## Racing Battle C1 GP support

Racing Battle C1 GP (JP) car dats keep the KB2 layout (all-`00.1`/`00.2`
versions, 160-byte SFC headers, texword at `+0xc`, per-group TIM2 files)
but use post-KB2 strip packets (`0x65` s16 UVs, `0x6A` s8 normals, `0x62`
all-`0xFF` strip flags) with ADC joins in the Y-coordinate LSB, exactly
like KB3. Car containers also carry three 112-byte non-texture subfiles
between the model and its TIM2s; their semantics are unknown, so they are
preserved verbatim on export (stashed as an `xvi_sub_template` property on
the import root empty).

- Import with **Post Kaido Battle 2 Face Generation** enabled.
- Export with **Target game = Racing Battle C1 GP** and a wrapped
  container: emits the KB2 header/TIM2 layout with RBC1 packets, Y-LSB
  cleared (exported strips are separate chunks, so no ADC joins).

### XMDL_F2 layout (from SLKA_251.46 decompilation)

- File: `0IVX`/`LDMX`(XMDL)/`MRON`(NORM) header, ACT count, OBJ count,
  index table (size at +0x2c), ACT records (48 B: first OBJ at +0xc, count
  at +0x10), then OBJs.
- OBJ (0x50 B): flags (+0: bit0 has-parent, bit4 has-geometry), parent index
  u16 at +0x10, translation Vector4 +0x20, rotation euler +0x30, scale +0x40.
- Geometry container at +0x50 (SFC count at +0x5c, bbox min/max at +0x60/+0x70),
  then SFC records.
- SFC (0xa0 B header): flags (+0, bit 0x20 = textured), texture group/index
  in the word at +0xc (byte 1 = group, u16 at +0xe = index), two material
  RGBAs at +0x10/+0x20, vertex count at +0x70, chunk count at +0x74, strip
  size (16-byte units − 1) at +0x78, bbox min/max Vector4s at +0x80/+0x90.
  Strip data follows and ends with a 16-byte **DMA RET tag (0x60000000 +
  zeros)** — the draw chain calls this SFC chain with a DMA CALL tag, so a
  zero terminator (REFE) would wrongly end the whole draw transfer.
- Strip chunk: 16-byte **DMA CNT tag**: u32 QWC/16 + tag id 1 in word 0,
  word 1 = 0 (ADDR), word 2 = face-direction flag (1 = reversed winding,
  matching the 0x6C winding sign), word 3 = vertex count. Then VIF packets
  `u16 immediate, u8 num, u8 cmd`: `0x01` STCYCL markers, `0x6C` bbox (min
  Vector4 with winding ±1.0 in w, max + `0x8000|count`), `0x68` positions
  (f32), `0x64` UV (f32), `0x6D` normals (s16 xyz + s16 extra scalar, 32767
  in most files), `0x6E` RGBA bytes, `0x17` MSCNT, `0x01`. KB2 strips never
  exceed **50 vertices**.
- The full 40-word SFC header template is preserved through Blender material
  properties on export (second material colour, word 24 0x8000 bit, word 31,
  texture-word low byte, ...), as are OBJ user ids (+0x4, looked up by the
  game's `getUserOBJ`) and exact per-SFC VIF packet presence.

## Export

File > Export > Genki XVI model file (.xvi/.dat):

- Mesh objects (plus EMPTY/MESH ancestors, or the selected subtree) become
  OBJs under a single ACT; each material slot becomes an SFC with greedy
  triangle strips (≤50 verts, winding sign in the 0x6C packet).
- “Wrap in KB2 .dat container” writes a `.dat` container holding the `0IVX`
  model plus TIM2 subfiles re-encoded from the materials' image textures
  (grouped by texture group, ordered by picture index, in each picture's
  source GS format; unassigned slots are filled with 1x1 dummies). Repacking
  into `BUILD.DAT`/`BUILD.TOC` is not handled.
- Material texture group/index round-trip via the typed `xmdl_tex_group` /
  `xmdl_tex_index` material properties set on import. SFC header template
  words and attribute-packet presence are likewise stashed on materials at
  import and reused on export, so an unedited import/export cycle aims for
  a load-identical file (the game normalizes some header words on load).

Verified by round-trip tests (`tests/test_kb2.py`, plus headless-Blender
import → export → re-import on KB2 car files: identical vertex/polygon
counts and world bounding boxes). Exported files walk cleanly with the
engine's own SFC/chunk size formulas, but were not rendered in an emulator.

## Tests

```
python3 tests/test_kb2.py
```

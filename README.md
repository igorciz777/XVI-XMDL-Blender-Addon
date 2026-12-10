# XVI XMDL Blender Addon

An addon for Blender to import XVI models found in PS2 games made by Genki

[Thanks to GreenTrafficLight for the original TXR Blender Addon](https://github.com/GreenTrafficLight/Tokyo-Xtreme-Racer-Blender-Addon)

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

### XMDL_F2 layout (from SLKA_251.46 decompilation)

- File: `0IVX`/`LDMX`(XMDL)/`MRON`(NORM) header, ACT count, OBJ count,
  index table (size at +0x2c), ACT records (48 B: first OBJ at +0xc, count
  at +0x10), then OBJs.
- OBJ (0x50 B): flags (+0: bit0 has-parent, bit4 has-geometry), parent index
  u16 at +0x10, translation Vector4 +0x20, rotation euler +0x30, scale +0x40.
- Geometry container at +0x50 (SFC count at +0x5c, bbox min/max at +0x60/+0x70),
  then SFC records.
- SFC (0xa0 B header): flags (+0, bit 0x20 = textured), texture group/index
  in the word at +0xc, two material RGBAs at +0x10/+0x20, vertex count at
  +0x70, chunk count at +0x74, strip size (16-byte units − 1) at +0x78,
  bbox min/max Vector4s at +0x80/+0x90. Strip data follows and ends with a
  16-byte zero terminator.
- Strip chunk: 16-byte header (u32 qword count in the low bits × 16 in the
  top byte = stream bytes, two zero words, vertex count), then VU1 packets
  `u16 immediate, u8 num, u8 cmd`: `0x01` markers, `0x6C` bbox (min Vector4
  with winding ±1.0 in w, max + `0x8000|count`), `0x68` positions (f32),
  `0x64` UV (f32), `0x6D` normals (s16 xyz + s16 divisor), `0x6E` RGBA bytes,
  `0x17` end, `0x01`. KB2 strips never exceed **50 vertices**.

## Export

File > Export > Genki XVI model file (.xvi/.dat):

- Mesh objects (plus EMPTY/MESH ancestors, or the selected subtree) become
  OBJs under a single ACT; each material slot becomes an SFC with greedy
  triangle strips (≤50 verts, winding sign in the 0x6C packet).
- “Wrap in KB2 .dat container” writes a `.dat` container around the `0IVX`
  subfile. Repacking into `BUILD.DAT`/`BUILD.TOC` is not handled.
- Material texture group/index round-trip via the `xmdl_tex_group` /
  `xmdl_tex_index` material custom properties set on import. Image textures
  themselves are not re-encoded to TIM2 on export, and imported TIM2
  pictures are not embedded in exported `.dat` containers.

Verified by round-trip tests (`tests/test_kb2.py`, plus headless-Blender
import → export → re-import on KB2 car files: identical vertex/polygon
counts and world bounding boxes). Exported files walk cleanly with the
engine's own SFC/chunk size formulas, but were not rendered in an emulator.

## Tests

```
python3 tests/test_kb2.py
```

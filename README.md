# XVI XMDL Blender Addon

Blender addon for importing and exporting Genki PS2 model files
(`.dat` containers holding `XVI XMDL` models and TIM2 textures, plus
standalone `.xvi`, `.tm2` and legacy `.mdl` files).

Thanks to GreenTrafficLight for the original TXR Blender Addon:
https://github.com/GreenTrafficLight/Tokyo-Xtreme-Racer-Blender-Addon

## Game compatibility table

|                    **Game**                    | **Import** | **Export** | **Target game** | **Post-KB2 face gen** |
|:----------------------------------------------:|:----------:|:----------:|:---------------:|:---------------------:|
| Kaido Battle 1 / TXR Drift                     | :heavy_check_mark: | :heavy_check_mark: |       KB1       |          ❌         |
| Kaido Battle 2 / Kaido Racer                   | :heavy_check_mark: | :heavy_check_mark: |       KB2       |          ❌         |
| Kaido Battle 3 / Kaido Racer 2 / TXR DRIFT 2   | :heavy_check_mark: | :heavy_check_mark: |       KB3       |          :heavy_check_mark:         |
| Tokyo Xtreme Racer 3 / Shutokou Battle 01      | :heavy_check_mark: | :heavy_check_mark: |      TXR3       |          ❌         |
| Racing Battle: C1 Grand Prix                   | :heavy_check_mark: | :heavy_check_mark: |      RBC1       |          :heavy_check_mark:         |

Standalone `.xvi`, `.tm2` and legacy `.mdl` files also
import/export.

## Installation

Requires Blender 5.0 or newer. Build the extension zip in this folder:

```
blender --command extension build
```

(or zip the folder contents yourself), then in Blender use
**Preferences > Get Extensions > Install from Disk** and select the zip.

## Import

**File > Import > Genki XVI model file (.xvi/.dat)**

Select one or more files; each `.dat` imports under its own root object
with its textures and materials. Options:

- **Post Kaido Battle 2 Face Generation** - enable for Kaido Battle 3 and
  Racing Battle C1 GP; leave disabled for Kaido Battle 1, Kaido Battle 2
  and Tokyo Xtreme Racer 3.

Textures become one image per TIM2 picture, materials are linked
automatically, and picture transparency is wired into the material
Alpha input when the source material uses it.

## Export

**File > Export > Genki XVI model file (.xvi/.dat)**

- **Target game** must match the source game's layout.
- **Wrap in .dat container** writes a container with the model and its
  re-encoded TIM2 textures.

## Editing textures and materials

- Replace a texture by painting over / swapping the pixels of an
  imported image (same size);
- The **Genki XMDL** panel in Material Properties shows the material's
  texture group/index (and the next free index in the group), packet
  mask, and texture format info. Clone an imported material to keep its
  header template when adding geometry with a new material.
- Parent a new mesh to an existing OBJ to have it exported as
  part of that object; a standalone mesh becomes a new object.

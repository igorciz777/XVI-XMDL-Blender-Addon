"""PS2 TIM2 texture decode, as used by Genki/KB2.

Layout (verified against BUILD_OUT TIM2 subfiles, *.tm2 files, and the
KB2 ELF's PS2_TexImage2::getTexture, which starts at header+0x10/0x80
depending on the format byte and steps pictures by their total size):

  global header 16 bytes ("TIM2", version, format, picture count, ...)
  Genki format=1 files carry 112 reserved bytes, first picture at 128;
  format=0 files have the first picture at 16.
  picture header: +0 total size, +4 CLUT size, +8 image size,
  +12 u16 header size, +20 u16 width, +22 u16 height,
  +24 u64 GS TEX0 (PSM in bits 20..25).
  image data follows the picture header, CLUT (RGBA32) follows the image.
  8bpp CLUTs carry a PS2 permutation unless the linear flag (byte +18,
  bit7) is set; Rainbow's TIM2PaletteFilter shows the permutation.
  The next picture starts at (current picture + total size); the global
  header byte at +6 is the picture count. KB2 car textures are commonly
  packed this way (dozens of frames per TIM2 file).

Pixel data is stored linearly in KB2 TIM2s (not GS-swizzled); this was
checked by neighbour smoothness against the swizzled layouts.
"""

import struct

# GS PSM values (TEX0 bits 20..25)
PSM_CT32 = 0x00
PSM_CT24 = 0x01
PSM_CT16 = 0x02
PSM_CT16S = 0x0A
PSM_T8 = 0x13
PSM_T4 = 0x14


def _clut_colors(data):
    # 32-bit CLUT entries are stored R, G, B, A (Rainbow's TIM2 codec;
    # verified on KB2 car textures: lamp lenses are red, not blue).
    colors = []
    for i in range(0, len(data) - 3, 4):
        r, g, b, a = data[i], data[i + 1], data[i + 2], data[i + 3]
        # KB2 stores opaque alpha as 0x80 (the common case in its CLUTs).
        colors.append((r, g, b, 255 if a == 0x80 else a))
    return colors


def _unshuffle_palette(colors):
    """PS2 8bpp palette permutation (cf. Rainbow TIM2PaletteFilter):
    within each group of 32 entries, dest order is block(2) x stripe(2)
    x color(8) read from src block*8 + stripe*16 + color."""
    out = []
    for part in range(len(colors) // 32):
        base = part * 32
        for block in range(2):
            for stripe in range(2):
                for c in range(8):
                    out.append(colors[base + block * 8 + stripe * 16 + c])
    return out + colors[len(out):]


def picture_offsets(data):
    """Offsets of every picture header, chained by total size."""
    if len(data) < 16 or data[:4] != b"TIM2":
        return []
    candidates = (128, 16) if data[5] == 1 else (16, 128)
    limit = data[6] or 0x10000  # byte +6 is the picture count when non-zero
    for start in candidates:
        offsets = []
        off = start
        while off + 48 <= len(data) and len(offsets) < limit:
            total = struct.unpack_from("<I", data, off)[0]
            if total < 48:
                break
            offsets.append(off)
            off += total
        if offsets and off <= len(data) + 16:
            return offsets
    return []


def _decode_pic(data, pic_off):
    """Return (width, height, rgba_bytes) for one picture, or None."""
    total, clut_size, image_size = struct.unpack_from("<III", data, pic_off)
    header_size = struct.unpack_from("<H", data, pic_off + 12)[0] or 48
    width, height = struct.unpack_from("<HH", data, pic_off + 20)
    tex0 = struct.unpack_from("<Q", data, pic_off + 24)[0]
    psm = (tex0 >> 20) & 0x3F
    if psm == 0:
        # Some Genki writers leave TEX0's PSM field zeroed and carry the
        # format in the picture-header byte at +19 instead (4=T4, 5=T8).
        # The image-size check below rejects mismatches, so this is safe.
        psm = {0: PSM_CT32, 1: PSM_CT24, 2: PSM_CT16, 3: PSM_CT16S,
               4: PSM_T4, 5: PSM_T8}.get(data[pic_off + 19], 0)
    npix = width * height
    if not npix or pic_off + header_size + image_size > len(data):
        return None
    img = data[pic_off + header_size:pic_off + header_size + image_size]
    clut = data[pic_off + header_size + image_size:
                pic_off + header_size + image_size + clut_size]
    need = {PSM_T8: npix, PSM_T4: (npix + 1) // 2,
            PSM_CT32: npix * 4, PSM_CT16: npix * 2, PSM_CT16S: npix * 2}.get(psm)
    if need is None or len(img) < need:
        return None
    colors = _clut_colors(clut)
    # CLUT format byte at +18: bit7 set = linear palette; KB2 leaves it
    # clear, so 8bpp palettes need the PS2 permutation applied.
    if psm == PSM_T8 and colors and not data[pic_off + 18] & 0x80:
        colors = _unshuffle_palette(colors)
    rgba = bytearray(npix * 4)

    def put(px, r, g, b, a):
        rgba[px * 4:px * 4 + 4] = bytes((r, g, b, 255 if a == 0x80 else a))

    if psm == PSM_T8 and colors:
        for px in range(npix):
            rgba[px * 4:px * 4 + 4] = bytes(colors[img[px] % len(colors)])
    elif psm == PSM_T4 and colors:
        for px in range(npix):
            byte = img[px // 2]
            idx = (byte >> 4) if px % 2 else (byte & 0xF)
            rgba[px * 4:px * 4 + 4] = bytes(colors[idx % len(colors)])
    elif psm == PSM_CT32:
        for px in range(npix):
            r, g, b, a = img[px * 4:px * 4 + 4]
            put(px, r, g, b, a)
    elif psm in (PSM_CT16, PSM_CT16S):
        for px in range(npix):
            v = struct.unpack_from("<H", img, px * 2)[0]
            put(px, ((v & 0x1F) << 3) | ((v & 0x1F) >> 2),
                (((v >> 5) & 0x1F) << 3) | (((v >> 5) & 0x1F) >> 2),
                (((v >> 10) & 0x1F) << 3) | (((v >> 10) & 0x1F) >> 2),
                255 if v & 0x8000 else 0)
    else:
        return None
    return width, height, bytes(rgba)


def decode_tim2_pictures(data):
    """Decode all pictures. The list is index-aligned with the pictures in
    the file; entries are None where a picture could not be decoded."""
    return [_decode_pic(data, off) for off in picture_offsets(data)]


def decode_tim2(data):
    """First picture as (width, height, rgba_bytes), or None."""
    pics = decode_tim2_pictures(data)
    return pics[0] if pics else None

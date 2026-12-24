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
  u16 at +6 is the picture count. KB2 car textures are commonly
  packed this way (dozens of frames per TIM2 file).

Pixel data is stored linearly in KB2 car TIM2s (PictFormat byte +16 = 0).
KB2 course/track bank TIM2s instead write PictFormat 16 (T4) / 48 (T8)
and are GS-swizzled; those pictures are de-swizzled in _decode_pic via
_swizzle_positions (Dageron's UnSwizzle4X for T4, piken's Unswizzle8
for T8).
"""

import struct

try:
    import numpy as np
except ImportError:  # headless CPython without numpy: per-pixel fallback
    np = None

from .format_enums import (
    PaletteBatch,
    PaletteLayout,
    PixelBits,
    PixelFormat,
    SubfileMagic,
    Tim2Clamp,
    Tim2ClutType,
    Tim2Color,
    Tim2DepthByte,
    Tim2Format,
    Tim2Global,
    Tim2Limit,
    Tim2PictureOffset,
    Tim2Swizzle,
    Tim2Tex0,
)

# GS PSM values (TEX0 bits 20..25), kept as aliases for callers/tests.
PSM_CT32 = PixelFormat.CT32
PSM_CT24 = PixelFormat.CT24
PSM_CT16 = PixelFormat.CT16
PSM_CT16S = PixelFormat.CT16S
PSM_T8 = PixelFormat.T8
PSM_T4 = PixelFormat.T4


def _clut_colors(data):
    # 32-bit CLUT entries are stored R, G, B, A.
    colors = []
    for i in range(0, len(data) - 3, 4):
        r, g, b, a = data[i], data[i + 1], data[i + 2], data[i + 3]
        # KB2 stores opaque alpha as 0x80 (the common case in its CLUTs).
        colors.append(
            (r, g, b, Tim2Color.ALPHA_MAX if a == Tim2Color.OPAQUE_ALPHA else a)
        )
    return colors


def _unshuffle_palette(colors):
    """PS2 8bpp palette permutation (cf. Rainbow TIM2PaletteFilter):
    within each group of 32 entries, dest order is block(2) x stripe(2)
    x color(8) read from src block*8 + stripe*16 + color."""
    out = []
    for part in range(len(colors) // PaletteLayout.GROUP_SIZE):
        base = part * PaletteLayout.GROUP_SIZE
        for block in range(PaletteLayout.BLOCK_COUNT):
            for stripe in range(PaletteLayout.STRIPE_COUNT):
                for c in range(PaletteLayout.COLOR_COUNT):
                    out.append(
                        colors[
                            base
                            + block * PaletteLayout.BLOCK_STRIDE
                            + stripe * PaletteLayout.STRIPE_STRIDE
                            + c
                        ]
                    )
    return out + colors[len(out) :]


def picture_offsets(data):
    """Offsets of every picture header, chained by total size."""
    if len(data) < Tim2Global.HEADER_BYTES or data[:4] != SubfileMagic.TEXTURE:
        return []
    candidates = (
        (Tim2Global.FORMAT1_PICTURE_START, Tim2Global.FORMAT0_PICTURE_START)
        if data[Tim2Global.FORMAT] == Tim2Global.GENKI_FORMAT
        else (Tim2Global.FORMAT0_PICTURE_START, Tim2Global.FORMAT1_PICTURE_START)
    )
    # Picture count is a u16 at +6 (genki-tim2.hexpat); reading only the
    # low byte truncates files with >255 pictures at count % 256.
    limit = (
        struct.unpack_from("<H", data, Tim2Global.PICTURE_COUNT)[0]
        or Tim2Global.MAX_PICTURE_COUNT
    )
    for start in candidates:
        offsets = []
        off = start
        while off + Tim2Limit.MIN_PICTURE_HEADER <= len(data) and len(offsets) < limit:
            total = struct.unpack_from("<I", data, off + Tim2PictureOffset.TOTAL_SIZE)[
                0
            ]
            if total < Tim2Limit.MIN_PICTURE_HEADER:
                break
            offsets.append(off)
            off += total
        if offsets and off <= len(data) + Tim2Global.TRAILING_TAIL_BYTES:
            return offsets
    return []


def _pic_psm(data, pic_off, npix=0, image_size=0):
    """(TEX0, GS PSM) for a picture, with the +19 depth-byte fallback."""
    tex0 = struct.unpack_from("<Q", data, pic_off + Tim2PictureOffset.TEX0)[0]
    psm = (tex0 >> Tim2Tex0.PSM_SHIFT) & Tim2Tex0.PSM_MASK
    if psm == PixelFormat.CT32:
        # Some Genki writers leave TEX0's PSM field zeroed and carry the
        # format in the picture-header byte at +19 instead (4=T4, 5=T8).
        by_depth = {
            Tim2DepthByte.CT32: PixelFormat.CT32,
            Tim2DepthByte.CT24: PixelFormat.CT24,
            Tim2DepthByte.CT16: PixelFormat.CT16,
            Tim2DepthByte.CT16S: PixelFormat.CT16S,
            Tim2DepthByte.T4: PixelFormat.T4,
            Tim2DepthByte.T8: PixelFormat.T8,
        }.get(data[pic_off + Tim2PictureOffset.DEPTH], 0)
        # PSMCT32 legitimately has PSM 0, and its depth byte (3) collides
        # with CT16S in the table above; let the image size decide. Small
        # images are padded to the 128-byte minimum block.
        if (
            by_depth == PixelFormat.CT16S
            and npix
            and image_size >= npix * Tim2Color.RGBA_BYTES
            and image_size - npix * Tim2Color.RGBA_BYTES < Tim2Limit.MIN_IMAGE_BLOCK
        ):
            psm = PixelFormat.CT32
        else:
            psm = by_depth
    return tex0, psm


# GS-swizzle de-interleaving for bank pictures (PictFormat != 0).
# T4: Dageron's UnSwizzle4X (via gta.nick7.com / Fireboyd78 gist).
# T8: piken's Unswizzle8 (ResHax topic 696, from ps2linux ezSwizzle).
# Both scatter storage pixel -> image pixel; tables are cached per size.
_SWIZZLE_TABLES = {}
_INTERLACE4 = (0x00, 0x10, 0x02, 0x12, 0x11, 0x01, 0x13, 0x03)
_MATRIX4 = (0, 1, -1, 0)
_TILE4 = (4, -4)


def _swizzle_positions(width, height, psm):
    """pos[storage_pixel] = image_pixel for a GS-swizzled T4/T8 picture."""
    key = (width, height, psm)
    tab = _SWIZZLE_TABLES.get(key)
    if tab is not None:
        return tab
    tab = [0] * (width * height)
    if psm == PSM_T4:
        # Requires width % 32 == 0 and height % 16 == 0 (checked by caller);
        # source stride MW == width then.
        for y in range(height):
            odd = y & 1
            num1 = (y // Tim2Swizzle.TILE_ROW) & 1
            yy = y + _MATRIX4[y % Tim2Swizzle.TILE_ROW]
            row_base = (y - 1) * width if odd else y * width
            for x in range(width):
                num4 = (x // Tim2Swizzle.TILE_WIDTH) % Tim2Swizzle.T4_NUM4_MOD + (
                    Tim2Swizzle.T4_NUM4_ODD_BIT if odd else 0
                )
                i = (
                    _INTERLACE4[num4]
                    + (x * Tim2Swizzle.TILE_WIDTH) % Tim2Swizzle.T4_X_DIV16
                    + (x // Tim2Swizzle.T4_X_DIV16) * Tim2Swizzle.INTERLACE_STRIDE
                    + row_base
                )
                xx = (
                    x
                    + num1
                    * _TILE4[(x // Tim2Swizzle.TILE_WIDTH) & Tim2Swizzle.T8_PAIR_MASK]
                )
                j = yy * width + xx
                if 0 <= i < len(tab) and 0 <= j < len(tab):
                    tab[i] = j
    else:  # PSM_T8
        for y in range(height):
            block_y = (y & ~Tim2Swizzle.BLOCK_Y_MASK) * width
            swap = (
                ((y + Tim2Swizzle.T8_SWAP_SHIFT) >> Tim2Swizzle.T8_SWAP_SHIFT)
                & Tim2Swizzle.T8_PAIR_MASK
            ) * Tim2Swizzle.T8_SWAP_BIT
            pos_y = (
                ((y & ~Tim2Swizzle.T8_ROW_MASK) >> Tim2Swizzle.T8_POS_Y_SHIFT)
                + (y & Tim2Swizzle.T8_PAIR_MASK)
            ) & Tim2Swizzle.T8_POS_Y_MASK
            col_base = pos_y * width * Tim2Swizzle.T8_COL_BASE_FACTOR
            byte_y = (y >> Tim2Swizzle.T8_BYTE_Y_SHIFT) & Tim2Swizzle.T8_PAIR_MASK
            for x in range(width):
                src = (
                    block_y
                    + (x & ~Tim2Swizzle.BLOCK_Y_MASK) * Tim2Swizzle.T8_COL_BASE_FACTOR
                    + col_base
                    + ((x + swap) & Tim2Swizzle.T8_COLUMN_MASK) * Tim2Swizzle.TILE_ROW
                    + byte_y
                    + ((x >> Tim2Swizzle.T8_COLUMN_BIT) & Tim2Swizzle.T8_OFFSET_MASK)
                )
                if 0 <= src < len(tab):
                    tab[src] = y * width + x
    if len(_SWIZZLE_TABLES) >= 16:
        _SWIZZLE_TABLES.clear()
    _SWIZZLE_TABLES[key] = tab
    return tab


def _decode_pic(data, pic_off):
    """Return (width, height, rgba_bytes) for one picture, or None."""
    total, clut_size, image_size = struct.unpack_from("<III", data, pic_off)
    header_size = (
        struct.unpack_from("<H", data, pic_off + Tim2PictureOffset.HEADER_SIZE)[0]
        or Tim2Limit.DEFAULT_PICTURE_HEADER
    )
    width, height = struct.unpack_from("<HH", data, pic_off + Tim2PictureOffset.WIDTH)
    tex0, psm = _pic_psm(data, pic_off, width * height, image_size)
    npix = width * height
    if not npix or pic_off + header_size + image_size + clut_size > len(data):
        return None
    img = data[pic_off + header_size : pic_off + header_size + image_size]
    clut = data[
        pic_off + header_size + image_size : pic_off
        + header_size
        + image_size
        + clut_size
    ]
    need = {
        PixelFormat.T8: npix,
        PixelFormat.T4: (npix + 1) // 2,
        PixelFormat.CT32: npix * Tim2Color.RGBA_BYTES,
        PixelFormat.CT16: npix * 2,
        PixelFormat.CT16S: npix * 2,
    }.get(psm)
    if need is None or len(img) < need:
        return None
    colors = _clut_colors(clut)
    # CLUT format byte at +18: bit7 set = linear palette; KB2 leaves it
    # clear, so 8bpp palettes need the PS2 permutation applied.
    if (
        psm == PixelFormat.T8
        and colors
        and not data[pic_off + Tim2PictureOffset.CLUT_TYPE] & Tim2ClutType.LINEAR_FLAG
    ):
        colors = _unshuffle_palette(colors)
    rgba = bytearray(npix * Tim2Color.RGBA_BYTES)

    def put(px, r, g, b, a):
        rgba[px * 4 : px * 4 + 4] = bytes(
            (r, g, b, Tim2Color.ALPHA_MAX if a == Tim2Color.OPAQUE_ALPHA else a)
        )

    # GS-swizzled pictures (KB2 course banks): PictFormat byte +16 is
    # 16 (T4) / 48 (T8) here instead of 0. Small pictures Genki writes
    # with PictFormat 0 are linear even in bank files. Dimension guards
    # follow the reference algorithms (T4: w%32, h%16; T8: w%16, h%4).
    pos = None
    if data[pic_off + Tim2PictureOffset.PICT_FORMAT] != Tim2Format.LINEAR:
        if (
            psm == PixelFormat.T4
            and width % Tim2Swizzle.T4_WIDTH_MULT == 0
            and height % Tim2Swizzle.T4_HEIGHT_MULT == 0
        ) or (
            psm == PixelFormat.T8
            and width % Tim2Swizzle.T8_WIDTH_MULT == 0
            and height % Tim2Swizzle.T8_HEIGHT_MULT == 0
        ):
            pos = _swizzle_positions(width, height, psm)

    if psm == PixelFormat.T8 and colors:
        if np is not None:
            pal = np.array(colors, dtype=np.uint8)
            idx = (
                np.frombuffer(img[:npix], dtype=np.uint8).astype(np.int64) % len(pal)
            )
            pix = pal[idx]
            if pos is not None:
                out = np.empty_like(pix)
                out[np.array(pos, dtype=np.int64)] = pix
                pix = out
            return width, height, pix.tobytes()
        if pos is not None:
            for px in range(npix):
                rgba[pos[px] * 4 : pos[px] * 4 + 4] = bytes(
                    colors[img[px] % len(colors)]
                )
        else:
            for px in range(npix):
                rgba[px * 4 : px * 4 + 4] = bytes(colors[img[px] % len(colors)])
    elif psm == PixelFormat.T4 and colors:
        if np is not None:
            pal = np.array(colors, dtype=np.uint8)
            raw = np.frombuffer(img[: (npix + 1) // 2], dtype=np.uint8)
            idx = np.empty(npix, dtype=np.uint8)
            idx[0::2] = raw & Tim2Swizzle.NIBBLE_MASK
            idx[1::2] = raw[: npix // 2] >> Tim2Swizzle.NIBBLE_BITS
            pix = pal[idx % len(pal)]
            if pos is not None:
                out = np.empty_like(pix)
                out[np.array(pos, dtype=np.int64)] = pix
                pix = out
            return width, height, pix.tobytes()
        for px in range(npix):
            byte = img[px // 2]
            idx = (
                (byte >> Tim2Swizzle.NIBBLE_BITS)
                if px % 2
                else (byte & Tim2Swizzle.NIBBLE_MASK)
            )
            dst = pos[px] if pos is not None else px
            rgba[dst * 4 : dst * 4 + 4] = bytes(colors[idx % len(colors)])
    elif psm == PixelFormat.CT32:
        if np is not None:
            arr = np.frombuffer(img[: npix * 4], dtype=np.uint8).reshape(npix, 4).copy()
            arr[arr[:, 3] == Tim2Color.OPAQUE_ALPHA, 3] = Tim2Color.ALPHA_MAX
            return width, height, arr.tobytes()
        for px in range(npix):
            r, g, b, a = img[px * 4 : px * 4 + 4]
            put(px, r, g, b, a)
    elif psm in (PixelFormat.CT16, PixelFormat.CT16S):
        if np is not None:
            v = np.frombuffer(img[: npix * 2], dtype="<u2").astype(np.uint16)
            r5 = (v & Tim2Color.CT16_MASK5).astype(np.uint8)
            g5 = ((v >> Tim2Color.CT16_GREEN_SHIFT) & Tim2Color.CT16_MASK5).astype(
                np.uint8
            )
            b5 = ((v >> Tim2Color.CT16_BLUE_SHIFT) & Tim2Color.CT16_MASK5).astype(
                np.uint8
            )
            out = np.empty((npix, 4), dtype=np.uint8)
            out[:, 0] = (r5 << 3) | (r5 >> 2)
            out[:, 1] = (g5 << 3) | (g5 >> 2)
            out[:, 2] = (b5 << 3) | (b5 >> 2)
            out[:, 3] = np.where(
                v & Tim2Color.CT16_OPAQUE_BIT,
                Tim2Color.ALPHA_MAX,
                Tim2Color.ALPHA_TRANSPARENT,
            )
            return width, height, out.tobytes()
        for px in range(npix):
            v = struct.unpack_from("<H", img, px * 2)[0]
            r5 = v & Tim2Color.CT16_MASK5
            g5 = (v >> Tim2Color.CT16_GREEN_SHIFT) & Tim2Color.CT16_MASK5
            b5 = (v >> Tim2Color.CT16_BLUE_SHIFT) & Tim2Color.CT16_MASK5
            put(
                px,
                (r5 << 3) | (r5 >> 2),
                (g5 << 3) | (g5 >> 2),
                (b5 << 3) | (b5 >> 2),
                Tim2Color.ALPHA_MAX
                if v & Tim2Color.CT16_OPAQUE_BIT
                else Tim2Color.ALPHA_TRANSPARENT,
            )
    else:
        return None
    return width, height, bytes(rgba)


def decode_tim2_pictures(data):
    """Decode all pictures. The list is index-aligned with the pictures in
    the file; entries are None where a picture could not be decoded."""
    return [_decode_pic(data, off) for off in picture_offsets(data)]


def _pow2ceil(n):
    return 1 << (n - 1).bit_length() if n > 0 else 1


def gs_uv_transform(tex0, width, height):
    """(sx, sy, ox, oy) mapping file UVs to picture-normalized UVs:
    pic = (file - o) * s per axis.

    Genki writes model UVs normalized to the power-of-two GS texture
    buffer the game uploads the picture into, not to the picture itself:
    a 320x320 picture lives in a 512x512 buffer, so file UVs span
    0..0.625 while the artwork fills the whole picture (verified on
    Racing Battle C1 GP entry 1010: per-picture UV maxima equal
    W/next_pow2(W) for all 40 pictures). Five of those pictures (256x64
    rear bumpers) declare TH one higher than pow2ceil(height) in their
    TEX0, and their SFCs' UVs occupy only the [0.5, 1.0] half of buffer
    space with the artwork top at 0.5 (geometry-top verts carry file
    V=0.51) - i.e. the picture sits in the buffer's second half, hence
    the offset when the declared buffer exceeds pow2ceil. Power-of-two
    pictures (all KB2/KB3 samples) give identity. tex0 may be None."""

    def buf(half, dim):
        b = 1 << half if half else 0
        pc = _pow2ceil(dim)
        return b if pc <= b <= 2 * pc else pc

    if not width or not height:
        return (1.0, 1.0, 0.0, 0.0)
    tex0 = tex0 or 0
    buf_w = buf((tex0 >> Tim2Tex0.TW_SHIFT) & Tim2Tex0.FIELD_MASK, width)
    buf_h = buf((tex0 >> Tim2Tex0.TH_SHIFT) & Tim2Tex0.FIELD_MASK, height)
    ox = 1.0 - width / buf_w if buf_w > _pow2ceil(width) else 0.0
    oy = 1.0 - height / buf_h if buf_h > _pow2ceil(height) else 0.0
    return (buf_w / width, buf_h / height, ox, oy)


def clamp_v_transform(w20, w21, pic_h):
    """(sy, oy) V transform from an SFC's GS CLAMP words (20/21), or None.

    The SFC header words 20/21 carry the material's GS CLAMP register
    (MINV at bits 24-33, MAXV at 34-43 of the combined 64-bit value):
    the picture sits in a buffer window [MINV, MAXV] whose height equals
    the picture height, at offset MINV in a buffer of height
    next_pow2(MAXV+1). File UVs are normalized to that buffer, so
    pic_v = (file_v - MINV/bufH) * (bufH/picH). Verified on TXR3 entry
    169 (all 115 textured SFCs: window height == picH, every UV lands
    in [0,1] after the transform; scales are powers of two) and
    consistent with KB2 (window = full picture, identity) and RBC1
    (MINV=64 in 128 buffer for the TH7 rear-bumper pics). KB1's words
    20/21 are template constants whose window height != picH, so they
    fall back to gs_uv_transform. Returns None when the window height
    does not equal pic_h."""
    v = (w20 & Tim2Clamp.WORD32_MASK) | (
        (w21 & Tim2Clamp.WORD32_MASK) << Tim2Clamp.QWORD_BITS
    )
    minv = (v >> Tim2Clamp.MINV_SHIFT) & Tim2Clamp.FIELD_MASK
    maxv = (v >> Tim2Clamp.MAXV_SHIFT) & Tim2Clamp.FIELD_MASK
    if not pic_h or maxv - minv + 1 != pic_h:
        return None
    buf_h = _pow2ceil(maxv + 1)
    return (buf_h / pic_h, minv / buf_h)


def clamp_u_transform(w20, w21, pic_w):
    """(sx, ox) U transform from an SFC's GS CLAMP words, or None:
    pic_u = (file_u - ox) * sx.

    Companion to clamp_v_transform for the U axis, from the same EE
    computation (TXR3 FUN_0013bc20): MINU is bits [13:4] of the clamp
    qword, MAXU bits [23:14]. The picture sits in a buffer window
    [MINU, MAXU] whose width equals pic_w, at offset MINU in a buffer
    of width next_pow2(MAXU+1); file UVs are buffer-normalized, so
    pic_u = (file_u*bufW - MINU)/winW with bufW = next_pow2(MAXU+1).
    Gated on MINU > 0 and window width == pic_w: SFCs whose window
    starts at texel 0 keep the plain gs_uv_transform mapping (body
    panels). Verified on TXR3 entry 169: mesh 60 (MINU=64, MAXU=127,
    64px pic, bufW=128) maps file U [0.527, 0.972] to [0.054, 0.944]
    unflipped across the full lamp strip; all 46 gated SFCs land in
    [0,1]."""
    v = (w20 & Tim2Clamp.WORD32_MASK) | (
        (w21 & Tim2Clamp.WORD32_MASK) << Tim2Clamp.QWORD_BITS
    )
    minu = (v & Tim2Clamp.MINU_MASK) >> Tim2Clamp.MINU_SHIFT
    maxu = (v >> Tim2Clamp.MAXU_SHIFT) & Tim2Clamp.FIELD_MASK
    if not pic_w or minu == 0 or maxu - minu + 1 != pic_w:
        return None
    buf_w = _pow2ceil(maxu + 1)
    return (buf_w / pic_w, minu / buf_w)


def decode_tim2(data):
    """First picture as (width, height, rgba_bytes), or None."""
    pics = decode_tim2_pictures(data)
    return pics[0] if pics else None


def _picture_offsets_at(data, start):
    """Chain picture offsets from an explicit start by total size."""
    offsets = []
    off = start
    while off + Tim2Limit.MIN_PICTURE_HEADER <= len(data):
        total = struct.unpack_from("<I", data, off + Tim2PictureOffset.TOTAL_SIZE)[0]
        if total < Tim2Limit.MIN_PICTURE_HEADER:
            break
        offsets.append(off)
        off += total
    return offsets


def is_picture_stream(data):
    """True for a bare picture stream (KB3 .dat texture subfiles): pictures
    chained from offset 0 with no TIM2 global header. The first picture
    must be size-consistent (total == header + image + CLUT) and the chain
    must consume the buffer (allowing a small tail pad)."""
    if len(data) < Tim2Limit.MIN_PICTURE_HEADER or data[:4] == SubfileMagic.TEXTURE:
        return False
    total, clut_size, image_size = struct.unpack_from("<III", data, 0)
    header_size, _colors = struct.unpack_from(
        "<HH", data, Tim2PictureOffset.HEADER_SIZE
    )
    width, height = struct.unpack_from("<HH", data, Tim2PictureOffset.WIDTH)
    if not (
        Tim2Limit.MIN_PICTURE_HEADER <= header_size <= Tim2Limit.MAX_PICTURE_HEADER
        and width
        and height
    ):
        return False
    if total != header_size + image_size + clut_size:
        return False
    offsets = _picture_offsets_at(data, 0)
    if not offsets:
        return False
    end = (
        offsets[-1]
        + struct.unpack_from("<I", data, offsets[-1] + Tim2PictureOffset.TOTAL_SIZE)[0]
    )
    return end <= len(data) and len(data) - end < Tim2Limit.MAX_TAIL_PAD


def decode_tim2_pictures_bare(data):
    """Decode a bare picture stream (no TIM2 global header)."""
    return [_decode_pic(data, off) for off in _picture_offsets_at(data, 0)]


def decode_pictures(data):
    """Decode either a TIM2 file or a bare picture stream."""
    if data[:4] == SubfileMagic.TEXTURE:
        return decode_tim2_pictures(data)
    if is_picture_stream(data):
        return decode_tim2_pictures_bare(data)
    return []


def _headers_at(data, offsets):
    headers = []
    for off in offsets:
        total, clut_size, image_size = struct.unpack_from("<III", data, off)
        header_size, clut_colors = struct.unpack_from(
            "<HH", data, off + Tim2PictureOffset.HEADER_SIZE
        )
        width, height = struct.unpack_from("<HH", data, off + Tim2PictureOffset.WIDTH)
        tex0, psm = _pic_psm(data, off, width * height, image_size)
        tex1, gs40, gs44 = struct.unpack_from(
            "<QII", data, off + Tim2PictureOffset.TEX1
        )
        headers.append(
            {
                "offset": off,
                "total_size": total,
                "clut_size": clut_size,
                "image_size": image_size,
                "header_size": header_size or Tim2Limit.DEFAULT_PICTURE_HEADER,
                "clut_colors": clut_colors,
                "pict_format": data[off + Tim2PictureOffset.PICT_FORMAT],
                "mipmap_count": data[off + Tim2PictureOffset.MIPMAP_COUNT],
                "clut_type": data[off + Tim2PictureOffset.CLUT_TYPE],
                "depth": data[off + Tim2PictureOffset.DEPTH],
                "width": width,
                "height": height,
                "tex0": tex0,
                "tex1": tex1,
                "gs40": gs40,
                "gs44": gs44,
                "psm": psm,
            }
        )
    return headers


def picture_headers(data):
    """Per-picture header fields for a TIM2 file, index-aligned with
    decode_tim2_pictures. Fields follow genki-tim2.hexpat / tim2v4b_e:
    +0 total size, +4 CLUT size, +8 image size, +12 header size, +14 CLUT
    colour count, +16 picture format, +17 mipmap count, +18 CLUT type,
    +19 image depth, +20/+22 width/height, +24 TEX0, +32 TEX1, +40 GS
    regs word, +44 TEXCLUT word."""
    return _headers_at(data, picture_offsets(data))


def picture_headers_bare(data):
    """Per-picture header fields for a bare picture stream."""
    return _headers_at(data, _picture_offsets_at(data, 0))


def picture_headers_any(data):
    """picture_headers for a TIM2 file or a bare picture stream."""
    if data[:4] == SubfileMagic.TEXTURE:
        return picture_headers(data)
    if is_picture_stream(data):
        return picture_headers_bare(data)
    return []


def picture_palette(data, hdr):
    """Decoder-logical RGBA palette of a paletted picture (alpha in the
    decoder's 255-for-opaque convention), or None for direct pictures.
    Stashing this at import lets export reproduce the source CLUT file
    bytes exactly: TXR3's loader re-arranges CLUTs on upload (16x16
    BITBLT parcel), so a re-quantized palette order garbles ingame even
    though every other line of defence (headers, pixels, arrangement)
    matches retail."""
    if hdr["psm"] not in (PixelFormat.T8, PixelFormat.T4) or not hdr["clut_size"]:
        return None
    hs = hdr["header_size"] or Tim2Limit.DEFAULT_PICTURE_HEADER
    start = hdr["offset"] + hs + hdr["image_size"]
    colors = _clut_colors(data[start : start + hdr["clut_size"]])
    if (
        hdr["psm"] == PixelFormat.T8
        and colors
        and not hdr["clut_type"] & Tim2ClutType.LINEAR_FLAG
    ):
        colors = _unshuffle_palette(colors)
    return colors


# Encoding (write side). The game recomputes most TEX0 fields on load,
# so synthesized TEX0/TEX1 values are accepted; source words are reused
# when available. The 8bpp palette permutation swaps index bits 3 and 4
# (its own inverse).
_shuffle_palette = _unshuffle_palette

_DEPTH = {
    PixelFormat.T8: 5,
    PixelFormat.T4: 4,
    PixelFormat.CT32: 3,
    PixelFormat.CT24: 2,
    PixelFormat.CT16: 1,
    PixelFormat.CT16S: 1,
}
_BPP = {
    PixelFormat.T8: PixelBits.T8,
    PixelFormat.T4: PixelBits.T4,
    PixelFormat.CT32: PixelBits.CT32,
    PixelFormat.CT24: PixelBits.CT24,
    PixelFormat.CT16: PixelBits.CT16,
    PixelFormat.CT16S: PixelBits.CT16S,
}


def _synth_tex0(psm, width, height):
    tbw = max(1, (width * _BPP[psm]) // Tim2Tex0.TBW_BYTE_UNIT)
    tw = width.bit_length() - 1 if width and not width & (width - 1) else 0
    th = height.bit_length() - 1 if height and not height & (height - 1) else 0
    return (
        (tbw << Tim2Tex0.TBW_SHIFT)
        | (psm << Tim2Tex0.PSM_SHIFT)
        | (tw << Tim2Tex0.TW_SHIFT)
        | (th << Tim2Tex0.TH_SHIFT)
    )


def _median_cut_palette(counts, max_colors):
    """counts: {rgba_bytes: pixel_count}. Returns palette list of RGBA bytes."""

    def spread(box):
        if len(box) <= 1:
            return -1
        return max(
            max(c[k] for c, _ in box) - min(c[k] for c, _ in box) for k in range(3)
        )

    first = list(counts.items())
    boxes = [(spread(first), first)]
    while len(boxes) < max_colors:
        bi = max(range(len(boxes)), key=lambda i: boxes[i][0])
        if boxes[bi][0] < 0:
            break
        _, box = boxes.pop(bi)
        ch = max(
            range(3),
            key=lambda k: max(c[k] for c, _ in box) - min(c[k] for c, _ in box),
        )
        box.sort(key=lambda kv: kv[0][ch])
        total = sum(n for _, n in box)
        acc, split = 0, len(box) // 2
        for i, (_, n) in enumerate(box):
            acc += n
            if acc >= total // 2:
                split = i + 1
                break
        # A dominant colour sorted last can push split to len(box), which
        # would leave an empty box (and a divide-by-zero below).
        split = max(1, min(split, len(box) - 1))
        for part in (box[:split], box[split:]):
            boxes.append((spread(part), part))
    palette = []
    for _, box in boxes:
        tot = sum(n for _, n in box)
        if tot:
            palette.append(
                bytes(round(sum(c[k] * n for c, n in box) / tot) for k in range(4))
            )
    return palette


def _palettize(rgba, npix, max_colors):
    """Exact palette when the image fits, median-cut otherwise.
    Returns (palette_rgba_list, per-pixel index bytes)."""
    seen = {}
    palette = []
    over = False
    for px in range(npix):
        c = bytes(rgba[px * 4 : px * 4 + 4])
        if c not in seen:
            if len(palette) >= max_colors:
                over = True
                break
            seen[c] = len(palette)
            palette.append(c)
    if not over:
        return palette, bytes(
            seen[bytes(rgba[px * 4 : px * 4 + 4])] for px in range(npix)
        )
    counts = {}
    for px in range(npix):
        c = bytes(rgba[px * 4 : px * 4 + 4])
        counts[c] = counts.get(c, 0) + 1
    palette = _median_cut_palette(counts, max_colors)
    nearest = {}
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None and palette:
        pal = np.array([list(c) for c in palette], dtype=np.int32)
        uniq = list(counts)
        for s in range(0, len(uniq), PaletteBatch.SIZE):
            chunk = np.array(
                [list(c) for c in uniq[s : s + PaletteBatch.SIZE]], dtype=np.int32
            )
            dist = ((chunk[:, None, :] - pal[None, :, :]) ** 2).sum(axis=2)
            for j, idx in enumerate(dist.argmin(axis=1)):
                nearest[uniq[s + j]] = int(idx)
    else:
        for c in counts:
            nearest[c] = min(
                range(len(palette)),
                key=lambda i: sum((palette[i][k] - c[k]) ** 2 for k in range(4)),
            )
    indices = bytearray(npix)
    for px in range(npix):
        indices[px] = nearest[bytes(rgba[px * 4 : px * 4 + 4])]
    return palette, bytes(indices)


def encode_picture(
    width,
    height,
    rgba,
    psm=PixelFormat.T8,
    tex0=None,
    tex1=Tim2Tex0.DEFAULT_TEX1,
    gs40=Tim2Tex0.DEFAULT_GS40,
    gs44=Tim2Tex0.DEFAULT_GS44,
    header_size=Tim2Global.FORMAT1_PICTURE_START,
    t4_clut_pad=Tim2Limit.T4_DEFAULT_CLUT_PAD,
    palette=None,
):
    """Encode one TIM2 picture segment (header + image data + CLUT).

    rgba is row-major top-down bytes. Alpha 255 is stored as 0x80, the KB2
    opaque convention the decoder maps back to 255. Image data is linear
    (not GS-swizzled), CLUT follows the image data, and 8bpp palettes are
    written in GS-swizzled order (ClutType bit7 clear), matching retail
    Genki files. Raises ValueError for unsupported PSMs (PSMCT24).
    """
    if psm == PixelFormat.CT24:
        raise ValueError("PSMCT24 TIM2 encoding is not supported")
    if psm not in _BPP:
        raise ValueError("unsupported TIM2 PSM: %#x" % psm)
    npix = width * height
    if len(rgba) < npix * 4:
        raise ValueError("rgba buffer too small for %dx%d" % (width, height))
    paletted = psm in (PixelFormat.T8, PixelFormat.T4)
    max_colors = (
        Tim2Limit.CLUT_PALETTE_ENTRIES
        if psm == PixelFormat.T8
        else Tim2Limit.T4_PALETTE_ENTRIES
        if psm == PixelFormat.T4
        else 0
    )
    if paletted:
        if palette is not None:
            # Reuse the source palette order (see picture_palette):
            # exact color lookups, new colors appended into free slots,
            # full re-quantize only when the palette is exhausted.
            pal = [bytes(c) for c in palette[:max_colors]]
            lookup = {}
            for i, c in enumerate(pal):
                lookup.setdefault(c, i)
            idxs = bytearray(npix)
            ok = True
            for px in range(npix):
                c = bytes(rgba[px * 4 : px * 4 + 4])
                idx = lookup.get(c)
                if idx is None:
                    if len(pal) >= max_colors:
                        ok = False
                        break
                    idx = len(pal)
                    pal.append(c)
                    lookup[c] = idx
                idxs[px] = idx
            if ok:
                palette, indices = pal, bytes(idxs)
            else:
                palette, indices = _palettize(rgba, npix, max_colors)
        else:
            palette, indices = _palettize(rgba, npix, max_colors)
        if psm == PixelFormat.T8:
            img_data = indices
        else:
            img_data = bytearray((npix + 1) // 2)
            for px, idx in enumerate(indices):
                if px % 2:
                    img_data[px // 2] |= idx << 4
                else:
                    img_data[px // 2] |= idx
            img_data = bytes(img_data)
        stored = []
        for i in range(max_colors):
            if i < len(palette):
                r, g, b, a = palette[i]
                stored.append(
                    (r, g, b, Tim2Color.OPAQUE_ALPHA if a == Tim2Color.ALPHA_MAX else a)
                )
            else:
                stored.append((0, 0, 0, 0))
        if psm == PixelFormat.T8:
            stored = _shuffle_palette(stored)
        clut_data = b"".join(bytes(c) for c in stored)
        if psm == PixelFormat.T4 and len(clut_data) < t4_clut_pad:
            # TXR3 T4 pictures reserve 128 bytes for the 16-entry CLUT
            # (64 bytes of colour + 64 bytes zero padding); KB3 uses 64.
            clut_data += b"\x00" * (t4_clut_pad - len(clut_data))
        clut_colors = max_colors
        clut_type = Tim2ClutType.PALETTE
    elif psm == PixelFormat.CT32:
        img_data = bytearray(rgba[: npix * Tim2Color.RGBA_BYTES])
        for px in range(npix):
            if img_data[px * 4 + 3] == Tim2Color.ALPHA_MAX:
                img_data[px * 4 + 3] = Tim2Color.OPAQUE_ALPHA
        img_data = bytes(img_data)
        clut_data = b""
        clut_colors = 0
        clut_type = Tim2ClutType.DIRECT
    else:  # PSM_CT16 / PSM_CT16S
        out = bytearray(npix * 2)
        for px in range(npix):
            r, g, b, a = rgba[px * 4 : px * 4 + 4]
            v = (
                ((r >> 3) & Tim2Color.CT16_MASK5)
                | (((g >> 3) & Tim2Color.CT16_MASK5) << Tim2Color.CT16_GREEN_SHIFT)
                | (((b >> 3) & Tim2Color.CT16_MASK5) << Tim2Color.CT16_BLUE_SHIFT)
            )
            if a >= Tim2Color.CT16_ALPHA_THRESHOLD:
                v |= Tim2Color.CT16_OPAQUE_BIT
            struct.pack_into("<H", out, px * 2, v)
        img_data = bytes(out)
        clut_data = b""
        clut_colors = 0
        clut_type = Tim2ClutType.DIRECT
    if len(img_data) < Tim2Limit.MIN_IMAGE_BLOCK:
        # PS2 texture blocks have a 128-byte minimum image allocation.
        img_data += b"\x00" * (Tim2Limit.MIN_IMAGE_BLOCK - len(img_data))
    if tex0 is None:
        tex0 = _synth_tex0(psm, width, height)
    total = header_size + len(img_data) + len(clut_data)
    header = struct.pack(
        "<IIIHHBBBBHHQQII",
        total,
        len(clut_data),
        len(img_data),
        header_size,
        clut_colors,
        0,
        1,
        clut_type,
        _DEPTH[psm],
        width,
        height,
        tex0,
        tex1,
        gs40,
        gs44,
    )
    header += b"\x00" * (header_size - len(header))
    return header + img_data + clut_data


def encode_tim2(pictures):
    """Wrap encoded picture segments in a Genki-format TIM2 file
    (version 4, format 1, first picture at offset 128)."""
    out = bytearray(SubfileMagic.TEXTURE.value)
    out += bytes((Tim2Global.GLOBAL_VERSION, Tim2Global.GENKI_FORMAT))
    out += struct.pack("<H", len(pictures))
    out += b"\x00" * (Tim2Global.HEADER_BYTES - len(out))
    out += b"\x00" * (Tim2Global.FORMAT1_PICTURE_START - len(out))
    for pic in pictures:
        out += pic
    # Retail Genki TIM2 subfiles end with a 16-byte zero block.
    out += b"\x00" * Tim2Global.TRAILING_TAIL_BYTES
    return bytes(out)

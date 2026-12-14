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

Pixel data is stored linearly in KB2 car TIM2s (PictFormat byte +16 = 0;
checked by neighbour smoothness). KB2 course/track bank TIM2s instead
write PictFormat 16 (T4) / 48 (T8) and are GS-swizzled; those pictures
are de-swizzled in _decode_pic via _swizzle_positions (reference
algorithms: Dageron's UnSwizzle4X for T4, piken's Unswizzle8 for T8;
verified on Haruna bank pictures — "OMP"/"TRD" sign text, checkerboard
pic 23, sky pic 83).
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
    # Picture count is a u16 at +6 (genki-tim2.hexpat); reading only the
    # low byte truncates files with >255 pictures at count % 256.
    limit = struct.unpack_from("<H", data, 6)[0] or 0x10000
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


def _pic_psm(data, pic_off, npix=0, image_size=0):
    """(TEX0, GS PSM) for a picture, with the +19 depth-byte fallback."""
    tex0 = struct.unpack_from("<Q", data, pic_off + 24)[0]
    psm = (tex0 >> 20) & 0x3F
    if psm == 0:
        # Some Genki writers leave TEX0's PSM field zeroed and carry the
        # format in the picture-header byte at +19 instead (4=T4, 5=T8).
        by_depth = {0: PSM_CT32, 1: PSM_CT24, 2: PSM_CT16, 3: PSM_CT16S,
                    4: PSM_T4, 5: PSM_T8}.get(data[pic_off + 19], 0)
        # PSMCT32 legitimately has PSM 0, and its depth byte (3) collides
        # with CT16S in the table above; let the image size decide.
        if by_depth == PSM_CT16S and image_size == npix * 4 and npix:
            psm = PSM_CT32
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
            num1 = (y // 4) & 1
            yy = y + _MATRIX4[y % 4]
            row_base = (y - 1) * width if odd else y * width
            for x in range(width):
                num4 = (x // 4) % 4 + (4 if odd else 0)
                i = (_INTERLACE4[num4] + (x * 4) % 16
                     + (x // 16) * 32 + row_base)
                xx = x + num1 * _TILE4[(x // 4) & 1]
                j = yy * width + xx
                if 0 <= i < len(tab) and 0 <= j < len(tab):
                    tab[i] = j
    else:  # PSM_T8
        for y in range(height):
            block_y = (y & ~0xF) * width
            swap = (((y + 2) >> 2) & 1) * 4
            pos_y = (((y & ~3) >> 1) + (y & 1)) & 7
            col_base = pos_y * width * 2
            byte_y = (y >> 1) & 1
            for x in range(width):
                src = (block_y + (x & ~0xF) * 2 + col_base
                       + ((x + swap) & 7) * 4 + byte_y + ((x >> 2) & 2))
                if 0 <= src < len(tab):
                    tab[src] = y * width + x
    _SWIZZLE_TABLES[key] = tab
    return tab


def _decode_pic(data, pic_off):
    """Return (width, height, rgba_bytes) for one picture, or None."""
    total, clut_size, image_size = struct.unpack_from("<III", data, pic_off)
    header_size = struct.unpack_from("<H", data, pic_off + 12)[0] or 48
    width, height = struct.unpack_from("<HH", data, pic_off + 20)
    tex0, psm = _pic_psm(data, pic_off, width * height, image_size)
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

    # GS-swizzled pictures (KB2 course banks): PictFormat byte +16 is
    # 16 (T4) / 48 (T8) here instead of 0. Small pictures Genki writes
    # with PictFormat 0 are linear even in bank files. Dimension guards
    # follow the reference algorithms (T4: w%32, h%16; T8: w%16, h%4).
    pos = None
    if data[pic_off + 16] != 0:
        if psm == PSM_T4 and width % 32 == 0 and height % 16 == 0:
            pos = _swizzle_positions(width, height, psm)
        elif psm == PSM_T8 and width % 16 == 0 and height % 4 == 0:
            pos = _swizzle_positions(width, height, psm)

    if psm == PSM_T8 and colors:
        if pos is not None:
            for px in range(npix):
                rgba[pos[px] * 4:pos[px] * 4 + 4] = bytes(colors[img[px] % len(colors)])
        else:
            for px in range(npix):
                rgba[px * 4:px * 4 + 4] = bytes(colors[img[px] % len(colors)])
    elif psm == PSM_T4 and colors:
        for px in range(npix):
            byte = img[px // 2]
            idx = (byte >> 4) if px % 2 else (byte & 0xF)
            dst = pos[px] if pos is not None else px
            rgba[dst * 4:dst * 4 + 4] = bytes(colors[idx % len(colors)])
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
    V=0.51) — i.e. the picture sits in the buffer's second half, hence
    the offset when the declared buffer exceeds pow2ceil. Power-of-two
    pictures (all KB2/KB3 samples) give identity. tex0 may be None."""
    def buf(half, dim):
        b = 1 << half if half else 0
        pc = _pow2ceil(dim)
        return b if pc <= b <= 2 * pc else pc
    if not width or not height:
        return (1.0, 1.0, 0.0, 0.0)
    tex0 = tex0 or 0
    buf_w = buf((tex0 >> 26) & 0xF, width)
    buf_h = buf((tex0 >> 30) & 0xF, height)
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
    v = (w20 & 0xFFFFFFFF) | ((w21 & 0xFFFFFFFF) << 32)
    minv = (v >> 24) & 0x3FF
    maxv = (v >> 34) & 0x3FF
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
    v = (w20 & 0xFFFFFFFF) | ((w21 & 0xFFFFFFFF) << 32)
    minu = (v & 0x3FFF) >> 4
    maxu = (v >> 14) & 0x3FF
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
    while off + 48 <= len(data):
        total = struct.unpack_from("<I", data, off)[0]
        if total < 48:
            break
        offsets.append(off)
        off += total
    return offsets


def is_picture_stream(data):
    """True for a bare picture stream (KB3 .dat texture subfiles): pictures
    chained from offset 0 with no TIM2 global header. The first picture
    must be size-consistent (total == header + image + CLUT) and the chain
    must consume the buffer (allowing a small tail pad)."""
    if len(data) < 48 or data[:4] == b"TIM2":
        return False
    total, clut_size, image_size = struct.unpack_from("<III", data, 0)
    header_size, _colors = struct.unpack_from("<HH", data, 12)
    width, height = struct.unpack_from("<HH", data, 20)
    if not (48 <= header_size <= 4096 and width and height):
        return False
    if total != header_size + image_size + clut_size:
        return False
    offsets = _picture_offsets_at(data, 0)
    if not offsets:
        return False
    end = offsets[-1] + struct.unpack_from("<I", data, offsets[-1])[0]
    return end <= len(data) and len(data) - end < 64


def decode_tim2_pictures_bare(data):
    """Decode a bare picture stream (no TIM2 global header)."""
    return [_decode_pic(data, off) for off in _picture_offsets_at(data, 0)]


def decode_pictures(data):
    """Decode either a TIM2 file or a bare picture stream."""
    if data[:4] == b"TIM2":
        return decode_tim2_pictures(data)
    if is_picture_stream(data):
        return decode_tim2_pictures_bare(data)
    return []


def _headers_at(data, offsets):
    headers = []
    for off in offsets:
        total, clut_size, image_size = struct.unpack_from("<III", data, off)
        header_size, clut_colors = struct.unpack_from("<HH", data, off + 12)
        width, height = struct.unpack_from("<HH", data, off + 20)
        tex0, psm = _pic_psm(data, off, width * height, image_size)
        tex1, gs40, gs44 = struct.unpack_from("<QII", data, off + 32)
        headers.append({
            "offset": off, "total_size": total, "clut_size": clut_size,
            "image_size": image_size, "header_size": header_size or 48,
            "clut_colors": clut_colors, "pict_format": data[off + 16],
            "mipmap_count": data[off + 17], "clut_type": data[off + 18],
            "depth": data[off + 19], "width": width, "height": height,
            "tex0": tex0, "tex1": tex1, "gs40": gs40, "gs44": gs44, "psm": psm,
        })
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
    if data[:4] == b"TIM2":
        return picture_headers(data)
    if is_picture_stream(data):
        return picture_headers_bare(data)
    return []


# ---------------------------------------------------------------------------
# Encoding (write side, mirroring the Genki layout above)
#
# The KB2 game ignores/recomputes most TEX0 fields on load
# (PS2_TexImage2::reconditionGS rewrites PSM from the +19 depth byte and
# CPSM from +18; PS2_TextureBuffer::loadTexture adds its own VRAM offsets
# to TBP0/CBP), so reusing the source picture's TEX0/TEX1/GS words when
# available is belt-and-braces; synthesized values are also accepted.

# The 8bpp palette permutation swaps index bits 3 and 4, i.e. it is its own
# inverse (Rainbow's TIM2PaletteFilter applies the same function both ways).
_shuffle_palette = _unshuffle_palette

_DEPTH = {PSM_T8: 5, PSM_T4: 4, PSM_CT32: 3, PSM_CT24: 2, PSM_CT16: 1, PSM_CT16S: 1}
_BPP = {PSM_T8: 8, PSM_T4: 4, PSM_CT32: 32, PSM_CT24: 24, PSM_CT16: 16, PSM_CT16S: 16}


def _synth_tex0(psm, width, height):
    tbw = max(1, (width * _BPP[psm]) // 512)
    tw = width.bit_length() - 1 if width and not width & (width - 1) else 0
    th = height.bit_length() - 1 if height and not height & (height - 1) else 0
    return (tbw << 14) | (psm << 20) | (tw << 26) | (th << 30)


def _median_cut_palette(counts, max_colors):
    """counts: {rgba_bytes: pixel_count}. Returns palette list of RGBA bytes."""
    def spread(box):
        if len(box) <= 1:
            return -1
        return max(max(c[k] for c, _ in box) - min(c[k] for c, _ in box)
                   for k in range(3))

    first = list(counts.items())
    boxes = [(spread(first), first)]
    while len(boxes) < max_colors:
        bi = max(range(len(boxes)), key=lambda i: boxes[i][0])
        if boxes[bi][0] < 0:
            break
        _, box = boxes.pop(bi)
        ch = max(range(3), key=lambda k: max(c[k] for c, _ in box) - min(c[k] for c, _ in box))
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
            palette.append(bytes(round(sum(c[k] * n for c, n in box) / tot) for k in range(4)))
    return palette


def _palettize(rgba, npix, max_colors):
    """Exact palette when the image fits, median-cut otherwise.
    Returns (palette_rgba_list, per-pixel index bytes)."""
    seen = {}
    palette = []
    over = False
    for px in range(npix):
        c = bytes(rgba[px * 4:px * 4 + 4])
        if c not in seen:
            if len(palette) >= max_colors:
                over = True
                break
            seen[c] = len(palette)
            palette.append(c)
    if not over:
        return palette, bytes(seen[bytes(rgba[px * 4:px * 4 + 4])] for px in range(npix))
    counts = {}
    for px in range(npix):
        c = bytes(rgba[px * 4:px * 4 + 4])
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
        for s in range(0, len(uniq), 4096):
            chunk = np.array([list(c) for c in uniq[s:s + 4096]], dtype=np.int32)
            dist = ((chunk[:, None, :] - pal[None, :, :]) ** 2).sum(axis=2)
            for j, idx in enumerate(dist.argmin(axis=1)):
                nearest[uniq[s + j]] = int(idx)
    else:
        for c in counts:
            nearest[c] = min(range(len(palette)),
                             key=lambda i: sum((palette[i][k] - c[k]) ** 2 for k in range(4)))
    indices = bytearray(npix)
    for px in range(npix):
        indices[px] = nearest[bytes(rgba[px * 4:px * 4 + 4])]
    return palette, bytes(indices)


def encode_picture(width, height, rgba, psm=PSM_T8, tex0=None, tex1=0x260,
                   gs40=0, gs44=1, header_size=128):
    """Encode one TIM2 picture segment (header + image data + CLUT).

    rgba is row-major top-down bytes. Alpha 255 is stored as 0x80, the KB2
    opaque convention the decoder maps back to 255. Image data is linear
    (not GS-swizzled), CLUT follows the image data, and 8bpp palettes are
    written in GS-swizzled order (ClutType bit7 clear), matching retail
    Genki files. Raises ValueError for unsupported PSMs (PSMCT24).
    """
    if psm == PSM_CT24:
        raise ValueError("PSMCT24 TIM2 encoding is not supported")
    if psm not in _BPP:
        raise ValueError("unsupported TIM2 PSM: %#x" % psm)
    npix = width * height
    if len(rgba) < npix * 4:
        raise ValueError("rgba buffer too small for %dx%d" % (width, height))
    paletted = psm in (PSM_T8, PSM_T4)
    max_colors = 256 if psm == PSM_T8 else 16 if psm == PSM_T4 else 0
    if paletted:
        palette, indices = _palettize(rgba, npix, max_colors)
        if psm == PSM_T8:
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
                stored.append((r, g, b, 128 if a == 255 else a))
            else:
                stored.append((0, 0, 0, 0))
        if psm == PSM_T8:
            stored = _shuffle_palette(stored)
        clut_data = b"".join(bytes(c) for c in stored)
        clut_colors = max_colors
        clut_type = 3
    elif psm == PSM_CT32:
        img_data = bytearray(rgba[:npix * 4])
        for px in range(npix):
            if img_data[px * 4 + 3] == 255:
                img_data[px * 4 + 3] = 128
        img_data = bytes(img_data)
        clut_data = b""
        clut_colors = 0
        clut_type = 0
    else:  # PSM_CT16 / PSM_CT16S
        out = bytearray(npix * 2)
        for px in range(npix):
            r, g, b, a = rgba[px * 4:px * 4 + 4]
            v = ((r >> 3) & 0x1F) | (((g >> 3) & 0x1F) << 5) | (((b >> 3) & 0x1F) << 10)
            if a >= 128:
                v |= 0x8000
            struct.pack_into("<H", out, px * 2, v)
        img_data = bytes(out)
        clut_data = b""
        clut_colors = 0
        clut_type = 0
    if tex0 is None:
        tex0 = _synth_tex0(psm, width, height)
    total = header_size + len(img_data) + len(clut_data)
    header = struct.pack("<IIIHHBBBBHHQQII", total, len(clut_data), len(img_data),
                         header_size, clut_colors, 0, 1, clut_type, _DEPTH[psm],
                         width, height, tex0, tex1, gs40, gs44)
    header += b"\x00" * (header_size - len(header))
    return header + img_data + clut_data


def encode_tim2(pictures):
    """Wrap encoded picture segments in a Genki-format TIM2 file
    (version 4, format 1, first picture at offset 128)."""
    out = bytearray(b"TIM2")
    out += bytes((4, 1)) + struct.pack("<H", len(pictures)) + b"\x00" * 8
    out += b"\x00" * (128 - len(out))
    for pic in pictures:
        out += pic
    return bytes(out)

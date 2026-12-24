"""Export XVI/XMDL (KB2 layout) from Blender.

Mesh objects (plus their EMPTY/MESH ancestors) become OBJ records under a
single ACT. Each material slot becomes an SFC whose triangle strips are
encoded as VU1 packets (CMD 0x68 positions, 0x64 UV, 0x6D normals, 0x6E
colours), matching the chunk layout found in Kaido Battle 2 files:
strips of at most 50 vertices, 0x6C bounding-box packet carrying the
winding sign (+/-1.0 in the 0x6C packet and its flag in header word 2),
and a 16-byte DMA RET tag (0x60000000) after the last chunk.
"""

import collections
import math
import struct

from .format_enums import (
    ActDefault,
    ActWord,
    ChunkHeader,
    DefaultSfcFlags,
    DmaBlock,
    DmaTag,
    FixedFloatBits,
    HeaderWord,
    ObjFlags,
    ObjWord3,
    SfcFlags,
    SfcTemplateWord,
    StripLimit,
    TemplateStorage,
    TexWordShift,
    Tim2Global,
    Tim2Tex0,
    VifCommand,
    VifCycle,
    VifImmediate,
    VifMask,
    VifPacketCount,
    VifScale,
    VifSlot,
    VifStripByte,
    XviSize,
)

# Packet opcodes (see xvi.py XVI_chunk)
CMD_1 = VifCommand.STCYCL
CMD_TEXCOORD_F = VifCommand.UV_F32
CMD_TEXCOORD_S16 = VifCommand.UV_S16
# KB3 (all-00.1) UVs: s16 pairs x4 (x8-scaled + normalized). Same tag as
# the s16 normals packet in 00.2 files; the version strings disambiguate.
CMD_TEXCOORD_S16X4 = VifCommand.NORMAL_S16
CMD_POSITION = VifCommand.POSITION
CMD_NORMAL_S8 = VifCommand.NORMAL_S8
CMD_NORMAL = VifCommand.NORMAL_S16
CMD_FLAG = VifCommand.STRIP_FLAGS
CMD_COLOR = VifCommand.COLOR
CMD_BBOX = VifCommand.BBOX
CMD_END = VifCommand.END

MAX_STRIP_VERTS = StripLimit.MAX_VERTICES  # hard limit observed in every KB2 chunk
_TX_WIND_NEG = struct.unpack("<f", struct.pack("<I", FixedFloatBits.NEG_ONE_ULP))[0]


def _cyclic_equal(a, b):
    return (
        a == b
        or (a[0], a[1], a[2]) == (b[1], b[2], b[0])
        or (a[0], a[1], a[2]) == (b[2], b[0], b[1])
    )


def stripify(tris, max_verts=MAX_STRIP_VERTS, exact=False):
    """Greedy triangle-strip builder. Returns [(strip, flipped), ...].

    flipped=True means the strip is built in reverse winding order, so the
    chunk must carry a -1.0 winding sign in its 0x6C packet. exact compares
    tuples as well as cyclic rotations (RBC1 source strips are long chains;
    the legacy list-vs-tuple comparison stopped them at 4 vertices)."""
    by_edge = {}
    for ti, tri in enumerate(tris):
        for e in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            by_edge.setdefault(frozenset(e), []).append(ti)
    used = [False] * len(tris)

    def grow(start, flipped, taken):
        strip = list(start)
        while len(strip) < max_verts:
            x, y = strip[-2], strip[-1]
            i = len(strip)
            found = None
            for tj in by_edge.get(frozenset((x, y)), ()):
                if tj in taken or used[tj]:
                    continue
                cand = tris[tj]
                rest = [v for v in cand if v != x and v != y]
                if len(rest) != 1:
                    continue
                pre = (x, y, rest[0]) if i % 2 == 0 else (y, x, rest[0])
                want = cand if not flipped else (cand[0], cand[2], cand[1])
                if exact:
                    ok = _cyclic_equal(tuple(pre), tuple(want))
                else:
                    ok = _cyclic_equal(pre, want)
                if ok:
                    found = (tj, rest[0])
                    break
            if not found:
                break
            taken.add(found[0])
            strip.append(found[1])
        return strip

    strips = []
    for ti, tri in enumerate(tris):
        if used[ti]:
            continue
        orders = [
            (tri, False),
            ((tri[1], tri[2], tri[0]), False),
            ((tri[2], tri[0], tri[1]), False),
            ((tri[0], tri[2], tri[1]), True),
            ((tri[2], tri[1], tri[0]), True),
            ((tri[1], tri[0], tri[2]), True),
        ]
        best = None
        for start, flipped in orders:
            taken = {ti}
            strip = grow(start, flipped, taken)
            if best is None or len(strip) > len(best[0]):
                best = (strip, flipped, taken)
        used_strip, flipped, taken = best
        for tj in taken:
            used[tj] = True
        strips.append((used_strip, flipped))
    return strips


def _packet(stream, immediate, num, cmd, payload=b""):
    stream += struct.pack("<HBB", immediate, num, cmd)
    stream += payload


def _encode_chunk(
    corners,
    winding=1.0,
    slots=(VifSlot.KB2_POSITION, VifSlot.KB2_UV, VifSlot.KB2_NORMAL, VifSlot.KB2_COLOR),
    uv_mode="f32",
    normal_mode="s16",
    slot5="color",
    clear_y=False,
    terminator=True,
    first_cycle=VifCycle.KB2,
    bbox_x=None,
):
    """Shared chunk writer for all layouts.
    corners: [(pos3, uv2|None, normal3|None, color4|None), ...]
    slots: packet immediates (position, UV, normal, color).
    uv_mode: "f32" (0x64 floats, KB2/TXR3), "kb3" (0x6D s16 pairs x8 +
      normalized, KB3), "s16" (0x65 s16/4096, RBC1).
    normal_mode: "s16" (0x6D, KB2) or "s8" (0x6A, KB3/RBC1).
    slot5: "color" (colour packet if present, END always; KB2/TXR3),
      "kb3" (colour if present else 0x62 flags; END always),
      "rbc1" (colour + END if present, else 0x62 all-FF flags, no END).
    clear_y: clear the Y float LSB so no vertex reads as ADC (KB3/RBC1
      separate strips need no joins). terminator: trailing 0x0404 CMD_1
      packet (KB2/KB3 chunks carry it, RBC1 chunks do not)."""
    n = len(corners)
    positions = [c[0] for c in corners]
    mn = [min(p[k] for p in positions) for k in range(3)]
    mx = [max(p[k] for p in positions) for k in range(3)]
    stream = bytearray()
    _packet(stream, first_cycle, VifPacketCount.ZERO, CMD_1)
    if bbox_x is None:
        _packet(
            stream,
            VifImmediate.COUNT_MARKER,
            VifPacketCount.BBOX_KB2,
            CMD_BBOX,
            struct.pack(
                "<4f3fI",
                mn[0],
                mn[1],
                mn[2],
                winding,
                mx[0],
                mx[1],
                mx[2],
                VifImmediate.COUNT_MARKER | n,
            ),
        )
    else:
        # TXR3 (SB01) 0x6C packet: 4 vectors (64 bytes) with count and
        # winding markers in rows 0/3 and bbox min/max in rows 1/2:
        #   row0/3: [0x8000|n, X (row0 with bit 15 set), 0x412, winding]
        #   row1/2: [min/max xyz, 1.0]
        # X is constant per SFC: 0x30164000 | (0x80000 if flags&0x20) |
        # (0x200000 if flags&0x10).
        wf = _TX_WIND_NEG if winding < 0 else 1.0
        payload = struct.pack(
            "<3If",
            VifImmediate.COUNT_MARKER | n,
            bbox_x | VifImmediate.BBOX_X_FLAG,
            VifImmediate.TXR3_BBOX_MAGIC,
            wf,
        )
        payload += struct.pack("<4f", mn[0], mn[1], mn[2], 1.0)
        payload += struct.pack("<4f", mx[0], mx[1], mx[2], 1.0)
        payload += struct.pack(
            "<3If",
            VifImmediate.COUNT_MARKER | n,
            bbox_x,
            VifImmediate.TXR3_BBOX_MAGIC,
            wf,
        )
        _packet(
            stream,
            VifImmediate.COUNT_MARKER,
            VifPacketCount.BBOX_TXR3,
            CMD_BBOX,
            payload,
        )
    _packet(stream, VifCycle.ATTRIBUTES, VifPacketCount.ZERO, CMD_1)
    if clear_y:
        pos_payload = bytearray()
        for p in positions:
            pos_payload += struct.pack("<3f", p[0], _clear_y_lsb(p[1]), p[2])
        _packet(stream, slots[0], n, CMD_POSITION, bytes(pos_payload))
    else:
        _packet(
            stream,
            slots[0],
            n,
            CMD_POSITION,
            struct.pack("<%df" % (n * 3), *[v for p in positions for v in p]),
        )
    if any(c[1] is not None for c in corners):
        if uv_mode == "kb3":

            def s16(v):
                return max(VifScale.S16_MIN, min(VifScale.S16_MAX, round(v)))

            payload = bytearray()
            for c in corners:
                u, v = c[1] or (0.0, 0.0)
                payload += struct.pack(
                    "<4h",
                    s16(u / 8 * VifScale.S16_MAX),
                    s16(v / 8 * VifScale.S16_MAX),
                    s16(u * VifScale.S16_MAX),
                    s16(v * VifScale.S16_MAX),
                )
            _packet(stream, slots[1], n, CMD_TEXCOORD_S16X4, bytes(payload))
        elif uv_mode == "s16":

            def s16(v):
                return max(
                    VifScale.S16_MIN, min(VifScale.S16_MAX, round(v * VifScale.S16_UV))
                )

            payload = bytearray()
            for c in corners:
                u, v = c[1] or (0.0, 0.0)
                payload += struct.pack("<2h", s16(u), s16(v))
            _packet(stream, slots[1], n, CMD_TEXCOORD_S16, bytes(payload))
        else:
            _packet(
                stream,
                slots[1],
                n,
                CMD_TEXCOORD_F,
                struct.pack(
                    "<%df" % (n * 2),
                    *[v for c in corners for v in (c[1] or (0.0, 0.0))],
                ),
            )
    has_normals = any(c[2] is not None for c in corners)
    if has_normals:
        if normal_mode == "s8":
            payload = bytearray()
            for c in corners:
                raw = c[5] if len(c) > 5 else None
                if raw is not None and all(
                    VifScale.S8_MIN <= int(v) <= VifScale.S8_MAX for v in raw
                ):
                    payload += bytes(int(v) & VifMask.BYTE for v in raw)
                else:
                    for v in c[2] or (0.0, 0.0, 0.0):
                        payload.append(
                            max(
                                -VifScale.S8_NORMAL,
                                min(VifScale.S8_NORMAL, round(v * VifScale.S8_NORMAL)),
                            )
                            & VifMask.BYTE
                        )
            payload += b"\x00" * ((4 - len(payload) % 4) % 4)
            _packet(stream, slots[2], n, CMD_NORMAL_S8, bytes(payload))
        else:
            payload = bytearray()
            for c in corners:
                nw = c[4] if len(c) > 4 and c[4] is not None else VifScale.S16_MAX
                raw = c[5] if len(c) > 5 else None
                if raw is not None:
                    nx, ny, nz = (
                        max(VifScale.S16_SIGNED_MIN, min(VifScale.S16_MAX, int(v)))
                        for v in raw
                    )
                else:
                    fx, fy, fz = c[2] or (0.0, 0.0, 0.0)
                    nx = round(max(-1.0, min(1.0, fx)) * VifScale.S16_MAX)
                    ny = round(max(-1.0, min(1.0, fy)) * VifScale.S16_MAX)
                    nz = round(max(-1.0, min(1.0, fz)) * VifScale.S16_MAX)
                payload += struct.pack(
                    "<4h",
                    nx,
                    ny,
                    nz,
                    max(VifScale.S16_SIGNED_MIN, min(VifScale.S16_MAX, int(nw))),
                )
            _packet(stream, slots[2], n, CMD_NORMAL, bytes(payload))
    has_color = any(c[3] is not None for c in corners)
    if has_color:
        payload = bytearray()
        for c in corners:
            for v in c[3] or (1.0, 1.0, 1.0, 1.0):
                payload.append(
                    max(0, min(VifScale.BYTE_MAX, round(v * VifScale.BYTE_MAX)))
                )
        _packet(stream, slots[3], n, CMD_COLOR, bytes(payload))
    if not has_color and slot5 in ("kb3", "rbc1"):
        if slot5 == "kb3" and not has_normals:
            flags = (
                bytes(
                    [VifStripByte.FF, VifStripByte.FF]
                    + [VifStripByte.FE] * max(0, n - 2)
                )
                if n >= 2
                else bytes([VifStripByte.FF] * n)
            )
        else:
            flags = bytes([VifStripByte.FF] * n)
        total = ((n * 3 + 3) & ~3) - 2 * n
        payload = flags + b"\x00" * max(0, total - len(flags))
        _packet(stream, slots[3], n, CMD_FLAG, payload)
    if slot5 != "rbc1" or has_color:
        _packet(stream, VifImmediate.NONE, VifPacketCount.ZERO, CMD_END)
    if terminator:
        _packet(stream, VifCycle.TXR3_KB1, VifPacketCount.ZERO, CMD_1)
    while len(stream) % XviSize.CHUNK_HEADER:
        stream.append(0)
    # Chunk header is a 128-bit DMA CNT tag: QWC, ADDR(0), and the two
    # tag-data words sent to VIF before the QWC data. word2 is the
    # face-direction flag (1 when the strip uses reversed winding), word3
    # is the vertex count.
    header = struct.pack(
        "<IIII",
        (XviSize.CHUNK_HEADER << ChunkHeader.SIZE_SHIFT)
        | (len(stream) // XviSize.CHUNK_HEADER),
        0,
        1 if winding < 0 else 0,
        n,
    )
    return header + bytes(stream)


def encode_chunk(
    corners,
    winding=1.0,
    slots=(VifSlot.KB2_POSITION, VifSlot.KB2_UV, VifSlot.KB2_NORMAL, VifSlot.KB2_COLOR),
):
    """KB2 chunk (float UVs 0x64, s16 normals 0x6D, 0x0202 first STCYCL,
    2-vector 0x6C bbox)."""
    return _encode_chunk(corners, winding, slots=slots)


def encode_chunk_txr3(corners, winding=1.0, x_const=VifImmediate.TXR3_X_BASE):
    """TXR3 (SB01) chunk: first STCYCL 0x0404, 4-vector 0x6C bbox carrying
    the per-SFC X constant and winding marker, slots (0x8004, 0x8005,
    0x8006, 0xC007) per retail TXR3 chunks."""
    return _encode_chunk(
        corners,
        winding,
        slots=(
            VifSlot.TXR3_POSITION,
            VifSlot.TXR3_UV,
            VifSlot.TXR3_NORMAL,
            VifSlot.TXR3_COLOR,
        ),
        first_cycle=VifCycle.TXR3_KB1,
        bbox_x=x_const,
    )


def encode_chunk_kb1(corners, winding=1.0, x_const=VifImmediate.TXR3_X_BASE):
    """KB1 (TXRD1) chunk: same 4-vector 0x6C bbox, 0x0404 STCYCL and
    (0x8004/5/6, 0xC007) slots as TXR3."""
    return _encode_chunk(
        corners,
        winding,
        slots=(
            VifSlot.TXR3_POSITION,
            VifSlot.TXR3_UV,
            VifSlot.TXR3_NORMAL,
            VifSlot.TXR3_COLOR,
        ),
        first_cycle=VifCycle.TXR3_KB1,
        bbox_x=x_const,
    )


def _txr3_x_const(flags):
    """Per-SFC constant stored in TXR3/KB1 0x6C rows 0/3 (word 1)."""
    x = VifImmediate.TXR3_X_BASE
    if flags & SfcFlags.TXR3_X_FLAG_20:
        x |= VifImmediate.TXR3_X_FLAG_20
    if flags & SfcFlags.TXR3_X_FLAG_10:
        x |= VifImmediate.TXR3_X_FLAG_10
    return x


def _bbox4(verts):
    if not verts:
        return (0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0, 1.0)
    mn = tuple(min(v[k] for v in verts) for k in range(3)) + (1.0,)
    mx = tuple(max(v[k] for v in verts) for k in range(3)) + (1.0,)
    return mn, mx


def _sfc_header(
    flags,
    tex_word,
    rgba,
    rgba2,
    vert_count,
    chunk_count,
    strip_qwords,
    bbox_min,
    bbox_max,
    textured,
    template=None,
    template_full=None,
):
    if template_full is not None and len(template_full) >= HeaderWord.SFC_WORD_COUNT:
        # Full source header snapshot: keep fields the exporter does not
        # compute itself (the renderer reads several directly).
        words = [
            int(w) & VifMask.U32 for w in template_full[: HeaderWord.SFC_WORD_COUNT]
        ]
    else:
        words = [flags, 0, 0, tex_word]
        words += list(rgba) + list(rgba2)
        words += [
            1.0,
            1.0,
            1.0,
            SfcTemplateWord.SPAN,
            SfcTemplateWord.WORD16,
            0,
            SfcTemplateWord.WORD18,
            0,
        ]
        if textured:
            words += [
                SfcTemplateWord.TEXTURED_PRIM,
                SfcTemplateWord.TEXTURED_ALPHA,
                SfcTemplateWord.TEXTURED_CLAMP,
            ]
        else:
            words += [0, 0, SfcTemplateWord.UNTEXTURED_CLAMP]
        words += [0, 0, 0, 0, 0]
        words += [vert_count, chunk_count, strip_qwords - 1, 0]
        words += list(bbox_min) + list(bbox_max)
        if template is not None:
            # Legacy 9-word template (only source words 0,1,15,16,18,20,
            # 21,22,26): old .blend files without xmdl_sfc_words.
            (
                words[0],
                words[1],
                words[15],
                words[16],
                words[18],
                words[20],
                words[21],
                words[22],
                words[26],
            ) = template
        elif textured:
            words[26] = 1.0
    # Patch only computed fields; preserve the rest of the header template.
    tex_low = (
        (words[HeaderWord.SFC_TEXWORD] & VifMask.BYTE)
        if template_full is not None
        else 0
    )
    words[HeaderWord.SFC_TEXWORD] = tex_low | (tex_word & ~VifMask.BYTE)
    words[HeaderWord.SFC_MATERIAL : HeaderWord.SFC_MATERIAL2] = list(rgba)
    words[HeaderWord.SFC_VERTEX_COUNT] = vert_count
    words[HeaderWord.SFC_CHUNK_COUNT] = chunk_count
    words[HeaderWord.SFC_STRIP_SIZE] = strip_qwords - 1
    words[HeaderWord.SFC_BBOX_MIN : HeaderWord.SFC_WORD_COUNT] = list(bbox_min) + list(
        bbox_max
    )
    return struct.pack(
        "<%dI" % HeaderWord.SFC_WORD_COUNT,
        *[_float_bits(w) if isinstance(w, float) else w & VifMask.U32 for w in words],
    )


def _float_bits(v):
    return struct.unpack("<I", struct.pack("<f", v))[0]


def _clear_y_lsb(y):
    bits = struct.unpack("<I", struct.pack("<f", y))[0] & ~1
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def _sfc_header_kb3(sfc, vert_count, chunk_count, strip_qwords, bbox_min, bbox_max):
    """208-byte KB3 SFC header from the stashed source words (or a
    fabrication based on the common SLUS_213.94 templates), with computed
    fields patched at KB3 offsets (vert/chunk/strip at words 40-42)."""
    template = sfc.get("template_full")
    if template:
        words = list(template) + [0] * (
            HeaderWord.KB3_WORD_COUNT - HeaderWord.TEMPLATE_WORDS
        )
    else:
        words = [0] * HeaderWord.KB3_WORD_COUNT
        words[0] = (
            DefaultSfcFlags.KB3_TEXTURED
            if sfc["textured"]
            else DefaultSfcFlags.KB3_UNTEXTURED
        )
        words[16] = SfcTemplateWord.KB3_WORD16 if sfc["textured"] else 0
        words[HeaderWord.KB3_TEXWORD] = (
            SfcTemplateWord.KB3_WORD17 if sfc["textured"] else 0
        )
        words[18] = SfcTemplateWord.KB3_WORD18
        words[20] = SfcTemplateWord.KB3_WORD20
        words[22] = SfcTemplateWord.KB3_WORD22 if sfc["textured"] else 0
        words[23] = SfcTemplateWord.KB3_WORD23 if sfc["textured"] else 0
        words[24] = SfcTemplateWord.KB3_WORD24
        words[30] = SfcTemplateWord.KB3_WORD30
        words[32] = SfcTemplateWord.KB3_WORD32
        words[36] = SfcTemplateWord.KB3_WORD36
    words[HeaderWord.SFC_MATERIAL : HeaderWord.SFC_MATERIAL2] = list(sfc["material"])
    if not template:
        words[HeaderWord.SFC_MATERIAL2 : 12] = [1.0, 1.0, 1.0, 1.0]
    if template:
        # Imported SFC: the material's tex group wins over the template's
        # group byte, so reassigning a texture in Blender takes effect
        # (the low byte of word 17 is template data and stays).
        words[HeaderWord.KB3_TEXWORD] = (
            ((sfc["texIndex"] & VifMask.SHORT) << TexWordShift.INDEX)
            | ((sfc["texGroup"] & VifMask.BYTE) << TexWordShift.GROUP)
            | (words[HeaderWord.KB3_TEXWORD] & VifMask.BYTE)
        )
    else:
        words[HeaderWord.KB3_TEXWORD] = (sfc["texIndex"] << TexWordShift.INDEX) | (
            words[HeaderWord.KB3_TEXWORD] & VifMask.SHORT
        )
    words[HeaderWord.KB3_VERTEX_COUNT] = vert_count
    words[HeaderWord.KB3_CHUNK_COUNT] = chunk_count
    words[HeaderWord.KB3_STRIP_SIZE] = strip_qwords - 1
    words[43] = 0
    words[HeaderWord.KB3_BBOX_MIN : HeaderWord.KB3_BBOX_MAX] = list(bbox_min)
    words[HeaderWord.KB3_BBOX_MAX : HeaderWord.KB3_WORD_COUNT] = list(bbox_max)
    return struct.pack(
        "<%dI" % HeaderWord.KB3_WORD_COUNT,
        *[_float_bits(w) if isinstance(w, float) else w & VifMask.U32 for w in words],
    )


def _kb3_flags(sfc):
    tf = sfc.get("template_full")
    if tf:
        return int(tf[0]) & VifMask.U32
    tm = sfc.get("template")
    if tm is not None:
        return int(tm[0]) & VifMask.U32
    return (
        DefaultSfcFlags.KB3_TEXTURED
        if sfc["textured"]
        else DefaultSfcFlags.KB3_UNTEXTURED
    )


def _kb3_strip_emitted(n, flipped):
    """Oriented triangles of a strip of local positions 0..n-1."""
    out = []
    for i in range(2, n):
        if i % 2 == 0:
            a, b, c = i - 2, i - 1, i
        else:
            a, b, c = i - 1, i - 2, i
        if flipped:
            a, b, c = c, b, a
        out.append((a, b, c))
    return out


def _kb3_build_unflipped(tris):
    """Rebuild a strip sequence whose unflipped emitted triangles match the
    oriented triangle chain tris (list of ordered triples)."""
    ntri = len(tris)
    if ntri < 1:
        return None

    def canon(t):
        return min(tuple(t[i:] + t[:i]) for i in range(3))

    want = {canon(t) for t in tris}
    edge = {}
    for ti, (a, b, c) in enumerate(tris):
        edge[(a, b)] = (ti, c)
        edge[(b, c)] = (ti, a)
        edge[(c, a)] = (ti, b)
    starts = [0, ntri - 1] + list(range(ntri))
    seen_starts = set()
    for start_ti in starts:
        if start_ti in seen_starts:
            continue
        seen_starts.add(start_ti)
        t = tris[start_ti]
        for rot in range(3):
            seq = [t[rot], t[(rot + 1) % 3], t[(rot + 2) % 3]]
            used = {start_ti}
            ok = True
            while len(used) < ntri:
                L = len(seq)
                need = (seq[-2], seq[-1]) if L % 2 == 0 else (seq[-1], seq[-2])
                hit = edge.get(need)
                if hit is None or hit[0] in used:
                    ok = False
                    break
                used.add(hit[0])
                seq.append(hit[1])
            if ok and len(seq) == ntri + 2:
                em = [
                    (seq[a], seq[b], seq[c])
                    for a, b, c in _kb3_strip_emitted(len(seq), False)
                ]
                if {canon(x) for x in em} == want:
                    return seq
    return None


def _kb3_convert_strip(strip, flipped, want_flip):
    """Return a corner sequence whose base emitted triangles match the
    source strip when the chunk/offset applies effective winding want_flip."""
    if bool(flipped) == bool(want_flip) or len(strip) < 3:
        return strip
    target = _kb3_strip_emitted(len(strip), bool(flipped))
    base = [tuple(reversed(t)) for t in target] if want_flip else target
    seq = _kb3_build_unflipped(base)
    if seq is None:
        return strip
    return [strip[i] for i in seq]


def _kb3_convertible_pieces(strip, flipped, want_flip):
    """Split a strip into pieces that _kb3_convert_strip can always reverse.

    Reversing every triangle of an even-length strip with >= 6 vertices
    (even triangle count) has no realizing strip sequence, so the plain
    conversion fails and would emit reversed winding. A 3-vertex head
    plus the odd-length remainder (flipped flag toggled for the parity
    shift) converts at any offset. Geometry is unchanged: the pieces
    share the head's last edge vertices and emit the same triangles."""
    if len(strip) >= 6 and len(strip) % 2 == 0 and bool(flipped) != bool(want_flip):
        return [(strip[:3], flipped), (strip[1:], not flipped)]
    return [(strip, flipped)]


def _kb3_y_bit(y, set_bit):
    bits = struct.unpack("<I", struct.pack("<f", y))[0]
    bits = (bits | 1) if set_bit else (bits & ~1)
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def _kb3_clamp16(v):
    return max(VifScale.S16_SIGNED_MIN, min(VifScale.S16_MAX, int(v)))


def _encode_kb3_chunk(
    entries, chunk_index, has_uv, has_normals, has_colors, uv_6d, last_chunk
):
    """entries: [(corner, is_strip_start_marker), ...] for one packed chunk
    (<=50 vertices). Emits a KB3 VIF stream with ULP markers in Y (or in
    0x62/colour flags for unlit/coloured materials)."""
    n = len(entries)
    positions = [c[0] for c, _ in entries]
    mn = [min(p[k] for p in positions) for k in range(3)]
    mx = [max(p[k] for p in positions) for k in range(3)]
    y_mode = has_normals
    stream = bytearray()
    _packet(stream, VifCycle.KB2, VifPacketCount.ZERO, CMD_1)
    _packet(
        stream,
        VifImmediate.COUNT_MARKER,
        VifPacketCount.BBOX_KB2,
        CMD_BBOX,
        struct.pack(
            "<4f3fI",
            mn[0],
            mn[1],
            mn[2],
            1.0,
            mx[0],
            mx[1],
            mx[2],
            VifImmediate.COUNT_MARKER | n,
        ),
    )
    _packet(stream, VifCycle.ATTRIBUTES, VifPacketCount.ZERO, CMD_1)

    pos_payload = bytearray()
    for c, marker in entries:
        x, y, z = c[0]
        pos_payload += struct.pack(
            "<3f", x, _kb3_y_bit(y, marker if y_mode else False), z
        )
    _packet(stream, VifSlot.KB2_POSITION, n, CMD_POSITION, bytes(pos_payload))

    if has_uv:
        if uv_6d:
            payload = bytearray()
            for c, _ in entries:
                u, v = c[1] if c[1] is not None else (0.0, 0.0)
                uv2 = c[6] if len(c) > 6 else None
                if uv2 is not None:
                    u2, v2 = uv2
                else:
                    u2, v2 = u, v
                payload += struct.pack(
                    "<4h",
                    _kb3_clamp16(round(u * VifScale.S16_MAX / 8.0)),
                    _kb3_clamp16(round(v * VifScale.S16_MAX / 8.0)),
                    _kb3_clamp16(round(u2 * VifScale.S16_MAX)),
                    _kb3_clamp16(round(v2 * VifScale.S16_MAX)),
                )
            _packet(stream, VifSlot.KB2_UV, n, CMD_TEXCOORD_S16X4, bytes(payload))
        else:
            payload = bytearray()
            for c, _ in entries:
                u, v = c[1] if c[1] is not None else (0.0, 0.0)
                payload += struct.pack(
                    "<2h",
                    _kb3_clamp16(round(u * VifScale.S16_UV)),
                    _kb3_clamp16(round(v * VifScale.S16_UV)),
                )
            _packet(stream, VifSlot.KB2_UV, n, CMD_TEXCOORD_S16, bytes(payload))

    if has_normals:
        payload = bytearray()
        for c, _ in entries:
            raw = c[5] if len(c) > 5 else None
            if raw is not None and all(
                VifScale.S8_MIN <= int(v) <= VifScale.S8_MAX for v in raw
            ):
                payload += bytes(int(v) & VifMask.BYTE for v in raw)
            else:
                for v in c[2] or (0.0, 0.0, 0.0):
                    payload.append(
                        max(
                            -VifScale.S8_NORMAL,
                            min(VifScale.S8_NORMAL, round(v * VifScale.S8_NORMAL)),
                        )
                        & VifMask.BYTE
                    )
        payload += b"\x00" * ((XviSize.U32 - len(payload) % XviSize.U32) % XviSize.U32)
        _packet(stream, VifSlot.KB2_NORMAL, n, CMD_NORMAL_S8, bytes(payload))

    if has_colors:
        payload = bytearray()
        for c, marker in entries:
            col = c[3] or (1.0, 1.0, 1.0, 1.0)
            if has_normals:
                # Lit chunks encode strip breaks in the position Y LSB and
                # carry real per-vertex colours (e.g. wheel/trim shading).
                r, g, b, a = (
                    max(0, min(VifScale.BYTE_MAX, round(v * VifScale.BYTE_MAX)))
                    for v in col[:4]
                )
            else:
                # Unlit/shadow chunks have no normals: RGB 1/0 marks strip
                # joins (parser face-generation method 3), alpha is real.
                r = g = b = (
                    VifStripByte.COLOR_MARKER if marker else VifStripByte.COLOR_NORMAL
                )
                a = max(0, min(VifScale.BYTE_MAX, round(col[3] * VifScale.BYTE_MAX)))
            payload += bytes((r, g, b, a))
        _packet(stream, VifSlot.KB2_COLOR, n, CMD_COLOR, bytes(payload))
    elif has_normals:
        if chunk_index < 2:
            payload = bytes([VifStripByte.FF] * n)
            payload += b"\x00" * (
                (XviSize.U32 - len(payload) % XviSize.U32) % XviSize.U32
            )
            _packet(stream, VifSlot.KB2_COLOR, n, CMD_FLAG, payload)
    else:
        payload = bytearray(
            VifStripByte.FF if marker else VifStripByte.FE for _, marker in entries
        )
        payload += b"\x00" * ((XviSize.U32 - len(payload) % XviSize.U32) % XviSize.U32)
        _packet(stream, VifSlot.KB2_COLOR, n, CMD_FLAG, bytes(payload))

    _packet(stream, VifImmediate.NONE, VifPacketCount.ZERO, CMD_END)
    if last_chunk:
        _packet(stream, VifCycle.TXR3_KB1, VifPacketCount.ZERO, CMD_1)
    while len(stream) % XviSize.CHUNK_HEADER:
        stream.append(0)
    header = struct.pack(
        "<IIII",
        (XviSize.CHUNK_HEADER << ChunkHeader.SIZE_SHIFT)
        | (len(stream) // XviSize.CHUNK_HEADER),
        0,
        0,
        n,
    )
    return header + bytes(stream)


def _encode_rbc1_chunk(entries, winding, has_uv, has_normals, has_colors, last_chunk):
    """One RBC1 VIF chunk holding one or more packed strips.

    entries: [(corner, is_strip_start_marker), ...], at most 50 vertices.
    The first two vertices of every strip carry the ADC bit in the Y float
    LSB (the only strip-break mechanism RBC1 uses). Uncoloured chunks end
    with a 0x62 all-FF packet; coloured chunks carry their real RGBA bytes
    with no 0x62. Only the last chunk of an SFC gets the trailing 0x0404
    STCYCL marker."""
    n = len(entries)
    positions = [c[0] for c, _ in entries]
    mn = [min(p[k] for p in positions) for k in range(3)]
    mx = [max(p[k] for p in positions) for k in range(3)]
    stream = bytearray()
    _packet(stream, VifCycle.KB2, VifPacketCount.ZERO, CMD_1)
    _packet(
        stream,
        VifImmediate.COUNT_MARKER,
        VifPacketCount.BBOX_KB2,
        CMD_BBOX,
        struct.pack(
            "<4f3fI",
            mn[0],
            mn[1],
            mn[2],
            winding,
            mx[0],
            mx[1],
            mx[2],
            VifImmediate.COUNT_MARKER | n,
        ),
    )
    _packet(stream, VifCycle.ATTRIBUTES, VifPacketCount.ZERO, CMD_1)
    pos_payload = bytearray()
    for c, marker in entries:
        x, y, z = c[0]
        bits = struct.unpack("<I", struct.pack("<f", y))[0]
        bits = (bits | 1) if marker else (bits & ~1)
        y = struct.unpack("<f", struct.pack("<I", bits))[0]
        pos_payload += struct.pack("<3f", x, y, z)
    _packet(stream, VifSlot.KB2_POSITION, n, CMD_POSITION, bytes(pos_payload))
    if has_uv:
        payload = bytearray()
        for c, _ in entries:
            u, v = c[1] if c[1] is not None else (0.0, 0.0)
            payload += struct.pack(
                "<2h",
                max(
                    VifScale.S16_MIN, min(VifScale.S16_MAX, round(u * VifScale.S16_UV))
                ),
                max(
                    VifScale.S16_MIN, min(VifScale.S16_MAX, round(v * VifScale.S16_UV))
                ),
            )
        _packet(stream, VifSlot.KB2_UV, n, CMD_TEXCOORD_S16, bytes(payload))
    if has_normals:
        payload = bytearray()
        for c, _ in entries:
            raw = c[5] if len(c) > 5 else None
            if raw is not None and all(
                VifScale.S8_MIN <= int(v) <= VifScale.S8_MAX for v in raw
            ):
                payload += bytes(int(v) & VifMask.BYTE for v in raw)
            else:
                for v in c[2] or (0.0, 0.0, 0.0):
                    payload.append(
                        max(
                            -VifScale.S8_NORMAL,
                            min(VifScale.S8_NORMAL, round(v * VifScale.S8_NORMAL)),
                        )
                        & VifMask.BYTE
                    )
        payload += b"\x00" * ((XviSize.U32 - len(payload) % XviSize.U32) % XviSize.U32)
        _packet(stream, VifSlot.KB2_NORMAL, n, CMD_NORMAL_S8, bytes(payload))
    if has_colors:
        payload = bytearray()
        for c, _ in entries:
            col = c[3] or (1.0, 1.0, 1.0, 1.0)
            payload += bytes(
                max(0, min(VifScale.BYTE_MAX, round(v * VifScale.BYTE_MAX)))
                for v in col[:4]
            )
        _packet(stream, VifSlot.KB2_COLOR, n, CMD_COLOR, bytes(payload))
    else:
        payload = bytes([VifStripByte.FF] * n)
        payload += b"\x00" * ((XviSize.U32 - len(payload) % XviSize.U32) % XviSize.U32)
        _packet(stream, VifSlot.KB2_COLOR, n, CMD_FLAG, payload)
    _packet(stream, VifImmediate.NONE, VifPacketCount.ZERO, CMD_END)
    if last_chunk:
        _packet(stream, VifCycle.TXR3_KB1, VifPacketCount.ZERO, CMD_1)
    while len(stream) % XviSize.CHUNK_HEADER:
        stream.append(0)
    header = struct.pack(
        "<IIII",
        (XviSize.CHUNK_HEADER << ChunkHeader.SIZE_SHIFT)
        | (len(stream) // XviSize.CHUNK_HEADER),
        0,
        1 if winding < 0 else 0,
        n,
    )
    return header + bytes(stream)


def _rbc1_chunk_groups(strips, chunk_strips, chunk_faces):
    """Use the stashed source chunk boundaries when the strips still match;
    otherwise greedily pack strips into <=50-vertex chunks."""
    if chunk_strips:
        try:
            wanted = [[int(v) for v in ch] for ch in chunk_strips]
            lens = [len(st) for st, _ in strips]
            flat = [v for ch in wanted for v in ch]
            if flat == lens and all(wanted):
                groups = []
                idx = 0
                for ci, ch in enumerate(wanted):
                    face = (
                        int(chunk_faces[ci]) & 1
                        if chunk_faces and ci < len(chunk_faces)
                        else 0
                    )
                    groups.append((strips[idx : idx + len(ch)], face))
                    idx += len(ch)
                if idx == len(strips):
                    return groups
        except (TypeError, ValueError):
            pass
    groups = []
    cur = []
    total = 0
    for st in strips:
        if cur and total + len(st[0]) > MAX_STRIP_VERTS:
            groups.append((cur, 0))
            cur = []
            total = 0
        cur.append(st)
        total += len(st[0])
    if cur:
        groups.append((cur, 0))
    return groups


def _encode_rbc1_sfc(sfc):
    strips = sfc.get("strips") or []
    has_uv = any(c[1] is not None for st, _ in strips for c in st)
    has_normals = any(c[2] is not None for st, _ in strips for c in st)
    has_colors = any(c[3] is not None for st, _ in strips for c in st)
    groups = _rbc1_chunk_groups(strips, sfc.get("chunk_strips"), sfc.get("chunk_faces"))
    # Strip winding is face_winding XOR offset parity; convert sequences
    # to match (split first, see _kb3_convertible_pieces). A split may
    # overflow the chunk; the continuation keeps the group's face flag.
    chunk_list = []
    for group, face in groups:
        entries = []
        for st, fl in group:
            if not st:
                continue
            queue = [(st, fl)]
            while queue:
                pst, pfl = queue.pop(0)
                if entries and len(entries) + len(pst) > MAX_STRIP_VERTS:
                    chunk_list.append((entries, face))
                    entries = []
                want_flip = bool(face) ^ bool(len(entries) & 1)
                pieces = _kb3_convertible_pieces(pst, pfl, want_flip)
                if len(pieces) > 1:
                    queue = pieces + queue
                    continue
                st2 = _kb3_convert_strip(pst, pfl, want_flip)
                for vi, c in enumerate(st2):
                    entries.append((c, vi < 2))
        if entries:
            chunk_list.append((entries, face))
    chunks = []
    vert_count = 0
    all_pos = []
    for gi, (entries, face) in enumerate(chunk_list):
        vert_count += len(entries)
        all_pos += [c[0] for c, _ in entries]
        chunks.append(
            _encode_rbc1_chunk(
                entries,
                -1.0 if face else 1.0,
                has_uv,
                has_normals,
                has_colors,
                gi == len(chunk_list) - 1,
            )
        )
    strip_data = (
        b"".join(chunks)
        + struct.pack("<I", DmaTag.RET)
        + b"\x00" * DmaBlock.RET_PAD_BYTES
    )
    bbox_min, bbox_max = _bbox4(all_pos)
    tf = sfc.get("template_full")
    if tf and len(tf) >= 1:
        flags = int(tf[0]) & VifMask.U32
    elif sfc.get("template") is not None:
        flags = int(sfc["template"][0]) & VifMask.U32
    else:
        flags = (
            DefaultSfcFlags.RBC1_TEXTURED
            if sfc["textured"]
            else DefaultSfcFlags.RBC1_UNTEXTURED
        )
    tex_word = ((sfc["texIndex"] & VifMask.SHORT) << TexWordShift.INDEX) | (
        (sfc["texGroup"] & VifMask.BYTE) << TexWordShift.GROUP
    )
    header = _sfc_header(
        flags,
        tex_word,
        sfc["material"],
        (0.0, 0.0, 0.0, 1.0),
        vert_count,
        len(chunks),
        len(strip_data) // XviSize.CHUNK_HEADER,
        bbox_min,
        bbox_max,
        sfc["textured"],
        sfc.get("template"),
        sfc.get("template_full"),
    )
    return header + strip_data


def _encode_kb3_sfc(sfc):
    strips = sfc.get("strips") or []
    flags = _kb3_flags(sfc)
    has_uv = any(c[1] is not None for st, _ in strips for c in st)
    has_normals = any(c[2] is not None for st, _ in strips for c in st)
    has_colors = any(c[3] is not None for st, _ in strips for c in st)
    uv_6d = bool(flags & SfcFlags.KB3_UV_6D) and has_uv
    # Pack strips piece by piece into <=50-vertex chunks. Winding follows
    # global vertex-index parity (each chunk starts at parity 0);
    # even-length strips needing reversal are split first.
    chunk_entries = []
    entries = []
    for st, fl in strips:
        if not st:
            continue
        queue = [(st, fl)]
        while queue:
            pst, pfl = queue.pop(0)
            if entries and len(entries) + len(pst) > MAX_STRIP_VERTS:
                chunk_entries.append(entries)
                entries = []
            # Recompute the split after any flush: the flush resets the
            # offset parity the split decision depends on.
            pieces = _kb3_convertible_pieces(pst, pfl, len(entries) & 1)
            if len(pieces) > 1:
                queue = pieces + queue
                continue
            st2 = _kb3_convert_strip(pst, pfl, len(entries) & 1)
            for vi, c in enumerate(st2):
                entries.append((c, vi < 2))
    if entries:
        chunk_entries.append(entries)
    chunks = []
    vert_count = 0
    all_pos = []
    for ci, entries in enumerate(chunk_entries):
        vert_count += len(entries)
        all_pos += [c[0] for c, _ in entries]
        chunks.append(
            _encode_kb3_chunk(
                entries,
                ci,
                has_uv,
                has_normals,
                has_colors,
                uv_6d,
                ci == len(chunk_entries) - 1,
            )
        )
    strip_data = (
        b"".join(chunks)
        + struct.pack("<I", DmaTag.RET)
        + b"\x00" * DmaBlock.RET_PAD_BYTES
    )
    bbox_min, bbox_max = _bbox4(all_pos)
    header = _sfc_header_kb3(
        sfc,
        vert_count,
        len(chunks),
        len(strip_data) // XviSize.CHUNK_HEADER,
        bbox_min,
        bbox_max,
    )
    return header + strip_data


def encode_sfc(sfc, layout="kb2"):
    """sfc: {material, texGroup, texIndex, textured, strips}
    strips are lists of corners (see encode_chunk)."""
    if layout == "kb3":
        return _encode_kb3_sfc(sfc)
    if layout == "rbc1":
        return _encode_rbc1_sfc(sfc)
    chunks = []
    vert_count = 0
    all_pos = []
    txr3_flags = None
    kb1_flags = None
    if layout in ("txr3", "kb1"):
        tf = sfc.get("template_full")
        if tf and len(tf) >= 1:
            layout_flags = int(tf[0]) & VifMask.U32
        elif sfc.get("template") is not None:
            layout_flags = int(sfc["template"][0]) & VifMask.U32
        else:
            layout_flags = (
                (
                    DefaultSfcFlags.TXR3_TEXTURED
                    if sfc["textured"]
                    else DefaultSfcFlags.TXR3_UNTEXTURED
                )
                if layout == "txr3"
                else (
                    DefaultSfcFlags.KB1_TEXTURED
                    if sfc["textured"]
                    else DefaultSfcFlags.KB1_UNTEXTURED
                )
            )
        if layout == "txr3":
            txr3_flags = layout_flags
        else:
            kb1_flags = layout_flags
    for strip, flipped in sfc["strips"]:
        vert_count += len(strip)
        all_pos += [c[0] for c in strip]
        if layout == "txr3":
            chunks.append(
                encode_chunk_txr3(
                    strip, -1.0 if flipped else 1.0, _txr3_x_const(txr3_flags)
                )
            )
        elif layout == "kb1":
            chunks.append(
                encode_chunk_kb1(
                    strip, -1.0 if flipped else 1.0, _txr3_x_const(kb1_flags)
                )
            )
        else:
            chunks.append(encode_chunk(strip, -1.0 if flipped else 1.0))
    # Strip data is a chain of DMA CNT tags; it must end with a 16-byte
    # DMA RET tag (0x60000000) returning to the draw chain that called it
    # with a CALL tag. A zero qword (REFE) ends the whole DMA transfer.
    strip_data = (
        b"".join(chunks)
        + struct.pack("<I", DmaTag.RET)
        + b"\x00" * DmaBlock.RET_PAD_BYTES
    )
    bbox_min, bbox_max = _bbox4(all_pos)
    if layout == "kb1":
        flags = kb1_flags
    else:
        flags = (
            DefaultSfcFlags.KB2_TEXTURED
            if sfc["textured"]
            else DefaultSfcFlags.KB2_UNTEXTURED
        )
    tex_word = ((sfc["texIndex"] & VifMask.SHORT) << TexWordShift.INDEX) | (
        (sfc["texGroup"] & VifMask.BYTE) << TexWordShift.GROUP
    )
    header = _sfc_header(
        flags,
        tex_word,
        sfc["material"],
        (0.0, 0.0, 0.0, 1.0),
        vert_count,
        len(chunks),
        len(strip_data) // XviSize.CHUNK_HEADER,
        bbox_min,
        bbox_max,
        sfc["textured"],
        sfc.get("template"),
        sfc.get("template_full"),
    )
    return header + strip_data


def encode_obj(obj, layout="kb2"):
    """obj: {parent (index or -1), translation, rotation, scale, sfcs}"""
    has_parent = obj["parent"] >= 0
    geo = len(obj["sfcs"]) > 0
    # Bit 0x10 = has geometry (the test preConvertion uses); bits 0x20/0x40
    # are derived from the SFC flags by the game at load, but preserve the
    # source values when present (retail TXR3 files carry them).
    flags = (
        (ObjFlags.HAS_GEOMETRY if geo else 0)
        | (ObjFlags.HAS_PARENT if has_parent else 0)
        | (int(obj.get("flags_extra", 0)) & ObjFlags.EXTRA_MASK)
    )
    word3 = (ObjWord3.GEOMETRY_KIND if geo else 0) | (
        ObjWord3.HAS_PARENT if has_parent else 0
    )
    # word1 is the OBJ user id: the game looks up car parts by it
    # (WBR2_DatWork::getUserOBJ); part ids like 1, 0x39, 0x90 must survive.
    words = [
        flags,
        int(obj.get("id", 0)) & VifMask.U32,
        0,
        word3,
        obj["parent"] if has_parent else 0,
        0,
        0,
        0,
    ]
    words += list(obj["translation"]) + [1.0]
    words += list(obj["rotation"]) + [1.0]
    words += list(obj["scale"]) + [_float_bits(1.0)]
    out = bytearray(
        struct.pack(
            "<20I", *[w if isinstance(w, int) else _float_bits(w) for w in words]
        )
    )
    if geo:
        all_pos = [
            c[0] for sfc in obj["sfcs"] for strip, _ in sfc["strips"] for c in strip
        ]
        mn, mx = _bbox4(all_pos)
        out += struct.pack("<4I", 0, 0, 0, len(obj["sfcs"]))
        out += struct.pack("<4f", *mn) + struct.pack("<4f", *mx)
        for sfc in obj["sfcs"]:
            out += encode_sfc(sfc, layout)
    return bytes(out)


def build_xvi(objs, layout="kb2", meta=None):
    """objs: list of dicts for encode_obj. Returns complete .xvi bytes.
    layout: "kb2" (0IVX00.1/LDMX00.2/MRON00.2, 160B SFC headers),
    "kb1" (KB2 headers, TXR3-style 4-vector bbox chunks), "rbc1" (same
    versions/headers as KB2, post-KB2 packets; Racing Battle C1 GP),
    "txr3" (KB2 headers, TXR3 slot/bbox chunks), or "kb3" (all-00.1,
    208B SFC headers, SLUS_213.94 cars)."""
    count = len(objs)
    # Identity index table, 16-byte aligned (retail files pad with the
    # count value itself, e.g. 23 OBJs -> 24 words ending in 23).
    n_unk_words = (
        (count + (XviSize.U32 - 1)) // XviSize.U32
    ) * XviSize.U32 or XviSize.U32
    unk_words = (list(range(count + 1)) + [count] * n_unk_words)[:n_unk_words]
    unk = b"".join(struct.pack("<I", w) for w in unk_words)
    act_template = (meta or {}).get("act_words")
    if layout == "kb3":
        header = b"0IVX00.1" + b"\x00" * 8 + b"LDMX00.1MRON00.1"
        header += struct.pack("<IIII", 1, count, 0, len(unk))
        # KB3 index table is all zero until the loader fills runtime OBJ
        # pointers; ACT word0 is 3 (or 1 on some part dats, preserved in
        # meta), word6=1, word11=0 unlike KB2 cars.
        unk = b"\x00" * len(unk)
        act_flags = int((meta or {}).get("act_flags", ActDefault.FLAGS))
        act_words = [act_flags, 0, 0, 0, count, 0, ActDefault.KB3_WORD6, 0, 0, 0, 0, 0]
    elif layout in ("txr3", "rbc1"):
        header = b"0IVX00.1" + b"\x00" * 8 + b"LDMX00.2MRON00.2"
        header += struct.pack("<IIII", 1, count, 0, len(unk))
        # TXR3/RBC1 ACT: word10=1, word11=meshCount (KB2 stores 0/table bytes).
        act_words = [
            ActDefault.FLAGS,
            0,
            0,
            0,
            count,
            0,
            ActDefault.WORD6,
            0,
            0,
            0,
            ActDefault.TXR3_WORD10,
            count,
        ]
    else:
        header = b"0IVX00.1" + b"\x00" * 8 + b"LDMX00.2MRON00.2"
        header += struct.pack("<IIII", 1, count, 0, len(unk))
        # ACT flags/word6 = 3/2 as observed in 00001000/1/2.dat (other files
        # differ: 00000999.dat has 1/2, 00000254.dat 2/1; semantics unknown,
        # and the game overwrites words 5 and 9 with runtime pointers anyway).
        act_words = [
            ActDefault.FLAGS,
            0,
            0,
            0,
            count,
            0,
            ActDefault.WORD6,
            0,
            0,
            0,
            0,
            len(unk),
        ]
    if act_template and len(act_template) == ActWord.COUNT:
        # Source ACT record (KB1 stores 0xCCCCCCCC fillers in words 10/11,
        # KB2 stores the index-table byte size, TXR3 1/objCount).
        act_words = [int(w) & VifMask.U32 for w in act_template]
        act_words[ActWord.OBJ_COUNT] = count
        if layout in ("txr3", "rbc1"):
            act_words[ActWord.WORD11] = count
        elif layout not in ("kb1", "kb3"):
            act_words[ActWord.WORD11] = len(unk)
    act = struct.pack("<%dI" % ActWord.COUNT, *act_words)
    body = b"".join(encode_obj(o, layout) for o in objs)
    return header + unk + act + body + b"\x00" * XviSize.DMA_RET_BLOCK


# ---------------------------------------------------------------------------
# Blender glue


def _game_local_matrix(obj, conv):

    if obj.type == "MESH":
        return conv.inverted() @ obj.matrix_local
    return conv.inverted() @ obj.matrix_local @ conv


def _corner_normals(mesh):
    """Per-loop normals. `loop_normals` was replaced by the `corner_normals`
    collection in Blender 4.1 and removed afterwards."""
    return [
        tuple(n.vector) if hasattr(n, "vector") else tuple(n)
        for n in mesh.corner_normals
    ]


def _material_tex_prop(material, name, default=0):
    """Registered RNA property when the addon is enabled, else the legacy
    custom property written by older versions."""
    value = getattr(material, name, None)
    return int(value) if value is not None else int(material.get(name, default))


def _sanitize_tex_slot(group, index):
    """Clamp a texture group/index to the file-format ranges (group is a
    u8, index a u16), matching the masking encode_sfc applies to the SFC
    texture word. Without this, a fat-fingered property value would make
    build_tim2_subfiles loop over millions of dummy pictures."""
    return group & VifMask.BYTE, index & VifMask.SHORT


def _is_identity_matrix(m):
    ident = (
        (1.0, 0.0, 0.0, 0.0),
        (0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, 1.0, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    )
    for i in range(4):
        for j in range(4):
            if abs(float(m[i][j]) - ident[i][j]) > 1e-5:
                return False
    return True


def _mesh_sfcs(obj, game_matrix, pos_matrix=None, layout="kb2"):
    """SFC dicts for one mesh object.

    pos_matrix: when merging this mesh into a parent EMPTY's OBJ, the
    child's game-local matrix; vertex positions are baked by it (the OBJ
    matrix then comes from the empty). Without it, positions stay in mesh
    local space and the OBJ matrix carries the transform, as before.
    """

    mesh = obj.data
    mesh.calc_loop_triangles()
    uv_data = mesh.uv_layers.active.data if mesh.uv_layers.active else None
    uv_data2 = mesh.uv_layers[1].data if len(mesh.uv_layers) > 1 else None
    corner_normals = _corner_normals(mesh)
    rot = game_matrix.to_3x3()
    game_identity = _is_identity_matrix(game_matrix)
    pos_identity = pos_matrix is None or _is_identity_matrix(pos_matrix)

    def xform_normal(n):
        from mathutils import Vector

        v = rot @ Vector(n)
        length = v.length
        return tuple(v / length) if length > 1e-9 else (0.0, 0.0, 0.0)

    color_attr = None
    if hasattr(mesh, "color_attributes") and mesh.color_attributes.active_color:
        color_attr = mesh.color_attributes.active_color
    nw_attr = mesh.attributes.get("xmdl_nw") if hasattr(mesh, "attributes") else None
    nraw_attr = (
        mesh.attributes.get("xmdl_nraw") if hasattr(mesh, "attributes") else None
    )

    # Per-material import metadata: which attribute packets to write
    # (xmdl_packet_mask; -1 = derive from the mesh as-is) and the source
    # SFC header template words.
    mat_mask = {}
    mat_template = {}
    mat_template_full = {}
    mat_uv_scale = {}
    mat_chunk_strips = {}
    mat_chunk_faces = {}
    for mi, material in enumerate(mesh.materials):
        if material:
            mat_mask[mi] = _material_tex_prop(material, "xmdl_packet_mask", -1)
            # Invert GS-buffer UV normalization for Genki-imported images
            # (marked by stashed xmdl_tex0); hand-made scenes keep raw UVs.
            if material.node_tree:
                for node in material.node_tree.nodes:
                    if (
                        node.type == "TEX_IMAGE"
                        and node.image is not None
                        and node.image.get("xmdl_tex0") is not None
                        and node.image.size[0]
                        and node.image.size[1]
                    ):
                        from .tim2 import gs_uv_transform

                        _raw = node.image.get("xmdl_tex0")
                        try:
                            _tex0 = (
                                int(_raw, 16)
                                if isinstance(_raw, str)
                                else int(_raw or 0)
                            )
                        except (TypeError, ValueError):
                            _tex0 = 0
                        _tf = list(
                            gs_uv_transform(
                                _tex0, node.image.size[0], node.image.size[1]
                            )
                        )
                        # Per-SFC CLAMP transforms stamped at import
                        # (TXR3 light parts) override the axes they cover.
                        _sy = material.get("xmdl_uv_sy")
                        _oy = material.get("xmdl_uv_oy")
                        if _sy is not None and _oy is not None:
                            _tf[1] = float(_sy)
                            _tf[3] = float(_oy)
                        _sx = material.get("xmdl_uv_sx")
                        _ox = material.get("xmdl_uv_ox")
                        if _sx is not None and _ox is not None:
                            _tf[0] = float(_sx)
                            _tf[2] = float(_ox)
                        mat_uv_scale[mi] = tuple(_tf)
                        break
            tmpl = getattr(material, "xmdl_sfc_template", None)
            if (
                tmpl is not None
                and len(tmpl) == TemplateStorage.LEGACY_WORDS
                and tmpl[0] >= 0
            ):
                mat_template[mi] = tuple(int(v) for v in tmpl)
            tmpl_a = getattr(material, "xmdl_sfc_words", None)
            tmpl_b = getattr(material, "xmdl_sfc_words_b", None)
            # Signed 32-bit storage: word31/bbox words can have bit31 set, so
            # only the flags word (always non-negative, default -1) is the
            # validity check. Convert back to unsigned bit patterns.
            if (
                tmpl_a is not None
                and tmpl_b is not None
                and len(tmpl_a) == TemplateStorage.FIRST_WORDS
                and len(tmpl_b) == TemplateStorage.SECOND_WORDS
                and tmpl_a[0] >= 0
            ):
                mat_template_full[mi] = tuple(
                    int(v) & VifMask.U32 for v in tmpl_a
                ) + tuple(int(v) & VifMask.U32 for v in tmpl_b)
            chunks_raw = material.get("xmdl_chunk_strips")
            if chunks_raw:
                try:
                    parsed = [
                        [int(v) for v in part.split(",")]
                        for part in str(chunks_raw).split(";")
                        if part
                    ]
                    if parsed and all(parsed):
                        mat_chunk_strips[mi] = parsed
                except (TypeError, ValueError):
                    pass
            faces_raw = material.get("xmdl_chunk_faces")
            if faces_raw is not None:
                try:
                    mat_chunk_faces[mi] = [
                        int(v) for v in str(faces_raw).split(",") if v != ""
                    ]
                except (TypeError, ValueError):
                    pass

    corner_index = {}
    corners = []

    def corner(loop_i, mask, uv_tf=(1.0, 1.0, 0.0, 0.0)):
        loop = mesh.loops[loop_i]
        vi = loop.vertex_index
        n = (
            corner_normals[loop_i]
            if corner_normals
            else tuple(mesh.vertices[vi].normal)
        )
        uv = None
        uv2 = None
        if uv_data and (mask < 0 or mask & 1):
            u, v = uv_data[loop_i].uv
            uv = (u / uv_tf[0] + uv_tf[2], (1.0 - v) / uv_tf[1] + uv_tf[3])
            if uv_data2 is not None:
                u2, v2 = uv_data2[loop_i].uv
                uv2 = (u2, 1.0 - v2)
        color = None
        if color_attr and (mask < 0 or mask & 4):
            entry = color_attr.data[loop_i if color_attr.domain == "CORNER" else vi]
            color = tuple(
                entry.color_srgb if hasattr(entry, "color_srgb") else entry.color
            )
        n_out = xform_normal(n) if (mask < 0 or mask & 2) else None
        n_key = tuple(round(x, 5) for x in n) if n_out is not None else None
        nraw = None
        if n_out is not None and nraw_attr is not None and game_identity:
            rv = nraw_attr.data[vi].vector
            rx, ry, rz = int(round(rv[0])), int(round(rv[1])), int(round(rv[2]))
            if rx or ry or rz:
                ln = math.sqrt(rx * rx + ry * ry + rz * rz)
                if (n[0] * rx + n[1] * ry + n[2] * rz) / ln > 0.999:
                    nraw = (rx, ry, rz)
        nw = 32767
        if nw_attr is not None:
            nw = int(nw_attr.data[vi].value)
            if nw == 0:  # geometry added after import gets the attribute default 0
                nw = 32767
        key = (vi, uv, uv2, n_key, color, nw, nraw)
        idx = corner_index.get(key)
        if idx is None:
            idx = len(corners)
            corner_index[key] = idx
            co = mesh.vertices[vi].co
            pos = tuple(co) if pos_identity else tuple(pos_matrix @ co)
            corners.append((pos, uv, n_out, color, nw, nraw, uv2))
        return idx

    by_material = {}
    for tri in mesh.loop_triangles:
        mask = mat_mask.get(tri.material_index, -1)
        tris = by_material.setdefault(tri.material_index, [])
        scale = mat_uv_scale.get(tri.material_index, (1.0, 1.0, 0.0, 0.0))
        tris.append(
            (
                corner(tri.loops[0], mask, scale),
                corner(tri.loops[1], mask, scale),
                corner(tri.loops[2], mask, scale),
            )
        )

    sfcs = []
    for mat_idx, tris in by_material.items():
        material = mesh.materials[mat_idx] if mat_idx < len(mesh.materials) else None
        rgba = (0.8, 0.8, 0.8, 1.0)
        tex_group = tex_index = 0
        if material:
            tex_group = _material_tex_prop(material, "xmdl_tex_group")
            tex_index = _material_tex_prop(material, "xmdl_tex_index")
            if material.node_tree:
                bsdf = next(
                    (
                        n
                        for n in material.node_tree.nodes
                        if n.type == "BSDF_PRINCIPLED"
                    ),
                    None,
                )
                if bsdf:
                    rgba = tuple(bsdf.inputs["Base Color"].default_value)
        mask = mat_mask.get(mat_idx, -1)
        strips = [
            ([corners[i] for i in strip], flipped)
            for strip, flipped in stripify(tris, exact=(layout == "rbc1"))
        ]
        sfcs.append(
            {
                "material": rgba,
                "texGroup": tex_group,
                "texIndex": tex_index,
                "textured": uv_data is not None and (mask < 0 or bool(mask & 1)),
                "template": mat_template.get(mat_idx),
                "template_full": mat_template_full.get(mat_idx),
                "strips": strips,
                "chunk_strips": mat_chunk_strips.get(mat_idx),
                "chunk_faces": mat_chunk_faces.get(mat_idx),
            }
        )
    return sfcs


def collect_export_objs(use_selection, layout="kb2", roots=None):
    """(objs, materials, subfile_template, source_images) for build_xvi /
    build_tim2_subfiles. The template comes from the exported nodes only
    (never from unrelated objects elsewhere in the scene). With layout
    "kb3", an OBJ whose raw rotation was stashed at import (popup-headlight
    degree angles the parser drops, see xvi.py) gets that rotation back
    verbatim.

    OBJ structure mirrors the source file layout: one OBJ per EMPTY (plus
    meshes with no EMPTY parent), with mesh children of an EMPTY merged
    into that EMPTY's OBJ as SFCs (their local transforms baked in), and
    geometry-less leaf empties preserved. Identity empties with a single
    child at the front (the filename root created on import) are dropped.
    """
    from math import radians

    import bpy
    from mathutils import Euler, Matrix

    if roots is not None:
        roots = list(roots)
    elif use_selection:
        roots = []
        seen_roots = set()
        stack = list(bpy.context.selected_objects)
        while stack:
            o = stack.pop()
            if id(o) in seen_roots:
                continue
            seen_roots.add(id(o))
            roots.append(o)
            stack.extend(o.children)
    else:
        roots = list(bpy.context.scene.objects)

    nodes = []
    seen = set()

    def visit(obj):
        if id(obj) in seen or obj.type not in ("MESH", "EMPTY"):
            return
        seen.add(id(obj))
        if obj.parent:
            visit(obj.parent)
        nodes.append(obj)

    for root in roots:
        visit(root)

    # Before the identity-root drop below can remove the import root.
    template = None
    source_images = []
    seen_images = set()
    meta = {"bare_stubs": {}}
    for node in nodes:
        value = node.get("xvi_sub_template")
        if value and template is None:
            template = str(value)
        names = node.get("xvi_tim2_images")
        if names:
            for name in str(names).split(","):
                img = bpy.data.images.get(name) if name else None
                if img is not None and id(img) not in seen_images:
                    seen_images.add(id(img))
                    source_images.append(img)
        stubs = node.get("xvi_bare_stubs")
        if stubs:
            for item in str(stubs).split(","):
                if ":" not in item:
                    continue
                idx_s, hex_s = item.split(":", 1)
                try:
                    meta["bare_stubs"][int(idx_s)] = bytes.fromhex(hex_s)
                except (TypeError, ValueError):
                    pass
        act = node.get("xvi_act_flags")
        if act is not None and "act_flags" not in meta:
            try:
                meta["act_flags"] = int(act)
            except (TypeError, ValueError):
                pass
        act_words = node.get("xvi_act_words")
        if act_words and "act_words" not in meta:
            try:
                words = [int(x, 16) for x in str(act_words).split(",")]
                if len(words) == 12:
                    meta["act_words"] = words
            except (TypeError, ValueError):
                pass
        tail_pad = node.get("xvi_tail_pad")
        if tail_pad is not None and "tail_pad" not in meta:
            try:
                meta["tail_pad"] = max(0, int(tail_pad))
            except (TypeError, ValueError):
                pass
        if node.get("xvi_tim2_last_no_tail") is not None:
            meta["tim2_last_no_tail"] = bool(node.get("xvi_tim2_last_no_tail"))

    # Drop the synthetic import root (flagged at import). The identity-root
    # heuristic below covers scenes from older addon versions.
    had_import_root = False
    while nodes and nodes[0].type == "EMPTY" and nodes[0].get("xvi_import_root"):
        nodes.pop(0)
        had_import_root = True
    if not had_import_root:
        identity = Matrix.Identity(4)
        while (
            len(nodes) > 1
            and nodes[0].type == "EMPTY"
            and nodes[0].matrix_local == identity
        ):
            if sum(1 for o in nodes if o.parent is nodes[0]) != 1:
                break
            nodes.pop(0)

    conv = Matrix.Rotation(radians(90), 4, "X")
    # Preserve imported OBJ user ids (game looks car parts up by this);
    # new objects get fresh ids above the highest imported one.
    stashed_ids = {}
    max_id = -1
    for node in nodes:
        value = node.get("xmdl_obj_id")
        if value is not None:
            try:
                value = int(value)
            except (TypeError, ValueError):
                value = None
        if value is not None:
            stashed_ids[id(node)] = value
            max_id = max(max_id, value)
    next_id = max_id + 1
    index_of = {}
    by_node = {}
    objs = []
    materials = []
    for node in nodes:
        if node.type == "MESH":
            materials.extend(node.data.materials)
        parent = node.parent
        if (
            node.type == "MESH"
            and parent is not None
            and parent.type == "EMPTY"
            and id(parent) in by_node
        ):
            game = _game_local_matrix(node, conv)
            by_node[id(parent)]["sfcs"].extend(_mesh_sfcs(node, game, game, layout))
            index_of[id(node)] = index_of[id(parent)]
            continue
        game = _game_local_matrix(node, conv)
        trans, quat, scale = game.decompose()
        # quat.to_euler can yield -0.0; store/pack plain 0.0 instead.
        rotation = tuple(0.0 if r == 0.0 else r for r in quat.to_euler("XYZ"))
        raw_tr = node.get("xmdl_obj_transform")
        if raw_tr:
            try:
                vals = [
                    struct.unpack("<f", struct.pack("<I", int(h, 16)))[0]
                    for h in str(raw_tr).split(",")
                ]
            except (TypeError, ValueError):
                vals = []
            if len(vals) == 9:
                rt, rr, rs = tuple(vals[0:3]), tuple(vals[3:6]), tuple(vals[6:9])
                raw_m = (
                    Matrix.Translation(rt)
                    @ Euler(rr, "XYZ").to_matrix().to_4x4()
                    @ Matrix.Diagonal((rs[0], rs[1], rs[2], 1.0))
                )
                if all(
                    abs(raw_m[i][j] - game[i][j]) < 1e-4
                    for i in range(4)
                    for j in range(4)
                ):
                    trans, rotation, scale = rt, rr, rs
        if layout == "kb3":
            raw = node.get("xmdl_raw_rotation")
            if raw:
                rotation = tuple(
                    struct.unpack("<f", struct.pack("<I", int(h, 16)))[0]
                    for h in str(raw).split(",")
                )
        node_id = stashed_ids.get(id(node))
        if node_id is None:
            node_id = next_id
            next_id += 1
        entry = {
            "id": node_id,
            "parent": index_of.get(id(parent), -1) if parent else -1,
            "translation": tuple(trans),
            "rotation": rotation,
            "scale": tuple(scale),
            "flags_extra": int(node.get("xmdl_obj_flags", 0)) & ObjFlags.EXTRA_MASK,
            "sfcs": _mesh_sfcs(node, game, layout=layout)
            if node.type == "MESH"
            else [],
        }
        by_node[id(node)] = entry
        index_of[id(node)] = len(objs)
        objs.append(entry)
    return objs, materials, template, source_images, meta


def _stashed_hex_prop(img, name, default=0):
    raw = img.get(name)
    try:
        return int(raw, 16) if isinstance(raw, str) else int(raw)
    except (TypeError, ValueError):
        return default


def _encode_image_picture(img):
    """Encode one Blender image as a TIM2 picture segment, reusing its
    source format/header words when the size still matches."""
    from array import array

    from .tim2 import PSM_T8, encode_picture

    w, h = img.size
    if not w or not h:
        return encode_picture(16, 16, b"\x00\x00\x00\xff" * 256, PSM_T8)
    buf = array("f", bytes(4 * w * h * 4))
    img.pixels.foreach_get(buf)
    flat = bytes(round(min(1.0, max(0.0, v)) * 255) for v in buf)
    # Blender image row 0 is the bottom row; TIM2 row 0 is the top row.
    row = w * 4
    rgba = b"".join(flat[y * row : (y + 1) * row] for y in range(h - 1, -1, -1))
    psm = getattr(img, "xmdl_psm", -1)
    if psm is None or psm < 0:
        psm = PSM_T8
    tex0 = tex1 = None
    if img.get("xmdl_pic_w") == w and img.get("xmdl_pic_h") == h:
        raw_tex0 = img.get("xmdl_tex0")
        try:
            tex0 = int(raw_tex0, 16) if isinstance(raw_tex0, str) else int(raw_tex0)
        except (TypeError, ValueError):
            tex0 = None
        tex1 = _stashed_hex_prop(img, "xmdl_tex1", Tim2Tex0.DEFAULT_TEX1)
    if tex1 is None:
        tex1 = Tim2Tex0.DEFAULT_TEX1
    if not isinstance(tex0, int) or not 0 <= tex0 < 1 << 64:
        tex0 = None
    gs40 = _stashed_hex_prop(img, "xmdl_gs40", 0)
    gs44 = _stashed_hex_prop(img, "xmdl_gs44", 1)
    header_size = int(img.get("xmdl_header_size") or 128)
    if header_size < 48:
        header_size = 128
    # Source palette order (stashed at import): reusing it reproduces the
    # retail CLUT bytes, which TXR3's loader depends on (it re-arranges
    # CLUTs during its 16x16 BITBLT parcel upload).
    palette = None
    raw_pal = img.get("xmdl_palette")
    if raw_pal:
        try:
            pb = bytes.fromhex(str(raw_pal))
            palette = [tuple(pb[i * 4 : i * 4 + 4]) for i in range(len(pb) // 4)]
        except (TypeError, ValueError):
            palette = None
    try:
        seg = encode_picture(
            w,
            h,
            rgba,
            psm,
            tex0=tex0,
            tex1=tex1,
            gs40=gs40,
            gs44=gs44,
            header_size=header_size,
            t4_clut_pad=0,
            palette=palette,
        )
    except ValueError:
        psm = PSM_T8
        seg = encode_picture(
            w,
            h,
            rgba,
            PSM_T8,
            tex1=tex1,
            gs40=gs40,
            gs44=gs44,
            header_size=header_size,
            t4_clut_pad=0,
            palette=palette,
        )
    # Some retail pictures reserve more image/CLUT bytes than the decoded
    # data needs (e.g. 128-byte minimum image block, T4 CLUT padding). Keep
    # the source allocation sizes so offsets and total sizes stay intact.
    if (
        psm == getattr(img, "xmdl_psm", -1)
        and img.get("xmdl_pic_w") == w
        and img.get("xmdl_pic_h") == h
    ):
        want_img = int(img.get("xmdl_img_size") or 0)
        want_clut = int(img.get("xmdl_clut_size") or 0)
        total, clut_size, img_size, hdr_size = struct.unpack_from("<IIIH", seg, 0)
        if want_img > img_size or want_clut > clut_size:
            img_data = seg[hdr_size : hdr_size + img_size]
            clut_data = seg[hdr_size + img_size : hdr_size + img_size + clut_size]
            if want_img > img_size:
                img_data += b"\x00" * (want_img - img_size)
                img_size = want_img
            if want_clut > clut_size:
                clut_data += b"\x00" * (want_clut - clut_size)
                clut_size = want_clut
            seg = bytearray(seg[:hdr_size])
            struct.pack_into(
                "<III", seg, 0, hdr_size + img_size + clut_size, clut_size, img_size
            )
            seg += img_data + clut_data
            seg = bytes(seg)
    return seg


def build_tim2_subfiles(materials, objs, layout="kb2", images=None, bare_stubs=None):
    """Texture subfiles for a .dat container, pictures ordered by texture
    index with dummy fills so indices stay aligned.

    KB2/RBC1: one TIM2 file per texture group (ordinal), plus a trailing
    16-byte empty subfile as in retail car containers.
    KB1: one TIM2 file per group 1..max (group = ordinal+1), no trailing
    empty subfile.
    KB3: a single bare picture-stream subfile (no TIM2 global header,
    group is always 0), pictures chained by total size.
    images: imported TIM2 pictures (including unused ones) so their slots
    are preserved instead of replaced by 1x1 dummies.
    """
    from .tim2 import PSM_T8, encode_picture, encode_tim2

    imported = {}
    for img in images or []:
        g = img.get("xmdl_tex_group")
        i = img.get("xmdl_tex_index")
        if g is None or i is None:
            continue
        imported.setdefault((int(g) & VifMask.BYTE, int(i) & VifMask.SHORT), img)

    wanted = {}
    for mat in materials:
        if not mat or not getattr(mat, "node_tree", None):
            continue
        for node in mat.node_tree.nodes:
            if node.type == "TEX_IMAGE" and node.image is not None:
                g = _material_tex_prop(mat, "xmdl_tex_group")
                i = _material_tex_prop(mat, "xmdl_tex_index")
                sg, si = _sanitize_tex_slot(g, i)
                if (sg, si) != (g, i):
                    print(
                        "xvi export: texture slot (%d, %d) on material %r "
                        "out of range, clamped to (%d, %d)" % (g, i, mat.name, sg, si)
                    )
                wanted.setdefault((sg, si), node.image)
                break
    # 16x16 dummy keeps the picture size 16-byte aligned (128+1024+256).
    dummy = encode_picture(16, 16, b"\x00\x00\x00\xff" * 256, PSM_T8)
    if layout == "kb3":
        own_group = None
        if imported:
            own_group = max(
                collections.Counter(g for g, _ in imported),
                key=lambda g: sum(1 for gg, _ in imported if gg == g),
            )
        idxs = set()
        for o in objs:
            for s in o["sfcs"]:
                if not s.get("textured"):
                    continue
                sg, si = _sanitize_tex_slot(s["texGroup"], s["texIndex"])
                if own_group is not None and sg != own_group:
                    continue
                idxs.add(si)
        wanted_idx = {}
        for (g, i), img in imported.items():
            wanted_idx.setdefault(i, img)
            idxs.add(i)
        for (g, i), img in wanted.items():
            if own_group is not None and g != own_group:
                continue
            wanted_idx[i] = img
            idxs.add(i)
        bare_stubs = bare_stubs or {}
        idxs.update(bare_stubs)
        if not idxs:
            return []
        pics = []
        for i in range(max(idxs) + 1):
            img = wanted_idx.get(i)
            if img is not None:
                pics.append(_encode_image_picture(img))
            elif i in bare_stubs:
                pics.append(bare_stubs[i])
            else:
                pics.append(dummy)
        # Retail KB3 bare streams end with a 16-byte zero block.
        return [b"".join(pics) + b"\x00" * Tim2Global.TRAILING_TAIL_BYTES]
    if layout == "txr3":
        # TXR3 car dats carry one TIM2 subfile; SFC texture group is
        # always 0 and the index is the global picture index.
        idxs = set()
        for o in objs:
            for s in o["sfcs"]:
                sg, si = _sanitize_tex_slot(s["texGroup"], s["texIndex"])
                if sg != 0:
                    print(
                        "xvi export: TXR3 target ignores texture group %d "
                        "(single TIM2, group always 0)" % sg
                    )
                idxs.add(si)
        wanted_idx = {}
        for (g, i), img in imported.items():
            if g == 0:
                wanted_idx.setdefault(i, img)
                idxs.add(i)
        for (g, i), img in wanted.items():
            if g == 0:
                wanted_idx[i] = img
            idxs.add(i)
        if not idxs:
            return []
        pics = []
        for i in range(max(idxs) + 1):
            img = wanted_idx.get(i)
            pics.append(_encode_image_picture(img) if img is not None else dummy)
        return [encode_tim2(pics)]
    groups = {}
    for o in objs:
        for s in o["sfcs"]:
            sg, si = _sanitize_tex_slot(s["texGroup"], s["texIndex"])
            groups.setdefault(sg, set()).add(si)
    for g, i in imported:
        groups.setdefault(g, set()).add(i)
    for g, i in wanted:
        groups.setdefault(g, set()).add(i)
    if not groups:
        return []
    if layout in ("kb1", "rbc1"):
        # KB1 groups are ordinal+1 (group 0 never assigned); RBC1 groups
        # are ordinal. Neither appends a trailing zero subfile.
        start = 1 if layout == "kb1" else 0
        subs = []
        for g in range(start, max(groups) + 1):
            idxs = groups.get(g, set())
            pics = []
            for i in range(max(idxs) + 1 if idxs else 1):
                img = wanted.get((g, i)) or imported.get((g, i))
                pics.append(_encode_image_picture(img) if img is not None else dummy)
            subs.append(encode_tim2(pics))
        return subs
    subs = []
    for g in range(max(groups) + 1):
        idxs = groups.get(g, set())
        pics = []
        for i in range(max(idxs) + 1 if idxs else 1):
            img = wanted.get((g, i)) or imported.get((g, i))
            pics.append(_encode_image_picture(img) if img is not None else dummy)
        subs.append(encode_tim2(pics))
    subs.append(b"\x00" * Tim2Global.TRAILING_TAIL_BYTES)
    return subs


def _wrap_with_template(model_data, tex_subs, template, layout="kb2"):
    """Rebuild a .dat container following the source subfile template
    stashed at import ("xvi_sub_template" custom property): "M" = model,
    "T" = next texture subfile, "X<hex>" = exotic subfile verbatim
    (Racing Battle car dats carry 112-byte tables between the model and
    its TIM2s; their semantics are unknown, so they round-trip as-is).
    Leftover texture subfiles go before a trailing all-zero exotic slot,
    matching the retail trailing empty subfile."""
    from .container import build_container

    header_pad = 32 if layout == "txr3" else 16
    if not template:
        return build_container([model_data] + tex_subs, header_pad=header_pad)
    slots = []
    ti = 0
    used_model = False
    for tok in template.split(","):
        if tok == "M":
            if not used_model:
                slots.append(model_data)
                used_model = True
        elif tok == "T":
            if ti < len(tex_subs):
                slots.append(tex_subs[ti])
                ti += 1
        elif tok.startswith("X"):
            slots.append(bytes.fromhex(tok[1:]))
    if not used_model:
        slots.insert(0, model_data)
    if ti < len(tex_subs):
        rest = tex_subs[ti:]
        # build_tim2_subfiles appends a trailing empty subfile (KB2 style);
        # if the template already ends with an all-zero exotic slot, don't
        # duplicate it.
        if rest and not any(rest[-1]) and slots and not any(slots[-1]):
            rest = rest[:-1]
        if slots and not any(slots[-1]):
            slots[-1:-1] = rest
        else:
            slots.extend(rest)
    return build_container(slots, header_pad=header_pad)


def _finish_tex_subs(tex_subs, layout, meta):
    """RBC1 dats may end directly on a TIM2 subfile with no 16-byte zero
    tail (sample entries 1014..1016); trim our standard tail when the
    source last TIM2 had none."""
    tail = b"\x00" * Tim2Global.TRAILING_TAIL_BYTES
    if (
        layout == "rbc1"
        and meta.get("tim2_last_no_tail")
        and tex_subs
        and tex_subs[-1].endswith(tail)
    ):
        tex_subs = list(tex_subs)
        tex_subs[-1] = tex_subs[-1][: -len(tail)]
    return tex_subs


def _subtree_objects(root):
    """Objects under root in scene/creation order (Object.children is
    name-sorted, which would scramble mesh_10 vs mesh_2 ordering)."""
    import bpy

    out = []
    for obj in bpy.context.scene.objects:
        top = obj
        while top.parent is not None:
            top = top.parent
        if top is root:
            out.append(obj)
    return out


def export_xvi_data(filepath, use_selection, wrap_dat, target="KB2"):
    import bpy

    layout = target.lower()
    # TXR3 nested LOD containers (outer CCC): one inner container per LOD.
    candidates = (
        list(bpy.context.selected_objects)
        if use_selection
        else list(bpy.context.scene.objects)
    )
    # Multiple KB3/KB1 car dats imported together: export each import root
    # to its original filename in the destination folder.
    if layout in ("kb3", "kb1", "rbc1") and not use_selection and wrap_dat:
        top_objs = []
        seen_top = set()
        for obj in candidates:
            top = obj
            while top.parent is not None:
                top = top.parent
            if id(top) not in seen_top:
                seen_top.add(id(top))
                top_objs.append(top)
        import_roots = [
            o for o in top_objs if o.get("xvi_import_root") and o.get("xvi_source_name")
        ]
        if len(import_roots) > 1 and len(import_roots) == len(top_objs):
            import os

            out_dir = os.path.dirname(os.path.abspath(filepath))
            outputs = []
            total_objs = 0
            for root in import_roots:
                objs, materials, template, images, meta = collect_export_objs(
                    False, layout, roots=_subtree_objects(root)
                )
                if not objs:
                    continue
                total_objs += len(objs)
                model_data = build_xvi(objs, layout, meta)
                tex_subs = _finish_tex_subs(
                    build_tim2_subfiles(
                        materials,
                        objs,
                        layout,
                        images,
                        bare_stubs=meta.get("bare_stubs"),
                    ),
                    layout,
                    meta,
                )
                data = _wrap_with_template(model_data, tex_subs, template, layout)
                data += b"\x00" * int(meta.get("tail_pad", 0))
                outputs.append(
                    (os.path.join(out_dir, str(root["xvi_source_name"])), data)
                )
            if total_objs:
                for path, data in outputs:
                    print("xvi export: writing", path)
                    with open(path, "wb") as f:
                        f.write(data)
                return total_objs
    nested_roots = {}
    for obj in candidates:
        top = obj
        while top.parent is not None:
            top = top.parent
        slot = top.get("xvi_nested_slot")
        if slot is not None:
            nested_roots.setdefault(int(slot), top)
    if nested_roots:
        if not wrap_dat:
            raise RuntimeError(
                "Nested LOD containers can only be exported wrapped in a .dat container"
            )
        from .container import build_container

        inner_slots = []
        total_objs = 0
        for slot in sorted(nested_roots):
            root = nested_roots[slot]
            objs, materials, template, images, meta = collect_export_objs(
                use_selection, layout, roots=_subtree_objects(root)
            )
            if not objs:
                continue
            total_objs += len(objs)
            model_data = build_xvi(objs, layout, meta)
            tex_subs = _finish_tex_subs(
                build_tim2_subfiles(
                    materials, objs, layout, images, bare_stubs=meta.get("bare_stubs")
                ),
                layout,
                meta,
            )
            inner_slots.append(
                _wrap_with_template(model_data, tex_subs, template, layout)
            )
        if not inner_slots:
            raise RuntimeError("Nothing to export: no mesh objects found")
        if len(inner_slots) > 1:
            data = build_container(
                inner_slots, header_pad=32 if layout == "txr3" else 16
            )
        else:
            data = inner_slots[0]
        with open(filepath, "wb") as f:
            f.write(data)
        return total_objs
    objs, materials, template, images, meta = collect_export_objs(use_selection, layout)
    if not objs:
        raise RuntimeError("Nothing to export: no mesh objects found")
    data = build_xvi(objs, layout, meta)
    if wrap_dat:
        data = _wrap_with_template(
            data,
            _finish_tex_subs(
                build_tim2_subfiles(
                    materials, objs, layout, images, bare_stubs=meta.get("bare_stubs")
                ),
                layout,
                meta,
            ),
            template,
            layout,
        )
        data += b"\x00" * int(meta.get("tail_pad", 0))
    with open(filepath, "wb") as f:
        f.write(data)
    return len(objs)

"""Export XVI/XMDL (KB2 layout) from Blender.

Mesh objects (plus their EMPTY/MESH ancestors) become OBJ records under a
single ACT. Each material slot becomes an SFC whose triangle strips are
encoded as VU1 packets (CMD 0x68 positions, 0x64 UV, 0x6D normals, 0x6E
colours), matching the chunk layout found in Kaido Battle 2 files:
strips of at most 50 vertices, 0x6C bounding-box packet carrying the
winding sign (+/-1.0 in the 0x6C packet and its flag in header word 2),
and a 16-byte DMA RET tag (0x60000000) after the last chunk.
"""

import struct

# Packet opcodes (see xvi.py XVI_chunk)
CMD_1 = 0x01
CMD_TEXCOORD_F = 0x64
CMD_TEXCOORD_S16 = 0x65
# KB3 (all-00.1) UVs: s16 pairs x4 (x8-scaled + normalized). Same tag as
# the s16 normals packet in 00.2 files; the version strings disambiguate.
CMD_TEXCOORD_S16X4 = 0x6D
CMD_POSITION = 0x68
CMD_NORMAL_S8 = 0x6A
CMD_NORMAL = 0x6D
CMD_FLAG = 0x62
CMD_COLOR = 0x6E
CMD_BBOX = 0x6C
CMD_END = 0x17

MAX_STRIP_VERTS = 50  # hard limit observed in every KB2 chunk
_TX_WIND_NEG = struct.unpack("<f", struct.pack("<I", 0xBF800001))[0]


def _cyclic_equal(a, b):
    return a == b or (a[0], a[1], a[2]) == (b[1], b[2], b[0]) or \
        (a[0], a[1], a[2]) == (b[2], b[0], b[1])


def stripify(tris, max_verts=MAX_STRIP_VERTS):
    """Greedy triangle-strip builder. Returns [(strip, flipped), ...].

    flipped=True means the strip is built in reverse winding order, so the
    chunk must carry a -1.0 winding sign in its 0x6C packet.
    """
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
                if _cyclic_equal(pre, want):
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
        orders = [(tri, False), ((tri[1], tri[2], tri[0]), False),
                  ((tri[2], tri[0], tri[1]), False),
                  ((tri[0], tri[2], tri[1]), True), ((tri[2], tri[1], tri[0]), True),
                  ((tri[1], tri[0], tri[2]), True)]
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


def _encode_chunk(corners, winding=1.0, slots=(0x8002, 0x8003, 0x8004, 0xC005),
                  uv_mode="f32", normal_mode="s16", slot5="color",
                  clear_y=False, terminator=True, first_cycle=0x0202,
                  bbox_x=None):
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
    _packet(stream, first_cycle, 0, CMD_1)
    if bbox_x is None:
        _packet(stream, 0x8000, 2, CMD_BBOX,
                struct.pack("<4f3fI", mn[0], mn[1], mn[2], winding,
                            mx[0], mx[1], mx[2], 0x8000 | n))
    else:
        # TXR3 (SB01) 0x6C packet: 4 vectors (64 bytes) with count and
        # winding markers in rows 0/3 and bbox min/max in rows 1/2:
        #   row0/3: [0x8000|n, X (row0 with bit 15 set), 0x412, winding]
        #   row1/2: [min/max xyz, 1.0]
        # X is constant per SFC: 0x30164000 | (0x80000 if flags&0x20) |
        # (0x200000 if flags&0x10).
        wf = _TX_WIND_NEG if winding < 0 else 1.0
        payload = struct.pack("<3If", 0x8000 | n, bbox_x | 0x8000, 0x412, wf)
        payload += struct.pack("<4f", mn[0], mn[1], mn[2], 1.0)
        payload += struct.pack("<4f", mx[0], mx[1], mx[2], 1.0)
        payload += struct.pack("<3If", 0x8000 | n, bbox_x, 0x412, wf)
        _packet(stream, 0x8000, 4, CMD_BBOX, payload)
    _packet(stream, 0x0104, 0, CMD_1)
    if clear_y:
        pos_payload = bytearray()
        for p in positions:
            pos_payload += struct.pack("<3f", p[0], _clear_y_lsb(p[1]), p[2])
        _packet(stream, slots[0], n, CMD_POSITION, bytes(pos_payload))
    else:
        _packet(stream, slots[0], n, CMD_POSITION,
                struct.pack("<%df" % (n * 3), *[v for p in positions for v in p]))
    if any(c[1] is not None for c in corners):
        if uv_mode == "kb3":
            def s16(v):
                return max(-32767, min(32767, round(v)))
            payload = bytearray()
            for c in corners:
                u, v = c[1] or (0.0, 0.0)
                payload += struct.pack("<4h", s16(u / 8 * 32767), s16(v / 8 * 32767),
                                       s16(u * 32767), s16(v * 32767))
            _packet(stream, slots[1], n, CMD_TEXCOORD_S16X4, bytes(payload))
        elif uv_mode == "s16":
            def s16(v):
                return max(-32767, min(32767, round(v * 4096)))
            payload = bytearray()
            for c in corners:
                u, v = c[1] or (0.0, 0.0)
                payload += struct.pack("<2h", s16(u), s16(v))
            _packet(stream, slots[1], n, CMD_TEXCOORD_S16, bytes(payload))
        else:
            _packet(stream, slots[1], n, CMD_TEXCOORD_F,
                    struct.pack("<%df" % (n * 2),
                                *[v for c in corners for v in (c[1] or (0.0, 0.0))]))
    has_normals = any(c[2] is not None for c in corners)
    if has_normals:
        if normal_mode == "s8":
            payload = bytearray()
            for c in corners:
                for v in (c[2] or (0.0, 0.0, 0.0)):
                    payload.append(max(-127, min(127, round(v * 127))) & 0xFF)
            payload += b"\x00" * ((4 - len(payload) % 4) % 4)
            _packet(stream, slots[2], n, CMD_NORMAL_S8, bytes(payload))
        else:
            payload = bytearray()
            for c in corners:
                nx, ny, nz = c[2] or (0.0, 0.0, 0.0)
                nw = c[4] if len(c) > 4 and c[4] is not None else 32767
                payload += struct.pack("<4h",
                                       round(max(-1.0, min(1.0, nx)) * 32767),
                                       round(max(-1.0, min(1.0, ny)) * 32767),
                                       round(max(-1.0, min(1.0, nz)) * 32767),
                                       max(-32768, min(32767, int(nw))))
            _packet(stream, slots[2], n, CMD_NORMAL, bytes(payload))
    has_color = any(c[3] is not None for c in corners)
    if has_color:
        payload = bytearray()
        for c in corners:
            for v in (c[3] or (1.0, 1.0, 1.0, 1.0)):
                payload.append(max(0, min(255, round(v * 255))))
        _packet(stream, slots[3], n, CMD_COLOR, bytes(payload))
    if not has_color and slot5 in ("kb3", "rbc1"):
        if slot5 == "kb3" and not has_normals:
            flags = bytes([0xFF, 0xFF] + [0xFE] * max(0, n - 2)) if n >= 2 else bytes([0xFF] * n)
        else:
            flags = bytes([0xFF] * n)
        total = ((n * 3 + 3) & ~3) - 2 * n
        payload = flags + b"\x00" * max(0, total - len(flags))
        _packet(stream, slots[3], n, CMD_FLAG, payload)
    if slot5 != "rbc1" or has_color:
        _packet(stream, 0x0000, 0, CMD_END)
    if terminator:
        _packet(stream, 0x0404, 0, CMD_1)
    while len(stream) % 16:
        stream.append(0)
    # Chunk header is a 128-bit DMA CNT tag: QWC, ADDR(0), and the two
    # tag-data words sent to VIF before the QWC data. word2 is the
    # face-direction flag (1 when the strip uses reversed winding), word3
    # is the vertex count.
    header = struct.pack("<IIII", (16 << 24) | (len(stream) // 16), 0,
                         1 if winding < 0 else 0, n)
    return header + bytes(stream)


def encode_chunk(corners, winding=1.0, slots=(0x8002, 0x8003, 0x8004, 0xC005)):
    """KB2 chunk (float UVs 0x64, s16 normals 0x6D, 0x0202 first STCYCL,
    2-vector 0x6C bbox)."""
    return _encode_chunk(corners, winding, slots=slots)


def encode_chunk_txr3(corners, winding=1.0, x_const=0x30164000):
    """TXR3 (SB01) chunk: first STCYCL 0x0404, 4-vector 0x6C bbox carrying
    the per-SFC X constant and winding marker, slots (0x8004, 0x8005,
    0x8006, 0xC007) per retail TXR3 chunks."""
    return _encode_chunk(corners, winding,
                         slots=(0x8004, 0x8005, 0x8006, 0xC007),
                         first_cycle=0x0404, bbox_x=x_const)


def _txr3_x_const(flags):
    """Per-SFC constant stored in TXR3 0x6C rows 0/3 (word 1)."""
    x = 0x30164000
    if flags & 0x20:
        x |= 0x80000
    if flags & 0x10:
        x |= 0x200000
    return x


def _bbox4(verts):
    if not verts:
        return (0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0, 1.0)
    mn = tuple(min(v[k] for v in verts) for k in range(3)) + (1.0,)
    mx = tuple(max(v[k] for v in verts) for k in range(3)) + (1.0,)
    return mn, mx


def _sfc_header(flags, tex_word, rgba, rgba2, vert_count, chunk_count,
                strip_qwords, bbox_min, bbox_max, textured, template=None,
                template_full=None):
    if template_full is not None and len(template_full) >= 40:
        # Full 40-word header snapshot from the source SFC: keep every field
        # the exporter does not compute itself (material colour 2 at words
        # 8..11, words 12..14, the 0x8000 bit at word 24, word 31, etc.)
        # because the renderer reads several of them directly.
        words = [int(w) & 0xFFFFFFFF for w in template_full[:40]]
    else:
        words = [flags, 0, 0, tex_word]
        words += list(rgba) + list(rgba2)
        words += [1.0, 1.0, 1.0, 50, 0x3C, 0, 0x0A, 0]
        if textured:
            words += [0x3FC00A, 0xFC, 0x5080D]
        else:
            words += [0, 0, 0x50000]
        words += [0, 0, 0, 0, 0]
        words += [vert_count, chunk_count, strip_qwords - 1, 0]
        words += list(bbox_min) + list(bbox_max)
        if template is not None:
            # Legacy 9-word template (only source words 0,1,15,16,18,20,
            # 21,22,26): old .blend files without xmdl_sfc_words.
            (words[0], words[1], words[15], words[16], words[18],
             words[20], words[21], words[22], words[26]) = template
        elif textured:
            words[26] = 1.0
    # Patch only computed fields; preserve the rest of the header template.
    tex_low = (words[3] & 0xFF) if template_full is not None else 0
    words[3] = tex_low | (tex_word & 0xFFFFFF00)
    words[4:8] = list(rgba)
    words[28] = vert_count
    words[29] = chunk_count
    words[30] = strip_qwords - 1
    words[32:40] = list(bbox_min) + list(bbox_max)
    return struct.pack("<40I", *[_float_bits(w) if isinstance(w, float)
                                  else w & 0xFFFFFFFF for w in words])


def _float_bits(v):
    return struct.unpack("<I", struct.pack("<f", v))[0]


def _clear_y_lsb(y):
    bits = struct.unpack("<I", struct.pack("<f", y))[0] & ~1
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def encode_chunk_kb3(corners, winding=1.0):
    """KB3 chunk layout (all-00.1 files, verified on SLUS_213.94 car dats):
    0x68 positions (Y LSB cleared so no vertex reads as ADC), 0x6D UVs as
    s16 pairs (x8-scaled + normalized), 0x6A normals as s8, then slot 5:
    0x6E colours if present, else 0x62 strip flags (all-0xFF with normals;
    [0xFF, 0xFF, 0xFE...] piece pattern without). Strips are emitted as
    separate chunks, so no ADC joins are needed."""
    return _encode_chunk(corners, winding, uv_mode="kb3", normal_mode="s8",
                         slot5="kb3", clear_y=True)


def encode_chunk_rbc1(corners, winding=1.0):
    """Racing Battle C1 GP chunk layout (SLPM_658.97 car dats): KB2-style
    160-byte SFC headers and TIM2 container, but post-KB2 packets like
    KB3 -- 0x68 positions (Y LSB cleared: the game skips ADC triangles by
    Y LSB, and our strips are separate chunks with no joins), 0x65 UVs as
    s16 (/4096), 0x6A normals as s8, slot 5: 0x6E colours if present else
    0x62 strip flags (all-0xFF in retail files). Retail chunks carry the
    0x17 end packet only in the colour variant, so we mirror that."""
    return _encode_chunk(corners, winding, uv_mode="s16", normal_mode="s8",
                         slot5="rbc1", clear_y=True, terminator=False)


def _sfc_header_kb3(sfc, vert_count, chunk_count, strip_qwords, bbox_min, bbox_max):
    """208-byte KB3 SFC header from the stashed source words (or a
    fabrication based on the common SLUS_213.94 templates), with computed
    fields patched at KB3 offsets (vert/chunk/strip at words 40-42)."""
    template = sfc.get("template_full")
    if template:
        words = list(template) + [0] * 8
    else:
        words = [0] * 52
        words[0] = 0x450 if sfc["textured"] else 0x11
        words[16] = 0x800040 if sfc["textured"] else 0
        words[17] = 0x100 if sfc["textured"] else 0
        words[18] = 0x3C
        words[20] = 0x0A
        words[22] = 0x7FC00A if sfc["textured"] else 0
        words[23] = 0x7FC if sfc["textured"] else 0
        words[24] = 0x50000
        words[30] = 0x3C
        words[32] = 0x98
        words[36] = 0x5040B
    words[4:8] = list(sfc["material"])
    if not template:
        words[8:12] = [1.0, 1.0, 1.0, 1.0]
    if template:
        # Imported SFC: the material's tex group wins over the template's
        # group byte, so reassigning a texture in Blender takes effect
        # (the low byte of word 17 is template data and stays).
        words[17] = ((sfc["texIndex"] & 0xFFFF) << 16) | ((sfc["texGroup"] & 0xFF) << 8) | (words[17] & 0xFF)
    else:
        words[17] = (sfc["texIndex"] << 16) | (words[17] & 0xFFFF)
    words[40] = vert_count
    words[41] = chunk_count
    words[42] = strip_qwords - 1
    words[43] = 0
    words[44:48] = list(bbox_min)
    words[48:52] = list(bbox_max)
    return struct.pack("<52I", *[_float_bits(w) if isinstance(w, float)
                                  else w & 0xFFFFFFFF for w in words])


def encode_sfc(sfc, layout="kb2"):
    """sfc: {material, texGroup, texIndex, textured, strips}
    strips are lists of corners (see encode_chunk)."""
    chunks = []
    vert_count = 0
    all_pos = []
    txr3_flags = None
    if layout == "txr3":
        tf = sfc.get("template_full")
        if tf and len(tf) >= 1:
            txr3_flags = int(tf[0]) & 0xFFFFFFFF
        elif sfc.get("template") is not None:
            txr3_flags = int(sfc["template"][0]) & 0xFFFFFFFF
        if txr3_flags is None:
            txr3_flags = 0x404A3 if sfc["textured"] else 0x11
    for strip, flipped in sfc["strips"]:
        vert_count += len(strip)
        all_pos += [c[0] for c in strip]
        if layout == "kb3":
            chunks.append(encode_chunk_kb3(strip, -1.0 if flipped else 1.0))
        elif layout == "rbc1":
            chunks.append(encode_chunk_rbc1(strip, -1.0 if flipped else 1.0))
        elif layout == "txr3":
            chunks.append(encode_chunk_txr3(strip, -1.0 if flipped else 1.0,
                                            _txr3_x_const(txr3_flags)))
        else:
            chunks.append(encode_chunk(strip, -1.0 if flipped else 1.0))
    # Strip data is a chain of DMA CNT tags; it must end with a 16-byte
    # DMA RET tag (0x60000000) returning to the draw chain that called it
    # with a CALL tag. A zero qword (REFE) ends the whole DMA transfer.
    strip_data = b"".join(chunks) + struct.pack("<I", 0x60000000) + b"\x00" * 12
    bbox_min, bbox_max = _bbox4(all_pos)
    if layout == "kb3":
        header = _sfc_header_kb3(sfc, vert_count, len(chunks), len(strip_data) // 16,
                                 bbox_min, bbox_max)
    else:
        flags = 0x404A3 if sfc["textured"] else 0x11
        tex_word = ((sfc["texIndex"] & 0xFFFF) << 16) | ((sfc["texGroup"] & 0xFF) << 8)
        header = _sfc_header(flags, tex_word, sfc["material"], (0.0, 0.0, 0.0, 1.0),
                             vert_count, len(chunks), len(strip_data) // 16,
                             bbox_min, bbox_max, sfc["textured"], sfc.get("template"),
                             sfc.get("template_full"))
    return header + strip_data


def encode_obj(obj, layout="kb2"):
    """obj: {parent (index or -1), translation, rotation, scale, sfcs}"""
    has_parent = obj["parent"] >= 0
    geo = len(obj["sfcs"]) > 0
    # Bit 0x10 = has geometry (the test preConvertion uses); bits 0x20/0x40
    # are derived from the SFC flags by the game at load, so don't set them.
    flags = (0x10 if geo else 0) | (1 if has_parent else 0)
    word3 = (3 if geo else 0) | (0x10000 if has_parent else 0)
    # word1 is the OBJ user id: the game looks up car parts by it
    # (WBR2_DatWork::getUserOBJ); part ids like 1, 0x39, 0x90 must survive.
    words = [flags, int(obj.get("id", 0)) & 0xFFFFFFFF, 0, word3,
             obj["parent"] if has_parent else 0, 0, 0, 0]
    words += list(obj["translation"]) + [1.0]
    words += list(obj["rotation"]) + [1.0]
    words += list(obj["scale"]) + [_float_bits(1.0)]
    out = bytearray(struct.pack("<20I", *[w if isinstance(w, int) else _float_bits(w)
                                          for w in words]))
    if geo:
        all_pos = [c[0] for sfc in obj["sfcs"] for strip, _ in sfc["strips"] for c in strip]
        mn, mx = _bbox4(all_pos)
        out += struct.pack("<4I", 0, 0, 0, len(obj["sfcs"]))
        out += struct.pack("<4f", *mn) + struct.pack("<4f", *mx)
        for sfc in obj["sfcs"]:
            out += encode_sfc(sfc, layout)
    return bytes(out)


def build_xvi(objs, layout="kb2"):
    """objs: list of dicts for encode_obj. Returns complete .xvi bytes.
    layout: "kb2" (0IVX00.1/LDMX00.2/MRON00.2, 160B SFC headers),
    "rbc1" (same versions/headers as KB2, post-KB2 packets; Racing Battle
    C1 GP), or "kb3" (all-00.1, 208B SFC headers, SLUS_213.94 cars)."""
    count = len(objs)
    # Identity index table, 16-byte aligned (retail files pad with the
    # count value itself, e.g. 23 OBJs -> 24 words ending in 23).
    n_unk_words = ((count + 3) // 4) * 4 or 4
    unk_words = (list(range(count + 1)) + [count] * n_unk_words)[:n_unk_words]
    unk = b"".join(struct.pack("<I", w) for w in unk_words)
    if layout == "kb3":
        header = b"0IVX00.1" + b"\x00" * 8 + b"LDMX00.1MRON00.1"
        header += struct.pack("<IIII", 1, count, 0, len(unk))
        # KB3 ACT (SLUS_213.94 car dats): word6=1, word11=0 unlike KB2 cars.
        act = struct.pack("<12I", 3, 0, 0, 0, count, 0, 1, 0, 0, 0, 0, 0)
    else:
        header = b"0IVX00.1" + b"\x00" * 8 + b"LDMX00.2MRON00.2"
        header += struct.pack("<IIII", 1, count, 0, len(unk))
        # ACT flags/word6 = 3/2 as observed in 00001000/1/2.dat (other files
        # differ: 00000999.dat has 1/2, 00000254.dat 2/1; semantics unknown,
        # and the game overwrites words 5 and 9 with runtime pointers anyway).
        act = struct.pack("<12I", 3, 0, 0, 0, count, 0, 2, 0, 0, 0, 0, len(unk))
    body = b"".join(encode_obj(o, layout) for o in objs)
    return header + unk + act + body + b"\x00" * 16


# ---------------------------------------------------------------------------
# Blender glue

def _game_local_matrix(obj, conv):
    from mathutils import Matrix
    if obj.type == 'MESH':
        return conv.inverted() @ obj.matrix_local
    return conv.inverted() @ obj.matrix_local @ conv


def _corner_normals(mesh):
    """Per-loop normals. `loop_normals` was replaced by the `corner_normals`
    collection in Blender 4.1 and removed afterwards."""
    return [tuple(n.vector) if hasattr(n, "vector") else tuple(n)
            for n in mesh.corner_normals]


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
    return group & 0xFF, index & 0xFFFF


def _mesh_sfcs(obj, game_matrix, pos_matrix=None):
    """SFC dicts for one mesh object.

    pos_matrix: when merging this mesh into a parent EMPTY's OBJ, the
    child's game-local matrix; vertex positions are baked by it (the OBJ
    matrix then comes from the empty). Without it, positions stay in mesh
    local space and the OBJ matrix carries the transform, as before.
    """
    import bpy
    mesh = obj.data
    mesh.calc_loop_triangles()
    uv_data = mesh.uv_layers.active.data if mesh.uv_layers.active else None
    corner_normals = _corner_normals(mesh)
    rot = game_matrix.to_3x3()

    def xform_normal(n):
        from mathutils import Vector
        v = rot @ Vector(n)
        length = v.length
        return tuple(v / length) if length > 1e-9 else (0.0, 0.0, 0.0)

    color_attr = None
    if hasattr(mesh, "color_attributes") and mesh.color_attributes.active_color:
        color_attr = mesh.color_attributes.active_color
    nw_attr = mesh.attributes.get("xmdl_nw") if hasattr(mesh, "attributes") else None

    # Per-material import metadata: which attribute packets to write
    # (xmdl_packet_mask; -1 = derive from the mesh as-is) and the source
    # SFC header template words.
    mat_mask = {}
    mat_template = {}
    mat_template_full = {}
    mat_uv_scale = {}
    for mi, material in enumerate(mesh.materials):
        if material:
            mat_mask[mi] = _material_tex_prop(material, "xmdl_packet_mask", -1)
            # File UVs are GS-buffer normalized (tim2.gs_uv_transform);
            # invert per material when its image came from a Genki import
            # (the stashed xmdl_tex0 marks it, so hand-made scenes keep
            # raw UVs).
            if material.node_tree:
                for node in material.node_tree.nodes:
                    if node.type == 'TEX_IMAGE' and node.image is not None \
                            and node.image.get("xmdl_tex0") is not None \
                            and node.image.size[0] and node.image.size[1]:
                        from .tim2 import gs_uv_transform
                        _raw = node.image.get("xmdl_tex0")
                        try:
                            _tex0 = int(_raw, 16) if isinstance(_raw, str) else int(_raw or 0)
                        except (TypeError, ValueError):
                            _tex0 = 0
                        _tf = list(gs_uv_transform(
                            _tex0, node.image.size[0], node.image.size[1]))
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
            if tmpl is not None and len(tmpl) == 9 and tmpl[0] >= 0:
                mat_template[mi] = tuple(int(v) for v in tmpl)
            tmpl_a = getattr(material, "xmdl_sfc_words", None)
            tmpl_b = getattr(material, "xmdl_sfc_words_b", None)
            # Signed 32-bit storage: word31/bbox words can have bit31 set, so
            # only the flags word (always non-negative, default -1) is the
            # validity check. Convert back to unsigned bit patterns.
            if tmpl_a is not None and tmpl_b is not None \
                    and len(tmpl_a) == 32 and len(tmpl_b) == 12 \
                    and tmpl_a[0] >= 0:
                mat_template_full[mi] = tuple(int(v) & 0xFFFFFFFF for v in tmpl_a) + \
                    tuple(int(v) & 0xFFFFFFFF for v in tmpl_b)

    corner_index = {}
    corners = []

    def corner(loop_i, mask, uv_tf=(1.0, 1.0, 0.0, 0.0)):
        loop = mesh.loops[loop_i]
        vi = loop.vertex_index
        n = corner_normals[loop_i] if corner_normals else tuple(mesh.vertices[vi].normal)
        uv = None
        if uv_data and (mask < 0 or mask & 1):
            u, v = uv_data[loop_i].uv
            uv = (u / uv_tf[0] + uv_tf[2], (1.0 - v) / uv_tf[1] + uv_tf[3])
        color = None
        if color_attr and (mask < 0 or mask & 4):
            entry = color_attr.data[loop_i if color_attr.domain == 'CORNER' else vi]
            color = tuple(entry.color)
        n_out = xform_normal(n) if (mask < 0 or mask & 2) else None
        n_key = tuple(round(x, 5) for x in n) if n_out is not None else None
        nw = 32767
        if nw_attr is not None:
            nw = int(nw_attr.data[vi].value)
            if nw == 0:  # geometry added after import gets the attribute default 0
                nw = 32767
        key = (vi, uv, n_key, color, nw)
        idx = corner_index.get(key)
        if idx is None:
            idx = len(corners)
            corner_index[key] = idx
            co = mesh.vertices[vi].co
            pos = tuple(pos_matrix @ co) if pos_matrix is not None else tuple(co)
            corners.append((pos, uv, n_out, color, nw))
        return idx

    by_material = {}
    for tri in mesh.loop_triangles:
        mask = mat_mask.get(tri.material_index, -1)
        tris = by_material.setdefault(tri.material_index, [])
        scale = mat_uv_scale.get(tri.material_index, (1.0, 1.0, 0.0, 0.0))
        tris.append((corner(tri.loops[0], mask, scale), corner(tri.loops[1], mask, scale),
                     corner(tri.loops[2], mask, scale)))

    sfcs = []
    for mat_idx, tris in by_material.items():
        material = mesh.materials[mat_idx] if mat_idx < len(mesh.materials) else None
        rgba = (0.8, 0.8, 0.8, 1.0)
        tex_group = tex_index = 0
        if material:
            tex_group = _material_tex_prop(material, "xmdl_tex_group")
            tex_index = _material_tex_prop(material, "xmdl_tex_index")
            if material.node_tree:
                bsdf = next((n for n in material.node_tree.nodes
                             if n.type == 'BSDF_PRINCIPLED'), None)
                if bsdf:
                    rgba = tuple(bsdf.inputs["Base Color"].default_value)
        mask = mat_mask.get(mat_idx, -1)
        strips = [([corners[i] for i in strip], flipped)
                  for strip, flipped in stripify(tris)]
        sfcs.append({
            "material": rgba,
            "texGroup": tex_group,
            "texIndex": tex_index,
            "textured": uv_data is not None and (mask < 0 or bool(mask & 1)),
            "template": mat_template.get(mat_idx),
            "template_full": mat_template_full.get(mat_idx),
            "strips": strips,
        })
    return sfcs


def collect_export_objs(use_selection, layout="kb2"):
    """(objs, materials, subfile_template) for build_xvi / build_tim2_subfiles.
    The template comes from the exported nodes only (never from unrelated
    objects elsewhere in the scene). With layout "kb3", an OBJ whose raw
    rotation was stashed at import (popup-headlight degree angles the
    parser drops, see xvi.py) gets that rotation back verbatim.

    OBJ structure mirrors the source file layout: one OBJ per EMPTY (plus
    meshes with no EMPTY parent), with mesh children of an EMPTY merged
    into that EMPTY's OBJ as SFCs (their local transforms baked in), and
    geometry-less leaf empties preserved. Identity empties with a single
    child at the front (the filename root created on import) are dropped.
    """
    import bpy
    from mathutils import Matrix
    from math import radians

    if use_selection:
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
        if id(obj) in seen or obj.type not in ('MESH', 'EMPTY'):
            return
        seen.add(id(obj))
        if obj.parent:
            visit(obj.parent)
        nodes.append(obj)

    for root in roots:
        visit(root)

    # Before the identity-root drop below can remove the import root.
    template = None
    for node in nodes:
        value = node.get("xvi_sub_template")
        if value:
            template = str(value)
            break

    # Drop the importer's synthetic root empty (flagged at import; it can
    # have several children when the source model has multiple top-level
    # OBJs). Keep the old single-child identity-root heuristic for scenes
    # imported by older addon versions.
    while nodes and nodes[0].type == 'EMPTY' and nodes[0].get("xvi_import_root"):
        nodes.pop(0)
    identity = Matrix.Identity(4)
    while len(nodes) > 1 and nodes[0].type == 'EMPTY' \
            and nodes[0].matrix_local == identity:
        if sum(1 for o in nodes if o.parent is nodes[0]) != 1:
            break
        nodes.pop(0)

    conv = Matrix.Rotation(radians(90), 4, 'X')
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
            if value > max_id:
                max_id = value
    next_id = max_id + 1
    index_of = {}
    by_node = {}
    objs = []
    materials = []
    for node in nodes:
        if node.type == 'MESH':
            materials.extend(node.data.materials)
        parent = node.parent
        if node.type == 'MESH' and parent is not None \
                and parent.type == 'EMPTY' and id(parent) in by_node:
            game = _game_local_matrix(node, conv)
            by_node[id(parent)]["sfcs"].extend(_mesh_sfcs(node, game, game))
            index_of[id(node)] = index_of[id(parent)]
            continue
        game = _game_local_matrix(node, conv)
        trans, quat, scale = game.decompose()
        rotation = tuple(quat.to_euler('XYZ'))
        if layout == "kb3":
            raw = node.get("xmdl_raw_rotation")
            if raw:
                rotation = tuple(
                    struct.unpack("<f", struct.pack("<I", int(h, 16)))[0]
                    for h in str(raw).split(","))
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
            "sfcs": _mesh_sfcs(node, game) if node.type == 'MESH' else [],
        }
        by_node[id(node)] = entry
        index_of[id(node)] = len(objs)
        objs.append(entry)
    return objs, materials, template


def _encode_image_picture(img):
    """Encode one Blender image as a TIM2 picture segment, reusing its
    source format/header words when the size still matches."""
    from array import array
    from .tim2 import PSM_T8, encode_picture

    w, h = img.size
    if not w or not h:
        return encode_picture(1, 1, b"\x00\x00\x00\xff", PSM_T8)
    buf = array('f', bytes(4 * w * h * 4))
    img.pixels.foreach_get(buf)
    flat = bytes(round(min(1.0, max(0.0, v)) * 255) for v in buf)
    # Blender image row 0 is the bottom row; TIM2 row 0 is the top row.
    row = w * 4
    rgba = b"".join(flat[y * row:(y + 1) * row] for y in range(h - 1, -1, -1))
    psm = getattr(img, "xmdl_psm", -1)
    if psm is None or psm < 0:
        psm = PSM_T8
    tex0 = None
    if img.get("xmdl_pic_w") == w and img.get("xmdl_pic_h") == h:
        raw_tex0 = img.get("xmdl_tex0")
        try:
            tex0 = int(raw_tex0, 16) if isinstance(raw_tex0, str) else int(raw_tex0)
        except (TypeError, ValueError):
            tex0 = None
    if not isinstance(tex0, int) or not 0 <= tex0 < 1 << 64:
        tex0 = None
    try:
        return encode_picture(w, h, rgba, psm, tex0=tex0)
    except ValueError:
        return encode_picture(w, h, rgba, PSM_T8)


def build_tim2_subfiles(materials, objs, layout="kb2"):
    """Texture subfiles for a .dat container, pictures ordered by texture
    index with dummy fills so indices stay aligned.

    KB2/RBC1: one TIM2 file per texture group (ordinal), plus a trailing
    16-byte empty subfile as in retail car containers.
    KB1: one TIM2 file per group 1..max (group = ordinal+1), no trailing
    empty subfile.
    KB3: a single bare picture-stream subfile (no TIM2 global header,
    group is always 0), pictures chained by total size.
    """
    from .tim2 import PSM_T8, encode_picture, encode_tim2

    wanted = {}
    for mat in materials:
        if not mat or not getattr(mat, "node_tree", None):
            continue
        for node in mat.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image is not None:
                g = _material_tex_prop(mat, "xmdl_tex_group")
                i = _material_tex_prop(mat, "xmdl_tex_index")
                sg, si = _sanitize_tex_slot(g, i)
                if (sg, si) != (g, i):
                    print("xvi export: texture slot (%d, %d) on material %r "
                          "out of range, clamped to (%d, %d)" % (g, i, mat.name, sg, si))
                wanted.setdefault((sg, si), node.image)
                break
    dummy = encode_picture(1, 1, b"\x00\x00\x00\xff", PSM_T8)
    if layout == "kb3":
        idxs = set()
        for o in objs:
            for s in o["sfcs"]:
                idxs.add(_sanitize_tex_slot(s["texGroup"], s["texIndex"])[1])
        wanted_idx = {}
        for (g, i), img in wanted.items():
            if g == 1:
                wanted_idx.setdefault(i, img)
            elif g != 0:
                print("xvi export: KB3 target ignores texture group %d "
                      "(bare picture stream is group 1)" % g)
            idxs.add(i)
        if not idxs:
            return []
        pics = []
        for i in range(max(idxs) + 1):
            img = wanted_idx.get(i)
            pics.append(_encode_image_picture(img) if img is not None else dummy)
        return [b"".join(pics)]
    if layout == "txr3":
        # TXR3 car dats carry one TIM2 subfile; SFC texture group is
        # always 0 and the index is the global picture index.
        idxs = set()
        for o in objs:
            for s in o["sfcs"]:
                sg, si = _sanitize_tex_slot(s["texGroup"], s["texIndex"])
                if sg != 0:
                    print("xvi export: TXR3 target ignores texture group %d "
                          "(single TIM2, group always 0)" % sg)
                idxs.add(si)
        wanted_idx = {}
        for (g, i), img in wanted.items():
            if g == 0:
                wanted_idx.setdefault(i, img)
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
    for g, i in wanted:
        groups.setdefault(g, set()).add(i)
    if not groups:
        return []
    if layout == "kb1":
        # KB1 registers TIM2 subfiles at group = ordinal+1 (group 0 is
        # never assigned from the car dat), and retail containers have
        # no trailing zero subfile. One TIM2 per group 1..max, in order.
        subs = []
        for g in range(1, max(groups) + 1):
            idxs = groups.get(g, set())
            pics = []
            for i in range(max(idxs) + 1 if idxs else 1):
                img = wanted.get((g, i))
                pics.append(_encode_image_picture(img) if img is not None else dummy)
            subs.append(encode_tim2(pics))
        return subs
    subs = []
    for g in range(max(groups) + 1):
        idxs = groups.get(g, set())
        pics = []
        for i in range(max(idxs) + 1 if idxs else 1):
            img = wanted.get((g, i))
            pics.append(_encode_image_picture(img) if img is not None else dummy)
        subs.append(encode_tim2(pics))
    subs.append(b"\x00" * 16)
    return subs


def _wrap_with_template(model_data, tex_subs, template):
    """Rebuild a .dat container following the source subfile template
    stashed at import ("xvi_sub_template" custom property): "M" = model,
    "T" = next texture subfile, "X<hex>" = exotic subfile verbatim
    (Racing Battle car dats carry 112-byte tables between the model and
    its TIM2s; their semantics are unknown, so they round-trip as-is).
    Leftover texture subfiles go before a trailing all-zero exotic slot,
    matching the retail trailing empty subfile."""
    from .container import build_container
    if not template:
        return build_container([model_data] + tex_subs)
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
    return build_container(slots)


def export_xvi_data(filepath, use_selection, wrap_dat, target="KB2"):
    import bpy
    layout = target.lower()
    objs, materials, template = collect_export_objs(use_selection, layout)
    if not objs:
        raise RuntimeError("Nothing to export: no mesh objects found")
    data = build_xvi(objs, layout)
    if wrap_dat:
        data = _wrap_with_template(
            data, build_tim2_subfiles(materials, objs, layout), template)
    with open(filepath, 'wb') as f:
        f.write(data)
    return len(objs)

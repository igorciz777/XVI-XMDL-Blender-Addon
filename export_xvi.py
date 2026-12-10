"""Export XVI/XMDL (KB2 layout) from Blender.

Mesh objects (plus their EMPTY/MESH ancestors) become OBJ records under a
single ACT. Each material slot becomes an SFC whose triangle strips are
encoded as VU1 packets (CMD 0x68 positions, 0x64 UV, 0x6D normals, 0x6E
colours), matching the chunk layout found in Kaido Battle 2 files:
strips of at most 50 vertices, 0x6C bounding-box packet carrying the
winding sign (+/-1.0), and a 16-byte zero terminator after the last chunk.
"""

import struct

# Packet opcodes (see xvi.py XVI_chunk)
CMD_1 = 0x01
CMD_TEXCOORD_F = 0x64
CMD_POSITION = 0x68
CMD_NORMAL = 0x6D
CMD_COLOR = 0x6E
CMD_BBOX = 0x6C
CMD_END = 0x17

MAX_STRIP_VERTS = 50  # hard limit observed in every KB2 chunk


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


def encode_chunk(corners, winding=1.0):
    """corners: [(pos3, uv2|None, normal3|None, color4|None), ...]"""
    n = len(corners)
    positions = [c[0] for c in corners]
    mn = [min(p[k] for p in positions) for k in range(3)]
    mx = [max(p[k] for p in positions) for k in range(3)]
    stream = bytearray()
    _packet(stream, 0x0202, 0, CMD_1)
    _packet(stream, 0x8000, 2, CMD_BBOX,
            struct.pack("<4f3fI", mn[0], mn[1], mn[2], winding,
                        mx[0], mx[1], mx[2], 0x8000 | n))
    _packet(stream, 0x0104, 0, CMD_1)
    _packet(stream, 0x8002, n, CMD_POSITION,
            struct.pack("<%df" % (n * 3), *[v for p in positions for v in p]))
    if any(c[1] is not None for c in corners):
        _packet(stream, 0x8003, n, CMD_TEXCOORD_F,
                struct.pack("<%df" % (n * 2),
                            *[v for c in corners for v in (c[1] or (0.0, 0.0))]))
    if any(c[2] is not None for c in corners):
        payload = bytearray()
        for c in corners:
            nx, ny, nz = c[2] or (0.0, 0.0, 0.0)
            payload += struct.pack("<4h",
                                   round(max(-1.0, min(1.0, nx)) * 32767),
                                   round(max(-1.0, min(1.0, ny)) * 32767),
                                   round(max(-1.0, min(1.0, nz)) * 32767),
                                   32767)
        _packet(stream, 0x8004, n, CMD_NORMAL, bytes(payload))
    if any(c[3] is not None for c in corners):
        payload = bytearray()
        for c in corners:
            for v in (c[3] or (1.0, 1.0, 1.0, 1.0)):
                payload.append(max(0, min(255, round(v * 255))))
        _packet(stream, 0xC005, n, CMD_COLOR, bytes(payload))
    _packet(stream, 0x0000, 0, CMD_END)
    _packet(stream, 0x0404, 0, CMD_1)
    while len(stream) % 16:
        stream.append(0)
    header = struct.pack("<IIII", (16 << 24) | (len(stream) // 16), 0, 0, n)
    return header + bytes(stream)


def _bbox4(verts):
    if not verts:
        return (0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0, 1.0)
    mn = tuple(min(v[k] for v in verts) for k in range(3)) + (1.0,)
    mx = tuple(max(v[k] for v in verts) for k in range(3)) + (1.0,)
    return mn, mx


def _sfc_header(flags, tex_word, rgba, rgba2, vert_count, chunk_count,
                strip_qwords, bbox_min, bbox_max, textured):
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
    return struct.pack("<40I", *[_float_bits(w) if isinstance(w, float)
                                  else w & 0xFFFFFFFF for w in words])


def _float_bits(v):
    return struct.unpack("<I", struct.pack("<f", v))[0]


def encode_sfc(sfc):
    """sfc: {material, texGroup, texIndex, textured, strips}
    strips are lists of corners (see encode_chunk)."""
    chunks = []
    vert_count = 0
    all_pos = []
    for strip, flipped in sfc["strips"]:
        vert_count += len(strip)
        all_pos += [c[0] for c in strip]
        chunks.append(encode_chunk(strip, -1.0 if flipped else 1.0))
    strip_data = b"".join(chunks) + b"\x00" * 16  # terminator qword
    bbox_min, bbox_max = _bbox4(all_pos)
    flags = 0x404A3 if sfc["textured"] else 0x11
    tex_word = ((sfc["texIndex"] & 0xFFFF) << 16) | ((sfc["texGroup"] & 0xFF) << 8)
    header = _sfc_header(flags, tex_word, sfc["material"], (0.0, 0.0, 0.0, 1.0),
                         vert_count, len(chunks), len(strip_data) // 16,
                         bbox_min, bbox_max, sfc["textured"])
    return header + strip_data


def encode_obj(obj):
    """obj: {parent (index or -1), translation, rotation, scale, sfcs}"""
    has_parent = obj["parent"] >= 0
    geo = len(obj["sfcs"]) > 0
    flags = (0x30 if geo else 0) | (1 if has_parent else 0)
    word3 = (3 if geo else 0) | (0x10000 if has_parent else 0)
    words = [flags, 0, 0, word3, obj["parent"] if has_parent else 0, 0, 0, 0]
    words += list(obj["translation"]) + [1.0]
    words += list(obj["rotation"]) + [0]
    words += list(obj["scale"]) + [_float_bits(1.0)]
    out = bytearray(struct.pack("<20I", *[w if isinstance(w, int) else _float_bits(w)
                                          for w in words]))
    if geo:
        all_pos = [c[0] for sfc in obj["sfcs"] for strip, _ in sfc["strips"] for c in strip]
        mn, mx = _bbox4(all_pos)
        out += struct.pack("<4I", 0, 0, 0, len(obj["sfcs"]))
        out += struct.pack("<4f", *mn) + struct.pack("<4f", *mx)
        for sfc in obj["sfcs"]:
            out += encode_sfc(sfc)
    return bytes(out)


def build_xvi(objs):
    """objs: list of dicts for encode_obj. Returns complete .xvi bytes."""
    count = len(objs)
    unk_words = list(range(count + 1))
    while len(unk_words) % 4:
        unk_words.append(count)
    unk = b"".join(struct.pack("<I", w) for w in unk_words)
    header = b"0IVX00.1" + b"\x00" * 8 + b"LDMX00.2MRON00.2"
    header += struct.pack("<IIII", 1, count, 0, len(unk))
    act = struct.pack("<12I", 1, 0, 0, 0, count, 0, 1, 0, 0, 0, 0, len(unk))
    body = b"".join(encode_obj(o) for o in objs)
    return header + unk + act + body + b"\x00" * 16


# ---------------------------------------------------------------------------
# Blender glue

def _game_local_matrix(obj, conv):
    from mathutils import Matrix
    if obj.type == 'MESH':
        return conv.inverted() @ obj.matrix_local
    return conv.inverted() @ obj.matrix_local @ conv


def _corner_normals(mesh):
    """Per-loop normals if custom normals are present, else None."""
    try:
        attr = mesh.attributes.get("custom_normal") if hasattr(mesh, "attributes") else None
        if attr is not None:
            return [tuple(d.vector) for d in attr.data]
    except Exception:
        pass
    if hasattr(mesh, "loop_normals"):
        try:
            return [tuple(n) for n in mesh.loop_normals]
        except Exception:
            pass
    return None


def _mesh_sfcs(obj, game_matrix):
    import bpy
    mesh = obj.data
    mesh.calc_loop_triangles()
    uv_data = mesh.uv_layers.active.data if mesh.uv_layers.active else None
    loop_normals = _corner_normals(mesh)
    rot = game_matrix.to_3x3()

    def xform_normal(n):
        from mathutils import Vector
        v = rot @ Vector(n)
        length = v.length
        return tuple(v / length) if length > 1e-9 else (0.0, 0.0, 0.0)

    color_attr = None
    if hasattr(mesh, "color_attributes") and mesh.color_attributes.active_color:
        color_attr = mesh.color_attributes.active_color

    corner_index = {}
    corners = []

    def corner(loop_i):
        loop = mesh.loops[loop_i]
        vi = loop.vertex_index
        n = loop_normals[loop_i] if loop_normals else tuple(mesh.vertices[vi].normal)
        uv = None
        if uv_data:
            u, v = uv_data[loop_i].uv
            uv = (u, 1.0 - v)
        color = None
        if color_attr:
            entry = color_attr.data[loop_i if color_attr.domain == 'CORNER' else vi]
            color = tuple(entry.color)
        key = (vi, uv, tuple(round(x, 5) for x in n), color)
        idx = corner_index.get(key)
        if idx is None:
            idx = len(corners)
            corner_index[key] = idx
            corners.append((tuple(mesh.vertices[vi].co), uv, xform_normal(n), color))
        return idx

    by_material = {}
    for tri in mesh.loop_triangles:
        tris = by_material.setdefault(tri.material_index, [])
        tris.append((corner(tri.loops[0]), corner(tri.loops[1]), corner(tri.loops[2])))

    sfcs = []
    for mat_idx, tris in by_material.items():
        material = mesh.materials[mat_idx] if mat_idx < len(mesh.materials) else None
        rgba = (0.8, 0.8, 0.8, 1.0)
        tex_group = tex_index = 0
        if material:
            tex_group = int(material.get("xmdl_tex_group", 0))
            tex_index = int(material.get("xmdl_tex_index", 0))
            if material.use_nodes and "Principled BSDF" in material.node_tree.nodes:
                rgba = tuple(material.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value)
        strips = [([corners[i] for i in strip], flipped)
                  for strip, flipped in stripify(tris)]
        sfcs.append({
            "material": rgba,
            "texGroup": tex_group,
            "texIndex": tex_index,
            "textured": uv_data is not None,
            "strips": strips,
        })
    return sfcs


def collect_export_objs(use_selection):
    import bpy
    from mathutils import Matrix
    from math import radians

    if use_selection:
        meshes = []

        def collect(obj):
            if obj.type == 'MESH':
                meshes.append(obj)
            for child in obj.children:
                collect(child)

        for obj in bpy.context.selected_objects:
            collect(obj)
    else:
        meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    nodes = []
    seen = set()

    def visit(obj):
        if id(obj) in seen or obj.type not in ('MESH', 'EMPTY'):
            return
        seen.add(id(obj))
        if obj.parent:
            visit(obj.parent)
        nodes.append(obj)

    for mesh_obj in meshes:
        visit(mesh_obj)

    conv = Matrix.Rotation(radians(90), 4, 'X')
    index_of = {id(o): i for i, o in enumerate(nodes)}
    objs = []
    for obj in nodes:
        game = _game_local_matrix(obj, conv)
        trans, quat, scale = game.decompose()
        parent = index_of.get(id(obj.parent), -1) if obj.parent else -1
        if parent == index_of[id(obj)]:
            parent = -1
        objs.append({
            "parent": parent,
            "translation": tuple(trans),
            "rotation": tuple(quat.to_euler('XYZ')),
            "scale": tuple(scale),
            "sfcs": _mesh_sfcs(obj, game) if obj.type == 'MESH' else [],
        })
    return objs


def export_xvi_data(filepath, use_selection, wrap_dat):
    from .container import build_container
    objs = collect_export_objs(use_selection)
    if not objs:
        raise RuntimeError("Nothing to export: no mesh objects found")
    data = build_xvi(objs)
    if wrap_dat:
        data = build_container([data])
    with open(filepath, 'wb') as f:
        f.write(data)
    return len(objs)

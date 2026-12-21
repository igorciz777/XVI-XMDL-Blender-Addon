import io
import os
import struct
from math import radians

import bpy
import bmesh
from mathutils import Euler, Matrix, Vector

from .container import parse_container, resolve_track_banks, track_texture_refs
from .mdl import MDL
from .tim2 import clamp_u_transform, clamp_v_transform, decode_pictures, gs_uv_transform, is_picture_stream, picture_headers_any
from .utilities.binary_reader import BinaryReader
from .xvi import XVI


def _new_empty(name):
    """Empty object linked to the scene collection. Data-API creation
    instead of bpy.ops.object.empty_add: no selection/active-object or
    undo side effects, and it works in background mode."""
    obj = bpy.data.objects.new(name, None)
    obj.empty_display_type = 'PLAIN_AXES'
    obj.empty_display_size = 0.1
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _clear_scene():
    # list() copies: removing while iterating a bpy.data collection skips
    # entries (or errors), so snapshot first.
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for material in list(bpy.data.materials):
        bpy.data.materials.remove(material)
    for texture in list(bpy.data.textures):
        bpy.data.textures.remove(texture)
    for image in list(bpy.data.images):
        bpy.data.images.remove(image)


def make_image(decoded, name):
    width, height, rgba = decoded
    image = bpy.data.images.get(name)
    if not image:
        image = bpy.data.images.new(name, width, height, alpha=True)
    # Blender image row 0 is the bottom row; TIM2 row 0 is the top row.
    row = width * 4
    flipped = b"".join(rgba[y * row:(y + 1) * row] for y in range(height - 1, -1, -1))
    import array
    image.pixels.foreach_set(array.array("f", (b / 255.0 for b in flipped)))
    image.update()
    # Remember whether any pixel is actually transparent, so material
    # creation can link texture alpha only when it matters.
    _alpha_vals = set(rgba[3::4])
    image["xmdl_has_alpha"] = bool(_alpha_vals) and min(_alpha_vals) < 255
    return image


def make_tim2_images(data_bytes, name):
    """One Blender image per TIM2 picture (index-aligned, None entries kept).
    Handles both TIM2 files and KB3 bare picture streams."""
    pics = decode_pictures(data_bytes)
    if not pics:
        print("Unsupported TIM2 file:", name)
    images = []
    for pi, pic in enumerate(pics):
        if pic:
            images.append(make_image(pic, "%s_p%d" % (name, pi)))
        else:
            print("Unsupported TIM2 picture %d in %s" % (pi, name))
            images.append(None)
    return images


def _stash_tim2_props(images, data_bytes):
    """Record each picture's GS format and TEX0 on its image, so export can
    re-encode the picture in its original format. TEX0 rides in a custom
    property (the game reallocates TBP0/CBP on load, so this is fidelity,
    not a requirement); TEX1/GS words are constant across Genki files and
    are synthesized by the encoder instead of stashed."""
    for img, hdr in zip(images, picture_headers_any(data_bytes)):
        if not img:
            continue
        img.xmdl_psm = hdr["psm"]
        # TEX0 as a hex string: Blender custom-property ints are C int
        # (32-bit) and overflow on real TEX0 values (~1e13). Export parses
        # the string back (and still accepts legacy int values).
        img["xmdl_tex0"] = "%016x" % hdr["tex0"]
        img["xmdl_pic_w"] = hdr["width"]
        img["xmdl_pic_h"] = hdr["height"]


def _obj_game_matrix(info):
    trans = info["translation"][:3]
    rot = info["rotation"]
    scale = info["scale"]
    return (Matrix.Translation(trans)
            @ Euler(rot, 'XYZ').to_matrix().to_4x4()
            @ Matrix.Diagonal((scale[0], scale[1], scale[2], 1.0)))


def build_xvi(data, filename, textures=None, name_prefix=""):
    textures = textures or {}
    # Blender objects are rotated +90 deg about X relative to game space
    # (see the mesh objects below); OBJ local matrices are conjugated by
    # the same rotation so the parent chain matches the engine's.
    conv = Matrix.Rotation(radians(90), 4, 'X')

    parent = _new_empty(filename)
    # Synthetic import root only groups the file's OBJ empties; export drops
    # it (models may have several top-level OBJs, so it cannot be inferred
    # from the child count alone).
    parent["xvi_import_root"] = True

    empties = []
    for mesh_xvi in range(len(data.positions)):  # len(data.positions)

        empty = _new_empty(name_prefix + "mesh_" + str(mesh_xvi))
        empty.parent = parent
        empties.append(empty)

        info = data.objInfo[mesh_xvi] if getattr(data, "objInfo", None) else None
        if info:
            # User OBJ id (word at +0x4) is looked up by the game (getUserOBJ);
            # stash it so export keeps each car part's lookup id.
            empty["xmdl_obj_id"] = int(info.get("id", 0))
            local = conv @ _obj_game_matrix(info) @ conv.inverted()
            loc, quat, scl = local.decompose()
            empty.location = loc
            empty.rotation_euler = quat.to_euler()
            empty.scale = scl
            # Parser dropped implausible rotation components (KB3 popup
            # degree angles); stash the raw floats (hex, like xmdl_tex0)
            # so a KB3 export restores them instead of writing zeros.
            raw_rot = info.get("rotationRaw")
            if raw_rot and tuple(raw_rot) != tuple(info["rotation"]):
                empty["xmdl_raw_rotation"] = ",".join(
                    "%08x" % struct.unpack("<I", struct.pack("<f", r))[0]
                    for r in raw_rot)

    for mesh_xvi, info in enumerate(getattr(data, "objInfo", []) or []):
        if info.get("hasParent"):
            p = info.get("parent", 0)
            if 0 <= p < len(empties) and p != mesh_xvi:
                empties[mesh_xvi].parent = empties[p]

    for mesh_xvi in range(len(data.positions)):  # len(data.positions)
        empty = empties[mesh_xvi]

        meshPositions = data.positions[mesh_xvi]
        meshTexCoords = data.texCoords[mesh_xvi]
        meshTexCoords2 = data.texCoords2[mesh_xvi]
        meshNormals = data.normals[mesh_xvi]
        meshNormalsW = data.normalsW[mesh_xvi] if getattr(data, "normalsW", None) else []
        meshColors = data.colors[mesh_xvi] if getattr(data, "colors", None) else []
        meshFaces = data.faces[mesh_xvi]
        meshMaterials = data.materials[mesh_xvi]
        meshSfcInfo = data.sfcInfo[mesh_xvi] if getattr(data, "sfcInfo", None) else []

        for submesh in range(len(meshPositions)):  # len(meshPositions)

            mesh = bpy.data.meshes.new(str(empty.name + "_" + str(submesh)))
            obj = bpy.data.objects.new(str(empty.name + "_" + str(submesh)), mesh)
            obj.rotation_euler = (radians(90), 0, 0)

            bpy.context.scene.collection.objects.link(obj)

            obj.parent = empty

            subMeshPositions = meshPositions[submesh]
            subMeshTexCoords = meshTexCoords[submesh]
            subMeshTexCoords2 = meshTexCoords2[submesh]
            subMeshNormals = meshNormals[submesh]
            subMeshNormalsW = meshNormalsW[submesh] if submesh < len(meshNormalsW) else []
            subMeshColors = meshColors[submesh] if submesh < len(meshColors) else []
            subMeshFaces = meshFaces[submesh]
            subMeshMaterial = meshMaterials[submesh]
            subMeshSfc = meshSfcInfo[submesh] if submesh < len(meshSfcInfo) else None

            vertexList = {}
            normals = []

            bm = bmesh.new()
            bm.from_mesh(mesh)

            for j in range(len(subMeshPositions)):

                vertex = bm.verts.new(subMeshPositions[j])

                if subMeshNormals != []:
                    vertex.normal = subMeshNormals[j]
                    normals.append(subMeshNormals[j])

                vertex.index = j

                vertexList[j] = vertex

            for j in range(len(subMeshFaces)):
                try:
                    face = bm.faces.new([vertexList[subMeshFaces[j][0]], vertexList[subMeshFaces[j][1]],
                                         vertexList[subMeshFaces[j][2]]])
                    face.smooth = True
                except:
                    pass

            # Set uv. File UVs are normalized to the pow2 GS buffer, not
            # the picture (see tim2.gs_uv_transform); rescale to picture
            # space for textured SFCs whose image is in the container.
            uv_sx, uv_sy, uv_ox, uv_oy = 1.0, 1.0, 0.0, 0.0
            uv_clamped = False
            uv_clampu = None
            if subMeshSfc is not None and subMeshSfc.get("textured"):
                _img = textures.get((subMeshSfc["texGroup"], subMeshSfc["texIndex"]))
                if _img is not None and _img.size[0] and _img.size[1]:
                    _tex0 = _img.get("xmdl_tex0")
                    try:
                        _tex0 = int(_tex0, 16) if isinstance(_tex0, str) else int(_tex0 or 0)
                    except (TypeError, ValueError):
                        _tex0 = 0
                    uv_sx, uv_sy, uv_ox, uv_oy = gs_uv_transform(
                        _tex0, _img.size[0], _img.size[1])
                    # Per-SFC GS CLAMP window (words 20/21) overrides the
                    # V transform when its height equals the picture
                    # height (TXR3 light parts; see tim2.clamp_v_transform).
                    _words = subMeshSfc.get("headerWords") or []
                    if len(_words) >= 22 and not subMeshSfc.get("isKb3"):
                        _clamp = clamp_v_transform(_words[20], _words[21], _img.size[1])
                        if _clamp is not None:
                            uv_sy, uv_oy = _clamp
                            uv_clamped = True
                        uv_clampu = clamp_u_transform(
                            _words[20], _words[21], _img.size[0])
                        if uv_clampu is not None:
                            uv_sx, uv_ox = uv_clampu
            for f in bm.faces:
                uv_layer1 = bm.loops.layers.uv.verify()
                for l in f.loops:
                    l[uv_layer1].uv = [(subMeshTexCoords[l.vert.index][0] - uv_ox) * uv_sx,
                                       1 - (subMeshTexCoords[l.vert.index][1] - uv_oy) * uv_sy]

            bm.to_mesh(mesh)
            bm.free()

            if normals and any(any(abs(c) > 1e-6 for c in n) for n in normals):
                clean = [Vector((n[0], n[1], n[2])) if not hasattr(n, "x") else n for n in normals]
                clean = [n.normalized() if n.length > 1e-6 else Vector((0, 0, 1)) for n in clean]
                mesh.normals_split_custom_set_from_vertices(clean)

            if subMeshColors and len(subMeshColors) == len(subMeshPositions) \
                    and hasattr(mesh, "color_attributes"):
                layer = mesh.color_attributes.new(name="Col", type='BYTE_COLOR', domain='POINT')
                for vi, col in enumerate(subMeshColors):
                    layer.data[vi].color = col

            # 4th short of each 0x6D normal (per-vertex scalar, 32767 in most
            # files; e.g. 4096/2048 in some). Preserve when it is not the
            # default so export writes the original value back.
            if len(subMeshNormalsW) == len(subMeshPositions) \
                    and any(w != 32767 for w in subMeshNormalsW) \
                    and hasattr(mesh, "attributes"):
                attr = mesh.attributes.new(name="xmdl_nw", type='INT', domain='POINT')
                for vi, w in enumerate(subMeshNormalsW):
                    attr.data[vi].value = int(w)

            material = bpy.data.materials.get(empty.name + "_" + str(submesh))
            if not material:
                material = bpy.data.materials.new(empty.name + "_" + str(submesh))

                # Blender 5.0+: materials.new() creates a node tree with a
                # Principled BSDF; material.use_nodes is deprecated/no-op.
                bsdf = None
                if material.node_tree:
                    bsdf = next((n for n in material.node_tree.nodes
                                 if n.type == 'BSDF_PRINCIPLED'), None)
                if bsdf:
                    bsdf.inputs['Base Color'].default_value = (
                        subMeshMaterial[0], subMeshMaterial[1], subMeshMaterial[2], subMeshMaterial[3])
                    # SFC alpha as the Alpha default (a texture-alpha link
                    # below overrides it when the picture has transparency).
                    bsdf.inputs['Alpha'].default_value = max(
                        0.0, min(1.0, subMeshMaterial[3]))

                if subMeshSfc:
                    material.xmdl_tex_group = subMeshSfc["texGroup"]
                    material.xmdl_tex_index = subMeshSfc["texIndex"]
                    if uv_clamped:
                        # Export inverts this per-SFC CLAMP V transform.
                        material["xmdl_uv_sy"] = uv_sy
                        material["xmdl_uv_oy"] = uv_oy
                    if uv_clampu is not None:
                        material["xmdl_uv_sx"] = uv_sx
                        material["xmdl_uv_ox"] = uv_ox
                    image = textures.get((subMeshSfc["texGroup"], subMeshSfc["texIndex"])) \
                        if subMeshSfc.get("textured", bool(subMeshSfc["flags"] & 0x20)) else None
                    if image and bsdf:
                        tex_node = material.node_tree.nodes.new('ShaderNodeTexImage')
                        tex_node.image = image
                        material.node_tree.links.new(bsdf.inputs['Base Color'], tex_node.outputs['Color'])
                        # Wire texture alpha only when the SFC enables
                        # the GS alpha test (gsTest at SFC word22, ATE =
                        # bit0; 160-byte headers). Materials with ATE off
                        # (e.g. Haruna road pic98, whose palette alphas
                        # are a graded ramp) render opaque in-game.
                        alpha_test = True
                        if not subMeshSfc.get("isKb3"):
                            _words = subMeshSfc.get("headerWords") or []
                            if len(_words) > 22:
                                alpha_test = bool(_words[22] & 1)
                        if image.get("xmdl_has_alpha") and alpha_test:
                            material.node_tree.links.new(bsdf.inputs['Alpha'], tex_node.outputs['Alpha'])

            # Remember which attribute packets the source chunks carried and
            # the SFC header template words, for a 1:1 export. The parser now
            # records the exact VIF packet presence per chunk (packetMask);
            # the value heuristics are kept as a fallback for old data.
            if subMeshSfc is not None:
                mask = subMeshSfc.get("packetMask")
                if mask is None:
                    mask = 0
                    if any(len(uv) == 2 for uv in subMeshTexCoords):
                        mask |= 1
                    if any(any(abs(c) > 1e-6 for c in n) for n in subMeshNormals):
                        mask |= 2
                    if any(list(c) != [1, 1, 1, 1] for c in subMeshColors):
                        mask |= 4
                material.xmdl_packet_mask = mask
                words = subMeshSfc.get("headerWords")
                if words:
                    template = (
                        words[0], words[1], words[15], words[16], words[18],
                        words[20], words[21], words[22], words[26])
                    if all(w <= 0x7FFFFFFF for w in template):
                        material.xmdl_sfc_template = template
                    if len(words) >= 40:
                        full = list(words[:44])
                        if len(full) < 44:
                            full += [0] * (44 - len(full))
                        # IntVectorProperty elements are signed 32-bit; store
                        # high-bit words (negative floats, word31 etc) as
                        # two's-complement signed values.
                        signed = tuple(
                            w - 0x100000000 if w >= 0x80000000 else w
                            for w in full)
                        material.xmdl_sfc_words = signed[:32]
                        material.xmdl_sfc_words_b = signed[32:]

            mesh.materials.append(material)


def build_mdl(data, filename):
    parent = _new_empty(filename)
    parent.rotation_euler = (radians(90), 0, 0)

    for mesh_xvi in range(len(data.positions)):  # len(data.positions)

        empty = _new_empty("mesh_" + str(mesh_xvi))

        empty.parent = parent

        meshPositions = data.positions[mesh_xvi]

        meshTexCoords = data.texCoords[mesh_xvi]
        meshTexCoords2 = data.texCoords2[mesh_xvi]

        meshTexCoordsNoScale = data.texCoordsNoScale[mesh_xvi]
        meshTexCoordsXScaled = data.texCoordsXScaled[mesh_xvi]
        meshTexCoordsYScaled = data.texCoordsYScaled[mesh_xvi]
        meshTexCoordsXYScaled = data.texCoordsXYScaled[mesh_xvi]

        meshNormals = data.normals[mesh_xvi]
        meshFaces = data.faces[mesh_xvi]

        mesh = bpy.data.meshes.new(str(empty.name))
        obj = bpy.data.objects.new(str(empty.name), mesh)

        bpy.context.scene.collection.objects.link(obj)

        obj.parent = empty

        vertexList = {}
        facesList = []
        normals = []

        bm = bmesh.new()
        bm.from_mesh(mesh)

        if meshTexCoords != []:
            uv_layer1 = bm.loops.layers.uv.new()

        if meshTexCoords2 != []:
            uv_layer2 = bm.loops.layers.uv.new()

        if meshTexCoordsNoScale != []:
            uv_layer3 = bm.loops.layers.uv.new()

        if meshTexCoordsXScaled != []:
            uv_layer4 = bm.loops.layers.uv.new()

        if meshTexCoordsYScaled != []:
            uv_layer5 = bm.loops.layers.uv.new()

        if meshTexCoordsXYScaled != []:
            uv_layer6 = bm.loops.layers.uv.new()

        for j in range(len(meshPositions)):

            vertex = bm.verts.new(meshPositions[j])

            if meshNormals:
                if meshNormals[j] is not None:
                    vertex.normal = meshNormals[j]
                    normals.append(meshNormals[j])

            vertex.index = j

            vertexList[j] = vertex

        # Set faces
        for j in range(len(meshFaces)):
            try:
                face = bm.faces.new(
                    [vertexList[meshFaces[j][0]], vertexList[meshFaces[j][1]], vertexList[meshFaces[j][2]]])
                face.smooth = True
            except:
                for Face in facesList:
                    if {vertexList[meshFaces[j][0]], vertexList[meshFaces[j][1]], vertexList[meshFaces[j][2]]} == set(Face[1]):
                        face = Face[0].copy(verts=False, edges=True)
                        face.normal_flip()
                        face.smooth = True
                        break

            facesList.append(
                [face, [vertexList[meshFaces[j][0]], vertexList[meshFaces[j][1]], vertexList[meshFaces[j][2]]]])

        # Set uv
        if meshTexCoords != []:
            for f in bm.faces:
                # uv_layer1 = bm.loops.layers.uv.verify()
                for l in f.loops:
                    l[uv_layer1].uv = [meshTexCoords[l.vert.index][0], 1 - meshTexCoords[l.vert.index][1]]

        if meshTexCoords2 != []:
            for f in bm.faces:
                # uv_layer2 = bm.loops.layers.uv.verify()
                for l in f.loops:
                    l[uv_layer2].uv = [meshTexCoords2[l.vert.index][0], 1 - meshTexCoords2[l.vert.index][1]]

        if meshTexCoordsNoScale != []:
            for f in bm.faces:
                for l in f.loops:
                    l[uv_layer3].uv = [meshTexCoordsNoScale[l.vert.index][0], 1 - meshTexCoordsNoScale[l.vert.index][1]]

        if meshTexCoordsXScaled != []:
            for f in bm.faces:
                for l in f.loops:
                    l[uv_layer4].uv = [meshTexCoordsXScaled[l.vert.index][0], 1 - meshTexCoordsXScaled[l.vert.index][1]]

        if meshTexCoordsYScaled != []:
            for f in bm.faces:
                for l in f.loops:
                    l[uv_layer5].uv = [meshTexCoordsYScaled[l.vert.index][0], 1 - meshTexCoordsYScaled[l.vert.index][1]]

        if meshTexCoordsXYScaled != []:
            for f in bm.faces:
                for l in f.loops:
                    l[uv_layer6].uv = [meshTexCoordsXYScaled[l.vert.index][0],
                                       1 - meshTexCoordsXYScaled[l.vert.index][1]]

        bm.to_mesh(mesh)
        bm.free()

        if normals:
            mesh.normals_split_custom_set_from_vertices(normals)

        material = bpy.data.materials.get(str(data.xvi_header.materials[mesh_xvi]))
        if not material:
            material = bpy.data.materials.new(str(data.xvi_header.materials[mesh_xvi]))

        mesh.materials.append(material)


def import_container(raw, filename, game_face_generation, lod="BOTH"):
    """KB2/KB1/RBC1/KB3 .dat container: import every 0IVX model subfile,
    decode TIM2 subfiles to images (one per picture), and link them to
    materials by SFC texture group/index. Group registration differs by
    game (see container.texture_group_mode): KB2/RBC1 use the TIM2
    ordinal (0-based, plus a cumulative (0, global index) fallback for
    course-style containers); KB1 uses ordinal+1 with group 0 left
    unregistered (colour only); KB3 bare picture streams are group 1."""
    import io
    from .container import texture_group_mode
    subs = parse_container(raw) or []
    # Parse models first so the texture-group mode can be detected from
    # the SFC group range before registering any images.
    models = []
    max_group = 0
    for si, sub in enumerate(subs):
        if sub[:4] == b"0IVX":
            xvi = XVI(BinaryReader(io.BytesIO(sub)), game_face_generation)
            models.append((si, xvi))
            for mm in xvi.sfcInfo:
                for sf in mm:
                    if sf["textured"]:
                        max_group = max(max_group, sf["texGroup"])
    has_bare = any(s[:4] != b"TIM2" and is_picture_stream(s) for s in subs)
    mode = "bare" if has_bare else texture_group_mode(subs, max_group)
    textures = {}
    tim2_ordinal = 0
    cumulative = 0
    for si, sub in enumerate(subs):
        if sub[:4] == b"TIM2" or is_picture_stream(sub):
            tim2_images = make_tim2_images(sub, "%s_sub%d" % (filename, si))
            _stash_tim2_props(tim2_images, sub)
            # KB3 bare picture streams are texture group 1 (the car's own
            # pictures); group 0 references shared/boot textures that are
            # not in the container, so no (0, ...) fallback is registered
            # for them (their parts keep material colour only).
            bare = sub[:4] != b"TIM2"
            if mode == "subfile":
                group = tim2_ordinal + 1
            else:
                group = 1 if bare else tim2_ordinal
            for pi, image in enumerate(tim2_images):
                if image:
                    textures[(group, pi)] = image
                    if not bare and mode == "ordinal":
                        textures.setdefault((0, cumulative), image)
                cumulative += 1
            tim2_ordinal += 1
    # Subfile template for a faithful wrapped export (see
    # export_xvi._wrap_with_template): exotic non-model/non-texture
    # subfiles (Racing Battle's 112-byte tables, zero pads) round-trip
    # verbatim at their original slots.
    template = ",".join(
        "M" if sub[:4] == b"0IVX"
        else "T" if (sub[:4] == b"TIM2" or is_picture_stream(sub))
        else "X" + sub.hex() for sub in subs)
    # Two-model containers are LOD pairs (KB2 track sections: first
    # model high LOD, second low LOD — verified by vertex counts and
    # identical bounding boxes); honour the LOD choice there only.
    if lod in ("HIGH", "LOW") and len(models) == 2:
        models = [models[0] if lod == "HIGH" else models[1]]
    for si, xvi in models:
        root_name = "%s_sub%d" % (filename, si)
        build_xvi(xvi, root_name, textures)
        root = bpy.data.objects.get(root_name)
        if root is not None and (",X" in template or template.startswith("X")):
            root["xvi_sub_template"] = template


def import_track(folder, first, last, clear_scene, lod="BOTH"):
    """KB2 course/track import: every section dat in the BUILD_OUT entry
    range first..last (each holds 0IVX models and no textures), with the
    texture banks resolved from texture-only dats across the range
    (banks sit a few entries before the sections and interleaved inside
    the range; positions vary per course — see
    container.resolve_track_banks). Sections are built under one root
    empty; bank pictures are decoded once and shared. KB2 strip packets
    carry no ADC joins, so face generation is never post-KB2 here.

    Each section dat holds two 0IVX models: the first is the high LOD,
    the second the low LOD of the same section (verified: first model
    always has more vertices/triangles at identical bounding box).
    lod="HIGH"/"LOW" imports only that model per section; bank
    resolution still uses references from both (banks are shared)."""
    if clear_scene:
        _clear_scene()
    if last < first:
        raise ValueError("KB2 track range %d..%d is empty" % (first, last))
    if lod not in ("BOTH", "HIGH", "LOW"):
        raise ValueError("unknown LOD %r" % (lod,))

    group_max = {}
    models = []      # (entry, sub_index, model_bytes)
    candidates = []  # (entry, sub_index, pic_count)
    bank_bytes = {}  # (entry, sub_index) -> subfile bytes
    for entry in range(max(0, first - 5), last + 1):
        path = os.path.join(folder, "%08d.dat" % entry)
        if not os.path.exists(path):
            continue
        with open(path, "rb") as f:
            subs = parse_container(f.read())
        if not subs:
            continue
        has_model = any(s[:4] == b"0IVX" for s in subs)
        if has_model and entry >= first:
            model_ord = 0
            for si, sub in enumerate(subs):
                if sub[:4] != b"0IVX":
                    continue
                want = (lod == "BOTH" or (lod == "HIGH" and model_ord == 0)
                        or (lod == "LOW" and model_ord == 1))
                model_ord += 1
                if want:
                    models.append((entry, si, sub))
                for group, index in track_texture_refs(sub):
                    if index > group_max.get(group, -1):
                        group_max[group] = index
        elif not has_model:
            for si, sub in enumerate(subs):
                if sub[:4] == b"TIM2" or is_picture_stream(sub):
                    n = len(picture_headers_any(sub))
                    if n:
                        candidates.append((entry, si, n))
                        bank_bytes[(entry, si)] = sub

    resolved = resolve_track_banks(group_max, candidates)
    print("KB2 track %d..%d lod=%s: %d section models, group maxima %s, banks %s"
          % (first, last, lod, len(models), group_max, resolved))
    textures = {}
    for group, (entry, si, _n) in sorted(resolved.items()):
        data_bytes = bank_bytes[(entry, si)]
        images = make_tim2_images(data_bytes, "trackbank_g%d_e%d" % (group, entry))
        _stash_tim2_props(images, data_bytes)
        for pi, image in enumerate(images):
            if image:
                textures[(group, pi)] = image
    for group in sorted(group_max):
        if group not in resolved:
            print("KB2 track: no bank found for texture group %d "
                  "(max index %d); those surfaces stay colour-only"
                  % (group, group_max[group]))

    suffix = "" if lod == "BOTH" else "_" + lod.lower()
    track_root = _new_empty("track_%d_%d%s" % (first, last, suffix))
    for entry, si, sub in models:
        xvi = XVI(BinaryReader(io.BytesIO(sub)), False)
        root_name = "track_%d_sub%d" % (entry, si)
        build_xvi(xvi, root_name, textures, name_prefix="t%d_%d_" % (entry, si))
        root = bpy.data.objects.get(root_name)
        if root is not None:
            root.parent = track_root
    return track_root


def main(filepath, files, clear_scene, game_face_generation, lod="BOTH"):
    import io
    if clear_scene:
        _clear_scene()

    folder = os.path.dirname(filepath)

    # Safety net: if the file browser left a name empty, use filepath directly
    # so we never try to open the containing directory.
    paths = []
    for j in files:
        name = j.name
        paths.append(os.path.join(folder, name) if name else filepath)
    if not paths:
        paths.append(filepath)

    for path_to_file in paths:
        with open(path_to_file, "rb") as f:
            raw = f.read()

        filename = os.path.basename(path_to_file)
        header = raw[:4]

        subs = parse_container(raw)
        if subs is not None and any(s[:4] in (b"0IVX", b"TIM2") for s in subs):
            import_container(raw, filename, game_face_generation, lod=lod)
        elif header == b"0IVX":
            xvi = XVI(BinaryReader(io.BytesIO(raw)), game_face_generation)
            build_xvi(xvi, filename)
        elif header == b"TIM2" or is_picture_stream(raw):
            _stash_tim2_props(make_tim2_images(raw, filename), raw)
        else:
            mdl = MDL(BinaryReader(io.BytesIO(raw)))
            build_mdl(mdl, filename)

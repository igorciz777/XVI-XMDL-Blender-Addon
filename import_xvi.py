import bpy
import bmesh

import gzip
import os
import struct

from math import *

from .xvi import *
from .mdl import *
from .Utilities import *
from .Blender import *
from .container import parse_container
from .tim2 import decode_tim2_pictures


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
    return image


def make_tim2_images(data_bytes, name):
    """One Blender image per TIM2 picture (index-aligned, None entries kept)."""
    pics = decode_tim2_pictures(data_bytes)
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


def _obj_game_matrix(info):
    from mathutils import Euler, Matrix
    trans = info["translation"][:3]
    rot = info["rotation"]
    scale = info["scale"]
    return (Matrix.Translation(trans)
            @ Euler(rot, 'XYZ').to_matrix().to_4x4()
            @ Matrix.Diagonal((scale[0], scale[1], scale[2], 1.0)))


def build_xvi(data, filename, textures=None):
    from mathutils import Matrix
    textures = textures or {}
    # Blender objects are rotated +90 deg about X relative to game space
    # (see the mesh objects below); OBJ local matrices are conjugated by
    # the same rotation so the parent chain matches the engine's.
    conv = Matrix.Rotation(radians(90), 4, 'X')

    bpy.ops.object.empty_add(type='PLAIN_AXES')
    parent = bpy.context.active_object
    parent.empty_display_size = 0.1
    parent.name = filename

    empties = []
    for mesh_xvi in range(len(data.positions)):  # len(data.positions)

        bpy.ops.object.empty_add(type='PLAIN_AXES')
        empty = bpy.context.active_object
        empty.empty_display_size = 0.1
        empty.name = "mesh_" + str(mesh_xvi)
        empty.parent = parent
        empties.append(empty)

        info = data.objInfo[mesh_xvi] if getattr(data, "objInfo", None) else None
        if info:
            local = conv @ _obj_game_matrix(info) @ conv.inverted()
            loc, quat, scl = local.decompose()
            empty.location = loc
            empty.rotation_euler = quat.to_euler()
            empty.scale = scl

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
        meshColors = data.colors[mesh_xvi] if getattr(data, "colors", None) else []
        meshFaces = data.faces[mesh_xvi]
        meshMaterials = data.materials[mesh_xvi]
        meshSfcInfo = data.sfcInfo[mesh_xvi] if getattr(data, "sfcInfo", None) else []

        for submesh in range(len(meshPositions)):  # len(meshPositions)

            mesh = bpy.data.meshes.new(str(empty.name + "_" + str(submesh)))
            obj = bpy.data.objects.new(str(empty.name + "_" + str(submesh)), mesh)
            obj.rotation_euler = (radians(90), 0, 0)

            if bpy.app.version >= (2, 80, 0):
                empty.users_collection[0].objects.link(obj)
            else:
                empty.users_collection[0].objects.link(obj)

            obj.parent = empty

            subMeshPositions = meshPositions[submesh]
            subMeshTexCoords = meshTexCoords[submesh]
            subMeshTexCoords2 = meshTexCoords2[submesh]
            subMeshNormals = meshNormals[submesh]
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

            # Set uv
            for f in bm.faces:
                uv_layer1 = bm.loops.layers.uv.verify()
                for l in f.loops:
                    l[uv_layer1].uv = [subMeshTexCoords[l.vert.index][0], 1 - subMeshTexCoords[l.vert.index][1]]

            bm.to_mesh(mesh)
            bm.free()

            #mesh.use_auto_smooth = True
            if normals and any(any(abs(c) > 1e-6 for c in n) for n in normals):
                clean = [Vector((n[0], n[1], n[2])) if not hasattr(n, "x") else n for n in normals]
                clean = [n.normalized() if n.length > 1e-6 else Vector((0, 0, 1)) for n in clean]
                mesh.normals_split_custom_set_from_vertices(clean)

            if subMeshColors and len(subMeshColors) == len(subMeshPositions) \
                    and hasattr(mesh, "color_attributes"):
                layer = mesh.color_attributes.new(name="Col", type='BYTE_COLOR', domain='POINT')
                for vi, col in enumerate(subMeshColors):
                    layer.data[vi].color = col

            material = bpy.data.materials.get(empty.name + "_" + str(submesh))
            if not material:
                material = bpy.data.materials.new(empty.name + "_" + str(submesh))

                material.use_nodes = True

                bsdf = material.node_tree.nodes["Principled BSDF"]

                bsdf.inputs['Base Color'].default_value = (
                subMeshMaterial[0], subMeshMaterial[1], subMeshMaterial[2], subMeshMaterial[3])

                if subMeshSfc:
                    material["xmdl_tex_group"] = subMeshSfc["texGroup"]
                    material["xmdl_tex_index"] = subMeshSfc["texIndex"]
                    image = textures.get((subMeshSfc["texGroup"], subMeshSfc["texIndex"])) \
                        if subMeshSfc["flags"] & 0x20 else None
                    if image:
                        tex_node = material.node_tree.nodes.new('ShaderNodeTexImage')
                        tex_node.image = image
                        material.node_tree.links.new(bsdf.inputs['Base Color'], tex_node.outputs['Color'])

            mesh.materials.append(material)


def build_mdl(data, filename):
    bpy.ops.object.empty_add(type='PLAIN_AXES')
    parent = bpy.context.active_object
    parent.empty_display_size = 0.1
    parent.name = filename
    parent.rotation_euler = (radians(90), 0, 0)

    for mesh_xvi in range(len(data.positions)):  # len(data.positions)

        bpy.ops.object.empty_add(type='PLAIN_AXES')
        empty = bpy.context.active_object
        empty.empty_display_size = 0.1
        empty.name = "mesh_" + str(mesh_xvi)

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

        if bpy.app.version >= (2, 80, 0):
            empty.users_collection[0].objects.link(obj)
        else:
            empty.users_collection[0].objects.link(obj)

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

        #mesh.use_auto_smooth = True
        if normals:
            mesh.normals_split_custom_set_from_vertices(normals)

        material = bpy.data.materials.get(str(data.xvi_header.materials[mesh_xvi]))
        if not material:
            material = bpy.data.materials.new(str(data.xvi_header.materials[mesh_xvi]))

        mesh.materials.append(material)


def import_container(raw, filename, game_face_generation):
    """KB2 .dat container: import every 0IVX model subfile, decode TIM2
    subfiles to images (one per picture), and link them to materials by
    SFC texture group/index. Group is the TIM2 ordinal in the container
    and index is the picture within that TIM2 (fits 99.9% of KB2 SFCs);
    a cumulative (0, global picture index) fallback is registered for
    the remaining course-style containers."""
    import io
    subs = parse_container(raw) or []
    textures = {}
    tim2_ordinal = 0
    cumulative = 0
    for si, sub in enumerate(subs):
        if sub[:4] == b"TIM2":
            for pi, image in enumerate(make_tim2_images(sub, "%s_sub%d" % (filename, si))):
                if image:
                    textures[(tim2_ordinal, pi)] = image
                    textures.setdefault((0, cumulative), image)
                cumulative += 1
            tim2_ordinal += 1
    for si, sub in enumerate(subs):
        if sub[:4] == b"0IVX":
            xvi = XVI(BinaryReader(io.BytesIO(sub)), game_face_generation)
            build_xvi(xvi, "%s_sub%d" % (filename, si), textures)


def main(filepath, files, clear_scene, game_face_generation):
    import io
    if clear_scene:
        clearScene()

    folder = (os.path.dirname(filepath))

    for i, j in enumerate(files):

        path_to_file = (os.path.join(folder, j.name))

        with open(path_to_file, "rb") as f:
            raw = f.read()

        filename = os.path.basename(path_to_file)
        header = raw[:4]

        subs = parse_container(raw)
        if subs is not None and any(s[:4] in (b"0IVX", b"TIM2") for s in subs):
            import_container(raw, filename, game_face_generation)
        elif header == b"0IVX":
            xvi = XVI(BinaryReader(io.BytesIO(raw)), game_face_generation)
            build_xvi(xvi, filename)
        elif header == b"TIM2":
            make_tim2_images(raw, filename)
        else:
            mdl = MDL(BinaryReader(io.BytesIO(raw)))
            build_mdl(mdl, filename)

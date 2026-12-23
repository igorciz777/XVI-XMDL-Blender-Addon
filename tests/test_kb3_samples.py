"""Headless Blender test for the KB3 (KR2/TXRD2) sample car LOD set.

Run:
  blender -b --factory-startup -noaudio --python tests/test_kb3_samples.py
"""
import importlib.util
import os
import sys
import tempfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
ADDON_ROOT = os.path.dirname(HERE)
WORKSPACE = os.path.dirname(ADDON_ROOT)
SAMPLE_DIR = os.path.join(WORKSPACE, "txr-models-sample", "txrd2-kr2-kb3")
OUT_DIR = tempfile.mkdtemp(prefix="xvi_kb3_")


def load_addon():
    spec = importlib.util.spec_from_file_location(
        "xvi_kb3_test_addon", os.path.join(ADDON_ROOT, "__init__.py"),
        submodule_search_locations=[ADDON_ROOT])
    mod = importlib.util.module_from_spec(spec)
    sys.modules["xvi_kb3_test_addon"] = mod
    spec.loader.exec_module(mod)
    return mod


def stats():
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    return len(meshes), sum(len(o.data.polygons) for o in meshes), len(bpy.data.images)


def alpha_linked_materials():
    linked = []
    for mat in bpy.data.materials:
        if not mat.node_tree:
            continue
        bsdf = next((n for n in mat.node_tree.nodes
                     if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf and bsdf.inputs['Alpha'].links:
            words = getattr(mat, "xmdl_sfc_words", None)
            # Texture alpha may only be wired when the SFC GS alpha test
            # (ATE = word22 bit 0) is enabled.
            assert words is not None and len(words) > 22 \
                and (int(words[22]) & 1), mat.name
            linked.append(mat.name)
    return linked


def main():
    assert os.path.isdir(SAMPLE_DIR), "sample folder missing: " + SAMPLE_DIR
    addon = load_addon()
    addon.register()
    files = sorted(f for f in os.listdir(SAMPLE_DIR) if f.endswith(".dat"))
    assert len(files) == 11, files
    expected = {
        "00000042.dat": (50, 10963, 4), "00000043.dat": (50, 10699, 4),
        "00000044.dat": (51, 8187, 3), "00000045.dat": (51, 7996, 3),
        "00000046.dat": (49, 5065, 3), "00000047.dat": (49, 4865, 3),
        "00000048.dat": (15, 1638, 1), "00000049.dat": (14, 1468, 1),
        "00000050.dat": (2, 141, 0), "00000051.dat": (2, 141, 0),
        "00000052.dat": (9, 371, 2),
    }
    for fn in files:
        src = os.path.join(SAMPLE_DIR, fn)
        out = os.path.join(OUT_DIR, fn)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=src, post_kb2_face_generation=True)
        st = stats()
        m, p, i = expected[fn]
        assert st == (m, p, i), (fn, st, expected[fn])
        # The sample car's textured SFCs all have GS alpha test disabled
        # (their palette alpha channel is not a cutout mask), so no
        # material may be wired semi-transparent.
        assert not alpha_linked_materials(), (fn, alpha_linked_materials()[:5])
        bpy.ops.export_scene.xvi_data(filepath=out, wrap_dat=True, target_game="KB3")
        assert os.path.getsize(out) == os.path.getsize(src), (
            fn, os.path.getsize(src), os.path.getsize(out))
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=out, post_kb2_face_generation=True)
        assert stats() == st, (fn, stats(), st)
        assert not alpha_linked_materials(), (fn, alpha_linked_materials()[:5])
        print("KB3 ROUNDTRIP", fn, st[0], st[1], st[2], "size", os.path.getsize(out))

    # Import the whole car LOD set (all dats) and export all roots: one
    # output dat per original filename.
    multi_dir = os.path.join(OUT_DIR, "multi")
    os.makedirs(multi_dir, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(
        filepath=os.path.join(SAMPLE_DIR, files[0]),
        files=[{"name": fn} for fn in files],
        post_kb2_face_generation=True)
    roots = [o for o in bpy.context.scene.objects if o.parent is None]
    assert len(roots) == len(files), len(roots)
    bpy.ops.export_scene.xvi_data(
        filepath=os.path.join(multi_dir, "ignored.dat"),
        wrap_dat=True, target_game="KB3")
    for fn in files:
        out = os.path.join(multi_dir, fn)
        assert os.path.exists(out), fn
        assert os.path.getsize(out) == os.path.getsize(os.path.join(SAMPLE_DIR, fn)), \
            (fn, os.path.getsize(out), os.path.getsize(os.path.join(SAMPLE_DIR, fn)))
    print("KB3 MULTI ROOT EXPORT", len(files), "files")

    # Add smooth monkey geometry to a KB3 mesh and round-trip.
    src = os.path.join(SAMPLE_DIR, "00000042.dat")
    out = os.path.join(OUT_DIR, "monkey42.dat")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(filepath=src, post_kb2_face_generation=True)
    target = max((o for o in bpy.context.scene.objects if o.type == 'MESH'),
                 key=lambda o: len(o.data.polygons))
    old_polys = len(target.data.polygons)
    bpy.ops.object.select_all(action='DESELECT')
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    bpy.ops.mesh.primitive_monkey_add()
    monkey = bpy.context.active_object
    bpy.ops.object.shade_smooth()
    if target.data.materials:
        monkey.data.materials.append(target.data.materials[0])
    bpy.ops.object.select_all(action='DESELECT')
    monkey.select_set(True)
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    bpy.ops.object.join()
    added = len(target.data.polygons) - old_polys
    assert added > 0, added
    # Faces whose loop normals oppose the face normal indicate reversed
    # winding. The joined monkey must not gain any across the round-trip
    # (even-length KB3 strips used to reverse silently: holes in-game).
    from mathutils import Vector

    def flipped_faces(obj):
        # loop_triangles on both sides: reimported polys are triangles,
        # and bent quads legitimately split into a half whose geometric
        # normal opposes the smooth vertex normals.
        mesh = obj.data
        mesh.calc_loop_triangles()
        rot = obj.matrix_world.to_3x3().normalized()
        bad = 0
        for tri in mesh.loop_triangles:
            fn = (rot @ tri.normal).normalized()
            ln = Vector((0.0, 0.0, 0.0))
            for li in tri.loops:
                ln += rot @ Vector(mesh.corner_normals[li].vector)
            if ln.length > 1e-6 and ln.normalized().dot(fn) < 0:
                bad += 1
        return bad

    flipped_before = flipped_faces(target)
    bpy.ops.export_scene.xvi_data(filepath=out, wrap_dat=True, target_game="KB3")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(filepath=out, post_kb2_face_generation=True)
    m, p, i = stats()
    assert m == 50 and p > 10963 + added - 20 and i == 4, (m, p, i)
    host = max((o for o in bpy.context.scene.objects if o.type == 'MESH'),
               key=lambda o: len(o.data.polygons))
    flipped_after = flipped_faces(host)
    assert flipped_after <= flipped_before, (flipped_before, flipped_after)
    print("KB3 MONKEY ROUNDTRIP", old_polys, "->", old_polys + added, "reimport polys", p)
    print("KB3 SAMPLE TESTS PASS")


main()

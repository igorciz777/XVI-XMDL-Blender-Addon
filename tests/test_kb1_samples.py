"""Headless Blender test for the KB1 (TXRD1) sample car LOD/part set.

Run:
  blender -b --factory-startup -noaudio --python tests/test_kb1_samples.py
"""
import importlib.util
import os
import sys
import tempfile

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
ADDON_ROOT = os.path.dirname(HERE)
WORKSPACE = os.path.dirname(ADDON_ROOT)
SAMPLE_DIR = os.path.join(WORKSPACE, "txr-models-sample", "txrd1-kb1")
OUT_DIR = tempfile.mkdtemp(prefix="xvi_kb1_")


def load_addon():
    spec = importlib.util.spec_from_file_location(
        "xvi_kb1_test_addon", os.path.join(ADDON_ROOT, "__init__.py"),
        submodule_search_locations=[ADDON_ROOT])
    mod = importlib.util.module_from_spec(spec)
    sys.modules["xvi_kb1_test_addon"] = mod
    spec.loader.exec_module(mod)
    return mod


def stats():
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    return len(meshes), sum(len(o.data.polygons) for o in meshes), len(bpy.data.images)


def mat_slot(obj):
    mat = obj.data.materials[0] if obj.data.materials else None
    if not mat or not mat.node_tree:
        return None, None, None
    image = None
    for node in mat.node_tree.nodes:
        if node.type == 'TEX_IMAGE' and node.image:
            image = node.image.name
            break
    return (getattr(mat, "xmdl_tex_group", None),
            getattr(mat, "xmdl_tex_index", None), image)


def check_textures(prefix, sub_by_group):
    checked = 0
    for obj in bpy.context.scene.objects:
        if obj.type != 'MESH':
            continue
        group, index, image = mat_slot(obj)
        if group is None:
            continue
        if group == 0:
            assert image is None, (prefix, obj.name, image)
            continue
        assert image == "%s_sub%d_p%d" % (
            prefix, sub_by_group[group], index), (prefix, obj.name, group,
                                                  index, image)
        checked += 1
    assert checked > 0, prefix


def main():
    assert os.path.isdir(SAMPLE_DIR), "sample folder missing: " + SAMPLE_DIR
    addon = load_addon()
    addon.register()
    files = sorted(f for f in os.listdir(SAMPLE_DIR) if f.endswith(".dat"))
    assert len(files) == 5, files
    expected = {
        "00004494.dat": (55, 7059, 4),
        "00004495.dat": (57, 5140, 4),
        "00004496.dat": (17, 2885, 2),
        "00004497.dat": (14, 2798, 1),
        "00004498.dat": (3, 128, 1),
    }
    sub_by_file = {
        "00004494.dat": {1: 1, 2: 2, 3: 3},
        "00004495.dat": {1: 1, 2: 2, 3: 3},
        "00004496.dat": {1: 2},
        "00004497.dat": {1: 2},
        "00004498.dat": {1: 2},
    }
    for fn in files:
        src = os.path.join(SAMPLE_DIR, fn)
        out = os.path.join(OUT_DIR, fn)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=src,
                                      post_kb2_face_generation=False)
        st = stats()
        assert st == expected[fn], (fn, st, expected[fn])
        check_textures(fn, sub_by_file[fn])
        bpy.ops.export_scene.xvi_data(filepath=out, wrap_dat=True,
                                      target_game="KB1")
        assert os.path.getsize(out) == os.path.getsize(src), (
            fn, os.path.getsize(src), os.path.getsize(out))
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=out,
                                      post_kb2_face_generation=False)
        assert stats() == st, (fn, stats(), st)
        check_textures(fn, sub_by_file[fn])
        print("KB1 ROUNDTRIP", fn, st[0], st[1], st[2],
              "size", os.path.getsize(out), flush=True)

    # Import all 5 car dats/LODs together; export writes one dat per root
    # using its original filename in the destination folder.
    multi_dir = os.path.join(OUT_DIR, "multi")
    os.makedirs(multi_dir, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(
        filepath=os.path.join(SAMPLE_DIR, files[0]),
        files=[{"name": fn} for fn in files],
        post_kb2_face_generation=False)
    roots = [o for o in bpy.context.scene.objects if o.parent is None]
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    assert len(roots) == 5, len(roots)
    assert (len(meshes), sum(len(o.data.polygons) for o in meshes),
            len(bpy.data.images)) == (146, 18010, 12)
    bpy.ops.export_scene.xvi_data(
        filepath=os.path.join(multi_dir, "ignored.dat"),
        wrap_dat=True, target_game="KB1")
    for fn in files:
        out = os.path.join(multi_dir, fn)
        assert os.path.exists(out), fn
        assert os.path.getsize(out) == os.path.getsize(
            os.path.join(SAMPLE_DIR, fn)), fn
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(
        filepath=os.path.join(multi_dir, files[0]),
        files=[{"name": fn} for fn in files],
        post_kb2_face_generation=False)
    roots = [o for o in bpy.context.scene.objects if o.parent is None]
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    assert len(roots) == 5, len(roots)
    assert (len(meshes), sum(len(o.data.polygons) for o in meshes),
            len(bpy.data.images)) == (146, 18010, 12)
    print("KB1 MULTI ROOT EXPORT", len(files), "files", flush=True)

    # Add smooth monkey geometry to a KB1 mesh and round-trip.
    src = os.path.join(SAMPLE_DIR, "00004494.dat")
    out = os.path.join(OUT_DIR, "monkey4494.dat")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(filepath=src,
                                  post_kb2_face_generation=False)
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
    bpy.ops.export_scene.xvi_data(filepath=out, wrap_dat=True,
                                  target_game="KB1")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(filepath=out,
                                  post_kb2_face_generation=False)
    m, p, i = stats()
    assert m == 55 and p > 7059 and i == 4, (m, p, i)
    print("KB1 MONKEY ROUNDTRIP", old_polys, "->", old_polys + added,
          "reimport polys", p, flush=True)
    print("KB1 SAMPLE TESTS PASS")


main()

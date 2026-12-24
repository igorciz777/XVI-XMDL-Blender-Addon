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
SAMPLE_DIR = os.environ.get(
    "XVI_KB1_SAMPLE_DIR",
    os.path.join(WORKSPACE, "txr-models-sample", "txrd1-kb1"),
)
OUT_DIR = tempfile.mkdtemp(prefix="xvi_kb1_")


def load_addon():
    spec = importlib.util.spec_from_file_location(
        "xvi_kb1_test_addon",
        os.path.join(ADDON_ROOT, "__init__.py"),
        submodule_search_locations=[ADDON_ROOT],
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["xvi_kb1_test_addon"] = mod
    spec.loader.exec_module(mod)
    return mod


def stats():
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    return len(meshes), sum(len(o.data.polygons) for o in meshes), len(bpy.data.images)


def mat_slot(obj):
    mat = obj.data.materials[0] if obj.data.materials else None
    if not mat or not mat.node_tree:
        return None, None, None
    image = None
    for node in mat.node_tree.nodes:
        if node.type == "TEX_IMAGE" and node.image:
            image = node.image.name
            break
    return (
        getattr(mat, "xmdl_tex_group", None),
        getattr(mat, "xmdl_tex_index", None),
        image,
    )


def check_textures(prefix, sub_by_group):
    checked = 0
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH":
            continue
        group, index, image = mat_slot(obj)
        if group is None:
            continue
        if group == 0:
            assert image is None, (prefix, obj.name, image)
            continue
        assert image == "%s_sub%d_p%d" % (prefix, sub_by_group[group], index), (
            prefix,
            obj.name,
            group,
            index,
            image,
        )
        checked += 1
    assert checked > 0, prefix


def make_synthetic_dat(path, slots):
    """Generate a minimal KB1 dat: one cube per (group, index) slot."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for n, (grp, idx) in enumerate(slots):
        bpy.ops.mesh.primitive_cube_add(location=(n * 3, 0, 0))
        ob = bpy.context.active_object
        img = bpy.data.images.new("synth%d" % n, 16, 16, alpha=True)
        col = ((n * 37 % 255) / 255, (n * 91 % 255) / 255, 0.5, 1.0)
        img.pixels.foreach_set([col[k % 4] for k in range(16 * 16 * 4)])
        img.update()
        mat = bpy.data.materials.new("synthmat%d" % n)
        mat.use_nodes = True
        tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = img
        bsdf = next(nd for nd in mat.node_tree.nodes if nd.type == "BSDF_PRINCIPLED")
        mat.node_tree.links.new(bsdf.inputs["Base Color"], tex.outputs["Color"])
        mat.xmdl_tex_group = grp
        mat.xmdl_tex_index = idx
        ob.data.materials.append(mat)
    bpy.ops.export_scene.xvi_data(filepath=path, wrap_dat=True, target_game="KB1")


def main():
    addon = load_addon()
    addon.register()
    sample_dir = SAMPLE_DIR
    retail = os.path.isdir(sample_dir) and any(
        f.endswith(".dat") for f in os.listdir(sample_dir)
    )
    if not retail:
        # No game assets (e.g. a fresh clone): self-generate fixtures.
        sample_dir = os.path.join(OUT_DIR, "synthetic")
        os.makedirs(sample_dir, exist_ok=True)
        make_synthetic_dat(os.path.join(sample_dir, "00000001.dat"), [(1, 0), (1, 1)])
        make_synthetic_dat(os.path.join(sample_dir, "00000002.dat"), [(1, 0)])
    files = sorted(f for f in os.listdir(sample_dir) if f.endswith(".dat"))
    assert len(files) == (5 if retail else 2), files
    expected = (
        {
            "00004494.dat": (55, 7059, 4),
            "00004495.dat": (57, 5140, 4),
            "00004496.dat": (17, 2885, 2),
            "00004497.dat": (14, 2798, 1),
            "00004498.dat": (3, 128, 1),
        }
        if retail
        else {}
    )
    sub_by_file = (
        {
            "00004494.dat": {1: 1, 2: 2, 3: 3},
            "00004495.dat": {1: 1, 2: 2, 3: 3},
            "00004496.dat": {1: 2},
            "00004497.dat": {1: 2},
            "00004498.dat": {1: 2},
        }
        if retail
        else {fn: {1: 1} for fn in files}
    )
    recorded = {}
    for fn in files:
        src = os.path.join(sample_dir, fn)
        out = os.path.join(OUT_DIR, fn)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=src, post_kb2_face_generation=False)
        st = stats()
        recorded[fn] = st
        if retail:
            assert st == expected[fn], (fn, st, expected[fn])
        check_textures(fn, sub_by_file[fn])
        bpy.ops.export_scene.xvi_data(filepath=out, wrap_dat=True, target_game="KB1")
        if retail:
            assert os.path.getsize(out) == os.path.getsize(src), (
                fn,
                os.path.getsize(src),
                os.path.getsize(out),
            )
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=out, post_kb2_face_generation=False)
        assert stats() == st, (fn, stats(), st)
        check_textures(fn, sub_by_file[fn])
        print(
            "KB1 ROUNDTRIP",
            fn,
            st[0],
            st[1],
            st[2],
            "size",
            os.path.getsize(out),
            flush=True,
        )

    # Import all car dats/LODs together; export writes one dat per root
    # using its original filename in the destination folder.
    multi_dir = os.path.join(OUT_DIR, "multi")
    os.makedirs(multi_dir, exist_ok=True)
    total = (
        (146, 18010, 12)
        if retail
        else tuple(sum(recorded[fn][k] for fn in files) for k in range(3))
    )
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(
        filepath=os.path.join(sample_dir, files[0]),
        files=[{"name": fn} for fn in files],
        post_kb2_face_generation=False,
    )
    roots = [o for o in bpy.context.scene.objects if o.parent is None]
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    assert len(roots) == len(files), len(roots)
    assert (
        len(meshes),
        sum(len(o.data.polygons) for o in meshes),
        len(bpy.data.images),
    ) == total
    bpy.ops.export_scene.xvi_data(
        filepath=os.path.join(multi_dir, "ignored.dat"),
        wrap_dat=True,
        target_game="KB1",
    )
    for fn in files:
        out = os.path.join(multi_dir, fn)
        assert os.path.exists(out), fn
        if retail:
            assert os.path.getsize(out) == os.path.getsize(
                os.path.join(sample_dir, fn)
            ), fn
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(
        filepath=os.path.join(multi_dir, files[0]),
        files=[{"name": fn} for fn in files],
        post_kb2_face_generation=False,
    )
    roots = [o for o in bpy.context.scene.objects if o.parent is None]
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    assert len(roots) == len(files), len(roots)
    assert (
        len(meshes),
        sum(len(o.data.polygons) for o in meshes),
        len(bpy.data.images),
    ) == total
    print("KB1 MULTI ROOT EXPORT", len(files), "files", flush=True)

    # Add smooth monkey geometry to a KB1 mesh and round-trip.
    src = os.path.join(sample_dir, files[0])
    out = os.path.join(OUT_DIR, "monkey4494.dat")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(filepath=src, post_kb2_face_generation=False)
    target = max(
        (o for o in bpy.context.scene.objects if o.type == "MESH"),
        key=lambda o: len(o.data.polygons),
    )
    old_polys = len(target.data.polygons)
    bpy.ops.object.select_all(action="DESELECT")
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    bpy.ops.mesh.primitive_monkey_add()
    monkey = bpy.context.active_object
    bpy.ops.object.shade_smooth()
    if target.data.materials:
        monkey.data.materials.append(target.data.materials[0])
    bpy.ops.object.select_all(action="DESELECT")
    monkey.select_set(True)
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    bpy.ops.object.join()
    added = len(target.data.polygons) - old_polys
    assert added > 0, added
    bpy.ops.export_scene.xvi_data(filepath=out, wrap_dat=True, target_game="KB1")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(filepath=out, post_kb2_face_generation=False)
    m, p, i = stats()
    assert (
        m == recorded[files[0]][0]
        and p > recorded[files[0]][1] + added - 20
        and i == recorded[files[0]][2]
    ), (m, p, i)
    print(
        "KB1 MONKEY ROUNDTRIP",
        old_polys,
        "->",
        old_polys + added,
        "reimport polys",
        p,
        flush=True,
    )
    print("KB1 SAMPLE TESTS PASS")


main()

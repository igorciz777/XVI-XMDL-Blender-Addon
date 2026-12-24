"""Headless Blender test for the RBC1GP sample car LOD/part set.

Run:
  blender -b --factory-startup -noaudio --python tests/test_rbc1_samples.py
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
    "XVI_RBC1_SAMPLE_DIR",
    os.path.join(WORKSPACE, "txr-models-sample", "rbc1gp"),
)
OUT_DIR = tempfile.mkdtemp(prefix="xvi_rbc1_")


def load_addon():
    spec = importlib.util.spec_from_file_location(
        "xvi_rbc1_test_addon",
        os.path.join(ADDON_ROOT, "__init__.py"),
        submodule_search_locations=[ADDON_ROOT],
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["xvi_rbc1_test_addon"] = mod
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
        if image is None:
            continue
        assert group in sub_by_group, (prefix, obj.name, group, image)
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
    """Generate a minimal RBC1 dat: one cube per (group, index) slot."""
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
    bpy.ops.export_scene.xvi_data(filepath=path, wrap_dat=True, target_game="RBC1")


def main():
    addon = load_addon()
    addon.register()
    sample_dir = SAMPLE_DIR
    retail = os.path.isdir(sample_dir) and any(
        f.endswith(".dat") for f in os.listdir(sample_dir)
    )
    if not retail:
        sample_dir = os.path.join(OUT_DIR, "synthetic")
        os.makedirs(sample_dir, exist_ok=True)
        make_synthetic_dat(os.path.join(sample_dir, "00000001.dat"), [(0, 0), (1, 0)])
        make_synthetic_dat(
            os.path.join(sample_dir, "00000002.dat"), [(0, 0), (1, 0), (1, 1)]
        )
    files = sorted(f for f in os.listdir(sample_dir) if f.endswith(".dat"))
    assert len(files) == (4 if retail else 2), files
    expected = (
        {
            "00001014.dat": (153, 21445, 42),
            "00001015.dat": (155, 12621, 42),
            "00001016.dat": (131, 6422, 42),
            "00001017.dat": (84, 2547, 32),
        }
        if retail
        else {}
    )
    sub_by_file = (
        {
            "00001014.dat": {0: 4, 1: 6, 2: 7},
            "00001015.dat": {0: 4, 1: 6, 2: 7},
            "00001016.dat": {0: 4, 1: 6, 2: 7},
            "00001017.dat": {0: 4, 1: 6},
        }
        if retail
        else {fn: {0: 1, 1: 2} for fn in files}
    )
    recorded = {}
    for fn in files:
        src = os.path.join(sample_dir, fn)
        out = os.path.join(OUT_DIR, fn)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=src, post_kb2_face_generation=True)
        st = stats()
        recorded[fn] = st
        if retail:
            m, p, i = expected[fn]
            assert st[0] == m and st[2] == i and abs(st[1] - p) <= 30, (
                fn,
                st,
                expected[fn],
            )
        check_textures(fn, sub_by_file[fn])
        bpy.ops.export_scene.xvi_data(filepath=out, wrap_dat=True, target_game="RBC1")
        if retail:
            assert os.path.getsize(out) == os.path.getsize(src), (
                fn,
                os.path.getsize(src),
                os.path.getsize(out),
            )
        src_bytes = open(src, "rb").read()
        out_bytes = open(out, "rb").read()
        src_subs = addon.container.parse_container(src_bytes)
        out_subs = addon.container.parse_container(out_bytes)
        assert len(src_subs) == len(out_subs), (fn, len(src_subs), len(out_subs))
        for idx, (a, b) in enumerate(zip(src_subs, out_subs)):
            if a[:4] not in (b"0IVX", b"TIM2"):
                assert a == b, (fn, idx)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=out, post_kb2_face_generation=True)
        st2 = stats()
        assert st2[0] == st[0] and st2[2] == st[2] and abs(st2[1] - st[1]) <= 30, (
            fn,
            st2,
            st,
        )
        check_textures(fn, sub_by_file[fn])
        print(
            "RBC1 ROUNDTRIP",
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
        (523, 43035, 158)
        if retail
        else tuple(sum(recorded[fn][k] for fn in files) for k in range(3))
    )
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(
        filepath=os.path.join(sample_dir, files[0]),
        files=[{"name": fn} for fn in files],
        post_kb2_face_generation=True,
    )
    roots = [o for o in bpy.context.scene.objects if o.parent is None]
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    assert len(roots) == len(files), len(roots)
    got = (
        len(meshes),
        sum(len(o.data.polygons) for o in meshes),
        len(bpy.data.images),
    )
    assert got[0] == total[0] and got[2] == total[2] and abs(got[1] - total[1]) <= 60, (
        got,
        total,
    )
    bpy.ops.export_scene.xvi_data(
        filepath=os.path.join(multi_dir, "ignored.dat"),
        wrap_dat=True,
        target_game="RBC1",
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
        post_kb2_face_generation=True,
    )
    roots = [o for o in bpy.context.scene.objects if o.parent is None]
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    assert len(roots) == len(files), len(roots)
    got = (
        len(meshes),
        sum(len(o.data.polygons) for o in meshes),
        len(bpy.data.images),
    )
    assert got[0] == total[0] and got[2] == total[2] and abs(got[1] - total[1]) <= 60, (
        got,
        total,
    )
    print("RBC1 MULTI ROOT EXPORT", len(files), "files", flush=True)

    # Add smooth monkey geometry to one RBC1 mesh and round-trip (the
    # modified SFC falls back to generic chunk packing).
    src = os.path.join(sample_dir, files[0])
    out = os.path.join(OUT_DIR, "monkey1014.dat")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(filepath=src, post_kb2_face_generation=True)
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
    bpy.ops.export_scene.xvi_data(filepath=out, wrap_dat=True, target_game="RBC1")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(filepath=out, post_kb2_face_generation=True)
    m, p, i = stats()
    base = recorded[files[0]]
    assert m == base[0] and p > base[1] + added - 20 and i == base[2], (m, p, i)
    print(
        "RBC1 MONKEY ROUNDTRIP",
        old_polys,
        "->",
        old_polys + added,
        "reimport polys",
        p,
        flush=True,
    )
    print("RBC1 SAMPLE TESTS PASS")


main()

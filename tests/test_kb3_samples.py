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
SAMPLE_DIR = os.environ.get(
    "XVI_KB3_SAMPLE_DIR",
    os.path.join(WORKSPACE, "txr-models-sample", "txrd2-kr2-kb3"),
)
OUT_DIR = tempfile.mkdtemp(prefix="xvi_kb3_")


def load_addon():
    spec = importlib.util.spec_from_file_location(
        "xvi_kb3_test_addon",
        os.path.join(ADDON_ROOT, "__init__.py"),
        submodule_search_locations=[ADDON_ROOT],
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["xvi_kb3_test_addon"] = mod
    spec.loader.exec_module(mod)
    return mod


def stats():
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    return len(meshes), sum(len(o.data.polygons) for o in meshes), len(bpy.data.images)


def alpha_linked_materials():
    linked = []
    for mat in bpy.data.materials:
        if not mat.node_tree:
            continue
        bsdf = next(
            (n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None
        )
        if bsdf and bsdf.inputs["Alpha"].links:
            words = getattr(mat, "xmdl_sfc_words", None)
            # Texture alpha may only be wired when the SFC GS alpha test
            # (ATE = word22 bit 0) is enabled.
            assert words is not None and len(words) > 22 and (int(words[22]) & 1), (
                mat.name
            )
            linked.append(mat.name)
    return linked


def make_synthetic_dat(path, slots):
    """Generate a minimal KB3 dat: one cube per (group, index) slot."""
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
    bpy.ops.export_scene.xvi_data(filepath=path, wrap_dat=True, target_game="KB3")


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
        make_synthetic_dat(os.path.join(sample_dir, "00000001.dat"), [(1, 0), (1, 1)])
        make_synthetic_dat(os.path.join(sample_dir, "00000002.dat"), [(1, 0)])
    files = sorted(f for f in os.listdir(sample_dir) if f.endswith(".dat"))
    assert len(files) == (11 if retail else 2), files
    expected = (
        {
            "00000042.dat": (50, 10963, 4),
            "00000043.dat": (50, 10699, 4),
            "00000044.dat": (51, 8187, 3),
            "00000045.dat": (51, 7996, 3),
            "00000046.dat": (49, 5065, 3),
            "00000047.dat": (49, 4865, 3),
            "00000048.dat": (15, 1638, 1),
            "00000049.dat": (14, 1468, 1),
            "00000050.dat": (2, 141, 0),
            "00000051.dat": (2, 141, 0),
            "00000052.dat": (9, 371, 2),
        }
        if retail
        else {}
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
            # Poly counts vary by a few across runs (hash-order dependent
            # duplicate-face skipping in bmesh import); meshes/images exact.
            assert st[0] == m and st[2] == i and abs(st[1] - p) <= 30, (
                fn,
                st,
                expected[fn],
            )
        # The sample car's textured SFCs all have GS alpha test disabled
        # (their palette alpha channel is not a cutout mask), so no
        # material may be wired semi-transparent.
        assert not alpha_linked_materials(), (fn, alpha_linked_materials()[:5])
        bpy.ops.export_scene.xvi_data(filepath=out, wrap_dat=True, target_game="KB3")
        if retail:
            assert os.path.getsize(out) == os.path.getsize(src), (
                fn,
                os.path.getsize(src),
                os.path.getsize(out),
            )
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=out, post_kb2_face_generation=True)
        st2 = stats()
        assert st2[0] == st[0] and st2[2] == st[2] and abs(st2[1] - st[1]) <= 30, (
            fn,
            st2,
            st,
        )
        assert not alpha_linked_materials(), (fn, alpha_linked_materials()[:5])
        print("KB3 ROUNDTRIP", fn, st[0], st[1], st[2], "size", os.path.getsize(out))

    # Import the whole car LOD set (all dats) and export all roots: one
    # output dat per original filename.
    multi_dir = os.path.join(OUT_DIR, "multi")
    os.makedirs(multi_dir, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(
        filepath=os.path.join(sample_dir, files[0]),
        files=[{"name": fn} for fn in files],
        post_kb2_face_generation=True,
    )
    roots = [o for o in bpy.context.scene.objects if o.parent is None]
    assert len(roots) == len(files), len(roots)
    bpy.ops.export_scene.xvi_data(
        filepath=os.path.join(multi_dir, "ignored.dat"),
        wrap_dat=True,
        target_game="KB3",
    )
    for fn in files:
        out = os.path.join(multi_dir, fn)
        assert os.path.exists(out), fn
        if retail:
            assert os.path.getsize(out) == os.path.getsize(
                os.path.join(sample_dir, fn)
            ), (fn, os.path.getsize(out), os.path.getsize(os.path.join(sample_dir, fn)))
    print("KB3 MULTI ROOT EXPORT", len(files), "files")

    # Add smooth monkey geometry to a KB3 mesh and round-trip.
    src = os.path.join(sample_dir, files[0])
    out = os.path.join(OUT_DIR, "monkey42.dat")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(filepath=src, post_kb2_face_generation=True)
    target = max(
        (o for o in bpy.context.scene.objects if o.type == "MESH"),
        key=lambda o: len(o.data.polygons),
    )
    old_polys = len(target.data.polygons)
    target.data.calc_loop_triangles()
    old_tris = len(target.data.loop_triangles)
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
    # Orientation check on added monkey triangles only (matched by
    # centroid); whole-mesh checks false-positive on bent quads.
    mesh = target.data
    mesh.calc_loop_triangles()
    rot = target.matrix_world.to_3x3().normalized()
    monkey_tris = {}
    for tri in mesh.loop_triangles[old_tris:]:
        cen = target.matrix_world @ tri.center
        key = tuple(round(v, 3) for v in cen)
        monkey_tris[key] = (rot @ tri.normal).normalized()
    assert len(monkey_tris) > 100, len(monkey_tris)
    bpy.ops.export_scene.xvi_data(filepath=out, wrap_dat=True, target_game="KB3")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(filepath=out, post_kb2_face_generation=True)
    m, p, i = stats()
    base = recorded[files[0]]
    assert m == base[0] and p > base[1] + added - 20 and i == base[2], (m, p, i)
    host = max(
        (o for o in bpy.context.scene.objects if o.type == "MESH"),
        key=lambda o: len(o.data.polygons),
    )
    hmesh = host.data
    hmesh.calc_loop_triangles()
    hrot = host.matrix_world.to_3x3().normalized()
    flipped = matched = 0
    for tri in hmesh.loop_triangles:
        cen = host.matrix_world @ tri.center
        key = tuple(round(v, 3) for v in cen)
        if key in monkey_tris:
            matched += 1
            if (hrot @ tri.normal).normalized().dot(monkey_tris[key]) < 0:
                flipped += 1
    assert matched > 100, matched
    assert flipped == 0, (flipped, matched)
    print(
        "KB3 MONKEY ROUNDTRIP", old_polys, "->", old_polys + added, "reimport polys", p
    )
    print("KB3 SAMPLE TESTS PASS")


main()

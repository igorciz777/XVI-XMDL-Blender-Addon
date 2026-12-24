"""Background-mode Blender test for the import/export glue (the parts
tests/test_kb2.py cannot cover headless): import a real KB2 .dat, export
it wrapped with textures, re-import, and compare stats/bounds; plus a
synthetic EMPTY+mesh-children hierarchy to check OBJ grouping/merging.

Run:
  blender -b --factory-startup --python-exit-code 1 \
      --python tests/test_blender_roundtrip.py -- [<dat_path>]

Optional arg: path to a KB2 .dat (default: the Korean KB2
00001000.dat in this workspace's game-dumps).
"""

import importlib.util
import io
import os
import sys

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
ADDON_ROOT = os.path.dirname(HERE)
WORKSPACE = os.path.dirname(ADDON_ROOT)

_args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
DAT = (
    _args[0]
    if _args
    else os.path.join(
        WORKSPACE,
        "game-dumps",
        "Kaido Battle 2 - Chain Reaction (Korea) (KB2)",
        "BUILD_OUT",
        "00001000.dat",
    )
)
OUT = os.path.join(os.environ.get("TEMP") or HERE, "xvi_roundtrip_out.dat")


def load_addon():
    spec = importlib.util.spec_from_file_location(
        "xvi_xmdl_addon",
        os.path.join(ADDON_ROOT, "__init__.py"),
        submodule_search_locations=[ADDON_ROOT],
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["xvi_xmdl_addon"] = mod
    spec.loader.exec_module(mod)
    return mod


def mesh_stats():
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    verts = sum(len(o.data.vertices) for o in meshes)
    polys = sum(len(o.data.polygons) for o in meshes)
    images = len(bpy.data.images)
    mins = [float("inf")] * 3
    maxs = [float("-inf")] * 3
    for o in meshes:
        for corner in o.bound_box:
            w = o.matrix_world @ Vector(corner)
            for i in range(3):
                mins[i] = min(mins[i], w[i])
                maxs[i] = max(maxs[i], w[i])
    return len(meshes), verts, polys, images, tuple(mins), tuple(maxs)


def make_synthetic_kb2_dat(path):
    """Minimal KB2 dat (3 texture groups) for asset-free runs."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for n in range(3):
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
        mat.xmdl_tex_group = n
        mat.xmdl_tex_index = 0
        ob.data.materials.append(mat)
    bpy.ops.export_scene.xvi_data(filepath=path, wrap_dat=True, target_game="KB2")
    return path


def main():
    addon = load_addon()
    addon.register()
    dat = DAT
    if not os.path.exists(dat):
        dat = make_synthetic_kb2_dat(OUT + ".synthetic.dat")
        print("sample .dat missing; using synthetic fixture:", dat)

    # --factory-startup leaves a default Cube in the scene; start empty so
    # it does not pollute the stats or get exported along with the car.
    bpy.ops.wm.read_factory_settings(use_empty=True)

    bpy.ops.import_scene.xvi_data(filepath=dat)
    stats1 = mesh_stats()
    print("IMPORT1 meshes=%d verts=%d polys=%d images=%d" % stats1[:4])
    assert stats1[0] > 0 and stats1[2] > 0 and stats1[3] >= 3

    bpy.ops.export_scene.xvi_data(filepath=OUT, wrap_dat=True)
    size = os.path.getsize(OUT)
    print("EXPORTED %s (%d bytes)" % (OUT, size))
    assert size > 0

    from xvi_xmdl_addon import container as cont

    subs = cont.parse_container(open(OUT, "rb").read())
    magics = [s[:4] for s in subs]
    print("SUBS", magics)
    assert magics[0] == b"0IVX" and magics.count(b"TIM2") >= 3

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.xvi_data(filepath=OUT)
    stats2 = mesh_stats()
    print("IMPORT2 meshes=%d verts=%d polys=%d images=%d" % stats2[:4])
    assert stats2[0] == stats1[0], (stats2[0], stats1[0])
    assert stats2[2] == stats1[2], (stats2[2], stats1[2])
    assert stats2[3] >= 3
    for a, b in zip(stats1[4] + stats1[5], stats2[4] + stats2[5]):
        assert abs(a - b) < 1e-4, (a, b)

    # Synthetic hierarchy: identity EMPTY root with two cube children must
    # export as a single OBJ with two SFCs (children merged, root kept as
    # the OBJ because it has two children).
    bpy.ops.wm.read_factory_settings(use_empty=True)
    root = bpy.data.objects.new("Root", None)
    bpy.context.scene.collection.objects.link(root)
    for i, dx in enumerate((-1.0, 1.0)):
        bpy.ops.mesh.primitive_cube_add(location=(dx, 0, 0))
        cube = bpy.context.active_object
        cube.name = "Cube%d" % i
        cube.parent = root
    out2 = OUT + ".synthetic.xvi"
    bpy.ops.export_scene.xvi_data(filepath=out2, wrap_dat=False)
    raw = open(out2, "rb").read()
    assert raw[:4] == b"0IVX"
    from xvi_xmdl_addon.utilities.binary_reader import BinaryReader
    from xvi_xmdl_addon.xvi import XVI

    x = XVI(BinaryReader(io.BytesIO(raw)), False)
    n_obj = len(x.positions)
    n_sfc = sum(len(m) for m in x.positions)
    print("SYNTHETIC objs=%d sfcs=%d" % (n_obj, n_sfc))
    assert n_obj == 1 and n_sfc == 2, (n_obj, n_sfc)

    # Selection export must not pick up another object's subfile template:
    # TemplateRoot carries an exotic-slot template but is not selected;
    # exporting only Cube1 (under Root) wrapped must yield a bare model
    # container with no exotic slot.
    troot = bpy.data.objects.new("TemplateRoot", None)
    bpy.context.scene.collection.objects.link(troot)
    troot["xvi_sub_template"] = "M,Xdeadbeef"
    bpy.ops.mesh.primitive_cube_add(location=(5, 0, 0))
    tcube = bpy.context.active_object
    tcube.name = "TemplateCube"
    tcube.parent = troot
    for o in bpy.context.scene.objects:
        o.select_set(False)
    cube1 = bpy.data.objects["Cube1"]
    cube1.select_set(True)
    bpy.context.view_layer.objects.active = cube1
    out_sel = OUT + ".sel.dat"
    bpy.ops.export_scene.xvi_data(filepath=out_sel, wrap_dat=True, use_selection=True)
    from xvi_xmdl_addon.container import parse_container as pc_sel

    subs_sel = pc_sel(open(out_sel, "rb").read())
    print("SELECTION EXPORT subs:", [(s[:4], len(s)) for s in subs_sel])
    # Wrapped KB2 export of the bare cube: [model, dummy-group TIM2,
    # trailing zero]. A leaked template would insert the deadbeef slot.
    assert [s[:4] for s in subs_sel] == [b"0IVX", b"TIM2", b"\x00\x00\x00\x00"], [
        (s[:4], len(s)) for s in subs_sel
    ]

    # KB3 car (SLUS_213.94 entry 42): bare picture-stream textures + ADC
    # strip joins; export as KB3 and re-import.
    kb3_dat = os.path.join(
        WORKSPACE,
        "game-dumps",
        "SLUS_213.94.Tokyo Xtreme Racer DRIFT 2 (KB3)",
        "BUILD_OUT",
        "00000042.dat",
    )
    if os.path.exists(kb3_dat):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=kb3_dat, post_kb2_face_generation=True)
        st = mesh_stats()
        print("KB3 meshes=%d verts=%d polys=%d images=%d" % st[:4])
        assert st[0] == 50 and st[2] > 0 and st[3] == 4, st[:4]

        # Group-1 (car picture stream) materials get an image; group-0
        # spoiler variants (shared textures outside the dat) must not.
        def _has_tex(mat_name):
            mat = bpy.data.materials.get(mat_name)
            return bool(
                mat
                and mat.node_tree
                and any(n.type == "TEX_IMAGE" for n in mat.node_tree.nodes)
            )

        assert _has_tex("mesh_0_0")
        assert not _has_tex("mesh_19_0")
        assert not _has_tex("mesh_29_0")
        # Export as KB3 (bare picture-stream container) and re-import.
        out3 = OUT + ".kb3.dat"
        bpy.ops.export_scene.xvi_data(filepath=out3, wrap_dat=True, target_game="KB3")
        from xvi_xmdl_addon.container import parse_container as pc3
        from xvi_xmdl_addon.tim2 import is_picture_stream

        subs3 = pc3(open(out3, "rb").read())
        print(
            "KB3 EXPORT subs:",
            [(s[:4], len(s)) for s in subs3],
            "size",
            os.path.getsize(out3),
        )
        assert subs3[0][:4] == b"0IVX" and is_picture_stream(subs3[1])
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=out3, post_kb2_face_generation=True)
        st2 = mesh_stats()
        print("KB3 REIMPORT meshes=%d verts=%d polys=%d images=%d" % st2[:4])
        # Stub-picture slots round-trip verbatim (header-only), so the
        # re-import yields the same 4 real images as the source dat.
        assert st2[0] == 50 and st2[3] == st[3], (st2[:4], st[:4])
        assert abs(st2[2] - st[2]) <= 20, (st2[2], st[2])
        # KB3 export must write real UVs (0x65/0x6D s16 pairs), not garbage:
        # with wrong packet codes the reimported UVs are denormals or huge.
        # (mesh_1_0: the exporter renumbers OBJ0's meshes under mesh_1.)
        uv0 = bpy.data.objects["mesh_1_0"].data.uv_layers.active.data
        umax = max(d.uv.x for d in uv0)
        umin = min(d.uv.x for d in uv0)
        print("KB3 REIMPORT mesh_1_0 U range %.3f..%.3f" % (umin, umax))
        assert 0.5 < umax < 5.0 and umin > -5.0, (umin, umax)
    else:
        print("KB3 sample not found, skipping KB3 import check")

    # Racing Battle C1 GP car (SLPM_658.97 entry 1010): KB2 headers/TIM2
    # groups + post-KB2 packets/ADC-Y joins + exotic 112B subfiles that
    # must round-trip verbatim at their container slots.
    rbc1_dat = os.path.join(
        WORKSPACE,
        "game-dumps",
        "SLPM_658.97.Racing Battle - C1 Grand Prix (RBC1GP)",
        "BUILD_OUT",
        "00001010.dat",
    )
    if os.path.exists(rbc1_dat):
        from xvi_xmdl_addon.container import parse_container as pc4

        orig_subs = pc4(open(rbc1_dat, "rb").read())
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=rbc1_dat, post_kb2_face_generation=True)
        st = mesh_stats()
        print("RBC1 meshes=%d verts=%d polys=%d images=%d" % st[:4])
        assert st[0] == 171 and st[2] > 0 and st[3] == 40, st[:4]

        # File UVs are GS-buffer normalized: the 320px body picture's UVs
        # span 0..0.625 in the file and must be rescaled to 0..1 here.
        def _uv_umax(name):
            o = bpy.data.objects.get(name)
            uv = o.data.uv_layers.active.data
            return max(d.uv.x for d in uv)

        assert 0.99 < _uv_umax("mesh_1_0") < 1.01, _uv_umax("mesh_1_0")

        # Rear bumper (mesh_27_1, 256x64 pic with TH=7): file V spans only
        # [0.5, 1.0] of buffer space; after the offset/scale it must cover
        # (nearly) the full picture height.
        def _uv_vrange(name):
            o = bpy.data.objects.get(name)
            uv = o.data.uv_layers.active.data
            return min(d.uv.y for d in uv), max(d.uv.y for d in uv)

        vlo, vhi = _uv_vrange("mesh_27_1")
        assert vlo < 0.05 and vhi > 0.95, (vlo, vhi)
        out4 = OUT + ".rbc1.dat"
        bpy.ops.export_scene.xvi_data(filepath=out4, wrap_dat=True, target_game="RBC1")
        subs4 = pc4(open(out4, "rb").read())
        print(
            "RBC1 EXPORT subs:",
            [(s[:4], len(s)) for s in subs4],
            "size",
            os.path.getsize(out4),
        )
        assert len(subs4) == len(orig_subs), (len(subs4), len(orig_subs))
        for idx in (1, 2, 3, 5, 7):  # exotic subs verbatim at their slots
            assert subs4[idx] == orig_subs[idx], idx
        assert subs4[4][:4] == b"TIM2" and subs4[6][:4] == b"TIM2"
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=out4, post_kb2_face_generation=True)
        st2 = mesh_stats()
        print("RBC1 REIMPORT meshes=%d verts=%d polys=%d images=%d" % st2[:4])
        assert st2[0] == 171 and st2[3] == 40, st2[:4]
        assert abs(st2[2] - st[2]) <= 20, (st2[2], st[2])
        # Export must write GS-buffer-normalized UVs back (reimport rescales
        # them to picture space again, so the range is unchanged).
        assert 0.99 < _uv_umax("mesh_1_0") < 1.01, _uv_umax("mesh_1_0")
        vlo, vhi = _uv_vrange("mesh_27_1")
        assert vlo < 0.05 and vhi > 0.95, (vlo, vhi)
    else:
        print("RBC1 sample not found, skipping RBC1 import check")

    # Kaido Battle 1 car (SLUS_212.36 entry 4999): KB2 packets but
    # texture groups are subfile-indexed (group = TIM2 ordinal+1,
    # group 0 = colour only). Import WITHOUT post-KB2 face generation
    # (KB1 strips carry no ADC marks).
    kb1_dat = os.path.join(
        WORKSPACE,
        "game-dumps",
        "SLUS_212.36.Tokyo Xtreme Racer - Drift (KB1)",
        "BUILD_OUT",
        "00004999.dat",
    )
    if os.path.exists(kb1_dat):

        def _mat_image(mat_name):
            mat = bpy.data.materials.get(mat_name)
            if not mat or not mat.node_tree:
                return None
            for n in mat.node_tree.nodes:
                if n.type == "TEX_IMAGE" and n.image:
                    return n.image.name
            return None

        def _check_kb1_textures(prefix):
            # group1 (lamps) -> subfile 1 glow sheet
            assert _mat_image("mesh_24_0") == prefix + "_sub1_p0", _mat_image(
                "mesh_24_0"
            )
            # group2 idx0 (body) -> subfile 2 main livery; idx1 -> badges
            assert _mat_image("mesh_1_3") == prefix + "_sub2_p0", _mat_image("mesh_1_3")
            assert _mat_image("mesh_1_7") == prefix + "_sub2_p1", _mat_image("mesh_1_7")
            # group3 -> subfile 3 dark sheet; group0 -> colour only
            assert _mat_image("mesh_2_1") == prefix + "_sub3_p0", _mat_image("mesh_2_1")
            assert _mat_image("mesh_8_0") is None, _mat_image("mesh_8_0")

        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=kb1_dat)
        st = mesh_stats()
        print("KB1 meshes=%d verts=%d polys=%d images=%d" % st[:4])
        assert st[0] == 67 and st[2] > 0 and st[3] == 4, st[:4]
        _check_kb1_textures("00004999.dat")
        out5 = OUT + ".kb1.dat"
        bpy.ops.export_scene.xvi_data(filepath=out5, wrap_dat=True, target_game="KB1")
        from xvi_xmdl_addon.container import parse_container as pc5

        subs5 = pc5(open(out5, "rb").read())
        print(
            "KB1 EXPORT subs:",
            [(s[:4], len(s)) for s in subs5],
            "size",
            os.path.getsize(out5),
        )
        assert [s[:4] for s in subs5] == [b"0IVX", b"TIM2", b"TIM2", b"TIM2"]
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=out5)
        st2 = mesh_stats()
        print("KB1 REIMPORT meshes=%d verts=%d polys=%d images=%d" % st2[:4])
        assert st2[0] == 67 and st2[3] == 4, st[:4]
        assert abs(st2[2] - st[2]) <= 20, (st2[2], st[2])
        _check_kb1_textures("xvi_roundtrip_out.dat.kb1.dat")
    else:
        print("KB1 sample not found, skipping KB1 import check")

    # TXR3 car (SLUS_208.31 entry 169): one global-index TIM2; light-part
    # SFCs carry GS CLAMP V windows offset in a taller buffer (mesh 60:
    # file V [0.76, 0.99] of a 64-tall buffer for a 16px picture).
    txr3_dat = os.path.join(
        WORKSPACE,
        "game-dumps",
        "SLUS_208.31.Tokyo Xtreme Racer 3 (SB01)",
        "BUILD_OUT",
        "00000169.dat",
    )
    if os.path.exists(txr3_dat):

        def _mesh60_vspan():
            o = bpy.data.objects["mesh_60_0"]
            uv = o.data.uv_layers.active.data
            vs = [d.uv.y for d in uv]
            return min(vs), max(vs)

        def _mesh60_uspan():
            o = bpy.data.objects["mesh_60_0"]
            uv = o.data.uv_layers.active.data
            us = [d.uv.x for d in uv]
            return min(us), max(us)

        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=txr3_dat)
        st = mesh_stats()
        print("TXR3 meshes=%d verts=%d polys=%d images=%d" % st[:4])
        assert st[0] == 150 and st[2] > 0, st[:4]
        vlo, vhi = _mesh60_vspan()
        assert vlo < 0.15 and vhi > 0.85, (
            vlo,
            vhi,
        )  # full picture height, not a sliver
        # U clamp transform: file U [0.527, 0.972] flips+widens to ~[0.06, 0.95]
        ulo, uhi = _mesh60_uspan()
        assert ulo < 0.15 and uhi > 0.85, (ulo, uhi)
        out6 = OUT + ".txr3.dat"
        bpy.ops.export_scene.xvi_data(filepath=out6, wrap_dat=True, target_game="TXR3")
        from xvi_xmdl_addon.container import parse_container as pc6

        subs6 = pc6(open(out6, "rb").read())
        print(
            "TXR3 EXPORT subs:",
            [(s[:4], len(s)) for s in subs6],
            "size",
            os.path.getsize(out6),
        )
        assert subs6[0][:4] == b"0IVX" and subs6[1][:4] == b"TIM2"
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=out6)
        st2 = mesh_stats()
        print("TXR3 REIMPORT meshes=%d verts=%d polys=%d images=%d" % st2[:4])
        assert st2[0] == 150, st2[:4]
        assert abs(st2[2] - st[2]) <= 20, (st2[2], st[2])
        vlo, vhi = _mesh60_vspan()
        assert vlo < 0.15 and vhi > 0.85, (vlo, vhi)
        ulo, uhi = _mesh60_uspan()
        assert ulo < 0.15 and uhi > 0.85, (ulo, uhi)
    else:
        print("TXR3 sample not found, skipping TXR3 import check")

    # KB3 pop-up headlights (SLUS_213.94 entry 1824): lamp OBJs store a
    # degree animation angle (-40.0) that must not be applied as a static
    # rotation - parser drops components beyond +-pi (see xvi.py).
    kb3p_dat = os.path.join(
        WORKSPACE,
        "game-dumps",
        "SLUS_213.94.Tokyo Xtreme Racer DRIFT 2 (KB3)",
        "BUILD_OUT",
        "00001824.dat",
    )
    if os.path.exists(kb3p_dat):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=kb3p_dat, post_kb2_face_generation=True)
        st = mesh_stats()
        print("KB3POP meshes=%d verts=%d polys=%d images=%d" % st[:4])
        assert st[0] == 53, st[:4]
        # Headlight meshes stay at the front of the car (no 131-deg orbit):
        # world-space bbox max X (Blender X = game X after the Rx90 conv
        # applied to empties; mesh verts carry game coords under the
        # parent empty) must be at the front bumper.
        for name in ("mesh_43_0", "mesh_44_0"):
            o = bpy.data.objects[name]
            xs = [(o.matrix_world @ Vector(c)).x for c in o.bound_box]
            assert max(xs) > 1.4, (name, max(xs))
            assert sum(abs(e) for e in o.parent.rotation_euler) < 0.01, (
                name,
                list(o.parent.rotation_euler),
            )
        # The dropped degree angles are stashed on the empties and must
        # be restored verbatim on KB3 export (not written as zeros).
        anchor = bpy.data.objects.get("mesh_41")
        assert anchor is not None and anchor.get("xmdl_raw_rotation"), (
            anchor.get("xmdl_raw_rotation") if anchor else None
        )
        out7 = OUT + ".kb3popup.dat"
        bpy.ops.export_scene.xvi_data(filepath=out7, wrap_dat=True, target_game="KB3")
        from xvi_xmdl_addon.container import parse_container as pc7
        from xvi_xmdl_addon.utilities.binary_reader import BinaryReader as BR7
        from xvi_xmdl_addon.xvi import XVI as XVI7

        x7 = XVI7(BR7(io.BytesIO(pc7(open(out7, "rb").read())[0])), True)
        raws = [info["rotationRaw"][2] for info in x7.objInfo]
        assert any(abs(r - 40.0) < 0.01 for r in raws), raws
        assert any(abs(r + 40.0) < 0.01 for r in raws), raws
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(filepath=out7, post_kb2_face_generation=True)
        st2 = mesh_stats()
        print("KB3POP REIMPORT meshes=%d verts=%d polys=%d images=%d" % st2[:4])
        assert st2[0] == 53, st2[:4]
        assert abs(st2[2] - st[2]) <= 20, (st2[2], st[2])
    else:
        print("KB3 popup sample not found, skipping KB3 popup check")

    # KB2 track (Haruna entries 5359..5593; tested on 5359..5360):
    # sections carry no textures - banks live in separate dats (group 0
    # = entry 5357 sub0's 100 pics). Import via the track mode and check
    # the assembled hierarchy, bank images, material links and that
    # tiling UVs (well outside [0,1]) survive with images attached.
    kb2_track_first = os.path.join(
        WORKSPACE,
        "game-dumps",
        "Kaido Battle 2 - Chain Reaction (Korea) (KB2)",
        "BUILD_OUT",
        "00005359.dat",
    )
    track_enabled = False
    try:
        prop = bpy.ops.import_scene.xvi_data.get_rna_type().properties["import_mode"]
        track_enabled = "KB2_TRACK" in {e.identifier for e in prop.enum_items}
    except Exception:
        track_enabled = False
    if os.path.exists(kb2_track_first) and track_enabled:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.xvi_data(
            filepath=kb2_track_first,
            import_mode="KB2_TRACK",
            track_first=5359,
            track_last=5360,
        )
        st = mesh_stats()
        print("KB2TRACK meshes=%d verts=%d polys=%d images=%d" % st[:4])
        assert bpy.data.objects.get("track_5359_5360") is not None
        assert st[0] == 48, st[:4]  # SFCs: 5359 (15+10) + 5360 (14+9)
        assert st[3] >= 100, st[:4]  # group-0 bank pictures decoded once
        linked = [
            m
            for m in bpy.data.materials
            if getattr(m, "xmdl_tex_group", None) == 0
            and m.node_tree
            and any(
                n.type == "TEX_IMAGE"
                and n.image
                and n.image.name.startswith("trackbank_g0")
                for n in m.node_tree.nodes
            )
        ]
        assert linked, "no group-0 material linked to a bank image"
        # Pictures with transparency get texture-alpha wired into the
        # Principled Alpha input; render method stays DITHERED (cutout).
        alpha_linked = []
        for m in linked:
            bsdf = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
            if bsdf.inputs["Alpha"].links:
                alpha_linked.append(m)
        assert alpha_linked, "no material has texture alpha linked"
        assert all(m.surface_render_method == "DITHERED" for m in alpha_linked), [
            m.surface_render_method for m in alpha_linked
        ]

        # Alpha linking is gated on the SFC gsTest ATE bit: road pic98
        # (ATE off, graded palette alphas) must NOT link, foliage pic0
        # (ATE on) must.
        def _mat_for_image(img_name):
            for m in bpy.data.materials:
                if not m.node_tree:
                    continue
                for n in m.node_tree.nodes:
                    if n.type == "TEX_IMAGE" and n.image and n.image.name == img_name:
                        return m
            return None

        def _alpha_linked(mat):
            bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
            return bool(bsdf.inputs["Alpha"].links)

        m98 = _mat_for_image("trackbank_g0_e5357_p98")
        assert m98 is not None and not _alpha_linked(m98), m98
        m0 = _mat_for_image("trackbank_g0_e5357_p0")
        assert m0 is not None and _alpha_linked(m0), m0
        umax = max(
            d.uv.x
            for o in bpy.context.scene.objects
            if o.type == "MESH" and o.data.uv_layers.active
            for d in o.data.uv_layers.active.data
        )
        print("KB2TRACK max U %.3f" % umax)
        assert umax > 2.0, umax  # tiling UVs preserved, not clamped
        # Bank pictures are GS-swizzled in the file (PictFormat != 0);
        # pic 23 is a checkerboard: de-swizzled pixels must alternate
        # pure white/black 16px apart (Blender rows are bottom-up).
        bank23 = bpy.data.images.get("trackbank_g0_e5357_p23")
        assert bank23 is not None and bank23.size[0] == 256 and bank23.size[1] == 128
        px = bank23.pixels[:]
        bw = bank23.size[0]

        def _gray(x, y_top):
            o = ((127 - y_top) * bw + x) * 4
            return px[o]

        assert _gray(8, 100) > 0.99 and _gray(24, 100) < 0.01, (
            _gray(8, 100),
            _gray(24, 100),
        )
        # LOD choice: first 0IVX per section is HIGH (15+14 SFCs here),
        # second is LOW (10+9); BOTH (above) sums to 48.
        for lod, expect_meshes, expect_root in (
            ("HIGH", 29, "track_5359_5360_high"),
            ("LOW", 19, "track_5359_5360_low"),
        ):
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.xvi_data(
                filepath=kb2_track_first,
                import_mode="KB2_TRACK",
                track_first=5359,
                track_last=5360,
                lod=lod,
            )
            st = mesh_stats()
            print(
                "KB2TRACK %s meshes=%d verts=%d polys=%d images=%d" % ((lod,) + st[:4])
            )
            assert bpy.data.objects.get(expect_root) is not None
            assert st[0] == expect_meshes, (lod, st[:4])
    else:
        print("KB2 track import disabled/sample missing, skipping KB2 track check")

    print("BLENDER ROUNDTRIP PASS")


main()

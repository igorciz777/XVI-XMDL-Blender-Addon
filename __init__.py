"""Import/Export XVI XMDL models (Genki PS2 games).

Packaging metadata lives in blender_manifest.toml (Blender 5.0+ extension);
there is no bl_info. See README.md for install instructions.
"""

import os
import traceback

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    IntProperty,
    IntVectorProperty,
    StringProperty,
)
from bpy.types import Context, Menu, Operator, Panel
from bpy_extras.io_utils import ExportHelper, ImportHelper


class ImportXVI(Operator, ImportHelper):
    """Load a XVI model file."""

    bl_idname = "import_scene.xvi_data"
    bl_label = "Import XVI model data"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ""
    filter_glob: StringProperty(default="*.xvi;*.dat", options={"HIDDEN"}, maxlen=255)
    files: CollectionProperty(type=bpy.types.OperatorFileListElement)

    clear_scene: BoolProperty(
        name="Clear scene",
        description="Clear everything from the scene",
        default=False,
    )

    post_kb2_face_generation: BoolProperty(
        name="Post Kaido Battle 2 Face Generation",
        description="Face generation for post-KB2 games (Kaido Battle 3 / "
        "Kaido Racer 2 / TXR DRIFT 2, Racing Battle: C1 Grand Prix): strip joins are marked "
        "by the ADC bit in each vertex Y value",
        default=False,
    )

    import_mode: EnumProperty(
        name="Import mode",
        description="File(s): import the selected file(s)",
        items=(
            ("FILE", "File(s)", "Import the selected file(s)"),
            # KB2 track range import is disabled until the other games'
            # track imports land (see import_xvi.import_track).
            # (
            #     "KB2_TRACK",
            #     "KB2 track range",
            #     "Import every KB2 course section in the entry range (same "
            #     "folder as the selected file), resolving the texture banks "
            #     "stored in separate dats around the sections",
            # ),
        ),
        default="FILE",
    )

    # track_first: IntProperty(
    #     name="Track first entry",
    #     description="First BUILD_OUT entry of the KB2 track (e.g. Haruna "
    #     "sections start at 5359)",
    #     default=5359,
    #     min=0,
    # )
    #
    # track_last: IntProperty(
    #     name="Track last entry",
    #     description="Last BUILD_OUT entry of the KB2 track (e.g. Haruna "
    #     "sections end at 5593)",
    #     default=5593,
    #     min=0,
    # )

    # lod: EnumProperty(
    #     name="LOD",
    #     description="For containers holding two 0IVX models (KB2 track "
    #     "sections): the first model is the high LOD and the "
    #     "second is the low LOD of the same section. Both "
    #     "imports every model (default)",
    #     items=(
    #         ("BOTH", "Both LODs", "Import all 0IVX models"),
    #         (
    #             "HIGH",
    #             "High LOD",
    #             "Import only the first 0IVX model (high LOD) of two-model containers",
    #         ),
    #         (
    #             "LOW",
    #             "Low LOD",
    #             "Import only the second 0IVX model (low LOD) of two-model containers",
    #         ),
    #     ),
    #     default="BOTH",
    # )

    def execute(self, context: Context) -> set[str]:
        from . import import_xvi

        try:
            # if self.import_mode == "KB2_TRACK":
            #     import_xvi.import_track(
            #         os.path.dirname(self.filepath),
            #         self.track_first,
            #         self.track_last,
            #         self.clear_scene,
            #         lod=self.lod,
            #     )
            # else:
            import_xvi.main(
                self.filepath,
                self.files,
                self.clear_scene,
                self.post_kb2_face_generation,
            )
        except Exception as e:
            traceback.print_exc()
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}


class ExportXVI(Operator, ExportHelper):
    """Export a XVI/XMDL model file."""

    bl_idname = "export_scene.xvi_data"
    bl_label = "Export XVI model data"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".xvi"
    filter_glob: StringProperty(default="*.xvi;*.dat", options={"HIDDEN"}, maxlen=255)

    use_selection: BoolProperty(
        name="Export selected only",
        description="Only export selected mesh objects (and their parents)",
        default=False,
    )

    wrap_dat: BoolProperty(
        name="Wrap in .dat container",
        description="Write a .dat container with the .xvi model and its textures",
        default=False,
    )

    target_game: EnumProperty(
        name="Target game",
        description="File layout to export",
        items=(
            (
                "KB2",
                "Kaido Battle 2 / Kaido Racer",
                "0IVX00.1/LDMX00.2/MRON00.2 with TIM2 textures",
            ),
            (
                "KB1",
                "Kaido Battle 1 / TXR Drift",
                "KB2 headers/versions; KB1 4-vector bbox & 0x0404 chunks; texture groups are TIM2 ordinal+1",
            ),
            (
                "RBC1",
                "Racing Battle: C1 Grand Prix",
                "KB2 headers/TIM2 container with packed post-KB2 chunks (0x65 UVs, 0x6A normals, ADC Y joins)",
            ),
            (
                "TXR3",
                "Tokyo Xtreme Racer 3 / Shutokou Battle 01",
                "KB2 packets (TXR3 slot immediates), one TIM2 with global picture indices; per-SFC CLAMP UV windows preserved",
            ),
            (
                "KB3",
                "Kaido Battle 3 / Kaido Racer 2 / TXR DRIFT 2",
                "All-00.1 layout with bare picture-stream textures",
            ),
        ),
        default="KB2",
    )

    def execute(self, context: Context) -> set[str]:
        from . import export_xvi

        try:
            export_xvi.export_xvi_data(
                self.filepath, self.use_selection, self.wrap_dat, self.target_game
            )
        except Exception as e:
            traceback.print_exc()
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}


_PSM_NAMES = {
    0x00: "CT32",
    0x01: "CT24",
    0x02: "CT16",
    0x03: "CT16S",
    0x13: "T8",
    0x14: "T4",
}


class MaterialPanel(Panel):
    """Texture slot + SFC template status for the active material."""

    bl_idname = "XVI_PT_material"
    bl_label = "Genki XMDL"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "material"

    @classmethod
    def poll(cls, context):
        return context.material is not None

    def draw(self, context):
        layout = self.layout
        mat = context.material
        layout.prop(mat, "xmdl_tex_group")
        layout.prop(mat, "xmdl_tex_index")
        grp = mat.xmdl_tex_group
        idxs = [
            img.get("xmdl_tex_index")
            for img in bpy.data.images
            if img.get("xmdl_tex_group") == grp
            and img.get("xmdl_tex_index") is not None
        ]
        nxt = (max(idxs) + 1) if idxs else 0
        layout.label(
            text="Next free index in group %d: %d (%d pictures)" % (grp, nxt, len(idxs))
        )
        layout.prop(mat, "xmdl_packet_mask", text="Packet mask (-1 = auto)")
        mask = mat.xmdl_packet_mask
        if mask < 0:
            layout.label(text="Packets: derived from mesh on export")
        else:
            bits = []
            for bit, name in ((1, "UV"), (2, "Normals"), (4, "Colors")):
                bits.append("%s %s" % (name, "on" if mask & bit else "off"))
            layout.label(text="Packets: " + ", ".join(bits))
        tmpl = mat.xmdl_sfc_words
        leg = mat.xmdl_sfc_template
        layout.label(
            text="SFC template full: %s, legacy: %s"
            % ("yes" if tmpl[0] >= 0 else "no", "yes" if leg[0] >= 0 else "no")
        )
        if mat.get("xmdl_uv_sx") is not None or mat.get("xmdl_uv_sy") is not None:
            layout.label(
                text="CLAMP UV: sx=%s ox=%s sy=%s oy=%s"
                % (
                    mat.get("xmdl_uv_sx"),
                    mat.get("xmdl_uv_ox"),
                    mat.get("xmdl_uv_sy"),
                    mat.get("xmdl_uv_oy"),
                )
            )
        if mat.get("xmdl_chunk_strips"):
            layout.label(text="Source chunk layout stashed (RBC1/KB3)")
        img = None
        if mat.node_tree:
            for node in mat.node_tree.nodes:
                if node.type == "TEX_IMAGE" and node.image is not None:
                    img = node.image
                    break
        layout.label(text="Texture:")
        if img is None:
            layout.label(text="  (no texture image node)")
            return
        layout.prop(img, "xmdl_psm", text="TIM2 PSM (-1 = auto)")
        psm = img.xmdl_psm
        layout.label(text="  Format: %s" % _PSM_NAMES.get(psm, "auto/unknown"))
        layout.label(
            text="  TEX0 %s  TEX1 %s" % (img.get("xmdl_tex0"), img.get("xmdl_tex1"))
        )
        layout.label(
            text="  Picture: %sx%s, image %s B, CLUT %s B"
            % (
                img.get("xmdl_pic_w"),
                img.get("xmdl_pic_h"),
                img.get("xmdl_img_size"),
                img.get("xmdl_clut_size"),
            )
        )
        layout.label(
            text="  Palette order stashed: %s, has alpha: %s"
            % (
                "yes" if img.get("xmdl_palette") else "no",
                "yes" if img.get("xmdl_has_alpha") else "no",
            )
        )


class ObjectPanel(Panel):
    """OBJ id/flags for the active object (imported parts keep their ids)."""

    bl_idname = "XVI_PT_object"
    bl_label = "Genki XMDL OBJ"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "object"

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type in ("MESH", "EMPTY")

    def draw(self, context):
        layout = self.layout
        obj = context.object
        if obj.get("xmdl_obj_id") is not None:
            layout.prop(obj, '["xmdl_obj_id"]', text="OBJ user id")
        else:
            layout.label(text="OBJ user id: (new object, assigned on export)")
        if obj.get("xmdl_obj_flags") is not None:
            layout.label(text="OBJ flags extra: 0x%02x" % int(obj["xmdl_obj_flags"]))
        if obj.get("xmdl_raw_rotation"):
            layout.label(text="KB3 raw rotation stashed (popup degrees)")
        if obj.get("xvi_import_root"):
            layout.label(text="Synthetic import root (dropped on export)")
        if obj.get("xvi_source_name"):
            layout.label(text="Source file: %s" % obj["xvi_source_name"])
        if obj.get("xvi_nested_slot") is not None:
            layout.label(text="Nested LOD slot: %s" % obj["xvi_nested_slot"])
        if obj.get("xvi_sub_template"):
            layout.label(text="Container subfile template stashed")


def menu_func_import(self: Menu, context: Context) -> None:
    self.layout.operator(ImportXVI.bl_idname, text="Genki XVI model file (.xvi/.dat)")


def menu_func_export(self: Menu, context: Context) -> None:
    self.layout.operator(ExportXVI.bl_idname, text="Genki XVI model file (.xvi/.dat)")


classes = (ImportXVI, ExportXVI, MaterialPanel, ObjectPanel)


def register() -> None:
    for cls in classes:
        bpy.utils.register_class(cls)
    # Statically-typed material properties (Blender 4.2+); stored per material
    # and read back on export. Deleting them in unregister() is required.
    bpy.types.Material.xmdl_tex_group = IntProperty(
        name="XMDL texture group",
        description="TIM2 ordinal in the source .dat container",
        default=0,
    )
    bpy.types.Material.xmdl_tex_index = IntProperty(
        name="XMDL texture index",
        description="Picture index within the TIM2 file",
        default=0,
    )
    # Import metadata for a 1:1 export: which vertex-attribute packets the
    # source SFC chunks carried (uv=1, normals=2, colors=4; -1 = not imported)
    # and the SFC header template words the exporter cannot derive.
    bpy.types.Material.xmdl_packet_mask = IntProperty(
        name="XMDL packet mask",
        description="Source SFC attribute packets (uv=1, normals=2, colors=4)",
        default=-1,
        min=-1,
    )
    bpy.types.Material.xmdl_sfc_template = IntVectorProperty(
        name="XMDL SFC template",
        description="Source SFC header words 0,1,15,16,18,20,21,22,26",
        size=9,
        default=(-1,) * 9,
    )
    # KB3 SFC header words 0..43 (two props: IntVectorProperty caps at 32).
    bpy.types.Material.xmdl_sfc_words = IntVectorProperty(
        name="XMDL SFC words",
        description="Source SFC header words 0..31 (KB3 export templates)",
        size=32,
        default=(-1,) * 32,
    )
    bpy.types.Material.xmdl_sfc_words_b = IntVectorProperty(
        name="XMDL SFC words B",
        description="Source SFC header words 32..43 (KB3 export templates)",
        size=12,
        default=(-1,) * 12,
    )
    bpy.types.Image.xmdl_psm = IntProperty(
        name="XMDL TIM2 PSM",
        description="GS pixel format of the source TIM2 picture (-1 = unknown)",
        default=-1,
    )
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)
    bpy.types.TOPBAR_MT_file_export.append(menu_func_export)


def unregister() -> None:
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)
    del bpy.types.Material.xmdl_tex_group
    del bpy.types.Material.xmdl_tex_index
    del bpy.types.Material.xmdl_packet_mask
    del bpy.types.Material.xmdl_sfc_template
    del bpy.types.Material.xmdl_sfc_words
    del bpy.types.Material.xmdl_sfc_words_b
    del bpy.types.Image.xmdl_psm
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

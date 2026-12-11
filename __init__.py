bl_info = {
    "name": "Import/Export XVI XMDL model format",
    "description": "Import and export XVI XMDL models mostly found in PS2 games made by Genki",
    "author": "GreenTrafficLight(original), igorciz777(fork)",
    "version": (1, 1, 0),
    "blender": (2, 92, 0),
    "location": "File > Import/Export > Genki XVI model file (.xvi/.dat)",
    "warning": "",
    "wiki_url": "",
    "tracker_url": "",
    "support": "COMMUNITY",
    "category": "Import-Export"}

import bpy

from bpy_extras.io_utils import ImportHelper, ExportHelper
from bpy.props import StringProperty, BoolProperty, EnumProperty, CollectionProperty
from bpy.types import Operator


class ImportXVI(Operator, ImportHelper):
    """Load a XVI model file"""
    bl_idname = "import_scene.xvi_data"
    bl_label = "Import XVI model data"

    filename_ext = ""
    filter_glob: StringProperty(default="*.xvi;*.dat", options={'HIDDEN'}, maxlen=255)

    # Selected files. Must be OperatorFileListElement (its .name is writable);
    # a generic PropertyGroup's .name is read-only, so the file browser could
    # never store the filename and imports hit a directory path.
    files: CollectionProperty(type=bpy.types.OperatorFileListElement)

    clear_scene: BoolProperty(
        name="Clear scene",
        description="Clear everything from the scene",
        default=False,
    )

    post_kb2_face_generation: BoolProperty(
        name="Post Kaido Battle 2 Face Generation",
        description="Face Generation for PS2 games post Kaido Battle 2",
        default=False,
    )  # To change ?

    def execute(self, context):
        from . import import_xvi
        import_xvi.main(self.filepath, self.files, self.clear_scene, self.post_kb2_face_generation)
        return {'FINISHED'}


class ExportXVI(Operator, ExportHelper):
    """Export a XVI/XMDL model file"""
    bl_idname = "export_scene.xvi_data"
    bl_label = "Export XVI model data"

    filename_ext = ".xvi"
    filter_glob: StringProperty(default="*.xvi;*.dat", options={'HIDDEN'}, maxlen=255)

    use_selection: BoolProperty(
        name="Export selected only",
        description="Only export selected mesh objects (and their parents)",
        default=False,
    )

    wrap_dat: BoolProperty(
        name="Wrap in KB2 .dat container",
        description="Write a Kaido Battle 2 .dat container around the .xvi subfile",
        default=False,
    )

    def execute(self, context):
        from . import export_xvi
        try:
            export_xvi.export_xvi_data(self.filepath, self.use_selection, self.wrap_dat)
        except Exception as e:
            self.report({'ERROR'}, str(e))
            raise
        return {'FINISHED'}


def menu_func_import(self, context):
    self.layout.operator(ImportXVI.bl_idname, text="Genki XVI model file (.xvi/.dat)")


def menu_func_export(self, context):
    self.layout.operator(ExportXVI.bl_idname, text="Genki XVI model file (.xvi/.dat)")


def register():
    bpy.utils.register_class(ImportXVI)
    bpy.utils.register_class(ExportXVI)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)
    bpy.types.TOPBAR_MT_file_export.append(menu_func_export)


def unregister():
    bpy.utils.unregister_class(ExportXVI)
    bpy.utils.unregister_class(ImportXVI)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    bpy.types.TOPBAR_MT_file_export.remove(menu_func_export)


if __name__ == "__main__":
    register()

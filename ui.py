# SPDX-License-Identifier: GPL-3.0-or-later
import bpy

from . import operators, prefs, preview, tris


class QuadJoinSettings(bpy.types.PropertyGroup):
    __annotations__ = dict(operators._settings_props())
    __annotations__.update(operators._result_props())
    __annotations__["live_scope"] = bpy.props.EnumProperty(
        name="Triangles On",
        description="Which meshes Show Triangles highlights",
        items=(
            ("SELECTED", "Selected", "The selected objects (and the "
             "objects in Edit Mode)"),
            ("SCENE", "Scene", "Every visible mesh object of the scene"),
        ),
        default="SELECTED", update=tris.scope_changed)


def _pass_settings(op, s):
    for k in operators.SETTING_KEYS:
        setattr(op, k, getattr(s, k))


class VIEW3D_PT_quad_join(bpy.types.Panel):
    bl_label = "Quad Join"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Quad Join"

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"}

    def draw_header_preset(self, context):
        self.layout.operator("mesh.quad_join_help", text="", icon="QUESTION",
                             emboss=False)

    def draw(self, context):
        layout = self.layout
        s = context.scene.quad_join
        layout.use_property_split = True
        layout.use_property_decorate = False
        if context.mode == "EDIT_MESH":
            hint = ("Seed: select quad, triangle or edge; "
                    "only its piece changes" if s.method == "LINES"
                    else "Works on the selected faces")
        else:
            hint = "Whole selected objects, automatic seeds"
        layout.label(text=hint, icon="INFO")
        operators._draw_settings(layout, s, context)
        if context.mode == "OBJECT":
            layout.separator()
            operators._draw_result(layout, s)

        layout.separator()
        row = layout.row(align=True)
        row.scale_y = 1.4
        op = row.operator("mesh.quad_join", icon="MOD_TRIANGULATE",
                          text="Join")
        _pass_settings(op, s)
        if context.mode == "OBJECT":
            op.result = s.result
            op.hide_original = s.hide_original

        row = layout.row(align=True)
        op = row.operator("mesh.quad_join_preview", icon="HIDE_OFF",
                          text="Preview")
        _pass_settings(op, s)
        if preview.is_active():
            row.operator("mesh.quad_join_preview_clear", icon="X", text="")

        if operators.LAST_REPORT:
            box = layout.box()
            for line in operators.LAST_REPORT:
                box.label(text=line)

        layout.separator()
        col = layout.column(align=True)
        col.use_property_split = False
        col.row(align=True).prop(s, "live_scope", expand=True)
        on = tris.is_active()
        col.operator("mesh.quad_join_tris_live", icon="OVERLAY",
                     text="Hide Triangles" if on else "Show Triangles",
                     depress=on)
        if on:
            n, k = tris.total()
            layout.label(text="Triangles: %d in %d object%s"
                         % (n, k, "" if k == 1 else "s"))


class VIEW3D_PT_quad_join_display(bpy.types.Panel):
    bl_label = "Display"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Quad Join"
    bl_parent_id = "VIEW3D_PT_quad_join"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        if not prefs.is_stored():
            self.layout.label(text="Install the extension to change these",
                              icon="INFO")
            return
        prefs.draw(self.layout, prefs.get())


def _menu_edit(self, context):
    self.layout.separator()
    self.layout.operator("mesh.quad_join_preview", text="Preview Quad Join")
    self.layout.operator("mesh.quad_join", text="Quad Join (Keep Sharp/Seams)")


def _menu_object(self, context):
    self.layout.separator()
    self.layout.operator("mesh.quad_join", text="Quad Join (Keep Sharp/Seams)")


classes = (QuadJoinSettings, VIEW3D_PT_quad_join,
           VIEW3D_PT_quad_join_display)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.quad_join = bpy.props.PointerProperty(type=QuadJoinSettings)
    bpy.types.VIEW3D_MT_edit_mesh_faces.append(_menu_edit)
    bpy.types.VIEW3D_MT_object.append(_menu_object)


def unregister():
    bpy.types.VIEW3D_MT_object.remove(_menu_object)
    bpy.types.VIEW3D_MT_edit_mesh_faces.remove(_menu_edit)
    del bpy.types.Scene.quad_join
    for c in reversed(classes):
        bpy.utils.unregister_class(c)

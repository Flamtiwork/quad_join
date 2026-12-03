# SPDX-License-Identifier: GPL-3.0-or-later
import math

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty

from . import core, preview

# last report shown in the sidebar panel: list of text lines
LAST_REPORT = []


def _settings_props():
    """Property definitions shared by the operators and the panel settings."""
    return {
        "angle_limit": FloatProperty(
            name="Max Angle",
            description="Largest bend between two triangles that may become "
                        "one quad",
            subtype="ANGLE", default=math.radians(40.0),
            min=0.0, max=math.pi, step=100),
        "shape_limit": FloatProperty(
            name="Max Shape Error",
            description="Largest deviation of a quad corner from 90 degrees. "
                        "Concave quads are never made",
            subtype="ANGLE", default=math.radians(40.0),
            min=0.0, max=math.radians(89.0), step=100),
        "keep_sharp": BoolProperty(
            name="Keep Sharp Edges",
            description="Never remove edges marked sharp", default=True),
        "keep_seam": BoolProperty(
            name="Keep UV Seams",
            description="Never remove edges marked as UV seams", default=True),
        "keep_material": BoolProperty(
            name="Keep Material Borders",
            description="Never join triangles with different materials",
            default=True),
        "keep_uv": BoolProperty(
            name="Keep UV Splits",
            description="Never join triangles whose UVs are not continuous "
                        "across the shared edge (any UV map)",
            default=True),
        "improve": BoolProperty(
            name="Maximize Quads",
            description="Re-pair neighbours after the first pass to leave "
                        "fewer triangles",
            default=True),
    }


SETTING_KEYS = tuple(_settings_props().keys())


def _make_settings(op):
    return core.Settings(**{k: getattr(op, k) for k in SETTING_KEYS})


def _edit_targets(context):
    objs = getattr(context, "objects_in_mode_unique_data", None) or \
        [context.edit_object]
    return [o for o in objs if o is not None and o.type == "MESH"]


def _object_targets(context):
    seen, out = set(), []
    for o in context.selected_objects:
        if o.type == "MESH" and o.data not in seen:
            seen.add(o.data)
            out.append(o)
    return out


def _poll(context):
    if context.mode == "EDIT_MESH":
        return True
    if context.mode == "OBJECT":
        return any(o.type == "MESH" for o in context.selected_objects)
    return False


def _set_report(lines):
    LAST_REPORT[:] = lines
    preview._redraw()


def _draw_settings(layout, data):
    col = layout.column()
    col.prop(data, "angle_limit")
    col.prop(data, "shape_limit")
    col.separator()
    col.prop(data, "keep_sharp")
    col.prop(data, "keep_seam")
    col.prop(data, "keep_material")
    col.prop(data, "keep_uv")
    col.prop(data, "improve")


class MESH_OT_quad_join(bpy.types.Operator):
    """Join pairs of triangles into quads without removing sharp edges, \
UV seams, material borders or UV splits"""
    bl_idname = "mesh.quad_join"
    bl_label = "Quad Join"
    bl_options = {"REGISTER", "UNDO"}

    __annotations__ = dict(_settings_props())
    __annotations__["result"] = EnumProperty(
        name="Result",
        description="Object Mode only: where to write the result",
        items=(
            ("COPY", "New Object", "Write the result into a copy named "
             "<name>_quads; the original is not changed"),
            ("REPLACE", "Replace", "Change the selected objects"),
        ),
        default="COPY")
    __annotations__["hide_original"] = BoolProperty(
        name="Hide Original",
        description="Hide the source object after making the copy",
        default=False)

    @classmethod
    def poll(cls, context):
        return _poll(context)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        _draw_settings(layout, self)
        if context.mode == "OBJECT":
            layout.separator()
            layout.prop(self, "result")
            if self.result == "COPY":
                layout.prop(self, "hide_original")

    def execute(self, context):
        settings = _make_settings(self)
        preview.clear()
        reports = []
        if context.mode == "EDIT_MESH":
            for ob in _edit_targets(context):
                bm = bmesh.from_edit_mesh(ob.data)
                faces = [f for f in bm.faces if f.select]
                if not faces:
                    continue
                reports.append(core.join_tris(bm, faces, settings))
                bmesh.update_edit_mesh(ob.data, loop_triangles=True,
                                       destructive=True)
        else:
            sources = _object_targets(context)
            targets = []
            for ob in sources:
                if self.result == "COPY":
                    tgt = _copy_object(context, ob)
                    if self.hide_original:
                        ob.hide_set(True)
                else:
                    tgt = ob
                targets.append(tgt)
                bm = bmesh.new()
                bm.from_mesh(tgt.data)
                reports.append(core.join_tris(bm, None, settings))
                bm.to_mesh(tgt.data)
                bm.free()
                tgt.data.update()
            if self.result == "COPY" and targets:
                for ob in sources:
                    ob.select_set(False)
                for t in targets:
                    t.select_set(True)
                context.view_layer.objects.active = targets[0]

        if not reports:
            self.report({"WARNING"}, "Nothing to do: no mesh faces selected")
            return {"CANCELLED"}
        rep = core.merge_reports(reports)
        lines = core.format_report(rep)
        _set_report(["Applied:"] + lines)
        self.report({"INFO"}, "; ".join(lines))
        return {"FINISHED"}


def _copy_object(context, ob):
    new = ob.copy()
    new.data = ob.data.copy()
    new.name = ob.name + "_quads"
    new.data.name = new.name
    cols = ob.users_collection or (context.scene.collection,)
    for c in cols:
        c.objects.link(new)
    return new


class MESH_OT_quad_join_preview(bpy.types.Operator):
    """Show which edges would be removed and which triangles would stay. \
The mesh is not changed"""
    bl_idname = "mesh.quad_join_preview"
    bl_label = "Preview Quad Join"
    bl_options = {"REGISTER"}

    __annotations__ = dict(_settings_props())

    @classmethod
    def poll(cls, context):
        return _poll(context)

    def draw(self, context):
        self.layout.use_property_split = True
        _draw_settings(self.layout, self)

    def execute(self, context):
        settings = _make_settings(self)
        preview.clear()
        reports = []
        edit = context.mode == "EDIT_MESH"
        targets = _edit_targets(context) if edit else _object_targets(context)
        for ob in targets:
            if edit:
                ob.update_from_editmode()
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            faces = [f for f in bm.faces if f.select] if edit else None
            if edit and not faces:
                bm.free()
                continue
            p = core.plan(bm, faces, settings)
            preview.collect(ob, bm, p)
            reports.append(planned_report(bm, p))
            bm.free()
        if not reports:
            self.report({"WARNING"}, "Nothing to preview")
            return {"CANCELLED"}
        preview.show()
        rep = core.merge_reports(reports)
        lines = core.format_report(rep)
        _set_report(["Preview (not applied):"] + lines)
        self.report({"INFO"}, "Preview: " + "; ".join(lines))
        return {"FINISHED"}


def planned_report(bm, the_plan):
    before = core.face_counts(bm.faces)
    n = len(the_plan.pairs)
    after = dict(before)
    after["tris"] -= 2 * n
    after["quads"] += n
    return {"before": before, "after": after, "joined": n,
            "left": core.summarize_left(the_plan),
            "tris_in_scope": the_plan.tris_in_scope}


class MESH_OT_quad_join_preview_clear(bpy.types.Operator):
    """Hide the Quad Join preview overlay"""
    bl_idname = "mesh.quad_join_preview_clear"
    bl_label = "Clear Preview"
    bl_options = {"REGISTER"}

    def execute(self, context):
        preview.clear()
        _set_report([])
        return {"FINISHED"}


classes = (
    MESH_OT_quad_join,
    MESH_OT_quad_join_preview,
    MESH_OT_quad_join_preview_clear,
)

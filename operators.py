# SPDX-License-Identifier: GPL-3.0-or-later
import math

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty

from . import core, preview, tris

# last report shown in the sidebar panel: list of text lines
LAST_REPORT = []


def _settings_props():
    """Property definitions shared by the operators and the panel settings."""
    return {
        "method": EnumProperty(
            name="Method",
            description="How triangles are paired",
            items=(
                ("LINES", "Grid Lines",
                 "Grow quads from seeds along the grid lines of the mesh, "
                 "like detriangulating by hand. Stops where a line does not "
                 "continue clearly"),
                ("SHAPE", "Best Shape",
                 "Pair triangles by the shape of the resulting quad, best "
                 "first (like Blender's Tris to Quads)"),
            ),
            default="LINES"),
        "line_angle": FloatProperty(
            name="Max Line Bend",
            description="Grid Lines: how much a grid line may bend at a "
                        "vertex and still count as continuing. Lower is "
                        "more accurate, higher grows further",
            subtype="ANGLE", default=math.radians(35.0),
            min=math.radians(5.0), max=math.radians(80.0), step=100),
        "shape_guard": FloatProperty(
            name="Shape Guard",
            description="Grid Lines, Object Mode: do not take a cell if its "
                        "triangles make a quad this much squarer with "
                        "another neighbour. Helps on regular triangulations "
                        "where growth switches to a lattice of diagonals; "
                        "leaves more triangles. 0 = off (default)",
            subtype="ANGLE", default=0.0,
            min=0.0, max=math.radians(60.0), step=100),
        "anchors": BoolProperty(
            name="Shape Anchors",
            description="Grid Lines, Object Mode: before growing, join the "
                        "pairs that are clearly each other's best partner "
                        "by shape in every zone. Helps where the direction "
                        "of the diagonals changes; pairs there are chosen "
                        "by shape, not by lines",
            default=False),
        "doubt": BoolProperty(
            name="Skip Doubtful",
            description="Grid Lines: cells at the edge of the grown area "
                        "whose lines disagree with a neighbouring quad are "
                        "not joined; their triangles stay and are shown as "
                        "doubtful",
            default=True),
        "fill": BoolProperty(
            name="Fill Remaining",
            description="Grid Lines: join the triangles left after growing "
                        "with Blender's Tris to Quads (no angle limits, "
                        "protected edges kept). More quads, but those are "
                        "paired by shape, not by lines",
            default=False),
        "angle_limit": FloatProperty(
            name="Max Angle",
            description="Best Shape: largest bend between two triangles "
                        "that may become one quad",
            subtype="ANGLE", default=math.radians(40.0),
            min=0.0, max=math.pi, step=100),
        "shape_limit": FloatProperty(
            name="Max Shape Error",
            description="Best Shape: largest deviation of a quad corner "
                        "from 90 degrees. Concave quads are never made",
            subtype="ANGLE", default=math.radians(40.0),
            min=0.0, max=math.radians(89.0), step=100),
        "improve": BoolProperty(
            name="Maximize Quads",
            description="Best Shape: re-pair neighbours after the first "
                        "pass to leave fewer triangles",
            default=True),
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
    }


SETTING_KEYS = tuple(_settings_props().keys())


def _make_settings(op, context):
    s = core.Settings(**{k: getattr(op, k) for k in SETTING_KEYS})
    # Grid Lines: Edit Mode = manual seeds (the selection), Object Mode =
    # automatic seeds over the whole object.
    if context.mode == "EDIT_MESH":
        s.seeds = "SELECTED"
        s.shape_guard = 0.0     # manual seed: pure line growth
        s.anchors = False
    else:
        s.seeds = "AUTO"
    return s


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


def _preview_gone():
    """The overlay removed itself (selection changed): drop its report."""
    if LAST_REPORT and LAST_REPORT[0].startswith("Preview"):
        LAST_REPORT[:] = []


preview.on_auto_clear = _preview_gone


def _scope(bm, settings, edit):
    """Faces the join may change. Object Mode: everything. Edit Mode:
    Grid Lines works on the connected pieces of mesh that hold the selected
    seed (other pieces of the object stay as they are); Best Shape works on
    the selected faces."""
    if not edit:
        return None
    if settings.method == "SHAPE":
        return [f for f in bm.faces if f.select]
    return core.islands_of_selection(bm) or None   # None: run reports "no seed"


def _draw_settings(layout, data, context):
    col = layout.column()
    col.prop(data, "method")
    if data.method == "LINES":
        col.prop(data, "line_angle")
        if context.mode != "EDIT_MESH":
            col.prop(data, "shape_guard")
            col.prop(data, "anchors")
        col.prop(data, "doubt")
        col.prop(data, "fill")
    else:
        col.prop(data, "angle_limit")
        col.prop(data, "shape_limit")
        col.prop(data, "improve")
    col.separator()
    col.prop(data, "keep_sharp")
    col.prop(data, "keep_seam")
    col.prop(data, "keep_material")
    col.prop(data, "keep_uv")


def _result_props():
    """Object Mode output settings of the join operator."""
    return {
        "result": EnumProperty(
            name="Result",
            description="Object Mode: where to write the result",
            items=(
                ("COPY", "New Object", "Write the result into a copy named "
                 "<name>_quads; the original is not changed"),
                ("REPLACE", "In Place", "Change the selected objects"),
            ),
            default="COPY"),
        "hide_original": BoolProperty(
            name="Hide Original",
            description="Hide the source object after making the copy",
            default=False),
    }


def _draw_result(layout, data):
    col = layout.column()
    col.prop(data, "result")
    if data.result == "COPY":
        col.prop(data, "hide_original")


def _select_only(bm, faces):
    for f in bm.faces:
        f.select_set(False)
    for f in faces:
        f.select_set(True)
    bm.select_flush_mode()


class MESH_OT_quad_join(bpy.types.Operator):
    """Turn triangles into quads without removing sharp edges, UV seams, \
material borders or UV splits"""
    bl_idname = "mesh.quad_join"
    bl_label = "Quad Join"
    bl_options = {"REGISTER", "UNDO"}

    __annotations__ = dict(_settings_props())
    __annotations__.update(_result_props())

    @classmethod
    def poll(cls, context):
        return _poll(context)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        _draw_settings(layout, self, context)
        if context.mode == "OBJECT":
            layout.separator()
            _draw_result(layout, self)

    def execute(self, context):
        settings = _make_settings(self, context)
        preview.clear()
        reports = []
        errors = []
        if context.mode == "EDIT_MESH":
            for ob in _edit_targets(context):
                bm = bmesh.from_edit_mesh(ob.data)
                faces = _scope(bm, settings, True)
                if faces is not None and not faces:
                    continue
                rep = core.run(bm, faces, settings)
                if rep.get("error"):
                    errors.append(rep["error"])
                    continue
                _select_only(bm, [bm.faces.get(vs) for vs, _n, _r in rep["_left_tris"]])
                reports.append(rep)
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
                reports.append(core.run(bm, None, settings))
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
            msg = errors[0] if errors else "Nothing to do: no mesh faces selected"
            _set_report([msg])
            self.report({"WARNING"}, msg)
            return {"CANCELLED"}
        rep = core.merge_reports(reports)
        lines = core.format_summary(rep)
        if context.mode == "EDIT_MESH" and sum(rep["left"].values()):
            lines[-1] += ", selected"
        _set_report(lines)
        self.report({"INFO"}, "Quad Join: " + "; ".join(lines))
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
        _draw_settings(self.layout, self, context)

    def execute(self, context):
        settings = _make_settings(self, context)
        preview.clear()
        reports, errors = [], []
        edit = context.mode == "EDIT_MESH"
        targets = _edit_targets(context) if edit else _object_targets(context)
        for ob in targets:
            if edit:
                ob.update_from_editmode()
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            faces = _scope(bm, settings, edit)
            if faces is not None and not faces:
                bm.free()
                continue
            edges0 = [(e.verts[0], e.verts[1]) for e in bm.edges]
            rep = core.run(bm, faces, settings)   # on a throwaway copy
            if rep.get("error"):
                errors.append(rep["error"])
                bm.free()
                continue
            kept = {frozenset(e.verts) for e in bm.edges}
            removed = [p for p in edges0 if frozenset(p) not in kept]
            preview.collect(ob, removed, rep["_left_tris"])
            reports.append(rep)
            bm.free()
        if not reports:
            msg = errors[0] if errors else "Nothing to preview"
            _set_report([msg])
            self.report({"WARNING"}, msg)
            return {"CANCELLED"}
        preview.show()
        rep = core.merge_reports(reports)
        lines = core.format_summary(rep)
        lines[0] = "Preview: " + lines[0]
        _set_report(lines)
        self.report({"INFO"}, "; ".join(lines))
        return {"FINISHED"}


class MESH_OT_quad_join_preview_clear(bpy.types.Operator):
    """Hide the Quad Join preview overlay"""
    bl_idname = "mesh.quad_join_preview_clear"
    bl_label = "Clear Preview"
    bl_options = {"REGISTER"}

    def execute(self, context):
        preview.clear()
        _set_report([])
        return {"FINISHED"}


HELP_SECTIONS = (
    ("Quad Join", (
        "Turns triangles into quads by removing edges only. No vertex moves.",
        "Sharp edges, UV seams, material borders and UV splits are kept",
        "(each can be switched off below).",
    )),
    ("Object Mode: automatic", (
        "Works on the whole selected objects. Seeds are found automatically:",
        "the most rectangular triangle pairs, calm areas first.",
        "Result: a copy <name>_quads (default) or In Place.",
    )),
    ("Edit Mode: manual seed", (
        "Select a seed: a quad, a triangle, or an edge between two triangles.",
        "Only the connected piece of mesh that holds the seed is changed;",
        "other pieces of the object stay as they are. Several seeds in",
        "several pieces work too. Remaining triangles get selected.",
    )),
    ("Method: Grid Lines", (
        "Grows quads from the seed along the grid lines, like by hand: edges",
        "that continue the sides of finished quads stay, the diagonal of the",
        "next cell is removed. Stops where a line does not continue clearly.",
        "Max Line Bend: how much a line may bend and still continue.",
        "Shape Guard, Shape Anchors (Object Mode, off by default): optional",
        "help for regular triangulations where growth switches to a lattice of",
        "diagonals. They pair by shape in places, so more triangles are left.",
        "Skip Doubtful: a cell at the edge of the grown area whose sides do",
        "not continue a neighbouring quad is not joined; its triangles stay.",
        "Fill Remaining: join the rest with Blender's Tris to Quads.",
    )),
    ("Method: Best Shape", (
        "Pairs triangles by the shape of the quad, best first (like Tris to",
        "Quads). Max Angle / Max Shape Error limit the pairs. In Edit Mode it",
        "works on the selected faces.",
    )),
    ("Show Triangles", (
        "Live highlight: every triangle is drawn red with its own outline,",
        "on the selected objects or on all visible meshes of the scene, in",
        "Object Mode and in Edit Mode. Delete a triangle or join two into a",
        "quad and the highlight goes away. Base mesh, modifiers not applied.",
    )),
    ("Display", (
        "Colors, opacity, line widths and X-ray of Show Triangles and Preview,",
        "and the surface offset: section Display at the bottom of the panel.",
    )),
    ("Preview and report", (
        "Preview draws the plan without changing the mesh: green = edges to",
        "remove; triangles that stay are outlined (yellow) and filled: orange = protected edge, red = line does",
        "not continue / doubtful cell / limits, blue = border or no free",
        "neighbour. It disappears when the selection or the mode changes.",
        "The report shows the new quads and the triangles left.",
        "After Join, F9 (Adjust Last Operation) changes the settings.",
    )),
)


class MESH_OT_quad_join_help(bpy.types.Operator):
    """How Quad Join works"""
    bl_idname = "mesh.quad_join_help"
    bl_label = "Quad Join Help"
    bl_options = {"INTERNAL"}

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=520)

    def draw(self, context):
        col = self.layout.column(align=True)
        for title, lines in HELP_SECTIONS:
            col.label(text=title, icon="DOT")
            for line in lines:
                col.label(text="    " + line)
            col.separator()

    def execute(self, context):
        return {"FINISHED"}


class MESH_OT_quad_join_tris_live(bpy.types.Operator):
    """Highlight every triangle in red, live: the highlight follows the mesh \nwhile you edit it. Nothing is changed"""
    bl_idname = "mesh.quad_join_tris_live"
    bl_label = "Show Triangles"
    bl_options = {"REGISTER"}

    def execute(self, context):
        if tris.is_active():
            tris.stop()
        else:
            tris.start(context)
        return {"FINISHED"}


classes = (
    MESH_OT_quad_join_tris_live,
    MESH_OT_quad_join,
    MESH_OT_quad_join_preview,
    MESH_OT_quad_join_preview_clear,
    MESH_OT_quad_join_help,
)

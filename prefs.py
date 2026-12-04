# SPDX-License-Identifier: GPL-3.0-or-later
"""Display settings of the two overlays (Show Triangles and Preview).

Stored in the add-on preferences, so they are kept between sessions and
files. ``get()`` returns the preferences, or the defaults when the package
runs without being installed as an add-on (tests, scripts)."""

import types

import bpy
from bpy.props import BoolProperty, FloatProperty, FloatVectorProperty

# name: (default, label, description, kind)
_SPEC = (
    # Show Triangles
    ("tri_color", (1.0, 0.05, 0.05), "Color",
     "Show Triangles: fill color of a triangle", "color"),
    ("tri_opacity", 0.45, "Opacity",
     "Show Triangles: opacity of the fill (0 = no fill)", "factor"),
    ("tri_outline", True, "Outlines",
     "Show Triangles: draw the three edges of every triangle", "bool"),
    ("tri_outline_color", (1.0, 0.0, 0.0), "Outline Color",
     "Show Triangles: color of the triangle edges", "color"),
    ("tri_line_width", 1.5, "Outline Width",
     "Show Triangles: width of the triangle edges, pixels", "width"),
    ("tri_xray", False, "X-Ray",
     "Show Triangles: draw through the mesh, so triangles on the far side "
     "and behind other objects are visible too", "bool"),
    # Preview
    ("pv_remove_color", (0.1, 1.0, 0.25), "Edges to Remove",
     "Preview: color of the edges the join removes", "color"),
    ("pv_keep_color", (1.0, 0.85, 0.0), "Edges of Kept Triangles",
     "Preview: color of the edges of the triangles the join leaves", "color"),
    ("pv_keep_edges", True, "Show Edges of Kept Triangles",
     "Preview: outline the triangles the join leaves", "bool"),
    ("pv_line_width", 2.5, "Line Width",
     "Preview: width of the lines, pixels", "width"),
    ("pv_fill", True, "Fill Kept Triangles",
     "Preview: fill the triangles the join leaves, colored by reason",
     "bool"),
    ("pv_protected_color", (1.0, 0.55, 0.0), "Protected",
     "Preview: triangles kept by a sharp edge, UV seam, material border or "
     "UV split", "color"),
    ("pv_geometry_color", (1.0, 0.1, 0.1), "Lines / Doubtful",
     "Preview: triangles kept because the grid line does not continue, the "
     "cell is doubtful, or by the angle / shape limit", "color"),
    ("pv_other_color", (0.25, 0.45, 1.0), "Border / No Neighbour",
     "Preview: triangles at the mesh border or without a free neighbour",
     "color"),
    ("pv_opacity", 0.45, "Fill Opacity",
     "Preview: opacity of the fill of the kept triangles", "factor"),
    ("pv_xray", False, "X-Ray",
     "Preview: draw through the mesh", "bool"),
    # both
    ("lift", 1.0, "Surface Offset",
     "How far the overlays are lifted off the surface. Raise it if the "
     "overlay flickers or sinks into the mesh, lower it if it floats",
     "lift"),
)

DEFAULTS = {name: default for name, default, _l, _d, _k in _SPEC}
_FALLBACK = types.SimpleNamespace(**DEFAULTS)

TRI_KEYS = ("tri_color", "tri_opacity", "tri_outline", "tri_outline_color",
            "tri_line_width", "tri_xray")
PREVIEW_KEYS = ("pv_remove_color", "pv_keep_edges", "pv_keep_color",
                "pv_line_width", "pv_fill", "pv_opacity",
                "pv_protected_color", "pv_geometry_color", "pv_other_color",
                "pv_xray")


def get():
    """The display settings (add-on preferences, or the defaults)."""
    try:
        addon = bpy.context.preferences.addons.get(__package__)
    except Exception:
        addon = None
    p = getattr(addon, "preferences", None)
    return p if p is not None else _FALLBACK


def is_stored():
    return get() is not _FALLBACK


def rgba(color, alpha=1.0):
    return (color[0], color[1], color[2], alpha)


def _changed(_self, _context):
    # late imports: the overlays import this module
    from . import preview, tris
    tris.settings_changed()
    preview.settings_changed()


def _props():
    out = {}
    for name, default, label, desc, kind in _SPEC:
        if kind == "color":
            out[name] = FloatVectorProperty(
                name=label, description=desc, subtype="COLOR", size=3,
                min=0.0, max=1.0, default=default, update=_changed)
        elif kind == "factor":
            out[name] = FloatProperty(
                name=label, description=desc, subtype="FACTOR",
                min=0.0, max=1.0, default=default, update=_changed)
        elif kind == "width":
            out[name] = FloatProperty(
                name=label, description=desc, min=0.5, max=10.0,
                step=50, precision=1, default=default, update=_changed)
        elif kind == "lift":
            out[name] = FloatProperty(
                name=label, description=desc, min=0.0, max=20.0,
                step=10, precision=2, default=default, update=_changed)
        else:
            out[name] = BoolProperty(
                name=label, description=desc, default=default,
                update=_changed)
    return out


def draw(layout, p):
    """The settings UI, shared by the preferences and the sidebar panel."""
    layout.use_property_split = True
    layout.use_property_decorate = False

    col = layout.column()
    col.label(text="Show Triangles", icon="OVERLAY")
    col.prop(p, "tri_color")
    col.prop(p, "tri_opacity")
    col.prop(p, "tri_outline")
    sub = col.column()
    sub.active = p.tri_outline
    sub.prop(p, "tri_outline_color")
    sub.prop(p, "tri_line_width")
    col.prop(p, "tri_xray")

    layout.separator()
    col = layout.column()
    col.label(text="Preview", icon="HIDE_OFF")
    col.prop(p, "pv_remove_color")
    col.prop(p, "pv_keep_edges")
    sub = col.column()
    sub.active = p.pv_keep_edges
    sub.prop(p, "pv_keep_color")
    col.prop(p, "pv_line_width")
    col.prop(p, "pv_fill")
    sub = col.column()
    sub.active = p.pv_fill
    sub.prop(p, "pv_opacity")
    sub.prop(p, "pv_protected_color")
    sub.prop(p, "pv_geometry_color")
    sub.prop(p, "pv_other_color")
    col.prop(p, "pv_xray")

    layout.separator()
    col = layout.column()
    col.prop(p, "lift")
    col.operator("mesh.quad_join_display_reset", icon="LOOP_BACK")


class QuadJoinPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    __annotations__ = _props()

    def draw(self, _context):
        draw(self.layout, self)


class MESH_OT_quad_join_display_reset(bpy.types.Operator):
    """Set every display setting of Quad Join back to its default"""
    bl_idname = "mesh.quad_join_display_reset"
    bl_label = "Reset Display Settings"
    bl_options = {"INTERNAL"}

    def execute(self, _context):
        p = get()
        for name, default in DEFAULTS.items():
            setattr(p, name, default)
        _changed(None, None)
        return {"FINISHED"}


classes = (QuadJoinPreferences, MESH_OT_quad_join_display_reset)

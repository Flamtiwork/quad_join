# SPDX-License-Identifier: GPL-3.0-or-later
"""Viewport overlay that shows a planned join without changing the mesh.

Green lines: edges that will be removed.
Triangles that stay: orange = protected (sharp / seam / material / UV),
red = the grid line does not continue, or the angle / shape limit,
blue = mesh border or no free neighbour triangle.
The overlay is a snapshot in world space; it is cleared on file load and
after applying the join.
"""

import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from . import core

COLOR_EDGE = (0.1, 1.0, 0.25, 1.0)
COLOR_PROTECTED = (1.0, 0.55, 0.0, 0.45)
COLOR_GEOMETRY = (1.0, 0.1, 0.1, 0.45)
COLOR_OTHER = (0.25, 0.45, 1.0, 0.45)

_state = {
    "handle": None,
    "lines": [],                       # [co, co, ...] pairs
    "tris": {"protected": [], "geometry": [], "other": []},
    "batches": None,
}


def is_active():
    return _state["handle"] is not None


def _group(reason):
    if reason in core.PROTECTED:
        return "protected"
    if reason in core.GEOMETRY:
        return "geometry"
    return "other"


def collect(obj, removed, left):
    """Add one object to the overlay. ``removed``: [(vert, vert)] edges that
    the join removes; ``left``: [(verts, normal, reason)] triangles that
    stay. Object space."""
    mw = obj.matrix_world
    dims = max(obj.dimensions) if max(obj.dimensions) > 0 else 1.0
    offset = dims * 5e-4  # lift overlay off the surface to avoid z-fighting
    nmat = mw.to_3x3().inverted_safe().transposed()

    def lift(v, n):
        w = mw @ v.co
        wn = nmat @ n
        if wn.length_squared > 0:
            w = w + wn.normalized() * offset
        return w.to_tuple()

    for va, vb in removed:
        n = va.normal + vb.normal
        _state["lines"].append(lift(va, n))
        _state["lines"].append(lift(vb, n))
    for verts, normal, reason in left:
        bucket = _state["tris"][_group(reason)]
        for v in verts:
            bucket.append(lift(v, normal))
    _state["batches"] = None


def clear():
    _state["lines"] = []
    _state["tris"] = {"protected": [], "geometry": [], "other": []}
    _state["batches"] = None
    if _state["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_state["handle"], "WINDOW")
        _state["handle"] = None
    _redraw()


def show():
    if _state["handle"] is None:
        _state["handle"] = bpy.types.SpaceView3D.draw_handler_add(
            _draw, (), "WINDOW", "POST_VIEW")
    _redraw()


def _redraw():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _build():
    tri_shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    line_shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    batches = []
    colors = {"protected": COLOR_PROTECTED, "geometry": COLOR_GEOMETRY,
              "other": COLOR_OTHER}
    for key, coords in _state["tris"].items():
        if coords:
            batches.append((tri_shader, batch_for_shader(
                tri_shader, "TRIS", {"pos": coords}), colors[key], False))
    if _state["lines"]:
        batches.append((line_shader, batch_for_shader(
            line_shader, "LINES", {"pos": _state["lines"]}), COLOR_EDGE, True))
    _state["batches"] = batches


def _draw():
    try:
        if _state["batches"] is None:
            _build()
        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("LESS_EQUAL")
        viewport = gpu.state.viewport_get()
        for shader, batch, color, is_line in _state["batches"]:
            shader.bind()
            shader.uniform_float("color", color)
            if is_line:
                shader.uniform_float("viewportSize", (viewport[2], viewport[3]))
                shader.uniform_float("lineWidth", 2.5)
            batch.draw(shader)
    finally:
        gpu.state.depth_test_set("NONE")
        gpu.state.blend_set("NONE")

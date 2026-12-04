# SPDX-License-Identifier: GPL-3.0-or-later
"""Live triangle highlight.

While it is on, every triangle of the target meshes is drawn red in the
viewport, each with its own outline. The overlay follows the mesh: a triangle
that was deleted, or two triangles that were joined into a quad, stop being
highlighted. Works in Object Mode and in Edit Mode, on the selected objects
or on every visible mesh of the scene. Nothing in the mesh is changed.

Geometry is read from the base mesh (modifiers are not applied). It is
re-read shortly after Blender reports a change, not on every redraw.
"""

import time

import bmesh
import bpy
import gpu
import numpy as np
from bpy.app.handlers import persistent
from gpu_extras.batch import batch_for_shader

from . import prefs

DEBOUNCE = 0.12      # seconds between a change and re-reading the mesh
LIFT = 3e-4          # overlay offset along the normal, relative to the size

_state = {
    "handle": None,
    "cache": {},        # mesh name -> entry
    "dirty": set(),     # mesh names to re-read
    "timer": False,
    "total": 0,         # triangles highlighted now
    "objects": 0,
    "cost": 0.0,        # seconds the last re-read took
}


def is_active():
    return _state["handle"] is not None


def total():
    """(triangles, objects) highlighted at the last refresh."""
    return _state["total"], _state["objects"]


def _scope(context):
    s = getattr(context.scene, "quad_join", None)
    return getattr(s, "live_scope", "SELECTED")


def targets(context):
    """Mesh objects to highlight, one per mesh datablock."""
    if _scope(context) == "SCENE":
        objs = [o for o in context.scene.objects if o.type == "MESH"]
    else:
        objs = [o for o in context.selected_objects if o.type == "MESH"]
        for o in getattr(context, "objects_in_mode", None) or ():
            if o.type == "MESH" and o not in objs:
                objs.append(o)
    out, seen = [], set()
    for o in objs:
        try:
            if not o.visible_get():
                continue
        except RuntimeError:
            continue
        if o.data.name_full in seen:
            continue
        seen.add(o.data.name_full)
        out.append(o)
    return out


def _read_object_mode(me):
    n = len(me.polygons)
    if not n:
        return np.empty((0, 3, 3), np.float32)
    total_ = np.empty(n, np.int32)
    start = np.empty(n, np.int32)
    me.polygons.foreach_get("loop_total", total_)
    me.polygons.foreach_get("loop_start", start)
    start = start[total_ == 3]
    if not len(start):
        return np.empty((0, 3, 3), np.float32)
    lv = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", lv)
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    return co[lv[start[:, None] + np.arange(3)]]


def _read_edit_mode(me):
    bm = bmesh.from_edit_mesh(me)
    flat = [c for f in bm.faces if len(f.verts) == 3 and not f.hide
            for v in f.verts for c in v.co]
    return np.array(flat, np.float32).reshape(-1, 3, 3)


def read(ob):
    """Cache entry for one object: its triangles in object space."""
    me = ob.data
    edit = ob.mode == "EDIT"
    tris = _read_edit_mode(me) if edit else _read_object_mode(me)
    n = len(tris)
    if n:
        nrm = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        length = np.linalg.norm(nrm, axis=1, keepdims=True)
        nrm = nrm / np.maximum(length, 1e-20)
        size = float((tris.max(axis=(0, 1)) - tris.min(axis=(0, 1))).max())
        tris = tris + nrm[:, None, :] * (size * LIFT * prefs.get().lift)
    return {
        "edit": edit,
        "count": n,
        "fill": np.ascontiguousarray(tris.reshape(-1, 3), np.float32),
        "lines": np.ascontiguousarray(
            tris[:, (0, 1, 1, 2, 2, 0)].reshape(-1, 3), np.float32),
        "batches": None,
    }


def refresh(context):
    """Re-read the changed meshes of the current targets. Returns the number
    of highlighted triangles."""
    t0 = time.perf_counter()
    cache = _state["cache"]
    objs = targets(context)
    dirty = _state["dirty"]
    _state["dirty"] = set()
    names = set()
    count = 0
    for ob in objs:
        name = ob.data.name_full
        names.add(name)
        entry = cache.get(name)
        if (entry is None or name in dirty
                or entry["edit"] != (ob.mode == "EDIT")):
            try:
                entry = cache[name] = read(ob)
            except Exception:
                cache.pop(name, None)
                continue
        count += entry["count"]
    for name in list(cache):
        if name not in names:
            del cache[name]
    _state["total"] = count
    _state["objects"] = len(names)
    _state["cost"] = time.perf_counter() - t0
    return count


def _redraw():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _tick():
    _state["timer"] = False
    if not is_active():
        return None
    try:
        refresh(bpy.context)
    except Exception:
        pass
    _redraw()
    return None


def _schedule():
    if not _state["timer"] and is_active():
        _state["timer"] = True
        # heavy meshes are re-read less often, so editing stays smooth
        bpy.app.timers.register(
            _tick, first_interval=max(DEBOUNCE, 4.0 * _state["cost"]))


@persistent
def _on_depsgraph(_scene, depsgraph):
    if not is_active():
        return
    for u in depsgraph.updates:
        idb = u.id
        if isinstance(idb, bpy.types.Mesh):
            _state["dirty"].add(idb.original.name_full)
        elif (isinstance(idb, bpy.types.Object) and idb.type == "MESH"
              and u.is_updated_geometry):
            data = idb.original.data
            if data is not None:
                _state["dirty"].add(data.name_full)
    if _state["dirty"]:
        _schedule()


@persistent
def _on_undo(*_args):
    if is_active():
        _state["cache"].clear()
        _schedule()


def _batches(entry):
    fill_shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    line_shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    entry["batches"] = (
        (fill_shader, batch_for_shader(fill_shader, "TRIS",
                                       {"pos": entry["fill"]})),
        (line_shader, batch_for_shader(line_shader, "LINES",
                                       {"pos": entry["lines"]})),
    )


def settings_changed():
    """Display settings changed. Colors apply on the next redraw; the
    surface offset is baked into the cache, so it is re-read."""
    if not is_active():
        return
    lift = prefs.get().lift
    if _state.get("lift") != lift:
        _state["lift"] = lift
        _state["cache"].clear()
        _schedule()
    _redraw()


def _draw():
    context = bpy.context
    p = prefs.get()
    fill = p.tri_opacity > 0.0
    cache = _state["cache"]
    stale = False
    try:
        objs = targets(context)
    except Exception:
        return
    if len(objs) != _state["objects"]:
        stale = True
    try:
        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("NONE" if p.tri_xray else "LESS_EQUAL")
        gpu.state.face_culling_set("NONE")
        viewport = gpu.state.viewport_get()
        for ob in objs:
            entry = cache.get(ob.data.name_full)
            if entry is None or entry["edit"] != (ob.mode == "EDIT"):
                stale = True
                if entry is None:
                    continue
            if not entry["count"]:
                continue
            if entry["batches"] is None:
                _batches(entry)
            (fs, fb), (ls, lb) = entry["batches"]
            with gpu.matrix.push_pop():
                gpu.matrix.multiply_matrix(ob.matrix_world)
                if fill:
                    fs.bind()
                    fs.uniform_float("color",
                                     prefs.rgba(p.tri_color, p.tri_opacity))
                    fb.draw(fs)
                if p.tri_outline:
                    ls.bind()
                    ls.uniform_float("color",
                                     prefs.rgba(p.tri_outline_color))
                    ls.uniform_float("viewportSize",
                                     (viewport[2], viewport[3]))
                    ls.uniform_float("lineWidth", p.tri_line_width)
                    lb.draw(ls)
    finally:
        gpu.state.depth_test_set("NONE")
        gpu.state.blend_set("NONE")
    if stale:      # selection, visibility or mode changed
        _schedule()


def start(context):
    if is_active():
        return
    _state["cache"].clear()
    _state["dirty"] = set()
    _state["lift"] = prefs.get().lift
    _state["handle"] = bpy.types.SpaceView3D.draw_handler_add(
        _draw, (), "WINDOW", "POST_VIEW")
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    for h in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_undo not in h:
            h.append(_on_undo)
    refresh(context)
    _redraw()


def stop():
    if _state["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_state["handle"], "WINDOW")
        _state["handle"] = None
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    for h in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_undo in h:
            h.remove(_on_undo)
    _state["cache"].clear()
    _state["dirty"] = set()
    _state["total"] = 0
    _state["objects"] = 0
    _redraw()


def scope_changed(_self, context):
    if is_active():
        refresh(context)
        _redraw()

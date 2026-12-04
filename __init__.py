# SPDX-License-Identifier: GPL-3.0-or-later
"""Quad Join: join triangles into quads without dissolving sharp edges,
UV seams, material borders or UV splits, with a preview and a report."""

import bpy
from bpy.app.handlers import persistent

from . import core, grow, operators, prefs, preview, tris, ui

__all__ = ("core", "grow")


@persistent
def _on_load(_dummy):
    preview.clear()
    tris.stop()
    operators.LAST_REPORT.clear()


def register():
    for c in prefs.classes:
        bpy.utils.register_class(c)
    for c in operators.classes:
        bpy.utils.register_class(c)
    ui.register()
    bpy.app.handlers.load_pre.append(_on_load)


def unregister():
    if _on_load in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load)
    preview.clear()
    tris.stop()
    ui.unregister()
    for c in reversed(operators.classes):
        bpy.utils.unregister_class(c)
    for c in reversed(prefs.classes):
        bpy.utils.unregister_class(c)

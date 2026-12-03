# SPDX-License-Identifier: GPL-3.0-or-later
"""Triangles -> quads core.

Pure ``bmesh`` / ``mathutils`` code, no ``bpy`` operators, so it can be used
from scripts and tested in background Blender.

Two methods (``Settings.method``):

* ``"LINES"`` (default): grow quads from seeds along the grid lines of the
  mesh, see ``grow.py``. Optionally the triangles left after growing are
  joined by Blender's own ``join_triangles`` (``Settings.fill``).
* ``"SHAPE"``: pair triangles by the shape of the resulting quad, described
  below.

In both methods protected edges (sharp, seam, material border, UV split) are
never removed and no vertex moves.

The SHAPE algorithm:

1. Every interior edge shared by two triangles of the working set is a
   candidate. An edge is rejected when it is protected (Mark Sharp, UV seam,
   material border, UV discontinuity), when the two triangles bend more than
   the angle limit, or when the resulting quad would be concave or too far
   from rectangular (shape limit).
2. Accepted candidates are scored (lower is better) and paired greedily,
   best first; each triangle is used at most once.
3. Optionally the pairing is improved by local re-pairing: an unpaired
   triangle A next to a paired triangle B (partner C) takes B, and C moves to
   another free neighbour D. This raises the number of quads without making
   any single quad worse than the limits allow.
4. The chosen edges are removed by joining each pair into one face, so no
   vertex moves and loop data (UVs, colors) stays as it was.
"""

import math
from dataclasses import dataclass, field

import bmesh

from . import grow as _grow

# Why a triangle was left as a triangle. For a triangle with several blocked
# edges the reason with the lowest index is reported: protected edges come
# before geometry limits, because a triangle next to a sharp edge or seam
# usually has only poor (skewed) partners on its other sides.
REASONS = (
    "sharp",     # the edge is marked sharp
    "seam",      # the edge is a UV seam
    "material",  # the edge is a material border
    "uv",        # UV coordinates are not continuous across the edge
    "doubt",     # LINES: a doubtful cell, taken back after growing
    "lines",     # LINES: the grid line does not continue unambiguously
    "angle",     # the two triangles bend more than the angle limit
    "shape",     # the quad would be concave, degenerate or too skewed
    "paired",    # every neighbour triangle already went into a quad
    "boundary",  # open edge, non-manifold edge, or the neighbour is not a
                 # triangle of the working set
)
_RANK = {r: i for i, r in enumerate(REASONS)}

PROTECTED = frozenset(("uv", "material", "seam", "sharp"))
GEOMETRY = frozenset(("angle", "shape", "lines", "doubt"))

_UV_EPS = 1e-6
# Re-pairing may make a quad at most this much worse (in score units, where
# 1.0 = a quad exactly at the shape or angle limit) than the one it breaks.
IMPROVE_TOLERANCE = 0.25
_HALF_PI = math.pi * 0.5


@dataclass
class Settings:
    method: str = "LINES"                     # "LINES" or "SHAPE"
    # LINES
    seeds: str = "AUTO"                       # "AUTO" or "SELECTED"
    line_angle: float = math.radians(35.0)    # max bend of a grid line
    shape_guard: float = 0.0                  # 0 = off, see grow.grow()
    anchors: bool = False                     # shape-confident pairs first
    doubt: bool = True                        # take back doubtful cells
    fill: bool = False                        # join the rest with Blender
    # SHAPE
    angle_limit: float = math.radians(40.0)  # max bend between the two tris
    shape_limit: float = math.radians(40.0)  # max corner deviation from 90 deg
    improve: bool = True
    # both
    keep_sharp: bool = True
    keep_seam: bool = True
    keep_material: bool = True
    keep_uv: bool = True


@dataclass
class Plan:
    """Result of planning, before anything is changed."""
    pairs: list = field(default_factory=list)  # [(edge, face_a, face_b)]
    left: dict = field(default_factory=dict)   # {face: reason}
    tris_in_scope: int = 0


# ---------------------------------------------------------------------------
# geometry helpers

def _corner_angle(face, vert):
    """Interior angle of a triangle at ``vert`` or ``None`` if degenerate."""
    for loop in face.loops:
        if loop.vert is vert:
            a = loop.link_loop_prev.vert.co - vert.co
            b = loop.link_loop_next.vert.co - vert.co
            if a.length_squared == 0.0 or b.length_squared == 0.0:
                return None
            return a.angle(b)
    return None


def _opposite_vert(face, edge):
    for v in face.verts:
        if v is not edge.verts[0] and v is not edge.verts[1]:
            return v
    return None


def _uv_continuous(edge, fa, fb, uv_layers):
    if not uv_layers:
        return True
    va, vb = edge.verts
    la = {l.vert: l for l in fa.loops}
    lb = {l.vert: l for l in fb.loops}
    for layer in uv_layers:
        for v in (va, vb):
            d = la[v][layer].uv - lb[v][layer].uv
            if d.length_squared > _UV_EPS * _UV_EPS:
                return False
    return True


def evaluate_edge(edge, scope, settings, uv_layers):
    """Return ``(score, None)`` for a valid candidate or ``(None, reason)``."""
    faces = edge.link_faces
    if len(faces) != 2:
        return None, "boundary"
    fa, fb = faces
    if fa not in scope or fb not in scope:
        return None, "boundary"

    # protected edges, most specific first
    if settings.keep_sharp and not edge.smooth:
        return None, "sharp"
    if settings.keep_seam and edge.seam:
        return None, "seam"
    if settings.keep_material and fa.material_index != fb.material_index:
        return None, "material"
    if settings.keep_uv and not _uv_continuous(edge, fa, fb, uv_layers):
        return None, "uv"

    oa = _opposite_vert(fa, edge)
    ob = _opposite_vert(fb, edge)
    if oa is None or ob is None or oa is ob:
        return None, "shape"

    na, nb = fa.normal, fb.normal
    if na.length_squared == 0.0 or nb.length_squared == 0.0:
        return None, "shape"
    bend = na.angle(nb)
    if bend > settings.angle_limit:
        return None, "angle"

    # quad corners: oa, v0, ob, v1. Corners on the shared edge are the sum of
    # the two triangle angles; >= 180 deg means concave / degenerate.
    v0, v1 = edge.verts
    corners = []
    for v in (v0, v1):
        a1 = _corner_angle(fa, v)
        a2 = _corner_angle(fb, v)
        if a1 is None or a2 is None:
            return None, "shape"
        corners.append(a1 + a2)
    for f, o in ((fa, oa), (fb, ob)):
        a = _corner_angle(f, o)
        if a is None:
            return None, "shape"
        corners.append(a)
    if max(corners[0], corners[1]) >= math.pi - 1e-4:
        return None, "shape"
    skew = max(abs(c - _HALF_PI) for c in corners)
    if skew > settings.shape_limit:
        return None, "shape"

    # normalised score: 0 = flat square
    score = skew / max(settings.shape_limit, 1e-6)
    score += bend / max(settings.angle_limit, 1e-6)
    return score, None


# ---------------------------------------------------------------------------
# planning

def plan(bm, faces=None, settings=None):
    """Decide which triangle pairs to join. Does not modify ``bm``.

    ``faces``: iterable of faces to work on (default: all faces).
    """
    settings = settings or Settings()
    bm.faces.ensure_lookup_table()
    bm.normal_update()
    if faces is None:
        faces = bm.faces
    tris = [f for f in faces if len(f.verts) == 3]
    tris.sort(key=lambda f: f.index)
    scope = set(tris)
    uv_layers = list(bm.loops.layers.uv.values())

    adj = {f: [] for f in tris}          # face -> [(other, edge, score)]
    reasons = {f: [] for f in tris}      # face -> [reason per blocked edge]
    cands = []
    seen = set()
    for f in tris:
        for e in f.edges:
            if e in seen:
                continue
            seen.add(e)
            score, reason = evaluate_edge(e, scope, settings, uv_layers)
            linked = [g for g in e.link_faces if g in scope]
            if score is None:
                for g in linked:
                    reasons[g].append(reason)
                if not linked:
                    reasons[f].append(reason)
                continue
            fa, fb = e.link_faces
            adj[fa].append((fb, e, score))
            adj[fb].append((fa, e, score))
            cands.append((score, e.index, e, fa, fb))

    # 1) greedy, best first
    cands.sort(key=lambda c: (c[0], c[1]))
    match = {}  # face -> (partner, edge, score)
    for score, _i, e, fa, fb in cands:
        if fa not in match and fb not in match:
            match[fa] = (fb, e, score)
            match[fb] = (fa, e, score)

    # 2) local re-pairing (augmenting paths of length 3)
    if settings.improve:
        for f in adj:
            adj[f].sort(key=lambda t: (t[2], t[1].index))
        for _pass in range(16):
            changed = False
            for a in tris:
                if a in match:
                    continue
                for b, eab, sab in adj[a]:
                    pb = match.get(b)
                    if pb is None:
                        match[a] = (b, eab, sab)
                        match[b] = (a, eab, sab)
                        changed = True
                        break
                    c, _ebc, sbc = pb
                    # do not trade a good quad for two much worse ones
                    if sab > sbc + IMPROVE_TOLERANCE:
                        continue
                    for d, ecd, scd in adj[c]:
                        if d is a or d is b or d in match:
                            continue
                        if scd > sbc + IMPROVE_TOLERANCE:
                            continue
                        match[a] = (b, eab, sab)
                        match[b] = (a, eab, sab)
                        match[c] = (d, ecd, scd)
                        match[d] = (c, ecd, scd)
                        changed = True
                        break
                    if a in match:
                        break
            if not changed:
                break

    result = Plan(tris_in_scope=len(tris))
    done = set()
    for f in tris:
        m = match.get(f)
        if m is None:
            if adj[f]:
                result.left[f] = "paired"
            else:
                rs = reasons[f] or ["boundary"]
                result.left[f] = min(rs, key=lambda r: _RANK[r])
            continue
        g, e = m[0], m[1]
        if e in done:
            continue
        done.add(e)
        result.pairs.append((e, f, g))
    return result


# ---------------------------------------------------------------------------
# applying and reporting

def face_counts(faces):
    tris = quads = ngons = 0
    for f in faces:
        n = len(f.verts)
        if n == 3:
            tris += 1
        elif n == 4:
            quads += 1
        else:
            ngons += 1
    return {"tris": tris, "quads": quads, "ngons": ngons}


def apply(bm, the_plan):
    """Join every planned pair. Returns the list of new quads."""
    new_faces = []
    for _e, fa, fb in the_plan.pairs:
        if not (fa.is_valid and fb.is_valid):
            continue
        sel = fa.select or fb.select
        f = bmesh.utils.face_join((fa, fb), True)
        if f is not None:
            if sel:
                f.select_set(True)
            new_faces.append(f)
    bm.normal_update()
    return new_faces


def edge_protection(edge, settings, uv_layers):
    """Name of the protection that keeps ``edge`` (sharp / seam / material /
    uv) or None. Edges without exactly two faces return "boundary"."""
    faces = edge.link_faces
    if len(faces) != 2:
        return "boundary"
    fa, fb = faces
    if settings.keep_sharp and not edge.smooth:
        return "sharp"
    if settings.keep_seam and edge.seam:
        return "seam"
    if settings.keep_material and fa.material_index != fb.material_index:
        return "material"
    if settings.keep_uv and not _uv_continuous(edge, fa, fb, uv_layers):
        return "uv"
    return None


def count_poles(faces):
    """Interior vertices of ``faces`` that do not have exactly 4 edges."""
    verts = {v for f in faces for v in f.verts}
    return sum(1 for v in verts if not v.is_boundary and len(v.link_edges) != 4)


def classify_left(tris, scope, settings, uv_layers, doubtful=()):
    """{triangle: reason} for triangles that stayed triangles."""
    out = {}
    for t in tris:
        if t in doubtful:
            out[t] = "doubt"
            continue
        rs = []
        for e in t.edges:
            others = [g for g in e.link_faces if g is not t]
            if len(e.link_faces) != 2 or others[0] not in scope:
                rs.append("boundary")
                continue
            g = others[0]
            if len(g.verts) != 3:
                rs.append("paired")
                continue
            prot = edge_protection(e, settings, uv_layers)
            if prot:
                rs.append(prot)
            elif settings.method == "SHAPE":
                _score, reason = evaluate_edge(e, scope, settings, uv_layers)
                rs.append(reason or "paired")
            else:
                rs.append("lines")
        out[t] = min(rs, key=lambda r: _RANK[r]) if rs else "boundary"
    return out


def _blender_join(bm, faces, settings):
    """Blender's join_triangles without angle limits, protected edges kept."""
    kw = dict(faces=faces,
              cmp_seam=settings.keep_seam, cmp_sharp=settings.keep_sharp,
              cmp_materials=settings.keep_material, cmp_uvs=settings.keep_uv,
              angle_face_threshold=math.pi, angle_shape_threshold=math.pi)
    try:
        bmesh.ops.join_triangles(bm, topology_influence=1.0, **kw)
    except TypeError:  # Blender < 4.4 has no topology_influence
        bmesh.ops.join_triangles(bm, **kw)


def islands_of_selection(bm):
    """Faces of every connected piece of mesh that holds a selected face or
    a selected edge (the pieces where a manual seed was placed)."""
    start = [f for f in bm.faces if f.select]
    for e in bm.edges:
        if e.select:
            start.extend(e.link_faces)
    seen = set(start)
    stack = list(seen)
    while stack:
        f = stack.pop()
        for e in f.edges:
            for g in e.link_faces:
                if g not in seen:
                    seen.add(g)
                    stack.append(g)
    return [f for f in bm.faces if f in seen]


def selection_seeds(bm, scope=None):
    """Seeds for LINES with ``seeds="SELECTED"``: selected faces, and selected
    edges that are not inside the selected faces."""
    sel_faces = [f for f in bm.faces if f.select and (scope is None or f in scope)]
    inside = set(sel_faces)
    sel_edges = [e for e in bm.edges if e.select
                 and not all(f in inside for f in e.link_faces)]
    return sel_faces, sel_edges


def run(bm, faces=None, settings=None):
    """Turn triangles of ``bm`` into quads. Returns a report dict.

    ``faces``: faces that may change (default: all). Report keys:
    ``before`` / ``after`` (whole mesh: tris / quads / ngons), ``joined``
    (new quads), ``filled`` (of those, made by the Blender fill step),
    ``seeds``, ``poles_before`` / ``poles_after`` (in the working set),
    ``left`` ({reason: count}), ``error`` (only when nothing could be done,
    e.g. no seed selected). ``_left_tris`` ([(verts, normal, reason)]) is
    for drawing and selecting.
    """
    settings = settings or Settings()
    bm.faces.index_update()
    scope_idx = None if faces is None else [f.index for f in faces]
    # Adding a face layer invalidates Python references to faces, so the
    # working set is carried over by index. The layer then marks it through
    # the joins (joined faces copy the layer value).
    layer = bm.faces.layers.int.new("_quad_join_scope")
    bm.normal_update()
    bm.faces.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    if scope_idx is None:
        scope_faces = list(bm.faces)
        scope = None
    else:
        scope_faces = [bm.faces[i] for i in scope_idx]
        scope = set(scope_faces)
    for f in scope_faces:
        f[layer] = 1
    uv_layers = list(bm.loops.layers.uv.values())

    before = face_counts(bm.faces)
    poles_before = count_poles(scope_faces)
    tris_in_scope = sum(1 for f in scope_faces if len(f.verts) == 3)
    joined = filled = n_seeds = 0
    doubtful = []

    seed_f = seed_e = ()
    if settings.method != "SHAPE" and settings.seeds == "SELECTED":
        seed_f, seed_e = selection_seeds(bm, scope)
        if not seed_f and not seed_e:
            bm.faces.layers.int.remove(layer)
            return {"before": before, "after": dict(before), "joined": 0,
                    "filled": 0, "seeds": 0, "poles_before": poles_before,
                    "poles_after": poles_before, "left": {},
                    "tris_in_scope": tris_in_scope, "_left_tris": [],
                    "error": "No seed: select a quad, a triangle or an edge "
                             "between two triangles"}

    try:
        if settings.method == "SHAPE":
            p = plan(bm, scope_faces, settings)
            joined = len(apply(bm, p))
        else:
            def can_remove(e):
                return edge_protection(e, settings, uv_layers) is None
            diags, n_seeds = _grow.grow(
                bm, can_remove, scope, seed_f, seed_e,
                auto=(settings.seeds != "SELECTED"),
                line_angle=settings.line_angle,
                shape_guard=(settings.shape_guard or None),
                anchors=settings.anchors,
                doubt=settings.doubt, doubt_out=doubtful)
            doubtful = set(doubtful)
            if diags:
                bmesh.ops.dissolve_edges(bm, edges=diags, use_verts=False,
                                         use_face_split=False)
            joined = len(diags)
            if settings.fill:
                bm.normal_update()
                cand = [f for f in bm.faces if len(f.verts) == 3 and f[layer]
                        and f not in doubtful]
                if cand:
                    n0 = len(bm.faces)
                    _blender_join(bm, cand, settings)
                    filled = n0 - len(bm.faces)
                    joined += filled
        bm.normal_update()
        bm.faces.ensure_lookup_table()
        scope_after = [f for f in bm.faces if f[layer]]
        left_tris = [f for f in scope_after if len(f.verts) == 3]
        left = classify_left(left_tris, set(scope_after), settings, uv_layers,
                             doubtful)
        poles_after = count_poles(scope_after)
        # by vertices: face references die when the layer is removed
        left_tris_out = [(tuple(f.verts), f.normal.copy(), r)
                         for f, r in left.items()]
    finally:
        bm.faces.layers.int.remove(layer)

    counts = {}
    for r in left.values():
        counts[r] = counts.get(r, 0) + 1
    return {
        "before": before,
        "after": face_counts(bm.faces),
        "joined": joined,
        "filled": filled,
        "seeds": n_seeds,
        "poles_before": poles_before,
        "poles_after": poles_after,
        "left": {r: counts[r] for r in REASONS if r in counts},
        "tris_in_scope": tris_in_scope,
        "_left_tris": left_tris_out,
    }


# kept for scripts written against 1.0
join_tris = run


def summarize_left(the_plan):
    out = {}
    for r in the_plan.left.values():
        out[r] = out.get(r, 0) + 1
    return {r: out[r] for r in REASONS if r in out}


def merge_reports(reports):
    total = {"before": {"tris": 0, "quads": 0, "ngons": 0},
             "after": {"tris": 0, "quads": 0, "ngons": 0},
             "joined": 0, "filled": 0, "seeds": 0, "poles_before": 0,
             "poles_after": 0, "left": {}, "tris_in_scope": 0, "objects": 0}
    for r in reports:
        total["objects"] += 1
        for k in ("before", "after"):
            for kk in total[k]:
                total[k][kk] += r[k][kk]
        for k in ("joined", "filled", "seeds", "poles_before", "poles_after",
                  "tris_in_scope"):
            total[k] += r.get(k, 0)
        for k, v in r["left"].items():
            total["left"][k] = total["left"].get(k, 0) + v
    total["left"] = {r: total["left"][r] for r in REASONS if r in total["left"]}
    return total


def format_report(rep):
    b, a = rep["before"], rep["after"]
    quads = "Quads: %d -> %d (+%d" % (b["quads"], a["quads"], rep["joined"])
    if rep.get("filled"):
        quads += ", %d by fill" % rep["filled"]
    quads += ")"
    lines = [
        "Triangles: %d -> %d" % (b["tris"], a["tris"]),
        quads,
        "N-gons: %d -> %d" % (b["ngons"], a["ngons"]),
        "Poles: %d -> %d" % (rep.get("poles_before", 0),
                             rep.get("poles_after", 0)),
    ]
    if rep.get("seeds"):
        lines.append("Seeds: %d" % rep["seeds"])
    if rep["left"]:
        lines.append("Kept as triangles: " + ", ".join(
            "%s %d" % (k, v) for k, v in rep["left"].items()))
    return lines


def format_summary(rep):
    """The short report of the panel: two lines."""
    left = sum(rep["left"].values())
    line = "Triangles left: %d" % left
    doubt = rep["left"].get("doubt", 0)
    if doubt:
        line += " (%d doubtful)" % doubt
    return ["Quads: +%d" % rep["joined"], line]

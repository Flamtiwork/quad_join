# SPDX-License-Identifier: GPL-3.0-or-later
"""Triangle pairing core.

Pure ``bmesh`` / ``mathutils`` code, no ``bpy`` operators, so it can be used
from scripts and tested in background Blender.

The algorithm:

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

# Why a triangle was left as a triangle. For a triangle with several blocked
# edges the reason with the lowest index is reported: protected edges come
# before geometry limits, because a triangle next to a sharp edge or seam
# usually has only poor (skewed) partners on its other sides.
REASONS = (
    "paired",    # had a valid partner, but it was used by a better quad
    "sharp",     # the edge is marked sharp
    "seam",      # the edge is a UV seam
    "material",  # the edge is a material border
    "uv",        # UV coordinates are not continuous across the edge
    "angle",     # the two triangles bend more than the angle limit
    "shape",     # the quad would be concave, degenerate or too skewed
    "boundary",  # open edge, non-manifold edge, or the neighbour is not a
                 # triangle of the working set
)
_RANK = {r: i for i, r in enumerate(REASONS)}

PROTECTED = frozenset(("uv", "material", "seam", "sharp"))
GEOMETRY = frozenset(("angle", "shape"))

_UV_EPS = 1e-6
# Re-pairing may make a quad at most this much worse (in score units, where
# 1.0 = a quad exactly at the shape or angle limit) than the one it breaks.
IMPROVE_TOLERANCE = 0.25
_HALF_PI = math.pi * 0.5


@dataclass
class Settings:
    angle_limit: float = math.radians(40.0)  # max bend between the two tris
    shape_limit: float = math.radians(40.0)  # max corner deviation from 90 deg
    keep_sharp: bool = True
    keep_seam: bool = True
    keep_material: bool = True
    keep_uv: bool = True
    improve: bool = True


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


def summarize_left(the_plan):
    out = {}
    for r in the_plan.left.values():
        out[r] = out.get(r, 0) + 1
    return {r: out[r] for r in REASONS if r in out}


def join_tris(bm, faces=None, settings=None):
    """Join triangles of ``bm`` into quads. Returns a report dict.

    Report keys: ``before`` / ``after`` (whole-mesh tris / quads / ngons),
    ``joined`` (number of new quads), ``left`` ({reason: count} for triangles
    of the working set that stay triangles).
    """
    before = face_counts(bm.faces)
    p = plan(bm, faces, settings)
    new_faces = apply(bm, p)
    after = face_counts(bm.faces)
    return {
        "before": before,
        "after": after,
        "joined": len(new_faces),
        "left": summarize_left(p),
        "tris_in_scope": p.tris_in_scope,
    }


def merge_reports(reports):
    total = {"before": {"tris": 0, "quads": 0, "ngons": 0},
             "after": {"tris": 0, "quads": 0, "ngons": 0},
             "joined": 0, "left": {}, "tris_in_scope": 0, "objects": 0}
    for r in reports:
        total["objects"] += 1
        for k in ("before", "after"):
            for kk in total[k]:
                total[k][kk] += r[k][kk]
        total["joined"] += r["joined"]
        total["tris_in_scope"] += r["tris_in_scope"]
        for k, v in r["left"].items():
            total["left"][k] = total["left"].get(k, 0) + v
    total["left"] = {r: total["left"][r] for r in REASONS if r in total["left"]}
    return total


def format_report(rep):
    b, a = rep["before"], rep["after"]
    lines = [
        "Triangles: %d -> %d" % (b["tris"], a["tris"]),
        "Quads: %d -> %d (+%d)" % (b["quads"], a["quads"], rep["joined"]),
        "N-gons: %d -> %d" % (b["ngons"], a["ngons"]),
    ]
    if rep["left"]:
        lines.append("Kept as triangles: " + ", ".join(
            "%s %d" % (k, v) for k, v in rep["left"].items()))
    return lines

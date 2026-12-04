# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for Quad Join. Run in background Blender:

    blender -b --python-exit-code 1 --python tests/test_quad_join.py

Use tests/run_tests.ps1 (or run_tests.sh) to run them with an isolated,
temporary user profile. Do not add --factory-startup.
"""

import importlib.util
import math
import os
import sys
import traceback
import types

import bmesh
import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_addon():
    if os.environ.get("QUAD_JOIN_INSTALLED"):
        # installed from the zip by run_tests: use the installed extension
        import addon_utils
        mod = next((m for m in addon_utils.modules()
                    if m.__name__.endswith(".quad_join")), None)
        assert mod is not None, "installed extension not found"
        addon_utils.enable(mod.__name__, default_set=True)
        assert hasattr(bpy.ops.mesh, "quad_join"), "operator missing"
        return sys.modules[mod.__name__]
    spec = importlib.util.spec_from_file_location(
        "quad_join", os.path.join(ROOT, "__init__.py"),
        submodule_search_locations=[ROOT])
    mod = importlib.util.module_from_spec(spec)
    sys.modules["quad_join"] = mod
    spec.loader.exec_module(mod)
    mod.register()
    return mod


ADDON = load_addon()
core = sys.modules[ADDON.__name__ + ".core"]


def S(**kw):
    """Settings for the Best Shape method."""
    return core.Settings(method="SHAPE", **kw)


def L(**kw):
    """Settings for the Grid Lines method."""
    return core.Settings(method="LINES", **kw)


# ---------------------------------------------------------------------------
# mesh builders

def wavy_grid(n=16, seed=7, shear=0.0):
    """Curved n x n quad grid, every quad cut along a random diagonal.
    Returns (verts, tris, truth) where truth is the set of original quads as
    frozensets of vertex indices."""
    import random
    rnd = random.Random(seed)
    verts = []
    for j in range(n + 1):
        for i in range(n + 1):
            x, y = i / n, j / n * 0.8
            verts.append((x + shear * y, y,
                          0.08 * math.sin(x * 3.0) + 0.05 * (j / n) ** 2))
    tris, truth = [], set()
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            b, c, d = a + 1, a + n + 2, a + n + 1
            truth.add(frozenset((a, b, c, d)))
            if rnd.random() < 0.5:
                tris += [(a, b, c), (a, c, d)]
            else:
                tris += [(a, b, d), (b, c, d)]
    return verts, tris, truth


def bm_from(verts, tris):
    bm = bmesh.new()
    bv = [bm.verts.new(v) for v in verts]
    for t in tris:
        bm.faces.new([bv[i] for i in t])
    bm.verts.index_update()
    bm.faces.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    return bm


def quads_of(bm):
    return {frozenset(v.index for v in f.verts)
            for f in bm.faces if len(f.verts) == 4}

def grid_bm(n=4, size=2.0, triangulate=True):
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=n, y_segments=n, size=size / 2)
    if triangulate:
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.faces.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    return bm


def quad_pair_bm(z_fold=0.0, opp=(1.0, 1.0, 0.0)):
    """Two triangles sharing edge (0,0)-(1,0)... returns bm, shared edge.
    v0=(0,0,0) v1=(1,1,0) is the diagonal; a=(1,0,0) b=opposite."""
    bm = bmesh.new()
    v0 = bm.verts.new((0, 0, 0))
    v1 = bm.verts.new((1, 1, 0))
    a = bm.verts.new((1, 0, 0))
    b = bm.verts.new((0, 1, z_fold))
    f1 = bm.faces.new((v0, a, v1))
    f2 = bm.faces.new((v0, v1, b))
    e = bm.edges.get((v0, v1))
    bm.normal_update()
    return bm, e, f1, f2


def diagonals(bm):
    """Interior edges that are not axis-aligned (triangulation diagonals)."""
    out = []
    for e in bm.edges:
        if len(e.link_faces) != 2:
            continue
        d = e.verts[0].co - e.verts[1].co
        if abs(d.x) > 1e-6 and abs(d.y) > 1e-6:
            out.append(e)
    return out


def edge_keys(edges):
    return {tuple(sorted((tuple(round(c, 5) for c in v.co) for v in e.verts)))
            for e in edges}


# ---------------------------------------------------------------------------
# tests

def test_grid_all_quads():
    bm = grid_bm(4)
    assert len(bm.faces) == 32
    rep = core.join_tris(bm, settings=S())
    assert rep["after"] == {"tris": 0, "quads": 16, "ngons": 0}, rep
    assert rep["joined"] == 16
    assert rep["before"]["tris"] - rep["after"]["tris"] == 2 * rep["joined"]


def test_grid_keeps_sharp_seam_material_lines():
    bm = grid_bm(4)
    # mark the column x == 0 sharp, row y == 0 seam
    sharp, seam = [], []
    for e in bm.edges:
        xs = [v.co.x for v in e.verts]
        ys = [v.co.y for v in e.verts]
        if all(abs(x) < 1e-6 for x in xs):
            e.smooth = False
            sharp.append(e)
        if all(abs(y) < 1e-6 for y in ys):
            e.seam = True
            seam.append(e)
    # material 1 on faces with x > 0.5
    for f in bm.faces:
        if f.calc_center_median().x > 0.5:
            f.material_index = 1
    sharp_k, seam_k = edge_keys(sharp), edge_keys(seam)
    rep = core.join_tris(bm, settings=S())
    assert rep["after"]["tris"] == 0 and rep["after"]["quads"] == 16, rep
    assert edge_keys([e for e in bm.edges if not e.smooth]) == sharp_k
    assert edge_keys([e for e in bm.edges if e.seam]) == seam_k
    border = [e for e in bm.edges if len(e.link_faces) == 2 and
              e.link_faces[0].material_index != e.link_faces[1].material_index]
    assert len(border) == 4, len(border)  # line x == 0.5, 4 segments


def test_sharp_diagonals_stay():
    bm = grid_bm(2)
    diags = diagonals(bm)
    assert len(diags) == 4
    diags[0].smooth = False
    diags[1].smooth = False
    rep = core.join_tris(bm, settings=S())
    assert rep["after"]["tris"] == 4 and rep["after"]["quads"] == 2, rep
    assert rep["left"] == {"sharp": 4}, rep
    assert sum(1 for e in bm.edges if not e.smooth) == 2

    bm = grid_bm(2)
    for e in diagonals(bm)[:2]:
        e.smooth = False
    rep = core.join_tris(bm, settings=S(keep_sharp=False))
    assert rep["after"]["tris"] == 0, rep


def test_seam_and_material_on_diagonal():
    bm, e, f1, f2 = quad_pair_bm()
    e.seam = True
    rep = core.join_tris(bm, settings=S())
    assert rep["joined"] == 0 and rep["left"] == {"seam": 2}, rep
    bm, e, f1, f2 = quad_pair_bm()
    e.seam = True
    assert core.join_tris(bm, settings=S(keep_seam=False))["joined"] == 1

    bm, e, f1, f2 = quad_pair_bm()
    f2.material_index = 1
    rep = core.join_tris(bm, settings=S())
    assert rep["joined"] == 0 and rep["left"] == {"material": 2}, rep
    bm, e, f1, f2 = quad_pair_bm()
    f2.material_index = 1
    assert core.join_tris(bm, settings=S(keep_material=False))["joined"] == 1


def test_uv_split_on_diagonal():
    def make():
        bm, e, f1, f2 = quad_pair_bm()
        uv = bm.loops.layers.uv.new("UVMap")
        for f in (f1, f2):
            for l in f.loops:
                l[uv].uv = (l.vert.co.x, l.vert.co.y)
        for l in f2.loops:  # move the second triangle to another island
            l[uv].uv = l[uv].uv + type(l[uv].uv)((2.0, 0.0))
        return bm, uv, f1, f2
    bm, uv, f1, f2 = make()
    rep = core.join_tris(bm, settings=S())
    assert rep["joined"] == 0 and rep["left"] == {"uv": 2}, rep
    bm, uv, f1, f2 = make()
    rep = core.join_tris(bm, settings=S(keep_uv=False))
    assert rep["joined"] == 1, rep

    # continuous UVs are kept on the new quad's loops
    bm, e, f1, f2 = quad_pair_bm()
    uv = bm.loops.layers.uv.new("UVMap")
    for f in (f1, f2):
        for l in f.loops:
            l[uv].uv = (l.vert.co.x * 0.5, l.vert.co.y * 0.25)
    core.join_tris(bm, settings=S())
    (q,) = bm.faces
    assert len(q.verts) == 4
    for l in q.loops:
        assert abs(l[uv].uv.x - l.vert.co.x * 0.5) < 1e-6
        assert abs(l[uv].uv.y - l.vert.co.y * 0.25) < 1e-6


def test_angle_limit():
    bm, *_ = quad_pair_bm(z_fold=1.0)  # strong fold (~55 deg)
    rep = core.join_tris(bm, settings=S())
    assert rep["joined"] == 0 and rep["left"] == {"angle": 2}, rep
    bm, *_ = quad_pair_bm(z_fold=1.0)
    rep = core.join_tris(bm, settings=S(angle_limit=math.radians(80)))
    assert rep["joined"] == 1, rep


def test_concave_never_joined():
    # dart: the shared edge v0-v1 is inside, the corner at v0 is > 180 deg
    bm = bmesh.new()
    v0 = bm.verts.new((0, 0, 0))
    v1 = bm.verts.new((0, 2, 0))
    a = bm.verts.new((-1, -0.5, 0))
    b = bm.verts.new((1, -0.5, 0))
    bm.faces.new((v0, v1, a))
    bm.faces.new((v1, v0, b))
    rep = core.join_tris(bm, settings=S(
        angle_limit=math.pi, shape_limit=math.radians(89)))
    assert rep["joined"] == 0 and rep["left"] == {"shape": 2}, rep


def test_skewed_pair_needs_shape_limit():
    # 45 deg rhombus: rejected by the default 40 deg, accepted with 50 deg
    def make():
        bm = bmesh.new()
        vs = [bm.verts.new(c) for c in
              ((0, 0, 0), (1, 0, 0), (2, 1, 0), (1, 1, 0))]
        bm.faces.new((vs[0], vs[1], vs[2]))
        bm.faces.new((vs[0], vs[2], vs[3]))
        return bm
    rep = core.join_tris(make(), settings=S())
    assert rep["joined"] == 0 and rep["left"] == {"shape": 2}, rep
    rep = core.join_tris(make(), settings=S(
        shape_limit=math.radians(50)))
    assert rep["joined"] == 1, rep


def test_boundary_single_tri():
    bm = bmesh.new()
    vs = [bm.verts.new(c) for c in ((0, 0, 0), (1, 0, 0), (0, 1, 0))]
    bm.faces.new(vs)
    rep = core.join_tris(bm, settings=S())
    assert rep["joined"] == 0 and rep["left"] == {"boundary": 1}, rep


def test_scope_subset():
    bm = grid_bm(4)
    faces = [f for f in bm.faces if f.calc_center_median().x < 0]
    rep = core.join_tris(bm, faces, settings=S())
    assert rep["joined"] == 8, rep
    assert rep["after"]["tris"] == 16 and rep["after"]["quads"] == 8, rep


def test_improve_not_worse_on_sphere():
    def sphere():
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=1)
        bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method="ALTERNATE")
        return bm
    a = core.join_tris(sphere(), settings=S(improve=False))
    b = core.join_tris(sphere(), settings=S(improve=True))
    assert b["joined"] >= a["joined"], (a, b)
    assert b["after"]["ngons"] == 0
    # the 24*14 quad band must come back fully
    assert b["joined"] >= 24 * 14, b


def test_plan_does_not_modify():
    bm = grid_bm(3)
    n = len(bm.faces)
    p = core.plan(bm)
    assert len(p.pairs) == 9 and len(bm.faces) == n


# --- Grid Lines method ------------------------------------------------------

def test_lines_is_default():
    assert core.Settings().method == "LINES"


def test_lines_curved_grid_recovers_quads():
    verts, tris, truth = wavy_grid()
    bm = bm_from(verts, tris)
    rep = core.run(bm, settings=L())
    got = quads_of(bm)
    rec = len(got & truth) / len(truth)
    assert rec >= 0.98, (rec, rep)
    assert got <= truth, "a quad that is not in the original grid"
    assert len(bm.verts) == len(verts)
    assert rep["poles_after"] < rep["poles_before"], rep


def test_lines_sheared_grid():
    # parallelogram cells (~73 deg): pairing must follow the rows
    verts, tris, truth = wavy_grid(shear=0.3, seed=11)
    bm = bm_from(verts, tris)
    core.run(bm, settings=L())
    got = quads_of(bm)
    assert len(got & truth) / len(truth) >= 0.95 and got <= truth


def test_lines_single_seed_grows_over_mesh():
    verts, tris, truth = wavy_grid()
    bm = bm_from(verts, tris)
    bm.faces[len(tris) // 2].select_set(True)
    rep = core.run(bm, settings=L(seeds="SELECTED"))
    got = quads_of(bm)
    assert rep["seeds"] == 1, rep
    assert len(got & truth) / len(truth) >= 0.95 and got <= truth, rep


def test_lines_selected_without_seed_is_error():
    verts, tris, _truth = wavy_grid(n=4)
    bm = bm_from(verts, tris)
    rep = core.run(bm, settings=L(seeds="SELECTED"))
    assert "error" in rep and rep["joined"] == 0
    assert len(bm.faces) == len(tris)


def test_lines_keeps_protected_diagonals():
    verts, tris, truth = wavy_grid(n=8)
    for kind in ("seam", "sharp", "uv"):
        bm = bm_from(verts, tris)
        diag = next(e for e in bm.edges if len(e.link_faces) == 2 and
                    frozenset(v.index for f in e.link_faces for v in f.verts)
                    in truth)
        key = frozenset(v.index for v in diag.verts)
        if kind == "seam":
            diag.seam = True
        elif kind == "sharp":
            diag.smooth = False
        else:
            uv = bm.loops.layers.uv.new("UVMap")
            for f in bm.faces:
                for l in f.loops:
                    l[uv].uv = (l.vert.co.x, l.vert.co.y)
            f2 = diag.link_faces[1]
            for l in f2.loops:
                l[uv].uv = (l.vert.co.x + 5.0, l.vert.co.y)
        for fill in (False, True):
            b2 = bm.copy()
            rep = core.run(b2, settings=L(fill=fill))
            b2.verts.index_update()
            assert any(frozenset(v.index for v in e.verts) == key
                       for e in b2.edges), (kind, fill)
            assert rep["left"].get(kind, 0) >= 2, (kind, fill, rep)
            b2.free()


def test_lines_material_border_is_kept():
    verts, tris, truth = wavy_grid(n=8)
    bm = bm_from(verts, tris)
    for f in bm.faces:
        if f.calc_center_median().x > 0.5:
            f.material_index = 1
    rep = core.run(bm, settings=L(fill=True))
    # the border runs along the grid line x = 0.5: every cell is one material
    assert rep["after"]["quads"] == 64, rep
    border = [e for e in bm.edges if len(e.link_faces) == 2 and
              e.link_faces[0].material_index != e.link_faces[1].material_index]
    assert len(border) == 8, len(border)
    # one cell split between two materials must stay two triangles
    bm = bm_from(verts, tris)
    t = bm.faces[0]
    t.material_index = 1
    rep = core.run(bm, settings=L(fill=True))
    assert rep["left"].get("material", 0) >= 2, rep


def test_lines_fill_joins_more():
    def sphere():
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=1)
        bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method="ALTERNATE")
        return bm
    a = core.run(sphere(), settings=L(fill=False))
    b = core.run(sphere(), settings=L(fill=True))
    assert b["after"]["tris"] <= a["after"]["tris"], (a, b)
    assert b["filled"] == b["joined"] - a["joined"], (a, b)
    assert a["joined"] >= 24 * 14 * 0.9, a


def _truth_after_triangulate(bm, method):
    bm.verts.index_update()
    truth = {frozenset(v.index for v in f.verts) for f in bm.faces}
    bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method=method)
    bm.verts.index_update()
    return truth


def test_lines_lattice_transitions():
    """Meshes where the grid turns: a quad sphere (3-edge poles), a strip
    bent by 90 degrees, a polar fan around a corner."""
    def quadsphere():
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=2)
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=8,
                                  use_grid_fill=True)
        for v in bm.verts:
            v.co = v.co.normalized()
        return bm

    def bent():
        bm = bmesh.new()
        rows = []
        for j in range(9):
            row = []
            for i in range(31):
                s = i / 30 * 1.6
                r = 0.05
                if s < 0.8:
                    p = (s, 0.0)
                elif s < 0.8 + math.pi / 2 * r:
                    a = (s - 0.8) / r
                    p = (0.8 + r * math.sin(a), r * (1 - math.cos(a)))
                else:
                    p = (0.8 + r, r + s - 0.8 - math.pi / 2 * r)
                row.append(bm.verts.new((p[0], j / 8 * 0.3, p[1])))
            rows.append(row)
        for j in range(8):
            for i in range(30):
                bm.faces.new((rows[j][i], rows[j][i + 1],
                              rows[j + 1][i + 1], rows[j + 1][i]))
        return bm

    def fan():
        bm = bmesh.new()
        rows = []
        for j in range(11):
            r = 0.2 + j * 0.08
            rows.append([bm.verts.new((r * math.cos(i / 24 * math.pi / 2),
                                       r * math.sin(i / 24 * math.pi / 2),
                                       0.05 * math.sin(i / 8)))
                         for i in range(25)])
        for j in range(10):
            for i in range(24):
                bm.faces.new((rows[j][i], rows[j][i + 1],
                              rows[j + 1][i + 1], rows[j + 1][i]))
        return bm

    for name, make in (("quadsphere", quadsphere), ("bent", bent),
                       ("fan", fan)):
        for method in ("FIXED", "BEAUTY"):
            bm = make()
            truth = _truth_after_triangulate(bm, method)
            core.run(bm, settings=L())
            got = quads_of(bm)
            rec = len(got & truth) / len(truth)
            assert rec >= 0.98 and got <= truth, (name, method, rec)


def test_corner_error_and_guard_settings():
    grow = sys.modules[ADDON.__name__ + ".grow"]
    bm = bmesh.new()
    sq = [bm.verts.new(c) for c in ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0))]
    rh = [bm.verts.new(c) for c in ((0, 0, 0), (1, 0, 0), (2, 1, 0), (1, 1, 0))]
    assert grow.corner_error(sq) < 1e-6
    assert abs(math.degrees(grow.corner_error(rh)) - 45) < 1e-4
    s = core.Settings()
    assert s.shape_guard == 0 and not s.anchors   # pure line growth by default
    # guard and anchors off still runs (the 1.1 behaviour)
    verts, tris, truth = wavy_grid()
    bm = bm_from(verts, tris)
    core.run(bm, settings=L(shape_guard=0.0, anchors=False))
    assert len(quads_of(bm) & truth) / len(truth) >= 0.98


def thin_strip_grid(seed=1, cols=24, quant=2e-4):
    """Grid with a strip of very thin rows (aspect ~20:1) in the middle,
    coordinates rounded like in game-exported meshes, random diagonals."""
    import random
    rnd = random.Random(seed)
    heights = [0.02] * 6 + [0.001] * 14 + [0.02] * 6
    ys = [0.0]
    for h in heights:
        ys.append(ys[-1] + h)
    verts = []
    for j, y in enumerate(ys):
        for i in range(cols + 1):
            x = i * 0.0213
            z = 0.05 * math.sin(x * 4.0) + 0.3 * (y - 0.13) ** 2
            verts.append(tuple(round(c / quant) * quant for c in (x, y, z)))
    tris, truth = [], set()
    n = cols + 1
    for j in range(len(heights)):
        for i in range(cols):
            a = j * n + i
            b, c, d = a + 1, a + n + 1, a + n
            truth.add(frozenset((a, b, c, d)))
            if rnd.random() < 0.5:
                tris += [(a, b, c), (a, c, d)]
            else:
                tris += [(a, b, d), (b, c, d)]
    return verts, tris, truth, len(heights), cols


def test_lines_thin_row_strip_keeps_columns():
    """Growth must cross a strip of very thin rows without pairing slivers
    over the short edges, whatever cell the manual seed is in."""
    grow = sys.modules[ADDON.__name__ + ".grow"]
    verts, tris, truth, rows, cols = thin_strip_grid()
    worst = 1.0
    for row, col in ((1, 2), (12, 5), (9, 20), (24, 12), (13, 0)):
        bm = bm_from(verts, tris)
        bm.faces[2 * (row * cols + col)].select_set(True)
        core.run(bm, settings=L(seeds="SELECTED"))
        got = quads_of(bm)
        assert got <= truth, ("wrong quads", row, col, len(got - truth))
        worst = min(worst, len(got) / len(truth))
    assert worst >= 0.9, worst
    # flat and needle corners are refused
    b2 = bmesh.new()
    flat = [b2.verts.new(c) for c in
            ((0, 0, 0), (1, 0.01, 0), (2, 0, 0), (1, -0.01, 0))]
    assert not grow.quad_is_convex(flat)
    thin = [b2.verts.new(c) for c in
            ((0, 0, 0), (1, 0, 0), (1, 0.03, 0), (0, 0.03, 0))]
    assert grow.quad_is_convex(thin)


def test_lines_doubtful_cells_are_left():
    """Where two fronts with different lattices meet, the cells at the edge
    whose lines disagree with a neighbouring quad are taken back: they stay
    triangles and are reported as doubtful."""
    def ico():
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=4, radius=1.0)
        bm.edges.ensure_lookup_table()
        for e in bm.edges:
            e.select_set(False)
        bm.edges[100].select_set(True)      # manual seed
        return bm
    a = core.run(ico(), settings=L(doubt=False, seeds="SELECTED"))
    bm = ico()
    b = core.run(bm, settings=L(doubt=True, seeds="SELECTED"))
    assert "doubt" not in a["left"], a["left"]
    n = b["left"].get("doubt", 0)
    assert n > 0 and n % 2 == 0, b["left"]
    assert b["joined"] == a["joined"] - n // 2, (a["joined"], b["joined"])
    assert b["after"]["ngons"] == 0
    # nothing doubtful is left at the edge: a quad next to a triangle
    # continues the sides of every quad neighbour within the line limit
    grow = sys.modules[ADDON.__name__ + ".grow"]
    lim = math.cos(core.Settings().line_angle) - 1e-6
    for f in bm.faces:
        if len(f.verts) != 4:
            continue
        if not any(len(g.verts) == 3 for e in f.edges for g in e.link_faces):
            continue
        cell = tuple(f.verts)
        for i in range(4):
            a_, b_ = cell[i], cell[(i + 1) % 4]
            e = grow._edge_between(a_, b_)
            for g in e.link_faces:
                if g is f or len(g.verts) != 4:
                    continue
                o = tuple(g.verts)
                ia, ib = o.index(a_), o.index(b_)
                oa = o[ia - 1] if o[ia - 1] is not b_ else o[(ia + 1) % 4]
                ob = o[ib - 1] if o[ib - 1] is not a_ else o[(ib + 1) % 4]
                assert grow._straightness(oa, a_, cell[i - 1]) >= lim
                assert grow._straightness(ob, b_, cell[(i + 2) % 4]) >= lim
    bm.free()
    # Fill Remaining does not join the doubtful triangles
    c = core.run(ico(), settings=L(doubt=True, fill=True, seeds="SELECTED"))
    assert c["left"].get("doubt", 0) == n, c["left"]


def test_lines_scope_subset():
    verts, tris, truth = wavy_grid(n=8)
    bm = bm_from(verts, tris)
    faces = [f for f in bm.faces if f.calc_center_median().x < 0.5]
    rep = core.run(bm, faces, settings=L())
    got = quads_of(bm)
    assert got <= truth and len(got) == 32, (len(got), rep)
    assert rep["after"]["tris"] == 64


# --- operator tests ---------------------------------------------------------

def _new_object(name, bm):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def _reset_scene():
    if bpy.context.object and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob)
    for me in list(bpy.data.meshes):
        bpy.data.meshes.remove(me)


def _counts(me):
    out = {3: 0, 4: 0}
    for p in me.polygons:
        out[min(p.loop_total, 4)] = out.get(min(p.loop_total, 4), 0) + 1
    return out


def test_operator_copy_and_replace():
    _reset_scene()
    bm = grid_bm(4)
    for e in diagonals(bm)[:3]:
        e.smooth = False
    ob = _new_object("Part", bm)
    m1 = bpy.data.materials.new("A")
    m2 = bpy.data.materials.new("B")
    ob.data.materials.append(m1)
    ob.data.materials.append(m2)
    ob.location = (1, 2, 3)
    bpy.context.view_layer.update()
    for o in bpy.context.scene.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob

    assert bpy.ops.mesh.quad_join(result="COPY", method="SHAPE") == {"FINISHED"}
    copy = bpy.data.objects.get("Part_quads")
    assert copy is not None
    assert _counts(ob.data) == {3: 32, 4: 0}, _counts(ob.data)  # untouched
    assert _counts(copy.data) == {3: 6, 4: 13}, _counts(copy.data)
    assert tuple(copy.location) == (1, 2, 3)
    assert [m.name for m in copy.data.materials] == ["A", "B"]
    assert copy.select_get() and not ob.select_get()
    rep = ADDON.operators.LAST_REPORT
    assert rep == ["Quads: +13", "Triangles left: 6"], rep   # short report

    copy.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    assert bpy.ops.mesh.quad_join(result="REPLACE", method="SHAPE") == {"FINISHED"}
    assert _counts(ob.data) == {3: 6, 4: 13}
    assert sum(1 for e in ob.data.edges if e.use_edge_sharp) == 3


def test_operator_edit_mode_seed_piece_only():
    """Edit Mode, Grid Lines: only the piece of mesh holding the seed."""
    _reset_scene()
    bm = grid_bm(4)
    other = grid_bm(4)
    bmesh.ops.translate(other, verts=other.verts[:], vec=(5.0, 0.0, 0.0))
    me_tmp = bpy.data.meshes.new("tmp")
    other.to_mesh(me_tmp)
    other.free()
    bm.from_mesh(me_tmp)   # second, separate piece in the same mesh
    bpy.data.meshes.remove(me_tmp)
    ob = _new_object("TwoPieces", bm)
    for o in bpy.context.scene.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    for p in ob.data.polygons:
        p.select = False
    seed = next(p for p in ob.data.polygons if p.center.x < 0)
    seed.select = True                  # one triangle in the first piece
    bpy.ops.object.mode_set(mode="EDIT")
    assert bpy.ops.mesh.quad_join_preview() == {"FINISHED"}
    assert ADDON.preview.is_active()
    assert any("Preview" in l for l in ADDON.operators.LAST_REPORT)
    assert len(ADDON.operators.LAST_REPORT) == 2, ADDON.operators.LAST_REPORT
    # the overlay goes away by itself when the selection changes
    assert not ADDON.preview.check(bpy.context)
    bpy.ops.mesh.select_all(action="DESELECT")
    assert ADDON.preview.check(bpy.context)
    assert not ADDON.preview.is_active()
    assert ADDON.operators.LAST_REPORT == []
    bpy.ops.object.mode_set(mode="OBJECT")
    next(p for p in ob.data.polygons if p.center.x < 0).select = True
    bpy.ops.object.mode_set(mode="EDIT")
    assert bpy.ops.mesh.quad_join_preview() == {"FINISHED"}
    assert ADDON.preview.is_active()
    assert bpy.ops.mesh.quad_join() == {"FINISHED"}
    assert not ADDON.preview.is_active()
    bpy.ops.object.mode_set(mode="OBJECT")
    first = [p for p in ob.data.polygons if p.center.x < 2]
    second = [p for p in ob.data.polygons if p.center.x > 2]
    assert all(p.loop_total == 4 for p in first) and len(first) == 16
    assert all(p.loop_total == 3 for p in second) and len(second) == 32


def test_operator_object_mode_is_automatic():
    _reset_scene()
    ob = _new_object("Auto", grid_bm(4))
    for o in bpy.context.scene.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    for p in ob.data.polygons:
        p.select = False                # selection does not matter here
    assert bpy.ops.mesh.quad_join(result="REPLACE") == {"FINISHED"}
    assert _counts(ob.data) == {3: 0, 4: 16}, _counts(ob.data)


def test_operator_preview_object_mode():
    _reset_scene()
    ob = _new_object("Prev", grid_bm(2))
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    assert bpy.ops.mesh.quad_join_preview() == {"FINISHED"}
    assert _counts(ob.data) == {3: 8, 4: 0}  # unchanged
    assert len(ADDON.preview._state["lines"]) == 8  # 4 edges * 2 points
    assert bpy.ops.mesh.quad_join_preview_clear() == {"FINISHED"}
    assert not ADDON.preview.is_active()


def test_operator_lines_edit_mode_seed():
    _reset_scene()
    verts, tris, truth = wavy_grid()
    me = bpy.data.meshes.new("Wavy")
    me.from_pydata(verts, [], tris)
    me.update()
    ob = bpy.data.objects.new("Wavy", me)
    bpy.context.scene.collection.objects.link(ob)
    for o in bpy.context.scene.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    for p in me.polygons:
        p.select = p.index == len(tris) // 2
    bpy.ops.object.mode_set(mode="EDIT")
    assert bpy.ops.mesh.quad_join_preview() == {"FINISHED"}
    n_lines = len(ADDON.preview._state["lines"])
    assert bpy.ops.mesh.quad_join() == {"FINISHED"}
    bpy.ops.object.mode_set(mode="OBJECT")
    got = {frozenset(p.vertices) for p in me.polygons if p.loop_total == 4}
    assert len(got & truth) / len(truth) >= 0.95 and got <= truth
    assert n_lines == 2 * len(got), (n_lines, len(got))
    # remaining triangles are selected, quads are not
    assert all(p.select == (p.loop_total == 3) for p in me.polygons)


def test_operator_lines_no_seed_cancels():
    _reset_scene()
    ob = _new_object("NoSeed", grid_bm(2))
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    for p in ob.data.polygons:
        p.select = False
    bpy.ops.object.mode_set(mode="EDIT")
    assert bpy.ops.mesh.quad_join() == {"CANCELLED"}
    assert "No seed" in ADDON.operators.LAST_REPORT[0]
    bpy.ops.object.mode_set(mode="OBJECT")


class _FakeLayout:
    """Records operator buttons drawn by the panel."""
    def __init__(self, log):
        self.log = log
        self.use_property_split = False
        self.use_property_decorate = False
        self.scale_y = 1.0

    def __getattr__(self, name):
        if name in ("row", "column", "box"):
            return lambda *a, **k: _FakeLayout(self.log)
        if name == "operator":
            def op(idname, **k):
                self.log.append((idname, k.get("text")))
                return types.SimpleNamespace()
            return op
        return lambda *a, **k: None


def test_live_triangles_follow_the_mesh():
    """Show Triangles counts every triangle of the targets and follows the
    mesh: joined or deleted triangles drop out, in both modes."""
    tris = sys.modules[ADDON.__name__ + ".tris"]
    _reset_scene()
    a = _new_object("LiveA", grid_bm(2))          # 8 triangles
    b = _new_object("LiveB", grid_bm(4))          # 32 triangles
    q = _new_object("LiveQ", grid_bm(2, triangulate=False))   # quads only
    for o in bpy.context.scene.objects:
        o.select_set(False)
    a.select_set(True)
    bpy.context.view_layer.objects.active = a
    s = bpy.context.scene.quad_join
    s.live_scope = "SELECTED"
    assert bpy.ops.mesh.quad_join_tris_live() == {"FINISHED"}
    try:
        assert tris.is_active()
        assert tris.total() == (8, 1), tris.total()
        entry = tris._state["cache"][a.data.name_full]
        assert entry["fill"].shape == (24, 3) and entry["lines"].shape == (48, 3)
        s.live_scope = "SCENE"                    # every visible mesh
        assert tris.total() == (40, 3), tris.total()
        b.hide_set(True)
        assert tris.refresh(bpy.context) == 8
        b.hide_set(False)
        s.live_scope = "SELECTED"
        assert tris.total() == (8, 1), tris.total()

        # Edit Mode: join two triangles into a quad
        bpy.ops.object.mode_set(mode="EDIT")
        assert tris.refresh(bpy.context) == 8
        assert tris._state["cache"][a.data.name_full]["edit"]
        bm = bmesh.from_edit_mesh(a.data)
        diag = max(bm.edges, key=lambda e: e.calc_length())
        bmesh.ops.dissolve_edges(bm, edges=[diag])
        bmesh.update_edit_mesh(a.data)
        tris._state["dirty"].add(a.data.name_full)
        assert tris.refresh(bpy.context) == 6
        # delete one triangle with an operator: Blender reports the change
        bm = bmesh.from_edit_mesh(a.data)
        for f in bm.faces:
            f.select_set(False)
        next(f for f in bm.faces if len(f.verts) == 3).select_set(True)
        bmesh.update_edit_mesh(a.data)
        tris._state["dirty"] = set()
        bpy.ops.mesh.delete(type="ONLY_FACE")
        assert a.data.name_full in tris._state["dirty"], tris._state["dirty"]
        assert tris.refresh(bpy.context) == 5
        bpy.ops.object.mode_set(mode="OBJECT")
        assert tris.refresh(bpy.context) == 5
        assert not tris._state["cache"][a.data.name_full]["edit"]

        # Object Mode: Join on the object, the highlight follows
        tris._state["dirty"] = set()
        assert bpy.ops.mesh.quad_join(result="REPLACE", method="SHAPE") == {"FINISHED"}
        tris._state["dirty"].add(a.data.name_full)
        assert tris.refresh(bpy.context) < 5
    finally:
        assert bpy.ops.mesh.quad_join_tris_live() == {"FINISHED"}
    assert not tris.is_active() and tris.total() == (0, 0)


def test_display_settings():
    """Display settings: defaults, reset, and the edges of kept triangles
    in the preview."""
    prefs = sys.modules[ADDON.__name__ + ".prefs"]
    p = prefs.get()
    assert set(prefs.TRI_KEYS) | set(prefs.PREVIEW_KEYS) | {"lift"} == \
        set(prefs.DEFAULTS)

    def same(a, b):
        if isinstance(b, tuple):
            return all(abs(x - y) < 1e-6 for x, y in zip(a, b))
        return abs(a - b) < 1e-6 if isinstance(b, float) else a == b

    assert all(same(getattr(p, k), v) for k, v in prefs.DEFAULTS.items())
    assert prefs.rgba((0.1, 0.2, 0.3), 0.5) == (0.1, 0.2, 0.3, 0.5)
    if prefs.is_stored():                 # installed as an extension
        p.tri_color = (0.0, 1.0, 0.0)
        p.tri_xray = True
        p.pv_remove_color = (0.0, 0.0, 1.0)
        p.lift = 2.0
        assert not same(p.tri_color, prefs.DEFAULTS["tri_color"])
        assert bpy.ops.mesh.quad_join_display_reset() == {"FINISHED"}
        assert all(same(getattr(p, k), v) for k, v in prefs.DEFAULTS.items())

    _reset_scene()
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=1.0)   # 20 tris
    ob = _new_object("Ico", bm)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    assert bpy.ops.mesh.quad_join_preview() == {"FINISHED"}
    st = ADDON.preview._state
    assert len(st["lines"]) == 0                 # nothing to remove
    assert len(st["keep_lines"]) == 20 * 6, len(st["keep_lines"])
    assert bpy.ops.mesh.quad_join_preview_clear() == {"FINISHED"}
    assert st["keep_lines"] == []


def test_panel_has_one_join_button():
    ui = sys.modules[ADDON.__name__ + ".ui"]
    _reset_scene()
    ob = _new_object("PanelObj", grid_bm(2))
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    for mode in ("OBJECT", "EDIT"):
        if mode == "EDIT":
            bpy.ops.object.mode_set(mode="EDIT")
        log = []
        panel = types.SimpleNamespace(layout=_FakeLayout(log))
        ui.VIEW3D_PT_quad_join.draw(panel, bpy.context)
        joins = [x for x in log if x[0] == "mesh.quad_join"]
        assert len(joins) == 1 and joins[0][1] == "Join", (mode, log)
        assert any(x[0] == "mesh.quad_join_preview" for x in log)
        head = []
        ui.VIEW3D_PT_quad_join.draw_header_preset(
            types.SimpleNamespace(layout=_FakeLayout(head)), bpy.context)
        assert head and head[0][0] == "mesh.quad_join_help", head
    help_op = sys.modules[ADDON.__name__ + ".operators"].MESH_OT_quad_join_help
    log = []
    help_op.draw(types.SimpleNamespace(layout=_FakeLayout(log)), bpy.context)
    assert hasattr(bpy.ops.mesh, "quad_join_help")
    bpy.ops.object.mode_set(mode="OBJECT")


def main():
    tests = [(k, v) for k, v in globals().items()
             if k.startswith("test_") and callable(v)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception:
            failed += 1
            print("FAIL", name)
            traceback.print_exc()
    print("\n%d passed, %d failed (Blender %s)" % (
        len(tests) - failed, failed, bpy.app.version_string))
    if not os.environ.get("QUAD_JOIN_INSTALLED"):
        ADDON.unregister()
    sys.exit(1 if failed else 0)


main()

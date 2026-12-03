# SPDX-License-Identifier: GPL-3.0-or-later
"""Grid-line growth: the way a modeller detriangulates by hand.

1. Start from a seed: a quad, or a pair of triangles that forms an almost
   rectangular cell in a calm area (or the user's selection).
2. Extend the sides of the finished quads through their corner vertices. An
   edge that continues such a side straight on is a *grid line* and is never
   removed.
3. In the next cell (two triangles behind a quad side) remove the edge that
   is not on a line: the diagonal. Which diagonal that is follows from the
   neighbours' lines, not from the shape of the cell itself.
4. Grow cell by cell, straightest continuation first.
5. Where the line does not continue unambiguously (rows converging, a fan,
   a crease, the end of a row) stop and leave the triangles for a human.

Only edges are removed: no vertex moves or disappears.
"""

import heapq
import math

AUTO_SEED_MIN_SCORE = 0.75   # how rectangular an automatic seed must be
AMBIGUITY_MARGIN = 0.05      # best option must beat the second by this much
MIN_CORNER = math.radians(15.0)   # see quad_is_convex()
RIVALS = True                     # see options() in grow()


def quad_is_convex(vs):
    """True for a properly convex quad (vertices in order): no corner is
    flatter than 180 - MIN_CORNER or sharper than MIN_CORNER degrees.

    The corner limit matters in strips of very thin cells: there a row edge
    and a cell diagonal are almost parallel, and without it growth can pair
    two slivers over the short edge into a "quad" with a ~180 degree corner,
    which then spreads along the whole strip."""
    p = [v.co for v in vs]
    n = (p[2] - p[0]).cross(p[3] - p[1])
    if n.length_squared < 1e-24:
        return False
    for i in range(4):
        u = p[i] - p[(i + 1) % 4]
        w = p[(i + 2) % 4] - p[(i + 1) % 4]
        if w.cross(u).dot(n) <= 0.0:
            return False
        if MIN_CORNER > 0.0:
            if u.length_squared < 1e-24 or w.length_squared < 1e-24:
                return False
            a = u.angle(w)
            if a < MIN_CORNER or a > math.pi - MIN_CORNER:
                return False
    return True


def _other_vert(face, a, b):
    for v in face.verts:
        if v is not a and v is not b:
            return v
    return None


def _edge_between(a, b):
    for e in a.link_edges:
        if e.other_vert(a) is b:
            return e
    return None


def _straightness(p, a, q):
    """cos of the turn p->a->q: 1 = straight on, -1 = back."""
    u = a.co - p.co
    w = q.co - a.co
    if u.length_squared < 1e-24 or w.length_squared < 1e-24:
        return -1.0
    return u.normalized().dot(w.normalized())


def seed_score(edge, can_remove):
    """How good the two triangles across ``edge`` are as a seed cell
    (1 = flat rectangle), or None. The edge must be the longest one of both
    triangles, i.e. a real diagonal."""
    if not can_remove(edge):
        return None
    fa, fb = edge.link_faces
    if len(fa.verts) != 3 or len(fb.verts) != 3:
        return None
    a, b = edge.verts
    c = _other_vert(fa, a, b)
    d = _other_vert(fb, a, b)
    quad = (c, a, d, b)
    if c is None or d is None or c is d or not quad_is_convex(quad):
        return None
    length = edge.calc_length()
    sides = ((a.co - c.co).length, (b.co - c.co).length,
             (a.co - d.co).length, (b.co - d.co).length)
    if length < 0.999 * max(sides):
        return None
    dev = 0.0
    for i in range(4):
        u = quad[i - 1].co - quad[i].co
        w = quad[(i + 1) % 4].co - quad[i].co
        dev += abs(math.degrees(u.angle(w, math.pi / 2)) - 90.0)
    bend = fa.normal.angle(fb.normal, 0.0)
    return 1.0 - dev / 360.0 - bend / math.pi


def corner_error(cell):
    """Largest deviation of a quad corner from 90 degrees (radians)."""
    worst = 0.0
    for i in range(4):
        u = cell[i - 1].co - cell[i].co
        w = cell[(i + 1) % 4].co - cell[i].co
        if u.length_squared < 1e-24 or w.length_squared < 1e-24:
            return math.pi
        worst = max(worst, abs(u.angle(w) - math.pi / 2))
    return worst


def grow(bm, can_remove, scope=None, seed_faces=(), seed_edges=(),
         auto=True, line_angle=math.radians(35.0),
         shape_guard=None, anchors=False,
         anchor_margin=math.radians(20.0), anchor_max=math.radians(25.0),
         doubt=True, doubt_out=None):
    """Plan diagonals to remove by growing quads along grid lines.

    ``can_remove(edge)``: False for edges that must stay (protected).
    ``scope``: set of faces that may change (None = all).
    ``seed_faces`` / ``seed_edges``: user seeds (quads, triangles, edges
    between two triangles). ``auto``: add automatic seeds afterwards.
    ``doubt``: after growing, take back the doubtful cells (see the end of
    this function); their triangles are appended to ``doubt_out`` (a list).
    Returns ``(diagonals, n_seeds)``; ``bm`` is not modified.
    """
    cos_lim = math.cos(line_angle)
    bm.faces.index_update()
    if scope is None:
        def in_scope(_f):
            return True
    else:
        def in_scope(f):
            return f in scope
    used = set()       # triangles already paired
    diags = []
    cells = {}         # diagonal -> (cell, t1, t2)
    heap = []
    counter = [0]

    def free_tri(f):
        return (f is not None and len(f.verts) == 3 and f not in used
                and in_scope(f))

    def options(quad, a, b):
        """Ways to close the cell behind side a-b of ``quad``."""
        e = _edge_between(a, b)
        if e is None:
            return []
        behind = [f for f in e.link_faces if free_tri(f)]
        if len(behind) != 1:
            return []
        t1 = behind[0]
        c = _other_vert(t1, a, b)
        i = quad.index(a)
        pa = quad[i - 1] if quad[i - 1] is not b else quad[(i + 1) % 4]
        j = quad.index(b)
        pb = quad[j - 1] if quad[j - 1] is not a else quad[(j + 1) % 4]
        out = []
        rivals = []   # scores of options that cannot be taken
        # diagonal c-dv; at vertex ``keep`` the side keep-c continues a line
        for dv, keep in ((b, a), (a, b)):
            de = _edge_between(c, dv)
            if de is None or not can_remove(de):
                continue
            t2 = next((f for f in de.link_faces if f is not t1), None)
            if t2 is None or len(t2.verts) != 3:
                continue
            d = _other_vert(t2, c, dv)
            if keep is a:
                cell, sa, sb = (a, c, d, b), c, d
            else:
                cell, sa, sb = (a, d, c, b), d, c
            if len(set(cell)) < 4:
                continue
            score = min(_straightness(pa, a, sa), _straightness(pb, b, sb))
            if not free_tri(t2) or not quad_is_convex(cell):
                # Not available (its second triangle is taken, or the cell
                # is degenerate), but its lines may run just as straight.
                # Then the lines do not decide this cell: the remaining
                # option must not win merely because the rival is gone.
                if RIVALS:
                    rivals.append(score)
                continue
            out.append((score, cell, t1, t2, de))
        out.sort(key=lambda o: -o[0])
        if out and rivals and out[0][0] - max(rivals) < AMBIGUITY_MARGIN:
            return []
        return out

    def best_pair_error(t, other_than):
        """Corner error of the best quad ``t`` could make with any free
        neighbour except ``other_than`` (pi if none)."""
        best_err = math.pi
        for e in t.edges:
            if len(e.link_faces) != 2 or not can_remove(e):
                continue
            g = e.link_faces[0] if e.link_faces[1] is t else e.link_faces[1]
            if g is other_than or not free_tri(g):
                continue
            a, b = e.verts
            c = _other_vert(t, a, b)
            d = _other_vert(g, a, b)
            cell = (c, a, d, b)
            if c is None or d is None or c is d or not quad_is_convex(cell):
                continue
            best_err = min(best_err, corner_error(cell))
        return best_err

    def best(quad, a, b):
        op = options(quad, a, b)
        if not op or op[0][0] < cos_lim:
            return None
        if len(op) > 1 and op[0][0] - op[1][0] < AMBIGUITY_MARGIN:
            return None
        top = op[0]
        if shape_guard is not None:
            # Shape guard: where all edge families run straight (regular
            # triangulations), the lines alone cannot tell the real grid from
            # a lattice of diagonals. Refuse the cell if either triangle makes
            # a clearly squarer quad with another neighbour; the front stops
            # there and that area gets its own seed.
            _s, cell, t1, t2, _de = top
            err = corner_error(cell)
            alt = min(best_pair_error(t1, t2), best_pair_error(t2, t1))
            if err > alt + shape_guard:
                return None
        return top

    def push_sides(quad):
        for i in range(4):
            a, b = quad[i], quad[(i + 1) % 4]
            r = best(quad, a, b)
            if r:
                counter[0] += 1
                heapq.heappush(heap, (-r[0], counter[0], quad, a, b))

    def take(cell, t1, t2, de):
        used.add(t1)
        used.add(t2)
        diags.append(de)
        cells[de] = (cell, t1, t2)
        push_sides(cell)

    def drain():
        while heap:
            _s, _n, quad, a, b = heapq.heappop(heap)
            r = best(quad, a, b)   # the area may have changed meanwhile
            if r:
                take(r[1], r[2], r[3], r[4])

    def seed_pair(e):
        if len(e.link_faces) != 2 or not can_remove(e):
            return False
        f1, f2 = e.link_faces
        if not (free_tri(f1) and free_tri(f2)):
            return False
        a, b = e.verts
        c = _other_vert(f1, a, b)
        d = _other_vert(f2, a, b)
        cell = (c, a, d, b)
        if c is None or d is None or c is d or not quad_is_convex(cell):
            return False
        take(cell, f1, f2, e)
        return True

    n_seeds = 0
    for f in seed_faces:                 # selected quads: finished area
        if len(f.verts) == 4 and in_scope(f):
            push_sides(tuple(f.verts))
            n_seeds += 1
    drain()
    for f in seed_faces:                 # a triangle: pair over its longest edge
        if free_tri(f):
            for e in sorted(f.edges, key=lambda x: -x.calc_length()):
                if seed_pair(e):
                    n_seeds += 1
                    drain()
                    break
    for e in seed_edges:
        if seed_pair(e):
            n_seeds += 1
            drain()
    if auto and anchors:
        # Anchors: pairs that are clearly each other's best partner by shape
        # (square-ish quad, and a clear margin over every other pairing of
        # both triangles). Taken in every zone before growing, so fronts
        # cannot carry a wrong lattice across a change of diagonal direction.
        bests = {}
        for f in bm.faces:
            if not free_tri(f):
                continue
            errs = []
            for e in f.edges:
                if len(e.link_faces) != 2 or not can_remove(e):
                    continue
                g = e.link_faces[0] if e.link_faces[1] is f else e.link_faces[1]
                if not free_tri(g):
                    continue
                a, b = e.verts
                c = _other_vert(f, a, b)
                d = _other_vert(g, a, b)
                cell = (c, a, d, b)
                if c is None or d is None or c is d or not quad_is_convex(cell):
                    continue
                errs.append((corner_error(cell), e))
            errs.sort(key=lambda t: (t[0], t[1].index))
            if errs:
                second = errs[1][0] if len(errs) > 1 else math.pi
                bests[f] = (errs[0][1], errs[0][0], second)
        picks = []
        for f, (e, err, second) in bests.items():
            g = e.link_faces[0] if e.link_faces[1] is f else e.link_faces[1]
            bg = bests.get(g)
            if (bg is None or bg[0] is not e or err > anchor_max
                    or second - err < anchor_margin
                    or bg[2] - err < anchor_margin):
                continue
            if f.index < g.index:
                picks.append((err, e.index, e))
        picks.sort(key=lambda p: (p[0], p[1]))
        for _err, _i, e in picks:
            seed_pair(e)   # anchors are not counted as seeds
        drain()
    if auto:
        cands = []
        for e in bm.edges:
            if len(e.link_faces) == 2 and all(in_scope(f) for f in e.link_faces):
                s = seed_score(e, can_remove)
                if s is not None and s >= AUTO_SEED_MIN_SCORE:
                    cands.append((s, e.index, e))
        cands.sort(key=lambda c: (-c[0], c[1]))
        for _s, _i, e in cands:
            if seed_pair(e):
                n_seeds += 1
                drain()
    if doubt and cells:
        diags = _drop_doubtful(bm, cells, diags, used, in_scope, cos_lim,
                               doubt_out)
    return diags, n_seeds


def _drop_doubtful(bm, cells, diags, used, in_scope, cos_lim, doubt_out):
    """Take back the doubtful cells at the edge of the grown area.

    A cell is accepted through one side only. Afterwards every planned cell
    that borders a triangle which stays a triangle is checked against all its
    quad neighbours: if the sides of the cell and of a neighbour do not
    continue each other within the line limit, the lines disagree there (two
    fronts with different lattices met, or the front ran into a fan). Such a
    cell is doubtful: it is not joined and its two triangles are left for a
    human. Cells in the middle of the grid, including the ones around a real
    pole, are not touched, because they do not border a leftover triangle.
    """
    by_edge = {}       # edge -> [cell, ...] of planned cells and existing quads

    def sides(cell):
        for i in range(4):
            e = _edge_between(cell[i], cell[(i + 1) % 4])
            if e is not None:
                yield i, e

    quads = {de: rec[0] for de, rec in cells.items()}
    for cell in quads.values():
        for _i, e in sides(cell):
            by_edge.setdefault(e, []).append(cell)
    for f in bm.faces:
        if len(f.verts) == 4 and in_scope(f):
            cell = tuple(f.verts)
            for e in f.edges:
                by_edge.setdefault(e, []).append(cell)

    def is_doubtful(cell):
        touches = False
        worst = 1.0
        for i, e in sides(cell):
            a, b = cell[i], cell[(i + 1) % 4]
            for f in e.link_faces:
                if len(f.verts) == 3 and f not in used and in_scope(f):
                    touches = True
            for other in by_edge.get(e, ()):
                if other is cell:
                    continue
                ia, ib = other.index(a), other.index(b)
                oa = other[ia - 1] if other[ia - 1] is not b else other[(ia + 1) % 4]
                ob = other[ib - 1] if other[ib - 1] is not a else other[(ib + 1) % 4]
                worst = min(worst,
                            _straightness(oa, a, cell[i - 1]),
                            _straightness(ob, b, cell[(i + 2) % 4]))
        return touches and worst < cos_lim

    owner = {id(rec[0]): de for de, rec in cells.items()}
    dropped = set()
    todo = list(cells)
    while todo:
        de = todo.pop()
        if de in dropped:
            continue
        cell, t1, t2 = cells[de]
        if not is_doubtful(cell):
            continue
        dropped.add(de)
        used.discard(t1)
        used.discard(t2)
        if doubt_out is not None:
            doubt_out.extend((t1, t2))
        near = set()
        for _i, e in sides(cell):
            by_edge[e] = [c for c in by_edge[e] if c is not cell]
            near.update(id(c) for c in by_edge[e])
        # neighbours now border a leftover triangle: check them
        todo.extend(owner[i] for i in near if i in owner)
    return [d for d in diags if d not in dropped]

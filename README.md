# Quad Join

A Blender extension that turns triangles back into quads **the way a modeller
does it by hand**: start from a clean cell, follow the grid lines, remove only
the diagonals. Edges you care about stay exactly where they are: sharp edges
(Mark Sharp), UV seams, material borders and UV splits. No vertex is moved.

[Русская версия](README.ru.md)

## Two methods

**Grid Lines** (default). Quads grow from a seed along the grid lines of the
mesh:

1. Seeds: in Object Mode the most rectangular pairs in calm areas (found
   automatically); in Edit Mode your selection: a quad, a triangle or an
   edge between two triangles.
2. The sides of finished quads are extended through their corner vertices.
   An edge that continues such a side straight on is a *grid line* and is
   never removed.
3. In the next cell the edge that is not on a line, the diagonal, is
   removed. Which diagonal that is follows from the neighbours' lines, not
   from the shape of the cell, so neighbouring cells may have their diagonals
   in different directions and still come out right.
4. Cells with the straightest continuation go first. A cell must be properly
   convex: no corner flatter than 165° or sharper than 15° (this keeps
   growth from pairing slivers in strips of very thin cells). If the other
   diagonal of the cell would continue the lines just as straight, the cell
   is left alone even when that other choice is no longer available.
5. Where a line does not continue clearly (rows converge, a fan, a crease,
   the end of a row) growing stops and the triangles are left for you.
   Doubtful cells are taken back too (*Skip Doubtful*): a cell at the edge of
   the grown area whose sides do not continue the sides of a neighbouring
   quad within the limit stays two triangles.
   Optionally *Fill Remaining* joins them with Blender's Tris to Quads.

Two optional safeguards (Object Mode, **off by default**) can help on regular
triangulations, where every vertex has six edges and the diagonals form
straight lines too, so growth may switch to a lattice of diagonals. They
choose pairs by shape in places, so the result is less uniform and more
triangles are left; try them only when plain growth goes wrong:

- **Shape Anchors**: before growing, pairs that are clearly each other's best
  partner by shape are joined in every zone, so a front cannot carry a
  wrong lattice across a change of diagonal direction.
- **Shape Guard**: a cell is not taken if its triangles make a clearly
  squarer quad with another neighbour; the front stops there instead of
  switching to the diagonal lattice.

**Best Shape**. Each pair of triangles is scored by the quad it would make
(flat and square is best) and pairs are joined best first, like Blender's
*Tris to Quads*, with a re-pairing pass that leaves fewer triangles.
Fast and complete, but it does not look at the neighbours' lines.

## Features

- **Safe by default**: sharp edges, UV seams, material borders and UV
  discontinuities (any UV map) are never dissolved, in both methods and in
  the fill step. Each protection can be turned off.
- **Preview**: a viewport overlay shows the edges that will be removed
  (green) and the triangles that will stay, colored by reason: orange =
  protected edge, red = the grid line does not continue or the cell is
  doubtful (or the angle / shape limit), blue = mesh border or no free
  neighbour. The mesh is not changed. The overlay disappears when the
  selection or the mode changes.
- **Result in a copy**: in Object Mode the result goes to a new object
  `<name>_quads` (same transform, modifiers, materials and per-face
  materials). The original is left untouched. *Result: In Place* changes
  the selected objects instead.
- **Object Mode = automatic**: the whole selected objects, seeds found
  automatically.
- **Edit Mode = manual seed**: select a quad, a triangle or an edge between
  two triangles. Only the connected piece of mesh that holds the seed is
  changed, the other pieces of the object stay as they are, so you choose
  which parts get detriangulated. After joining, the remaining triangles are
  selected. (Best Shape in Edit Mode works on the selected faces.)
- **Show Triangles**: a live highlight, separate from Preview. Every
  triangle is drawn red with its own outline, on the selected objects or on
  every visible mesh of the scene, in Object Mode and in Edit Mode. It
  follows the mesh while you work: delete a triangle or join two into a quad
  (by hand or with Join) and the highlight goes away. The panel shows how
  many triangles are left. The base mesh is shown, modifiers not applied.
- **Help**: the **?** button in the panel header explains every setting.
- **Report**: new quads and triangles left (and how many of them are
  doubtful), in the sidebar and in the status bar. The full numbers
  (n-gons, poles, seeds, triangles kept per reason) are available from
  Python: `core.format_report(report)`.

## Install

1. Download `quad_join-<version>.zip` from the
   [Releases](../../releases) page.
2. In Blender: *Edit → Preferences → Get Extensions → ⌄ → Install from Disk…*
   and pick the zip (or drag the zip into the Blender window).

Requires Blender 4.2 or newer. Tested on 4.3, 4.5 and 5.1. Topology-aware
fill (Topology Influence) is used on Blender 4.4+.

## Use

Sidebar (`N`) → **Quad Join** tab, in Object Mode or Edit Mode.

| Setting | Method | Meaning |
|---|---|---|
| Method | | Grid Lines or Best Shape. |
| Max Line Bend | Grid Lines | How much a grid line may bend at a vertex and still continue (default 35°). Lower is more accurate, higher grows further. |
| Shape Guard | Grid Lines, Object Mode | Refuse a cell whose triangles make a quad this much squarer (max corner error) with another neighbour. Off (0) by default. |
| Shape Anchors | Grid Lines, Object Mode | Join shape-confident pairs in every zone before growing. Off by default. |
| Skip Doubtful | Grid Lines | Do not join cells at the edge of the grown area whose sides do not continue a neighbouring quad; their triangles stay. On by default. |
| Fill Remaining | Grid Lines | Join the triangles left after growing with Blender's Tris to Quads (no angle limits, protected edges kept). More quads, but paired by shape. |
| Max Angle | Best Shape | Largest bend between two triangles that may become one quad (default 40°). |
| Max Shape Error | Best Shape | Largest deviation of any quad corner from 90° (default 40°). Concave quads are never made. |
| Maximize Quads | Best Shape | Re-pair neighbours after the first pass to leave fewer triangles. |
| Keep Sharp Edges / UV Seams / Material Borders / UV Splits | both | Edges that are never removed. |
| Result | Object Mode | *New Object* (`<name>_quads`, default) or *In Place*; *Hide Original* for the copy. |

Buttons:

- **Join** – one button for both methods and both modes: the method is
  chosen in *Method*; in Object Mode it works on the selected objects and
  writes to *Result*, in Edit Mode on the selected faces. After running, the
  settings can be changed in the *Adjust Last Operation* panel (`F9`).
- **Show Triangles / Hide Triangles** – the live triangle highlight;
  *Selected* / *Scene* above it chooses the meshes.
- **Preview** – draw the overlay and the expected numbers. The overlay is a
  snapshot: press Preview again after editing the mesh, or ✕ to hide it.

The operators are also in *Edit Mode → Face* menu and the *Object* menu:
`mesh.quad_join`, `mesh.quad_join_preview`, `mesh.quad_join_preview_clear`,
`mesh.quad_join_tris_live`.

## Display settings

*Display* section at the bottom of the panel (also in *Preferences → Add-ons
→ Quad Join*). The settings are stored in the preferences, so they are the
same in every file.

| Setting | Overlay | Meaning |
|---|---|---|
| Color, Opacity | Show Triangles | Fill of a triangle. Opacity 0 = outlines only. |
| Outlines, Outline Color, Outline Width | Show Triangles | The three edges of every triangle. |
| X-Ray | Show Triangles | Draw through the mesh: triangles on the far side and behind other objects are visible too. |
| Edges to Remove | Preview | Color of the edges the join removes. |
| Show Edges of Kept Triangles, color | Preview | Outline of the triangles the join leaves. |
| Line Width | Preview | Width of both kinds of lines. |
| Fill Kept Triangles, Fill Opacity | Preview | Fill of the triangles the join leaves. |
| Protected / Lines, Doubtful / Border, No Neighbour | Preview | Fill colors by the reason a triangle stays. |
| X-Ray | Preview | Draw through the mesh. |
| Surface Offset | both | How far the overlays are lifted off the surface: raise it if an overlay flickers, lower it if it floats. |
| Reset Display Settings | both | Back to the defaults. |

### From Python

```python
import bmesh, math
from bl_ext.user_default.quad_join import core  # module path of the installed extension

bm = bmesh.new()
bm.from_mesh(obj.data)
report = core.run(bm, settings=core.Settings(method="LINES",
                                              line_angle=math.radians(35),
                                              fill=True))
bm.to_mesh(obj.data)
bm.free()
print("\n".join(core.format_report(report)))
```

`core.run(bm, faces=None, settings=None)` works on all faces or on the given
ones. `grow.grow(...)` and `core.plan(...)` return the planned edges / pairs
without changing the mesh.

Not in scope: rebuilding edge flow or remeshing. Long thin triangles and
fans stay triangles; use a retopology tool for those.

## Development

Run the tests in background Blender with a temporary user profile (your
preferences and extensions are not touched):

```powershell
powershell -File tests/run_tests.ps1 -Blender "C:\Program Files\Blender Foundation\Blender 5.1\blender.exe"
powershell -File tests/run_tests.ps1 -Blender "...\blender.exe" -Installed   # build zip, install it, test the installed copy
```

```sh
tests/run_tests.sh /path/to/blender
```

Build the zip:

```sh
blender --command extension build --source-dir . --output-dir dist
```

or `powershell -File tools/build.ps1 -Blender "...\blender.exe"`.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).

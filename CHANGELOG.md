# Changelog

## 1.4.0

- **Display settings**: a *Display* section in the sidebar panel, also in
  *Preferences → Add-ons → Quad Join*; kept between sessions.
  - Show Triangles: fill color, opacity, outlines on / off, outline color
    and width, X-ray (draw through the mesh).
  - Preview: color of the edges to remove, color of the edges of the
    triangles that stay (new: these triangles are outlined), line width,
    fill on / off, fill opacity, the three fill colors by reason, X-ray.
  - Surface Offset for both overlays, and Reset Display Settings.

## 1.3.0

- **Show Triangles**: a live highlight, separate from Preview. Every
  triangle is drawn red with its own outline, on the selected objects or on
  every visible mesh of the scene (*Selected* / *Scene*), in Object Mode and
  in Edit Mode. It follows the mesh: delete a triangle or join two into a
  quad and the highlight goes away. The panel shows the number of
  triangles. Nothing in the mesh is changed.

## 1.2.3

- Grid Lines: doubtful cells are no longer joined (*Skip Doubtful*, on by
  default). A cell is accepted through one side only; after growing, every
  cell that borders a leftover triangle is checked against all its quad
  neighbours, and if their sides do not continue each other within *Max
  Line Bend* (two fronts with different lattices met, or the front ran into
  a fan) the cell is taken back. Its triangles stay, are reported as
  `doubt` and are not touched by *Fill Remaining*. Cells inside the grid,
  including those around a real pole, are not affected.
- Preview removes itself when the selection or the mode changes.
- The panel report is two lines (new quads, triangles left); the colour
  legend moved to the help popup (**?**).

## 1.2.2

- Grid Lines: fixed broken grids in strips of very thin cells (aspect
  20:1 and more). There a row edge and a cell diagonal are almost parallel,
  and growth could pair two slivers over the short edge into a "quad" with a
  ~180 degree corner, which then spread along the strip and shifted the
  columns. Cells with a corner flatter than 165 or sharper than 15 degrees
  are now refused. The result no longer depends on where the seed is.
- Grid Lines: a cell is also refused when its other diagonal choice would
  run just as straight but is unavailable (its second triangle is already
  taken or the cell is degenerate). Before, the remaining option won by
  default and could shift the grid by one cell.

## 1.2.1

- Grid Lines is pure line growth again by default: Shape Guard and Shape
  Anchors (added in 1.2.0) pulled the result towards shape pairing and left
  patches of triangles on skewed grids. Both are now off by default and
  only available in Object Mode; a manual seed in Edit Mode always grows
  by lines alone.

## 1.2.0

- Grid Lines no longer switches to a lattice of diagonals where the
  direction of the triangulation diagonals changes (regular meshes with
  6-edge vertices, fans around corners):
  - **Anchors**: pairs that are clearly each other's best partner by shape
    are joined in every zone before growing.
  - **Shape Guard** (default 15°): a cell is refused if its triangles make a
    clearly squarer quad with another neighbour; the front stops there.
- One **Join** button for both methods; Object Mode output is the *Result*
  setting (New Object / In Place).
- Seeds: Object Mode = automatic over the whole object; Edit Mode = manual
  seed, and only the connected piece of mesh holding the seed is changed.
- **?** help button in the panel header; a hint line shows what the current
  mode will do.


## 1.1.0

- New default method **Grid Lines**: quads grow from seeds along the grid
  lines of the mesh, removing only diagonals, and stop where a line does not
  continue clearly. Seeds are automatic or, in Edit Mode, the selection.
- *Fill Remaining*: join what is left with Blender's Tris to Quads (no angle
  limits, Topology Influence on Blender 4.4+, protected edges kept).
- The previous algorithm stays as method **Best Shape**.
- Report: poles before / after and number of seeds; new reason "lines".
- Edit Mode: the remaining triangles are selected after joining.
- Python: `core.run()` (`core.join_tris()` still works).

## 1.0.0

- First release: tris to quads by quad shape, protected sharp edges, UV
  seams, material borders and UV splits, preview overlay, result in a copy,
  report in numbers.

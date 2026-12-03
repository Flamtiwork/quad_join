# Changelog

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

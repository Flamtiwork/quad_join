# Quad Join

A Blender extension that joins pairs of triangles into quads **without removing
edges you care about**: sharp edges (Mark Sharp), UV seams, material borders
and UV splits stay exactly where they are. No vertex is moved.

Blender's built-in *Tris to Quads* can do the same with its "Compare" options,
but they are off by default and it gives no feedback. Quad Join keeps the
protected edges by default, shows the result before you apply it, and tells
you in numbers what happened and why some triangles were left.

[Русская версия](README.ru.md)

## Features

- **Safe by default**: sharp edges, UV seams, material borders and UV
  discontinuities (any UV map) are never dissolved. Each can be turned off.
- **Preview**: a viewport overlay shows the edges that will be removed (green)
  and the triangles that will stay, colored by reason:
  orange = protected edge, red = angle or shape limit, blue = mesh border or
  the partner was used by a better quad. The mesh is not changed.
- **Result in a copy**: in Object Mode the result goes to a new object
  `<name>_quads` (same transform, modifiers, materials and per-face
  materials). The original is left untouched. *Join in Place* is available too.
- **Edit Mode**: works on the selected faces only.
- **Report**: triangles before → after, quads, n-gons, and how many triangles
  were kept for each reason (sharp, seam, material, uv, angle, shape,
  boundary, paired). Shown in the sidebar and in the status bar.
- **Better pairing**: after a best-first pass, neighbours are re-paired to
  leave fewer triangles, without trading a good quad for bad ones.

## Install

1. Download `quad_join-<version>.zip` from the
   [Releases](../../releases) page.
2. In Blender: *Edit → Preferences → Get Extensions → ⌄ → Install from Disk…*
   and pick the zip (or drag the zip into the Blender window).

Requires Blender 4.2 or newer. Tested on 4.3, 4.5 and 5.1.

## Use

Sidebar (`N`) → **Quad Join** tab, in Object Mode or Edit Mode.

| Setting | Meaning |
|---|---|
| Max Angle | Largest bend between two triangles that may become one quad (default 40°). |
| Max Shape Error | Largest deviation of any quad corner from 90° (default 40°). Concave quads are never made. |
| Keep Sharp Edges | Do not remove edges marked sharp. |
| Keep UV Seams | Do not remove UV seams. |
| Keep Material Borders | Do not join triangles with different materials. |
| Keep UV Splits | Do not join triangles whose UVs are not continuous across the shared edge. |
| Maximize Quads | Re-pair neighbours after the first pass to leave fewer triangles. |

Buttons:

- **Preview** – draw the overlay and the expected numbers. The overlay is a
  snapshot: press Preview again after editing the mesh, or ✕ to hide it.
- **Join to New Object** / **Join in Place** (Object Mode), **Join Selected
  Faces** (Edit Mode). After running, the settings can be changed in the
  *Adjust Last Operation* panel (`F9`).

The operators are also in *Edit Mode → Face* menu and the *Object* menu:
`mesh.quad_join`, `mesh.quad_join_preview`, `mesh.quad_join_preview_clear`.

### From Python

```python
import bmesh
from bl_ext.user_default.quad_join import core  # module path of the installed extension

bm = bmesh.new()
bm.from_mesh(obj.data)
report = core.join_tris(bm, settings=core.Settings(keep_uv=False))
bm.to_mesh(obj.data)
bm.free()
print(core.format_report(report))
```

`core.plan(bm, faces, settings)` returns the planned pairs and the reason for
each triangle that stays, without changing the mesh.

## How it works

1. Every edge shared by two triangles of the working set is a candidate.
   It is rejected when it is protected, when the triangles bend more than
   *Max Angle*, or when the quad would be concave or skewed more than
   *Max Shape Error*.
2. Candidates are scored (flat and square = best) and paired best first,
   each triangle at most once.
3. *Maximize Quads*: an unpaired triangle may take a paired neighbour if that
   neighbour's old partner can pair with another free triangle.
4. Each pair is joined into one face (`bmesh.utils.face_join`), so vertices,
   UVs and other loop data stay as they were.

Not in scope: rebuilding edge flow or remeshing. Long thin triangles stay
triangles; use a retopology tool for that.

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

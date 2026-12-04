# Mesh preparation (before any shading)

Shading is evaluated from interpolated vertex normals, so the mesh decides whether a surface
looks smooth, faceted or streaked — no material can fix a bad sample grid. CAD/EDA
tessellation is optimised for size, not shading: long sliver triangles, fans on flat caps,
faces split along every B-rep patch (duplicate vertices = hard seams), zero-area faces.

## Order of operations

1. `bpr_mesh.analyze(target)` — read-only report + suggested plan. Show the user the issue counts.
2. `bpr_mesh.repair(target)` — weld 1 µm seams, dissolve degenerate faces, delete loose geometry
   (optional `limited_dissolve=True` turns triangle fans on flat caps into clean n-gons).
3. `bpr_normals.fix_normals(target)` — after repair, because welding changes which faces form
   closed shells.
4. `bpr_mesh.smooth(target, plan=rep["plan"])` — modifier stack per object (all named `BPR_*`,
   non-destructive; re-running replaces them).
5. `bpr_mesh.shading_diagnostic(path)` — glossy MatCap Workbench render; look at it. Reflections
   must flow continuously across flat and curved faces (the "zebra" check). Then shade.

Measured on test files: one enclosure had 6 sliver-dominated bodies and one non-manifold
body; repair merged 122 vertices and removed 468 degenerate faces. With plain smooth shading the
front face showed large triangular streaks; with Bevel + Weighted Normal it is clean. The PCB:
1965 sliver-heavy objects, 224 with degenerate faces, 973 non-manifold, 53 with unwelded seams;
repair merged 15k vertices and removed 43k degenerate faces in ~3 s.

## Issues the analysis reports

| Issue | Threshold | Visible symptom | Fix |
|---|---|---|---|
| unwelded_seams | duplicate verts > 2 % | hard lines along patch borders, bevel/subd tear | `repair()` weld |
| sliver_triangles | > 15 % tris with aspect > 20 | streaks/pinches on flat faces with smooth shading | Weighted Normal; limited dissolve |
| degenerate_faces | zero-area tris | black specks, NaN normals | `repair()` |
| loose_geometry | edges/verts without faces | stray lines in wireframe, nothing in render | `repair()` |
| non_manifold | edges with ≠2 faces | bevel modifier tears; SSS/transmission leak | avoid Bevel modifier; use shader Bevel |
| ngons | > 5 % | bad subdivision, triangulation flips | only matters for Subsurf/Remesh |

## Modifier toolbox

| Method (`smooth(method=…)`) | Stack | Pros | Cons | Use on |
|---|---|---|---|---|
| `smooth_angle` (default for PCB layers) | smooth shading + sharp edges by angle (40°) | removes facets on hole walls, board edges and rounded outlines; planar faces unchanged; free | no edge rounding | PCB layers (mask, silk, copper, FR4), planar parts |
| `flat_layer` | flat shading | exact, free | faceted on every curve | only when facets are intended (tag the object `bpr_keep_flat`) |
| `weighted` | smooth-by-angle + **Weighted Normal** (face area, keep sharp) | fixes CAD sliver streaks without changing shape; cheap | no real edge rounding | components, non-manifold shells, any CAD part |
| `bevel_weighted` (default for welded CAD parts) | smooth-by-angle + (CAD triangulation: limited dissolve 0.5° first) + **Bevel** (angle-limited, 0.4 mm, 3 seg, harden normals, clamp, arc miter) + Weighted Normal; extent-guarded | real highlight-catching edges, works in EEVEE and for close macro, keeps shape | needs welded, mostly manifold mesh; more polygons; arc miters on sliver triangles can explode (guarded) | housings, covers, metal parts |
| `subsurf` | smooth shading + **Subdivision Surface** | perfectly smooth curvature | lumps on triangulated CAD | quad/sub-d models only (`kind = quad_subd`) |
| `remesh_subd` | **Remesh** voxel 0.4 mm + Subsurf + **Corrective Smooth** | rescues a terrible mesh into a smooth organic surface | changes shape, erases details < 2 voxels (text, ribs, holes) | soft/organic parts without fine detail (silicone, pebbles); never logos |
| `remesh_quad` | voxel remesh (watertight) → **QuadriFlow** (all quads, loops along the curvature, sharp edges kept) → **Smart UV Project** → Subsurf; destructive, original kept as `BPR_ORIG_<name>` | clean loops: smooth highlights after subdivision on glossy curves with ~3× fewer faces than voxel; UVs ready for decals, image labels, baking, glTF/EEVEE export | slow on big parts (seconds to minutes), changes shape slightly, erases details < 2 edge lengths, destructive (`restore_mesh`), triggers a geometry drift warning | glossy organic parts (grips, buttons, soft-touch shells, knobs) that will carry a label/decal or be exported; never logos, PCB parts or hard-surface CAD |
| `none` | — | — | — | keep artist-made shading |

Shader Bevel node (in every library material) vs Bevel modifier: the node is render-time,
Cycles-only, mesh-agnostic (works on broken CAD meshes) but only fakes the normal; the modifier
creates real geometry (silhouette and reflections change, works in EEVEE) but needs a clean
mesh. They combine well: modifier for the main edges, node for the rest.

## Clean-quad remesh (`remesh_quad`) — when the topology matters

Cycles shades from normals, so topology alone never shows in a still render: a voxel grid,
triangles and quads with loops look the same until the surface is **subdivided** or **reflects
a sharp source**. Then it does:

| Aspect | `remesh_subd` (voxel grid) | `remesh_quad` (QuadriFlow + UV) |
|---|---|---|
| Faces | uniform grid, loops ignore the shape | quads aligned with principal curvature and sharp edges, few poles |
| Glossy curved surface after Subsurf | slight waviness of highlights along the grid (zebra test) | clean, continuous highlights |
| Faces for the same smoothness | 1× | ~0.3× |
| Sharp creases | rounded off | kept (`preserve_sharp`) |
| UVs | none (the modifier drops them) | Smart UV Project, 66°, ready for decals/bake/export |
| Reversible | yes (modifiers) | through `restore_mesh` (original mesh kept) |
| Cost | instant, live | seconds to minutes, applied |
| Matte VDI/FDM plastics, PCB parts, CAD hard-surface | no visible gain | no visible gain — use `weighted` / `bevel_weighted` |

UVs are not needed by the skill's own materials: grain, VDI, FDM and noise use Object
coordinates and brushed metal a radial tangent, so they work on any topology. UVs pay off for
image decals and labels, texture baking (AO/normal for EEVEE or web), glTF export and texture
painting. Edge length `edge_mm` (0.6 mm) sets the QuadriFlow face count (area / edge², clamped
1,500–80,000); the voxel pass runs at half of it. Check `quad_share` (≈1.0) and `poles` in the
report and look at a zebra/MatCap preview of the glossy part.

## Tuning

- Edges too soft/hard: `smooth(..., bevel_mm=0.2…1.0)`; consumer products 0.3–0.8 mm, machined
  metal 0.1–0.3 mm, PCB components leave to the shader node.
- Unwanted hard creases on gentle curves: raise `angle_deg` (30 → 45).
- Facets visible on cylinders: the CAD export was too coarse — re-export finer (Fusion: mesh
  refinement *High*/custom normal deviation ≤ 5°) rather than smoothing harder.
- Remesh too slow/lossy: increase `voxel_mm` for speed, decrease for detail; apply it to the
  single organic part, not the whole product.
- Apply modifiers (Ctrl+A) only before exporting or exploding geometry; for rendering keep them live.

**Bevel thickness guard.** `smooth()` never adds a bevel wider than 25 % of the part's thinnest
wall (`min_thickness`: smallest bbox side or the 10th percentile of inward ray lengths). A
0.4 mm bevel on a 0.2 mm logo glyph folds its faces over at sharp corners — black wedges with no
vertex explosion, so the extent guard does not see it. Below 0.02 mm a planar extrusion (plate,
glyph, label) gets flat shading with sharp edges, anything else Weighted Normal without a
bevel; `thin_parts` in the report lists them. Inlay glyphs are handled by `bpr_inlay`.

## Shading audit and fix loop (`shading_audit`, `fix_shading`)

Shade Smooth changes how light and texture read on every surface: the shading normal is
interpolated from the corner normals, and the bump of textured materials (VDI grain, FDM layers)
is added on top of that interpolated normal. Texture *placement* does not move (it uses
object/UV coordinates), but a bent normal shows as a dark gradient or streak that the texture
then rides on. CAD triangulation causes exactly that: the corners of a big flat face take part
of their normal from the sliver fans and fillet strips around them.

So smoothing is followed by measurement, and geometry work is done only where the measurement
fails — not a fixed recipe, and not a remesh "just in case":

1. `shading_audit(target)` — on the evaluated mesh (modifiers included), per object:
   - planar patches = faces joined across edges whose normals agree within 0.5°;
   - dominant patches = at least 4× larger than every patch they meet across a smooth edge
     (the big flat faces; fillet strips and cylinder facets are not judged — curvature there is
     the point);
   - defect = a dominant face whose corner normals deviate > 8° from the face normal (a tangent
     fillet legitimately tilts them ~4–7°; real streaks are 10–100°);
   - fails when defects cover > 2 % of the dominant area and > 0.5 mm², when the evaluated
     extent exceeds 1.5× the base mesh, or when any vertex is non-finite.
2. `fix_shading(failing)` — per failing object, one level at a time, re-measuring after each:

   | Level | Change | What it fixes |
   |---|---|---|
   | 0 | smooth by angle 40° | facets on curves |
   | 1 | Weighted Normal (face area, keep sharp) | big face pulled by small neighbours |
   | 2 | sharp edges where a dominant patch meets a neighbour at > 15° | small parts whose flat faces are ringed by many tiny rounding facets |
   | 3 | limited dissolve 0.5° + Weighted Normal at full weight, borders re-sharpened | sliver fans inside flat faces |
   | 4 | Bevel (sharp miter, width ≤ 1/40 of the thinnest side) + Weighted Normal, extent-guarded | hard transitions that need real rounding |

   PCB layer objects stop at level 2; Remesh is never automatic (it erases holes, text and
   ribs — choose `smooth(method="remesh_subd")` for soft organic parts yourself).
3. Look at the MatCap `shading_diagnostic` of anything in `failing_after`; the usual remaining
   cause is coarse tessellation (export finer) or an open shell.

Calibration on a test enclosure body (8,020 faces, 99 % triangles, slivers 16 %):

| State | Defect share | Visible in MatCap |
|---|---|---|
| smooth only | 76 % | diagonal light/shadow bands across the floor, pinched boss |
| + Weighted Normal | 35 % | weaker bands |
| + dissolve + WN | 7 % | faint |
| `fix_shading` result (level 3) | < 2 % | clean, no bevel needed |
| bevel + WN (hand fix) | 0.01 % | clean |

On a 4,653-object PCB the whole pass takes ~6–8 s and a second run changes nothing.

**Bevel explosion.** On Blender 5.2 for Windows, the Bevel modifier with `miter_outer =
MITER_ARC` on that 8,020-face body sent 1,196 evaluated vertices to ~2e15 m (the Linux build
does not reproduce it: platform numerics). The spikes leave the frame, so previews and the MatCap
look normal while every bbox-based step downstream (camera fit, light placement, exposure
regions) breaks. Limited dissolve first (8,020 → 2,722 faces) makes even the arc miter safe; the
sharp miter never exploded. `smooth()` dissolves CAD triangulation before a Bevel and
`_guard_extent` swaps the miter, then removes the Bevel, if the evaluated extent grows > 1.5×.

## Shade Smooth pass (`ensure_smooth`)

`bpr_mesh.ensure_smooth(target=None, angle_deg=40.0, min_smooth=0.95, weighted=True)` is the last
body-preparation step (pipeline stage 4d). Run it after the coplanar validation and again after
any operation that creates or rebuilds geometry (`split_metal`, `add_solder`, imported parts),
because separated pieces come out flat-shaded. It ends with `fix_shading()` (above) on the
objects it covers (`fix=False` skips it).

- Objects with a Subdivision modifier (solder mounds, sub-d parts): every face smooth; creases,
  not sharp edges, define their rims.
- Other meshes whose smooth fraction is below `min_smooth` or that have no `sharp_edge`
  attribute: `shade_smooth()` + `set_sharp_from_angle(40°)`. A mesh shared by several objects
  is copied first so one call never changes an object outside the target.
- CAD parts that are not PCB layers get `BPR_WeightedNormal` (keep sharp) when they have none,
  which keeps large flat faces flat next to the smoothed curves.
- Skipped: `STUDIO_*`, `CAM_*`, `BPR_DIAG*` and objects with the custom property
  `bpr_keep_flat`.
- Returns `objects`, `smoothed`, `subd_cages`, `custom_normals`, `examples`; a second run
  smooths 0 objects.

Why 40°: CAD exports tessellate holes, pins and cylinders with ~12 segments (30° between
facets), so a threshold above 30° blends them; 45° chamfers and 90° box edges stay crisp.
Shade smooth only changes normals: the polygonal outline of a coarse hole or round corner is
geometry, so fix that with a finer export or the Bevel/Subdivision methods above.


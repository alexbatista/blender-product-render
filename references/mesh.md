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

Measured on Alex's files: the Florence case had 6 sliver-dominated bodies and one non-manifold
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
| `bevel_weighted` (default for welded CAD parts) | smooth-by-angle + **Bevel** (angle-limited 30°, 0.4 mm, 3 seg, harden normals, clamp) + Weighted Normal | real highlight-catching edges, works in EEVEE and for close macro, keeps shape | needs welded, mostly manifold mesh; more polygons | housings, covers, metal parts |
| `subsurf` | smooth shading + **Subdivision Surface** | perfectly smooth curvature | lumps on triangulated CAD | quad/sub-d models only (`kind = quad_subd`) |
| `remesh_subd` | **Remesh** voxel 0.4 mm + Subsurf + **Corrective Smooth** | rescues a terrible mesh into a smooth organic surface | changes shape, erases details < 2 voxels (text, ribs, holes) | soft/organic parts without fine detail (silicone, pebbles); never logos |
| `none` | — | — | — | keep artist-made shading |

Shader Bevel node (in every library material) vs Bevel modifier: the node is render-time,
Cycles-only, mesh-agnostic (works on broken CAD meshes) but only fakes the normal; the modifier
creates real geometry (silhouette and reflections change, works in EEVEE) but needs a clean
mesh. They combine well: modifier for the main edges, node for the rest.

## Tuning

- Edges too soft/hard: `smooth(..., bevel_mm=0.2…1.0)`; consumer products 0.3–0.8 mm, machined
  metal 0.1–0.3 mm, PCB components leave to the shader node.
- Unwanted hard creases on gentle curves: raise `angle_deg` (30 → 45).
- Facets visible on cylinders: the CAD export was too coarse — re-export finer (Fusion: mesh
  refinement *High*/custom normal deviation ≤ 5°) rather than smoothing harder.
- Remesh too slow/lossy: increase `voxel_mm` for speed, decrease for detail; apply it to the
  single organic part, not the whole product.
- Apply modifiers (Ctrl+A) only before exporting or exploding geometry; for rendering keep them live.

## Shade Smooth pass (`ensure_smooth`)

`bpr_mesh.ensure_smooth(target=None, angle_deg=40.0, min_smooth=0.95, weighted=True)` is the last
body-preparation step (pipeline stage 4d). Run it after the coplanar validation and again after
any operation that creates or rebuilds geometry (`split_metal`, `add_solder`, imported parts),
because separated pieces come out flat-shaded.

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


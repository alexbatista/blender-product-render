# Phase `geometry` — clean, orient, split, seat, smooth and de-z-fight the model

`bpr_phases.run("geometry", **options)` — old stages 2b–2e, 4a (geometry part), 4a′, 4b′,
4c, 4d. Requires `organize` (done or skipped). Re-runnable (`restart=True`); re-running it
makes shading, stage, look-dev and render `stale`.

Board objects and enclosure objects are told apart by the organize tags (`bpr_board`,
`bpr_part`); without tags a `pcb` import is all board and a `product` import all enclosure
(`bpr_phases.split_kinds`). Steps that do not apply (no board, no enclosure) finish at once.

| Step | Call | Batched | Notes |
|---|---|---|---|
| `classify` | `bpr_pcb.classify(board objects)` | | keeps the tags of organised boards |
| `analyze` | `bpr_mesh.analyze` | ✓ | read-only: slivers, unwelded seams, degenerate/loose geometry, non-manifold, ngons; tell the user what was found (`issue_counts`); `references/mesh.md` |
| `repair` | `bpr_mesh.repair` | ✓ | weld 1 µm seams, remove degenerate faces and loose bits |
| `normals` | `bpr_normals.fix_normals(batch, verify=False, center=<product centre>)` | ✓ | ray-parity orientation on a welded copy (works on unwelded Altium/STEP bodies), plates by side tag |
| `normals_verify` | `bpr_normals.verify_normals(product)` | | 6-direction ray-grid audit over the whole product, re-runs bad objects with 4× samples — **report `share`** (expect < 0.5 %, `ok`) |
| `chip_passives` | `bpr_chips.rebuild` | | boards only, automatic. Chip resistors, MLCCs and chip inductors/beads (EIA 01005–2512, by name `R/C/L/FB` + size or a Resistors/Capacitors/Inductors collection, size checked against the EIA table) are rebuilt from the package: body between the caps, wrap-around tin caps with the datasheet band (0402: 0.25 mm), rounded edges, bottom plane kept. Fixes exports that bury the caps under a full-length body, put them on one-face-thick ends, or deliver one colour; exporter-split cap objects go to the excluded `BPR_REPLACED`. Read-only check: `bpr_chips.find()`; undo: `bpr_mesh.restore_mesh(names)`; `references/pcb.md` |
| `merged_parts` | `bpr_parts.find_merged` → `split_metal` | | boards only. **ASK** (`key: merged_parts`) with the candidates: connectors exported as one mesh/one colour (pins, SMD feet, hold-down tabs, shells fused into the housing) split by shape into `<name>_METAL` (contacts, `finish`) and `<name>_TABS` (stamped sheet: hold-down tabs, side brackets, tin). Before answering, **look at `bpr_parts.preview(obj, path, view=…)` red/grey previews from both sides** (pins usually exit on one side); use the user's context ("H2 é pin header", "contatos estanhados") for `hint`/`finish`; ask the user when a part is ambiguous. Answer `all` (+ `exclude=[…]`), `none`, a list of names, or `{name: {"hint": …, "finish": …}}`. The halves are re-audited for normals after the split; `references/pcb.md` |
| `inlays` | `bpr_inlay.find_inlays` → `fix_inlays` → `inlay_report` | | glyph bodies (logo, text) seated in a host pocket — multi-colour prints, `INLAY_*` parts: seats every glyph front 10 µm in front of the host face, grows it over the pocket's chords, rebuilds its walls, strips its bevel and keeps the host's bevel off the pocket rims; tagged glyphs are skipped by `separate_coplanar`/`bpr_zfight`. **Report `ok`** and look at a macro render later; `references/pcb.md` (*Inlays*) |
| `enclosure_names` | `bpr_import.name_parts` | | skips parts named by organize; keeps the user's names when organize was skipped. Show the part-name table and rename what the heuristics got wrong |
| `enclosure_coplanar` | `bpr_import.separate_coplanar` | | lifts coplanar enclosure faces by µm along the face normal |
| `smooth` | `bpr_mesh.smooth` | ✓ | modifier stack per object (all `BPR_*`); CAD-triangulated meshes are dissolved (0.5°) before any Bevel and every Bevel is extent-guarded; collects the objects the shading audit flags |
| `fix_shading` | `bpr_mesh.fix_shading(failing)` | | **measure, don't assume**: escalates only the failing objects (Weighted Normal → sharp borders → dissolve → Bevel; never Remesh); look at `bpr_mesh.shading_diagnostic(path)` (MatCap) of anything still failing |
| `layer_stack` | `bpr_pcb.fix_layer_stack` | | boards, each along its own normal (vertical boards included): copper < pads (copper + 3 µm) < mask < silk < components with µm gaps; idempotent; report `boards` (normal, moves per board); `references/pcb.md` |
| `solder` | `bpr_pcb.add_solder` | | boards: smooth mounds with a Subdivision modifier (look at one joint in a macro preview) |
| `zfight` | loop `bpr_zfight.resolve()` | loop | until `clean` or not `more` (max 40 calls): exact scan for visible overlaps that remain (silk corners, shared outline edges, pad vs pour, sub-bodies) + automatic stagger/shrink + targeted pass |
| `zfight_scan` | `bpr_zfight.scan()` | | **report the final scan**; survivors → `check_camera(at_mm)` + macro preview + manual fix; `references/pcb.md` |
| `ensure_smooth` | `bpr_mesh.ensure_smooth` | ✓ | every mesh body gets smooth shading with sharp edges by angle (40°), Subdivision cages fully smooth, CAD parts a `BPR_WeightedNormal`, then the audit + fix loop (report `smoothed` and `failing_after`); skips `STUDIO_*`/`CAM_*` and objects tagged `bpr_keep_flat`; `references/mesh.md` |

Batched steps (✓) process as many objects per call as fit in the budget and continue on the
next `run()`; the others are `heavy` on large files (`blocked` above 2000 objects in the open
session → `run_background("geometry", answers={"merged_parts": …})`). In the background the
merged-parts question stops the job with a `_partial` file unless you pass the answer up front:
run `bpr_parts.find_merged()` and the previews in the open session first when you can.

Options/answers: `merged_parts`, `exclude`.

Working file: `<name>_bpr_03_geometry.blend` (replaces and deletes the previous one).

**After any later geometry edit** (a hand `split_metal`, re-`add_solder`, imported parts) run
`bpr_mesh.ensure_smooth()` on the edited objects — separated pieces always come out flat.

Why the order: materials are no longer assigned in this phase (they come in `shading`), so
geometry can be redone without losing material choices — shading just runs again. Solder is
built from individual pads; the z-fight loop runs after every layer/coplanar change and before
the final Shade Smooth pass.

## Pitfalls this phase prevents

- **Bad tessellation** (CAD sliver triangles, split seams, degenerate faces) → streaks and pinched
  highlights under smooth shading. `repair` + `smooth` (Weighted Normal, Bevel modifier,
  Subdivision/Remesh where appropriate) — verify with the MatCap `shading_diagnostic`. For glossy
organic parts that will be subdivided, carry an image decal or be exported, prefer
`smooth(method="remesh_quad")` (clean quads with loops + UV unwrap; references/mesh.md).
- **Smooth shading on CAD triangulation** → dark gradients and streaks on flat faces (the
  corner normals of a big face lean toward the slivers and fillet strips around it), and a Bevel
  modifier whose arc miters solve sliver pairs can throw vertices ~1e15 m away (seen on Blender
  5.2 for Windows; off-screen, so previews look fine while every bbox breaks). `smooth()`
  dissolves first and guards the extent; `shading_audit`/`fix_shading` measure and repair per
  object; `bpr_util` bounding boxes ignore non-finite or > 1 km corners.
- **Flat-shaded bodies** (imports and every `separate`/split come in flat) → cylinders, pins, bends
  and fillets show bands of flat facets. `ensure_smooth()` shades every body smooth with sharp
  edges by angle (40°: 12-segment curves at 30° blend, 45° chamfers and 90° edges stay crisp).
  Polygonal silhouettes (a 12-gon hole outline) are geometry and stay visible.
- **Inverted / mixed normals** (whole bodies inside-out, random triangle winding — Altium OBJ
  flips about half of each body's faces —, mirrored parts) → Cycles still draws them, but
  Fresnel, coat, transmission, SSS, bevel and bump all invert: white plastic goes grey, glass and
  the translucent mask misbehave. `fix_normals` orients every body by ray parity on a welded
  copy (unwelded faces are the norm in EDA exports; signed volume alone leaves them inverted),
  falls back to the side tag for single-sided plates, clears stale custom normals; the batched
  run passes the whole product's centre so plates face away from the product, not the batch.
- **Coplanar faces** (EDA mask plane vs component bottoms/silk; logo letters, icons, LED
  diffusers flush with a housing face) → black stripes that change per sample.
  `fix_layer_stack` and `separate_coplanar` lift by µm along the face normal; overlaps *inside*
  a layer (silk segments crossing at outline corners, two outlines sharing an edge, pad vs pour)
  survive that and show as black dots/lines — `bpr_zfight` finds them exactly, fixes them and
  re-validates. Never declare the model clean without a clean `scan()`.
- **Inlays treated as coplanar conflicts** (logo/text bodies filling a host pocket) → black
  wedges, a dark ragged outline, glyphs at different heights. A host-sized bevel folds a 0.2 mm
  glyph (`smooth()` caps every bevel at 25 % of the part's thinnest wall), the two outlines are
  tessellated independently, the host bevel rounds the pocket rim, and depth translations
  separate the glyphs. `fix_inlays` handles all four; `bpr_zfight` leaves seated glyphs alone.
- **Merged component bodies** (pins, feet and tabs fused into a connector housing with one
  colour) → black or white "plastic" pins. `bpr_parts` finds them by shape (bars incl. bent
  L-leads, bent sheet, repeated blades, loose pin shells), previews the split, moves contacts
  into `<name>_METAL` (gold/tin) and tabs into `<name>_TABS` (tin), and re-checks normals.
- **Blocky solder** → pointed tents on every lead. `add_solder()` builds tangent mounds with
  elliptical contours and a Subdivision modifier; fillet height follows the pad width.

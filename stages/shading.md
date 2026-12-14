# Phase `shading` — materials from the library

`bpr_phases.run("shading", **options)` — the material part of old stages 4a/4b. Requires
`geometry`. Re-runnable (`restart=True`) whenever the user wants other colours or finishes;
it touches no geometry, so only look-dev and render become stale.

| Step | Call | Notes |
|---|---|---|
| `ask` | — | **ASK** (`key: process`) when there is an enclosure: injection-moulded, FDM or SLA; colours/finishes per part can come as `overrides={source name: …}` (see `bpr_materials.assign_from_source_names`). With boards, the same question also asks the **solder-mask finish** — pass both at once (`answers={"process": …, "mask_finish": …}`); boards alone, or `mask_finish` still missing → **ASK** (`key: mask_finish`: `glossy` mirrors the key and the sweep, `satin`, `matte` shows the mask colour from every angle; default `glossy`). Each question is skipped when its option was given |
| `library` | `bpr_library.ensure_installed()` | |
| `pcb_materials` | `bpr_pcb.assign_materials(board, finish, mask, mask_finish, silk)` | defaults ENIG / green / white, `mask_finish` from the question; every material slot of a joined part is shaded by its own family; then `orient_board_shaders()` makes thickness-direction shaders (FR4 edge lamination) follow each board's normal (`board_axis` in the report; `references/pcb.md`) |
| `enclosure_materials` | `bpr_materials.assign_from_source_names(enclosure, overrides, process, inlay)` | returns the table `library <key> (ΔE …)` or `built` per material — show it to the user |

Options/answers: `process` (`injection` | `fdm` | `sla`), `overrides`, `inlay` (`ink` default,
`source` keeps the CAD metal), `mask`, `mask_finish`, `finish`, `silk`. Offer `pcb_clean`
(stage phase) when the user wants a cleaner board look.

Report: the assignment tables; materials must come from the library where one is adequate.

## Material library (PCB Materials) — primary source for shading

The skill ships a Blender asset library (`assets/PCB Materials/`, 174 materials: masks,
finishes, silk, substrates, component bodies/metals, enclosure plastics, FDM/SLA, clear and
frosted, elastomers, metals, inks). It is the **first** source of every material, so all
renders share one look; a material is built from scratch only when no library material is
adequate.

- **Install / first run**: `bpr_library.ensure_installed()` copies it to
  `<Documents>/Blender/Asset Libraries/PCB Materials/` and registers it in Preferences > File
  Paths > Asset Libraries (Preferences saved). It also runs by itself the first time a material
  is requested in a session, and updates an older installed copy (backup in `Asset Library Backups/`, outside the library so the Asset Browser never lists a material twice). The
  prepare phase reports whether it was installed or updated.
- **PCB and components**: `bpr_pcb.*_material()` and `bpr_materials.component_material()` fetch
  the library material with the same key (`pcb_mask:green:glossy`, `cmp:metal_tin`, ...).
- **Enclosures and colour-dependent parts**: `assign_from_source_names` / `material_for_source`
  decide the kind (injection + VDI, FDM, SLA, translucent, clear, rubber, metal + finish) and
  take the closest library material of that kind whose colour is within ΔE 6 (CIE76; whites and
  blacks compared on hue first) and whose VDI is within ±6; otherwise they build one.
- FDM layers along an axis other than Z, unusual colours and custom finishes are built.
- Pick by hand: `bpr_library.get("enc:abs_white_vdi30")`, browse `bpr_library.list_keys("enc:")`.
- **No duplicates**: `get()` reuses an existing copy (tagged, same name, project original, or
  linked) instead of appending again; identical library materials are one material with alias
  keys. Local copies never update themselves: after a library update run
  `bpr_library.consolidate(refresh=True, keys=[changed keys])` on the scene — it also merges repeated copies and
  repeated links to the library file.
- Keys, catalogues, adequacy rules, rebuilding and re-bundling: `references/material-library.md`.
- Details of enclosure materials, VDI table, FDM, metals: `references/materials.md`.

## Pitfalls

- **Razor CAD edges** → render looks like CAD. Library shaders include a Bevel node (0.2–0.5 mm).
- Matte enclosures default to injection-moulded VDI 30 (house style); any VDI 3400 grade 0–45
  is available (`finish="vdi21"`).

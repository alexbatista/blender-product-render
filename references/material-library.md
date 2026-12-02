# Material library ("PCB Materials")

A Blender asset library of PCB, component and enclosure materials (158 assets), built and
indexed by `scripts/bpr_library.py`. It is the **primary source of materials** for shading:
library first, procedural builders only when nothing in the library is adequate.

## Where it lives

| Copy | Path | Role |
|---|---|---|
| Bundled | `<skill>/assets/PCB Materials/` (`PCB Materials.blend`, `blender_assets.cats.txt`, `bpr_library_index.json`) | the source shipped with the skill; never edited in place |
| Installed | `<Documents>/Blender/Asset Libraries/PCB Materials/` | what Blender uses; registered as asset library "PCB Materials" |

`<Documents>` follows the user's real Documents folder (OneDrive / localised names such as
`Documentos`). The folder sits next to Blender's default *User Library*
(`<Documents>/Blender/Assets`) rather than inside it — a nested library would show every asset
twice and lose its own catalogue file — and outside `%APPDATA%/Blender Foundation/Blender/<ver>`,
so it survives Blender upgrades.

## Install and first run

- `bpr_library.ensure_installed(force=False)` copies the bundled files, registers or re-points
  the "PCB Materials" asset library and saves Preferences. Idempotent: an equal or newer
  installed version is left alone; an older one is backed up first to
  `<Documents>/Blender/Asset Library Backups/PCB Materials/<timestamp>/` (outside the library:
  Blender scans a library folder recursively, so a backup inside it shows every material again in
  the Asset Browser; the 3 most recent are kept, an old `_backup/` inside the library is moved out).
- `bpr_library.find()` runs it once per session automatically, so the first material request on
  a new machine installs the library. `bpr_library.status()` reports bundled/installed versions.
- Terminal: `blender --background --python <skill>/scripts/install_library.py [-- --force]`.
- `BPR_MATERIAL_LIBRARY=<folder>` overrides everything (no auto-install);
  `bpr_materials.USE_LIBRARY = False` forces procedural materials for a session.

## How the pipeline uses it

- Exact keys: `bpr_pcb.mask_material / finish_material / silk_material / fr4_material /
  solder_material / copper_etched_material` and `bpr_materials.component_material(family)`
  return the library material with the same key (appended once per file, then reused).
- Adequacy matching (`bpr_library.match`) for everything chosen by colour:
  `material_for_source` (enclosures from CAD appearance names), `colored_plastic` and `led_lens`
  components, and the logo ink.
  1. Kind filter from the name/process: injection + VDI, FDM, SLA, translucent, clear, rubber,
     silicone, soft-touch, paint, anodised, metal + finish. Lit/emissive assets are never picked
     implicitly.
  2. Finish: the exact tag wins; a VDI request accepts a VDI within ±6 at 0.6 ΔE per step.
  3. Colour: CIE76 ΔE between the requested linear colour and the asset's base colour (in the
     index); lightness counts half between two near-whites or two near-blacks. Limits: 6 for
     housings, 5 for component bodies, 8–10 for elastomers, translucent and clear parts.
  4. Lowest score wins; nothing within the limits → the procedural builder makes a new material
     (`bpr_source = "built"`). FDM with layers along X/Y is always built (library FDM is along Z).
  `assign_from_source_names` reports `library <key> (ΔE …)` or `built` for every material.
- Tags used for matching are the asset tags plus the words of the key (`enc:abs_white_vdi30` →
  abs, white, vdi30).

## Keys

| Prefix | Meaning | Examples |
|---|---|---|
| `pcb_mask:<color>:<finish>` | LPI solder mask | `pcb_mask:green:glossy`, `pcb_mask:matte_black:matte` |
| `pcb_silk:<color>` | legend ink | `pcb_silk:white` |
| `pcb_finish:<FINISH>` | pad finish | `ENIG`, `HASL`, `OSP`, `IMMERSION_SILVER`, `ENEPIG`, `BARE_COPPER` |
| `pcb_fr4`, `pcb_copper_undermask`, `pcb_solder`, `pcb_polyimide`, `pcb_rogers`, `pcb_hard_gold` | board | |
| `cmp:<family>` | component bodies/metals | `epoxy_black`, `metal_tin`, `metal_nickel`, `gold`, `ceramic_tan`, `plastic_dark`, `plastic_natural`, `laser_mark`, `ferrite`, `tantalum_yellow`, `led_on_white` |
| `enc:<material>` | enclosure | `abs_white_vdi30`, `abs_black_glossy`, `pmma_frosted`, `opal_diffuser`, `alu_anod_black`, `screw_black_oxide` |
| `legacy:<name>` | original hand-made materials | `legacy:stackup`, `legacy:led_red` |

## No duplicates

Nothing exists twice, in the library or in a project:

- **Library:** materials with identical node graphs (`material_signature`) are merged by
  `dedupe_library()` (run by `build()`): the general name is kept (`DEDUPE_PREFER`) and the other
  key becomes an index alias (`"alias_of"`), so `get("cmp:light_pipe")` returns *Polycarbonate
  Clear*. Merged in 2026.11.29.2: Light Pipe Clear PC → Polycarbonate Clear, Screw Stainless A2 →
  Stainless Steel Satin (shells), Heat-set Insert Brass → Brass / Phosphor Bronze Raw, Wire Copper
  → Copper PCB. `match()` skips aliases.
- **Project file:** `get()` reuses what is already there before appending: a local copy with the
  key or the library name, the project original it was taken from (`PROJECT_MAP` name such as
  `CMP_metal_tin`), or a linked copy; `.001` images/node groups dragged in by an append are merged.
- **Cleaning a file:** `bpr_library.consolidate(refresh=False, dry_run=False)` remaps the IDs of
  Library datablocks that point to the same file onto one of them (never `bpy.data.libraries.remove()`:
  it deletes every ID read from that path, the kept library's too; the unused duplicate is not
  written on save), merges all materials that are the same library key (and untagged
  twins with the same graph), and `.001` dependencies. `refresh=True` replaces each by a fresh copy
  of the installed library (limit it with `keys=[...]` to the materials an update changed, so
  local tweaks of the others survive) — the way to bring a library update (e.g. the ceramic MLCC body, matte
  tin) into an existing scene, since local copies never change by themselves.

## Catalogue tree

PCB: Substrate, Solder Mask, Silkscreen, Copper & Surface Finish, Solder.
Components: IC Packages, Passives & Discretes, Connector Plastics, Connector & Shield Metals,
LEDs & Optics, Wire & Leads.
Enclosure: Injection Plastics (ABS, PC, ASA), Soft-touch & Elastomers, 3D Print,
Clear (Acrylic, PC, Glass), Frosted & Diffusers, Metals, Fasteners & Inserts, Graphics & Labels.

Catalog UUIDs are derived from the path (uuid5), so a rebuild keeps every assignment.

## Rebuilding / extending (library author)

The bundled copy is generated from a working library .blend (the maintainer keeps one at
`...\Renders\BLENDER\Assets\Texture\PCB Materials\PCB Materials.blend`; any path works).

1. Add an entry to `_spec()` (procedural) or `PROJECT_MAP` (take a tuned material from a
   project .blend), then build in a background Blender with the working library open:

   ```
   blender --background "PCB Materials.blend" --python-expr "import sys; sys.path.insert(0, r'<skill>/scripts'); import bpy, bpr_library as L; print(L.build(project_blend=r'<project.blend>')); bpy.ops.wm.save_mainfile()"
   ```

   `build()` re-files the original materials (`LEGACY_MAP`), replaces same-named entries in place
   (users are remapped), applies `ceramic_body()` to `CERAMIC_KEYS` (MLCC bodies: matte,
   short-range subsurface — see materials.md; a project material taken as-is gets it too), rewrites `blender_assets.cats.txt` and the index, and renders a 256 px
   preview for every non-legacy asset on a 30 mm sphere (real scale). Keep a copy first.
   To add only new `_spec()` entries without rebuilding the rest (project-tuned and hand-
   adjusted assets untouched), run `L.extend()` instead of `L.build(...)`: it builds the keys
   the open library lacks, renders their previews and rewrites the index (`keys=[…]` limits it).
   The VDI plaques (white/black ABS, VDI 12…45 in steps of 3) were added this way.
2. Re-bundle into the skill (compressed, preview-rig objects dropped, index with colour/tag
   metadata and a new version):

   ```
   blender --background "<working copy>/PCB Materials.blend" --python-expr "import sys; sys.path.insert(0, r'<skill>/scripts'); import bpr_library as L; print(L.bundle(version='YYYY.MM.DD'))"
   ```

   Run it on a copy of the working file (`bundle()` saves the open file as the bundled copy).
3. Commit `assets/PCB Materials/`. Every machine updates on its next run (the version is newer).

Catalog UUIDs are derived from the path (uuid5), so a rebuild keeps every assignment.

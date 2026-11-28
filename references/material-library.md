# Material library ("PCB Materials")

A Blender asset library of PCB, component and enclosure materials, built and indexed by
`scripts/bpr_library.py`. Location on Alex's workstation:
`C:\Users\alex_\OneDrive\Renders\BLENDER\Assets\Texture\PCB Materials\PCB Materials.blend`
(registered in Preferences > File Paths > Asset Libraries as "PCB Materials").

## How the pipeline uses it

- `bpr_library.find()` locates the library (explicit path, env `BPR_MATERIAL_LIBRARY`, or the
  asset library named "PCB Materials") through `bpr_library_index.json`, which maps a stable key
  to the asset name. No index or no library means everything is built procedurally, as before.
- `bpr_pcb.mask_material / finish_material / silk_material / fr4_material / solder_material /
  copper_etched_material` and `bpr_materials.component_material(family)` return the library
  material with the same key (appended once per file, then reused). `component_material` keeps
  building the colour-dependent families (`colored_plastic`, `led_lens`).
- Enclosures are chosen explicitly: `bpr_library.get("enc:abs_white_vdi30")`, or browse
  `bpr_library.list_keys("enc:")`. Assign the returned material like any other.
- `bpr_materials.USE_LIBRARY = False` forces procedural materials for a session.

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

## Catalogue tree

PCB: Substrate, Solder Mask, Silkscreen, Copper & Surface Finish, Solder.
Components: IC Packages, Passives & Discretes, Connector Plastics, Connector & Shield Metals,
LEDs & Optics, Wire & Leads.
Enclosure: Injection Plastics (ABS, PC, ASA), Soft-touch & Elastomers, 3D Print,
Clear (Acrylic, PC, Glass), Frosted & Diffusers, Metals, Fasteners & Inserts, Graphics & Labels.

Catalog UUIDs are derived from the path (uuid5), so a rebuild keeps every assignment.

## Rebuilding / extending

Add an entry to `_spec()` (procedural) or `PROJECT_MAP` (take a tuned material from a project
.blend), then run in a background Blender with the library open:

```
blender --background "PCB Materials.blend" --python-expr "import sys; sys.path.insert(0, r'<scripts>'); import bpy, bpr_library as L; print(L.build(project_blend=r'<project.blend>')); bpy.ops.wm.save_mainfile()"
```

`build()` re-files the original materials (`LEGACY_MAP`), replaces same-named entries in place
(users are remapped), rewrites `blender_assets.cats.txt` and the index, and renders a 256 px
preview for every non-legacy asset on a 30 mm sphere (real scale). Keep a copy of the .blend
before rebuilding.

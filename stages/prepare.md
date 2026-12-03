# Phase `prepare` — inspect, protect, clean, import, normalise

`bpr_phases.run("prepare", **options)` — old stages 0, 0b, 1 and 2. Not re-runnable on one
scene (normalise rescales and re-parents): redo it from the source file or
`bpr_state.restore("prepare")`.

| Step | Call | Notes |
|---|---|---|
| `inspect` | `bpr_inspect.run()` + `bpr_library.ensure_installed()` | source exporter guess, units, thin axis, layer heights, materials; the material library is installed or updated (tell the user if it was) |
| `unsaved` | — | **ASK** when the file had unsaved changes or was never saved: `save` (with `save_as=<path>` for a new file), `copy` (`copy_path=<path>`, default `<name>_work.blend`; the session continues in the copy) or `continue`. Skipped in background jobs |
| `clean_slate` | `bpr_cleanup.clean_slate(keep=…, keep_cameras=…)` | **always, on every file**: removes the file's own cameras, lights, light probes and emissive light cards, and resets world, colour management, render settings (opaque film, no caustics, preview samples) and any user compositor graph of every non-shot scene. The skill never reuses what the file brought: it creates every camera, rig, backdrop and world itself. Tell the user in one line what was removed (`cameras`, `lights` in the report). Keep a camera only when the user explicitly asks to render from it (`keep_cameras=True` / `keep=[…]`), then use `new_shot(source="camera")` in the stage phase and pass on its `lens_warning` |
| `import` | `bpr_import.import_file(path, split="loose")` | only with `import_path=…`; OBJ/FBX/GLB/STL/STEP/pcb3d; splits merged CAD bodies |
| `normalize` | `bpr_normalize.run(kind=…, front=…)` | metres, Z-up, grounded, origins centred, `PRODUCT_ROOT`; stores `kind` (`pcb`/`product`) in the ledger for the later phases. Heavy on large raw imports |

Options: `import_path`, `split`, `kind` (`auto` | `pcb` | `product`), `front` (`-Y` default),
`keep`, `keep_cameras`.

Checkpoint: `<name>_bpr_01_prepare.blend`.

## Pitfalls this phase prevents

- **Wrong scale** → DOF, SSS, texture grain and light falloff all wrong. Normalise to metres.
- **Cameras, lights and settings left in the file** → the shots inherit them: a 50 mm camera
  close to the product (wide perspective, milky veil on the glossy mask, no vivid colour), kW
  lights at another scale, a transparent film (no backdrop or contact shadow in the PNG),
  caustics, 25 000 samples, a grey ambient world. `clean_slate()` removes them on every job;
  `bpr_studio.build()` also deletes any light it did not make.
- **Mirrored parts** → `bpr_normalize` re-winds objects baked with a mirroring transform.

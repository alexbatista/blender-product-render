---
name: blender-product-render
description: Studio-quality product renders and product animations in Blender (Cycles) for electronics — PCB shading (solder mask, copper/ENIG, silkscreen, solder fillets, FR4), enclosure shading (injection-moulded VDI textures, FDM prints, anodised/brushed metal, translucent light pipes), studio lighting rigs, product cameras and animation (turntable, orbit, push-in, exploded view, float, light sweep). Use whenever the user wants to render, light, shade, stage, photograph or animate a product, PCB, board, case, enclosure or device in Blender — including fixing an imported OBJ/STEP/KiCad/Altium/Fusion model (wrong scale, messy object names, black z-fighting lines, missing solder), even if they only say "make this look real", "studio shot", "product shot" or "hero image", or hand over a reference picture to match. Runs in resumable phases (prepare, organize, geometry, shading, stage, lookdev, animate, render) that can be called one at a time, e.g. "/blender-product-render shading" or "status".
---

# Blender product render

Turn a CAD/EDA export into a studio product image or film that looks photographed, using
tested bpy modules in `scripts/` driven through the Blender MCP (or any Python access to Blender).
The default look comes from the reference library bundled with the skill
(`references/visual-language.md`: 200+ studio photographs distilled into presets, shots and
numeric targets): bright seamless studio, monochrome/tone-on-tone backdrops, large soft sources,
long lenses, macro detail crops, floating and exploded compositions.

**The user never has to supply reference images.** The presets (`bpr_studio`), the shot list
(`bpr_camera`) and the look targets checked by `bpr_render.calibrate_look()` already encode that
library, so a clean model with no pictures must reach the same quality as a job with pictures.
Images the user adds are extra information for that job (*Reference-image mode* in
`stages/stage.md`), never a prerequisite — do not ask for them.

## Talking to the user

- **Language.** Ask, suggest and report in the language the user writes in (Portuguese user →
  Portuguese questions and summaries). Code, object names, scene names and file names stay in
  English as the scripts create them.
- **Neutral questions.** This skill is public. Questions and suggestions are about the user's
  own product and the outcome they want — never mention the project the skill was calibrated
  on, the reference library's images, IDs, boards or curator, or example names from these
  files as if they were the user's. Good: "Fundo claro ou escuro?", "A case é injetada ou
  impressa em 3D?". Bad: anything that names a test project or "the references I was trained on".
- **Few, concrete questions.** Ask only what a phase returns as `ask` (or what a phase file
  marks **ASK**), with its options (multiple-choice when the interface supports it) and the
  recommended default.
- **Keep the user informed.** Long phases report progress: after every `run()` call that
  returns `running`, and every background `job_status()`, tell the user the phase, the step,
  `done/total` and the ETA in one line. Never leave them without feedback for more than a
  couple of minutes.

## Execution model — read first

**Where the scripts run.** All modules are plain bpy and import each other, so put the
`scripts/` folder on `sys.path` inside Blender and call functions:

```python
import sys, importlib; sys.path.insert(0, r"<scripts dir on the Blender machine>")
import bpr_phases as PH; importlib.reload(PH); result = PH.status()
```

- The canonical, always-current copy is the GitHub repo
  https://github.com/alexbatista/blender-product-render. If the scripts bundled with this skill
  lack a module this file mentions (e.g. `bpr_state`, `bpr_phases`, `bpr_cleanup`, `bpr_mesh`,
  `bpr_normals`, `bpr_reference`, `bpr_zfight`, `bpr_parts`, `bpr_scene`), use a local clone of
  the repo (ask the user where it is, or clone it) and put its `scripts` folder on `sys.path`.
- Skill folder on the same machine as Blender (Claude Code locally): use the skill's own path.
- Skill in a cloud session, Blender on the user's computer (Cowork): zip `scripts/` **and
  `assets/`**, send it with SendUserFile, write it to a folder on the device with
  device_commit_files, extract it there with `zipfile` from execute_blender_code, then use that
  folder (the material library installs from its `assets/`). Do this once per session and again
  after you edit a script. Never extract over a folder someone else may be editing: compare
  first, write only the files you changed.
- No Blender reachable (or for evals): `pip install bpy==<user's version>` in a venv and run the
  same modules headless (CPU only, keep previews small).
- After editing a module, `importlib.reload` it (and `bpr_phases`, which imports the others
  lazily inside each step).

**Protect the user's session.** Inspect first (read-only). The `prepare` phase asks before the
first destructive step when the work is unsaved (save, or work on a copy). For long jobs use
the background pattern: `bpr_phases.run_background(phase)` and `bpr_render.background()` save
a copy and run it with `bpy.app.binary_path --background` in a separate process, so the MCP
call returns at once and the UI never freezes.

**Previews are not finals.** `bpr_camera.create()` keeps the current resolution %, so set a low
percentage for look-dev and raise it only for finals. Micro textures (VDI grain, FDM layers)
only resolve at full resolution in macro shots — judge them there, not in small previews.

**MCP limits.** One call ≈ 45 s max. Return small JSON (`result = {...}`); every bpr function
already returns a compact report, and `bpr_phases.run()` stops itself after `budget_s` (30 s).
Read images by rendering to a file in a connected folder, staging it, and viewing it — do look
at your previews, numbers don't show glare or z-fighting.

## Phases

The pipeline is eight phases. Each one is resumable and recorded in a ledger stored inside the
.blend (`bpr_state`, text datablock `BPR_STATE`), so a phase can be called on its own, a long
phase can be continued call after call, and a new session knows where the last one stopped.

| Phase | What it does (old stage numbers) | Asks | Details |
|---|---|---|---|
| `prepare` | inspect + library (0), unsaved-work guard, clean slate (0b), import (1), normalise (2) | unsaved work | `stages/prepare.md` |
| `organize` | name and structure a raw import (2a); skipped on organised files | run/skip, product name, join_layers when heavy | `stages/organize.md` |
| `geometry` | classify, mesh analyse/repair (2b, 2c), normals (2d), chip passives rebuilt from the EIA package, merged parts (4a′), inlays (4b′), enclosure names + coplanar split, smoothing (2e), layer stack, solder, z-fight (4c), Shade Smooth pass (4d) | which merged parts to split | `stages/geometry.md` |
| `shading` | material library, PCB materials, enclosure materials (4a/4b) | moulded / printed, colours | `stages/shading.md` |
| `stage` | front (3), camera (5), background theme + studio (6), extra shots (6b) | front if unclear, light/dark | `stages/stage.md` |
| `lookdev` | calibrate_look + exposure/veil check per scene (7), compositor (7b) | — | `stages/lookdev.md` |
| `animate` | by hand with `bpr_anim` (8) | what motion | `stages/animate.md` |
| `render` | render queue (9) | **always**: render now? | `stages/render.md` |

Requirements (`bpr_state.REQUIRES`): organize ← prepare; geometry ← organize (done or
skipped); shading and stage ← geometry; lookdev ← shading + stage; animate ← stage;
render ← lookdev. When a phase runs again, every phase after it that was done becomes `stale`
(re-running geometry after shading means the materials sit on changed objects).

### How to run a phase

Read the phase's `stages/<phase>.md` before running it for the first time in a session.

```python
import bpr_phases as PH
PH.status()                     # ledger: status per phase, next phase, drift, background jobs
PH.plan("geometry")             # steps, object count, "interactive" or "background"
r = PH.run("geometry")          # until done, a question, a heavy step, or ~30 s
```

`run()` returns `status`:
- `running` — the time budget ran out; call `run(phase)` again (report `progress` to the user).
- `waiting` — `r["ask"]` holds a question (`key`, `question`, `options`, `default`, notes).
  Ask the user in their language (or decide yourself when the note says you may), then
  `run(phase, answers={key: value, ...})`. Answers persist in the ledger.
- `blocked` — a step that cannot be split would run on more than 2000 objects in the open
  session (it would freeze Blender and the MCP connection for minutes or hours). Use
  `run_background(phase, answers={...})`; pass `allow_heavy=True` to `run()` only when the
  user accepts a frozen UI.
- `done` / `skipped` — report the summary (and the working file), then `r["next"]`.
- `failed` — `error` + `traceback`; fix the cause, `run(phase)` retries from the failed step.
- `stopped` — a step ended the phase on purpose (e.g. the user said not to render).

Phase options go in on the first call as keyword arguments (`kind="pcb"`, `import_path=…`,
`theme="light"`, `shots=[…]`, …); each phase file lists them.

### Background phases

```python
r = PH.run_background("organize", answers={"organize": "run", "product_name": "SensorHub"})
PH.job_status(r["job"])         # running, last progress {msg, done, total}, step_eta_s, errors
PH.open_result(r["job"])        # asks for confirmed=True: it replaces the open file
```

The job runs the phase on a saved copy in `_bpr_jobs/` and writes the phase's working file
(`<name>_bpr_NN_<phase>.blend`), or `<name>_bpr_NN_<phase>_partial.blend` when it stopped at a
question or an error. A background process cannot ask, so pass every answer you already have.
While it runs, poll `job_status` about once a minute and tell the user the step and ETA; tell
them not to edit the open file meanwhile (the result is a new file, not merged back). When it
finishes, ask before `open_result(job, confirmed=True)`.

Use the background for `prepare`, `organize` and `geometry` on raw imports above ~2000
objects (`plan()` says `mode: background`), and whenever the user wants to keep working in
Blender during a long phase.

### Invoking the skill with an argument

- no argument, or `continue` → `PH.status()`, tell the user where things stand in two or
  three lines, then run `status["next"]`. Stop after each phase with its summary unless the
  user said to run through ("faz tudo", "run everything").
- `status` → `PH.status()` only; report it as a short table.
- a phase name (`shading`, `stage`, …) → that phase. If a requirement is missing, say which
  and offer to run it first; `force=True` only when the user confirms the scene is already in
  that state by other means.
- `redo <phase>` → `run(phase, restart=True)`; for `prepare`/`organize` (not re-runnable on one
  scene) ask, then `bpr_state.restore(phase, confirmed=True)` reopens the user's original file
  and the pipeline restarts at `prepare`. Say so when asking: the current working file, with
  every later phase, is deleted when the new `prepare` finishes.
- A request in words maps the same way ("só o shading", "refaz as normais" → geometry).

**Drift.** `status()["drift"]` is set when the product meshes no longer match the fingerprint
stored by the last geometry phase (someone edited the model by hand). Ask the user what
changed before trusting the later phases; re-run `geometry` when geometry changed.

**Files: the original plus one working file.** The user's original .blend is never written.
When prepare, organize and geometry finish, the session continues in
`<name>_bpr_NN_<phase>.blend` and everything that file supersedes is deleted
(`bpr_state.checkpoint` → `promote`): the previous working file, its `.blend1`, background-job
input copies in `_bpr_jobs/`, `_partial` results, and leftovers of this product that the
ledger no longer records. Render copies (`_bpr_job_*`/`_bpr_queue_*.blend`) are deleted when
their job ends (`bpr_render.job_status`). At any time the folder holds the original, one
working file and the material library; logs and JSON are kept. Guards: only `.blend`/`.blend1`
files inside the product folder (the original's folder), never the original nor the copy that
holds the user's unsaved work (`files.keep`), never a file a running job reads, and nothing is
deleted until the new file exists, is not empty and is the one open in the session. A
background result deletes nothing until `open_result()` opens it. `bpr_state.files()` shows
the original and the current working file; mention the working file in the phase summary and
what was deleted (`cleanup.deleted`, `freed_mb`) in one line.

Why: a dense board import is hundreds of MB per copy; a chain of checkpoints, job inputs and
queue copies filled gigabytes, and a session left on an older file's name overwrote a
checkpoint with a plain save. The consequence is that an earlier phase is no longer on disk:
redoing prepare/organize starts from the original (above).

When deleting by hand from a shell that refuses deletions by default (e.g. a sandboxed
device shell that answers `Operation not permitted`), ask the user once per session for
delete permission on the product folder, saying it is for superseded working files, then
delete. Inside Blender (`execute_blender_code`) the policy above runs with Blender's own file
access and needs no extra permission.

**Files the user organised or prepared by hand.** A file that already has the product
normalised and named (no ledger yet) can start later: `bpr_state.skip("organize", "own tree")`,
and `PH.run("geometry", force=True)` when prepare was done by other means — ask first.

**Single functions still work.** Every step is a plain function (`bpr_mesh.repair`,
`bpr_studio.scale_lights`, …) and can be called directly for a targeted fix; the ledger only
tracks phases. After a hand edit that changes geometry, run `bpr_mesh.ensure_smooth()` on the
edited objects and expect a drift warning.

## House style (review feedback)

High-key must not look washed out: keep a clear light/shadow side and a backdrop that falls off
toward the corners — reduce fill before raising exposure. Colours must stay vivid: a bright
sweep on target (`calibrate_look`) and a long lens, never a grey ambient world. Plastic texture
should read. Logo letters/icons (`INLAY_*`) get dark ink by default (`inlay="source"` keeps the
CAD metal). Matte enclosures default to injection-moulded VDI 30; use FDM when asked. Any VDI 3400
grade 0–45 is available (`finish="vdi21"`); the library has white and black ABS on every
standard plaque (12, 15 … 45) — offer the grade when the user names a texture.

The backdrop is never a flat colour. Light sweeps fall off diagonally (a backdrop-only
`BG_side` wash from the side opposite the key: one side ~#F0, the far corner ~#D0). Dark
sweeps are charcoal, never black (#1F–#26), with a `BG_pool` of light on the floor around the
product (up to #40–#55). Metals must reflect a source: `build()` adds metal-only reflection
cards (`add_metal_cards`) so pads, shields and shells read as metal instead of grey or black
paint. Detail crops (`crop_edge`, `crop_tilt`, `macro`) let the product leave the frame.
`references/lighting.md` (*Backdrop shapers*, *Metal reflection cards*).

Light must describe form, not only expose it (*Light for Visual Artists*, distilled in
`references/light-principles.md`): a visible terminator on curved parts, the darkest value at
the contact line, shadows with colour instead of grey, one highlight per light sitting on
bevels and curves, dark glossy parts read by reflection and white parts by shading, the
highest contrast at the focal point. Before the first studio build of a session, read that
file. The look-dev phase measures part of it on every shot (`bpr_render.form_check`:
modelling, plane steps, contact shadow, greyscale preview); when a preview passes False Color
but still looks CG, follow its hints and run the rest of the *Render critique* by eye.

## General pitfalls

- **`matrix_world` is stale after Python edits** → wrong bboxes. Call `bpr_util.refresh()`.
- Blender 5.x API changes (slotted actions, `use_nodes`, AgX look names, compositor node groups):
  see `references/blender5-notes.md`.
- Phase-specific pitfalls are in each `stages/<phase>.md`.

Keep the user's scene organised: everything the skill creates is prefixed (`STUDIO_`, `CAM_`,
`PCB_`, `CMP_`, `SRC_`) and grouped in collections.

## Tests

`tests/run_tests.py` — synthetic regression tests (bevel guard, shading audit/fix, False Color
bands vs pixels, product mask/region, new_shot copy, rim variants and instance light linking,
inlay seating and the bevel thickness guard, library duplicates, organising a raw import,
background theme swap and per-scene backdrops, VDI grades, DOF policy, compositor graphs,
form check (terminator/modelling, plane steps, contact shadow),
phase ledger, staleness, drift, batched resume, questions, heavy guard, background phase).
Run `blender -b --factory-startup --python tests/run_tests.py [-- name_filter]` after changing
a module. From a live Blender session, start it with `subprocess.Popen` on
`bpy.app.binary_path` so the open scene is never reset.

## Reference files

- `stages/*.md` — one file per phase: steps, options, questions, pitfalls, manual fallbacks.
- `scripts/bpr_state.py` — the ledger: phases, requirements, staleness, drift, the original
  and working files (incremental-file policy: `checkpoint`, `promote`, `discard`, `restore`).
- `scripts/bpr_phases.py` — the phase runner: steps, batching, questions, background jobs.
- `scripts/bpr_cleanup.py` — remove the file's own cameras/lights/light cards, reset world,
  colour management, render settings and compositor.
- `scripts/bpr_reference.py` — reference-image analysis, recipe and compare sheet.
- `scripts/bpr_zfight.py` — coplanar-overlap scan, automatic repair loop, conflict camera.
- `scripts/bpr_parts.py` — split merged component bodies into plastic and metal parts.
- `scripts/bpr_inlay.py` — inlay detection, seating and verification (also `bpr_parts.find_inlays/fix_inlays`).
- `scripts/bpr_scene.py` — shot scenes: one scene per view with the standard setup.
- `scripts/bpr_compositor.py` — per-scene compositor finish (LED glow, vignette, lens).
- `scripts/bpr_organize.py` + `references/organize.md` — name and structure a raw import
  (boards, layers, components by category, enclosure zones), accuracy and limits.
- `references/visual-language.md` — the bundled 200-image reference library distilled: categories,
  lighting/camera/CMF patterns, which preset reproduces which images (IDs).
- `references/mesh.md` — mesh-quality checks, repair, modifier toolbox (Bevel, Weighted Normal,
  Subdivision, Remesh, Corrective Smooth) with pros/cons and tuning.
- `references/pcb.md` — board layer model, exporter quirks (Altium OBJ, KiCad/pcb2blender), mask
  physics, finishes, solder, z-fight rules, troubleshooting.
- `references/materials.md` — enclosure/component material library, VDI table, FDM, metals,
  CAD-appearance mapping, CMF tips.
- `references/light-principles.md` — *Light for Visual Artists* (R. Yot) distilled for products:
  light sources, direction, hard/soft and falloff, shadows, diffuse/specular/transmissive
  surfaces, colour and value, staging, mood table, render critique checklist.
- `references/lighting.md` — product lighting principles, preset anatomy, tuning recipes.
- `references/camera.md` — lenses, shot list, DOF, composition, aspect ratios.
- `references/animation.md` — shot grammar, timing/easing, recipes for every bpr_anim function,
  video references.
- `references/render.md` — Cycles settings, AgX looks, denoise, compositor finish, output formats, background jobs.
- `references/blender5-notes.md` — API gotchas verified on 5.2 LTS.
- `references/material-library.md` — the bundled PCB Materials library: install, keys,
  catalogues, adequacy rules, rebuild and re-bundle

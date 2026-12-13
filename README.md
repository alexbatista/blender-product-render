# blender-product-render

A Claude skill for **studio-quality product renders and product animations in Blender (Cycles)**,
built for electronics: PCBs and the enclosures around them.

It turns a raw CAD/EDA export (Altium/KiCad/Fusion OBJ, STEP, GLB, `.pcb3d`) into an image or film
that looks photographed:

- **Import & cleanup** — real-world scale (metres), Z-up, grounded, parts split and named,
  mesh-quality analysis and repair (sliver triangles, split seams, degenerate/loose geometry),
  face normals repaired (inside-out bodies, mixed winding, mirrored parts), surface smoothing
  with modifiers (Weighted Normal, Bevel, Subdivision, Remesh) checked by a MatCap diagnostic,
  coplanar faces separated and then validated by an exact overlap scan that fixes whatever is
  left (no black z-fighting dots or lines), merged connector bodies split into plastic and
  metal by shape (pins, SMD feet, tabs, shells), Altium objects classified and joined
  into tidy collections.
- **PCB shading** — semi-translucent LPI solder mask (traces show through), ENIG/HASL/OSP/silver
  finishes, silkscreen, FR4 edge with glass weave, generated solder fillets, component families
  from EDA colours.
- **Enclosure shading** — injection-moulded plastics with VDI 3400 textures, FDM layer lines, SLA,
  soft-touch, silicone, anodised/brushed/bead-blasted metals, frosted light pipes with LED glow,
  dark-ink logo inlays; CAD appearance names (Fusion etc.) mapped automatically.
- **Studio** — seamless sweep + 9 lighting presets distilled from ~200 reference images
  (soft high-key, tone-on-tone, macro detail, levitate, dark rim, window gobo, flat lay, PCB hero,
  PCB clean), camera-relative placement, light linking, glare guard, spread-gain compensation.
- **Cameras** — 10 shot presets (hero 3/4, low hero, front, profile, top-down, high 3/4, dutch,
  macro, back 3/4), auto-framing, physical depth of field, social aspect ratios; perspective
  projection by default (like a real camera) or orthographic on request for technical views.
- **Animation** — seamless turntable, orbit arc, push-in, rack focus, exploded view (ordered,
  staggered, eased), float/bob loop, light sweep, reveal from dark, LED pulse.
- **Reference-image mode** — analyse a picture you like (backdrop, fill, offset, contrast, key
  side, floating), get a recipe, apply it, and compare your render side by side.
- **Look-dev without references** — exposure and backdrop calibrated per shot to targets
  measured on approved renders, False Color checks, per-shot compositor (LED glow, vignette).
- **Rendering** — preview/final/hero/animation modes, AgX looks, GPU auto-detect, a render
  queue in a background process that never freezes your Blender session.
- **Resumable phases** — the pipeline runs in eight phases you can call one at a time, with
  progress reports, background runs for heavy steps, one working file (your original is never
  modified) and state saved in the .blend.

Validated on **Blender 5.2 LTS** (works on 4.2+), Windows, with Cycles/OptiX.

## Repository layout

```
blender-product-render/
├── SKILL.md          # what Claude reads: execution model, phases, rules (router)
├── stages/           # one file per phase: steps, questions, options, pitfalls, checklists
├── scripts/          # bpy modules (bpr_*.py) Claude runs inside Blender
│                     #   bpr_state (ledger in the .blend) + bpr_phases (resumable phase runner)
├── references/       # deeper docs Claude loads on demand (mesh prep, PCB, materials, lighting, camera,
│                     #   animation, render, Blender 5 notes, visual language, reference index,
│                     #   light principles distilled from "Light for Visual Artists")
├── assets/
│   └── PCB Materials/  # bundled Blender asset library (174 materials) — installed into Blender
└── evals/            # test prompts + graders (input files not included)
```

## Installation

The skill needs three things: Claude has to **see the skill** (SKILL.md + references),
**Blender has to reach the `scripts/` folder** (it imports the modules from disk), and the
**material library** in `assets/PCB Materials/` has to be installed into Blender. The last
step is automatic (see *Material library* below), or run it yourself right after installing.

### Requirements

- Blender 4.2+ (5.2 LTS recommended) with Cycles.
- A way for Claude to drive Blender — e.g. the Blender MCP server (`execute_blender_code`),
  or Claude Code running Python against Blender.
- In the Claude apps: *Code execution and file creation* enabled (Settings → Capabilities).

### Option A — Claude Code (recommended)

Clone straight into your personal skills folder so the skill and its scripts live on the same
machine as Blender:

```bash
# macOS / Linux
git clone https://github.com/alexbatista/blender-product-render.git ~/.claude/skills/blender-product-render

# Windows (PowerShell)
git clone https://github.com/alexbatista/blender-product-render.git "$env:USERPROFILE\.claude\skills\blender-product-render"
```

For a single project instead, clone into `<project>/.claude/skills/blender-product-render`.
Restart Claude Code; the skill triggers automatically on requests like *"render this PCB in a
studio"*, *"make a turntable of the case"* or *"match this reference image"*. Update with
`git pull` inside that folder.

### Option B — Claude app (claude.ai / desktop / Cowork)

1. Download this repository as a ZIP (**Code → Download ZIP**) or zip the folder yourself.
   The ZIP must contain the folder **`blender-product-render/`** at its root (the folder name
   must match the skill name) — rename `blender-product-render-main` if GitHub added a suffix.
2. In Claude go to **Customize → Skills**, click **+** and upload the ZIP.
3. Make sure Blender can import the scripts and the library: keep a copy of this repository
   (including `assets/`) on the computer that runs Blender and tell Claude where it is the
   first time (or edit the path in the
   *"Where the scripts run"* section of `SKILL.md`). When Claude works from the cloud, it can
   also send the `scripts/` folder to your computer itself, as described in `SKILL.md`.

See Anthropic's guides: [Use skills in Claude](https://support.claude.com/en/articles/12512180-use-skills-in-claude)
and [How to create custom skills](https://support.claude.com/en/articles/12512198).

### Material library (installed into Blender)

The skill ships the **PCB Materials** asset library (PCB, component and enclosure materials;
the primary source of materials for shading). It is installed to Blender's standard user
folder — `<Documents>/Blender/Asset Libraries/PCB Materials/`, next to Blender's default
*User Library* (`<Documents>/Blender/Assets`) and independent of the Blender version — and
registered in **Preferences → File Paths → Asset Libraries** as *PCB Materials*.

- **Automatically**: the first time the skill asks Blender for a material it checks the library
  and installs or updates it (older copies are kept in `<Documents>/Blender/Asset Library Backups/`,
  outside the library so the Asset Browser never lists a material twice).
- **By hand, right after installing the skill** (recommended for Option A):

  ```bash
  blender --background --python ~/.claude/skills/blender-product-render/scripts/install_library.py
  # Windows: blender.exe --background --python "%USERPROFILE%\.claude\skills\blender-product-render\scripts\install_library.py"
  ```

  or inside Blender's Python console: `exec(open(r"<skill>/scripts/install_library.py").read())`.
- Check it with `bpr_library.status()`; it also appears in Blender's Asset Browser with its
  catalogue tree (PCB / Components / Enclosure).

### Option C — Claude API / Agent SDK

Upload the zipped folder through the Skills API (requires the code execution tool) and make the
`scripts/` folder available to the Blender process your agent controls.

## How to use it

You talk to Claude; Claude drives Blender. The work is split into **eight phases**, and you
can run them all in a row or one at a time:

| Phase | What happens | What Claude may ask you |
|---|---|---|
| `prepare` | inspects the file, installs/updates the material library, removes the file's own cameras/lights and resets render settings, imports the model if you gave a file, converts to metres / Z-up / grounded | whether to save or work on a copy, if the file has unsaved changes |
| `organize` | names and structures a raw import: boards, copper layers, vias, silk, components by category, enclosure parts (Housing, Cover_Front, LightPipe, Screw_…) | run or skip (skip = keep your own tree), product name, and for heavy files whether to join layers |
| `geometry` | mesh repair, normals, splitting metal from plastic on merged connectors, logo inlays, smoothing, layer stack, solder fillets, z-fighting removal, final Shade Smooth pass | which merged connectors to split |
| `shading` | materials from the bundled library (mask, finish, silk, component bodies, enclosure plastics/metals) | injection-moulded, FDM or SLA; colours/finishes if you care |
| `stage` | product front, camera, background theme, studio lights and backdrop, extra shots | the front (only when unclear), light or dark background |
| `lookdev` | exposure and backdrop calibrated per shot, False Color / veil checks, compositor finish (LED glow, vignette) | — (Claude shows you the previews) |
| `animate` | turntable, orbit, exploded view, float… built by hand with `bpr_anim` | what the film should show |
| `render` | final renders as a queue, one shot at a time | **always** asks before rendering |

### Starting

Open your model in Blender (with the MCP add-on running) and ask, in your own words:

> "Faz um hero de estúdio dessa placa." · "Render this enclosure, white injection-moulded plastic, light background."

Claude starts at `prepare` and stops after each phase with a short summary and what comes
next. Say *"run everything"* / *"faz tudo"* to let it go through without stopping (it still
stops for the questions in the table above).

### Calling one phase

```
/blender-product-render status       where the file stands: done / pending / stale phases, next phase
/blender-product-render              continue from the next phase
/blender-product-render shading      just that phase (Claude says if an earlier one is missing)
/blender-product-render redo geometry
```

Plain words work too: *"só o shading de novo, agora com PLA preto"*, *"refaz as normais"*,
*"adiciona uma vista isométrica"* (a new shot is a new scene; it never moves an existing camera).

### Long jobs and feedback

Every step reports progress: Claude tells you the phase, the step, how many objects are done
and an ETA, at least every couple of minutes.

- Steps that loop over objects (mesh repair, normals, smoothing) run in batches; each call to
  Blender returns within ~30 s and the next one continues where it stopped.
- Steps that cannot be split (organize, solder, inlays, merged-part search, normalise) are not
  run inside your open Blender on files with more than 2000 objects — that is what used to
  freeze Blender for hours. Claude runs them in a **separate background Blender** on a copy of
  your file instead; your session stays usable. **Don't edit the model while it runs** — the
  result is a new file, not merged back. When it finishes, Claude asks before opening it.

### Progress is saved in the .blend

The state of every phase lives inside the file (a text datablock named `BPR_STATE`), so you
can close Blender, come back tomorrow, or start a new chat and say *"continua de onde parou"*.

- **Your file is never modified** — after `prepare`, `organize` and `geometry` the work
  continues in one working file next to yours (`<name>_bpr_01_prepare.blend`, then
  `…_02_organize`, `…_03_geometry`); each new one replaces and deletes the previous, together
  with `.blend1` backups, background-job copies and render-queue copies. The folder holds your
  original, one working file and the material library. `prepare` and `organize` cannot run
  twice on the same scene; redoing them starts again from your original (Claude asks first).
- **Stale phases** — running a phase again marks the later ones as *stale* (e.g. redoing
  `geometry` after `shading`), so they are re-checked instead of trusted.
- **Hand edits** — if you change the mesh yourself, `status` warns that the model no longer
  matches what the phases recorded; tell Claude what you changed.

### Files it creates next to your .blend

| Path | What |
|---|---|
| `<name>_bpr_NN_<phase>.blend` | the single working file (or `…_partial.blend` when a background phase stopped at a question or an error); superseded ones are deleted |
| `_bpr_jobs/` | configs and logs of background phases; their `.blend` input copies are deleted once the result is opened |
| `_bpr_preview/` | look-dev previews: orientation sheet, False Color and view images |
| `renders/` | final renders (default output folder) |

### Under the hood

The phases are `scripts/bpr_phases.py` (runner) and `scripts/bpr_state.py` (ledger); each
phase's steps, options and questions are documented in `stages/<phase>.md`.

```python
import sys; sys.path.insert(0, r"<path>/blender-product-render/scripts")
import bpr_phases as PH
PH.status()                                   # where the file stands, next phase, drift
PH.plan("geometry")                           # steps, object count, interactive or background
r = PH.run("geometry")                        # call again while r["status"] == "running"
r = PH.run("shading", answers={"process": "fdm"})        # reply to a question (r["ask"])
job = PH.run_background("organize", answers={"organize": "run"})
PH.job_status(job)                            # step, done/total, ETA, errors
PH.open_result(job, confirmed=True)           # open the working file it wrote (deletes what it supersedes)
```

Every step is still a plain function you can call on its own for a targeted fix:

```python
import bpr_mesh, bpr_normals, bpr_pcb, bpr_studio, bpr_render
bpr_mesh.repair("Housing"); bpr_normals.fix_normals("Housing")
bpr_pcb.add_solder(); bpr_mesh.ensure_smooth()   # run ensure_smooth after any geometry edit
bpr_studio.scale_lights(0.8, "key")
bpr_render.exposure_check(r"C:/tmp/fc.png")
```

## Notes

- Any install path works as long as Blender can import `scripts/` (and find `assets/`).
- Tests: `blender -b --factory-startup --python tests/run_tests.py` (synthetic scenes only).
- Eval cases under `evals/` reference input files that are not part of the repository.
- Only install skills from sources you trust: skills can run code on your machine.

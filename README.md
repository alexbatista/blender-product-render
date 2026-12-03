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
- **Rendering** — preview/final/hero/animation modes, AgX looks, GPU auto-detect, background
  render jobs that never freeze your Blender session.

Validated on **Blender 5.2 LTS** (works on 4.2+), Windows, with Cycles/OptiX.

## Repository layout

```
blender-product-render/
├── SKILL.md          # what Claude reads: execution model, phases, rules (router)
├── stages/           # one file per phase: steps, questions, options, pitfalls, checklists
├── scripts/          # bpy modules (bpr_*.py) Claude runs inside Blender
│                     #   bpr_state (ledger in the .blend) + bpr_phases (resumable phase runner)
├── references/       # deeper docs Claude loads on demand (mesh prep, PCB, materials, lighting, camera,
│                     #   animation, render, Blender 5 notes, visual language, reference index)
├── assets/
│   └── PCB Materials/  # bundled Blender asset library (158 materials) — installed into Blender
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
  and installs or updates it (older copies are kept in `_backup/`).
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

## Phases

The pipeline runs in eight resumable phases — `prepare`, `organize`, `geometry`, `shading`,
`stage`, `lookdev`, `animate`, `render` — recorded in a ledger stored inside the .blend
(`BPR_STATE` text datablock). Each call returns within ~30 s with progress and what comes next,
so a raw import with thousands of objects no longer runs as one silent multi-hour call; heavy
phases can run in a separate Blender process (`run_background`) that reports its step and ETA
and writes a checkpoint (`<name>_bpr_NN_<phase>.blend`). Call one phase at a time:

> "/blender-product-render status" · "/blender-product-render shading" · "continua de onde parou"

```python
import bpr_phases as PH
PH.status()                                   # where the file stands, next phase, drift
r = PH.run("geometry")                        # again while r["status"] == "running"
r = PH.run("shading", answers={"process": "fdm"})
job = PH.run_background("organize", answers={"organize": "run"}); PH.job_status(job)
```

## Quick start (what Claude does under the hood)

The phases call these functions; each can still be used on its own for a targeted fix:

```python
import sys, importlib
sys.path.insert(0, r"<path>/blender-product-render/scripts")
import bpr_inspect, bpr_normalize, bpr_pcb, bpr_camera, bpr_studio, bpr_render

bpr_inspect.run()                                  # read-only report
bpr_normalize.run(kind="pcb")                      # metres, Z-up, grounded
bpr_pcb.classify()
import bpr_mesh, bpr_normals
bpr_mesh.analyze(); bpr_mesh.repair()             # check + weld/clean the tessellation
bpr_normals.fix_normals()                         # orient every shell outward before shading
bpr_mesh.smooth()                                 # per-object modifier stack (BPR_*)
bpr_pcb.assign_materials(finish="ENIG", mask="green")
bpr_pcb.fix_layer_stack(); bpr_pcb.add_solder(); bpr_pcb.organize()
bpr_camera.create("high_34")
bpr_studio.build("pcb_hero")
bpr_render.configure("final")
bpr_render.background(output=r"C:/renders/board_####.png")   # renders in a separate process
```

You normally don't type this — just ask Claude, e.g.:

> "Abre o florence.blend, deixa a placa com máscara verde e ENIG, coloca solda e faz um hero de estúdio."
> "Import Case final.obj from Fusion, injection-moulded white plastic, high-key hero and a macro on the logo."
> "Make an 8 s seamless turntable and an exploded view of the enclosure."
> "Here is a reference picture — light and frame my product like this."

## Notes

- `SKILL.md` mentions the author's workstation path as an example install location; any path
  works as long as Blender can import `scripts/`.
- Eval cases under `evals/` reference input files that are not part of the repository.
- Only install skills from sources you trust: skills can run code on your machine.

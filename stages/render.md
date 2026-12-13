# Phase `render` — finals, only after the user's yes

`bpr_phases.run("render", **options)` — old stage 9. Requires `lookdev`.

| Step | Call | Notes |
|---|---|---|
| `render` | `bpr_render.render_shots(output_dir, confirmed=True, shots=…, parallel=…)` | the final render **never starts on its own**: the step returns an **ASK** (`key: render`) listing the scenes — summarise them and ask whether to render now (all shots / some / not now), in the user's language. `yes` → render; `some` → pass `shots=[scene names]` with `answers={"render": "yes"}`; `no` → the phase stops, save the .blend and stop. `background()`/`render_shots()` refuse to run without `confirmed=True` |
| `wait` | `bpr_render.job_status(job)` | returns at once each call (`running` with `current`/`remaining`/`last`); call `run("render")` about once a minute and report progress; done when the queue finished (`saved`, `errors`) |

Options: `output_dir` (default `renders/` next to the .blend), `shots`, `parallel`.

The `.blend` copy a render job loads (`_bpr_queue_*.blend` / `_bpr_job_*.blend` in the output
folder) is deleted when the job ends, crashed or not (`job_status()` → `cleanup`); its log, plan
and runner are kept. A copy outside the product folder is left and reported.

**Render queue by default**: `render_shots` loads the file once in one background process and
renders the scenes one after another; a new job is refused while one is running. Rendering
several scenes in parallel multiplies RAM/VRAM use — only when the user asks for it, and
confirm first (`parallel=True`). Animation output: `bpr_render.background(out, animation=True,
confirmed=True, scene=…)`; settings, denoise and formats in `references/render.md`.

Send the user the finished images (stage them from the output folder) with one line each.

## Pitfalls

- **Many renders at once** → one Blender process per scene, each loading the whole file and its
  own GPU context, exhausts RAM/VRAM. `render_shots()` is a queue (one scene at a time).

# Render settings and output

## Modes (`bpr_render.configure`)

| Mode | Samples / threshold | Bounces | Use |
|---|---|---|---|
| preview | 64 / 0.05 | 8 | look-dev, quick checks (also `preview(path, scale=50)`) |
| final | 512 / 0.01 | 12 | stills |
| hero | 1024 / 0.005 | 16 | print, very large crops, translucent parts |
| animation | 192 / 0.02 | 10 | sequences (persistent data on) |

Common: GPU (OptiX > CUDA > HIP > Metal > oneAPI), denoiser OptiX on NVIDIA else OIDN with
albedo+normal, transparent bounces 24 (mask + diffusers), caustics off, indirect clamp 8
(fireflies from tiny speculars), filter 1.2 px, AgX view transform.

Reference workstation: RTX 5070 Ti with OptiX — a 1080×1350 final at 512 spp takes well under a
minute for a single product; still always render finals with `background()`.

## Colour management

AgX is the right default for products: highlights roll off without hue skew (white plastic
stays white, LEDs don't go cyan). Looks: Base Contrast (neutral), Medium Low/Low (airy
high-key), Medium High/High (dark presets), Punchy (social). Prefer adjusting **exposure** over
pushing light energies when the whole frame is off. Khronos PBR Neutral reproduces sRGB
material colours more literally (useful for colour-accurate CMF approval renders).

## Compositor finish (`bpr_compositor`)

The last stage before the final render (and before animation renders): each shot scene gets
its own graph `BPR_COMP_<shot>` (Blender 5.x: `scene.compositing_node_group`; there is no
Composite node any more — the Group Output is the result). The compositor works on scene-linear
pixels before AgX, so the finish never changes the look-dev exposure.

| Look | LED glow (Emission pass) | Star streaks | Highlight sparkle | Vignette | Chromatic aberration | Sharpen | Use |
|---|---|---|---|---|---|---|---|
| `doc` | 0.6 × bloom, size 0.35 | — | — | — | — | — | top/bottom/front/back/side, orthographic: datasheets, manuals |
| `clean` | 1.0 × bloom, size 0.5 | — | — | 0.10 | — | 0.04 | default for hero/detail shots |
| `vivid` | 1.4 × bloom, size 0.6 | 0.2 (4 streaks, 45°) | 0.25 fog glow above white | 0.18 | 0.004 | 0.06 | dark/dramatic shots, lit-product heroes |

`setup(look="auto")` picks `doc` for cameras bpr_camera tagged as documentation views (and every
orthographic camera), `clean` otherwise. Overrides: `led_glare="bloom"|"star"|"off"`,
`led_strength`, `vignette`, `dispersion`, `sharpen`, `sparkle`.

- **Why the Emission pass**: glow belongs to light sources. Thresholding the beauty pass blooms
  white plastic, the softbox reflections and a high-key backdrop. The Emission pass holds only
  directly visible emitters, so a lit LED, a backlit display or an emissive light pipe glows
  and nothing else does. LEDs that are off (no emission) get no glow — light them with a
  `cmp:led_on_*` material first if the shot wants them on.
- **On light backdrops** the additive glow reads less (it is added to an already bright
  image); raise `led_strength` (1.5–2) rather than the emission itself, which only clips the
  LED dot to a larger white blob.
- **Check it**: `compare(path)` renders once with and once without the compositor and saves a
  side-by-side sheet; look at it at delivery size. `exposure_check()` always renders with
  compositing off (it measures the lighting).
- `remove()` restores the plain render; `status()` reports the scene's look.

## Output

- Stills: PNG 16-bit RGB (RGBA with `transparent=True` + shadow catcher for compositing).
- Compositing/retouch: OpenEXR multilayer (set `image_settings.file_format = "OPEN_EXR_MULTILAYER"`
  and enable passes: Denoising Data, Cryptomatte Object/Material for masks).
- Animation: PNG sequence → encode afterwards; MP4 H.264 only for quick previews.
- Social sizes: 1080×1350 (4:5), 1080×1920 (9:16), 1440×1440 (1:1); web hero 1920×1080 or 3840×2160.

## When to render (never automatically)

The final render is the user's call. Finish the setup (all shot scenes look-dev'd with
`exposure_check()`), summarise the scenes, and ask whether to render now — all shots, some, or
not now. Without a yes, save the .blend and stop. `background()` and `render_shots()` refuse to
run unless `confirmed=True`; `background(..., preview=True)` is the capped look-dev exception
(≤ 50 % resolution, ≤ 64 samples). `render_shots(dir, confirmed=True)` applies the "final" mode
to every scene with a camera and renders them as a **queue**: one background Blender process
loads a saved copy once and renders the scenes one after another (`job_status(job)` reports
`done`, `current`, `remaining`). While a job from this session is running, `render_shots()` and
`background()` refuse to start another. `parallel=True` (one process per scene, all at once)
multiplies RAM/VRAM use by the number of scenes — use it only when the user asked for parallel
rendering, and confirm first.

## Look calibration without references

`calibrate_look(scene=sc)` brings each shot to the house targets (`LOOK_TARGETS`): it sets the
exposure for the product (median inside the target band) and the sweep with a backdrop-only
overhead fill, `bpr_studio.backdrop_fill()` (median 0.80–0.86 in the light theme), because raising
exposure under AgX to brighten a dim sweep also desaturates the product, and the BG_wash lights
aim at the back wall, which high and top-down cameras barely see. It also reports clipping,
crushed shadows, washed colour (veil) and short lenses. No user reference images are needed.

## Background jobs

`background(output, animation=False, frame=None, confirmed=…, preview=…, scene=None)` saves a copy (`_bpr_job_<stamp>.blend`) next
to the output and runs `blender --background copy.blend --render-output … --render-frame N`
(or `--render-anim`). `job_status(job)` parses the log (saved frames, last progress line, errors).
Clean up the `_bpr_job_*` files when done. Use the same approach (subprocess with
`bpy.app.binary_path`) to test scripts on a copy of the user's file.

## Noise and artefact troubleshooting

| Artefact | Fix |
|---|---|
| Fireflies | clamp indirect 4–8, raise light size, avoid tiny bright emitters |
| Blotchy translucent parts | more samples or `hero`; transmission bounces ≥ 12 |
| Triangular streaks / pinched highlights on flat faces | CAD slivers under smooth shading → `bpr_mesh.smooth()` (Weighted Normal), check `shading_diagnostic` |
| White plastic looks grey/dirty, glass or mask behaves oddly, dark smudges at edges | inverted normals or stale custom normals → `bpr_normals.fix_normals()` |
| Black/stripy lines | coplanar faces (see pcb.md); also check clip_start (camera `clip_start` ≈ L/200) |
| Banding in dark gradients | 16-bit PNG or EXR; add 0.5 % noise in post |
| Denoiser smears texture | render more samples, or denoise with albedo+normal (default) |

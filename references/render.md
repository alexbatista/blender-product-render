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

Alex's workstation: RTX 5070 Ti with OptiX — a 1080×1350 final at 512 spp takes well under a
minute for a single product; still always render finals with `background()`.

## Colour management

AgX is the right default for products: highlights roll off without hue skew (white plastic
stays white, LEDs don't go cyan). Looks: Base Contrast (neutral), Medium Low/Low (airy
high-key), Medium High/High (dark presets), Punchy (social). Prefer adjusting **exposure** over
pushing light energies when the whole frame is off. Khronos PBR Neutral reproduces sRGB
material colours more literally (useful for colour-accurate CMF approval renders).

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
to every scene with a camera and starts one background job per scene (`--scene SHOT_<name>`).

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

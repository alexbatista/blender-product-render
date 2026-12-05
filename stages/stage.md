# Phase `stage` — front, camera, background, studio, extra shots

`bpr_phases.run("stage", **options)` — old stages 3, 5, 6 and 6b. Requires `geometry`
(independent of shading, so it can run before or after it). Re-runnable with `restart=True`,
but new views are better added as new shot scenes (below) than by re-running.

| Step | Call | Notes |
|---|---|---|
| `front` | `bpr_camera.orientation_sheet(path)` → `set_front(axis)` | **ASK** (`key: front`) with the sheet (front/right/back/left): **look at it yourself** and answer when the front is obvious (it carries light pipes, displays, inlays, face plates, the connectors meant to be seen); ask the user only when ambiguous. Skipped with `front=` |
| `camera` | `bpr_camera.create(shot, aspect, projection, …)` | main scene's shot; default `high_34` for a bare PCB, `hero_34` otherwise; aspect 4:5. Perspective is the default (what real cameras do); **ASK**/offer `projection="orthographic"` for technical, spec-sheet or exploded-diagram output (`"iso"` shot = true isometric). **DOF policy**: documentation views (top, bottom, front, back, side — perspective or ortho) get no DOF; angled shots get DOF by default and the report's `dof.reminder` must be passed on to the user (offer `dof=False` or another f-stop); `dof=True/False` forces it; `references/camera.md` |
| `theme` | — | **ASK** (`key: theme`) light or dark background, once, in the user's language (default light). Skipped with `theme=` |
| `studio` | `bpr_studio.build(preset, theme=…)` | default `pcb_hero` for a bare PCB, `soft_highkey` otherwise; a preset of the other theme is swapped for its counterpart (`pcb_hero`↔`pcb_clean`, `dark_rim`↔`soft_highkey`; report `preset_swapped`). After the camera: lights are placed camera-relative with a size-aware glare guard; every rim gets an ortho and a perspective variant switched by drivers on `scene.camera.data.type` (the perspective one skips the solder-mask plates; `refine_persp_rim` gives parts that still clip their own orbited rim). It also adds the backdrop shaper (`BG_side` gradient opposite the key on light presets, `BG_pool` on dark ones) and the metal-only reflection cards (`add_metal_cards`); `references/lighting.md` (*Backdrop shapers*, *Metal reflection cards*) |
| `shots` | `bpr_scene.new_shot(**spec)` per entry of `shots=[…]` | one scene per extra view (below) |

Options/answers: `front`, `shot`, `aspect`, `projection`, `lens`, `fstop`, `az`, `el`, `dof`,
`theme`, `preset`, `shots=[{"name": "iso", "shot": "iso", "projection": "orthographic"}, …]`.

The theme is per scene and new shots inherit it; each shot has its own backdrop material, so
light scenes sit on a light sweep and dark scenes on a dark one; shot scenes are named
`SHOT_<name>_light` / `SHOT_<name>_dark`. When the user switches a scene's theme use
`bpr_studio.set_theme(theme, scene=…)` (rebuilds that scene's lights + backdrop and renames it;
`rebuild=False` only repaints the backdrop). A report saying `theme: not chosen` means the
question was skipped. "Make it perspective/ortho" = change `cam.data.type` only.

After this phase (or after a new shot) run the `lookdev` phase; it calibrates every shot scene.

## Shot scenes (every new view = a new scene)

Whenever the user asks for another view — "faz uma vista isométrica", a reference image, a
screenshot of their viewport, "usa a posição atual da câmera" — create it with
`bpr_scene.new_shot(name, source=...)` (or `shots=[…]` in this phase); do not move the camera
of an existing scene:

| Input | Call |
|---|---|
| a preset angle | `new_shot("iso", shot="iso", projection="orthographic")` |
| a detail crop like a catalogue page | `new_shot("usb", shot="crop_edge", focus="<port object>")` or `shot="crop_tilt"` / `"macro"` |
| a reference image | `new_shot("ref1", source="reference", reference=path)` (camera + studio from the picture) |
| "this view" / current viewport (Blender UI open) | `new_shot("view1", source="view")` (position, rotation, lens/ortho scale) |
| an existing camera (one the skill made, or the user's own only when they explicitly ask) | `new_shot("cam2", source="camera", camera="CAM_hero_34")` |
| a viewport *screenshot* only | `source="reference"` with the screenshot (no numbers in a picture), or ask the user to keep that view open and use `"view"` |

The new scene links the product collections only (camera, rig, backdrop and parked-light
collections of the source are recognised by `bpr_role` tag, name or content and left out), copies
the source's view-layer states (an excluded back cover stays excluded), refuses an implausible
product size before placing anything, and measures the source in its own depsgraph (the window
scene does not matter). It gets its own camera, light rig (`STUDIO_RIG_<name>`), backdrop and
world, copies units, resolution and frame range, uses the source scene's studio preset unless told otherwise, and is
set to preview quality. `bpr_scene.list_shots()` / `activate(name)` list and switch scenes.
Presets with `float` move the shared `PRODUCT_ROOT`. A shot added after look-dev finished is
calibrated by running `lookdev` again (`restart=True`) or `bpr_render.calibrate_look(scene=…)`.

## Choosing the look

Map the user's words (or, if they gave any, their reference images) to a preset + shot;
`bpr_studio.list_presets()` and `bpr_camera.list_shots()` print them. No words and no pictures is
the normal case, not a degraded one: use the defaults, then `calibrate_look()` on every scene.
Lenses stay in the 70–135 mm range for perspective shots (the library's look): a 50 mm lens close
to a glossy board mirrors the bright sweep into the mask and washes every colour out.
When the user describes a **mood** instead of a look ("mais tecnológico", "aconchegante",
"misterioso", "premium"), set the five dials — overall key, light colour, direction, hard/soft,
familiarity — with the mood table in `references/light-principles.md` (*Mood*), say which
preset that maps to, and offer one variation. Flat, even, neutral light is right when the
product itself must be read (catalogue, datasheet); drama comes from departing from it.
Defaults when the user gives no direction:
enclosure → `soft_highkey` + `hero_34`; PCB → `pcb_hero` + `high_34` (and offer `pcb_clean`).
The background theme the user chose overrides the light/dark side of these defaults.
Documentation sets (top/bottom/side views for manuals and datasheets) are sharp throughout (no
DOF); hero and detail shots keep DOF — always tell the user it is on.
If the user supplies new references, analyse them the way `references/visual-language.md` does
(background tone, source size/direction, contrast, lens, angle, crop) and pick or extend a preset.

## Reference-image mode (the user hands you a picture)

When the user gives a reference image ("quero algo assim", a Pinterest pin, a competitor photo),
treat it as the spec:

1. **Look at it** and write down what the numbers can't give: camera angle and height, lens feel
   (perspective, compression), crop, material and finish, mood, props.
2. **Measure it**: `bpr_reference.analyze(path)` → backdrop colour/gradient/vignette, how much of
   the frame the product fills and where it sits, tonal contrast inside the product, which side
   the key is on, contact shadow vs floating, plus a `recipe` (preset, bg, aspect, margin, lens
   shift, mirror_lights, look, fill_scale).
3. **Apply**: `bpr_reference.apply_recipe(rec, shot=..., az=..., el=..., lens=...)` — pass the
   angle/lens you judged by eye as camera overrides. Use `levitate` if `floating` is true, a
   macro shot if the product bleeds off the frame. (Or `new_shot(source="reference")`.)
4. **Iterate**: render a preview, then `bpr_reference.compare(ref, render, sheet)` → side-by-side
   sheet + deltas + hints (flatter/harsher, backdrop brighter/darker, product too small, key on
   the wrong side). Look at the sheet; stop when both read alike as thumbnails.
5. Say which aspects you matched and which you deliberately didn't (e.g. a lifestyle prop).

Several references → find what they share (that is the brief) and note where they disagree.
Never copy a reference's logo, text or a recognisable branded product into the render.

## Pitfalls this phase prevents

- **Light in the camera's mirror direction** → white sheet of glare over glossy flat tops.
  `build(glare_guard=True)` swings such lights away (keeping the light's *edge*, not just its
  centre, outside the reflection; lifting it if swinging is not enough) and reports it. High
  iso/top views of PCBs are the typical case: confirm in look-dev with `exposure_check()`.
- **A rim that is safe in ortho glares in perspective** → perspective rays fan out (±10° at
  100 mm) and, near a frame corner, the glossy mask's mirror cone reaches the strip's edge: a
  washed, desaturated veil that never turns red in False Color. The perspective rim variant
  excludes the mask plates; `veil_check` (look-dev) measures it.
- **Light linking with collection instances** → an instancer inside any receiver set overrides
  per-object membership of what it instances; product-only lights use an EXCLUDE{backdrop} set,
  never INCLUDE{instancer} (`bpr_studio.link_set`).
- **Area-light Spread concentrates power** in Cycles (75° ≈ 4×, 45° ≈ 6.6× on-axis). The rig
  compensates (`SPREAD_GAIN`); remember it when adding lights by hand.

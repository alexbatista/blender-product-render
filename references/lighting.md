# Studio lighting for products

## Principles (photography → Cycles)

1. **Size and distance set softness.** A source large relative to the product, close to it,
   gives soft shadows and broad highlights. Presets size lights as multiples of L (product max
   dimension) so the look is scale-independent.
2. **Inverse square.** Irradiance ∝ P/d². The rig computes `P = E·π·d²·POWER_CAL / spread_gain`
   so preset `E` values mean "brightness at the subject" whatever the distance.
3. **Angle of incidence = angle of reflection.** On glossy/metal surfaces you see *the light
   itself*. Place strip lights where their reflections draw the line you want along an edge;
   a light in the camera's mirror direction floods flat glossy faces (glare guard prevents it).
4. **Gradients sell form.** Rectangular strips/softboxes reflected on curved surfaces give one
   long highlight ramp. Avoid point lights and busy HDRIs for hero shots (untidy reflections).
5. **Separation.** Rim/kicker strips behind or above define the silhouette against the
   backdrop; light-link them to the product so they don't stripe the sweep.
6. **Background is lit separately.** Real studios light the sweep on its own; the `BG_wash`
   light (linked to the backdrop only) sets background value independent of product exposure.
7. **Negative fill / flags.** To deepen a side, remove light (lower fill, darker floor near that
   side) rather than adding contrast in post.
8. **Spread = grid.** Area-light Spread acts like a softbox grid (less spill). In Cycles it also
   concentrates power on-axis — compensated by `SPREAD_GAIN` (measured on 5.2).
9. **Keep the terminator.** The darkest band on a curved part is the boundary between key and
   fill, not the far shadow side. Too much fill or a frontal key erases it and the part looks
   ambient-lit; that is the first thing to check when a render "looks CG".
10. **One light, one highlight, one shadow.** Every light adds a highlight on each glossy part
   and its own shadow. Remove a light that adds a highlight nobody needs rather than dimming it.
11. **The floor is a light.** Sweep albedo fills the underside and shadow side; a darker floor
   near one side is negative fill. The contact line under the product should be the darkest
   value in a soft-light image, crisp at contact and softening away from it.
12. **Dark parts read by reflection, light parts by shading.** Black/dark glossy parts need a
   strip or card in their mirror direction; white parts need a clear light/shadow ratio.
13. **Rim with intent.** A rim strip should draw a thin line on a fillet or bevel; a halo across
   matte faces is the dated three-point look. Light-link or narrow it.
14. **Translucent parts glow when back-lit.** Diffusers, light pipes and milky covers need light
   from behind (or their LED on); front light turns them into paint.

Why each of these holds, and how to critique a preview with them:
`references/light-principles.md` (from *Light for Visual Artists*).

## Preset anatomy (camera-relative azimuth/elevation; distance/size in L)

| Preset | Key | Fill | Rim/kicker/graze | Backdrop | Look / exposure |
|---|---|---|---|---|---|
| soft_highkey | 3×2 softbox, az 50 el 52 | weak card az −70 el 18 | rim strip az 165 el 35; top kicker | #E4E4E2 + narrow BG wash (falloff to edges) | Medium High Contrast, +1.1 |
| tone_on_tone | as soft_highkey | | | product hue, sat ×0.55, value +0.1 | Base Contrast, +0.8 |
| macro_detail | softbox az 40 el 55 | weak card | **graze strip el 6°** + rim | #DADAD8 + wash | Base, +0.5 |
| levitate | 4×3 overhead el 80 | card | rim | #E8E8E6 + wash; product lifted 0.45 L, tilted | Base, +0.8 |
| dark_rim | — | weak low fill | two rim strips az ±140, top strip; BG_pool | #1F2024 | Medium High, 0 |
| window_gobo | sun 4300 K through 9 slats | cool card 7000 K | rim | #E6E2DC + wash | Base, +0.5 |
| flatlay_topdown | overhead az 140 el 65 | overhead card | — | #E3E3E1 + wash | Base, +0.7 |
| pcb_hero | softbox az 25 el 58 | card | graze el 7°, cool rim 7500 K; BG_pool | #25272B | Base, +0.6 |
| pcb_clean | as soft_highkey | | | #DCDCDA | Base, +0.6 |

Kelvin 6500 is neutral in Blender's light temperature; use 4300–5000 for warm, 7000–8000 cool.

## Background theme (light or dark)

Ask once, before the first studio: white (light) or black (dark) background. Store it with
`bpr_studio.set_theme("light"|"dark")`; `build()` and every `bpr_scene.new_shot()` follow it.
Presets come in pairs with the same camera-relative layout but light balance and exposure
tuned for their background: `pcb_clean` (light) ↔ `pcb_hero` (dark) for boards,
`soft_highkey` (light) ↔ `dark_rim` (dark) for enclosures; light-only presets (tone_on_tone,
levitate, flatlay_topdown, window_gobo, macro_detail) map to `dark_rim` under the dark theme.
Changing only `bg=` keeps the lighting of the other theme (grey floor on black, a dim product
on white), which is why the preset is swapped instead; `build()` reports `preset_swapped`.
The theme belongs to each scene: every shot owns its backdrop material
(`STUDIO_backdrop_<shot>`), so a light scene is always on a light sweep and a dark scene on a
dark one. Shot scenes are named with the theme: `SHOT_<name>_light` / `SHOT_<name>_dark`
(older `_claro`/`_escuro` names are replaced when the theme is set). For both versions of the
same shot make a twin: `new_shot("hero_light", source="camera", camera="CAM_hero",
copy_from="SHOT_hero_dark", theme="light")`.

Changing a scene's theme: `set_theme("dark", scene="SHOT_hero_light")` rebuilds that scene's
studio with the dark counterpart (lights, exposure and backdrop; camera kept) and renames it
`SHOT_hero_dark` (kept as it is when a twin already has that name); `rebuild=False` only
repaints its backdrop (`recolor_backdrop`). `scene="all"` applies to every shot and becomes
the default for new ones. `scene_theme(sc)` reads a scene's theme (stored tag, else name
suffix, else preset family) — use it on older files where all shots shared one backdrop
material (the last build repainted every scene's backdrop).

## Backdrop shapers (gradient, pool)

A backdrop lit only by the product lights reads as paint: symmetric and flat on a light sweep,
flat black on a dark one. Studio photographs always shape it, so the presets add one
backdrop-only light (linked to `BPR_BACKDROP_LINK_<shot>`, invisible to the camera):

| Light | Presets | Pose | Effect |
|---|---|---|---|
| `BG_side` (role `bg_side`) | soft_highkey, pcb_clean, tone_on_tone, macro_detail, levitate, flatlay_topdown | 2 L to the side **opposite the key**, 1.2 L back, 1.6 L up, aimed at the floor beside/behind the product; 2 × 1.2 L, spread 60° | diagonal falloff, e.g. #F3 top-left → #D6 bottom-right on a 3/4 view; the product's shadow side sits against the bright part |
| `BG_pool` (role `bg_pool`) | pcb_hero, dark_rim | ellipse 1.8 × 1.4 L, 2.6 L straight above, 0.6 L toward the wall, spread 50° | the floor glows around the product (#40–#55) and falls off to the corners (#2B–#32); cool charcoal backdrop colour |

Dark backdrop colours: `pcb_hero` #25272B, `dark_rim` #1F2024; darker albedos (#1A1B1D,
#0C0C0D) render as flat black under a dark key. `calibrate_look` targets a dark sweep median of 0.17 and scales
`BG_pool` to get there (light theme: the overhead `BG_fill`). Measured on a 150 mm board:
pool 0.6 W made the whole floor mid-grey (#55–#68, no gradient); a smaller, narrower pool at
0.12 W gave the gradient above.

## Metal reflection cards

Metal has no diffuse colour; it shows what lies in its mirror direction. The glare guard keeps
every light out of that direction to save the glossy solder mask, so without help pads,
shields and shells mirror the grey room (top view: grey-brown) or the black room (dark sweep:
black paint). `bpr_studio.add_metal_cards()` (run by `build()`, `metal_cards=False` to skip)
places cards there, invisible to the camera and light-linked (INCLUDE) to the **all-metal**
objects only — mask, silk and plastic bodies never see them:

| View | Cards | Receivers |
|---|---|---|
| top-down (camera elevation ≥ 70°) | `METAL_card`: 1.6 × 1.1 L, 2 L above the product, irradiance 0.12 × key | pads, leads, solder, small metal parts |
| | `METAL_card_large`: 0.6 × 0.25 L, offset toward the top-left of the frame, tilted to the product, 0.9 × card A | shields and shells (nickel, stainless, laser-marked, or ≥ 0.15 L) — the offset draws a gradient on them |
| angled (3/4, hero, iso) | `METAL_card`: strip 1.6 × 0.3 L, spread 120°, in the mirror of the view about the floor (behind the product), at 0.6 × camera distance, raised 0.6 L; 0.054 × key | all-metal objects |

Why the cards are split this way (150 mm board, Blender 5.2): one card linked to every object with
a metal slot greyed the black resistor and inductor bodies (they carry tin ends) — mixed
objects are left out; a single large top card bleached the module shield to flat white and
erased its laser marking — shields got their own small offset card; a full-size card in the
3/4 mirror direction did the same — the strip is narrow and raised so only the back of a
shield catches it and the front stays darker. Trim with `add_metal_cards(scale=0.8 | 1.3)`
after looking at a preview; markings must stay readable.

The receiver sets name objects, never a collection instancer (see *Light linking* below): for
PCBO_* instance shots the cards would light the whole instance.

## Tuning recipes (after the first preview)

House style (review feedback): high-key must not look washed out — keep a clear light/shadow side on the product and a backdrop that falls off toward the frame corners. When in doubt, reduce fill before raising exposure.


| Problem | Change |
|---|---|
| Product flat, no shape | `scale_lights(0.6, "fill")`; or move key higher/more lateral |
| Edges disappear into backdrop | `scale_lights(1.5, "rim")`; darker backdrop; tone-on-tone with value contrast |
| Backdrop too grey (high-key) | `scale_lights(1.5, "bg")` or raise exposure 0.2–0.4 |
| Whites clipping | exposure −0.3; or `scale_lights(0.8)` |
| Glare sheet on flat top | keep `glare_guard`; lower rim elevation; matte the finish |
| Texture invisible | `macro_detail` (grazing strip) and a macro camera |
| Reflections look busy | remove HDRI/world strength; use strips only |
| Need transparent PNG | `build(floor="shadow_catcher")` |
| Glossy floor reflection | `build(floor="glossy")` + `front` shot |
| Curved part looks ambient-lit, no terminator | `scale_lights(0.6, "fill")`; key az 45–70°; darker floor on the shadow side |
| Product floats visually though it sits on the floor | contact shadow too weak: smaller/farther key or lower floor fill; check the bottom bevel touches the floor |
| Dark glossy part looks grey | add a light-linked card in its mirror direction; do not raise the key |
| Glass/clear window invisible on a white sweep | black card (Ray Visibility → Camera off) beside or behind the product for a dark edge line |
| Busy cluster of small highlights | too many lights reach the glossy part: light-link fill/kicker away from it |
| Rim reads as a glowing outline | `scale_lights(0.6, "rim")` or light-link it to glossy/metal parts only |

## Exposure check with False Color (look-dev)

Color Management → View → **False Color** replaces the image by exposure bands, so glare and
crushed shadows are read objectively instead of by eye on a small preview. Measured on Blender
5.2 (EV relative to middle grey 0.18, after the scene exposure; flat colours, re-measured on the
running build by `bpr_render.fc_palette()`):

| Colour | EV | Reading on a product shot |
|---|---|---|
| black / blue | < −6.9 | crushed: no fill reaches it |
| azure / cyan | −6.9 … −1.6 | deep / normal shadow side |
| green / grey / lime | −1.6 … +1.2 | mid-tones (grey = middle grey) |
| yellow / orange | +1.2 … +4.35 | bright faces, high-key backdrop |
| red | +4.35 … +6.15 | hot: only small specular points should be here |
| white | > +6.15 | clipped |

`bpr_render.exposure_check(path, scene=sc)` renders that scene's camera small, saves the False
Color image (`path`) and the normal view (`<path>_view.png`), and restores the view transform
(finals are never rendered in False Color). The band shares are read from the False Color image
itself: each pixel is classified to the nearest palette colour, so the numbers are what the
viewport shows, exposure and look included. Bands computed from linear pixel values with a fixed
EV table are not equivalent (exposure, look and palette edges): on a real file they differed
from the picture by up to 22 pp. Regions:

- `product`: the exact silhouette from `product_mask()` — a Workbench render of
  `U.product_objects(sc)` only, same camera, in a temporary scene. A projected bounding box was
  unreliable (stale when another scene is the window scene, poisoned by exploded modifiers and
  backdrops) and is only the fallback (`mask` says which was used).
- `product_thirds`: left / centre / right thirds of the product's horizontal extent (glare or
  a veil on one side), `background`, `frame`.

Reading it, after every lighting change, in every scene:

- product red+white > 3 % → a light reflects in glossy faces. Typical on high iso/top views of a
  PCB, where the mirror direction rises with the camera and the rim/kicker boxes behind the board
  land in it: rebuild with the glare guard (it keeps the light's edge outside the reflection),
  `scale_lights(0.7, "rim")`, or raise the mask/plastic roughness slightly.
- red/white concentrated in one third → a light near the frame edge; in perspective see below.
- product black+blue > 8 % → raise fill or bounce.
- high-key backdrop should be mostly yellow/orange; white = clipping, green/grey = too dark.

## Rim lights: orthographic vs perspective cameras

The glare guard places the rim outside the mirror direction of the product's flat glossy faces.
For an **orthographic** camera that is exact: all view rays are parallel, so a flat solder mask
has one mirror direction everywhere. A **perspective** camera fans its rays out by
±atan(sensor / 2 / lens) — about ±10° at 100 mm — and a long strip light adds its own angular
extent. Near a frame corner the mirror cone then reaches the strip's edge and the mask shows a
washed, desaturated veil. That veil sits in the lime/yellow bands, so a red/white count misses
it. (Analogy: ortho is a collimated beam, every point sees the same reflection geometry;
perspective is a point source, and the incidence angle drifts across the aperture.)

So `build()` (and every `new_shot`) gives each rim two variants that switch with the camera type:

| Light | Pose | Receivers (light-linking set) |
|---|---|---|
| `<SHOT>_RIM_ortho` | as placed by the preset + glare guard | product: `PL_RIM_ortho_<SHOT>_RIM` = EXCLUDE{backdrop} |
| `<SHOT>_RIM_persp` | same pose (module shields and other metals keep the rim) | `PL_RIM_persp_<SHOT>` = EXCLUDE{backdrop, mask plates, parts that still clip} |
| `<SHOT>_RIM_persp_alt` | orbited about world Z through the product centre | `PL_RIM_persp_alt_<SHOT>` = INCLUDE{parts that clipped} |

- Switching: drivers on `hide_render` and `hide_viewport`, one SINGLE_PROP variable `t` on the
  scene, path `camera.data.type` (the enum reads as an int: PERSP 0, ORTHO 1, PANO 2):
  ortho rim `t != 1`, persp rims `t == 1`. Reading `scene.camera` means a swapped-in camera is
  followed too: a render always picks the right rim; in the viewport call
  `refresh_rim_drivers()` after assigning another camera. To change projection later, change
  only `cam.data.type` — the right rim follows. `rim_status()` lists them.
- Tags: `bpr_role="rim"`, `bpr_camera="ORTHO"|"PERSP"`; persp_alt also `bpr_rim_alt`.
- `refine_persp_rim()` (run by `build` when the camera is perspective): renders a False Color
  preview, ray-casts from the camera through a sample of the red/white product pixels, reflects
  each view ray about the hit normal, and keeps the hits whose reflection lands on a persp rim
  (angular radius + 8°). Parts with ≥ 3 such hits leave the persp set and get the alt rim,
  orbited by twice the smallest angle (5° steps) at which none of those reflections reaches it.
  It reports the parts, the angle and red+white before/after.
- `veil_check(view_png, scene=sc)`: mask pixels (G > 1.25·R and G > 1.25·B) split into thirds of
  the board's horizontal extent; brighter/darker outer third luminance ≤ 1.10 and saturation
  difference ≤ 0.03 pass. Reference case: perspective with the veil 1.33 and 0.51 vs 0.66;
  after the fix 1.02 and 0.67 vs 0.66. Board content (a large copper pour on one side) also moves
  these numbers, so compare the same board before and after a change rather than trusting the
  absolute verdict alone.

## Light linking (Cycles 4.0+)

`ob.light_linking.receiver_collection = coll` restricts a light to the objects in `coll`; each
member is INCLUDE or EXCLUDE (`coll.collection_objects[i].light_linking.link_state`).
`bpr_studio.link_set(name, objects, state)` builds such a set outside the scene tree.

**Collection instances:** when the instancer Empty belongs to a receiver set, its membership wins
over the per-object membership of everything it instances. An INCLUDE{instancer} rim therefore
lights the whole instance, and a mask-excluding or metal-only rim silently does nothing in scenes
whose product is an instance (the PCBO_* shots). Rules the rig follows:

- product-only lights (rim, kicker) use an EXCLUDE set holding the backdrop (`PL_PRODUCT_<SHOT>`
  / `PL_RIM_ortho_*`), never an INCLUDE set holding the product;
- per-part sets name the instanced objects themselves (MASK_T, a shield), never the instancer.

Backdrop lights use `BPR_BACKDROP_LINK_<SHOT>` = INCLUDE{sweep}. Parts added after `build()` are
lit by product lights automatically (they are not in the EXCLUDE set).

## Further reading

- XO3D product lighting guide (roles, reflections, checklist)
- PetaPixel / SLR Lounge on gradient lighting and angle of reflection
- broncolor "How to shoot an electronic device" (flags behind the subject for white contours)
- Blender manual: Light Linking; Area light Spread
- Creative Shrimp "Cinematic Lighting in Blender" (remastered for 5.x) for deeper theory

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

## Preset anatomy (camera-relative azimuth/elevation; distance/size in L)

| Preset | Key | Fill | Rim/kicker/graze | Backdrop | Look / exposure |
|---|---|---|---|---|---|
| soft_highkey | 3×2 softbox, az 50 el 52 | weak card az −70 el 18 | rim strip az 165 el 35; top kicker | #E4E4E2 + narrow BG wash (falloff to edges) | Medium High Contrast, +1.1 |
| tone_on_tone | as soft_highkey | | | product hue, sat ×0.55, value +0.1 | Base Contrast, +0.8 |
| macro_detail | softbox az 40 el 55 | weak card | **graze strip el 6°** + rim | #DADAD8 + wash | Base, +0.5 |
| levitate | 4×3 overhead el 80 | card | rim | #E8E8E6 + wash; product lifted 0.45 L, tilted | Base, +0.8 |
| dark_rim | — | weak low fill | two rim strips az ±140, top strip | #0C0C0D | Medium High, 0 |
| window_gobo | sun 4300 K through 9 slats | cool card 7000 K | rim | #E6E2DC + wash | Base, +0.5 |
| flatlay_topdown | overhead az 140 el 65 | overhead card | — | #E3E3E1 + wash | Base, +0.7 |
| pcb_hero | softbox az 25 el 58 | card | graze el 7°, cool rim 7500 K | #1A1B1D | Base, +0.6 |
| pcb_clean | as soft_highkey | | | #DCDCDA | Base, +0.6 |

Kelvin 6500 is neutral in Blender's light temperature; use 4300–5000 for warm, 7000–8000 cool.

## Tuning recipes (after the first preview)

Alex's taste (review 1): high-key must not look washed out — keep a clear light/shadow side on the product and a backdrop that falls off toward the frame corners. When in doubt, reduce fill before raising exposure.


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

## Light linking (Cycles 4.0+)

`ob.light_linking.receiver_collection = coll` restricts a light to the objects in `coll`.
The rig keeps two link collections outside the scene tree: `BPR_PRODUCT_LINK` (product meshes)
and `BPR_BACKDROP_LINK` (sweep). If you add parts after `build()`, add them to the product link
collection or rebuild.

## Further reading

- XO3D product lighting guide (roles, reflections, checklist)
- PetaPixel / SLR Lounge on gradient lighting and angle of reflection
- broncolor "How to shoot an electronic device" (flags behind the subject for white contours)
- Blender manual: Light Linking; Area light Spread
- Creative Shrimp "Cinematic Lighting in Blender" (remastered for 5.x) for deeper theory

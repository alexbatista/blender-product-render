# Visual language — the bundled reference library distilled

Source: 204 images + 2 videos curated from Pinterest into an Eagle library
(an Eagle library kept with the skill's source). Boards: *Case eletronics* (35),
*Mais ideias* (108), *Case Canon* (22), *Case Tury* (16), *Case Telit* (7), *Case florence* (8),
*leManoosh* (4), misc (4). `#N` numbers map to item IDs in `ref-index.md`.

Use this file to (1) pick a preset/shot when the user names a mood or a reference, (2) judge a
preview ("does it belong in this set?"), (3) analyse new references the same way.

## The house style in one paragraph

Consumer-electronics industrial-design photography: a single product (or a family of colourways)
on a seamless, nearly shadowless studio sweep; light grey/off-white or a backdrop tinted to the
product's own colour; a very large soft source from above/front giving long smooth gradients on
curved surfaces and a soft contact shadow; long lens with little perspective distortion; matte,
finely textured plastics in white, warm grey and muted pastels with one accent colour; generous
negative space or, conversely, tight macro crops on a fillet, button, port or embossed logo.
Low-key dark images exist but are the minority (~10 %).

Measured on studio photographs (border and corner medians, sRGB):

| Look | Backdrop | How the skill gets there |
|---|---|---|
| high-key | never flat: one side/top #F0–#FB, falling to #C6–#D6 in the opposite corner | `BG_side` wash opposite the key + compositor vignette |
| low-key | charcoal, slightly cool, never black: wall #1A–#26, floor pool #37–#55, brightest just behind the product | backdrop colour #1F–#26 + `BG_pool` (dark target median 0.17) |
| metals | shields, pads, shells show a soft highlight with a gradient, markings readable | metal-only reflection cards |
| crops | many hero images are tight details: the product bleeds off one or two edges, feature on a third, sometimes tilted 10–15° | `crop_edge`, `crop_tilt`, `macro` (focus on the feature) |

## Categories → preset + shot

| Category (share) | What defines it | Preset | Shot | Reference IDs |
|---|---|---|---|---|
| Soft high-key hero (~35 %) | light grey sweep #E0–#EE, product white/grey, key overhead-front, soft fill, no hard shadows | `soft_highkey` | `hero_34`, `hero_low` | #11 #15 #29 #45 #50 #55 #59 #64 #66 #70 #92 #100 #106 #183 #190 #193 #194 |
| Tone-on-tone (~12 %) | backdrop = product hue, desaturated; product colour pops through value contrast only | `tone_on_tone` | `hero_34`, `dutch_float` | #12 #13 #31 #43 #49 #76 #103 #127 #138 #200 |
| Macro detail (~20 %) | crop beyond the product edge, 100–150 mm look, shallow focus, texture/edge highlight; grazing light shows VDI grain, ribs, embossing | `macro_detail` | `macro` | #2 #40 #42 #58 #61 #63 #65 #91 #93 #105 #116 #149 #151 #182 #192 #196 #202 |
| Floating / levitating (~12 %) | product tilted 15–35° in the air, soft pool shadow far below, often several colourways | `levitate` | `dutch_float` | #7 #31 #39 #55 #57 #60 #64 #74 #94 #113 #119 #155 #189 |
| Exploded stack (~5 %) | parts separated along one axis with equal gaps, clean white/grey, often vertical | `soft_highkey` | `front`/`hero_34` + `bpr_anim.explode` | #23 #29 #34 #47 #86 #101 #112 #122 #185 |
| Colourway family (~6 %) | 3–5 variants arranged in a row/arc/stack, identical lighting | `soft_highkey`/`tone_on_tone` | `hero_34`, `top_down` | #5 #32 #39 #56 #113 #115 #133 #204 |
| Low-key dark (~10 %) | black/charcoal sweep, rim strips carve the silhouette, long gradient reflections on metal/gloss | `dark_rim` | `hero_34`, `hero_low` | #8 #26 #108 #140 #141 #155 #164 |
| Flat lay (~5 %) | camera straight down, soft directional shadow to one side | `flatlay_topdown` | `top_down` | #13 #14 #53 #85 #109 #120 |
| Window / gobo light (~2 %) | warm sun through blinds/window → diagonal shadow stripes | `window_gobo` | `hero_34` | #41 #104 |
| Glossy floor (~3 %) | fading reflection under the product, frontal camera | any + `floor="glossy"` | `front` | #179 #194 #197 #203 |
| Lifestyle / in-hand (~5 %) | hands, desk, shallow DOF — mostly photographs | not covered by a preset; suggest compositing or a set extension | — | #6 #25 #75 #98 #123 #143 #145 |

The *Case florence* board (#148–#155: ribbed projector, smoke detectors) is the target look for
white/light-grey ribbed enclosures: matte plastic, vertical ribs/flutes, embossed logo crops,
very soft high-key light → `soft_highkey` + `hero_34`, then `macro_detail` crops on the logo
and LED window.

## Lighting patterns observed

- **Source size:** almost always a source much larger than the product (softbox ≥ 2–4× product).
  Shadows are soft pools; terminators are gradual. Hard light appears only in gobo shots.
- **Direction:** key from above-front, slightly camera-left or right (≈30–45° azimuth,
  50–75° elevation). Fill is weak but present; dark shadows are rare except in low-key.
- **Edge definition:** thin bright edge lines on fillets come from rim/kicker strips behind or
  above (see #11 #50 #61 #65). This is the single biggest "expensive" cue.
- **Gradients:** curved surfaces show one long, smooth highlight ramp — achieved with
  rectangular strip/softbox reflections, never point lights or busy HDRIs.
- **Backgrounds:** seamless, with a gentle vertical falloff (brighter behind/above the product,
  darker toward the edges/foreground). No visible horizon.
- **Colour:** neutral white balance; warmth only in gobo/lifestyle images.

## Camera patterns observed

- Long lenses: 70–135 mm equivalent in nearly every studio image; perspective is flat and calm.
- Angles: 3/4 elevated (20–30°) dominates; near-eye-level low hero for monumental feel;
  straight front for technical/glossy-floor; top-down for flat lays; dutch tilt 10–20° for floating.
- Aspect: portrait (4:5, 3:4) is most common — Pinterest/Instagram framing. Default to 4:5.
- Depth of field: hero shots mostly sharp front-to-back (f/8–f/11 equivalents); macro crops use
  very shallow focus with a crisp leading edge.
- Composition: product centred with ample negative space, or deliberately cropped so it bleeds
  off the frame (macro). Thirds offsets with lens shift for text-space layouts.

## CMF patterns (colour, material, finish)

- Fine matte textured plastics (VDI 24–33), soft-touch, speckled/terrazzo recycled plastics
  (#14 #15 #89 #145 #202), knit fabric grilles (#43 #46 #105 #196), perforated grilles (#174 #178),
  vertical ribs/flutes (#51 #67 #69 #148–#151 #189), anodised/bead-blasted aluminium accents
  (#50 #72 #81 #160), knurled dials (#81 #87 #98), frosted translucent parts (#51 #106 #122),
  glowing LED rings/indicators (#4 #10 #85 #96 #134 #162), black glass displays.
- Palette: white, warm grey, greige, sage/mint, dusty blue, coral; one saturated accent
  (orange/red) on a small part (#41 #89 #97 #186).

## Motion references

- `#10` (video): top-down UI of eight white knobs on grey; LED dot travels with rotation, glow
  ring fades — soft high-key, orthographic, slow eased moves. → `led_pulse`, knob rotation keys,
  `top_down` shot.
- `#143` (video): hands-on demo of a modular mouse — real footage; useful for pacing (cuts every
  1–2 s, each shot one action).

## How to analyse a new reference

Run `bpr_reference.analyze(path)` for the measurable part (backdrop, fill, offset, contrast,
key side, shadow) and use the checklist below for the rest.

Write down: backdrop value/hue; key size & direction (shadow softness/position, highlight shape);
fill ratio (shadow side brightness); rim present?; lens (perspective, background compression);
camera height/angle; DOF; crop; materials. Then map to the nearest preset/shot and list the
deltas as parameter changes (e.g. `bg=`, `scale_lights(…, role="rim")`, `az/el/lens/fstop`).

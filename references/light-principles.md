# Light principles for product renders

Distilled from Richard Yot, *Light for Visual Artists* (2nd ed., Laurence King, 2020) and
translated into decisions for this skill: which light to move, which material value to change,
what to look for in a preview. The other reference files say *how* the rig and shaders work;
this one says *why* a render looks real or fake and what to do about it. Read it before the
first studio build of a session, when choosing a mood, and whenever a preview "looks CG" and the
False Color numbers are fine.

The book's own working order is the order of this file: light sources → shadows → how surfaces
reflect → colour → composition and mood. Each section ends with **Do** (decisions in Blender).

## 1. Every scene has three kinds of light

Even a single sun outdoors makes three sources: the small bright key (sun), a huge soft coloured
source (the sky) and bounce from the surroundings. A studio is the same: the softbox key, the
sweep and room acting as a large soft fill, and bounce between the product and the floor.

- **The terminator is the darkest band on a lit object**, darker than the shadow side further
  round. It sits between the key and the fill, gets neither fully, and is pushed darker still by
  contrast with the lit side. A render without a visible terminator band on curved parts reads
  as flat or "ambient-lit".
- **Surfaces close together light each other more** (bottom of the case near the floor is
  lighter than its middle). A bright floor under a product is a fill light, not just a backdrop.
- **Radiance (colour bleed).** Light reflected from a coloured surface carries its colour onto
  neighbours. It is weak in soft or dim light and only shows in strong light; between two
  surfaces of the same colour it compounds and saturates the colour.
- **High-key / low-key** are choices of tonal balance, not exposure accidents. High-key: mostly
  light tones, usually soft light, little detail in shadow, even the shadows are light (snow,
  fog). Low-key: mostly dark, high contrast, usually hard light; moody.
- **White balance is relative.** The eye adapts to the dominant light; a camera does not.
  Render neutral (6500 K in Blender is neutral) and let colour be a deliberate choice.
- **Three-point lighting is a 1940s workaround** for hard lights; contemporary product shots
  use large soft sources instead. A back light is a strong, recognisable effect: use it with
  intent, not on every shot.

**Do**
- On enclosures and curved bodies check that the terminator is visible as a soft dark band
  between lit and shadow side. If it is missing, the fill is too strong or the key too frontal:
  `scale_lights(0.6, "fill")` or move the key more lateral (az 45–70°).
- Treat the floor/sweep albedo as part of the lighting: a lighter floor lifts the underside and
  shadow side; a darker floor deepens them (negative fill) without touching the lights.
- Expect colour bleed on tone-on-tone sets and from bright coloured parts onto white ones; do
  not "fix" it, it is what makes the object sit in the scene. Remove it only if it reads as a
  stain (move the coloured part or lower the key).
- The rim's job on a product is a thin reflection line on a fillet or bevel. If a rim shows as a
  glowing halo across matte faces it is the dated three-point look: lower it, narrow it, or
  light-link it to the glossy/metal parts only.

## 2. Direction sets form and mood

| Key direction | What it does | Product use |
|---|---|---|
| Front (behind camera) | hides form shadows and texture; flat; soft front light flatters (hides blemishes) | flat documentation views; hiding moulding flaws; never alone on a hero |
| Side (raking) | strongest form and texture; prominent shadows; high contrast | `macro_detail` graze strip for VDI grain, ribs, embossed logos; low-key drama |
| 3/4 above (between front and side) | form + clean read — the studio default | `soft_highkey`, `pcb_clean`, hero keys at az 25–60°, el 45–65° |
| Back / rim | silhouettes, edge lines, drama; **reveals translucency** and fine edge texture | `dark_rim`; light pipes, diffusers, frosted windows, translucent covers |
| Top | most realistic for overcast; soft top light shows form well; hard top light hides recesses | `levitate`, flat-lays; avoid hard top light on products with recessed features |
| Below | unfamiliar, sinister | never for product unless the brief asks for unease |

Moving the light changes the perceived shape (a side-lit face looks narrower): judge proportions
of the product only with the final key.

**Do**
- To show surface texture, rake the light across it (graze 5–15°), never front it.
- To make a diffuser or translucent window glow, put a light *behind* it relative to the camera
  (or light the LED behind it); front light makes translucent plastic look like opaque paint.

## 3. Hard vs soft, near vs far

- **Source size relative to the subject, and its distance, set shadow softness.** Small or far
  → parallel rays, hard umbra with a thin penumbra. Large or near → rays overlap into the shadow,
  wide penumbra, soft shadow.
- **The penumbra grows with distance from the caster.** A shadow is crisp where the object
  touches the floor and softens as it recedes — even under a hard sun. A uniformly blurred shadow
  reads as fake.
- **Large sources make large, soft highlights; small sources make small, hard ones.** Overcast
  light (the whole sky as one source) gives broad soft reflections on gloss, saturated colour,
  low contrast and very soft shadows — the studio softbox look is an overcast day indoors.
- **Hard midday light bleaches colour** and gives harsh contrast; it is rarely flattering.
- **Falloff.** The sun shows no falloff; any near source does (inverse square). Near sources
  produce a hot spot and a gradient across surfaces and the floor. Indoors/studio, falloff is
  the main source of natural gradients. Even in uniform light keep some gradation across a
  surface — a flat even tone looks dead.
- **Every light casts its own shadow and makes its own highlight.** Several lights → several
  shadows radiating from each (near sources radiate, the sun's are parallel) and one highlight
  per light on every glossy surface.

**Do**
- Studio key area ≥ 2–4 × the product (`soft_highkey` 3 × 2 L) for the house look; shrink it
  or push it away only for a deliberately crisp, technical or dramatic shot.
- Check the contact shadow: sharp and darkest at the touch line, softening outward. If the whole
  shadow is equally soft, the source is too big for the brief or the product is floating.
- Count highlights on a glossy part: one per light the viewer should notice. A cluster of small
  highlights from the fill, rim and kicker reads as a busy reflection — remove or link away the
  extra lights rather than lowering them.
- Use falloff on purpose: bring a light closer for a stronger gradient across a long product,
  pull it away (and raise power) for an even field (documentation shots).

## 4. Shadows

- **Form shadow** = side of the object turned away from the key. **Cast shadow** = shadow thrown
  onto another surface. Form shadows are usually lighter than cast shadows, because the big
  bright floor fills the form side while the small object hardly fills its own cast shadow.
- **Base / contact shadow.** Most objects have rounded bottom edges, so a sliver of floor under
  them sees almost nothing: in diffuse light this contact line is often the darkest value in the
  whole image and is what grounds the object.
- **Occlusion.** Where surfaces approach each other, less of the environment reaches them and
  they darken (seams, gaps between keys, inside corners, under a connector). In soft light this
  is the main way form is read.
- **Shadows are never empty black.** They are lit by fill, which is usually soft and coloured by
  its source (blue sky, a coloured wall). Inside a shadow, colours are muted and homogenised.
- **Grey shadows look dead.** Darkening a colour by adding black is the classic mistake; the
  shadow side should carry the fill's colour and the material's own colour.
- **Translucent materials have lighter, more saturated shadows** (light emerges from inside):
  skin, wax, marble, milky plastic, silicone, leaves. Translucent or coloured transparent objects
  cast tinted, fainter shadows.
- Mirrors and clear glass take no cast shadow and show no form shadow: shadows exist only on
  diffuse surfaces.
- Strong coloured light makes the eye invent a complementary tint in neutral shadows (Count
  Rumford's observation). "Warm light, cool shadows" is true outdoors for a physical reason
  (yellow sun, blue sky); do not apply it as a rule.

**Do**
- Never composite an ambient-occlusion pass on top of Cycles (Cycles already traces it; a
  multiplied AO pass doubles the darkening and looks dirty). Instead make sure the geometry
  allows occlusion: real gaps at parting lines and between parts, a floor that actually touches
  the product, bevels on bottom edges.
- On a `levitate` shot the shadow must get lighter and softer with height; a crisp dark shadow
  under a floating product contradicts the float.
- Shadow colour comes from the fill and the environment: in a neutral studio, shadows keep the
  same saturation as the lit side (only darker). If shadows look grey and lifeless, check that
  coloured parts are not being desaturated by a grey world or a grey floor, and that SSS is on
  for translucent plastics/silicone.
- A shadow-catcher floor (`floor="shadow_catcher"`) still needs the contact shadow; verify it
  on a composite over the final background, not on transparency.

## 5. How surfaces tell us what they are

There are only four ways a surface responds to light: **diffuse reflection**, **specular
(direct) reflection**, **transmission** (transparent or translucent) and **emission**.

- Diffuse reflection carries *volume and local colour*; it looks almost the same from any
  viewpoint. Specular reflection carries *the environment*; it changes with every camera move.
  The form of a mirror sphere is read only from the distortion of its reflection.
- Polished, mirror-like surfaces are rare in nature (water, waxy leaves); they are a sign of
  man-made objects. Large uninterrupted specular areas say "metal and glass".
- **Edges.** Classified hard, firm, soft and lost. The hardness of the light/shadow transition
  describes the hardness of the edge or the curvature of the surface: the softer the
  transition, the gentler the curve. A range of edges is needed; a uniform soft edge everywhere
  looks fuzzy.
- **Nothing man-made has a perfectly sharp edge.** A slightly rounded edge catches a highlight;
  this single line is one of the strongest realism cues (cube and key examples in the book).
- **Pristine looks fake** at close range: a little wear, dust or roughness variation adds the
  last layer of believability. Imperfections are not universal — do not apply a formula.
- **Tone, not colour, conveys form.** Work order: big masses (diffuse), then reflections and
  highlights, then details and texture.

**Do**
- Bevel every visible CAD edge (Bevel node or modifier; radius in proportion to the part:
  ~0.2–0.5 mm on moulded edges, smaller on machined metal). Check in the preview that box-like
  parts show a thin highlight line on the edges facing the key or rim.
- Close-ups (`macro`, `crop_edge`) may carry subtle imperfections: roughness variation, a faint
  scuff on a metal edge, slight dust on a dark part. Catalogue/hero and documentation shots stay
  clean unless the user asks.

## 6. Diffuse surfaces

- Diffuse (matte) reflection is a property of non-metals (dielectrics) at the atomic level, not
  only of roughness: a smooth plate is still mostly diffuse.
- **The environment changes the object.** The same white box is brighter in a light room, dimmer
  in a dark room and tinted in a coloured room. A light or dark sweep changes the product's
  values and colour, not only the background.
- **Wet or varnished diffuse surfaces get darker and glossier** (water fills the micro-roughness:
  less scattered light, sharper highlights). Metals barely change when wet.
- **Fuzzy surfaces** (suede, velvet, knit, rose petals) scatter light in their fibres and get a
  soft sheen along edges and grazing angles.
- Natural materials vary in local colour; manufactured ones are uniform by design, until wear
  introduces variation.

**Do**
- When the user switches light ↔ dark theme, re-check the product, not just the backdrop: a dark
  set darkens and cools the shadow side of a white enclosure. `calibrate_look` handles exposure;
  look at the shadow side yourself.
- Fabric grilles and soft-touch coatings need Sheen (the library's `fabric_knit` and
  `soft_touch` have it); without it they read as matte plastic.
- A "wet look" or lacquered part: darker base colour + lower roughness, never only lower
  roughness.

## 7. Specular reflection

- **Dielectrics reflect about 4 % at normal incidence** (3–8 %, set by the IOR; 1.5 → 4 %); the
  rest of what you see is diffuse. **Metals reflect 50–90 %** (chrome ≈ 50 %, stainless ≈ 60 %,
  silver and aluminium up to 90 %) and have **no diffuse component at all**.
- Polishing a dielectric never makes it reflect like metal; roughening a metal blurs its
  reflection but never makes it diffuse. You can have a blurred specular, never a sharp diffuse.
- **Non-metal specular is always neutral** (white, reflecting the scene's colours); only metals
  tint their reflections (gold and copper strongly, nickel and titanium slightly).
- **Fresnel.** Every smooth surface approaches 100 % reflection at grazing angles; much more
  visible on dielectrics because they start at 4 %.
- On non-metals only the brightest things in the environment show in the reflection — usually
  the light sources. **Contrast hides weaker reflections**: a bright small light overwhelms the
  broad sky reflection that is still physically there.
- **Flat surfaces reflect a narrow slice of the environment; curved surfaces reflect almost all
  of it**, distorted along the form (curving round a sphere, stretched along a cylinder,
  pinched at a cone). Bevels and fillets see a wide range of angles, so they almost always catch
  a bright source.
- **Rough or broken surfaces** split the reflection into many small ones (sea, cast iron,
  fabric threads); **anisotropic** surfaces (brushed, machined, spun) stretch highlights
  perpendicular to the grooves.
- **Dark surfaces are defined by their specular reflection**, light surfaces by their diffuse
  shading. The same specular level looks stronger on black than on white.
- **Wear changes gloss** both ways: walked-on stone polishes, chipped paint reveals shiny metal,
  scratches and grime dull a finish.

**Do**
- Plastics: IOR 1.45–1.55, Specular Tint left white (the 4.x/5.x default; it is a colour
  input). Never colour a plastic's specular.
  Metals: Metallic 1, colour goes into Base Color (it *is* the specular colour); no diffuse
  colour to tune.
- A flat glossy face (solder mask, display glass, piano-black top) shows a light only when the
  light sits exactly in its mirror direction — that is why the glare guard exists and why such
  faces need a deliberately placed strip/card to draw a gradient, not more power.
- **Black and dark glossy parts** (black enclosures, IC packages, displays when off, dark
  anodising) only read through reflections: give them a strip or card in their mirror direction
  (`add_metal_cards` for metals; the same idea, a light-linked card, for a dark glossy plastic).
  More key light just makes them grey.
- **White parts** read through shading, not reflection: control the light/shadow ratio and the
  terminator; reflection cards do little.
- Brushed aluminium needs the brush direction to match the part's machining (`brush=
  "radial_y"` straight, `"radial_z"` spun); a wrong direction is immediately noticed.
- Expect one highlight per visible light on glossy parts; design the rig so those highlights
  fall on bevels and curves (they explain the shape) and stay off large flat faces.

## 8. Transparency and translucency

- Transparent solids/liquids reflect a little (glass ≈ 4 %, rising at grazing angles) and
  refract the rest. **A transparent object is visible only through its reflections and
  refractions** — in a featureless environment glass disappears.
- **Refraction is strongest at the edges** and at internal boundaries (bubbles); a curved
  transparent object refracts a much larger part of the environment, often inverted (drops).
- **Thickness shows tint**: the slight green of window glass appears along its edges where the
  light path is long.
- **Dispersion** gives coloured fringes in bright areas of thick glass; **caustics** are light
  focused by curved transmissive or reflective surfaces into bright patterns on nearby surfaces.
- **Translucent materials scatter** light inside: no clear refraction, no caustics, lighter and
  more saturated shadows, a glow when back-lit. Frosted surfaces (rough skin, clear core) blur
  reflection and refraction equally.

**Do**
- Display glass, lenses and clear windows need **contrast in the environment**: a dark card or
  flag beside/behind the product gives the glass a dark edge line; a bright strip gives it a
  light edge line. On a featureless white sweep add at least one black card: a plane with a
  black matte material, Ray Visibility → Camera off, so the glass reflects and refracts it
  while the camera never sees it.
- Thick clear acrylic or PC: add a faint absorption tint (Volume Absorption or a slightly tinted
  transmission) so edges darken/tint with path length.
- Caustics: Cycles' caustics are off/limited by default; for a hero shot of a clear lens or
  light guide on a surface, enable caustics (and shadow caustics on the receiver) or accept the
  missing light pattern knowingly.
- Light pipes, diffusers, milky covers: translucent (`translucent_plastic`, SSS/transmission),
  lit from behind or by the LED. Their shadow and shadow side must stay luminous and coloured.

## 9. Colour

- **Value > saturation > hue** in importance. Value describes form (a greyscale image reads
  perfectly; an image with hue but no value is unreadable); saturation tells space and distance;
  hue is the most subjective and can take great liberties.
- **Colour is most saturated in the mid-tones.** Highlights and shadows both lose saturation.
  Keep coloured parts in the mid-tones if their colour matters (also AgX's shoulder desaturates
  highlights — the same principle in the view transform).
- **Reflected light is less saturated than emitted light.** Intense saturation is rare on
  reflective surfaces; light sources, skies, LEDs and back-lit translucent material can be very
  saturated.
- **Shadow saturation follows the fill colour.** Neutral studio fill → shadows as saturated as
  the lights; coloured fill complementary to the object → desaturated, darker shadows; fill the
  same colour as the object → more saturated shadows.
- **Perception is relative** (Adelson's checker, simultaneous contrast): a surround tints a
  neutral grey towards its complement. A backdrop colour shifts how the product's colour reads.
- **A strongly coloured light unifies a scene** (sunset) and hides local colour differences;
  neutral diffuse light shows them best.
- **Incandescence follows temperature**: a glowing emitter is hottest (white/blue-white) in the
  core and cooler (redder, more saturated) at the edge. Tungsten ≈ 3200 K, daylight ≈ 5600 K;
  fluorescent and LED sources can sit off the black-body line (green/magenta casts).
- Real colour always varies: **hue variation** (material, wear) and **luminosity variation**
  (gradients from falloff, turning forms, bounce).

**Do**
- Judge a preview in greyscale first (snippet below). If the product does not read in grey, no
  colour change will rescue it.
- For products whose colour sells them (colourways), use soft neutral light and keep the
  coloured faces in the mid-tones; avoid coloured fill unless it is the product's own hue
  (tone-on-tone).
- An LED's emitter: white-hot core, saturated colour at the edge and in the glow (the
  compositor glow from the Emission pass provides the halo; the emission colour should be the
  LED's saturated hue so the core clips to near-white naturally).
- A tinted backdrop (tone-on-tone) intentionally shifts perceived colour: compare the product
  against a neutral version once before delivering colour-critical images.

## 10. Value structure in a product shot

The book's landscape rule — sky brightest, ground next, vertical trees darkest, because of how
much each plane faces the main source — applies to a product under an overhead key:

1. faces turned to the key (top, top bevels) brightest;
2. front faces next;
3. faces turned away (sides opposite the key, underside) darkest, with the contact line the
   darkest of all.

Breaking this hierarchy reads as wrong unless the material explains it (a dark top panel,
a glossy face reflecting the dark room).

**Do**
- Check the three planes in the greyscale preview of every hero shot: top > front > far side
  with clear steps. Equal values on two planes = flat; fix with key elevation/azimuth or fill.

## 11. Composition and staging

The one rule of creative lighting: **art is not physics**. Lights exist to direct attention
and set the mood; audiences accept unmotivated lights as long as nothing clashes obviously.

- **The eye goes to the highest contrast.** Put the lightest light and the darkest dark next to
  each other at the focal point (the product, or the feature a detail shot is about) and keep
  contrast lower elsewhere. Hard, high-contrast edges attract; soft and lost edges recede.
- **Lost edges are allowed** where the subject is not important (the far side of a dark product
  merging into a dark sweep) — the eye completes the form.
- **Edge contrast can be exaggerated** (the eye already does it): a wide, very subtle local
  contrast boost around the product edges adds punch.
- **Back light isolates** the subject in silhouette and is often combined with a spot on the
  important part.
- **Value distribution as an abstract design.** Squint at the frame: blocks of tone should each
  occupy their own space; overlapping shapes should overlap clearly, never with edges nearly
  touching (tangents) — near-tangents make shapes read ambiguously.
- **Plan with thumbnails** before committing to a long render.

**Do**
- Hero: the product's brightest highlight and darkest contact/terminator should be near each
  other on the product, with the backdrop staying mid-contrast (that is why the backdrop has a
  gradient and never pure white or black). On a dark set the `BG_pool` sits behind the product
  so its silhouette is darkest-against-lightest.
- Detail crops: the feature named in `focus=` carries the highest local contrast (graze light,
  edge highlight); the rest may fall to soft/lost edges and defocus.
- Exploded views and colourway rows: parts either overlap clearly or have a clear gap; no part
  edge nearly touching another part or the frame edge.
- Look at a 128 px thumbnail of every hero preview: the product must still be the first thing
  the eye finds.
- An optional finish for hero shots: a very low-strength, wide-radius local-contrast/unsharp
  pass in the compositor. Keep it invisible as a halo; never on documentation views.

## 12. Mood

Five dials set the mood: **overall key (bright/dark), light colour, direction, quality (hard/
soft) and familiarity**. Flat, even, diffuse light is neutral — right when the subject itself
is paramount (product catalogue, portrait). The further the light departs from the everyday,
the stronger the emotional effect.

| Brief words | Dials | Preset direction |
|---|---|---|
| clean, friendly, consumer, premium-soft | bright, neutral, soft, 3/4 above | `soft_highkey`, `tone_on_tone`, `levitate` |
| technical, precise, datasheet | even, neutral, soft-to-medium, little drama, sharp | `pcb_clean`, ortho documentation shots, no DOF |
| high-tech, powerful, "pro", gaming | dark, cool or neutral, hard edges, rims, glossy reflections, many small lights | `dark_rim`, `pcb_hero`; lit LEDs + compositor `vivid` |
| warm, lifestyle, home | warm key (4300–5000 K), soft, window light, cooler fill | `window_gobo` |
| mysterious, launch teaser | very low key, back light, silhouette + one spot on a feature | `dark_rim` with key off/low, rim + spot |
| organic, natural, eco | soft natural light, matte materials, no hard reflections | `soft_highkey` with matte finishes, low gloss |

Visual "worlds" carry meaning through materials as much as light: hard, glossy, reflective
surfaces with many small lights read as technological and cold; soft, matte, organic forms in
natural light read as welcoming.

**Do**
- When the user describes a mood rather than a look, map it with the table, say which dials
  you set, and offer one variation (e.g. the same shot in the other theme).
- Light alone can tell time and context (Monet's series): for a campaign offer the same
  camera under two or three lighting schemes rather than new angles.

## Render critique (use on every hero/detail preview)

Run this after `calibrate_look` and `exposure_check` pass — the numbers catch glare and crushed
shadows; this list catches what still looks CG. Items 1 and 2 are measured by
`bpr_render.form_check(path, scene=sc)` (run by the look-dev phase on every shot scene):

| Metric | What it compares | Pass | Typical fix when it fails |
|---|---|---|---|
| `modelling` | per object: median luminance of faces turned to the key (n·L > 0.55) / the terminator band (\|n·L\| < 0.15), from real normals by ray casting; pooled by pixel count so part albedos cancel | ≥ 1.30 | `scale_lights(0.6, "fill")`, key more lateral, darker floor on the shadow side |
| `planes` | top (n·z > 0.75) and key-side faces vs far-side faces | each ≥ 1.08 × far side | raise key elevation, reduce fill |
| `contact` | p10 of the floor just outside the lower silhouette / backdrop median | ≤ 0.80 (skipped when the product floats > 0.03 L) | lower floor/backdrop fill near the base, smaller or farther key, check the base touches the floor |
| `terminator_vs_shadow` | terminator band / shadow side | informative: ≤ 1.0 is what the eye expects | — |
| `range` | product p95 / p5 | ≥ 1.25 | more key/fill ratio |

Calibrated on a sphere + cube under `soft_highkey` / `hero_34`: default build modelling 1.54,
contact 0.61 (pass); fill × 6 → 1.21 and planes flat (fail); key at the camera → 0.63; flat
ambient world → 1.00 and contact 1.00. It writes `<view>_grey.png`; look at it.

1. **Greyscale/squint test** — does the product read in grey with a clear light side, terminator
   and shadow side? Top > front > far side?
2. **Contact** — is the darkest value the contact line / base shadow? Is the cast shadow crisp
   at contact and softer away from it? (floating: lighter and softer with height)
3. **Shadow life** — shadows coloured by fill/material, not grey; translucent parts luminous in
   shadow.
4. **Highlights** — one per intended light, shaped like the source, sitting on bevels and
   curves; none sheeting across flat faces; every hard CAD edge shows a thin highlight.
5. **Materials** — metals reflect something (no flat grey/black paint); plastics have white,
   not tinted, speculars; dark glossy parts are defined by reflections, white parts by
   shading; glass has dark and light edge lines.
6. **Focus** — highest contrast and hardest edges at the focal point; backdrop gradient
   supports, never competes; thumbnail test passes.
7. **Edges** — a mix of hard, soft and lost; no near-tangent overlaps.
8. **Colour** — key colours in the mid-tones and saturated; LEDs white-hot in the core and
   saturated at the edge.

`form_check` writes the greyscale preview for you; for any other PNG, inside Blender:

```python
import bpy, numpy as np
def grey_preview(src, dst):          # src: an 8-bit PNG preview (values are display-referred)
    img = bpy.data.images.load(src, check_existing=False)
    w, h = img.size
    px = np.empty(w * h * 4, np.float32); img.pixels.foreach_get(px)
    px = px.reshape(-1, 4)
    y = 0.2126 * px[:, 0] + 0.7152 * px[:, 1] + 0.0722 * px[:, 2]   # display-referred luma
    out = bpy.data.images.new("bpr_grey", w, h)
    out.pixels.foreach_set(np.column_stack([y, y, y, np.ones_like(y)]).ravel())
    out.filepath_raw, out.file_format = dst, "PNG"; out.save()
    bpy.data.images.remove(img); bpy.data.images.remove(out)
```

(Analogy: the greyscale view is the DC operating point of the image — get the bias right and the
colour "signal" rides on it; colour cannot fix a wrong operating point.)

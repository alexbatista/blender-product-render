# Materials (enclosures, components, CMF)

All shaders live in `scripts/bpr_materials.py`, use Object coordinates in metres (requires
unit-scale objects — run `bpr_normalize` first) and include a Bevel node for CAD edges.

## Before shading: normals

Run `bpr_normals.fix_normals("ENCLOSURE")` (or `report_normals()` first to see what would
change). Inverted bodies are invisible in Workbench but break SSS (white plastic turns dark),
transmission (light pipes/windows), coat and bevel. On the Florence case one body had 472
faces wound inward.

## Ask before shading an enclosure

1. **Process** — injection-moulded (VDI texture), FDM print (layer lines), SLA resin, machined
   metal? CAD appearance names never say it and the look changes completely. Florence: present
   it as injection-moulded (VDI 30) by default (Alex's decision), but switch to FDM
   (`process="fdm"`) whenever the user asks for a printed look in that job.
2. **Colour/finish per part** — the CAD colours are placeholders more often than not.
3. **Light pipes/windows** — should LEDs glow, and in what colour?

## Library

| Function | Use | Key parameters |
|---|---|---|
| `plastic(name, color, finish)` | moulded ABS/PC/PP housings | `finish`: polished, glossy, satin, bead_blast, vdi12…vdi45; `speckle` 0–1 recycled/terrazzo flecks; `sss` auto by value |
| `soft_touch` | rubberised coatings | sheen + wide highlight |
| `silicone` | straps, keypads, seals | SSS 3 mm |
| `rubber` | feet, TPU bumpers | rough 0.8 |
| `fdm_print(…, layer_h_mm, line_w_mm, axis)` | FDM parts | bead-profile layer lines on walls, diagonal infill lines on faces normal to `axis` |
| `resin_sla` | SLA prints | satin + SSS |
| `translucent_plastic(…, frost, led_color, led_strength)` | diffusers, light pipes, windows | transmission 0.92, emission for glow |
| `glass`, `display_glass` | lenses, screens (off) | coat for mirror glass |
| `fabric_knit` | speaker grilles | crossed wave bump + sheen |
| `paint(…, gloss)` | painted metal | coat |
| `metal(name, kind, finish, anodize, brush)` | aluminium, steel, stainless, chrome, brass, copper, gold, nickel, titanium, tin, silver | finish: polished/satin/bead_blast/brushed/cast; `anodize` tint; `brush` radial_y (straight, along X on top faces) or radial_z (spun) |
| `component_material(family)` | PCB component bodies | see pcb.md |

### VDI 3400 mould textures

| Grade | Ra (µm) | Roughness used | Crater size | Typical use |
|---|---|---|---|---|
| polished / glossy | <0.05 | 0.08 / 0.14 | — | piano-black trims, lenses |
| satin, VDI 12–18 | 0.4–0.8 | 0.25–0.34 | 30–40 µm | consumer electronics "smooth matte" |
| VDI 24–27 | 1.6–2.2 | 0.42–0.47 | 55–65 µm | most housings (IC packages too) |
| VDI 30–33 | 3.2–4.5 | 0.52–0.57 | 80–100 µm | default matte enclosure |
| VDI 36–45 | 6.3–18 | 0.62–0.74 | 130–260 µm | rugged/industrial, grips |

Roughness is a perceptual mapping (highlight width under a softbox), grain is a Voronoi crater
bump with distance ≈ 4·Ra. The texture only resolves in macro shots — at hero distance it shows
as highlight breadth, which is why the roughness value matters more than the bump.

### Ceramic component bodies (MLCC)

MLCC bodies are sintered ceramic (BaTiO3-type dielectric under a thin ceramic cover layer):
unglazed, matte, and slightly translucent. Light enters the grain structure and comes back out
within a few tenths of a millimetre, so the edges and corners of the body read softer and a
little lighter than paint would — visible in any macro photo of a 0603/0805 — while the body
never looks waxy. `bpr_library.ceramic_body(mat)` gives the library's `cmp:ceramic_tan` and
`cmp:mlcc_gray` (and the fallback builder) that look:

| Parameter | Value | Why |
|---|---|---|
| Subsurface | Random Walk, weight 0.8 | most light is scattered, not reflected at the surface |
| Subsurface Scale | 0.25 mm | parts are 0.3–1.25 mm thick: the light must die out inside them; a 2 mm scale with a low weight shows nothing |
| Radius ratio | 1, 0.75, 0.5 | warm glow; a stronger red bias turns the tan pink on the edges |
| Roughness | 0.50–0.62 (noise-driven) | unglazed ceramic has no specular hotspot |

Base colour, bump and bevel stay as tuned. Terminations are separate metal objects, so the glow
stops at them like in the photo. Tantalum and resistor bodies are moulded epoxy/overcoat and stay
opaque.

### Matte tin (terminations, leads, pins)

Component terminations and leads are plated with matte tin (the standard RoHS finish: a few µm
of Sn over a nickel barrier). Its crystals diffuse the reflection, so up close it reads light
grey and granular with a broad soft sheen; a smooth metal at roughness 0.25 mirrors the
softboxes like chrome. `bpr_library.matte_tin(mat)` (applied to `cmp:metal_tin` by `build()` and
by the fallback builder): base 0.66 grey, roughness 0.50–0.66 driven by ~0.12 mm noise (mottled
sheen), Voronoi grain bump of ~35 µm cells (the speckle seen in macro photos).

### Why SSS on light plastics

White/pastel ABS/PC scatter light a few mm under the surface; the terminator becomes soft and
edges glow slightly. Without it white plastic looks like painted plaster. `plastic()` sets SSS
0.12 for light colours, 0.05 mid, 0 dark.

### Why the Bevel node

CAD tessellation produces mathematically sharp edges; real parts have 0.2–1 mm radii that catch
a thin highlight — the cue that separates "product photo" from "CAD screenshot". Geometry bevel
modifiers break on triangulated CAD meshes, so the shader Bevel (Cycles only, 8 samples) is used:
0.3 mm housings, 0.05 mm components, 0.2 mm metal. Raise to 0.5–0.8 mm for soft consumer shapes;
set `bevel_mm=0` when the model already has modelled fillets and you need speed.

## Part names

`bpr_import.name_parts()` guesses HOUSING / COVER / SHELL / WINDOW / INLAY (sub-0.6 mm flat
parts: logo letters, icons, labels) / SCREW / METAL / PART from size and material. It cannot
know function — show the table and rename (FRONT_PLATE, LED_DIFFUSER_01, GLAND_L…) with the
user or from the orientation sheet. Logo inlays in satin steel almost vanish against white
plastic under soft light, so `assign_from_source_names` gives `INLAY_*` parts a dark ink by
default (`inlay="#hex"` for another ink colour, `inlay="source"` to keep the CAD metal).

## CAD appearance → library (`assign_from_source_names`)

Keyword rules on the source material name (Fusion: `Plastic - Matte (White)`,
`Plastic - Translucent Matte (Gray)`, `Steel - Satin`, `Aluminum - Anodized Rough (Blue)` …):
translucent/frosted → translucent_plastic; transparent/clear/glass → glass; rubber/TPU → rubber;
silicone; PLA/PETG/FDM/ASA (whole word) → fdm_print; anodized → anodised aluminium; aluminum
(brushed/polished/bead) ; stainless; steel/metal/zinc (satin/polished); chrome/brass/copper/gold/
nickel/titanium; paint/powder → paint; glossy/polished → glossy plastic; soft → soft_touch;
textured/rough → VDI36; other plastic → VDI30. `process="fdm"` turns every plastic into
`fdm_print`; `overrides={src_name: Material or callable(color)}` for anything else. Show the
returned table to the user.

## CMF tips from the reference set

- One accent colour on a small functional part (button, tab, LED ring) over a neutral body.
- Match backdrop to body for tone-on-tone; keep accent saturated.
- Speckled recycled plastic reads premium-eco: density 0.3–0.6, flecks darker than body.
- Two-material housings: matte body + satin or polished trim line (#11 #50 #65).
- Emissive LEDs: keep strength low (2–6) and add a frosted diffuser; overblown LEDs read as CG.

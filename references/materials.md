# Materials (enclosures, components, CMF)

All shaders live in `scripts/bpr_materials.py`, use Object coordinates in metres (requires
unit-scale objects — run `bpr_normalize` first) and include a Bevel node for CAD edges.

## Before shading: normals

Run `bpr_normals.fix_normals("ENCLOSURE")` (or `report_normals()` first to see what would
change). Inverted bodies are invisible in Workbench but break SSS (white plastic turns dark),
transmission (light pipes/windows), coat and bevel. On a test enclosure one body had 472
faces wound inward.

## Ask before shading an enclosure

1. **Process** — injection-moulded (VDI texture), FDM print (layer lines), SLA resin, machined
   metal? CAD appearance names never say it and the look changes completely. Default: present
   it as injection-moulded (VDI 30), but switch to FDM
   (`process="fdm"`) whenever the user asks for a printed look in that job.
2. **Colour/finish per part** — the CAD colours are placeholders more often than not.
3. **Light pipes/windows** — should LEDs glow, and in what colour?

## Physical rules every shader here follows

(From *Light for Visual Artists*, ch. 6–9; the reasons are in `references/light-principles.md`.)

- **Dielectrics** (plastics, paint, mask, glass, rubber): ~4 % specular at normal incidence
  (IOR 1.45–1.55), everything else diffuse; specular is **never tinted** (Specular Tint stays white).
  Polishing changes sharpness, not strength.
- **Metals**: Metallic 1, no diffuse at all; Base Color is the specular colour (gold, copper
  strongly tinted; nickel, titanium slightly; steel, aluminium, silver near neutral). Roughness
  blurs the reflection but never makes it diffuse.
- **Fresnel** stays physical: every smooth surface goes to ~100 % reflection at grazing angles.
  Where a shader mixes layers with a Fresnel node (the solder-mask gloss coat) it uses the real
  IOR (1.55); no artistic facing/edge-tint tricks.
- **Edges catch light**: keep the Bevel node / modifier on every visible CAD edge.
- **Wet / lacquered look** = darker base colour *and* lower roughness, never roughness alone.
- **Translucent** plastics, silicone and resin need SSS or transmission so their shadow side
  stays luminous and saturated; **clear** parts get their look from the environment (black
  card for edge lines, faint absorption tint for thick parts).
- **Fuzzy/soft surfaces** (knit, soft-touch, suede) get Sheen.
- **Imperfections** (roughness variation, faint scuffs, dust) only for macro/detail shots, and
  only lightly: pristine looks fake up close, dirty looks neglected at catalogue size.

## Library

| Function | Use | Key parameters |
|---|---|---|
| `plastic(name, color, finish)` | moulded ABS/PC/PP housings | `finish`: polished, glossy, satin, bead_blast, any VDI 3400 grade vdi0…vdi45; `speckle` 0–1 recycled/terrazzo flecks; `sss` auto by value |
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

VDI 3400 grades the spark-eroded (EDM) mould texture by its roughness: **Ra = 0.1 µm ·
10^(VDI/20)** — the grade is 20·log10(Ra / 0.1 µm), like a dB scale, so every +6 grades
doubles Ra. The norm runs from VDI 0 (Ra 0.10 µm) to VDI 45 (Ra 18 µm); mould makers ship
the 12 standard plaques VDI 12, 15, 18 … 45 (Plastopia VDI 3400 chart,
https://www.plastopialtd.com/vdi-3400/). `plastic(finish="vdiN")` accepts any N in 0–45:
the plaques below are calibrated, other grades are interpolated in log(Ra)
(`bpr_materials.vdi_params`). The library holds white and black ABS on every standard plaque.

| VDI | Ra (µm) | Rz | SPI ≈ | Mold-Tech ≈ | Draft ABS/PC/PA (°) | Roughness used | Crater |
|---|---|---|---|---|---|---|---|
| 0–11 | 0.10–0.35 | — | A3–C1 | — | — | 0.18–0.27 | 18–29 µm |
| 12 | 0.40 | 1.5 | C1 | — | 0.5 / 1.0 / 0 | 0.28 | 30 µm |
| 15 | 0.56 | 2.4 | C2 | — | 0.5 / 1.0 / 0.5 | 0.31 | 35 µm |
| 18 | 0.80 | 3.3 | D1 | K 9000G | 0.5 / 1.0 / 0.5 | 0.34 | 40 µm |
| 21 | 1.12 | 4.7 | D2 | K 9070G | 0.5 / 1.0 / 0.5 | 0.38 | 47 µm |
| 24 | 1.60 | 6.5 | D2 | K 7000G | 1.0 / 1.5 / 0.5 | 0.42 | 55 µm |
| 27 | 2.24 | 10.5 | D2 | K 7050G | 1.5 / 2.0 / 1.0 | 0.47 | 65 µm |
| 30 | 3.15 | 12.5 | D3 | K 5000G | 2.0 / 2.0 / 1.5 | 0.52 | 80 µm |
| 33 | 4.50 | 17.5 | D3 | K 2400G | 2.5 / 3.0 / 2.0 | 0.57 | 100 µm |
| 36 | 6.30 | 24 | D3 | MT 2260 | 3.0 / 4.0 / 2.5 | 0.62 | 130 µm |
| 39 | 9.00 | 34 | D3 | MT 1055 | 4.0 / 5.0 / 3.0 | 0.66 | 160 µm |
| 42 | 12.5 | 48 | D3 | MT 1013 | 5.0 / 6.0 / 4.0 | 0.70 | 200 µm |
| 45 | 18.0 | 69 | D3 | — | 6.0 / 7.0 / 5.0 | 0.74 | 260 µm |

Typical use: VDI 12–18 consumer "smooth matte"; 21–27 most housings (IC packages ≈ 24);
30–33 the default matte enclosure (default: 30); 36–45 rugged/industrial and grip zones.
Coarser grades need more draft (last-but-two column) — worth telling the user when a CAD
part has little draft and asks for VDI 36+. polished / glossy (SPI A, Ra < 0.05 µm) remain
separate finishes (roughness 0.08 / 0.14).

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

### Reflowed lead-free solder (joints, fillets)

SAC305 (Sn96.5 Ag3.0 Cu0.5) solidifies over a few degrees: tin dendrites grow first and Ag3Sn /
Cu6Sn5 platelets fill the gaps, so a good lead-free joint is satin and finely grainy, not the
mirror of eutectic SnPb (IPC-A-610 accepts the dull, grainy look). At roughness 0.2 every fillet
mirrors the softboxes like a ball bearing and draws the eye away from the parts.
`bpr_library.satin_solder(mat)` (applied to `pcb_solder` by `build()` and by
`bpr_pcb.solder_material()`): base 0.72 grey, a little darker and warmer than the tin plating
beside it; roughness 0.30–0.44 driven by ~0.15 mm noise (patchy sheen along one fillet); a
weak noise ripple at ~0.25 mm (cooling undulation of the meniscus) chained into a Voronoi grain
bump of ~25 µm cells (dendrite texture, visible in macro shots at full resolution). Override any
value with keyword arguments, e.g. `satin_solder(m, roughness=(0.25, 0.38))` for a brighter
no-clean finish.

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

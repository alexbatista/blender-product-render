# PCB rendering

## Physical layer model (what the shaders imitate)

| Layer | Real thickness | Look | Material in bpr_pcb |
|---|---|---|---|
| FR4 core | 0.8–1.6 mm | translucent yellow-green epoxy/glass; edge shows weave striations | `PCB_FR4` (SSS + 180 µm striation) |
| Copper | 18–70 µm (1 oz = 35 µm) | under mask: micro-etched, darker, rough | `PCB_Copper_UnderMask` |
| Solder mask (LPI) | 10–30 µm over copper | pigmented, semi-translucent film; glossy/satin/matte | `PCB_Mask_<colour>_<finish>` |
| Surface finish | ENIG 3–6 µm Ni + 0.05 µm Au; HASL uneven 1–40 µm | ENIG satin gold, HASL lumpy bright tin, OSP copper | `PCB_Finish_<finish>` |
| Silkscreen | 10–25 µm ink | matte white epoxy, slightly raised | `PCB_Silk_<colour>` |
| Solder joints | fillet 0.05–0.4 mm | satin, finely grainy SAC alloy (not a mirror), concave meniscus | `PCB_Solder` (`satin_solder`) |

Why traces show through mask: the film transmits part of the light diffusely. Over copper
(bright) more comes back than over bare FR4 (dark), so traces read lighter/warmer. The mask
shader models this with *tinted translucency* + pigment diffuse + Fresnel gloss coat. A
Transparent BSDF is wrong: it shows copper as shiny metal through tinted glass.

Mask colours available (`MASK_COLORS`): green, dark_green, black, matte_black, blue, red,
white, purple, yellow; finishes glossy/satin/matte. Black and white masks are nearly opaque
(traces barely visible) — true to life. Finishes: ENIG, ENEPIG, HASL, IMMERSION_SILVER, OSP,
BARE_COPPER. Tented vias (covered by mask) are detected by ray-casting the mask and keep the
under-mask copper material; exposed vias get the finish.

## Exporter quirks

**Altium OBJ** (common path): thousands of objects named `Via`, `Track`, `Arc`,
`PolyRegion`, `Pad`, `TPn`, `FIDn`, `Net…`, `+VBUS`, `Silk`, `Core`, `Solder_Top/Bottom`
(= mask planes, zero thickness), `ComponentBody` with flat colours `mat_19…mat_53`. Units are
centimetres; the board arrives standing (thin axis Y) with the top side toward −Y. Component
bottoms sit on or a few µm under the mask/silk planes → z-fighting. `bpr_inspect` recognises it
(`source_guess = altium_obj`) and `bpr_normalize(kind="pcb")` fixes units/orientation.

**KiCad**: best path is pcb2blender (`.pcb3d`, File > Import) — it already ships a PCB shader
with real mask/silk/copper textures and solder; then skip classification and only do
normalise (often unnecessary), studio, camera. KiCad VRML/GLB exports are like Altium but with
`F.Cu/B.Cu`-style names; classification falls back to material names and geometry.

**Fusion Electronics**: export the 3D PCB as OBJ/FBX; behaves like a generic product; mask/silk
are often merged into one textured body — keep its image textures (components with image
materials are classified `keep`).

## Classification

`classify()` tags each object with `bpr_class` (CORE, MASK, SILK, COPPER, PAD, TESTPOINT,
FIDUCIAL, VIA, COMPONENT), `bpr_side` (T/B/THRU, from the board mid-plane) and, for components,
`bpr_family` from the flat EDA colour:

| Family | Typical EDA colour | Material |
|---|---|---|
| epoxy_black | black/very dark | IC mould compound, VDI24, no SSS |
| plastic_dark | dark grey | connector housings |
| plastic_natural | cream/beige, very light | JST-style nylon, SSS |
| plastic_white | neutral white | white plastic |
| ceramic_tan | tan/brown, mid value | MLCC bodies: matte sintered ceramic with short-range SSS (0.8 weight, 0.25 mm), see materials.md; terminations `metal_tin` = matte tin |
| metal_tin | light grey, *bluish* light grey | pins, terminations, leads |
| metal_nickel | (manual) | shield cans, USB shells |
| gold | saturated yellow/ochre | gold contacts |
| colored_plastic | anything saturated | keeps hue (LEDs, buttons, coloured connectors) |
| led_lens | name contains LED/lens | clear lens |

The table returned by `classify()` (`component_material_families`) should be shown to the user
when colours are ambiguous; override with `o["bpr_family"] = "metal_nickel"` before
`assign_materials`. The Quectel/SIM-type modules with image labels are preserved.

## Normals (run right after classify)

Altium OBJ bodies arrive with inconsistent triangle winding (on a test board ~3.6k of
4.6k objects, ~400k faces, including half of every core and pour). Cycles renders them, but the
mask's Fresnel/translucency, FR4 SSS and solder gloss evaluate from the wrong side. Run
`bpr_normals.fix_normals()` after `classify()` and `bpr_mesh.repair()`:

- Each object is analysed on a welded copy (faces that only touch by position become one body)
  and every body is oriented by **ray parity**: rays cast along and against sample normals count
  surface crossings (even looking out, odd looking in). When the samples of a body disagree
  (non-manifold body, inconsistent winding) the decision is taken face by face. Results map back
  face by face; the object's topology is not changed.
- Bodies the rays cannot decide — the zero-thickness mask and silk planes — fall back to the
  side tag (face away from the board) or, for closed shells, positive signed volume.
- The old shell-only rule (signed volume / "away from the centre") left unwelded bodies
  inverted: on a test board an RF module shield had 5 865 of 6 486 faces inside-out, LEDs and chip
  terminations were inverted, and 3.6 % of the faces seen from outside were back faces.
- `fix_normals(verify=True)` (default) audits the result with a 6-direction ray grid
  (`audit_normals()`, ≈86 000 rays, ~2 s), re-runs objects above 2 % back faces with denser
  sampling and returns the audit. Test board after the fix: 0.07 % back faces on parts, 0 % on
  the plates; ~11 s for the whole board (4 655 objects, 1 M faces). Report the audit share.

## Chip passives (`bpr_chips`)

Chip resistors, MLCCs and chip inductors/ferrite beads have fixed, well-known geometry, and
EDA exports get them wrong more often than any other part: the body box runs the full length
and buries the termination caps (a 0402 resistor body at ±0.45 mm of ±0.5 mm leaves only the
0.05 mm end faces in tin, so the part looks like a black bar with no pads), the caps are a
single face on each end, or the whole part is one colour. Face segmentation cannot recover a
cap that the body covers, so the geometry phase rebuilds every chip passive from its package:

| Size | L × W (mm) | Band (mm) |
|---|---|---|
| 01005 / 0201 / 0402 | 0.4×0.2 / 0.6×0.3 / 1.0×0.5 | 0.10 / 0.15 / 0.25 |
| 0603 / 0805 / 1206 | 1.6×0.8 / 2.0×1.25 / 3.2×1.6 | 0.30 / 0.40 / 0.50 |
| 1210 / 1812 / 2010 / 2512 | 3.2×2.5 / 4.5×3.2 / 5.0×2.5 / 6.35×3.2 | 0.50 / 0.60 / 0.60 / 0.60 |

- Recognition: kind from the name (`R`, `C`, `L`, `FB` + size, or a reference like `R12`) or
  the collection (Resistors / Capacitors / Inductors); size from the measured length and
  width (±15 % / ±25 %). A name that states the size wins over an off-standard CAD body
  (a 2.6 × 1.35 mm model on a 1206 footprint is rebuilt at its measured size with the 1206
  band). Inductors stop at 1206: larger ones are moulded power inductors with another shape.
  Parts with an LED/translucent material and all-metal objects are never rebuilt.
- Geometry: wrap-around caps (end face + band on top, bottom and sides) at the full W × T,
  edges rounded at 12 % of the smaller section; the body runs between the caps with a
  cross-section 2 % of W smaller, so the cap edge reads as a step, as on a real part. Size
  and bottom plane come from the CAD part, so pads, fillets and solder stay valid.
- Materials: resistor body `cmp:resistor_black` (thick-film overcoat), capacitor
  `cmp:ceramic_tan`, inductor `cmp:ferrite`, caps `cmp:metal_tin`; `bpr_family = keep` so the
  material pass leaves the two slots alone. Override with `rebuild(body={"C": "cmp:mlcc_gray"})`.
- On a 150 mm board (290 chips, 158 of them with buried or split caps) the step takes ~8 s.

## Merged component bodies (pins painted like the housing)

Altium/KiCad models often arrive as one mesh with one colour per component: a pin header whose
pins and bent SMD feet are welded into the housing, a box header whose pins are separate shells
but carry the housing colour, a wire-to-board connector with flat blades and rolled hold-down
tabs. Run after `classify()`, `bpr_mesh.repair()` and `bpr_normals.fix_normals()` — the
wall-thickness rays need welded meshes with outward normals (raw Altium winding is mixed):

```python
import bpr_parts as PT
rep = PT.find_merged()                        # candidates: object, metal faces, part kinds
PT.preview(name, r"...\check.png")           # metal red, plastic grey — look at every one
PT.split_metal(name, hint="pin_header")       # or PT.split_all(exclude=[...])
```

Shape rules (details in the module docstring): *bars* (both cross-section sides 0.08–0.9 mm,
opposite faces, ≥ 3× longer than wide, repeated or reaching the board), *bent sheet* (walls
< 0.32 mm with a second orientation or a rolled bend: shells, tabs), *repeated blades* (flat
contacts in identical sets), *loose pin shells* (small repeated pieces). Flat single plates
(substrates, labels) and printed text stay plastic.

| User context | Call |
|---|---|
| "H2 é um pin header" | `split_metal("…", hint="pin_header")` → gold |
| "contatos estanhados" / wire-to-board | `hint="wire_to_board"` or `finish="tin"` |
| USB, SIM, shield cage | `hint="usb"` / `"sim"` / `"shielded"` → nickel shell |
| "o MK1 não tem metal" | `split_all(exclude=["CMP_…MK1…"])` |
| a region is wrong in the preview | `pin_mm=` / `sheet_mm=` or `split_metal(..., faces=[...])` |

Pins and stamped sheet are told apart: when a part has both (gold contacts + tin hold-down
tabs or an odd-shaped side bracket), the contacts go to `<name>_METAL` in `finish` and the
sheet to `<name>_TABS` — tin, or nickel when the sheet dominates (USB/SIM cage) — (`separate_tabs=True`). After the split both halves are audited
together and re-oriented only if that lowers the visible back faces (`fix_normals=True`).
The wall thickness used for the rules ignores the winding of the opposite face, so pins whose
sides arrive inverted are still recognised. Bends are fans of narrow patches; they chain
pin legs together so an L-shaped SMD lead is one pin (the JST leads on a test board were missed
before this).

The metal goes into `<name>_METAL` (`bpr_class=COMPONENT`, metal `bpr_family`), so
`assign_materials`, `organize`, explode animations and `bpr_zfight` treat it as its own part.

## Layer stack fix (the black lines)

Coincident faces make Cycles pick a different surface per sample → black/stripy lines.
`fix_layer_stack()` enforces, per board and per side: copper < pads (≥ highest copper + 3 µm)
< mask (≥ +10 µm over the highest copper/pad) < silk (≥ +8 µm over mask) < components (seated
+12 µm above the top-most flat layer if their bottom lies within the mask−80 µm … silk+5 µm
window). Deeper (through-hole) or higher (stand-off) bodies are untouched. At 85 mm/30 cm a
12 µm lift is ~0.01 px.

**Along the board normal, one board at a time.** `bpr_pcb.board_frames()` groups the objects by
`bpr_board` (one group when untagged), builds each board's frame from its cores
(`bpr_organize.Board`: normal snapped to a world axis when the board lies along one, PCA when
tilted) and orients the normal towards the `T` side. Heights are vertex distances along that
normal; moves translate along it. Two failures this prevents on products with vertical boards:
world-Z "heights" equal the board's in-plane extent, so the silk was pushed tens of mm off the
board; and one board's mask height was taken as the reference for another board's silk.

**Pads relative to the copper.** EDA exports give pads the thickness of the copper they sit
on, so a pad is level with the pour around it. Pads, test points, fiducials and vias are placed
at the highest copper of their side + 3 µm, not lifted by a fixed step: a step taken along the
wrong axis (or applied twice) leaves the pad level with the pour, and ENIG gold alternates with
copper-under-mask per sample — speckled pads in every render. A pad already above that level is
not moved, so the fix is idempotent. Regression: `tests/test_pcb_frames.py` (a board rotated 90°
about X next to a flat one).

**Orientation-dependent shaders.** Layered PCB shaders read the thickness direction from Object
coordinates — the FR4 edge lamination is `Texture Coordinate.Object → Separate XYZ.Z` — so on a
vertical board the stripes run across the edge. `assign_materials` ends with
`orient_board_shaders()`: it stores the board normal in object space as the object property
`bpr_board_normal` (scaled M3ᵀ·n, so the dot product is the world distance along the normal) and
rewires each such material once to `dot(Object, Attribute(bpr_board_normal))`. One material then
serves every orientation (no per-axis copies); objects without the property fall back to Object
Z. Components are skipped (their materials may be shared with the enclosure).

## Coplanar validation (after the layer fix — always)

`fix_layer_stack` separates *layers*; it cannot see overlaps *inside* a layer. Typical survivors
on an Altium board, all rendering as black dots/lines: silk outline segments crossing at the
corners of every courtyard rectangle, two outlines sharing an edge (R10|C33), pads coplanar
with the copper pour around them, component sub-bodies (lead frame vs moulded body) sharing a
face, pins filling their housing holes exactly. Run, after `organize()`:

```python
import bpr_zfight as Z
while True:
    r = Z.resolve()                 # one MCP-sized step; stagger / shrink the overlapping units
    if r["clean"] or not r["more"]:
        break
Z.scan()                            # must report clean: True
```

- Detection is exact (coplanar within 1 µm *and* overlap area > 4 µm²) and checks visibility,
  so overlaps no camera can see (via barrels in the core, copper bottoms in the 25 µm slot
  Altium leaves above the core) are ignored rather than "fixed".
- Fixes are graph-coloured staggers of 1.7 µm along the face normal (2–4 heights), shrinks of
  4 µm for back-to-back contacts, and — if a few slivers ping-pong — one targeted shrink across
  the conflict plane. Everything stays far below the 8–12 µm layer gaps.
- Test board: ~11 000 visible overlaps → 0 in 12 steps; the black corner dots and shared-edge
  lines on the silkscreen disappear (verified in macro renders).
- Cost: one scan of a 1 M-triangle board takes ~20 s in a 2-core VM (much less on a
  workstation); each `resolve()` call stops near `time_budget_s` (30 s) and says `more: True`.
  If the MCP still times out, pass a smaller `time_budget_s` or a `target` collection.
- If `remaining` is not empty (`stalled: True`), aim `Z.check_camera(item["at_mm"])` at each one,
  render a macro preview, and fix by hand (move or shrink that piece by a few µm).

For any other product with coplanar artefacts (labels, decals, duplicated bodies)
`bpr_import.separate_coplanar` does the coarse lift and the same `bpr_zfight` loop validates it.

### Inlays are not a z-fight case

An inlay is a glyph body (logo, text) filling a pocket of the same depth in a host body,
flush with the host face — multi-colour prints. Treating each glyph/host pair as a generic
coplanar conflict breaks it: `resolve()` and `separate_coplanar` translate every glyph along
depth on its own (a test front sleeve: four glyphs 15 µm proud, four 2.3 µm sunk, so
the outlines read differently), and the real problems are not coplanarity at all:

| Symptom (macro) | Cause | Fix in `bpr_inlay.fix_inlays` |
|---|---|---|
| black wedges at sharp glyph corners | host's 0.4 mm bevel on a 0.2 mm glyph: faces fold over | bevel removed from the glyph, flat shading; `smooth()` never bevels > 25 % of a part's thickness |
| sliver of dark pocket wall along the outline; coplanar walls flicker | glyph and pocket outlines tessellated independently (chords 15–45 µm apart; long chords on curves) | outline subdivided (≤ 0.15 mm), grown per vertex by the measured gap + 10 µm (min 15 µm, mitred corners), walls rebuilt straight under the front |
| soft dark ring around every glyph | host bevel (ANGLE) also rounds the pocket rim | host bevel → WEIGHT mode with the same edges minus the pocket rims, which become sharp |
| glyphs at different heights | per-glyph depth translation | every glyph front on one plane exactly 10 µm in front of the host face |

Run `find_inlays()` → `fix_inlays()` after repair/normals and before the z-fight loop; tagged
glyphs (`bpr_inlay`) are skipped by `bpr_zfight` and `separate_coplanar`. Verify with
`inlay_report()`: front = host face + 10 µm for every glyph (spread < 1 µm), and rays 40 µm
outside each outline and 3 µm outside the grown outline hit only the host face (or the
glyph's own front). Then a macro render (100 mm lens, distance ≈ 1.6 × glyph span) —
set the check camera's `clip_start` ≤ 1 mm: the 0.1 m default clips the subject at macro
distance, and an empty-looking frame is easy to misread as clean (so is a camera aimed with
stale matrices: aim it from evaluated geometry).

## Solder

`add_solder()` builds one mesh per side of smooth mounds ("little mountains"):
- Profile `h = H·(1 − ρ²)²`, ρ from the peak (0) to the pad outline (1): tangent to the pad at
  the rim (wetting) and round on top. The outline is the pad's top hull with rounded corners;
  inner contours are smoothed progressively into an ellipse, so no ridge or point forms.
- **Toe fillet** (lead or termination ending on the pad): peak 30 % of the way toward the
  component, H = 0.35 × pad width (≤ 0.45 × component height), clamped to 0.04–0.2 mm.
- **Dome** (0.05 mm, centred) for pads fully under the body (QFN/BGA/thermal pads).
- A Subdivision modifier `BPR_SolderSubd` (1 viewport / 2 render) smooths it further; the rim
  on the pad is creased so it stays flat on the pad. Raise `segments`/`rings` for macro shots.
The previous wedge profile (`u^1.8`, H up to 0.35 mm from the component height) made tall,
pointed "tents" on connector leads.
Test points and fiducials are left bare. THT joints (cones around pins on the bottom side) are
not generated — add manually if the bottom is shown.

## Lighting PCBs

Glossy mask is a near-perfect flat mirror: anything in the camera's mirror direction becomes a
white sheet (the glare guard handles rig lights; watch bright backdrops too). A grazing strip
(5–10°) makes traces, silk and fillets read through relief; a large frontal-top softbox gives
clean mask reflections without hot spots. Dark neutral backdrops (`pcb_hero`) make green/blue
masks glow; light grey (`pcb_clean`) for documentation. Use `high_34` (45° elevation, 100 mm)
for the board itself; `macro` on the MCU/module with f/2.8–4 for hero details.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Board looks white/silver | glare from a light at the mirror angle, or exposure too high | `glare_guard=True`, lower `scale_lights(…, "rim")`, exposure −0.5 |
| Mask looks black/flat | translucency path cut short | raise `transparent_max_bounces`, diffuse bounces ≥ 4 |
| Stripes/black lines | coplanar faces | run `fix_layer_stack`, check `layer_levels` in inspect |
| Black dots at silk corners, lines between adjacent outlines | overlaps inside one layer | `bpr_zfight.resolve()` loop, then `scan()` must be clean |
| Logo/text with black wedges or a dark ragged outline | inlay treated as z-fight / bevelled | `bpr_inlay.fix_inlays()`, then `inlay_report()` (see *Inlays*) |
| Solder floating/missing | pads joined before `add_solder`, or component not over pad | run order: classify → materials → fix → solder → organize |
| Everything 100× too big | units not converted | `bpr_inspect` unit guess; pass `unit="cm"` explicitly |

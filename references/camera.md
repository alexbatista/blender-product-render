# Camera and composition

## Projection: perspective (default) vs orthographic

Every real camera is a perspective (central) projection, so `bpr_camera.create()` defaults to
`projection="perspective"` — that is what makes a render read as a photograph. Orthographic
(parallel) projection has no everyday physical counterpart (telecentric lenses only approximate
it over a tiny field); offer it when the user asks or the output is technical.

| | Perspective (default) | Orthographic |
|---|---|---|
| Looks like | a photograph | a technical drawing / catalogue cut-out |
| Size control | distance + focal length (auto-fit) | `ortho_scale` (auto-fit, `margin`) |
| Depth of field | yes (real f-stops) | none in Cycles |
| Converging lines | yes (less with long lenses) | none; parallel edges stay parallel |
| Good for | heroes, macro, lifestyle, animation | spec sheets, exploded diagrams, flat lays, pixel-exact UI/top-down, side-by-side size comparisons |
| Push-in animation | dolly (parallax) | animates `ortho_scale` (no parallax) |

Use: `bpr_camera.create("front", projection="orthographic")`. Any shot preset accepts it. The
camera is pushed back along its axis so no ray starts below the floor, and `bpr_studio.build()`
extends the sweep under the camera — rebuild the studio after switching projection.
`orientation_sheet()` uses orthographic views on purpose (undistorted sides). Middle ground for
a "technical but photographic" look: perspective with 135–200 mm.

## Lenses (36 mm sensor, real-scale scene)

| Lens | Use | Notes |
|---|---|---|
| 50 mm | in-context, lifestyle | mild perspective; avoid for small devices (toy look) |
| 85 mm | default hero | honest proportions, calm perspective |
| 100–135 mm | front/profile, PCB top views, glossy floor | almost orthographic, background compressed |
| 120–180 mm | macro crops | combine with f/2.8–4 for shallow focus |

## Shots (`bpr_camera.SHOTS`, azimuth relative to the product front)

hero_34 (35°, el 22°, 85 mm, f/8) · hero_34_left · hero_low (el 6°) · front (0°, el 4°, 135 mm)
· side_profile (90°) · top_down (el 89.9°) · high_34 (40°, el 45°, 100 mm — PCBs, control
panels) · dutch_float (roll 14°) · macro (120 mm, f/5.6, deliberately cropped) · back_34 (145°)
· crop_edge (135 mm, f/5.6, lens shift: feature on a third, product leaves the frame) ·
crop_tilt (120 mm, roll 12°, shifted).

Detail shots (`macro`, `crop_edge`, `crop_tilt`) frame the `focus=` object (a module, a port,
a logo): the frame is 2.3 × the feature, the focus empty sits on the feature's centre. At 1.6 ×
and f/3.2 a 40 mm module filled the frame edge to edge and its far half was soft. Without
`focus=` they frame 0.35 L around the product centre.

`hero_low` on a flat product (height < 0.15 L: a board, a tray) is lifted to 16°: at 6° a
150 mm board was a sliver filling 6 % of the frame. A new shot scene keeps the aspect of the
scene it copies (`new_shot` without `aspect=`): the 4:5 default left a wide board in 17 % of an
upright frame next to 3:2 siblings.

The product front comes from `PRODUCT_ROOT["bpr_front"]` (−Y default). Check it with
`orientation_sheet()` and fix with `set_front("+Y")` before creating hero cameras.

## Depth of field

Scene is in metres, so f-stops behave like a real camera. Approximate total DOF ≈
2·N·c·s²/f² (N f-number, c 0.03 mm, s distance, f focal length). At 85 mm, 0.45 m, f/8 → ≈ 27 mm:
a 120 mm product is not fully sharp — use f/11–16 for front-to-back sharpness, or accept a
gentle falloff on the far corner (looks photographic). Macro at 120 mm, 0.15 m, f/3.2 → ≈ 1 mm (the macro shot defaults to f/5.6):
place the focus empty exactly on the feature (`focus="<object>"` or a world point) and
consider `rack_focus` for animation.

**When DOF is used (`create(dof=None)`, the default).** Plan views — straight top, bottom,
front, back or side, within 8° of the axis (`is_documentation_view`) — are documentation:
datasheets, manuals and assembly guides read them like drawings, so every part must be sharp
and they get no DOF (orthographic cameras never have it in Cycles). Angled shots (hero 3/4,
high 3/4, low, macro, dutch) are photographs and get DOF at the shot's f-stop, focused on
the product centre (macro: on the near edge). The report always has a `dof` entry; when it
says `on`, tell the user (`dof.reminder`) and offer `dof=False` or another f-stop.
`dof=True/False` overrides the policy for a single camera.

## Composition rules from the references

- Portrait 4:5 by default; 1:1 for grids; 16:9 for film/animation; 9:16 for reels.
- Product fills 60–75 % of the frame in hero shots (`margin` 1.15–1.3).
- Negative space on the side the product faces; use `shift=(x, y)` (lens shift keeps verticals).
- Macro: crop past the edges; one feature, one highlight line, background falls to soft tone.
- Colourway families: equal spacing, slight depth stagger, one hero variant nearest the camera.
- Keep the horizon invisible (seamless sweep); never show the sweep's edges — widen it or
  narrow the lens.

## Staging with light and value (from *Light for Visual Artists*, ch. 6 and 13)

- The eye goes to the highest contrast: put the product's brightest highlight and darkest
  contact/terminator together at the focal point; the backdrop stays mid-contrast (its
  gradient supports the product, never competes with it).
- Detail crops: the `focus=` feature gets the hardest edges and strongest local contrast
  (graze light, edge highlight); the rest may go soft, lost or defocused.
- Read the frame as an abstract arrangement of tone blocks (squint or a 128 px thumbnail):
  each block in its own space, overlaps clear. Avoid near-tangents — a part's edge almost
  touching another part, the frame edge or a backdrop feature makes shapes ambiguous; either
  overlap clearly or leave a clear gap (exploded views, colourway rows).
- Lost edges are acceptable away from the focal point (a dark product's far side melting into a
  dark sweep).
- More in `references/light-principles.md` (*Composition and staging*, *Mood*).

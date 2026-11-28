# Camera and composition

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
panels) · dutch_float (roll 14°) · macro (120 mm, f/3.2, deliberately cropped) · back_34 (145°).

The product front comes from `PRODUCT_ROOT["bpr_front"]` (−Y default). Check it with
`orientation_sheet()` and fix with `set_front("+Y")` before creating hero cameras.

## Depth of field

Scene is in metres, so f-stops behave like a real camera. Approximate total DOF ≈
2·N·c·s²/f² (N f-number, c 0.03 mm, s distance, f focal length). At 85 mm, 0.45 m, f/8 → ≈ 27 mm:
a 120 mm product is not fully sharp — use f/11–16 for front-to-back sharpness, or accept a
gentle falloff on the far corner (looks photographic). Macro at 120 mm, 0.15 m, f/3.2 → ≈ 1 mm:
place the focus empty exactly on the feature (`focus="<object>"` or a world point) and
consider `rack_focus` for animation.

## Composition rules from the references

- Portrait 4:5 by default; 1:1 for grids; 16:9 for film/animation; 9:16 for reels.
- Product fills 60–75 % of the frame in hero shots (`margin` 1.15–1.3).
- Negative space on the side the product faces; use `shift=(x, y)` (lens shift keeps verticals).
- Macro: crop past the edges; one feature, one highlight line, background falls to soft tone.
- Colourway families: equal spacing, slight depth stagger, one hero variant nearest the camera.
- Keep the horizon invisible (seamless sweep); never show the sweep's edges — widen it or
  narrow the lens.

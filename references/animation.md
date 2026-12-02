# Product animation

## Shot grammar for product films

- **One idea per shot**, 3–6 s each; 15–30 s total for a social cut, 45–60 s for a launch film.
- **Eased moves** (ease-in-out ramps ≈ 0.6–0.8 s) for camera and parts; **linear** only for
  loops (turntable) where easing would hitch at the seam.
- **Move the camera or the product, rarely both.** Moving the product under fixed lights makes
  reflections travel — that's what reveals material. Moving the camera reveals shape/space.
- **Slow = premium.** Typical speeds: turntable 8–12 s/rev; orbit 30–60° in 4–6 s; push-in
  15–25 % of distance in 3–5 s.
- **Typical sequence** (matches the reference set): dark reveal / light sweep → hero orbit →
  macro detail with rack focus → exploded view → reassemble → hero still + logo.
- 30 fps for social/web (24 for filmic), 1080×1350 or 1080×1920 for reels, 1920×1080 for web.

## Recipes (bpr_anim)

| Function | What it keys | Notes |
|---|---|---|
| `setup(fps, seconds)` | frame range, motion blur 0.5 | call first |
| `turntable(seconds, degrees=360)` | `PRODUCT_ROOT` Z rotation, LINEAR | sets frame_end so frame 1 == last+1 (seamless loop) |
| `orbit_arc(degrees, seconds, rise_deg)` | camera pivot rotation, eased | needs `bpr_camera.rig_orbit()` |
| `push_in(amount, seconds)` | camera location toward focus point | dolly (true parallax), not zoom; on an orthographic camera it animates `ortho_scale` instead |
| `rack_focus(to_object, seconds)` | focus empty location | pair with macro/f-2.8 |
| `explode(parts, axis, gap_mm, stagger, hold, reassemble, overshoot)` | per-part location | ordered along axis, symmetric around the stack middle; stagger = cascade |
| `float_bob(amplitude_mm, period, wobble_deg)` | sine F-modifier on Z + noise wobble | infinite idle loop for levitate preset |
| `light_sweep(light, seconds, travel)` | light location across the product | highlight glides over surfaces; great on dark_rim |
| `reveal_from_dark(seconds)` | light energies 0 → full | opener |
| `led_pulse(material, period)` | emission strength with Cycles modifier | breathing status LED / light pipe |

Exploded views need separate parts: split merged CAD bodies with
`bpr_import.import_file(split="loose")` and name them (`name_parts`). For PCB + enclosure stacks
include the `PCB` collection's board objects and component collections as one part (parent them
to an Empty and pass the Empty — objects move with their parent; bbox helpers measure an
Empty through its mesh children).

## Several shots in one file

Shots that animate the same objects must not overlap in time: put them one after another on
the timeline (e.g. turntable 1–240, exploded view 301–555) and switch cameras with timeline
markers (`marker.camera = cam`), or use separate scenes that link the same collections, each
with its own frame range. A product that rests on its lowest part must rise while it explodes
(or the floor must be hidden), otherwise lower parts go through the sweep.

## Graph Editor refinement

All functions create real keyframes; refine curves by hand in the Graph Editor when needed:
Bezier handles for custom ease, `BACK` interpolation for a soft overshoot on parts settling,
Cycles modifier for loops, Noise modifier for subtle handheld drift (strength ≤ 0.3° on camera
rotation). Blender 4.4+/5.x stores keys in *slotted actions*: use `bpr_util.fcurves_of(id)`
instead of `action.fcurves` (removed in 5.0).

## Rendering animation

`bpr_render.configure("animation", video=True)` → 192 spp adaptive + denoise, persistent data,
PNG sequence (preferred: resumable, no recompression) and optional MP4. Render with
`bpr_render.background(output=".../shot_####.png", animation=True, confirmed=True)` — after the user agreed to render — so the session stays free.
Assemble with the Video Sequencer or ffmpeg (`ffmpeg -framerate 30 -i shot_%04d.png -c:v libx264
-crf 16 -pix_fmt yuv420p shot.mp4`). Keep motion blur on for camera moves; turn it off for
exploded technical views if parts must stay crisp.

## Video references

- Reference library: `#10` (white knobs, LED indicator travel, top-down, soft high-key) and `#143`
  (real-footage demo pacing, 1–2 s cuts).
- Blender Guru — How to Create a Turntable Animation: https://www.blenderguru.com/posts/turntable-animation
- CG Essentials — How to Create an Exploded View Animation in Blender (YouTube)
- Derek Elliott — Product Animation in Blender (Skillshare): https://www.skillshare.com/en/classes/product-animation-in-blender-bring-your-3d-renders-to-life/1954902863
- Derek Elliott — Advanced 3D Animation, commercial workflow: https://www.skillshare.com/en/classes/advanced-3d-animation-create-professional-renders-with-blender/560771774
- Udemy — Blender 3D Product Visualization Animations (orbit shots, exploded views, DOF): https://www.udemy.com/course/blender-3d-product-visualization-animations-h/
- CineShot preset vocabulary (orbit/dolly/crane names) as a shot checklist: https://superhivemarket.com/products/cineshot/docs

# Phase `animate` — product motion (by hand)

Old stage 8. Requires `stage`. The runner does not automate it: motion depends on what the
user wants to show. `bpr_phases.run("animate")` only returns this reminder.

1. Ask what the film should show (turntable, orbit, push-in, exploded view, float, light
   sweep), its length and aspect, unless the user already said.
2. Build it with `bpr_anim.*` — shot grammar, timing/easing and a recipe for every function in
   `references/animation.md`. Exploded views use the organised collections (parts move per
   collection or per object; `organize` keeps components separate by default for this).
3. Render a few proof frames (`bpr_render.background(..., preview=True, frame=n)`) and look at
   them: start, middle, end, and the frames where parts cross.
4. Close the phase: `bpr_phases.finish("animate", {"shots": [...], "frames": [start, end]})`.

The final film is rendered in the `render` phase (animation output), after the user's yes.

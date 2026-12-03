# Phase `lookdev` — exposure, backdrop, veil and compositor on every shot scene

`bpr_phases.run("lookdev", **options)` — old stages 7 and 7b. Requires `shading` and `stage`.
Re-runnable (`restart=True`) after a lighting, material or camera change, or a new shot.

| Step | Call | Notes |
|---|---|---|
| `calibrate` | `bpr_render.calibrate_look(scene=sc)` per shot scene | no reference images needed: renders small previews, sets the exposure for the product (median in the target band) and brings the visible sweep to the house target (light theme: median 0.80–0.86 sRGB, #CC–#DB, measured on approved renders; dark: charcoal, median ~0.17, via the `BG_pool` light) with a backdrop-only overhead fill (`bpr_studio.backdrop_fill`, light-linked so the product's colours are untouched — raising exposure instead pushes the product into AgX's desaturating shoulder). Called up to 3 times per scene while `converged` is False; the `hints` per scene go into the report |
| `exposure` | `bpr_render.exposure_check(path, scene=sc)` + `bpr_studio.veil_check(view, scene=sc)` | False Color bands per region (product silhouette from a mask render, its left/centre/right thirds, background); red/white on the product = glare, black/blue = crushed; on glossy PCBs in perspective compare `veil_check` before/after a lighting change (the veil stays lime/yellow) |
| `compositor` | `bpr_compositor.setup_all(look=…)` | per-scene graph `BPR_COMP_<shot>`; lit LEDs/displays glow from the **Emission pass** (nothing else blooms); `look="auto"` = `doc` for documentation cameras (no vignette/aberration/sharpen, small LED glow) and `clean` for hero shots (glow + 10 % vignette + light sharpen); offer `vivid` (LED star streaks, highlight sparkle, chromatic aberration) for dark/dramatic shots; tell the user what was added and show `bpr_compositor.compare(path)`; re-run after recreating a camera; `references/render.md` (*Compositor finish*) |

Options: `preview_dir` (default `_bpr_preview/` next to the .blend), `look`.

**The phase finishing is not the look being approved.** Open every `view` and `false_color`
image the report lists, follow the `hints` (`bpr_studio.scale_lights(f, role)` for key / fill /
bg, exposure, lens/veil, materials) and re-check with `exposure_check` until the checklist
below passes. These hand tweaks are not tracked by the ledger. Show the user the previews.

A light sweep left at ~0.74 (#BD) makes the whole image grey and the product's colours dull
even with perfect materials.

## Verification checklist (look at every preview)

1. Exposure (`calibrate_look()` then `exposure_check()` per scene): no red/white on the product
   except tiny specular points, no black/blue shadow areas; white parts just below clipping with
   visible shading; backdrop on target and separated from the product (high-key backdrop median
   0.80–0.86 (#CC–#DB), yellow/orange in False Color; dark sweeps charcoal with a pool, median
   ~0.17, never flat black); coloured parts saturated, not veiled.
   The backdrop has a gradient: light — one side clearly brighter than the opposite corner;
   dark — brighter floor around the product, darker corners. A flat field means the
   `BG_side`/`BG_pool` light is missing or too weak.
2. No glare sheets on flat glossy surfaces; no black/stripy lines or corner dots (z-fighting —
   `bpr_zfight.scan()` reports `clean: True`); no fireflies.
3. Materials come from the library where one is adequate (the assignment table says so) and read
   correctly at delivery size: mask green (not white), traces faintly lighter,
   gold pads, solder bright and smooth (no ridges or points), no flat facet bands on curved bodies, connector pins/feet/tabs metallic (not housing-coloured), plastic
   texture visible only up close. Metals read as metal: shields, pads, shells and connector
   shells show a highlight with a gradient (not grey-brown or black paint) and keep their
   laser marking readable — `add_metal_cards(scale=…)` trims them.
4. Framing: product fills ~60–75 % of the frame (hero) with breathing room; focus where intended.
5. Compositor: lit LEDs glow softly without blooming the plastic around them; vignette
   not visible as a ring; documentation shots stay clean.
6. Matches the chosen reference category (compare side by side if the user gave references).

Report what you changed and show the preview.

## Pitfalls

- **Judging exposure by eye on a preview** → glare and crushed shadows hide in small PNGs.
  `exposure_check()` renders the False Color view (Color Management → View → False Color) and
  measures the bands per region; use it on every scene during look-dev, never for finals (it
  restores the view transform).
- **A light sweep below target** (median ~0.74 instead of 0.80–0.86) → the whole frame reads grey
  and dull. `calibrate_look()` brings every scene to the target without references.
- **LEDs that look like flat stickers** → a lit emitter renders as a small clipped dot; more
  emission only makes the dot bigger. The glow is a lens/sensor effect: the compositor adds it
  from the Emission pass.
- Glare, rim veil, light linking and Spread: see `stages/stage.md`.

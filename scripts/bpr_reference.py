"""Reference-image mode: read a photo/render the user likes, turn it into a starting recipe,
then compare your render against it side by side.

    import bpr_reference as REF
    rec = REF.analyze(r"C:/.../reference.jpg")      # numbers + suggested preset/params
    REF.apply_recipe(rec, shot="hero_34")            # camera + studio from the recipe
    REF.compare(r"C:/.../reference.jpg", r"C:/.../render.png", r"C:/.../compare.png")

How it fits with your own eyes: the numbers here are objective (backdrop colour and falloff,
how much of the frame the product fills, where it sits, tonal contrast inside the product,
which side is brighter). Camera angle, lens feel, material and mood still need you to *look*
at the image — do both: view the reference, run analyze(), then decide. Treat the recipe as a
first guess and iterate with compare() until the two read alike at thumbnail size.

Analogy: this is a scope on a reference waveform — analyze() measures the signal (levels,
envelope, offset), compare() overlays your output on it so the deltas are visible.
"""
import bpy
import os
import numpy as np
import bpr_util as U


def _load(path):
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, img.channels)[::-1, :, :3]  # top-down
    if img.is_float:
        # 16-bit PNG / EXR load as scene-linear floats; analyse in display sRGB like 8-bit images
        px = np.clip(px, 0, 1)
        px = np.where(px <= 0.0031308, px * 12.92, 1.055 * np.power(px, 1 / 2.4) - 0.055).astype(np.float32)
    bpy.data.images.remove(img)
    return px, w, h


def _lum(a):
    return 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(int(round(max(0, min(1, c)) * 255)) for c in rgb)


def _nearest_aspect(w, h):
    from bpr_camera import ASPECTS
    r = w / h
    return min(ASPECTS, key=lambda k: abs(np.log((ASPECTS[k][0] / ASPECTS[k][1]) / r)))


def analyze(path, border=0.06, subject_threshold=0.08):
    """Measure a reference image (values are display-referred sRGB 0–1)."""
    px, w, h = _load(path)
    L = _lum(px)
    b = max(2, int(min(w, h) * border))
    ring = np.concatenate([px[:b].reshape(-1, 3), px[-b:].reshape(-1, 3),
                           px[:, :b].reshape(-1, 3), px[:, -b:].reshape(-1, 3)])
    bg = np.array([float(x) for x in np.median(ring, axis=0)])
    bg_l = float(_lum(bg))
    import colorsys
    bh, bs, bv = colorsys.rgb_to_hsv(*(float(x) for x in bg))
    top, bottom = float(np.median(L[:b])), float(np.median(L[-b:]))
    corners = float(np.median(np.concatenate([L[:b, :b].ravel(), L[:b, -b:].ravel(), L[-b:, :b].ravel(), L[-b:, -b:].ravel()])))
    mid_band = float(np.median(L[h // 2 - b:h // 2 + b, :b]))

    # subject = pixels far from the backdrop. Studio sweeps have a vertical gradient, so the
    # backdrop is modelled per row from the left/right border columns, not as one colour.
    # per row, use whichever side band looks like backdrop (closer to the top-band colour);
    # the product often reaches into one side band
    top_bg = np.median(px[:b].reshape(-1, 3), axis=0)
    lb, rb = np.median(px[:, :b], axis=1), np.median(px[:, -b:], axis=1)
    use_l = (np.abs(lb - top_bg).max(axis=1) <= np.abs(rb - top_bg).max(axis=1))[:, None]
    bg_rows = np.where(use_l, lb, rb)                       # (h, 3)
    k = max(3, h // 40)                                     # smooth out row noise
    kern = np.ones(k) / k
    bg_rows = np.stack([np.convolve(np.pad(bg_rows[:, c], (k // 2, k - 1 - k // 2), mode="edge"), kern, "valid")
                        for c in range(3)], axis=1)
    diff = np.abs(px - bg_rows[:, None, :]).max(axis=2)
    # horizontal falloff (vignette) leaves residual in the top border band: raise the threshold
    # above it so the backdrop itself is never mistaken for the product
    thr = max(subject_threshold, float(np.percentile(diff[:b], 98)) * 1.5)
    mask = diff > thr
    # ignore isolated speckles / gradient noise: keep rows/cols with enough subject pixels
    rows = np.where(mask.mean(axis=1) > 0.02)[0]
    cols = np.where(mask.mean(axis=0) > 0.03)[0]
    out = {"image": os.path.basename(path), "size": [w, h], "aspect": _nearest_aspect(w, h),
           "background": {"hex": _hex(bg), "luminance": round(bg_l, 3), "saturation": round(bs, 3),
                          "hue_deg": round(bh * 360, 1), "top_minus_bottom": round(top - bottom, 3),
                          "center_minus_corners": round(mid_band - corners, 3)}}
    if len(rows) and len(cols):
        y0, y1, x0, x1 = rows[0], rows[-1], cols[0], cols[-1]
        fill = float(max((x1 - x0) / w, (y1 - y0) / h))
        x0, x1, y0, y1 = int(x0), int(x1), int(y0), int(y1)
        cx, cy = (x0 + x1) / 2 / w - 0.5, (y0 + y1) / 2 / h - 0.5
        touches = int(x0 <= 1) + int(y0 <= 1) + int(x1 >= w - 2) + int(y1 >= h - 2)
        sub = L[y0:y1 + 1, x0:x1 + 1][mask[y0:y1 + 1, x0:x1 + 1]]
        p5, p50, p95 = (float(np.percentile(sub, q)) for q in (5, 50, 95)) if sub.size else (0, 0, 0)
        midx = (x0 + x1) // 2
        left = L[y0:y1 + 1, x0:midx][mask[y0:y1 + 1, x0:midx]]
        right = L[y0:y1 + 1, midx:x1 + 1][mask[y0:y1 + 1, midx:x1 + 1]]
        midy = (y0 + y1) // 2
        upper = L[y0:midy, x0:x1 + 1][mask[y0:midy, x0:x1 + 1]]
        lower = L[midy:y1 + 1, x0:x1 + 1][mask[midy:y1 + 1, x0:x1 + 1]]
        lr = float(left.mean() - right.mean()) if left.size and right.size else 0.0
        ud = float(upper.mean() - lower.mean()) if upper.size and lower.size else 0.0
        # backdrop just below the subject vs backdrop far away → contact/pool shadow strength
        below = L[min(h - 1, y1 + 2):min(h, y1 + 2 + b), x0:x1 + 1]
        ref_rows = _lum(bg_rows[min(h - 1, y1 + 2):min(h, y1 + 2 + b)])
        shadow = float(ref_rows.mean() - below.mean()) if below.size else 0.0
        out["subject"] = {"bbox_frac": [round(x0 / w, 3), round(y0 / h, 3), round(x1 / w, 3), round(y1 / h, 3)],
                          "fill": round(fill, 3), "offset_xy": [round(cx, 3), round(-cy, 3)],
                          "touches_edges": touches, "lum_p5_p50_p95": [round(p5, 3), round(p50, 3), round(p95, 3)],
                          "contrast_ratio": round((p95 + 0.02) / (p5 + 0.02), 2),
                          "left_minus_right": round(lr, 3), "top_minus_bottom": round(ud, 3),
                          "shadow_below": round(shadow, 3)}
    out["recipe"] = _recipe(out)
    return out


def _recipe(a):
    bg = a["background"]
    s = a.get("subject", {})
    r = {"aspect": a["aspect"], "bg": bg["hex"]}
    if bg["luminance"] < 0.15:
        r["preset"] = "dark_rim"
    elif bg["saturation"] > 0.10:
        r["preset"] = "tone_on_tone"
    else:
        r["preset"] = "soft_highkey"
    if s:
        if s["touches_edges"] >= 2 or s["fill"] > 0.95:
            r["shot_hint"] = "macro"
        r["margin"] = round(min(1.6, max(1.0, 1.0 / max(s["fill"], 0.3))), 2)
        # lens shift reproduces an off-centre subject without changing perspective
        r["shift"] = [round(s["offset_xy"][0] * 0.9, 3), round(s["offset_xy"][1] * 0.9, 3)]
        r["mirror_lights"] = s["left_minus_right"] > 0.04    # key on camera-left in the reference
        cr = s["contrast_ratio"]
        r["look"] = ("AgX - Medium Low Contrast" if cr < 2.5 else "AgX - Base Contrast" if cr < 5
                     else "AgX - Medium High Contrast" if cr < 9 else "AgX - High Contrast")
        r["fill_scale"] = round(float(np.clip(3.0 / cr, 0.35, 1.6)), 2)
        r["floating"] = s["shadow_below"] < 0.02 and s["bbox_frac"][3] < 0.85
    r["bg_falloff"] = "vignette" if bg["center_minus_corners"] > 0.04 else "flat"
    r["note"] = ("Starting point only: set camera azimuth/elevation/lens by eye from the image, "
                 "then iterate with compare().")
    return r


def apply_recipe(rec, shot="hero_34", target=None, **cam_overrides):
    """Create camera + studio from analyze()['recipe'] (or the full analyze() dict)."""
    import bpr_camera as C
    import bpr_studio as S
    r = rec.get("recipe", rec)
    shot = r.get("shot_hint", shot) if shot == "auto" else shot
    kw = dict(aspect=r.get("aspect", "4:5"), shift=tuple(r.get("shift", (0, 0))))
    if r.get("margin") and shot != "macro":
        kw["margin"] = r["margin"]
    kw.update(cam_overrides)
    cam = C.create(shot, target=target, **kw)
    st = S.build(r["preset"], target=target, bg=r.get("bg"), mirror=r.get("mirror_lights", False))
    if r.get("fill_scale"):
        S.scale_lights(r["fill_scale"], role="fill")
    if r.get("look"):
        try:
            bpy.context.scene.view_settings.look = r["look"]
        except TypeError:
            pass
    return {"camera": cam, "studio": st, "applied": r}


def compare(ref_path, render_path, out_path, height=900):
    """Side-by-side sheet (reference | render) plus the metric deltas that matter."""
    a, b = analyze(ref_path), analyze(render_path)
    pa, wa, ha = _load(ref_path)
    pb, wb, hb = _load(render_path)

    def fit(p, w, h):
        ys = (np.linspace(0, h - 1, height)).astype(int)
        wn = int(w * height / h)
        xs = (np.linspace(0, w - 1, wn)).astype(int)
        return p[ys][:, xs]
    A, B = fit(pa, wa, ha), fit(pb, wb, hb)
    gap = np.ones((height, 12, 3), dtype=np.float32)
    sheet = np.concatenate([A, gap, B], axis=1)
    hh, ww = sheet.shape[:2]
    img = bpy.data.images.new("bpr_compare", ww, hh, alpha=False)
    rgba = np.concatenate([sheet[::-1], np.ones((hh, ww, 1), dtype=np.float32)], axis=2)
    img.pixels = rgba.ravel()
    img.filepath_raw = out_path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)

    def g(d, *k):
        for x in k:
            d = d.get(x, {}) if isinstance(d, dict) else {}
        return d if not isinstance(d, dict) else None
    deltas = {
        "bg_luminance": (g(a, "background", "luminance"), g(b, "background", "luminance")),
        "bg_hex": (g(a, "background", "hex"), g(b, "background", "hex")),
        "bg_falloff": (g(a, "background", "center_minus_corners"), g(b, "background", "center_minus_corners")),
        "fill": (g(a, "subject", "fill"), g(b, "subject", "fill")),
        "offset_xy": (g(a, "subject", "offset_xy"), g(b, "subject", "offset_xy")),
        "contrast_ratio": (g(a, "subject", "contrast_ratio"), g(b, "subject", "contrast_ratio")),
        "left_minus_right": (g(a, "subject", "left_minus_right"), g(b, "subject", "left_minus_right")),
        "shadow_below": (g(a, "subject", "shadow_below"), g(b, "subject", "shadow_below")),
    }
    hints = []
    ca, cb = deltas["contrast_ratio"]
    if ca and cb:
        if cb < ca * 0.75:
            hints.append("render flatter than reference: scale_lights(0.6,'fill') or a higher-contrast look")
        elif cb > ca * 1.33:
            hints.append("render harsher than reference: raise fill or use a lower-contrast look")
    la, lb = deltas["bg_luminance"]
    if la is not None and lb is not None and abs(la - lb) > 0.06:
        hints.append(f"backdrop {'darker' if lb < la else 'brighter'} than reference: scale_lights(…, 'bg') or exposure")
    fa, fb = deltas["fill"]
    if fa and fb and abs(fa - fb) > 0.08:
        hints.append(f"product {'smaller' if fb < fa else 'larger'} in frame: adjust camera margin/distance")
    sa, sb = deltas["left_minus_right"]
    if sa is not None and sb is not None and (sa > 0.04) != (sb > 0.04):
        hints.append("key on the wrong side: build(..., mirror=True/False)")
    return {"sheet": out_path, "deltas": deltas, "hints": hints}

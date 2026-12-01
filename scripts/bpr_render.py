"""Render settings, preview renders and background render jobs.

    import bpr_render as R
    R.configure("preview")                      # fast look-dev (GPU, 64 spp, denoise)
    R.configure("final", transparent=False)     # stills: 512 spp adaptive, 16-bit PNG
    R.configure("animation", video=True)        # 192 spp + denoise, PNG sequence (+ optional MP4)
    R.preview("C:/.../preview.png", scale=50)   # quick look you can stage & inspect
    R.exposure_check("C:/.../check.png")        # False Color view + EV histogram, look-dev aid
    job = R.background(output="C:/.../final_####.png", confirmed=True)    # non-blocking, needs the user's OK
    R.job_status(job)
    R.render_shots("C:/.../renders", confirmed=True)   # every shot scene, one background job each

Final renders never start on their own: background() and render_shots() refuse to run unless
`confirmed=True` (the user said yes in this conversation) or `preview=True` (small, capped
look-dev render). The skill asks at the end of the pipeline whether to render now.

Why background jobs: an MCP call times out after ~45 s and a render inside the open session
freezes the user's Blender UI. background() saves a copy of the current file and renders it with
`blender --background` in a separate process, leaving the user's session untouched.
"""
import bpy
import os
import json
import time
import subprocess
import tempfile
import bpr_util as U

MODES = {
    #            samples, adaptive threshold, max bounces, denoise
    "preview": (64, 0.05, 8, True),
    "final": (512, 0.01, 12, True),
    "hero": (1024, 0.005, 16, True),
    "animation": (192, 0.02, 10, True),
}


def _best_device():
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for t in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
            try:
                prefs.compute_device_type = t
                prefs.get_devices()
                devs = [d for d in prefs.devices if d.type == t]
                if devs:
                    for d in prefs.devices:
                        d.use = d.type == t
                    return t
            except TypeError:
                continue
    except Exception:
        pass
    return "CPU"


def configure(mode="preview", transparent=False, video=False, look=None, exposure=None):
    sc = bpy.context.scene
    r, cy = sc.render, sc.cycles
    samples, thr, bounces, den = MODES[mode]
    r.engine = "CYCLES"
    dev = _best_device()
    cy.device = "GPU" if dev != "CPU" else "CPU"
    cy.samples = samples
    cy.use_adaptive_sampling = True
    cy.adaptive_threshold = thr
    cy.use_denoising = den
    cy.denoiser = "OPTIX" if dev == "OPTIX" else "OPENIMAGEDENOISE"
    try:
        cy.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    except Exception:
        pass
    cy.max_bounces = bounces
    cy.diffuse_bounces, cy.glossy_bounces = 4, min(bounces, 8)
    cy.transmission_bounces = bounces
    cy.transparent_max_bounces = 24          # PCB mask + translucent parts stack transparency
    cy.caustics_reflective = False
    cy.caustics_refractive = False
    cy.sample_clamp_indirect = 8.0            # kills fireflies from small bright speculars
    cy.blur_glossy = 0.5
    r.filter_size = 1.2
    r.film_transparent = transparent
    r.use_persistent_data = mode == "animation"
    vs = sc.view_settings
    vs.view_transform = "AgX"
    if look:
        vs.look = look
    if exposure is not None:
        vs.exposure = exposure
    im = r.image_settings
    if hasattr(im, "media_type"):
        try:
            im.media_type = "IMAGE"
        except Exception:
            pass
    im.file_format = "PNG"
    im.color_mode = "RGBA" if transparent else "RGB"
    im.color_depth = "16"
    if mode == "animation" and video:
        r.ffmpeg.format = "MPEG4"
        r.ffmpeg.codec = "H264"
        r.ffmpeg.constant_rate_factor = "HIGH"
        r.ffmpeg.ffmpeg_preset = "GOOD"
    return U.report(mode=mode, device=dev, samples=samples, denoiser=cy.denoiser,
                    resolution=[r.resolution_x, r.resolution_y, r.resolution_percentage])


def preview(path, scale=50, samples=48):
    """Blocking quick render of the active camera to `path` (keep it small: MCP timeout ~45 s)."""
    sc = bpy.context.scene
    r = sc.render
    old = (r.resolution_percentage, sc.cycles.samples, r.filepath)
    r.resolution_percentage = scale
    sc.cycles.samples = samples
    r.filepath = path
    t = time.time()
    bpy.ops.render.render(write_still=True)
    r.resolution_percentage, sc.cycles.samples, r.filepath = old
    return {"path": path, "seconds": round(time.time() - t, 1)}


PREVIEW_CAP = "import bpy; s=bpy.context.scene; s.render.resolution_percentage=min(s.render.resolution_percentage,50); s.cycles.samples=min(s.cycles.samples,64)"


def background(output, animation=False, frame=None, blend_copy=None, extra_python=None,
               confirmed=False, preview=False, scene=None):
    """Save a copy of the file and render it in a separate background Blender process.

    confirmed: True only after the user agreed to render (final quality, full resolution).
    preview: low-cost look-dev render (≤ 50 % resolution, ≤ 64 samples) — allowed without asking.
    Without either, nothing is rendered and the call returns {"blocked": True, ...}.
    scene: name of the scene to render (default: the active one), e.g. a SHOT_* scene.
    output: path with #### for frame numbers (e.g. C:/renders/florence_####.png).
    Returns a job dict for job_status(). The user's session keeps running untouched.
    """
    if not (confirmed or preview):
        return {"blocked": True, "reason": "final render needs the user's explicit OK: ask whether to "
                "render now, then call again with confirmed=True (or preview=True for a capped look-dev render)"}
    if preview:
        extra_python = PREVIEW_CAP + (("; " + extra_python) if extra_python else "")
    exe = bpy.app.binary_path
    if not exe or os.path.basename(exe).lower().startswith("python"):
        # bpy imported as a Python module: there is no Blender executable to spawn.
        sc = bpy.data.scenes.get(scene) if scene else bpy.context.scene
        if preview:
            sc.render.resolution_percentage = min(sc.render.resolution_percentage, 50)
            sc.cycles.samples = min(sc.cycles.samples, 64)
        sc.render.filepath = output
        if animation:
            bpy.ops.render.render(animation=True, scene=sc.name)
        else:
            if frame is not None:
                sc.frame_set(frame)
            bpy.ops.render.render(write_still=True, scene=sc.name)
        return {"pid": None, "inline": True, "output": output,
                "note": "bpy module has no executable; rendered inline (blocking)"}
    base = os.path.dirname(output) or tempfile.gettempdir()
    os.makedirs(base, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    blend_copy = blend_copy or os.path.join(base, f"_bpr_job_{stamp}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_copy, copy=True, compress=False)
    log = os.path.join(base, f"_bpr_job_{stamp}.log")
    cmd = [bpy.app.binary_path, "--background", blend_copy]
    if scene:
        cmd += ["--scene", scene]
    cmd += ["--render-output", output]
    if extra_python:
        cmd += ["--python-expr", extra_python]
    if animation:
        cmd += ["--render-anim"]
    else:
        cmd += ["--render-frame", str(frame if frame is not None else bpy.context.scene.frame_current)]
    p = subprocess.Popen(cmd, stdout=open(log, "w"), stderr=subprocess.STDOUT)
    job = {"pid": p.pid, "log": log, "blend": blend_copy, "output": output, "started": stamp}
    with open(log + ".job.json", "w") as f:
        json.dump(job, f)
    return job


def job_status(job):
    """Parse the job log: last progress line, frames saved, finished flag."""
    if job.get("inline"):
        return {"finished": True, "saved": [job["output"]], "n_saved": 1, "last": "inline", "errors": []}
    txt = open(job["log"], errors="ignore").read() if os.path.exists(job["log"]) else ""
    lines = [l for l in txt.splitlines() if l.strip()]
    saved = [l for l in lines if l.startswith("Saved:")]
    prog = [l for l in lines if "Sample" in l or "Rendered" in l or "Fra:" in l]
    return {"finished": "Blender quit" in txt, "saved": saved[-5:], "n_saved": len(saved),
            "last": (prog[-1] if prog else (lines[-1] if lines else ""))[-200:],
            "errors": [l for l in lines if "Error" in l or "Traceback" in l][-5:]}


def render_shots(output_dir, confirmed=False, shots=None, mode="final", ext="png"):
    """Render every shot scene (scenes tagged by bpr_scene.new_shot, plus the main scene if it
    has a camera) as separate background jobs. Same gate as background(): needs confirmed=True.
    mode: render preset applied to each scene before saving the job copy ("final" | "hero")."""
    if not confirmed:
        return {"blocked": True, "reason": "ask the user before rendering; call again with confirmed=True"}
    jobs = []
    win = bpy.context.window
    for sc in bpy.data.scenes:
        if sc.camera is None or (shots and sc.name not in shots and sc.get("bpr_shot") not in shots):
            continue
        with bpy.context.temp_override(scene=sc):
            configure(mode)
        name = sc.get("bpr_shot") or sc.name
        out = os.path.join(output_dir, f"{name}_####.{ext}")
        jobs.append(background(out, confirmed=True, scene=sc.name))
    return {"jobs": jobs, "count": len(jobs)}


# ------------------------------------------------------------------ exposure check (False Color)

# Blender's False Color view (5.2): flat colours, one per exposure band. Ranges are EV relative to
# middle grey 0.18 after the scene exposure, measured with a 0.05 EV ramp pushed through the view
# transform. The bands reported by exposure_check are NOT computed from these ranges: they are
# read from the False Color image Blender writes (nearest palette colour per pixel), so they are
# exactly what the user sees in the viewport. fc_palette() re-measures the palette on the running
# Blender build and falls back to FC_PALETTE.
EV_BANDS = [
    ("black", -99.0, -9.7), ("blue", -9.7, -6.9), ("azure", -6.9, -4.45), ("cyan", -4.45, -1.6),
    ("green", -1.6, -0.15), ("grey", -0.15, 0.3), ("lime", 0.3, 1.2), ("yellow", 1.2, 2.45),
    ("orange", 2.45, 4.35), ("red", 4.35, 6.15), ("white", 6.15, 99.0)]
BAND_NAMES = [b[0] for b in EV_BANDS]
FC_PALETTE = [(0, 0, 0), (0, 0, 255), (0, 120, 255), (0, 255, 255), (0, 255, 120), (120, 120, 120),
              (120, 255, 0), (255, 255, 0), (255, 120, 0), (255, 0, 0), (255, 255, 255)]
_PALETTE_CACHE = {}


def fc_palette(refresh=False):
    """The False Color palette of this Blender build, ordered black ... white (sRGB 0-255).

    Pushes a linear ramp from -12 to +8 EV through the False Color view transform with
    Image.save_render and keeps every colour that holds for at least 3 ramp steps (transition
    pixels are dropped). Cached per session."""
    if _PALETTE_CACHE and not refresh:
        return _PALETTE_CACHE["p"]
    import numpy as np
    pal = list(FC_PALETTE)
    tmp_scene = bpy.data.scenes.new("_bpr_fc_palette")
    img = None
    try:
        tmp_scene.view_settings.view_transform = "False Color"
        tmp_scene.render.image_settings.file_format = "PNG"
        evs = np.arange(-12.0, 8.0, 0.05)
        img = bpy.data.images.new("_bpr_ramp", len(evs), 1, float_buffer=True)
        lin = (0.18 * 2.0 ** evs).astype(np.float32)
        img.pixels.foreach_set(np.stack([lin, lin, lin, np.ones_like(lin)], 1).ravel())
        path = os.path.join(tempfile.gettempdir(), "_bpr_fc_ramp.png")
        img.save_render(path, scene=tmp_scene)
        rgb = _load_rgb8(path)[0]
        runs, start = [], 0
        for k in range(1, len(rgb) + 1):
            if k == len(rgb) or np.abs(rgb[k].astype(int) - rgb[start].astype(int)).sum() > 6:
                if k - start >= 3:
                    runs.append(tuple(int(v) for v in rgb[start]))
                start = k
        if len(runs) == len(BAND_NAMES):
            pal = runs
    except Exception:
        pass
    finally:
        if img is not None:
            bpy.data.images.remove(img)
        bpy.data.scenes.remove(tmp_scene)
    _PALETTE_CACHE["p"] = pal
    return pal


def _load_rgb8(path):
    """(h, w, 3) uint8 sRGB array of an image file, top row first."""
    import numpy as np
    im = bpy.data.images.load(path, check_existing=False)
    try:
        w, h = im.size
        px = np.empty(w * h * 4, np.float32)
        im.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(im)
    return (px.reshape(h, w, 4)[::-1, :, :3] * 255.0 + 0.5).astype(np.uint8)


def classify_false_color(path):
    """Band index per pixel (0 = black ... 10 = white) of a False Color image file."""
    import numpy as np
    rgb = _load_rgb8(path).astype(np.int32)
    pal = np.array(fc_palette(), np.int32)
    d = ((rgb[:, :, None, :] - pal[None, None, :, :]) ** 2).sum(-1)
    return d.argmin(-1)


def band_shares(labels, sel=None):
    """{band: share} of the pixels in `sel` (bool mask, default all)."""
    import numpy as np
    lab = labels if sel is None else labels[sel]
    n = max(lab.size, 1)
    cnt = np.bincount(lab.ravel(), minlength=len(BAND_NAMES))
    return {b: round(float(c) / n, 4) for b, c in zip(BAND_NAMES, cnt)}


def product_mask(scene=None, width=None, height=None):
    """Exact product silhouette as seen by the scene camera: (h, w) bool array, top row first.

    Renders only U.product_objects(scene) with Workbench (flat, no anti-aliasing, transparent
    film) in a temporary scene that shares the camera — milliseconds, and immune to stale
    bounding boxes, exploded modifiers or a backdrop counted as product. The user's scene is
    not modified."""
    import numpy as np
    sc = scene or bpy.context.scene
    if sc.camera is None:
        raise RuntimeError(f"scene {sc.name!r} has no camera")
    objs = U.product_objects(sc)
    if not objs:
        raise RuntimeError(f"scene {sc.name!r}: no product objects (all excluded or in setup collections)")
    r0 = sc.render
    w = width or max(int(r0.resolution_x * r0.resolution_percentage / 100), 4)
    h = height or max(int(r0.resolution_y * r0.resolution_percentage / 100), 4)
    tmp = bpy.data.scenes.new("_bpr_product_mask")
    path = os.path.join(tempfile.gettempdir(), f"_bpr_mask_{os.getpid()}.png")
    try:
        for o in objs + [sc.camera]:
            tmp.collection.objects.link(o)
        tmp.camera = sc.camera
        tmp.frame_set(sc.frame_current)
        r = tmp.render
        r.engine = "BLENDER_WORKBENCH"
        r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, 100
        r.pixel_aspect_x, r.pixel_aspect_y = r0.pixel_aspect_x, r0.pixel_aspect_y
        r.film_transparent = True
        r.image_settings.file_format = "PNG"
        r.image_settings.color_mode = "RGBA"
        try:
            tmp.display.render_aa = "OFF"
        except Exception:
            pass
        tmp.display.shading.light = "FLAT"
        tmp.display.shading.color_type = "SINGLE"
        r.filepath = path
        with bpy.context.temp_override(scene=tmp, view_layer=tmp.view_layers[0]):
            bpy.ops.render.render(write_still=True, scene=tmp.name)
        im = bpy.data.images.load(path, check_existing=False)
        try:
            px = np.empty(im.size[0] * im.size[1] * 4, np.float32)
            im.pixels.foreach_get(px)
            iw, ih = im.size
        finally:
            bpy.data.images.remove(im)
        return px.reshape(ih, iw, 4)[::-1, :, 3] > 0.5
    finally:
        bpy.data.scenes.remove(tmp)


def _rect_mask(sc, h, w):
    """Fallback product region: projected evaluated bbox, sanity-checked."""
    import numpy as np
    from bpy_extras.object_utils import world_to_camera_view
    objs = U.product_objects(sc)
    info = U.bbox_info(objs, sc)
    U.check_product_size(info)
    xs, ys = [], []
    for c in U.world_corners(objs, sc):
        p = world_to_camera_view(sc, sc.camera, c)
        xs.append(p.x); ys.append(p.y)
    m = np.zeros((h, w), bool)
    if xs:
        x0, x1 = max(0.0, min(xs)), min(1.0, max(xs))
        y0, y1 = max(0.0, min(ys)), min(1.0, max(ys))
        m[int((1 - y1) * h):int(np.ceil((1 - y0) * h)), int(x0 * w):int(np.ceil(x1 * w))] = True
    return m


def exposure_check(path, scale=40, samples=32, false_color=True, scene=None):
    """Look-dev exposure check, the scripted version of Color Management -> View -> False Color.

    Renders `scene` (default: context scene; any shot scene works, the window scene does not
    matter) small with its camera, saves `path` with the False Color view transform and
    `<path>_view.png` with the scene's own view, then measures:
      - bands: every pixel of the saved False Color image is classified to its band by nearest
        palette colour, so the shares are exactly what the viewport shows (exposure, look and
        view transform included);
      - regions: the product silhouette from product_mask() (Workbench render of the product
        only, same camera) vs the background, plus the product split into left/centre/right
        thirds of its horizontal extent (a veil or glare on one side shows up there).
    The scene's own view transform is restored, so finals are never rendered in False Color.
    Reading it (EV relative to middle grey): grey ~0, green/lime +-1, yellow +1.2...+2.5,
    orange +2.5...+4.3, red +4.3...+6.1, white = clipped; cyan/azure/blue/black = -1.6 ... -10.
    Rules of thumb for product shots:
      product red+white > 3 %   -> a key/rim reflecting in glossy faces (lower it, swing it out of
                                   the mirror direction, or raise roughness)
      product black+blue > 8 %  -> shadow side has no fill / bounce
      high-key backdrop         -> mostly yellow/orange; white means it clips
    A washed, desaturated veil on glossy solder mask can stay in the lime/yellow bands: check
    it with bpr_studio.veil_check() on the `_view.png`.
    """
    import numpy as np
    sc = scene or bpy.context.scene
    if not false_color:
        raise ValueError("exposure_check measures the False Color image; keep false_color=True")
    r, vs, im = sc.render, sc.view_settings, sc.render.image_settings
    keep = dict(pct=r.resolution_percentage, spp=sc.cycles.samples, fmt=im.file_format,
                depth=im.color_depth, mode=im.color_mode, vt=vs.view_transform, look=vs.look,
                comp=r.use_compositing)
    view_path = os.path.splitext(path)[0] + "_view.png"
    t = time.time()
    try:
        r.resolution_percentage = min(scale, keep["pct"])
        sc.cycles.samples = min(samples, keep["spp"])
        r.use_compositing = False      # measure the light, not the compositor finish (glow, vignette)
        with bpy.context.temp_override(scene=sc, view_layer=sc.view_layers[0]):
            bpy.ops.render.render(scene=sc.name)
        rr = bpy.data.images["Render Result"]
        im.file_format = "PNG"; im.color_depth = "8"; im.color_mode = "RGB"
        rr.save_render(view_path, scene=sc)
        try:
            vs.view_transform = "False Color"
            rr.save_render(path, scene=sc)
        finally:
            vs.view_transform = keep["vt"]
            try:
                vs.look = keep["look"]
            except TypeError:
                pass
        labels = classify_false_color(path)
        h, w = labels.shape
        try:
            mask, mask_src = product_mask(sc, w, h), "render"
        except Exception as e:
            mask, mask_src = _rect_mask(sc, h, w), f"bbox ({str(e)[:80]})"
    finally:
        r.resolution_percentage, sc.cycles.samples = keep["pct"], keep["spp"]
        r.use_compositing = keep["comp"]
        im.file_format, im.color_depth, im.color_mode = keep["fmt"], keep["depth"], keep["mode"]
    if mask.shape != labels.shape:
        raise RuntimeError(f"mask {mask.shape} and image {labels.shape} differ")
    if not mask.any():
        raise RuntimeError("the product is not in frame (empty product mask)")
    ys, xs = np.nonzero(mask)
    x0, x1 = xs.min(), xs.max() + 1
    cols = np.arange(w)[None, :]
    thirds = {}
    for k, (a, b) in zip(("left", "center", "right"),
                         ((x0, x0 + (x1 - x0) / 3), (x0 + (x1 - x0) / 3, x0 + 2 * (x1 - x0) / 3),
                          (x0 + 2 * (x1 - x0) / 3, x1))):
        thirds[k] = band_shares(labels, mask & (cols >= a) & (cols < b))
    prod, rest = band_shares(labels, mask), band_shares(labels, ~mask)
    hints = []
    if prod["red"] + prod["white"] > 0.03:
        hints.append("product highlights too strong (red/white in False Color): lower or swing the light "
                     "reflecting in glossy faces (check glare_guard_moved, scale_lights(0.7, 'rim'/'key')), "
                     "or raise roughness")
    side = {k: v["red"] + v["white"] for k, v in thirds.items()}
    if max(side.values()) > 0.05 and max(side.values()) > 3 * (min(side.values()) + 0.005):
        hints.append(f"glare concentrated on the product's {max(side, key=side.get)} third: a light near "
                     f"the frame edge reflects there (perspective widens the mirror cone; see rim lighting)")
    if prod["black"] + prod["blue"] > 0.08:
        hints.append("product shadow side crushed (black/blue): add fill/bounce (scale_lights(1.3, 'fill'))")
    if sc.get("bpr_preset", "") in ("soft_highkey", "pcb_clean") and \
            rest["yellow"] + rest["orange"] + rest["red"] < 0.5:
        hints.append("high-key backdrop not bright enough (should read yellow/orange): raise the bg light or exposure")
    if rest["white"] > 0.2:
        hints.append("backdrop clipping (white): lower the bg light")
    return {"scene": sc.name, "false_color": path, "view": view_path, "seconds": round(time.time() - t, 1),
            "mask": mask_src, "product_px_share": round(float(mask.mean()), 4),
            "product_rect": [round(float(x0) / w, 3), round(1 - float(ys.max() + 1) / h, 3), round(float(x1) / w, 3),
                             round(1 - float(ys.min()) / h, 3)],
            "product": prod, "product_thirds": thirds, "background": rest, "frame": band_shares(labels),
            "hints": hints or ["exposure OK"]}

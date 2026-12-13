"""Render settings, preview renders and background render jobs.

    import bpr_render as R
    R.configure("preview")                      # fast look-dev (GPU, 64 spp, denoise)
    R.configure("final", transparent=False)     # stills: 512 spp adaptive, 16-bit PNG
    R.configure("animation", video=True)        # 192 spp + denoise, PNG sequence (+ optional MP4)
    R.preview("C:/.../preview.png", scale=50)   # quick look you can stage & inspect
    R.exposure_check("C:/.../check.png")        # False Color view + EV histogram, look-dev aid
    job = R.background(output="C:/.../final_####.png", confirmed=True)    # non-blocking, needs the user's OK
    R.job_status(job)
    R.render_shots("C:/.../renders", confirmed=True)   # render queue: one process, one scene at a time
    R.calibrate_look(scene=sc)                  # exposure to the house targets, vividness report

Final renders never start on their own: background() and render_shots() refuse to run unless
`confirmed=True` (the user said yes in this conversation) or `preview=True` (small, capped
look-dev render). The skill asks at the end of the pipeline whether to render now.

Why background jobs: an MCP call times out after ~45 s and a render inside the open session
freezes the user's Blender UI. background() saves a copy of the current file and renders it with
`blender --background` in a separate process, leaving the user's session untouched.

Why a queue: every Blender process loads the whole file and its own GPU context; ten shot
scenes started at once on a 300 MB board file exhaust RAM/VRAM and can take the machine down.
render_shots() therefore renders the scenes one after another in a single background process
(the file is loaded once), and refuses to start while an earlier job is still running.
parallel=True (one process per scene, all at once) exists, but only after the user asked for it.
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


# Popen handles of the jobs started in this Blender session (kept across importlib.reload)
_JOBS = globals().get("_JOBS", [])


def running_jobs():
    """Jobs started from this session that are still rendering."""
    return [j["job"] for j in _JOBS if j["proc"].poll() is None]


def _track(proc, job):
    _JOBS.append({"proc": proc, "job": job})
    return job


PREVIEW_CAP = "import bpy; s=bpy.context.scene; s.render.resolution_percentage=min(s.render.resolution_percentage,50); s.cycles.samples=min(s.cycles.samples,64)"


def background(output, animation=False, frame=None, blend_copy=None, extra_python=None,
               confirmed=False, preview=False, scene=None, allow_parallel=False):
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
    busy = running_jobs()
    if busy and not allow_parallel:
        return {"blocked": True, "reason": "another render job is still running; renders run one at a "
                "time (memory). Wait for it (job_status) or, only if the user asked for parallel "
                "rendering, pass allow_parallel=True", "running": busy}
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
    return _track(p, job)


def job_status(job):
    """Parse the job log: last progress line, frames saved, finished flag."""
    if job.get("inline"):
        return {"finished": True, "saved": [job["output"]], "n_saved": 1, "last": "inline", "errors": []}
    txt = open(job["log"], errors="ignore").read() if os.path.exists(job["log"]) else ""
    lines = [l for l in txt.splitlines() if l.strip()]
    saved = [l.split("Saved:", 1)[1].strip(" '\"") for l in lines if "Saved:" in l]   # 5.x prefixes a timestamp
    prog = [l for l in lines if "Sample" in l or "Rendered" in l or "Fra:" in l]
    rep = {"finished": "Blender quit" in txt, "saved": saved[-5:], "n_saved": len(saved),
           "last": (prog[-1] if prog else (lines[-1] if lines else ""))[-200:],
           "errors": [l for l in lines if "Error" in l or "Traceback" in l][-5:]}
    proc = next((x["proc"] for x in _JOBS if x["job"] is job or x["job"].get("pid") == job.get("pid")), None)
    if proc is not None and proc.poll() is not None:
        rep["finished"] = True                      # also a crash, which never logs "Blender quit"
    if (rep["finished"] and job.get("blend") and os.path.exists(job["blend"])
            and os.path.basename(job["blend"]).startswith("_bpr_")):
        # The render copy the skill wrote (_bpr_job_*/_bpr_queue_*; a blend_copy path passed by
        # the caller is left alone) is an intermediate: delete it once no running job reads it.
        import bpr_state as ST
        busy = [j.get("blend") for j in running_jobs()]
        rep["cleanup"] = ST.discard([job["blend"]], exclude=busy)
    if job.get("queue"):
        done = [l.split(" ", 1)[1] for l in lines if l.startswith("BPR_SCENE_DONE ")]
        cur = [l.split(" ", 1)[1] for l in lines if l.startswith("BPR_SCENE_START ")]
        rep.update(queue=job["queue"], done=done, current=(cur[-1] if cur and cur[-1] not in done else None),
                   remaining=[n for n in job["queue"] if n not in done])
    return rep


_QUEUE_RUNNER = """import bpy, sys, json
jobs = json.load(open(sys.argv[sys.argv.index("--") + 1]))
for name, out, frame in jobs:
    sc = bpy.data.scenes[name]
    print("BPR_SCENE_START " + name, flush=True)
    sc.render.filepath = out.replace("####", "%04d" % frame)   # write_still does not expand ####
    sc.frame_set(frame)
    bpy.ops.render.render(write_still=True, scene=name)
    print("BPR_SCENE_DONE " + name, flush=True)
"""


def render_shots(output_dir, confirmed=False, shots=None, mode="final", ext="png", parallel=False):
    """Render every shot scene (scenes tagged by bpr_scene.new_shot, plus the main scene if it
    has a camera). Same gate as background(): needs confirmed=True.

    Default: a render QUEUE — one background Blender process loads the saved copy once and
    renders the scenes one after another (job_status() shows done / current / remaining).
    parallel=True starts one process per scene at the same time; it multiplies RAM/VRAM use by
    the number of scenes, so use it only when the user explicitly asked for parallel rendering.
    mode: render preset applied to each scene before saving the job copy ("final" | "hero")."""
    if not confirmed:
        return {"blocked": True, "reason": "ask the user before rendering; call again with confirmed=True"}
    busy = running_jobs()
    if busy and not parallel:
        return {"blocked": True, "reason": "a render job is still running; wait for it (job_status) — "
                "renders run one at a time", "running": busy}
    scenes = [sc for sc in bpy.data.scenes
              if sc.camera is not None and not (shots and sc.name not in shots and sc.get("bpr_shot") not in shots)]
    if not scenes:
        return {"blocked": True, "reason": "no scene with a camera matches `shots`"}
    for sc in scenes:
        with bpy.context.temp_override(scene=sc, view_layer=sc.view_layers[0]):
            configure(mode)
    os.makedirs(output_dir, exist_ok=True)
    outs = {sc.name: os.path.join(output_dir, f"{sc.get('bpr_shot') or sc.name}_####.{ext}") for sc in scenes}
    if parallel:
        jobs = [background(outs[sc.name], confirmed=True, scene=sc.name, allow_parallel=True) for sc in scenes]
        return {"mode": "parallel", "jobs": jobs, "count": len(jobs)}
    stamp = time.strftime("%Y%m%d_%H%M%S")
    blend_copy = os.path.join(output_dir, f"_bpr_queue_{stamp}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_copy, copy=True, compress=False)
    plan = os.path.join(output_dir, f"_bpr_queue_{stamp}.json")
    runner = os.path.join(output_dir, f"_bpr_queue_{stamp}.py")
    with open(plan, "w") as f:
        json.dump([[sc.name, outs[sc.name], sc.frame_current] for sc in scenes], f)
    with open(runner, "w") as f:
        f.write(_QUEUE_RUNNER)
    log = os.path.join(output_dir, f"_bpr_queue_{stamp}.log")
    cmd = [bpy.app.binary_path, "--background", blend_copy, "--python", runner, "--", plan]
    p = subprocess.Popen(cmd, stdout=open(log, "w"), stderr=subprocess.STDOUT)
    job = {"pid": p.pid, "log": log, "blend": blend_copy, "output": output_dir, "started": stamp,
           "queue": [sc.name for sc in scenes]}
    with open(log + ".job.json", "w") as f:
        json.dump(job, f)
    return {"mode": "queue", "job": _track(p, job), "count": len(scenes), "order": job["queue"]}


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


# ------------------------------------------------------------------ look calibration (no references needed)
#
# The house look is defined by the bundled reference library (references/visual-language.md):
# the user does not have to supply pictures. These targets are its measurable part, read on
# the scene's own view (AgX + look + exposure, compositor off), display-referred sRGB 0..1:
#   light theme: seamless sweep median 0.80-0.86 (#CC-#DB; the approved PCB renders measured
#                0.80-0.85, the dull ones 0.74-0.75), product highlights just below clipping,
#                colour parts keep their chroma;
#   dark theme:  background <= #1A, product carved by rims.
# A scene that misses them reads grey and dull even when every material is right: a light
# sweep rendered at ~0.70 (#B3) drags the whole frame half a stop down and the product's
# colours look muddy. calibrate_look() measures and moves the scene's exposure toward the
# target (a few small preview renders), then reports what light changes are still needed.
LOOK_TARGETS = {
    "light": {"bg": 0.83, "bg_tol": 0.03, "product": (0.42, 0.66), "clip_max": 0.03, "dark_max": 0.10},
    "dark": {"bg": 0.17, "bg_tol": 0.05, "product": (0.28, 0.60), "clip_max": 0.03, "dark_max": 0.45},
}
# Dark target: photographed dark sets are charcoal, not black — wall #1A-#26, a pool of light on
# the floor up to #40-#55 around the product; the sweep's median sits near 0.17 (sRGB). A target
# near 0.06 renders as flat black paint. The dark lever is the backdrop-only BG_pool (it keeps
# the radial falloff); a uniform overhead fill would flatten it.
# Why two levers. Under AgX, raising the exposure to brighten a dim sweep also pushes the product
# up the shoulder of the curve, where AgX desaturates: measured on a green PCB, +0.8 EV moved
# the sweep only 0.755 -> 0.82 while the mask's saturation fell 0.58 -> 0.53. So the exposure is
# set for the PRODUCT (its median inside the target band) and the sweep is brought to its target
# with a backdrop-only overhead fill (light-linked to the backdrop, it never touches the product;
# the BG_wash lights aim at the back wall and barely reach the floor a high camera sees: x5 on
# them moved that floor 0.739 -> 0.747).


def _render_view(sc, path, scale, samples):
    """Small render of `sc` with its own view transform, compositor off; returns (h, w, 3) float."""
    import numpy as np
    r, im = sc.render, sc.render.image_settings
    keep = dict(pct=r.resolution_percentage, spp=sc.cycles.samples, fmt=im.file_format,
                depth=im.color_depth, mode=im.color_mode, comp=r.use_compositing)
    try:
        r.resolution_percentage = min(scale, keep["pct"]) if keep["pct"] else scale
        sc.cycles.samples = min(samples, keep["spp"])
        r.use_compositing = False
        with bpy.context.temp_override(scene=sc, view_layer=sc.view_layers[0]):
            bpy.ops.render.render(scene=sc.name)
        rr = bpy.data.images["Render Result"]
        im.file_format = "PNG"; im.color_depth = "8"; im.color_mode = "RGB"
        rr.save_render(path, scene=sc)
    finally:
        r.resolution_percentage, sc.cycles.samples = keep["pct"], keep["spp"]
        r.use_compositing = keep["comp"]
        im.file_format, im.color_depth, im.color_mode = keep["fmt"], keep["depth"], keep["mode"]
    return _load_rgb8(path).astype(np.float32) / 255.0


def _look_stats(img, mask):
    import numpy as np
    lum = img @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    mx, mn = img.max(-1), img.min(-1)
    sat = (mx - mn) / np.maximum(mx, 1e-4)
    bg = ~mask
    prod_chroma = mask & (sat > 0.18) & (mx > 0.08)
    return {
        "bg_share": round(float(bg.mean()), 3),
        "bg_median": round(float(np.median(lum[bg])), 3) if bg.any() else None,
        "product_median": round(float(np.median(lum[mask])), 3) if mask.any() else None,
        "product_clipped": round(float((mx[mask] > 0.985).mean()), 4) if mask.any() else None,
        "product_dark": round(float((lum[mask] < 0.06).mean()), 4) if mask.any() else None,
        "product_colour_share": round(float(prod_chroma.sum() / max(mask.sum(), 1)), 3),
        "product_colour_saturation": round(float(np.median(sat[prod_chroma])), 3) if prod_chroma.any() else None,
    }


def _lin(v):
    return ((v + 0.055) / 1.055) ** 2.4 if v > 0.04045 else v / 12.92


def calibrate_look(scene=None, path=None, theme=None, max_iter=3, scale=30, samples=24, apply=True):
    """Bring a shot to the house look without any reference image.

    Renders the scene small (its own camera, view transform and look; compositor off) and
    measures the background median and the product (silhouette from product_mask). One lever
    per iteration, at most `max_iter` iterations (each a small render — on a heavy file call it
    again while `converged` is False rather than raising max_iter past the MCP time limit):
      1. exposure, only while the product median is outside LOOK_TARGETS[theme]["product"]
         (never brightening while product highlights clip);
      2. a backdrop-only overhead fill (bpr_studio.backdrop_fill, created on demand), until the
         background median is within bg_tol of LOOK_TARGETS[theme]["bg"].
    Macro frames (< 12 % background) only get step 1. Returns the stats per iteration, the
    exposure and bg-light factor applied, and hints for what light changes are still needed:
      product clipping   -> lower the key/rim (bpr_studio.scale_lights(0.8, "key"))
      product crushed    -> more fill (scale_lights(1.3, "fill"))
      low colour saturation on a coloured product -> veil: check the lens (70-135 mm), the
                            camera height and bpr_studio.veil_check()
    Run it on every shot scene after the studio is built (stage 7), before the compositor.
    """
    import math
    import bpr_studio as S
    sc = scene or bpy.context.scene
    theme = theme or sc.get("bpr_theme") or "light"
    T = LOOK_TARGETS[theme]
    lo, hi = T["product"]
    base = path or os.path.join(tempfile.gettempdir(), f"bpr_look_{sc.name}.png")
    vs = sc.view_settings
    exp0 = vs.exposure
    with bpy.context.temp_override(scene=sc, view_layer=sc.view_layers[0]):
        rig = bpy.data.collections.get(S.rig_name())
    bg_rig = [o for o in (rig.all_objects if rig else []) if o.type == "LIGHT"]
    bg_lights = [o for o in bg_rig if o.get("bpr_role") == "bg"]
    bg_fill = next((o for o in bg_rig if o.get("bpr_role") == "bg_fill"), None)
    if theme == "dark":
        bg_fill = next((o for o in bg_rig if o.get("bpr_role") == "bg_pool"), None) or bg_fill
    bg_factor = bg_fill.data.energy if bg_fill else 0.0
    pts = []                       # (fill energy, measured sweep median) for the secant step
    hist, mask, converged = [], None, False
    for i in range(max_iter + 1):
        img = _render_view(sc, base, scale, samples)
        h, w = img.shape[:2]
        if mask is None or mask.shape != (h, w):
            try:
                mask = product_mask(sc, w, h)
            except Exception:
                mask = _rect_mask(sc, h, w)
        st = _look_stats(img, mask)
        st["exposure"] = round(vs.exposure, 3)
        st["bg_fill_energy"] = round(bg_factor, 4)
        hist.append(st)
        pm, bgm = st["product_median"], st["bg_median"]
        clipped = (st["product_clipped"] or 0) > T["clip_max"]
        has_bg = bgm is not None and st["bg_share"] >= 0.12
        prod_ok = pm is None or lo <= pm <= hi or (pm < lo and clipped)
        bg_ok = not has_bg or abs(bgm - T["bg"]) <= T["bg_tol"] or not (bg_lights or rig)
        if prod_ok and bg_ok:
            converged = True
            break
        if not apply or i == max_iter:
            break
        if not prod_ok:
            tgt = (lo + hi) / 2
            step = max(-1.0, min(1.0, 0.8 * math.log2(_lin(tgt) / max(_lin(pm), 1e-4))))
            vs.exposure += step
        else:
            # the sweep around the product: a backdrop-only overhead fill (bpr_studio.backdrop_fill),
            # created dark so the first measured point is (0, current median)
            ratio = _lin(T["bg"]) / max(_lin(bgm), 1e-4)
            fill = S.backdrop_fill(sc, energy=0.0) if bg_fill is None else bg_fill
            if fill is not None:
                bg_fill = fill
                pts.append((fill.data.energy, bgm))
                key = next((o for o in bg_rig if o.get("bpr_role") == "key"), None)
                e1 = fill.data.energy
                if len(pts) >= 2 and abs(pts[-1][1] - pts[-2][1]) > 1e-3 and pts[-1][0] != pts[-2][0]:
                    # secant step on (energy, sweep median): the AgX response is far from linear
                    (e0, b0), (e1, b1) = pts[-2], pts[-1]
                    e_new = e1 + (T["bg"] - b1) * (e1 - e0) / (b1 - b0)
                    e_new = min(max(e_new, 0.25 * e1), 4.0 * e1) if e1 > 0 else max(e_new, 0.0)
                elif e1 <= 0:
                    e_new = (key.data.energy if key else 1.0) * (6.0 * (ratio - 1.0) if ratio > 1 else 0.0)
                else:
                    e_new = e1 * 2.0 ** max(-2.0, min(2.5, 3.0 * math.log2(ratio)))
                fill.data.energy = max(e_new, 0.0)
                bg_factor = fill.data.energy
            else:
                ev = max(-1.0, min(1.5, 1.6 * math.log2(ratio)))
                for o in bg_lights:
                    o.data.energy *= 2.0 ** ev
    last = hist[-1]
    hints = []
    if last["bg_median"] is not None and last["bg_share"] >= 0.12 and abs(last["bg_median"] - T["bg"]) > T["bg_tol"]:
        hints.append(f"background median {last['bg_median']} vs target {T['bg']}: "
                     + ("call calibrate_look again" if (bg_fill or bg_lights) else
                        "this shot has no backdrop rig — adjust the backdrop colour or exposure by hand"))
    if (last["product_clipped"] or 0) > T["clip_max"]:
        hints.append("product highlights clip: lower key/rim (scale_lights(0.8, 'key')) or swing them out of "
                     "the mirror direction; then run calibrate_look again")
    if (last["product_dark"] or 0) > T["dark_max"]:
        hints.append("product shadow side crushed: scale_lights(1.3, 'fill')")
    if last["product_colour_share"] > 0.15 and (last["product_colour_saturation"] or 1) < 0.35:
        hints.append("coloured parts look washed (low saturation): typical of a wide lens or a high camera "
                     "reflecting the bright sweep in glossy faces — use 85-135 mm, lower the camera, run "
                     "bpr_studio.veil_check() on " + base)
    cam = sc.camera
    if cam and cam.data.type == "PERSP" and cam.data.lens < 70:
        hints.append(f"camera lens {cam.data.lens:.0f} mm: use 70-135 mm (same framing from further away)")
    if last["bg_share"] < 0.12:
        hints.append("frame is almost all product (macro): background not measured")
    return U.report(scene=sc.name, theme=theme, target_bg=T["bg"], target_product=list(T["product"]),
                    converged=converged, exposure_before=round(exp0, 3), exposure_after=round(vs.exposure, 3),
                    bg_fill_energy=round(bg_factor, 4), iterations=hist, preview=base,
                    hints=hints or ["look OK"])


# ------------------------------------------------------------------ form check
# The exposure check says whether the frame is exposed right; it cannot say whether the light
# describes the product's form. form_check measures the rules from references/light-principles.md
# (Light for Visual Artists, ch. 1, 5, 6, 12) on the rendered pixels, using the true surface
# normals behind each product pixel:
#   - terminator / modelling: the lit side must be clearly brighter than the band where the key
#     grazes the surface (n.L ~ 0). Too much fill, or a key behind the camera, erases that band
#     and the product reads as ambient-lit (the commonest "looks CG" cause).
#   - plane hierarchy: under an overhead key, faces turned to the key (top) are brightest, the
#     side facing the key next, the far side darkest. Equal values = flat.
#   - contact shadow: the floor next to the lower silhouette should be clearly darker than the
#     rest of the backdrop (the base shadow grounds the object); a floating product skips it.
# Every metric is computed per object and then pooled, so a black IC next to a white case does
# not pass for "contrast": albedo differences between parts cancel out, only light remains.
# Thresholds were set on synthetic scenes (tests/test_form.py; sphere + cube, soft_highkey,
# hero_34): the default build gives modelling 1.54, planes stepped, contact 0.61; fill x6 gives
# modelling 1.21 and unstepped planes; the key moved to the camera 0.63; a flat world with the
# key at 0.15 gives 1.00 and contact 1.00; the product lifted 0.24 L skips the contact test.

FORM_MODELLING_MIN = 1.30     # median(lit) / median(terminator band), per object
FORM_PLANE_STEP = 1.08        # top and key side must each beat the far side by this factor
FORM_CONTACT_MAX = 0.80       # contact ring p10 / backdrop median (lower = darker contact)
FORM_RANGE_MIN = 1.25         # product p95 / p5; a ratio, so a white product in high-key still passes


def _save_grey(lum, path):
    """Write an (h, w) display-referred luminance array (top row first) as a grey PNG."""
    import numpy as np
    h, w = lum.shape
    out = bpy.data.images.new("_bpr_grey", w, h)
    try:
        y = np.clip(lum[::-1], 0.0, 1.0).astype(np.float32).ravel()
        out.pixels.foreach_set(np.column_stack([y, y, y, np.ones_like(y)]).ravel())
        out.filepath_raw, out.file_format = path, "PNG"
        out.save()
    finally:
        bpy.data.images.remove(out)
    return path


def _dilate(mask, r):
    import numpy as np
    m = mask.copy()
    for _ in range(r):
        n = m.copy()
        n[1:] |= m[:-1]; n[:-1] |= m[1:]; n[:, 1:] |= m[:, :-1]; n[:, :-1] |= m[:, 1:]
        m = n
    return m


def _key_light(sc):
    import bpr_studio as S
    coll = bpy.data.collections.get(S.rig_name(sc))
    objs = coll.all_objects if coll else sc.objects
    keys = [o for o in objs if o.type == "LIGHT" and o.get("bpr_role") == "key" and not o.hide_render]
    if not keys:   # a user's own rig: the brightest visible light
        keys = sorted((o for o in sc.objects if o.type == "LIGHT" and not o.hide_render),
                      key=lambda o: -o.data.energy)
    return keys[0] if keys else None


def form_check(path=None, scene=None, scale=30, samples=24, max_samples=3000, render=True,
               grey=True):
    """Does the light describe the product's form? (references/light-principles.md, *Render critique*)

    render=True renders a small preview of `scene` with its own view to `path`; render=False
    reads an existing view PNG at `path` (e.g. the `<fc>_view.png` that exposure_check wrote —
    no second render). Samples up to `max_samples` product pixels, ray-casts each to get the
    object and surface normal, and measures per object:
      modelling      median luminance of lit faces (n.L > 0.55) / terminator band (|n.L| < 0.15)
      term_vs_shadow terminator band / shadow side (n.L < -0.35); <= ~1 is what the eye expects
                     (the terminator is the darkest band), informative only
      planes         medians of top (n.z > 0.75), key side and far side (vertical faces)
    plus the contact ring (backdrop just outside the lower silhouette) against the backdrop
    median, the product's tonal range (p5/p50/p95) and a greyscale copy (`<path>_grey.png`) for
    the squint test. Returns {ok, checks{...}, hints[...], grey}."""
    import numpy as np
    from mathutils import Vector
    import bpr_studio as S
    sc = scene or bpy.context.scene
    cam = sc.camera
    if cam is None:
        raise RuntimeError(f"scene {sc.name!r} has no camera")
    path = path or os.path.join(tempfile.gettempdir(), f"_bpr_form_{sc.name}.png")
    if render:
        img = _render_view(sc, path, scale, samples)
    else:
        img = _load_rgb8(path).astype(np.float32) / 255.0
    h, w = img.shape[:2]
    lum = img @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    out = {"scene": sc.name, "view": path, "checks": {}, "hints": []}
    if grey:
        out["grey"] = _save_grey(lum, os.path.splitext(path)[0] + "_grey.png")
    try:
        mask = product_mask(sc, w, h)
    except Exception as e:  # noqa: BLE001
        out.update(ok=None, error=f"product mask: {e}")
        return out
    if mask.sum() < 50:
        out.update(ok=None, error="product covers < 50 pixels; render larger (scale=)")
        return out
    pl = lum[mask]
    out["checks"]["range"] = {"p5": round(float(np.percentile(pl, 5)), 3),
                              "p50": round(float(np.median(pl)), 3),
                              "p95": round(float(np.percentile(pl, 95)), 3)}

    # ---- normals behind the product pixels
    key = _key_light(sc)
    prod = {o.name for o in U.product_objects(sc)}
    ys, xs = np.nonzero(mask)
    sel = np.random.default_rng(0).choice(len(xs), min(max_samples, len(xs)), replace=False)
    dg = U.depsgraph_for(sc)
    per = {}
    if key is not None:
        kmw = key.matrix_world
        sun_dir = (kmw.to_3x3() @ Vector((0, 0, 1))).normalized() if key.data.type == "SUN" else None
        for (orig, d), x, y in zip(S._pixel_rays(sc, cam, zip(xs[sel], ys[sel]), w, h), xs[sel], ys[sel]):
            ok, loc, nrm, _i, ob, _m = sc.ray_cast(dg, orig, d)
            if not ok or ob is None:
                continue
            name = ob.original.name if hasattr(ob, "original") else ob.name
            if prod and name not in prod:
                continue
            n = nrm.normalized()
            if n.dot(d) > 0:
                n = -n
            L = sun_dir if sun_dir is not None else (kmw.translation - loc).normalized()
            kh = Vector((L.x, L.y, 0.0))
            kh = kh.normalized() if kh.length > 1e-6 else Vector((0, 0, 0))
            per.setdefault(name, []).append((n.dot(L), n.z, Vector((n.x, n.y, 0)).dot(kh), float(lum[y, x])))

    def med(v):
        return float(np.median(v)) if len(v) else None

    mods, tvs, planes_ok, planes_n, top_dark, wsum = [], [], 0, 0, 0, 0
    detail = {}
    for name, rows in per.items():
        a = np.array(rows, np.float32)
        nl, nz, side, l = a[:, 0], a[:, 1], a[:, 2], a[:, 3]
        lit, term, shad = l[nl > 0.55], l[np.abs(nl) < 0.15], l[nl < -0.35]
        vert = np.abs(nz) < 0.35
        top, ks, fs = l[nz > 0.75], l[vert & (side > 0.3)], l[vert & (side < -0.3)]
        d = {"n": len(rows)}
        if len(lit) >= 8 and len(term) >= 8 and med(term) > 1e-3:
            d["modelling"] = round(med(lit) / med(term), 3)
            mods.append((d["modelling"], len(rows)))
            if len(shad) >= 8 and med(shad) > 1e-3:
                d["term_vs_shadow"] = round(med(term) / med(shad), 3)
                tvs.append((d["term_vs_shadow"], len(rows)))
        if len(fs) >= 8 and med(fs) > 1e-3 and (len(top) >= 8 or len(ks) >= 8):
            planes_n += 1
            t, k, f = med(top), med(ks), med(fs)
            d["planes"] = {"top": None if t is None or len(top) < 8 else round(t, 3),
                           "key_side": None if k is None or len(ks) < 8 else round(k, 3),
                           "far_side": round(f, 3)}
            good = all(v is None or v >= f * FORM_PLANE_STEP
                       for v in (d["planes"]["top"], d["planes"]["key_side"]))
            planes_ok += good
            if d["planes"]["top"] is not None and d["planes"]["key_side"] is not None \
                    and d["planes"]["top"] < 0.9 * d["planes"]["key_side"]:
                top_dark += 1
        if len(d) > 1:
            detail[name] = d
        wsum += len(rows)

    def wmed(pairs):
        if not pairs:
            return None
        v = np.array([p[0] for p in pairs]); wt = np.array([p[1] for p in pairs], float)
        o = np.argsort(v); c = np.cumsum(wt[o]) / wt.sum()
        return round(float(v[o][np.searchsorted(c, 0.5)]), 3)

    m = wmed(mods)
    out["checks"]["modelling"] = {"value": m, "min": FORM_MODELLING_MIN,
                                  "ok": None if m is None else m >= FORM_MODELLING_MIN,
                                  "objects": len(mods)}
    t = wmed(tvs)
    out["checks"]["terminator_vs_shadow"] = {"value": t, "note": "<= 1.0: the terminator is the darkest band (expected)"}
    out["checks"]["planes"] = {"ok": None if planes_n == 0 else planes_ok >= 0.6 * planes_n,
                               "objects_ok": planes_ok, "objects": planes_n, "top_darker_than_side": top_dark}
    # the biggest objects carry the read; keep the report small
    big = sorted(detail.items(), key=lambda kv: -kv[1]["n"])[:5]
    out["checks"]["objects"] = dict(big)

    # ---- contact shadow
    objs = U.product_objects(sc)
    info = U.bbox_info(objs, sc)
    L = float(info["max_dim"]) or 1.0
    floor_z = 0.0
    cyc = [o for o in sc.objects if o.name.startswith("STUDIO_cyc") and o.type == "MESH"]
    if cyc:
        floor_z = min((o.matrix_world @ Vector(c)).z for o in cyc for c in o.bound_box)
    lift = info["min"].z - floor_z
    if lift > 0.03 * L:
        out["checks"]["contact"] = {"skipped": f"product floats {lift / L:.2f} L above the floor",
                                    "note": "its shadow should be lighter and softer than a contact shadow"}
    else:
        r = max(2, int(round(0.012 * h)))
        ring = _dilate(mask, r) & ~mask
        rows = np.nonzero(mask.any(1))[0]
        cy = (rows.min() + rows.max()) / 2.0
        ring[: int(cy)] = False
        bg = ~_dilate(mask, 4 * r)
        if ring.sum() >= 10 and bg.sum() >= 10:
            c10 = float(np.percentile(lum[ring], 10))
            bgm = float(np.median(lum[bg]))
            ratio = c10 / max(bgm, 1e-4)
            out["checks"]["contact"] = {"value": round(ratio, 3), "max": FORM_CONTACT_MAX,
                                        "contact_p10": round(c10, 3), "backdrop_median": round(bgm, 3),
                                        "ok": ratio <= FORM_CONTACT_MAX}
        else:
            out["checks"]["contact"] = {"skipped": "no backdrop visible below the product"}

    # ---- verdict and hints
    H = out["hints"]
    c = out["checks"]
    if c["modelling"]["ok"] is False:
        H.append(f"flat modelling ({m} < {FORM_MODELLING_MIN}): fill is erasing the terminator — "
                 "scale_lights(0.6, 'fill'), move the key more lateral (az 45-70), or darken the floor "
                 "on the shadow side")
    if c["modelling"]["ok"] is None:
        H.append("modelling not measurable: too few lit/terminator pixels per object (flat-on view, "
                 "or render larger)")
    if c["planes"]["ok"] is False:
        H.append("planes do not step top > key side > far side: raise key elevation or reduce fill")
    if c["planes"]["top_darker_than_side"]:
        H.append("top faces darker than the key side: key too low; raise its elevation (50-65)")
    if t is not None and t > 1.15:
        H.append(f"terminator brighter than the shadow side ({t}): strong fill from the key side; "
                 "the darkest band sits on the far side, so the form reads less round")
    ct = c.get("contact", {})
    if ct.get("ok") is False:
        H.append(f"weak contact shadow ({ct['value']} > {FORM_CONTACT_MAX}): the product hovers — "
                 "lower floor fill / BG lights near the base, smaller or farther key, check the base touches the floor")
    rg = c["range"]
    if rg["p95"] < FORM_RANGE_MIN * max(rg["p5"], 1e-3):
        H.append(f"narrow tonal range on the product (p95/p5 = {rg['p95'] / max(rg['p5'], 1e-3):.2f} "
                 f"< {FORM_RANGE_MIN}): it reads flat in the grey preview")
    flags = [v.get("ok") for k, v in c.items() if isinstance(v, dict) and k in ("modelling", "planes", "contact")]
    out["ok"] = None if all(f is None for f in flags) else all(f is not False for f in flags)
    return out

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

# Blender's False Color view transform (AgX-based, measured on 5.2 with an emission ramp): colour
# of each band and its range in EV relative to middle grey 0.18, after the scene exposure.
EV_BANDS = [
    ("black", -99.0, -10.3), ("blue", -10.3, -6.9), ("azure", -6.9, -4.45), ("cyan", -4.45, -1.65),
    ("green", -1.65, -0.18), ("grey", -0.18, 0.33), ("lime", 0.33, 1.15), ("yellow", 1.15, 2.45),
    ("orange", 2.45, 4.33), ("red", 4.33, 6.1), ("white", 6.1, 99.0)]


def _product_rect(sc, objs):
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector
    xs, ys = [], []
    for o in objs:
        for b in o.bound_box:
            p = world_to_camera_view(sc, sc.camera, o.matrix_world @ Vector(b))
            xs.append(p.x); ys.append(p.y)
    if not xs:
        return None
    return max(0.0, min(xs)), max(0.0, min(ys)), min(1.0, max(xs)), min(1.0, max(ys))


def exposure_check(path, scale=40, samples=32, false_color=True):
    """Look-dev exposure check, the scripted version of Color Management → View → False Color.

    Renders the active camera small, saves `path` with the False Color view transform (each
    exposure band in its own colour: the quickest way to see a glare sheet, a crushed shadow
    side or a backdrop that is too hot), and measures the scene-linear frame in EV relative to
    middle grey (scene exposure included) for the product (its projected bounding box) and the
    rest of the frame. The scene's own view transform is restored afterwards, so finals are
    never rendered in False Color.
    Returns the share of each False Color band (EV_BANDS: black … white) per region plus hints.
    Reading it (EV relative to middle grey): grey ≈ 0, green/lime ±1, yellow +1.2…+2.5,
    orange +2.5…+4.3, red +4.3…+6.1, white = clipped; cyan/azure/blue/black = −1.7 … −10.
    Rules of thumb for product shots:
      product red+white > 3 %   → a key/rim reflecting in glossy faces (lower it, swing it out of
                                   the mirror direction, or raise roughness); top/iso views of
                                   PCBs are the usual culprit
      product black+blue > 8 %  → shadow side has no fill / bounce
      high-key backdrop         → mostly yellow/orange; white means it clips
    """
    import numpy as np
    sc = bpy.context.scene
    r, vs, im = sc.render, sc.view_settings, sc.render.image_settings
    keep = dict(pct=r.resolution_percentage, spp=sc.cycles.samples, fmt=im.file_format,
                depth=im.color_depth, mode=im.color_mode, vt=vs.view_transform, look=vs.look)
    r.resolution_percentage = min(scale, keep["pct"])
    sc.cycles.samples = min(samples, keep["spp"])
    t = time.time()
    try:
        bpy.ops.render.render()
        rr = bpy.data.images["Render Result"]
        exr = os.path.join(tempfile.gettempdir(), "_bpr_expo.exr")
        im.file_format = "OPEN_EXR"; im.color_depth = "32"; im.color_mode = "RGB"
        rr.save_render(exr)
        if false_color:
            im.file_format = "PNG"; im.color_depth = "8"
            try:
                vs.view_transform = "False Color"
                rr.save_render(path)
            finally:
                vs.view_transform = keep["vt"]
                try:
                    vs.look = keep["look"]
                except TypeError:
                    pass
    finally:
        r.resolution_percentage, sc.cycles.samples = keep["pct"], keep["spp"]
        im.file_format, im.color_depth, im.color_mode = keep["fmt"], keep["depth"], keep["mode"]
    img = bpy.data.images.load(exr, check_existing=False)
    w, h = img.size
    px = np.empty(w * h * 4, np.float32); img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    px = px.reshape(h, w, 4)
    Y = 0.2126 * px[..., 0] + 0.7152 * px[..., 1] + 0.0722 * px[..., 2]
    ev = np.log2(np.maximum(Y, 1e-8) / 0.18) + vs.exposure
    objs = [o for o in sc.objects if o.type == "MESH" and not o.name.startswith("STUDIO_") and o.visible_get()]
    mask = np.zeros((h, w), bool)
    rect = _product_rect(sc, objs) if sc.camera else None
    if rect:
        x0, y0, x1, y1 = rect
        mask[int(y0 * h):int(np.ceil(y1 * h)), int(x0 * w):int(np.ceil(x1 * w))] = True
    def bands(sel):
        n = max(int(sel.sum()), 1)
        return {lab: round(float(((ev >= lo) & (ev < hi) & sel).sum()) / n, 4) for lab, lo, hi in EV_BANDS}
    prod, rest = bands(mask), bands(~mask)
    hints = []
    if prod["red"] + prod["white"] > 0.03:
        hints.append("product highlights too strong (red/white in False Color): lower or swing the light "
                     "reflecting in glossy faces (check glare_guard_moved, scale_lights(0.7, 'rim'/'key')), "
                     "or raise roughness")
    if prod["black"] + prod["blue"] > 0.08:
        hints.append("product shadow side crushed (black/blue): add fill/bounce (scale_lights(1.3, 'fill'))")
    if sc.get("bpr_preset", "") in ("soft_highkey", "pcb_clean") and \
            rest["yellow"] + rest["orange"] + rest["red"] < 0.5:
        hints.append("high-key backdrop not bright enough (should read yellow/orange): raise the bg light or exposure")
    if rest["white"] > 0.2:
        hints.append("backdrop clipping (white): lower the bg light")
    return {"false_color": path if false_color else None, "seconds": round(time.time() - t, 1),
            "product_rect": [round(v, 3) for v in rect] if rect else None,
            "product": prod, "background": rest, "hints": hints or ["exposure OK"]}

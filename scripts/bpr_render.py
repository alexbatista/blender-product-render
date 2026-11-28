"""Render settings, preview renders and background render jobs.

    import bpr_render as R
    R.configure("preview")                      # fast look-dev (GPU, 64 spp, denoise)
    R.configure("final", transparent=False)     # stills: 512 spp adaptive, 16-bit PNG
    R.configure("animation", video=True)        # 192 spp + denoise, PNG sequence (+ optional MP4)
    R.preview("C:/.../preview.png", scale=50)   # quick look you can stage & inspect
    job = R.background(output="C:/.../final_####.png", animation=False)   # non-blocking
    R.job_status(job)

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


def background(output, animation=False, frame=None, blend_copy=None, extra_python=None):
    """Save a copy of the current scene and render it in a separate background Blender process.

    output: path with #### for frame numbers (e.g. C:/renders/florence_####.png).
    Returns a job dict for job_status(). The user's session keeps running untouched.
    """
    exe = bpy.app.binary_path
    if not exe or os.path.basename(exe).lower().startswith("python"):
        # bpy imported as a Python module: there is no Blender executable to spawn.
        sc = bpy.context.scene
        sc.render.filepath = output
        if animation:
            bpy.ops.render.render(animation=True)
        else:
            if frame is not None:
                sc.frame_set(frame)
            bpy.ops.render.render(write_still=True)
        return {"pid": None, "inline": True, "output": output,
                "note": "bpy module has no executable; rendered inline (blocking)"}
    base = os.path.dirname(output) or tempfile.gettempdir()
    os.makedirs(base, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    blend_copy = blend_copy or os.path.join(base, f"_bpr_job_{stamp}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_copy, copy=True, compress=False)
    log = os.path.join(base, f"_bpr_job_{stamp}.log")
    cmd = [bpy.app.binary_path, "--background", blend_copy, "--render-output", output]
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

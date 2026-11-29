"""Shot scenes: every new shot gets its own Blender scene with the standard setup.

    import bpr_scene as SC
    SC.new_shot("iso_top", shot="iso", projection="orthographic")          # preset camera
    SC.new_shot("ref_pin", source="reference", reference=r"C:/.../pin.jpg")  # match a picture
    SC.new_shot("my_view", source="view")             # the user's current 3D viewport
    SC.new_shot("cam_copy", source="camera", camera="CAM_hero_34")          # an existing camera
    SC.list_shots(); SC.activate("iso_top")

Why one scene per shot: the product (geometry, materials, fixes) is shared, but camera, light
rig, backdrop, world and colour management are per shot. Editing the lights of the iso view must
not move the hero view's key, and every shot must be renderable on its own (bpr_render.
render_shots renders them as separate background jobs). A request for a new view — from a
preset, a reference image, a screenshot of the viewport or the current camera position — always
goes through new_shot(); never re-aim the camera of an existing shot for it.

Standard setup of a shot scene (`SHOT_<name>`, scene["bpr_shot"] = name):
 1. Product collections of the source scene linked in (shared, not copied); rig, camera and
    parked-light collections of other shots are left out.
 2. Units, frame range/fps, resolution and render settings copied from the source scene;
    bpr_render.configure("preview") — look-dev quality, never a final render.
 3. Camera by `source`:
      "preset"    bpr_camera.create(shot, ...)            (default; projection, aspect, az/el...)
      "reference" bpr_reference.analyze + apply_recipe     (camera and studio from the picture)
      "view"      the live 3D viewport (needs the Blender UI): position, rotation, lens /
                  ortho scale. A *screenshot* of the viewport has no numbers in it: use
                  "reference" with the screenshot, or ask the user to keep that view open.
      "camera"    copy of an existing camera object (position, lens, DOF, projection)
 4. Studio: bpr_studio.build(preset) — preset defaults to the source scene's preset; the rig,
    backdrop and world are this scene's own (STUDIO_RIG_<name>, STUDIO_cyc_<name>).
 5. Report: run bpr_render.exposure_check() next; do not render until the user says so.

Caveat: presets with "float" move the shared PRODUCT_ROOT, i.e. the product in every scene.
"""
import bpy
import math
from contextlib import contextmanager
import bpr_util as U

SKIP_PREFIXES = ("STUDIO_RIG", "CAMERAS", "OLD_LIGHTS", "BPR_")


@contextmanager
def scene_context(sc):
    """Make `sc` the context scene (and the window's scene when there is a UI)."""
    win = bpy.context.window
    prev = win.scene if win else None
    if win:
        win.scene = sc
    try:
        with bpy.context.temp_override(scene=sc):
            yield sc
    finally:
        pass   # stay on the new scene in the UI; callers can activate() another one


def _product_collections(src):
    out = []
    for c in src.collection.children:
        if c.name.startswith(SKIP_PREFIXES):
            continue
        out.append(c)
    loose = [o for o in src.collection.objects
             if not o.name.startswith(("STUDIO_", "CAM_")) and o.type in ("MESH", "EMPTY", "CURVE")]
    return out, loose


def _copy_settings(src, dst):
    dst.unit_settings.system = src.unit_settings.system
    dst.unit_settings.scale_length = src.unit_settings.scale_length
    dst.unit_settings.length_unit = src.unit_settings.length_unit
    dst.frame_start, dst.frame_end = src.frame_start, src.frame_end
    dst.render.fps = src.render.fps
    r0, r1 = src.render, dst.render
    r1.resolution_x, r1.resolution_y = r0.resolution_x, r0.resolution_y
    r1.resolution_percentage = r0.resolution_percentage
    r1.engine = r0.engine
    for k in ("view_transform", "look", "exposure", "gamma"):
        try:
            setattr(dst.view_settings, k, getattr(src.view_settings, k))
        except Exception:
            pass
    dst.display_settings.display_device = src.display_settings.display_device


def _camera_from_view(name):
    """Camera matching the first 3D viewport (position, rotation, lens or ortho scale)."""
    wm = bpy.context.window_manager
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type != "VIEW_3D":
                continue
            space = area.spaces.active
            r3d = space.region_3d
            cd = bpy.data.cameras.new(name)
            cam = bpy.data.objects.new(name, cd)
            U.ensure_collection(U.scene_collection_name("CAMERAS")).objects.link(cam)
            cam.matrix_world = r3d.view_matrix.inverted()
            if r3d.is_perspective:
                cd.type = "PERSP"
                cd.sensor_width = 36.0
                cd.lens = space.lens / 2.0       # viewport lens is defined on a 72 mm sensor
            else:
                cd.type = "ORTHO"
                cd.ortho_scale = r3d.view_distance * 72.0 / space.lens
            cd.clip_start, cd.clip_end = space.clip_start, space.clip_end
            bpy.context.scene.camera = cam
            return {"camera": cam.name, "projection": cd.type, "lens_mm": cd.lens,
                    "ortho_scale": cd.ortho_scale if cd.type == "ORTHO" else None}
    raise RuntimeError("no 3D viewport found (Blender UI needed for source='view'); "
                       "use source='reference' with the screenshot instead")


def _camera_copy(src_name, name):
    src = bpy.data.objects[src_name]
    cam = src.copy()
    cam.data = src.data.copy()
    cam.name = cam.data.name = name
    cam.animation_data_clear()
    U.ensure_collection(U.scene_collection_name("CAMERAS")).objects.link(cam)
    bpy.context.scene.camera = cam
    if cam.data.dof.focus_object is not None:
        fe = cam.data.dof.focus_object.copy()
        fe.name = name + "_focus"
        U.ensure_collection(U.scene_collection_name("CAMERAS")).objects.link(fe)
        cam.data.dof.focus_object = fe
    return {"camera": cam.name, "copied_from": src_name}


def new_shot(name, source="preset", shot="hero_34", preset=None, reference=None, camera=None,
             projection=None, aspect=None, copy_from=None, studio_kw=None, **cam_kw):
    """Create SHOT_<name> with the standard setup (module docstring) and make it active."""
    import bpr_camera as C
    import bpr_studio as S
    import bpr_render as R
    src = bpy.data.scenes[copy_from] if copy_from else bpy.context.scene
    tag = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name)
    if any(s.get("bpr_shot") == tag for s in bpy.data.scenes):
        raise ValueError(f"shot {tag!r} exists: pick another name or delete SHOT_{tag} first")
    sc = bpy.data.scenes.new(f"SHOT_{tag}")
    sc["bpr_shot"] = tag
    colls, loose = _product_collections(src)
    for c in colls:
        sc.collection.children.link(c)
    for o in loose:
        sc.collection.objects.link(o)
    _copy_settings(src, sc)
    preset = preset or src.get("bpr_preset") or "soft_highkey"
    rep = {"scene": sc.name, "shot": tag, "source": source, "linked_collections": [c.name for c in colls]}
    with scene_context(sc):
        if aspect:
            C.set_aspect(aspect)
        if source == "preset":
            kw = dict(cam_kw)
            if projection:
                kw["projection"] = projection
            if aspect:
                kw["aspect"] = aspect
            rep["camera"] = C.create(shot, **kw)
            rep["studio"] = S.build(preset, **(studio_kw or {}))
        elif source == "reference":
            import bpr_reference as REF
            a = REF.analyze(reference)
            kw = dict(cam_kw)
            if projection:
                kw["projection"] = projection
            rep["reference"] = {k: a.get(k) for k in ("recipe", "floating", "key_side") if k in a}
            rep["applied"] = REF.apply_recipe(a, shot=shot, **kw)
        elif source == "view":
            rep["camera"] = _camera_from_view(f"CAM_view_{tag}")
            rep["studio"] = S.build(preset, **(studio_kw or {}))
        elif source == "camera":
            rep["camera"] = _camera_copy(camera or src.camera.name, f"CAM_{tag}")
            rep["studio"] = S.build(preset, **(studio_kw or {}))
        else:
            raise ValueError("source must be 'preset', 'reference', 'view' or 'camera'")
        rep["render"] = R.configure("preview")
    rep["next"] = ("bpr_render.exposure_check(path) to check the lighting (False Color); "
                   "do not start the final render until the user asks")
    return U.report(**rep)


def list_shots():
    return [{"scene": s.name, "shot": s.get("bpr_shot"), "camera": s.camera.name if s.camera else None,
             "preset": s.get("bpr_preset")} for s in bpy.data.scenes]


def activate(name):
    """Switch the UI (and context) to a shot by shot name or scene name."""
    sc = bpy.data.scenes.get(name) or next((s for s in bpy.data.scenes if s.get("bpr_shot") == name), None)
    if sc is None:
        raise ValueError(f"no scene/shot {name!r}")
    if bpy.context.window:
        bpy.context.window.scene = sc
    return {"active": sc.name}

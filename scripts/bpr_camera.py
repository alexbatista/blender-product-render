"""Product cameras: shot presets, auto-framing, physical depth of field, aspect presets.

    import bpr_camera as C
    C.create("hero_34")                         # 3/4 elevated, 85 mm, f/8, 4:5 portrait
    C.create("macro", focus="CMP_epoxy_black_10.0x10.0mm", fstop=2.8)
    C.create("top_down", aspect="1:1")
    C.list_shots()

Lens/f-stop are real because the scene is in real metres: 85 mm at f/8 on a 36 mm sensor
behaves like the photograph you are trying to imitate. Long lenses (85–135 mm) keep product
proportions honest; most of the reference set uses them. Wide lenses exaggerate the nearest
corner and make small devices look like toys — avoid below 50 mm unless that is the intent.
"""
import bpy
import math
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
import bpr_util as U

# shot: (azimuth° relative to the product FRONT, elevation°, lens mm, f-stop, roll°, margin, notes)
# azimuth 0 = looking straight at the front face; +35 = camera swung to the product's left side
# (viewer sees front + right-hand side of the product, the classic hero 3/4).
SHOTS = {
    "hero_34": (35, 22, 85, 8.0, 0, 1.18, "3/4 elevated hero; the default product angle (#11 #29 #45 #55 #183)"),
    "hero_34_left": (-35, 22, 85, 8.0, 0, 1.18, "mirror of hero_34"),
    "hero_low": (30, 6, 85, 8.0, 0, 1.2, "near eye-level, product feels monumental (#61 #73 #197); "
                 "a flat product (board, tray) is lifted to 16° so its top face still reads"),
    "front": (0, 4, 135, 11.0, 0, 1.25, "straight-on, almost orthographic; spec sheets, glossy-floor shots (#170 #179 #203)"),
    "side_profile": (90, 3, 135, 11.0, 0, 1.25, "silhouette/profile read"),
    "top_down": (0, 89.9, 85, 8.0, 0, 1.2, "flat lay (#13 #14 #53 #85 #120)"),
    "high_34": (40, 45, 100, 8.0, 0, 1.18, "looking down onto the top face; good for PCBs and control panels"),
    "dutch_float": (30, 18, 85, 8.0, 14, 1.3, "tilted dynamic frame for levitating products (#7 #57 #94)"),
    "macro": (30, 25, 120, 5.6, 0, 1.0, "detail crop with shallow focus (#2 #40 #58 #61 #65 #149 #182 #192)"),
    "crop_edge": (35, 30, 135, 5.6, 0, 1.0, "tight off-centre crop: the feature sits on a third and the product "
                  "bleeds off the frame edge, like a catalogue detail page"),
    "crop_tilt": (40, 26, 120, 5.6, 12, 1.0, "tilted detail crop (dutch angle) with the product leaving the frame; "
                  "dynamic catalogue detail"),
    "back_34": (145, 22, 85, 8.0, 0, 1.18, "rear 3/4: ports, labels, wall mount"),
    "iso": (45, 35.264, 100, 8.0, 0, 1.15, "isometric view from above (35.26° elevation, 45° azimuth); "
            "projection='orthographic' gives a true isometric — watch glossy tops (glare guard, exposure_check)"),
}
FRONTS = {"-Y": -90.0, "+Y": 90.0, "-X": 180.0, "+X": 0.0}

# Projection. Real cameras are perspective (central projection through a lens), so that is the
# default: it is what makes a render read as a photograph. Orthographic (parallel projection)
# has no everyday physical equivalent — only telecentric lenses approximate it over a field no
# larger than the front element — and suits technical/catalogue views, spec sheets, exploded
# diagrams and pixel-exact UI/top-down shots. In Cycles orthographic cameras ignore depth of
# field. Long perspective lenses (135 mm+) are the photographic middle ground.
DEFAULT_PROJECTION = "perspective"

# Depth of field policy.  Plan views — straight top, bottom, front, back or side, the
# angles used for datasheets, manuals and assembly docs — are read as drawings: every
# part must be sharp, so they get no DOF.  Angled ("artistic") shots get DOF by default,
# and the report reminds the user so they can turn it off or change the f-stop.
DOC_SHOTS = ("front", "side_profile", "top_down")

# Detail shots are framed on a feature (focus=) instead of the whole product.
DETAIL_SHOTS = ("macro", "crop_edge", "crop_tilt")
# Frame width as a multiple of the feature size. 1.6x put a 40 mm module edge to edge, and
# its far half fell out of focus even at f/3.2: 2.3x leaves the board around it readable.
DETAIL_FRAME = 2.3
# Off-centre crops: lens shift puts the feature on a third and lets the product leave the
# frame without changing the perspective (a moved camera would change the angle instead).
CROP_SHIFT = {"crop_edge": (0.17, -0.10), "crop_tilt": (-0.15, -0.08)}
# A flat product seen from 6° is a thin sliver (6 % of the frame on a 150 mm board): hero_low
# lifts the camera to this elevation when the product height is under FLAT_RATIO of its length.
FLAT_RATIO = 0.15
FLAT_LOW_EL = 16.0
PLAN_TOL_DEG = 8.0


def is_documentation_view(shot=None, az=None, el=None, ortho=False):
    """True for plan views (orthographic, or perspective within PLAN_TOL_DEG of a
    top/bottom/front/back/side direction)."""
    if ortho or shot in DOC_SHOTS:
        return True
    if el is not None and abs(abs(el) - 90) <= PLAN_TOL_DEG:
        return True                                         # top / bottom
    if el is not None and az is not None and abs(el) <= PLAN_TOL_DEG + 7:
        return min(abs(((az - k) + 180) % 360 - 180) for k in (0, 90, 180, 270)) <= PLAN_TOL_DEG
    return False


def front_azimuth():
    """World azimuth (deg) of the product's front normal; stored on PRODUCT_ROOT['bpr_front']."""
    root = bpy.data.objects.get("PRODUCT_ROOT")
    f = root.get("bpr_front", "-Y") if root else "-Y"
    return FRONTS.get(f, -90.0) if isinstance(f, str) else float(f)


def set_front(axis="-Y"):
    """Declare which world axis the product's front faces (-Y, +Y, -X, +X or an azimuth in deg)."""
    root = bpy.data.objects.get("PRODUCT_ROOT")
    if root is None:
        raise RuntimeError("Run bpr_normalize first (creates PRODUCT_ROOT)")
    root["bpr_front"] = axis
    return {"front": axis, "azimuth": front_azimuth()}
ASPECTS = {"4:5": (1080, 1350), "1:1": (1440, 1440), "3:4": (1200, 1600), "16:9": (1920, 1080),
           "9:16": (1080, 1920), "3:2": (1800, 1200), "2:3": (1200, 1800), "4k": (3840, 2160)}


def nearest_aspect(rx, ry):
    """ASPECTS key closest (in log ratio) to a resolution, e.g. a scene's render size."""
    import math as _m
    r = rx / max(ry, 1)
    return min(ASPECTS, key=lambda k: abs(_m.log((ASPECTS[k][0] / ASPECTS[k][1]) / r)))


def list_shots():
    return {k: v[-1] for k, v in SHOTS.items()}


def set_aspect(aspect="4:5", scale=None):
    """Set the resolution for an aspect preset. scale=None keeps the current resolution %
    (so a deliberately low preview percentage is never silently reset to 100)."""
    r = bpy.context.scene.render
    r.resolution_x, r.resolution_y = ASPECTS[aspect]
    if scale is not None:
        r.resolution_percentage = scale


def _fit_distance(cam, objs, center, direction, margin):
    """Binary-search the distance at which every bbox corner fits inside the frame × margin."""
    sc = bpy.context.scene
    corners = U.world_corners(objs)
    lo, hi = 0.0, 1.0
    info = U.bbox_info(objs)
    hi = max(info["diag"] * 20, 0.05)
    for _ in range(40):
        mid = (lo + hi) / 2
        cam.location = center + direction * mid
        U.look_at(cam, center)
        U.refresh()
        ok = True
        for p in corners:
            v = world_to_camera_view(sc, cam, p)
            half = 0.5 / margin
            if v.z <= 0 or abs(v.x - 0.5) > half or abs(v.y - 0.5) > half:
                ok = False
                break
        if ok:
            hi = mid
        else:
            lo = mid
    return hi


def _fit_ortho(cam, objs, margin):
    """Set ortho_scale so the bbox, projected on the camera plane, fits with `margin`."""
    sc = bpy.context.scene
    U.refresh()
    inv = cam.matrix_world.inverted()
    pts = [inv @ w for w in U.world_corners(objs)]
    cx = (max(p.x for p in pts) + min(p.x for p in pts)) / 2
    cy = (max(p.y for p in pts) + min(p.y for p in pts)) / 2
    w = max(p.x for p in pts) - min(p.x for p in pts)
    h = max(p.y for p in pts) - min(p.y for p in pts)
    rx, ry = sc.render.resolution_x, sc.render.resolution_y
    # ortho_scale spans the larger render dimension
    scale = max(w, h * rx / ry) if rx >= ry else max(h, w * ry / rx)
    cam.data.ortho_scale = scale * margin
    # recentre the bbox in frame (camera local x/y) without changing direction
    cam.location = cam.matrix_world @ Vector((cx, cy, 0))
    return cam.data.ortho_scale


def create(shot="hero_34", target=None, name=None, lens=None, fstop=None, az=None, el=None,
           roll=None, margin=None, aspect="4:5", focus=None, shift=(0.0, 0.0), dof=None, make_active=True,
           projection=None):
    """Create/replace a camera for `shot`, framed on `target` (default: all product meshes).

    focus: object name or world point for the focus empty (default: product centre, or the
    nearest point of the bbox to the camera for 'macro'). shift: lens shift (x, y) for
    off-centre compositions that keep perspective (negative space on one side).
    projection: "perspective" (default, like a real camera) or "orthographic" (technical,
    parallel projection; framed via ortho_scale, no depth of field).
    dof: None = policy (off for documentation/plan views, on for angled shots, see
    is_documentation_view); True/False forces it.  The report's `dof` entry says which
    and, when DOF is on, carries a reminder to pass on to the user.
    """
    projection = (projection or DEFAULT_PROJECTION).lower()
    if projection not in ("perspective", "orthographic", "persp", "ortho"):
        raise ValueError("projection must be 'perspective' or 'orthographic'")
    ortho = projection.startswith("ortho")
    a0, e0, l0, f0, r0, m0, _ = SHOTS[shot]
    el_given = el is not None
    az = a0 if az is None else az
    el = e0 if el is None else el
    lens = l0 if lens is None else lens
    fstop = f0 if fstop is None else fstop
    roll = r0 if roll is None else roll
    margin = m0 if margin is None else margin
    set_aspect(aspect)
    doc_view = is_documentation_view(shot, az, el, ortho)
    dof_auto = dof is None
    if dof_auto:
        dof = not doc_view
    objs = U.resolve_objects(target) if target else U.product_objects()
    U.refresh()
    info = U.bbox_info(objs)
    c = info["center"]
    if shot == "hero_low" and not el_given and info["size"].z < FLAT_RATIO * info["max_dim"]:
        el = max(el, FLAT_LOW_EL)
        if margin == m0:
            margin = 1.06
    if shot in CROP_SHIFT and tuple(shift) == (0.0, 0.0):
        shift = CROP_SHIFT[shot]
    name = name or f"CAM_{shot}{U.shot_tag()}"
    cams = U.scene_collection_name("CAMERAS")
    cd = bpy.data.cameras.get(name) or bpy.data.cameras.new(name)
    cam = bpy.data.objects.get(name)
    if cam is None:
        cam = bpy.data.objects.new(name, cd)
        U.ensure_collection(cams).objects.link(cam)
    cd.type = "ORTHO" if ortho else "PERSP"
    cd.lens = lens
    cd.sensor_width = 36.0
    cd.sensor_fit = "AUTO"
    cd.shift_x, cd.shift_y = shift
    cd.clip_start = max(info["max_dim"] / 200.0, 1e-4)
    cd.clip_end = max(info["max_dim"] * 200.0, 10.0)
    direction = U.spherical(Vector(), 1.0, front_azimuth() + az, el).normalized()
    if shot in DETAIL_SHOTS and margin == 1.0:
        # Frame the detail, not the product: aim at the focus feature and fill ~1.6× its size,
        # but never closer than the product's own bounding box allows (a camera inside the part
        # renders white) nor than a lens-proportional close-focus distance.
        if isinstance(focus, str) and bpy.data.objects.get(focus):
            fi = U.bbox_info(U.resolve_objects(focus))
            aim, feat = fi["center"], max(fi["max_dim"], info["max_dim"] * 0.08)
        elif focus is not None and not isinstance(focus, str):
            aim, feat = Vector(focus), info["max_dim"] * 0.25
        else:
            aim, feat = c, info["max_dim"] * 0.35
        fov = 2 * math.atan(18.0 / lens)
        dist = max(feat * DETAIL_FRAME / 2 / math.tan(fov / 2), lens / 1000.0 * 1.2)
        cam.location = aim + direction * dist
        for _ in range(60):   # step back until outside the product's bbox (plus a small gap)
            p = cam.location
            gap = info["max_dim"] * 0.03
            inside = all(info["min"][i] - gap <= p[i] <= info["max"][i] + gap for i in range(3))
            if not inside:
                break
            cam.location = p + direction * info["max_dim"] * 0.05
        U.look_at(cam, aim)
        c = aim
    else:
        _fit_distance(cam, objs, c, direction, margin)
    if roll:
        cam.rotation_euler.rotate_axis("Z", math.radians(roll))
    if ortho:
        # keep the perspective-fitted direction, back off for safe clipping, fit by scale
        fit_objs = U.resolve_objects(focus) if (shot in DETAIL_SHOTS and isinstance(focus, str)
                                                and bpy.data.objects.get(focus)) else objs
        cam.location = c + direction * max(info["diag"] * 3.0, 0.05)
        U.look_at(cam, c)
        if roll:
            cam.rotation_euler.rotate_axis("Z", math.radians(roll))
        scale = _fit_ortho(cam, fit_objs, margin * (DETAIL_FRAME if shot in DETAIL_SHOTS and margin == 1.0 else 1.0))
        # Parallel rays that *start* below the floor never hit it (black band at the frame
        # bottom on low angles). Back the camera off along its view axis until the lowest ray
        # origin is above the floor; bpr_studio then extends the sweep to reach the camera.
        rx, ry = bpy.context.scene.render.resolution_x, bpy.context.scene.render.resolution_y
        half_h = scale / 2 * (min(1.0, ry / rx))
        floor_z = info["min"].z
        fwd = (cam.location - c).normalized()
        sin_el = max(fwd.z, 0.035)
        need = (half_h * 1.05 - (cam.location.z - floor_z)) / sin_el
        if need > 0:
            cam.location += fwd * need
        cd.clip_end = max((cam.location - c).length * 4.0, 10.0)
        dof = False                     # Cycles orthographic cameras have no depth of field

    if dof:
        fe = bpy.data.objects.get(name + "_focus") or bpy.data.objects.new(name + "_focus", None)
        if fe.name not in U.ensure_collection(cams).objects:
            U.ensure_collection(cams).objects.link(fe)
        fe.empty_display_size = info["max_dim"] * 0.05
        if isinstance(focus, str) and bpy.data.objects.get(focus):
            fe.location = U.bbox_info([bpy.data.objects[focus]])["center"]
        elif focus is not None and not isinstance(focus, str):
            fe.location = Vector(focus)
        elif shot in DETAIL_SHOTS:
            # nearest bbox corner region to the camera: crisp leading edge, soft fall-off behind
            near = min((Vector((x, y, z)) for x in (info["min"].x, info["max"].x)
                        for y in (info["min"].y, info["max"].y) for z in (info["min"].z, info["max"].z)),
                       key=lambda p: (p - cam.location).length)
            fe.location = near.lerp(c, 0.35)
        else:
            fe.location = c
        cd.dof.use_dof = True
        cd.dof.focus_object = fe
        cd.dof.aperture_fstop = fstop
        cd.dof.aperture_blades = 7
    else:
        cd.dof.use_dof = False
    cd["bpr_doc_view"] = bool(doc_view)      # read by bpr_compositor (look "auto" -> "doc")
    if make_active:
        bpy.context.scene.camera = cam
    U.refresh()
    dist = (cam.location - c).length
    if ortho:
        dof_rep = {"on": False, "why": "orthographic camera (Cycles ignores DOF)"}
    elif cd.dof.use_dof:
        dof_rep = {"on": True, "fstop": fstop,
                   "why": "angled shot" if dof_auto else "requested",
                   "reminder": f"Depth of field is ON (f/{fstop:g}, focus on {'the focus point' if focus is not None else 'the product centre'}). "
                               "Tell the user and offer to turn it off (dof=False) or change the f-stop."}
    else:
        dof_rep = {"on": False, "why": "documentation view (top/bottom/front/back/side)" if (dof_auto and doc_view)
                   else "requested"}
    return U.report(camera=cam.name, dof=dof_rep, projection="orthographic" if ortho else "perspective",
                    ortho_scale_mm=(cd.ortho_scale * 1000 if ortho else None),
                    lens_mm=None if ortho else lens, fstop=None if ortho else fstop,
                    distance_mm=dist * 1000, az=az, el=el,
                    resolution=list(ASPECTS[aspect]), note=SHOTS[shot][-1])


def orientation_sheet(path, size=420):
    """Render four quick Workbench views (front/right/back/left per the current front setting)
    into one image so you can identify the real front before framing hero shots."""
    import os
    sc = bpy.context.scene
    old = (sc.render.engine, sc.camera, sc.render.resolution_x, sc.render.resolution_y, sc.render.filepath)
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"; sc.display.shading.color_type = "MATERIAL"
    sc.display.shading.show_cavity = True
    files = []
    for label, az in (("front", 0), ("right", 90), ("back", 180), ("left", -90)):
        create("front", az=az, el=12, aspect="1:1", dof=False, name="CAM_orient",
               projection="orthographic")
        sc.render.resolution_x = sc.render.resolution_y = size
        f = os.path.join(os.path.dirname(path), f"_orient_{label}.png")
        sc.render.filepath = f
        bpy.ops.render.render(write_still=True)
        files.append(f)
    sc.render.engine, sc.camera, sc.render.resolution_x, sc.render.resolution_y, sc.render.filepath = old
    ob = bpy.data.objects.get("CAM_orient")
    if ob:
        bpy.data.objects.remove(ob, do_unlink=True)
    imgs = [bpy.data.images.load(f) for f in files]
    import numpy as np
    w = h = size
    sheet = np.zeros((h, w * 4, 4), dtype=np.float32)
    for i, im in enumerate(imgs):
        sheet[:, i * w:(i + 1) * w, :] = np.array(im.pixels[:], dtype=np.float32).reshape(h, w, 4)
    out = bpy.data.images.new("orient_sheet", w * 4, h, alpha=True)
    out.pixels = sheet.ravel()
    out.filepath_raw = path; out.file_format = "PNG"; out.save()
    for im in imgs:
        bpy.data.images.remove(im)
    bpy.data.images.remove(out)
    return {"sheet": path, "order": ["front", "right", "back", "left"], "front_axis": bpy.data.objects["PRODUCT_ROOT"].get("bpr_front", "-Y") if bpy.data.objects.get("PRODUCT_ROOT") else "-Y"}


def rig_orbit(camera=None, target=None):
    """Parent the camera to a pivot Empty at the product centre (for orbit/arc animations)."""
    cam = camera and bpy.data.objects.get(camera) or bpy.context.scene.camera
    objs = U.resolve_objects(target) if target else U.product_objects()
    c = U.bbox_info(objs)["center"]
    piv = bpy.data.objects.get(cam.name + "_pivot") or bpy.data.objects.new(cam.name + "_pivot", None)
    if piv.name not in U.ensure_collection(U.scene_collection_name("CAMERAS")).objects:
        U.ensure_collection(U.scene_collection_name("CAMERAS")).objects.link(piv)
    piv.location = c
    U.refresh()
    mw = cam.matrix_world.copy()
    cam.parent = piv
    cam.matrix_world = mw
    return {"pivot": piv.name}

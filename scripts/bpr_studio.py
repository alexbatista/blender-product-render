"""Studio environment + lighting presets, scaled to the product and placed relative to the camera.

    import bpr_studio as S
    S.build("soft_highkey")                         # default look (most of Alex's references)
    S.build("tone_on_tone", bg="#C9D6CF")           # backdrop matched to the product colour
    S.build("dark_rim", floor="glossy")
    S.list_presets()

Design rules (from product photography, see references/studio-lighting.md):
 * Light size relative to the product sets softness; distance sets falloff. All sizes and
   distances below are multiples of L = product max dimension, so a 30 mm sensor and a 300 mm
   router get the same look.
 * Positions are given as (azimuth, elevation) relative to the camera's viewing azimuth, so the
   key stays camera-left whatever camera angle you chose. Build the camera first.
 * Power is computed so the irradiance at the product is preset-defined regardless of
   distance: P = E · d² (inverse square), with E in "W/m² at the subject" units tuned for AgX
   at exposure 0.
 * Rim/kicker strips are light-linked to the product only, so they sculpt edges without
   painting stripes on the backdrop.
"""
import bpy
import bmesh
import math
from mathutils import Vector, Matrix
import bpr_util as U

RIG = "STUDIO_RIG"
# Light power scale. Preset exposures (+1.2…+1.6 for high-key) were then tuned on GPU renders
# of white enclosures so whites sit around #E8–#F0 without clipping (Blender 5.2, AgX).
# Trim per scene with scale_lights() or exposure.
POWER_CAL = 0.25
# Cycles keeps a light's power constant when Spread narrows, so the on-axis irradiance rises.
# Measured gain at the subject (d ≈ light size), Blender 5.2: spread° → gain vs 180°.
SPREAD_GAIN = [(180, 1.0), (90, 3.36), (75, 4.33), (60, 5.4), (45, 6.6), (30, 7.0), (15, 7.2)]


def spread_gain(deg):
    pts = sorted(SPREAD_GAIN)
    if deg <= pts[0][0]:
        return pts[0][1]
    for (a, ga), (b, gb) in zip(pts, pts[1:]):
        if a <= deg <= b:
            return ga + (gb - ga) * (deg - a) / (b - a)
    return 1.0

# light: (name, role, az, el, dist×L, size_x×L, size_y×L, irradiance, spread°, kelvin, link)
#   link: None = lights everything; "product" = light-linked to the product only (rim/kicker
#   strips that must not stripe the backdrop); "backdrop" = lights only the sweep (BG wash that
#   sets background brightness independently of the product exposure, as in a real studio).
#   Role "bg" lights aim at the back wall instead of the product.
PRESETS = {
    "soft_highkey": {
        "doc": "Bright seamless grey, huge overhead softbox, soft fill card, gentle rim. "
               "Refs #11 #15 #29 #45 #50 #55 #59 #64 #66 #70 #92 #183 #190.",
        # v2 (Alex's review): more modelling — key swung further to the side and lower, fill
        # halved, exposure down 0.5 EV with the backdrop wash narrowed so the sweep falls off
        # toward the frame edges instead of reading as a flat, washed-out field.
        "bg": "#E4E4E2", "floor_rough": 0.55, "world": 0.04, "look": "AgX - Medium High Contrast", "exposure": 1.1,
        "lights": [
            ("BG_wash", "bg", 180, 70, 3.0, 4.5, 3.0, 13.0, 70, 6500, "backdrop"),
            ("KEY_softbox", "key", 25, 55, 3.2, 3.0, 2.0, 8.0, 75, 6500, None),
            ("FILL_card", "fill", -70, 18, 3.5, 2.5, 2.5, 1.1, 90, 6500, None),
            ("RIM_strip", "rim", 165, 35, 3.0, 2.8, 0.35, 5.0, 45, 6500, "product"),
            ("TOP_kicker", "kicker", 100, 75, 2.6, 1.6, 0.25, 2.0, 40, 6500, "product"),
        ],
    },
    "tone_on_tone": {
        "doc": "Same rig as soft_highkey; backdrop colour derived from the hero material (same hue, "
               "lower saturation). Refs #12 #13 #31 #43 #49 #76 #103 #127 #138.",
        "bg": None, "floor_rough": 0.6, "world": 0.06, "look": "AgX - Base Contrast", "exposure": 1.6,
        "lights": "soft_highkey",
    },
    "macro_detail": {
        "doc": "Soft key plus a grazing strip a few degrees above the surface to reveal VDI grain, "
               "layer lines, embossed logos, knurls. Refs #2 #40 #42 #58 #61 #63 #65 #149 #151 #196.",
        "bg": "#DADAD8", "floor_rough": 0.6, "world": 0.05, "look": "AgX - Base Contrast", "exposure": 1.2,
        "lights": [
            ("BG_wash", "bg", 180, 70, 3.0, 6.0, 4.0, 5.0, 120, 6500, "backdrop"),
            ("KEY_softbox", "key", 40, 55, 3.0, 2.6, 1.8, 5.5, 70, 6500, None),
            ("GRAZE_strip", "graze", -95, 6, 2.2, 3.0, 0.2, 6.0, 30, 6500, "product"),
            ("RIM_strip", "rim", 160, 30, 3.0, 2.5, 0.3, 4.0, 45, 6500, "product"),
            ("FILL_card", "fill", -40, 10, 3.5, 2.0, 2.0, 0.8, 90, 6500, None),
        ],
    },
    "levitate": {
        "doc": "Product floats above the floor with a soft shadow; very large top source so the "
               "shadow is a blurred pool. Refs #7 #31 #39 #55 #57 #60 #74 #94 #113 #119 #189.",
        "bg": "#E8E8E6", "floor_rough": 0.6, "world": 0.1, "look": "AgX - Base Contrast", "exposure": 1.6,
        "float": 0.45, "tilt": (18, -12, 25),
        "lights": [
            ("BG_wash", "bg", 180, 70, 3.0, 6.0, 4.0, 7.0, 120, 6500, "backdrop"),
            ("KEY_overhead", "key", 20, 80, 3.0, 4.0, 3.0, 7.5, 80, 6500, None),
            ("FILL_card", "fill", -75, 15, 3.5, 2.5, 2.5, 1.5, 90, 6500, None),
            ("RIM_strip", "rim", 170, 30, 3.0, 3.0, 0.35, 4.5, 45, 6500, "product"),
        ],
    },
    "dark_rim": {
        "doc": "Low-key: near-black sweep, two rim strips behind, a top strip for long gradient "
               "reflections, weak fill. Refs #8 #26 #140 #141 #155 #164.",
        "bg": "#0C0C0D", "floor_rough": 0.35, "world": 0.0, "look": "AgX - Medium High Contrast", "exposure": 0.0,
        "lights": [
            ("RIM_left", "rim", 140, 20, 2.6, 3.2, 0.3, 9.0, 35, 6500, "product"),
            ("RIM_right", "rim", -140, 20, 2.6, 3.2, 0.3, 9.0, 35, 6500, "product"),
            ("TOP_strip", "kicker", 0, 78, 2.4, 3.5, 0.45, 4.5, 40, 6500, "product"),
            ("FILL_low", "fill", 30, 8, 3.5, 2.0, 1.0, 0.35, 60, 6500, "product"),
        ],
    },
    "window_gobo": {
        "doc": "Warm sun through blinds casting diagonal stripes on the sweep, cool soft fill. "
               "Refs #41 #104.",
        "bg": "#E6E2DC", "floor_rough": 0.6, "world": 0.05, "look": "AgX - Base Contrast", "exposure": 1.2,
        "sun": {"az": 55, "el": 38, "strength": 5.5, "angle": 1.2, "kelvin": 4300, "slats": 9},
        "lights": [
            ("BG_wash", "bg", 180, 70, 3.0, 6.0, 4.0, 3.0, 120, 6500, "backdrop"),
            ("FILL_card", "fill", -70, 25, 3.5, 3.0, 3.0, 1.8, 90, 7000, None),
            ("RIM_strip", "rim", 165, 30, 3.0, 2.5, 0.3, 2.5, 45, 6500, "product"),
        ],
    },
    "flatlay_topdown": {
        "doc": "Camera straight down; overhead soft source offset so shadows fall to one side. "
               "Refs #13 #14 #53 #85 #109 #120.",
        "bg": "#E3E3E1", "floor_rough": 0.6, "world": 0.08, "look": "AgX - Base Contrast", "exposure": 1.4,
        "lights": [
            ("BG_wash", "bg", 180, 70, 3.0, 6.0, 4.0, 5.5, 120, 6500, "backdrop"),
            ("KEY_overhead", "key", 140, 65, 3.0, 3.5, 3.5, 7.0, 80, 6500, None),
            ("FILL_card", "fill", -40, 45, 3.5, 3.0, 3.0, 1.5, 90, 6500, None),
        ],
    },
    "pcb_hero": {
        "doc": "PCB on a dark neutral sweep: large frontal-top softbox for clean mask reflections, "
               "low grazing strip that makes traces, solder fillets and silk relief read, cool rim.",
        "bg": "#1A1B1D", "floor_rough": 0.45, "world": 0.02, "look": "AgX - Base Contrast", "exposure": 0.9,
        "lights": [
            ("KEY_softbox", "key", 25, 58, 3.0, 2.8, 2.0, 6.0, 70, 6500, None),
            ("GRAZE_strip", "graze", -100, 7, 2.2, 3.0, 0.2, 5.0, 30, 6500, "product"),
            ("RIM_strip", "rim", 170, 25, 2.8, 3.0, 0.3, 7.0, 40, 7500, "product"),
            ("FILL_card", "fill", -45, 20, 3.5, 2.0, 2.0, 0.8, 90, 6500, None),
        ],
    },
    "pcb_clean": {
        "doc": "Documentation-style PCB shot on light grey, high-key and shadow-soft.",
        "bg": "#DCDCDA", "floor_rough": 0.6, "world": 0.1, "look": "AgX - Base Contrast", "exposure": 1.3,
        "lights": "soft_highkey",
    },
}


def list_presets():
    return {k: v["doc"] for k, v in PRESETS.items()}


def rig_name(scene=None):
    """The rig collection of this scene (STUDIO_RIG, or STUDIO_RIG_<shot> in a shot scene)."""
    return U.scene_collection_name(RIG, scene)


def _clear_rig():
    coll = bpy.data.collections.get(rig_name())
    if coll:
        for o in list(coll.all_objects):
            bpy.data.objects.remove(o, do_unlink=True)
    return U.ensure_collection(rig_name())


def _cyc_mesh(width, depth, height, radius, segments=24):
    """Seamless sweep: flat floor that curves up into a back wall (no visible horizon)."""
    bm = bmesh.new()
    profile = []
    # floor from front (y=-depth/2) to start of curve
    y0 = depth * 0.5 - radius
    profile.append((-depth * 0.5, 0.0))
    profile.append((y0, 0.0))
    for i in range(1, segments + 1):
        a = (math.pi / 2) * i / segments
        profile.append((y0 + radius * math.sin(a), radius * (1 - math.cos(a))))
    profile.append((y0 + radius, height))
    rows = []
    for x in (-width * 0.5, width * 0.5):
        rows.append([bm.verts.new((x, y, z)) for (y, z) in profile])
    for i in range(len(profile) - 1):
        bm.faces.new((rows[0][i], rows[1][i], rows[1][i + 1], rows[0][i + 1]))
    me = bpy.data.meshes.new("STUDIO_cyc")
    bm.to_mesh(me); bm.free()
    for p in me.polygons:
        p.use_smooth = True
    return me


def _bg_material(color, rough, glossy=False):
    mat, nt, out = U.new_material("STUDIO_backdrop")
    b = U.principled(nt, (200, 0), **{"Base Color": color, "Roughness": 0.12 if glossy else rough,
                                      "Specular IOR Level": 0.5 if glossy else 0.25})
    U.link(nt, b, 0, out, "Surface")
    return mat


def derive_tone_bg(product_objs, lighten=0.10, desat=0.55):
    """Backdrop colour for tone-on-tone: hero material hue, less saturation, slightly lighter."""
    area = {}
    for o in product_objs:
        for poly in o.data.polygons[:: max(1, len(o.data.polygons) // 400)]:
            if poly.material_index < len(o.material_slots):
                m = o.material_slots[poly.material_index].material
                if m:
                    area[m] = area.get(m, 0) + poly.area
    if not area:
        return U.hex_to_linear("#E4E4E2")
    hero = max(area, key=area.get)
    h, s, v = U.linear_to_hsv(U.material_base_color(hero))
    return U.hsv_to_linear(h, s * desat, min(0.95, v + lighten))


def _world(strength, color=(1, 1, 1)):
    w = bpy.context.scene.world or bpy.data.worlds.new("STUDIO_world")
    bpy.context.scene.world = w
    try:
        w.use_nodes = True
    except AttributeError:
        pass
    nt = w.node_tree
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground"); bg.inputs["Strength"].default_value = strength
    bg.inputs["Color"].default_value = (*color[:3], 1)
    out = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(bg.outputs[0], out.inputs[0])
    if hasattr(w, "cycles_visibility"):
        w.cycles_visibility.camera = False
    return w


def _gobo_slats(center, L, sun_dir, n, coll):
    """Venetian-blind slats between sun and product → diagonal stripe shadows on the sweep."""
    bm = bmesh.new()
    pitch, slat_w = 0.42 * L, 0.24 * L
    for i in range(n):
        off = (i - n / 2) * pitch
        bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0, off, 0)) @ Matrix.Diagonal((6 * L, slat_w, 0.01 * L, 1)))
    me = bpy.data.meshes.new("STUDIO_gobo"); bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new("STUDIO_gobo", me); coll.objects.link(ob)
    ob.location = Vector(center) + sun_dir * 3.0 * L
    ob.rotation_euler = sun_dir.to_track_quat("Z", "Y").to_euler()
    ob.rotation_euler.rotate_axis("Z", math.radians(35))
    ob.visible_camera = False
    return ob


def _ang(az1, el1, az2, el2):
    a = U.spherical(Vector(), 1.0, az1, el1); b = U.spherical(Vector(), 1.0, az2, el2)
    return math.degrees(a.angle(b))


def build(preset="soft_highkey", target=None, bg=None, floor="cyc", camera=None, product_collection=None,
          glare_guard=True, glare_cone=22.0, mirror=False):
    """(Re)build the studio. floor: 'cyc' | 'glossy' | 'shadow_catcher' | 'none'.

    glare_guard: a light sitting in the camera's mirror direction about the product's flat top
    (azimuth +180°, same elevation) paints a white sheet of glare over every glossy flat surface —
    a PCB's mask, a display, a lacquered lid. Photographers raise or swing such lights; this
    rotates any non-backdrop light whose *edge* (centre ± its angular radius) falls inside
    `glare_cone` degrees of that direction, lifting it when swinging is not enough, and reports
    the change. High isometric/top views are where it matters most: the mirror direction rises
    with the camera and the rim/kicker boxes behind the product land in it. Disable for
    deliberate full-surface sheen.
    mirror: flip every light's azimuth (key on camera-left), e.g. to match a reference image.
    """
    P = dict(PRESETS[preset])
    lights = P["lights"] if not isinstance(P["lights"], str) else PRESETS[P["lights"]]["lights"]
    objs = U.resolve_objects(target) if target else [o for o in bpy.context.scene.objects
                                                     if o.type == "MESH" and not o.name.startswith("STUDIO_")]
    info = U.bbox_info(objs)
    L = max(info["max_dim"], 1e-3)
    c = info["center"]
    coll = _clear_rig()
    # lights authored for the old (pre-normalisation) scale would swamp the rig: park them
    old = [o for o in bpy.context.scene.objects if o.type == "LIGHT" and o.name not in coll.objects]
    if old:
        parked = U.ensure_collection("OLD_LIGHTS_disabled")
        for o in old:
            U.move_to_collection(o, parked)
            o.hide_render = True
            o.hide_viewport = True
    cam = camera or bpy.context.scene.camera
    cyc = None
    cam_az = 0.0
    if cam:
        d = (cam.location - c)
        cam_az = math.degrees(math.atan2(d.y, d.x))
    else:
        cam_az = -90.0

    # backdrop
    if bg is not None:
        bgc = U.hex_to_linear(bg) if isinstance(bg, str) else tuple(bg)
    elif P["bg"] is None:
        bgc = derive_tone_bg(objs)
    else:
        bgc = U.hex_to_linear(P["bg"])
    if floor != "none":
        depth, width = 10 * L, 14 * L
        if cam and cam.data.type == "ORTHO":
            # orthographic rays are parallel: the floor must reach under the camera
            reach = math.hypot(cam.location.x - c.x, cam.location.y - c.y)
            depth = max(depth, 2.0 * reach + 4 * L)
            width = max(width, cam.data.ortho_scale * 3)
        me = _cyc_mesh(width=width, depth=depth, height=6 * L, radius=2.2 * L)
        cyc = bpy.data.objects.new("STUDIO_cyc" + U.shot_tag(), me); coll.objects.link(cyc)
        cyc.location = (c.x, c.y, info["min"].z)
        cyc.rotation_euler = (0, 0, math.radians(cam_az + 90))   # back wall opposite the camera
        cyc.data.materials.append(_bg_material(bgc, P["floor_rough"], glossy=(floor == "glossy")))
        if floor == "shadow_catcher":
            cyc.is_shadow_catcher = True
            bpy.context.scene.render.film_transparent = True

    # product group for light linking
    pcoll = bpy.data.collections.get(product_collection) if product_collection else None
    if pcoll is None:
        pcoll = bpy.data.collections.get("BPR_PRODUCT_LINK") or bpy.data.collections.new("BPR_PRODUCT_LINK")
        # a linking collection is a reference list, it need not be in the scene tree
        for o in objs:
            if o.name not in pcoll.objects:
                pcoll.objects.link(o)

    bname = U.scene_collection_name("BPR_BACKDROP_LINK")
    bcoll = bpy.data.collections.get(bname) or bpy.data.collections.new(bname)
    for o in list(bcoll.objects):
        bcoll.objects.unlink(o)
    cyc_ob = cyc
    if cyc_ob:
        bcoll.objects.link(cyc_ob)
    back = U.spherical(Vector(), 1.0, cam_az + 180, 0).normalized()
    made, guarded = [], []
    cam_el = 20.0
    if cam:
        dv = (cam.location - c)
        cam_el = math.degrees(math.atan2(dv.z, math.hypot(dv.x, dv.y)))
    for (name, role, az, el, dist, sx, sy, E, spread, kelvin, linked) in lights:
        if role == "bg" and cyc_ob is None:
            continue
        if mirror and role != "bg":      # key from camera-left instead of camera-right
            az = -az
        if glare_guard and role != "bg" and cam:
            # a big soft box reflects over its whole angular extent, not just its centre: keep
            # its *edge* outside the cone (this is what lit the whole mask in iso/top views)
            radius = math.degrees(math.atan(0.5 * max(sx, sy) / max(dist, 1e-6)))
            need = glare_cone + radius
            for _ in range(12):
                if _ang(az, el, 180.0, cam_el) >= need:
                    break
                az += 15.0 if az >= 180.0 or az < 0 else -15.0
            else:
                # could not swing far enough around: lift it above the reflection instead
                while el < 85 and _ang(az, el, 180.0, cam_el) < need:
                    el += 5.0
            if (abs(az), el) != next(((abs(l[2]), l[3]) for l in lights if l[0] == name)):
                guarded.append((name, round(az, 1), round(el, 1)))
        ld = bpy.data.lights.new(name, "AREA")
        ld.shape = "RECTANGLE"; ld.size, ld.size_y = sx * L, sy * L
        d = dist * L
        # P = E·π·d² (Lambertian on-axis), corrected for the spread concentration
        ld.energy = E * math.pi * d * d * POWER_CAL / spread_gain(spread)
        ld.spread = math.radians(spread)
        if hasattr(ld, "use_temperature"):
            ld.use_temperature = True; ld.temperature = kelvin
        else:
            ld.color = U.blackbody_rgb(kelvin)
        ob = bpy.data.objects.new(name, ld); coll.objects.link(ob)
        ob.location = U.spherical(c, d, cam_az + az, el)
        aim = c + back * 3.5 * L + Vector((0, 0, 0.8 * L)) if role == "bg" else c
        U.look_at(ob, aim)
        ob["bpr_role"] = role
        if linked and hasattr(ob, "light_linking"):
            ob.light_linking.receiver_collection = pcoll if linked == "product" else bcoll
        made.append(name)

    sun = P.get("sun")
    if sun:
        sd = bpy.data.lights.new("SUN_window", "SUN")
        sd.energy = sun["strength"]; sd.angle = math.radians(sun["angle"])
        if hasattr(sd, "use_temperature"):
            sd.use_temperature = True; sd.temperature = sun["kelvin"]
        so = bpy.data.objects.new("SUN_window", sd); coll.objects.link(so)
        dirv = U.spherical(Vector(), 1.0, cam_az + (-sun["az"] if mirror else sun["az"]), sun["el"]).normalized()
        so.rotation_euler = (-dirv).to_track_quat("-Z", "Y").to_euler()
        _gobo_slats(c, L, dirv, sun["slats"], coll)
        made.append("SUN_window")

    _world(P["world"])
    bpy.context.scene["bpr_preset"] = preset
    vs = bpy.context.scene.view_settings
    vs.view_transform = "AgX"
    try:
        vs.look = P["look"]
    except TypeError:
        vs.look = "None"
    vs.exposure = P["exposure"]

    if "float" in P:
        root = bpy.data.objects.get("PRODUCT_ROOT")
        if root:
            root.location.z = P["float"] * L
            tx, ty, tz = (math.radians(a) for a in P["tilt"])
            root.rotation_euler = (tx, ty, tz)
    return U.report(preset=preset, L_mm=L * 1000, lights=made, background=list(bgc[:3]),
                    parked_old_lights=[o.name for o in old], glare_guard_moved=guarded,
                    camera_azimuth=cam_az, doc=P["doc"])


def scale_lights(factor=1.0, role=None):
    """Quick global or per-role intensity trim after a test render (e.g. role='rim', 0.7)."""
    coll = bpy.data.collections.get(rig_name())
    for o in (coll.all_objects if coll else []):
        if o.type == "LIGHT" and (role is None or o.get("bpr_role") == role):
            o.data.energy *= factor
    return {"scaled": factor, "role": role}

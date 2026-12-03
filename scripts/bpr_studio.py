"""Studio environment + lighting presets, scaled to the product and placed relative to the camera.

    import bpr_studio as S
    S.build("soft_highkey")                         # default look (most of the reference library)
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
 * Rim/kicker strips are light-linked to the product only (EXCLUDE{backdrop}, which also works
   when the product is a collection instance), so they sculpt edges without painting stripes on
   the backdrop.
 * Every rim exists twice, for orthographic and for perspective cameras, switched by drivers on
   scene.camera.data.type: perspective rays fan out, so a rim that is clear of the solder mask's
   mirror direction in ortho can veil it in perspective (see the rim block below and
   references/lighting.md).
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
#   Role "bg_side" (light presets): a backdrop-only wash from the side OPPOSITE the key, aimed
#   at the floor beside and behind the product. A centred wash gives a symmetric, flat sweep;
#   studio photographs fall off diagonally (one side #F0-#FB, the far corner #C6-#D6), and the
#   product's shadow side then sits against the bright part of the sweep, which separates it.
#   Placement is computed from the camera and the key (az/el in the tuple are unused).
#   Role "bg_pool" (dark presets): a backdrop-only ellipse straight above the product, shifted
#   0.6 L toward the wall, so the floor around the product glows and falls off into the wall.
#   A dark sweep lit only by the product lights reads as flat black paint; photographed dark
#   sets are charcoal (#1A-#26) with a pool up to #40-#55 around the product.
PRESETS = {
    "soft_highkey": {
        "doc": "Bright seamless grey, huge overhead softbox, soft fill card, gentle rim. "
               "Refs #11 #15 #29 #45 #50 #55 #59 #64 #66 #70 #92 #183 #190.",
        # v2 (review feedback): more modelling — key swung further to the side and lower, fill
        # halved, exposure down 0.5 EV with the backdrop wash narrowed so the sweep falls off
        # toward the frame edges instead of reading as a flat, washed-out field.
        "bg": "#E4E4E2", "floor_rough": 0.55, "world": 0.04, "look": "AgX - Medium High Contrast", "exposure": 1.1,
        "lights": [
            ("BG_wash", "bg", 180, 70, 3.0, 4.5, 3.0, 13.0, 70, 6500, "backdrop"),
            ("KEY_softbox", "key", 25, 55, 3.2, 3.0, 2.0, 8.0, 75, 6500, None),
            ("FILL_card", "fill", -70, 18, 3.5, 2.5, 2.5, 1.1, 90, 6500, None),
            ("RIM_strip", "rim", 165, 35, 3.0, 2.8, 0.35, 5.0, 45, 6500, "product"),
            ("TOP_kicker", "kicker", 100, 75, 2.6, 1.6, 0.25, 2.0, 40, 6500, "product"),
            ("BG_side", "bg_side", 0, 0, 2.8, 2.0, 1.2, 19.0, 60, 6500, "backdrop"),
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
            ("BG_side", "bg_side", 0, 0, 2.8, 2.0, 1.2, 19.0, 60, 6500, "backdrop"),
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
            ("BG_side", "bg_side", 0, 0, 2.8, 2.0, 1.2, 19.0, 60, 6500, "backdrop"),
        ],
    },
    "dark_rim": {
        "doc": "Low-key: charcoal sweep (never pure black) with a pool of light on the floor, two rim "
               "strips behind, a top strip for long gradient reflections, weak fill. "
               "Refs #8 #26 #140 #141 #155 #164.",
        "bg": "#1F2024", "floor_rough": 0.45, "world": 0.0, "look": "AgX - Medium High Contrast", "exposure": 0.0,
        "lights": [
            ("RIM_left", "rim", 140, 20, 2.6, 3.2, 0.3, 9.0, 35, 6500, "product"),
            ("RIM_right", "rim", -140, 20, 2.6, 3.2, 0.3, 9.0, 35, 6500, "product"),
            ("TOP_strip", "kicker", 0, 78, 2.4, 3.5, 0.45, 4.5, 40, 6500, "product"),
            ("FILL_low", "fill", 30, 8, 3.5, 2.0, 1.0, 0.35, 60, 6500, "product"),
            ("BG_pool", "bg_pool", 0, 90, 2.6, 1.8, 1.4, 10.0, 50, 6500, "backdrop"),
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
            ("BG_side", "bg_side", 0, 0, 2.8, 2.0, 1.2, 19.0, 60, 6500, "backdrop"),
        ],
    },
    "pcb_hero": {
        "doc": "PCB on a charcoal sweep with a pool of light around the board: large frontal-top "
               "softbox for clean mask reflections, low grazing strip that makes traces, solder "
               "fillets and silk relief read, cool rim.",
        "bg": "#25272B", "floor_rough": 0.55, "world": 0.02, "look": "AgX - Base Contrast", "exposure": 0.9,
        "lights": [
            ("KEY_softbox", "key", 25, 58, 3.0, 2.8, 2.0, 6.0, 70, 6500, None),
            ("GRAZE_strip", "graze", -100, 7, 2.2, 3.0, 0.2, 5.0, 30, 6500, "product"),
            ("RIM_strip", "rim", 170, 25, 2.8, 3.0, 0.3, 7.0, 40, 7500, "product"),
            ("FILL_card", "fill", -45, 20, 3.5, 2.0, 2.0, 0.8, 90, 6500, None),
            ("BG_pool", "bg_pool", 0, 90, 2.6, 1.8, 1.4, 6.0, 50, 6500, "backdrop"),
        ],
    },
    "pcb_clean": {
        "doc": "Documentation-style PCB shot on light grey, high-key and shadow-soft.",
        "bg": "#DCDCDA", "floor_rough": 0.6, "world": 0.1, "look": "AgX - Base Contrast", "exposure": 1.3,
        "lights": "soft_highkey",
    },
}


# Background theme: chosen once by the user (light = white sweep, dark = black sweep) and
# kept on the scenes so every later shot and rebuild follows it.  A preset that belongs to
# the other theme is swapped for its counterpart: the counterparts share camera-relative
# placement but carry the light balance and exposure tuned for that background, which a
# bare bg colour change would not (a high-key rig on black lifts the floor to grey; a
# low-key rig on white leaves the product underexposed).
THEMES = ("light", "dark")
THEME_PRESET = {
    "light": {"pcb_hero": "pcb_clean", "dark_rim": "soft_highkey"},
    "dark": {"pcb_clean": "pcb_hero", "soft_highkey": "dark_rim", "tone_on_tone": "dark_rim",
             "levitate": "dark_rim", "flatlay_topdown": "dark_rim", "window_gobo": "dark_rim",
             "macro_detail": "dark_rim"},
}


THEME_SUFFIX = {"light": "_light", "dark": "_dark"}
_OLD_SUFFIXES = ("_light", "_dark", "_claro", "_escuro", "_clara", "_escura")


def _preset_theme(preset):
    """'light' | 'dark' for a preset, from its backdrop luminance (None for derived backdrops)."""
    bg = PRESETS.get(preset, {}).get("bg")
    if not bg:
        return "light" if preset else None
    r, g, b = U.hex_to_linear(bg)[:3]
    return "dark" if 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.18 else "light"


def scene_theme(scene=None):
    """Theme of a scene: its stored bpr_theme, else its name suffix (_light/_claro/_dark/_escuro),
    else the light/dark family of its studio preset."""
    sc = scene or bpy.context.scene
    t = sc.get("bpr_theme")
    if t in THEMES:
        return t
    n = sc.name.lower()
    if n.endswith(("_light", "_claro", "_clara")):
        return "light"
    if n.endswith(("_dark", "_escuro", "_escura")):
        return "dark"
    return _preset_theme(sc.get("bpr_preset"))


def themed_scene_name(name, theme):
    """Scene name with the theme suffix: SHOT_hero_claro -> SHOT_hero_light."""
    base = name
    for suf in _OLD_SUFFIXES:
        if base.lower().endswith(suf):
            base = base[: -len(suf)]
            break
    return base + THEME_SUFFIX[theme] if theme in THEME_SUFFIX else base


def _rename_for_theme(sc, theme):
    """Shot scenes (bpr_shot or SHOT_*) carry the theme in their name; the main scene keeps its."""
    if not (sc.get("bpr_shot") or sc.name.startswith("SHOT_")):
        return sc.name
    new = themed_scene_name(sc.name, theme)
    if new != sc.name:
        other = bpy.data.scenes.get(new)
        if other is not None and other is not sc:
            return sc.name            # a twin already uses that name: keep this one as it is
        sc.name = new
    return sc.name


def recolor_backdrop(scene=None, theme=None, preset=None):
    """Give the scene's own backdrop the background of `preset` (default: the scene preset,
    swapped for `theme`). Lights are not touched; use build()/set_theme(rebuild=True) for that."""
    sc = scene or bpy.context.scene
    theme = theme or scene_theme(sc)
    preset = theme_preset(preset or sc.get("bpr_preset") or "soft_highkey", theme)
    P = PRESETS[preset]
    tag = U.shot_tag(sc)
    cyc = next((o for o in sc.objects if o.name.startswith("STUDIO_cyc" + tag)
                and (tag or o.name == "STUDIO_cyc" or o.name.startswith("STUDIO_cyc."))), None)
    if cyc is None:
        cyc = next((o for o in sc.objects if o.name.startswith("STUDIO_cyc")), None)
    if cyc is None:
        return {"scene": sc.name, "backdrop": None}
    bgc = U.hex_to_linear(P["bg"]) if P["bg"] else derive_tone_bg(U.product_objects(sc))
    glossy = any(m and m.node_tree and any(n.type == "BSDF_PRINCIPLED" and n.inputs["Roughness"].default_value < 0.2
                                          for n in m.node_tree.nodes) for m in cyc.data.materials)
    mat = _bg_material(bgc, P["floor_rough"], glossy=glossy, scene=sc)
    if cyc.data.users > 1:
        cyc.data = cyc.data.copy()
    cyc.data.materials.clear()
    cyc.data.materials.append(mat)
    return {"scene": sc.name, "backdrop": cyc.name, "material": mat.name, "preset_bg": P["bg"]}


def set_theme(theme, scene=None, rebuild=True, rename=True, **build_kw):
    """Switch a scene to the 'light' (white) or 'dark' (black) background.

    scene: a scene/name, a list of them, "all" (every shot scene; also becomes the default for
    new shots), or None (the current scene). rebuild=True rebuilds that scene's studio with the
    preset counterpart for the theme (pcb_hero <-> pcb_clean, dark_rim <-> soft_highkey): lights,
    exposure and the backdrop follow. rebuild=False only recolours the scene's own backdrop.
    rename=True gives shot scenes the suffix _light / _dark (old _claro/_escuro replaced).
    The camera is kept either way."""
    if theme not in THEMES:
        raise ValueError(f"theme must be one of {THEMES}")
    if scene == "all":
        scenes = [s for s in bpy.data.scenes if s.get("bpr_shot") or s.name.startswith("SHOT_")] or [bpy.context.scene]
        for s in bpy.data.scenes:
            s["bpr_theme_default"] = theme
    elif scene is None:
        scenes = [bpy.context.scene]
    elif isinstance(scene, (list, tuple)):
        scenes = [bpy.data.scenes[s] if isinstance(s, str) else s for s in scene]
    else:
        scenes = [bpy.data.scenes[scene] if isinstance(scene, str) else scene]
    import bpr_scene as SC
    out = []
    for sc in scenes:
        sc["bpr_theme"] = theme
        row = {"scene": sc.name}
        has_rig = any(o.name.startswith("STUDIO_cyc") for o in sc.objects)
        if rebuild and has_rig and sc.camera is not None:
            with SC.scene_context(sc):
                r = build(sc.get("bpr_preset") or "soft_highkey", theme=theme, **build_kw)
            row.update(preset=r["preset"], preset_swapped=r.get("preset_swapped"))
        else:
            row.update(recolor_backdrop(sc, theme))
        if rename:
            row["renamed_to"] = _rename_for_theme(sc, theme)
        out.append(row)
    return U.report(theme=theme, scenes=out)


def theme_preset(preset, theme):
    """The preset to use for `preset` under `theme` (unchanged when it already fits)."""
    if theme not in THEMES:
        return preset
    return THEME_PRESET[theme].get(preset, preset)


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


def _bg_material(color, rough, glossy=False, scene=None):
    # One backdrop material per shot. A single shared "STUDIO_backdrop" is rebuilt in place by
    # every build(), so the last scene built (e.g. a light variant) repaints the backdrop of
    # all the others (its dark twin turns light grey).
    mat, nt, out = U.new_material("STUDIO_backdrop" + U.shot_tag(scene))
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
          glare_guard=True, glare_cone=22.0, mirror=False, camera_rims=True, rim_refine="auto", theme=None,
          metal_cards=True):
    """(Re)build the studio. floor: 'cyc' | 'glossy' | 'shadow_catcher' | 'none'.

    theme: 'light' | 'dark' — the background the user chose (ask once, before the first
    studio).  None uses the scene's stored theme (set_theme); the preset is swapped for its
    counterpart when it belongs to the other theme (THEME_PRESET).  The report carries
    `theme` and, when no theme was ever chosen, a reminder to ask.

    glare_guard: a light sitting in the camera's mirror direction about the product's flat top
    (azimuth +180°, same elevation) paints a white sheet of glare over every glossy flat surface —
    a PCB's mask, a display, a lacquered lid. Photographers raise or swing such lights; this
    rotates any non-backdrop light whose *edge* (centre ± its angular radius) falls inside
    `glare_cone` degrees of that direction, lifting it when swinging is not enough, and reports
    the change. High isometric/top views are where it matters most: the mirror direction rises
    with the camera and the rim/kicker boxes behind the product land in it. Disable for
    deliberate full-surface sheen.
    mirror: flip every light's azimuth (key on camera-left), e.g. to match a reference image.
    metal_cards: add the metal-only reflection cards (add_metal_cards) when the product has metal
    parts, so pads, shields and shells reflect a source instead of the dark/grey room.
    camera_rims: give every rim light an orthographic and a perspective variant that switch
    with the camera type (setup_rims); rim_refine "auto" also runs refine_persp_rim() when the
    camera is perspective (one small preview render).
    """
    theme = theme or bpy.context.scene.get("bpr_theme") or bpy.context.scene.get("bpr_theme_default")
    asked_preset = preset
    if theme:
        if theme not in THEMES:
            raise ValueError(f"theme must be one of {THEMES}")
        bpy.context.scene["bpr_theme"] = theme
        preset = theme_preset(preset, theme)
    P = dict(PRESETS[preset])
    lights = P["lights"] if not isinstance(P["lights"], str) else PRESETS[P["lights"]]["lights"]
    objs = U.resolve_objects(target) if target else U.product_objects()
    info = U.bbox_info(objs)
    L = max(info["max_dim"], 1e-3)
    c = info["center"]
    coll = _clear_rig()
    # lights the skill did not make (the file's own, authored for another scale or purpose)
    # swamp or tint the rig: remove them (bpr_cleanup.clean_slate normally did it in stage 0)
    import bpr_cleanup as CL
    old = [o for o in bpy.context.scene.objects
           if o.type in ("LIGHT", "LIGHT_PROBE") and o.name not in coll.objects and not CL._is_skill_object(o)]
    old_names = [o.name for o in old]
    if old:
        CL._remove_objects(old)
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

    # Light-linking sets. "product" lights (rim/kicker) must not paint the backdrop. They get an
    # EXCLUDE set holding the backdrop, never an INCLUDE set holding the product: when the
    # product is a collection instance, an instancer inside any receiver set overrides the
    # per-object membership of everything it instances, so an INCLUDE{instancer} light hits
    # the whole instance and a mask-excluding or metal-only rim silently does nothing.
    cyc_ob = cyc
    if product_collection and bpy.data.collections.get(product_collection):
        pcoll = bpy.data.collections[product_collection]          # explicit INCLUDE set from the caller
    else:
        pcoll = link_set(U.scene_collection_name("PL_PRODUCT"), [cyc_ob] if cyc_ob else [], "EXCLUDE")
    bcoll = link_set(U.scene_collection_name("BPR_BACKDROP_LINK"), [cyc_ob] if cyc_ob else [], "INCLUDE")
    back = U.spherical(Vector(), 1.0, cam_az + 180, 0).normalized()
    made, guarded, deferred = [], [], []
    cam_el = 20.0
    if cam:
        dv = (cam.location - c)
        cam_el = math.degrees(math.atan2(dv.z, math.hypot(dv.x, dv.y)))
    for (name, role, az, el, dist, sx, sy, E, spread, kelvin, linked) in lights:
        if role.startswith("bg") and cyc_ob is None:
            continue
        if mirror and not role.startswith("bg"):      # key from camera-left instead of camera-right
            az = -az
        if glare_guard and not role.startswith("bg") and cam:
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
        if role in ("bg_side", "bg_pool"):
            ob.visible_camera = False
            deferred.append(ob)
        if linked and hasattr(ob, "light_linking"):
            target_set = pcoll if linked == "product" else bcoll
            ob.light_linking.receiver_collection = target_set if len(target_set.objects) else None
        made.append(name)

    if deferred:
        _place_backdrop_shapers(deferred, c, L, info, cam, back, coll)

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
    metal = None
    if metal_cards and cam is not None:
        try:
            metal = add_metal_cards(objs=objs, camera=cam)
        except Exception as e:
            metal = {"error": str(e)[:200]}
    rims = None
    if camera_rims:
        rims = setup_rims(objs=objs, backdrop=cyc_ob)
        if rim_refine == "auto" and cam is not None and cam.data.type == "PERSP" and rims["rims"]:
            try:
                rims["refine"] = refine_persp_rim()
            except Exception as e:
                rims["refine"] = {"error": str(e)[:200]}
    theme_info = {"theme": theme or "not chosen — ASK the user: light (white) or dark (black) background"}
    if theme:
        theme_info["scene"] = _rename_for_theme(bpy.context.scene, theme)
    if preset != asked_preset:
        theme_info["preset_swapped"] = f"{asked_preset} -> {preset} for the {theme} theme"
    return U.report(preset=preset, **theme_info, L_mm=L * 1000, lights=made, background=list(bgc[:3]),
                    removed_old_lights=old_names, glare_guard_moved=guarded,
                    camera_azimuth=cam_az, rims=rims, metal_cards=metal, doc=P["doc"])




# ------------------------------------------------------------------ backdrop shapers

def _camera_basis(cam, c):
    """Horizontal (right, forward) unit vectors of the camera's view. A straight top-down camera
    has no horizontal forward: its frame-up vector is used instead, so 'behind the product'
    still means the top of the frame."""
    if cam is None:
        return Vector((1, 0, 0)), Vector((0, 1, 0))
    m = cam.matrix_world.to_3x3()
    right = m @ Vector((1, 0, 0)); right.z = 0
    fwd = m @ Vector((0, 0, -1)); fwd.z = 0
    if fwd.length < 0.2:
        fwd = m @ Vector((0, 1, 0)); fwd.z = 0
    if right.length < 1e-6:
        right = Vector((fwd.y, -fwd.x, 0))
    return right.normalized(), fwd.normalized()


def _place_backdrop_shapers(lights, c, L, info, cam, back, coll):
    """Pose the bg_side / bg_pool lights (see the light table above). Energies keep the preset
    formula; only position, aim and shape are set here."""
    U.refresh()                    # matrix_world of the lights just made is stale until then
    right, fwd = _camera_basis(cam, c)
    key = next((o for o in coll.objects if o.type == "LIGHT" and o.get("bpr_role") == "key"), None)
    for ob in lights:
        role = ob.get("bpr_role")
        if role == "bg_side":
            # opposite the key: the product's shadow side meets the bright part of the sweep
            side = -1.0
            if key is not None and (key.matrix_world.translation - c).dot(right) < 0:
                side = 1.0
            ob.location = c + side * right * 2.0 * L + fwd * 1.2 * L + Vector((0, 0, 1.6 * L))
            aim = c + side * right * 0.7 * L + fwd * 1.0 * L
            aim.z = info["min"].z
            ob.rotation_euler = (aim - ob.location).normalized().to_track_quat("-Z", "Y").to_euler()
            ob["bpr_side"] = "right" if side > 0 else "left"
        elif role == "bg_pool":
            ob.data.shape = "ELLIPSE"
            ob.location = c + fwd * 0.6 * L + Vector((0, 0, 2.6 * L))
            yaw = math.atan2(fwd.y, fwd.x) - math.pi / 2
            ob.rotation_euler = (0.0, 0.0, yaw)            # area lights face -Z: straight down
        # the preset distances (2.8 L side, 2.6 L pool) match these poses, so the preset power holds


# ------------------------------------------------------------------ metal reflection cards
#
# A metal surface has no diffuse colour: it shows whatever lies in its mirror direction. With the
# glare guard keeping every light out of that direction (to save the glossy solder mask), pads,
# shields and shells reflect the grey or black room and read as dull paint: grey-brown on a
# light top view, black on a dark sweep. Product photographers put a card where the metal looks.
# Here: area lights in the mirror direction, invisible to the camera and light-linked to the
# all-metal objects only (INCLUDE set), so the mask, silk and plastic bodies never see them.
#   top-down (camera elevation > 70°): every flat metal face mirrors straight up. Card A above the
#     product (1.6 L x 1.1 L, 2 L above) lights pads and leads. Large shields and shells (nickel,
#     stainless, laser-marked, or >= 0.15 L) get card B instead, smaller and offset toward a frame
#     corner and tilted, so they show a gradient: one uniform card bleached a 40 mm module shield
#     flat white and erased its laser marking.
#   angled views: one strip (1.6 L x 0.3 L) in the mirror direction of the view about the floor
#     plane (behind the product, opposite the camera), raised 0.6 L so it reflects in the back of
#     the shields and leaves the front darker; a full-size card there bleached them.
# Energies are relative to the key (same irradiance logic as the rig, so exposure changes cancel);
# tuned on a 150 mm board, Blender 5.2, AgX: light top view and dark 3/4 view.
METAL_FAMILIES_LARGE = ("metal:nickel", "metal:stainless")
METAL_TOPDOWN_EL = 70.0
METAL_K_TOP = 0.12          # card A irradiance vs the key
METAL_K_TOP_B = 0.9         # card B vs card A
METAL_K_ANGLED = 0.054      # strip vs the key


def is_metal_material(m):
    """Library metals (bpr_family metal:* / pcb_finish:*, solder, gold, laser marking) or any
    Principled material with Metallic >= 0.5. Board layers (pcb_copper under the mask, mask, silk,
    FR4) are never metal faces here even when their shader is metallic: lighting the copper under
    a translucent mask would brighten every trace."""
    if m is None:
        return False
    fam, key = (m.get("bpr_family") or ""), (m.get("bpr_key") or "")
    if fam.startswith(("metal", "pcb_finish")) or key in ("pcb_solder", "cmp:gold", "cmp:laser_mark"):
        return True
    if fam.startswith("pcb_") or key.startswith("pcb_"):
        return False               # copper under the mask, mask, silk, FR4: part of the board, not a metal face
    if m.node_tree:
        b = next((n for n in m.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None)
        if b is not None and not b.inputs["Metallic"].is_linked and b.inputs["Metallic"].default_value >= 0.5:
            return True
    return False


def metal_objects(objs):
    """(all-metal objects, large metal objects). Objects mixing metal and plastic slots (a resistor
    body with tin ends) are left out: a card linked to them greys the black bodies."""
    out, large = [], []
    allinfo = U.bbox_info(objs) if objs else None
    L = max(allinfo["max_dim"], 1e-3) if allinfo else 1.0
    for o in objs:
        if o.type != "MESH" or not o.material_slots:
            continue
        mats = [s.material for s in o.material_slots]
        if not all(is_metal_material(m) for m in mats):
            continue
        out.append(o)
        fams = {(m.get("bpr_family") or "") for m in mats if m}
        keys = {(m.get("bpr_key") or "") for m in mats if m}
        if fams & set(METAL_FAMILIES_LARGE) or "cmp:laser_mark" in keys or max(o.dimensions) >= 0.15 * L:
            large.append(o)
    return out, large


def _card(name, coll, size, size_y, spread_deg, loc, aim, energy, receivers, shape="RECTANGLE"):
    ld = bpy.data.lights.new(name, "AREA")
    ld.shape, ld.size, ld.size_y = shape, size, size_y
    ld.spread = math.radians(spread_deg)
    ld.energy = energy
    ob = bpy.data.objects.new(name, ld)
    coll.objects.link(ob)
    ob.location = loc
    ob.rotation_euler = (Vector(aim) - Vector(loc)).normalized().to_track_quat("-Z", "Y").to_euler()
    ob.visible_camera = False
    ob["bpr_role"] = "metal_card"
    ob.light_linking.receiver_collection = receivers
    return ob


def add_metal_cards(objs=None, camera=None, scene=None, scale=1.0):
    """Create the metal reflection cards for this shot (see the block comment above). Re-running
    replaces them. scale multiplies every card (e.g. 0.8 to keep a laser marking readable).
    Returns the cards, their receivers and energies; nothing is made when the product has no
    all-metal object or the rig has no key light."""
    sc = scene or bpy.context.scene
    objs = objs or U.product_objects(sc)
    cam = camera or sc.camera
    coll = bpy.data.collections.get(rig_name(sc))
    if coll is None or cam is None:
        return {"cards": [], "why": "no rig or camera"}
    for o in [o for o in coll.objects if o.get("bpr_role") == "metal_card"]:
        bpy.data.objects.remove(o, do_unlink=True)
    U.refresh()                    # the key and camera may have just been placed
    metal, large = metal_objects(objs)
    key = next((o for o in coll.objects if o.type == "LIGHT" and o.get("bpr_role") == "key"), None)
    if not metal or key is None:
        return {"cards": [], "why": "no all-metal parts" if not metal else "no key light"}
    info = U.bbox_info(objs)
    L = max(info["max_dim"], 1e-3)
    c = info["center"]
    dk = max((key.matrix_world.translation - c).length, 1e-4)
    gk = spread_gain(math.degrees(key.data.spread))
    cpos = cam.matrix_world.translation
    view = c - cpos
    el = math.degrees(math.asin(max(-1.0, min(1.0, -view.normalized().z))))
    tag = U.shot_tag(sc)
    cards = []
    if el >= METAL_TOPDOWN_EL:
        right, fwd = _camera_basis(cam, c)
        small = [o for o in metal if o not in large]
        h = 2.0 * L
        eA = key.data.energy * (h / dk) ** 2 * gk * METAL_K_TOP * scale
        if small:
            a = _card("METAL_card" + tag, coll, 1.6 * L, 1.1 * L, 180, c + Vector((0, 0, h)), c, eA,
                      link_set(U.scene_collection_name("PL_METAL", sc), small, "INCLUDE"))
            cards.append(a)
        if large:
            locB = c - right * 0.55 * L + fwd * 0.45 * L + Vector((0, 0, h))
            dB = (locB - c).length
            b = _card("METAL_card_large" + tag, coll, 0.6 * L, 0.25 * L, 180, locB, c,
                      eA * (dB / h) ** 2 * METAL_K_TOP_B,
                      link_set(U.scene_collection_name("PL_METAL_large", sc), large, "INCLUDE"))
            cards.append(b)
        mode = "top-down"
    else:
        r = Vector((view.x, view.y, -view.z)).normalized()          # mirror of the view about the floor
        D = 0.6 * view.length
        loc = c + r * D
        e = key.data.energy * (D / dk) ** 2 * gk / spread_gain(120) * METAL_K_ANGLED * scale
        loc = loc + Vector((0, 0, 0.6 * L))
        cards.append(_card("METAL_card" + tag, coll, 1.6 * L, 0.3 * L, 120, loc, c, e,
                           link_set(U.scene_collection_name("PL_METAL", sc), metal, "INCLUDE")))
        mode = "angled"
    return U.report(mode=mode, camera_elevation=round(el, 1), metal_objects=len(metal), large=len(large),
                    cards=[{"name": o.name, "energy": round(o.data.energy, 5),
                            "receivers": len(o.light_linking.receiver_collection.objects)} for o in cards],
                    note="judge a preview: shields should show a gradient and keep their marking; "
                         "add_metal_cards(scale=0.8) if they bleach, 1.3 if they stay dull")


# ------------------------------------------------------------------ camera-aware rim lighting
#
# Why two rims. A rim behind the product is placed outside the specular mirror direction of the
# product's flat glossy faces (glare guard). With an ORTHOGRAPHIC camera all view rays are
# parallel, so that mirror direction is one direction for the whole board and the guard is
# exact. A PERSPECTIVE camera fans its rays out by +-atan(sensor/2/lens) (about +-10° at 100 mm),
# and a long strip light adds its own angular extent: near a frame corner the mirror cone of the
# glossy solder mask reaches the strip's edge and the mask shows a washed, desaturated veil. The
# veil stays in the lime/yellow False Color bands, so a red/white count misses it (veil_check
# measures it).
# The fix keeps the ortho rim as is and adds perspective variants that switch with the camera:
#   <SHOT>_RIM_ortho      the original rim; receivers = product (EXCLUDE{backdrop})
#   <SHOT>_RIM_persp      same pose (metals such as module shields keep the rim look);
#                         receivers = product minus solder-mask plates minus parts that still clip
#   <SHOT>_RIM_persp_alt  only if refine finds clipping parts: orbited about world Z through the
#                         product centre by twice the smallest angle that clears them; receivers =
#                         those parts only
# Each has drivers on hide_render and hide_viewport reading scene.camera.data.type (enum as int:
# PERSP 0, ORTHO 1, PANO 2), so swapping the projection — or the active camera — switches rims;
# custom props bpr_role="rim", bpr_camera="ORTHO"/"PERSP" identify them.

CAM_TYPE_INT = {"PERSP": 0, "ORTHO": 1, "PANO": 2}


def link_set(name, objects, state="INCLUDE"):
    """A light-linking receiver collection with exactly `objects`, each with link `state`
    ("INCLUDE" or "EXCLUDE"). Linking collections are reference lists, not in the scene tree."""
    coll = bpy.data.collections.get(name) or bpy.data.collections.new(name)
    for o in list(coll.objects):
        coll.objects.unlink(o)
    for o in objects:
        if o is not None and o.name not in coll.objects:
            coll.objects.link(o)
    for co in coll.collection_objects:
        co.light_linking.link_state = state
    coll["bpr_role"] = "setup"
    return coll


def _add_set_members(coll, objects, state):
    for o in objects:
        if o.name not in coll.objects:
            coll.objects.link(o)
    for co in coll.collection_objects:
        if co.object.name in {o.name for o in objects}:
            co.light_linking.link_state = state


def _camera_driver(ob, expression, scene):
    for prop in ("hide_render", "hide_viewport"):
        ob.driver_remove(prop)
        d = ob.driver_add(prop).driver
        d.type = "SCRIPTED"
        v = d.variables.new()
        v.name, v.type = "t", "SINGLE_PROP"
        v.targets[0].id_type = "SCENE"
        v.targets[0].id = scene
        v.targets[0].data_path = "camera.data.type"
        d.expression = expression


def _shot(scene):
    return scene.get("bpr_shot") or scene.name


def _members(objs):
    """Product objects with collection instances expanded to the objects they instance."""
    return [o for o, _ in U._geometry_items(objs)]


def _mask_plates(objs):
    return [o for o in _members(objs) if o.get("bpr_class") == "MASK" or o.name.upper().startswith(("MASK_", "PCB_MASK"))]


def setup_rims(scene=None, objs=None, backdrop=None):
    """Turn every rim light of the scene's rig into ortho/persp variants (see the block comment
    above). Idempotent: rims already tagged with bpr_camera are rebuilt from the ortho one."""
    sc = scene or bpy.context.scene
    coll = bpy.data.collections.get(rig_name(sc))
    if coll is None:
        return {"rims": []}
    objs = objs if objs is not None else U.product_objects(sc)
    shot = _shot(sc)
    for o in list(coll.objects):                      # drop old persp variants
        if o.get("bpr_role") == "rim" and o.get("bpr_camera") == "PERSP":
            bpy.data.objects.remove(o, do_unlink=True)
    rims = [o for o in coll.objects if o.type == "LIGHT" and o.get("bpr_role") == "rim"]
    backdrop = backdrop or next((o for o in coll.objects if o.name.startswith("STUDIO_cyc")), None)
    plates = _mask_plates(objs)
    out = []
    for rim in rims:
        base = rim.get("bpr_rim_base") or ("RIM" if len(rims) == 1 else rim.name.split(".")[0])
        rim["bpr_rim_base"] = base
        rim.name = f"{shot}_{base}_ortho"
        rim["bpr_camera"] = "ORTHO"
        prod_set = link_set(f"PL_RIM_ortho_{shot}_{base}", [backdrop] if backdrop else [], "EXCLUDE")
        rim.light_linking.receiver_collection = prod_set if len(prod_set.objects) else None
        _camera_driver(rim, "t != 1", sc)
        pr = rim.copy()
        pr.data = rim.data.copy()
        pr.animation_data_clear()
        for c in rim.users_collection:
            c.objects.link(pr)
        pr.name = f"{shot}_{base}_persp"
        pr["bpr_camera"] = "PERSP"
        pset = link_set(f"PL_RIM_persp_{shot}" + ("" if base == "RIM" else f"_{base}"),
                        ([backdrop] if backdrop else []) + plates, "EXCLUDE")
        pr.light_linking.receiver_collection = pset if len(pset.objects) else None
        _camera_driver(pr, "t == 1", sc)
        out.append({"ortho": rim.name, "persp": pr.name, "persp_excludes": [o.name for o in pset.objects]})
    U.refresh()
    return {"rims": out, "mask_plates": [o.name for o in plates]}


def refresh_rim_drivers(scene=None):
    """Re-evaluate the rim drivers now. Changing cam.data.type updates them at once; assigning
    another scene.camera leaves the old dependency in the viewport depsgraph until the drivers
    are touched (a final render builds its own depsgraph and is always right). Call this after
    swapping the active camera."""
    sc = scene or bpy.context.scene
    coll = bpy.data.collections.get(rig_name(sc))
    for o in (coll.objects if coll else []):
        if o.get("bpr_role") == "rim" and o.animation_data:
            for fc in o.animation_data.drivers:
                fc.driver.expression = fc.driver.expression      # tags relations for rebuild
    sc.frame_set(sc.frame_current)
    U.depsgraph_for(sc)


def rim_status(scene=None):
    """Rim lights of the scene with their camera tag and whether they are hidden now.

    Refreshes the drivers first (refresh_rim_drivers), so a swapped camera is reflected."""
    sc = scene or bpy.context.scene
    coll = bpy.data.collections.get(rig_name(sc))
    refresh_rim_drivers(sc)
    return [{"name": o.name, "camera": o.get("bpr_camera"), "hide_render": o.hide_render,
             "hide_viewport": o.hide_viewport}
            for o in (coll.objects if coll else []) if o.get("bpr_role") == "rim"]


def _pixel_rays(sc, cam, pix, w, h):
    """World-space (origin, direction) per pixel centre (x right, y down)."""
    fr = cam.data.view_frame(scene=sc)            # top-right, bottom-right, bottom-left, top-left
    tr, br, bl, tl = fr[0], fr[1], fr[2], fr[3]
    mw = cam.matrix_world
    o_cam = mw.translation.copy()
    fwd = (mw.to_3x3() @ Vector((0, 0, -1))).normalized()
    rays = []
    for x, y in pix:
        u = (x + 0.5) / w
        v = 1.0 - (y + 0.5) / h
        p = mw @ (bl + (br - bl) * u + (tl - bl) * v)
        if cam.data.type == "ORTHO":
            rays.append((p, fwd))
        else:
            rays.append((o_cam, (p - o_cam).normalized()))
    return rays


def _hits_light(hit, refl, light, margin_deg):
    to_l = light.matrix_world.translation - hit
    dist = to_l.length
    if dist == 0:
        return False
    half = 0.5 * max(light.data.size, getattr(light.data, "size_y", light.data.size))
    radius = math.degrees(math.atan(half / dist))
    return math.degrees(refl.angle(to_l, math.pi)) < radius + margin_deg


def refine_persp_rim(scene=None, path=None, max_samples=600, min_hits=3, margin_deg=8.0,
                     scale=25, samples=16):
    """Find the parts that still clip under the perspective rim and give them their own rim.

    Renders a PERSP False Color preview (bpr_render.exposure_check), ray-casts from the camera
    through a sample of the red/white product pixels, reflects each view ray about the surface
    normal and keeps the hits whose reflection lands on a <SHOT>_*_persp light (within its
    angular radius + `margin_deg`). Parts with at least `min_hits` such hits are removed from
    the persp rim and lit by <SHOT>_*_persp_alt, orbited about world Z through the product centre
    by twice the smallest angle (5° steps) at which none of those reflections reaches it.
    Returns the parts, the orbit angle and the before/after red+white share of the product."""
    import numpy as np
    import tempfile, os
    import bpr_render as R
    sc = scene or bpy.context.scene
    cam = sc.camera
    if cam is None or cam.data.type != "PERSP":
        return {"skipped": "camera is not perspective"}
    shot = _shot(sc)
    coll = bpy.data.collections.get(rig_name(sc))
    persp = [o for o in coll.objects if o.get("bpr_role") == "rim" and o.get("bpr_camera") == "PERSP"
             and not o.get("bpr_rim_alt")]
    if not persp:
        return {"skipped": "no persp rim (run setup_rims)"}
    path = path or os.path.join(tempfile.gettempdir(), f"_bpr_rim_{shot}.png")
    rep0 = R.exposure_check(path, scale=scale, samples=samples, scene=sc)
    labels = R.classify_false_color(path)
    h, w = labels.shape
    mask = R.product_mask(sc, w, h)
    hot = mask & (labels >= R.BAND_NAMES.index("red"))
    ys, xs = np.nonzero(hot)
    out = {"red_white_before": round(rep0["product"]["red"] + rep0["product"]["white"], 4)}
    if len(xs) == 0:
        out.update(parts=[], note="no red/white product pixels")
        return out
    sel = np.random.default_rng(0).choice(len(xs), min(max_samples, len(xs)), replace=False)
    dg = U.depsgraph_for(sc)
    hits = {}
    for (orig, d) in _pixel_rays(sc, cam, zip(xs[sel], ys[sel]), w, h):
        ok, loc, nrm, _i, ob, _m = sc.ray_cast(dg, orig, d)
        if not ok or ob is None:
            continue
        n = nrm.normalized()
        if n.dot(d) > 0:
            n = -n
        refl = d - 2.0 * d.dot(n) * n
        for L in persp:
            if _hits_light(loc, refl, L, margin_deg):
                hits.setdefault(ob.original.name, []).append((loc.copy(), refl.copy(), L.name))
                break
    parts = [n for n, v in hits.items() if len(v) >= max(min_hits, int(0.02 * len(sel)))]
    out["hits"] = {k: len(v) for k, v in sorted(hits.items(), key=lambda kv: -len(kv[1]))[:10]}
    if not parts:
        out.update(parts=[], note="red/white pixels are not caused by the persp rim")
        return out
    centre = U.bbox_info(U.product_objects(sc), sc)["center"]
    alts = []
    for L in persp:
        mine = [(loc, refl) for p in parts for (loc, refl, ln) in hits[p] if ln == L.name]
        if not mine:
            continue
        base = L.get("bpr_rim_base", "RIM")
        best = None
        for step in range(1, 19):
            for sign in (1, -1):
                ang = math.radians(5 * step * sign)
                R_ = Matrix.Translation(centre) @ Matrix.Rotation(ang, 4, "Z") @ Matrix.Translation(-centre)
                ghost = L.matrix_world.copy()
                ghost = R_ @ ghost
                class _G:                       # light stand-in for _hits_light
                    matrix_world = ghost
                    data = L.data
                if not any(_hits_light(loc, refl, _G, margin_deg) for loc, refl in mine):
                    best = 5 * step * sign
                    break
            if best is not None:
                break
        if best is None:
            best = 90
        final = max(-120, min(120, 2 * best))
        pset_name = f"PL_RIM_persp_{shot}" + ("" if base == "RIM" else f"_{base}")
        pset = bpy.data.collections[pset_name]
        part_objs = [bpy.data.objects[p] for p in parts]
        _add_set_members(pset, part_objs, "EXCLUDE")
        L.light_linking.receiver_collection = pset
        alt = L.copy()
        alt.data = L.data.copy()
        alt.animation_data_clear()
        for c in L.users_collection:
            c.objects.link(alt)
        alt.name = f"{shot}_{base}_persp_alt"
        alt["bpr_rim_alt"] = True
        alt.matrix_world = (Matrix.Translation(centre) @ Matrix.Rotation(math.radians(final), 4, "Z")
                            @ Matrix.Translation(-centre)) @ L.matrix_world
        aset = link_set(f"PL_RIM_persp_alt_{shot}" + ("" if base == "RIM" else f"_{base}"), part_objs, "INCLUDE")
        alt.light_linking.receiver_collection = aset
        _camera_driver(alt, "t == 1", sc)
        alts.append({"light": alt.name, "orbit_deg": final, "clear_deg": best, "parts": parts})
    U.refresh()
    rep1 = R.exposure_check(path, scale=scale, samples=samples, scene=sc)
    out.update(parts=parts, alt=alts,
               red_white_after=round(rep1["product"]["red"] + rep1["product"]["white"], 4),
               veil=veil_check(rep1["view"], scene=sc))
    return out


def veil_check(view_png, scene=None, mask=None, lum_ratio_max=1.10, sat_diff_max=0.03):
    """Measure the glossy-mask veil a perspective rim leaves near one side of the frame.

    Takes the normal-view preview (bpr_render.exposure_check writes it as <path>_view.png),
    selects solder-mask pixels (G > 1.25 R and G > 1.25 B, inside the product mask when given or
    computable), splits them by the board's horizontal extent into left/centre/right thirds and
    compares mean luminance and mean saturation ((max-min)/max) of the outer thirds.
    Pass: brighter side / darker side <= `lum_ratio_max` and saturation within `sat_diff_max`.
    Reference: a perspective shot with the veil read 1.33 and 0.51 vs 0.66; fixed 1.02, 0.67 vs 0.66.
    A board that is not green needs another pixel selection (pass `mask`)."""
    import numpy as np
    import bpr_render as R
    rgb = R._load_rgb8(view_png).astype(np.float64) / 255.0
    h, w, _ = rgb.shape
    if mask is None and scene is not None:
        try:
            mask = R.product_mask(scene, w, h)
        except Exception:
            mask = None
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    sel = (g > 1.25 * r) & (g > 1.25 * b)
    if mask is not None:
        sel &= mask
    if sel.sum() < 50:
        return {"skipped": "fewer than 50 solder-mask pixels"}
    ys, xs = np.nonzero(sel)
    x0, x1 = xs.min(), xs.max() + 1
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    mx = rgb.max(-1)
    sat = np.where(mx > 0, (mx - rgb.min(-1)) / np.maximum(mx, 1e-6), 0)
    cols = np.arange(w)[None, :]
    def stats(a, bnd):
        m = sel & (cols >= a) & (cols < bnd)
        return float(lum[m].mean()), float(sat[m].mean()), int(m.sum())
    third = (x1 - x0) / 3.0
    L_ = stats(x0, x0 + third)
    R_ = stats(x1 - third, x1)
    ratio = max(L_[0], R_[0]) / max(min(L_[0], R_[0]), 1e-6)
    sdiff = abs(L_[1] - R_[1])
    return {"left": {"lum": round(L_[0], 3), "sat": round(L_[1], 3), "px": L_[2]},
            "right": {"lum": round(R_[0], 3), "sat": round(R_[1], 3), "px": R_[2]},
            "lum_ratio": round(ratio, 3), "sat_diff": round(sdiff, 3),
            "brighter_side": "right" if R_[0] > L_[0] else "left",
            "pass": ratio <= lum_ratio_max and sdiff <= sat_diff_max}


def backdrop_fill(scene=None, energy=None, factor=None):
    """Backdrop-only overhead softbox (bpr_role "bg_fill"): brightens the sweep the camera sees
    around and under the product without touching the product.

    Why: the BG_wash lights aim at the back wall; in high, top-down and documentation views the
    camera mostly sees the floor around the product, which only the key and fill reach. Raising
    the exposure to brighten that floor also pushes the product into AgX's desaturating shoulder
    (a green mask loses chroma). This light is light-linked to the backdrop only (the shot's
    BPR_BACKDROP_LINK set), so the product keeps its exposure and colour; it still casts a soft
    contact pool under the product. Created on first call (energy: `energy`, or half the key),
    then `factor` scales it. Returns the light object, or None when the shot has no backdrop."""
    sc = scene or bpy.context.scene
    with bpy.context.temp_override(scene=sc, view_layer=sc.view_layers[0]):
        coll = bpy.data.collections.get(rig_name())
        bcoll = bpy.data.collections.get(U.scene_collection_name("BPR_BACKDROP_LINK", sc))
        if coll is None or bcoll is None or not len(bcoll.objects):
            return None
        ob = next((o for o in coll.objects if o.type == "LIGHT" and o.get("bpr_role") == "bg_fill"), None)
        if ob is None:
            info = U.bbox_info(U.product_objects(sc), sc)
            L = max(info["max_dim"], 1e-3)
            c = info["center"]
            key = next((o for o in coll.objects if o.type == "LIGHT" and o.get("bpr_role") == "key"), None)
            ld = bpy.data.lights.new("BG_fill" + U.shot_tag(sc), "AREA")
            ld.shape = "RECTANGLE"
            ld.size = ld.size_y = 6.0 * L
            ld.energy = energy if energy is not None else (0.5 * key.data.energy if key else 1.0)
            ob = bpy.data.objects.new(ld.name, ld)
            coll.objects.link(ob)
            ob.location = (c.x, c.y, c.z + 4.0 * L)          # area lights point down -Z by default
            ob["bpr_role"] = "bg_fill"
            if hasattr(ob, "light_linking"):
                ob.light_linking.receiver_collection = bcoll
        if factor:
            ob.data.energy *= factor
    return ob


def scale_lights(factor=1.0, role=None):
    """Quick global or per-role intensity trim after a test render (e.g. role='rim', 0.7)."""
    coll = bpy.data.collections.get(rig_name())
    for o in (coll.all_objects if coll else []):
        if o.type == "LIGHT" and (role is None or o.get("bpr_role") == role):
            o.data.energy *= factor
    return {"scaled": factor, "role": role}

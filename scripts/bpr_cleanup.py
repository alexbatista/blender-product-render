"""Stage 0b: start every job from a clean slate.

    import bpr_cleanup as CL
    CL.clean_slate(dry_run=True)     # what would go (read-only)
    CL.clean_slate()                 # remove it

The skill builds its own cameras, light rigs, backdrops and worlds. Anything of that kind
already in the file was authored for another purpose (usually a quick look in the viewport,
often at a different scale) and degrades the studio result when it is kept:

- a pre-existing camera is typically a 50 mm lens placed close to the product. Turned into a
  shot it gives wide-angle perspective, and on a glossy surface (solder mask, display, lacquer)
  the mirror direction of a wide frame takes in the bright backdrop and the rig: a milky veil
  that desaturates the whole product;
- pre-existing lights (kW spots, area lights sized for another scale) swamp or tint the rig;
- the scene's own render settings survive into the main shot: transparent film (the product
  floats on alpha, no backdrop and no contact shadow in the PNG), caustics, huge sample
  counts, a custom world (HDRI or grey ambient that fills every shadow);
- a user compositor graph post-processes every render.

clean_slate() removes those cameras and lights (objects and their data), resets the world,
colour management, render settings and compositor of every scene that is not a skill shot,
and reports what it removed, so the report can be passed on to the user. The import is
expected to be a clean model; the skill then creates every scene it needs.

Kept: objects listed in `keep`, the skill's own setup (bpr_role tags, STUDIO_*/CAM_* objects in
the skill's collections), and — only when the user explicitly asks to use their own camera —
cameras, with keep_cameras=True.
"""
import bpy
import bpr_util as U

SKILL_COLL_PREFIXES = ("STUDIO_RIG", "CAMERAS", "RIG_", "PL_RIM", "BPR_")
LIGHT_CARD_MAX_FACES = 8


def _is_skill_object(o):
    if o.get("bpr_role") or o.get("bpr_camera"):
        return True
    return any(c.name.startswith(SKILL_COLL_PREFIXES) for c in o.users_collection)


def _is_shot_scene(sc):
    return bool(sc.get("bpr_shot"))


def _emissive(mat):
    if not mat or not mat.node_tree:
        return False
    for n in mat.node_tree.nodes:
        if n.type == "EMISSION":
            return True
        if n.type == "BSDF_PRINCIPLED":
            s = n.inputs.get("Emission Strength")
            c = n.inputs.get("Emission Color")
            if s is not None and (s.is_linked or s.default_value > 0) and c is not None and \
                    (c.is_linked or max(c.default_value[:3]) > 0):
                return True
    return False


def light_cards(scene=None):
    """Mesh planes used as lights: flat (thickness < 1 % of the size), <= 8 faces and an emissive
    material on every slot. Product LEDs and displays are closed bodies and are not matched."""
    sc = scene or bpy.context.scene
    out = []
    for o in sc.objects:
        if o.type != "MESH" or _is_skill_object(o) or not o.material_slots:
            continue
        if len(o.data.polygons) > LIGHT_CARD_MAX_FACES:
            continue
        d = sorted(o.dimensions)
        if d[2] <= 0 or d[0] > 0.01 * d[2]:
            continue                     # not flat: an LED or display body, not a card
        if all(_emissive(s.material) for s in o.material_slots):
            out.append(o)
    return out


def _describe(o):
    d = {"name": o.name, "type": o.type,
         "location": [round(x, 4) for x in o.matrix_world.translation]}
    if o.type == "CAMERA":
        d["lens_mm"] = round(o.data.lens, 1)
        d["projection"] = o.data.type
    elif o.type == "LIGHT":
        d["light"] = o.data.type
        d["energy"] = round(o.data.energy, 3)
    return d


def _remove_objects(objs):
    data = []
    for o in objs:
        if o.type in ("CAMERA", "LIGHT", "LIGHT_PROBE"):
            data.append(o.data)
        bpy.data.objects.remove(o, do_unlink=True)
    for d in data:
        try:
            if d.users == 0:
                (bpy.data.cameras if isinstance(d, bpy.types.Camera) else
                 bpy.data.lights if isinstance(d, bpy.types.Light) else bpy.data.lightprobes).remove(d)
        except (ReferenceError, AttributeError, RuntimeError):
            pass


def _reset_scene(sc, rep):
    """World, colour management, render settings and compositor of a non-shot scene."""
    import bpr_render as R
    changes = []
    r, cy, vs = sc.render, sc.cycles, sc.view_settings
    if r.film_transparent:
        changes.append("film_transparent off (the backdrop and contact shadow must be in the image)")
    if getattr(cy, "caustics_reflective", False) or getattr(cy, "caustics_refractive", False):
        changes.append("caustics off")
    if cy.samples > 1024:
        changes.append(f"samples {cy.samples} -> preview quality")
    w = sc.world
    if w is not None:
        nodes = [n.type for n in w.node_tree.nodes] if w.node_tree else []
        changes.append(f"world '{w.name}' detached ({', '.join(sorted(set(nodes))) or 'no nodes'})")
        sc.world = None
        if w.users == 0:
            bpy.data.worlds.remove(w)
    # a fresh, neutral world; bpr_studio.build() sets its strength per preset
    nw = bpy.data.worlds.new("STUDIO_world")
    sc.world = nw
    try:
        nw.use_nodes = True
    except AttributeError:
        pass
    bg = next((n for n in nw.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs["Color"].default_value = (1, 1, 1, 1)
        bg.inputs["Strength"].default_value = 0.0
    if (vs.view_transform, vs.look, round(vs.exposure, 3), round(vs.gamma, 3)) != ("AgX", "None", 0.0, 1.0) \
            or vs.use_curve_mapping:
        changes.append(f"colour management reset (was {vs.view_transform} / {vs.look} / "
                       f"exposure {vs.exposure:+.2f})")
    vs.view_transform = "AgX"
    try:
        vs.look = "None"
    except TypeError:
        pass
    vs.exposure, vs.gamma = 0.0, 1.0
    vs.use_curve_mapping = False
    ng = getattr(sc, "compositing_node_group", None)
    if ng is not None and not ng.name.startswith("BPR_COMP"):
        sc.compositing_node_group = None
        changes.append(f"compositor graph '{ng.name}' detached")
    with bpy.context.temp_override(scene=sc, view_layer=sc.view_layers[0]):
        R.configure("preview")          # film opaque, caustics off, sane bounces, preview samples
    rep[sc.name] = changes


def clean_slate(dry_run=False, keep=(), keep_cameras=False, remove_light_cards=True, reset_scenes=True):
    """Remove pre-existing cameras, lights, light probes and light cards; reset the world,
    colour management, render settings and compositor of every non-shot scene.

    keep: object names to leave untouched. keep_cameras: only when the user explicitly asked
    to render from their own camera (it is then used with bpr_scene.new_shot(source="camera")).
    dry_run: report only. Run it in stage 0, after the save check and before normalisation.
    """
    keep = set(keep)
    kinds = ("LIGHT", "LIGHT_PROBE") + (() if keep_cameras else ("CAMERA",))
    victims = [o for o in bpy.data.objects
               if o.type in kinds and o.name not in keep and not _is_skill_object(o)]
    cards = []
    if remove_light_cards:
        seen = set()
        for sc in bpy.data.scenes:
            for o in light_cards(sc):
                if o.name not in keep and o.name not in seen:
                    seen.add(o.name)
                    cards.append(o)
    rep = {"dry_run": dry_run,
           "cameras": [_describe(o) for o in victims if o.type == "CAMERA"],
           "lights": [_describe(o) for o in victims if o.type != "CAMERA"],
           "light_cards": [o.name for o in cards],
           "scenes": {}}
    if dry_run:
        rep["scenes"] = {sc.name: "would reset world, colour management, render settings, compositor"
                         for sc in bpy.data.scenes if not _is_shot_scene(sc)}
        return U.report(**rep)
    for sc in bpy.data.scenes:
        if sc.camera is not None and sc.camera in victims:
            sc.camera = None
    _remove_objects(victims + cards)
    for c in list(bpy.data.collections):
        if c.name.startswith("OLD_LIGHTS") and not c.all_objects:
            bpy.data.collections.remove(c)
    if reset_scenes:
        for sc in bpy.data.scenes:
            if not _is_shot_scene(sc):
                _reset_scene(sc, rep["scenes"])
    rep["removed"] = len(victims) + len(cards)
    rep["tell_user"] = ("Removed the file's own cameras/lights and reset world, colour management and "
                        "render settings; the skill creates its own cameras, light rigs and backdrops.")
    return U.report(**rep)

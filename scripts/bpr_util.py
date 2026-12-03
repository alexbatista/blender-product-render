"""Shared helpers for the blender-product-render scripts.

Every bpr_* module imports this one. All functions work on Blender 4.2+ and were
validated on 5.2 LTS. Scene convention after normalisation: 1 Blender unit = 1 m,
real-world product scale, Z up, product resting on (or centred above) the XY plane.
"""
import bpy
import math
import colorsys
from mathutils import Vector, Matrix

# ---------------------------------------------------------------- bounding boxes

SETUP_PREFIXES = ("STUDIO_", "CAMERAS", "CAM_", "RIG_", "STUDIO_RIG", "OLD_LIGHTS", "BPR_DIAG",
                  "PL_RIM", "LIGHTS")
SETUP_ROLES = ("camera", "rig", "backdrop", "lights", "setup")


def is_setup_collection(c):
    """True for collections that hold a shot's camera, light rig, backdrop or parked lights
    (by bpr_role tag or by name), never product geometry."""
    if c.get("bpr_role") in SETUP_ROLES or c.name.startswith(SETUP_PREFIXES):
        return True
    objs = list(c.all_objects)
    return bool(objs) and all(o.type in ("CAMERA", "LIGHT") or o.name.startswith(("STUDIO_", "CAM_"))
                              for o in objs)


def _layer_states(scene):
    """{collection name: LayerCollection} for the scene's first view layer."""
    out = {}
    def walk(lc):
        out[lc.collection.name] = lc
        for ch in lc.children:
            walk(ch)
    vl = scene.view_layers[0]
    if vl.layer_collection is None:      # a scene created in this call has no layer tree yet
        depsgraph_for(scene)
    if vl.layer_collection is not None:
        walk(vl.layer_collection)
    return out


def product_objects(scene=None, include_instances=True):
    """The product of a scene: mesh objects (and collection-instance empties) that render,
    outside camera/rig/backdrop collections and outside collections excluded in the view layer.

    One resolver for camera framing, light placement, exposure masks and new shots: a backdrop
    cyc or a stray camera from another shot's rig inside the "product" makes its bounding box
    metres wide and every placement derived from it absurd."""
    scene = scene or bpy.context.scene
    states = _layer_states(scene)
    out, seen = [], set()
    def walk(coll):
        lc = states.get(coll.name)
        if lc is not None and lc.exclude:
            return
        if coll is not scene.collection and is_setup_collection(coll):
            return
        for o in coll.objects:
            if o.name in seen or o.hide_render or o.name.startswith(("STUDIO_", "CAM_", "BPR_DIAG")) \
                    or o.get("bpr_role") in SETUP_ROLES:
                continue
            if o.type == "MESH" or (include_instances and o.type == "EMPTY" and o.instance_type == "COLLECTION"
                                    and o.instance_collection is not None):
                seen.add(o.name)
                out.append(o)
        for ch in coll.children:
            walk(ch)
    walk(scene.collection)
    return out


def _geometry_items(objects):
    """(object, world matrix) pairs; collection instances expanded to their meshes."""
    from mathutils import Matrix
    items = []
    def add(o, m, depth=0):
        if o.type == "EMPTY" and o.instance_type == "COLLECTION" and o.instance_collection and depth < 4:
            ic = o.instance_collection
            base = m @ Matrix.Translation(-ic.instance_offset)
            for c in ic.all_objects:
                if c.parent is None or c.parent.name not in ic.all_objects:
                    add_tree(c, base, depth + 1)
        elif o.type in {"MESH", "CURVE", "SURFACE", "FONT", "META"}:
            items.append((o, m))
    def add_tree(c, base, depth):
        add(c, base @ c.matrix_world, depth)
        for ch in c.children_recursive:
            add(ch, base @ ch.matrix_world, depth)
    for o in objects:
        add(o, o.matrix_world)
    return items


def world_bbox(objects, scene=None):
    """(min Vector, max Vector) of the EVALUATED world-space bounds of mesh-like objects
    (modifiers included, collection instances expanded) in `scene` (default: context scene).
    Corners that are not finite or lie farther than 1 km are ignored and reported through
    world_bbox.rejected (an exploded modifier must not become the product size)."""
    import numpy as np
    dg = depsgraph_for(scene)
    pts, rejected = [], []
    for o, mw in _geometry_items(objects):
        try:
            ev = o.evaluated_get(dg)
        except Exception:
            ev = o
        m = np.array(mw)
        if o.type == "MESH" and not o.modifiers and len(o.data.vertices) < 2_000_000:
            bb = mesh_coords(o.data)     # exact for rotated parts, never stale
        else:
            bb = np.array([c[:] for c in ev.bound_box])
        w = bb @ m[:3, :3].T + m[:3, 3]
        if len(w) == 0:
            continue
        if not np.isfinite(w).all() or np.abs(w).max() > 1000.0:
            rejected.append(o.name)
            continue
        pts.append(w)
    world_bbox.rejected = rejected
    if not pts:
        return Vector(), Vector()
    a = np.concatenate(pts)
    return Vector(a.min(0)), Vector(a.max(0))


world_bbox.rejected = []


def world_corners(objects, scene=None):
    """Evaluated world-space bounding-box corners (8 per mesh, instances expanded), as
    mathutils Vectors; non-finite or > 1 km corners dropped. For camera framing."""
    import numpy as np
    dg = depsgraph_for(scene)
    out = []
    for o, mw in _geometry_items(objects):
        ev = o.evaluated_get(dg)
        for c in ev.bound_box:
            w = mw @ Vector(c)
            if all(math.isfinite(x) and abs(x) < 1000.0 for x in w):
                out.append(w)
    return out


def refresh():
    """Re-evaluate the depsgraph so matrix_world reflects location/parent edits made in Python.

    Blender only recomputes matrix_world lazily; reading it right after setting .location or
    .parent returns the old value. Call this after any batch of transform edits.
    """
    bpy.context.view_layer.update()


def scene_of(obj, prefer=None):
    """A scene whose view layer contains `obj` (the preferred/window scene first).

    Modifier results, evaluated bounding boxes and matrix_world only exist for objects that are
    in the depsgraph being evaluated; an object that lives only in another scene is returned
    unevaluated (stale bound_box, no modifiers). Collections shared between scenes make the
    object part of several; any of them gives the same geometry."""
    prefer = prefer or bpy.context.scene
    cands = [prefer] + [s for s in bpy.data.scenes if s != prefer]
    for sc in cands:
        if obj.name in sc.objects:
            return sc
    return None


def depsgraph_for(scene=None):
    """The evaluated depsgraph of `scene`'s first view layer, up to date.

    bpy.context.evaluated_depsgraph_get() always evaluates the WINDOW scene; checking another
    scene (exposure_check per shot, new_shot from a source scene) must use that scene's own
    depsgraph or bounding boxes and modifier results come from the wrong scene."""
    scene = scene or bpy.context.scene
    if scene == bpy.context.scene:
        dg = bpy.context.evaluated_depsgraph_get()
    else:
        # a non-window scene has no depsgraph until one is requested in its own context
        # (view_layer.depsgraph is None); temp_override creates and evaluates it
        with bpy.context.temp_override(scene=scene, view_layer=scene.view_layers[0]):
            dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    return dg


def evaluated_world_bounds(objects, scene=None):
    """World-space (min, max) of the EVALUATED geometry of `objects` in `scene` (modifiers,
    instancing and current transforms included), as numpy arrays; (None, None) if empty.
    Collection instances are expanded through the depsgraph's object instances."""
    import numpy as np
    from mathutils import Vector
    dg = depsgraph_for(scene)
    want = {o.name for o in objects}
    mins, maxs = [], []
    for inst in dg.object_instances:
        ob = inst.instance_object if inst.is_instance else inst.object
        src = (inst.parent.original.name if inst.is_instance and inst.parent else None)
        if ob.original.name not in want and src not in want:
            continue
        if ob.type not in ("MESH", "CURVE", "FONT", "SURFACE", "META"):
            continue
        mw = inst.matrix_world
        bb = np.array([(mw @ Vector(c))[:] for c in ob.bound_box])
        if not np.isfinite(bb).all():
            continue
        mins.append(bb.min(0)); maxs.append(bb.max(0))
    if not mins:
        return None, None
    return np.min(mins, 0), np.max(maxs, 0)


def mesh_coords(mesh):
    """Vertex coordinates as an (N,3) numpy array (local space)."""
    import numpy as np
    co = np.empty(len(mesh.vertices) * 3, dtype=np.float64)
    mesh.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def mesh_bounds(mesh):
    """Exact local-space bounds from vertex data (bound_box can be stale right after data edits)."""
    co = mesh_coords(mesh)
    if len(co) == 0:
        return Vector(), Vector()
    return Vector(co.min(axis=0)), Vector(co.max(axis=0))


def bbox_info(objects, scene=None):
    # Empties (groups) have no geometry: measure their mesh descendants instead
    expanded = []
    for o in objects:
        if o.type == "EMPTY" and o.instance_type != "COLLECTION":
            expanded += [c for c in o.children_recursive if c.type == "MESH"]
        else:
            expanded.append(o)
    objects = expanded
    mn, mx = world_bbox(objects, scene)
    size = mx - mn
    return {"min": mn, "max": mx, "center": (mn + mx) * 0.5, "size": size,
            "max_dim": max(size), "diag": size.length, "rejected": list(world_bbox.rejected)}


def check_product_size(info, reference_max_dim=None, limit_m=3.0, ratio=10.0):
    """Raise if a product bounding box is implausible: larger than `limit_m`, or more than
    `ratio` x a known reference size (e.g. the same product measured in the source scene).
    Camera distance, light sizes and backdrop scale all derive from this number."""
    md = float(info["max_dim"])
    if not md or md != md:
        raise RuntimeError("product bounding box is empty: no renderable product objects found")
    if md > limit_m or (reference_max_dim and md > ratio * reference_max_dim):
        raise RuntimeError(
            f"implausible product size {md:.3g} m (reference {reference_max_dim}): a camera, light, "
            f"backdrop or exploded modifier is inside the product set — check product_objects() "
            f"and the collections linked into this scene")
    return md


def resolve_objects(target=None):
    """Accept None (all visible meshes), a collection name, an object name, or a list of names/objects."""
    if target is None:
        return [o for o in bpy.context.scene.objects if o.type == "MESH" and o.visible_get()]
    if isinstance(target, str):
        coll = bpy.data.collections.get(target)
        if coll:
            return [o for o in coll.all_objects if o.type == "MESH"]
        ob = bpy.data.objects.get(target)
        if ob:
            if ob.type == "EMPTY":
                return [c for c in ob.children_recursive if c.type == "MESH"]
            return [ob]
        raise ValueError(f"No collection/object named {target!r}")
    out = []
    for t in target:
        out.extend(resolve_objects(t) if isinstance(t, str) else [t])
    return out

# ---------------------------------------------------------------- collections

def shot_tag(scene=None):
    """Suffix that keeps per-shot data apart: "" for the main scene, "_<shot>" for scenes made by
    bpr_scene.new_shot (scene["bpr_shot"]). Collections such as STUDIO_RIG and CAMERAS and the
    default camera name use it, so each shot owns its own rig and camera while the product
    collections are shared between scenes."""
    sc = scene or bpy.context.scene
    t = sc.get("bpr_shot") if sc else None
    return f"_{t}" if t else ""


def scene_collection_name(base, scene=None):
    return base + shot_tag(scene)


def ensure_collection(path, parent=None):
    """Create nested collections from a 'A/B/C' path and return the leaf."""
    parent = parent or bpy.context.scene.collection
    for name in path.split("/"):
        coll = bpy.data.collections.get(name)
        if coll is None:
            coll = bpy.data.collections.new(name)
        if coll.name not in parent.children:
            try:
                parent.children.link(coll)
            except RuntimeError:
                pass
        parent = coll
    return parent


def move_to_collection(obj, coll):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    coll.objects.link(obj)

# ---------------------------------------------------------------- colour

def srgb_to_linear(c):
    c = float(c)
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_linear(h, alpha=1.0):
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return (srgb_to_linear(r), srgb_to_linear(g), srgb_to_linear(b), alpha)


def linear_to_hsv(rgb):
    def l2s(c):
        c = max(0.0, min(1.0, c))
        return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return colorsys.rgb_to_hsv(*(l2s(c) for c in rgb[:3]))


def hsv_to_linear(h, s, v, alpha=1.0):
    r, g, b = colorsys.hsv_to_rgb(h, s, v)
    return (srgb_to_linear(r), srgb_to_linear(g), srgb_to_linear(b), alpha)


def blackbody_rgb(kelvin):
    """Approximate linear RGB of a blackbody (Tanner Helland fit), normalised to max=1."""
    t = kelvin / 100.0
    r = 255 if t <= 66 else 329.698727446 * ((t - 60) ** -0.1332047592)
    g = 99.4708025861 * math.log(t) - 161.1195681661 if t <= 66 else 288.1221695283 * ((t - 60) ** -0.0755148492)
    b = 255 if t >= 66 else (0 if t <= 19 else 138.5177312231 * math.log(t - 10) - 305.0447927307)
    rgb = [srgb_to_linear(max(0, min(255, x)) / 255.0) for x in (r, g, b)]
    m = max(rgb)
    return tuple(x / m for x in rgb)

# ---------------------------------------------------------------- nodes

def new_material(name, replace=True):
    """Create (or rebuild in place, keeping slot assignments) a node material with an output node."""
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
    try:
        mat.use_nodes = True  # required on 4.x; materials always use nodes on 5.x
    except AttributeError:
        pass
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    return mat, nt, out


def node(nt, kind, loc=(0, 0), **inputs):
    n = nt.nodes.new(kind)
    n.location = loc
    for k, v in inputs.items():
        if k in n.inputs:
            n.inputs[k].default_value = v
        elif hasattr(n, k):
            setattr(n, k, v)
    return n


def link(nt, a, a_sock, b, b_sock):
    nt.links.new(a.outputs[a_sock], b.inputs[b_sock])


def set_inputs(n, **vals):
    for k, v in vals.items():
        if k in n.inputs:
            n.inputs[k].default_value = v


def principled(nt, loc=(0, 0), **vals):
    n = nt.nodes.new("ShaderNodeBsdfPrincipled")
    n.location = loc
    set_inputs(n, **vals)
    return n


def first_principled(mat):
    if not mat or not mat.node_tree:
        return None
    for n in mat.node_tree.nodes:
        if n.type == "BSDF_PRINCIPLED":
            return n
    return None


def material_base_color(mat):
    p = first_principled(mat)
    if p is not None:
        return tuple(p.inputs["Base Color"].default_value)
    return tuple(mat.diffuse_color)


def material_has_image(mat):
    return bool(mat and mat.node_tree and any(n.type == "TEX_IMAGE" and n.image for n in mat.node_tree.nodes))

# ---------------------------------------------------------------- animation (layered actions, 4.4+ / 5.x)

def fcurves_of(id_data):
    """Return the F-Curves of an ID's assigned action, for both legacy and slotted actions."""
    ad = getattr(id_data, "animation_data", None)
    if not ad or not ad.action:
        return []
    act = ad.action
    try:
        from bpy_extras import anim_utils
        cb = anim_utils.animdata_get_channelbag_for_assigned_slot(ad)
        if cb is not None:
            return list(cb.fcurves)
    except Exception:
        pass
    return list(getattr(act, "fcurves", []))


def set_interpolation(id_data, interpolation="BEZIER", easing="AUTO", data_path=None):
    for fc in fcurves_of(id_data):
        if data_path and fc.data_path != data_path:
            continue
        for kp in fc.keyframe_points:
            kp.interpolation = interpolation
            kp.easing = easing


def add_cycles_modifier(id_data, data_path=None):
    for fc in fcurves_of(id_data):
        if data_path and fc.data_path != data_path:
            continue
        if not any(m.type == "CYCLES" for m in fc.modifiers):
            fc.modifiers.new("CYCLES")

# ---------------------------------------------------------------- misc

def look_at(obj, target):
    d = Vector(target) - obj.location
    obj.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def spherical(center, radius, az_deg, el_deg):
    az, el = math.radians(az_deg), math.radians(el_deg)
    return Vector(center) + radius * Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)))


def report(**kw):
    """Make values JSON-serialisable for MCP 'result' dicts."""
    def conv(v):
        if isinstance(v, Vector):
            return [round(x, 6) for x in v]
        if isinstance(v, float):
            return round(v, 6)
        if isinstance(v, dict):
            return {k: conv(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [conv(x) for x in v]
        return v
    return conv(kw)


# ---------------------------------------------------------------- progress

_PROGRESS = globals().get("_PROGRESS", {})


def progress(msg, done=None, total=None, **extra):
    """Report progress of a long step. Prints one `BPR_PROGRESS {json}` line (a background
    phase job's log is parsed for these by bpr_phases.job_status) and keeps the last value in
    `_PROGRESS` so an interactive caller can read it. Cheap: call it per batch or per board,
    not per face."""
    import json
    import time as _t
    rec = {"msg": msg, "t": round(_t.time(), 1)}
    if done is not None:
        rec["done"] = done
    if total is not None:
        rec["total"] = total
    rec.update(extra)
    _PROGRESS.clear()
    _PROGRESS.update(rec)
    print("BPR_PROGRESS " + json.dumps(rec, default=str), flush=True)
    return rec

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

def world_bbox(objects):
    """Return (min Vector, max Vector) of the evaluated world-space bounds of mesh-like objects."""
    mn = Vector((1e18, 1e18, 1e18))
    mx = Vector((-1e18, -1e18, -1e18))
    found = False
    import numpy as np
    for o in objects:
        if o.type not in {"MESH", "CURVE", "SURFACE", "FONT", "META"}:
            continue
        mw = o.matrix_world
        if o.type == "MESH" and len(o.data.vertices) and not o.modifiers:
            # exact and never stale: transform the vertex array
            co = mesh_coords(o.data)
            m = np.array(mw)
            w = co @ m[:3, :3].T + m[:3, 3]
            a, b = w.min(axis=0), w.max(axis=0)
            mn.x, mn.y, mn.z = min(mn.x, a[0]), min(mn.y, a[1]), min(mn.z, a[2])
            mx.x, mx.y, mx.z = max(mx.x, b[0]), max(mx.y, b[1]), max(mx.z, b[2])
            found = True
            continue
        for c in o.bound_box:
            w = mw @ Vector(c)
            mn.x, mn.y, mn.z = min(mn.x, w.x), min(mn.y, w.y), min(mn.z, w.z)
            mx.x, mx.y, mx.z = max(mx.x, w.x), max(mx.y, w.y), max(mx.z, w.z)
            found = True
    if not found:
        return Vector(), Vector()
    return mn, mx


def refresh():
    """Re-evaluate the depsgraph so matrix_world reflects location/parent edits made in Python.

    Blender only recomputes matrix_world lazily; reading it right after setting .location or
    .parent returns the old value. Call this after any batch of transform edits.
    """
    bpy.context.view_layer.update()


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


def bbox_info(objects):
    # Empties (groups) have no geometry: measure their mesh descendants instead
    expanded = []
    for o in objects:
        if o.type == "EMPTY":
            expanded += [c for c in o.children_recursive if c.type == "MESH"]
        else:
            expanded.append(o)
    objects = expanded
    mn, mx = world_bbox(objects)
    size = mx - mn
    return {"min": mn, "max": mx, "center": (mn + mx) * 0.5, "size": size,
            "max_dim": max(size), "diag": size.length}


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

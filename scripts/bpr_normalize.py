"""Bring an imported product to real-world scale, Z-up, grounded at the origin.

    import bpr_normalize
    result = bpr_normalize.run(kind="pcb")                 # PCB from Altium/KiCad OBJ
    result = bpr_normalize.run(kind="product", unit="cm")  # Fusion enclosure OBJ (Fusion writes cm)

Why: Cycles lights (inverse-square falloff), depth of field, subsurface radius and every
procedural texture in bpr_materials are defined in metres. A board imported 100x too big
renders with wrong DOF, wrong SSS and texture grain the size of boulders.

What it does (in this order):
 1. picks the source unit (auto: PCB thickness ≈ 1.6 mm, or product size ≈ 120 mm),
 2. rotates so the board normal / chosen up axis is +Z with the component side up,
 3. bakes the transform into mesh data (procedural textures need 1 unit = 1 m in object space),
 4. moves each object's origin to its own bbox centre (needed for explode/rotate animation),
 5. grounds the product (min Z = 0) and centres it in XY,
 6. parents everything to an Empty `PRODUCT_ROOT` (turntables rotate this, not the meshes),
 7. sets scene units to metric/mm and tightens viewport clip distances.

Cameras and lights already in the file are left untouched and reported, because their
sizes were authored for the old scale; the studio rig replaces them.
"""
import bpy
import math
from mathutils import Vector, Matrix
import bpr_util as U
import bpr_inspect as I

UNIT = I.UNIT_FACTORS


def _make_single_user(objs):
    seen = set()
    for o in objs:
        if o.data and o.data.users > 1 and o.data.name in seen:
            o.data = o.data.copy()
        seen.add(o.data.name)


def run(target=None, kind="auto", unit="auto", up_axis="auto", top_sign="auto",
        rotate_deg=None, ground=True, root_name="PRODUCT_ROOT", recenter_origins=True, front="-Y"):
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH"]
    if not objs:
        raise ValueError("No mesh objects to normalise")
    insp = I.run()
    if kind == "auto":
        kind = "pcb" if insp["source_guess"] in ("altium_obj", "kicad_vrml_or_glb", "pcb2blender") else "product"

    # 1. unit factor
    if unit == "auto":
        unit = insp.get("pcb_unit_guess") if kind == "pcb" else insp.get("product_unit_guess")
        unit = unit or "m"
    # scene.unit_settings.scale_length only changes how numbers are displayed; mesh data stays
    # in raw import units, so the conversion depends on the source unit alone.
    factor = UNIT[unit]

    # 2. rotation: chosen axis (with sign) -> +Z
    info = U.bbox_info(objs)
    if up_axis == "auto":
        axis = min(range(3), key=lambda i: info["size"][i]) if kind == "pcb" else 2
    else:
        axis = "XYZ".index(up_axis.upper().lstrip("+-"))
    if top_sign == "auto":
        sign = insp.get("component_side_sign", 1) if kind == "pcb" else 1
    else:
        sign = int(top_sign)
    if isinstance(up_axis, str) and up_axis.startswith("-"):
        sign = -1
    src = Vector((0, 0, 0)); src[axis] = sign
    R = src.rotation_difference(Vector((0, 0, 1))).to_matrix().to_4x4()
    if rotate_deg:
        rx, ry, rz = (math.radians(a) for a in rotate_deg)
        R = Matrix.Rotation(rz, 4, "Z") @ Matrix.Rotation(ry, 4, "Y") @ Matrix.Rotation(rx, 4, "X") @ R
    M = Matrix.Scale(factor, 4) @ R

    # 3. bake into mesh data
    _make_single_user(objs)
    for o in objs:
        mw = o.matrix_world.copy()
        o.parent = None
        T = M @ mw
        o.data.transform(T)
        if T.determinant() < 0:
            # baking a mirroring transform reverses winding → normals would point inward
            import bmesh
            bm = bmesh.new(); bm.from_mesh(o.data)
            bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
            bm.to_mesh(o.data); bm.free()
        o.matrix_world = Matrix.Identity(4)
        o.data.update()

    # 5. ground + centre
    U.refresh()
    info = U.bbox_info(objs)
    shift = Vector((-info["center"].x, -info["center"].y, -info["min"].z if ground else -info["center"].z))
    T = Matrix.Translation(shift)

    # 4. origins at own bbox centre
    for o in objs:
        o.data.transform(T)
        if recenter_origins:
            mn, mx = U.mesh_bounds(o.data)
            c = (mn + mx) * 0.5
            o.data.transform(Matrix.Translation(-c))
            o.location = c
        o.data.update()

    # 6. root empty
    root = bpy.data.objects.get(root_name)
    if root is None:
        root = bpy.data.objects.new(root_name, None)
        root.empty_display_type = "PLAIN_AXES"
        root.empty_display_size = max(U.bbox_info(objs)["max_dim"] * 0.6, 0.005)
        bpy.context.scene.collection.objects.link(root)
    root.matrix_world = Matrix.Identity(4)
    root["bpr_front"] = front          # which world axis the product's front faces (see bpr_camera)
    for o in objs:
        o.parent = root
        o.matrix_parent_inverse = Matrix.Identity(4)

    U.refresh()
    # 7. units + clipping
    us = bpy.context.scene.unit_settings
    us.system, us.scale_length, us.length_unit = "METRIC", 1.0, "MILLIMETERS"
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                for sp in area.spaces:
                    if sp.type == "VIEW_3D":
                        sp.clip_start, sp.clip_end = 0.0001, 100.0

    final = U.bbox_info(objs)
    others = [(o.name, o.type) for o in bpy.context.scene.objects if o.type in {"CAMERA", "LIGHT"}]
    return U.report(kind=kind, unit=unit, factor=factor, up_axis="XYZ"[axis], sign=sign,
                    size_mm=[x * 1000 for x in final["size"]], objects=len(objs), root=root.name,
                    untouched_cameras_lights=others)

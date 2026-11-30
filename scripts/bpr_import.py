"""Import CAD/EDA exports and split them into named, animatable parts.

    import bpr_import as IM
    IM.import_file(r"C:/.../Case final.obj", split="loose", collection="ENCLOSURE")
    IM.name_parts("ENCLOSURE")       # heuristic names: HOUSING, COVER, WINDOW, SCREW_01, ...

Fusion's OBJ export merges every body into ONE object with several material slots and writes
centimetres, Y-up. Splitting by loose parts recovers the bodies (needed for exploded views and
per-part animation); bpr_normalize then fixes units/orientation.
"""
import bpy
import os
import bpr_util as U


def import_file(path, split="loose", collection="IMPORT", forward="NEGATIVE_Z", up="Y"):
    ext = os.path.splitext(path)[1].lower()
    before = set(bpy.data.objects)
    if ext == ".obj":
        bpy.ops.wm.obj_import(filepath=path, forward_axis=forward, up_axis=up)
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext == ".stl":
        bpy.ops.wm.stl_import(filepath=path)
    elif ext in (".step", ".stp"):
        # provided by the 'STEP Importer' extension (operator id differs between versions)
        for op in ("bpy.ops.wm.step_import", "bpy.ops.import_scene.step"):
            try:
                eval(op)(filepath=path)
                break
            except (AttributeError, RuntimeError):
                continue
        else:
            raise RuntimeError("STEP import needs the 'STEP Importer' extension")
    elif ext == ".pcb3d":
        bpy.ops.pcb2blender.import_pcb3d(filepath=path)
    else:
        raise ValueError(f"Unsupported format {ext}")
    new = [o for o in bpy.data.objects if o not in before]
    coll = U.ensure_collection(collection)
    for o in new:
        U.move_to_collection(o, coll)
    meshes = [o for o in new if o.type == "MESH"]
    if split in ("loose", "material"):
        for o in meshes:
            with bpy.context.temp_override(active_object=o, object=o, selected_objects=[o],
                                           selected_editable_objects=[o]):
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.mesh.separate(type="LOOSE" if split == "loose" else "MATERIAL")
                bpy.ops.object.mode_set(mode="OBJECT")
        meshes = [o for o in coll.objects if o.type == "MESH"]
        for o in meshes:   # drop unused slots so each part reports its real material
            used = {p.material_index for p in o.data.polygons}
            for i in reversed(range(len(o.data.materials))):
                if i not in used and len(o.data.materials) > 1:
                    o.data.materials.pop(index=i)
    return U.report(imported=len(new), parts=len(meshes), collection=coll.name)


def separate_coplanar(target, lift_um=15.0, tol_um=2.0, max_part_ratio=0.5):
    """Lift small parts whose face lies in the same plane as a larger part's face.

    Logo letters, icons, LED diffusers and labels modelled flush with a housing face share that
    plane exactly; Cycles then flickers between the two surfaces (black/stripy lines). For every
    pair of overlapping parts, axis-aligned face planes are compared; when a smaller part has a
    face within tol of a larger part's face plane, the smaller part is moved lift_um outward
    along that axis (away from the larger part's centre). Returns the moves for review.
    """
    import numpy as np
    from mathutils import Vector
    # seated inlays (bpr_inlay) are positioned by bpr_inlay.fix_inlays: lifting them again would
    # break the single front plane they share
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and not o.get("bpr_inlay")]
    U.refresh()
    info = {o: U.bbox_info([o]) for o in objs}
    vol = {o: max(info[o]["size"].x * info[o]["size"].y * info[o]["size"].z, 1e-15) for o in objs}

    def planes(o):
        me = o.data
        n = len(me.polygons)
        if n == 0:
            return {}
        nor = np.empty(n * 3); me.polygons.foreach_get("normal", nor); nor = nor.reshape(-1, 3)
        cen = np.empty(n * 3); me.polygons.foreach_get("center", cen); cen = cen.reshape(-1, 3)
        m = np.array(o.matrix_world)
        cen = cen @ m[:3, :3].T + m[:3, 3]
        nor = nor @ m[:3, :3].T
        out = {}
        for ax in range(3):
            sel = np.abs(nor[:, ax]) > 0.999
            for v in np.unique(np.round(cen[sel, ax] / (tol_um * 1e-6))):
                out.setdefault(ax, set()).add(int(v))
        return out
    P = {o: planes(o) for o in objs}
    moves = []
    for a in objs:
        for b in objs:
            if a is b or vol[a] > vol[b] * max_part_ratio:
                continue
            ia, ib = info[a], info[b]
            if any(ia["max"][i] < ib["min"][i] - 1e-5 or ia["min"][i] > ib["max"][i] + 1e-5 for i in range(3)):
                continue
            hit = None
            for ax, vals in P[a].items():
                shared = vals & P[b].get(ax, set())
                shared |= {v + 1 for v in vals} & P[b].get(ax, set())
                if shared:
                    hit = ax
                    break
            if hit is None:
                continue
            sign = 1.0 if ia["center"][hit] >= ib["center"][hit] else -1.0
            d = Vector((0, 0, 0)); d[hit] = sign * lift_um * 1e-6
            a.location += d
            moves.append((a.name, b.name, "XYZ"[hit], sign * lift_um))
            break
    U.refresh()
    return {"moved": moves}


def name_parts(target, keep_existing=False):
    """Rename parts by size/material: the largest body → HOUSING, large flat → COVER/PLATE,
    translucent → WINDOW/LIGHTPIPE, small metal → SCREW_nn/INSERT_nn, the rest → PART_nn.
    Stores the old name in ['src_name']. Show the table to the user; they know the real names."""
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH"]
    U.refresh()
    rows = []
    infos = {o: U.bbox_info([o]) for o in objs}
    vol = {o: infos[o]["size"].x * infos[o]["size"].y * infos[o]["size"].z for o in objs}
    order = sorted(objs, key=lambda o: -vol[o])
    big = vol[order[0]] if order else 1
    counters = {}
    for rank, o in enumerate(order):
        if keep_existing and not o.name.startswith(("Case", "Body", "Mesh", "Object")):
            continue
        if o.get("bpr_part"):
            continue          # named by bpr_organize: its names are finer than these

        mname = (o.active_material.name.lower() if o.active_material else "")
        s = sorted(infos[o]["size"])
        flat = s[0] < 0.15 * s[2]
        if rank == 0:
            base = "HOUSING"
        elif s[0] < 0.0006 and vol[o] < big * 0.01:
            base = "INLAY"      # sub-0.6 mm flat parts: logo letters, labels, icons, decals
        elif "translucent" in mname or "transparent" in mname or "clear" in mname:
            base = "WINDOW"
        elif any(k in mname for k in ("steel", "metal", "alum", "brass", "zinc")) and vol[o] < big * 0.01:
            base = "SCREW" if s[2] < 0.025 else "METAL"
        elif flat and vol[o] > big * 0.15:
            base = "COVER"
        elif vol[o] > big * 0.25:
            base = "SHELL"
        else:
            base = "PART"
        counters[base] = counters.get(base, 0) + 1
        o["src_name"] = o.get("src_name", o.name)
        o.name = base if base in ("HOUSING",) else f"{base}_{counters[base]:02d}"
        rows.append((o["src_name"], o.name, o.active_material.name if o.active_material else "",
                     [round(x * 1000, 1) for x in infos[o]["size"]]))
    return {"parts": rows}

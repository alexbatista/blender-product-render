"""Read-only scene inspection. Run this first on any new import; it changes nothing.

    import bpr_inspect; result = bpr_inspect.run()

Reports: object/material counts, name-prefix histogram, guessed source exporter,
thin (board-normal) axis, unit guess, layer heights per prefix, cameras/lights,
and whether the file is saved (never start destructive steps on an unsaved file
without saving a copy first).
"""
import bpy
import re
import collections
from mathutils import Vector
import bpr_util as U

ALTIUM_PREFIXES = {"Via", "Track", "Arc", "Pad", "Silk", "PolyRegion", "ComponentBody", "Core", "Solder_Top", "Solder_Bottom"}
UNIT_FACTORS = {"m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254}


def base_name(name):
    return re.sub(r"\.\d+$", "", name)


def guess_source(prefixes, mats):
    names = set(prefixes)
    if len(names & ALTIUM_PREFIXES) >= 5:
        return "altium_obj"
    mnames = " ".join(mats).lower()
    if "pcb" in mnames and ("soldermask" in mnames or "pcb_board" in mnames or "silkscreen" in mnames):
        return "pcb2blender"
    if any(k in mnames for k in ("plastic_-_", "steel_-_", "aluminum_-_", "paint_-_", "metal_-_")):
        return "fusion_obj"
    if any(n.startswith(("F.Cu", "B.Cu", "F_Cu", "PCB")) for n in names):
        return "kicad_vrml_or_glb"
    return "generic"


def guess_pcb_units(thickness_bu):
    """Pick the unit whose conversion makes the board thickness closest to 1.6 mm (log distance)."""
    import math
    if thickness_bu <= 0:
        return None
    best = min(UNIT_FACTORS.items(), key=lambda kv: abs(math.log((thickness_bu * kv[1]) / 0.0016)))
    return best[0]


def guess_product_units(max_dim_bu):
    """Handheld/desk products are usually 20-600 mm; pick the unit landing closest to ~120 mm."""
    import math
    best = min(UNIT_FACTORS.items(), key=lambda kv: abs(math.log(max(max_dim_bu * kv[1], 1e-9) / 0.12)))
    return best[0]


def run(max_list=40):
    scene = bpy.context.scene
    objs = list(scene.objects)
    meshes = [o for o in objs if o.type == "MESH"]
    pref = collections.Counter(base_name(o.name) for o in meshes)
    mats = [m.name for m in bpy.data.materials if m.users]
    source = guess_source(pref.keys(), mats)
    info = U.bbox_info(meshes) if meshes else None

    out = {
        "blender": bpy.app.version_string,
        "file": bpy.data.filepath or "(unsaved)",
        "is_dirty": bpy.data.is_dirty,
        "engine": scene.render.engine,
        "unit_scale_length": scene.unit_settings.scale_length,
        "objects": len(objs), "meshes": len(meshes),
        "materials": len(mats),
        "source_guess": source,
        "prefixes": pref.most_common(max_list),
        "cameras": [o.name for o in objs if o.type == "CAMERA"],
        "lights": [(o.name, o.data.type, round(o.data.energy, 2)) for o in objs if o.type == "LIGHT"],
        "collections": [(c.name, len(c.objects)) for c in bpy.data.collections][:max_list],
    }
    if info:
        size = info["size"]
        thin_axis = min(range(3), key=lambda i: size[i])
        out["bbox_size_bu"] = list(size)
        out["thin_axis"] = "XYZ"[thin_axis]
        out["product_unit_guess"] = guess_product_units(info["max_dim"])

        # PCB-specific: board thickness from the solder-mask planes or the core
        if source in ("altium_obj", "kicad_vrml_or_glb", "pcb2blender"):
            board = [o for o in meshes if base_name(o.name) in ("Core", "Solder_Top", "Solder_Bottom")] or meshes
            binfo = U.bbox_info(board)
            th = binfo["size"][thin_axis]
            out["board_thickness_bu"] = th
            out["pcb_unit_guess"] = guess_pcb_units(th)
            # which side carries the components → "top" direction along the thin axis
            comps = [o for o in meshes if base_name(o.name) == "ComponentBody"]
            if comps:
                mid = binfo["center"][thin_axis]
                above = sum(1 for o in comps if U.bbox_info([o])["center"][thin_axis] > mid)
                out["component_side_sign"] = +1 if above >= len(comps) / 2 else -1
            # layer heights per prefix (min/max along the thin axis), useful for z-fight diagnosis
            levels = collections.defaultdict(collections.Counter)
            for o in meshes:
                p = base_name(o.name)
                if p in ALTIUM_PREFIXES:
                    b = U.bbox_info([o])
                    levels[p][(round(b["min"][thin_axis], 5), round(b["max"][thin_axis], 5))] += 1
            out["layer_levels"] = {k: v.most_common(4) for k, v in levels.items()}

    mat_rows = []
    for m in bpy.data.materials:
        if not m.users:
            continue
        c = U.material_base_color(m)
        mat_rows.append((m.name, m.users, [round(x, 3) for x in c[:3]], U.material_has_image(m)))
    out["material_table"] = sorted(mat_rows, key=lambda r: -r[1])[:max_list * 2]
    return U.report(**out)

"""Chip passives (EIA 01005 … 2512): rebuild body and terminations from the standard package.

EDA exports get chip resistors, MLCCs and chip inductors wrong more often than any other part:
the body box runs the full length and buries the termination caps (a 0402 resistor exported
from Altium has its black body at ±0.45 mm of a 1.0 mm part, so only the 0.05 mm end faces
show tin), the caps are one face thick, or the whole part is one mesh with one colour. Face
segmentation cannot recover a cap that the body covers, and these packages never change shape,
so the part is rebuilt from its measured size and the standard termination band instead:

    body   box between the caps, 2 % of W smaller in cross-section than the caps so the cap
           edge reads as a step; resistor: thick-film overcoat (black), capacitor: sintered
           ceramic (tan), inductor/bead: ferrite (dark grey)
    caps   wrap-around terminations (end face + band on top, bottom and sides), full W x T,
           rounded edges, matte tin

The rebuilt mesh keeps the object (name, transform, parent, collections) and its bottom plane,
so pads, solder fillets and the organisation stay valid. The original mesh is kept as
BPR_ORIG_<name> (bpr_mesh.restore_mesh puts it back). Sibling objects that only held the
caps of a part split by the exporter (<name>.001, <name>_METAL inside the part's footprint)
are moved to the excluded collection BPR_REPLACED.

    import bpr_chips as CH
    CH.find()                 # read-only: which objects are chip passives, size code, problem
    CH.rebuild()              # all of them (geometry phase step "chip_passives")
    CH.rebuild(["TCT_R_0402_01"], body={"R": "cmp:resistor_black"})
"""
import math
import re

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

import bpr_util as U

# EIA size: length, width (mm) and the nominal termination band (mm) — datasheet medians
# (Yageo RC / Murata GRM / TDK MLZ). Thickness is taken from the CAD part.
EIA = {
    "01005": (0.40, 0.20, 0.10),
    "0201": (0.60, 0.30, 0.15),
    "0402": (1.00, 0.50, 0.25),
    "0603": (1.60, 0.80, 0.30),
    "0805": (2.00, 1.25, 0.40),
    "1206": (3.20, 1.60, 0.50),
    "1210": (3.20, 2.50, 0.50),
    "1812": (4.50, 3.20, 0.60),
    "2010": (5.00, 2.50, 0.60),
    "2512": (6.35, 3.20, 0.60),
}
TOL_L, TOL_W = 0.15, 0.25
# Moulded power inductors share these footprints but have a different body (terminals under a
# moulded block): only chip ferrite inductors/beads (01005-1206) are rebuilt.
INDUCTOR_EXCLUDE = ("1210", "1812", "2010", "2512")          # relative tolerance on length / width when matching EIA
KINDS = {"R": "resistor", "C": "capacitor", "L": "inductor", "FB": "inductor"}
BODY = {"resistor": ("resistor_black", "#161616", "satin"),
        "capacitor": ("ceramic_tan", "#9C7A55", "satin"),
        "inductor": ("ferrite", "#38383A", "vdi36")}
COLLECTION_HINT = {"resistor": "resistor", "capacitor": "capacitor", "inductor": "inductor",
                   "bead": "inductor", "ferrite": "inductor"}
_NAME = re.compile(r"(?:^|[_\-\s.])(R|C|L|FB)(?:[_\-\s]?\d*)?[_\-\s]?(01005|0201|0402|0603|0805|1206|1210|1812|2010|2512)",
                   re.IGNORECASE)
_REF = re.compile(r"(?:^|[_\-\s])(R|C|L|FB)\d+(?:$|[_\-\s.])", re.IGNORECASE)


def _kind(o):
    """resistor / capacitor / inductor from the name (TCT_R_0402_01, R12, C_0603) or a
    collection name (… Resistors, … Capacitors, … Inductors); None if unknown."""
    for rx in (_NAME, _REF):
        m = rx.search(o.name)
        if m:
            return KINDS[m.group(1).upper()]
    for c in o.users_collection:
        n = c.name.lower()
        for k, v in COLLECTION_HINT.items():
            if k in n:
                return v
    return None


def _axes(o, extra=()):
    """Local axes (long, wide, up) of the part: up is the local axis closest to world Z."""
    m3 = o.matrix_world.to_3x3()
    zs = [abs((m3 @ Vector(a)).normalized().z) for a in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
    up = int(np.argmax(zs))
    co = _local_coords(o, extra)
    mn, mx = co.min(0), co.max(0)
    d = mx - mn
    rest = [i for i in range(3) if i != up]
    long_, wide = sorted(rest, key=lambda i: -d[i])
    # sign of up: the bottom is the face toward the board (world -Z)
    upw = (m3 @ Vector([1.0 if i == up else 0.0 for i in range(3)])).z
    return long_, wide, up, (1.0 if upw >= 0 else -1.0), mn, mx, d


def match(o):
    """EIA code and the part's local frame for a chip passive, or None."""
    if o.type != "MESH" or len(o.data.vertices) < 8 or _all_metal(o):
        return None                                   # a cap object of a split part
    if any(sl.material and ("led" in sl.material.name.lower()
                            or (sl.material.get("bpr_family") or "") in ("translucent", "led_lens"))
           for sl in o.material_slots):
        return None                                   # an LED filed under passives
    kind = _kind(o)
    if kind is None:
        return None
    sibs = _siblings(o)
    long_, wide, up, sgn, mn, mx, d = _axes(o, sibs)
    s = max(o.matrix_world.to_scale())
    L, W, T = d[long_] * s * 1000, d[wide] * s * 1000, d[up] * s * 1000
    best = None
    for code, (l0, w0, b0) in EIA.items():
        if kind == "inductor" and code in INDUCTOR_EXCLUDE:
            continue
        el, ew = abs(L - l0) / l0, abs(W - w0) / w0
        if el <= TOL_L and ew <= TOL_W and T <= 1.3 * max(W, 0.3):
            score = el + ew
            if best is None or score < best[0]:
                best = (score, code)
    if best is None:
        # the name carries the size (TCT_C_1206_01) but the CAD body is off-standard (a 2.6 x
        # 1.35 mm model on a 1206 footprint): rebuild at the measured size with that band
        nm = _NAME.search(o.name)
        if not nm or T > 1.3 * max(W, 0.3) or (kind == "inductor" and nm.group(2) in INDUCTOR_EXCLUDE):
            return None
        best = (None, nm.group(2))
    return {"object": o.name, "kind": kind, "code": best[1], "L_mm": round(L, 3), "W_mm": round(W, 3),
            "T_mm": round(T, 3), "frame": (long_, wide, up, sgn), "min": mn, "max": mx, "siblings": sibs}


def _metal(mat):
    import bpr_studio as S
    return S.is_metal_material(mat) or (mat is not None and "tin" in mat.name.lower())


def _problem(o, m):
    """Why the CAD part needs a rebuild: buried caps, no caps, or a single material."""
    me = o.data
    long_ = m["frame"][0]
    c = (m["min"][long_] + m["max"][long_]) / 2
    half = (m["max"][long_] - m["min"][long_]) / 2
    band = EIA[m["code"]][2] / 1000 / max(o.matrix_world.to_scale())
    slots = [s.material for s in o.material_slots]
    if m.get("siblings"):
        return "caps split into separate objects"
    if len(slots) < 2 or not any(_metal(x) for x in slots):
        return "single material"
    body_end = 0.0
    for p in me.polygons:
        mat = slots[p.material_index] if p.material_index < len(slots) else None
        if mat is not None and not _metal(mat):
            for vi in p.vertices:
                body_end = max(body_end, abs(me.vertices[vi].co[long_] - c))
    if body_end > half - 0.5 * band:
        return f"body reaches {body_end / half:.0%} of the half length: caps buried"
    return None


def find(target=None):
    """Read-only: chip passives with their EIA code and what is wrong with the CAD model."""
    objs = U.resolve_objects(target) if target is not None else U.product_objects()
    out = []
    for o in objs:
        m = match(o)
        if m:
            out.append({k: m[k] for k in ("object", "kind", "code", "L_mm", "W_mm", "T_mm")} | {"problem": _problem(o, m)})
    by = {}
    for r in out:
        by[f"{r['kind']} {r['code']}"] = by.get(f"{r['kind']} {r['code']}", 0) + 1
    return {"chips": len(out), "with_problem": sum(1 for r in out if r["problem"]), "by_size": by,
            "items": out}


def _box(bm, lo, hi, mat_index, bevel):
    """Axis-aligned box from lo to hi (local), faces tagged with mat_index, edges rounded."""
    res = bmesh.ops.create_cube(bm, size=1.0)
    verts = res["verts"]
    size = Vector(hi) - Vector(lo)
    ctr = (Vector(hi) + Vector(lo)) / 2
    bmesh.ops.scale(bm, vec=size, verts=verts)
    bmesh.ops.translate(bm, vec=ctr, verts=verts)
    for f in {f for v in verts for f in v.link_faces}:
        f.material_index = mat_index
    if bevel > 0:
        edges = list({e for v in verts for e in v.link_edges})
        bmesh.ops.bevel(bm, geom=verts + edges, offset=bevel, segments=3, affect="EDGES",
                        profile=0.5, clamp_overlap=True, material=mat_index)


def _materials(kind, body):
    import bpr_materials as M
    key = (body or {}).get(kind[0].upper()) or (body or {}).get(kind)
    fam, hexc, fin = BODY[kind]
    mb = None
    if key:
        import bpr_library as L
        mb = L.get(key)
    if mb is None:
        mb = M.component_material(fam) if fam in ("ceramic_tan",) else M._lib(f"cmp:{fam}")
    if mb is None:
        mb = M.plastic(f"CMP_{fam}", hexc, finish=fin, sss=0.0, bevel_mm=0.03)
    mt = M.component_material("metal_tin")
    return mb, mt


def _all_metal(o):
    return bool(o.material_slots) and all(_metal(x.material) for x in o.material_slots)


def _siblings(o):
    """Exporter-split cap objects of this part: same base name (<name>.001, <name>_METAL),
    all-metal, centred within one part length of it."""
    base = re.sub(r"(\.\d{3}|_METAL|_TERM\w*)$", "", o.name)
    bb = [o.matrix_world @ Vector(b) for b in o.bound_box]
    oc = sum(bb, Vector()) / 8
    reach = max((bb[i] - bb[j]).length for i in range(8) for j in range(8))
    out = []
    for s in bpy.data.objects:
        if s is o or s.type != "MESH" or not s.name.startswith(base) or not _all_metal(s):
            continue
        if s.users_collection and all(c.name == "BPR_REPLACED" for c in s.users_collection):
            continue
        sc = sum((s.matrix_world @ Vector(b) for b in s.bound_box), Vector()) / 8
        if (sc - oc).length <= reach:
            out.append(s)
    return out


def _local_coords(o, extra=()):
    """Vertex coordinates of o (and of extra objects, mapped into o's local space)."""
    co = np.empty(len(o.data.vertices) * 3)
    o.data.vertices.foreach_get("co", co)
    pts = [co.reshape(-1, 3)]
    inv = o.matrix_world.inverted()
    for e in extra:
        m = inv @ e.matrix_world
        ec = np.empty(len(e.data.vertices) * 3)
        e.data.vertices.foreach_get("co", ec)
        ec = ec.reshape(-1, 3)
        R = np.array(m.to_3x3()); t = np.array(m.translation)
        pts.append(ec @ R.T + t)
    return np.vstack(pts)


def rebuild(target=None, only_problems=False, body=None, keep_original=True):
    """Rebuild chip passives from the EIA package (see the module docstring). `only_problems`
    limits it to parts whose CAD model buries or lacks the caps; by default every chip is
    rebuilt so all of them match. `body` maps R/C/L to a library key for the body material
    (defaults: cmp:resistor_black, cmp:ceramic_tan, cmp:ferrite)."""
    import bpr_mesh as ME
    objs = U.resolve_objects(target) if target is not None else U.product_objects()
    done, skipped, replaced = [], [], []
    rep_coll = None
    shared = {}
    for o in objs:
        m = match(o)
        if not m:
            continue
        prob = _problem(o, m)
        if only_problems and not prob:
            skipped.append(o.name)
            continue
        long_, wide, up, sgn = m["frame"]
        s = max(o.matrix_world.to_scale())
        mn, mx = Vector(m["min"]), Vector(m["max"])
        ctr = (mn + mx) / 2
        L, W, T = (mx - mn)[long_], (mx - mn)[wide], (mx - mn)[up]
        band = min(EIA[m["code"]][2] / 1000 / s, 0.4 * L)
        step = 0.02 * W                                  # cap proud of the body on every side
        r_cap = 0.12 * min(W, T)
        r_body = 0.06 * min(W, T)

        def vec(a, b, c):
            v = [0.0, 0.0, 0.0]
            v[long_], v[wide], v[up] = a, b, c
            return v

        z0 = mn[up] if sgn > 0 else mx[up]               # bottom plane stays where it was
        zdir = 1.0 if sgn > 0 else -1.0
        bm = bmesh.new()
        # body: between the caps' outer ends minus a little, smaller cross-section
        _box(bm, vec(ctr[long_] - L / 2 + band * 0.5, ctr[wide] - W / 2 + step, min(z0 + zdir * step, z0 + zdir * (T - step))),
             vec(ctr[long_] + L / 2 - band * 0.5, ctr[wide] + W / 2 - step, max(z0 + zdir * step, z0 + zdir * (T - step))),
             0, r_body)
        for sgn_l in (-1.0, 1.0):
            a0 = ctr[long_] + sgn_l * (L / 2 - band)
            a1 = ctr[long_] + sgn_l * L / 2
            _box(bm, vec(min(a0, a1), ctr[wide] - W / 2, min(z0, z0 + zdir * T)),
                 vec(max(a0, a1), ctr[wide] + W / 2, max(z0, z0 + zdir * T)), 1, r_cap)
        name = o.data.name
        if keep_original:
            on = "BPR_ORIG_" + o.name
            if bpy.data.meshes.get(on) is None:
                orig = o.data.copy(); orig.name = on; orig.use_fake_user = True
            o["bpr_orig_mesh"] = on
        me = bpy.data.meshes.new(name + "_chip")
        bm.to_mesh(me)
        bm.free()
        kk = (m["kind"], tuple(sorted((body or {}).items())))
        if kk not in shared:
            shared[kk] = _materials(m["kind"], body)
        mb, mt = shared[kk]
        me.materials.append(mb)
        me.materials.append(mt)
        old = o.data
        o.data = me
        if old.users == 0:
            bpy.data.meshes.remove(old)
        ME._smooth_data(me, 40.0)
        for mod in list(o.modifiers):
            if mod.name.startswith("BPR_") or mod.type == "WEIGHTED_NORMAL":
                o.modifiers.remove(mod)
        wn = o.modifiers.new("BPR_WeightedNormal", "WEIGHTED_NORMAL")
        wn.keep_sharp = True
        o["bpr_chip"] = m["code"]
        o["bpr_class"] = o.get("bpr_class", "COMPONENT")
        o["bpr_family"] = "keep"                        # slots are final; assign_materials leaves them
        for sib in m["siblings"]:
            if rep_coll is None:
                rep_coll = bpy.data.collections.get("BPR_REPLACED") or bpy.data.collections.new("BPR_REPLACED")
                if rep_coll.name not in bpy.context.scene.collection.children:
                    bpy.context.scene.collection.children.link(rep_coll)
                rep_coll.hide_render = True
                rep_coll.hide_viewport = True
            for c in list(sib.users_collection):
                c.objects.unlink(sib)
            rep_coll.objects.link(sib)
            replaced.append(sib.name)
        done.append({"object": o.name, "code": m["code"], "kind": m["kind"], "was": prob or "ok"})
    U.refresh()
    by = {}
    for r in done:
        by[f"{r['kind']} {r['code']}"] = by.get(f"{r['kind']} {r['code']}", 0) + 1
    return U.report(rebuilt=len(done), by_size=by, fixed_problems=sum(1 for r in done if r["was"] != "ok"),
                    replaced_siblings=replaced[:30], skipped=len(skipped), items=done[:40],
                    note="original meshes kept as BPR_ORIG_<name>; bpr_mesh.restore_mesh(names) undoes it")

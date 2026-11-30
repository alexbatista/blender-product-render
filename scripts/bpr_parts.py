"""Split merged component bodies into plastic and metal parts.

EDA/MCAD exports often deliver a connector as ONE mesh with ONE colour: the housing, the
contact pins, the SMD feet and the hold-down tabs fused together (Altium bodies from a single
STEP solid, KiCad models flattened to one material). Shading then paints the pins black.
Splitting by loose parts does not help when the pins are welded into the housing, and by
material does not help when there is one material — the parts have to be told apart by shape.

    import bpr_parts as PT
    rep = PT.find_merged()                       # read-only: which components hide metal parts
    PT.preview("CMP_plastic_white_7.6x4.8mm", r"C:\\...\\h2_split.png")   # metal = red; look at it
    PT.split_metal("CMP_plastic_white_7.6x4.8mm", hint="pin_header", finish="gold")
    PT.split_all(exclude=[...])                  # every candidate find_merged() reported

Context from the user ("H2 é um pin header", "o conector de power tem contatos estanhados",
"o MK1 não tem metal") maps to `hint`, `finish` and `exclude`; ask for it when a candidate is
ambiguous in the preview.

Run it in stage 4a after `bpr_pcb.classify()`, `bpr_mesh.repair()` and
`bpr_normals.fix_normals()` (wall thickness is measured with rays that must leave through an
outward-facing opposite face) and before `assign_materials()` (the new
`<name>_METAL` objects get `bpr_class=COMPONENT` and a metal `bpr_family`, so the normal
material pass shades them). On an already finished scene it also assigns the metal material
directly, so it can be used as a repair.

How parts are recognised
1. Faces are grown into planar patches (neighbours within 8° of the seed normal).
2. Per patch: in-plane extents (minor/major via PCA) and wall thickness — a ray cast from the
   patch into the solid along −normal; it counts only when it exits through an antiparallel
   face, so a hole or a pocket does not fake a thin wall.
3. A patch is *bar-like* when both cross-section dimensions are small but real: 0.08 mm ≤
   minor ≤ `pin_mm` and 0.08 mm ≤ thickness ≤ `pin_mm` (the lower bound keeps printed label
   text, 0.01 mm thick, out) (a 0.64 mm header pin, a 0.5 mm JST contact, a bent SMD foot).
   A patch is *sheet-like* when the wall is thinner than `sheet_mm` (0.32 mm) — stamped
   metal: USB/SIM shells, hold-down tabs. Moulded plastic walls are thicker than that.
   Small patches (pin tips, chamfers, the narrow strips of a rolled bend) join bar/sheet
   patches and may chain through each other, so the two legs of an L-shaped SMD lead stay one
   pin. The thickness ray accepts an opposite face of either winding: pins fused into a housing
   often arrive with inverted sides.
4. Connected bar/sheet patches form candidate parts. A part is metal when
   - it contains ≥ 0.5 mm² of sheet that is *bent*: sheet faces at > 60° to the main sheet
     face with ≥ 10 % of its area, each rising ≥ 2 × the sheet thickness, or a rolled bend
     (a fan of narrow sheet faces at intermediate angles) — shells, L-shaped tabs. A flat thin
     plate with slots is a substrate or a label, not stamped metal: its slot walls are at
     exactly 90° and only as tall as the plate is thick, or
   - it is a flat blade repeated at least twice (wire-to-board contacts: thin, wide, 0.5–6 mm²
     each — a substrate or label is a single plate), or
   - it is a real bar (opposite faces, length ≥ 3 × width, less than 1 mm² of thin-and-wide
     faces unless repeated: the strips between the slots of a plate come attached to the
     plate's broad faces) AND it is either repeated
     (same size as another part: pins come at a pitch) or reaches the board (feet, tabs).
   A thin plastic lip on top of a housing is a bar too, but it is single and floats → plastic.
5. Loose pieces inside the object (pins modelled as separate shells but given the housing's
   colour): a small piece repeated at least twice whose thinnest side is pin-sized (0.08 mm
   up — flat label glyphs repeat too, but have no thickness) and that is ≥ 3 × longer than
   thick is metal as a whole.
`hint` loosens or tightens this: "pin_header", "box_header", "wire_to_board" (bars only),
"shielded" / "usb" / "sim" (sheets matter, bars too), "ic" (gull-wing leads).

Tested on the Florence board (Altium OBJ): 3-pin header H2 (pins and bent SMD feet fused into
the housing), 2×5 box header (pins as loose shells in the housing colour), side-entry power
connector (flat blades + rolled hold-down tabs), USB-C shell, SIM holder cage, JST housings —
all split correctly; a MEMS-mic substrate (thin slotted plate) and printed label text are left
alone.

Always look at `preview()` before splitting a part you have not seen before; if a region is
wrong, pass `pin_mm`/`sheet_mm` or a different hint, or fix the faces by hand
(`material_index`) — `split_metal(..., faces=[...])` accepts an explicit face list.
"""
import bpy
import bmesh
import math
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import bpr_util as U

MM = 1e-3
PLASTIC_FAMILIES = {"plastic_dark", "plastic_natural", "plastic_white", "colored_plastic",
                    "epoxy_black", "part", None}
HINTS = {  # pin_mm, sheet_mm, need_repeat_or_board, sheets_on
    "auto": (0.9, 0.32, True, True),
    "pin_header": (1.0, 0.0, True, False),
    "box_header": (1.0, 0.0, True, False),
    "wire_to_board": (0.9, 0.32, True, True),
    "shielded": (0.9, 0.4, True, True),
    "usb": (0.9, 0.4, True, True),
    "sim": (0.9, 0.4, True, True),
    "ic": (0.6, 0.0, True, False),
}


# ----------------------------------------------------------------- analysis

# Faces of the last analyze() per object that are stamped sheet (shells, hold-down tabs) rather
# than contacts; split_metal uses it to give tabs their own object and finish.
LAST_SHEET_FACES = {}

def _patches(bm, ang):
    cos_a = math.cos(math.radians(ang))
    patch = [-1] * len(bm.faces)
    groups = []
    for f in bm.faces:
        if patch[f.index] >= 0:
            continue
        pid = len(groups)
        n0 = f.normal.copy()
        stack, fl = [f], []
        patch[f.index] = pid
        while stack:
            g = stack.pop()
            fl.append(g)
            for e in g.edges:
                for h in e.link_faces:
                    if patch[h.index] < 0 and h.normal.dot(n0) > cos_a:
                        patch[h.index] = pid
                        stack.append(h)
        groups.append(fl)
    return patch, groups


def _patch_info(groups, bvh):
    info = []
    for fl in groups:
        areas = [f.calc_area() for f in fl]
        area = sum(areas)
        n = Vector()
        for f, a in zip(fl, areas):
            n += f.normal * a
        n = n.normalized() if n.length > 0 else fl[0].normal.copy()
        pts = np.array([v.co[:] for f in fl for v in f.verts])
        u = n.orthogonal().normalized()
        v = n.cross(u)
        uv = np.stack([pts @ np.array(u[:]), pts @ np.array(v[:])], 1)
        c = uv - uv.mean(0)
        if len(c) > 2 and np.ptp(c) > 0:
            _, vec = np.linalg.eigh(c.T @ c)
            pr = c @ vec
            minor, major = sorted(pr.max(0) - pr.min(0))
        else:
            minor = major = 0.0
        big = fl[int(np.argmax(areas))]
        nb = big.normal
        hit = bvh.ray_cast(big.calc_center_median() - nb * 1e-7, -nb, 0.05)
        # any parallel face counts (|dot|): the opposite wall may still be wound the wrong way
        # here — pins fused into a housing are exactly where ray-parity normals go wrong
        th = hit[3] if (hit[0] is not None and abs(hit[1].dot(nb)) > 0.9) else 1.0
        info.append(dict(area=area, n=n, minor=minor, major=major, th=th,
                         zmin=float(pts[:, 2].min()), zmax=float(pts[:, 2].max()),
                         lo=pts.min(0), hi=pts.max(0)))
    return info


def _adjacency(bm, patch, npatch):
    """Patch adjacency plus the length of every patch-to-patch border."""
    adj = [set() for _ in range(npatch)]
    border = {}
    for e in bm.edges:
        ps = {patch[f.index] for f in e.link_faces}
        if len(ps) > 1:
            ln = e.calc_length()
            for a in ps:
                adj[a] |= ps - {a}
                for b in ps - {a}:
                    border[(a, b)] = border.get((a, b), 0.0) + ln
    return adj, border


def analyze(obj, hint="auto", pin_mm=None, sheet_mm=None, ang=8.0, debug=False):
    """Return (metal_face_indices, report) for one object; changes nothing."""
    o = bpy.data.objects[obj] if isinstance(obj, str) else obj
    p_mm, s_mm, need_ctx, sheets_on = HINTS.get(hint, HINTS["auto"])
    pin = (pin_mm or p_mm) * MM
    sheet = (sheet_mm if sheet_mm is not None else s_mm) * MM
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.transform(o.matrix_world)
    bm.normal_update()
    bm.faces.ensure_lookup_table()
    bvh = BVHTree.FromBMesh(bm)
    patch, groups = _patches(bm, ang)
    info = _patch_info(groups, bvh)
    adj, border = _adjacency(bm, patch, len(groups))
    bar = [0.08 * MM <= i["th"] <= pin and 0.08 * MM <= i["minor"] <= pin * 1.05 for i in info]
    shp = [sheets_on and sheet > 0 and 0.03 * MM <= i["th"] <= sheet for i in info]
    cap = [i["major"] <= pin * 1.3 and i["area"] <= (pin * 1.3) ** 2 for i in info]
    def components(core):
        # caps may chain through caps: a rolled bend is a fan of narrow patches, none of which
        # is a bar on its own, between the two straight legs of a pin
        member = [core[k] or cap[k] for k in range(len(groups))]
        comp, out = [-1] * len(groups), []
        for k in range(len(groups)):
            if not member[k] or comp[k] >= 0:
                continue
            cid, st, lst = len(out), [k], []
            comp[k] = cid
            while st:
                a = st.pop()
                lst.append(a)
                for b in adj[a]:
                    if member[b] and comp[b] < 0:
                        comp[b] = cid
                        st.append(b)
            if any(core[k] for k in lst):
                out.append(lst)
        return out
    parts = [("part", p) for p in components([b or t for b, t in zip(bar, shp)])]
    # per-part geometry
    side = o.get("bpr_side", "T")
    zs = [i["zmin"] for i in info] if side != "B" else [-i["zmax"] for i in info]
    obj_bottom = min(zs)
    rows = []
    for kind, lst in parts:
        lo = np.min([info[k]["lo"] for k in lst], 0)
        hi = np.max([info[k]["hi"] for k in lst], 0)
        bars = [k for k in lst if bar[k]]
        sheet_area = sum(info[k]["area"] for k in lst if shp[k])
        sp = [k for k in lst if shp[k]]
        bent = False
        if sp:                               # second sheet orientation with real area
            main = max(sp, key=lambda k: info[k]["area"])
            a_main = sum(info[k]["area"] for k in sp if abs(info[k]["n"].dot(info[main]["n"])) >= 0.5)
            t_main = info[main]["th"]
            # a side face counts as a bent wall only when it rises well above the sheet
            # thickness; the edge faces of a slotted plate are as tall as the plate is thick
            a_side = sum(info[k]["area"] for k in sp if abs(info[k]["n"].dot(info[main]["n"])) < 0.5
                         and info[k]["minor"] >= 2 * t_main)
            # a rolled bend shows up as a fan of narrow patches at intermediate angles; a
            # punched slot only has walls at exactly 90°
            rolled = sum(1 for k in sp if 0.15 < abs(info[k]["n"].dot(info[main]["n"])) < 0.9)
            bent = a_side >= max(0.1 * a_main, 0.3 * MM * MM) or rolled >= 2
        w = float(np.median([info[k]["minor"] for k in bars])) if bars else 0.0
        length = max((info[k]["major"] for k in bars), default=0.0)
        anti = any(info[a]["n"].dot(info[b]["n"]) < -0.95 for a in bars for b in bars)
        # thin AND wide faces that are not bars: the faces of a flat plate (substrate, label)
        plate = sum(info[k]["area"] for k in lst if shp[k] and not bar[k])
        zb = min(zs[k] for k in lst)
        sig = tuple(np.round(np.sort(hi - lo) / (0.05 * MM)).astype(int))
        rows.append(dict(kind=kind, plate=plate, patches=lst, w=w, length=length, anti=anti, sheet_area=sheet_area, bent=bent,
                         board=(zb - obj_bottom) < 0.3 * MM, sig=sig, n=len(lst)))
    sigs = {}
    for r in rows:
        sigs[r["sig"]] = sigs.get(r["sig"], 0) + 1
    metal, sheet_metal = set(), set()
    kinds = {"bar": 0, "sheet": 0, "rejected": 0}
    for r in rows:
        rep_n = sigs[r["sig"]]
        is_sheet = r["sheet_area"] >= 0.5 * MM * MM and r["bent"]
        # flat blades (wire-to-board contacts) are thin and wide but come in identical sets;
        # a substrate or a label is a single plate
        is_blade = (rep_n >= 2 and r["anti"] and 0.5 * MM * MM <= r["sheet_area"] <= 6 * MM * MM)
        plate_ok = r["plate"] < 1.0 * MM * MM or (rep_n >= 2 and r["plate"] < 6 * MM * MM)
        is_bar = (r["anti"] and r["w"] > 0 and r["length"] >= 3 * r["w"] and len(r["patches"]) >= 3
                  and plate_ok)
        is_sheet = is_sheet or is_blade
        ctx = (not need_ctx) or sigs[r["sig"]] >= 2 or r["board"]
        if is_sheet or (is_bar and ctx):
            metal.update(r["patches"])
            kinds["sheet" if is_sheet else "bar"] += 1
            if is_sheet and not is_blade:
                sheet_metal.update(r["patches"])
        elif is_bar:
            kinds["rejected"] += 1
    faces = {f.index for f in bm.faces if patch[f.index] in metal}
    # loose pieces: pins that are separate shells but share the body's material. A small,
    # repeated piece whose thinnest dimension is pin-sized is metal as a whole.
    piece = [-1] * len(bm.faces)
    pieces = []
    for f in bm.faces:
        if piece[f.index] >= 0:
            continue
        pid, st, fl = len(pieces), [f], []
        piece[f.index] = pid
        while st:
            g = st.pop()
            fl.append(g.index)
            for e in g.edges:
                for h in e.link_faces:
                    if piece[h.index] < 0:
                        piece[h.index] = pid
                        st.append(h)
        pieces.append(fl)
    loose = 0
    if len(pieces) > 1:
        dims = []
        for fl in pieces:
            pts = np.array([v.co[:] for i in fl for v in bm.faces[i].verts])
            dims.append(np.sort(pts.max(0) - pts.min(0)))
        biggest = int(np.argmax([d[2] * d[1] for d in dims]))
        psig = [tuple(np.round(d / (0.05 * MM)).astype(int)) for d in dims]
        for k, (fl, d) in enumerate(zip(pieces, dims)):
            if k == biggest or len(fl) < 6:
                continue
            if 0.08 * MM <= d[0] <= pin * 1.2 and d[2] >= 3 * d[0] and psig.count(psig[k]) >= 2:
                if not set(fl) <= faces:
                    loose += 1
                faces.update(fl)
    faces = sorted(faces)
    LAST_SHEET_FACES[o.name] = sorted(f.index for f in bm.faces if patch[f.index] in sheet_metal)
    total = len(bm.faces)
    if debug:
        print([(r["kind"], len(r["patches"]), round(r["w"] * 1e3, 2), round(r["length"] * 1e3, 2),
                r["anti"], r["bent"], r["board"], sigs[r["sig"]], round(r["plate"] * 1e6, 2)) for r in rows])
    bm.free()
    return faces, U.report(object=o.name, faces=total, metal_faces=len(faces),
                           metal_share=round(len(faces) / max(total, 1), 3),
                           parts=dict(kinds, loose_pieces=loose),
                           hint=hint)


def find_merged(target=None, min_share=0.03, families=PLASTIC_FAMILIES, min_size_mm=2.5):
    """Read-only. Components shaded as one plastic that contain recognisable metal parts."""
    U.refresh()
    out = []
    for o in U.resolve_objects(target):
        if o.type != "MESH" or o.get("bpr_class", "COMPONENT") != "COMPONENT":
            continue
        if o.get("bpr_family") not in families or o.name.endswith("_METAL"):
            continue
        if len(o.data.polygons) < 40 or max(U.bbox_info([o])["size"]) < min_size_mm * MM:
            continue
        faces, rep = analyze(o)
        p = rep["parts"]
        if rep["metal_share"] >= min_share and p["bar"] + p["sheet"] + p["loose_pieces"] > 0:
            out.append(rep)
    out.sort(key=lambda r: -r["metal_faces"])
    return U.report(candidates=out, count=len(out))


# ----------------------------------------------------------------- edit

def _metal_family(finish):
    return {"gold": "gold", "tin": "metal_tin", "nickel": "metal_nickel"}.get(finish, "metal_tin")


HINT_FINISH = {"pin_header": "gold", "box_header": "gold", "usb": "nickel", "shielded": "nickel",
               "sim": "nickel", "wire_to_board": "tin", "ic": "tin"}


def split_metal(obj, hint="auto", finish="auto", faces=None, pin_mm=None, sheet_mm=None,
                separate=True, fix_normals=True, separate_tabs=True):
    """Move the metal faces of `obj` into `<name>_METAL` (or a second material slot).

    finish: "gold" (header/IDC contacts), "tin" (wire-to-board, feet, tabs), "nickel" (shells),
    or "auto": from the hint, else gold when the metal is mostly pins and nickel when it is
    mostly stamped sheet (shells, cages). The user's word always wins ("os pinos são
    estanhados" → finish="tin").
    separate=False keeps one object and only adds a metal material slot on those faces.
    separate_tabs: when a part has both contacts and stamped sheet (hold-down tabs, a side
    bracket of odd shape, a USB/SIM cage), the sheet goes to `<name>_TABS` — tin for tabs,
    nickel when the sheet dominates (a shell) — and the contacts to `<name>_METAL` in `finish`
    (auto: gold).
    fix_normals: audit both halves together after the split and re-orient them when more than
    1 % of the visible faces are back faces, keeping the change only if the audit improves. Pins fused
    into a housing are where orientation most often goes wrong (a pin face "sees" the housing
    walls around it); run bpr_normals.fix_normals on the whole part *before* splitting (stage
    2d) and let this check catch what is left.
    """
    import bpr_materials as M
    o = bpy.data.objects[obj] if isinstance(obj, str) else obj
    if faces is None:
        faces, rep = analyze(o, hint=hint, pin_mm=pin_mm, sheet_mm=sheet_mm)
    else:
        rep = U.report(object=o.name, metal_faces=len(faces), hint="manual")
    if not faces:
        return U.report(split=False, **rep)
    finish_was_auto = finish == "auto"
    if finish == "auto":
        p = rep.get("parts", {})
        finish = HINT_FINISH.get(hint) or (
            "nickel" if p.get("sheet", 0) > p.get("bar", 0) + p.get("loose_pieces", 0) else "gold")
    fam = _metal_family(finish)
    mat = M.component_material(fam)
    if o.data.users > 1:
        o.data = o.data.copy()
    me = o.data
    sel = np.zeros(len(me.polygons), bool)
    sel[faces] = True
    if not separate:
        if mat.name not in [m.name for m in me.materials if m]:
            me.materials.append(mat)
        idx = [i for i, m in enumerate(me.materials) if m and m.name == mat.name][0]
        mi = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get("material_index", mi)
        mi[sel] = idx
        me.polygons.foreach_set("material_index", mi)
        me.update()
        return U.report(split=True, separate=False, material=mat.name, **rep)
    # tabs/shells (stamped sheet) and contacts (pins) get their own objects when both exist:
    # contacts take the requested finish, tabs stay tin unless the whole part is sheet metal
    tabs = np.zeros(len(me.polygons), bool)
    if separate_tabs and rep.get("hint") != "manual":
        tf = [i for i in LAST_SHEET_FACES.get(o.name, []) if i < len(tabs)]
        tabs[tf] = True
        tabs &= sel
        if tabs.all() or not (sel & ~tabs).any():
            tabs[:] = False                       # only sheet metal: one object, one finish
    # a cage/shell dwarfs its contacts; hold-down tabs do not
    shell_like = int(tabs.sum()) > 3 * int((sel & ~tabs).sum())
    if tabs.any() and finish_was_auto and not HINT_FINISH.get(hint):
        fam, mat = "gold", M.component_material("gold")      # contacts next to a shell/tabs
    groups = [("_METAL", sel & ~tabs, mat, fam)]
    if tabs.any():
        tfam = "metal_nickel" if shell_like else "metal_tin"   # USB/SIM cages vs solder tabs
        groups.append(("_TABS", tabs, M.component_material(tfam), tfam))
    made = []
    for suffix, keep, gmat, gfam in groups:
        new = o.copy()
        new.data = me.copy()
        new.name = new.data.name = f"{o.name}{suffix}"
        for c in o.users_collection:
            c.objects.link(new)
        _keep_faces(new, keep)
        new.data.materials.clear()
        new.data.materials.append(gmat)
        new["bpr_class"] = "COMPONENT"
        new["bpr_family"] = gfam
        new["bpr_split_from"] = o.name
        made.append(new)
    _keep_faces(o, ~sel)
    o["bpr_has_metal_split"] = ",".join(n.name for n in made)
    U.refresh()
    nrep = None
    if fix_normals:
        nrep = _reorient_if_better([o] + made)
    return U.report(split=True, separate=True, metal_object=made[0].name,
                    tabs_object=made[1].name if len(made) > 1 else None,
                    material=mat.name, normals=nrep, **rep)


def _keep_faces(ob, keep):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[i] for i in np.flatnonzero(~keep)], context="FACES")
    loose = [v for v in bm.verts if not v.link_faces]
    bmesh.ops.delete(bm, geom=loose, context="VERTS")
    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()


def _reorient_if_better(parts, threshold=0.01):
    """Audit the split halves *together* (faces of a pin buried in the housing stay hidden, as
    in the render); if more than `threshold` of the visible faces are back faces, re-run the
    normal fix on each half and keep it only if the joint audit improves."""
    import bpr_normals as NR
    before = NR.audit_normals(list(parts), grid=80)["share"]
    if before <= threshold:
        return {"back_share": before, "action": "kept"}
    keeps = {ob.name: ob.data.copy() for ob in parts}
    NR.fix_normals(list(parts), verify=False)
    after = NR.audit_normals(list(parts), grid=80)["share"]
    if after < before:
        for m in keeps.values():
            bpy.data.meshes.remove(m)
        return {"back_share": after, "was": before, "action": "re-oriented"}
    for ob in parts:
        old, keep = ob.data, keeps[ob.name]
        ob.data = keep
        keep.name = old.name
        bpy.data.meshes.remove(old)
    return {"back_share": before, "tried": after, "action": "kept (re-run was not better)"}


def split_all(target=None, finish="auto", min_share=0.03, exclude=()):
    """split_metal() on every find_merged() candidate (skip names in `exclude`)."""
    rep = find_merged(target, min_share=min_share)
    done = []
    for c in rep["candidates"]:
        if c["object"] in exclude:
            continue
        r = split_metal(c["object"], finish=finish)
        done.append(dict(object=c["object"], metal_object=r.get("metal_object"),
                         metal_faces=r["metal_faces"], parts=c["parts"]))
    return U.report(split=done, count=len(done))


# ----------------------------------------------------------------- visual check

def preview(obj, path, hint="auto", faces=None, size=600, samples=16, view=(1, -1.3, 1.1), **kw):
    """Render `obj` alone with metal faces red and plastic grey, saved to `path`.

    Runs on a temporary scene, so the user's scene, camera and lights are untouched.
    view: direction from the part to the camera; render both sides of connectors
    (e.g. (1, -1.3, 1.1) and (-1, 1.3, 1.1)) — pins usually exit on one side only.
    """
    o = bpy.data.objects[obj] if isinstance(obj, str) else obj
    if faces is None:
        faces, rep = analyze(o, hint=hint, **kw)
    else:
        rep = U.report(object=o.name, metal_faces=len(faces))
    sc = bpy.data.scenes.new("BPR_PARTS_PREVIEW")
    try:
        me = o.data.copy()
        tmp = bpy.data.objects.new("BPR_PARTS_TMP", me)
        tmp.matrix_world = o.matrix_world
        sc.collection.objects.link(tmp)
        def mk(name, col):
            m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
            m.use_nodes = True
            b = m.node_tree.nodes.get("Principled BSDF")
            b.inputs["Base Color"].default_value = col
            b.inputs["Roughness"].default_value = 0.55
            return m
        me.materials.clear()
        me.materials.append(mk("BPR_PREV_PLASTIC", (0.12, 0.12, 0.13, 1)))
        me.materials.append(mk("BPR_PREV_METAL", (0.9, 0.05, 0.02, 1)))
        mi = np.zeros(len(me.polygons), np.int32)
        mi[list(faces)] = 1
        me.polygons.foreach_set("material_index", mi)
        w = bpy.data.worlds.new("BPR_PREV_W")
        w.use_nodes = True
        w.node_tree.nodes["Background"].inputs[0].default_value = (1, 1, 1, 1)
        sc.world = w
        cam = bpy.data.objects.new("BPR_PREV_CAM", bpy.data.cameras.new("BPR_PREV_CAM"))
        sc.collection.objects.link(cam)
        sc.camera = cam
        b = U.bbox_info([o])
        c, r = b["center"], max(b["size"])
        cam.data.type = "ORTHO"
        cam.data.ortho_scale = r * 1.4
        cam.data.clip_start, cam.data.clip_end = 1e-5, 1.0
        cam.location = c + Vector(view).normalized() * r * 4
        cam.rotation_euler = (c - cam.location).to_track_quat("-Z", "Y").to_euler()
        sc.render.engine = "CYCLES"
        sc.cycles.samples = samples
        sc.cycles.use_denoising = False
        sc.render.resolution_x = sc.render.resolution_y = size
        sc.render.filepath = path
        bpy.ops.render.render(write_still=True, scene=sc.name)
    finally:
        for ob in list(sc.objects):
            data = ob.data
            bpy.data.objects.remove(ob)
            if isinstance(data, bpy.types.Mesh):
                bpy.data.meshes.remove(data)
            elif isinstance(data, bpy.types.Camera):
                bpy.data.cameras.remove(data)
        if sc.world:
            bpy.data.worlds.remove(sc.world)
        bpy.data.scenes.remove(sc)
    return U.report(path=path, **rep)


# Inlays (glyph seated in a host pocket) live in bpr_inlay; exposed here as well.
def find_inlays(*a, **kw):
    import bpr_inlay
    return bpr_inlay.find_inlays(*a, **kw)


def fix_inlays(*a, **kw):
    import bpr_inlay
    return bpr_inlay.fix_inlays(*a, **kw)

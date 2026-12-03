"""Fix face normals of imported CAD/EDA geometry before any shading.

    import bpr_normals as NR
    rep = NR.fix_normals()                 # all scene meshes (after bpr_normalize)
    rep = NR.fix_normals("ENCLOSURE")      # one collection / object / list
    NR.report_normals()                    # read-only: what fix_normals would change

Why it matters: Cycles draws back faces, so an inverted body can *look* fine in a quick
Workbench view, but every shader that depends on which side is "outside" breaks — Fresnel and
coat layers (glossy mask, painted parts), transmission and IOR (light pipes, glass, the
translucent mask), subsurface scattering (white plastic turns grey/black), Bevel and bump
direction, and the shading-normal smoothing at hard edges. OBJ/STL/STEP exports from EDA and
CAD tools often contain whole bodies with inward normals, mixed winding inside one body, or
mirrored parts whose winding flipped when their negative scale was applied.

Strategy, per object and per connected shell (island) of faces:
 1. Make winding consistent inside each shell (bmesh recalc_face_normals).
 2. Decide each shell's side by **ray parity** (topology-independent): from sample faces, cast
    rays along the normal and against it (5 directions in a 25° cone) through the object's own
    geometry and count the crossings. A face of a solid sees an even count looking out and an
    odd count looking in; the opposite pattern means it faces inward. Hits closer together
    than a few µm count once (coincident double walls, rays through a shared edge). Votes are
    area-weighted per shell. This works on bodies whose faces are not welded together — the
    usual Altium/STEP→OBJ case, where every face or strip is its own "open" shell and neither
    signed volume nor manifold tests can see which side is inside (the Quectel shield of the
    Florence board had 5 865 of 6 486 faces inverted that way).
 3. Shells the rays cannot decide (single-sided plates such as EDA mask/silk planes, decals:
    both directions escape) fall back to: closed shell → positive signed volume; open shell →
    context (PCB layers face away from the board by their bpr_side tag, anything else away from
    the product centre).
 4. Drop imported custom split normals (they keep pointing the old way after a flip and cause
    dark smudges) and re-derive smooth shading from a crease angle.
 5. Verify: `audit_normals()` shoots a 6-direction ray grid at the result and reports the share
    of first hits that land on a back face, per object. `fix_normals(verify=True)` re-runs the
    worst objects with denser sampling and returns the audit.

Analogy: like a differential pair whose P/N got swapped on some segments — the signal still
"arrives" (the object still renders), but everything that depends on polarity downstream
(Fresnel, SSS, transmission) is wrong until each segment is re-polarised consistently.
"""
import bpy
import bmesh
import math
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import bpr_util as U


def _islands(bm):
    seen, out = set(), []
    for f in bm.faces:
        if f.index in seen:
            continue
        stack, isl = [f], []
        seen.add(f.index)
        while stack:
            x = stack.pop()
            isl.append(x)
            for e in x.edges:
                for g in e.link_faces:
                    if g.index not in seen:
                        seen.add(g.index)
                        stack.append(g)
        out.append(isl)
    return out


def _signed_volume(faces):
    v = 0.0
    for f in faces:
        vs = [l.vert.co for l in f.loops]
        a = vs[0]
        for i in range(1, len(vs) - 1):
            v += a.dot(vs[i].cross(vs[i + 1]))
    return v / 6.0


def _is_closed(faces):
    for f in faces:
        for e in f.edges:
            if len(e.link_faces) != 2:
                return False
    return True


def _clear_custom_normals(me):
    try:
        if "custom_normal" in me.attributes:          # 4.4+ attribute storage
            me.attributes.remove(me.attributes["custom_normal"])
    except Exception:
        pass
    if getattr(me, "has_custom_normals", False):      # legacy storage
        try:
            me.free_normals_if_needed()
        except Exception:
            pass
        try:
            ob = next(o for o in bpy.data.objects if o.data == me)
            with bpy.context.temp_override(active_object=ob, object=ob, selected_objects=[ob],
                                           selected_editable_objects=[ob]):
                bpy.ops.mesh.customdata_custom_splitnormals_clear()
        except Exception:
            pass


def _smooth_by_angle(me, angle_deg):
    if angle_deg is None:
        return
    try:
        me.shade_smooth()                              # 4.1+
        me.set_sharp_from_angle(angle=math.radians(angle_deg))
    except AttributeError:
        for p in me.polygons:
            p.use_smooth = True


def _crossings(bvh, origin, d, dedup, limit=64):
    """Number of surface crossings along a ray; hits within `dedup` of the previous one count once."""
    n, o, last = 0, origin, None
    for _ in range(limit):
        loc, _nor, _i, dist = bvh.ray_cast(o, d)
        if loc is None:
            break
        if last is None or (loc - last).length > dedup:
            n += 1
        last = loc
        o = loc + d * (dedup * 0.5)
    return n


def _cone(nrm, angle_deg=25.0):
    t = nrm.orthogonal().normalized()
    b = nrm.cross(t)
    s = math.sin(math.radians(angle_deg))
    c = math.cos(math.radians(angle_deg))
    return [nrm] + [(nrm * c + v * s).normalized() for v in (t, -t, b, -b)]


def _parity_vote(bvh, faces, eps, dedup, max_samples, cone=True):
    """Area-weighted vote over sample faces → (vote, weight): vote > 0 outward, < 0 inward."""
    smp = sorted(faces, key=lambda f: -f.calc_area())[:max_samples] if max_samples else faces
    vote = weight = 0.0
    for f in smp:
        n = f.normal
        if n.length < 0.5:
            continue
        c = f.calc_center_median()
        a = f.calc_area()
        for d in (_cone(n) if cone else (n,)):
            out_odd = _crossings(bvh, c + n * eps, d, dedup) % 2
            in_odd = _crossings(bvh, c - n * eps, -d, dedup) % 2
            if not out_odd and in_odd:
                vote += a
            elif out_odd and not in_odd:
                vote -= a
            weight += a
    return vote, weight


def _face_parity(bvh, f, eps, dedup):
    """Per-face decision: +1 outward, -1 inward, 0 undecided (normal and two cone rays)."""
    n = f.normal
    if n.length < 0.5:
        return 0
    c = f.calc_center_median()
    s = 0
    for d in _cone(n)[:3]:
        out_odd = _crossings(bvh, c + n * eps, d, dedup) % 2
        in_odd = _crossings(bvh, c - n * eps, -d, dedup) % 2
        s += (1 if (not out_odd and in_odd) else -1 if (out_odd and not in_odd) else 0)
    return (s > 0) - (s < 0)


def _analyse_object(o, product_center, apply, samples=12, agree=0.8, weld=None):
    """Orient one object. Works on a *welded copy* so faces that only touch by position (the
    unwelded Altium/STEP case) are oriented as one body; results are mapped back face by face,
    so the object's own topology is never changed."""
    me = o.data
    mw = o.matrix_world
    src = bmesh.new()
    src.from_mesh(me)
    src.faces.ensure_lookup_table()
    before = [f.normal.copy() for f in src.faces]
    stats = {"shells": 0, "closed": 0, "open": 0, "reversed_shells": 0, "by_parity": 0,
             "per_face_shells": 0}
    cls, side = o.get("bpr_class"), o.get("bpr_side")
    bm = src.copy()
    bm.faces.ensure_lookup_table()
    lay = bm.faces.layers.int.new("bpr_src")
    for f in bm.faces:
        f[lay] = f.index
    diag = max((Vector(o.dimensions) / max(max(o.scale), 1e-12)).length, 1e-6)
    eps = max(diag * 1e-6, 1e-9)        # ≈0.05 µm on a 50 mm part
    dedup = max(diag * 2e-5, 2e-8)      # ≈1 µm: coincident walls / shared edges count once
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld if weld is not None else max(diag * 1e-6, 1e-9))
    bm.faces.ensure_lookup_table()
    islands = _islands(bm)
    for isl in islands:
        bmesh.ops.recalc_face_normals(bm, faces=isl)          # consistent winding per body
    bm.normal_update()
    bvh = BVHTree.FromBMesh(bm)
    for isl in islands:
        stats["shells"] += 1
        closed = _is_closed(isl)
        stats["closed" if closed else "open"] += 1
        v, w = _parity_vote(bvh, isl, eps, dedup, samples)
        if w > 0 and abs(v) >= agree * w:            # samples agree: one decision for the shell
            stats["by_parity"] += 1
            if v < 0:
                bmesh.ops.reverse_faces(bm, faces=isl)
                stats["reversed_shells"] += 1
            continue
        if w > 0 and abs(v) > 0:                     # samples disagree: winding is inconsistent
            stats["per_face_shells"] += 1            # (non-manifold body) → decide face by face
            flip = []
            undecided = []
            for f in isl:
                p = _face_parity(bvh, f, eps, dedup)
                if p < 0:
                    flip.append(f)
                elif p == 0:
                    undecided.append(f)
            if undecided and v < 0:
                flip += undecided
            if flip:
                bmesh.ops.reverse_faces(bm, faces=flip)
            continue
        # rays undecided (single-sided plate, decal): signed volume or context
        if closed:
            outward = _signed_volume(isl) * (1 if mw.determinant() >= 0 else -1) > 0
        else:
            nsum = Vector()
            csum = Vector()
            for f in isl:
                nsum += (mw.to_3x3() @ f.normal) * f.calc_area()
                csum += mw @ f.calc_center_median()
            c = csum / len(isl)
            if cls and side in ("T", "B"):
                want = Vector((0, 0, 1 if side == "T" else -1))
            else:
                want = (c - product_center)
                if want.length < 1e-9:
                    want = Vector((0, 0, 1))
            outward = nsum.dot(want) >= 0
        if not outward:
            bmesh.ops.reverse_faces(bm, faces=isl)
            stats["reversed_shells"] += 1
    bm.normal_update()
    # map the decisions back onto the original faces
    want_flip = set()
    for f in bm.faces:
        i = f[lay]
        if i < len(before) and f.normal.dot(before[i]) < 0:
            want_flip.add(i)
    bm.free()
    if want_flip:
        bmesh.ops.reverse_faces(src, faces=[src.faces[i] for i in want_flip])
    stats["faces"] = len(before)
    stats["flipped_faces"] = len(want_flip)
    if apply and want_flip:
        src.to_mesh(me)
        me.update()
    src.free()
    return stats


def fix_normals(target=None, apply=True, smooth_angle=30.0, clear_custom=True, only_changed_smoothing=True,
                samples=12, verify=True, verify_threshold=0.02, center=None):
    """Orient every shell outward (see module doc). Returns per-object stats for flipped objects.

    smooth_angle: crease angle for re-derived smooth shading (None keeps current shading).
    only_changed_smoothing: re-smooth only objects whose normals changed (keeps CAD-authored
    shading elsewhere).
    samples: faces per shell used for the ray-parity vote (largest first).
    verify: after fixing, audit with a 6-direction ray grid; objects whose visible back-face
    share exceeds `verify_threshold` are re-run with 4× the samples, then audited again
    (`verify_normals`).
    center: product centre used by the open-shell fallback (shells face away from it). Default:
    the centre of the target objects. Pass the whole product's centre when fixing it in
    batches (bpr_phases does), otherwise each batch would point its plates away from its own
    centre instead of the product's.
    """
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and not o.name.startswith("STUDIO_")]
    U.refresh()
    pc = Vector(center) if center is not None else U.bbox_info(objs)["center"]
    changed, totals = [], {"objects": len(objs), "objects_changed": 0, "faces_flipped": 0, "open_shells": 0}
    for o in objs:
        if o.data.users > 1 and apply:
            o.data = o.data.copy()       # never flip a mesh shared with an unrelated object
        st = _analyse_object(o, pc, apply, samples=samples)
        totals["open_shells"] += st["open"]
        if st["flipped_faces"]:
            totals["objects_changed"] += 1
            totals["faces_flipped"] += st["flipped_faces"]
            changed.append((o.name, st["flipped_faces"], st["faces"], st["reversed_shells"], st["shells"]))
            if apply:
                if clear_custom:
                    _clear_custom_normals(o.data)
                if smooth_angle is not None:
                    _smooth_by_angle(o.data, smooth_angle)
        elif apply and not only_changed_smoothing and smooth_angle is not None:
            _smooth_by_angle(o.data, smooth_angle)
    changed.sort(key=lambda r: -r[1])
    audit = verify_normals(objs, center=pc, samples=samples, threshold=verify_threshold) \
        if apply and verify else None
    return U.report(applied=apply, totals=totals, audit=audit,
                    changed_top=[{"object": n, "flipped": f, "faces": t, "shells_reversed": r, "shells": s}
                                 for n, f, t, r, s in changed[:25]])


def verify_normals(target=None, center=None, samples=12, threshold=0.02):
    """Audit (audit_normals) and re-run the objects whose visible back-face share exceeds
    `threshold` with 4x the samples, then audit again. fix_normals(verify=True) calls it on its
    own targets; a batched run calls fix_normals(verify=False) per batch and this once on the
    whole product, because the audit's ray grid covers the product as a whole (an object hidden
    behind another batch's object is only judged correctly when both are in the BVH)."""
    objs = target if isinstance(target, list) and target and not isinstance(target[0], str) \
        else [o for o in U.resolve_objects(target) if o.type == "MESH" and not o.name.startswith("STUDIO_")]
    U.refresh()
    pc = Vector(center) if center is not None else U.bbox_info(objs)["center"]
    audit = audit_normals(objs)
    redo = [bpy.data.objects[n] for n, bad, hits in audit["worst"]
            if hits >= 10 and bad / hits > threshold and n in bpy.data.objects]
    if redo:
        for o in redo:
            _analyse_object(o, pc, True, samples=samples * 4)
        audit = audit_normals(objs)
        audit["re_run"] = [o.name for o in redo]
    return audit


def audit_normals(target=None, grid=120, ignore_classes=("MASK", "SILK")):
    """Read-only check: shoot a grid of rays from the 6 axis directions at the objects and count
    first hits that land on a *back* face (normal pointing along the ray) — what a camera would
    see from outside. Single-sided plates (mask/silk) are listed apart, since their rim is seen
    from behind at the board edge by construction.
    Uses one BVH over all target meshes (world space), so 86 000 rays take a few seconds.
    Returns overall share, per-object worst list [(name, back, hits)] and the plate share."""
    import numpy as np
    objs = target if isinstance(target, list) and target and not isinstance(target[0], str) \
        else [o for o in U.resolve_objects(target) if o.type == "MESH" and not o.name.startswith("STUDIO_")]
    U.refresh()
    V, P, owner, base = [], [], [], 0
    for oi, o in enumerate(objs):
        me = o.data
        nv, nl = len(me.vertices), len(me.loops)
        if not len(me.polygons):
            continue
        co = np.empty(nv * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
        mw = np.array(o.matrix_world)
        V.append(co @ mw[:3, :3].T + mw[:3, 3])
        lv = np.empty(nl, np.int64); me.loops.foreach_get("vertex_index", lv)
        ls = np.empty(len(me.polygons), np.int64); me.polygons.foreach_get("loop_start", ls)
        lt = np.empty(len(me.polygons), np.int64); me.polygons.foreach_get("loop_total", lt)
        flip = np.linalg.det(mw[:3, :3]) < 0
        for s0, n in zip(ls.tolist(), lt.tolist()):
            idx = (lv[s0:s0 + n] + base).tolist()
            P.append(idx[::-1] if flip else idx)
        owner.extend([oi] * len(me.polygons))
        base += nv
    if not P:
        return {"hits": 0, "back": 0, "share": 0.0, "plates_back_share": 0.0, "worst": []}
    Vall = np.concatenate(V)
    bvh = BVHTree.FromPolygons(Vall.tolist(), P, all_triangles=False)
    lo, hi = Vall.min(0), Vall.max(0)
    pad = float((hi - lo).max()) * 0.05
    lo, hi = lo - pad, hi + pad
    per, tot, bad, plate = {}, 0, 0, [0, 0]
    for ax in range(3):
        u, v = [i for i in range(3) if i != ax]
        for sgn in (1, -1):
            d = Vector((0, 0, 0)); d[ax] = sgn
            for a in np.linspace(lo[u], hi[u], grid):
                for b in np.linspace(lo[v], hi[v], grid):
                    org = Vector((0, 0, 0)); org[u] = a; org[v] = b; org[ax] = lo[ax] if sgn > 0 else hi[ax]
                    loc, nor, idx, dist = bvh.ray_cast(org, d)
                    if loc is None:
                        continue
                    ob = objs[owner[idx]]
                    back = nor.dot(d) > 0
                    if ob.get("bpr_class") in ignore_classes:
                        plate[0] += 1; plate[1] += back
                        continue
                    tot += 1
                    r = per.setdefault(ob.name, [0, 0]); r[0] += 1
                    if back:
                        bad += 1; r[1] += 1
    worst = sorted(((k, x[1], x[0]) for k, x in per.items() if x[1]),
                   key=lambda t: -t[1] / max(t[2], 1) * min(t[2], 50))[:20]
    return {"hits": tot, "back": bad, "share": round(bad / max(tot, 1), 4),
            "plates_back_share": round(plate[1] / max(plate[0], 1), 4), "worst": worst}

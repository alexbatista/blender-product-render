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
 2. Closed (manifold) shell → orient outward: its signed volume must be positive.
 3. Open shell (single-sided plates such as EDA mask/silk planes, decals) → no inside exists, so
    orient by context: PCB layers (bpr_class/bpr_side tags) face away from the board (top side
    +Z, bottom side −Z); anything else faces away from the product centre.
 4. Drop imported custom split normals (they keep pointing the old way after a flip and cause
    dark smudges) and re-derive smooth shading from a crease angle.

Analogy: like a differential pair whose P/N got swapped on some segments — the signal still
"arrives" (the object still renders), but everything that depends on polarity downstream
(Fresnel, SSS, transmission) is wrong until each segment is re-polarised consistently.
"""
import bpy
import bmesh
import math
from mathutils import Vector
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


def _analyse_object(o, product_center, apply):
    me = o.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    mw = o.matrix_world
    before = [f.normal.copy() for f in bm.faces]
    stats = {"shells": 0, "closed": 0, "open": 0, "reversed_shells": 0}
    cls, side = o.get("bpr_class"), o.get("bpr_side")
    for isl in _islands(bm):
        stats["shells"] += 1
        bmesh.ops.recalc_face_normals(bm, faces=isl)          # consistent winding
        if _is_closed(isl):
            stats["closed"] += 1
            # signed volume in world space sign: local volume × sign(det(matrix_world))
            outward = _signed_volume(isl) * (1 if mw.determinant() >= 0 else -1) > 0
        else:
            stats["open"] += 1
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
    flipped = sum(1 for f, n in zip(bm.faces, before) if f.normal.dot(n) < 0)
    stats["faces"] = len(before)
    stats["flipped_faces"] = flipped
    if apply and flipped:
        bm.to_mesh(me)
        me.update()
    bm.free()
    return stats


def fix_normals(target=None, apply=True, smooth_angle=30.0, clear_custom=True, only_changed_smoothing=True):
    """Orient every shell outward (see module doc). Returns per-object stats for flipped objects.

    smooth_angle: crease angle for re-derived smooth shading (None keeps current shading).
    only_changed_smoothing: re-smooth only objects whose normals changed (keeps CAD-authored
    shading elsewhere).
    """
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and not o.name.startswith("STUDIO_")]
    U.refresh()
    pc = U.bbox_info(objs)["center"]
    changed, totals = [], {"objects": len(objs), "objects_changed": 0, "faces_flipped": 0, "open_shells": 0}
    for o in objs:
        if o.data.users > 1 and apply:
            o.data = o.data.copy()       # never flip a mesh shared with an unrelated object
        st = _analyse_object(o, pc, apply)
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
    return U.report(applied=apply, totals=totals,
                    changed_top=[{"object": n, "flipped": f, "faces": t, "shells_reversed": r, "shells": s}
                                 for n, f, t, r, s in changed[:25]])


def report_normals(target=None):
    """Read-only dry run of fix_normals."""
    return fix_normals(target, apply=False)

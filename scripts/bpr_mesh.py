"""Mesh quality analysis, repair and surface smoothing — the geometry side of good shading.

    import bpr_mesh as ME
    rep = ME.analyze("ENCLOSURE")                 # read-only: per-object problems + suggested plan
    ME.repair("ENCLOSURE")                        # weld split seams, drop degenerate/loose geometry
    ME.smooth("ENCLOSURE", plan=rep["plan"])      # modifiers chosen per object (or method="…")
    ME.fix_shading(ME.shading_audit("ENCLOSURE")["failing"])   # measure, repair only what fails
    ME.ensure_smooth()                            # final pass after split/solder (includes the audit)
    ME.shading_diagnostic(r"C:/.../diag.png")     # shiny Workbench render that exposes artefacts

Why: shading is computed from the surface normal, which comes from the mesh. CAD/EDA
tessellation produces long sliver triangles, faces split along every B-rep patch (duplicate
vertices → hard seams), zero-area faces and fan-shaped caps. With smooth shading those turn
into streaks, pinched highlights and dark blotches that no material can hide.

Analogy: the mesh is the sampling of a continuous surface. Normals interpolated across a badly
sampled mesh alias like an undersampled signal; repair = fixing the sample grid, Weighted
Normal = a better reconstruction filter, Subdivision/Remesh = resampling at a higher rate.

Modifier toolbox (what `smooth()` can stack, in this order):
 - Smooth by angle (data level): smooth shading with hard edges above a crease angle. Always.
 - Bevel (modifier): real rounded edges, angle-limited, harden normals. Needs a welded,
   (mostly) manifold mesh. Works in EEVEE too, unlike the shader Bevel node.
 - Weighted Normal (modifier, face-area mode, keep sharp): makes big flat faces stay flat
   instead of being bent by thin neighbouring triangles. The single best fix for CAD meshes.
 - Remesh (voxel) + Subdivision Surface: rebuilds a uniform quad-ish surface and smooths it.
 - Clean-quad remesh (remesh_quad): voxel remesh for a watertight shell, then QuadriFlow for
   all-quad topology whose edge loops follow the curvature, Smart UV unwrap, Subdivision.
   Changes the shape slightly and erases details smaller than ~2 voxels (logos, ribs, holes):
   only for soft/organic parts (silicone keypads, pebble shells) — never on parts with text.
 - Subdivision Surface alone: only for quad-dominant meshes (sub-d models, not CAD triangles);
   on triangulated CAD it creates lumps.
 - Corrective Smooth: relaxes lumpy remesh/subdivision results while keeping volume.
"""
import bpy
import bmesh
import math
import numpy as np
import bpr_util as U


# ------------------------------------------------------------------ analysis

def _tri_quality(me):
    """Fraction of sliver triangles (aspect > 20) using loop triangles."""
    me.calc_loop_triangles()
    n = len(me.loop_triangles)
    if n == 0:
        return 0.0, 0
    co = U.mesh_coords(me)
    tri = np.empty(n * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tri)
    t = co[tri.reshape(-1, 3)]
    e = np.stack([np.linalg.norm(t[:, 1] - t[:, 0], axis=1), np.linalg.norm(t[:, 2] - t[:, 1], axis=1),
                  np.linalg.norm(t[:, 0] - t[:, 2], axis=1)], axis=1)
    area = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    longest = e.max(axis=1)
    height = np.where(longest > 0, 2 * area / np.maximum(longest, 1e-30), 0)
    aspect = np.where(height > 0, longest / np.maximum(height, 1e-30), 1e9)
    return float((aspect > 20).mean()), int((area < 1e-14).sum())


def _object_report(o, weld_dist):
    me = o.data
    nv, nf = len(me.vertices), len(me.polygons)
    if nf == 0:
        return {"object": o.name, "faces": 0}
    sizes = np.empty(nf, dtype=np.int64)
    me.polygons.foreach_get("loop_total", sizes)
    tris, quads, ngons = int((sizes == 3).sum()), int((sizes == 4).sum()), int((sizes > 4).sum())
    sliver, zero_area = _tri_quality(me)
    bm = bmesh.new()
    bm.from_mesh(me)
    nonman = sum(1 for e in bm.edges if not e.is_manifold and len(e.link_faces) > 0)
    boundary = sum(1 for e in bm.edges if e.is_boundary)
    loose_v = sum(1 for v in bm.verts if not v.link_edges)
    loose_e = sum(1 for e in bm.edges if not e.link_faces)
    # duplicate (unwelded) vertices: how many would merge at weld_dist
    dup = 0
    if nv < 400000:
        co = U.mesh_coords(me)
        q = np.round(co / max(weld_dist, 1e-12)).astype(np.int64)
        dup = int(nv - len(np.unique(q, axis=0)))
    smooth = np.empty(nf, dtype=bool)
    me.polygons.foreach_get("use_smooth", smooth)
    bm.free()
    issues = []
    if dup > 0.02 * nv:
        issues.append("unwelded_seams")
    if sliver > 0.15:
        issues.append("sliver_triangles")
    if zero_area:
        issues.append("degenerate_faces")
    if loose_v or loose_e:
        issues.append("loose_geometry")
    if nonman > 0:
        issues.append("non_manifold")
    if ngons > 0.05 * nf:
        issues.append("ngons")
    kind = "quad_subd" if quads > 0.8 * nf else ("cad_triangulated" if tris > 0.6 * nf else "mixed")
    return {"object": o.name, "faces": nf, "tris": tris, "quads": quads, "ngons": ngons,
            "sliver_frac": round(sliver, 3), "zero_area": zero_area, "duplicate_verts": dup,
            "non_manifold_edges": nonman, "boundary_edges": boundary, "loose": loose_v + loose_e,
            "smooth_frac": round(float(smooth.mean()), 2), "kind": kind, "issues": issues}


def _suggest(r, o):
    """Per-object smoothing method from the report (and PCB tags)."""
    if r.get("faces", 0) == 0:
        return "skip"
    cls = o.get("bpr_class")
    if cls in ("MASK", "SILK", "COPPER", "PAD", "VIA", "TESTPOINT", "FIDUCIAL", "CORE", "SOLDER"):
        # PCB layers: no bevel/subd, but shade smooth by angle — the planes stay flat (their
        # edges are sharp) while via barrels, round pads, plated/mounting holes and the board's
        # rounded corners stop showing facets
        return "smooth_angle"
    if cls == "COMPONENT":
        return "weighted"            # tiny parts: weighted normals, shader bevel does the edges
    if r["kind"] == "quad_subd":
        return "subsurf"
    if r["non_manifold_edges"] > 0.01 * r["faces"]:
        return "weighted"            # bevel modifier would tear on open/non-manifold CAD shells
    return "bevel_weighted"


def analyze(target=None, weld_um=1.0):
    """Read-only quality report + a suggested smoothing plan {object: method}."""
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and not o.name.startswith("STUDIO_")]
    rows, plan, counts = [], {}, {}
    for o in objs:
        r = _object_report(o, weld_um * 1e-6)
        rows.append(r)
        plan[o.name] = _suggest(r, o)
        for i in r.get("issues", []):
            counts[i] = counts.get(i, 0) + 1
    worst = sorted([r for r in rows if r.get("issues")], key=lambda r: -len(r["issues"]) * r["faces"])[:20]
    methods = {}
    for m in plan.values():
        methods[m] = methods.get(m, 0) + 1
    return U.report(objects=len(objs), issue_counts=counts, worst=worst, plan_summary=methods, plan=plan)


# ------------------------------------------------------------------ repair

def repair(target=None, weld_um=1.0, dissolve_degenerate=True, delete_loose=True, limited_dissolve=False,
           dissolve_angle_deg=0.5):
    """Weld split CAD seams, remove degenerate faces and loose bits; optional limited dissolve
    of coplanar triangles (turns fan-triangulated flat caps into clean n-gons).

    Weld distance is tiny (1 µm) on purpose: real geometry is never that close, but B-rep patch
    borders exported separately are. Run bpr_normals.fix_normals() afterwards (welding joins
    shells and can change which faces belong to a closed body)."""
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and not o.name.startswith("STUDIO_")]
    tot = {"objects": len(objs), "verts_merged": 0, "faces_removed": 0, "loose_removed": 0}
    for o in objs:
        me = o.data
        if me.users > 1:
            o.data = me = me.copy()
        bm = bmesh.new()
        bm.from_mesh(me)
        v0, f0 = len(bm.verts), len(bm.faces)
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=weld_um * 1e-6)
        if dissolve_degenerate:
            bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=weld_um * 1e-6)
        if delete_loose:
            loose_v = [v for v in bm.verts if not v.link_edges]
            loose_e = [e for e in bm.edges if not e.link_faces]
            if loose_e:
                bmesh.ops.delete(bm, geom=loose_e, context="EDGES")
            loose_v = [v for v in bm.verts if v.is_valid and not v.link_edges]
            if loose_v:
                bmesh.ops.delete(bm, geom=loose_v, context="VERTS")
            tot["loose_removed"] += len(loose_e) + len(loose_v)
        if limited_dissolve:
            bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(dissolve_angle_deg),
                                     verts=bm.verts[:], edges=bm.edges[:], delimit={"NORMAL"})
        tot["verts_merged"] += max(0, v0 - len(bm.verts))
        tot["faces_removed"] += max(0, f0 - len(bm.faces))
        bm.to_mesh(me)
        bm.free()
        me.update()
    return U.report(**tot)


# ------------------------------------------------------------------ smoothing

def _clear_bpr_mods(o):
    for m in list(o.modifiers):
        if m.name.startswith("BPR_"):
            o.modifiers.remove(m)


def _smooth_data(me, angle_deg):
    try:
        me.shade_smooth()
        me.set_sharp_from_angle(angle=math.radians(angle_deg))
    except AttributeError:
        for p in me.polygons:
            p.use_smooth = True


def _flat(me):
    try:
        me.shade_flat()
    except AttributeError:
        for p in me.polygons:
            p.use_smooth = False


def _kind(me):
    nf = len(me.polygons)
    if nf == 0:
        return "empty"
    sizes = np.empty(nf, dtype=np.int64)
    me.polygons.foreach_get("loop_total", sizes)
    if (sizes == 4).mean() > 0.8:
        return "quad_subd"
    return "cad_triangulated" if (sizes == 3).mean() > 0.6 else "mixed"


def _dissolve(me, angle_deg=0.5):
    """Limited dissolve on the mesh data (coplanar triangles -> n-gons; shape unchanged)."""
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(angle_deg), verts=bm.verts[:],
                             edges=bm.edges[:], delimit={"NORMAL"})
    bm.to_mesh(me)
    bm.free()
    me.update()


def _add_bevel(o, bevel_mm, segments, angle_deg, miter):
    bv = o.modifiers.new("BPR_Bevel", "BEVEL")
    bv.width = bevel_mm / 1000.0
    bv.segments = segments
    bv.limit_method = "ANGLE"
    bv.angle_limit = math.radians(angle_deg)
    bv.harden_normals = True
    bv.use_clamp_overlap = True
    bv.miter_outer = miter
    # keep the Bevel ahead of Weighted Normal (WN must see the final faces)
    while o.modifiers.find("BPR_Bevel") > 0 and o.modifiers[o.modifiers.find("BPR_Bevel") - 1].type == "WEIGHTED_NORMAL":
        o.modifiers.move(o.modifiers.find("BPR_Bevel"), o.modifiers.find("BPR_Bevel") - 1)
    return bv


def _add_weighted(o, weight=50):
    wn = next((m for m in o.modifiers if m.type == "WEIGHTED_NORMAL"), None)
    if wn is None:
        wn = o.modifiers.new("BPR_WeightedNormal", "WEIGHTED_NORMAL")
    wn.mode, wn.keep_sharp, wn.weight = "FACE_AREA", True, weight
    return wn



BEVEL_THICKNESS_FRACTION = 0.25


def min_thickness(o, samples=400):
    """Thinnest wall of an object (m): the smaller of its smallest bbox side and the 10th
    percentile of inward ray lengths from face centres (ray along -normal to the opposite
    side). A 0.2 mm logo glyph returns 0.2 mm; a 118 mm case with 1.6 mm walls returns ~1.6 mm."""
    from mathutils.bvhtree import BVHTree
    from mathutils import Vector
    me = o.data
    dims = [d for d in o.dimensions if d > 0]
    bb = min(dims) if dims else 0.0
    nf = len(me.polygons)
    if nf == 0:
        return bb
    scale = max(o.matrix_world.to_scale())
    bvh = BVHTree.FromPolygons([v.co for v in me.vertices], [p.vertices for p in me.polygons], epsilon=0.0)
    area = np.empty(nf); me.polygons.foreach_get("area", area)
    rng = np.random.default_rng(0)
    pick = rng.choice(nf, min(samples, nf), replace=False, p=area / area.sum()) if area.sum() > 0 else range(nf)
    ds = []
    for i in pick:
        poly = me.polygons[int(i)]
        n = poly.normal
        loc, _n, _i, d = bvh.ray_cast(poly.center - n * 1e-7, -n)
        if loc is not None and d > 1e-9:
            ds.append(d * scale)
    ray = float(np.percentile(ds, 10)) if len(ds) >= 5 else bb
    return min(bb, ray) if bb else ray


def _is_planar_extrusion(me, tol=0.99):
    """True when every face is parallel or perpendicular to one axis (a flat plate, a logo
    glyph, a label): such parts need flat shading with sharp edges, never a bevel."""
    nf = len(me.polygons)
    if nf == 0:
        return False
    n = np.empty(nf * 3); me.polygons.foreach_get("normal", n); n = n.reshape(-1, 3)
    area = np.empty(nf); me.polygons.foreach_get("area", area)
    ax = n[np.argmax(area)]
    d = np.abs(n @ ax)
    return bool(((d > tol) | (d < 1 - tol)).all())


def evaluated_extent_ratio(o, scene=None):
    """Largest evaluated dimension / largest base-mesh dimension (1.0 = modifiers keep the
    size; inf = non-finite vertices). Evaluated in a scene that contains the object."""
    sc = scene or U.scene_of(o)
    base = U.mesh_coords(o.data)
    if sc is None or len(base) == 0:
        return 1.0
    dg = U.depsgraph_for(sc)
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        co = U.mesh_coords(me)
    finally:
        ev.to_mesh_clear()
    if len(co) == 0:
        return 1.0
    if not np.isfinite(co).all():
        return float("inf")
    b = float(np.ptp(base, 0).max()) or 1e-9
    return float(np.ptp(co, 0).max()) / b


def _guard_extent(o, limit=1.5):
    """Bevel sanity check: a bevel never makes a part larger than a fraction of its width.
    Returns a dict when it had to intervene, else None."""
    r = evaluated_extent_ratio(o)
    if r <= limit:
        return None
    bv = o.modifiers.get("BPR_Bevel")
    if bv is None:
        return {"object": o.name, "ratio": r, "action": "no BPR_Bevel to remove: check other modifiers"}
    if getattr(bv, "miter_outer", "MITER_SHARP") != "MITER_SHARP":
        bv.miter_outer = "MITER_SHARP"
        if evaluated_extent_ratio(o) <= limit:
            return {"object": o.name, "ratio": r, "action": "bevel arc miter -> sharp miter"}
    o.modifiers.remove(bv)
    _add_weighted(o)
    return {"object": o.name, "ratio": r, "action": "bevel removed, weighted normals only"}


# ------------------------------------------------------------------ clean-quad remesh
#
# The voxel Remesh modifier gives quads on a grid that ignores the shape: on a curved glossy
# part the loops cut across the curvature, and after subdivision the highlight wobbles along
# that grid (a zebra test shows wavy stripes). QuadriFlow solves an orientation field aligned
# with the principal curvature and sharp edges, so the loops run around the form, poles are
# few, and Catmull-Clark subdivision of it is smooth with ~3x fewer faces for the same look.
# It needs a closed manifold input (CAD shells rarely are), hence the voxel pass first. The
# result has no UVs; the skill's materials use Object coordinates and do not need them, but
# decals, image labels, baking and glTF/EEVEE export do, so the mesh is unwrapped (Smart UV
# Project) right away while its islands are clean.
# The steps are destructive (operators, not modifiers): the original mesh is kept as
# BPR_ORIG_<object> (fake user) and restore_mesh() puts it back.
QUAD_EDGE_MM = 0.6           # target quad edge length
QUAD_FACES = (1500, 80000)   # clamp of the QuadriFlow target face count


def _area(me):
    a = np.empty(len(me.polygons))
    me.polygons.foreach_get("area", a)
    return float(a.sum())


def _quad_share(me):
    n = np.empty(len(me.polygons), dtype=np.int64)
    me.polygons.foreach_get("loop_total", n)
    return float((n == 4).mean()) if len(n) else 0.0


def _poles(me):
    """Vertices whose valence is not 4 (interior), i.e. where loops end or meet."""
    bm = bmesh.new(); bm.from_mesh(me)
    n = sum(1 for v in bm.verts if not v.is_boundary and len(v.link_edges) != 4)
    bm.free()
    return n


def remesh_quad(target=None, edge_mm=QUAD_EDGE_MM, voxel_mm=None, preserve_sharp=True,
                uv=True, uv_angle_deg=66.0, subd_levels=1, render_levels=2, keep_original=True):
    """Clean-quad remesh of soft/organic parts (see the block comment above): voxel remesh
    (watertight), QuadriFlow (all quads, loops along the curvature, sharp edges kept), Smart UV
    Project, shade smooth, Subdivision. Destructive; the original mesh stays as BPR_ORIG_<name>
    (restore_mesh). Like remesh_subd it erases detail smaller than ~2 edge lengths (text, ribs,
    small holes): never use it on logos, PCB parts or hard-surface CAD."""
    if isinstance(target, bpy.types.Object):
        target = [target]
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and not o.name.startswith("STUDIO_")]
    out = []
    for o in objs:
        me = o.data
        if me.users > 1:
            o.data = me = me.copy()
        rec = {"object": o.name, "faces_before": len(me.polygons)}
        if keep_original:
            name = "BPR_ORIG_" + o.name
            old = bpy.data.meshes.get(name)
            if old is None:
                orig = me.copy(); orig.name = name; orig.use_fake_user = True
            o["bpr_orig_mesh"] = name
        _clear_bpr_mods(o)
        area = _area(me)
        vox = (voxel_mm or edge_mm * 0.5) / 1000.0
        me.remesh_voxel_size = vox
        me.remesh_voxel_adaptivity = 0.0
        with bpy.context.temp_override(object=o, active_object=o, selected_objects=[o],
                                       selected_editable_objects=[o]):
            bpy.ops.object.voxel_remesh()
            faces = int(min(max(area / (edge_mm / 1000.0) ** 2, QUAD_FACES[0]), QUAD_FACES[1]))
            try:
                r = bpy.ops.object.quadriflow_remesh(
                    target_faces=faces, mode="FACES", use_preserve_sharp=preserve_sharp,
                    use_preserve_boundary=True, use_mesh_symmetry=False, smooth_normals=False, seed=0)
                rec["quadriflow"] = "ok" if "FINISHED" in r else str(r)
            except RuntimeError as e:
                rec["quadriflow"] = f"failed, voxel result kept: {str(e)[:120]}"
        me = o.data
        if uv:
            with bpy.context.temp_override(object=o, active_object=o, selected_objects=[o],
                                           selected_editable_objects=[o]):
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.uv.smart_project(angle_limit=math.radians(uv_angle_deg), island_margin=0.003,
                                         area_weight=0.0, correct_aspect=True, scale_to_bounds=False)
                bpy.ops.object.mode_set(mode="OBJECT")
            me = o.data
            rec["uv"] = me.uv_layers.active.name if me.uv_layers.active else None
        _smooth_data(me, 180.0)
        sd = o.modifiers.new("BPR_Subsurf", "SUBSURF")
        sd.levels, sd.render_levels = subd_levels, render_levels
        o["bpr_remeshed"] = "quad"
        rec.update(faces_after=len(me.polygons), quad_share=round(_quad_share(me), 3),
                   poles=_poles(me), target_faces=faces)
        out.append(rec)
    U.refresh()
    return U.report(objects=out, note="destructive: restore_mesh(target) brings back the original; "
                                      "expect a geometry drift warning in bpr_phases.status()")


def restore_mesh(target=None):
    """Put back the mesh saved by remesh_quad (BPR_ORIG_<name>) and drop the BPR_* modifiers."""
    if isinstance(target, bpy.types.Object):
        target = [target]
    done = []
    for o in U.resolve_objects(target):
        name = o.get("bpr_orig_mesh")
        orig = bpy.data.meshes.get(name) if name else None
        if orig is None:
            continue
        cur = o.data
        new = orig.copy()
        new.use_fake_user = False
        o.data = new
        if cur.users == 0:
            bpy.data.meshes.remove(cur)
        new.name = o.name
        _clear_bpr_mods(o)
        for k in ("bpr_remeshed", "bpr_orig_mesh"):
            if k in o:
                del o[k]
        done.append(o.name)
    U.refresh()
    return {"restored": done}


def smooth(target=None, method="auto", plan=None, angle_deg=40.0, bevel_mm=0.4, bevel_segments=3,
           voxel_mm=0.4, subd_levels=1, render_levels=2, dissolve_triangulated=True, audit=True):
    """Apply a smoothing stack per object. Non-destructive: everything is a modifier named BPR_*
    (re-running replaces them; delete them to undo). method: 'auto' (use plan or analyze()),
    'smooth_angle', 'weighted', 'bevel_weighted', 'subsurf', 'remesh_subd', 'remesh_quad'
    (destructive clean-quad remesh + UV, see remesh_quad), 'flat_layer' (faceted on purpose),
    'none'. Every method except 'flat_layer'/'none' shades smooth with
    sharp edges above `angle_deg`, so curved CAD surfaces lose their facets while real edges
    stay crisp.

    A bevel is never wider than 25 % of the object's thinnest wall (min_thickness); below
    0.02 mm a planar extrusion (plate, glyph, label) gets flat shading with sharp edges and
    anything else Weighted Normal without a bevel (`thin_parts` reports them). Objects tagged
    bpr_keep_flat / bpr_inlay are left alone, and hosts of seated inlays keep their bevel off
    the pocket rims (bpr_inlay.unbevel_pockets).
    bevel_weighted on a CAD-triangulated mesh first dissolves coplanar triangles (0.5°,
    `dissolve_triangulated`), then every object with a Bevel is checked: if the evaluated
    extent exceeds 1.5x the base mesh, the arc miter is swapped for a sharp miter, and if that
    still explodes the Bevel is removed (Weighted Normal only); `guarded` reports it.
    With `audit`, shading_audit() runs on the result and the report carries its verdict;
    run fix_shading() on the objects it lists."""
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and not o.name.startswith("STUDIO_")]
    if method == "auto" and plan is None:
        plan = analyze(objs)["plan"]
    applied, dissolved, guarded, thin = {}, [], [], []
    objs = [o for o in objs if not o.get("bpr_keep_flat") and not o.get("bpr_inlay")]
    for o in objs:
        m = plan.get(o.name, "weighted") if method == "auto" else method
        _clear_bpr_mods(o)
        me = o.data
        if m in ("skip", "none"):
            pass
        elif m == "flat_layer":
            _flat(me)
        elif m == "smooth_angle":
            _smooth_data(me, angle_deg)
        elif m == "weighted":
            _smooth_data(me, angle_deg)
            _add_weighted(o)
        elif m == "bevel_weighted":
            _smooth_data(me, angle_deg)
            if dissolve_triangulated and _kind(me) == "cad_triangulated":
                # Fan/sliver triangulation makes the bevel's arc miters solve near-parallel
                # edge pairs; on Blender 5.2 for Windows that sends ~15 % of the evaluated
                # vertices to ~1e15 m (8,020-face case, 99 % tris). Dissolving coplanar
                # triangles first (0.5°) leaves clean n-gons and the same shape.
                if me.users > 1:
                    o.data = me = me.copy()
                _dissolve(me, 0.5)
                dissolved.append(o.name)
            # never wider than a quarter of the part's thinnest wall: a 0.4 mm bevel on a 0.2 mm
            # glyph folds its faces over at sharp corners (black wedges, no vertex explosion)
            t_mm = min_thickness(o) * 1000.0
            width = min(bevel_mm, BEVEL_THICKNESS_FRACTION * t_mm)
            if width < 0.02:
                if _is_planar_extrusion(me):
                    _smooth_data(me, 30.0)          # flat faces, every extrusion edge sharp
                    thin.append({"object": o.name, "thickness_mm": round(t_mm, 3), "method": "flat, sharp edges"})
                else:
                    _add_weighted(o)
                    thin.append({"object": o.name, "thickness_mm": round(t_mm, 3), "method": "weighted, no bevel"})
            else:
                _add_bevel(o, width, bevel_segments, angle_deg, "MITER_ARC")
                _add_weighted(o)
                if width < bevel_mm:
                    thin.append({"object": o.name, "thickness_mm": round(t_mm, 3), "bevel_mm": round(width, 3)})
                guard = _guard_extent(o)
                if guard:
                    guarded.append(guard)
        elif m == "subsurf":
            _smooth_data(me, 180.0)
            sd = o.modifiers.new("BPR_Subsurf", "SUBSURF")
            sd.levels, sd.render_levels = subd_levels, render_levels
        elif m == "remesh_quad":
            remesh_quad(o, subd_levels=subd_levels, render_levels=render_levels)
        elif m == "remesh_subd":
            rm = o.modifiers.new("BPR_Remesh", "REMESH")
            rm.mode = "VOXEL"
            rm.voxel_size = voxel_mm / 1000.0
            rm.adaptivity = 0.0
            rm.use_smooth_shade = True
            sd = o.modifiers.new("BPR_Subsurf", "SUBSURF")
            sd.levels, sd.render_levels = subd_levels, render_levels
            cs = o.modifiers.new("BPR_CorrectiveSmooth", "CORRECTIVE_SMOOTH")
            cs.iterations, cs.factor = 5, 0.5
            cs.use_only_smooth = True
        else:
            raise ValueError(f"unknown method {m}")
        applied[m] = applied.get(m, 0) + 1
    # hosts of seated inlays: a fresh ANGLE bevel would round the pocket rims again
    hosts = {}
    for g in bpy.data.objects:
        if g.get("bpr_inlay") and g["bpr_inlay"] in {o.name for o in objs}:
            hosts.setdefault(g["bpr_inlay"], []).append(g)
    if hosts:
        import bpr_inlay
        for hn, gl in hosts.items():
            bpr_inlay.unbevel_pockets(bpy.data.objects[hn], gl)
    U.refresh()
    out = dict(applied=applied, dissolved=dissolved[:20], guarded=guarded[:20], thin_parts=thin[:20],
               note="modifiers are named BPR_*; delete them to revert")
    if audit:
        a = shading_audit(objs)
        out["audit"] = {k: a[k] for k in ("objects", "failing", "worst")}
    return U.report(**out)


def _has_subd(o):
    return any(m.type == "SUBSURF" and m.show_render for m in o.modifiers)


def ensure_smooth(target=None, angle_deg=40.0, min_smooth=0.95, weighted=True, fix=True, max_level=4):
    """Final shading pass of body preparation: no product mesh may show flat facets.

    Run it after everything that creates or rebuilds geometry (split_metal, add_solder,
    organize/join, zfight) and before look-dev; separated pieces always come out flat.
    Studio/camera/diagnostic objects and objects with the custom property bpr_keep_flat are
    skipped. For every other mesh:
      - with a Subdivision modifier: every face smooth (the cage is meant to be round; edge
        creases define its rims);
      - otherwise, when fewer than `min_smooth` of its faces are smooth or it has no sharp-edge
        data: shade smooth with sharp edges above `angle_deg` (the result of Blender's
        "Shade Auto Smooth", stored on the mesh). 40 degrees because CAD/EDA exports
        tessellate holes, pins and cylinders in ~12 segments (30 degrees per facet), which a
        30-degree threshold leaves faceted, while 45-degree chamfers and 90-degree edges stay
        crisp. A mesh shared by several objects is copied first so objects outside the target
        never change. Components and enclosure parts also get a Weighted Normal modifier
        (keep sharp) so large flat faces next to small bevels do not shade dark.
    Then the result is measured, not assumed: with `fix`, fix_shading() audits every object
    (planar faces bent by interpolated normals, exploding modifiers) and escalates only the
    failing ones up to `max_level` (Weighted Normal, sharp borders, dissolve, Bevel). The report carries the
    audit; objects still failing need a MatCap look and usually a finer export.
    Returns how many objects were fixed and which still carry custom split normals (those
    override the smooth flags; bpr_normals clears them when it flips faces).
    """
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH"
            and not o.name.startswith(("STUDIO_", "CAM_", "BPR_DIAG")) and not o.get("bpr_keep_flat")]
    fixed, subd, custom = [], 0, []
    for o in objs:
        me = o.data
        nf = len(me.polygons)
        if nf == 0:
            continue
        sm = np.empty(nf, dtype=bool)
        me.polygons.foreach_get("use_smooth", sm)
        if _has_subd(o):
            if not sm.all():
                _smooth_data(me, 180.0)
                subd += 1
            continue
        has_sharp = "sharp_edge" in me.attributes
        if sm.mean() >= min_smooth and has_sharp:
            continue
        if me.users > 1:
            o.data = me = me.copy()
        _smooth_data(me, angle_deg)
        cls = o.get("bpr_class")
        if weighted and cls not in ("MASK", "SILK", "COPPER", "PAD", "VIA", "TESTPOINT", "FIDUCIAL",
                                    "CORE", "SOLDER") and not any(m.type == "WEIGHTED_NORMAL" for m in o.modifiers):
            wn = o.modifiers.new("BPR_WeightedNormal", "WEIGHTED_NORMAL")
            wn.mode, wn.keep_sharp, wn.weight = "FACE_AREA", True, 50
        fixed.append(o.name)
        if getattr(me, "has_custom_normals", False):
            custom.append(o.name)
    out = dict(objects=len(objs), smoothed=len(fixed), subd_cages=subd,
               examples=fixed[:15], custom_normals=custom[:15])
    if fix and objs:
        U.refresh()
        f = fix_shading(objs, max_level=max_level, angle_deg=angle_deg)
        out["shading"] = {k: f[k] for k in ("rounds", "failing_before", "failing_after", "worst_after")}
    return U.report(**out)


# ------------------------------------------------------------------ shading audit

def _planar_patches(me, dominance=4.0, min_area_mm2=0.5):
    """Planar patches of a mesh and which of them dominate their smooth neighbours.

    Returns a dict: per-face normal/area/patch id, the manifold face pairs (fa, fb) with their
    edge (ea), whether each pair is coplanar (0.5°), and `dom` per patch: the patch is at least
    `dominance` x larger than every patch it meets across a smooth (non-sharp) edge."""
    nf, nl = len(me.polygons), len(me.loops)
    fn = np.empty(nf * 3); me.polygons.foreach_get("normal", fn); fn = fn.reshape(-1, 3)
    area = np.empty(nf); me.polygons.foreach_get("area", area)
    lt = np.empty(nf, dtype=np.int64); me.polygons.foreach_get("loop_total", lt)
    le = np.empty(nl, dtype=np.int64); me.loops.foreach_get("edge_index", le)
    lf = np.repeat(np.arange(nf), lt)
    sharp = np.zeros(len(me.edges), dtype=bool)
    att = me.attributes.get("sharp_edge")
    if att is not None and att.domain == "EDGE":
        att.data.foreach_get("value", sharp)
    # faces adjacent through manifold edges
    order = np.argsort(le, kind="stable")
    e_sorted, f_sorted = le[order], lf[order]
    cnt = np.bincount(le, minlength=len(me.edges))
    two = cnt[e_sorted] == 2
    e2, f2 = e_sorted[two].reshape(-1, 2), f_sorted[two].reshape(-1, 2)
    ea, fa, fb = e2[:, 0], f2[:, 0], f2[:, 1]
    # planar patches: faces joined across edges whose normals agree within 0.5°
    cop = (fn[fa] * fn[fb]).sum(1) > math.cos(math.radians(0.5))
    # connected-component labels by min-label propagation with pointer jumping
    root = np.arange(nf)
    ca, cb = fa[cop], fb[cop]
    while len(ca):
        m = np.minimum(root[ca], root[cb])
        new = root.copy()
        np.minimum.at(new, ca, m)
        np.minimum.at(new, cb, m)
        new = new[new]
        while True:
            nxt = new[new]
            if (nxt == new).all():
                break
            new = nxt
        if (new == root).all():
            break
        root = new
    _, patch = np.unique(root, return_inverse=True)
    parea = np.bincount(patch, weights=area)
    # largest neighbouring patch across a SMOOTH (non-sharp) edge
    nb = (~cop) & (~sharp[ea])
    pa, pb = patch[fa[nb]], patch[fb[nb]]
    nmax = np.zeros(len(parea))
    np.maximum.at(nmax, pa, parea[pb])
    np.maximum.at(nmax, pb, parea[pa])
    dom = (parea >= dominance * nmax) & (parea >= min_area_mm2 * 1e-6) & (nmax > 0)
    return {"fn": fn, "area": area, "lt": lt, "lf": lf, "fa": fa, "fb": fb, "ea": ea, "cop": cop,
            "sharp": sharp, "patch": patch, "parea": parea, "nmax": nmax, "dom": dom}


def _audit_object(o, dg, tol_deg, dominance, min_area_mm2):
    """Normal-interpolation errors on the planar faces of one evaluated object."""
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        nf, nl = len(me.polygons), len(me.loops)
        if nf == 0:
            return None
        co = U.mesh_coords(me)
        if not np.isfinite(co).all():
            return {"object": o.name, "exploded": True, "defect_share": 1.0, "max_dev_deg": 180.0}
        cn = np.empty(nl * 3); me.corner_normals.foreach_get("vector", cn); cn = cn.reshape(-1, 3)
        P = _planar_patches(me, dominance, min_area_mm2)
        fn, area, lf, patch, dom = P["fn"], P["area"], P["lf"], P["patch"], P["dom"]
        dom_face = dom[patch]
        # deviation of each corner normal from its face normal, on dominant planar faces
        dot = np.clip((cn * fn[lf]).sum(1), -1, 1)
        dev = np.degrees(np.arccos(dot))
        fdev = np.zeros(nf)
        np.maximum.at(fdev, lf, dev)
        bad = dom_face & (fdev > tol_deg)
        tot = float(area[dom_face].sum())
        share = float(area[bad].sum() / tot) if tot > 0 else 0.0
        return {"object": o.name, "faces": nf, "planar_area_mm2": round(tot * 1e6, 1),
                "defect_share": round(share, 4), "defect_mm2": round(float(area[bad].sum()) * 1e6, 2),
                "max_dev_deg": round(float(fdev[dom_face].max()) if dom_face.any() else 0.0, 1),
                "bad_faces": int(bad.sum())}
    finally:
        ev.to_mesh_clear()


def _sharpen_dominant_borders(o, min_angle_deg=15.0, dominance=4.0, min_area_mm2=0.5):
    """Mark as sharp the edges where a dominant planar patch meets a neighbour at more than
    `min_angle_deg`, so the big face keeps its own normal; tangent transitions (fillets that
    start below that angle) stay smooth. Changes only the sharp_edge attribute."""
    me = o.data
    if len(me.polygons) == 0:
        return 0
    P = _planar_patches(me, dominance, min_area_mm2)
    fa, fb, ea, cop, patch, dom, fn = P["fa"], P["fb"], P["ea"], P["cop"], P["patch"], P["dom"], P["fn"]
    ang = np.degrees(np.arccos(np.clip((fn[fa] * fn[fb]).sum(1), -1, 1)))
    sel = (~cop) & (dom[patch[fa]] | dom[patch[fb]]) & (ang > min_angle_deg) & (~P["sharp"][ea])
    if not sel.any():
        return 0
    att = me.attributes.get("sharp_edge") or me.attributes.new("sharp_edge", "BOOLEAN", "EDGE")
    vals = np.zeros(len(me.edges), dtype=bool)
    att.data.foreach_get("value", vals)
    vals[ea[sel]] = True
    att.data.foreach_set("value", vals)
    me.update()
    return int(sel.sum())


def shading_audit(target=None, tol_deg=8.0, max_share=0.02, min_defect_mm2=0.5, dominance=4.0,
                  min_area_mm2=0.5, extent_limit=1.5):
    """Measure light/shadow errors caused by normal interpolation, per object, on the
    evaluated mesh (modifiers included) — no render needed.

    Smooth shading takes each corner normal from the faces around the vertex. On a large flat
    face that meets small facets (a fillet strip, a sliver fan) the corner normals of the big
    face tilt toward the small ones, so the face darkens/brightens toward that edge: the dark
    gradients and streaks seen on CAD bodies after Shade Smooth. The test: find the dominant
    planar patches (coplanar within 0.5°, at least `dominance` x larger than every patch they
    meet across a smooth edge), and measure how far their corner normals deviate from the true
    face normal. A face whose corners deviate more than `tol_deg` is a defect (8°: a flat face meeting
    a tangent fillet legitimately tilts its corner normals by up to half a facet, ~4-7° on CAD
    tessellation; the dark gradients and streaks that ruin renders are 10-100°); an object fails when defects cover more than
    `max_share` of its dominant planar area AND more than `min_defect_mm2`, when its evaluated
    extent exceeds `extent_limit` x its base mesh (an exploding modifier), or when it has
    non-finite vertices. Curved regions are not judged: there, deviation is the point.
    Returns per-object rows (worst first) and the names that fail."""
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and len(o.data.polygons)
            and not o.name.startswith(("STUDIO_", "CAM_", "BPR_DIAG"))]
    rows, failing, by_scene = [], [], {}
    for o in objs:
        sc = U.scene_of(o)
        if sc is not None:
            by_scene.setdefault(sc.name, []).append(o)
    for scn, group in by_scene.items():
        dg = U.depsgraph_for(bpy.data.scenes[scn])
        for o in group:
            r = _audit_object(o, dg, tol_deg, dominance, min_area_mm2)
            if r is None:
                continue
            ratio = evaluated_extent_ratio(o, bpy.data.scenes[scn])
            r["extent_ratio"] = round(ratio, 3) if math.isfinite(ratio) else "inf"
            r["pass"] = (not r.get("exploded")) and ratio <= extent_limit and (
                r["defect_share"] <= max_share or r.get("defect_mm2", 0) <= min_defect_mm2)
            rows.append(r)
            if not r["pass"]:
                failing.append(o.name)
    rows.sort(key=lambda r: (r["pass"], -r["defect_share"]))
    return U.report(objects=len(rows), failing=failing, worst=rows[:15],
                    criteria={"tol_deg": tol_deg, "max_share": max_share, "extent_limit": extent_limit})


def fix_shading(target=None, max_level=4, bevel_mm=0.4, angle_deg=40.0, **audit_kw):
    """Measure -> fix -> re-measure, per object, escalating only where the audit still fails.

    Levels (each keeps what the previous one added):
      0  smooth by angle (`angle_deg`) — what ensure_smooth gives;
      1  Weighted Normal, face area, keep sharp (big faces keep their own normal);
      2  sharp edges where a dominant flat patch meets a neighbour at > 15° (the big face keeps
         its own normal; tangent fillets stay continuous) — cheap, and the fix that works on
         small parts whose flat faces are ringed by many tiny rounding facets;
      3  limited dissolve 0.5° of coplanar triangles + Weighted Normal at full weight
         (removes the sliver fans that still pull the corners), borders re-sharpened;
      4  Bevel (angle-limited, harden normals, sharp miter, width <= 1/40 of the thinnest
         side) + Weighted Normal: real rounded transitions; extent-guarded.
    Remesh is never applied here: it rebuilds the surface and erases holes, text and ribs; use
    smooth(method="remesh_subd") on soft/organic parts by choice.
    PCB layer objects (bpr_class) stop at level 2. Objects tagged bpr_keep_flat are skipped.
    Returns the level each object reached and the audit before/after."""
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and not o.get("bpr_keep_flat")
            and not o.name.startswith(("STUDIO_", "CAM_", "BPR_DIAG"))]
    before = shading_audit(objs, **audit_kw)
    todo = [bpy.data.objects[n] for n in before["failing"]]
    levels, rounds = {}, []
    pcb = ("MASK", "SILK", "COPPER", "PAD", "VIA", "TESTPOINT", "FIDUCIAL", "CORE", "SOLDER")
    for lvl in range(0, max_level + 1):
        if not todo:
            break
        for o in todo:
            if o.data.users > 1:
                o.data = o.data.copy()
            if lvl == 0:
                _smooth_data(o.data, angle_deg)
            elif lvl == 1:
                _add_weighted(o, 50)
            elif lvl == 2:
                _sharpen_dominant_borders(o)
            elif lvl == 3:
                if o.get("bpr_class") in pcb:
                    continue
                _dissolve(o.data, 0.5)
                _smooth_data(o.data, angle_deg)
                _sharpen_dominant_borders(o)
                _add_weighted(o, 100)
            elif lvl == 4:
                if o.get("bpr_class") in pcb or _has_subd(o):
                    continue
                if o.modifiers.get("BPR_Bevel") is None:
                    # never more than 1/40 of the part's thinnest side (a 0.4 mm bevel would
                    # melt a 1 mm component); skip parts where that is below 20 µm
                    w = min(bevel_mm, BEVEL_THICKNESS_FRACTION * 1000.0 * min_thickness(o),
                            1000.0 * min(o.dimensions) / 40.0)
                    if w < 0.02:
                        continue
                    _add_bevel(o, w, 3, angle_deg, "MITER_SHARP")
                _add_weighted(o, 100)
                _guard_extent(o)
            levels[o.name] = lvl
        U.refresh()
        a = shading_audit(todo, **audit_kw)
        rounds.append({"level": lvl, "checked": len(todo), "still_failing": len(a["failing"])})
        todo = [bpy.data.objects[n] for n in a["failing"]]
    after = shading_audit(objs, **audit_kw)
    return U.report(fixed_levels=dict(list(levels.items())[:30]), rounds=rounds,
                    failing_before=before["failing"][:20], failing_after=after["failing"][:20],
                    worst_after=after["worst"][:8],
                    note="failing_after: look at the MatCap shading_diagnostic of these; "
                         "remaining causes are usually coarse tessellation (re-export finer) "
                         "or open/non-manifold shells")


# ------------------------------------------------------------------ diagnostic render

def shading_diagnostic(path, size=900, camera=None):
    """Workbench render with a glossy studio light, no textures: the clearest way to see
    shading artefacts (streaks, pinches, seams) before any material work. Look at it."""
    sc = bpy.context.scene
    old = (sc.render.engine, sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage,
           sc.render.filepath, sc.camera)
    sh = sc.display.shading
    oldsh = (sh.light, sh.color_type, sh.show_specular_highlight, sh.show_cavity, sh.single_color[:])
    sc.render.engine = "BLENDER_WORKBENCH"
    # A glossy MatCap mirrors a smooth environment onto the surface: any normal error shows as
    # a kink, streak or seam in the reflection (the "zebra stripes" check of car-body design).
    sh.light = "MATCAP"
    for name in ("metal_carpaint.exr", "metal_shiny.exr", "check_rim_light.exr", "basic_1.exr"):
        try:
            sh.studio_light = name
            break
        except TypeError:
            continue
    sh.color_type = "SINGLE"
    sh.single_color = (0.8, 0.8, 0.8)
    sh.show_specular_highlight = True
    sh.show_cavity = False
    old_ft = sc.render.film_transparent
    sc.render.film_transparent = False
    w = sc.world
    old_wc = tuple(w.color) if w else None
    if w:
        w.color = (0.35, 0.35, 0.35)
    if camera:
        sc.camera = bpy.data.objects[camera]
    ar = sc.render.resolution_x / max(sc.render.resolution_y, 1)
    sc.render.resolution_x, sc.render.resolution_y = (size, int(size / ar)) if ar >= 1 else (int(size * ar), size)
    sc.render.resolution_percentage = 100
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    (sc.render.engine, sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage,
     sc.render.filepath, sc.camera) = old
    sh.light, sh.color_type, sh.show_specular_highlight, sh.show_cavity, sh.single_color = oldsh
    sc.render.film_transparent = old_ft
    if w and old_wc:
        w.color = old_wc
    return {"diagnostic": path}

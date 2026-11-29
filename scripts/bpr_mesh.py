"""Mesh quality analysis, repair and surface smoothing — the geometry side of good shading.

    import bpr_mesh as ME
    rep = ME.analyze("ENCLOSURE")                 # read-only: per-object problems + suggested plan
    ME.repair("ENCLOSURE")                        # weld split seams, drop degenerate/loose geometry
    ME.smooth("ENCLOSURE", plan=rep["plan"])      # modifiers chosen per object (or method="…")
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


def smooth(target=None, method="auto", plan=None, angle_deg=40.0, bevel_mm=0.4, bevel_segments=3,
           voxel_mm=0.4, subd_levels=1, render_levels=2):
    """Apply a smoothing stack per object. Non-destructive: everything is a modifier named BPR_*
    (re-running replaces them; delete them to undo). method: 'auto' (use plan or analyze()),
    'smooth_angle', 'weighted', 'bevel_weighted', 'subsurf', 'remesh_subd', 'flat_layer'
    (faceted on purpose), 'none'. Every method except 'flat_layer'/'none' shades smooth with
    sharp edges above `angle_deg`, so curved CAD surfaces lose their facets while real edges
    stay crisp."""
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and not o.name.startswith("STUDIO_")]
    if method == "auto" and plan is None:
        plan = analyze(objs)["plan"]
    applied = {}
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
            wn = o.modifiers.new("BPR_WeightedNormal", "WEIGHTED_NORMAL")
            wn.mode, wn.keep_sharp, wn.weight = "FACE_AREA", True, 50
        elif m == "bevel_weighted":
            _smooth_data(me, angle_deg)
            bv = o.modifiers.new("BPR_Bevel", "BEVEL")
            bv.width = bevel_mm / 1000.0
            bv.segments = bevel_segments
            bv.limit_method = "ANGLE"
            bv.angle_limit = math.radians(angle_deg)
            bv.harden_normals = True
            bv.use_clamp_overlap = True
            bv.miter_outer = "MITER_ARC"
            wn = o.modifiers.new("BPR_WeightedNormal", "WEIGHTED_NORMAL")
            wn.mode, wn.keep_sharp, wn.weight = "FACE_AREA", True, 50
        elif m == "subsurf":
            _smooth_data(me, 180.0)
            sd = o.modifiers.new("BPR_Subsurf", "SUBSURF")
            sd.levels, sd.render_levels = subd_levels, render_levels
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
    U.refresh()
    return U.report(applied=applied, note="modifiers are named BPR_*; delete them to revert")


def _has_subd(o):
    return any(m.type == "SUBSURF" and m.show_render for m in o.modifiers)


def ensure_smooth(target=None, angle_deg=40.0, min_smooth=0.95, weighted=True):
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
    return U.report(objects=len(objs), smoothed=len(fixed), subd_cages=subd,
                    examples=fixed[:15], custom_normals=custom[:15])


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

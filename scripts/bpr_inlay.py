"""Inlays: a glyph body seated in a pocket of a host body (multi-colour prints, logos, text).

    import bpr_inlay as IN          # also available as bpr_parts.find_inlays / fix_inlays
    found = IN.find_inlays()        # read-only: which thin bodies are inlays, in which host
    IN.fix_inlays()                 # grow + seat every glyph 10 µm proud, flat shading
    IN.inlay_report()               # verification with rays (front plane, outline ring)

What an inlay is. Multi-colour 3D prints carry logos and text as two bodies: the host has a
shallow pocket (0.2 mm on the Florence front sleeve) in the glyph shape, and a separate glyph
body of the same thickness fills it flush with the host face. Three things break that:

1. A bevel sized for the host (0.4 mm) on a 0.2 mm glyph is wider than the part: the faces fold
   over at sharp corners — black wedges, no vertex explosion. bpr_mesh.smooth never bevels more
   than 25 % of an object's thickness; fix_inlays also strips bevels from glyphs.
2. The CAD exporter tessellates the glyph outline and the pocket outline independently. Their
   chords do not coincide: in places a sliver of the dark pocket wall shows between them, in
   others glyph wall and pocket wall are coplanar and z-fight. Fix: grow the glyph in-plane by
   ~15 µm, so its front covers every chord gap and its walls sit hidden inside the host.
3. A generic coplanar repair (bpr_zfight.resolve, bpr_import.separate_coplanar) translates each
   glyph along depth on its own: on Florence four glyphs ended 15 µm proud and four 2.3 µm sunk,
   so the outlines read differently. Fix: every glyph front goes to ONE plane exactly
   PROUD_UM = 10 µm in front of the host face. The grown band then overlaps the host face at a
   10 µm offset — never coplanar — and all glyphs share one height. Confirmed glyphs are tagged
   (bpr_inlay = host name) and the coplanar repairs skip them.

Analogy: the pocket and the glyph are two independently sampled versions of one outline. Growing
the glyph is a guard band against the sampling mismatch; seating it at one fixed height removes
the "phase" difference between glyphs.

Detection (find_inlays), run after repair/normals and before the z-fight pass:
  candidate = thin body (smallest bbox side <= 0.5 mm, or a name with INLAY/LOGO/TEXT/LABEL)
  whose large faces are parallel to a face of another body; confirmed with rays along the cap
  normal: through the glyph they hit its front, its back about one thickness deeper and the
  host's pocket floor just behind; just outside the outline they hit the host face at the
  glyph-front level (+-20 µm).
"""
import bpy
import bmesh
import math
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import bpr_util as U

UM = 1e-6
PROUD_UM = 10.0
GROW_UM = 15.0
NAME_HINTS = ("INLAY", "LOGO", "TEXT", "LABEL")


# ------------------------------------------------------------------ geometry helpers

def _world_matrix(o, dg):
    """World matrix as evaluated in `dg`: o.matrix_world is stale for an object (or its parent)
    that the window scene does not contain."""
    return np.array(o.evaluated_get(dg).matrix_world if dg is not None else o.matrix_world)


def _world_mesh(o, dg=None, evaluated=True):
    """(verts world (N,3), polys list, face normals world (F,3), face areas (F,), face centres).
    evaluated=False reads the base mesh (no modifiers) but still places it with the matrix
    evaluated in `dg`."""
    src = o.evaluated_get(dg) if (evaluated and dg is not None) else o
    me = src.to_mesh() if src is not o else o.data
    try:
        mw = _world_matrix(o, dg)
        co = U.mesh_coords(me) @ mw[:3, :3].T + mw[:3, 3]
        polys = [tuple(p.vertices) for p in me.polygons]
        nrm = np.array([p.normal[:] for p in me.polygons]).reshape(-1, 3)
        nm = np.linalg.inv(mw[:3, :3]).T
        nrm = nrm @ nm.T
        nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-30)
        area = np.array([p.area for p in me.polygons]) * abs(np.linalg.det(mw[:3, :3])) ** (2 / 3)
        cen = np.array([p.center[:] for p in me.polygons]).reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    finally:
        if src is not o:
            src.to_mesh_clear()
    return co, polys, nrm, area, cen


def _bvh(co, polys):
    return BVHTree.FromPolygons([Vector(v) for v in co], polys, epsilon=0.0)


def _cast_all(bvh, origin, direction, max_dist, eps=0.5 * UM):
    """Every hit along a ray, as distances from `origin` (ascending)."""
    out, o, d, travelled = [], Vector(origin), Vector(direction).normalized(), 0.0
    for _ in range(16):
        loc, nrm, idx, dist = bvh.ray_cast(o, d, max_dist - travelled)
        if loc is None:
            break
        travelled += dist
        out.append(travelled)
        o = loc + d * eps
        travelled += eps
    return out


def _cap_axis(nrm, area):
    """Dominant plane normal of a thin body: area-weighted normal of its largest faces."""
    big = area >= np.percentile(area, 50) if len(area) > 4 else np.ones(len(area), bool)
    # cluster normals up to sign by the largest area
    ref = nrm[np.argmax(area)]
    s = np.sign(nrm @ ref)
    par = np.abs(nrm @ ref) > 0.99
    n = (nrm[par] * (s[par] * area[par])[:, None]).sum(0)
    return n / max(np.linalg.norm(n), 1e-30), par


def _outline_edges(co, polys, nrm, N, probe_um=2.0):
    """Real outline edges of the front cap (normal N): [(vertex a, vertex b, outward unit)].

    An edge used by exactly one cap polygon is only a candidate: exporters build letters from
    overlapping pieces with T-junctions (the crossbar of an "f" laid over its stem), and those
    interior edges are also "used once". A candidate is kept when a point `probe_um` beyond it
    is NOT covered by the glyph's own front cap (ray test)."""
    cap = [i for i in range(len(polys)) if nrm[i] @ N > 0.99]
    if not cap:
        return []
    key = lambda p: tuple(np.round(p / (0.1 * UM)).astype(np.int64))
    edges = {}
    for i in cap:
        p = polys[i]
        for a, b in zip(p, p[1:] + p[:1]):
            k = tuple(sorted((key(co[a]), key(co[b]))))
            edges.setdefault(k, []).append((a, b))
    capbvh = _bvh(co, [polys[i] for i in cap])
    front = float(np.median([co[polys[i][0]] @ N for i in cap]))
    out = []
    for lst in edges.values():
        if len(lst) != 1:
            continue
        a, b = lst[0]
        e = co[b] - co[a]
        o = np.cross(e, N)              # cap polygons are CCW about N: e x N points outward
        ln = np.linalg.norm(o)
        if ln < 1e-12:
            continue
        o /= ln
        m = 0.5 * (co[a] + co[b]) + o * probe_um * UM
        loc, _n, _i, _d = capbvh.ray_cast(Vector(m + N * 1e-3), Vector(-N), 2e-3)
        if loc is not None and abs(float(np.array(loc) @ N) - front) < 5 * UM:
            continue                    # covered by another piece of the glyph: interior edge
        out.append((a, b, o))
    return out


def _outline_ring(co, polys, nrm, N, offset):
    """Points just outside the glyph outline: midpoints of real outline edges pushed `offset`
    outward in-plane."""
    pts = [0.5 * (co[a] + co[b]) + o * offset for a, b, o in _outline_edges(co, polys, nrm, N)]
    return np.array(pts) if pts else np.zeros((0, 3))


# ------------------------------------------------------------------ detection

def _candidates(objs, max_thick_mm):
    """Thin flat bodies or bodies named like inlays. PCB layer objects (bpr_class: silk, copper,
    mask...) are thin too but are stacked layers, not pocket fills: they are skipped unless
    their name says otherwise."""
    out = []
    for o in objs:
        dims = sorted(o.dimensions)
        named = any(h in o.name.upper() for h in NAME_HINTS)
        thin = dims[0] <= max_thick_mm * 1e-3 and dims[1] > 3 * dims[0]
        if named or (thin and not o.get("bpr_class")):
            out.append(o)
    return out


def _scene_for(objs, scene):
    if scene is not None:
        return scene
    sc = bpy.context.scene
    if objs and not any(o.name in sc.objects for o in objs):
        sc = U.scene_of(objs[0]) or sc
    return sc


def find_inlays(target=None, max_thick_mm=0.5, level_tol_um=20.0, min_share=0.8, samples=60,
                ring_offset_um=60.0, scene=None):
    """Read-only: confirmed glyph/host pairs.

    For each candidate thin body the cap normal N is the area-weighted normal of its large
    parallel faces. Host candidates are the other meshes whose bounding box surrounds it; their
    BASE geometry is used (a host bevel may already round the pocket rim). Rays start 1 mm in front of the glyph (both cap sides are tried; the one where the
    host face lies at the glyph-front level is the front):
      inside  (cap face centres): glyph front at 1 mm, glyph back ~thickness deeper, host hit
              behind the back within thickness + 0.1 mm (pocket floor);
      outside (`ring_offset_um` beyond the outline): host face at 1 mm +- `level_tol_um`.
    Confirmed when both hold for `min_share` of the rays. Returns per glyph: host, front
    normal, thickness, host-face level vs glyph front (µm, + = glyph proud) and ray shares."""
    U.refresh()
    if target is None and scene is not None:
        objs = [o for o in scene.objects if o.type == "MESH"]
    else:
        objs = [o for o in U.resolve_objects(target) if o.type == "MESH"]
    objs = [o for o in objs if len(o.data.polygons) and not o.name.startswith(("STUDIO_", "CAM_", "BPR_DIAG"))]
    sc = _scene_for(objs, scene)
    dg = U.depsgraph_for(sc)
    cands = _candidates(objs, max_thick_mm)
    bbox = {}
    for o in objs:                      # evaluated world bboxes, once
        mw = _world_matrix(o, dg)
        c = np.array([v[:] for v in o.evaluated_get(dg).bound_box]) @ mw[:3, :3].T + mw[:3, 3]
        bbox[o.name] = (c.min(0), c.max(0))
    hosts_bvh = {}
    found, rejected = [], []
    for g in cands:
        gco, gp, gn, ga, gc = _world_mesh(g, dg, evaluated=False)
        gb = _bvh(gco, gp)
        lo, hi = gco.min(0) - 1e-3, gco.max(0) + 1e-3
        best = None
        for h in objs:
            if h is g or h in cands:
                continue
            bmin, bmax = bbox[h.name]
            if any(bmin[i] > hi[i] or bmax[i] < lo[i] for i in range(3)):
                continue
            if h.name not in hosts_bvh:
                # base geometry (CAD intent): a host bevel may already round the pocket rim, and
                # detection must not depend on that (the fix removes it)
                hco, hp, hn, ha, hc = _world_mesh(h, dg, evaluated=False)
                hosts_bvh[h.name] = _bvh(hco, hp)
            hb = hosts_bvh[h.name]
            Nax, par = _cap_axis(gn, ga)
            for N in (Nax, -Nax):
                cap = np.nonzero(gn @ N > 0.99)[0]
                if len(cap) == 0:
                    continue
                pick = cap[np.argsort(-ga[cap])][:samples]
                ok_in, thick = 0, []
                for i in pick:
                    o = Vector(gc[i] + N * 1e-3)
                    hg = _cast_all(gb, o, -Vector(N), 3e-3)
                    hh = _cast_all(hb, o, -Vector(N), 3e-3)
                    if len(hg) >= 2 and abs(hg[0] - 1e-3) < level_tol_um * UM:
                        t = hg[1] - hg[0]
                        thick.append(t)
                        if hh and hg[1] - 30 * UM <= hh[0] <= hg[1] + 0.1e-3:
                            ok_in += 1
                ring = _outline_ring(gco, gp, gn, N, ring_offset_um * UM)
                ok_out, levels = 0, []
                for p in ring:
                    hh = _cast_all(hb, Vector(p + N * 1e-3), -Vector(N), 3e-3)
                    if hh:
                        levels.append(1e-3 - hh[0])
                        if abs(hh[0] - 1e-3) <= level_tol_um * UM:
                            ok_out += 1
                s_in = ok_in / max(len(pick), 1)
                s_out = ok_out / max(len(ring), 1)
                score = (s_in >= min_share and s_out >= min_share, s_in + s_out)
                if best is None or score > best[0]:
                    best = (score, dict(glyph=g.name, host=h.name, normal=[round(x, 4) for x in N],
                                        thickness_mm=round(float(np.median(thick)) * 1e3, 4) if thick else None,
                                        proud_um=round(-float(np.median(levels)) / UM, 2) if levels else None,
                                        inside_share=round(s_in, 2), ring_share=round(s_out, 2),
                                        ring_points=len(ring)))
        if best and best[0][0]:
            found.append(best[1])
        else:
            rejected.append(best[1] if best else {"glyph": g.name, "reason": "no surrounding host"})
    return U.report(inlays=found, rejected=rejected[:20], candidates=len(cands))


# ------------------------------------------------------------------ fix

def _clear_custom(me):
    try:
        import bpr_normals
        bpr_normals._clear_custom_normals(me)
    except Exception:
        pass


def _host_front_level(hb, gco, gp, gn, N, offset):
    """Median host-face level (dot with N) just outside the glyph outline."""
    ring = _outline_ring(gco, gp, gn, N, offset)
    lv = []
    for p in ring:
        hh = _cast_all(hb, Vector(p + N * 1e-3), -Vector(N), 3e-3)
        if hh:
            lv.append(float((p + N * (1e-3 - hh[0])) @ N))
    return (float(np.median(lv)), len(lv)) if lv else (None, 0)




def _refine_outline(o, N, max_seg_mm=0.15, dg=None):
    """Weld the glyph and subdivide the long edges of its front-cap outline.

    The exporter often gives a curved glyph outline as long chords while the pocket follows the
    curve more finely: a 1.2 mm chord on a 4 mm radius lies ~45 µm inside the curve at its
    middle (sagitta L^2 / 8R), more than any sane growth. With segments <= `max_seg_mm` the
    sagitta stays below 1 µm and each new vertex grows by its own measured gap. Welding first
    (0.1 µm) makes walls and cap share their outline vertices, so the walls follow the cap.
    Returns the number of edges split."""
    me = o.data
    from mathutils import Matrix
    mw = Matrix(_world_matrix(o, dg).tolist())
    nl = (mw.to_3x3().inverted().transposed() @ Vector(N)).normalized()
    scale = max(mw.to_scale())
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=0.1 * UM / scale)
    bm.normal_update()
    cap = {f for f in bm.faces if f.normal.dot(nl) > 0.99}
    ccap = [[v.co.copy() for v in f.verts] for f in cap]
    vlist, plist = [], []
    for pts in ccap:
        base = len(vlist)
        vlist += pts
        plist.append(tuple(range(base, base + len(pts))))
    capbvh = BVHTree.FromPolygons(vlist, plist)
    front = float(np.median([f.verts[0].co.dot(nl) for f in cap])) if cap else 0.0
    split, cuts = [], []
    for e in bm.edges:
        lf = [f for f in e.link_faces if f in cap]
        if len(lf) != 1:
            continue
        f = lf[0]
        loops = [l for l in f.loops if l.edge == e]
        if not loops:
            continue
        a, b = loops[0].vert.co, loops[0].link_loop_next.vert.co
        o = (b - a).cross(nl)
        if o.length < 1e-12:
            continue
        probe = (a + b) * 0.5 + o.normalized() * (2 * UM / scale)
        loc, *_r = capbvh.ray_cast(probe + nl * (1e-3 / scale), -nl, 2e-3 / scale)
        if loc is not None and abs(loc.dot(nl) - front) < 5 * UM / scale:
            continue                    # interior T-junction edge, not outline
        L = e.calc_length() * scale
        n = int(math.ceil(L / (max_seg_mm * 1e-3))) - 1
        if n > 0:
            split.append((e, n))
    for e, n in split:
        if e.is_valid:
            bmesh.ops.subdivide_edges(bm, edges=[e], cuts=n, use_grid_fill=False)
    bm.to_mesh(me)
    bm.free()
    me.update()
    return len(split)




def _covered(bm, p, n_hat, front_level):
    """True when the point's projection lies on a front-cap face (bmesh, local coords)."""
    for f in bm.faces:
        if f.normal.dot(n_hat) < 0.99 and f.normal.dot(n_hat) > -0.99:
            continue
        if abs(f.verts[0].co.dot(n_hat) - front_level) > 1e-9 * 1e3 + 1e-12 and f.normal.dot(n_hat) < 0:
            continue
        q = p - n_hat * (p.dot(n_hat) - f.verts[0].co.dot(n_hat))
        from mathutils.geometry import intersect_point_tri
        vs = [v.co for v in f.verts]
        for i in range(1, len(vs) - 1):
            if intersect_point_tri(q, vs[0], vs[i], vs[i + 1]) is not None:
                return True
    return False


def _rebuild_from_front(o, mw, N, depth):
    """Replace walls and back by a straight extrusion of the (grown, seated) front cap.

    The exporter's walls follow their own tessellation, not the grown outline: after growing,
    some lean toward the camera at corners and where the outline was subdivided. Extruding the
    front cap straight back by `depth` gives walls exactly perpendicular under the outline,
    where no view from the front reaches them, and a flat back."""
    me = o.data
    R = np.array(mw)[:3, :3]
    nl = Vector((np.linalg.inv(R) @ N).tolist())
    dl = (np.linalg.inv(R) @ (-N * depth))
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.normal_update()
    front_level = max(v.co.dot(nl.normalized()) for v in bm.verts)
    tol = 0.05 * depth / max(np.linalg.norm(R, axis=0).mean(), 1e-12)
    keep = [f for f in bm.faces if f.normal.dot(nl.normalized()) > 0.99
            and all(abs(v.co.dot(nl.normalized()) - front_level) < tol for v in f.verts)]
    drop = [f for f in bm.faces if f not in set(keep)]
    bmesh.ops.delete(bm, geom=drop, context="FACES")
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    res = bmesh.ops.extrude_face_region(bm, geom=bm.faces[:], use_keep_orig=True)
    newv = [g for g in res["geom"] if isinstance(g, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=Vector(dl.tolist()), verts=newv)
    # orientation, set explicitly (extrude with use_keep_orig flips the kept faces): front cap
    # along N, back cap against N; walls must face away from the cap's interior
    bm.normal_update()
    n_hat = nl.normalized()
    newset = set(newv)
    flip = []
    for f in bm.faces:
        d = f.normal.dot(n_hat)
        on_back = all(v in newset for v in f.verts)
        if abs(d) > 0.99:
            if (d < 0) != on_back:
                flip.append(f)
        else:
            # wall: its outward side is where the front cap is absent; probe from the wall centre
            c = f.calc_center_median()
            e_dir = f.normal - n_hat * f.normal.dot(n_hat)
            if e_dir.length > 1e-12 and _covered(bm, c + e_dir.normalized() * (2 * UM), n_hat, front_level):
                flip.append(f)
    if flip:
        bmesh.ops.reverse_faces(bm, faces=flip)
    bm.to_mesh(me)
    bm.free()
    me.update()


def unbevel_pockets(host, glyphs, near_um=60.0):
    """Keep the host's bevel off its inlay pockets.

    A host Bevel in ANGLE mode also rounds the pocket rim (0.4 mm bevel on a 0.2 mm pocket): the
    host face curves down into the pocket in a band around every glyph, which renders as a dark,
    ragged outline however well the glyph is seated. ANGLE mode cannot exclude edges, so the
    bevel switches to WEIGHT mode with weights that reproduce the ANGLE selection (edges whose
    faces meet above the modifier's angle limit) except the pocket edges — edges within
    `near_um` of a glyph — which get 0 and are marked sharp (the bevel's harden_normals kept the
    face flat up to the rim; without it, smooth shading would smear the face into the pocket).
    The rest of the part keeps exactly the same bevel.
    Returns (pocket edges excluded, bevelled edges) or None when the host has no ANGLE bevel."""
    bv = next((m for m in host.modifiers if m.type == "BEVEL" and m.limit_method in ("ANGLE", "WEIGHT")), None)
    if bv is None:
        return None
    me = host.data
    if me.users > 1:
        host.data = me = me.copy()
    angle = bv.angle_limit if bv.limit_method == "ANGLE" else host.get("bpr_bevel_angle", math.radians(40))
    dg = U.depsgraph_for(U.scene_of(host))
    mw = _world_matrix(host, dg)
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.edges.ensure_lookup_table()
    trees = []
    for g in glyphs:
        gco, gp, *_ = _world_mesh(g, dg, evaluated=False)
        trees.append(_bvh(gco, gp))
    w = np.zeros(len(bm.edges))
    sharp_ids = []
    excluded = 0
    for e in bm.edges:
        if len(e.link_faces) != 2:
            continue
        if e.link_faces[0].normal.angle(e.link_faces[1].normal, 0.0) < angle:
            continue
        mid = 0.5 * (np.array(e.verts[0].co) + np.array(e.verts[1].co))
        mid = Vector((mid @ mw[:3, :3].T + mw[:3, 3]).tolist())
        if any(t.find_nearest(mid, near_um * UM)[0] is not None for t in trees):
            excluded += 1
            sharp_ids.append(e.index)
            continue
        w[e.index] = 1.0
    bm.free()
    name = getattr(bv, "edge_weight", "bevel_weight_edge") or "bevel_weight_edge"
    att = me.attributes.get(name) or me.attributes.new(name, "FLOAT", "EDGE")
    att.data.foreach_set("value", w.astype(np.float32))
    # the bevel's harden_normals used to keep the host face flat up to the rim; without the
    # bevel those 90° rim edges must be sharp, or smooth shading bends the face's normals into
    # the pocket and soft smudges appear between the glyphs
    if sharp_ids:
        sh = me.attributes.get("sharp_edge") or me.attributes.new("sharp_edge", "BOOLEAN", "EDGE")
        vals = np.zeros(len(me.edges), dtype=bool)
        sh.data.foreach_get("value", vals)
        vals[np.array(sharp_ids)] = True
        sh.data.foreach_set("value", vals)
    host["bpr_bevel_angle"] = angle
    bv.limit_method = "WEIGHT"
    me.update()
    return excluded, int(w.sum())


def fix_inlays(inlays=None, grow_um=GROW_UM, proud_um=PROUD_UM, ring_offset_um=60.0, target=None, scene=None,
               max_grow_um=60.0, margin_um=10.0):
    """Seat every confirmed glyph: grow it in-plane, put its front exactly `proud_um` in front
    of the host face, strip bevel/weighted-normal modifiers, flat shading.

    inlays: rows from find_inlays() (default: run it). Per glyph:
      - the mesh is backed up once as "<mesh>_ORIG_backup" (fake user);
      - refine: the glyph is welded and long front-outline edges are subdivided (<= 0.15 mm),
        so the grown outline can follow a pocket that is tessellated more finely;
      - grow: every front-outline vertex moves along the bisector of the outward normals of its
        two outline edges (edge x N; not the wall normals, which CAD may invert), with a mitre
        at corners (1 / cos of half the angle, capped at 2), by `grow_um` — or more where the pocket outline lies further out:
        before moving, rays at each outline vertex and edge midpoint march outward until they
        meet the host face at its level; the vertex then grows that gap + `margin_um`, capped
        at `max_grow_um` (the Florence pockets were 15-45 µm off in places);
      - rebuild: walls and back are replaced by a straight extrusion of the front cap
        (_rebuild_from_front), so they sit exactly under the grown outline;
      - front: every vertex of the front cap (within 30 % of the thickness of the front) goes to
        host level + `proud_um`; the back is left where it is;
      - tags: bpr_inlay = host, bpr_keep_flat = True (ensure_smooth / fix_shading skip it,
        bpr_zfight and separate_coplanar leave the pair alone);
      - host: unbevel_pockets() keeps the host's bevel off the pocket rims.
    Returns per glyph: vertices grown, front shift (µm), new proud height."""
    if inlays is None:
        inlays = find_inlays(target, scene=scene)["inlays"]
    sc = _scene_for([bpy.data.objects[r["glyph"]] for r in inlays], scene)
    # host rims first: the gap measurement below must see the pocket as it renders without the
    # rim rounding, or every glyph would be grown to cover the rounded band
    hosts = {}
    for r in inlays:
        hosts.setdefault(r["host"], []).append(bpy.data.objects[r["glyph"]])
    rims = {}
    for hn, gl in hosts.items():
        res = unbevel_pockets(bpy.data.objects[hn], gl)
        if res:
            rims[hn] = {"pocket_edges_unbevelled": res[0], "bevelled_edges": res[1]}
    U.refresh()
    dg = U.depsgraph_for(sc)
    rows = []
    hb_cache = {}
    for r in inlays:
        g = bpy.data.objects[r["glyph"]]
        h = bpy.data.objects[r["host"]]
        N = np.array(r["normal"], float)
        N /= np.linalg.norm(N)
        if h.name not in hb_cache:
            hco, hp, *_ = _world_mesh(h, dg, evaluated=True)
            hb_cache[h.name] = _bvh(hco, hp)
        hb = hb_cache[h.name]
        me = g.data
        bk = me.name + "_ORIG_backup"
        if bk not in bpy.data.meshes:
            c = me.copy(); c.name = bk; c.use_fake_user = True
        if me.users > 1:
            g.data = me = me.copy()
        for m in list(g.modifiers):
            if m.name.startswith("BPR_") or m.type in ("BEVEL", "WEIGHTED_NORMAL"):
                g.modifiers.remove(m)
        n_split = _refine_outline(g, N, dg=dg)
        gco, gp, gn, ga, gc = _world_mesh(g, dg, evaluated=False)
        level, nring = _host_front_level(hb, gco, gp, gn, N, ring_offset_um * UM)
        if level is None:
            rows.append({"glyph": g.name, "error": "host face not found around the outline"})
            continue
        # --- grow in-plane, by position groups
        key = np.round(gco / (0.1 * UM)).astype(np.int64)
        _, grp = np.unique(key, axis=0, return_inverse=True)
        grp = grp.ravel()
        # growth direction from the FRONT OUTLINE (edge x N, valid for the CCW cap), never from
        # the walls: CAD walls can arrive with inverted winding, and one inverted end wall turns
        # a corner's bisector sideways (seen on the Florence "f")
        outline = _outline_edges(gco, gp, gn, N)
        acc = np.zeros((grp.max() + 1, 3))
        wall_n = {}                                  # group -> outward normals of its outline edges
        for a, b, o in outline:
            L = np.linalg.norm(gco[b] - gco[a])
            for v in (a, b):
                acc[grp[v]] += o * L
                wall_n.setdefault(grp[v], []).append(o)
        gdir = acc / np.maximum(np.linalg.norm(acc, axis=1, keepdims=True), 1e-30)
        need = np.full(len(acc), grow_um)          # per position group, µm
        def gap_at(p, d):
            """Smallest outward distance (µm) at which the host face is at its level."""
            for off in np.arange(0.0, max_grow_um + 0.1, 2.5):
                q = p + d * (off + 2.0) * UM
                hh = _cast_all(hb, Vector(q + N * 1e-3), -Vector(N), 3e-3)
                if hh and abs(float((q + N * (1e-3 - hh[0])) @ N) - level) <= 3 * UM:
                    return off
            return max_grow_um
        for a, b, o in outline:
            ga_, gb_ = grp[a], grp[b]
            # near corners the pocket gap changes quickly along an edge: sample it at three points
            g_mid = max(gap_at(gco[a] + (gco[b] - gco[a]) * t, o) for t in (0.15, 0.5, 0.85))
            for v, gv in ((a, ga_), (b, gb_)):
                d = gdir[gv] if np.linalg.norm(acc[gv]) > 1e-30 else o
                need[gv] = max(need[gv], g_mid + margin_um, gap_at(gco[v], d) + margin_um)
        need = np.minimum(need, max_grow_um)
        # mitre: at a corner the bisector move must be need / cos(half angle) so both edges get
        # the full offset (like an offset curve), capped at 2x for very sharp corners
        mitre = np.ones(len(acc))
        for gi, lst in wall_n.items():
            n_acc = np.linalg.norm(acc[gi])
            if n_acc < 1e-30:
                continue
            d = acc[gi] / n_acc
            mitre[gi] = 1.0 / max(min(float(d @ w) for w in lst), 0.5)
        dirs = acc[grp]
        ln = np.linalg.norm(dirs, axis=1)
        moved = ln > 1e-30
        new = gco.copy()
        new[moved] += dirs[moved] / ln[moved, None] * ((need * mitre)[grp][moved, None] * UM)
        # --- front plane
        depth = new @ N
        thick = (r.get("thickness_mm") or 0.2) * 1e-3
        front = depth > depth.max() - 0.3 * thick
        old_front = float(np.median(depth[front]))
        target = level + proud_um * UM
        new[front] += np.outer(target - depth[front], N)
        mw = _world_matrix(g, dg)
        loc = (new - mw[:3, 3]) @ np.linalg.inv(mw[:3, :3]).T
        me.vertices.foreach_set("co", loc.ravel())
        me.update()
        _rebuild_from_front(g, mw, N, thick + proud_um * UM)
        try:
            me.shade_flat()
        except AttributeError:
            for p in me.polygons:
                p.use_smooth = False
        _clear_custom(me)
        g["bpr_inlay"] = h.name
        g["bpr_keep_flat"] = True
        rows.append({"glyph": g.name, "host": h.name, "verts_grown": int(moved.sum()),
                     "outline_edges_split": n_split,
                     "grow_um": [round(float(need.min()), 1), round(float(need.max()), 1)],
                     "front_shift_um": round((target - old_front) / UM, 2),
                     "proud_um": proud_um, "ring_samples": nring})
    U.refresh()
    return U.report(fixed=rows, hosts=rims, grow_um=grow_um, proud_um=proud_um)


# ------------------------------------------------------------------ verification

def inlay_report(target=None, ring_offset_um=40.0, tol_um=1.0, scene=None, gap_ring_um=3.0):
    """Verify seated glyphs (tagged bpr_inlay) with rays against what renders:
      - front: rays through the glyph cap -> front level relative to the host face (µm proud),
        per glyph and the spread across all glyphs (expect proud = PROUD_UM, spread < 1 µm);
      - ring: rays `ring_offset_um` outside each outline must hit the host face first, at host
        level (+- `tol_um` x 5) — no pocket wall, no glyph wall;
      - gap ring: rays `gap_ring_um` outside the GROWN outline, same test. A pocket chord that
        bulges further out than the growth shows there as a hit on the pocket floor/wall.
    """
    pool = U.resolve_objects(target) if target else [o for o in bpy.data.objects if o.type == "MESH"]
    glyphs = [o for o in pool if o.type == "MESH" and o.get("bpr_inlay")]
    sc = _scene_for(glyphs, scene)
    dg = U.depsgraph_for(sc)
    rows, fronts = [], []
    cache = {}
    for g in glyphs:
        h = bpy.data.objects.get(g["bpr_inlay"])
        if h is None:
            continue
        if h.name not in cache:
            hco, hp, *_ = _world_mesh(h, dg, evaluated=True)
            cache[h.name] = _bvh(hco, hp)
        hb = cache[h.name]
        gco, gp, gn, ga, gc = _world_mesh(g, dg, evaluated=True)
        Nax, _ = _cap_axis(gn, ga)
        # front side = the side whose cap is closer to the host face level
        best = None
        for N in (Nax, -Nax):
            level, n = _host_front_level(hb, gco, gp, gn, N, ring_offset_um * UM)
            if level is None:
                continue
            cap = np.nonzero(gn @ N > 0.99)[0]
            fl = float(np.median(gc[cap] @ N)) if len(cap) else None
            if fl is not None and (best is None or abs(fl - level) < abs(best[1] - best[2])):
                best = (N, fl, level)
        if best is None:
            rows.append({"glyph": g.name, "error": "host face not found"})
            continue
        N, fl, level = best
        cap = np.nonzero(gn @ N > 0.99)[0]
        caplv = gc[cap] @ N
        proud = (caplv - level) / UM
        # ring: first hit of the whole scene must be the host at host level
        front_lv = level + PROUD_UM * UM
        def ring_bad(offset):
            """A ring point is fine when the first surface is the host face at its level, or the
            glyph's own front at the proud level (covered by ink: overlapping glyph pieces).
            Bad: the pocket (host below its level), a glyph wall, anything else."""
            pts = _outline_ring(gco, gp, gn, N, offset)
            nb = 0
            for p in pts:
                ok, loc, nrm, idx, ob, _m = sc.ray_cast(dg, Vector(p + N * 1e-3), Vector(-N), distance=3e-3)
                if not ok or ob is None:
                    nb += 1
                    continue
                lv = float(np.array(loc) @ N)
                host_ok = ob.original.name == h.name and abs(lv - level) <= 5 * tol_um * UM
                ink_ok = ob.original.name == g.name and abs(lv - front_lv) <= tol_um * UM
                if not (host_ok or ink_ok):
                    nb += 1
            return len(pts), nb
        nring, bad = ring_bad(ring_offset_um * UM)
        ngap, gbad = ring_bad(gap_ring_um * UM)
        fronts.append(float(np.median(proud)))
        rows.append({"glyph": g.name, "host": h.name, "proud_um": round(float(np.median(proud)), 2),
                     "front_flatness_um": round(float(np.ptp(proud)), 2), "ring_points": nring,
                     "ring_bad": bad, "gap_ring_points": ngap, "gap_ring_bad": gbad})
    spread = round(float(np.ptp(fronts)), 3) if fronts else None
    ok = bool(rows) and all("error" not in r and r["ring_bad"] == 0 and r["gap_ring_bad"] == 0
                            and abs(r["proud_um"] - PROUD_UM) < 1.0 for r in rows) \
        and (spread is not None and spread < 1.0)
    return U.report(glyphs=rows, proud_spread_um=spread, ok=ok)

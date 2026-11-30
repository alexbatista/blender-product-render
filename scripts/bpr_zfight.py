"""Coplanar-overlap (z-fighting) validation and targeted repair.

Why a separate pass: `bpr_pcb.fix_layer_stack` and `bpr_import.separate_coplanar` move whole
*layers* apart, which is right for mask vs copper vs silk, but cannot see overlaps *inside* a
layer: two silkscreen outlines that share an edge, a courtyard corner drawn twice, a pad over a
copper pour of the same height, a component body resting exactly on another. Those faces sit in
the same plane (|Δd| < 1 µm), and Cycles shows them as black dots and lines at corners and shared
edges: the shadow ray leaving one face hits the other face at distance ≈ 0, so the point is
shaded as occluded. The artefact changes with camera distance and sample count, so a preview
can look clean while the final shows it — measure, don't eyeball.

    import bpr_zfight as Z
    rep = Z.scan()                      # read-only report of visible coplanar overlaps
    while True:                         # each call fits the MCP time limit
        rep = Z.resolve()
        if rep["clean"] or not rep["more"]:
            break
    Z.scan()                            # final validation: expect clean == True
    # survivors: rep["remaining"][i]["at_mm"] → Z.check_camera(at_mm) → preview → fix by hand

How it works
- Detection unit is a *piece*: geometry connected by shared vertices. Every piece also belongs
  to a *welded island* (vertices merged by position at 0.1 µm), which is how a CAD body made of
  unwelded faces stays one body. After `bpr_pcb.organize(join=True)` all silk lines live in one
  object; pieces keep them apart.
- Triangles are grouped by plane (normal direction + offset within `tol_um`). Inside one plane
  cluster, triangle pairs from different pieces are pre-filtered by 2D bounding boxes and
  confirmed by an exact triangle-triangle overlap area (Sutherland–Hodgman). Edge-only contact
  has zero area and is not a conflict.
- Visibility: a ray leaves each face along its normal (through the translucent mask). If it
  starts inside another solid or is covered within 100 µm, no camera can see that face — via
  barrels inside the core, copper bottoms in Altium's 25 µm slot above the core, a pin seated
  in its housing. Those overlaps are counted (`hidden_ignored`) and left alone.
- What moves: pieces of *different* welded islands → the whole welded island moves, so bodies
  never crack; pieces of the *same* welded island (two silk segments crossing at an outline
  corner) → only that piece moves.
- Same-facing overlaps (two silk tops, a pad top on a copper top) are graph-coloured per plane:
  the unit lower in the layer stack (`PRIORITY`) and larger keeps colour 0, the others move
  outward along their face normal by colour × step (1.7 µm default, chosen so staggered faces
  do not land on the 3/8/10/12 µm layer gaps). Colouring keeps the number of heights small
  (2–4), far below the gaps between layers. Opposing pushes on one unit (top *and* bottom
  overlap a body of identical thickness) would cancel, so only the larger overlap is used.
- Contacts (faces back to back) → the unit higher in the stack shrinks by `gap_um` along the
  contact axes about its own centre. A translation cannot separate a pin that touches its hole
  on opposite walls; a shrink does.
- A unit that is the whole object moves by object translation; otherwise only its vertices
  move (shared meshes are made single-user first).

Tested on the Florence board (Altium OBJ, 1 M triangles, 274 objects after organize): about
11 000 visible overlaps → 2 sub-pixel copper/pad slivers, black corner dots and shared-edge
lines on the silkscreen gone.
"""
import bpy
import time
import numpy as np
from mathutils import Vector
import bpr_util as U

UM = 1e-6
PRIORITY = {"CORE": 0, "COPPER": 1, "VIA": 2, "PAD": 2, "TESTPOINT": 2, "FIDUCIAL": 2,
            "MASK": 3, "SILK": 4, "SOLDER": 5, "COMPONENT": 6}


# ----------------------------------------------------------------- geometry helpers

def _islands(co, edges, weld):
    """Connected-component label per vertex; vertices closer than `weld` count as one."""
    if weld is None:                            # topology only: shared vertex indices
        uid = np.arange(len(co))
    else:
        q = np.round(co / weld).astype(np.int64)
        _, uid = np.unique(q, axis=0, return_inverse=True)
        uid = uid.ravel()
    n = uid.max() + 1 if len(uid) else 0
    lab = np.arange(n)
    if len(edges):
        a, b = uid[edges[:, 0]], uid[edges[:, 1]]
        while True:
            m = np.minimum(lab[a], lab[b])
            new = lab.copy()
            np.minimum.at(new, a, m)
            np.minimum.at(new, b, m)
            new = new[new]                      # pointer jumping
            if np.array_equal(new, lab):
                break
            lab = new
    _, lab = np.unique(lab, return_inverse=True)
    return lab.ravel()[uid]


def _object_tris(o, weld):
    me = o.data
    me.calc_loop_triangles()
    nv, nt = len(me.vertices), len(me.loop_triangles)
    if nt == 0:
        return None
    co = np.empty(nv * 3, np.float64); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    tv = np.empty(nt * 3, np.int64); me.loop_triangles.foreach_get("vertices", tv); tv = tv.reshape(-1, 3)
    ne = len(me.edges)
    ed = np.empty(ne * 2, np.int64); me.edges.foreach_get("vertices", ed); ed = ed.reshape(-1, 2)
    mw = np.array(o.matrix_world, np.float64)
    wco = co @ mw[:3, :3].T + mw[:3, 3]
    wlab = _islands(wco, ed, weld)              # welded island (a CAD body)
    plab = _islands(wco, ed, None)              # topological piece (one silk segment)
    p2w = np.zeros(int(plab.max()) + 1, np.int64); p2w[plab] = wlab
    p0, p1, p2 = wco[tv[:, 0]], wco[tv[:, 1]], wco[tv[:, 2]]
    cr = np.cross(p1 - p0, p2 - p0)
    ln = np.linalg.norm(cr, axis=1)
    ok = ln > 1e-18
    nrm = np.zeros_like(cr); nrm[ok] = cr[ok] / ln[ok, None]
    return dict(p=np.stack([p0, p1, p2], 1)[ok], n=nrm[ok], area=0.5 * ln[ok],
                isl=plab[tv[ok, 0]], nisl=len(p2w), p2w=p2w, nw=int(wlab.max()) + 1)


def _clip(subject, clip):
    """Sutherland–Hodgman: convex polygon `subject` clipped by convex CCW polygon `clip` (2D)."""
    out = subject
    for i in range(len(clip)):
        if not out:
            break
        ax, ay = clip[i]; bx, by = clip[(i + 1) % len(clip)]
        inp, out = out, []
        def side(p):
            return (bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax)
        for j in range(len(inp)):
            cur, prv = inp[j], inp[j - 1]
            sc, sp = side(cur), side(prv)
            if sc >= 0:
                if sp < 0:
                    t = sp / (sp - sc)
                    out.append((prv[0] + t * (cur[0] - prv[0]), prv[1] + t * (cur[1] - prv[1])))
                out.append(cur)
            elif sp >= 0:
                t = sp / (sp - sc)
                out.append((prv[0] + t * (cur[0] - prv[0]), prv[1] + t * (cur[1] - prv[1])))
    return out


def _area2(poly):
    s = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i - 1]; x2, y2 = poly[i]
        s += x1 * y2 - x2 * y1
    return 0.5 * s


def _ccw(t):
    return t if _area2(t) >= 0 else [t[0], t[2], t[1]]


# ----------------------------------------------------------------- scan

def _targets(target):
    """Product meshes only: the studio backdrop/floor and helper objects are never scanned.

    Seated inlay glyphs (bpr_inlay tag, set by bpr_inlay.fix_inlays) are left out: a generic
    coplanar repair translates each glyph along depth on its own (on Florence four glyphs ended
    15 µm proud and four 2.3 µm sunk). Their front plane, outline and host rim are handled and
    verified by bpr_inlay (fix_inlays / inlay_report)."""
    return [o for o in U.resolve_objects(target)
            if o.type == "MESH" and not o.name.startswith(("STUDIO_", "CAM_", "BPR_DIAG"))
            and not o.get("bpr_inlay")]


def _gather(objs, weld_um):
    """Triangles of all objects; `isl` is the global *piece* id of each triangle.

    Two ids per piece: the piece itself (topology) and the welded island it belongs to.
    Overlaps are detected between pieces; what moves is decided later (see _to_units).
    """
    P, N, A, ISL, P2W, info, winfo = [], [], [], [], [], [], []
    base = wbase = 0
    for o in objs:
        d = _object_tris(o, weld_um * UM)
        if d is None or not len(d["area"]):
            continue
        P.append(d["p"]); N.append(d["n"]); A.append(d["area"]); ISL.append(d["isl"] + base)
        P2W.append(d["p2w"] + wbase)
        info.extend((o, k) for k in range(d["nisl"]))
        winfo.extend((o, k) for k in range(d["nw"]))
        base += d["nisl"]; wbase += d["nw"]
    if not P:
        return None
    return dict(p=np.concatenate(P), n=np.concatenate(N), area=np.concatenate(A),
                isl=np.concatenate(ISL), p2w=np.concatenate(P2W), pinfo=info, winfo=winfo)


def _to_units(conflicts, G):
    """Re-key piece conflicts to the units that will move.

    Pieces of *different* welded islands → the whole welded island moves (an unwelded CAD box
    stays intact). Pieces of the *same* welded island (two silk segments overlapping at an
    outline corner, a courtyard drawn twice) → only the piece moves.
    Unit ids: piece p → p; welded island w → NP + w.
    """
    NP = len(G["pinfo"])
    p2w = G["p2w"]
    out = {}
    for (a, b, pl), r in conflicts.items():
        if p2w[a] == p2w[b]:
            ua, ub = a, b
        else:
            ua, ub = NP + int(p2w[a]), NP + int(p2w[b])
        key = (min(ua, ub), max(ua, ub), pl)
        q = out.get(key)
        if q is None:
            q = out[key] = dict(area=0.0, loc=r["loc"], normal={}, opposite=False,
                                visible=False)
        q["area"] += r["area"]
        q["normal"][ua] = r["normal"][a]; q["normal"][ub] = r["normal"][b]
        q["opposite"] |= r["opposite"]
        q["visible"] |= r.get("visible", True)
    uarea_p = np.bincount(G["isl"], weights=G["area"], minlength=NP)
    uarea_w = np.bincount(p2w, weights=uarea_p, minlength=len(G["winfo"]))
    G["uarea"] = np.concatenate([uarea_p, uarea_w])
    G["uinfo"] = [(o, "p", k) for o, k in G["pinfo"]] + [(o, "w", k) for o, k in G["winfo"]]
    return out


def _candidate_pairs(key_lo, key_hi, ylo, yhi, isl, cap=4_000_000):
    """Pairs (i, j) whose [key_lo, key_hi] x-ranges and [ylo, yhi] ranges overlap, isl differs.

    key_* already carry the plane-cluster offset, so a single sweep covers every cluster.
    """
    order = np.argsort(key_lo, kind="stable")
    klo, khi = key_lo[order], key_hi[order]
    ends = np.searchsorted(klo, khi, side="left")
    starts = np.arange(len(klo))
    cnt = np.maximum(ends - starts - 1, 0)
    out = []
    csum = np.cumsum(cnt)
    lo = 0
    while lo < len(klo):
        base = csum[lo - 1] if lo else 0
        hi = min(max(int(np.searchsorted(csum, base + cap, side="right")), lo + 1), len(klo))
        c = cnt[lo:hi]
        tot = int(c.sum())
        if tot:
            i = np.repeat(starts[lo:hi], c)
            j = i + 1 + (np.arange(tot) - np.repeat(np.cumsum(c) - c, c))
            oi, oj = order[i], order[j]
            keep = (ylo[oj] < yhi[oi]) & (ylo[oi] < yhi[oj]) & (isl[oi] != isl[oj])
            out.append(np.stack([oi[keep], oj[keep]], 1))
        lo = hi
    return np.concatenate(out) if out else np.empty((0, 2), np.int64)


def _scan_data(objs, tol_um, weld_um, min_overlap_um2, time_budget_s):
    t0 = time.time()
    G = _gather(objs, weld_um)
    if G is None:
        return {}, None, False
    p, n, isl = G["p"], G["n"], G["isl"]
    # canonical normal sign so opposite-facing faces land in the same plane group
    sgn = np.sign(n[np.arange(len(n)), np.argmax(np.abs(n), 1)])
    sgn[sgn == 0] = 1
    cn = n * sgn[:, None]
    d = np.einsum("ij,ij->i", p[:, 0], cn)
    nkey = np.round(cn * 2000).astype(np.int64)          # ≈ 0.03° bins
    _, ng = np.unique(nkey, axis=0, return_inverse=True)
    ng = ng.ravel()
    order = np.lexsort((d, ng))
    tol = tol_um * UM
    brk = np.ones(len(order), bool)
    brk[1:] = (ng[order[1:]] != ng[order[:-1]]) | (np.diff(d[order]) > tol)
    cid = np.empty(len(order), np.int64)
    cid[order] = np.cumsum(brk) - 1
    # keep only clusters that contain more than one island
    imin = np.full(cid.max() + 1, np.iinfo(np.int64).max); np.minimum.at(imin, cid, isl)
    imax = np.full(cid.max() + 1, -1); np.maximum.at(imax, cid, isl)
    sel = np.flatnonzero(imin[cid] != imax[cid])
    conflicts = {}
    if not len(sel):
        return _to_units(conflicts, G), G, False
    c_sel = cid[sel]
    rep_idx = np.full(cid.max() + 1, -1); rep_idx[c_sel[::-1]] = sel[::-1]
    rn = cn[rep_idx[c_sel]]                              # one basis per cluster
    helper = np.where(np.abs(rn[:, 2:3]) < 0.9, [[0, 0, 1.0]], [[1.0, 0, 0]])
    u = np.cross(rn, helper); u /= np.linalg.norm(u, axis=1, keepdims=True)
    v = np.cross(rn, u)
    pts = p[sel]                                         # (k,3,3)
    uv = np.stack([np.einsum("kij,kj->ki", pts, u), np.einsum("kij,kj->ki", pts, v)], -1)
    eps = 0.05 * UM                                       # ignore edge-only contact
    xlo, xhi = uv[:, :, 0].min(1) + eps, uv[:, :, 0].max(1) - eps
    ylo, yhi = uv[:, :, 1].min(1) + eps, uv[:, :, 1].max(1) - eps
    span = float(max(xhi.max() - xlo.min(), 1e-3)) * 2
    off = (c_sel - c_sel.min()) * span - xlo.min()
    pairs = _candidate_pairs(xlo + off, xhi + off, ylo, yhi, isl[sel])
    min_a = min_overlap_um2 * UM * UM
    timed_out = False
    for k, (i, j) in enumerate(pairs):
        if k % 2048 == 0 and time.time() - t0 > time_budget_s:
            timed_out = True
            break
        gi, gj = sel[i], sel[j]
        a_, b_ = int(isl[gi]), int(isl[gj])
        key = (min(a_, b_), max(a_, b_), int(c_sel[i]))
        rec = conflicts.get(key)
        if rec is not None and rec["area"] > 50 * min_a:
            continue                                     # already proven; save time
        ti = _ccw([tuple(x) for x in uv[i]])
        tj = _ccw([tuple(x) for x in uv[j]])
        poly = _clip(ti, tj)
        ar = abs(_area2(poly)) if len(poly) >= 3 else 0.0
        if ar <= min_a:
            continue
        if rec is None:
            cx = sum(q[0] for q in poly) / len(poly); cy = sum(q[1] for q in poly) / len(poly)
            loc = cx * u[i] + cy * v[i] + d[gi] * rn[i]
            rec = conflicts[key] = dict(area=0.0, loc=loc, normal={}, opposite=False)
        rec["area"] += ar
        rec["normal"][a_] = n[gi]
        rec["normal"][b_] = n[gj]
        if float(np.dot(n[gi], n[gj])) < 0:
            rec["opposite"] = True
    _classify_visibility(conflicts, G)
    return _to_units(conflicts, G), G, timed_out


def _classify_visibility(conflicts, G, cover_um=100.0):
    """Mark each conflict visible/hidden by casting a ray off each face along its normal.

    A face is hidden when the ray starts inside another solid (first hit is a back face) or is
    covered within `cover_um` (a component body over a pad, the 25 µm slot Altium leaves
    between copper bottoms and the core — no camera ray reaches those). Solder mask is
    translucent, so rays pass through MASK objects. Hidden conflicts (via barrels inside the core, copper bottoms on
    the core, a body resting on another) never show in a render and are left alone.
    """
    scene = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    cache = {}
    def visible(loc, nrm):
        k = (tuple(np.round(loc / (2 * UM)).astype(int)), tuple(np.round(nrm, 3)))
        if k in cache:
            return cache[k]
        d = Vector(nrm.tolist()); o = Vector(loc.tolist()) + d * (0.5 * UM)
        res = True
        for _ in range(6):
            hit, hl, hn, _i, ob, _m = scene.ray_cast(dg, o, d, distance=1.0)
            if not hit:
                break
            if ob is not None and ob.get("bpr_class") == "MASK":
                o = hl + d * (0.5 * UM)
                continue
            if hn.dot(d) > 0 or (hl - o).length < cover_um * UM:
                res = False
            break
        cache[k] = res
        return res
    for key, r in conflicts.items():
        r["visible"] = any(visible(r["loc"], np.asarray(nv)) for nv in r["normal"].values())


def _describe(conflicts, G, limit=40):
    rows = []
    vis = [(k, r) for k, r in conflicts.items() if r.get("visible", True)]
    for (a, b, _pl), r in sorted(vis, key=lambda kv: -kv[1]["area"])[:limit]:
        oa, ta, ka = G["uinfo"][a]; ob, tb, kb = G["uinfo"][b]
        rows.append(dict(a=f"{oa.name}#{ta}{ka}", b=f"{ob.name}#{tb}{kb}",
                         cls=[oa.get("bpr_class", "?"), ob.get("bpr_class", "?")],
                         kind="contact" if r["opposite"] else "same-facing",
                         overlap_um2=round(r["area"] / (UM * UM), 1),
                         at_mm=[round(x * 1000, 3) for x in r["loc"]]))
    return rows


def _visible_only(conflicts):
    return {k: r for k, r in conflicts.items() if r.get("visible", True)}


def scan(target=None, tol_um=1.0, weld_um=0.1, min_overlap_um2=4.0, time_budget_s=35.0):
    """Read-only. Lists every coplanar overlap between distinct islands (objects or loose parts).

    tol_um: planes closer than this count as coincident (Cycles artefacts appear below ~1 µm at
    product scale). min_overlap_um2: smaller overlaps are ignored (sub-pixel even in macro).
    """
    U.refresh()
    objs = _targets(target)
    t = time.time()
    conflicts, G, timed_out = _scan_data(objs, tol_um, weld_um, min_overlap_um2, time_budget_s)
    vis = _visible_only(conflicts)
    by_cls = {}
    for (a, b, _pl), r in vis.items():
        k = "/".join(sorted([G["uinfo"][a][0].get("bpr_class", "?"), G["uinfo"][b][0].get("bpr_class", "?")]))
        by_cls[k] = by_cls.get(k, 0) + 1
    return U.report(clean=not vis and not timed_out, conflicts=len(vis),
                    hidden_ignored=len(conflicts) - len(vis), by_class=by_cls,
                    timed_out=timed_out, seconds=round(time.time() - t, 1),
                    worst=_describe(vis, G, 25) if G else [])


# ----------------------------------------------------------------- resolve

def _prio(G, i):
    o = G["uinfo"][i][0]
    return PRIORITY.get(o.get("bpr_class", ""), 3)


def _island_area(G):
    return G["uarea"]


def _plan_moves(conflicts, G, step_um, gap_um):
    """Plan per-island edits.

    Same-facing overlaps → translation. Colouring is done per plane and an island moves along
    its own normal in that plane, so a pad overlapping copper on its top face only rises. When
    one island collects opposing pushes (its top *and* bottom overlap a body of identical
    thickness) only the push with the larger overlap is kept, otherwise they cancel out.
    Contacts (faces touching back to back: a pin filling a hole, a body resting exactly on
    another) → the island higher in the stack shrinks by `gap_um` along the contact axes, about
    its own centre. Translating would fail there: a pin touches the hole on opposite walls.
    """
    iarea = _island_area(G)
    pushes, shrink = {}, {}
    planes = {}
    for (a, b, pl), r in conflicts.items():
        if r["opposite"]:
            pa, pb = _prio(G, a), _prio(G, b)
            mv = a if (pa, -iarea[a]) > (pb, -iarea[b]) else b
            ax = np.abs(np.asarray(r["normal"][mv])) > 0.3
            shrink[mv] = shrink.get(mv, np.zeros(3, bool)) | ax
        else:
            planes.setdefault(pl, []).append((a, b, r))
    max_c = 0
    for pl, edges in planes.items():
        adj, nrm, w = {}, {}, {}
        for a, b, r in edges:
            adj.setdefault(a, set()).add(b); adj.setdefault(b, set()).add(a)
            nrm[a] = r["normal"][a]; nrm[b] = r["normal"][b]
            w[a] = w.get(a, 0) + r["area"]; w[b] = w.get(b, 0) + r["area"]
        colour = {}
        for node in sorted(adj, key=lambda i: (_prio(G, i), -iarea[i])):
            used = {colour[nb] for nb in adj[node] if nb in colour}
            c = 0
            while c in used:
                c += 1
            colour[node] = c
            if c:
                pushes.setdefault(node, []).append((np.asarray(nrm[node]) * c * step_um * UM, w[node]))
        max_c = max(max_c, max(colour.values()))
    moves = {}
    for node, lst in pushes.items():
        lst.sort(key=lambda t: -t[1])
        kept = []
        for vec, wt in lst:
            if all(np.dot(vec, k) >= 0 for k in kept):
                kept.append(vec)
        moves[node] = sum(kept)
    return moves, shrink, max_c


def _apply(moves, shrink, G, gap_um, weld_um):
    by_obj = {}
    for u in set(moves) | set(shrink):
        o, kind, k = G["uinfo"][u]
        by_obj.setdefault(o.name, (o, []))[1].append((kind, k, moves.get(u), shrink.get(u)))
    moved_objs = moved_isl = shrunk = 0
    for o, lst in by_obj.values():
        me = o.data
        nv = len(me.vertices)
        co = np.empty(nv * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
        mw = np.array(o.matrix_world, np.float64)
        wco = co @ mw[:3, :3].T + mw[:3, 3]
        ed = np.empty(len(me.edges) * 2, np.int64); me.edges.foreach_get("vertices", ed)
        ed = ed.reshape(-1, 2)
        wlab = _islands(wco, ed, weld_um * UM)
        nw = int(wlab.max()) + 1 if nv else 0
        if nw == 1 and len(lst) == 1 and lst[0][0] == "w" and lst[0][3] is None:
            o.matrix_world.translation += Vector(np.asarray(lst[0][2]).tolist())
            moved_objs += 1
            continue
        plab = _islands(wco, ed, None) if any(t[0] == "p" for t in lst) else None
        if me.users > 1:
            o.data = me = me.copy()
        for kind, k, disp, axes in lst:
            m = (plab == k) if kind == "p" else (wlab == k)
            pts = wco[m]
            if axes is not None and axes.any():
                lo, hi = pts.min(0), pts.max(0)
                c, ext = (lo + hi) / 2, np.maximum(hi - lo, 1e-9)
                sc = np.where(axes, np.clip(1 - 2 * gap_um * UM / ext, 0.9, 1.0), 1.0)
                pts = c + (pts - c) * sc
                shrunk += 1
            if disp is not None:
                pts = pts + np.asarray(disp)
                moved_isl += 1
            wco[m] = pts
        co = (wco - mw[:3, 3]) @ np.linalg.inv(mw[:3, :3]).T
        me.vertices.foreach_set("co", co.ravel())
        me.update()
    U.refresh()
    return moved_objs, moved_isl, shrunk


def resolve(target=None, step_um=1.7, gap_um=4.0, max_passes=4, tol_um=1.0, weld_um=0.1,
            min_overlap_um2=4.0, time_budget_s=30.0, include_hidden=False):
    """scan → stagger/separate → re-scan, until clean or `max_passes`.

    Call it in a loop until `clean` is true or `more` is false: each call stops before the MCP
    time limit (`time_budget_s`) and reports `more: true` when work is left; `verified: false`
    means the last edit was not re-scanned yet. Returns per-pass counts, the largest stagger
    used and the remaining visible conflicts with world positions (mm) — frame them with
    `check_camera(at_mm)` and fix by hand if a few survive.
    Run it after fix_layer_stack/add_solder and after organize (it handles joined objects).
    """
    U.refresh()
    t0 = time.time()
    objs = _targets(target)
    passes, max_col = [], 0
    def rescan():
        c, g, to = _scan_data(objs, tol_um, weld_um, min_overlap_um2, time_budget_s)
        return (c if include_hidden else _visible_only(c)), g, to, len(c)
    conflicts, G, timed_out, n_all = rescan()
    t_scan = time.time() - t0
    more = False
    # stall guard across calls: a handful of slivers can ping-pong between two heights
    sc = bpy.context.scene
    best = sc.get("bpr_zf_last", -1)            # fewest conflicts seen in this resolve loop
    stall = sc.get("bpr_zf_stall", 0) + 1 if 0 <= best <= len(conflicts) else 0
    sc["bpr_zf_last"] = len(conflicts) if (best < 0 or len(conflicts) < best) else best
    sc["bpr_zf_stall"] = stall
    if conflicts and stall >= 3 and not sc.get("bpr_zf_targeted"):
        # targeted fix for the survivors: shrink the mover across the conflict plane so the
        # coplanar face steps inward; that breaks the two-height ping-pong a stagger can't
        iarea = _island_area(G)
        shrink = {}
        for (a, b, pl), r in conflicts.items():
            mv = a if (_prio(G, a), -iarea[a]) > (_prio(G, b), -iarea[b]) else b
            shrink[mv] = shrink.get(mv, np.zeros(3, bool)) | (np.abs(np.asarray(r["normal"][mv])) > 0.3)
        _, _, sh = _apply({}, shrink, G, 2 * step_um, weld_um)
        sc["bpr_zf_targeted"], sc["bpr_zf_stall"], sc["bpr_zf_last"] = 1, 0, -1
        return U.report(clean=False, more=True, verified=False, targeted=sh,
                        passes=[dict(conflicts=len(conflicts), shrunk_islands=sh)],
                        seconds=round(time.time() - t0, 1), remaining=_describe(conflicts, G))
    if conflicts and stall >= 3:
        sc["bpr_zf_last"], sc["bpr_zf_stall"], sc["bpr_zf_targeted"] = -1, 0, 0
        return U.report(clean=False, more=False, verified=True, stalled=True, passes=[],
                        hidden_ignored=n_all - len(conflicts), seconds=round(time.time() - t0, 1),
                        remaining=_describe(conflicts, G))
    for p in range(max_passes):
        if not conflicts:
            break
        if passes and time.time() - t0 + 1.3 * t_scan > time_budget_s:
            more = True                          # call resolve() again to continue
            break
        moves, shrink, mc = _plan_moves(conflicts, G, step_um, gap_um)
        max_col = max(max_col, mc)
        mo, mi, sh = _apply(moves, shrink, G, gap_um, weld_um)
        passes.append(dict(conflicts=len(conflicts), moved_objects=mo, moved_islands=mi,
                           shrunk_islands=sh, colours=mc + 1))
        if time.time() - t0 + t_scan > time_budget_s:
            # no time left to verify inside this call: the next resolve() call re-scans first
            return U.report(clean=False, more=True, verified=False, passes=passes,
                            seconds=round(time.time() - t0, 1),
                            max_stagger_um=round(max_col * step_um, 2), remaining=[])
        conflicts, G, timed_out, n_all = rescan()
    if not conflicts:
        sc["bpr_zf_last"], sc["bpr_zf_stall"], sc["bpr_zf_targeted"] = -1, 0, 0
    return U.report(clean=not conflicts and not timed_out, more=more, verified=True, passes=passes,
                    hidden_ignored=n_all - len(conflicts),
                    timed_out=timed_out, seconds=round(time.time() - t0, 1), max_stagger_um=round(max_col * step_um, 2),
                    remaining=_describe(conflicts, G) if (conflicts and G) else [])


def check_camera(at_mm, dist_mm=18.0, lens=100.0, make_active=True):
    """Macro camera aimed at a reported conflict (`at_mm` from scan/resolve) for a visual check.

    Render a small preview with it; restore the hero camera afterwards (the previous scene
    camera is stored on the new camera as `bpr_prev_camera`).
    """
    sc = bpy.context.scene
    cam = bpy.data.objects.get("CAM_ZF_CHECK")
    if cam is None:
        cam = bpy.data.objects.new("CAM_ZF_CHECK", bpy.data.cameras.new("CAM_ZF_CHECK"))
        sc.collection.objects.link(cam)
    cam.data.lens = lens
    cam.data.clip_start = 0.0005
    t = Vector([x / 1000 for x in at_mm])
    k = dist_mm / 1000 / 19.7
    cam.location = t + Vector((4, -10, 16)) * k
    cam.rotation_euler = (t - cam.location).to_track_quat("-Z", "Y").to_euler()
    if make_active:
        if sc.camera and sc.camera != cam:
            cam["bpr_prev_camera"] = sc.camera.name
        sc.camera = cam
    return U.report(camera=cam.name, previous=cam.get("bpr_prev_camera"))

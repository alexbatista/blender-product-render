"""bpr_mesh: bevel safety on CAD triangulation, extent guard, shading audit and its fix loop."""
import math
import bmesh
import bpy
import bpr_mesh as ME


def _obj(name, bm):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def _rounded_box(name, fan_top=True, size=0.02, radius=0.002):
    """Box with 3-segment rounded edges (30° facets) whose large top face is triangulated as a
    sliver fan from one corner — the CAD pattern that bends the top face's normals."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(size, size * 0.7, size * 0.3), verts=bm.verts)
    bmesh.ops.bevel(bm, geom=bm.edges[:], offset=radius, segments=3, profile=0.5, affect="EDGES",
                    clamp_overlap=True)
    if fan_top:
        top = max(bm.faces, key=lambda f: (f.normal.z > 0.99) * f.calc_area())
        bmesh.ops.triangulate(bm, faces=[top], quad_method="FIXED", ngon_method="EAR_CLIP")
    return _obj(name, bm)


def test_bevel_on_triangulated_dissolves_first():
    o = _rounded_box("tri", fan_top=False)
    bm = bmesh.new(); bm.from_mesh(o.data)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.to_mesh(o.data); bm.free()
    assert ME._kind(o.data) == "cad_triangulated"
    n0 = len(o.data.polygons)
    r = ME.smooth([o], method="bevel_weighted", audit=False)
    assert "tri" in r["dissolved"], r
    assert len(o.data.polygons) < n0
    assert o.modifiers.get("BPR_Bevel") is not None
    assert ME.evaluated_extent_ratio(o) < 1.05


def test_extent_guard_removes_exploding_modifier():
    # The Windows-only arc-miter explosion cannot be reproduced on every build, so emulate the
    # failure: a modifier named BPR_Bevel that throws vertices far away.
    o = _rounded_box("boom", fan_top=False)
    d = o.modifiers.new("BPR_Bevel", "DISPLACE")
    d.strength = 1e6
    assert ME.evaluated_extent_ratio(o) > 1.5
    g = ME._guard_extent(o)
    assert g and "removed" in g["action"], g
    assert o.modifiers.get("BPR_Bevel") is None
    assert any(m.type == "WEIGHTED_NORMAL" for m in o.modifiers)
    assert ME.evaluated_extent_ratio(o) <= 1.5


def test_audit_flags_bent_flat_face_and_fix_resolves_it():
    o = _rounded_box("fan")
    ME._smooth_data(o.data, 40.0)
    a = ME.shading_audit([o])
    assert "fan" in a["failing"], a["worst"]
    f = ME.fix_shading([o])
    assert f["failing_after"] == [], f
    assert ME.evaluated_extent_ratio(o) < 1.05


def test_audit_reports_explosion():
    o = _rounded_box("ex", fan_top=False)
    ME._smooth_data(o.data, 40.0)
    o.modifiers.new("X", "DISPLACE").strength = 1e6
    a = ME.shading_audit([o])
    assert "ex" in a["failing"] and a["worst"][0]["extent_ratio"] != 1.0


def test_ensure_smooth_is_idempotent_and_skips_keep_flat():
    a = _rounded_box("a")
    b = _rounded_box("b")
    b["bpr_keep_flat"] = True
    for o in (a, b):
        o.data.shade_flat()
    r1 = ME.ensure_smooth([a, b])
    assert r1["smoothed"] == 1 and r1["shading"]["failing_after"] == [], r1
    r2 = ME.ensure_smooth([a, b])
    assert r2["smoothed"] == 0 and r2["shading"]["failing_before"] == [], r2
    assert not any(p.use_smooth for p in b.data.polygons)


def test_remesh_quad_gives_clean_quads_uvs_and_restores():
    import bpr_mesh as Mh
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.02, segments=24, ring_count=12)
    o = bpy.context.active_object
    o.name = "SOFT_KNOB"
    bpy.ops.object.modifier_add(type="TRIANGULATE")
    bpy.ops.object.modifier_apply(modifier=o.modifiers[0].name)
    before = len(o.data.polygons)
    r = Mh.remesh_quad(o, edge_mm=1.5)
    rec = r["objects"][0]
    assert rec["quadriflow"] == "ok", rec
    assert rec["quad_share"] > 0.95, rec
    assert o.data.uv_layers, "remesh_quad must unwrap"
    assert any(m.type == "SUBSURF" for m in o.modifiers)
    assert all(p.use_smooth for p in o.data.polygons)
    assert bpy.data.meshes.get("BPR_ORIG_SOFT_KNOB") is not None
    Mh.restore_mesh(o)
    assert len(o.data.polygons) == before
    assert not o.modifiers and "bpr_remeshed" not in o

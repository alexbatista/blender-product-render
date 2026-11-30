"""Inlays: bevel thickness guard, detection, seating (grow + single proud plane + host rim) and
the coplanar repairs leaving seated glyphs alone. Synthetic: a host plate with a 32-gon pocket
and a coarser 20-gon glyph (chords up to ~37 µm apart, like independent CAD tessellations),
sunk 2.3 µm, host with the case's 0.4 mm bevel."""
import math
import bmesh
import bpy
import numpy as np
import bpr_inlay as IN
import bpr_mesh as ME
import bpr_zfight as Z
import bpr_util as U

MM = 1e-3


def _cyl(name, r, z0, z1, seg):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=seg, radius1=r, radius2=r, depth=z1 - z0)
    bmesh.ops.translate(bm, vec=(0, 0, (z0 + z1) / 2), verts=bm.verts)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return me


def _scene():
    sc = bpy.context.scene
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    bmesh.ops.scale(bm, vec=(20 * MM, 20 * MM, 4 * MM), verts=bm.verts)
    me = bpy.data.meshes.new("host")
    bm.to_mesh(me)
    bm.free()
    host = bpy.data.objects.new("HOUSING_t", me)
    sc.collection.objects.link(host)
    cutter = bpy.data.objects.new("cut", _cyl("cut", 3 * MM, 1.8 * MM, 2.5 * MM, 32))
    sc.collection.objects.link(cutter)
    b = host.modifiers.new("b", "BOOLEAN")
    b.operation, b.object, b.solver = "DIFFERENCE", cutter, "EXACT"
    dg = bpy.context.evaluated_depsgraph_get()
    host.data = bpy.data.meshes.new_from_object(host.evaluated_get(dg))
    host.modifiers.remove(b)
    bpy.data.objects.remove(cutter)
    glyph = bpy.data.objects.new("INLAY_t", _cyl("glyph", 3 * MM, 1.8 * MM, 2.0 * MM, 20))
    glyph.location.z = -2.3e-6                       # sunk like the zfight-shifted glyphs
    sc.collection.objects.link(glyph)
    U.refresh()
    ME.smooth([host], method="bevel_weighted", audit=False)
    return host, glyph


def test_bevel_never_wider_than_quarter_of_thickness():
    host, glyph = _scene()
    r = ME.smooth([glyph], method="bevel_weighted", audit=False)
    bv = glyph.modifiers.get("BPR_Bevel")
    t = ME.min_thickness(glyph)
    assert abs(t - 0.2 * MM) < 0.01 * MM, t
    assert bv is None or bv.width <= 0.25 * t + 1e-9, (bv.width, t)
    assert r["thin_parts"], r


def test_detect_fix_and_verify_inlay():
    host, glyph = _scene()
    ME.smooth([glyph], method="bevel_weighted", audit=False)   # the old pipeline did this
    f = IN.find_inlays([host, glyph])
    assert [x["glyph"] for x in f["inlays"]] == ["INLAY_t"], f
    row = f["inlays"][0]
    assert row["host"] == "HOUSING_t" and abs(row["proud_um"] + 2.3) < 0.5, row
    r = IN.fix_inlays(f["inlays"])
    fx = r["fixed"][0]
    assert fx["verts_grown"] > 0 and abs(fx["front_shift_um"] - 12.3) < 0.5, fx
    assert not [m for m in glyph.modifiers if m.type in ("BEVEL", "WEIGHTED_NORMAL")]
    assert not any(p.use_smooth for p in glyph.data.polygons)
    assert bpy.data.meshes.get("glyph_ORIG_backup") is not None
    bv = host.modifiers.get("BPR_Bevel")
    assert bv.limit_method == "WEIGHT" and r["hosts"]["HOUSING_t"]["pocket_edges_unbevelled"] > 0
    rep = IN.inlay_report([glyph])
    g = rep["glyphs"][0]
    assert rep["ok"], rep
    assert abs(g["proud_um"] - IN.PROUD_UM) < 1.0 and g["ring_bad"] == 0 and g["gap_ring_bad"] == 0, g


def test_coplanar_repairs_leave_seated_inlays_alone():
    host, glyph = _scene()
    IN.fix_inlays(IN.find_inlays([host, glyph])["inlays"])
    assert glyph not in Z._targets([host, glyph])
    before = glyph.matrix_world.translation.copy()
    import bpr_import
    bpr_import.separate_coplanar([host, glyph])
    assert (glyph.matrix_world.translation - before).length == 0
    # re-running smooth on the host must not round the pocket rims again
    ME.smooth([host], method="bevel_weighted", audit=False)
    assert host.modifiers["BPR_Bevel"].limit_method == "WEIGHT"
    assert IN.inlay_report([glyph])["ok"]

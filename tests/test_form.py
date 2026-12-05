"""form_check: the light describes form (terminator/modelling, plane steps, contact shadow) —
the measurable part of references/light-principles.md."""
import os
import tempfile
import bmesh
import bpy
import bpr_camera as C
import bpr_render as R
import bpr_studio as S
import bpr_util as U


def _scene():
    sc = bpy.context.scene
    coll = bpy.data.collections.new("PRODUCT")
    sc.collection.children.link(coll)
    m, nt, out = U.new_material("white_abs")
    b = U.principled(nt, (0, 0), **{"Base Color": (0.8, 0.8, 0.8, 1), "Roughness": 0.5})
    U.link(nt, b, 0, out, "Surface")
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=24, radius=0.05)
    me = bpy.data.meshes.new("ball"); bm.to_mesh(me); bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ball = bpy.data.objects.new("BALL", me); ball.location = (0, 0, 0.05); coll.objects.link(ball)
    bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0)
    me = bpy.data.meshes.new("box"); bm.to_mesh(me); bm.free()
    box = bpy.data.objects.new("BOX", me); box.scale = (0.06, 0.06, 0.06); box.location = (0.09, 0.02, 0.03)
    coll.objects.link(box)
    ball.data.materials.append(m); box.data.materials.append(m)
    U.refresh()
    C.create("hero_34")
    sc.render.resolution_percentage = 20
    S.build("soft_highkey", theme="light", rim_refine="never")
    return sc


def _check(sc, tag):
    path = os.path.join(tempfile.gettempdir(), f"_bpr_test_form_{tag}.png")
    return R.form_check(path, scene=sc, scale=100, samples=16, max_samples=1500)


def test_form_default_studio_passes_and_writes_grey():
    sc = _scene()
    r = _check(sc, "base")
    c = r["checks"]
    assert c["modelling"]["ok"] is True, c["modelling"]
    assert c["planes"]["ok"] is not False, c["planes"]
    assert c["contact"].get("ok") is True, c["contact"]
    assert r["ok"] is True, r["hints"]
    assert os.path.exists(r["grey"])


def test_form_strong_fill_fails_modelling_with_fill_hint():
    sc = _scene()
    S.scale_lights(6.0, "fill")
    r = _check(sc, "fill")
    assert r["checks"]["modelling"]["ok"] is False, r["checks"]["modelling"]
    assert r["ok"] is False
    assert any("fill" in h for h in r["hints"]), r["hints"]


def test_form_floating_product_skips_contact():
    sc = _scene()
    for o in U.product_objects(sc):
        o.location.z += 0.04
    U.refresh()
    r = _check(sc, "lift")
    assert "skipped" in r["checks"]["contact"], r["checks"]["contact"]


def test_form_reads_existing_view_without_rendering():
    sc = _scene()
    base = os.path.join(tempfile.gettempdir(), "_bpr_test_form_reuse.png")
    R.form_check(base, scene=sc, scale=100, samples=16, max_samples=800, grey=False)
    n0 = bpy.data.images["Render Result"].render_slots.active_index if "Render Result" in bpy.data.images else None
    r = R.form_check(base, scene=sc, render=False, max_samples=800)
    assert r["view"] == base and r["checks"]["modelling"]["value"] is not None
    assert n0 is None or bpy.data.images["Render Result"].render_slots.active_index == n0

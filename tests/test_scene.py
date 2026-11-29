"""bpr_scene.new_shot(copy_from=...): only product collections are linked, the source scene is
evaluated in its own context, view-layer states are copied, and the product size is checked."""
import bmesh
import bpy
import bpr_scene as SC
import bpr_util as U


def _box(name, coll, size=0.1, loc=(0, 0, 0)):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    o.location = loc
    coll.objects.link(o)
    return o


def _source():
    src = bpy.data.scenes.new("SRC_open")
    case = bpy.data.collections.new("CASE_t")
    src.collection.children.link(case)
    _box("body_t", case, 0.1)
    back = bpy.data.collections.new("CASE_BACK_t")
    case.children.link(back)
    _box("back_t", back, 0.1, (0, 0, 0.06))
    camc = bpy.data.collections.new("CAM_SRC_open")
    src.collection.children.link(camc)
    cam = bpy.data.objects.new("CAM_SRC_open", bpy.data.cameras.new("CAM_SRC_open"))
    cam.location = (683.0, 0, 0)                      # a stray camera far away
    camc.objects.link(cam)
    src.camera = cam
    rig = bpy.data.collections.new("RIG_SRC_open")
    src.collection.children.link(rig)
    _box("cyc_SRC_open", rig, 4.0)                    # backdrop: 4 m, must not be product
    lc = src.view_layers[0].layer_collection
    if lc is None:
        U.depsgraph_for(src)
        lc = src.view_layers[0].layer_collection
    lc.children["CASE_t"].children["CASE_BACK_t"].exclude = True
    return src


def test_new_shot_copy_from_links_only_product_and_keeps_states():
    src = _source()
    window = bpy.context.scene                        # checked scene != window scene
    assert window != src
    r = SC.new_shot("copy_t", copy_from=src.name, shot="hero_34")
    sc = bpy.data.scenes[r["scene"]]
    assert r["linked_collections"] == ["CASE_t"], r["linked_collections"]
    assert sc.view_layers[0].layer_collection.children["CASE_t"].children["CASE_BACK_t"].exclude
    assert {o.name for o in U.product_objects(sc)} == {"body_t"}
    assert 90 < r["product_size_mm"] < 110, r["product_size_mm"]
    d = (sc.camera.location).length
    assert d < 5.0, f"camera placed {d:.1f} m away"
    assert all(c.get("bpr_role") == "setup" for c in sc.collection.children if c.name != "CASE_t")


def test_new_shot_refuses_implausible_product():
    src = _source()
    stray = bpy.data.collections.new("Props_t")       # unrecognised collection with a huge part
    src.collection.children.link(stray)
    _box("ground_t", stray, 0.01, (900.0, 0, 0))
    n = len(bpy.data.scenes)
    try:
        SC.new_shot("bad_t", copy_from=src.name)
        raise AssertionError("accepted a product spanning 900 m")
    except RuntimeError as e:
        assert "implausible" in str(e)
    assert len(bpy.data.scenes) == n                  # nothing left behind

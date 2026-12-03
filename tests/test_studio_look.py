"""Studio look from photographed references: backdrop shapers (BG_side gradient opposite the
key on light presets, BG_pool on dark ones, charcoal not black), metal-only reflection cards,
detail crops and frame/elevation rules for new shots."""
import bmesh
import bpy
from mathutils import Vector
import bpr_camera as C
import bpr_scene as SC
import bpr_studio as S
import bpr_util as U


def _box(name, coll, size=(0.15, 0.10, 0.012), loc=(0, 0, 0.006), mat=None):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    o.scale = size
    o.location = loc
    coll.objects.link(o)
    if mat:
        o.data.materials.append(mat)
    return o


def _mat(name, family=None, metallic=0.0):
    m, nt, out = U.new_material(name)
    b = U.principled(nt, (0, 0), **{"Metallic": metallic})
    U.link(nt, b, 0, out, "Surface")
    if family:
        m["bpr_family"] = family
    return m


def _board():
    """Flat board + plastic body + small metal pad + large shield, in a product collection."""
    sc = bpy.context.scene
    coll = bpy.data.collections.new("PCB_look")
    sc.collection.children.link(coll)
    board = _box("BOARD", coll, mat=_mat("mask"))
    body = _box("BODY", coll, (0.01, 0.01, 0.004), (0.03, 0.02, 0.014), _mat("plastic", "plastic:satin"))
    pad = _box("PAD", coll, (0.004, 0.004, 0.001), (-0.03, 0.02, 0.0125), _mat("tin", "metal:tin:matte", 1.0))
    shield = _box("SHIELD", coll, (0.04, 0.04, 0.003), (0.0, -0.02, 0.0135), _mat("nickel", "metal:nickel:satin", 1.0))
    mixed = _box("MIXED", coll, (0.006, 0.003, 0.002), (0.05, -0.03, 0.013), _mat("res_body", "plastic:satin"))
    _box("COPPER", coll, (0.14, 0.09, 0.0005), (0, 0, 0.0121), _mat("copper", "pcb_copper", 1.0))
    mixed.data.materials.append(bpy.data.materials["tin"])
    U.refresh()
    return sc, board, body, pad, shield, mixed


def _lum(rgb):
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def test_dark_preset_is_charcoal_with_pool_linked_to_backdrop():
    sc, *_ = _board()
    C.create("hero_34")
    S.build("pcb_hero", theme="dark", rim_refine="never")
    rig = bpy.data.collections[S.rig_name()]
    pool = [o for o in rig.objects if o.get("bpr_role") == "bg_pool"]
    assert len(pool) == 1, [o.name for o in rig.objects]
    pool = pool[0]
    cyc = next(o for o in rig.objects if o.name.startswith("STUDIO_cyc"))
    recv = pool.light_linking.receiver_collection
    assert recv is not None and set(recv.objects) == {cyc}
    assert not pool.visible_camera
    # straight down, above the product and shifted toward the wall (away from the camera)
    c = U.bbox_info(U.product_objects())["center"]
    assert pool.location.z > c.z + 0.2
    cam_dir = (sc.camera.location - c); cam_dir.z = 0
    off = pool.location - c; off.z = 0
    assert off.dot(cam_dir) < 0, "pool should sit toward the back wall"
    col = cyc.active_material.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value
    assert _lum(col) > 0.012, f"dark sweep albedo {tuple(col)} renders as flat black"


def test_light_preset_side_wash_opposite_key():
    sc, *_ = _board()
    C.create("high_34")
    S.build("pcb_clean", theme="light", rim_refine="never")
    rig = bpy.data.collections[S.rig_name()]
    side = next(o for o in rig.objects if o.get("bpr_role") == "bg_side")
    key = next(o for o in rig.objects if o.get("bpr_role") == "key")
    c = U.bbox_info(U.product_objects())["center"]
    right, fwd = S._camera_basis(sc.camera, c)
    ks = (key.location - c).dot(right)
    ss = (side.location - c).dot(right)
    assert ks * ss < 0, f"key {ks:.3f} and side wash {ss:.3f} on the same side"
    assert (side.location - c).dot(fwd) > 0, "side wash should sit behind the product"
    assert set(side.light_linking.receiver_collection.objects) == {
        next(o for o in rig.objects if o.name.startswith("STUDIO_cyc"))}
    # mirrored rig: the wash follows the key to the other side
    S.build("pcb_clean", theme="light", rim_refine="never", mirror=True)
    rig = bpy.data.collections[S.rig_name()]
    side = next(o for o in rig.objects if o.get("bpr_role") == "bg_side")
    key = next(o for o in rig.objects if o.get("bpr_role") == "key")
    assert (key.location - c).dot(right) * (side.location - c).dot(right) < 0


def test_metal_cards_top_view_split_small_and_large_and_skip_mixed():
    sc, board, body, pad, shield, mixed = _board()
    C.create("top_down", projection="orthographic")
    rep = S.build("pcb_clean", theme="light", rim_refine="never")
    m = rep["metal_cards"]
    assert m["mode"] == "top-down", m
    rig = bpy.data.collections[S.rig_name()]
    cards = {o.name: o for o in rig.objects if o.get("bpr_role") == "metal_card"}
    assert set(cards) == {"METAL_card", "METAL_card_large"}, set(cards)
    small = set(cards["METAL_card"].light_linking.receiver_collection.objects)
    large = set(cards["METAL_card_large"].light_linking.receiver_collection.objects)
    assert small == {pad}, small
    assert large == {shield}, large
    assert all(not o.visible_camera for o in cards.values())
    c = U.bbox_info(U.product_objects())["center"]
    assert cards["METAL_card"].location.z > c.z
    # the large-part card is offset so shields show a gradient, not a uniform sheet
    off = cards["METAL_card_large"].location - c; off.z = 0
    assert off.length > 0.02


def test_metal_cards_angled_view_strip_in_mirror_direction():
    sc, board, body, pad, shield, mixed = _board()
    C.create("hero_34")
    S.build("pcb_hero", theme="dark", rim_refine="never")
    rig = bpy.data.collections[S.rig_name()]
    cards = [o for o in rig.objects if o.get("bpr_role") == "metal_card"]
    assert len(cards) == 1
    card = cards[0]
    assert set(card.light_linking.receiver_collection.objects) == {pad, shield}
    c = U.bbox_info(U.product_objects())["center"]
    to_cam = sc.camera.location - c; to_cam.z = 0
    off = card.location - c
    assert off.z > 0 and Vector((off.x, off.y, 0)).dot(to_cam) < 0, "strip must sit opposite the camera"
    assert card.data.size_y < 0.5 * card.data.size, "strip, not a full card"
    # no metal, no cards
    for o in (pad, shield, mixed):
        bpy.data.objects.remove(o, do_unlink=True)
    rep = S.add_metal_cards()
    assert rep["cards"] == [] and "no all-metal" in rep["why"]


def test_hero_low_lifts_flat_product_and_detail_crops_shift():
    _board()
    r = C.create("hero_low")
    assert r["el"] >= C.FLAT_LOW_EL, r["el"]
    r = C.create("hero_low", el=6)
    assert r["el"] == 6                                   # an explicit elevation is kept
    C.create("crop_edge", focus="SHIELD")
    cam = bpy.context.scene.camera
    sx, sy = C.CROP_SHIFT["crop_edge"]
    assert abs(cam.data.shift_x - sx) < 1e-4 and abs(cam.data.shift_y - sy) < 1e-4
    assert cam.data.dof.use_dof and cam.data.dof.focus_object is not None
    fe = cam.data.dof.focus_object.location
    sc_ = U.bbox_info([bpy.data.objects["SHIELD"]])["center"]
    assert (fe - sc_).length < 1e-4, "focus must sit on the feature"


def test_new_shot_keeps_source_aspect():
    sc, *_ = _board()
    sc.render.resolution_x, sc.render.resolution_y = 1800, 1200
    C.create("high_34", aspect="3:2")
    S.build("pcb_clean", theme="light", rim_refine="never")
    r = SC.new_shot("iso_t", shot="iso", projection="orthographic", copy_from=sc.name)
    new = bpy.data.scenes[r["scene"]]
    assert abs(new.render.resolution_x / new.render.resolution_y - 1.5) < 0.01, \
        (new.render.resolution_x, new.render.resolution_y)

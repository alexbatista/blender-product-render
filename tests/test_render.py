"""bpr_render.exposure_check: bands read from the False Color image, product region from a
mask render, correct scene evaluation when the checked scene is not the window scene."""
import math
import os
import tempfile
import bpy
import bpr_render as R
import bpr_util as U

TMP = tempfile.gettempdir()


def _emitter(name, ev, x, coll):
    me = bpy.data.meshes.new(name)
    s = 0.5
    me.from_pydata([(x - s, -s, 0), (x + s, -s, 0), (x + s, s, 0), (x - s, s, 0)], [], [(0, 1, 2, 3)])
    o = bpy.data.objects.new(name, me)
    coll.objects.link(o)
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 0.18 * 2.0 ** ev
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(em.outputs[0], out.inputs[0])
    me.materials.append(mat)
    return o


def _scene(name, ev_left, ev_right, exposure=0.0):
    """Two emitting squares side by side (the 'product') on a black world, ortho camera
    framing them in the left 2/3 of a 3:1 frame: product = 2/3 of the pixels, half each."""
    sc = bpy.data.scenes.new(name)
    prod = bpy.data.collections.new(f"PRODUCT_{name}")
    sc.collection.children.link(prod)
    _emitter(f"L_{name}", ev_left, -0.5, prod)
    _emitter(f"R_{name}", ev_right, 0.5, prod)
    rig = bpy.data.collections.new(f"RIG_{name}")          # must never count as product
    sc.collection.children.link(rig)
    cd = bpy.data.cameras.new(f"CAM_{name}")
    cd.type, cd.ortho_scale = "ORTHO", 3.0
    cam = bpy.data.objects.new(f"CAM_{name}", cd)
    cam.location = (0.5, 0, 5)
    rig.objects.link(cam)
    far = _emitter(f"cyc_{name}", 0.0, 600.0, rig)          # a far-away rig object
    far.scale = (50, 50, 1)
    sc.camera = cam
    sc.world = bpy.data.worlds.new(name)
    sc.world.color = (0, 0, 0)
    sc.world.use_nodes = True
    bg = next((n for n in sc.world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs["Strength"].default_value = 0.0
    r = sc.render
    r.engine = "CYCLES"
    r.resolution_x, r.resolution_y, r.resolution_percentage = 150, 50, 100
    r.filter_size = 0.01
    sc.cycles.samples = 2
    sc.cycles.use_denoising = False
    sc.cycles.device = "CPU"
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.exposure = exposure
    return sc


def test_palette_has_eleven_distinct_bands():
    p = R.fc_palette(refresh=True)
    assert len(p) == 11 and len(set(p)) == 11, p
    assert p[0] == (0, 0, 0) and p[-1] == (255, 255, 255)


def test_bands_match_known_exposure_and_include_scene_exposure():
    main = bpy.context.scene                       # window/context scene stays a different one
    sc = _scene("T1", ev_left=5.2, ev_right=0.0)
    r = R.exposure_check(os.path.join(TMP, "_bpr_t1.png"), scale=100, samples=2, scene=sc)
    assert bpy.context.scene == main
    assert r["mask"] == "render", r["mask"]
    assert abs(r["product_px_share"] - 2 / 3) < 0.02, r["product_px_share"]
    assert abs(r["product"]["red"] - 0.5) < 0.02 and abs(r["product"]["grey"] - 0.5) < 0.02, r["product"]
    assert r["background"]["black"] > 0.98, r["background"]
    assert r["product_thirds"]["left"]["red"] > 0.95 and r["product_thirds"]["right"]["grey"] > 0.95
    # +2 EV of scene exposure moves the grey square two bands up (grey -> lime -> yellow)
    sc.view_settings.exposure = 2.0
    r2 = R.exposure_check(os.path.join(TMP, "_bpr_t2.png"), scale=100, samples=2, scene=sc)
    assert r2["product"]["yellow"] > 0.45, r2["product"]


def test_reported_shares_equal_pixel_count_of_written_image():
    sc = _scene("T3", ev_left=6.5, ev_right=-3.0)
    path = os.path.join(TMP, "_bpr_t3.png")
    r = R.exposure_check(path, scale=100, samples=2, scene=sc)
    import numpy as np
    rgb = R._load_rgb8(path).astype(int)
    # independent count: pixels within +-3 per channel of the palette colour (8-bit dither)
    white = (np.abs(rgb - 255) <= 3).all(-1).mean()
    cyan = (np.abs(rgb - np.array([0, 255, 255])) <= 3).all(-1).mean()
    assert abs(r["frame"]["white"] - white) < 0.005 and abs(r["frame"]["cyan"] - cyan) < 0.005, (r["frame"], white, cyan)


def test_product_objects_skip_rig_and_excluded_collections():
    sc = _scene("T4", 0, 0)
    names = {o.name for o in U.product_objects(sc)}
    assert names == {"L_T4", "R_T4"}, names
    lc = sc.view_layers[0].layer_collection.children["PRODUCT_T4"]
    lc.exclude = True
    assert U.product_objects(sc) == []


def test_bbox_rejects_exploded_geometry_and_checks_size():
    sc = _scene("T5", 0, 0)
    o = bpy.data.objects["L_T5"]
    o.modifiers.new("X", "DISPLACE").strength = 1e7
    info = U.bbox_info(U.product_objects(sc), sc)
    assert "L_T5" in info["rejected"] and info["max_dim"] < 3, info
    big = {"max_dim": 683.0}
    try:
        U.check_product_size(big)
        raise AssertionError("683 m product accepted")
    except RuntimeError:
        pass

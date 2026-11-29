"""bpr_studio camera-aware rims: variants, drivers on camera type, receiver sets that work when
the product is a collection instance (instancer must not be in any receiver set)."""
import os
import tempfile
import bpy
import numpy as np
import bpr_studio as S
import bpr_render as R


def _plane(name, coll, x, z=0.0, s=0.5):
    me = bpy.data.meshes.new(name)
    me.from_pydata([(x - s, -s, z), (x + s, -s, z), (x + s, s, z), (x - s, s, z)], [], [(0, 1, 2, 3)])
    o = bpy.data.objects.new(name, me)
    coll.objects.link(o)
    return o


def _scene(instanced=True):
    sc = bpy.context.scene
    src = bpy.data.collections.new("PCB_t")
    mask = _plane("MASK_T", src, -0.6)
    _plane("SHIELD", src, 0.6)
    if instanced:
        inst = bpy.data.objects.new("PCBO_t", None)
        inst.instance_type, inst.instance_collection = "COLLECTION", src
        sc.collection.objects.link(inst)
    else:
        sc.collection.children.link(src)
    rig = bpy.data.collections.new(S.rig_name(sc))
    sc.collection.children.link(rig)
    cyc = _plane("STUDIO_cyc", rig, 0, -0.01, 3.0)
    ld = bpy.data.lights.new("RIM_strip", "AREA")
    ld.energy, ld.size = 60, 1.0
    rim = bpy.data.objects.new("RIM_strip", ld)
    rim.location = (0, 0, 2)
    rim["bpr_role"] = "rim"
    rig.objects.link(rim)
    cam = bpy.data.objects.new("CAM_t", bpy.data.cameras.new("CAM_t"))
    cam.location = (0, 0, 6)
    cam.data.lens = 80
    sc.collection.objects.link(cam)
    sc.camera = cam
    sc.world = bpy.data.worlds.new("w")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0
    r = sc.render
    r.engine = "CYCLES"
    r.resolution_x, r.resolution_y = 120, 40
    sc.cycles.samples, sc.cycles.device, sc.cycles.use_denoising = 8, "CPU", False
    return sc, cyc, mask


def _render(sc, name):
    path = os.path.join(tempfile.gettempdir(), name)
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    return R._load_rgb8(path).astype(float).mean(-1)


def test_rim_variants_switch_with_camera_type():
    sc, cyc, mask = _scene()
    rep = S.setup_rims(sc, backdrop=cyc)
    names = {o.name for o in bpy.data.collections[S.rig_name(sc)].objects if o.get("bpr_role") == "rim"}
    shot = sc.name
    assert names == {f"{shot}_RIM_ortho", f"{shot}_RIM_persp"}, names
    assert "MASK_T" in rep["rims"][0]["persp_excludes"]
    st = {d["camera"]: d for d in S.rim_status(sc)}
    assert st["ORTHO"]["hide_render"] and not st["PERSP"]["hide_render"]
    sc.camera.data.type = "ORTHO"
    st = {d["camera"]: d for d in S.rim_status(sc)}
    assert not st["ORTHO"]["hide_render"] and st["PERSP"]["hide_render"] and st["PERSP"]["hide_viewport"]
    # the driver reads scene.camera: a swapped-in camera is followed too
    cam2 = bpy.data.objects.new("CAM_2", bpy.data.cameras.new("CAM_2"))
    sc.collection.objects.link(cam2)
    sc.camera = cam2                                 # PERSP by default
    st = {d["camera"]: d for d in S.rim_status(sc)}
    assert st["ORTHO"]["hide_render"] and not st["PERSP"]["hide_render"]


def test_persp_rim_skips_mask_inside_collection_instance():
    sc, cyc, mask = _scene(instanced=True)
    S.setup_rims(sc, backdrop=cyc)
    img = _render(sc, "_bpr_rim_inst.png")           # PERSP camera: only the persp rim renders
    left, right, bg = img[20, 25], img[20, 95], img[3, 60]
    assert left < 5 and right > 60 and bg < 5, (left, right, bg)


def test_include_set_with_member_of_instance_lights_only_that_member():
    sc, cyc, mask = _scene(instanced=True)
    S.setup_rims(sc, backdrop=cyc)
    p = bpy.data.objects[f"{sc.name}_RIM_persp"]
    p.light_linking.receiver_collection = S.link_set("PL_t_alt", [bpy.data.objects["SHIELD"]], "INCLUDE")
    img = _render(sc, "_bpr_rim_alt.png")
    assert img[20, 25] < 5 and img[20, 95] > 60, (img[20, 25], img[20, 95])


def test_veil_check_flags_one_sided_wash():
    h, w = 60, 300
    rgb = np.zeros((h, w, 3))
    rgb[..., 1] = 0.55                               # solder-mask green
    rgb[..., 0] = rgb[..., 2] = 0.15
    rgb[:, 200:] = rgb[:, 200:] * 0.5 + 0.35          # washed, desaturated right third
    path = os.path.join(tempfile.gettempdir(), "_bpr_veil.png")
    im = bpy.data.images.new("veil", w, h)
    im.pixels.foreach_set(np.concatenate([rgb[::-1], np.ones((h, w, 1))], -1).astype(np.float32).ravel())
    im.filepath_raw, im.file_format = path, "PNG"
    im.save()
    v = S.veil_check(path)
    assert not v["pass"] and v["brighter_side"] == "right", v
    rgb[:, 200:] = rgb[:, :100][:, :100]
    im.pixels.foreach_set(np.concatenate([rgb[::-1], np.ones((h, w, 1))], -1).astype(np.float32).ravel())
    im.save()
    assert S.veil_check(path)["pass"]

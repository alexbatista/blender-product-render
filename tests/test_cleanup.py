"""bpr_cleanup.clean_slate: the file's own cameras/lights/light cards go, the skill's stay, and
the scene's world, film and render settings are reset; bpr_render queue guard."""
import bpy
import bpr_cleanup as CL
import bpr_render as R


def _mesh(name, faces, coll, emissive=False):
    me = bpy.data.meshes.new(name)
    if faces == 1:
        me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
    else:
        import bmesh
        bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0); bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new(name, me); coll.objects.link(o)
    if emissive:
        m = bpy.data.materials.new(name); m.use_nodes = True
        nt = m.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        em = nt.nodes.new("ShaderNodeEmission"); out = nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(em.outputs[0], out.inputs[0])
        me.materials.append(m)
    return o


def test_clean_slate_removes_user_setup_keeps_skill():
    sc = bpy.context.scene
    coll = sc.collection
    _mesh("Board", 6, coll)
    led = _mesh("LED_body", 6, coll, emissive=True)          # product LED: closed body, kept
    _mesh("Softbox_plane", 1, coll, emissive=True)            # light card: removed
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera")); coll.objects.link(cam)
    sc.camera = cam
    lamp = bpy.data.objects.new("Spot", bpy.data.lights.new("Spot", "SPOT")); coll.objects.link(lamp)
    rig = bpy.data.collections.new("STUDIO_RIG_x"); coll.children.link(rig)
    key = bpy.data.objects.new("KEY_softbox", bpy.data.lights.new("KEY_softbox", "AREA")); rig.objects.link(key)
    key["bpr_role"] = "key"
    sc.render.film_transparent = True
    sc.cycles.samples = 25000
    sc.cycles.caustics_reflective = True
    sc.world = bpy.data.worlds.new("UserWorld")
    dry = CL.clean_slate(dry_run=True)
    assert [c["name"] for c in dry["cameras"]] == ["Camera"], dry
    assert "Camera" in bpy.data.objects, "dry run must not remove anything"
    r = CL.clean_slate()
    names = set(bpy.data.objects.keys())
    assert "Camera" not in names and "Spot" not in names and "Softbox_plane" not in names, names
    assert "KEY_softbox" in names and "LED_body" in names and "Board" in names, names
    assert not sc.render.film_transparent
    assert sc.cycles.samples <= 1024 and not sc.cycles.caustics_reflective
    assert sc.world and sc.world.name.startswith("STUDIO_world"), sc.world
    assert sc.view_settings.view_transform == "AgX"
    assert r["removed"] == 3, r


def test_clean_slate_keep_cameras():
    sc = bpy.context.scene
    cam = bpy.data.objects.new("MyCam", bpy.data.cameras.new("MyCam")); sc.collection.objects.link(cam)
    CL.clean_slate(keep_cameras=True)
    assert "MyCam" in bpy.data.objects


def test_render_shots_needs_confirmation_and_queues_by_default():
    r = R.render_shots(bpy.app.tempdir or ".", confirmed=False)
    assert r.get("blocked"), r

    class _Busy:
        def poll(self):
            return None
    R._JOBS.append({"proc": _Busy(), "job": {"pid": -1}})
    try:
        r = R.render_shots(bpy.app.tempdir or ".", confirmed=True)
        assert r.get("blocked") and "running" in r, r
        b = R.background("x_####.png", confirmed=True)
        assert b.get("blocked"), b
    finally:
        R._JOBS.pop()

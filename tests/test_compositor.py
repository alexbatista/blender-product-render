"""bpr_compositor: per-scene finishing graph, LED glow from the Emission pass only, doc look for
documentation cameras, removal, and exposure_check measuring without the compositor."""
import os
import tempfile
import bpy
import bmesh
from mathutils import Matrix

import bpr_compositor as CP
import bpr_materials as M


def _box(name, c, s, mat):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Translation(c) @ Matrix.Diagonal((*s, 1)))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    o.data.materials.append(mat)
    bpy.context.scene.collection.objects.link(o)
    return o


def _scene(led=True):
    import bpr_normalize as N
    _box("Case", (0, 0, 0.01), (0.08, 0.05, 0.02), M.plastic("case", "#1A1A1A", finish="vdi30"))
    if led:
        _box("LED", (0, -0.02, 0.0205), (0.003, 0.003, 0.0015),
             M.translucent_plastic("led", "#20FF40", frost=0.2, led_color="#20FF40", led_strength=25.0, bevel_mm=0.0))
    N.run(kind="product")


def _types(sc):
    return sorted(n.bl_idname for n in sc.compositing_node_group.nodes)


def test_led_glow_uses_emission_pass_and_looks_follow_camera():
    import bpr_camera as C
    _scene()
    sc = bpy.context.scene
    C.create("hero_34")
    r = CP.setup()
    assert r["look"] == "clean" and r["emissive_materials"] == ["led"], r
    nt = sc.compositing_node_group
    assert nt.name == "BPR_COMP" and sc.render.use_compositing and sc.view_layers[0].use_pass_emit
    glare = [n for n in nt.nodes if n.bl_idname == "CompositorNodeGlare"]
    assert len(glare) == 1 and glare[0].inputs["Image"].links[0].from_socket.name == "Emission"
    assert "CompositorNodeEllipseMask" in _types(sc)            # vignette on hero shots
    C.create("top_down")                                         # documentation view
    r = CP.setup()
    assert r["look"] == "doc" and r["documentation_view"], r
    assert "CompositorNodeEllipseMask" not in _types(sc) and "CompositorNodeFilter" not in _types(sc)
    r = CP.setup(look="vivid", led_glare="star")
    assert sum(n.bl_idname == "CompositorNodeGlare" for n in sc.compositing_node_group.nodes) == 3, _types(sc)
    CP.remove()
    assert sc.compositing_node_group is None and "BPR_COMP" not in bpy.data.node_groups


def test_no_emissive_no_glow_and_render_runs():
    import bpr_camera as C
    _scene(led=False)
    sc = bpy.context.scene
    C.create("hero_34")
    r = CP.setup()
    assert not r["emissive_materials"] and "note" in r
    assert not any(n.bl_idname == "CompositorNodeGlare" for n in sc.compositing_node_group.nodes)
    sc.world = bpy.data.worlds.new("w")                # grey world: a black frame hides the vignette
    sc.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 1.0
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.render.resolution_x, sc.render.resolution_y = 64, 48
    d = tempfile.mkdtemp()
    c = CP.compare(os.path.join(d, "cmp.png"), scale=100, samples=2)
    assert os.path.exists(c["sheet"]) and c["mean_abs_change"] > 0, c   # vignette changed the frame
    assert sc.render.use_compositing


def test_each_shot_scene_has_its_own_graph():
    import bpr_camera as C
    import bpr_scene as SC
    import bpr_studio as S
    _scene()
    C.create("hero_34")
    S.build("soft_highkey", rim_refine=None)
    SC.new_shot("iso", shot="iso", projection="orthographic", studio_kw={"rim_refine": None})
    r = CP.setup_all()
    groups = {row["group"] for row in r["scenes"]}
    looks = {row["look"] for row in r["scenes"]}
    assert "BPR_COMP_iso" in groups and "doc" in looks, r

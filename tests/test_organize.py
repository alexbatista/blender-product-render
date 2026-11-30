"""bpr_organize on a synthetic raw import (Altium-style names, no structure), plus the
background theme and the camera DOF policy.

The board is a 4-layer stack of three Core slabs with copper on the outer faces and in one
slab gap; parts are built the way Altium exports them (one object per body, one material
each, terminations/pins as one object with several shells)."""
import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector

import bpr_organize as ORG

MM = 1e-3


def _mat(name, rgb, metallic=0.0, alpha=1.0, transmission=0.0):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = (*rgb, 1)
    p.inputs["Metallic"].default_value = metallic
    p.inputs["Alpha"].default_value = alpha
    p.inputs["Transmission Weight"].default_value = transmission
    m.diffuse_color = (*rgb, 1)
    return m


def _boxes(name, coll, boxes, mat):
    """One object made of axis-aligned boxes (centre, size) in mm: several boxes = several shells."""
    bm = bmesh.new()
    for c, s in boxes:
        m = Matrix.Translation(Vector(c) * MM) @ Matrix.Diagonal((*(Vector(s) * MM), 1))
        bmesh.ops.create_cube(bm, size=1.0, matrix=m)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    o.data.materials.append(mat)
    coll.objects.link(o)
    return o


def _cylinder(name, coll, parts, mat):
    """Coaxial cylinders along X (centre x, radius, length) in mm, one object: a screw."""
    bm = bmesh.new()
    for x, r, ln, y, z in parts:
        m = Matrix.Translation(Vector((x, y, z)) * MM) @ Matrix.Rotation(np.pi / 2, 4, "Y")
        bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=r * MM, radius2=r * MM,
                              depth=ln * MM, matrix=m)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    o.data.materials.append(mat)
    coll.objects.link(o)
    return o


def _board():
    pcb = bpy.data.collections.new("MainBoard")
    bpy.context.scene.collection.children.link(pcb)
    core = _mat("core", (0.1, 0.1, 0.1), alpha=0.5)
    cu = _mat("copper", (0.76, 0.66, 0.14))
    mask = _mat("solder", (0.0, 0.3, 0.1))
    silk = _mat("silk", (1, 1, 1))
    tin = _mat("mat_32", (0.9, 0.92, 0.93))
    tan = _mat("mat_33", (0.67, 0.45, 0.29))
    dark = _mat("mat_20", (0.25, 0.25, 0.25))
    # 1.6 mm stack: slabs 0.6..0.8, -0.5..0.5, -0.8..-0.6 (mm); inner copper in the gaps
    _boxes("Core", pcb, [((0, 0, 0.7), (40, 30, 0.2))], core)
    _boxes("Core", pcb, [((0, 0, 0), (40, 30, 1.0))], core)
    _boxes("Core", pcb, [((0, 0, -0.7), (40, 30, 0.2))], core)
    _boxes("Solder_Top", pcb, [((0, 0, 0.88), (40, 30, 0.001))], mask)
    _boxes("Solder_Bottom", pcb, [((0, 0, -0.88), (40, 30, 0.001))], mask)
    _boxes("Track", pcb, [((-10, 5, 0.835), (8, 0.2, 0.035))], cu)
    _boxes("Track", pcb, [((-10, -5, -0.835), (8, 0.2, 0.035))], cu)
    _boxes("PolyRegion", pcb, [((5, 5, 0.55), (10, 10, 0.035))], cu)          # inner plane, L2
    _boxes("Via", pcb, [((12, 12, 0), (0.4, 0.4, 1.7))], cu)
    _boxes("Pad", pcb, [((0, 10, 0.86), (0.6, 0.6, 0.035))], cu)
    _boxes("Silk", pcb, [((-15, -12, 0.9), (5, 0.15, 0.001))], silk)
    _boxes("Silk", pcb, [((-15, -12, -0.9), (5, 0.15, 0.001))], silk)
    # 0402 MLCC (0.5 mm tall) and 0402 resistor (0.35 mm): body + both terminations in one object
    top = 0.9
    _boxes("ComponentBody", pcb, [((0, 0, top + 0.25), (0.6, 0.5, 0.5))], tan)
    _boxes("ComponentBody", pcb, [((-0.4, 0, top + 0.25), (0.2, 0.5, 0.5)),
                                  ((0.4, 0, top + 0.25), (0.2, 0.5, 0.5))], tin)
    _boxes("ComponentBody", pcb, [((4, 0, top + 0.175), (0.6, 0.5, 0.35))], dark)
    _boxes("ComponentBody", pcb, [((3.6, 0, top + 0.175), (0.2, 0.5, 0.35)),
                                  ((4.4, 0, top + 0.175), (0.2, 0.5, 0.35))], tin)
    # 1x3 pin header: housing + three pins (one object, three shells, 2.54 mm pitch)
    _boxes("ComponentBody", pcb, [((-10, -10, top + 1.25), (7.62, 2.5, 2.5))], _mat("Plastic black Conn", (0.085,) * 3))
    _boxes("ComponentBody", pcb, [((-10 + k * 2.54, -10, top + 3.0), (0.64, 0.64, 8.0)) for k in (-1, 0, 1)],
           _mat("Metalic Connector", (0.72,) * 3, metallic=1.0))
    return pcb


def _enclosure():
    case = bpy.data.collections.new("Case")
    bpy.context.scene.collection.children.link(case)
    white = _mat("ABS_(White)", (0.96, 0.96, 0.95))
    clear = _mat("LED Diffuser", (0.9, 0.9, 0.9), transmission=0.9)
    steel = _mat("Steel_-_Satin", (0.7, 0.7, 0.7), metallic=1.0)
    ink = _mat("Paint_Black", (0.02, 0.02, 0.02))
    # housing: a 60 x 40 x 50 mm block (one shell), board inside; front = -Y face
    _boxes("Body1", case, [((0, 0, 0), (60, 40, 50))], white)
    _boxes("Body2", case, [((0, -21, 0), (58, 2, 48))], white)                       # front cover
    _boxes("Body3", case, [((10, -22.5, 10), (3, 1.5, 3))], clear)                   # light pipe
    _boxes("Body4", case, [((-10, -22.15, 10), (12, 0.3, 4))], ink)                  # logo inlay
    _cylinder("Body5", case, [(24.0, 1.5, 8.0, -21.0, -20.0), (29.0, 2.75, 2.0, -21.0, -20.0)], steel)  # M3x8
    return case


def _raw_product():
    _board()
    _enclosure()
    bpy.context.view_layer.update()


def test_organize_board_and_enclosure():
    _raw_product()
    dry = ORG.organize(dry_run=True)
    assert dry["boards"] and dry["boards"][0]["prefix"] == "MB", dry
    assert not dry["heavy"], dry
    r = ORG.organize(product_name="Gadget")
    rep = r["boards"][0]
    layers, comps = rep["layers"], rep["components"]
    # copper: outer layers + the inner plane found in the slab gap; empty L3 not created
    # L1 holds the top track and the SMD pad
    assert layers.get("MB · Copper L1 · Top") == 2 and layers.get("MB · Copper L4 · Bottom") == 1, layers
    assert layers.get("MB · Copper L2 · Inner") == 1 and "MB · Copper L3 · Inner" not in layers, layers
    assert layers.get("MB · Core") == 3 and layers.get("MB · Vias") == 1, layers
    names = {o.name for o in bpy.data.objects}
    for n in ("MB_C_0402_01", "MB_R_0402_01", "MB_Pin_Header_1x3_01", "MB_Mask_Top", "MB_Mask_Bottom"):
        assert n in names, (n, sorted(names))
    cap = bpy.data.objects["MB_C_0402_01"]
    assert len(cap.data.materials) == 2 and cap["bpr_class"] == "COMPONENT", list(cap.data.materials)
    assert bpy.data.collections["MB · Capacitors"].objects.get("MB_C_0402_01")
    assert bpy.data.collections["MB · Connectors"].objects.get("MB_Pin_Header_1x3_01")
    # enclosure
    enc = {src: v for src, v in r["enclosure"].items()}
    enc = {k: tuple(v) for k, v in enc.items()}
    assert enc["Body1"] == ("Housing", "Housing"), enc
    assert enc["Body2"][0].startswith("Cover_Front"), enc
    assert enc["Body3"][0].startswith("LightPipe") and enc["Body3"][1] == "Front", enc
    assert enc["Body4"][0].startswith("Inlay"), enc
    assert enc["Body5"][0].startswith("Screw_") and "M3x8" in enc["Body5"][0] and enc["Body5"][1] == "Fasteners", enc
    assert bpy.data.collections["Front Panel"].objects.get(enc["Body3"][0])
    assert bpy.data.objects[enc["Body4"][0]]["bpr_part"] == "Inlay"


def test_organized_board_keeps_tags_in_bpr_pcb():
    import bpr_pcb as PCB
    _raw_product()
    ORG.organize(product_name="Gadget")
    cap = bpy.data.objects["MB_C_0402_01"]
    r = PCB.classify("MainBoard")
    assert r.get("note", "").startswith("tags from bpr_organize"), r
    r = PCB.classify()                       # whole scene: the board keeps its tags, the case is classified
    assert r["organized_kept"] > 0, r
    assert cap["bpr_side"] == "T"
    o = PCB.organize("MainBoard")
    assert o.get("skipped", 0) > 0 and "MB_C_0402_01" in bpy.data.objects, o
    PCB.assign_materials()
    fams = {m.get("bpr_family", m.get("bpr_key", "")) for m in cap.data.materials}
    assert len(cap.data.materials) == 2 and len(fams) == 2, fams      # body and terminations differ


def test_join_keeps_slots_and_positions():
    coll = bpy.context.scene.collection
    a = _boxes("A", coll, [((0, 0, 0), (1, 1, 1))], _mat("ma", (1, 0, 0)))
    b = _boxes("B", coll, [((5, 0, 0), (1, 1, 1))], _mat("mb", (0, 1, 0)))
    b.location.x = 0.01
    bpy.context.view_layer.update()
    j = ORG._join([a, b], "J")
    assert j.name == "J" and "B" not in bpy.data.objects
    assert [m.name for m in j.data.materials] == ["ma", "mb"]
    assert sorted({p.material_index for p in j.data.polygons}) == [0, 1]
    xs = [(j.matrix_world @ v.co).x for v in j.data.vertices]
    assert abs(max(xs) - 0.0155) < 1e-6, max(xs)


def test_theme_swaps_preset_and_follows_new_shots():
    import bpr_studio as S
    import bpr_camera as C
    import bpr_normalize as N
    _boxes("Box", bpy.context.scene.collection, [((0, 0, 10), (40, 30, 20))], _mat("ABS_(White)", (0.9,) * 3))
    N.run(kind="product")
    C.create("hero_34")
    S.set_theme("dark")
    r = S.build("soft_highkey", rim_refine=None)
    assert r["preset"] == "dark_rim" and r["theme"] == "dark" and "preset_swapped" in r, r
    r = S.build("pcb_hero", theme="light", rim_refine=None)
    assert r["preset"] == "pcb_clean" and bpy.context.scene["bpr_theme"] == "light", r


def test_dof_policy():
    import bpr_camera as C
    import bpr_normalize as N
    _boxes("Box", bpy.context.scene.collection, [((0, 0, 10), (40, 30, 20))], _mat("ABS_(White)", (0.9,) * 3))
    N.run(kind="product")
    for shot in ("top_down", "front", "side_profile"):
        r = C.create(shot)
        assert r["dof"]["on"] is False, (shot, r["dof"])
    r = C.create("hero_34", el=-89)                     # bottom view by angle
    assert r["dof"]["on"] is False, r["dof"]
    r = C.create("hero_34")
    assert r["dof"]["on"] is True and "reminder" in r["dof"], r["dof"]
    r = C.create("hero_34", dof=False)
    assert r["dof"]["on"] is False
    r = C.create("top_down", dof=True)
    assert r["dof"]["on"] is True


def _studio_scene():
    import bpr_camera as C
    import bpr_normalize as N
    _boxes("Box", bpy.context.scene.collection, [((0, 0, 10), (40, 30, 20))], _mat("ABS_(White)", (0.9,) * 3))
    N.run(kind="product")
    C.create("hero_34")


def _backdrop(sc):
    cyc = next(o for o in sc.objects if o.name.startswith("STUDIO_cyc"))
    m = cyc.data.materials[0]
    p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    return m, sum(p.inputs["Base Color"].default_value[:3]) / 3


def test_each_theme_scene_keeps_its_own_backdrop_and_name():
    import bpr_scene as SC
    import bpr_studio as S
    _studio_scene()
    main = bpy.context.scene
    S.build("pcb_hero", rim_refine=None)
    d = SC.new_shot("hero", shot="hero_34", copy_from=main.name, theme="dark", studio_kw={"rim_refine": None})
    l = SC.new_shot("hero_light", shot="hero_34", copy_from=main.name, theme="light", studio_kw={"rim_refine": None})
    assert d["scene"] == "SHOT_hero_dark" and l["scene"] == "SHOT_hero_light", (d["scene"], l["scene"])
    sd, sl = bpy.data.scenes[d["scene"]], bpy.data.scenes[l["scene"]]
    (md, vd), (ml, vl) = _backdrop(sd), _backdrop(sl)
    assert md is not ml and vd < 0.05 < 0.4 < vl, (md.name, vd, ml.name, vl)
    # switching the dark shot to light: backdrop and name follow, the other shot is untouched
    r = S.set_theme("light", scene=sd, rebuild=False)
    # SHOT_hero_light already exists (the twin), so this scene keeps its name
    assert r["scenes"][0]["renamed_to"] == "SHOT_hero_dark", r
    assert _backdrop(sd)[1] > 0.4 and _backdrop(sl)[0] is ml
    r = S.set_theme("dark", scene=sd)            # full rebuild with the dark counterpart
    assert r["scenes"][0]["preset"] == "pcb_hero" and _backdrop(sd)[1] < 0.05 and sd.name.endswith("_dark")
    assert S.themed_scene_name("SHOT_bb_iso_claro", "light") == "SHOT_bb_iso_light"
    assert S.themed_scene_name("SHOT_bb_iso", "dark") == "SHOT_bb_iso_dark"


def test_vdi_grades_cover_the_full_scale():
    import bpr_materials as M
    import bpr_library as L
    prev = -1
    for g in range(0, 46):
        ra, rough, crater = M.vdi_params(f"vdi{g}")
        assert abs(ra / (0.1 * 10 ** (g / 20)) - 1) < 0.02 and rough > prev, (g, ra, rough)
        prev = rough
    assert abs(M.vdi_params("vdi30")[0] - 3.15) < 1e-9          # calibrated plaque kept
    m = M.plastic("T_vdi21", "#EDEDEA", finish="vdi21")
    assert m.name == "T_vdi21"
    keys = {row[0] for row in L._spec()}
    for g in M.VDI_STANDARD:
        assert f"enc:abs_white_vdi{g}" in keys and f"enc:abs_black_vdi{g}" in keys, g
    r = L.extend(previews=False, keys=["enc:abs_white_vdi15", "enc:abs_black_vdi42"])
    assert sorted(r["added"]) == ["ABS Black VDI42", "ABS White VDI15"] and not r["errors"], r
    assert bpy.data.materials["ABS White VDI15"]["bpr_key"] == "enc:abs_white_vdi15"
    assert not L.extend(previews=False, keys=["enc:abs_white_vdi15"])["added"]     # nothing twice

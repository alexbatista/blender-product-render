"""Chip passives rebuilt from the EIA package: buried caps, split caps, LED guard, undo."""
import bmesh
import bpy
from mathutils import Vector
import bpr_chips as CH
import bpr_mesh as ME


def _mat(name, family=None, metallic=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = metallic
    if family:
        m["bpr_family"] = family
    return m


def _box_obj(name, coll, size, loc=(0, 0, 0), mats=()):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    bmesh.ops.translate(bm, vec=Vector((0, 0, size[2] / 2)), verts=bm.verts)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    o.location = loc
    coll.objects.link(o)
    for m in mats:
        me.materials.append(m)
    return o


def _buried_0402(coll):
    """Altium-style 0402: full-length body (±0.45 mm) and caps only on the 0.05 mm end faces."""
    body, tin = _mat("res_body", "plastic:satin"), _mat("tin", "metal:tin:matte", 1.0)
    o = _box_obj("TCT_R_0402_01", coll, (0.001, 0.0005, 0.00035), mats=(body, tin))
    for p in o.data.polygons:
        p.material_index = 1 if abs(p.normal.x) > 0.9 else 0
    return o


def _coll():
    c = bpy.data.collections.new("PCB · Resistors")
    bpy.context.scene.collection.children.link(c)
    return c


def _cap_area_share(o):
    a = [0.0, 0.0]
    for p in o.data.polygons:
        a[p.material_index] += p.area
    return a[1] / sum(a)


def test_buried_caps_found_and_rebuilt():
    c = _coll()
    o = _buried_0402(c)
    f = CH.find([o])
    assert f["chips"] == 1 and "buried" in (f["items"][0]["problem"] or ""), f
    assert _cap_area_share(o) < 0.25
    r = CH.rebuild([o])
    assert r["rebuilt"] == 1 and r["fixed_problems"] == 1
    assert o["bpr_chip"] == "0402" and o["bpr_family"] == "keep"
    assert _cap_area_share(o) > 0.35, _cap_area_share(o)
    # body never reaches the ends; caps do; bottom plane unchanged
    co = [v.co for v in o.data.vertices]
    assert min(v.z for v in co) > -1e-6 and abs(max(v.x for v in co) - 0.0005) < 2e-5
    body_x = max(abs(o.data.vertices[i].co.x) for p in o.data.polygons if p.material_index == 0
                 for i in p.vertices)
    assert body_x < 0.0005 - 0.0001, body_x
    # idempotent and undoable
    CH.rebuild([o])
    assert _cap_area_share(o) > 0.35
    ME.restore_mesh([o])
    assert _cap_area_share(o) < 0.25


def test_split_caps_go_to_replaced_and_led_is_skipped():
    c = _coll()
    body, tin = _mat("ferrite", "plastic:vdi36"), _mat("tin2", "metal:tin:matte", 1.0)
    o = _box_obj("TCT_L_0402_02", c, (0.0009, 0.0005, 0.0005), mats=(body,))
    cap = _box_obj("TCT_L_0402_02.001", c, (0.0001, 0.0005, 0.0005), (0.00045, 0, 0), mats=(tin,))
    led = _box_obj("TCT_R_0805_08", c, (0.002, 0.00125, 0.0005),
                   mats=(_mat("LED Package Diffused White", "translucent"), tin))
    m = CH.match(o)
    assert m and m["code"] == "0402" and m["kind"] == "inductor" and cap in m["siblings"]
    assert CH.match(cap) is None and CH.match(led) is None
    r = CH.rebuild([o, cap, led])
    assert r["rebuilt"] == 1 and "TCT_L_0402_02.001" in r["replaced_siblings"]
    assert [x.name for x in cap.users_collection] == ["BPR_REPLACED"]
    assert bpy.data.collections["BPR_REPLACED"].hide_render

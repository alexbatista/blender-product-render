"""Boards in any orientation: the layer stack is enforced along each board's own normal (a board
standing vertically is not moved sideways, a second board never lends it reference heights),
pads end above the copper they were coplanar with, orientation-dependent shaders follow the
board normal, and the shading phase asks for the mask finish."""
import os
import bmesh
import bpy
from mathutils import Matrix, Vector
import bpr_library as L
import bpr_pcb as P
import bpr_phases as PH
import bpr_state as ST

MM = 1e-3
UM = 1e-6


def _plate(name, x0, x1, y0, y1, z0, z1, cls, side, board, xform):
    """Axis-aligned box in the board's flat frame, then `xform` applied to the mesh data
    (as an OBJ/STEP import with applied transforms delivers it: identity object matrix)."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((x0 if v.co.x < 0 else x1, y0 if v.co.y < 0 else y1, z0 if v.co.z < 0 else z1))
    if z1 - z0 < 1e-9:                                  # zero-thickness plate: keep one face
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-12)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.transform(xform)
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    o["bpr_class"], o["bpr_side"], o["bpr_board"] = cls, side, board
    return o


def _board(prefix, xform, t=1.6 * MM, cu=35 * UM):
    h, top = t / 2, t / 2 + cu
    w = 20 * MM
    objs = {
        "core": _plate(f"{prefix}_Core", -w, w, -15 * MM, 15 * MM, -h, h, "CORE", "THRU", prefix, xform),
        "cu_t": _plate(f"{prefix}_Trilha_L1", -w, w, -15 * MM, 15 * MM, h, top, "COPPER", "T", prefix, xform),
        "pad_t": _plate(f"{prefix}_Pad_Top", -2 * MM, 2 * MM, -1 * MM, 1 * MM, h, top, "PAD", "T", prefix, xform),
        "mask_t": _plate(f"{prefix}_Solder_Top", -w, w, -15 * MM, 15 * MM, top, top, "MASK", "T", prefix, xform),
        "silk_t": _plate(f"{prefix}_Silk_Top", -5 * MM, 5 * MM, 5 * MM, 6 * MM, top, top, "SILK", "T", prefix, xform),
        "comp": _plate(f"{prefix}_U1", -4 * MM, 4 * MM, -4 * MM, 4 * MM, top, top + 1 * MM, "COMPONENT", "T", prefix, xform),
        "cu_b": _plate(f"{prefix}_Trilha_L2", -w, w, -15 * MM, 15 * MM, -top, -h, "COPPER", "B", prefix, xform),
        "pad_b": _plate(f"{prefix}_Pad_Bottom", -2 * MM, 2 * MM, -1 * MM, 1 * MM, -top, -h, "PAD", "B", prefix, xform),
    }
    return objs


def _span(o, n, c):
    pts = [(o.matrix_world @ v.co - c).dot(n) for v in o.data.vertices]
    return min(pts), max(pts)


def test_layer_stack_on_vertical_board():
    rx = Matrix.Rotation(1.5707963267948966, 4, "X")              # board normal → world −Y
    vb = _board("VB", rx)
    hb = _board("HB", Matrix.Translation((0.2, 0, 0.05)), t=1.0 * MM)  # flat board elsewhere
    before = {k: o.matrix_world.translation.copy() for k, o in vb.items()}
    r = P.fix_layer_stack(list(vb.values()) + list(hb.values()))
    by = {b["board"]: b for b in r["boards"]}
    assert set(by) == {"VB", "HB"}, r
    assert Vector(by["VB"]["normal"]).dot(Vector((0, -1, 0))) > 0.999, by["VB"]
    assert Vector(by["HB"]["normal"]).dot(Vector((0, 0, 1))) > 0.999, by["HB"]

    for board, n in ((vb, Vector((0, -1, 0))), (hb, Vector((0, 0, 1)))):
        c = sum((board["core"].matrix_world @ v.co for v in board["core"].data.vertices), Vector()) / 8
        cu = _span(board["cu_t"], n, c)[1]
        pad = _span(board["pad_t"], n, c)[1]
        mask = _span(board["mask_t"], n, c)[1]
        silk_lo, silk_hi = _span(board["silk_t"], n, c)
        comp_lo = _span(board["comp"], n, c)[0]
        assert abs(pad - (cu + 3 * UM)) < 0.1 * UM, (pad - cu) / UM    # pad above the pour, not level
        assert mask >= pad + 10 * UM - 0.1 * UM, (mask - pad) / UM
        assert silk_lo >= mask + 8 * UM - 0.1 * UM, (silk_lo - mask) / UM
        assert comp_lo >= silk_hi + 12 * UM - 0.1 * UM, (comp_lo - silk_hi) / UM
        cu_b = -_span(board["cu_b"], n, c)[0]
        pad_b = -_span(board["pad_b"], n, c)[0]
        assert abs(pad_b - (cu_b + 3 * UM)) < 0.1 * UM, (pad_b - cu_b) / UM

    # vertical board: every move is along world Y; nothing travelled along world Z or X
    for k, o in vb.items():
        d = o.matrix_world.translation - before[k]
        assert abs(d.x) < 1e-9 and abs(d.z) < 1e-9, (k, tuple(d))

    # idempotent: a second pass moves nothing
    r2 = P.fix_layer_stack(list(vb.values()) + list(hb.values()))
    assert r2["moves"] == {"pads": 0, "mask": 0, "silk": 0, "components": 0}, r2


def _object_z_reads(mat):
    out = []
    for n in mat.node_tree.nodes:
        if n.bl_idname == "ShaderNodeSeparateXYZ" and n.inputs[0].is_linked:
            lk = n.inputs[0].links[0]
            if lk.from_node.bl_idname == "ShaderNodeTexCoord" and lk.from_socket.name == "Object" \
                    and n.outputs["Z"].is_linked:
                out.append(n)
    return out


def _check_rewired(mat):
    assert not _object_z_reads(mat), f"{mat.name}: still reads Object Z"
    attrs = [n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeAttribute"
             and n.attribute_name == P.BOARD_NORMAL_PROP and n.attribute_type == "OBJECT"]
    dots = [n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeVectorMath"
            and n.operation == "DOT_PRODUCT" and n.outputs["Value"].is_linked]
    assert attrs and dots, mat.name


def test_fr4_stripes_follow_board_normal():
    # the bundled library material and whatever the shading phase would use
    path = os.path.join(L.BUNDLED_DIR, L.LIB_NAME + ".blend")
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.materials = ["FR4 Core Edge (glass-epoxy)"]
    lib_fr4 = dst.materials[0]
    assert lib_fr4 is not None and _object_z_reads(lib_fr4), "library FR4 no longer reads Object Z?"
    built = P.fr4_material()

    vb = _board("VB", Matrix.Rotation(1.5707963267948966, 4, "X"))
    hb = _board("HB", Matrix.Translation((0.2, 0, 0)))
    vb["core"].data.materials.append(lib_fr4)
    hb["core"].data.materials.append(built)
    r = P.orient_board_shaders(list(vb.values()) + list(hb.values()))
    assert lib_fr4.name in r["materials"], r
    _check_rewired(lib_fr4)
    if _object_z_reads(built) or built.get("bpr_board_axis"):
        _check_rewired(built)
    # object-space normal: the vertical board's mesh is stored vertical → −Y; the flat one → +Z
    nv = Vector(vb["core"][P.BOARD_NORMAL_PROP])
    nh = Vector(hb["core"][P.BOARD_NORMAL_PROP])
    assert nv.dot(Vector((0, -1, 0))) > 0.999 and nh.dot(Vector((0, 0, 1))) > 0.999, (nv, nh)
    assert P.BOARD_NORMAL_PROP not in vb["comp"]          # components keep their own shaders
    n_nodes = len(lib_fr4.node_tree.nodes)
    P.orient_board_shaders(list(vb.values()))             # second call does not rewire again
    assert len(lib_fr4.node_tree.nodes) == n_nodes


def _done(*phases):
    for p in phases:
        ST.begin(p, {})
        ST.mark(p, "done")


def test_shading_asks_mask_finish():
    _board("VB", Matrix())
    bpy.ops.mesh.primitive_cube_add(size=0.05, location=(0.2, 0, 0))
    bpy.context.active_object.name = "Case_body"
    _done("prepare")
    ST.skip("organize", "test")
    _done("geometry")
    st = ST.load()
    st["product"] = {"kind": "product"}
    ST.save(st)
    old = PH.STEPS["shading"]
    PH.STEPS["shading"] = [("ask", PH.s_shading_ask, {})]
    try:
        r = PH.run("shading", checkpoint=False)
        assert r["status"] == "waiting" and r["ask"]["key"] == "process", r
        assert "mask" in r["ask"]["question"].lower() and "mask_finish" in r["ask"]["note"], r["ask"]
        r = PH.run("shading", answers={"process": "sla"}, checkpoint=False)
        assert r["status"] == "waiting" and r["ask"]["key"] == "mask_finish", r
        assert r["ask"]["options"] == ["glossy", "satin", "matte"], r["ask"]
        r = PH.run("shading", answers={"mask_finish": "matte"}, checkpoint=False)
        assert r["status"] == "done", r
        assert ST.entry("shading")["summary"]["ask"]["mask_finish"] == "matte"
        PH.run("shading", restart=True, process="fdm", mask_finish="glossy", checkpoint=False)
        assert ST.entry("shading")["status"] == "done"     # both given up front: no question
    finally:
        PH.STEPS["shading"] = old

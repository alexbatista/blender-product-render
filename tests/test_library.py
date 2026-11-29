"""Material library: ceramic component bodies are matte, short-range subsurface ceramic, both in
the bundled library and from the fallback builder."""
import os
import bpy
import bpr_library as L
import bpr_materials as M


def _check(m):
    p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    assert p.subsurface_method == "RANDOM_WALK"
    assert p.inputs["Subsurface Weight"].default_value >= 0.5, p.inputs["Subsurface Weight"].default_value
    scale = p.inputs["Subsurface Scale"].default_value
    assert 0.1e-3 <= scale <= 0.5e-3, scale          # tenths of a millimetre, never millimetres
    rs = p.inputs["Roughness"]
    if rs.is_linked and rs.links[0].from_node.type == "MAP_RANGE":
        assert rs.links[0].from_node.inputs["To Min"].default_value >= 0.45
    else:
        assert rs.default_value >= 0.45


def test_bundled_ceramic_bodies():
    path = os.path.join(L.BUNDLED_DIR, L.LIB_NAME + ".blend")
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.materials = ["MLCC Ceramic Tan", "MLCC Ceramic Grey"]
    for m in dst.materials:
        assert m is not None
        _check(m)


def test_fallback_builder_makes_ceramic():
    use = M.USE_LIBRARY
    M.USE_LIBRARY = False
    try:
        _check(M.component_material("ceramic_tan"))
    finally:
        M.USE_LIBRARY = use

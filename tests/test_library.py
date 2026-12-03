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


def _use_bundled():
    os.environ["BPR_MATERIAL_LIBRARY"] = L.BUNDLED_DIR      # never install into ~/Documents in tests
    L._cache["index"] = None


def test_tin_is_matte_and_grainy():
    path = os.path.join(L.BUNDLED_DIR, L.LIB_NAME + ".blend")
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.materials = ["Tin Plating (leads, terminations)"]
    m = dst.materials[0]
    p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    rs = p.inputs["Roughness"]
    assert rs.is_linked and rs.links[0].from_node.inputs["To Min"].default_value >= 0.45
    assert p.inputs["Normal"].is_linked and p.inputs["Normal"].links[0].from_node.type == "BUMP"


def test_solder_is_satin_and_grainy():
    path = os.path.join(L.BUNDLED_DIR, L.LIB_NAME + ".blend")
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.materials = ["Solder SAC305 (reflowed)"]
    m = dst.materials[0]
    p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    rs = p.inputs["Roughness"]
    assert rs.is_linked and rs.links[0].from_node.inputs["To Min"].default_value >= 0.28
    grain = p.inputs["Normal"].links[0].from_node
    assert grain.type == "BUMP" and grain.inputs["Height"].links[0].from_node.type == "TEX_VORONOI"
    assert grain.inputs["Normal"].is_linked, "ripple bump should feed the grain bump"
    # the fallback builder makes the same shading
    import bpr_materials as M
    use = M.USE_LIBRARY
    M.USE_LIBRARY = False
    try:
        import bpr_pcb as P
        b = P.solder_material()
    finally:
        M.USE_LIBRARY = use
    pb = next(n for n in b.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    assert pb.inputs["Roughness"].is_linked and b["bpr_family"] == "pcb_solder"


def test_bundled_library_has_no_duplicate_materials():
    path = os.path.join(L.BUNDLED_DIR, L.LIB_NAME + ".blend")
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.materials = list(src.materials)
    sigs = {}
    for m in dst.materials:
        s = L.material_signature(m)
        assert s not in sigs, f"{m.name} duplicates {sigs[s]}"
        sigs[s] = m.name
    assert not [m.name for m in dst.materials if L._base(m.name) != m.name]


def test_alias_key_resolves_to_kept_material():
    _use_bundled()
    a = L.get("cmp:light_pipe")
    b = L.get("enc:pc_clear")
    assert a is b and a.name == "Polycarbonate Clear"
    assert len([m for m in bpy.data.materials if m.name.startswith("Polycarbonate Clear")]) == 1


def test_get_reuses_project_original_instead_of_appending():
    _use_bundled()
    old = bpy.data.materials.new("CMP_metal_tin")              # project material, no bpr_key
    n = len(bpy.data.materials)
    m = L.get("cmp:metal_tin")
    assert m is old and len(bpy.data.materials) == n and m["bpr_key"] == "cmp:metal_tin"


def test_consolidate_merges_copies_and_refreshes():
    _use_bundled()
    me = bpy.data.meshes.new("m")
    objs = []
    for nm in ("CMP_metal_tin", "Tin Plating (leads, terminations)", "Tin Plating (leads, terminations).001"):
        mat = bpy.data.materials.new(nm)
        o = bpy.data.objects.new("o_" + nm, me.copy())
        o.data.materials.append(mat)
        bpy.context.scene.collection.objects.link(o)
        objs.append(o)
    r = L.consolidate(refresh=True)
    tins = {o.data.materials[0] for o in objs}
    assert len(tins) == 1, [m.name for m in tins]
    t = tins.pop()
    assert t.get("bpr_key") == "cmp:metal_tin"
    assert t.name == "Tin Plating (leads, terminations)", t.name     # no ".001" left behind
    p = next(n for n in t.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    assert p.inputs["Normal"].is_linked                         # the fresh (matte) library version
    assert not [m for m in bpy.data.materials if "Tin" in m.name and m is not t and m.users]
    again = L.consolidate()
    assert not [x for x in again["materials"] if x["merged"]], again


def test_consolidate_refresh_limited_to_keys():
    _use_bundled()
    tin = bpy.data.materials.new("CMP_metal_tin")
    mask = bpy.data.materials.new("PCB_Mask_green_glossy")
    mask["tweak"] = 1
    for m in (tin, mask):
        o = bpy.data.objects.new("o_" + m.name, bpy.data.meshes.new(m.name))
        o.data.materials.append(m)
        bpy.context.scene.collection.objects.link(o)
    L.consolidate(refresh=True, keys=["cmp:metal_tin"])
    assert bpy.data.objects["o_PCB_Mask_green_glossy"].data.materials[0].get("tweak") == 1
    assert bpy.data.objects["o_CMP_metal_tin"].data.materials[0].name.startswith("Tin Plating")


def test_backups_live_outside_the_library_folder():
    import tempfile
    base = tempfile.mkdtemp()
    target = os.path.join(base, "Asset Libraries", L.LIB_NAME)
    old = os.path.join(target, "_backup", "20260101_000000")
    os.makedirs(old)
    open(os.path.join(old, "PCB Materials.blend"), "wb").write(b"x")
    open(os.path.join(target, "PCB Materials.blend"), "wb").write(b"y")
    assert L.migrate_backups(target) == 1
    blends = [os.path.join(r, f) for r, _, fs in os.walk(target) for f in fs if f.endswith(".blend")]
    assert blends == [os.path.join(target, "PCB Materials.blend")], blends
    root = L.backup_root(target)
    assert not L._inside(root, target) and os.path.isdir(os.path.join(root, "20260101_000000"))
    for i in range(5):
        os.makedirs(os.path.join(root, f"2026020{i}_000000"))
    L.prune_backups(target, keep=3)
    assert len(os.listdir(root)) == 3

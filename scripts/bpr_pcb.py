"""PCB pipeline: classify → materials → layer-stack fix → solder fillets → organise/join.

Run after bpr_normalize (board flat, top side +Z, metres):

    import bpr_pcb as P
    rep = P.classify()                       # tags every object, returns a summary + component colour table
    # merged connectors (pins fused into the housing): bpr_parts.find_merged() → split_all()
    P.assign_materials(finish="ENIG", mask="green")
    P.fix_layer_stack()                      # removes the coplanar "black line" artefacts
    P.add_solder()                           # solder menisci on pads under components
    P.organize(join=True)                    # rename + collections, joins copper/silk/vias per side
    # then validate: bpr_zfight.resolve() until clean (overlaps *inside* a layer, e.g. silk corners)

Order matters: materials are assigned per object *before* joining (join keeps per-face
materials), and solder is generated from individual pad objects.

Layer model of a real board (top side, bottom side mirrored):
    FR4 core → copper (35 µm) → solder mask (≈20 µm over copper, LPI, semi-transparent)
    → silkscreen ink (≈15 µm) → components seated on solder.
EDA OBJ exports flatten the mask to a zero-thickness plane and often put component bottoms
exactly on the mask or a few µm below the silk plane. Coincident faces make Cycles alternate
between the two surfaces per sample — the black/stripy lines. Lifting by ~10 µm is invisible
at any product camera distance but resolves the ambiguity.
"""
import bpy
import re
import bmesh
import math
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
import bpr_util as U
import bpr_materials as M

# ----------------------------------------------------------------- classification

NAME_RULES = [  # (regex on base name, class) — Altium OBJ first, then KiCad/generic spellings
    (r"^Solder_(Top|Bottom)$", "MASK"), (r"(?i)mask", "MASK"),
    (r"^Core", "CORE"), (r"(?i)(fr-?4|substrate|board_body|pcb_board)", "CORE"),
    (r"^Silk", "SILK"), (r"(?i)(silk|legend|overlay)", "SILK"),
    (r"^Via", "VIA"),
    (r"^TP\d+", "TESTPOINT"), (r"^FID", "FIDUCIAL"),
    (r"^Pad", "PAD"), (r"(?i)^pad", "PAD"),
    (r"^ComponentBody", "COMPONENT"),
    (r"^(Track|Arc|PolyRegion|Region|Fill|Net.*|\+.*)$", "COPPER"), (r"(?i)(copper|\.cu|_cu$)", "COPPER"),
]
MAT_RULES = [("silk", "SILK"), ("solder", "MASK"), ("mask", "MASK"), ("core", "CORE"), ("fr4", "CORE"),
             ("copper", "COPPER")]
STACK_ORDER = ["CORE", "COPPER", "VIA", "PAD", "TESTPOINT", "FIDUCIAL", "MASK", "SILK", "SOLDER", "COMPONENT"]


def _base(name):
    return re.sub(r"\.\d+$", "", name)


def _class_of(o):
    b = _base(o.name)
    for rx, cls in NAME_RULES:
        if re.search(rx, b):
            return cls
    mname = (o.active_material.name.lower() if o.active_material else "")
    for key, cls in MAT_RULES:
        if key in mname:
            return cls
    return "COMPONENT"


def board_objects(objs=None):
    objs = objs or [o for o in bpy.context.scene.objects if o.type == "MESH"]
    return [o for o in objs if o.get("bpr_class") in ("CORE", "MASK")]


def classify(target=None):
    """Tag objects with bpr_class / bpr_side / bpr_family. Changes no geometry or names."""
    U.refresh()
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH"]
    # Objects placed by bpr_organize already carry class and side measured along the
    # board's own normal (boards inside a product are often vertical, where the
    # world-Z test below would split them wrongly); keep those and only fill gaps.
    done = [o for o in objs if o.get("bpr_board") and o.get("bpr_class")]
    objs = [o for o in objs if o not in done]
    for o in done:
        if o["bpr_class"] == "COMPONENT" and "bpr_family" not in o:
            mat = o.active_material
            o["bpr_family"] = M.classify_component_color(U.material_base_color(mat), mat.name) if mat else "colored_plastic"
    if not objs:
        counts = {}
        for o in done:
            key = f'{o["bpr_class"]}_{o.get("bpr_side", "T")}'
            counts[key] = counts.get(key, 0) + 1
        return U.report(counts=counts, organized=len(done), note="tags from bpr_organize kept")
    for o in objs:
        o["bpr_class"] = _class_of(o)
    core = [o for o in objs if o["bpr_class"] in ("CORE", "MASK")] or objs
    binfo = U.bbox_info(core)
    z_mid = binfo["center"].z
    half_t = binfo["size"].z / 2
    counts, fam_table = {}, {}
    for o in objs:
        bi = U.bbox_info([o])
        lo, hi = bi["min"].z, bi["max"].z
        if lo < z_mid - half_t * 0.5 and hi > z_mid + half_t * 0.5 and o["bpr_class"] in ("VIA", "PAD", "TESTPOINT", "COPPER"):
            side = "THRU"
        else:
            side = "T" if bi["center"].z >= z_mid else "B"
        o["bpr_side"] = side
        if o["bpr_class"] == "COMPONENT":
            mat = o.active_material
            if mat is not None and U.material_has_image(mat):
                fam = "keep"
            else:
                col = U.material_base_color(mat) if mat else (0.5, 0.5, 0.5, 1)
                fam = M.classify_component_color(col, mat.name if mat else "")
                if mat is not None:
                    fam_table[mat.name] = (fam, [round(c, 3) for c in col[:3]])
            o["bpr_family"] = fam
        key = f'{o["bpr_class"]}_{side}'
        counts[key] = counts.get(key, 0) + 1
    bpy.context.scene["bpr_board_zmid"] = z_mid
    return U.report(counts=counts, board_size_mm=[x * 1000 for x in binfo["size"]],
                    component_material_families=fam_table, organized_kept=len(done))


# ----------------------------------------------------------------- PCB materials

MASK_COLORS = {  # sRGB hex of cured LPI mask (glossy look), and its opacity
    "green": ("#1E6A30", 0.45), "dark_green": ("#124A20", 0.6), "black": ("#0D0E0F", 0.95),
    "matte_black": ("#121314", 0.97), "blue": ("#14408A", 0.55), "red": ("#9A1C1C", 0.55),
    "white": ("#E9E9E4", 0.9), "purple": ("#45246A", 0.6), "yellow": ("#C9A520", 0.7),
}
FINISHES = {  # metal kind, roughness, lumpy (HASL is uneven)
    "ENIG": ("gold", 0.22, False), "HASL": ("tin", 0.12, True), "IMMERSION_SILVER": ("silver", 0.2, False),
    "OSP": ("copper", 0.32, False), "BARE_COPPER": ("copper", 0.3, False), "ENEPIG": ("gold", 0.2, False),
}


def mask_material(color="green", finish="glossy"):
    """Thin pigmented LPI solder mask on a zero-thickness plane.

    Real mask is a scattering, pigmented film ~20 µm thick: it hides the copper's mirror
    reflection but lets the substrate brightness through, so traces read as a lighter green
    and bare FR4 as a darker green. Modelled as a Fresnel-weighted gloss coat over a mix of
    pigment diffuse (opacity) and *tinted translucency*: light crosses the film diffusely,
    bounces off copper/FR4 underneath and crosses back, picking up the pigment colour twice.
    A Transparent BSDF would instead show the copper as shiny metal through tinted glass.
    """
    hexc, alpha = MASK_COLORS[color]
    rough = {"glossy": 0.12, "satin": 0.25, "matte": 0.42}[finish]
    col = U.hex_to_linear(hexc)
    mat, nt, out = U.new_material(f"PCB_Mask_{color}_{finish}")
    node_tc = U.node(nt, "ShaderNodeTexCoord", (-1400, 0))
    peak = max(max(col[:3]), 1e-4)
    tint = tuple((c / peak) ** 0.8 for c in col[:3])          # pigment hue at full brightness
    transl = U.node(nt, "ShaderNodeBsdfTranslucent", (-300, 200))
    transl.inputs["Color"].default_value = (*tint, 1)
    diff = U.node(nt, "ShaderNodeBsdfDiffuse", (-300, 0))
    diff.inputs["Color"].default_value = col
    diff.inputs["Roughness"].default_value = 0.5
    mix1 = U.node(nt, "ShaderNodeMixShader", (-50, 100))
    mix1.inputs["Fac"].default_value = alpha
    U.link(nt, transl, 0, mix1, 1); U.link(nt, diff, 0, mix1, 2)
    gloss = U.node(nt, "ShaderNodeBsdfGlossy", (-50, -150))
    gloss.inputs["Roughness"].default_value = rough
    gloss.inputs["Color"].default_value = (1, 1, 1, 1)
    fres = U.node(nt, "ShaderNodeFresnel", (-50, 300)); fres.inputs["IOR"].default_value = 1.55
    mix2 = U.node(nt, "ShaderNodeMixShader", (200, 100))
    U.link(nt, fres, 0, mix2, 0); U.link(nt, mix1, 0, mix2, 1); U.link(nt, gloss, 0, mix2, 2)
    # LPI orange-peel: very low, wide undulation that only shows in reflections
    bump = M._micro_bump(nt, node_tc, 0.4e-3, 0.08, 4e-6, kind="noise", loc=(-500, -400))
    U.link(nt, bump, "Normal", gloss, "Normal")
    U.link(nt, bump, "Normal", diff, "Normal")
    U.link(nt, mix2, 0, out, "Surface")
    mat["bpr_family"] = "pcb_mask"
    return mat


def finish_material(finish="ENIG"):
    kind, rough, lumpy = FINISHES[finish]
    mat, nt, out = U.new_material(f"PCB_Finish_{finish}")
    tc = U.node(nt, "ShaderNodeTexCoord", (-1400, 0))
    b = U.principled(nt, (200, 0), **{"Base Color": (*M.METAL_F0[kind], 1), "Metallic": 1.0, "Roughness": rough})
    if lumpy:   # HASL: domed, uneven solder coat
        bump = M._micro_bump(nt, tc, 0.5e-3, 0.5, 20e-6, kind="noise")
    else:       # ENIG/ImAg: fine satin grain from immersion plating
        bump = M._micro_bump(nt, tc, 15e-6, 0.15, 1.5e-6, kind="noise")
    M._finish(nt, b, out, bump, 0.0)
    mat["bpr_family"] = f"pcb_finish:{finish}"
    return mat


def copper_etched_material():
    """Copper under the mask: micro-etched/oxide-treated for adhesion → darker and rougher."""
    mat, nt, out = U.new_material("PCB_Copper_UnderMask")
    b = U.principled(nt, (200, 0), **{"Base Color": (0.80, 0.50, 0.33, 1), "Metallic": 1.0, "Roughness": 0.42})
    M._finish(nt, b, out)
    mat["bpr_family"] = "pcb_copper"
    return mat


def silk_material(color="white"):
    hexc = {"white": "#E4E4DF", "black": "#151515", "yellow": "#E0C030"}[color]
    mat, nt, out = U.new_material(f"PCB_Silk_{color}")
    tc = U.node(nt, "ShaderNodeTexCoord", (-1400, 0))
    b = U.principled(nt, (200, 0), **{"Base Color": U.hex_to_linear(hexc), "Roughness": 0.6,
                                      "Specular IOR Level": 0.4})
    bump = M._micro_bump(nt, tc, 25e-6, 0.3, 3e-6, kind="noise")
    M._finish(nt, b, out, bump)
    mat["bpr_family"] = "pcb_silk"
    return mat


def fr4_material():
    """Board edge: translucent yellow-green epoxy with glass-weave striations across the thickness."""
    mat, nt, out = U.new_material("PCB_FR4")
    tc = U.node(nt, "ShaderNodeTexCoord", (-1400, 0))
    b = U.principled(nt, (300, 0), **{"Base Color": (0.42, 0.40, 0.20, 1), "Roughness": 0.55,
                                      "Subsurface Weight": 0.2, "Subsurface Scale": 0.0008,
                                      "Subsurface Radius": (1.0, 0.9, 0.4)})
    sep = U.node(nt, "ShaderNodeSeparateXYZ", (-1100, 0)); U.link(nt, tc, "Object", sep, "Vector")
    wave = U.node(nt, "ShaderNodeMath", (-900, 0)); wave.operation = "SINE"
    mul = U.node(nt, "ShaderNodeMath", (-1000, 0)); mul.operation = "MULTIPLY"
    mul.inputs[1].default_value = 2 * math.pi / 0.00018   # ~180 µm glass-cloth layer pitch
    U.link(nt, sep, "Z", mul, 0); U.link(nt, mul, 0, wave, 0)
    mr = U.node(nt, "ShaderNodeMapRange", (-700, 0))
    mr.inputs["From Min"].default_value = -1; mr.inputs["To Min"].default_value = 0.85
    mr.inputs["To Max"].default_value = 1.1
    U.link(nt, wave, 0, mr, "Value")
    tintmul = U.node(nt, "ShaderNodeMix", (-400, 100)); tintmul.data_type = "RGBA"; tintmul.blend_type = "MULTIPLY"
    tintmul.inputs["Factor"].default_value = 1.0
    tintmul.inputs["A"].default_value = (0.42, 0.40, 0.20, 1)
    U.link(nt, mr, "Result", tintmul, "B")
    nt.links.new(tintmul.outputs["Result"], b.inputs["Base Color"])
    M._finish(nt, b, out)
    mat["bpr_family"] = "pcb_fr4"
    return mat


def solder_material():
    """Reflowed lead-free SAC solder: satin and finely grainy, not a mirror
    (bpr_library.satin_solder holds the shading and its reasons)."""
    import bpr_library as L
    mat, nt, out = U.new_material("PCB_Solder")
    U.node(nt, "ShaderNodeTexCoord", (-1400, 0))
    b = U.principled(nt, (200, 0), **{"Base Color": (0.72, 0.72, 0.70, 1), "Metallic": 1.0, "Roughness": 0.36})
    M._finish(nt, b, out)
    L.satin_solder(mat)
    return mat


def _set_material(o, mat):
    if not o.data.materials:
        o.data.materials.append(mat)
    else:
        for i in range(len(o.data.materials)):
            o.data.materials[i] = mat


def _mask_bvh(side):
    masks = [o for o in bpy.context.scene.objects if o.get("bpr_class") == "MASK" and o.get("bpr_side") == side]
    if not masks:
        return None, None
    m = masks[0]
    bm = bmesh.new(); bm.from_mesh(m.data); bm.transform(m.matrix_world)
    tree = BVHTree.FromBMesh(bm); z = max(v.co.z for v in bm.verts) if side == "T" else min(v.co.z for v in bm.verts)
    bm.free()
    return tree, z


def _covered_by_mask(o, tree, side):
    """True when a vertical ray above the object's outward face hits the mask (tented via)."""
    if tree is None:
        return False
    mw = o.matrix_world
    zs = [(mw @ v.co) for v in o.data.vertices]
    if not zs:
        return False
    zt = max(p.z for p in zs) if side == "T" else min(p.z for p in zs)
    top = [p for p in zs if abs(p.z - zt) < 1e-7]
    # sample a vertex of the outward face nudged towards the face centroid (on the annulus)
    c = sum(top, Vector()) / len(top)
    p = top[0].lerp(c, 0.15)
    d = Vector((0, 0, -1)) if side == "T" else Vector((0, 0, 1))
    origin = p - d * 0.002
    hit = tree.ray_cast(origin, d, 0.0021)
    return hit[0] is not None


def assign_materials(target=None, finish="ENIG", mask="green", mask_finish="glossy", silk="white"):
    """Create PCB materials and assign per object according to bpr_class (run classify first)."""
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and o.get("bpr_class")]
    m_mask, m_fin, m_cu = mask_material(mask, mask_finish), finish_material(finish), copper_etched_material()
    m_silk, m_fr4 = silk_material(silk), fr4_material()
    trees = {s: _mask_bvh(s)[0] for s in ("T", "B")}
    stats, comp_cache, tented = {}, {}, 0
    for o in objs:
        cls, side = o["bpr_class"], o.get("bpr_side", "T")
        if cls == "MASK":
            mat = m_mask
        elif cls == "SILK":
            mat = m_silk
        elif cls == "CORE":
            mat = m_fr4
        elif cls == "COPPER":
            mat = m_cu
        elif cls in ("PAD", "TESTPOINT", "FIDUCIAL"):
            mat = m_fin
        elif cls == "VIA":
            if side == "THRU":
                mat = m_cu
            elif _covered_by_mask(o, trees.get(side), side):
                mat, tented = m_cu, tented + 1
            else:
                mat = m_fin
        elif cls == "COMPONENT":
            fam = o.get("bpr_family", "colored_plastic")
            if fam == "keep":
                continue
            if len(o.material_slots) > 1:
                # A part joined from several bodies (bpr_organize): body, terminations,
                # pins and lens each keep their slot, so each slot gets the material of
                # its own family instead of one material for the whole part.
                from bpr_organize import _family
                for slot in o.material_slots:
                    src = slot.material
                    if src is None or src.get("bpr_family") or src.get("bpr_key", "").startswith("cmp:"):
                        continue          # already a finished component material
                    if U.material_has_image(src):
                        continue
                    f = _family(src)
                    key = (f, src.name if f == "colored_plastic" else "")
                    if key not in comp_cache:
                        comp_cache[key] = M.component_material(f, U.material_base_color(src))
                    if comp_cache[key] is not None:
                        slot.material = comp_cache[key]
                stats[cls] = stats.get(cls, 0) + 1
                continue
            src = o.active_material
            key = (fam, src.name if fam == "colored_plastic" and src else "")
            if key not in comp_cache:
                comp_cache[key] = M.component_material(fam, U.material_base_color(src) if src else None)
            mat = comp_cache[key]
            if mat is None:
                continue
            for slot in o.material_slots:
                slot.material = mat
            stats[cls] = stats.get(cls, 0) + 1
            continue
        else:
            continue
        _set_material(o, mat)
        stats[cls] = stats.get(cls, 0) + 1
    sc = bpy.context.scene
    if hasattr(sc, "cycles"):
        sc.cycles.transparent_max_bounces = max(sc.cycles.transparent_max_bounces, 16)
    return U.report(assigned=stats, tented_vias=tented, finish=finish, mask=f"{mask}/{mask_finish}")


# ----------------------------------------------------------------- layer stack / coplanar fix

def _zrange(o):
    bi = U.bbox_info([o])
    return bi["min"].z, bi["max"].z


def _translate(o, dz):
    o.location.z += dz


def fix_layer_stack(target=None, pad_lift_um=3.0, mask_gap_um=10.0, silk_gap_um=8.0,
                    comp_clear_um=12.0, comp_window_um=80.0):
    """Enforce copper < pads < mask < silk < components with µm gaps on both sides.

    Components: a body whose bottom lies inside [mask - window, silk + 5 µm] is seated on the
    top-most flat layer (+comp_clear). Bodies sunk deeper (through-hole) or standing higher
    (stand-offs) are left alone. Returns every move so the user can audit it.
    """
    um = 1e-6
    U.refresh()
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and o.get("bpr_class")]
    moves = {"pads": 0, "mask": 0, "silk": 0, "components": 0}
    for side, sgn in (("T", 1.0), ("B", -1.0)):
        S = [o for o in objs if o.get("bpr_side") == side]
        if not S:
            continue
        def outer(o):           # outward-most z of an object on this side
            lo, hi = _zrange(o)
            return hi if sgn > 0 else lo
        def inner(o):
            lo, hi = _zrange(o)
            return lo if sgn > 0 else hi
        copper = [o for o in S if o["bpr_class"] == "COPPER"]
        pads = [o for o in S if o["bpr_class"] in ("PAD", "TESTPOINT", "FIDUCIAL", "VIA")]
        mask = [o for o in S if o["bpr_class"] == "MASK"]
        silk = [o for o in S if o["bpr_class"] == "SILK"]
        comps = [o for o in S if o["bpr_class"] == "COMPONENT"]
        cu_top = max((outer(o) * sgn for o in copper), default=None)
        for o in pads:
            _translate(o, sgn * pad_lift_um * um); moves["pads"] += 1
        U.refresh()
        pad_top = max((outer(o) * sgn for o in pads), default=cu_top)
        refs = [x for x in (cu_top, pad_top) if x is not None]
        ref = max(refs) if refs else None
        mask_z = None
        if mask:
            mask_z = max(outer(o) * sgn for o in mask)
            if ref is not None and mask_z < ref + mask_gap_um * um:
                dz = ref + mask_gap_um * um - mask_z
                for o in mask:
                    _translate(o, sgn * dz)
                mask_z += dz; moves["mask"] += len(mask)
                U.refresh()
        silk_z = None
        if silk:
            silk_lo = min(inner(o) * sgn for o in silk)
            if mask_z is not None and silk_lo < mask_z + silk_gap_um * um:
                dz = mask_z + silk_gap_um * um - silk_lo
                for o in silk:
                    _translate(o, sgn * dz)
                moves["silk"] += len(silk)
                U.refresh()
            silk_z = max(outer(o) * sgn for o in silk)
        flats = [x for x in (mask_z, silk_z, ref) if x is not None]
        if not flats:
            continue
        top_flat = max(flats)
        lo_win = (mask_z if mask_z is not None else top_flat) - comp_window_um * um
        hi_win = top_flat + 5 * um
        for o in comps:
            b = inner(o) * sgn
            if lo_win <= b <= hi_win + comp_clear_um * um * 0.5:
                target_b = top_flat + comp_clear_um * um
                if b < target_b:
                    _translate(o, sgn * (target_b - b)); moves["components"] += 1
    U.refresh()
    return U.report(moves=moves)


# ----------------------------------------------------------------- solder

def _hull2d(pts):
    pts = sorted(set((round(p[0], 9), round(p[1], 9)) for p in pts))
    if len(pts) < 3:
        return pts
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _resample(poly, n=28):
    per = [(Vector(poly[i]) - Vector(poly[(i + 1) % len(poly)])).length for i in range(len(poly))]
    L = sum(per); out = []
    for k in range(n):
        t = L * k / n; i = 0
        while t > per[i] and i < len(per) - 1:
            t -= per[i]; i += 1
        a, b = Vector(poly[i]), Vector(poly[(i + 1) % len(poly)])
        out.append(a.lerp(b, t / per[i] if per[i] else 0))
    return out


def _pad_top_outline(o, sgn):
    mw = o.matrix_world
    ws = [mw @ v.co for v in o.data.vertices]
    zt = max(p.z for p in ws) if sgn > 0 else min(p.z for p in ws)
    top = [p for p in ws if abs(p.z - zt) < 2e-7]
    return _hull2d([(p.x, p.y) for p in top]), zt


def _chaikin(poly, iters=2):
    """Round the corners of a closed polygon (corner cutting keeps it inside the original)."""
    for _ in range(iters):
        out = []
        for i in range(len(poly)):
            p, q = Vector(poly[i]), Vector(poly[(i + 1) % len(poly)])
            out += [p.lerp(q, 0.25), p.lerp(q, 0.75)]
        poly = out
    return poly


def add_solder(target=None, rings=8, segments=36, base_um=8.0, h_min_mm=0.04, h_max_mm=0.2,
               dome_mm=0.05, subdivide=1, render_subdivide=2):
    """Generate smooth solder joints ("little mountains") on pads covered by a component.

    Shape: a mound over the pad footprint, height h = H·(1 − ρ²)², where ρ runs from the peak
    (0) to the pad outline (1): it meets the pad tangentially (wetting) and has a rounded top.
    Contours turn from the pad's rounded rectangle at the rim into an ellipse near the top, so
    no crease or point forms anywhere. For a lead or termination that ends on the pad (toe
    fillet) the peak sits 30 % of the way toward the component and H = 0.35 × pad width
    (≤ 0.45 × component height), clamped to [h_min, h_max]; a pad fully under a body
    (QFN/thermal) gets a low centred dome (`dome_mm`). The outline is the pad's top hull with
    rounded corners (Chaikin), `segments` points; `rings` rings, denser near the rim.
    A Subdivision modifier (BPR_SolderSubd: `subdivide` in the viewport, `render_subdivide` in
    renders) smooths it further; the rim on the pad is creased so it stays on the pad instead
    of curling up. One mesh object per side with the PCB_Solder material.
    """
    U.refresh()
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and o.get("bpr_class")]
    mat = solder_material()
    made = {}
    for side, sgn in (("T", 1.0), ("B", -1.0)):
        pads = [o for o in objs if o.get("bpr_side") == side and o["bpr_class"] == "PAD"]
        comps = [o for o in objs if o.get("bpr_side") == side and o["bpr_class"] == "COMPONENT"]
        if not pads or not comps:
            continue
        cinfo = [(c, U.bbox_info([c])) for c in comps]
        bm = bmesh.new(); n = 0
        crease = bm.edges.layers.float.get("crease_edge") or bm.edges.layers.float.new("crease_edge")
        for p in pads:
            hull, zt = _pad_top_outline(p, sgn)
            if len(hull) < 3:
                continue
            pmn = Vector((min(h[0] for h in hull), min(h[1] for h in hull)))
            pmx = Vector((max(h[0] for h in hull), max(h[1] for h in hull)))
            best, best_area = None, 0.0
            for c, ci in cinfo:
                ox = min(pmx.x, ci["max"].x + 1.5e-4) - max(pmn.x, ci["min"].x - 1.5e-4)
                oy = min(pmx.y, ci["max"].y + 1.5e-4) - max(pmn.y, ci["min"].y - 1.5e-4)
                if ox > 0 and oy > 0:
                    a = ox * oy * (ci["size"].x * ci["size"].y) ** 0.25  # prefer the body over tiny parts
                    if a > best_area:
                        best, best_area = (c, ci), a
            if best is None:
                continue
            c, ci = best
            pc = (pmn + pmx) * 0.5
            cc = Vector((ci["center"].x, ci["center"].y))
            d = cc - pc
            pad_len = (pmx - pmn).length
            body_covers = (ci["min"].x <= pmn.x and ci["max"].x >= pmx.x and ci["min"].y <= pmn.y and ci["max"].y >= pmx.y)
            comp_h = (ci["max"].z - zt) if sgn > 0 else (zt - ci["min"].z)
            poly = _resample(_chaikin(_resample(hull, max(segments, 24))), segments)
            m0 = len(poly)
            cen = sum(poly, Vector((0, 0))) / len(poly)
            z0 = zt + sgn * 1e-6
            if body_covers or d.length < pad_len * 0.08:
                H = dome_mm / 1000.0
                peak = cen
            else:
                dn = d.normalized()
                per = Vector((-dn.y, dn.x))
                pad_w = max((q - cen).dot(per) for q in poly) - min((q - cen).dot(per) for q in poly)
                # a fillet is about as tall as a third of the pad width (lead/termination wets up
                # its end), never the component height: that made tall pointed tents
                H = max(h_min_mm / 1000.0, min(h_max_mm / 1000.0, 0.35 * pad_w, 0.45 * abs(comp_h)))
                reach = min(max((q - cen).dot(dn) for q in poly), pad_len)
                peak = cen + dn * (0.3 * reach)        # toward the component, well inside
            base = base_um * 1e-6
            # ring fractions: 1 = outline … small = near the peak; denser toward the rim. Inner
            # rings are smoothed progressively so the contours turn from the pad's rounded
            # rectangle into an ellipse — no hip-roof creases running to the top.
            fr = [1.0 - (k / rings) ** 1.35 for k in range(rings)] + [0.07]
            grid = []
            for f in fr:
                h = base + H * max(0.0, 1.0 - f * f) ** 2
                ring2 = [peak + (q - peak) * f for q in poly]
                for _ in range(int(round((1.0 - f) * 14))):
                    ring2 = [(ring2[i - 1] + ring2[i] * 2 + ring2[(i + 1) % m0]) * 0.25 for i in range(m0)]
                ring = [bm.verts.new((r.x, r.y, z0 + sgn * h)) for r in ring2]
                grid.append(ring)
            top = bm.verts.new((peak.x, peak.y, z0 + sgn * (base + H)))
            m = len(poly)
            for k in range(len(grid) - 1):
                for i in range(m):
                    a, b2 = grid[k][i], grid[k][(i + 1) % m]
                    c2, d2 = grid[k + 1][(i + 1) % m], grid[k + 1][i]
                    bm.faces.new((a, b2, c2, d2) if sgn > 0 else (d2, c2, b2, a))
            for i in range(m):
                a, b2 = grid[-1][i], grid[-1][(i + 1) % m]
                bm.faces.new((a, b2, top) if sgn > 0 else (top, b2, a))
            # rim (outline at the base height) + flat bottom on the pad
            rim = [bm.verts.new((q.x, q.y, z0)) for q in poly]
            for i in range(m):
                a, b2 = grid[0][i], grid[0][(i + 1) % m]
                c2, d2 = rim[(i + 1) % m], rim[i]
                bm.faces.new((d2, c2, b2, a) if sgn > 0 else (a, b2, c2, d2))
            bm.faces.new(list(reversed(rim)) if sgn > 0 else rim)
            bm.edges.ensure_lookup_table()
            for i in range(m):
                for e in (bm.edges.get((grid[0][i], grid[0][(i + 1) % m])), bm.edges.get((rim[i], rim[(i + 1) % m]))):
                    if e is not None:
                        e[crease] = 1.0
            n += 1
        if n == 0:
            bm.free(); continue
        for f in bm.faces:
            f.smooth = True
        me = bpy.data.meshes.new(f"SOLDER_{side}")
        bm.to_mesh(me); bm.free()
        ob = bpy.data.objects.get(f"SOLDER_{side}")
        if ob is None:
            ob = bpy.data.objects.new(f"SOLDER_{side}", me)
            bpy.context.scene.collection.objects.link(ob)
        else:
            ob.data = me
        ob.data.materials.clear(); ob.data.materials.append(mat)
        ob["bpr_class"], ob["bpr_side"] = "SOLDER", side
        if subdivide or render_subdivide:
            sd = ob.modifiers.get("BPR_SolderSubd") or ob.modifiers.new("BPR_SolderSubd", "SUBSURF")
            sd.levels, sd.render_levels = subdivide, render_subdivide
            try:
                sd.use_creases = True
            except AttributeError:
                pass
        root = bpy.data.objects.get("PRODUCT_ROOT")
        if root:
            ob.parent = root; ob.matrix_parent_inverse = root.matrix_world.inverted()
        made[side] = n
    return U.report(solder_joints=made, subdivision=[subdivide, render_subdivide])


# ----------------------------------------------------------------- organise

COLL = {"CORE": "PCB_Board", "MASK": "PCB_Mask", "SILK": "PCB_Silk", "COPPER": "PCB_Copper",
        "PAD": "PCB_Pads", "TESTPOINT": "PCB_Pads", "FIDUCIAL": "PCB_Pads", "VIA": "PCB_Vias",
        "SOLDER": "PCB_Solder", "COMPONENT": "Components"}
JOINABLE = {"COPPER", "SILK", "VIA", "PAD", "TESTPOINT", "FIDUCIAL"}


def _join(objs, name):
    if len(objs) < 2:
        if objs:
            objs[0].name = name
        return objs[0] if objs else None
    active = objs[0]
    with bpy.context.temp_override(active_object=active, object=active,
                                   selected_objects=objs, selected_editable_objects=objs):
        bpy.ops.object.join()
    active.name = name
    return active


def organize(target=None, join=True, product_name="PCB"):
    """Rename to CLASS_SIDE_*, sort into collections, optionally join small copper/silk/via objects.

    Joining ~4000 Altium fragments into ~12 objects makes the viewport fluid and the outliner
    readable; per-face materials survive the join. Components stay separate (named
    CMP_<family>_<L>x<W>mm) so they can be animated, hidden or exploded individually.
    """
    U.refresh()
    objs = [o for o in U.resolve_objects(target) if o.type == "MESH" and o.get("bpr_class")]
    skipped = [o for o in objs if o.get("bpr_board")]
    objs = [o for o in objs if not o.get("bpr_board")]
    if not objs:
        return U.report(joined={}, skipped=len(skipped),
                        note="already organised by bpr_organize: names and collections kept")
    root_coll = U.ensure_collection(product_name)
    groups = {}
    for o in objs:
        o["src_name"] = o.get("src_name", o.name)
        cls, side = o["bpr_class"], o.get("bpr_side", "T")
        if cls == "COMPONENT":
            fam = o.get("bpr_family", "part")
            s = U.bbox_info([o])["size"] * 1000
            o.name = f"CMP_{fam}_{s.x:.1f}x{s.y:.1f}mm"
            sub = U.ensure_collection(f"CMP_{fam}", U.ensure_collection("Components", root_coll))
            U.move_to_collection(o, sub)
            continue
        coll = U.ensure_collection(COLL.get(cls, "PCB_Misc"), root_coll)
        U.move_to_collection(o, coll)
        groups.setdefault((cls, side, coll.name), []).append(o)
    joined = {}
    for (cls, side, cname), lst in groups.items():
        name = f"{cls}_{side}"
        if join and cls in JOINABLE:
            ob = _join(lst, name)
            joined[name] = len(lst)
        else:
            for i, o in enumerate(lst):
                o.name = f"{name}_{i:03d}" if len(lst) > 1 else name
    return U.report(joined=joined, collections=[c.name for c in root_coll.children_recursive],
                    skipped=len(skipped))


# ------------------------------------------------------------------ material library

def _library_first(key_of, builder):
    """Wrap a board-material builder so the library version of the same key is used when the
    "PCB Materials" asset library is installed; the procedural builder is the fallback."""
    def wrapped(*args, **kwargs):
        import bpr_materials
        m = bpr_materials._lib(key_of(*args, **kwargs))
        return m if m is not None else builder(*args, **kwargs)
    wrapped.__name__, wrapped.__doc__ = builder.__name__, builder.__doc__
    return wrapped


mask_material = _library_first(lambda color="green", finish="glossy": f"pcb_mask:{color}:{finish}", mask_material)
finish_material = _library_first(lambda finish="ENIG": f"pcb_finish:{finish}", finish_material)
silk_material = _library_first(lambda color="white": f"pcb_silk:{color}", silk_material)
copper_etched_material = _library_first(lambda: "pcb_copper_undermask", copper_etched_material)
fr4_material = _library_first(lambda: "pcb_fr4", fr4_material)
solder_material = _library_first(lambda: "pcb_solder", solder_material)

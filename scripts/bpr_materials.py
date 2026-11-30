"""Procedural material library for product renders (Cycles, real-world metres).

    import bpr_materials as M
    mat = M.plastic("CASE_body", "#D9D9D6", finish="vdi30")
    mat = M.metal("SCREW", "steel", finish="satin")
    M.assign_from_source_names(objs)      # remap Fusion/CAD appearance names to library materials

Every texture is driven by Object coordinates in metres, so objects must have unit scale
(bpr_normalize bakes this). Grain sizes, bump distances and SSS radii are physical lengths.

Why a Bevel node in most shaders: CAD tessellation exports razor-sharp 90° edges. Real moulded
or machined parts always have a radius that catches a thin highlight line; that line is what
makes a render read as a product instead of a CAD screenshot. A geometry bevel modifier fails on
triangulated CAD meshes, so the shader-level Bevel (Cycles only) is the reliable fix.
"""
import bpy
import bpr_util as U
from bpr_util import node, link, principled

# Mould-texture grades (VDI 3400). Ra in µm → roughness for the visible highlight width and the
# spark-erosion crater size used for the micro bump. Roughness values are a perceptual mapping
# calibrated by eye against real textured parts under a softbox.
VDI = {
    "polished": (0.02, 0.08, 10e-6), "glossy": (0.05, 0.14, 15e-6), "satin": (0.2, 0.25, 25e-6),
    "vdi12": (0.40, 0.28, 30e-6), "vdi18": (0.80, 0.34, 40e-6), "vdi24": (1.60, 0.42, 55e-6),
    "vdi27": (2.24, 0.47, 65e-6), "vdi30": (3.15, 0.52, 80e-6), "vdi33": (4.50, 0.57, 100e-6),
    "vdi36": (6.30, 0.62, 130e-6), "vdi39": (9.00, 0.66, 160e-6), "vdi42": (12.5, 0.70, 200e-6),
    "vdi45": (18.0, 0.74, 260e-6), "bead_blast": (2.0, 0.46, 45e-6),
}
# The 12 standard VDI 3400 plaques (mould-maker sample cards) run 12..45 in steps of 3; the
# grade itself is defined for every integer 0..45 by Ra = 0.1 µm · 10^(VDI/20) (VDI = 20·log10
# of Ra in units of 0.1 µm, so +6 VDI doubles Ra). Grades not in the table above are
# interpolated in log(Ra) between the calibrated rows; below VDI 12 (SPI A3..C1, near-polished
# EDM) the roughness falls toward a 0.18 floor at VDI 0.
VDI_STANDARD = tuple(range(12, 46, 3))
_VDI_FLOOR = (0.10, 0.18, 18e-6)          # VDI 0: Ra 0.1 µm


def vdi_ra(grade):
    """Ra (µm) of a VDI 3400 grade 0..45."""
    return 0.1 * 10 ** (grade / 20.0)


def vdi_params(finish):
    """(Ra µm, roughness, crater size m) for 'polished'/'glossy'/'satin'/'bead_blast' or any
    'vdiN' with N in 0..45 (e.g. 'vdi21', 'vdi3')."""
    if finish in VDI:
        return VDI[finish]
    if isinstance(finish, str) and finish.lower().startswith("vdi") and finish[3:].isdigit():
        n = int(finish[3:])
        if not 0 <= n <= 45:
            raise ValueError(f"VDI 3400 grades run 0..45, got {finish!r}")
        import math
        rows = [_VDI_FLOOR] + sorted((v for k, v in VDI.items() if k.startswith("vdi")), key=lambda r: r[0])
        ra = vdi_ra(n)
        xs = [math.log(r[0]) for r in rows]
        x = min(max(math.log(ra), xs[0]), xs[-1])
        for (x0, r0), (x1, r1) in zip(zip(xs, rows), zip(xs[1:], rows[1:])):
            if x0 <= x <= x1:
                t = (x - x0) / (x1 - x0) if x1 > x0 else 0.0
                return (ra, r0[1] + t * (r1[1] - r0[1]), r0[2] + t * (r1[2] - r0[2]))
    raise ValueError(f"unknown plastic finish {finish!r}: use polished/glossy/satin/bead_blast or vdi0..vdi45")

# Linear-RGB F0 (specular colour) of common metals.
METAL_F0 = {
    "aluminum": (0.913, 0.922, 0.924), "steel": (0.56, 0.57, 0.58), "stainless": (0.67, 0.64, 0.60),
    "chrome": (0.55, 0.556, 0.554), "brass": (0.91, 0.78, 0.42), "copper": (0.955, 0.638, 0.538),
    "gold": (1.0, 0.766, 0.336), "nickel": (0.66, 0.61, 0.53), "titanium": (0.54, 0.50, 0.45),
    "tin": (0.80, 0.80, 0.78), "silver": (0.97, 0.96, 0.91),
}
METAL_ROUGH = {"polished": 0.06, "satin": 0.25, "bead_blast": 0.38, "brushed": 0.30, "cast": 0.45}


def _color(c):
    if isinstance(c, str):
        return U.hex_to_linear(c)
    c = tuple(c)
    return c if len(c) == 4 else (*c[:3], 1.0)


def _coords(nt, loc=(-1400, 0)):
    tc = node(nt, "ShaderNodeTexCoord", loc)
    return tc


def _bevel(nt, radius_m, loc=(-300, -500), normal_socket=None):
    bv = node(nt, "ShaderNodeBevel", loc)
    bv.samples = 8
    bv.inputs["Radius"].default_value = radius_m
    if normal_socket is not None:
        nt.links.new(normal_socket, bv.inputs["Normal"])
    return bv


def _micro_bump(nt, tc, scale_m, strength, distance_m, kind="voronoi", loc=(-700, -400), normal_in=None):
    """Isotropic micro texture. scale_m = feature size in metres."""
    if kind == "voronoi":
        tex = node(nt, "ShaderNodeTexVoronoi", (loc[0] - 300, loc[1]))
        tex.feature = "F1"
        tex.inputs["Scale"].default_value = 1.0 / scale_m
        out = tex.outputs["Distance"]
    else:
        tex = node(nt, "ShaderNodeTexNoise", (loc[0] - 300, loc[1]))
        tex.inputs["Scale"].default_value = 1.0 / scale_m
        tex.inputs["Detail"].default_value = 4.0
        out = tex.outputs["Fac"]
    nt.links.new(tc.outputs["Object"], tex.inputs["Vector"])
    bump = node(nt, "ShaderNodeBump", loc)
    bump.inputs["Strength"].default_value = strength
    bump.inputs["Distance"].default_value = distance_m
    nt.links.new(out, bump.inputs["Height"])
    if normal_in is not None:
        nt.links.new(normal_in, bump.inputs["Normal"])
    return bump


def _finish(nt, bsdf, out, bump=None, bevel_mm=0.0):
    """Chain bevel → bump → BSDF normal, then BSDF → output."""
    normal = None
    if bevel_mm and bevel_mm > 0:
        bv = _bevel(nt, bevel_mm / 1000.0)
        normal = bv.outputs["Normal"]
    if bump is not None:
        if normal is not None:
            nt.links.new(normal, bump.inputs["Normal"])
        normal = bump.outputs["Normal"]
    if normal is not None:
        nt.links.new(normal, bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])


# ------------------------------------------------------------------ plastics

def plastic(name, color, finish="vdi30", sss=None, speckle=None, speckle_color="#3A3A3A",
            bevel_mm=0.3, coat=0.0):
    """Injection-moulded plastic. finish: polished/glossy/satin/bead_blast or any VDI 3400
    grade vdi0..vdi45 (standard plaques 12, 15, ... 45; see vdi_params).

    speckle: None or density 0..1 for recycled/terrazzo flecks (refs: OWIE, Nothing-style
    speckled shells). sss defaults higher for light colours: real ABS/PC scatters a little light,
    which softens the terminator and is a large part of why white plastic looks expensive.
    """
    ra, rough, grain = vdi_params(finish)
    col = _color(color)
    h, s, v = U.linear_to_hsv(col)
    if sss is None:
        sss = 0.12 if v > 0.75 else (0.05 if v > 0.4 else 0.0)
    mat, nt, out = U.new_material(name)
    tc = _coords(nt)
    b = principled(nt, (200, 0), **{"Base Color": col, "Roughness": rough, "IOR": 1.5,
                                    "Subsurface Weight": sss, "Subsurface Scale": 0.002,
                                    "Subsurface Radius": (1.0, 0.75, 0.55), "Coat Weight": coat,
                                    "Coat Roughness": 0.05})
    # roughness breakup ±0.04 so highlights are not CG-uniform
    nz = node(nt, "ShaderNodeTexNoise", (-900, 200))
    nz.inputs["Scale"].default_value = 1.0 / 0.004
    link(nt, tc, "Object", nz, "Vector")
    mr = node(nt, "ShaderNodeMapRange", (-500, 200))
    mr.inputs["To Min"].default_value = max(rough - 0.04, 0.0)
    mr.inputs["To Max"].default_value = min(rough + 0.04, 1.0)
    link(nt, nz, "Fac", mr, "Value")
    link(nt, mr, "Result", b, "Roughness")
    if speckle:
        vor = node(nt, "ShaderNodeTexVoronoi", (-900, 500))
        vor.inputs["Scale"].default_value = 1.0 / 0.0012
        vor.inputs["Randomness"].default_value = 1.0
        link(nt, tc, "Object", vor, "Vector")
        thr = node(nt, "ShaderNodeMath", (-650, 500)); thr.operation = "GREATER_THAN"
        thr.inputs[1].default_value = 1.0 - 0.25 * float(speckle)
        link(nt, vor, "Color", thr, 0)  # random cell value → fleck mask
        dist = node(nt, "ShaderNodeMath", (-650, 650)); dist.operation = "LESS_THAN"
        dist.inputs[1].default_value = 0.35
        link(nt, vor, "Distance", dist, 0)
        mul = node(nt, "ShaderNodeMath", (-450, 550)); mul.operation = "MULTIPLY"
        link(nt, thr, "Value", mul, 0); link(nt, dist, "Value", mul, 1)
        mix = node(nt, "ShaderNodeMix", (-200, 400)); mix.data_type = "RGBA"
        mix.inputs["A"].default_value = col
        mix.inputs["B"].default_value = _color(speckle_color)
        link(nt, mul, "Value", mix, "Factor")
        nt.links.new(mix.outputs["Result"], b.inputs["Base Color"])
    bump = None
    if finish not in ("polished", "glossy"):
        # 0.45 strength: at 0.25 the texture read as smooth/painted in review renders
        bump = _micro_bump(nt, tc, grain, 0.45, ra * 5e-6)
    _finish(nt, b, out, bump, bevel_mm)
    mat["bpr_family"] = f"plastic:{finish}"
    return mat


def soft_touch(name, color, bevel_mm=0.4):
    """Soft-touch / elastomer-coated plastic: wide, low highlight plus a faint velvet sheen."""
    mat, nt, out = U.new_material(name)
    tc = _coords(nt)
    b = principled(nt, (200, 0), **{"Base Color": _color(color), "Roughness": 0.62,
                                    "Specular IOR Level": 0.4, "Sheen Weight": 0.25,
                                    "Sheen Roughness": 0.5, "Subsurface Weight": 0.05,
                                    "Subsurface Scale": 0.001})
    bump = _micro_bump(nt, tc, 40e-6, 0.12, 6e-6, kind="noise")
    _finish(nt, b, out, bump, bevel_mm)
    mat["bpr_family"] = "soft_touch"
    return mat


def silicone(name, color, bevel_mm=0.5):
    mat, nt, out = U.new_material(name)
    tc = _coords(nt)
    b = principled(nt, (200, 0), **{"Base Color": _color(color), "Roughness": 0.45,
                                    "Subsurface Weight": 0.3, "Subsurface Scale": 0.003,
                                    "Subsurface Radius": (1.0, 0.6, 0.45)})
    bump = _micro_bump(nt, tc, 60e-6, 0.08, 5e-6, kind="noise")
    _finish(nt, b, out, bump, bevel_mm)
    mat["bpr_family"] = "silicone"
    return mat


def rubber(name, color="#202020", bevel_mm=0.3):
    mat, nt, out = U.new_material(name)
    tc = _coords(nt)
    b = principled(nt, (200, 0), **{"Base Color": _color(color), "Roughness": 0.8,
                                    "Specular IOR Level": 0.3, "Sheen Weight": 0.1})
    bump = _micro_bump(nt, tc, 80e-6, 0.2, 8e-6, kind="noise")
    _finish(nt, b, out, bump, bevel_mm)
    mat["bpr_family"] = "rubber"
    return mat


def fdm_print(name, color, layer_h_mm=0.2, line_w_mm=0.45, axis="Z", gloss=0.38, bevel_mm=0.15):
    """FDM print with layer lines along `axis` and diagonal infill lines on faces normal to it.

    The bead profile 1-(2·fract(x)-1)² reproduces the rounded extrusion cross-section; it only
    reads under a grazing light, so pair it with the macro_detail light preset.
    """
    mat, nt, out = U.new_material(name)
    tc = _coords(nt)
    # thin neutral SSS: a red-weighted radius makes deep slots glow red in white prints
    b = principled(nt, (300, 0), **{"Base Color": _color(color), "Roughness": gloss,
                                    "Subsurface Weight": 0.05, "Subsurface Scale": 0.001,
                                    "Subsurface Radius": (1.0, 0.95, 0.9)})
    sep = node(nt, "ShaderNodeSeparateXYZ", (-1200, -200))
    link(nt, tc, "Object", sep, "Vector")
    ax = "XYZ".index(axis.upper())

    def bead(src_socket, period_m, loc):
        div = node(nt, "ShaderNodeMath", loc); div.operation = "DIVIDE"; div.inputs[1].default_value = period_m
        nt.links.new(src_socket, div.inputs[0])
        fr = node(nt, "ShaderNodeMath", (loc[0] + 160, loc[1])); fr.operation = "FRACT"
        link(nt, div, "Value", fr, 0)
        m2 = node(nt, "ShaderNodeMath", (loc[0] + 320, loc[1])); m2.operation = "MULTIPLY_ADD"
        m2.inputs[1].default_value = 2.0; m2.inputs[2].default_value = -1.0
        link(nt, fr, "Value", m2, 0)
        sq = node(nt, "ShaderNodeMath", (loc[0] + 480, loc[1])); sq.operation = "POWER"; sq.inputs[1].default_value = 2.0
        link(nt, m2, "Value", sq, 0)
        inv = node(nt, "ShaderNodeMath", (loc[0] + 640, loc[1])); inv.operation = "SUBTRACT"; inv.inputs[0].default_value = 1.0
        link(nt, sq, "Value", inv, 1)
        return inv

    layers = bead(sep.outputs[ax], layer_h_mm / 1000.0, (-1000, -200))
    others = [i for i in range(3) if i != ax]
    add = node(nt, "ShaderNodeMath", (-1000, -500)); add.operation = "ADD"
    nt.links.new(sep.outputs[others[0]], add.inputs[0]); nt.links.new(sep.outputs[others[1]], add.inputs[1])
    infill = bead(add.outputs[0], line_w_mm / 1000.0 * 1.4142, (-1000, -650))
    geo = node(nt, "ShaderNodeNewGeometry", (-1000, -900))
    sepn = node(nt, "ShaderNodeSeparateXYZ", (-800, -900))
    link(nt, geo, "Normal", sepn, "Vector")
    ab = node(nt, "ShaderNodeMath", (-600, -900)); ab.operation = "ABSOLUTE"
    nt.links.new(sepn.outputs[ax], ab.inputs[0])
    gt = node(nt, "ShaderNodeMath", (-450, -900)); gt.operation = "GREATER_THAN"; gt.inputs[1].default_value = 0.95
    link(nt, ab, "Value", gt, 0)
    mixv = node(nt, "ShaderNodeMix", (-200, -500)); mixv.data_type = "FLOAT"
    link(nt, gt, "Value", mixv, "Factor")
    nt.links.new(layers.outputs[0], mixv.inputs["A"])
    nt.links.new(infill.outputs[0], mixv.inputs["B"])
    bump = node(nt, "ShaderNodeBump", (0, -400))
    bump.inputs["Strength"].default_value = 0.6
    bump.inputs["Distance"].default_value = layer_h_mm / 1000.0 * 0.25
    nt.links.new(mixv.outputs["Result"], bump.inputs["Height"])
    _finish(nt, b, out, bump, bevel_mm)
    mat["bpr_family"] = "fdm"
    return mat


def resin_sla(name, color, bevel_mm=0.2):
    mat, nt, out = U.new_material(name)
    b = principled(nt, (200, 0), **{"Base Color": _color(color), "Roughness": 0.3,
                                    "Subsurface Weight": 0.15, "Subsurface Scale": 0.002})
    _finish(nt, b, out, None, bevel_mm)
    mat["bpr_family"] = "resin"
    return mat


def translucent_plastic(name, color="#F2F2F2", frost=0.45, ior=1.49, led_color=None,
                        led_strength=0.0, bevel_mm=0.2):
    """Frosted PMMA/PC diffuser or light pipe. Emission is added only when led_strength > 0."""
    mat, nt, out = U.new_material(name)
    tc = _coords(nt)
    vals = {"Base Color": _color(color), "Roughness": frost, "IOR": ior, "Transmission Weight": 0.92,
            "Subsurface Weight": 0.0}
    if led_strength > 0:
        vals["Emission Color"] = _color(led_color or color)
        vals["Emission Strength"] = led_strength
    b = principled(nt, (200, 0), **vals)
    bump = _micro_bump(nt, tc, 30e-6, 0.1, 3e-6, kind="noise")
    _finish(nt, b, out, bump, bevel_mm)
    mat["bpr_family"] = "translucent"
    return mat


def glass(name, color="#FFFFFF", rough=0.02, ior=1.52):
    mat, nt, out = U.new_material(name)
    b = principled(nt, (200, 0), **{"Base Color": _color(color), "Roughness": rough, "IOR": ior,
                                    "Transmission Weight": 1.0})
    _finish(nt, b, out)
    mat["bpr_family"] = "glass"
    return mat


def display_glass(name, bevel_mm=0.2):
    """Screen-off cover glass: near-black, mirror coat. Plug an image into Emission for a UI."""
    mat, nt, out = U.new_material(name)
    b = principled(nt, (200, 0), **{"Base Color": (0.004, 0.004, 0.005, 1), "Roughness": 0.25,
                                    "Coat Weight": 1.0, "Coat Roughness": 0.02, "Coat IOR": 1.52})
    _finish(nt, b, out, None, bevel_mm)
    mat["bpr_family"] = "display"
    return mat


def fabric_knit(name, color, pitch_mm=0.6, bevel_mm=0.0):
    """Speaker-grille knit: two crossed wave bump patterns + sheen."""
    mat, nt, out = U.new_material(name)
    tc = _coords(nt)
    b = principled(nt, (300, 0), **{"Base Color": _color(color), "Roughness": 0.85,
                                    "Sheen Weight": 0.6, "Sheen Roughness": 0.4,
                                    "Specular IOR Level": 0.25})
    w1 = node(nt, "ShaderNodeTexWave", (-700, -200)); w1.wave_type = "BANDS"; w1.bands_direction = "X"
    w2 = node(nt, "ShaderNodeTexWave", (-700, -450)); w2.wave_type = "BANDS"; w2.bands_direction = "Y"
    for w in (w1, w2):
        w.inputs["Scale"].default_value = 1.0 / (pitch_mm / 1000.0) / 20.0
        w.inputs["Distortion"].default_value = 2.0
        link(nt, tc, "Object", w, "Vector")
    mx = node(nt, "ShaderNodeMath", (-450, -300)); mx.operation = "MULTIPLY"
    link(nt, w1, "Fac", mx, 0); link(nt, w2, "Fac", mx, 1)
    bump = node(nt, "ShaderNodeBump", (-200, -300))
    bump.inputs["Strength"].default_value = 0.5
    bump.inputs["Distance"].default_value = pitch_mm / 1000.0 * 0.3
    link(nt, mx, "Value", bump, "Height")
    _finish(nt, b, out, bump, bevel_mm)
    mat["bpr_family"] = "fabric"
    return mat


def ink(name, color="#2B2B2C", bevel_mm=0.05):
    """Pad-printed / UV ink for logos, icons and legends: matte, slightly raised feel."""
    mat, nt, out = U.new_material(name)
    tc = _coords(nt)
    b = principled(nt, (200, 0), **{"Base Color": _color(color), "Roughness": 0.55,
                                    "Specular IOR Level": 0.45})
    bump = _micro_bump(nt, tc, 20e-6, 0.15, 2e-6, kind="noise")
    _finish(nt, b, out, bump, bevel_mm)
    mat["bpr_family"] = "ink"
    return mat


def paint(name, color, gloss=0.6, bevel_mm=0.3):
    mat, nt, out = U.new_material(name)
    b = principled(nt, (200, 0), **{"Base Color": _color(color), "Roughness": 0.45,
                                    "Coat Weight": gloss, "Coat Roughness": 0.08})
    _finish(nt, b, out, None, bevel_mm)
    mat["bpr_family"] = "paint"
    return mat


# ------------------------------------------------------------------ metals

def metal(name, kind="aluminum", finish="bead_blast", anodize=None, brush="radial_y", bevel_mm=0.2):
    """Metals with physically based F0. anodize: hex/RGB tint for anodised aluminium.

    brush: tangent mode for brushed finish — 'radial_y' gives straight brushing along X on
    faces whose normal is Z; 'radial_z' gives spun/circular brushing on top faces.
    """
    f0 = METAL_F0[kind]
    rough = METAL_ROUGH[finish]
    mat, nt, out = U.new_material(name)
    tc = _coords(nt)
    base = (*f0, 1.0)
    vals = {"Base Color": base, "Metallic": 1.0, "Roughness": rough}
    if anodize is not None:
        a = _color(anodize)
        vals["Base Color"] = (a[0] * f0[0], a[1] * f0[1], a[2] * f0[2], 1.0)
        vals["Coat Weight"] = 0.25
        vals["Coat Roughness"] = max(rough, 0.15)
    if finish == "brushed":
        vals["Anisotropic"] = 0.85
    b = principled(nt, (300, 0), **vals)
    if finish == "brushed":
        tg = node(nt, "ShaderNodeTangent", (0, -500)); tg.direction_type = "RADIAL"
        tg.axis = brush.split("_")[1].upper()
        link(nt, tg, "Tangent", b, "Tangent")
        nz = node(nt, "ShaderNodeTexNoise", (-900, -300))
        mapn = node(nt, "ShaderNodeMapping", (-1100, -300))
        mapn.inputs["Scale"].default_value = (1.0, 300.0, 300.0)  # streaks along X
        link(nt, tc, "Object", mapn, "Vector")
        link(nt, mapn, "Vector", nz, "Vector")
        nz.inputs["Scale"].default_value = 400.0
        nz.inputs["Detail"].default_value = 8.0
        bump = node(nt, "ShaderNodeBump", (-300, -300))
        bump.inputs["Strength"].default_value = 0.15
        bump.inputs["Distance"].default_value = 2e-6
        link(nt, nz, "Fac", bump, "Height")
    elif finish in ("bead_blast", "cast"):
        bump = _micro_bump(nt, tc, 35e-6 if finish == "bead_blast" else 120e-6, 0.2, 4e-6, kind="noise")
    else:
        bump = None
    _finish(nt, b, out, bump, bevel_mm)
    mat["bpr_family"] = f"metal:{kind}:{finish}"
    return mat


# ------------------------------------------------------------------ material library

# When the "PCB Materials" asset library is installed (see bpr_library), builders that have a
# library key return the library material instead of building one. False forces procedural.
USE_LIBRARY = True


def _lib(key):
    """Library material for `key`, or None (library off, missing, or key not in it)."""
    if not USE_LIBRARY:
        return None
    try:
        import bpr_library
        return bpr_library.get(key)
    except Exception:
        return None


# Last library decision per material request, for the reports shown to the user.
LAST_PICK = {}


def _lib_or_build(build, color=None, max_de=6.0, **criteria):
    """Library-first shading: the closest *adequate* library material, else build one.

    Adequate = passes the hard filters (kind, process, finish/texture) and its base colour is
    within `max_de` CIE76 ΔE of the requested colour (≈2 just noticeable, ≈5 clearly different
    side by side). Keeping the library as the primary source is what makes renders of different
    products share one look; the procedural builder is the fallback for colours or finishes the
    library does not have. The decision is stored on the material (`bpr_source`) and in LAST_PICK.
    """
    hit = None
    if USE_LIBRARY:
        try:
            import bpr_library
            hit = bpr_library.match(color=color, max_de=max_de, **criteria)
            m = bpr_library.get(hit["key"]) if hit else None
        except Exception:
            hit, m = None, None
        if m is not None:
            LAST_PICK.clear(); LAST_PICK.update(source="library", key=hit["key"], de=hit["de"])
            return m
    m = build()
    m["bpr_source"] = "built"
    LAST_PICK.clear(); LAST_PICK.update(source="built", key=None, de=None)
    return m


# ------------------------------------------------------------------ electronic components

def component_material(family, color=None):
    """Materials for PCB component bodies, keyed by the families bpr_pcb.classify assigns.

    Colour-independent families come from the material library when it is installed
    (key cmp:<family>); colour-dependent ones (colored_plastic, led_lens) are always built."""
    c = color
    if family not in ("colored_plastic", "led_lens", "keep"):
        lm = _lib(f"cmp:{family}")
        if lm is not None:
            return lm
    if family == "epoxy_black":         # IC mould compound: matte, faint micro grain
        return plastic("CMP_epoxy_black", "#0B0B0C", finish="vdi24", sss=0.0, bevel_mm=0.05)
    if family == "plastic_dark":        # black PA/LCP connector housings
        return plastic("CMP_plastic_dark", "#141415", finish="satin", sss=0.0, bevel_mm=0.05)
    if family == "plastic_natural":     # JST-style natural nylon / beige LCP
        return plastic("CMP_plastic_natural", "#E6DCC3", finish="satin", sss=0.25, bevel_mm=0.05)
    if family == "plastic_white":
        return plastic("CMP_plastic_white", "#EDEDEA", finish="satin", bevel_mm=0.05)
    if family == "ceramic_tan":         # MLCC body: matte sintered ceramic, short-range subsurface
        import bpr_library as L
        m = plastic("CMP_ceramic_tan", "#9C7A55", finish="satin", bevel_mm=0.03)
        L.ceramic_body(m)
        return m
    if family == "metal_tin":           # terminations, leads, pins: matte electroplated tin
        import bpr_library as L
        m = metal("CMP_metal_tin", "tin", finish="satin", bevel_mm=0.03)
        L.matte_tin(m)
        return m
    if family == "metal_nickel":        # USB/RF shield cans, crystal lids
        return metal("CMP_metal_nickel", "nickel", finish="satin", bevel_mm=0.05)
    if family == "gold":
        return metal("CMP_gold", "gold", finish="satin", bevel_mm=0.02)
    if family == "led_lens":
        if c is None:
            lm = _lib("cmp:led_lens")
            if lm is not None:
                return lm
        return _lib_or_build(lambda: translucent_plastic("CMP_led_lens", c or "#FFFFFF", frost=0.15, bevel_mm=0.02),
                             color=_color(c) if c is not None else None, prefix="cmp:", tags_any=("led",),
                             max_de=8.0)
    if family == "colored_plastic":
        hexname = "%02X%02X%02X" % tuple(int(255 * max(0, min(1, x)) ** (1 / 2.2)) for x in (c or (0.5, 0.5, 0.5))[:3])
        return _lib_or_build(lambda: plastic(f"CMP_plastic_{hexname}", c or (0.5, 0.5, 0.5, 1), finish="satin", bevel_mm=0.05),
                             color=c or (0.5, 0.5, 0.5, 1), prefix="cmp:", catalog="Components/",
                             tags_any=("component", "connector", "passive", "project-tuned", "nylon", "lcp"),
                             max_de=5.0)
    if family == "keep":
        return None
    return plastic("CMP_generic", c or "#808080", finish="satin", bevel_mm=0.05)


def classify_component_color(rgb, mat_name=""):
    """Map an EDA library's flat colour (linear RGB) to a component material family."""
    n = mat_name.lower()
    if "led" in n or "lens" in n:
        return "led_lens"
    h, s, v = U.linear_to_hsv(rgb)
    hd = h * 360
    r, g, b = rgb[:3]
    if v < 0.32 and s < 0.35:
        return "epoxy_black"
    if s < 0.12:
        if v < 0.62:
            return "plastic_dark"
        if b - r > 0.02:                 # cool/bluish light grey = how EDA libraries draw metal
            return "metal_tin"
        if v > 0.93:
            return "plastic_white"
        return "metal_tin"
    if s < 0.3 and 190 < hd < 260 and v > 0.6:
        return "metal_tin"
    if 25 <= hd <= 62 and s < 0.5 and v > 0.9:
        return "plastic_natural"
    if 36 <= hd <= 58 and s > 0.45 and v > 0.45:
        return "gold"
    if 12 <= hd < 42 and 0.2 <= s <= 0.8 and 0.35 <= v <= 0.9:
        return "ceramic_tan"
    return "colored_plastic"


# ------------------------------------------------------------------ remapping CAD appearances

NAMED_COLORS = {"white": "#EDEDEA", "black": "#151515", "gray": "#9A9A98", "grey": "#9A9A98",
                "light gray": "#C8C8C6", "dark gray": "#4A4A4A", "red": "#B3261E", "blue": "#2F5DA8",
                "green": "#3E7D4E", "yellow": "#E3B92B", "orange": "#E0662A", "beige": "#D8CBB0",
                "silver": "#C0C0C0"}


def _color_from_name(name, color):
    """CAD exports often lose the .mtl (renamed file), leaving Blender's default grey 0.8.
    Recover the intended colour from words like '(White)' in the appearance name."""
    c = tuple(color)[:3]
    if all(abs(x - 0.8) < 1e-3 for x in c):
        n = name.lower().replace("_", " ")
        for word in sorted(NAMED_COLORS, key=len, reverse=True):
            if word in n:
                return U.hex_to_linear(NAMED_COLORS[word])
    return color


def material_for_source(name, color, process="injection", fdm_axis="Z"):
    """Material for a CAD appearance name (Fusion, SolidWorks, Onshape...): library first.

    The name and process decide the *kind* (injection VDI texture, FDM, SLA, translucent,
    clear, rubber, silicone, soft-touch, paint, metal + finish); the library is searched for an
    adequate material of that kind and colour (see _lib_or_build), and the procedural builder
    is used only when none qualifies. process: how the *plastic* parts are made — 'injection'
    (VDI textures), 'fdm' (layer lines) or 'sla'. CAD names rarely say this, so ask the user.
    fdm_axis: build direction of the layer lines; library FDM materials are layered along Z, so
    any other axis is built procedurally.
    """
    import re
    color = _color_from_name(name, color)
    col = _color(color)
    n = name.lower().replace("_", " ")
    tag = "SRC_" + "".join(ch if ch.isalnum() else "_" for ch in name)[:40]
    L = _lib_or_build
    if any(k in n for k in ("translucent", "frosted", "diffuser", "light pipe")):
        return L(lambda: translucent_plastic(tag, color, frost=0.5), col, 10.0,
                 prefix="enc:", catalog="Enclosure/Frosted")
    if any(k in n for k in ("transparent", "clear", "glass")):
        return L(lambda: glass(tag, color), col, 10.0, prefix="enc:", catalog="Enclosure/Clear")
    if "rubber" in n or "tpu" in n or "elastomer" in n:
        return L(lambda: rubber(tag, color), col, 8.0, prefix="enc:", tags_any=("rubber", "tpu", "epdm"))
    if "silicone" in n:
        return L(lambda: silicone(tag, color), col, 8.0, prefix="enc:", tags_any=("silicone",))
    if "anodized" in n or "anodised" in n:
        return L(lambda: metal(tag, "aluminum", "bead_blast", anodize=color), col, 8.0, key_prefix="enc:alu_anod")
    if "aluminum" in n or "aluminium" in n:
        fin = "brushed" if "brushed" in n else ("polished" if "polished" in n else "bead_blast")
        return L(lambda: metal(tag, "aluminum", fin), None, key_prefix="enc:alu_",
                 tags_all=("metal", "aluminum", fin), exclude=("legacy:", "enc:alu_anod"))
    if "stainless" in n:
        return L(lambda: metal(tag, "stainless", "satin"), None, key_prefix="enc:ss_", tags_any=("brushed", "satin"))
    if "steel" in n or "metal" in n or "zinc" in n:
        fin = "polished" if ("polished" in n or "chrome" in n) else "satin"
        return L(lambda: metal(tag, "steel", fin), None, prefix="enc:",
                 tags_all=("metal",), tags_any=("chrome",) if fin == "polished" else ("stainless", "steel"))
    for k in ("chrome", "brass", "copper", "gold", "nickel", "titanium"):
        if k in n:
            return L(lambda k=k: metal(tag, k, "polished" if k == "chrome" else "satin"), None,
                     prefix="enc:", tags_all=("metal", k))
    if process == "fdm" or re.search(r"\b(pla|petg|fdm|3d print\w*|asa)\b", n):
        if fdm_axis != "Z":
            m = fdm_print(tag, color, axis=fdm_axis); m["bpr_source"] = "built"
            return m
        return L(lambda: fdm_print(tag, color), col, 6.0, prefix="enc:", tags_any=("fdm",))
    if process == "sla":
        return L(lambda: resin_sla(tag, color), col, 6.0, prefix="enc:", tags_any=("sla",))
    if "paint" in n or "powder" in n:
        return L(lambda: paint(tag, color, gloss=0.8 if "gloss" in n else 0.2), col, 6.0,
                 prefix="enc:", tags_any=("powder coat",))
    if "glossy" in n or "polished" in n:
        return L(lambda: plastic(tag, color, "glossy"), col, 6.0, prefix="enc:",
                 tags_any=("glossy", "polished"), exclude=("legacy:", "enc:pmma", "enc:pc_clear"))
    if "soft" in n:
        return L(lambda: soft_touch(tag, color), col, 6.0, prefix="enc:", tags_any=("soft-touch",))
    if "textured" in n or "rough" in n:
        return L(lambda: plastic(tag, color, "vdi36"), col, 6.0, prefix="enc:", finish="vdi36")
    return L(lambda: plastic(tag, color, "vdi30"), col, 6.0, prefix="enc:", finish="vdi30")


def assign_from_source_names(objects, overrides=None, process="injection", inlay="ink"):
    """Replace every material on `objects` by a library material chosen from its name.

    overrides: {source_material_name: callable(color)->Material or Material}
    Returns the mapping table (source name, material, family, where it came from: "library
    <key> (ΔE …)" or "built") so it can be shown to the user for confirmation.
    """
    overrides = overrides or {}
    table, cache = [], {}
    # Logo letters / icons (INLAY_* from bpr_import.name_parts, Inlay_NN from bpr_organize): CAD often gives them the
    # housing's metal; satin metal vanishes against white plastic under soft light, so default
    # to dark ink (Alex's choice for Florence). inlay="source" keeps the CAD appearance.
    if inlay != "source":
        ink_hex = inlay if isinstance(inlay, str) and inlay.startswith("#") else "#2B2B2C"
        ink_mat = _lib_or_build(lambda: ink("SRC_inlay_ink", ink_hex), _color(ink_hex), 6.0,
                                prefix="enc:", tags_any=("ink",))
        is_inlay = lambda o: o.name.upper().startswith("INLAY") or o.get("bpr_part") == "Inlay"
        for o in objects:
            if is_inlay(o):
                for slot in o.material_slots:
                    slot.material = ink_mat
        if any(is_inlay(o) for o in objects):
            table.append(("INLAY_* parts", ink_mat.name, "ink", ink_mat.get("bpr_source", "")))
    for o in objects:
        for slot in o.material_slots:
            src = slot.material
            if src is None or src.get("bpr_family"):
                continue
            if src.name not in cache:
                col = U.material_base_color(src)
                ov = overrides.get(src.name)
                if callable(ov):
                    new = ov(col)
                elif ov is not None:
                    new = ov
                else:
                    new = material_for_source(src.name, col, process)
                cache[src.name] = new
                pick = dict(LAST_PICK) if not ov else {"source": "override"}
                src_txt = (f"library {pick['key']} (ΔE {pick['de']})" if pick.get("source") == "library"
                           else pick.get("source", new.get("bpr_source", "")))
                table.append((src.name, new.name, new.get("bpr_family", ""), src_txt))
            slot.material = cache[src.name]
    return table

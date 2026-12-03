"""Organise an imported product: find the boards and the enclosure parts, name them, build the tree.

    import bpr_organize as ORG
    plan = ORG.organize(dry_run=True)          # read-only: what would be created (and object counts)
    rep = ORG.organize(product_name="SensorHub", boards={"BaseBoard": "BB", "SensorBoard": "SB"})
    rep = ORG.organize(join_layers=True)       # one object per PCB layer: much lighter scenes

Why: an OBJ export arrives as thousands of objects named Via.1234, Track.0042, ComponentBody.117,
"Case Final Sensorhub.003", with no hierarchy. Nobody can hide "the rear cover", isolate "the
base board's capacitors" or explode "the screws" in that list. This stage gives every part a
name, a category and a place in a collection tree, the first step after normalising. It is a
first pass: the report lists what it was unsure of (Part_*, Other) and the user refines.

Names and collections are in English. Layout (one root per product, `P` = board prefix):

    <Product>
      Housing            Housing, Cover_Front_NN, Cover_<side>
      Front Panel        Inlay_*, LightPipe_*, Window_*, Spacer_*, Faceplate_*, Button_*
      Rear Closure       Cover_Rear, Mount_Plate_*, rear parts
      Internal           Bracket_*, Plate_*, Gasket_*
      External           Cable_Gland_*, Cap_<side>_*, Mount_*, Part_*
      Fasteners          Screw_<Front|Rear|PCB|side>_M3x8_01, Nut_M3_*, Insert_M3_*
      Review             Outlier_* (far larger than the product: stray planes, wrong-scale leftovers)
      Boards
        <BoardName>      (e.g. BaseBoard, prefix BB)
          P · Core              P_Core_1..n          (stack-up pieces, top to bottom)
          P · Solder Mask       P_Mask_Top / P_Mask_Bottom
          P · Copper
            P · Copper L1 · Top      P_Track_L1_001, P_Arc_L1_001, P_Plane_L1_001, P_Pad_Top_001,
            P · Copper L2 · Inner    net-named copper keeps its net: P_+VBUS
            P · Copper Ln · Bottom
          P · Vias              P_Via_0001
          P · THT Pads          P_Pad_THT_01
          P · Silkscreen Top / Bottom   P_Silk_Top_001
          P · Fiducials & Test Points   P_FID1, P_TP10 (designators kept)
          P · Components
            P · Capacitors      P_C_0402_01      (chip code from the footprint)
            P · Resistors       P_R_0402_01
            P · Inductors       P_L_0402_01
            P · Crystals        P_Crystal_2016_01
            P · Passives        P_Passive_1x1mm_01
            P · ICs             P_IC_6x8mm_01
            P · Semiconductors  P_SOT23_01, P_Diode_SOD123_01, P_LED_0603_01
            P · Connectors      P_Connector_USB_C_01, P_Pin_Header_1x3_01, P_Connector_1.27mm_2x5_01,
                                P_Connector_FPC_8p_01, P_Connector_UFL_01
            P · Modules         P_Module_17.7x15.8mm_01, P_SIM_Holder_01
            P · Other           P_Part_1.5x3.2mm_01
          P · Solder            (filled later by bpr_pcb.add_solder)

How boards are found: PCB layer objects are recognised by the exporter's names (bpr_pcb
NAME_RULES: Altium Via/Track/Arc/PolyRegion/Pad/Silk/Core/Solder_*/TP/FID/ComponentBody, KiCad
.Cu/mask/silk...). Core pieces whose boxes overlap form one board; its normal is the thinnest
direction of the core (PCA, so boards mounted vertically inside a case work), its top is the side
of the top solder mask (else the side with most component bodies). Every PCB object goes to the
board whose footprint contains it; loose meshes in the board's own source collection that sit
on it (shield cans, heatsinks) join it as components. Copper layers are the faces of the core
slab stack (outer faces + one level per slab gap), top to bottom; copper objects spanning several
levels are split into shells, and shells still crossing the stack (plated slots, barrels) go to
THT pads. Levels without copper get no collection. Board names come from the source collection ("BaseBoard",
"SensorBoard"; generic names like "Collection"/"PCB" are ignored), prefixes from the initials of
the name (BaseBoard -> BB); `boards=` overrides both.

How components are built: an EDA export writes each 3D body of a part as its own object (an
0402 capacitor = ceramic body + terminations; a header = housing + pins). Bodies are grouped
when one body's centre lies inside another body's footprint on the same side of the board
(bodies of one part share their centre or sit inside the housing), never by mere box contact
(neighbours on a dense board touch). Each group is joined into one object that keeps every
body's material in its own slot (joined at data level with bmesh: bpy.ops.object.join walks
the whole view layer per call, ~1 s each on a 5 000-object board). The category comes from:
the package body (largest single-shell non-metal body; terminations are multi-shell or wrap
the ends), the footprint (chip codes, SOT/SOD packages, crystal sizes), the part's own height
(two-terminal chips taller than a resistor of that size are MLCCs — exporters paint R and C the
same, so colour cannot separate them; metal-only chips are inductors), leads (thin metal well
below the body height, body clearly shorter than the footprint = SOT/SOD), a metal lid over a
rectangular footprint (crystal), the contact pitch (pins clustered into columns/rows: 2.54 mm
header, 2.0/1.27/1.25/1.0 mm connectors, <= 0.55 mm FPC) and size (>= 9 mm flat = module).
Measured on the SensorHub base board against a hand-made tree: ~82 % of the matched parts
in the right category; misses are sensors (MEMS microphone, humidity) and odd packages.

Enclosure parts (everything that is not PCB): objects holding several disconnected shells are
split first (`split_loose`; small touching shells of one material stay together: a screw's
head and shank). Materials are judged by the material covering most faces (CAD exports list
every assembly material on each body). The front is the horizontal side carrying the
user-facing parts (light pipes, windows, inlays); without them -Y. Then: largest part =
Housing; large plates at the extremes = covers (metal ones outside = Mount_Plate); thin parts
(<= 0.6 mm) = Inlay; translucent = LightPipe (<= 12 mm) / Window; round metal parts = Screw
(head + shank, M size, length; on a board = Screw_PCB) / Nut / Insert; elastomers = Gasket;
thin rings and frames on the front = Spacer / Faceplate; small parts crossing the housing
wall = Button on the front, Cable_Gland when round (>= 8 mm), Cap_<side> elsewhere; inside
the housing = Bracket/Plate; outside = Mount. Unclear parts are Part_NN and listed for review.

Performance: thousands of named objects make Blender's outliner and undo slow. The report gives
the object count; on slower machines offer join_layers=True (copper, vias, silk, pads merged per
layer: ~4 000 objects -> ~15) and ASK before organising when the count is large. A 6 000-object
product (two boards + case) organises in ~15-20 s.
"""
import bpy
import bmesh
import math
import re
import numpy as np
from mathutils import Vector
import bpr_util as U

MM = 1e-3
SEP = " · "

GENERIC_COLLECTIONS = {"collection", "scene collection", "pcb", "case", "studio", "lights", "cam", "cameras",
                       "board", "default", "objects", "import", "imported", "product", "obj"}

# ------------------------------------------------------------------ PCB object recognition

PCB_NAME_RULES = [            # matched case-insensitively against the name without ".001"
    (r"^core$|^(board|pcb_board|substrate)$|edge[._]?cuts", "CORE"),
    (r"^solder_(top|bottom)$|^(f|b)[._]mask$|soldermask|^mask", "MASK"),
    (r"^silk|^(f|b)[._]silk|silkscreen|legend", "SILK"),
    (r"^via", "VIA"),
    (r"^tp\d+", "TESTPOINT"), (r"^fid", "FIDUCIAL"),
    (r"^pad", "PAD"),
    (r"^componentbody", "COMPONENT"),
    (r"^(track|arc|polyregion|region|fill|area)$|^net|^\+|(^|[._])(f|b|in\d+)[._]cu$|copper", "COPPER"),
    (r"^solder$|^pcb_solder", "SOLDER"),
]
MAT_RULES = [("silk", "SILK"), ("solder_t", "MASK"), ("solder_b", "MASK"), ("mask", "MASK"),
             ("core", "CORE"), ("fr4", "CORE"), ("copper", "COPPER")]


def _base(name):
    return re.sub(r"\.\d+$", "", name)


def pcb_class(o):
    """PCB layer class from the exporter's object name (or material), or None for anything that
    does not look like a PCB export (an enclosure body, a stray cube)."""
    b = _base(o.name)
    for rx, cls in PCB_NAME_RULES:
        if re.search(rx, b, re.IGNORECASE):
            return cls
    m = (o.active_material.name.lower() if o.active_material else "")
    for key, cls in MAT_RULES:
        if key in m:
            return cls
    return None


# ------------------------------------------------------------------ small geometry helpers

def _world_verts(o, max_n=200000):
    co = U.mesh_coords(o.data)
    if len(co) > max_n:
        co = co[np.random.default_rng(0).choice(len(co), max_n, replace=False)]
    m = np.array(o.matrix_world)
    return co @ m[:3, :3].T + m[:3, 3]


def _bbox(o):
    c = np.array([(o.matrix_world @ Vector(v))[:] for v in o.bound_box])
    return c.min(0), c.max(0)


def _material_rgb(mat):
    if mat is None:
        return (0.8, 0.8, 0.8)
    return tuple(U.material_base_color(mat)[:3])


def _initials(name):
    words = re.findall(r"[A-Z][a-z0-9]*|[a-z0-9]+", re.sub(r"[^A-Za-z0-9]+", " ", name))
    if len(words) >= 2:
        return "".join(w[0] for w in words[:3]).upper()
    return (words[0][:2] if words else "PCB").upper()


# ------------------------------------------------------------------ boards

class Board:
    def __init__(self, cores):
        self.cores = cores
        pts = np.concatenate([_world_verts(o, 20000) for o in cores])
        self.center = pts.mean(0)
        u, s, vt = np.linalg.svd(pts - self.center, full_matrices=False)
        self.n = vt[2] / np.linalg.norm(vt[2])        # thinnest direction
        self.a1, self.a2 = vt[0], vt[1]
        # a nearly square board with cut-outs has two almost equal in-plane variances: PCA then
        # turns its axes by a few degrees. When the board lies along the world axes (the normal
        # case after bpr_normalize) use those axes; PCA only for tilted boards.
        k = int(np.argmax(np.abs(self.n)))
        if abs(self.n[k]) > 0.9995:
            self.n = np.eye(3)[k] * np.sign(self.n[k])
            others = [i for i in range(3) if i != k]
            ext = np.ptp(pts[:, others], axis=0)
            i1, i2 = (others if ext[0] >= ext[1] else others[::-1])
            self.a1 = np.eye(3)[i1]
            self.a2 = np.cross(self.n, self.a1)
        else:
            self.a2 = np.cross(self.n, self.a1)
        self.center = (pts.min(0) + pts.max(0)) / 2      # bbox centre: stable under cut-outs
        q = pts - self.center
        self.lo1, self.hi1 = (q @ self.a1).min(), (q @ self.a1).max()
        self.lo2, self.hi2 = (q @ self.a2).min(), (q @ self.a2).max()
        d = q @ self.n
        self.dmin, self.dmax = d.min(), d.max()       # core extent along the normal
        self.name, self.prefix = None, None

    def local(self, p):
        q = np.asarray(p) - self.center
        return q @ self.a1, q @ self.a2, q @ self.n

    def contains(self, p, margin=2 * MM, depth=25 * MM):
        x, y, z = self.local(p)
        return (self.lo1 - margin <= x <= self.hi1 + margin and self.lo2 - margin <= y <= self.hi2 + margin
                and abs(z) <= depth)

    def orient_top(self, masks, bodies):
        """Make +n point to the top (component) side."""
        tops = [o for o in masks if "top" in o.name.lower() or o.name.lower().startswith("f")]
        ref = None
        if tops:
            ref = np.mean([self.local(_center(o))[2] for o in tops])
        elif bodies:
            ref = np.sum([np.sign(self.local(_center(o))[2]) for o in bodies])
        if ref is not None and ref < 0:
            self.n = -self.n
            self.a2 = -self.a2                         # keep a right-handed frame
            self.dmin, self.dmax = -self.dmax, -self.dmin


def _center(o):
    lo, hi = _bbox(o)
    return (lo + hi) / 2


def _file_stem():
    """Base name of the .blend without revision/normalise suffixes ("BaseBoard P1_norm" -> "BaseBoard")."""
    stem = bpy.path.display_name_from_filepath(bpy.data.filepath or "")
    stem = re.sub(r"(?i)[ _-]*(p\d+|rev\w*|v\d+|norm\w*|copy|final)(?=$|[ _-])", "", stem).strip(" _-")
    return re.sub(r"\s+", "", stem)


def find_boards(objs, boards=None):
    """Board objects found among `objs`: [(Board, [objects])]; objects not on any board are
    returned separately. `boards` maps a source collection name (or "Board_<i>") to a prefix,
    or to (name, prefix)."""
    cls = {o.name: pcb_class(o) for o in objs}
    cores = [o for o in objs if cls[o.name] == "CORE"]
    if not cores:
        masks = [o for o in objs if cls[o.name] == "MASK"]
        cores = masks
    # group overlapping core pieces (stack-up layers of one board)
    groups = []
    for o in cores:
        lo, hi = _bbox(o)
        for g in groups:
            if all(lo[k] <= g["hi"][k] + 0.5 * MM and g["lo"][k] <= hi[k] + 0.5 * MM for k in range(3)):
                g["objs"].append(o)
                g["lo"], g["hi"] = np.minimum(g["lo"], lo), np.maximum(g["hi"], hi)
                break
        else:
            groups.append({"objs": [o], "lo": lo, "hi": hi})
    result = []
    for g in groups:
        result.append((Board(g["objs"]), []))
    assigned, rest = set(), []
    for o in objs:
        c = cls[o.name]
        if c is None:
            continue
        p = _center(o)
        best = None
        for b, lst in result:
            if b.contains(p):
                x, y, z = b.local(p)
                d = abs(z)
                if best is None or d < best[0]:
                    best = (d, lst)
        if best:
            best[1].append(o)
            assigned.add(o.name)
    for o in objs:
        if o.name not in assigned:
            rest.append(o)
    # Loose meshes exported with a board (shield cans, heatsinks, modelled jumpers)
    # carry no PCB name; they join the board when they share its source collection
    # and sit on it.  Case parts never share the board's collection, which keeps
    # PCB screws and standoffs on the enclosure side.
    for i, (b, lst) in enumerate(result):
        colls = {c.name for o in lst for c in o.users_collection}
        for o in list(rest):
            if not ({c.name for c in o.users_collection} & colls) or not len(o.data.polygons):
                continue
            lo, hi = _bbox(o)
            size = max(hi - lo)
            if b.contains((lo + hi) / 2, margin=0.5 * MM, depth=8 * MM) and size <= 0.6 * max(b.hi1 - b.lo1, b.hi2 - b.lo2):
                rest.remove(o)
                lst.append(o)
                cls[o.name] = "COMPONENT"
    # names / prefixes
    used = set()
    for i, (b, lst) in enumerate(result):
        names = {}
        for o in b.cores:
            for c in o.users_collection:
                if c.name.lower() not in GENERIC_COLLECTIONS and not c.name.startswith(("PRODUCT", "BPR", "PL_")):
                    names[c.name] = names.get(c.name, 0) + 1
        if names:
            nm = max(names, key=names.get)
        elif len(result) == 1 and _file_stem():
            nm = _file_stem()          # single board in an anonymous import: name it after the file
        else:
            nm = f"Board_{i + 1}" if len(result) > 1 else "Board"
        ov = (boards or {}).get(nm) or (boards or {}).get(f"Board_{i + 1}")
        if isinstance(ov, (tuple, list)):
            nm, pre = ov
        elif isinstance(ov, str):
            pre = ov
        else:
            pre = _initials(nm) if nm not in ("Board",) and not nm.startswith("Board_") else ("PCB" if len(result) == 1 else f"P{i + 1}")
        while pre in used:
            pre = pre + str(i + 1)
        used.add(pre)
        b.name, b.prefix = re.sub(r"\s+", "", nm), pre
        masks = [o for o in lst if cls[o.name] == "MASK"]
        bodies = [o for o in lst if cls[o.name] == "COMPONENT"]
        b.orient_top(masks, bodies)
    return result, rest, cls


# ------------------------------------------------------------------ components

CHIP_CODES = [("01005", 0.4, 0.2), ("0201", 0.6, 0.3), ("0402", 1.0, 0.5), ("0603", 1.6, 0.8),
              ("0805", 2.0, 1.25), ("1206", 3.2, 1.6), ("1210", 3.2, 2.5), ("1812", 4.5, 3.2),
              ("2010", 5.0, 2.5), ("2512", 6.3, 3.2)]
CRYSTAL_CODES = [("1612", 1.6, 1.2), ("2016", 2.0, 1.6), ("2520", 2.5, 2.0), ("3225", 3.2, 2.5),
                 ("5032", 5.0, 3.2), ("7050", 7.0, 5.0)]
# (name, overall L, overall W, tolerance, max height): leaded discrete packages, overall size
PACKAGES = [("SOD523", 1.6, 0.8, 0.2, 0.75), ("SOD323", 2.5, 1.3, 0.3, 1.1), ("SOD123", 3.7, 1.6, 0.35, 1.35),
            ("SMA", 5.2, 2.6, 0.4, 2.4), ("SMB", 5.4, 3.6, 0.4, 2.4),
            ("SOT323", 2.1, 2.0, 0.25, 1.1), ("SOT23", 2.95, 2.6, 0.35, 1.3), ("SOT89", 4.5, 4.1, 0.4, 1.7),
            ("SOT223", 6.7, 7.0, 0.5, 1.9)]
METAL = {"metal_tin", "metal_nickel", "gold"}
HOUSING = {"plastic_white", "plastic_natural", "plastic_dark", "colored_plastic"}
DARK = {"epoxy_black", "plastic_dark"}

CATEGORY_COLL = {"cap": "Capacitors", "res": "Resistors", "ind": "Inductors", "xtal": "Crystals",
                 "pas": "Passives", "ic": "ICs", "semi": "Semiconductors", "conn": "Connectors",
                 "mod": "Modules", "other": "Other"}


def _family(mat):
    import bpr_materials as M
    if mat is None:
        return "colored_plastic"
    n = mat.name.lower()
    if mat.get("bpr_key", "").startswith("cmp:"):
        return mat["bpr_key"][4:]
    if any(k in n for k in ("gold", "plating", "metal", "pin", "steel", "nickel", "tin")):
        if "gold" in n:
            return "gold"
        return "metal_tin"
    if "plastic black" in n or "black conn" in n:
        return "plastic_dark"
    if "plastic white" in n or "white conn" in n:
        return "plastic_white"
    if "module cap" in n or "shield" in n:
        return "metal_nickel"
    rgb = _material_rgb(mat)
    fam = M.classify_component_color(rgb, mat.name)
    if fam == "gold" and max(rgb) < 0.6:
        # Dark amber/brown flat colours are MLCC or tantalum bodies, not plating.
        return "ceramic_tan"
    return fam


def _pieces(o):
    """Centres (world) and sizes of the loose shells of a mesh (pins inside one body)."""
    me = o.data
    nv = len(me.vertices)
    if nv == 0:
        return []
    ed = np.empty(len(me.edges) * 2, np.int64); me.edges.foreach_get("vertices", ed); ed = ed.reshape(-1, 2)
    parent = np.arange(nv)
    while True:
        a, b = parent[ed[:, 0]], parent[ed[:, 1]]
        m = np.minimum(a, b)
        new = parent.copy()
        np.minimum.at(new, ed[:, 0], m); np.minimum.at(new, ed[:, 1], m)
        new = new[new]
        if (new == parent).all():
            break
        parent = new
    co = _world_verts(o, nv + 1)
    out = []
    for lab in np.unique(parent):
        p = co[parent == lab]
        lo, hi = p.min(0), p.max(0)
        out.append(((lo + hi) / 2, hi - lo))
    return out


def _group_bodies(board, bodies):
    """Group component bodies into parts: a body belongs to the largest body whose in-plane
    footprint contains its centre on the same side of the board."""
    info = []
    for o in bodies:
        lo, hi = _bbox(o)
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        loc = np.array([board.local(c) for c in corners])
        l1, h1 = loc[:, 0].min(), loc[:, 0].max()
        l2, h2 = loc[:, 1].min(), loc[:, 1].max()
        d1, d2 = loc[:, 2].min(), loc[:, 2].max()
        info.append({"o": o, "l1": l1, "h1": h1, "l2": l2, "h2": h2, "d1": d1, "d2": d2,
                     "c1": (l1 + h1) / 2, "c2": (l2 + h2) / 2, "area": (h1 - l1) * (h2 - l2),
                     "vol": (h1 - l1) * (h2 - l2) * max(d2 - d1, 1e-6)})
    order = sorted(range(len(info)), key=lambda i: -info[i]["area"])
    owner = list(range(len(info)))
    tol = 10e-6
    for i in order:
        bi = info[i]
        best = None
        for j in order:
            if j == i:
                continue
            bj = info[j]
            # strict order (larger area, ties by index): two bodies with the same footprint
            # (a body and its coating) must not pick each other — that is a cycle
            if (bj["area"], -j) <= (bi["area"], -i):
                continue
            if not (bj["l1"] - tol <= bi["c1"] <= bj["h1"] + tol and bj["l2"] - tol <= bi["c2"] <= bj["h2"] + tol):
                continue
            if np.sign(bi["d1"] + bi["d2"]) != np.sign(bj["d1"] + bj["d2"]):
                continue
            if bi["d1"] > bj["d2"] + 0.3 * MM or bj["d1"] > bi["d2"] + 0.3 * MM:
                continue                                 # stacked far apart along the normal
            if best is None or (bj["area"], -j) < (info[best]["area"], -best):
                best = j                                 # the smallest container
        if best is not None:
            owner[i] = best

    def root(i):
        while owner[i] != i:
            i = owner[i]
        return i
    groups = {}
    for i in range(len(info)):
        groups.setdefault(root(i), []).append(info[i])
    return list(groups.values())


def _near(value, target, tol):
    return abs(value - target) <= tol


def _chip_code(L, W, codes, rel=0.2):
    for code, l, w in codes:
        if _near(L, l, rel * l + 0.05) and _near(W, w, rel * w + 0.05):
            return code
    return None


def _clusters(v, tol):
    v = np.sort(v)
    out = [[v[0]]]
    for x in v[1:]:
        if x - out[-1][-1] <= tol:
            out[-1].append(x)
        else:
            out.append([x])
    return [(float(np.mean(c)), len(c)) for c in out]


def _pitch_rows(pins, axis_len):
    """Contacts per row, rows and pitch (mm) from metal shell centres projected in-plane.

    One pin is often several shells (the leg, the bent foot, the contact spring), so
    centres are first merged into columns along the long axis and rows across it;
    the pitch is the median spacing of neighbouring columns.
    """
    if len(pins) < 2:
        return len(pins), 1, None
    pts = np.array([[p[0], p[1]] for p in pins])
    k = 0 if np.ptp(pts[:, 0]) >= np.ptp(pts[:, 1]) else 1
    cols = _clusters(pts[:, k], 0.2 * MM)
    if len(cols) < 2:
        return len(pins), 1, None
    d = np.diff([c for c, _ in cols])
    d = d[d > 0.3 * MM]
    if not len(d):
        return len(pins), 1, None
    pitch = float(np.median(d))
    across = _clusters(pts[:, 1 - k], 0.35 * MM)
    top = max(c for _, c in across)
    rows = [r for r in across if r[1] >= max(2, 0.8 * top)]
    n_rows = max(1, len(rows))
    n_per_row = max(1, int(round(np.ptp([c for c, _ in cols]) / pitch)) + 1)
    return n_per_row, n_rows, pitch / MM


# Highest body (mm) a chip resistor reaches for each size code; taller two-terminal
# chips of the same footprint are MLCC capacitors (whose height is close to their
# width).  Colour cannot tell them apart: exporters often paint both the same.
CHIP_R_HMAX = {"01005": 0.16, "0201": 0.27, "0402": 0.42, "0603": 0.55, "0805": 0.7,
               "1206": 0.75, "1210": 0.75, "2010": 0.75, "2512": 0.75}
LIGHT_HOUSING = {"plastic_white", "plastic_natural"}
DIAG = {}   # measurements of the last classify_component call (for reports and tuning)


def _shells(x):
    if "shells" not in x:
        x["shells"] = _pieces(x["o"]) if len(x["o"].data.vertices) < 20000 else []
    return x["shells"]


def _main_body(group):
    """Package body of a part: the largest single-shell body, preferring non-metal.

    Terminations and leads are metal and come either as one object with several
    shells (both end caps of a chip) or as a full-length shell wrapped around the
    body, so the largest object by bounding box is often the metal, not the body.
    """
    def score(x):
        single = len(_shells(x)) <= 1
        return (x["fam"] not in METAL, single, x["vol"])
    return max(group, key=score)


def classify_component(group, board):
    """(category key, base name) for one group of bodies."""
    l1 = min(b["l1"] for b in group); h1 = max(b["h1"] for b in group)
    l2 = min(b["l2"] for b in group); h2 = max(b["h2"] for b in group)
    d1 = min(b["d1"] for b in group); d2 = max(b["d2"] for b in group)
    a, b_ = (h1 - l1) / MM, (h2 - l2) / MM
    L, W = max(a, b_), min(a, b_)
    # Height of the part: its own thickness, capped by how far it rises above the
    # core (through-hole pins make the thickness meaningless).  Measuring from the
    # core alone would add pad + paste (~0.1 mm), enough to turn a 0402 resistor
    # (0.35-0.4 mm) into a capacitor (0.5 mm).
    above = (d2 / MM - board.dmax / MM) if d2 > 0 else (-d1 / MM + board.dmin / MM)
    H = min((d2 - d1) / MM, above)
    DIAG.clear()
    fams = {}
    for x in group:
        f = x.get("fam") or _family(x["o"].active_material)
        x["fam"] = f
        fams[f] = fams.get(f, 0.0) + x["vol"]
    if L < 0.05:
        return "other", "Part_tiny"
    main = _main_body(group)
    mf = main["fam"]
    if mf == "gold" and len(group) >= 2 and len(_shells(main)) <= 1 and all(
            len(_shells(x)) >= 2 for x in group if x is not main and x["fam"] in METAL):
        mf = "ceramic_tan"   # amber body painted "gold" between split terminations/leads
    mL = max(main["h1"] - main["l1"], main["h2"] - main["l2"]) / MM
    mW = min(main["h1"] - main["l1"], main["h2"] - main["l2"]) / MM
    body_ratio = (mL * mW) / max(L * W, 1e-9)       # < ~0.75: leads stick out
    has_metal = any(f in METAL for f in fams)
    nonmetal_main = mf not in METAL
    dims = f"{L:.1f}x{W:.1f}mm".replace(".0x", "x").replace(".0mm", "mm")
    mats = " ".join((x["o"].active_material.name.lower() if x["o"].active_material else "") for x in group)

    # --- large flat parts: modules (substrate + shield can) and SIM holders
    if _near(L, 15.0, 2.5) and _near(W, 13.5, 2.5) and H < 2.2 and mf in METAL | {"metal_nickel"}:
        return "mod", "SIM_Holder"
    if L >= 9.0 and W >= 6.0 and H <= 3.5 and mf not in LIGHT_HOUSING and mf != "plastic_dark":
        return "mod", f"Module_{dims}"
    if "mask" in mats and L >= 6.0:
        return "mod", f"Module_{dims}"

    # --- fixed-geometry RF / USB connectors
    if _near(L, 8.94, 0.5) and _near(W, 7.35, 0.6) and has_metal:
        return "conn", "Connector_USB_C"
    if _near(L, 3.1, 0.3) and _near(W, 3.0, 0.3) and _near(H, 1.25, 0.35) and "gold" in fams \
            and mf not in DARK:
        return "conn", "Connector_UFL"

    # --- crystals: a metal lid covering most of the footprint, on top
    xc = _chip_code(L, W, CRYSTAL_CODES, 0.15)
    if xc and H <= 1.3 and len(group) >= 2 and L >= 1.15 * W:   # crystals are never square
        for x in group:
            if x["fam"] in METAL and len(_shells(x)) <= 1 and x is not None:
                xl = (x["h1"] - x["l1"]) * (x["h2"] - x["l2"]) / (MM * MM)
                if xl >= 0.6 * L * W and abs(max(abs(x["d1"]), abs(x["d2"])) - max(abs(d1), abs(d2))) < 0.05 * MM:
                    return "xtal", f"Crystal_{xc}"

    # --- LEDs
    if "led_lens" in fams:
        code = _chip_code(L, W, CHIP_CODES)
        return "semi", f"LED_{code or dims}"

    # --- connectors: tall plastic housing, or a housing whose pins sit on a pitch
    housing = mf in HOUSING and nonmetal_main
    if housing and (H >= 1.4 or (mf in LIGHT_HOUSING and L >= 3.0)):
        pins = []
        for x in group:
            if x["fam"] in METAL:
                for c, sz in _shells(x):
                    p1, p2, _ = board.local(c)
                    pins.append((p1, p2, sz))
        n, rows, pitch = _pitch_rows(pins, L)
        if pitch:
            if _near(pitch, 2.54, 0.15):
                return "conn", (f"Pin_Header_{rows}x{n}" if rows <= 2 else f"Header_{dims}")
            if pitch <= 0.55 and n * rows >= 4:
                return "conn", f"Connector_FPC_{n * rows}p"
            for std in (2.0, 1.27, 1.25, 1.0, 0.8, 0.5):
                if _near(pitch, std, 0.03 if std in (1.27, 1.25) else 0.08):
                    tag = f"{std:g}mm"
                    return "conn", (f"Connector_{tag}_{rows}x{n}" if rows > 1 else f"Connector_{tag}_{n}p")
        return "conn", f"Connector_{dims}"
    if mf in DARK and H >= 3.0 and has_metal:
        return "conn", f"Connector_{dims}"

    # --- leaded small-outline packages (diodes, transistors): thin leads stick out
    # of a moulded body.  Chip terminations are as tall as the body and only
    # wrap its ends, so a short body alone does not mean "leaded".
    metal_h = max(((x["d2"] - x["d1"]) / MM for x in group if x["fam"] in METAL), default=0.0)
    leaded = nonmetal_main and metal_h < 0.6 * H and (body_ratio < 0.78 or mL < 0.85 * L)
    DIAG.update(L=round(L, 2), W=round(W, 2), H=round(H, 2), mf=mf, mL=round(mL, 2), br=round(body_ratio, 2),
                mh=round(metal_h, 2), leaded=leaded)
    if nonmetal_main:
        for name, pl, pw, tol, hmax in PACKAGES:
            if _near(L, pl, tol) and _near(W, pw, tol) and H <= hmax and leaded:
                if name.startswith("SOD") or name in ("SMA", "SMB"):
                    return "semi", f"Diode_{name}"
                return "semi", name

    # --- two-terminal chips: height separates R from C, metal-only bodies are L
    code = _chip_code(L, W, CHIP_CODES, 0.2)
    if code and len(group) <= 3 and not leaded and metal_h >= 0.5 * H:
        if not nonmetal_main or mf == "ferrite":
            return "ind", f"L_{code}"
        if H > CHIP_R_HMAX.get(code, 0.7) + 0.02:
            return "cap", f"C_{code}"
        return "res", f"R_{code}"

    if mf in DARK:
        return "ic", f"IC_{dims}"
    if not nonmetal_main and W >= 1.0 and L <= 6.0:
        return "pas", f"Passive_{dims}"
    return "other", f"Part_{dims}"


def _join(objs, name):
    """Join objects into the largest one, keeping every material as its own slot.

    Done at data level with bmesh: bpy.ops.object.join walks the whole view layer
    on every call (~1 s each in a 5000-object board, minutes for a full board),
    while this costs only the vertices involved.  Custom split normals are not
    carried over; the shading pass recomputes smooth/flat shading afterwards.
    """
    objs = [o for o in objs if o is not None]
    if len(objs) == 1:
        objs[0].name = name
        return objs[0]
    active = max(objs, key=lambda o: len(o.data.polygons))
    inv = active.matrix_world.inverted()
    mats = []
    bm = bmesh.new()
    for o in objs:
        me = o.data.copy()
        me.transform(inv @ o.matrix_world)
        slot_map = []
        for slot in (o.material_slots or [None]):
            m = slot.material if slot is not None else None
            if m not in mats:
                mats.append(m)
            slot_map.append(mats.index(m))
        n = len(me.polygons)
        if n:
            idx = np.empty(n, np.int32)
            me.polygons.foreach_get("material_index", idx)
            idx = np.asarray(slot_map, np.int32)[np.clip(idx, 0, len(slot_map) - 1)]
            me.polygons.foreach_set("material_index", idx)
        bm.from_mesh(me)
        bpy.data.meshes.remove(me)
    new = bpy.data.meshes.new(name)
    bm.to_mesh(new)
    bm.free()
    for m in mats:
        new.materials.append(m)
    old = active.data
    active.data = new
    for slot in active.material_slots:
        slot.link = "DATA"
    if old.users == 0:
        bpy.data.meshes.remove(old)
    for o in objs:
        if o is active:
            continue
        me = o.data
        bpy.data.objects.remove(o)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)
    active.name = name
    return active


# ------------------------------------------------------------------ collections

def _coll(name, parent):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
    if parent is not None and c.name not in parent.children:
        parent.children.link(c)
    c["bpr_role"] = c.get("bpr_role", "product")
    return c


def _move(o, coll):
    for c in list(o.users_collection):
        if c is not coll:
            c.objects.unlink(o)
    if o.name not in coll.objects:
        coll.objects.link(o)


# ------------------------------------------------------------------ one board

def _copper_levels(board, copper):
    """Depth levels (along the board normal) of the copper layers, top to bottom.

    Exporters write the dielectric as one slab per layer pair (Altium: three "Core"
    pieces for a 4-layer board, with the inner copper in the gaps between them).
    The levels are therefore the outer faces of the stack plus one level per
    slab-to-slab interface.  Clustering copper depths instead fails because inner
    planes often arrive merged into one object together with outer-layer copper,
    leaving no object centred on the inner levels.  Clustering is only the
    fallback for a single slab.
    """
    slabs = []
    for c in board.cores:
        lo, hi = _bbox(c)
        a, b = board.local(lo)[2], board.local(hi)[2]
        slabs.append((max(a, b), min(a, b)))
    slabs.sort(reverse=True)
    if len(slabs) >= 2:
        levels = [slabs[0][0] + 40e-6]
        for (t0, b0), (t1, b1) in zip(slabs, slabs[1:]):
            levels.append((b0 + t1) / 2)
        levels.append(slabs[-1][1] - 40e-6)
        return levels
    if not copper:
        return []
    ds = np.array(sorted({round(board.local(_center(o))[2] / (5e-6)) * 5e-6 for o in copper}, reverse=True))
    levels = [[ds[0]]]
    for d in ds[1:]:
        if levels[-1][-1] - d > 40e-6:
            levels.append([d])
        else:
            levels[-1].append(d)
    return [float(np.mean(l)) for l in levels]


def _depth_span(board, o):
    lo, hi = _bbox(o)
    a, b = board.local(lo)[2], board.local(hi)[2]
    return min(a, b), max(a, b)


def organize_board(board, objs, cls, root, join_layers=False, join_components=True):
    P = board.prefix
    bcoll = _coll(board.name, root)
    bcoll["bpr_board"] = P
    name = lambda s: f"{P}{SEP}{s}"
    rep = {"board": board.name, "prefix": P, "layers": {}, "components": {}}
    by = {}
    for o in objs:
        by.setdefault(cls[o.name], []).append(o)
    for o in objs:
        o["src_name"] = o.get("src_name", o.name)
        o["bpr_board"] = P
        o["bpr_class"] = cls[o.name]
        if o.parent is None and board.cores and board.cores[0].parent is not None:
            pass
    side = lambda o: "T" if board.local(_center(o))[2] >= 0 else "B"
    spans = lambda o: (lambda lo, hi: (min(board.local(lo)[2], board.local(hi)[2]) < board.dmin + 0.05 * MM
                                       and max(board.local(lo)[2], board.local(hi)[2]) > board.dmax - 0.05 * MM))(*_bbox(o))

    def place(lst, coll_name, base, digits=3, parent=bcoll, keep=None):
        if not lst:
            return None
        c = _coll(name(coll_name), parent)
        lst = sorted(lst, key=lambda o: tuple(np.round(board.local(_center(o))[:2], 4)))
        for i, o in enumerate(lst, 1):
            _move(o, c)
            o.name = keep(o) if keep else (f"{P}_{base}_{i:0{digits}d}" if len(lst) > 1 else f"{P}_{base}")
        rep["layers"][c.name] = len(lst)
        if join_layers and len(lst) > 1:
            j = _join(lst, f"{P}_{base}s" if not base.endswith("s") else f"{P}_{base}")
            rep["layers"][c.name] = f"{len(lst)} joined"
            return [j]
        return lst

    # core (top to bottom) and mask
    cores = sorted(by.get("CORE", []), key=lambda o: -board.local(_center(o))[2])
    for o in cores:
        o["bpr_side"] = "T"
    place(cores, "Core", "Core", digits=1)
    for o in by.get("MASK", []):
        o["bpr_side"] = side(o)
    mc = _coll(name("Solder Mask"), bcoll)
    for o in by.get("MASK", []):
        _move(o, mc)
        o.name = f"{P}_Mask_{'Top' if o['bpr_side'] == 'T' else 'Bottom'}"
    if by.get("MASK"):
        rep["layers"][mc.name] = len(by["MASK"])
    # copper by level
    copper = by.get("COPPER", [])
    pads = by.get("PAD", [])
    tht = [o for o in pads if spans(o)]
    smd = [o for o in pads if o not in tht]
    levels = _copper_levels(board, copper + smd)
    nL = len(levels)
    # Objects holding copper of several layers (inner planes exported together with
    # outer pours) are split into loose parts so each part lands on its own layer.
    if nL >= 2:
        step = min(abs(a - b) for a, b in zip(levels, levels[1:]))
        multi = [o for o in copper if (lambda lo, hi: hi - lo > 0.75 * step)(*_depth_span(board, o))]
        for o in multi:
            copper.remove(o)
            for p in split_loose([o], min_faces=1):
                # still crossing the stack: plated slot or barrel, not a layer
                if (lambda lo, hi: hi - lo > 0.75 * step)(*_depth_span(board, p)):
                    tht.append(p)
                else:
                    copper.append(p)
    cu_root = _coll(name("Copper"), bcoll) if (copper or smd) else None
    per_level = {i: [] for i in range(nL)}
    for o in copper + smd:
        d = board.local(_center(o))[2]
        i = int(np.argmin([abs(d - l) for l in levels]))
        per_level[i].append(o)
    for i in range(nL):
        k = i + 1
        tag = "Top" if i == 0 else ("Bottom" if i == nL - 1 else "Inner")
        lst = per_level[i]
        if not lst:
            continue      # layer without exported copper (e.g. inner planes left out)
        coll = _coll(name(f"Copper L{k}{SEP}{tag}"), cu_root)
        counters = {}
        lst = sorted(lst, key=lambda o: tuple(np.round(board.local(_center(o))[:2], 4)))
        for o in lst:
            o["bpr_side"] = "T" if i == 0 else ("B" if i == nL - 1 else "IN")
            o["bpr_layer"] = k
            b = _base(o["src_name"])
            if o in smd:
                kind = f"Pad_{'Top' if i == 0 else ('Bottom' if i == nL - 1 else f'L{k}')}"
                o["bpr_class"] = "PAD"
            elif b.startswith(("Net", "+")):
                o.name = f"{P}_{b}"
                _move(o, coll)
                continue
            elif b.startswith("Arc"):
                kind = f"Arc_L{k}"
            elif b.startswith(("PolyRegion", "Region", "Fill", "Area")):
                kind = f"Plane_L{k}"
            else:
                kind = f"Track_L{k}"
            counters[kind] = counters.get(kind, 0) + 1
            o.name = f"{P}_{kind}_{counters[kind]:03d}"
            _move(o, coll)
        rep["layers"][coll.name] = len(lst)
        if join_layers and len(lst) > 1:
            _join(lst, f"{P}_Copper_L{k}")
            rep["layers"][coll.name] = f"{len(lst)} joined"
    for o in tht:
        o["bpr_side"] = "THRU"
    place(tht, "THT Pads", "Pad_THT", digits=2)
    vias = by.get("VIA", [])
    for o in vias:
        o["bpr_side"] = "THRU" if spans(o) else side(o)
    place(vias, "Vias", "Via", digits=4)
    for s_, label in (("T", "Top"), ("B", "Bottom")):
        lst = [o for o in by.get("SILK", []) if side(o) == s_]
        for o in lst:
            o["bpr_side"] = s_
        place(lst, f"Silkscreen {label}", f"Silk_{label}")
    marks = by.get("TESTPOINT", []) + by.get("FIDUCIAL", [])
    for o in marks:
        o["bpr_side"] = side(o)
    place(marks, "Fiducials & Test Points", "", keep=lambda o: f"{P}_{_base(o['src_name'])}")
    sold = by.get("SOLDER", [])
    for o in sold:
        o["bpr_side"] = side(o)
    place(sold, "Solder", "Solder")
    # components
    bodies = by.get("COMPONENT", [])
    groups = _group_bodies(board, bodies)
    comp_root = _coll(name("Components"), bcoll) if groups else None
    named = {}
    for gi, g in enumerate(groups):
        if gi % 50 == 0:
            U.progress(f"organize: {board.name} components", gi, len(groups))
        cat, base = classify_component(g, board)
        g_side = "T" if np.mean([x["d1"] + x["d2"] for x in g]) >= 0 else "B"
        named.setdefault((cat, base), []).append((g, g_side))
    for (cat, base), lst in sorted(named.items()):
        coll = _coll(name(CATEGORY_COLL[cat]), comp_root)
        lst.sort(key=lambda t: (t[1] != "T", round(t[0][0]["c1"], 3), round(t[0][0]["c2"], 3)))
        for i, (g, s_) in enumerate(lst, 1):
            nm = f"{P}_{base}_{i:02d}"
            objs_g = [x["o"] for x in g]
            fams = [x["fam"] for x in g]
            for x in g:
                x["o"]["bpr_family"] = x["fam"]
                x["o"]["bpr_side"] = s_
            if join_components and len(objs_g) > 1:
                o = _join(objs_g, nm)
            else:
                o = objs_g[0]
                o.name = nm
                for extra in objs_g[1:]:
                    extra.name = f"{nm}_body"
                    _move(extra, coll)
            _move(o, coll)
            o["bpr_class"], o["bpr_side"], o["bpr_board"] = "COMPONENT", s_, P
            o["bpr_component"] = base
            o["bpr_family"] = max(set(fams), key=fams.count)
            rep["components"][coll.name] = rep["components"].get(coll.name, 0) + 1
    return rep


# ------------------------------------------------------------------ enclosure parts

TRANSLUCENT = ("translucent", "transparent", "clear", "acrylic", "pmma", "glass", "diffuser", "lens", "light pipe", "lightpipe")
RUBBER = ("rubber", "silicone", "elastomer", "tpu", "tpe", "gasket", "foam", "epdm")
METALS = ("steel", "alumin", "brass", "metal", "zinc", "copper", "nickel", "chrome", "iron", "titan", "bronze")
M_SIZES = [1.6, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0]


def _merge_hardware_shells(o, bm, faces_by, keys, gap=0.05 * MM, small=30 * MM):
    """Group shells that are one piece of hardware: CAD often writes a screw's head and
    shank, or a nut on its screw, as separate closed shells that touch.  Shells merge when
    both are small (< 30 mm), share a material and their world bounding boxes touch.
    Returns the keys, merged ones as tuples."""
    mw = o.matrix_world
    box, mat = {}, {}
    for k in keys:
        co = np.array([(mw @ v.co)[:] for f in faces_by[k] for v in f.verts])
        box[k] = (co.min(0), co.max(0))
        mi = [f.material_index for f in faces_by[k]]
        mat[k] = max(set(mi), key=mi.count)
    parent = {k: k for k in keys}

    def root(k):
        while parent[k] != k:
            k = parent[k]
        return k
    sm = [k for k in keys if max(box[k][1] - box[k][0]) <= small]
    for i, a in enumerate(sm):
        for b in sm[i + 1:]:
            if mat[a] != mat[b]:
                continue
            (la, ha), (lb, hb) = box[a], box[b]
            if np.all(la <= hb + gap) and np.all(lb <= ha + gap):
                parent[root(b)] = root(a)
    groups = {}
    for k in keys:
        groups.setdefault(root(k), []).append(k)
    return [g[0] if len(g) == 1 else tuple(g) for g in groups.values()]


def split_loose(objs, min_faces=4):
    """Split objects made of several disconnected shells into one object per shell (CAD exports
    often write a whole sub-assembly — eight screws, a plate and its label — as one object).
    Shells that share space with each other (a nut on its screw) still become separate parts.
    Returns the new list of objects."""
    out = []
    for o in objs:
        me = o.data
        nv = len(me.vertices)
        if nv == 0 or len(me.polygons) < 2 * min_faces:
            out.append(o)
            continue
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.verts.ensure_lookup_table()
        lab = np.full(len(bm.verts), -1)
        n = 0
        for v in bm.verts:
            if lab[v.index] >= 0:
                continue
            stack = [v]
            lab[v.index] = n
            while stack:
                x = stack.pop()
                for e in x.link_edges:
                    w = e.other_vert(x)
                    if lab[w.index] < 0:
                        lab[w.index] = n
                        stack.append(w)
            n += 1
        if n < 2:
            bm.free()
            out.append(o)
            continue
        faces_by = {}
        for f in bm.faces:
            faces_by.setdefault(lab[f.verts[0].index], []).append(f)
        big = [k for k, fs in faces_by.items() if len(fs) >= min_faces]
        big = _merge_hardware_shells(o, bm, faces_by, big)
        if len(big) < 2:
            bm.free()
            out.append(o)
            continue
        src = o["src_name"] if "src_name" in o else o.name
        for i, k in enumerate(big):
            bm2 = bm.copy()
            keep = {f.index for kk in (k if isinstance(k, tuple) else (k,)) for f in faces_by[kk]}
            bm2.faces.ensure_lookup_table()
            bmesh.ops.delete(bm2, geom=[f for f in bm2.faces if f.index not in keep], context="FACES")
            loose = [v for v in bm2.verts if not v.link_faces]
            if loose:
                bmesh.ops.delete(bm2, geom=loose, context="VERTS")
            me2 = bpy.data.meshes.new(f"{me.name}_{i}")
            bm2.to_mesh(me2)
            bm2.free()
            for m in me.materials:
                me2.materials.append(m)
            o2 = o.copy()
            o2.data = me2
            o2["src_name"] = f"{src}#{i}"
            for c in o.users_collection:
                c.objects.link(o2)
            out.append(o2)
        bm.free()
        bpy.data.objects.remove(o)
    return out


def _main_mat(o):
    """Material covering most faces.  CAD exports often list every material of the
    assembly on each body, so the slot list says little about what the part is."""
    mats = o.data.materials
    if not mats:
        return None
    n = len(o.data.polygons)
    if len(mats) == 1 or n == 0:
        return mats[0]
    idx = np.empty(n, np.int32)
    o.data.polygons.foreach_get("material_index", idx)
    counts = np.bincount(np.clip(idx, 0, len(mats) - 1), minlength=len(mats))
    return mats[int(np.argmax(counts))]


def _mat_names(o):
    m = _main_mat(o)
    return m.name.lower() if m else ""


def _principled(m):
    if m is None or m.node_tree is None:
        return None
    return next((x for x in m.node_tree.nodes if x.type == "BSDF_PRINCIPLED"), None)


def _is_translucent(o):
    n = _mat_names(o)
    if any(k in n for k in TRANSLUCENT):
        return True
    if any(k in n for k in METALS):
        return False
    p = _principled(_main_mat(o))
    return bool(p and (p.inputs["Transmission Weight"].default_value > 0.3 or p.inputs["Alpha"].default_value < 0.7))


def _is_metal(o):
    n = _mat_names(o)
    if any(k in n for k in METALS):
        return True
    p = _principled(_main_mat(o))
    return bool(p and p.inputs["Metallic"].default_value > 0.5)


def _fastener(o):
    """(kind, M size, length mm) for a screw/nut/insert-like part, else None.

    The axis is the principal axis whose cross-section is round (the two other
    extents match), which also works for short screws whose head is as wide as
    the screw is long.  Shank and head diameters come from the radial extent of
    the vertex cloud near each end of that axis."""
    pts = _world_verts(o, 30000)
    if len(pts) < 8:
        return None
    c = pts.mean(0)
    q = pts - c
    u, s, vt = np.linalg.svd(q, full_matrices=False)
    ext = np.ptp(q @ vt.T, axis=0) / MM
    best, k_ax = None, None
    for k in range(3):
        a, b = [ext[x] for x in range(3) if x != k]
        if max(a, b) <= 0:
            continue
        roundness = abs(a - b) / max(a, b)
        if best is None or roundness < best:
            best, k_ax = roundness, k
    if best is None or best > 0.1:
        return None
    ax = vt[k_ax]
    L = ext[k_ax]
    D = max(ext[x] for x in range(3) if x != k_ax)
    t = q @ ax
    r = np.linalg.norm(q - np.outer(t, ax), axis=1) / MM
    if r.max() * 2 > 1.15 * D:          # square section (diagonal ~1.41 D): a block, not a screw
        return None
    lo, hi = t.min(), t.max()
    span = max(hi - lo, 1e-9)
    end_lo = r[t < lo + 0.25 * span].max(initial=0) * 2
    end_hi = r[t > hi - 0.25 * span].max(initial=0) * 2
    shank, head = min(end_lo, end_hi), max(end_lo, end_hi)
    if head > 1.35 * shank and L >= 0.8 * head:          # head + shank: screw
        d = min(M_SIZES, key=lambda m: abs(m - shank * 1.02))
        head_h = 0.6 * d
        return "Screw", d, max(1, round(L - head_h))
    if L >= 1.3 * D:                                    # headless: set screw / standoff / pin
        d = min(M_SIZES, key=lambda m: abs(m - D * 1.02))
        return "Screw", d, round(L)
    inner = r.min() * 2
    if inner > 0.8 and L <= 1.0 * D:
        d = min(M_SIZES, key=lambda m: abs(m - inner * 1.1))
        return ("Nut" if L < 0.9 * d else "Insert"), d, round(L)
    return None


ZONE_COLL = {"Housing": "Housing", "Front": "Front Panel", "Rear": "Rear Closure", "Internal": "Internal",
             "External": "External", "Fasteners": "Fasteners", "Review": "Review"}


def _front_axis(info, pc, half):
    """(axis, sign) of the product's front: the side carrying the user-facing parts
    (light pipes, windows, inlays/logos, thin face plates).  Falls back to -Y, the
    side Blender's Front view looks at."""
    score = {}
    for x in info.values():
        if not x.get("facing"):
            continue
        rel = (x["c"] - pc) / half
        for k in (0, 1):                     # front is horizontal; Z stays top/bottom
            if abs(rel[k]) > 0.6:            # sits on that face, not merely off-centre
                key = (k, int(np.sign(rel[k])))
                score[key] = score.get(key, 0) + abs(rel[k])
    if not score:
        return 1, -1
    return max(score, key=score.get)


def classify_enclosure(parts, boards=()):
    """Name and zone for every enclosure part. Returns {object name: (zone key, base name)}.

    Zone keys map to collections through ZONE_COLL.  Parts far larger than the
    product (stray reference planes, objects left at a wrong scale) go to Review
    as Outlier instead of being taken for the housing."""
    if not parts:
        return {}
    info = {}
    for o in parts:
        lo, hi = _bbox(o)
        info[o.name] = {"o": o, "lo": lo, "hi": hi, "size": (hi - lo) / MM, "c": (lo + hi) / 2,
                        "vol": float(np.prod(np.maximum(hi - lo, 1e-6)))}
    out = {}
    # outliers: scale reference from the boards, else from the median part
    if boards:
        ref = max(max(b.hi1 - b.lo1, b.hi2 - b.lo2) for b in boards) / MM * 6
    else:
        ref = float(np.median([max(x["size"]) for x in info.values()])) * 40
    for nm, x in list(info.items()):
        if max(x["size"]) > ref or max(x["size"]) <= 0:
            out[nm] = ("Review", "Outlier")
            del info[nm]
    if not info:
        return out
    housing = max(info.values(), key=lambda x: x["vol"])
    out[housing["o"].name] = ("Housing", "Housing")
    lo = np.min([x["lo"] for x in info.values()], 0)
    hi = np.max([x["hi"] for x in info.values()], 0)
    hlo, hhi = housing["lo"], housing["hi"]
    pc = (lo + hi) / 2
    half = np.maximum((hi - lo) / 2, 1e-9)
    hsize = np.sort(housing["size"])
    for x in info.values():
        o = x["o"]
        srt = np.sort(x["size"])
        x["metal"], x["clear"] = _is_metal(o), _is_translucent(o)
        x["inlay"] = srt[0] <= 0.6 and srt[1] > 2 * srt[0]
        x["facing"] = (x["clear"] and srt[2] < 0.3 * hsize[2]) or x["inlay"]
    fax, fsg = _front_axis(info, pc, half)
    side_ax = 1 - fax

    def direction(k, sgn):
        if k == 2:
            return "Top" if sgn > 0 else "Bottom"
        if k == fax:
            return "Front" if sgn == fsg else "Rear"
        return "Right" if sgn > 0 else "Left"

    for nm, x in info.items():
        if nm in out:
            continue
        o, s = x["o"], x["size"]
        srt = np.sort(s)
        thin = srt[0]
        rel = (x["c"] - pc) / half
        ax = int(np.argmax(np.abs(rel)))
        dir_ = direction(ax, int(np.sign(rel[ax]) or 1))
        front_rel = rel[fax] * fsg                       # +1 at the front face, -1 at the rear
        fr_zone = "Front" if front_rel > 0.3 else ("Rear" if front_rel < -0.3 else None)
        inside = all(hlo[k] + 0.5 * MM < x["lo"][k] and x["hi"][k] < hhi[k] - 0.5 * MM for k in range(3))
        crosses = any((x["lo"][k] < hlo[k] < x["hi"][k]) or (x["lo"][k] < hhi[k] < x["hi"][k]) for k in range(3))
        outside = any(x["hi"][k] < hlo[k] + 0.2 * MM or x["lo"][k] > hhi[k] - 0.2 * MM for k in range(3))
        metal, clear = x["metal"], x["clear"]
        rubber = any(k in _mat_names(o) for k in RUBBER)
        flat = thin <= 0.3 * srt[1]
        # fasteners
        if metal and srt[2] <= 30:
            f = _fastener(o)
            if f:
                kind, d, L = f
                on_board = any(b.contains(x["c"], margin=1.0 * MM, depth=6 * MM) for b in boards)
                where = "PCB" if on_board else (fr_zone or ("Internal" if inside else dir_))
                base = f"{kind}_{where}_M{d:g}x{L}" if kind == "Screw" else f"{kind}_M{d:g}"
                out[nm] = ("Fasteners", base)
                continue
        if x["inlay"]:
            out[nm] = (fr_zone or "External", "Inlay")
            continue
        # covers / large plates first: a big translucent cover is a cover, not a window
        tax = int(np.argmin(s))
        big_plate = s[tax] <= 0.25 * srt[1] and srt[2] >= 0.45 * hsize[2] and srt[1] >= 0.35 * hsize[1]
        if big_plate:
            sgn = int(np.sign(rel[tax]) or 1)
            side = direction(tax, sgn)
            at_extreme = abs(rel[tax]) > 0.55
            zone = "Front" if side == "Front" else ("Rear" if side == "Rear" else "Housing")
            if metal and (outside or at_extreme) and not inside:
                out[nm] = (zone if zone != "Housing" else "External", "Mount_Plate")
            elif at_extreme:
                # front covers belong to the shell; the rear cover is the closing part
                out[nm] = ("Housing" if side != "Rear" else "Rear", f"Cover_{side}")
            elif inside:
                out[nm] = ("Internal", f"Plate_{side}" if not metal else "Plate_Metal")
            else:
                out[nm] = (zone if zone != "Housing" else "External", f"Panel_{side}")
            continue
        if clear:
            base = "LightPipe" if srt[2] <= 12 else "Window"
            out[nm] = (fr_zone or "External", base)
            continue
        if rubber and thin <= 4:
            out[nm] = (fr_zone or "Internal", "Gasket")
            continue
        if flat and thin <= 2.0 and not metal and srt[2] <= 25 and fr_zone == "Front":
            # thin rings/frames around LEDs, screws and windows on the face
            out[nm] = ("Front", "Spacer" if srt[2] < 20 else "Faceplate")
            continue
        if flat and fr_zone == "Front" and (outside or crosses):
            out[nm] = ("Front", "Faceplate")
            continue
        if crosses and srt[2] <= 25 and not metal:
            round_ = abs(srt[1] - srt[2]) < 0.15 * srt[2] or abs(srt[0] - srt[1]) < 0.15 * srt[1]
            if round_ and srt[2] >= 8:
                out[nm] = ("External", "Cable_Gland")
            else:
                out[nm] = (fr_zone or "External", "Button" if fr_zone == "Front" else f"Cap_{dir_}")
            continue
        if inside:
            out[nm] = ("Internal", "Plate" if (metal and thin <= 2) else "Bracket")
            continue
        if outside and srt[2] >= 0.3 * hsize[2]:
            out[nm] = (fr_zone or "External", "Mount")
            continue
        out[nm] = (fr_zone or "External", "Part")
    return out


# ------------------------------------------------------------------ entry point

def organize(target=None, product_name=None, boards=None, join_layers=False, join_components=True,
             split=True, dry_run=False):
    """Find boards and enclosure parts, rename everything and build the collection tree.

    target: objects to organise (default: every mesh of the scene). product_name: root collection
    (default: the .blend name). boards: {source collection or "Board_<i>": "BB" | ("BaseBoard","BB")}.
    join_layers: merge copper/vias/silk/pads per layer (heavy boards, slow machines).
    split: split enclosure objects made of several shells first. dry_run: counts only.
    Returns per-board layer and component counts, the enclosure table (source -> new name, zone)
    and `review` (parts it could not name: Part_*, Other)."""
    U.refresh()
    objs = [o for o in (U.resolve_objects(target) if target else bpy.context.scene.objects)
            if o.type == "MESH" and len(o.data.polygons)
            and not o.name.startswith(("STUDIO_", "CAM_", "BPR_DIAG"))
            and o.get("bpr_role") not in U.SETUP_ROLES
            and not any(c.name.lower().startswith(("studio", "lights", "camera", "rig")) for c in o.users_collection)]
    t_objs = len(objs)
    U.progress("organize: finding boards", 0, t_objs)
    found, rest, cls = find_boards(objs, boards)
    plan = {"objects": t_objs, "boards": [{"name": b.name, "prefix": b.prefix, "objects": len(l),
                                            "normal": [round(x, 3) for x in b.n]} for b, l in found],
            "enclosure_objects": len(rest)}
    if dry_run:
        plan["heavy"] = t_objs > 2000
        plan["note"] = ("heavy: ask the user — separate named objects (default) or join_layers=True"
                        if t_objs > 2000 else "light")
        return U.report(**plan)
    pname = product_name or (bpy.path.display_name_from_filepath(bpy.data.filepath) or "Product")
    root = _coll(pname, bpy.context.scene.collection)
    root["bpr_role"] = "product"
    reps = []
    if found:
        broot = _coll("Boards", root)
        for bi, (b, lst) in enumerate(found):
            U.progress(f"organize: board {b.name}", bi, len(found), objects=len(lst))
            reps.append(organize_board(b, lst, cls, broot, join_layers=join_layers, join_components=join_components))
    enc = {}
    review = []
    if rest:
        U.progress("organize: enclosure", len(found), len(found), objects=len(rest))
        for o in rest:
            o["src_name"] = o.get("src_name", o.name)
        parts = split_loose(rest) if split else rest
        names = classify_enclosure(parts, [b for b, _ in found])
        counters = {}
        for o in parts:
            zone, base = names.get(o.name, ("Other", "Part"))
            counters[base] = counters.get(base, 0) + 1
        seen = {}
        order = sorted(parts, key=lambda o: tuple(np.round(_center(o), 4)))
        for o in order:
            zone, base = names.get(o.name, ("Other", "Part"))
            seen[base] = seen.get(base, 0) + 1
            new = base if counters[base] == 1 and base in ("Housing",) or base.startswith("Cover_") and counters[base] == 1 \
                else f"{base}_{seen[base]:02d}"
            src = o["src_name"]
            c = _coll(ZONE_COLL.get(zone, zone), root)
            _move(o, c)
            o.name = new
            o["bpr_part"] = base
            enc[src] = (o.name, zone)
            if base in ("Part", "Outlier"):
                review.append(o.name)
    return U.report(product=pname, objects=t_objs, boards=reps, enclosure=enc, review=review,
                    join_layers=join_layers)

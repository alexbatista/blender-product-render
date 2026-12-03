"""PCB Materials asset library: ships with the skill, installs itself into Blender, and is the
primary source of materials for shading.

    import bpr_library as L
    L.ensure_installed()                      # copy + register in Blender (also runs on first use)
    L.status()                                # bundled / installed version, path, registration
    mat = L.get("pcb_mask:green:glossy")      # by key (see _spec) or by asset name
    hit = L.match(color, prefix="enc:", tags_any=("injection",), finish="vdi30")
    L.list_keys("enc:")                       # enclosure keys -> asset names
    L.build(project_blend=...)                # run inside a Blender that has the library .blend open

Where it lives
- In the skill: `assets/PCB Materials/` (PCB Materials.blend, blender_assets.cats.txt,
  bpr_library_index.json). That copy is the source; it is never edited in place.
- In Blender: copied to `<Documents>/Blender/Asset Libraries/PCB Materials/` and registered in
  Preferences > File Paths > Asset Libraries as "PCB Materials" (import method Append Reuse).
  `<Documents>/Blender/` is where Blender keeps its default "User Library" (`.../Blender/Assets`);
  the library goes next to it, not inside it, because a library nested in another one shows
  every asset twice and loses its own catalogue file. The folder is not versioned per Blender
  release, so it survives upgrades (unlike %APPDATA%/Blender Foundation/Blender/<ver>/).
- `ensure_installed()` runs by itself the first time a material is requested in a session: when
  the library is missing, unregistered, or older than the bundled one, it is copied (the old
  copy goes to `Asset Library Backups/` next to the library, never inside it) and registered, and Preferences are saved. A newer installed copy
  (e.g. rebuilt by the user) is left alone. Install it explicitly from a terminal with
  `blender --background --python scripts/install_library.py`.

Lookup order: explicit path, env BPR_MATERIAL_LIBRARY, the "PCB Materials" asset library in
Preferences, the default install folder, the bundled copy inside the skill.

Every material carries a stable key in mat["bpr_key"]; bpr_library_index.json maps key -> asset
name plus the metadata `match()` uses (catalogue, tags, family, base colour), so lookups never
open the .blend just to search. Keys follow the families the pipeline already uses
(pcb_mask:<color>:<finish>, pcb_finish:<FINISH>, cmp:<family>, enc:<...>).

Catalogue tree (asset browser):
    PCB Materials/PCB/...          substrate, mask, silk, copper & finishes, solder
    PCB Materials/Components/...   IC packages, passives, connector plastics/metals, LEDs, wire
    PCB Materials/Enclosure/...    injection plastics, soft-touch & elastomers, 3D print,
                                   clear, frosted & diffusers, metals, fasteners, graphics
All shaders are scale-dependent (Object coordinates in metres), like the rest of the skill.
"""
import bpy
import os
import json
import uuid

LIB_NAME = "PCB Materials"
INDEX_FILE = "bpr_library_index.json"
ROOT_UUID = "8424638f-0f5c-4583-b865-2a694c433d29"   # root catalog of the existing library
_NS = uuid.UUID("5d9b6a3e-6f1b-4b8e-9c0e-2f4a1b7c9d10")
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUNDLED_DIR = os.path.join(SKILL_DIR, "assets", LIB_NAME)
LIB_ID = "bpr-pcb-materials"          # identifies our index files among other asset libraries

CATALOGS = [
    "PCB/Substrate", "PCB/Solder Mask", "PCB/Silkscreen", "PCB/Copper & Surface Finish", "PCB/Solder",
    "Components/IC Packages", "Components/Passives & Discretes", "Components/Connector Plastics",
    "Components/Connector & Shield Metals", "Components/LEDs & Optics", "Components/Wire & Leads",
    "Enclosure/Injection Plastics (ABS, PC, ASA)", "Enclosure/Soft-touch & Elastomers",
    "Enclosure/3D Print", "Enclosure/Clear (Acrylic, PC, Glass)", "Enclosure/Frosted & Diffusers",
    "Enclosure/Metals", "Enclosure/Fasteners & Inserts", "Enclosure/Graphics & Labels",
]


def catalog_uuid(path):
    """Deterministic UUID per catalog path, so rebuilding never orphans assigned assets."""
    return str(uuid.uuid5(_NS, path))


# ------------------------------------------------------------------ install

def _read_index(d):
    p = os.path.join(d, INDEX_FILE) if d else ""
    if not d or not os.path.exists(p):
        return None
    try:
        data = json.load(open(p, encoding="utf-8"))
    except Exception:
        return None
    if not os.path.exists(os.path.join(d, data.get("blend", ""))):
        return None
    return data


def _ver(data):
    return str((data or {}).get("version", "0"))


def documents_dir():
    """The user's Documents folder as Blender sees it (follows OneDrive/localised redirection)."""
    for lib in bpy.context.preferences.filepaths.asset_libraries:
        p = os.path.normpath(lib.path)
        if os.path.basename(p).lower() == "assets" and os.path.basename(os.path.dirname(p)).lower() == "blender":
            return os.path.dirname(os.path.dirname(p))
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:   # CSIDL_PERSONAL
                return buf.value
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def default_install_dir():
    return os.path.join(documents_dir(), "Blender", "Asset Libraries", LIB_NAME)


def _registered():
    for lib in bpy.context.preferences.filepaths.asset_libraries:
        if lib.name == LIB_NAME:
            return lib
    return None


def status():
    """Bundled and installed versions, install path and registration; changes nothing."""
    reg = _registered()
    inst_dir = reg.path if reg else default_install_dir()
    b, i = _read_index(BUNDLED_DIR), _read_index(inst_dir)
    return {"bundled_dir": BUNDLED_DIR, "bundled_version": _ver(b) if b else None,
            "installed_dir": inst_dir, "installed_version": _ver(i) if i else None,
            "registered": bool(reg), "up_to_date": bool(b and i and _ver(i) >= _ver(b)),
            "materials": len((i or b or {}).get("materials", {}))}



def _inside(path, root):
    path, root = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(root))
    return path == root or path.startswith(root.rstrip("\\/") + os.sep)


def backup_root(target):
    """Folder for backups of the installed library: OUTSIDE every registered asset library.

    Blender scans an asset library folder recursively, so a backup .blend kept inside it (the
    old `<library>/_backup/`) shows every material once more in the Asset Browser — two backups
    meant three copies of each material, the older ones with outdated shading. Default:
    `<Documents>/Blender/Asset Library Backups/<library name>/`, next to the libraries folder."""
    root = os.path.join(os.path.dirname(os.path.dirname(target)), "Asset Library Backups", LIB_NAME)
    libs = [bpy.path.abspath(l.path) for l in bpy.context.preferences.filepaths.asset_libraries]
    if any(_inside(root, l) for l in libs + [target]):
        import tempfile
        root = os.path.join(tempfile.gettempdir(), "bpr_library_backups", LIB_NAME)
    return root


def migrate_backups(target):
    """Move backups left inside the library folder (`_backup/`) to backup_root(). Returns how
    many backup folders were moved."""
    import shutil
    old = os.path.join(target, "_backup")
    if not os.path.isdir(old):
        return 0
    dst_root = backup_root(target)
    os.makedirs(dst_root, exist_ok=True)
    n = 0
    for d in sorted(os.listdir(old)):
        src = os.path.join(old, d)
        dst = os.path.join(dst_root, d)
        if os.path.exists(dst):
            dst += "_migrated"
        shutil.move(src, dst)
        n += 1
    try:
        if not os.listdir(old):
            os.rmdir(old)
    except OSError:
        pass        # OneDrive/Dropbox may hold the folder; an empty folder lists no assets
    return n


def prune_backups(target, keep=3):
    """Keep the `keep` most recent backups (timestamped folder names sort chronologically)."""
    import shutil
    root = backup_root(target)
    if not os.path.isdir(root):
        return []
    dirs = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
    gone = dirs[:-keep] if len(dirs) > keep else []
    for d in gone:
        shutil.rmtree(os.path.join(root, d), ignore_errors=True)
    return gone


def ensure_installed(force=False, save_prefs=True):
    """Install or update the bundled library into Blender and register it. Idempotent.

    - nothing installed / not registered → copy to default_install_dir() and register
    - installed copy older than the bundled one (or `force`) → back it up, copy, re-point
    - installed copy newer or equal → only make sure it is registered
    Saves Preferences (unless running with --factory-startup) so the registration persists.
    """
    import shutil
    import time
    bundled = _read_index(BUNDLED_DIR)
    reg = _registered()
    cur_dir = reg.path if reg else None
    cur = _read_index(cur_dir)
    report = {"action": "none", "bundled_version": _ver(bundled) if bundled else None}
    if bundled is None:
        report["action"] = "no bundled library" if cur is None else "using registered library"
        return report
    target = cur_dir if (cur and cur.get("id") == LIB_ID) else default_install_dir()
    tgt = _read_index(target)
    if tgt is None or force or _ver(tgt) < _ver(bundled):
        os.makedirs(target, exist_ok=True)
        if tgt is not None:
            bk = os.path.join(backup_root(target), time.strftime("%Y%m%d_%H%M%S"))
            os.makedirs(bk, exist_ok=True)
            for f in os.listdir(target):
                fp = os.path.join(target, f)
                if os.path.isfile(fp):
                    shutil.copy2(fp, os.path.join(bk, f))
            report["backup"] = bk
        for f in os.listdir(BUNDLED_DIR):
            fp = os.path.join(BUNDLED_DIR, f)
            if os.path.isfile(fp):
                shutil.copy2(fp, os.path.join(target, f))
        report["action"] = "installed" if tgt is None else "updated"
    moved = migrate_backups(target)
    if moved:
        report["backups_moved_out_of_library"] = moved
    prune_backups(target)
    lib = reg or bpy.context.preferences.filepaths.asset_libraries.new(name=LIB_NAME, directory=target)
    changed = os.path.normcase(os.path.normpath(lib.path)) != os.path.normcase(os.path.normpath(target))
    if changed:
        report["repointed_from"] = lib.path
        lib.path = target
    try:
        lib.import_method = "APPEND_REUSE"     # not offered in every context (5.2 background)
    except Exception:
        pass
    if (changed or reg is None or report["action"] != "none") and save_prefs and not bpy.app.factory_startup:
        try:
            bpy.ops.wm.save_userpref()
            report["preferences_saved"] = True
        except Exception as e:
            report["preferences_saved"] = f"failed: {e!r}"
    report.update(installed_dir=target, installed_version=_ver(_read_index(target)), registered=True)
    _cache.update(blend=None, index=None)
    return report


# ------------------------------------------------------------------ lookup (used by the pipeline)

_cache = {"blend": None, "index": None}
_auto = {"done": False, "report": None}


def find(path=None):
    """Locate the library .blend and its index (see module docstring for the order). The first
    call of a session runs ensure_installed() once, so a fresh machine installs itself."""
    if _cache["index"] is not None and path is None:
        return dict(_cache)
    if not _auto["done"] and path is None and not os.environ.get("BPR_MATERIAL_LIBRARY"):
        _auto["done"] = True
        try:
            _auto["report"] = ensure_installed()
        except Exception as e:
            _auto["report"] = {"action": f"auto-install failed: {e!r}"}
    cands = []
    if path:
        cands.append(path)
    if os.environ.get("BPR_MATERIAL_LIBRARY"):
        cands.append(os.environ["BPR_MATERIAL_LIBRARY"])
    reg = _registered()
    if reg:
        cands.append(reg.path)
    cands += [default_install_dir(), BUNDLED_DIR]
    for c in cands:
        d = c if os.path.isdir(c) else os.path.dirname(c)
        data = _read_index(d)
        if data:
            _cache.update(blend=os.path.join(d, data["blend"]), index=data["materials"])
            return dict(_cache)
    return None


def get(key_or_name, append=True):
    """Return a local copy of a library material (appended once, then reused), or None."""
    lib = find()
    if not lib:
        return None
    idx = lib["index"]
    if key_or_name in idx:
        key, name = key_or_name, idx[key_or_name]["name"]
    else:
        hit = [(k, v["name"]) for k, v in idx.items() if v["name"] == key_or_name]
        if not hit:
            return None
        key, name = hit[0]
    canon = idx[key].get("alias_of") or key
    m = existing_copy(canon, name)
    if m is not None:
        return m
    if not append:
        return None
    with bpy.data.libraries.load(lib["blend"], link=False) as (src, dst):
        if name not in src.materials:
            return None
        dst.materials = [name]
    m = dst.materials[0]
    if m is None:
        return None
    m["bpr_key"] = canon
    m["bpr_source"] = "library"
    if m.asset_data:
        m.asset_clear()      # local copy: keeps it out of this file's own asset list
    _merge_appended_dependencies()
    return m


def list_keys(prefix=""):
    lib = find()
    if not lib:
        return {}
    return {k: v["name"] for k, v in lib["index"].items() if k.startswith(prefix)}


# ------------------------------------------------------------------ adequacy matching

def _lab(rgb):
    """Linear-sRGB (Blender) → CIE L*a*b* (D65)."""
    r, g, b = (max(0.0, min(1.0, float(x))) for x in rgb[:3])
    X = 0.4124 * r + 0.3576 * g + 0.1805 * b
    Y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    Z = 0.0193 * r + 0.1192 * g + 0.9505 * b
    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    fx, fy, fz = f(X / 0.95047), f(Y), f(Z / 1.08883)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e(c1, c2):
    """CIE76 colour difference: ≈2 just noticeable, ≈5 clearly different side by side.

    Lightness differences between two near-blacks (L* < 20) or two near-whites (L* > 90) count
    half: CAD "black" ranges from 0.005 to 0.03 linear and "white" from 0.75 to 0.97, and each
    end renders as the same black or white plastic under studio light."""
    a, b = _lab(c1), _lab(c2)
    dl = a[0] - b[0]
    if (a[0] < 20 and b[0] < 20) or (a[0] > 90 and b[0] > 90):
        dl *= 0.5
    return (dl ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5


def _vdi(tags):
    for t in tags:
        if t.startswith("vdi") and t[3:].isdigit():
            return int(t[3:])
    return None


def match(color=None, prefix="", catalog=None, tags_all=(), tags_any=(), finish=None,
          max_de=6.0, key_prefix=None, exclude=("legacy:",), exclude_tags=("emission",)):
    """Best library material for a request, or None when nothing is adequate.

    color: linear RGB(A) the part should have (None = colour is not a criterion, e.g. metals).
    prefix / key_prefix: key must start with it ("enc:", "enc:alu_anod"); catalog: catalogue
    path prefix. tags_all / tags_any: tag filters. finish: "vdi30", "glossy"... — an exact tag
    wins; a VDI request also accepts a VDI tag within ±6 at 0.6 ΔE per VDI step.
    max_de: largest CIE76 ΔE accepted. exclude_tags: never chosen implicitly (lit/emissive
    variants must be asked for by key). Tags are the asset tags plus the words of the key
    ("enc:abs_white_vdi30" → abs, white, vdi30), so project-tuned assets match like the rest.
    Returns {"key", "name", "de", "score"}.
    """
    import re
    lib = find()
    if not lib:
        return None
    best = None
    want_vdi = int(finish[3:]) if (finish and finish.startswith("vdi") and finish[3:].isdigit()) else None
    for key, e in lib["index"].items():
        if e.get("alias_of") or any(key.startswith(x) for x in exclude):
            continue
        kp = key_prefix or prefix
        if kp and not key.startswith(kp):
            continue
        if catalog and not e.get("catalog", "").startswith(catalog):
            continue
        tags = set(e.get("tags", [])) | set(re.split(r"[:_]", key)[1:])
        if exclude_tags and set(exclude_tags) & tags:
            continue
        if tags_all and not set(tags_all) <= tags:
            continue
        if tags_any and not (set(tags_any) & tags):
            continue
        penalty = 0.0
        if finish:
            if finish in tags:
                pass
            elif want_vdi is not None and _vdi(tags) is not None and abs(_vdi(tags) - want_vdi) <= 6:
                penalty = 0.6 * abs(_vdi(tags) - want_vdi)   # 6 VDI steps ≈ ΔE 3.6
            else:
                continue
        de = 0.0
        if color is not None:
            if not e.get("color"):
                continue
            de = delta_e(color, e["color"])
            if de > max_de:
                continue
        score = de + penalty
        if best is None or score < best["score"]:
            best = {"key": key, "name": e["name"], "de": round(de, 2), "score": round(score, 2)}
    return best


def _index_entry(mat, key, cat):
    """Index metadata for one material: catalogue, tags, family, representative base colour."""
    ad = mat.asset_data
    col = None
    try:
        nt = mat.node_tree
        p = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None) if nt else None
        if p is not None:
            sock = p.inputs["Base Color"]
            col = list(sock.default_value)[:3]
            if sock.is_linked:
                src = sock.links[0].from_node
                if src.type == "RGB":
                    col = list(src.outputs[0].default_value)[:3]
                elif src.type == "VALTORGB":
                    col = list(src.color_ramp.elements[0].color)[:3]
                elif src.type in ("MIX", "MIX_RGB"):
                    a = src.inputs.get("A") or src.inputs[1]
                    col = list(a.default_value)[:3]
        else:
            col = list(mat.diffuse_color)[:3]
    except Exception:
        col = None
    return {"name": mat.name, "catalog": cat,
            "tags": [t.name for t in ad.tags] if ad else [],
            "family": mat.get("bpr_family", ""),
            "color": [round(c, 5) for c in col] if col else None}


def reindex(lib_dir=None, version=None):
    """Rewrite the index of the open library .blend with match() metadata and a version."""
    lib_dir = lib_dir or os.path.dirname(bpy.data.filepath)
    old = _read_index(lib_dir) or {}
    index = {}
    for m in bpy.data.materials:
        key = m.get("bpr_key")
        if not key or not m.asset_data:
            continue
        cat = old.get("materials", {}).get(key, {}).get("catalog") or ""
        if not cat:
            inv = {catalog_uuid(c): c for c in CATALOGS}
            cat = inv.get(m.asset_data.catalog_id, "")
        index[key] = _index_entry(m, key, cat)
        for alias in m.get("bpr_aliases", []):
            akey, _, acat = alias.partition("|")
            index[akey] = dict(_index_entry(m, akey, acat or cat), alias_of=key)
    import time
    data = {"id": LIB_ID, "version": version or time.strftime("%Y.%m.%d.%H%M"),
            "blend": os.path.basename(bpy.data.filepath), "materials": index}
    json.dump(data, open(os.path.join(lib_dir, INDEX_FILE), "w", encoding="utf-8"),
              indent=1, ensure_ascii=False)
    return {"materials": len(index), "version": data["version"]}


def bundle(dst_dir=BUNDLED_DIR, version=None):
    """Run inside Blender with the working library .blend open: write the skill's bundled copy.

    Drops leftover preview-rig objects, keeps every asset (with its preview), saves compressed,
    copies the catalogue file and writes the index with match() metadata. The open file is not
    modified on disk."""
    import shutil
    src_dir = os.path.dirname(bpy.data.filepath)
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob)
    for coll in (bpy.data.meshes, bpy.data.lights, bpy.data.cameras):
        for d in list(coll):
            if d.users == 0:
                coll.remove(d)
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, LIB_NAME + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=dst, compress=True, copy=False, relative_remap=False)
    shutil.copy2(os.path.join(src_dir, "blender_assets.cats.txt"), os.path.join(dst_dir, "blender_assets.cats.txt"))
    old_idx = _read_index(src_dir)
    if old_idx:   # keep catalogue names from the source index
        json.dump(old_idx, open(os.path.join(dst_dir, INDEX_FILE), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    rep = reindex(dst_dir, version)
    bpy.ops.wm.save_mainfile(compress=True)
    rep["bytes"] = os.path.getsize(dst)
    return rep



# ------------------------------------------------------------------ duplicates

# Nothing may exist twice: not inside the library .blend (two keys whose materials are identical
# become one material plus an index alias) and not in a project file (one local material per
# library key, one Library datablock per library file, no ".001" copies of images or node groups
# dragged in by repeated appends).

def material_signature(mat):
    """Hash of a material's node graph (node types, unlinked input values, links). Two
    materials with the same signature render identically."""
    import hashlib
    nt = mat.node_tree
    if nt is None:
        return None
    parts = []
    for n in sorted(nt.nodes, key=lambda n: (n.bl_idname, n.location.x, n.location.y, n.name)):
        vals = []
        for i in n.inputs:
            if i.is_linked or not hasattr(i, "default_value"):
                continue
            v = i.default_value
            try:
                v = tuple(round(float(x), 4) for x in v)
            except TypeError:
                v = round(v, 4) if isinstance(v, float) else v
            vals.append((i.identifier, v))
        extra = [getattr(n, a) for a in ("subsurface_method", "distribution", "operation", "blend_type",
                                          "data_type", "interpolation_type", "feature", "distance")
                 if hasattr(n, a)]
        if n.type == "TEX_IMAGE" and n.image is not None:
            extra.append(bpy.path.abspath(n.image.filepath, library=n.image.library))
        if n.type == "GROUP" and n.node_tree is not None:
            extra.append(n.node_tree.name.rsplit(".", 1)[0] if n.node_tree.name[-4:-3] == "." else n.node_tree.name)
        parts.append((n.bl_idname, tuple(vals), tuple(str(e) for e in extra)))
    links = sorted((l.from_node.bl_idname, l.from_socket.identifier, l.to_node.bl_idname, l.to_socket.identifier)
                   for l in nt.links)
    return hashlib.md5(repr((parts, links)).encode()).hexdigest()




def existing_copy(key, name=None):
    """A material already in this file that IS library material `key`: a local copy tagged
    with the key, a local copy with the library name, the original project material the
    library took it from (PROJECT_MAP name, e.g. CMP_metal_tin), or a linked library copy.
    Tags an untagged match with the key. None if there is none."""
    cands = []
    for m in bpy.data.materials:
        if m.library is None and m.get("bpr_key") == key:
            return m
        if m.library is None and (m.name == name or PROJECT_NAMES.get(m.name) == key):
            cands.append(m)
    for m in cands:
        m["bpr_key"] = key
        return m
    for m in bpy.data.materials:
        if m.library is not None and m.get("bpr_key") == key:
            return m
    return None


def _base(name):
    return name[:-4] if len(name) > 4 and name[-4] == "." and name[-3:].isdigit() else name


def _merge_appended_dependencies():
    """Merge ".001" images (same file) and node groups (same graph) that an append dragged in
    into the datablock that was already here."""
    n = 0
    for im in list(bpy.data.images):
        if im.library is None and _base(im.name) != im.name:
            orig = bpy.data.images.get(_base(im.name))
            if orig is not None and orig.library is None and \
                    bpy.path.abspath(orig.filepath) == bpy.path.abspath(im.filepath):
                im.user_remap(orig); bpy.data.images.remove(im); n += 1
    for ng in list(bpy.data.node_groups):
        if ng.library is None and _base(ng.name) != ng.name:
            orig = bpy.data.node_groups.get(_base(ng.name))
            if orig is not None and orig.library is None and len(orig.nodes) == len(ng.nodes) and \
                    sorted(x.bl_idname for x in orig.nodes) == sorted(x.bl_idname for x in ng.nodes):
                ng.user_remap(orig); bpy.data.node_groups.remove(ng); n += 1
    return n


def dedupe_library(prefer=None):
    """Inside the open library .blend: merge materials with identical node graphs. The kept one
    is the first of each group in `prefer` order (else non-legacy first, then shortest name);
    each dropped key becomes an alias stored on the kept material (`bpr_aliases`, written to the
    index by reindex()). Returns the merges."""
    prefer = prefer or []
    groups = {}
    for m in bpy.data.materials:
        if m.get("bpr_key") and m.library is None:
            sig = material_signature(m)
            if sig:
                groups.setdefault(sig, []).append(m)
    merged = []
    inv = {catalog_uuid(c): c for c in CATALOGS}
    for mats in groups.values():
        if len(mats) < 2:
            continue
        def rank(m):
            k = m["bpr_key"]
            return (prefer.index(k) if k in prefer else len(prefer), k.startswith("legacy:"), len(m.name), m.name)
        mats.sort(key=rank)
        keep = mats[0]
        aliases = list(keep.get("bpr_aliases", []))
        for d in mats[1:]:
            cat = inv.get(d.asset_data.catalog_id, "") if d.asset_data else ""
            aliases.append(f'{d["bpr_key"]}|{cat}')
            aliases.extend(d.get("bpr_aliases", []))
            d.user_remap(keep)
            merged.append({"kept": f'{keep["bpr_key"]} ({keep.name})', "alias": f'{d["bpr_key"]} ({d.name})'})
            bpy.data.materials.remove(d)
        keep["bpr_aliases"] = sorted(set(aliases))
    return merged


# kept when identical materials are merged (the others become aliases): the general names
DEDUPE_PREFER = ["enc:pc_clear", "cmp:stainless_satin", "cmp:phosphor_bronze", "legacy:copper"]


def consolidate(refresh=False, dry_run=False, keys=None):
    """Remove duplicates from the open PROJECT file (not the library):
      - Library datablocks pointing to the same file: the IDs of the duplicates are remapped to
        their twins in the kept one. The duplicate Library datablocks are NOT removed:
        bpy.data.libraries.remove() deletes every ID read from that file, the kept library's
        included (same path), which empties the material slots that used them. A Library with
        no used IDs is not written, so it disappears when the file is saved;
      - several materials that are the same library key (tagged copies, the PROJECT_MAP
        original such as CMP_metal_tin, a linked copy, or an untagged material with the same
        node graph as one of those): one kept, users remapped, the rest removed;
      - ".001" images / node groups duplicating an existing one.
    refresh=True replaces each consolidated material by a fresh copy from the installed library
    (picks up library updates such as the ceramic MLCC body or matte tin) instead of keeping
    the most-used local one; `keys` limits the refresh to those library keys (e.g. the ones a
    library update changed) so local tweaks of every other material survive. Returns what was
    (or, with dry_run, would be) merged."""
    rep = {"libraries": [], "materials": [], "dependencies": 0}
    # 1) one Library datablock per file
    by_path = {}
    for lib in bpy.data.libraries:
        by_path.setdefault(os.path.normcase(os.path.abspath(bpy.path.abspath(lib.filepath))), []).append(lib)
    for path, libs in by_path.items():
        if len(libs) < 2:
            continue
        def ids_of(lib):
            out = []
            for coll in (bpy.data.materials, bpy.data.images, bpy.data.node_groups, bpy.data.objects,
                         bpy.data.meshes, bpy.data.collections, bpy.data.textures):
                out += [d for d in coll if d.library == lib]
            return out
        libs.sort(key=lambda l: -len(ids_of(l)))
        keep = libs[0]
        for other in libs[1:]:
            moved = 0
            for d in ids_of(other):
                coll = getattr(bpy.data, d.id_type.lower() + "s", None) if hasattr(d, "id_type") else None
                twin = next((x for x in (coll or []) if x.library == keep and x.name == d.name), None)
                if twin is not None and not dry_run:
                    d.user_remap(twin); moved += 1
            rep["libraries"].append({"kept": keep.name, "duplicate": other.name, "remapped": moved,
                                     "note": "dropped when the file is saved"})
    # 2) one material per library key
    lib = find()
    idx = lib["index"] if lib else {}
    name_to_key = {v["name"]: (v.get("alias_of") or k) for k, v in idx.items()}
    groups = {}
    for m in bpy.data.materials:
        key = m.get("bpr_key") or PROJECT_NAMES.get(m.name) or name_to_key.get(_base(m.name))
        if key:
            groups.setdefault(idx.get(key, {}).get("alias_of") or key, []).append(m)
    sig_to_key = {}
    for key, mats in groups.items():
        for m in mats:
            s = material_signature(m)
            if s:
                sig_to_key.setdefault(s, key)
    for m in bpy.data.materials:              # untagged twins of a keyed material
        if m.users and not any(m in v for v in groups.values()):
            k = sig_to_key.get(material_signature(m))
            if k:
                groups[k].append(m)
    for key, mats in groups.items():
        live = [m for m in mats if m.users or m.library is None]
        do_refresh = refresh and (keys is None or key in keys)
        if len(live) < 2 and not (do_refresh and live):
            continue
        if do_refresh and not dry_run and lib:
            target = _fresh_copy(key, idx)
        else:
            local = [m for m in live if m.library is None]
            target = sorted(local or live, key=lambda m: (-m.users, len(m.name)))[0]
        drop = [m for m in live if m is not target]
        rep["materials"].append({"key": key, "kept": target.name if target else None,
                                 "merged": [f"{m.name} ({m.users})" for m in drop]})
        if dry_run or target is None:
            continue
        target["bpr_key"] = key
        for m in drop:
            m.user_remap(target)
            if m.library is None:
                bpy.data.materials.remove(m)
        clean = _base(target.name)
        if clean != target.name and clean not in bpy.data.materials:
            target.name = clean                 # the fresh copy came in as ".001" next to the old one
    if not dry_run:
        rep["dependencies"] = _merge_appended_dependencies()
    return rep


def _fresh_copy(key, idx):
    """Append the current library version of `key` (bypassing existing copies)."""
    name = idx[key]["name"]
    with bpy.data.libraries.load(find()["blend"], link=False) as (src, dst):
        dst.materials = [name] if name in src.materials else []
    if not dst.materials or dst.materials[0] is None:
        return None
    m = dst.materials[0]
    if m.asset_data:
        m.asset_clear()
    m["bpr_source"] = "library"
    return m


# ------------------------------------------------------------------ ceramic component bodies

# MLCC bodies are sintered BaTiO3-type ceramic: unglazed, matte, and slightly translucent. Light
# enters the grain structure and scatters back out within a few tenths of a millimetre, so
# edges and corners read softer and a little lighter than an opaque paint would, while the body
# never looks like wax. In Principled terms that is a high Subsurface Weight with a SHORT radius
# (Subsurface Scale ~0.25 mm); a low weight with a long radius (the earlier 0.05 / 2 mm) is
# invisible on parts 0.3-1.25 mm thick. The red-heavy radius ratio stays moderate (1, 0.75, 0.5):
# a stronger red bias shifts the tan toward pink on the edges.
CERAMIC_KEYS = ("cmp:ceramic_tan", "cmp:mlcc_gray")
CERAMIC_BODY = {"weight": 0.8, "scale_mm": 0.25, "radius": (1.0, 0.75, 0.5), "roughness": (0.5, 0.62)}


def ceramic_body(mat, weight=None, scale_mm=None, radius=None, roughness=None):
    """Turn a component-body material into matte, slightly translucent sintered ceramic.

    Sets Random Walk subsurface (weight, radius, scale in metres) on its Principled BSDF and
    moves its roughness into `roughness` (min, max): through the Map Range that drives the
    roughness when there is one, else as a constant (the mean). Base colour, bump and bevel are
    kept, so the hue the material was tuned to stays."""
    c = dict(CERAMIC_BODY)
    for k, v in (("weight", weight), ("scale_mm", scale_mm), ("radius", radius), ("roughness", roughness)):
        if v is not None:
            c[k] = v
    nt = mat.node_tree
    p = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    p.subsurface_method = "RANDOM_WALK"
    p.inputs["Subsurface Weight"].default_value = c["weight"]
    p.inputs["Subsurface Radius"].default_value = c["radius"]
    p.inputs["Subsurface Scale"].default_value = c["scale_mm"] / 1000.0
    rs = p.inputs["Roughness"]
    lo, hi = c["roughness"]
    src = rs.links[0].from_node if rs.is_linked else None
    if src is not None and src.type == "MAP_RANGE":
        src.inputs["To Min"].default_value, src.inputs["To Max"].default_value = lo, hi
    elif src is None:
        rs.default_value = 0.5 * (lo + hi)
    mat["bpr_family"] = "ceramic:matte_sss"
    if mat.asset_data:
        mat.asset_data.tags.new("ceramic", skip_if_exists=True)
        mat.asset_data.tags.new("subsurface", skip_if_exists=True)
    return {"material": mat.name, **c}



# ------------------------------------------------------------------ matte tin plating

# Terminations, leads and pins are plated with MATTE tin (the standard RoHS finish, a few µm of
# Sn over a nickel barrier). Its crystals, a few µm across, diffuse the reflection: up close
# the surface reads light grey and granular, with a broad soft sheen and no mirror image of the
# studio. A uniform metal at roughness 0.25 reflects the softboxes like chrome. Two scales
# reproduce it: a Voronoi grain bump (~35 µm cells: the speckle seen at macro distance) and a
# noise-driven roughness variation (~0.1 mm patches: the slightly mottled sheen).
TIN_KEYS = ("cmp:metal_tin",)
MATTE_TIN = {"color": (0.66, 0.66, 0.64), "roughness": (0.50, 0.66), "grain_um": 35.0,
             "grain_strength": 0.6, "mottle_mm": 0.12}


def matte_tin(mat, color=None, roughness=None, grain_um=None, grain_strength=None, mottle_mm=None):
    """Rebuild the shading of a tin-plating material as matte electroplated tin (see the block
    comment above). Keeps a Bevel node if the material has one (it feeds the bump's normal)."""
    c = dict(MATTE_TIN)
    for k, v in (("color", color), ("roughness", roughness), ("grain_um", grain_um),
                 ("grain_strength", grain_strength), ("mottle_mm", mottle_mm)):
        if v is not None:
            c[k] = v
    nt = mat.node_tree
    p = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    for n in list(nt.nodes):
        if n.name.startswith("BPR_tin_"):
            nt.nodes.remove(n)
    p.inputs["Base Color"].default_value = (*c["color"], 1.0)
    p.inputs["Metallic"].default_value = 1.0
    tc = next((n for n in nt.nodes if n.type == "TEX_COORD"), None) or nt.nodes.new("ShaderNodeTexCoord")
    bevel = next((n for n in nt.nodes if n.type == "BEVEL"), None)
    noise = nt.nodes.new("ShaderNodeTexNoise"); noise.name = "BPR_tin_mottle"
    noise.inputs["Scale"].default_value = 1.0 / (c["mottle_mm"] / 1000.0)
    noise.inputs["Detail"].default_value = 3.0
    mr = nt.nodes.new("ShaderNodeMapRange"); mr.name = "BPR_tin_roughness"
    mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = c["roughness"]
    vor = nt.nodes.new("ShaderNodeTexVoronoi"); vor.name = "BPR_tin_grain"
    vor.inputs["Scale"].default_value = 1.0 / (c["grain_um"] * 1e-6)
    bump = nt.nodes.new("ShaderNodeBump"); bump.name = "BPR_tin_bump"
    bump.inputs["Strength"].default_value = c["grain_strength"]
    bump.inputs["Distance"].default_value = c["grain_um"] * 1e-6 * 0.1
    L = nt.links
    L.new(tc.outputs["Object"], noise.inputs["Vector"])
    L.new(noise.outputs["Fac"], mr.inputs["Value"])
    L.new(mr.outputs["Result"], p.inputs["Roughness"])
    L.new(tc.outputs["Object"], vor.inputs["Vector"])
    L.new(vor.outputs["Distance"], bump.inputs["Height"])
    if bevel is not None:
        L.new(bevel.outputs["Normal"], bump.inputs["Normal"])
    L.new(bump.outputs["Normal"], p.inputs["Normal"])
    for i, n in enumerate((noise, mr, vor, bump)):
        n.location = (p.location.x - 600 + 150 * (i % 2), p.location.y - 250 - 200 * (i // 2))
    mat["bpr_family"] = "metal:tin:matte"
    if mat.asset_data:
        mat.asset_data.tags.new("matte tin", skip_if_exists=True)
    return {"material": mat.name, **c}


# ------------------------------------------------------------------ lead-free solder joints

# Reflowed SAC305 (Sn96.5 Ag3.0 Cu0.5) does not freeze into the bright mirror of eutectic SnPb:
# it solidifies over a few degrees, tin dendrites grow first and Ag3Sn / Cu6Sn5 platelets sit
# between them, so the joint surface is satin and finely grainy (IPC-A-610 accepts this "dull,
# grainy" look for lead-free). Rendered as a smooth metal at roughness 0.2 every fillet mirrors
# the softboxes like a ball bearing. Three scales reproduce it:
#   - roughness 0.30-0.44 driven by noise at ~0.15 mm: the patchy sheen across one fillet;
#   - a Voronoi grain bump at ~25 µm: the dendrite cells seen at macro distance;
#   - a weak noise ripple at ~0.25 mm: the cooling undulation along the meniscus.
# Base colour stays a little darker and warmer than the tin plating next to it.
SOLDER_KEYS = ("pcb_solder",)
SATIN_SOLDER = {"color": (0.72, 0.72, 0.70), "roughness": (0.30, 0.44), "mottle_mm": 0.15,
                "grain_um": 25.0, "grain_strength": 0.35, "ripple_mm": 0.25, "ripple_strength": 0.12}


def satin_solder(mat, **over):
    """Rebuild the shading of a solder material as reflowed lead-free solder (see the block comment
    above); keyword arguments override SATIN_SOLDER. Keeps a Bevel node if there is one."""
    c = dict(SATIN_SOLDER)
    c.update({k: v for k, v in over.items() if v is not None and k in c})
    nt = mat.node_tree
    p = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    for n in list(nt.nodes):
        if n.name.startswith("BPR_solder_") or (n.type in ("BUMP", "TEX_NOISE", "TEX_VORONOI", "MAP_RANGE")):
            nt.nodes.remove(n)
    p.inputs["Base Color"].default_value = (*c["color"], 1.0)
    p.inputs["Metallic"].default_value = 1.0
    tc = next((n for n in nt.nodes if n.type == "TEX_COORD"), None) or nt.nodes.new("ShaderNodeTexCoord")
    bevel = next((n for n in nt.nodes if n.type == "BEVEL"), None)
    L = nt.links

    def new(kind, name):
        n = nt.nodes.new(kind); n.name = "BPR_solder_" + name
        return n

    mottle = new("ShaderNodeTexNoise", "mottle")
    mottle.inputs["Scale"].default_value = 1.0 / (c["mottle_mm"] / 1000.0)
    mottle.inputs["Detail"].default_value = 3.0
    rough = new("ShaderNodeMapRange", "roughness")
    rough.inputs["To Min"].default_value, rough.inputs["To Max"].default_value = c["roughness"]
    ripple = new("ShaderNodeTexNoise", "ripple")
    ripple.inputs["Scale"].default_value = 1.0 / (c["ripple_mm"] / 1000.0)
    ripple.inputs["Detail"].default_value = 1.5
    b1 = new("ShaderNodeBump", "ripple_bump")
    b1.inputs["Strength"].default_value = c["ripple_strength"]
    b1.inputs["Distance"].default_value = c["ripple_mm"] / 1000.0 * 0.05
    grain = new("ShaderNodeTexVoronoi", "grain")
    grain.inputs["Scale"].default_value = 1.0 / (c["grain_um"] * 1e-6)
    b2 = new("ShaderNodeBump", "grain_bump")
    b2.inputs["Strength"].default_value = c["grain_strength"]
    b2.inputs["Distance"].default_value = c["grain_um"] * 1e-6 * 0.1
    for n in (mottle, ripple, grain):
        L.new(tc.outputs["Object"], n.inputs["Vector"])
    L.new(mottle.outputs["Fac"], rough.inputs["Value"])
    L.new(rough.outputs["Result"], p.inputs["Roughness"])
    L.new(ripple.outputs["Fac"], b1.inputs["Height"])
    if bevel is not None:
        L.new(bevel.outputs["Normal"], b1.inputs["Normal"])
    L.new(b1.outputs["Normal"], b2.inputs["Normal"])
    L.new(grain.outputs["Distance"], b2.inputs["Height"])
    L.new(b2.outputs["Normal"], p.inputs["Normal"])
    for i, n in enumerate((mottle, rough, ripple, b1, grain, b2)):
        n.location = (p.location.x - 700 + 180 * (i % 2), p.location.y - 250 - 200 * (i // 2))
    mat["bpr_family"] = "pcb_solder"
    if mat.asset_data:
        mat.asset_data.tags.new("satin", skip_if_exists=True)
        mat.asset_data.description = ("Reflowed lead-free SAC305: satin, finely grainy (dendrite cells), "
                                      "patchy sheen; not a mirror.")
    return {"material": mat.name, **c}


# ------------------------------------------------------------------ library content

def _spec():
    """(key, name, catalog, tags, description, builder). Builders take a temporary name and
    return a material; build() renames it to the asset name."""
    import bpr_materials as M
    import bpr_pcb as P
    import bpr_util as U
    S = []

    def add(key, name, cat, tags, desc, fn):
        S.append((key, name, cat, tags, desc, fn))

    def principled_mat(tmp, **vals):
        mat, nt, out = U.new_material(tmp)
        b = U.principled(nt, (200, 0), **vals)
        M._finish(nt, b, out, None, 0.05)
        return mat

    # --- PCB / Substrate
    add("pcb_polyimide", "Polyimide Flex (Kapton)", "PCB/Substrate", ["flex", "polyimide", "dielectric"],
        "Amber polyimide film of flex/rigid-flex boards and coverlay; translucent, n~1.70.",
        lambda t: principled_mat(t, **{"Base Color": (0.62, 0.25, 0.03, 1), "Roughness": 0.18, "IOR": 1.7,
                                       "Transmission Weight": 0.55, "Subsurface Weight": 0.1}))
    add("pcb_ims_aluminium", "Aluminium IMS Base", "PCB/Substrate", ["ims", "metal-core", "led"],
        "Bare aluminium back of insulated-metal-substrate (MCPCB) boards; bead-blast grain.",
        lambda t: M.metal(t, "aluminum", "bead_blast", bevel_mm=0.05))
    add("pcb_rogers", "RF Laminate (RO4350B-type)", "PCB/Substrate", ["rf", "rogers", "dielectric"],
        "Ceramic-filled hydrocarbon RF laminate edge; cream, opaque, satin.",
        lambda t: M.plastic(t, "#E3D9C2", finish="satin", sss=0.1, bevel_mm=0.02))
    # --- Solder mask (green glossy comes from the project)
    for col, fin in [("green", "matte"), ("dark_green", "glossy"), ("dark_green", "matte"), ("black", "glossy"),
                     ("matte_black", "matte"), ("blue", "glossy"), ("red", "glossy"), ("white", "glossy"),
                     ("purple", "glossy"), ("yellow", "glossy")]:
        nice = col.replace("_", " ").title()
        add(f"pcb_mask:{col}:{fin}", f"Mask {nice} {fin.title()} (LPI)", "PCB/Solder Mask",
            ["solder mask", "lpi", col, fin],
            "Liquid-photoimageable solder mask film (~20 um): pigment diffuse + tinted translucency over "
            "copper/FR4, Fresnel gloss coat n=1.55. Apply to the zero-thickness mask plane.",
            lambda t, c=col, f=fin: P.mask_material(c, f))
    # --- Silk
    for col in ("black", "yellow"):
        add(f"pcb_silk:{col}", f"Silkscreen {col.title()}", "PCB/Silkscreen", ["silkscreen", "legend", col],
            "Epoxy legend ink, matte with fine grain.", lambda t, c=col: P.silk_material(c))
    # --- Copper & finishes (ENIG + under-mask copper come from the project)
    for fin, nice, desc in [("HASL", "HASL Tin-Lead-Free", "Hot-air levelled solder coat: bright, domed and uneven."),
                            ("IMMERSION_SILVER", "Immersion Silver", "Thin Ag plating, bright satin, slight warm cast."),
                            ("OSP", "OSP Bare Copper", "Organic solderability preservative over fresh copper."),
                            ("BARE_COPPER", "Bare Copper", "Unprotected copper pads/planes (prototypes, mid-oxidation)."),
                            ("ENEPIG", "ENEPIG", "Ni/Pd/Au: like ENIG, slightly smoother.")]:
        add(f"pcb_finish:{fin}", nice, "PCB/Copper & Surface Finish", ["finish", "pads", fin.lower()], desc,
            lambda t, f=fin: P.finish_material(f))
    add("pcb_hard_gold", "Hard Gold (edge fingers)", "PCB/Copper & Surface Finish", ["gold", "edge connector"],
        "Electroplated hard gold of card-edge fingers: smoother and brighter than ENIG.",
        lambda t: M.metal(t, "gold", "polished", bevel_mm=0.0))
    # --- Components / IC
    add("cmp:silicon_die", "Silicon Die (bare / WLCSP back)", "Components/IC Packages", ["silicon", "die", "wlcsp"],
        "Polished silicon: dark blue-grey, semi-metallic mirror.",
        lambda t: principled_mat(t, **{"Base Color": (0.20, 0.22, 0.27, 1), "Metallic": 0.6, "Roughness": 0.08}))
    add("cmp:epoxy_glossy", "Epoxy Mould Compound Glossy", "Components/IC Packages", ["ic", "epoxy", "package"],
        "Older/through-hole packages with polished mould finish (DIP, TO-220 front).",
        lambda t: M.plastic(t, "#0E0E0F", finish="glossy", sss=0.0, bevel_mm=0.05))
    # --- Passives & discretes
    for key, name, hexc, fin, desc in [
        ("cmp:mlcc_gray", "MLCC Ceramic Grey", "#7F7C77", "satin", "Grey-body MLCC (C0G/X7R from some vendors)."),
        ("cmp:resistor_black", "Chip Resistor Body Black", "#161616", "satin", "Thick-film chip resistor overcoat."),
        ("cmp:ferrite", "Ferrite Dark Grey", "#38383A", "vdi36", "Ferrite of power inductors and beads: matte, granular."),
        ("cmp:tantalum_yellow", "Tantalum Body Yellow", "#D29A1A", "satin", "Moulded tantalum (yellow-case vendors)."),
        ("cmp:tantalum_black", "Tantalum/Polymer Body Black", "#141414", "satin", "Black moulded tantalum/polymer caps."),
        ("cmp:electrolytic_sleeve", "Electrolytic Sleeve Black (PVC)", "#101010", "glossy", "Heat-shrink PVC sleeve on aluminium electrolytics."),
    ]:
        add(key, name, "Components/Passives & Discretes", ["passive", "component"], desc,
            lambda t, h=hexc, f=fin: M.plastic(t, h, finish=f, sss=0.0, bevel_mm=0.03))
    add("cmp:electrolytic_can", "Electrolytic Can Aluminium", "Components/Passives & Discretes", ["passive", "aluminium"],
        "Top of aluminium electrolytic can: satin aluminium.", lambda t: M.metal(t, "aluminum", "satin", bevel_mm=0.1))
    # --- Connector plastics
    add("cmp:nylon_gray", "Nylon Grey (Molex-style housing)", "Components/Connector Plastics", ["connector", "nylon"],
        "Grey PA66 housings (some Molex/TE series).", lambda t: M.plastic(t, "#6F6F6C", finish="satin", sss=0.05, bevel_mm=0.05))
    add("cmp:lcp_beige", "LCP Beige (fine-pitch connector)", "Components/Connector Plastics", ["connector", "lcp"],
        "Beige liquid-crystal polymer of FPC/board-to-board connectors.",
        lambda t: M.plastic(t, "#D6C7A1", finish="satin", sss=0.15, bevel_mm=0.03))
    # --- Connector & shield metals
    for key, name, kind, fin, desc in [
        ("cmp:stainless_satin", "Stainless Steel Satin (shells)", "stainless", "satin", "Stainless USB-C/audio shells."),
        ("cmp:silver_plating", "Silver Plating", "silver", "satin", "Ag-plated RF contacts."),
        ("cmp:phosphor_bronze", "Brass / Phosphor Bronze Raw", "brass", "satin", "Unplated contact springs, screw terminals."),
        ("cmp:gold_bright", "Gold Plating Bright", "gold", "polished", "Bright flash gold on pins and SIM contacts."),
    ]:
        add(key, name, "Components/Connector & Shield Metals", ["metal", "connector", kind], desc,
            lambda t, k=kind, f=fin: M.metal(t, k, f, bevel_mm=0.03))
    # --- LEDs & optics
    add("cmp:led_lens", "LED Lens Clear Silicone", "Components/LEDs & Optics", ["led", "lens", "silicone"],
        "Clear silicone dome/encapsulant, n=1.41.", lambda t: M.glass(t, "#FFFFFF", rough=0.02, ior=1.41))
    add("cmp:led_diffused", "LED Package Diffused White", "Components/LEDs & Optics", ["led", "diffused"],
        "Milky diffused LED body (3 mm/5 mm, 0603 diffused).",
        lambda t: M.translucent_plastic(t, "#F4F4F0", frost=0.35, ior=1.5, bevel_mm=0.02))
    for col, hexc in [("White", "#FFF4E0"), ("Blue", "#2A5BFF"), ("Red", "#FF2A1A"), ("Green", "#20FF40")]:
        add(f"cmp:led_on_{col.lower()}", f"LED Emitter {col} (lit)", "Components/LEDs & Optics", ["led", "emission", col.lower()],
            "Lit LED: translucent lens with emission; tune Emission Strength per shot.",
            lambda t, h=hexc: M.translucent_plastic(t, h, frost=0.2, ior=1.41, led_color=h, led_strength=25.0, bevel_mm=0.02))
    add("cmp:light_pipe", "Light Pipe Clear PC", "Components/LEDs & Optics", ["light pipe", "polycarbonate"],
        "Clear polycarbonate light pipe, n=1.585.", lambda t: M.glass(t, "#FFFFFF", rough=0.01, ior=1.585))
    # --- Wire & leads
    add("cmp:tinned_wire", "Tinned Copper Wire / Leads", "Components/Wire & Leads", ["wire", "tin"],
        "Tin-plated copper leads and jumper wire.", lambda t: M.metal(t, "tin", "satin", bevel_mm=0.0))

    # ===== Enclosure: injection plastics
    E = "Enclosure/Injection Plastics (ABS, PC, ASA)"
    # White and black ABS on every standard VDI 3400 plaque (12, 15, ... 45: the mould-maker
    # sample card), so a requested grade is matched exactly instead of by the ±6 tolerance.
    plaques = ["glossy"] + [f"vdi{g}" for g in M.VDI_STANDARD]
    for fin in plaques:
        ra = f", Ra {M.vdi_params(fin)[0]:.2f} µm" if fin.startswith("vdi") else ""
        add(f"enc:abs_white_{fin}", f"ABS White {fin.upper() if fin.startswith('vdi') else fin.title()}", E,
            ["abs", "white", fin, "injection"], f"Injection-moulded white ABS, VDI 3400 texture {fin}{ra}.",
            lambda t, f=fin: M.plastic(t, "#EDEDEA", finish=f))
    for fin in plaques:
        ra = f", Ra {M.vdi_params(fin)[0]:.2f} µm" if fin.startswith("vdi") else ""
        add(f"enc:abs_black_{fin}", f"ABS Black {fin.upper() if fin.startswith('vdi') else fin.title()}", E,
            ["abs", "black", fin, "injection"], f"Injection-moulded black ABS, VDI 3400 texture {fin}{ra}.",
            lambda t, f=fin: M.plastic(t, "#151515", finish=f))
    for key, name, hexc, fin in [
        ("enc:abs_lightgray_vdi30", "ABS Light Grey VDI30", "#C8C8C6", "vdi30"),
        ("enc:abs_darkgray_vdi30", "ABS Dark Grey VDI30", "#4A4A4A", "vdi30"),
        ("enc:abs_coolgray_vdi24", "ABS Cool Grey VDI24", "#9EA3A8", "vdi24"),
        ("enc:abs_beige_vdi30", "ABS Sand Beige VDI30", "#D8CBB0", "vdi30"),
        ("enc:abs_red_vdi24", "ABS Signal Red VDI24", "#B3261E", "vdi24"),
        ("enc:abs_blue_vdi24", "ABS Blue VDI24", "#2F5DA8", "vdi24"),
        ("enc:abs_orange_vdi24", "ABS Safety Orange VDI24", "#E0662A", "vdi24"),
        ("enc:abs_yellow_vdi24", "ABS Yellow VDI24", "#E3B92B", "vdi24"),
        ("enc:abs_green_vdi24", "ABS Green VDI24", "#3E7D4E", "vdi24"),
        ("enc:pcabs_black_satin", "PC-ABS Black Satin", "#121212", "satin"),
        ("enc:asa_white_vdi33", "ASA White VDI33 (outdoor UV)", "#E8E8E3", "vdi33"),
        ("enc:pc_white_glossy", "PC White Glossy", "#F0F0EE", "polished"),
    ]:
        add(key, name, E, ["injection", fin], "Injection-moulded housing plastic.",
            lambda t, h=hexc, f=fin: M.plastic(t, h, finish=f))
    add("enc:abs_white_speckled", "ABS White Speckled (recycled)", E, ["recycled", "speckle"],
        "Recycled-look white shell with dark flecks.", lambda t: M.plastic(t, "#E9E8E3", finish="vdi27", speckle=0.35))
    # --- soft-touch & elastomers
    E = "Enclosure/Soft-touch & Elastomers"
    for col, hexc in [("Black", "#1C1C1C"), ("Grey", "#6A6A6A"), ("White", "#E2E2DE")]:
        add(f"enc:softtouch_{col.lower()}", f"Soft-touch {col}", E, ["soft-touch", "coating"],
            "Soft-touch coated plastic: wide low highlight, faint sheen.", lambda t, h=hexc: M.soft_touch(t, h))
    for col, hexc in [("Black", "#1E1E1E"), ("White", "#EDEDE8"), ("Grey", "#8A8A88")]:
        add(f"enc:silicone_{col.lower()}", f"Silicone {col} (keypad, seal)", E, ["silicone", "elastomer"],
            "Moulded silicone rubber with subsurface scattering.", lambda t, h=hexc: M.silicone(t, h))
    add("enc:rubber_black", "Rubber / TPU Black (feet, grips)", E, ["rubber", "tpu"], "Matte black elastomer.",
        lambda t: M.rubber(t, "#1A1A1A"))
    add("enc:epdm_gasket", "EPDM Gasket Black", E, ["gasket", "epdm", "ip67"], "Sealing gasket: very matte, coarse.",
        lambda t: M.rubber(t, "#111111", bevel_mm=0.2))
    # --- 3D print
    E = "Enclosure/3D Print"
    for col, hexc in [("White", "#EDEDEA"), ("Black", "#161616"), ("Grey", "#8E8E8C")]:
        add(f"enc:pla_{col.lower()}", f"PLA/PETG {col} (FDM 0.2 mm)", E, ["fdm", "pla", "petg"],
            "FDM print, 0.2 mm layers along Z (re-orient with axis= in bpr_materials.fdm_print).",
            lambda t, h=hexc: M.fdm_print(t, h))
    add("enc:asa_black_fdm", "ASA Black (FDM, outdoor)", E, ["fdm", "asa"], "Matte black ASA print.",
        lambda t: M.fdm_print(t, "#191919", gloss=0.5))
    add("enc:sla_grey", "SLA Resin Grey", E, ["sla", "resin"], "Standard grey photopolymer.", lambda t: M.resin_sla(t, "#7A7A78"))
    add("enc:sla_white", "SLA Resin White", E, ["sla", "resin"], "White photopolymer.", lambda t: M.resin_sla(t, "#EAEAE6"))
    add("enc:mjf_pa12", "MJF PA12 Grey (bead-blasted)", E, ["mjf", "pa12", "nylon"],
        "HP Multi Jet Fusion nylon: dark grey, granular matte.", lambda t: M.plastic(t, "#55575A", finish="vdi39", sss=0.0))
    add("enc:sls_pa12_white", "SLS PA12 White", E, ["sls", "pa12"], "Laser-sintered nylon: chalky white, granular.",
        lambda t: M.plastic(t, "#E6E4DE", finish="vdi42", sss=0.15))
    # --- clear
    E = "Enclosure/Clear (Acrylic, PC, Glass)"
    add("enc:pmma_clear", "Acrylic PMMA Clear", E, ["acrylic", "pmma", "clear"], "Cast/extruded acrylic, n=1.49.",
        lambda t: M.glass(t, "#FFFFFF", rough=0.0, ior=1.49))
    add("enc:pc_clear", "Polycarbonate Clear", E, ["polycarbonate", "clear"], "Clear PC window, n=1.585.",
        lambda t: M.glass(t, "#FFFFFF", rough=0.01, ior=1.585))
    add("enc:glass_sodalime", "Glass Soda-lime", E, ["glass"], "Float glass, faint green edge tint, n=1.52.",
        lambda t: M.glass(t, "#F2FBF5", rough=0.0, ior=1.52))
    add("enc:cover_glass_display", "Display Cover Glass (screen off)", E, ["display", "cover glass"],
        "Aluminosilicate cover over an off display: black with mirror coat.", lambda t: M.display_glass(t))
    add("enc:pmma_smoked", "Acrylic Smoked Grey", E, ["acrylic", "smoked", "tinted"], "Transparent grey-tinted acrylic (IR/display windows).",
        lambda t: M.glass(t, "#6E6E6E", rough=0.0, ior=1.49))
    add("enc:pmma_tint_blue", "Acrylic Tinted Blue", E, ["acrylic", "tinted"], "Transparent blue-tinted acrylic.",
        lambda t: M.glass(t, "#6F9BE0", rough=0.0, ior=1.49))
    # --- frosted & diffusers
    E = "Enclosure/Frosted & Diffusers"
    for key, name, frost, ior, desc in [
        ("enc:pmma_satin", "Acrylic Satin (light etch)", 0.25, 1.49, "Lightly etched acrylic: image blurs, light passes."),
        ("enc:pmma_frosted", "Acrylic Frosted", 0.45, 1.49, "Frosted acrylic (one-side matte)."),
        ("enc:pmma_sandblasted", "Acrylic Sandblasted", 0.7, 1.49, "Sandblasted acrylic: strong scatter, coarse sheen."),
        ("enc:pc_frosted", "Polycarbonate Frosted", 0.45, 1.585, "Frosted PC window/diffuser."),
    ]:
        add(key, name, E, ["frosted", "diffuser"], desc,
            lambda t, f=frost, n=ior: M.translucent_plastic(t, "#F6F6F4", frost=f, ior=n))
    add("enc:opal_diffuser", "Opal Diffuser White (PMMA)", E, ["opal", "diffuser", "led"],
        "Volume-diffusing opal acrylic: hides LED hot-spots, low clarity, high scatter.",
        lambda t: principled_mat(t, **{"Base Color": (0.92, 0.92, 0.90, 1), "Roughness": 0.35, "IOR": 1.49,
                                       "Transmission Weight": 0.45, "Subsurface Weight": 0.8,
                                       "Subsurface Scale": 0.004, "Subsurface Radius": (1.0, 1.0, 1.0)}))
    add("enc:diffuser_lit", "LED Diffuser White (lit)", E, ["diffuser", "emission"],
        "Diffuser with LED behind it on; tune Emission Strength.",
        lambda t: M.translucent_plastic(t, "#F4F4F2", frost=0.5, ior=1.49, led_color="#FFF2DE", led_strength=4.0))
    # --- metals
    E = "Enclosure/Metals"
    for key, name, kind, fin, ano in [
        ("enc:alu_bead", "Aluminium Bead-blast Natural", "aluminum", "bead_blast", None),
        ("enc:alu_brushed", "Aluminium Brushed", "aluminum", "brushed", None),
        ("enc:alu_polished", "Aluminium Polished", "aluminum", "polished", None),
        ("enc:alu_anod_black", "Anodised Black", "aluminum", "bead_blast", "#1A1A1C"),
        ("enc:alu_anod_spacegray", "Anodised Space Grey", "aluminum", "bead_blast", "#5A5D61"),
        ("enc:alu_anod_blue", "Anodised Blue", "aluminum", "bead_blast", "#2B5FB4"),
        ("enc:alu_anod_red", "Anodised Red", "aluminum", "bead_blast", "#B32025"),
        ("enc:alu_anod_gold", "Anodised Champagne Gold", "aluminum", "bead_blast", "#D9C08A"),
        ("enc:ss_brushed", "Stainless Steel Brushed", "stainless", "brushed", None),
        ("enc:ss_polished", "Stainless Steel Polished", "stainless", "polished", None),
        ("enc:chrome", "Chrome Plated", "chrome", "polished", None),
        ("enc:brass_satin", "Brass Satin", "brass", "satin", None),
        ("enc:copper_raw", "Copper Raw", "copper", "satin", None),
        ("enc:titanium_bead", "Titanium Bead-blast", "titanium", "bead_blast", None),
        ("enc:zinc_diecast", "Zinc Die-cast (raw)", "steel", "cast", None),
    ]:
        add(key, name, E, ["metal", kind, fin], f"{kind} {fin}" + (" anodised" if ano else ""),
            lambda t, k=kind, f=fin, a=ano: M.metal(t, k, f, anodize=a))
    add("enc:powder_black", "Powder Coat Black (sheet metal)", E, ["powder coat", "sheet metal"], "Fine-texture black powder coat.",
        lambda t: M.paint(t, "#151515", gloss=0.15))
    add("enc:powder_white", "Powder Coat White (sheet metal)", E, ["powder coat", "sheet metal"], "White powder coat.",
        lambda t: M.paint(t, "#EAEAE6", gloss=0.15))
    # --- fasteners
    E = "Enclosure/Fasteners & Inserts"
    add("enc:screw_black_oxide", "Screw Black Oxide", E, ["screw", "fastener"], "Black-oxide alloy steel (DIN 912).",
        lambda t: principled_mat(t, **{"Base Color": (0.06, 0.06, 0.065, 1), "Metallic": 1.0, "Roughness": 0.35}))
    add("enc:screw_zinc", "Screw Zinc-plated", E, ["screw", "fastener", "zinc"], "Clear-zinc plated steel.",
        lambda t: M.metal(t, "steel", "satin", bevel_mm=0.05))
    add("enc:screw_stainless", "Screw Stainless A2", E, ["screw", "fastener", "stainless"], "A2/A4 stainless.",
        lambda t: M.metal(t, "stainless", "satin", bevel_mm=0.05))
    add("enc:insert_brass", "Heat-set Insert Brass", E, ["insert", "brass"], "Knurled brass heat-set insert.",
        lambda t: M.metal(t, "brass", "satin", bevel_mm=0.05))
    # --- graphics & labels
    E = "Enclosure/Graphics & Labels"
    add("enc:ink_white", "Pad-Print Ink White", E, ["ink", "logo"], "White pad-print/UV ink for dark housings.",
        lambda t: M.ink(t, "#EDEDE8"))
    add("enc:laser_etch_abs", "Laser Etch on Dark Plastic", E, ["laser", "marking"],
        "Laser-foamed marking on dark ABS/PC: lighter grey, matte.", lambda t: M.plastic(t, "#8A8A88", finish="vdi36", sss=0.0, bevel_mm=0.0))
    add("enc:label_white_pet", "Label White PET (gloss)", E, ["label", "sticker"], "Glossy white polyester rating label.",
        lambda t: M.plastic(t, "#F2F2EE", finish="glossy", sss=0.0, bevel_mm=0.0, coat=0.5))
    add("enc:label_silver", "Label Silver Polyester", E, ["label", "sticker", "metallised"], "Metallised silver rating label.",
        lambda t: M.metal(t, "aluminum", "satin", bevel_mm=0.0))
    return S


# Project materials taken as-is (tuned in the Florence renders) and where they belong.
PROJECT_MAP = [
    ("PCB_Mask_green_glossy", "pcb_mask:green:glossy", "Mask Green Glossy (LPI)", "PCB/Solder Mask"),
    ("PCB_Silk_white", "pcb_silk:white", "Silkscreen White", "PCB/Silkscreen"),
    ("PCB_Finish_ENIG", "pcb_finish:ENIG", "ENIG (Gold over Nickel)", "PCB/Copper & Surface Finish"),
    ("PCB_Copper_UnderMask", "pcb_copper_undermask", "Copper Under Mask (micro-etched)", "PCB/Copper & Surface Finish"),
    ("PCB_FR4", "pcb_fr4", "FR4 Core Edge (glass-epoxy)", "PCB/Substrate"),
    ("PCB_Solder", "pcb_solder", "Solder SAC305 (reflowed)", "PCB/Solder"),
    ("CMP_epoxy_black", "cmp:epoxy_black", "Epoxy Mould Compound Black (IC)", "Components/IC Packages"),
    ("CMP_laser_mark", "cmp:laser_mark", "Laser Marking on Metal Shield", "Components/IC Packages"),
    ("CMP_ceramic_tan", "cmp:ceramic_tan", "MLCC Ceramic Tan", "Components/Passives & Discretes"),
    ("CMP_plastic_B78426", "cmp:body_amber", "Discrete Body Amber", "Components/Passives & Discretes"),
    ("CMP_plastic_C1A734", "cmp:body_ochre", "Discrete Body Ochre", "Components/Passives & Discretes"),
    ("CMP_plastic_E4D6BB", "cmp:body_beige", "Component Body Beige", "Components/Passives & Discretes"),
    ("CMP_plastic_dark", "cmp:plastic_dark", "LCP/PA Black (connector housing)", "Components/Connector Plastics"),
    ("CMP_plastic_natural", "cmp:plastic_natural", "Nylon Natural (JST housing)", "Components/Connector Plastics"),
    ("CMP_plastic_white", "cmp:plastic_white", "PBT/Nylon White (connector)", "Components/Connector Plastics"),
    ("CMP_metal_tin", "cmp:metal_tin", "Tin Plating (leads, terminations)", "Components/Connector & Shield Metals"),
    ("CMP_metal_nickel", "cmp:metal_nickel", "Nickel Plating (USB, SIM, shield cans)", "Components/Connector & Shield Metals"),
    ("CMP_gold", "cmp:gold", "Gold Plating (contacts, castellations)", "Components/Connector & Shield Metals"),
    ("SRC_Plastic___Matte__White_", "enc:abs_white_vdi30", "ABS White VDI30", "Enclosure/Injection Plastics (ABS, PC, ASA)"),
    ("SRC_Plastic___Matte__Gray_", "enc:abs_gray_vdi30", "ABS Grey VDI30", "Enclosure/Injection Plastics (ABS, PC, ASA)"),
    ("SRC_Plastic___Translucent_Matte__White_", "enc:diffuser_white", "LED Diffuser White Translucent", "Enclosure/Frosted & Diffusers"),
    ("SRC_Plastic___Translucent_Matte__Gray_", "enc:translucent_gray", "Translucent Smoked Grey (cover)", "Enclosure/Frosted & Diffusers"),
    ("SRC_inlay_ink", "enc:ink_dark", "Pad-Print Ink Dark Grey", "Enclosure/Graphics & Labels"),
]
PROJECT_NAMES = {row[0]: row[1] for row in PROJECT_MAP}      # project material name -> key

# Original hand-made materials of the library: kept unchanged, filed into the catalogue tree.
LEGACY_MAP = {
    "Wire gold": ("legacy:wire_gold", "Components/Wire & Leads"),
    "Wire Copper": ("legacy:wire_copper", "Components/Wire & Leads"),
    "White Silkscreen": ("legacy:silk_white", "PCB/Silkscreen"),
    "Stainless Steel Components": ("legacy:stainless_304", "Components/Connector & Shield Metals"),
    "Stackup PCB": ("legacy:stackup", "PCB/Substrate"),
    "Core": ("legacy:core", "PCB/Substrate"),
    "Green SolderMask": ("legacy:mask_green", "PCB/Solder Mask"),
    "Copper PCB": ("legacy:copper", "PCB/Copper & Surface Finish"),
    "Plastic White Sub": ("legacy:plastic_white_sss", "Components/Connector Plastics"),
    "Plastic Black 3": ("legacy:plastic_black", "Components/Connector Plastics"),
    "Plastic Black rough": ("legacy:plastic_black_rough", "Components/IC Packages"),
    "Inductor Body": ("legacy:inductor_body", "Components/Passives & Discretes"),
    "Capacitor body": ("legacy:capacitor_body", "Components/Passives & Discretes"),
    "LED RED": ("legacy:led_red", "Components/LEDs & Optics"),
    "LED GREEN": ("legacy:led_green", "Components/LEDs & Optics"),
    "LED YELLOW": ("legacy:led_yellow", "Components/LEDs & Optics"),
}


# ------------------------------------------------------------------ build (inside the library .blend)

def _mark(mat, key, cat, tags, desc, author="Alex Batista / blender-product-render"):
    mat["bpr_key"] = key
    if not mat.asset_data:
        mat.asset_mark()
    ad = mat.asset_data
    ad.catalog_id = catalog_uuid(cat)
    ad.description = desc
    ad.author = author
    for t in list(ad.tags):
        ad.tags.remove(t)
    for t in tags:
        ad.tags.new(t, skip_if_exists=True)
    mat.use_fake_user = True


def write_catalogs(lib_dir):
    lines = ["# This is an Asset Catalog Definition file for Blender.", "#",
             "# Empty lines and lines starting with `#` will be ignored.",
             "# The first non-ignored line should be the version indicator.",
             '# Other lines are of the format "UUID:catalog/path/for/assets:simple catalog name"', "",
             "VERSION 1", "", f"{ROOT_UUID}:{LIB_NAME}:{LIB_NAME}"]
    for g in sorted({c.split("/")[0] for c in CATALOGS}):
        lines.append(f"{catalog_uuid(g)}:{LIB_NAME}/{g}:{LIB_NAME}-{g}")
    for c in CATALOGS:
        lines.append(f"{catalog_uuid(c)}:{LIB_NAME}/{c}:{LIB_NAME}-{c.replace('/', '-')}")
    open(os.path.join(lib_dir, "blender_assets.cats.txt"), "w", encoding="utf-8").write("\n".join(lines) + "\n")


def build(project_blend=None, previews=True, preview_dir=None):
    """Fill the currently open library .blend: re-file the original materials, take the exact
    project materials, build the procedural set, write catalogs + index, render previews.
    Returns a report; the caller saves the file."""
    import bpr_materials as M
    use_lib = M.USE_LIBRARY
    M.USE_LIBRARY = False        # builders must build here, not fetch from this same library
    try:
        return _build(project_blend, previews, preview_dir)
    finally:
        M.USE_LIBRARY = use_lib


def _build(project_blend, previews, preview_dir):
    lib_blend = bpy.data.filepath
    lib_dir = os.path.dirname(lib_blend)
    index, report = {}, {"legacy": [], "project": [], "built": [], "errors": []}
    for name, (key, cat) in LEGACY_MAP.items():
        m = bpy.data.materials.get(name)
        if m:
            desc = (m.asset_data.description if m.asset_data else "") or "Hand-made (original library)."
            _mark(m, key, cat, ["legacy"], desc)
            index[key] = _index_entry(m, key, cat)
            report["legacy"].append(name)
    if project_blend:
        with bpy.data.libraries.load(project_blend, link=False) as (src, dst):
            wanted = [row[0] for row in PROJECT_MAP if row[0] in src.materials]
            dst.materials = list(wanted)
        got = {n: m for n, m in zip(wanted, dst.materials) if m}
        for src_name, key, name, cat in PROJECT_MAP:
            m = got.get(src_name)
            if m is None:
                report["errors"].append(f"missing in project: {src_name}")
                continue
            old = bpy.data.materials.get(name)
            if old and old is not m:
                old.user_remap(m); bpy.data.materials.remove(old)
            m.name = name
            _mark(m, key, cat, ["florence", "project-tuned"], f"Exact material from the Florence renders ({src_name}).")
            index[key] = _index_entry(m, key, cat)
            report["project"].append(name)
    for i, (key, name, cat, tags, desc, fn) in enumerate(_spec()):
        if key in index:
            continue
        try:
            m = fn(f"__bpr_tmp_{i}")
            old = bpy.data.materials.get(name)
            if old and old is not m:
                old.user_remap(m); bpy.data.materials.remove(old)
            m.name = name
            _mark(m, key, cat, tags, desc)
            index[key] = _index_entry(m, key, cat)
            report["built"].append(name)
        except Exception as e:
            report["errors"].append(f"{key}: {e!r}")
    # ceramic bodies get their translucency here, whether they came from the project or _spec()
    for key in CERAMIC_KEYS:
        if key in index:
            m = bpy.data.materials[index[key]["name"]]
            ceramic_body(m)
            index[key] = _index_entry(m, key, index[key]["catalog"])
            report.setdefault("ceramic", []).append(m.name)
    for key in TIN_KEYS:
        if key in index:
            m = bpy.data.materials[index[key]["name"]]
            matte_tin(m)
            index[key] = _index_entry(m, key, index[key]["catalog"])
            report.setdefault("matte_tin", []).append(m.name)
    for key in SOLDER_KEYS:
        if key in index:
            m = bpy.data.materials[index[key]["name"]]
            satin_solder(m)
            index[key] = _index_entry(m, key, index[key]["catalog"])
            report.setdefault("satin_solder", []).append(m.name)
    merged = dedupe_library(DEDUPE_PREFER)
    if merged:
        report["merged_duplicates"] = merged
        for mm in bpy.data.materials:
            k = mm.get("bpr_key")
            if k:
                for alias in mm.get("bpr_aliases", []):
                    akey, _, acat = alias.partition("|")
                    index[akey] = dict(_index_entry(mm, akey, acat), alias_of=k)
        index = {k: v for k, v in index.items() if v.get("alias_of") or v["name"] in bpy.data.materials}
    write_catalogs(lib_dir)
    import time
    json.dump({"id": LIB_ID, "version": time.strftime("%Y.%m.%d.%H%M"),
               "blend": os.path.basename(lib_blend), "materials": index},
              open(os.path.join(lib_dir, INDEX_FILE), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    if previews:
        new_keys = [k for k in index if not k.startswith("legacy:")]
        report["previews"] = render_previews([bpy.data.materials[index[k]["name"]] for k in new_keys], preview_dir)
    return report


def extend(previews=True, preview_dir=None, keys=None):
    """Add to the open library .blend only the _spec() entries it does not have yet (new keys),
    render their previews and rewrite the index. Existing assets — project-tuned ones and
    hand adjustments included — are left untouched, unlike build(), which rebuilds the whole
    procedural set. keys: restrict to these keys. The caller saves (or runs bundle())."""
    import bpr_materials as M
    have = set()
    for m in bpy.data.materials:
        if m.get("bpr_key"):
            have.add(m["bpr_key"])
            have.update(a.partition("|")[0] for a in m.get("bpr_aliases", []))
    use_lib = M.USE_LIBRARY
    M.USE_LIBRARY = False
    added, errors = [], []
    try:
        for i, (key, name, cat, tags, desc, fn) in enumerate(_spec()):
            if key in have or (keys and key not in keys):
                continue
            try:
                m = fn(f"__bpr_new_{i}")
                if bpy.data.materials.get(name) not in (None, m):
                    errors.append(f"{key}: a material named {name!r} already exists")
                    bpy.data.materials.remove(m)
                    continue
                m.name = name
                _mark(m, key, cat, tags, desc)
                added.append(m)
            except Exception as e:
                errors.append(f"{key}: {e!r}")
    finally:
        M.USE_LIBRARY = use_lib
    rep = {"added": [m.name for m in added], "errors": errors}
    if previews and added:
        rep["previews"] = render_previews(added, preview_dir)
    if bpy.data.filepath:
        rep["index"] = reindex()
    return rep


def render_previews(mats, out_dir=None, size=256, samples=64, exposure=-2.4):
    """Render each material on a 30 mm sphere over a checker floor (real scale, so grain, bump
    and refraction read correctly) and store it as the asset's custom preview. Works headless."""
    import bmesh
    from mathutils import Vector
    out_dir = out_dir or os.path.join(bpy.app.tempdir, "bpr_previews")
    os.makedirs(out_dir, exist_ok=True)
    sc = bpy.data.scenes.new("_BPR_PREVIEW")
    sc.render.engine = "CYCLES"
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dt in ("OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = dt; prefs.get_devices()
                for d in prefs.devices: d.use = True
                sc.cycles.device = "GPU"; break
            except Exception:
                continue
    except Exception:
        pass
    sc.cycles.samples = samples; sc.cycles.use_denoising = True
    sc.render.resolution_x = sc.render.resolution_y = size
    sc.render.film_transparent = False
    sc.view_settings.view_transform = "AgX"; sc.view_settings.exposure = exposure
    w = bpy.data.worlds.new("_BPR_PREVIEW_world"); sc.world = w
    try:
        w.use_nodes = True          # needed on 4.x; worlds always use nodes on 5.x
    except AttributeError:
        pass
    wnt = w.node_tree
    bg = wnt.nodes.get("Background") or wnt.nodes.new("ShaderNodeBackground")
    wout = wnt.nodes.get("World Output") or wnt.nodes.new("ShaderNodeOutputWorld")
    if not bg.outputs[0].is_linked:
        wnt.links.new(bg.outputs[0], wout.inputs[0])
    bg.inputs[0].default_value = (0.55, 0.56, 0.58, 1); bg.inputs[1].default_value = 0.6
    col = bpy.data.collections.new("_BPR_PREVIEW"); sc.collection.children.link(col)
    me = bpy.data.meshes.new("_bpr_sphere"); bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=96, v_segments=48, radius=0.015)
    bm.to_mesh(me); bm.free()
    for p in me.polygons: p.use_smooth = True
    sph = bpy.data.objects.new("_bpr_sphere", me); col.objects.link(sph)
    fl = bpy.data.meshes.new("_bpr_floor"); bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5); bm.to_mesh(fl); bm.free()
    flo = bpy.data.objects.new("_bpr_floor", fl); flo.location.z = -0.015; col.objects.link(flo)
    fm = bpy.data.materials.new("_bpr_floor_mat")
    try:
        fm.use_nodes = True
    except AttributeError:
        pass
    fb = fm.node_tree.nodes.get("Principled BSDF")
    ck = fm.node_tree.nodes.new("ShaderNodeTexChecker"); ck.inputs["Scale"].default_value = 40.0
    ck.inputs["Color1"].default_value = (0.62, 0.62, 0.62, 1); ck.inputs["Color2"].default_value = (0.42, 0.42, 0.42, 1)
    fm.node_tree.links.new(ck.outputs["Color"], fb.inputs["Base Color"]); fb.inputs["Roughness"].default_value = 0.8
    fl.materials.append(fm)
    for nm, loc, size_m, e in (("_bpr_key", (-0.09, -0.07, 0.11), 0.10, 9.0), ("_bpr_rim", (0.08, 0.10, 0.06), 0.06, 4.0)):
        ld = bpy.data.lights.new(nm, "AREA"); ld.size = size_m; ld.energy = e
        lo = bpy.data.objects.new(nm, ld); lo.location = loc; col.objects.link(lo)
        d = Vector((0, 0, 0)) - lo.location; lo.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    cd = bpy.data.cameras.new("_bpr_cam"); cd.lens = 85
    cam = bpy.data.objects.new("_bpr_cam", cd); col.objects.link(cam)
    cam.location = (0.0, -0.115, 0.045)
    cam.rotation_euler = (Vector((0, 0, 0)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    sc.camera = cam
    win = bpy.context.window
    prev_scene = win.scene if win else None
    if win:
        win.scene = sc
    done = []
    for m in mats:
        me.materials.clear(); me.materials.append(m)
        p = os.path.join(out_dir, "".join(ch if ch.isalnum() else "_" for ch in m.name) + ".png")
        sc.render.filepath = p
        bpy.ops.render.render(write_still=True, scene=sc.name)
        img = bpy.data.images.load(p, check_existing=False)
        px = list(img.pixels)
        bpy.data.images.remove(img)
        pv = m.preview_ensure()
        pv.image_size = (size, size)
        pv.image_pixels_float = px
        done.append(m.name)
    if win and prev_scene:
        win.scene = prev_scene
    for o in list(col.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.collections.remove(col)
    for d in (me, fl):
        bpy.data.meshes.remove(d)
    bpy.data.materials.remove(fm); bpy.data.cameras.remove(cd)
    for nm in ("_bpr_key", "_bpr_rim"):
        if bpy.data.lights.get(nm): bpy.data.lights.remove(bpy.data.lights[nm])
    bpy.data.scenes.remove(sc); bpy.data.worlds.remove(w)
    return {"rendered": len(done), "dir": out_dir}


def refresh_previews(out_dir=None, keys=None, **kw):
    """Re-render the custom previews of the open library (all non-legacy assets, or `keys`)."""
    idx = json.load(open(os.path.join(os.path.dirname(bpy.data.filepath), INDEX_FILE), encoding="utf-8"))["materials"]
    keys = keys or [k for k in idx if not k.startswith("legacy:")]
    mats = [bpy.data.materials[idx[k]["name"]] for k in keys if idx[k]["name"] in bpy.data.materials]
    return render_previews(mats, out_dir, **kw)

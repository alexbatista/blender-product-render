"""Pipeline ledger: which phases ran on this .blend, with what, how long, and what is stale.

    import bpr_state as ST
    ST.status()                      # table of phases, the next one to run, drift warnings
    ST.require("shading")            # raises RequirementError naming the missing phases
    ST.files()                       # original file, current working file, product folder

The ledger is a JSON text datablock (`BPR_STATE`) inside the .blend, so it travels with the
file: a working file opened later carries the state it had when it was saved, and a new session
reads where the work stopped without inspecting the scene. bpr_phases writes it; call the
functions here directly only for phases run by hand (animation) or to reset a phase.

Phase graph (`REQUIRES`): a phase runs only when the phases it requires are `done` or
`skipped`. When a phase finishes, every phase that depends on it (transitively) and was
already done becomes `stale` — the analogue of make: re-running `geometry` after `shading`
leaves the materials on objects that changed, so look-dev must be checked again.

Drift: phases that change geometry store a fingerprint of the product meshes (object, vertex
and face counts). status() compares it with the scene; a mismatch means someone edited the
model outside the pipeline, so the later phases may be working on something else than the
ledger says.

Statuses: pending (never run), running (started, more steps or batches left), waiting (a
step needs the user's answer), done, skipped, stale (an upstream phase ran again), failed.

Files (incremental working file): the user's original .blend is never written. Each file the
pipeline writes to carry the work forward (phase checkpoint, background-job input copy,
`_partial` result, render-queue copy) supersedes the one before it. Once the new file exists
and is the one open in the session, promote() deletes the superseded ones and their `.blend1`
backups, so the product folder holds only the original, one current working file and the
material library (plus small logs/JSON, which are kept). The ledger key `files` records
`original` (with any other protected paths in `keep`), `current`, the intermediates written
since (`temp`) and, in a file about to be opened, what it `supersedes`. Deletion is limited
to .blend/.blend1 files inside the product folder (the original's folder) that are neither
protected nor in use by a running job. A sweep also removes leftovers that carry this
product's skill names (`<stem>_bpr_NN_<phase>[_partial].blend`,
`_bpr_jobs/<stem>_<phase>_in_<stamp>.blend`) but are no longer recorded, e.g. after a crash.
Why one file instead of a chain of checkpoints: a dense board import is hundreds of MB per
copy, and a chain of eight phases plus job inputs and queue copies filled gigabytes; worse,
the session kept the name of an older file, so a plain save overwrote a checkpoint. The cost
is that an earlier state is no longer on disk: redoing prepare or organize (which cannot run
twice on one scene) means starting again from the original (restore()).
"""
import bpy
import json
import os
import re
import time
import bpr_util as U

TEXT = "BPR_STATE"
VERSION = 1

PHASES = ["prepare", "organize", "geometry", "shading", "stage", "lookdev", "animate", "render"]
REQUIRES = {
    "prepare": [],
    "organize": ["prepare"],
    "geometry": ["organize"],
    "shading": ["geometry"],
    "stage": ["geometry"],
    "lookdev": ["shading", "stage"],
    "animate": ["stage"],
    "render": ["lookdev"],
}
CHANGES_GEOMETRY = ("prepare", "organize", "geometry")
# normalize and organize rename, re-parent and rescale: running them twice on the same scene
# is not supported. Redo them from the user's original file (restore()).
NOT_RERUNNABLE = ("prepare", "organize")
SATISFIED = ("done", "skipped")

progress = U.progress          # re-exported: bpr_state.progress(msg, done, total)


class RequirementError(RuntimeError):
    pass


# ------------------------------------------------------------------ storage

def _blank():
    return {"version": VERSION, "source": None, "phases": {}, "history": [],
            "files": {"original": None, "keep": [], "current": None, "temp": [], "supersedes": []}}


def load():
    """The ledger as a dict (a blank one when the file has none)."""
    t = bpy.data.texts.get(TEXT)
    if t is None:
        return _blank()
    try:
        d = json.loads(t.as_string() or "{}")
    except ValueError:
        return _blank()
    base = _blank()
    files = dict(base["files"], **(d.get("files") or {}))
    base.update(d)
    base["files"] = files
    return base


def save(state):
    t = bpy.data.texts.get(TEXT) or bpy.data.texts.new(TEXT)
    t.from_string(json.dumps(state, indent=1, default=str))
    return state


def entry(phase, state=None):
    _check(phase)
    state = state or load()
    return state["phases"].get(phase, {"status": "pending"})


def _check(phase):
    if phase not in REQUIRES:
        raise ValueError(f"unknown phase {phase!r}; phases: {', '.join(PHASES)}")


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _log(state, phase, event, **kw):
    rec = {"t": _now(), "phase": phase, "event": event}
    rec.update(kw)
    state["history"].append(rec)
    state["history"] = state["history"][-200:]


# ------------------------------------------------------------------ graph

def dependents(phase):
    """Every phase that requires `phase`, directly or through another phase."""
    out, todo = [], [phase]
    while todo:
        p = todo.pop()
        for q, reqs in REQUIRES.items():
            if p in reqs and q not in out:
                out.append(q)
                todo.append(q)
    return [p for p in PHASES if p in out]


def missing(phase, state=None):
    """Required phases that are not done/skipped, as {phase: status}."""
    _check(phase)
    state = state or load()
    return {p: entry(p, state)["status"] for p in REQUIRES[phase]
            if entry(p, state)["status"] not in SATISFIED}


def require(phase, force=False):
    """Raise RequirementError when a required phase is not done/skipped (force: only report)."""
    miss = missing(phase)
    if miss and not force:
        raise RequirementError(
            f"phase {phase!r} needs " + ", ".join(f"{p} ({s})" for p, s in miss.items())
            + ": run those first (bpr_phases.run(<phase>)), or pass force=True if the scene is "
              "already in that state by other means")
    return miss


# ------------------------------------------------------------------ transitions

def begin(phase, params=None, state=None):
    """Start (or restart) a phase: status running, step cursor at 0, previous steps cleared."""
    _check(phase)
    state = state or load()
    if not state.get("source") and bpy.data.filepath:
        state["source"] = _source_stem(bpy.data.filepath)
    if bpy.data.filepath and not state["files"].get("original"):
        set_original(bpy.data.filepath, state)
    e = {"status": "running", "started": _now(), "params": params or {}, "step": 0,
         "steps": {}, "answers": {}, "t0": time.time(), "active_s": 0.0}
    state["phases"][phase] = e
    _log(state, phase, "begin")
    return save(state)


def mark(phase, status="done", summary=None, state=None, reason=None):
    """Close a phase. done → its dependents that were done become stale; phases that change
    geometry store the fingerprint used by the drift check."""
    _check(phase)
    if status not in ("done", "skipped", "failed", "waiting", "running", "pending", "stale"):
        raise ValueError(f"bad status {status!r}")
    state = state or load()
    e = state["phases"].setdefault(phase, {"status": "pending"})
    e["status"] = status
    if summary is not None:
        e["summary"] = _compact(summary)
    if reason:
        e["reason"] = reason
    if status in ("done", "skipped", "failed"):
        e["finished"] = _now()
        e.pop("cursor", None)
    if status in SATISFIED:
        if phase in CHANGES_GEOMETRY:
            e["fingerprint"] = fingerprint()
        stale = []
        for d in dependents(phase):
            de = state["phases"].get(d)
            if de and de.get("status") in ("done", "running", "waiting"):
                de["status"] = "stale"
                de["reason"] = f"{phase} ran again on {_now()}"
                stale.append(d)
        if stale:
            e["made_stale"] = stale
    _log(state, phase, status, **({"reason": reason} if reason else {}))
    return save(state)


def skip(phase, reason):
    """Mark a phase as not needed (e.g. organize on a file that is already organised)."""
    return mark(phase, "skipped", reason=reason)


def reset(phase):
    """Forget a phase's result (status pending), to redo a phase that is safe to re-run."""
    state = load()
    state["phases"].pop(phase, None)
    _log(state, phase, "reset")
    return save(state)


def next_phase(state=None):
    """First phase that is not done/skipped and whose requirements are met (None: all done)."""
    state = state or load()
    for p in PHASES:
        if entry(p, state)["status"] in SATISFIED:
            continue
        if not missing(p, state):
            return p
    return None


# ------------------------------------------------------------------ fingerprint / drift

def product_meshes(scene=None):
    """Mesh objects of the product (not cameras, rigs, backdrops or diagnostic helpers)."""
    sc = scene or bpy.context.scene
    out = []
    for o in sc.objects:
        if o.type != "MESH" or o.name.startswith(U.SETUP_PREFIXES):
            continue
        if o.get("bpr_role") in U.SETUP_ROLES:
            continue
        if any(U.is_setup_collection(c) for c in o.users_collection):
            continue
        out.append(o)
    return out


def fingerprint(scene=None):
    """'objects:vertices:faces' of the product meshes: cheap, and changes with any edit that
    adds, removes, splits, joins or remeshes geometry (moves alone do not change it)."""
    objs = product_meshes(scene)
    v = sum(len(o.data.vertices) for o in objs)
    f = sum(len(o.data.polygons) for o in objs)
    return f"{len(objs)}:{v}:{f}"


def drift(state=None):
    """None, or {phase, ledger, scene} when the scene's fingerprint no longer matches the one
    stored by the last geometry-changing phase that finished."""
    state = state or load()
    last = None
    for p in CHANGES_GEOMETRY:
        e = entry(p, state)
        if e["status"] in SATISFIED and e.get("fingerprint"):
            last = (p, e["fingerprint"])
    if not last:
        return None
    now = fingerprint()
    if now == last[1]:
        return None
    return {"phase": last[0], "ledger": last[1], "scene": now,
            "note": "the product meshes changed since this phase finished (objects:verts:faces); "
                    "later phases may describe a different model — ask the user what changed"}


# ------------------------------------------------------------------ working files

_CKPT = re.compile(r"_bpr_\d\d_[a-z]+(_partial)?$")


def _source_stem(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    return _CKPT.sub("", stem)


def _abs(p):
    return os.path.abspath(p) if p else None


def _key(p):
    return os.path.normcase(os.path.realpath(p)) if p else None


def _fs(state):
    return state.setdefault("files", _blank()["files"])


def set_original(path, state=None):
    """Record `path` as the user's original file: never written by the pipeline, never deleted.
    The first saved file a phase starts on is recorded automatically (begin())."""
    own = state is None
    state = state or load()
    f = _fs(state)
    p = _abs(path)
    if not f.get("original"):
        f["original"] = p
    if _key(p) not in {_key(k) for k in f["keep"]}:
        f["keep"].append(p)
    return save(state) if own else state


def protect(path, state=None):
    """Add a file to the protected set (e.g. the copy holding the user's unsaved work)."""
    own = state is None
    state = state or load()
    f = _fs(state)
    if not f.get("original"):
        f["original"] = _abs(path)
    if _key(path) not in {_key(k) for k in f["keep"]}:
        f["keep"].append(_abs(path))
    return save(state) if own else state


def register(path, state=None):
    """Record an intermediate .blend the pipeline wrote (job input, partial, queue copy): it is
    deleted when a newer working file is promoted. Call before saving a copy, so the copy's
    own ledger knows it too."""
    own = state is None
    state = state or load()
    f = _fs(state)
    if _key(path) not in {_key(k) for k in f["temp"]}:
        f["temp"].append(_abs(path))
    return save(state) if own else state


def product_dir(state=None):
    """The folder the policy may delete in: the original's folder (else the open file's)."""
    f = _fs(state or load())
    p = f.get("original") or f.get("current") or bpy.data.filepath
    return os.path.dirname(_abs(p)) if p else None


def files(state=None):
    """{original, keep, current, product_dir, open}: where the work lives."""
    state = state or load()
    f = _fs(state)
    return {"original": f.get("original"), "keep": list(f.get("keep") or []), "current": f.get("current"),
            "product_dir": product_dir(state), "open": bpy.data.filepath or None}


def _why_not(path, state, exclude):
    """None when `path` may be deleted, else the reason it is kept."""
    f = _fs(state)
    k = _key(path)
    protected = {_key(x) for x in (f.get("keep") or []) + [f.get("original")] if x}
    if k in protected or (k.endswith(".blend1") and k[:-1] in protected):
        return "protected (original)"
    if k in {_key(x) for x in exclude if x} or k == _key(bpy.data.filepath or None):
        return "in use"
    if not k.endswith((".blend", ".blend1")):
        return "not a .blend"
    d = product_dir(state)
    if not d:
        return "no product folder (file never saved)"
    try:
        inside = os.path.commonpath([k, _key(d)]) == _key(d)
    except ValueError:              # another drive on Windows
        inside = False
    if not inside:
        return "outside the product folder"
    if not os.path.isfile(path):
        return "missing"
    return None


def _delete(paths, state, exclude=()):
    out = {"deleted": [], "kept": [], "freed_mb": 0.0}
    seen = set()
    for p in paths:
        for q in (p, p + "1" if p.endswith(".blend") else None):
            if not q or _key(q) in seen:
                continue
            seen.add(_key(q))
            why = _why_not(q, state, exclude)
            if why == "missing" or (why and q != p):     # absent, or a .blend1 next to a kept file
                continue
            if why:
                out["kept"].append({"path": q, "reason": why})
                continue
            try:
                mb = os.path.getsize(q) / 1e6
                os.remove(q)
                out["deleted"].append(q)
                out["freed_mb"] += mb
            except OSError as ex:
                out["kept"].append({"path": q, "reason": f"delete failed: {ex}"})
    out["freed_mb"] = round(out["freed_mb"], 1)
    return out


def discard(paths, exclude=()):
    """Delete intermediates now (e.g. a render copy once its job ended), with the same guards
    as promote(): never the original, never outside the product folder, never the open file."""
    return _delete([_abs(p) for p in paths], load(), exclude)


def stage_working(path, state=None, extra=()):
    """Record that `path` is about to become the working file: what it supersedes (the current
    working file and the intermediates registered since) goes into `supersedes`. Call before
    saving `path`, so its own ledger carries the list; promote() deletes them once `path` is the
    open file."""
    own = state is None
    state = state or load()
    f = _fs(state)
    new = _key(path)
    victims = []
    for p in list(f.get("temp") or []) + [f.get("current")] + [_abs(x) for x in extra]:
        if p and _key(p) != new and _key(p) not in {_key(v) for v in victims}:
            victims.append(p)
    f["supersedes"], f["current"], f["temp"] = victims, _abs(path), []
    return save(state) if own else state


def sweep(state=None, exclude=(), dry_run=True):
    """Leftover working files of this product that the ledger no longer records (a crashed job,
    files from before this policy): `<stem>_bpr_NN_<phase>[_partial].blend[1]` in the product
    folder and `_bpr_jobs/<stem>_<phase>_in_<stamp>.blend[1]`. Other products' files never match
    (the stem is this ledger's source). dry_run: only list them."""
    state = state or load()
    d, stem = product_dir(state), state.get("source")
    if not d or not stem:
        return {"found": []}
    pats = [(d, re.compile(re.escape(stem) + r"_bpr_\d\d_[a-z]+(_partial)?\.blend1?$")),
            (os.path.join(d, "_bpr_jobs"), re.compile(re.escape(stem) + r"_[a-z]+_in_\d{8}_\d{6}\.blend1?$"))]
    current = _key(_fs(state).get("current"))
    found = []
    for folder, rx in pats:
        if os.path.isdir(folder):
            for n in sorted(os.listdir(folder)):
                p = os.path.join(folder, n)
                if rx.match(n) and _key(p) != current and _key(p).rstrip("1") != current:
                    found.append(p)
    if dry_run:
        return {"found": found}
    return _delete(found, state, exclude)


def promote(path=None, exclude=()):
    """Make `path` (default: the open file) the working file and delete what it supersedes.

    Refuses (deletes nothing) unless `path` exists, is not empty, is the file open in this
    session (so it loaded: the round-trip check) and the ledger names it as `current` (so it
    already carries the work of the files it replaces). Then deletes the `supersedes` list, the
    `.blend1` backup of `path`, and sweep() leftovers. exclude: paths in use (running jobs)."""
    path = _abs(path or bpy.data.filepath)
    state = load()
    f = _fs(state)
    if not path or not os.path.isfile(path) or os.path.getsize(path) == 0:
        return {"promoted": False, "reason": f"{path!r} does not exist or is empty: nothing deleted"}
    if _key(path) != _key(bpy.data.filepath or None):
        return {"promoted": False, "reason": "the file is not the one open in this session: open it first"}
    if _key(f.get("current")) != _key(path):
        return {"promoted": False, "reason": "the ledger does not name this file as the working file "
                                             "(stage_working was not called): nothing deleted"}
    r = _delete(list(f.get("supersedes") or []) + [path + "1"], state, exclude)
    sw = sweep(state, exclude, dry_run=False)
    for k in ("deleted", "kept"):
        r[k] += sw.get(k, [])
    r["freed_mb"] = round(r["freed_mb"] + sw.get("freed_mb", 0.0), 1)
    r.update(promoted=True, current=path, original=f.get("original"))
    return r


def checkpoint_path(phase, directory=None):
    """<dir>/<source stem>_bpr_<NN>_<phase>.blend; None when the file was never saved."""
    if not bpy.data.filepath and not directory:
        return None
    state = load()
    stem = state.get("source") or (_source_stem(bpy.data.filepath) if bpy.data.filepath else "product")
    d = directory or product_dir(state) or os.path.dirname(bpy.data.filepath)
    return os.path.join(d, f"{stem}_bpr_{PHASES.index(phase) + 1:02d}_{phase}.blend")


def checkpoint(phase, directory=None, exclude=(), background=False):
    """Save the working file of `phase` (<stem>_bpr_NN_<phase>.blend) and continue in it.

    Interactive: the session switches to the new file (never stays on the original, where a
    plain save would overwrite the user's file), then promote() deletes the files it supersedes.
    background=True (a background job): saves a copy and deletes nothing — the session promotes
    it in open_result() once the user agreed to open it. The ledger is updated first, so the
    saved file knows it finished `phase` and what it supersedes."""
    path = checkpoint_path(phase, directory)
    if path is None:
        return {"checkpoint": None, "note": "file never saved: no working file (save it to enable them)"}
    state = load()
    state["phases"].setdefault(phase, {"status": "pending"})["checkpoint"] = path
    stage_working(path, state)
    save(state)
    t = time.time()
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=background, compress=False)
    out = {"checkpoint": path, "seconds": round(time.time() - t, 1)}
    if not background:
        out["cleanup"] = promote(path, exclude=exclude)
    return out


def checkpoints():
    """The phase files the ledger names (after promotion only the current one exists)."""
    state = load()
    return [{"phase": p, "path": entry(p, state).get("checkpoint"),
             "exists": bool(entry(p, state).get("checkpoint")) and os.path.exists(entry(p, state)["checkpoint"])}
            for p in PHASES if entry(p, state).get("checkpoint")]


def restore(phase, confirmed=False):
    """Start again from the user's original file, to redo `phase` (needed for prepare/organize,
    which cannot run twice on one scene; superseded working files are deleted, so the original
    is the only earlier state on disk). Opening it replaces the open file, and the working file
    with every later phase is deleted when the new prepare finishes: needs the user's OK —
    confirmed=True."""
    _check(phase)
    f = _fs(load())
    path = f.get("original")
    if not path or not os.path.exists(path):
        return {"restored": False, "reason": "no original file recorded; re-import the source instead"}
    if not confirmed:
        return {"restored": False, "path": path, "current": f.get("current"),
                "reason": "this reopens the original: prepare runs again from there and the current working "
                          "file (with all later phases) is deleted when it finishes. Ask the user, then "
                          "call again with confirmed=True"}
    bpy.ops.wm.open_mainfile(filepath=path)
    return {"restored": True, "path": path, "next": "bpr_phases.run('prepare')",
            "note": f"redo from prepare; {phase!r} runs again in its turn"}


# ------------------------------------------------------------------ report

def _compact(d, limit=2500):
    """Keep ledger summaries small: long lists cut to 20 items, the whole thing to `limit`
    characters of JSON (larger values are dropped key by key, the largest first)."""
    def cut(v):
        if isinstance(v, dict):
            return {k: cut(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [cut(x) for x in list(v)[:20]] + (["…"] if len(v) > 20 else [])
        if isinstance(v, float):
            return round(v, 4)
        return v
    d = cut(U.report(**d) if isinstance(d, dict) else {"value": d})
    if isinstance(d, dict):
        while len(json.dumps(d, default=str)) > limit and d:
            big = max(d, key=lambda k: len(json.dumps(d[k], default=str)))
            d[big] = "(cut)"
            if all(v == "(cut)" for v in d.values()):
                break
    return d


def status():
    """One row per phase (status, when, how long, step progress, why stale), the next phase to
    run, the original and working files and a drift warning. Small enough to return from an MCP call."""
    state = load()
    rows = []
    for p in PHASES:
        e = entry(p, state)
        r = {"phase": p, "status": e["status"]}
        if e.get("finished"):
            r["finished"] = e["finished"]
        if e.get("active_s"):
            r["active_s"] = round(e["active_s"], 1)
        if e["status"] in ("running", "waiting"):
            r["step"] = e.get("step_name")
            if e.get("cursor"):
                r["progress"] = e["cursor"]
        if e.get("reason"):
            r["reason"] = e["reason"]
        rows.append(r)
    f = _fs(state)
    return {"file": bpy.data.filepath or "(unsaved)", "phases": rows, "next": next_phase(state),
            "files": {"original": f.get("original"), "current": f.get("current")},
            "drift": drift(state), "last_progress": dict(U._PROGRESS) or None}

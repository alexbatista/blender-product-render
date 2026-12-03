"""Pipeline ledger: which phases ran on this .blend, with what, how long, and what is stale.

    import bpr_state as ST
    ST.status()                      # table of phases, the next one to run, drift warnings
    ST.require("shading")            # raises RequirementError naming the missing phases
    ST.checkpoints()                 # .blend copies saved at the end of each phase

The ledger is a JSON text datablock (`BPR_STATE`) inside the .blend, so it travels with the
file: a checkpoint opened later carries the state it had when it was saved, and a new session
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
# is not supported. Redo them from the checkpoint saved before them (restore()).
NOT_RERUNNABLE = ("prepare", "organize")
SATISFIED = ("done", "skipped")

progress = U.progress          # re-exported: bpr_state.progress(msg, done, total)


class RequirementError(RuntimeError):
    pass


# ------------------------------------------------------------------ storage

def _blank():
    return {"version": VERSION, "source": None, "phases": {}, "history": []}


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
    base.update(d)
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
    e = {"status": "running", "started": _now(), "params": params or {}, "step": 0,
         "steps": {}, "answers": {}, "t0": time.time(), "active_s": 0.0}
    old = state["phases"].get(phase)
    if old and old.get("checkpoint_before"):
        e["checkpoint_before"] = old["checkpoint_before"]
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
    """Forget a phase's result (status pending). Use after reopening the checkpoint saved
    before it, or to redo a phase that is safe to re-run."""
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


# ------------------------------------------------------------------ checkpoints

_CKPT = re.compile(r"_bpr_\d\d_[a-z]+$")


def _source_stem(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    return _CKPT.sub("", stem)


def checkpoint_path(phase, directory=None):
    """<dir>/<source stem>_bpr_<NN>_<phase>.blend; None when the file was never saved."""
    if not bpy.data.filepath and not directory:
        return None
    state = load()
    stem = state.get("source") or (_source_stem(bpy.data.filepath) if bpy.data.filepath else "product")
    d = directory or os.path.dirname(bpy.data.filepath)
    return os.path.join(d, f"{stem}_bpr_{PHASES.index(phase) + 1:02d}_{phase}.blend")


def checkpoint(phase, directory=None):
    """Save a copy of the current file as the checkpoint of `phase` (the open file keeps its
    name). The ledger is updated first, so the copy knows it finished `phase`."""
    path = checkpoint_path(phase, directory)
    if path is None:
        return {"checkpoint": None, "note": "file never saved: no checkpoint (save it to enable them)"}
    state = load()
    e = state["phases"].setdefault(phase, {"status": "pending"})
    e["checkpoint"] = path
    for d in PHASES[PHASES.index(phase) + 1:]:
        state["phases"].setdefault(d, {"status": "pending"})["checkpoint_before"] = path
    save(state)
    t = time.time()
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, compress=False)
    return {"checkpoint": path, "seconds": round(time.time() - t, 1)}


def checkpoints():
    state = load()
    return [{"phase": p, "path": entry(p, state).get("checkpoint"),
             "exists": bool(entry(p, state).get("checkpoint")) and os.path.exists(entry(p, state)["checkpoint"])}
            for p in PHASES if entry(p, state).get("checkpoint")]


def restore(phase, confirmed=False):
    """Open the checkpoint saved just before `phase`, to run that phase again (needed for
    prepare/organize, which cannot run twice on one scene). Replaces the open file: needs the
    user's OK (unsaved changes in the session are lost) — confirmed=True."""
    e = entry(phase)
    path = e.get("checkpoint_before")
    if not path:
        i = PHASES.index(phase)
        prev = [p for p in PHASES[:i] if entry(p).get("checkpoint")]
        path = entry(prev[-1])["checkpoint"] if prev else None
    if not path or not os.path.exists(path):
        return {"restored": False, "reason": f"no checkpoint before {phase!r}; re-import the source instead"}
    if not confirmed:
        return {"restored": False, "path": path,
                "reason": "opening it replaces the open file: ask the user, then call again with confirmed=True"}
    bpy.ops.wm.open_mainfile(filepath=path)
    reset(phase)
    return {"restored": True, "path": path, "next": f"bpr_phases.run({phase!r})"}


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
    run, checkpoints and a drift warning. Small enough to return from an MCP call."""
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
        if e.get("checkpoint"):
            r["checkpoint"] = os.path.basename(e["checkpoint"])
        rows.append(r)
    return {"file": bpy.data.filepath or "(unsaved)", "phases": rows, "next": next_phase(state),
            "drift": drift(state), "last_progress": dict(U._PROGRESS) or None}

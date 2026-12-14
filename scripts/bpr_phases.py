"""Phase runner: the pipeline as resumable phases, with progress, questions and checkpoints.

    import bpr_phases as PH
    PH.status()                                   # ledger table + next phase + background jobs
    PH.plan("geometry")                           # steps, object count, interactive or background
    r = PH.run("geometry")                        # runs until done, a question, or ~30 s are used
    r = PH.run("geometry")                        # ...call again while r["status"] == "running"
    r = PH.run("organize", answers={"organize": "run", "product_name": "SensorHub"})
    job = PH.run_background("geometry")           # heavy phase in a separate Blender process
    PH.job_status(job)                            # step, done/total, ETA, errors
    PH.open_result(job, confirmed=True)           # open the working file it wrote
    PH.continue_()                                # run the next phase in the ledger

Phases (bpr_state.PHASES) and their steps (`STEPS` below):
    prepare   inspect, unsaved-work guard, clean slate, import, normalise
    organize  2a — name and structure a raw import (asks first); skipped on organised files
    geometry  classify, mesh analyse/repair, normals, chip passives, merged parts (asks), inlays, enclosure
              names + coplanar split, smoothing, layer stack, solder, z-fight, Shade Smooth pass
    shading   material library, PCB materials, enclosure materials (asks the process)
    stage     front (asks if unclear), camera, background theme (asks), studio, extra shots
    lookdev   calibrate_look, exposure/veil/form check per scene, compositor
    animate   by hand (bpr_anim), then finish("animate")
    render    asks, then the render queue, then waits for it

Why phases: a raw board import can take hours (organise, normals and z-fight on thousands of
objects), and one long MCP call gives no feedback, freezes the UI, and loses everything on a
crash. Here every call returns within the time budget with what was done and what is next; the
ledger (bpr_state, stored in the .blend) remembers the cursor, so the next call — or a new
session tomorrow — continues where the last one stopped.

How a call works: run(phase) checks the required phases (bpr_state.REQUIRES), then executes
steps in order. A step returns one of: done; more (batched step with objects left, or a loop
such as z-fight that has not converged); ask (needs the user's answer — the phase is
`waiting` until run() is called again with `answers`); skip_phase. Steps that loop over
objects (analyse, repair, normals, smoothing, Shade Smooth) run in batches sized from the
measured time per object, like a DMA transfer with a descriptor ring rather than one blocking
copy: each call moves as much as fits in the budget and leaves the cursor in the ledger.
Steps that cannot be split (organise, solder, inlays, merged-part search) are flagged `heavy`:
on more than HEAVY_OBJECTS objects run() refuses them in the interactive session (the call
would block Blender's UI and the MCP connection for minutes or hours) and points to
run_background(), which runs the phase on a saved copy in a separate Blender process, prints
BPR_PROGRESS lines that job_status() reads, and writes the phase's working file.

Working files: the user's original .blend is never written. When prepare, organize or geometry
finish, the session continues in <name>_bpr_<NN>_<phase>.blend (bpr_state.checkpoint) and the
file it supersedes is deleted (bpr_state.promote), so the folder holds the original and one
working file. Background jobs write their result as a copy and delete nothing; open_result()
promotes it once the user agreed to open it. prepare and organize cannot run twice on one
scene; bpr_state.restore(phase) starts again from the original.
"""
import bpy
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
import bpr_util as U
import bpr_state as ST

HEAVY_OBJECTS = 2000
DEFAULT_BUDGET_S = 30.0          # MCP calls are cut at ~45 s
MIN_LEFT_S = 2.0
CHECKPOINT_PHASES = ("prepare", "organize", "geometry")
MANUAL_PHASES = ("animate",)
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))


# ------------------------------------------------------------------ context

class Ctx:
    """What a step sees: phase params, the user's answers, its own persistent work dict
    (`work`), the deadline, and helpers for the product's objects."""

    def __init__(self, phase, e, state, deadline, background):
        self.phase, self.e, self.state = phase, e, state
        self.deadline, self.background = deadline, background
        self.params = e.get("params", {})
        self.answers = e.setdefault("answers", {})
        self.step = None

    @property
    def work(self):
        return self.e.setdefault("work", {}).setdefault(self.step, {})

    def left(self):
        return self.deadline - time.time()

    def opt(self, key, default=None):
        """Answer first, then param, then default."""
        if self.answers.get(key) is not None:
            return self.answers[key]
        if self.params.get(key) is not None:
            return self.params[key]
        return default

    @property
    def kind(self):
        """'pcb' or 'product': from the normalise step, else a param, else guessed once from the
        exporter (bpr_inspect) and stored in the ledger."""
        prod = self.state.setdefault("product", {})
        if not prod.get("kind"):
            k = self.params.get("kind")
            if k in (None, "auto"):
                import bpr_inspect as I
                k = "pcb" if I.run().get("source_guess") in ("altium_obj", "kicad_vrml_or_glb", "pcb2blender") \
                    else "product"
            prod["kind"] = k
        return prod["kind"]

    def product(self):
        return ST.product_meshes()

    def pcb(self):
        return split_kinds(self.product(), self.kind)[0]

    def enclosure(self):
        return split_kinds(self.product(), self.kind)[1]

    def preview_dir(self):
        d = self.params.get("preview_dir")
        if not d:
            d = os.path.join(os.path.dirname(bpy.data.filepath), "_bpr_preview") if bpy.data.filepath \
                else os.path.join(tempfile.gettempdir(), "bpr_preview")
        os.makedirs(d, exist_ok=True)
        return d


def split_kinds(objs, kind="auto"):
    """(board objects, enclosure objects). Tags from bpr_organize decide when present
    (bpr_board / bpr_part); otherwise a 'pcb' import is all board and anything else is all
    enclosure, except objects already classified by bpr_pcb (bpr_class)."""
    tagged = any(o.get("bpr_board") or o.get("bpr_part") for o in objs)
    if tagged:
        pcb = [o for o in objs if o.get("bpr_board") or (o.get("bpr_class") and not o.get("bpr_part"))]
    elif kind == "pcb":
        pcb = list(objs)
    else:
        pcb = [o for o in objs if o.get("bpr_class")]
    ids = {o.name for o in pcb}
    return pcb, [o for o in objs if o.name not in ids]


# results a step returns
def done(report=None, **kw):
    return {"done": True, "report": report or {}, **kw}


def more(report=None, done_n=None, total=None, yield_now=False):
    return {"more": True, "report": report or {}, "progress": [done_n, total], "yield": yield_now}


def ask(key, question, options=None, default=None, **info):
    return {"ask": {"key": key, "question": question, "options": options, "default": default, **info}}


def _merge(agg, rep):
    """Sum numbers, merge dicts, extend lists (capped at 30) — totals over batches."""
    if not isinstance(rep, dict):
        return agg
    for k, v in rep.items():
        if isinstance(v, bool) or v is None or isinstance(v, str):
            agg[k] = v
        elif isinstance(v, (int, float)):
            agg[k] = round(agg.get(k, 0) + v, 6)
        elif isinstance(v, dict):
            agg[k] = _merge(agg.get(k, {}) if isinstance(agg.get(k), dict) else {}, v)
        elif isinstance(v, (list, tuple)):
            agg[k] = (list(agg.get(k, [])) + list(v))[:30]
    return agg


def batched(ctx, objects, fn, keep=None, collect=None, start=20):
    """Run fn(list_of_objects) over `objects` in time-sized batches; resumable.

    keep: keys of each batch report to total (default: all). collect: {key: path} — lists to
    gather in full (e.g. the failing objects of an audit), stored apart from the capped totals.
    Object names are fixed at the first call, so objects created meanwhile are not visited."""
    w = ctx.work
    if "names" not in w:
        w.update(names=[o.name for o in objects], i=0, agg={}, rate=None, lists={})
    names, total = w["names"], len(w["names"])
    while w["i"] < total:
        left = ctx.left()
        if left < MIN_LEFT_S:
            return more(w["agg"], w["i"], total)
        if ctx.background:
            n = 200
        elif w["rate"]:
            n = int(max(1, min(400, left * 0.6 / max(w["rate"], 1e-4))))
        else:
            n = start
        chunk = [bpy.data.objects[x] for x in names[w["i"]:w["i"] + n] if x in bpy.data.objects]
        t = time.time()
        rep = fn(chunk) if chunk else {}
        dt = time.time() - t
        per = dt / max(len(chunk), 1)
        w["rate"] = per if w["rate"] is None else 0.5 * w["rate"] + 0.5 * per
        part = {k: rep[k] for k in keep if k in rep} if keep else rep
        w["agg"] = _merge(w["agg"], part)
        for k, path in (collect or {}).items():
            v = rep
            for p in path:
                v = v.get(p, {}) if isinstance(v, dict) else {}
            if isinstance(v, list):
                w["lists"].setdefault(k, []).extend(x for x in v if x not in w["lists"].get(k, []))
        w["i"] = min(total, w["i"] + n)
        U.progress(f"{ctx.phase}/{ctx.step}", w["i"], total)
    rep = dict(w["agg"])
    rep.update({k: v for k, v in w["lists"].items()})
    rep["objects_visited"] = total
    return done(rep)


def _center(ctx):
    w = ctx.work
    if "center" not in w:
        w["center"] = list(U.bbox_info(ctx.product())["center"])
    return w["center"]


# ------------------------------------------------------------------ prepare

def s_inspect(ctx):
    import bpr_inspect as I
    import bpr_library as L
    r = I.run()
    lib = L.ensure_installed()
    return done({"source_guess": r.get("source_guess"), "objects": r.get("objects"),
                 "units": {k: r.get(k) for k in ("pcb_unit_guess", "product_unit_guess")},
                 "library": lib})


def s_unsaved(ctx):
    if ctx.background or not ctx.params.get("_dirty_at_start") and bpy.data.filepath:
        return done({"unsaved": False})
    a = ctx.answers.get("unsaved")
    if a is None:
        return ask("unsaved", "The open file has unsaved changes (or was never saved). Save it, work on a "
                   "copy, or continue as it is? The next steps rename, rescale and delete objects.",
                   ["save", "copy", "continue"], "copy",
                   note="answer 'save' with save_as=<path> when the file was never saved; "
                        "'copy' accepts copy_path=<path> (default <name>_work.blend)")
    if a == "save":
        path = ctx.answers.get("save_as") or bpy.data.filepath
        if not path:
            return ask("save_as", "Where should the file be saved?", None, None)
        ST.set_original(path, ctx.state)                    # the user's work, saved by their choice
        bpy.ops.wm.save_as_mainfile(filepath=path)
        return done({"saved": path})
    if a == "copy":
        base = bpy.data.filepath or os.path.join(tempfile.gettempdir(), "product.blend")
        path = ctx.answers.get("copy_path") or os.path.splitext(base)[0] + "_work.blend"
        # The copy holds the user's unsaved edits: it is protected like the original, never
        # deleted as a superseded working file.
        ST.protect(path, ctx.state)
        ctx.state["source"] = ST._source_stem(path)
        bpy.ops.wm.save_as_mainfile(filepath=path)          # the session continues in the copy
        return done({"working_copy": path})
    return done({"unsaved": "continued"})


def s_clean_slate(ctx):
    import bpr_cleanup as CL
    r = CL.clean_slate(keep=tuple(ctx.params.get("keep", ())), keep_cameras=bool(ctx.params.get("keep_cameras")))
    return done(r)


def s_import(ctx):
    path = ctx.params.get("import_path")
    if not path:
        return done({"import": "nothing to import (scene already holds the model)"})
    import bpr_import as IM
    return done(IM.import_file(path, split=ctx.params.get("split", "loose")))


def s_normalize(ctx):
    import bpr_normalize as N
    r = N.run(kind=ctx.params.get("kind", "auto"), front=ctx.params.get("front", "-Y"))
    ctx.state["product"] = {"kind": r["kind"], "size_mm": r.get("size_mm")}
    return done(r)


# ------------------------------------------------------------------ organize

def s_org_detect(ctx):
    objs = ctx.product()
    if any(o.get("bpr_board") or o.get("bpr_part") for o in objs):
        return {"skip_phase": "already organised by an earlier run (bpr_board/bpr_part tags)"}
    if ctx.opt("own_tree") or ctx.answers.get("organize") == "skip":
        return {"skip_phase": "the user's own tree is kept (organize skipped)"}
    import bpr_organize as O
    w = ctx.work
    if "plan" not in w:
        w["plan"] = O.organize(dry_run=True)
    if ctx.answers.get("organize") != "run":
        plan = w["plan"]
        name = bpy.path.display_name_from_filepath(bpy.data.filepath) or "Product"
        return ask("organize", "Rename and structure the imported objects (boards, layers, components, "
                   "enclosure parts)? Answer 'skip' when the file is already organised the way the user wants.",
                   ["run", "skip"], "run", plan=plan, product_name_default=name,
                   join_layers=("heavy file: ask separate objects (default, best for editing/animation) or "
                                "join_layers=True (lighter scene); either way it takes a while"
                                if plan.get("heavy") else None))
    return done({"plan": w["plan"]})


def s_organize(ctx):
    import bpr_organize as O
    r = O.organize(product_name=ctx.opt("product_name"), join_layers=bool(ctx.opt("join_layers", False)))
    return done({k: r.get(k) for k in ("product", "objects", "boards", "review", "join_layers")} |
                {"enclosure_parts": len(r.get("enclosure") or {})})


# ------------------------------------------------------------------ geometry

def s_classify(ctx):
    import bpr_pcb as P
    pcb = ctx.pcb()
    return done(P.classify(pcb)) if pcb else done({"pcb": "none"})


def s_analyze(ctx):
    import bpr_mesh as M
    return batched(ctx, ctx.product(), lambda ch: M.analyze(ch), keep=("objects", "issue_counts", "plan_summary"))


def s_repair(ctx):
    import bpr_mesh as M
    return batched(ctx, ctx.product(), lambda ch: M.repair(ch))


def s_normals(ctx):
    import bpr_normals as NR
    c = _center(ctx)
    return batched(ctx, ctx.product(), lambda ch: NR.fix_normals(ch, verify=False, center=c)["totals"])


def s_normals_verify(ctx):
    import bpr_normals as NR
    a = NR.verify_normals(ctx.product(), center=_center(ctx))
    return done({"share": a["share"], "plates_back_share": a.get("plates_back_share"),
                 "re_run": a.get("re_run", []), "worst": a["worst"][:10],
                 "ok": a["share"] < 0.005})


def s_chips(ctx):
    import bpr_chips as CH
    pcb = ctx.pcb()
    if not pcb:
        return done({"chips": "no board"})
    r = CH.rebuild(ctx.product())
    return done({k: r[k] for k in ("rebuilt", "by_size", "fixed_problems", "replaced_siblings")})


def s_merged(ctx):
    import bpr_parts as PT
    pcb = ctx.pcb()
    if not pcb:
        return done({"merged": "no board"})
    w = ctx.work
    if "candidates" not in w:
        w["candidates"] = [{"object": c["object"], "metal_share": c.get("metal_share"), "parts": c.get("parts")}
                           for c in PT.find_merged(pcb)["candidates"]]
        w["todo"], w["done"] = None, []
    if not w["candidates"]:
        return done({"candidates": 0})
    a = ctx.answers.get("merged_parts")
    if a is None:
        return ask("merged_parts", "These components look like one-colour meshes with metal pins/feet/tabs "
                   "fused in. Split metal from plastic? Look at bpr_parts.preview(obj, path, view=...) for "
                   "each (both sides) before answering; ask the user when a part is ambiguous.",
                   ["all", "none", "{name: {hint, finish}}"], "all", candidates=w["candidates"],
                   note="answer 'all', 'none', a list of names, or {name: {'hint': 'pins'|..., "
                        "'finish': 'gold'|'tin'|'auto'}}; exclude=[names] works with 'all'")
    if w["todo"] is None:
        if a == "none":
            w["todo"] = {}
        elif a == "all":
            ex = set(ctx.answers.get("exclude") or [])
            w["todo"] = {c["object"]: {} for c in w["candidates"] if c["object"] not in ex}
        elif isinstance(a, list):
            w["todo"] = {n: {} for n in a}
        else:
            w["todo"] = dict(a)
    for name, kw in list(w["todo"].items()):
        if ctx.left() < MIN_LEFT_S * 3 and not ctx.background:
            return more({"split": w["done"]}, len(w["done"]), len(w["done"]) + len(w["todo"]), yield_now=True)
        if name in bpy.data.objects:
            r = PT.split_metal(name, hint=kw.get("hint", "auto"), finish=kw.get("finish", "auto"))
            w["done"].append({"object": name, "metal_object": r.get("metal_object"), "split": r.get("split")})
        del w["todo"][name]
    return done({"split": w["done"], "count": len(w["done"])})


def s_inlays(ctx):
    import bpr_inlay as IN
    f = IN.find_inlays(ctx.product())
    if not f.get("inlays"):
        return done({"inlays": 0})
    fx = IN.fix_inlays(inlays=f["inlays"])
    rep = IN.inlay_report()
    return done({"inlays": len(f["inlays"]), "fixed": len(fx.get("fixed") or []), "ok": rep.get("ok")})


def s_enc_names(ctx):
    enc = ctx.enclosure()
    if not enc:
        return done({"enclosure": "none"})
    import bpr_import as IM
    own = ST.entry("organize", ctx.state)["status"] == "skipped"
    return done(IM.name_parts(enc, keep_existing=own))


def s_enc_coplanar(ctx):
    enc = ctx.enclosure()
    if not enc:
        return done({"enclosure": "none"})
    import bpr_import as IM
    return done(IM.separate_coplanar(enc))


def s_smooth(ctx):
    import bpr_mesh as M
    return batched(ctx, ctx.product(), lambda ch: M.smooth(ch), keep=("applied",),
                   collect={"failing": ("audit", "failing")})


def s_fix_shading(ctx):
    import bpr_mesh as M
    failing = [n for n in (ctx.e.get("work", {}).get("smooth", {}).get("lists", {}).get("failing") or [])
               if n in bpy.data.objects]
    if not failing:
        return done({"failing": 0})
    r = M.fix_shading(failing)
    return done({k: r.get(k) for k in ("rounds", "failing_before", "failing_after")})


def s_layer_stack(ctx):
    import bpr_pcb as P
    pcb = ctx.pcb()
    return done(P.fix_layer_stack(pcb)) if pcb else done({"pcb": "none"})


def s_solder(ctx):
    import bpr_pcb as P
    pcb = ctx.pcb()
    return done(P.add_solder(pcb)) if pcb else done({"pcb": "none"})


def s_zfight(ctx):
    import bpr_zfight as Z
    w = ctx.work
    left = ctx.left()
    if left < 10 and not ctx.background:
        return more({"calls": w.get("calls", 0)}, None, None, yield_now=True)
    w["calls"] = w.get("calls", 0) + 1
    r = Z.resolve(time_budget_s=min(30.0, left - 3) if not ctx.background else 120.0)
    w["last"] = {k: r.get(k) for k in ("clean", "more", "verified", "remaining")}
    if r.get("clean") or not r.get("more") or w["calls"] >= 40:
        return done(w["last"] | {"calls": w["calls"]})
    return more(w["last"], None, None)


def s_zfight_scan(ctx):
    import bpr_zfight as Z
    r = Z.scan()
    return done({"clean": r.get("clean"), "conflicts": r.get("conflicts"),
                 "remaining": (r.get("remaining") or [])[:10]})


def s_ensure_smooth(ctx):
    import bpr_mesh as M
    return batched(ctx, ctx.product(), lambda ch: M.ensure_smooth(ch), keep=("objects", "smoothed", "subd_cages"),
                   collect={"failing_after": ("shading", "failing_after")})


# ------------------------------------------------------------------ shading

def s_shading_ask(ctx):
    """The two shading choices that change the look most and cannot be read from the file: how
    the enclosure is made (plastic texture) and the solder-mask finish. A glossy mask mirrors
    the key and the sweep (milky or grey-green at grazing angles), a matte one shows its
    colour from every side; users pick either, so it is asked rather than defaulted."""
    enc, pcb = ctx.enclosure(), ctx.pcb()
    need_proc = bool(enc) and ctx.opt("process") is None
    need_mask = bool(pcb) and ctx.opt("mask_finish") is None
    if need_proc:
        q = "How is the enclosure made? (decides the plastic texture)"
        if need_mask:
            q += " And the solder-mask finish of the boards: glossy, satin or matte?"
        return ask("process", q, ["injection", "fdm", "sla"], "injection",
                   note=("answer both at once: answers={'process': ..., 'mask_finish': 'glossy'|'satin'|'matte'} "
                         "(default glossy); " if need_mask else "")
                   + "also accepted: colours/finishes per part as overrides={source name: ...}; "
                     "PCB: mask, finish, silk (defaults green / ENIG / white)")
    if need_mask:
        return ask("mask_finish", "Solder-mask finish of the boards: glossy (mirrors the lights), satin, "
                   "or matte (colour reads from every angle)?", ["glossy", "satin", "matte"], "glossy",
                   note="also accepted: mask colour (mask=green|black|blue|red|white|...), finish (ENIG|HASL|...), silk")
    return done({"process": ctx.opt("process"), "mask_finish": ctx.opt("mask_finish") if pcb else None,
                 "enclosure_parts": len(enc), "board_parts": len(pcb)})


def s_library(ctx):
    import bpr_library as L
    return done(L.ensure_installed())


def s_pcb_materials(ctx):
    import bpr_pcb as P
    pcb = ctx.pcb()
    if not pcb:
        return done({"pcb": "none"})
    return done(P.assign_materials(pcb, finish=ctx.opt("finish", "ENIG"), mask=ctx.opt("mask", "green"),
                                   mask_finish=ctx.opt("mask_finish", "glossy"), silk=ctx.opt("silk", "white")))


def s_enc_materials(ctx):
    enc = ctx.enclosure()
    if not enc:
        return done({"enclosure": "none"})
    import bpr_materials as MT
    return done(MT.assign_from_source_names(enc, overrides=ctx.opt("overrides"),
                                            process=ctx.opt("process", "injection"), inlay=ctx.opt("inlay", "ink")))


# ------------------------------------------------------------------ stage

def _default_shot(ctx):
    return "high_34" if ctx.kind == "pcb" and not ctx.enclosure() else "hero_34"


def s_front(ctx):
    import bpr_camera as C
    front = ctx.opt("front")
    if front:
        return done(C.set_front(front))
    w = ctx.work
    if "sheet" not in w:
        w["sheet"] = C.orientation_sheet(os.path.join(ctx.preview_dir(), "orientation.png"))["sheet"]
    return ask("front", "Which side is the product's front? Look at the sheet (front/right/back/left); ask the "
               "user only if it is ambiguous (the front carries light pipes, displays, inlays, connectors "
               "meant to be seen).", ["-Y", "+Y", "-X", "+X"], "-Y", sheet=w["sheet"])


def s_camera(ctx):
    import bpr_camera as C
    kw = {k: ctx.params[k] for k in ("lens", "fstop", "az", "el", "dof", "projection") if k in ctx.params}
    return done(C.create(ctx.opt("shot", _default_shot(ctx)), aspect=ctx.opt("aspect", "4:5"), **kw))


def s_theme(ctx):
    th = ctx.opt("theme")
    if th not in ("light", "dark"):
        return ask("theme", "Light or dark background?", ["light", "dark"], "light")
    return done({"theme": th})


def s_studio(ctx):
    import bpr_studio as S
    preset = ctx.opt("preset") or ("pcb_hero" if ctx.kind == "pcb" and not ctx.enclosure() else "soft_highkey")
    return done(S.build(preset, theme=ctx.opt("theme")))


def s_shots(ctx):
    shots = ctx.params.get("shots") or []
    w = ctx.work
    w.setdefault("i", 0)
    w.setdefault("made", [])
    if w["i"] >= len(shots):
        return done({"shots": w["made"]})
    import bpr_scene as SC
    spec = dict(shots[w["i"]])
    name = spec.pop("name")
    r = SC.new_shot(name, **spec)
    w["made"].append(r.get("scene"))
    w["i"] += 1
    return more({"shots": w["made"]}, w["i"], len(shots)) if w["i"] < len(shots) else done({"shots": w["made"]})


# ------------------------------------------------------------------ look-dev

def shot_scenes():
    return [s for s in bpy.data.scenes if s.camera and (s.get("bpr_shot") or s.get("bpr_preset"))]


def s_calibrate(ctx):
    import bpr_render as R
    w = ctx.work
    w.setdefault("scenes", [s.name for s in shot_scenes()])
    w.setdefault("i", 0)
    w.setdefault("calls", 0)
    w.setdefault("results", {})
    while w["i"] < len(w["scenes"]):
        if ctx.left() < 12 and not ctx.background:
            return more({"calibrated": w["results"]}, w["i"], len(w["scenes"]), yield_now=True)
        name = w["scenes"][w["i"]]
        sc = bpy.data.scenes.get(name)
        if sc is None:
            w["i"] += 1
            continue
        r = R.calibrate_look(scene=sc)
        w["calls"] += 1
        w["results"][name] = {"converged": r.get("converged"), "hints": r.get("hints")}
        if r.get("converged") or w["calls"] >= 3:
            w["i"], w["calls"] = w["i"] + 1, 0
        U.progress("lookdev/calibrate", w["i"], len(w["scenes"]), scene=name)
    return done({"calibrated": w["results"]})


def s_exposure(ctx):
    import bpr_render as R
    import bpr_studio as S
    w = ctx.work
    w.setdefault("scenes", [s.name for s in shot_scenes()])
    w.setdefault("i", 0)
    w.setdefault("results", {})
    while w["i"] < len(w["scenes"]):
        if ctx.left() < 12 and not ctx.background:
            return more({"exposure": w["results"]}, w["i"], len(w["scenes"]), yield_now=True)
        name = w["scenes"][w["i"]]
        sc = bpy.data.scenes.get(name)
        if sc is not None:
            r = R.exposure_check(os.path.join(ctx.preview_dir(), f"fc_{name}.png"), scene=sc)
            v = S.veil_check(r["view"], scene=sc) if r.get("view") else {}
            # form: does the light describe the shape (terminator, plane steps, contact shadow)?
            # Reads the view PNG exposure_check just wrote, so it costs ray casts, not a render.
            try:
                f = R.form_check(r["view"], scene=sc, render=False) if r.get("view") else {}
            except Exception as e:  # noqa: BLE001 - a measurement must never fail the phase
                f = {"ok": None, "error": str(e)}
            w["results"][name] = {"false_color": r.get("false_color"), "view": r.get("view"),
                                  "hints": r.get("hints"), "veil": {k: v.get(k) for k in ("veiled", "ok") if k in v},
                                  "form": {"ok": f.get("ok"), "grey": f.get("grey"), "hints": f.get("hints"),
                                           "modelling": (f.get("checks") or {}).get("modelling", {}).get("value"),
                                           "contact": (f.get("checks") or {}).get("contact", {}).get("value"),
                                           **({"error": f["error"]} if f.get("error") else {})}}
        w["i"] += 1
    return done({"exposure": w["results"],
                 "look": "open every 'view', 'false_color' and form 'grey' image before calling the phase done; "
                         "follow the form hints (references/light-principles.md, Render critique)"})


def s_compositor(ctx):
    import bpr_compositor as CO
    r = CO.setup_all(look=ctx.opt("look", "auto"))
    return done({"scenes": [s.get("scene") for s in r.get("scenes", [])]})


# ------------------------------------------------------------------ render

def s_render(ctx):
    import bpr_render as R
    w = ctx.work
    if "job" in w:
        return done({"job": w["job"]})
    if ctx.answers.get("render") == "no":
        return {"stop": "user chose not to render now; the .blend is ready"}
    if not (ctx.params.get("confirmed") or ctx.answers.get("render") == "yes"):
        return ask("render", "Setup done. Render now — all shots, some, or not now?",
                   ["yes", "some", "no"], None, scenes=[s.name for s in shot_scenes()],
                   note="the final render never starts without the user's yes; for 'some' pass "
                        "shots=[scene names] with answers={'render': 'yes'}")
    out = ctx.opt("output_dir") or os.path.join(os.path.dirname(bpy.data.filepath) or tempfile.gettempdir(), "renders")
    r = R.render_shots(out, confirmed=True, shots=ctx.opt("shots"), parallel=bool(ctx.opt("parallel")))
    if r.get("blocked"):
        return {"stop": r["reason"]}
    w["job"] = r.get("job") or r.get("jobs")
    return done({"job": w["job"], "order": r.get("order")})


def s_render_wait(ctx):
    import bpr_render as R
    job = ctx.e.get("work", {}).get("render", {}).get("job")
    if not job:
        return done({})
    jobs = job if isinstance(job, list) else [job]
    st = [R.job_status(j) for j in jobs]
    if all(s["finished"] for s in st):
        return done({"saved": sum((s["saved"] for s in st), []), "errors": sum((s["errors"] for s in st), [])})
    return more({"rendering": [{k: s.get(k) for k in ("current", "remaining", "last")} for s in st]},
                None, None, yield_now=True)


# ------------------------------------------------------------------ step tables

STEPS = {
    "prepare": [("inspect", s_inspect, {}), ("unsaved", s_unsaved, {}), ("clean_slate", s_clean_slate, {}),
                ("import", s_import, {}), ("normalize", s_normalize, {"heavy": True})],
    "organize": [("detect", s_org_detect, {}), ("organize", s_organize, {"heavy": True})],
    "geometry": [("classify", s_classify, {}), ("analyze", s_analyze, {}), ("repair", s_repair, {}),
                 ("normals", s_normals, {}), ("normals_verify", s_normals_verify, {}),
                 ("chip_passives", s_chips, {}), ("merged_parts", s_merged, {"heavy": True}), ("inlays", s_inlays, {"heavy": True}),
                 ("enclosure_names", s_enc_names, {}), ("enclosure_coplanar", s_enc_coplanar, {}),
                 ("smooth", s_smooth, {}), ("fix_shading", s_fix_shading, {}),
                 ("layer_stack", s_layer_stack, {"heavy": True}), ("solder", s_solder, {"heavy": True}),
                 ("zfight", s_zfight, {}), ("zfight_scan", s_zfight_scan, {}),
                 ("ensure_smooth", s_ensure_smooth, {})],
    "shading": [("ask", s_shading_ask, {}), ("library", s_library, {}),
                ("pcb_materials", s_pcb_materials, {}), ("enclosure_materials", s_enc_materials, {})],
    "stage": [("front", s_front, {}), ("camera", s_camera, {}), ("theme", s_theme, {}),
              ("studio", s_studio, {}), ("shots", s_shots, {})],
    "lookdev": [("calibrate", s_calibrate, {}), ("exposure", s_exposure, {}), ("compositor", s_compositor, {})],
    "animate": [],
    "render": [("render", s_render, {}), ("wait", s_render_wait, {})],
}


# ------------------------------------------------------------------ runner

def _next_hint(phase, status, e):
    if status == "running":
        return f"call bpr_phases.run({phase!r}) again to continue"
    if status == "waiting":
        a = e.get("ask") or {}
        return (f"answer, then bpr_phases.run({phase!r}, answers={{{a.get('key')!r}: ...}}) "
                "(ask the user in their language unless the question says you may decide)")
    if status == "blocked":
        return f"heavy step: bpr_phases.run_background({phase!r}) (or run(..., allow_heavy=True) to block this session)"
    if status in ST.SATISFIED:
        nxt = ST.next_phase()
        return f"next phase: {nxt}" if nxt else "all phases done"
    return ""


def plan(phase):
    """Steps of `phase`, product object count, and whether to run it here or in the background."""
    ST._check(phase)
    n = len(ST.product_meshes())
    heavy = [s for s, _, o in STEPS[phase] if o.get("heavy")]
    return {"phase": phase, "steps": [s for s, _, _ in STEPS[phase]], "heavy_steps": heavy,
            "objects": n, "requires": ST.REQUIRES[phase], "missing": ST.missing(phase),
            "mode": "background" if heavy and n > HEAVY_OBJECTS else "interactive",
            "status": ST.entry(phase)["status"]}


def run(phase, budget_s=DEFAULT_BUDGET_S, answers=None, force=False, restart=False, checkpoint=None,
        allow_heavy=False, background=False, **params):
    """Run (or continue) `phase` for up to `budget_s` seconds. Returns a compact report:
    status (running | waiting | done | skipped | blocked | stopped | failed), the step, progress,
    the last step report, an `ask` payload when waiting, and `next` (what to call).

    answers: replies to a previous `ask` (merged into the ledger, kept for later calls).
    params: phase options on the first call (e.g. kind="pcb", import_path=..., theme="light",
    shots=[{"name": "iso", "shot": "iso", "projection": "orthographic"}], output_dir=...).
    restart: run a done/stale phase again from its first step (not prepare/organize: use
    bpr_state.restore). force: run although a required phase is missing.
    checkpoint: save <name>_bpr_NN_<phase>.blend at the end (default: prepare/organize/geometry)."""
    ST._check(phase)
    t_start = time.time()
    dirty = bpy.data.is_dirty
    state = ST.load()
    e = ST.entry(phase, state)
    if phase in MANUAL_PHASES:
        return {"phase": phase, "status": e["status"], "manual": True,
                "next": "do it by hand (bpr_anim, see stages/animate.md), then bpr_phases.finish('animate', summary)"}
    st0 = e["status"]
    if st0 in ST.SATISFIED and not restart:
        return {"phase": phase, "status": st0, "summary": e.get("summary"),
                "note": "already finished; restart=True runs it again"
                        + (" (not for prepare/organize: bpr_state.restore)" if phase in ST.NOT_RERUNNABLE else ""),
                "next": _next_hint(phase, st0, e)}
    if restart and phase in ST.NOT_RERUNNABLE and st0 not in ("pending", "failed"):
        return {"phase": phase, "status": st0, "refused": True,
                "reason": f"{phase} cannot run twice on one scene; bpr_state.restore({phase!r}) reopens the "
                          "checkpoint saved before it (ask the user first)"}
    if st0 in ("pending", "stale", "failed") or restart:
        miss = ST.require(phase, force=force)
        if phase == "prepare":
            params["_dirty_at_start"] = dirty
        state = ST.begin(phase, params, state)
        e = state["phases"][phase]
        if miss:
            e["forced_past"] = miss
    else:
        e.setdefault("params", {}).update(params)
    if answers:
        e.setdefault("answers", {}).update(answers)
        e.pop("ask", None)
    e["status"] = "running"
    ctx = Ctx(phase, e, state, t_start + budget_s, background)
    steps = STEPS[phase]
    last, done_names = {}, []
    while e["step"] < len(steps):
        name, fn, opt = steps[e["step"]]
        ctx.step = e["step_name"] = name
        if ctx.left() < MIN_LEFT_S and not background:
            break
        if opt.get("heavy") and not background and not allow_heavy and not e.get("allow_heavy") \
                and len(ST.product_meshes()) > HEAVY_OBJECTS:
            ST.save(state)
            return {"phase": phase, "status": "blocked", "step": name, "objects": len(ST.product_meshes()),
                    "reason": f"step {name!r} cannot be split and the product has more than {HEAVY_OBJECTS} objects: "
                              "it would freeze Blender and the MCP connection",
                    "next": _next_hint(phase, "blocked", e)}
        if allow_heavy:
            e["allow_heavy"] = True
        t = time.time()
        try:
            r = fn(ctx)
        except Exception as ex:
            e["status"] = "failed"
            e["error"] = f"{name}: {type(ex).__name__}: {ex}"
            e["traceback"] = traceback.format_exc()[-1500:]
            e["active_s"] = e.get("active_s", 0) + time.time() - t
            ST.save(state)
            return {"phase": phase, "status": "failed", "step": name, "error": e["error"],
                    "traceback": e["traceback"][-600:],
                    "next": f"fix the cause, then bpr_phases.run({phase!r}) retries this step"}
        dt = time.time() - t
        e["active_s"] = e.get("active_s", 0) + dt
        last = r.get("report") or {}
        if "ask" in r:
            e["status"], e["ask"] = "waiting", r["ask"]
            ST.save(state)
            return {"phase": phase, "status": "waiting", "step": name, "ask": r["ask"],
                    "next": _next_hint(phase, "waiting", e)}
        if "skip_phase" in r:
            ST.save(state)
            ST.mark(phase, "skipped", reason=r["skip_phase"])
            return {"phase": phase, "status": "skipped", "reason": r["skip_phase"],
                    "next": _next_hint(phase, "skipped", e)}
        if "stop" in r:
            ST.save(state)
            ST.mark(phase, "pending", reason=r["stop"])
            return {"phase": phase, "status": "stopped", "reason": r["stop"]}
        if r.get("more"):
            e["cursor"] = {"step": name, "done": r["progress"][0], "total": r["progress"][1]}
            ST.save(state)
            if r.get("yield") or ctx.left() < MIN_LEFT_S:
                break
            continue
        e.setdefault("steps", {})[name] = {"secs": round(dt, 1), "report": ST._compact(last, 1200)}
        e.pop("cursor", None)
        done_names.append(name)
        e["step"] += 1
        ST.save(state)
    if e["step"] < len(steps):
        e["status"] = "running"
        ST.save(state)
        return {"phase": phase, "status": "running", "step": e.get("step_name"), "steps_done": done_names,
                "progress": e.get("cursor"), "report": ST._compact(last, 1500),
                "seconds": round(time.time() - t_start, 1), "next": _next_hint(phase, "running", e)}
    summary = {n: v.get("report") for n, v in e.get("steps", {}).items()}
    e.pop("work", None)          # cursors and object-name lists are only needed while running
    ST.save(state)
    ST.mark(phase, "done", summary=summary)
    out = {"phase": phase, "status": "done", "steps_done": done_names, "report": ST._compact(last, 1500),
           "active_s": round(e.get("active_s", 0), 1), "seconds": round(time.time() - t_start, 1)}
    if (checkpoint if checkpoint is not None else phase in CHECKPOINT_PHASES) and not background:
        out["checkpoint"] = ST.checkpoint(phase, exclude=running_inputs())
    out["next"] = _next_hint(phase, "done", e)
    return out


def finish(phase, summary=None):
    """Close a phase done by hand (animate), or one finished outside the runner."""
    ST.require(phase)
    if ST.entry(phase)["status"] not in ("running", "waiting"):
        ST.begin(phase, {})
    ST.mark(phase, "done", summary=summary or {})
    return {"phase": phase, "status": "done", "next": _next_hint(phase, "done", {})}


def continue_(**kw):
    """Run the ledger's next phase (the one `status()` names)."""
    nxt = ST.next_phase()
    if nxt is None:
        return {"status": "all phases done"}
    return run(nxt, **kw)


def running_inputs():
    """Files in use by running background jobs (phase inputs, render copies): never deleted."""
    out = [j["job"].get("input") for j in _JOBS if j["proc"].poll() is None]
    try:
        import bpr_render as R
        out += [j.get("blend") for j in R.running_jobs()]
    except Exception:
        pass
    return [p for p in out if p]


def status():
    rep = ST.status()
    rep["background_jobs"] = [j["job"] for j in _JOBS if j["proc"].poll() is None]
    return rep


# ------------------------------------------------------------------ background phases

_JOBS = globals().get("_JOBS", [])

_RUNNER = r"""
import sys, json
cfg = json.load(open(sys.argv[sys.argv.index("--") + 1]))
sys.path.insert(0, cfg["scripts"])
import bpr_phases
bpr_phases._background_main(cfg)
"""


def run_background(phase, answers=None, **params):
    """Run `phase` in a separate Blender process on a saved copy of the file.

    The open session stays usable; do not edit the model meanwhile (the result is a new file,
    not merged back). The job writes <name>_bpr_NN_<phase>.blend (the checkpoint) when the
    phase finishes, or <name>_bpr_NN_<phase>_partial.blend when it stops at a question or an
    error — open it with open_result() to answer and continue. Answers known in advance can be
    passed now (answers={...}), since a background process cannot ask."""
    ST._check(phase)
    if not bpy.data.filepath:
        return {"started": False, "reason": "save the file first (background phases run on a saved copy)"}
    busy = [j["job"] for j in _JOBS if j["proc"].poll() is None]
    if busy:
        return {"started": False, "reason": "a background phase is still running", "running": busy}
    miss = ST.missing(phase)
    if miss and not params.get("force"):
        return {"started": False, "reason": f"missing phases: {miss}"}
    exe = bpy.app.binary_path
    if not exe or os.path.basename(exe).lower().startswith("python"):
        return {"started": False, "reason": "no Blender executable (bpy module): use run() instead"}
    state = ST.load()
    if not state.get("source"):
        state["source"] = ST._source_stem(bpy.data.filepath)
    if not state["files"].get("original"):
        ST.set_original(bpy.data.filepath, state)
    out = ST.checkpoint_path(phase)
    jobs_dir = os.path.join(ST.product_dir(state), "_bpr_jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    src = os.path.join(jobs_dir, f"{state['source']}_{phase}_in_{stamp}.blend")
    ST.register(src, state)          # the copy's own ledger lists it, so its result supersedes it
    ST.save(state)
    bpy.ops.wm.save_as_mainfile(filepath=src, copy=True, compress=False)
    cfg = {"scripts": SCRIPTS_DIR, "phase": phase, "params": params, "answers": answers or {}, "out": out}
    cfg_path = os.path.join(jobs_dir, f"{phase}_{stamp}.json")
    with open(cfg_path, "w") as f:
        json.dump(cfg, f, default=str)
    log = os.path.join(jobs_dir, f"{phase}_{stamp}.log")
    p = subprocess.Popen([exe, "--background", src, "--python-expr", _RUNNER, "--", cfg_path],
                         stdout=open(log, "w"), stderr=subprocess.STDOUT)
    job = {"pid": p.pid, "phase": phase, "log": log, "input": src, "output": out, "started": time.time()}
    with open(log + ".job.json", "w") as f:
        json.dump(job, f)
    _JOBS.append({"proc": p, "job": job})
    return {"started": True, "job": job,
            "next": "bpr_phases.job_status(job) every minute or so; tell the user the step and ETA"}


def _background_main(cfg):
    phase = cfg["phase"]
    U.progress(f"{phase}: start")
    params = dict(cfg.get("params") or {})
    params.pop("force", None)
    r = run(phase, budget_s=1e9, answers=cfg.get("answers"), background=True, checkpoint=False,
            allow_heavy=True, **params)
    while r.get("status") == "running":
        r = run(phase, budget_s=1e9, background=True, checkpoint=False)
    out = cfg["out"]
    # The result is saved as a copy and deletes nothing: the user's session is still on the
    # previous working file until open_result() opens this one and promotes it.
    if r.get("status") in ("done", "skipped"):
        out = ST.checkpoint(phase, directory=os.path.dirname(out), background=True)["checkpoint"]
    else:
        out = os.path.splitext(out)[0] + "_partial.blend"
        ST.stage_working(out)
        bpy.ops.wm.save_as_mainfile(filepath=out, copy=True, compress=False)
    print("BPR_PHASE_RESULT " + json.dumps({"status": r.get("status"), "file": out, "result": r},
                                           default=str), flush=True)


def job_status(job):
    """Progress of a background phase: current step, done/total, ETA of the current step,
    elapsed time, finished flag, the result file and errors."""
    j = job.get("job", job)
    txt = open(j["log"], errors="ignore").read() if os.path.exists(j["log"]) else ""
    prog, result = [], None
    for line in txt.splitlines():
        if line.startswith("BPR_PROGRESS "):
            try:
                prog.append(json.loads(line[13:]))
            except ValueError:
                pass
        elif line.startswith("BPR_PHASE_RESULT "):
            try:
                result = json.loads(line[17:])
            except ValueError:
                result = {"raw": line[17:300]}
    proc = next((x["proc"] for x in _JOBS if x["job"].get("pid") == j.get("pid")), None)
    alive = proc.poll() is None if proc else (result is None and "Blender quit" not in txt)
    rep = {"phase": j["phase"], "running": alive, "finished": result is not None or not alive,
           "elapsed_s": round(time.time() - j["started"]), "last": prog[-1] if prog else None,
           "errors": [l for l in txt.splitlines() if "Traceback" in l or "Error:" in l][-5:]}
    if prog and prog[-1].get("total"):
        same = [p for p in prog if p["msg"] == prog[-1]["msg"] and p.get("done") is not None]
        if len(same) >= 2 and same[-1]["done"] > same[0]["done"]:
            rate = (same[-1]["t"] - same[0]["t"]) / (same[-1]["done"] - same[0]["done"])
            rep["step_eta_s"] = round(rate * (same[-1]["total"] - same[-1]["done"]))
    if result:
        rep["status"] = result.get("status")
        rep["file"] = result.get("file")
        res = result.get("result") or {}
        if res.get("ask"):
            rep["ask"] = res["ask"]
        if res.get("error"):
            rep["error"] = res["error"]
    elif rep["finished"]:
        rep["status"] = "crashed"
    return rep


def open_result(job, confirmed=False):
    """Open the file a background phase wrote and make it the working file: the files it
    supersedes (the previous working file, the job's input copy) are deleted once it is open.
    Replaces the open file — ask the user first (their session's unsaved edits would be lost):
    confirmed=True."""
    s = job_status(job)
    if not s.get("file"):
        return {"opened": False, "reason": "no result file yet", "status": s}
    if not confirmed:
        return {"opened": False, "file": s["file"],
                "reason": "opening replaces the open file: ask the user, then call again with confirmed=True"}
    bpy.ops.wm.open_mainfile(filepath=s["file"])
    return {"opened": True, "file": s["file"], "cleanup": ST.promote(s["file"], exclude=running_inputs()),
            "status": ST.status()}

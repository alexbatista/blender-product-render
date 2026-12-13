"""bpr_state ledger and bpr_phases runner: graph, staleness, drift, batching across calls,
questions/answers, the heavy-step guard, and a real geometry phase on a small enclosure."""
import time
import bmesh
import bpy
import bpr_phases as PH
import bpr_state as ST


def _box(name, size=0.05, loc=(0, 0, 0)):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    o.location = loc
    bpy.context.scene.collection.objects.link(o)
    return o


def _done(*phases):
    for p in phases:
        ST.begin(p, {})
        ST.mark(p, "done")


class _Patch:
    """Temporarily replace a phase's step table (and HEAVY_OBJECTS)."""

    def __init__(self, phase, steps, heavy=None):
        self.phase, self.steps, self.heavy = phase, steps, heavy

    def __enter__(self):
        self.old, self.old_h = PH.STEPS[self.phase], PH.HEAVY_OBJECTS
        PH.STEPS[self.phase] = self.steps
        if self.heavy is not None:
            PH.HEAVY_OBJECTS = self.heavy

    def __exit__(self, *a):
        PH.STEPS[self.phase], PH.HEAVY_OBJECTS = self.old, self.old_h


def test_graph_and_stale():
    assert ST.dependents("geometry") == ["shading", "stage", "lookdev", "animate", "render"]
    assert ST.dependents("lookdev") == ["render"]
    _done("prepare")
    ST.skip("organize", "own tree")
    _done("geometry", "shading")
    assert ST.next_phase() == "stage"
    ST.begin("geometry", {})
    ST.mark("geometry", "done")
    assert ST.entry("shading")["status"] == "stale", ST.entry("shading")
    assert ST.next_phase() == "shading"
    try:
        ST.require("lookdev")
    except ST.RequirementError as ex:
        assert "shading (stale)" in str(ex) and "stage (pending)" in str(ex), ex
    else:
        raise AssertionError("lookdev must need shading and stage")
    assert ST.status()["phases"][1]["status"] == "skipped"


def test_drift_and_stem():
    _box("a")
    _done("prepare")
    assert ST.drift() is None
    _box("b", loc=(0.2, 0, 0))
    d = ST.drift()
    assert d and d["phase"] == "prepare" and d["ledger"] != d["scene"], d
    assert ST._source_stem(r"C:/x/board_bpr_03_geometry.blend") == "board"
    assert ST._source_stem("board_v2.blend") == "board_v2"


def test_batched_resumes_across_calls():
    for i in range(40):
        _box(f"p{i:02d}", 0.01, (i * 0.02, 0, 0))
    _done("prepare", "organize", "geometry")
    seen = []

    def step(ctx):
        def fn(chunk):
            time.sleep(0.1 * len(chunk))
            seen.extend(o.name for o in chunk)
            return {"n": len(chunk)}
        return PH.batched(ctx, ctx.product(), fn, start=5)

    with _Patch("shading", [("count", step, {})]):
        calls, r = 0, PH.run("shading", budget_s=2.5, checkpoint=False)
        while r["status"] == "running":
            assert r["progress"]["step"] == "count" and r["progress"]["done"] < 40, r
            calls += 1
            r = PH.run("shading", budget_s=2.5, checkpoint=False)
        assert r["status"] == "done", r
    assert calls >= 1, "budget 2.5 s with 4 s of work in total must need more than one call"
    assert sorted(seen) == sorted(f"p{i:02d}" for i in range(40)), len(seen)
    e = ST.entry("shading")
    assert e["summary"]["count"]["n"] == 40 and "work" not in e, e


def test_ask_answer_and_heavy_guard():
    for i in range(6):
        _box(f"q{i}", 0.01, (i * 0.02, 0, 0))
    _done("prepare", "organize", "geometry")
    ran = []

    def q(ctx):
        if ctx.answers.get("colour") is None:
            return PH.ask("colour", "Which colour?", ["red", "blue"], "red")
        return PH.done({"colour": ctx.answers["colour"]})

    def heavy(ctx):
        ran.append(1)
        return PH.done({"heavy": True})

    with _Patch("shading", [("q", q, {}), ("h", heavy, {"heavy": True})], heavy=3):
        r = PH.run("shading", checkpoint=False)
        assert r["status"] == "waiting" and r["ask"]["key"] == "colour", r
        assert ST.entry("shading")["status"] == "waiting"
        r = PH.run("shading", answers={"colour": "blue"}, checkpoint=False)
        assert r["status"] == "blocked" and r["step"] == "h" and not ran, r
        r = PH.run("shading", allow_heavy=True, checkpoint=False)
        assert r["status"] == "done" and ran, r
    assert ST.entry("shading")["summary"]["q"]["colour"] == "blue"


def test_requirements_and_not_rerunnable():
    _box("r")
    r = None
    try:
        PH.run("geometry")
    except ST.RequirementError:
        r = "raised"
    assert r == "raised"
    _done("prepare")
    r = PH.run("prepare", restart=True)
    assert r.get("refused"), r
    assert PH.plan("geometry")["missing"] == {"organize": "pending"}


def test_geometry_phase_on_small_enclosure():
    """The real geometry steps, end to end, on a box with a lid and a coplanar label."""
    _box("Case_body", 0.08)
    _box("Case_lid", 0.08, (0, 0, 0.081))
    lab = _box("Label", 0.02, (0, -0.045, 0))
    lab.scale = (1, 0.05, 1)
    _done("prepare")
    ST.skip("organize", "test")
    st = ST.load()
    st["product"] = {"kind": "product"}
    ST.save(st)
    r, n = PH.run("geometry", budget_s=40, checkpoint=False), 0
    while r["status"] == "running" and n < 30:
        r, n = PH.run("geometry", budget_s=40, checkpoint=False), n + 1
    assert r["status"] == "done", r
    s = ST.entry("geometry")["summary"]
    for k in ("classify", "repair", "normals", "normals_verify", "smooth", "zfight_scan", "ensure_smooth"):
        assert k in s, (k, list(s))
    assert s["classify"]["pcb"] == "none"
    assert ST.entry("geometry").get("fingerprint") == ST.fingerprint()
    assert ST.next_phase() == "shading"


def test_background_phase_writes_checkpoint_and_progress():
    """run_background: a separate Blender runs the phase on a saved copy, the log carries
    BPR_PROGRESS lines, and the checkpoint it writes holds the finished ledger."""
    import os
    import tempfile
    d = tempfile.mkdtemp(prefix="bpr_bg_")
    _box("Case_body", 0.08)
    _box("Case_lid", 0.08, (0, 0, 0.081))
    _done("prepare")
    ST.skip("organize", "test")
    st = ST.load()
    st["product"] = {"kind": "product"}
    ST.save(st)
    src = os.path.join(d, "box.blend")
    bpy.ops.wm.save_as_mainfile(filepath=src)
    r = PH.run_background("geometry")
    assert r["started"], r
    t0 = time.time()
    s = PH.job_status(r["job"])
    while not s["finished"] and time.time() - t0 < 240:
        time.sleep(1.0)
        s = PH.job_status(r["job"])
    assert s.get("status") == "done", s
    assert s["file"] == os.path.join(d, "box_bpr_03_geometry.blend") and os.path.exists(s["file"]), s
    assert "BPR_PROGRESS" in open(r["job"]["log"]).read()
    assert ST.entry("geometry")["status"] == "pending"           # the open file is untouched
    assert os.path.exists(r["job"]["input"])                      # nothing deleted before opening
    o = PH.open_result(r["job"])
    assert not o["opened"], o                                      # needs the user's OK
    o = PH.open_result(r["job"], confirmed=True)
    e = ST.entry("geometry")
    assert e["status"] == "done" and e["checkpoint"] == s["file"], e
    assert ST.next_phase() == "shading"
    # Promoted: the job input copy is gone, the original stays.
    assert o["cleanup"]["promoted"], o["cleanup"]
    assert not os.path.exists(r["job"]["input"]), o["cleanup"]
    assert os.path.exists(src) and ST.files()["original"] == src


def _save_copy(path):
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, compress=False)


def test_incremental_working_file():
    """The original is never written or deleted; each new working file deletes the one it
    supersedes, registered intermediates, .blend1 backups and unrecorded leftovers of this
    product, but nothing of another product and nothing outside the product folder."""
    import os
    import tempfile
    d = tempfile.mkdtemp(prefix="bpr_files_")
    out_dir = tempfile.mkdtemp(prefix="bpr_out_")
    _box("Case_body", 0.08)
    orig = os.path.join(d, "prod.blend")
    bpy.ops.wm.save_as_mainfile(filepath=orig)
    t_orig = os.path.getmtime(orig)
    _done("prepare")
    assert ST.files()["original"] == orig
    c = ST.checkpoint("prepare")
    p1 = os.path.join(d, "prod_bpr_01_prepare.blend")
    assert c["checkpoint"] == p1 and bpy.data.filepath == p1, c   # the session left the original
    assert c["cleanup"]["promoted"] and not c["cleanup"]["deleted"], c

    # intermediates: a registered job input, an unrecorded partial (crash leftover), another
    # product's working file, and a registered file outside the product folder
    jobs = os.path.join(d, "_bpr_jobs")
    os.makedirs(jobs)
    job_in = os.path.join(jobs, "prod_geometry_in_20260101_000000.blend")
    partial = os.path.join(d, "prod_bpr_02_organize_partial.blend")
    other = os.path.join(d, "other_bpr_01_prepare.blend")
    outside = os.path.join(out_dir, "_bpr_queue_20260101_000000.blend")
    for p in (job_in, partial, other, outside):
        _save_copy(p)
    ST.register(job_in)
    ST.register(outside)
    _box("Case_lid", 0.08, (0, 0, 0.081))
    ST.skip("organize", "test")
    _done("geometry")
    c = ST.checkpoint("geometry")
    p3 = os.path.join(d, "prod_bpr_03_geometry.blend")
    cl = c["cleanup"]
    assert bpy.data.filepath == p3 and cl["promoted"], c
    for gone in (p1, job_in, partial):
        assert not os.path.exists(gone), (gone, cl)
    for kept in (orig, other, outside, p3):
        assert os.path.exists(kept), (kept, cl)
    assert any(k["path"] == outside and "outside" in k["reason"] for k in cl["kept"]), cl
    assert os.path.getmtime(orig) == t_orig                         # never written
    assert sorted(f for f in os.listdir(d) if f.endswith((".blend", ".blend1"))) == \
        ["other_bpr_01_prepare.blend", "prod.blend", "prod_bpr_03_geometry.blend"]

    # a plain save over the working file leaves a .blend1; the next promotion removes it
    bpy.ops.wm.save_mainfile()
    assert os.path.exists(p3 + "1")
    c = ST.checkpoint("geometry")
    assert not os.path.exists(p3 + "1") and os.path.exists(p3), c

    # promote refuses a file that is not the open one, and deletes nothing
    r = ST.promote(orig)
    assert not r["promoted"] and os.path.exists(orig), r
    # discard never removes the original
    r = ST.discard([orig])
    assert os.path.exists(orig) and r["kept"][0]["reason"].startswith("protected"), r

    # redo prepare/organize = start again from the original
    r = ST.restore("organize")
    assert not r["restored"] and r["path"] == orig, r
    r = ST.restore("organize", confirmed=True)
    assert r["restored"] and bpy.data.filepath == orig, r

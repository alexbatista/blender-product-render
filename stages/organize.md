# Phase `organize` — name and structure a raw import

`bpr_phases.run("organize", **options)` — old stage 2a. Requires `prepare`. Not re-runnable
on one scene: redo it with `bpr_state.restore("organize")`, which reopens the user's original
file and restarts at `prepare` (superseded working files are not kept).

Raw OBJ/STEP imports arrive with random or no names and no structure. This phase finds each
board (core/mask stack, own normal, top side) and names layers, copper per layer, vias, THT
pads, silk, fiducials/test points and components (bodies of one part joined with their material
slots, `<P>_C_0402_01`, `<P>_Connector_1.27mm_2x5_01`, `<P>_SOT23_01`… in category
collections); splits and names enclosure parts (Housing, Cover_Front/Rear, LightPipe, Inlay,
Spacer, Faceplate, Button, Cable_Gland, Mount_Plate, Screw_<where>_M3x8, Bracket…) into
Housing / Front Panel / Rear Closure / Internal / External / Fasteners. Names are English; the
front is the side carrying light pipes, inlays and face plates. Layout and limits:
`references/organize.md`.

| Step | Call | Notes |
|---|---|---|
| `detect` | `bpr_organize.organize(dry_run=True)` | the phase is **skipped** when the scene is already organised (`bpr_board`/`bpr_part` tags from an earlier run) or with `own_tree=True`. Otherwise **ASK** (`key: organize`): show the plan (boards, object counts) and ask `run` or `skip` (skip = the user's own tree is kept), the product name (default: the .blend name) and — when the plan says `heavy` (> 2000 objects) — separate named objects (default: best for editing, animating, exploding) or `join_layers=True` (copper/vias/silk merged per layer, for slower machines); say it can take a while either way |
| `organize` | `bpr_organize.organize(product_name=…, join_layers=…)` | heavy: on > 2000 objects `run()` returns `blocked` — use `run_background("organize", answers={...})`. Progress lines per board and per 50 components |

Answers: `organize` (`run` | `skip`), `product_name`, `join_layers`.

After it: show the report (`boards[].components`, `enclosure_parts`, `review`). It is a first
pass — the user refines names (rename objects directly; the ledger does not track names).

Working file: `<name>_bpr_02_organize.blend` (replaces and deletes the prepare one).

A file the user organised by hand: answer `skip` (or `bpr_state.skip("organize", "own tree")`);
the geometry phase then keeps their part names (`name_parts(keep_existing=True)`).

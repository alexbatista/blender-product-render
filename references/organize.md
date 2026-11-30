# Organising a raw import (stage 2a)

An OBJ/STEP export arrives as thousands of objects named `Via.1234`, `Track.0042`,
`ComponentBody.117`, `Case Final Sensorhub.003`, with no hierarchy. `bpr_organize` turns that
into a named tree so parts can be hidden, isolated, shaded and exploded by name. It runs after
`bpr_normalize` (it measures in metres) and before the mesh and shading stages.

## Flow

1. `plan = bpr_organize.organize(dry_run=True)` — read-only: boards found (name, prefix,
   normal), object counts, `heavy` (> 2000 objects).
2. **ASK** (always when `heavy`): "Organise as separate named objects (default — best for
   editing, animating and exploding; heavier on slower machines) or join copper, vias, silk and
   pads into one object per layer?" Say it takes a while either way (a 6 000-object product
   takes ~20 s; bigger boards longer — use the background pattern if a call would pass the
   MCP limit). Also confirm board names/prefixes if the source collections are generic.
3. `rep = organize(product_name="SensorHub", join_layers=False,
   boards={"BaseBoard": "BB", "SensorBoard": "SB"})`.
4. Show the user a short summary: per board the layer and component collection counts, the
   enclosure table (`source -> new name, zone`) and `review` (Part_*, Outlier_*). It is a first
   pass — invite corrections and rename/move what they point out.

## What it builds

```
<Product>
  Housing         Housing, Cover_Front_NN
  Front Panel     LightPipe_*, Window_*, Inlay_*, Spacer_*, Faceplate_*, Button_*
  Rear Closure    Cover_Rear, Mount_Plate_*
  Internal        Bracket_*, Plate_*, Gasket_*
  External        Cable_Gland_*, Cap_<side>_*, Mount_*, Part_*
  Fasteners       Screw_Front_M3x8_01, Screw_PCB_M2x3_01, Nut_M3_01, Insert_M3_01
  Review          Outlier_*  (stray planes, leftovers at a wrong scale)
  Boards
    BaseBoard     BB · Core / Solder Mask / Copper (L1 · Top, L2 · Inner, …, Ln · Bottom) /
                  Vias / THT Pads / Silkscreen Top|Bottom / Fiducials & Test Points /
                  Components (Capacitors, Resistors, Inductors, Crystals, Passives, ICs,
                  Semiconductors, Connectors, Modules, Other)
```

Every organised object carries tags the later stages use: `bpr_board` (prefix), `bpr_class`,
`bpr_side` (T/B/THRU/IN, measured along the board's own normal — boards standing vertically
in a case are handled), `bpr_layer`, `bpr_component`/`bpr_family` for parts, `bpr_part` for
enclosure parts, `src_name` (the exporter's name).

- `bpr_pcb.classify()` keeps those tags (re-measuring side along world Z would split a
  vertical board wrongly); `bpr_pcb.organize()` skips organised objects; `assign_materials()`
  shades each material slot of a joined part by its own family (body, terminations, pins).
- `bpr_import.name_parts()` skips parts that already have `bpr_part`.
- Inlays named `Inlay_NN` get the inlay ink like `INLAY_*` parts.

## Accuracy and known limits

Measured on the SensorHub base board against the hand-made tree: ~82 % of matched parts in
the right category, 100 % of chips once the height rule is applied; enclosure of the SensorHub
case (simulated raw: names stripped) matches the hand-made zones for all housing, cover,
light pipe, inlay, spacer, gland and screw parts. Expect to correct:

- sensors and odd packages (MEMS microphones, humidity/pressure sensors with metal lids,
  SOD-123F, tantalum caps) — they come out as IC, Connector or Part;
- inductors vs MLCCs when both are painted metal (named `L_`);
- covers of products whose front has no light pipes/inlays/windows: the front falls back to
  −Y; pass the right one by renaming, or set it before organising if you know it;
- a board whose source collection is generic gets the .blend file name (single board) or
  `Board_<i>` / `P<i>`: pass `boards=`.

Re-running on an organised scene is not supported: re-import (or reopen the raw file) instead.

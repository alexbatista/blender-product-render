"""Compositor finishing per shot scene: glow on emissive parts (LEDs, displays), lens finish
(vignette, chromatic aberration, sharpening) — the last stage before the final render.

    import bpr_compositor as CP
    CP.setup()                       # current scene, look chosen from the camera ("auto")
    CP.setup(look="vivid", led_glare="star")
    CP.setup_all()                   # every shot scene
    CP.compare(path)                 # side-by-side preview: raw render | composited
    CP.remove()                      # back to the plain render

Why the compositor (and not more light or more emission): a lit LED in a photograph blooms —
the lens and sensor scatter its light into a soft halo and, with an aperture, a few streaks.
Cycles renders the emitter physically, a small saturated dot that clips to flat white; making
it brighter only makes the dot bigger. The halo is an image-space effect, so it is done here.

Pipeline built per scene in its own node group BPR_COMP_<shot> (Blender 5.x: the compositor is
a node group assigned to scene.compositing_node_group; it works on scene-linear pixels before
the AgX view transform, so thresholds are in linear radiance):

    Render Layers ─ Image ─────────────┬──────────────────────────────── + ─ vignette ─ CA ─ sharpen ─ Group Output
                  └ Emission pass ─ Glare (Bloom [+ Star/Streaks]) ─ Glare output ┘        (and Viewer)
                  [vivid] Image ─ Glare (Fog Glow, threshold above white) ── + ┘

- LED glare uses the Emission pass, not a brightness threshold on the image: only surfaces that
  emit light glow. A threshold on the beauty pass also blooms white plastic, glossy reflections
  of the softbox and the high-key backdrop — the "everything glows" look of a cheap render.
- Highlight sparkle (look "vivid" only) blooms what goes above display white after the scene
  exposure (threshold = 2^-exposure x 1.6), small and faint: metal glints, polished edges.
- Vignette: an ellipse mask blurred over ~15 % of the width, multiplied in at a few percent —
  a lens falloff that pulls the eye to the product, never a visible dark ring.
- Chromatic aberration (Lens Distortion dispersion) and Box Sharpen are kept tiny: they read
  as "lens" at full size and as artefacts when overdone.

Looks (LOOKS): "doc" for documentation views (top/bottom/front/back/side, orthographic): no
vignette, no aberration, no sharpening halo, LED glow kept small so lit indicators still read;
"clean" the default for hero shots; "vivid" stronger glow, LED star streaks, highlight
sparkle; "off" removes the compositor. look="auto" takes "doc" for documentation cameras
(bpr_camera tags them) and "clean" otherwise.

exposure_check() renders with compositing off: it measures the light, not the finish.
"""
import bpy

import bpr_util as U

LOOKS = {
    #          led glow (strength, size)  led_star  sparkle  vignette  dispersion  sharpen
    "doc":   dict(led=(0.6, 0.35), star=0.0, sparkle=0.0, vignette=0.0, dispersion=0.0, sharpen=0.0),
    "clean": dict(led=(1.0, 0.5), star=0.0, sparkle=0.0, vignette=0.10, dispersion=0.0, sharpen=0.04),
    "vivid": dict(led=(1.4, 0.6), star=0.2, sparkle=0.25, vignette=0.18, dispersion=0.004, sharpen=0.06),
}


def group_name(scene=None):
    return "BPR_COMP" + U.shot_tag(scene)


def has_emissive(scene=None):
    """Product materials that emit light (lit LEDs, backlit displays, light pipes with
    led_strength): any Principled with Emission Strength > 0 and a non-black emission colour,
    or an Emission shader node."""
    sc = scene or bpy.context.scene
    found = []
    seen = set()
    for o in U.product_objects(sc):
        for slot in getattr(o, "material_slots", []):
            m = slot.material
            if m is None or m.name in seen or m.node_tree is None:
                continue
            seen.add(m.name)
            for n in m.node_tree.nodes:
                if n.type == "BSDF_PRINCIPLED":
                    s = n.inputs["Emission Strength"]
                    c = n.inputs["Emission Color"].default_value
                    if (s.default_value > 0 or s.is_linked) and (max(c[:3]) > 0 or n.inputs["Emission Color"].is_linked):
                        found.append(m.name)
                        break
                elif n.type == "EMISSION":
                    found.append(m.name)
                    break
    return found


def _doc_camera(sc):
    cam = sc.camera
    if cam is None or cam.type != "CAMERA":
        return False
    if cam.data.type == "ORTHO":
        return True
    return bool(cam.data.get("bpr_doc_view", False))


def _set(node, name, value):
    node.inputs[name].default_value = value


def _mix(nt, blend, loc):
    m = nt.nodes.new("ShaderNodeMix")
    m.data_type = "RGBA"
    m.blend_type = blend
    m.clamp_result = False
    m.location = loc
    return m


def _mix_io(m):
    """(factor, A, B, result) sockets of an RGBA Mix node (the node keeps hidden float/vector twins)."""
    fac = next(s for s in m.inputs if s.name == "Factor" and s.enabled)
    a = next(s for s in m.inputs if s.name == "A" and s.enabled)
    b = next(s for s in m.inputs if s.name == "B" and s.enabled)
    res = next(s for s in m.outputs if s.name == "Result" and s.enabled)
    return fac, a, b, res


def setup(scene=None, look="auto", led_glare=None, vignette=None, dispersion=None, sharpen=None,
          sparkle=None, led_strength=None):
    """Build (or rebuild) the scene's compositor. Overrides replace the look's values:
    led_glare: None (look default) | "bloom" | "star" | "off"; vignette 0..0.3; dispersion
    0..0.01; sharpen 0..0.15; sparkle 0..0.5; led_strength multiplies the LED glow."""
    sc = scene or bpy.context.scene
    doc = _doc_camera(sc)
    if look == "auto":
        look = "doc" if doc else "clean"
    if look == "off":
        return remove(sc)
    if look not in LOOKS:
        raise ValueError(f"look must be auto/off or one of {list(LOOKS)}")
    P = dict(LOOKS[look])
    for k, v in (("vignette", vignette), ("dispersion", dispersion), ("sharpen", sharpen), ("sparkle", sparkle)):
        if v is not None:
            P[k] = v
    if led_glare == "star":
        P["star"] = max(P["star"], 0.2)
    elif led_glare == "bloom":
        P["star"] = 0.0
    emissive = has_emissive(sc)
    use_led = bool(emissive) and led_glare != "off"
    led_s, led_size = P["led"]
    if led_strength is not None:
        led_s *= led_strength

    vl = sc.view_layers[0]
    if use_led:
        vl.use_pass_emit = True
    name = group_name(sc)
    nt = bpy.data.node_groups.get(name)
    if nt is None:
        nt = bpy.data.node_groups.new(name, "CompositorNodeTree")
    nt.nodes.clear()
    if not any(s.in_out == "OUTPUT" for s in nt.interface.items_tree if hasattr(s, "in_out")):
        nt.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    sc.compositing_node_group = nt
    sc.render.use_compositing = True
    nt["bpr_look"] = look

    rl = nt.nodes.new("CompositorNodeRLayers")
    rl.scene, rl.layer, rl.location = sc, vl.name, (-900, 0)
    cur = rl.outputs["Image"]
    x = -500
    built = []
    if use_led:
        g = nt.nodes.new("CompositorNodeGlare")
        g.location = (x, -300)
        _set(g, "Type", "Bloom")
        _set(g, "Quality", "High")
        _set(g, "Threshold", 0.0)          # the Emission pass holds only emitters
        _set(g, "Strength", 1.0)
        _set(g, "Size", led_size)
        nt.links.new(rl.outputs["Emission"], g.inputs["Image"])
        add = _mix(nt, "ADD", (x + 250, 0))
        fac, a, b, res = _mix_io(add)
        fac.default_value = led_s          # Mix ADD: A + factor * glare
        nt.links.new(cur, a)
        nt.links.new(g.outputs["Glare"], b)
        cur = res
        built.append(f"LED bloom (strength {led_s:g}, size {led_size:g})")
        if P["star"] > 0:
            st = nt.nodes.new("CompositorNodeGlare")
            st.location = (x, -650)
            _set(st, "Type", "Streaks")
            _set(st, "Threshold", 0.0)
            _set(st, "Streaks", 4)
            _set(st, "Streaks Angle", 0.785398)
            _set(st, "Fade", 0.85)
            _set(st, "Strength", P["star"])
            nt.links.new(rl.outputs["Emission"], st.inputs["Image"])
            add2 = _mix(nt, "ADD", (x + 450, 0))
            fac2, a2, b2, res2 = _mix_io(add2)
            fac2.default_value = 1.0
            nt.links.new(cur, a2)
            nt.links.new(st.outputs["Glare"], b2)
            cur = res2
            built.append(f"LED star streaks ({P['star']:g})")
        x += 700
    if P["sparkle"] > 0:
        sp = nt.nodes.new("CompositorNodeGlare")
        sp.location = (x, -300)
        _set(sp, "Type", "Fog Glow")
        _set(sp, "Threshold", 1.6 * 2 ** (-sc.view_settings.exposure))
        _set(sp, "Strength", P["sparkle"])
        _set(sp, "Size", 0.25)
        nt.links.new(cur, sp.inputs["Image"])
        cur = sp.outputs["Image"]
        built.append(f"highlight sparkle ({P['sparkle']:g})")
        x += 300
    if P["vignette"] > 0:
        rx, ry = sc.render.resolution_x, sc.render.resolution_y
        em = nt.nodes.new("CompositorNodeEllipseMask")
        em.location = (x, -300)
        em.inputs["Size"].default_value = (0.95, 0.95)
        bl = nt.nodes.new("CompositorNodeBlur")
        bl.location = (x + 200, -300)
        px = int(0.15 * max(rx, ry) * sc.render.resolution_percentage / 100)
        try:
            bl.inputs["Size"].default_value = (px, px)
        except TypeError:
            bl.inputs["Size"].default_value = px
        nt.links.new(em.outputs["Mask"], bl.inputs["Image"])
        mul = _mix(nt, "MULTIPLY", (x + 400, 0))
        fac, a, b, res = _mix_io(mul)
        fac.default_value = P["vignette"]
        nt.links.new(cur, a)
        nt.links.new(bl.outputs["Image"], b)
        cur = res
        built.append(f"vignette ({P['vignette']:g})")
        x += 600
    if P["dispersion"] > 0:
        ld = nt.nodes.new("CompositorNodeLensdist")
        ld.location = (x, 0)
        _set(ld, "Dispersion", P["dispersion"])
        nt.links.new(cur, ld.inputs["Image"])
        cur = ld.outputs["Image"]
        built.append(f"chromatic aberration ({P['dispersion']:g})")
        x += 250
    if P["sharpen"] > 0:
        f = nt.nodes.new("CompositorNodeFilter")
        f.location = (x, 0)
        _set(f, "Type", "Box Sharpen")
        _set(f, "Factor", P["sharpen"])
        nt.links.new(cur, f.inputs["Image"])
        cur = f.outputs["Image"]
        built.append(f"sharpen ({P['sharpen']:g})")
        x += 250
    out = nt.nodes.new("NodeGroupOutput")
    out.location = (x + 200, 0)
    nt.links.new(cur, out.inputs[0])
    vw = nt.nodes.new("CompositorNodeViewer")
    vw.location = (x + 200, -200)
    nt.links.new(cur, vw.inputs["Image"])
    sc["bpr_comp_look"] = look
    rep = {"scene": sc.name, "group": nt.name, "look": look, "documentation_view": doc,
           "emissive_materials": emissive[:8], "nodes": built or ["pass-through"]}
    if not emissive:
        rep["note"] = "no emissive material in the product: no LED glow (light the LEDs with a cmp:led_on_* material first if they should be on)"
    return U.report(**rep)


def setup_all(look="auto", **kw):
    """setup() on every shot scene (scenes with bpr_shot, or the current one if there are none)."""
    scenes = [s for s in bpy.data.scenes if s.get("bpr_shot")] or [bpy.context.scene]
    return U.report(scenes=[setup(s, look=look, **kw) for s in scenes])


def remove(scene=None):
    """Plain render again: unassign and delete the scene's BPR compositor group."""
    sc = scene or bpy.context.scene
    nt = sc.compositing_node_group
    sc.compositing_node_group = None
    if nt is not None and nt.name.startswith("BPR_COMP") and nt.users == 0:
        bpy.data.node_groups.remove(nt)
    sc["bpr_comp_look"] = "off"
    return U.report(scene=sc.name, look="off")


def status(scene=None):
    sc = scene or bpy.context.scene
    nt = sc.compositing_node_group
    return {"scene": sc.name, "look": sc.get("bpr_comp_look"), "group": nt.name if nt else None,
            "use_compositing": sc.render.use_compositing}


def compare(path, scene=None, scale=40, samples=32):
    """Render once and save `path` as a side-by-side sheet: render without the compositor |
    with it (same samples). Look at it before the final; the raw half is what exposure_check
    measures."""
    import os
    import time
    import numpy as np
    sc = scene or bpy.context.scene
    r = sc.render
    keep = (r.resolution_percentage, sc.cycles.samples, r.use_compositing, r.image_settings.file_format,
            r.image_settings.color_depth, r.image_settings.color_mode)
    base = os.path.splitext(path)[0]
    t = time.time()
    halves = []
    try:
        r.resolution_percentage = min(scale, keep[0])
        sc.cycles.samples = min(samples, keep[1])
        r.image_settings.file_format, r.image_settings.color_depth, r.image_settings.color_mode = "PNG", "8", "RGB"
        for tag, comp in (("raw", False), ("comp", True)):
            r.use_compositing = comp
            with bpy.context.temp_override(scene=sc, view_layer=sc.view_layers[0]):
                bpy.ops.render.render(scene=sc.name)
            p = f"{base}_{tag}.png"
            bpy.data.images["Render Result"].save_render(p, scene=sc)
            img = bpy.data.images.load(p, check_existing=False)
            w, h = img.size
            px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)
            bpy.data.images.remove(img)
            halves.append(px)
    finally:
        (r.resolution_percentage, sc.cycles.samples, r.use_compositing, r.image_settings.file_format,
         r.image_settings.color_depth, r.image_settings.color_mode) = keep
    sheet = np.concatenate(halves, axis=1)
    h, w = sheet.shape[:2]
    out = bpy.data.images.new("bpr_comp_compare", w, h, alpha=True)
    out.pixels = sheet.ravel()
    out.filepath_raw = path
    out.file_format = "PNG"
    out.save()
    bpy.data.images.remove(out)
    diff = float(np.abs(halves[1][..., :3] - halves[0][..., :3]).mean())
    return {"scene": sc.name, "sheet": path, "raw": f"{base}_raw.png", "composited": f"{base}_comp.png",
            "mean_abs_change": round(diff, 4), "seconds": round(time.time() - t, 1)}

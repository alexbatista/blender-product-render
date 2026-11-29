"""Product animation building blocks. Every function keys real F-curves you can refine in the
Graph Editor, and returns the frame range it used so shots can be chained.

    import bpr_anim as A
    A.setup(fps=30, seconds=8)
    A.turntable(seconds=8)                          # seamless 360° loop of PRODUCT_ROOT
    A.orbit_arc(degrees=50, start=1, seconds=5)     # camera arc via pivot (bpr_camera.rig_orbit)
    A.push_in(start=1, seconds=4, amount=0.25)
    A.explode(parts=[...], axis="Z", gap_mm=8, start=30, seconds=2.5, hold=1.5)
    A.float_bob()                                   # levitating idle loop
    A.light_sweep("RIM_strip", start=1, seconds=3)
    A.led_pulse("SRC_led_window", period=2.0)
    A.rack_focus(to_object="CMP_epoxy_black_10.0x10.0mm", start=40, seconds=1.2)

Motion language (references/animation.md): commercial product films use slow, eased moves
(ease-in-out ≈ 0.6–0.8 s ramps), one idea per shot (3–6 s), and constant-speed linear motion
only for loops (turntables) where an ease would cause a visible hitch at the seam.
"""
import bpy
import math
from mathutils import Vector
import bpr_util as U


def setup(fps=30, seconds=8, start=1, motion_blur=True, shutter=0.5):
    sc = bpy.context.scene
    sc.render.fps = fps
    sc.frame_start = start
    sc.frame_end = start + int(round(seconds * fps)) - 1
    sc.render.use_motion_blur = motion_blur
    sc.render.motion_blur_shutter = shutter
    return {"frame_start": sc.frame_start, "frame_end": sc.frame_end, "fps": fps}


def _f(sec):
    return int(round(sec * bpy.context.scene.render.fps))


def _key(obj, path, frame, value=None, index=-1):
    if value is not None:
        if index >= 0:
            getattr(obj, path)[index] = value
        else:
            setattr(obj, path, value)
    obj.keyframe_insert(data_path=path, frame=frame, index=index)


def _ease(obj, path, interp="BEZIER", easing="EASE_IN_OUT"):
    for fc in U.fcurves_of(obj):
        if fc.data_path == path:
            for kp in fc.keyframe_points:
                kp.interpolation = interp
                kp.easing = easing
                kp.handle_left_type = kp.handle_right_type = "AUTO_CLAMPED"


def turntable(target="PRODUCT_ROOT", seconds=8, start=None, degrees=360, axis="Z", clockwise=False):
    """Linear, seamlessly looping spin. Rotates the root, so lights and camera stay fixed and
    reflections travel across the surfaces — that travel is what sells materials in motion."""
    ob = bpy.data.objects[target]
    sc = bpy.context.scene
    start = sc.frame_start if start is None else start
    end = start + _f(seconds)
    i = "XYZ".index(axis)
    r0 = ob.rotation_euler[i]
    sign = -1 if clockwise else 1
    _key(ob, "rotation_euler", start, r0, i)
    ob.rotation_euler[i] = r0 + sign * math.radians(degrees)
    ob.keyframe_insert("rotation_euler", frame=end, index=i)   # end frame == start of next loop
    _ease(ob, "rotation_euler", "LINEAR")
    if degrees % 360 == 0:
        sc.frame_end = end - 1                                    # don't render the duplicate frame
    return {"start": start, "end": end - 1}


def orbit_arc(camera=None, degrees=45, start=1, seconds=5, rise_deg=0.0):
    """Swing the camera around the product with eased start/stop (needs bpr_camera.rig_orbit)."""
    cam = bpy.data.objects.get(camera) if camera else bpy.context.scene.camera
    piv = cam.parent
    if piv is None:
        raise RuntimeError("Camera has no pivot: run bpr_camera.rig_orbit() first")
    end = start + _f(seconds)
    rz, rx = piv.rotation_euler.z, piv.rotation_euler.x
    _key(piv, "rotation_euler", start)
    piv.rotation_euler.z = rz + math.radians(degrees)
    piv.rotation_euler.x = rx + math.radians(rise_deg)
    piv.keyframe_insert("rotation_euler", frame=end)
    _ease(piv, "rotation_euler")
    return {"start": start, "end": end}


def push_in(camera=None, start=1, seconds=4, amount=0.2, target_point=None):
    """Dolly toward the subject by `amount` × current distance (true perspective change, unlike zoom)."""
    cam = bpy.data.objects.get(camera) if camera else bpy.context.scene.camera
    U.refresh()
    tgt = Vector(target_point) if target_point else (cam.data.dof.focus_object.matrix_world.translation
                                                     if cam.data.dof.focus_object else Vector())
    end = start + _f(seconds)
    if cam.data.type == "ORTHO":
        # parallel projection: moving closer changes nothing, so "push in" = shrink ortho_scale
        s0 = cam.data.ortho_scale
        cam.data.keyframe_insert("ortho_scale", frame=start)
        cam.data.ortho_scale = s0 * (1.0 - amount)
        cam.data.keyframe_insert("ortho_scale", frame=end)
        _ease(cam.data, "ortho_scale")
        return {"start": start, "end": end, "mode": "ortho_scale"}
    p0 = cam.location.copy()
    world0 = cam.matrix_world.translation.copy()
    d = (tgt - world0)
    _key(cam, "location", start)
    if cam.parent:
        local_d = cam.parent.matrix_world.inverted().to_3x3() @ d
    else:
        local_d = d
    cam.location = p0 + local_d * amount
    cam.keyframe_insert("location", frame=end)
    _ease(cam, "location")
    return {"start": start, "end": end}


def rack_focus(camera=None, to_object=None, to_point=None, start=1, seconds=1.2):
    cam = bpy.data.objects.get(camera) if camera else bpy.context.scene.camera
    fe = cam.data.dof.focus_object
    if fe is None:
        raise RuntimeError("Camera has no focus empty (create it with bpr_camera.create(dof=True))")
    end = start + _f(seconds)
    _key(fe, "location", start)
    if to_object:
        fe.location = U.bbox_info([bpy.data.objects[to_object]])["center"]
    else:
        fe.location = Vector(to_point)
    fe.keyframe_insert("location", frame=end)
    _ease(fe, "location")
    return {"start": start, "end": end}


def explode(parts, axis="Z", gap_mm=8.0, start=1, seconds=2.5, hold=1.5, reassemble=True,
            stagger=0.12, overshoot=False, order="auto"):
    """Separate parts along `axis`, ordered by their position along it, outermost moving most.

    parts: object names/objects (e.g. lid, PCB, light pipe, base, screws). Each part i of n is
    offset by (i - pivot) × gap, where pivot is the part nearest the stack centre, so the stack
    opens symmetrically like a technical exploded drawing (#23 #29 #34 #47 #122).
    stagger: seconds between consecutive parts starting to move (reads as a cascade).
    """
    objs = [bpy.data.objects[p] if isinstance(p, str) else p for p in parts]
    i_ax = "XYZ".index(axis)
    U.refresh()
    cen = [U.bbox_info([o])["center"][i_ax] for o in objs]
    idx = sorted(range(len(objs)), key=lambda k: cen[k])
    mid = sum(cen) / len(cen)
    pivot = min(range(len(idx)), key=lambda r: abs(cen[idx[r]] - mid))
    gap = gap_mm / 1000.0
    t_move = _f(seconds); t_hold = _f(hold); t_st = _f(stagger)
    last = start
    for rank, k in enumerate(idx):
        o = objs[k]
        off = (rank - pivot) * gap
        s0 = start + abs(rank - pivot) * t_st
        loc0 = o.location.copy()
        _key(o, "location", s0)
        o.location[i_ax] = loc0[i_ax] + off
        o.keyframe_insert("location", frame=s0 + t_move)
        if reassemble:
            o.keyframe_insert("location", frame=s0 + t_move + t_hold)
            o.location = loc0
            o.keyframe_insert("location", frame=s0 + 2 * t_move + t_hold)
        else:
            o.location = loc0
        _ease(o, "location", "BACK" if overshoot else "BEZIER", "EASE_OUT" if overshoot else "EASE_IN_OUT")
        last = max(last, s0 + (2 * t_move + t_hold if reassemble else t_move))
    return {"start": start, "end": last, "order": [objs[k].name for k in idx]}


def float_bob(target="PRODUCT_ROOT", amplitude_mm=None, period=3.0, wobble_deg=2.0):
    """Endless levitation idle: sine bob on Z + slow noise wobble, via F-curve modifiers."""
    ob = bpy.data.objects[target]
    if amplitude_mm is None:
        amplitude_mm = max(U.bbox_info([c for c in ob.children_recursive if c.type == "MESH"])["max_dim"] * 1000 * 0.03, 0.5)
    f = bpy.context.scene.frame_start
    ob.keyframe_insert("location", frame=f, index=2)
    ob.keyframe_insert("rotation_euler", frame=f)
    for fc in U.fcurves_of(ob):
        if fc.data_path == "location" and fc.array_index == 2:
            m = fc.modifiers.new("FNGENERATOR")   # built-in function modifier (sine)
            m.function_type = "SIN"
            m.amplitude = amplitude_mm / 1000.0
            m.phase_multiplier = 2 * math.pi / (period * bpy.context.scene.render.fps)
            m.use_additive = True
        if fc.data_path == "rotation_euler":
            n = fc.modifiers.new("NOISE")
            n.scale = period * bpy.context.scene.render.fps
            n.strength = math.radians(wobble_deg)
            n.phase = fc.array_index * 7.3
    return {"amplitude_mm": amplitude_mm, "period_s": period}


def light_sweep(light_name, start=1, seconds=3.0, travel=2.5, axis="X"):
    """Slide a strip light across so a highlight glides over the product (classic reveal)."""
    ob = bpy.data.objects[light_name]
    i = "XYZ".index(axis)
    end = start + _f(seconds)
    L = max(ob.data.size, ob.data.size_y)
    p = ob.location.copy()
    ob.location[i] = p[i] - travel * L / 2
    _key(ob, "location", start)
    ob.location[i] = p[i] + travel * L / 2
    ob.keyframe_insert("location", frame=end)
    _ease(ob, "location")
    return {"start": start, "end": end}


def reveal_from_dark(start=1, seconds=2.0, roles=("key", "fill", "rim", "kicker", "graze")):
    """Fade the studio lights up from black (energy keys), for dark-rim openers."""
    end = start + _f(seconds)
    import bpr_studio
    coll = bpy.data.collections.get(bpr_studio.rig_name())
    for o in (coll.all_objects if coll else []):
        if o.type == "LIGHT" and o.get("bpr_role") in roles:
            e = o.data.energy
            o.data.energy = 0.0
            o.data.keyframe_insert("energy", frame=start)
            o.data.energy = e
            o.data.keyframe_insert("energy", frame=end)
            _ease(o.data, "energy")
    return {"start": start, "end": end}


def led_pulse(material_name, period=2.0, low=0.0, high=None, start=None):
    """Breathing LED: keys Principled 'Emission Strength' and makes it cycle forever."""
    mat = bpy.data.materials[material_name]
    p = U.first_principled(mat)
    sock = p.inputs["Emission Strength"]
    high = high if high is not None else max(sock.default_value, 4.0)
    f0 = bpy.context.scene.frame_start if start is None else start
    half = _f(period / 2)
    for frame, val in ((f0, low), (f0 + half, high), (f0 + 2 * half, low)):
        sock.default_value = val
        sock.keyframe_insert("default_value", frame=frame)
    nt = mat.node_tree
    _ease(nt, f'nodes["{p.name}"].inputs[{list(p.inputs).index(sock)}].default_value', "SINE", "EASE_IN_OUT")
    U.add_cycles_modifier(nt)
    return {"period_s": period, "high": high}

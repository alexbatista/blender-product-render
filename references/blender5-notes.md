# Blender 5.x API notes (verified on 5.2.2 LTS)

- **matrix_world is lazy.** After setting `.location`, `.parent` or editing mesh data from Python,
  `matrix_world`/`bound_box` keep old values until the depsgraph updates. Call
  `bpy.context.view_layer.update()` (`bpr_util.refresh()`) before measuring. For exact bounds
  read vertex coordinates (`bpr_util.mesh_bounds`).
- **Slotted actions.** `Action.fcurves` was removed in 5.0. Get F-curves with
  `bpy_extras.anim_utils.animdata_get_channelbag_for_assigned_slot(obj.animation_data).fcurves`
  (`bpr_util.fcurves_of`). `keyframe_insert` works as before.
- **use_nodes** is always on for materials/worlds; setting it may raise — wrap in try.
- **Principled BSDF inputs** (5.2): Base Color, Metallic, Roughness, IOR, Alpha, Thin Wall,
  Normal, Diffuse Roughness, Subsurface Weight/Radius/Scale/IOR/Anisotropy, Specular IOR Level,
  Specular Tint, Anisotropic, Anisotropic Rotation, Tangent, Transmission Weight, Coat
  Weight/Roughness/IOR/Tint/Normal, Sheen Weight/Roughness/Tint, Emission Color/Strength,
  Thin Film Thickness/IOR. *Thin Wall* lets a zero-thickness plane transmit correctly.
- **Lights**: `use_temperature` + `temperature` (K) exist; 6500 K = neutral white. Area `spread`
  concentrates power on-axis (measured: 90° ×3.4, 75° ×4.3, 45° ×6.6 at d ≈ size).
  `normalize` (default True) keeps power independent of size.
- **AgX looks** are named `'AgX - Base Contrast'`, `'AgX - Medium Low Contrast'`, … ; view
  transforms include ACES 1.3/2.0 and Khronos PBR Neutral.
- **Denoisers**: `'OPTIX'`, `'OPENIMAGEDENOISE'`.
- **Light linking**: `obj.light_linking.receiver_collection` (and `blocker_collection` for shadow
  linking). Collections used for linking don't have to be in the scene tree.
- **Joining** many objects: `with bpy.context.temp_override(active_object=a, selected_editable_objects=objs): bpy.ops.object.join()`.
- **Background Blender** from inside a running session: `subprocess.Popen([bpy.app.binary_path,
  "--background", file, "--python", script, "--", args...])` — the Blender MCP's own
  `*_for_cli` tools may not find the executable on Windows (BLENDER_PATH unset).
- **bpy as a Python module**: `pip install bpy==5.2.2` (Python 3.11–3.13) gives a headless
  Blender for tests; CPU rendering only in containers.
- Blender 5.3 (Nov 2026) adds Gaussian-splat import/rendering and Material Lighting nodes; the
  scripts don't depend on them.

## Compositor (5.x)

- The compositor is a node group: `ng = bpy.data.node_groups.new(name, "CompositorNodeTree")`,
  `scene.compositing_node_group = ng`. `scene.node_tree` / `scene.use_nodes` are gone, and so are
  `CompositorNodeComposite` (output = a Group Output with an Image socket created through
  `ng.interface.new_socket(...)`) and `CompositorNodeMixRGB` (use `ShaderNodeMix` with
  `data_type="RGBA"`; its Factor/A/B sockets exist several times, pick the enabled ones).
- Node settings are input sockets now: Glare `Type` ("Bloom", "Fog Glow", "Streaks", …),
  `Quality`, `Threshold`, `Strength`, `Size`; Filter `Type` ("Box Sharpen", …); Lens
  Distortion `Dispersion`. Set `inputs[...].default_value`.
- Render Layers shows a pass output (e.g. "Emission") only after `view_layer.use_pass_emit = True`.

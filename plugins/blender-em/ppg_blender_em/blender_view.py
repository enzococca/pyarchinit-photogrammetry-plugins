"""What the user sees in Blender, as a picture: the largest 3D view drawn again at the size that is asked, without grid and outlines.
Blender draws so all but a view *Rendered* by Cycles, or by another engine that is not its own: that is rendered, from where the user looks.
Runs in Blender, beside ``blender_live.py``.
"""
from __future__ import annotations

import os
from contextlib import suppress

import bpy
import numpy as np

RECON, CONTEXT = "PPG Ricostruzioni", "PPG Contesto ambientale"
DRAWN = ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH")  # the engines that draw a view also out of its window
SAMPLES, TIME = 128, 60.0  # of a render, at most; seconds


def _largest():
    """``(window, area, region)`` of the largest 3D view; None without one, as in the background."""
    found = [(w, a, r) for w in getattr(bpy.context.window_manager, "windows", []) for a in w.screen.areas if a.type == "VIEW_3D"
             for r in a.regions if r.type == "WINDOW" and r.width > 1 and r.height > 1]
    return max(found, key=lambda x: x[2].width * x[2].height, default=None)


def _in_sight(obj, view) -> bool:
    """Whether the box round an object is, in part at least, in a view: not all of it beyond one of its sides."""
    corners = np.array(obj.bound_box) @ np.array(obj.matrix_world)[:3, :3].T + np.array(obj.matrix_world)[:3, 3]
    x = np.column_stack([corners, np.ones(8)]) @ np.array(view).T
    return not any((s * x[:, k] > x[:, 3]).all() for k in range(3) for s in (1, -1))


def _inside(obj, collection: str) -> bool:
    top = bpy.data.collections.get(collection)
    return top is not None and obj.name in top.all_objects


def seen(scene, layer, space) -> list[dict]:
    """The objects with a surface that are in sight, and what they are for the program; ``dressed``: with one of the looks on."""
    shows = space.shading.type in ("MATERIAL", "RENDERED")
    out = []
    for o in layer.objects:
        if o.type in ("MESH", "CURVE", "SURFACE", "META", "FONT") and o.visible_get(view_layer=layer, viewport=space) and \
                _in_sight(o, space.region_3d.perspective_matrix):
            out.append({"name": o.name, "proposal": o.get("ppg_proposal"), "node_id": o.get("ppg_node_id") if o.get("ppg_kind") == "proxy" else None,
                        "built": _inside(o, RECON), "context": bool(o.get("illustrative")) or _inside(o, CONTEXT),
                        "dressed": shows and any(s.material is not None and s.material.get("ppg_look") for s in o.material_slots)})
    return out


def _camera(space, wide: int, high: int):
    """A camera that sees what the view sees."""
    view, window, data = space.region_3d.view_matrix.inverted(), space.region_3d.window_matrix, bpy.data.cameras.new("PPG vista")
    data.sensor_fit, data.sensor_width = "HORIZONTAL", 36.0
    data.clip_start, data.clip_end = space.clip_start, space.clip_end
    if window[3][3] == 0:  # in perspective
        data.lens = window[0][0] * data.sensor_width / 2
        data.shift_x, data.shift_y = window[0][2] / 2, window[1][2] / 2 * high / wide
    else:
        data.type, data.ortho_scale = "ORTHO", 2 / window[0][0]
        data.shift_x, data.shift_y = -window[0][3] / 2, -window[1][3] / 2 * high / wide
        away = view.col[2].xyz.normalized() * space.clip_end  # the view sees behind its point too
        view.translation = view.translation + away
        data.clip_end = 2 * space.clip_end
    camera = bpy.data.objects.new("PPG vista", data)
    camera.matrix_world = view
    return camera


def _light(shading):
    """The light of the studio a view has when it does not use that of the scene: ``(world, image)``."""
    world = bpy.data.worlds.new("PPG vista")
    world.use_nodes = True
    tree = world.node_tree
    tree.nodes.clear()
    new, link = tree.nodes.new, tree.links.new
    out, mix, path, light, plain = (new(f"ShaderNode{n}") for n in ("OutputWorld", "MixShader", "LightPath", "Background", "Background"))
    link(path.outputs["Is Camera Ray"], mix.inputs[0])
    link(light.outputs[0], mix.inputs[1])
    link(plain.outputs[0], mix.inputs[2])
    link(mix.outputs[0], out.inputs[0])
    plain.inputs[0].default_value, light.inputs[1].default_value = (0.05, 0.05, 0.05, 1), shading.studiolight_intensity
    image = None
    with suppress(AttributeError, RuntimeError):  # a light without a picture: a grey one
        image = bpy.data.images.load(shading.selected_studio_light.path)
        sky, turn, where = new("ShaderNodeTexEnvironment"), new("ShaderNodeMapping"), new("ShaderNodeTexCoord")
        sky.image = image
        turn.inputs["Rotation"].default_value[2] = shading.studiolight_rotate_z
        link(where.outputs["Generated"], turn.inputs[0])
        link(turn.outputs[0], sky.inputs[0])
        link(sky.outputs[0], light.inputs[0])
    return world, image


def _rendered(window, space, wide: int, high: int, path: str, waited) -> np.ndarray | None:
    """The view as its engine renders it. The render is of a scene of its own, with the same objects: the settings, the camera and the last render
    of the user's are not touched; which objects are rendered is, and is put back."""
    scene, layer, shading = window.scene, window.view_layer, space.shading
    objects, there = [*scene.objects], {k: {*getattr(bpy.data, k)} for k in ("scenes", "cameras", "worlds", "images", "objects")}
    hidden = [(o, o.hide_render) for o in (*objects, *scene.collection.children_recursive)]
    shown = {o.name for o in objects if o.visible_get(view_layer=layer, viewport=space) and (o.type != "LIGHT" or shading.use_scene_lights_render)}
    try:
        for o, _ in hidden:
            if isinstance(o, bpy.types.Collection):
                o.hide_render = False
            else:
                o.hide_render = o.name not in shown
        mine = scene.copy()
        mine.camera = _camera(space, wide, high)
        mine.collection.objects.link(mine.camera)
        if not shading.use_scene_world_render:
            mine.world = _light(shading)[0]
        r = mine.render
        r.resolution_x, r.resolution_y, r.resolution_percentage = wide, high, 100
        r.pixel_aspect_x = r.pixel_aspect_y = 1
        r.use_border = r.use_compositing = r.use_sequencer = r.use_stamp = r.use_multiview = r.film_transparent = False
        r.image_settings.file_format, r.image_settings.color_mode, r.image_settings.color_depth = "PNG", "RGB", "8"
        if r.engine == "CYCLES":
            c = mine.cycles
            c.samples, c.time_limit, c.use_denoising = min(c.preview_samples or SAMPLES, SAMPLES), TIME, True
            c.use_preview_adaptive_sampling = c.use_adaptive_sampling = True
        with bpy.context.temp_override(window=window):
            bpy.ops.render.render(scene=mine.name, layer=layer.name)
        if not waited():
            return None
        out = path + ".png"
        bpy.data.images["Render Result"].save_render(out, scene=mine)
        image = bpy.data.images.load(out)
        image.colorspace_settings.name = "Non-Color"  # the colours as they are in the file
        x = np.empty(wide * high * 4, np.float32)
        image.pixels.foreach_get(x)
    finally:
        for o, was in hidden:
            o.hide_render = was
        for k in ("scenes", "objects", "cameras", "worlds", "images"):
            for new in {*getattr(bpy.data, k)} - there[k]:
                getattr(bpy.data, k).remove(new)
        with suppress(OSError):
            os.remove(path + ".png")
    return (x.reshape(high, wide, 4) * 255 + 0.5).astype(np.uint8)


def picture(size: int, path: str, waited=lambda: True) -> dict:
    """The view into ``path`` (.npy: rows from below, RGBA), ``size`` pixels along its longer side; and what is in it. Nothing is written when it
    is no longer ``waited`` for: the folder too is gone."""
    import gpu

    there = None if bpy.app.background else _largest()
    if there is None:
        return {"error": "no_view"}
    window, area, region = there
    space, scene, layer = area.spaces.active, window.scene, window.view_layer
    by = size / max(region.width, region.height)
    wide, high = max(1, round(region.width * by)), max(1, round(region.height * by))
    if space.shading.type == "RENDERED" and scene.render.engine not in DRAWN:
        image = _rendered(window, space, wide, high, path, waited)
        if image is not None and waited():
            np.save(path, image)
        return {"objects": seen(scene, layer, space)}
    was = space.overlay.show_overlays, space.show_gizmo
    canvas = None
    try:
        space.overlay.show_overlays = space.show_gizmo = False
        canvas = gpu.types.GPUOffScreen(wide, high)
        canvas.draw_view3d(scene, layer, space, region, space.region_3d.view_matrix, space.region_3d.window_matrix, do_color_management=True)
        with canvas.bind():
            read = gpu.state.active_framebuffer_get().read_color(0, 0, wide, high, 4, 0, "UBYTE")
        read.dimensions = wide * high * 4
        if waited():
            np.save(path, np.array(read, np.uint8).reshape(high, wide, 4))
    finally:
        space.overlay.show_overlays, space.show_gizmo = was
        if canvas is not None:
            canvas.free()
    return {"objects": seen(scene, layer, space)}

"""What the user sees in Blender, as a picture: the largest 3D view drawn again at the size that is asked, without grid and outlines.
Runs in Blender, beside ``blender_live.py``.
"""
from __future__ import annotations

import bpy
import numpy as np

RECON, CONTEXT = "PPG Ricostruzioni", "PPG Contesto ambientale"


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


def picture(size: int, path: str) -> dict:
    """The view into ``path`` (.npy: rows from below, RGBA), ``size`` pixels along its longer side; and what is in it."""
    import gpu

    there = None if bpy.app.background else _largest()
    if there is None:
        return {"error": "no_view"}
    window, area, region = there
    space, scene, layer = area.spaces.active, window.scene, window.view_layer
    by = size / max(region.width, region.height)
    wide, high = max(1, round(region.width * by)), max(1, round(region.height * by))
    was = space.overlay.show_overlays, space.show_gizmo
    canvas = None
    try:
        space.overlay.show_overlays = space.show_gizmo = False
        canvas = gpu.types.GPUOffScreen(wide, high)
        canvas.draw_view3d(scene, layer, space, region, space.region_3d.view_matrix, space.region_3d.window_matrix, do_color_management=True)
        with canvas.bind():
            read = gpu.state.active_framebuffer_get().read_color(0, 0, wide, high, 4, 0, "UBYTE")
        read.dimensions = wide * high * 4
        np.save(path, np.array(read, np.uint8).reshape(high, wide, 4))
    finally:
        space.overlay.show_overlays, space.show_gizmo = was
        if canvas is not None:
            canvas.free()
    return {"objects": seen(scene, layer, space)}

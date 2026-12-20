"""The look of a hypothesis for the web site of the program, baked in Blender: one light mesh with one texture (a glTF binary,
Y up, its positions relative to a point of whole metres) and the picture of its plan seen from above.

Runs in Blender, beside ``blender_live.py``, which answers the question ``"bake"`` of the program with :func:`bake`. The objects
of the hypothesis are joined into a temporary mesh, thinned to the faces the site takes, unwrapped, and the colour of their
*Realistico* materials is baked onto it from the objects themselves (Cycles, selected to active) in a temporary scene. Nothing of
it stays: the scene, the object, the mesh, the material, the image and the camera are removed, selection, active object, mode and
scene are as they were, and no step of undo is taken. Every datablock it makes, and so every name in the files, is ``look``.
"""
from __future__ import annotations

import math
import os
import struct
import uuid
import zlib

import bpy
import numpy as np

try:
    from blender_look import PREFIX
except Exception:  # noqa: BLE001 - this file alone: the name the looks have
    PREFIX = "PPG aspetto "

NAME = "look"
STANDS = "ppg_stands"  # on a solid that stands on the head of its remains (:mod:`.recon_guard`)
POOR, PIECE = 0.45, 4.0  # of a texture: filled less than this its islands are cut; metres: one may always be so long
PLAN, PLAN_TEXEL = 1024, 0.005  # the side of the picture of the plan, at most, and the metres in a pixel of it: a PNG, several MB where it is larger
DATA = ("objects", "meshes", "materials", "images", "cameras", "scenes", "worlds", "node_groups", "textures", "lights",
        "collections", "actions")  # what a bake could leave, removed when it is new
GLTF = {"export_format": "GLB", "use_selection": True, "use_active_scene": True, "export_yup": True, "export_apply": True,
        "export_texcoord": True, "export_texcoords": True, "export_normals": True, "export_tangents": False,
        "export_materials": "EXPORT", "export_image_format": "JPEG", "export_jpeg_quality": 90, "export_image_quality": 90,
        "export_draco_mesh_compression_enable": False, "export_extras": False, "export_copyright": "", "export_cameras": False,
        "export_lights": False, "export_animations": False, "export_skins": False, "export_morph": False,
        "export_attributes": False, "export_vertex_color": "NONE", "will_save_settings": False}


def _options() -> dict:
    """The options of :data:`GLTF` the exporter of this Blender has."""
    known = {p.identifier for p in bpy.ops.export_scene.gltf.get_rna_type().properties}
    return {k: v for k, v in GLTF.items() if k in known}


def _dressed(obj) -> bool:
    return any(s.material is not None and s.material.name.startswith(PREFIX) for s in obj.material_slots)


def _joined(objects, depsgraph) -> tuple[np.ndarray, np.ndarray]:
    """The triangles of the evaluated ``objects`` in the frame of Blender: ``(vertices, faces)``."""
    verts, faces, start = [], [], 0
    for obj in objects:
        mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph), depsgraph=depsgraph)
        try:
            mesh.transform(obj.matrix_world)
            mesh.calc_loop_triangles()
            co = np.empty(len(mesh.vertices) * 3, np.float64)
            mesh.vertices.foreach_get("co", co)
            tri = np.empty(len(mesh.loop_triangles) * 3, np.int64)
            mesh.loop_triangles.foreach_get("vertices", tri)
        finally:
            bpy.data.meshes.remove(mesh)
        verts.append(co.reshape(-1, 3))
        faces.append(tri.reshape(-1, 3) + start)
        start += len(co) // 3
    return np.concatenate(verts), np.concatenate(faces)


def _mesh(vertices: np.ndarray, faces: np.ndarray):
    mesh = bpy.data.meshes.new(NAME)
    mesh.from_pydata(vertices.tolist(), [], faces.tolist())
    mesh.validate()
    return mesh


def _thinned(obj, scene, faces: int) -> int:
    """The mesh of ``obj`` collapsed to at most ``faces`` triangles, at most three times; the triangles it has then."""
    n = len(obj.data.polygons)
    for _ in range(3):
        if n <= faces:
            break
        mod = obj.modifiers.new(NAME, "DECIMATE")
        mod.decimate_type, mod.ratio, mod.use_collapse_triangulate = "COLLAPSE", faces / n * 0.98, True
        depsgraph = scene.view_layers[0].depsgraph
        depsgraph.update()
        thin = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph), depsgraph=depsgraph)
        obj.modifiers.remove(mod)
        old, obj.data = obj.data, thin
        bpy.data.meshes.remove(old)
        thin.name = NAME
        n = len(thin.polygons)
    return n


def _uvs(mesh) -> np.ndarray:
    uv = np.empty(len(mesh.loops) * 2, np.float32)
    mesh.uv_layers.active.data.foreach_get("uv", uv)
    return uv.reshape(-1, 2)


def _counts(mesh) -> np.ndarray:
    count = np.empty(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("loop_total", count)
    return count


def _filled(mesh) -> float:
    """The part of the texture that the faces of ``mesh`` take."""
    uv, count = _uvs(mesh).astype(float), _counts(mesh)
    first = np.cumsum(count) - count
    after = np.arange(len(uv)) + 1
    after[first + count - 1] = first
    return float(np.abs(np.add.reduceat(uv[:, 0] * uv[after, 1] - uv[after, 0] * uv[:, 1], first)).sum() / 2)


def _parted(mesh) -> None:
    """The islands of ``mesh`` cut where they are long beside the whole: the top of a wall that goes round a place is one island as large as
    the place, and leaves the texture empty."""
    middle, area = np.empty(len(mesh.polygons) * 3, np.float32), np.empty(len(mesh.polygons), np.float32)
    mesh.polygons.foreach_get("center", middle)
    mesh.polygons.foreach_get("area", area)
    uv, middle = _uvs(mesh), middle.reshape(-1, 3)
    piece = max(PIECE, 0.5 * math.sqrt(float(area.sum())))
    _, part = np.unique(np.floor((middle - middle.min(0)) / piece).astype(int), axis=0, return_inverse=True)
    uv[:, 0] += 2.0 * np.repeat(part.reshape(-1), _counts(mesh))  # apart, they are packed apart
    mesh.uv_layers.active.data.foreach_set("uv", uv.ravel())


def _unwrap(obj, window, scene, layer, side: int, unseen=None) -> None:
    """UVs on ``obj`` by islands, all at one scale and 4 pixels apart on a texture of ``side``; packed like a lightmap when that fails. The faces ``unseen``,
    those that lie on the remains, take a sixteenth of the room."""
    def pack():
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.uv.select_all(action="SELECT")
        bpy.ops.uv.pack_islands(rotate=True, scale=True, margin_method="FRACTION", margin=4 / side, shape_method="AABB")  # the others take a minute
        bpy.ops.object.mode_set(mode="OBJECT")

    for kind in (obj.data.vertices, obj.data.edges, obj.data.polygons):  # all of it, before edit mode
        kind.foreach_set("select", [True] * len(kind))
    layer.objects.active = obj
    obj.select_set(True, view_layer=layer)
    with bpy.context.temp_override(window=window, scene=scene, view_layer=layer, active_object=obj, object=obj,
                                   selected_objects=[obj], selected_editable_objects=[obj]):
        bpy.ops.object.mode_set(mode="EDIT")
        try:
            try:
                bpy.ops.uv.smart_project(angle_limit=math.radians(50), island_margin=4 / side)
                bpy.ops.uv.average_islands_scale()
                bpy.ops.object.mode_set(mode="OBJECT")
                mesh = obj.data
                if unseen is not None:
                    uv = _uvs(mesh)
                    uv[np.repeat(unseen, _counts(mesh))] *= 0.25
                    mesh.uv_layers.active.data.foreach_set("uv", uv.ravel())
                pack()
                if (whole := _filled(mesh)) < POOR:
                    kept = _uvs(mesh)
                    _parted(mesh)
                    pack()
                    if _filled(mesh) < whole:  # many small things: more pieces, more room between them
                        mesh.uv_layers.active.data.foreach_set("uv", kept.ravel())
                bpy.ops.object.mode_set(mode="EDIT")
            except Exception:  # noqa: BLE001 - a shape it cannot cut: one island a face
                bpy.ops.uv.lightmap_pack()
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")


def _nodes(mat, image, shader: str):
    """``mat`` made of ``image`` only: an Image Texture (active) into ``shader`` (Principled or Emission)."""
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = image
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    if shader == "PRINCIPLED":
        node = tree.nodes.new("ShaderNodeBsdfPrincipled")
        node.inputs["Roughness"].default_value, node.inputs["Metallic"].default_value = 1.0, 0.0
        tree.links.new(tex.outputs["Color"], node.inputs["Base Color"])
        tree.links.new(node.outputs["BSDF"], out.inputs["Surface"])
    elif shader == "EMISSION":
        node = tree.nodes.new("ShaderNodeEmission")
        node.inputs["Strength"].default_value = 1.0
        tree.links.new(tex.outputs["Color"], node.inputs["Color"])
        tree.links.new(node.outputs["Emission"], out.inputs["Surface"])
    tree.nodes.active = tex


def _scene():
    scene = bpy.data.scenes.new(NAME)
    scene.render.engine = "CYCLES"
    scene.cycles.device, scene.cycles.samples = "CPU", 1
    for key in ("use_denoising", "use_adaptive_sampling"):
        if hasattr(scene.cycles, key):
            setattr(scene.cycles, key, False)
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.render.film_transparent = True
    for key in dir(scene.render):  # no metadata in the picture: not the file, the scene, the camera, the date
        if key.startswith("use_stamp"):
            setattr(scene.render, key, False)
    return scene


def _plan(scene, target, camera_data, side: int, path: str) -> list[float]:
    """The picture of ``target`` from above into ``path``: its extent ``[xmin, ymin, xmax, ymax]``."""
    co = np.array([target.matrix_world @ v.co for v in target.data.vertices])
    lo, hi = co.min(0), co.max(0)
    dx, dy = max(float(hi[0] - lo[0]), 1e-3), max(float(hi[1] - lo[1]), 1e-3)
    scale = max(dx, dy) * 1.02
    wide, high = (side, max(1, round(side * dy / dx))) if dx >= dy else (max(1, round(side * dx / dy)), side)
    camera_data.type, camera_data.ortho_scale, camera_data.sensor_fit = "ORTHO", scale, "AUTO"
    depth = float(hi[2] - lo[2])
    camera_data.clip_start, camera_data.clip_end = 0.01, depth + 2.0
    camera = bpy.data.objects.new(NAME, camera_data)
    scene.collection.objects.link(camera)
    centre = (lo + hi) / 2
    camera.location = (float(centre[0]), float(centre[1]), float(hi[2]) + 1.0)
    camera.rotation_euler = (0.0, 0.0, 0.0)  # looking down -z, x to the right, y up
    scene.camera = camera
    render = scene.render
    render.resolution_x, render.resolution_y, render.resolution_percentage = wide, high, 100
    render.pixel_aspect_x = render.pixel_aspect_y = 1.0
    settings = render.image_settings
    settings.file_format, settings.color_mode, settings.color_depth, settings.compression = "PNG", "RGBA", "8", 90
    render.use_file_extension, render.filepath = False, path + ".render.png"
    bpy.ops.render.render(write_still=True, scene=scene.name)
    try:
        _bare_png(render.filepath, path)
    finally:
        os.remove(render.filepath)
    half_x, half_y = scale / 2 * wide / max(wide, high), scale / 2 * high / max(wide, high)
    return [float(centre[0]) - half_x, float(centre[1]) - half_y, float(centre[0]) + half_x, float(centre[1]) + half_y]


def _bare_png(rendered: str, path: str) -> None:
    """The picture ``rendered`` written again into ``path`` as a PNG RGBA of 8 bits with nothing else: no metadata of the render,
    no EXIF, no text."""
    image = bpy.data.images.load(rendered, check_existing=False)
    try:
        wide, high = image.size
        pixels = np.empty(wide * high * 4, np.float32)
        image.pixels.foreach_get(pixels)
    finally:
        bpy.data.images.remove(image)
    rows = np.clip(np.rint(pixels.reshape(high, wide, 4)[::-1] * 255), 0, 255).astype(np.uint8)
    raw = b"".join(b"\0" + row.tobytes() for row in rows)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", wide, high, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def bake(objects: list[str], glb: str, png: str, faces: int = 19000, side: int = 1024) -> dict:
    """The objects ``objects`` baked into the glTF binary ``glb`` and the picture of their plan ``png``. Returns ``origin``
    (the point of whole metres the positions are relative to) and ``plan_bounds``, in the frame of Blender, with the ``faces``
    and the ``side`` made; or ``{"error": ...}``: ``missing:<name>``, ``plain`` (no *Realistico* material on them),
    ``empty`` (no surface, or too many faces left), ``<Type>: <text>``. The files are written only when it succeeds."""
    found = []
    for name in objects:
        obj = bpy.data.objects.get(name)
        if obj is None:
            return {"error": f"missing:{name}"}
        found.append(obj)
    if not found or not any(_dressed(o) for o in found):
        return {"error": "plain"}
    context = bpy.context
    window = context.window or (context.window_manager.windows[0] if context.window_manager.windows else None)
    there = {k: {id_.as_pointer() for id_ in getattr(bpy.data, k)} for k in DATA}
    home = window.scene if window is not None else context.scene
    active = context.view_layer.objects.active
    mode = active.mode if active is not None else "OBJECT"
    made: dict = {}
    folder = os.path.dirname(os.path.abspath(glb))
    tmp_glb, tmp_png = (os.path.join(folder, f".{NAME}-{uuid.uuid4().hex[:8]}{end}") for end in (".glb", ".png"))
    try:
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        depsgraph = context.evaluated_depsgraph_get()
        vertices, triangles = _joined(found, depsgraph)
        if not len(triangles):
            return {"error": "empty"}
        lo, hi = vertices.min(0), vertices.max(0)
        c = [float(round(v)) for v in (lo + hi) / 2]
        made["mesh"] = mesh = _mesh(vertices - np.array(c), triangles)
        made["scene"] = scene = _scene()
        layer = scene.view_layers[0]
        made["object"] = target = bpy.data.objects.new(NAME, mesh)
        scene.collection.objects.link(target)
        if window is not None:
            window.scene = scene
        n = _thinned(target, scene, faces)
        if n > faces + 1000:
            return {"error": "empty", "faces": n}
        unseen = None
        if all(STANDS in o for o in found):  # on the head of the remains: the underside is never seen
            normal = np.empty(len(target.data.polygons) * 3, np.float32)
            target.data.polygons.foreach_get("normal", normal)
            unseen = normal[2::3] < -0.7
        _unwrap(target, window, scene, layer, side, unseen)
        made["image"] = image = bpy.data.images.new(NAME, side, side, alpha=False, float_buffer=False)
        image.colorspace_settings.name = "sRGB"
        made["material"] = mat = bpy.data.materials.new(NAME)
        _nodes(mat, image, "BAKE")
        target.data.materials.append(mat)
        target.location = c
        for obj in found:
            scene.collection.objects.link(obj)
        layer.update()
        for obj in found:
            obj.select_set(True, view_layer=layer)
        target.select_set(True, view_layer=layer)
        layer.objects.active = target
        with context.temp_override(window=window, scene=scene, view_layer=layer, active_object=target, object=target,
                                   selected_objects=[target, *found], selected_editable_objects=[target, *found]):
            bpy.ops.object.bake(type="DIFFUSE", pass_filter={"COLOR"}, use_selected_to_active=True, cage_extrusion=0.02,
                                max_ray_distance=0.1, margin=8)
        for obj in found:
            scene.collection.objects.unlink(obj)
        _nodes(mat, image, "PRINCIPLED")
        image.file_format = "JPEG"
        target.location = (0.0, 0.0, 0.0)
        layer.update()
        with context.temp_override(window=window, scene=scene, view_layer=layer, active_object=target, object=target,
                                   selected_objects=[target], selected_editable_objects=[target]):
            bpy.ops.export_scene.gltf(filepath=tmp_glb, **_options())
        _nodes(mat, image, "EMISSION")
        target.location = c
        layer.update()
        made["camera"] = bpy.data.cameras.new(NAME)
        with context.temp_override(window=window, scene=scene, view_layer=layer):
            wide = max(float(hi[0] - lo[0]), float(hi[1] - lo[1]))
            bounds = _plan(scene, target, made["camera"], min(side, PLAN, max(512, math.ceil(wide / PLAN_TEXEL))), tmp_png)
        if not (os.path.isfile(tmp_glb) and os.path.isfile(tmp_png)):
            return {"error": "RuntimeError: the files were not written"}
        os.replace(tmp_glb, glb)
        os.replace(tmp_png, png)
        return {"origin": c, "plan_bounds": bounds, "faces": n, "side": side}
    except Exception as exc:  # noqa: BLE001 - who asked says it
        return {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        for path in (tmp_glb, tmp_png):
            if os.path.exists(path):
                os.remove(path)
        if window is not None and window.scene != home:
            window.scene = home
        _clean(there)
        if mode != "OBJECT" and active is not None and active.name in context.view_layer.objects:
            context.view_layer.objects.active = active
            try:
                bpy.ops.object.mode_set(mode=mode)
            except Exception:  # noqa: BLE001 - a mode it cannot go back to: object mode stays
                pass


def _clean(there: dict) -> None:
    """Every datablock made since ``there`` removed: objects first, then what they used, the scenes last."""
    for key in DATA:
        data = getattr(bpy.data, key)
        for id_ in [i for i in data if i.as_pointer() not in there[key]]:
            if key == "scenes" and id_ == bpy.context.scene:
                continue
            data.remove(id_)


__all__ = ["bake"]

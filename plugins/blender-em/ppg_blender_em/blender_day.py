"""What *Realistico* does round the reconstructions in Blender, for the remains and what is added to them to be seen together.

* :func:`proxies`: the proxies of the units that the photographic model shows are hidden: they lie on it, in the colour of their epoch. One
  that the user shows again, or had hidden before, is left to the user. Without the model in the view they are seen.
* :func:`daylight`: a scene without light of the user's, and with the world every new file has, has the light of a day.

The live link (``blender_live.py``) calls both at each look at the manifest; with *Ipotesi* everything is put back as it was. What was done is
written on the objects and on the scene, so that a file that was saved meanwhile can be put back too. Only bpy, mathutils and numpy.
"""
from __future__ import annotations

import json
import uuid
from math import radians

import bpy
import numpy as np
from mathutils import Vector

HID = "ppg_look_hid"  # on an object: the view layers it was hidden in by the look, and whether from the renders; "{}": left to the user. On a
# view layer: what it is known by there
DAY = "ppg_look_day"  # on the scene: "on", or "left" once the user has put a world of their own
WORLD = "ppg_look_world"  # on the scene: the world it had
OURS = "ppg_look_light"  # on the sun, its light and the world that are made here

NEAR, PART, TOP = 0.05, 0.2, 0.4  # a proxy is shown by a model so near, in metres, for this part of what can be seen of it, or of its top; a
# thin one so near as a third of its thickness
AGREE = 0.5  # how alike the way the surfaces look must be, as a cosine: those of a cut that narrows going down are some degrees off, those of
# rough masonry many
BESIDE = 0.01  # metres: what is nearest to a point and further than this along the surface is beside it
POINTS = 400  # where that is looked at, on a proxy
_SHOWN: dict = {}  # what was found, for a shape in its place and a model

SUN, SKY, SOFT = 3.0, 1.0, radians(20)  # W/m2 of the sun; how strong the sky is; how wide the sun: the photographs hold the shadows of their day
FROM = (-0.5, -0.5, 0.7071)  # towards the sun: south-west, 45 degrees high; +Y is the north of the grid, the scene is only shifted


# -- hidden and given back ---------------------------------------------------------------------------------------------------------

def _layers(scene, obj) -> list:
    return [v for v in scene.view_layers if obj.name in v.objects]


def _mark(layer) -> str:
    """What a view layer is known by: it may be renamed, and one copied from it, with what is hidden there, is known by the same."""
    if HID not in layer:
        layer[HID] = uuid.uuid4().hex[:12]
    return layer[HID]


def _hide(scene, obj, render: bool = True) -> None:
    """``obj`` out of the views and of the renders, unless the user had hidden it. One that is in no view layer is not touched."""
    there = _layers(scene, obj)
    layers = [v for v in there if not obj.hide_get(view_layer=v)]
    for v in layers:
        obj.hide_set(True, view_layer=v)
    render = render and bool(layers) and not obj.hide_render
    if render:
        obj.hide_render = True
    if there:
        obj[HID] = json.dumps({"layers": [_mark(v) for v in layers], "render": render} if layers else {})


def _was(obj) -> dict | None:
    try:
        return json.loads(obj[HID]) if HID in obj else None
    except (TypeError, ValueError):
        return {}


def _give_back(obj) -> None:
    """``obj`` as it was before :func:`_hide`, in the scenes copied since too; seen already, when the user showed it."""
    was = _was(obj) or {}
    for v in [v for scene in bpy.data.scenes for v in _layers(scene, obj)]:
        if v.get(HID) in was.get("layers", ()):
            obj.hide_set(False, view_layer=v)
    if was.get("render"):
        obj.hide_render = False


def _keep(scene, obj, away: bool, render: bool = True) -> None:
    """``obj`` hidden or not, as long as the user does not say otherwise."""
    was = _was(obj)
    if was is None:
        if away:
            _hide(scene, obj, render)
    elif was.get("layers"):
        if any(v.get(HID) in was["layers"] and not obj.hide_get(view_layer=v) for v in _layers(scene, obj)):  # the user wants to see it
            _give_back(obj)
            obj[HID] = "{}"
        elif not away:
            _leave(obj)


def _leave(obj) -> None:
    if HID in obj:
        _give_back(obj)
        del obj[HID]


# -- the proxies of what the model shows -------------------------------------------------------------------------------------------

def _photographic(obj) -> bool:
    """Whether a model has the colours of the photographs: a picture, or a colour for each vertex."""
    for m in obj.data.materials:
        for n in m.node_tree.nodes if m is not None and m.node_tree is not None else ():
            if (n.type == "TEX_IMAGE" and n.image is not None) or n.type in ("VERTEX_COLOR", "ATTRIBUTE"):
                return True
    return False


def _points(obj) -> tuple[np.ndarray, np.ndarray, float]:
    """Points spread over what can be seen of a closed shape, its underside left out, the way its surface looks there, and how thick it is: of a
    wall or of a floor, twice its volume over its surface."""
    mesh = obj.data
    mesh.calc_loop_triangles()
    v, t = np.empty(3 * len(mesh.vertices)), np.empty(3 * len(mesh.loop_triangles), np.int32)
    mesh.vertices.foreach_get("co", v)
    mesh.loop_triangles.foreach_get("vertices", t)
    m = np.array(obj.matrix_world)
    p = (v.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])[t.reshape(-1, 3)]
    across = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    area = np.linalg.norm(across, axis=1)
    if not area.sum():
        return np.empty((0, 3)), np.empty((0, 3)), 0.0
    volume = np.einsum("nc,nc->", p[:, 0] - p.mean((0, 1)), across) / 6
    out = across / np.maximum(area, 1e-12)[:, None] * (-1 if volume < 0 else 1)  # a shape may be mirrored, or inside out
    thick, area = 4 * abs(volume) / area.sum(), np.where(out[:, 2] > -0.3, area, 0.0)
    if not area.sum():
        return np.empty((0, 3)), np.empty((0, 3)), 0.0
    rng = np.random.default_rng(0)
    f, b = rng.choice(len(area), POINTS, p=area / area.sum()), rng.random((POINTS, 2))
    b = np.where(b.sum(1, keepdims=True) > 1, 1 - b, b)
    return p[f, 0] + (p[f, 1] - p[f, 0]) * b[:, :1] + (p[f, 2] - p[f, 0]) * b[:, 1:], out[f], thick


def _shows(models: list, obj) -> bool:
    whole, top = _shares(models, obj)
    return whole >= PART or top >= TOP


def _shares(models: list, obj) -> tuple[float, float]:
    """How much of what can be seen of ``obj``, and of its top, the surface of one of the ``models`` is, for :func:`_shows`: whether it is that of
    ``obj``. Not its top alone, nor its sides alone: a model may lack either, and the sides of a proxy are upright where those of a wall lean.

    What was dug away is not shown, though the model has what was round it: the sides of a pit lie on those of its fill but look the other way,
    or, near the top of the fill, up and inwards where they narrow going down; the ground round its mouth is beside its top and not on it, and what was under a floor is lower than its top by the whole of the floor."""
    points, out, thick = _points(obj)
    if not len(points):
        return 0.0, 0.0
    near, reach = np.zeros(len(points), bool), min(NEAR, thick / 3)
    for model in models:
        there, turn = model.matrix_world, model.matrix_world.to_3x3().inverted_safe().transposed()
        into = there.inverted()
        for k in np.flatnonzero(~near):
            p, way = Vector(points[k]), Vector(out[k])
            found, at, normal, _face = model.closest_point_on_mesh(into @ p, distance=reach)
            if found:
                normal, off = (turn @ normal).normalized(), there @ at - p
                near[k] = off.length <= reach and normal.dot(way) > AGREE and (off - normal * off.dot(normal)).length <= BESIDE
    top = out[:, 2] > 0.5
    return float(near.mean()), float(near[top].mean()) if top.any() else 0.0


def models(scene) -> list:
    """The photographic model, as far as it is seen."""
    layer = bpy.context.view_layer
    return [o for o in scene.objects if o.get("ppg_kind") == "survey" and o.type == "MESH" and o.visible_get(view_layer=layer) and _photographic(o)]


def proxies(scene, on: bool, signature, spare) -> None:
    """The proxies of the units that the model shows hidden while ``on``, as the user had them when it is not. ``signature(obj)``: its shape;
    ``spare(obj)``: one that is never hidden."""
    if on:
        bpy.context.view_layer.update()  # what has just come in is not in its place yet
    shown = models(scene) if on else []
    place = tuple((o.name_full, str(o.get("ppg_sha1")), tuple(map(tuple, o.matrix_world))) for o in shown)
    if place not in _SHOWN:
        _SHOWN.clear()
        _SHOWN[place] = {}
    known = _SHOWN[place]
    for o in [o for o in scene.objects if o.type == "MESH" and (HID in o or o.get("ppg_kind") == "proxy")]:
        if not on:
            _leave(o)
            continue
        away = False
        if shown and not spare(o):
            key = signature(o), tuple(map(tuple, o.matrix_world))
            if key not in known:
                known[key] = _shows(shown, o)
            away = known[key]
        _keep(scene, o, away, any(not m.hide_render for m in shown))


# -- the light of a day ------------------------------------------------------------------------------------------------------------

def _of_blender(obj) -> bool:
    """Whether a light is the one every new file has, as it was."""
    d = obj.data
    return (d.type == "POINT" and abs(d.energy - 1000) < 0.01 and min(d.color) > 0.999 and d.animation_data is None and obj.animation_data is None
            and abs(d.shadow_soft_size - 0.1) < 1e-3 and d.use_shadow
            and (obj.matrix_world.translation - Vector((4.07625, 1.00545, 5.90386))).length < 1e-3)


def _plain(world) -> bool:
    """Whether a world is the one every new file has, as it was, or none."""
    if world is None:
        return True
    if world.library is not None or world.animation_data is not None:
        return False
    if world.node_tree is None or not world.use_nodes:
        return max(abs(c - 0.0509) for c in world.color) < 0.002
    nodes = {n.type: n for n in world.node_tree.nodes}
    back = nodes.get("BACKGROUND")
    return (len(world.node_tree.nodes) == 2 and back is not None and "OUTPUT_WORLD" in nodes and not any(i.is_linked for i in back.inputs)
            and max(abs(c - 0.0509) for c in back.inputs[0].default_value[:3]) < 0.002 and abs(back.inputs[1].default_value - 1) < 1e-6)


def _sky():
    """A sky as it is seen, pale at the horizon; what it lights is lit in white, or the remains would turn blue."""
    world = bpy.data.worlds.new("PPG Cielo")
    world[OURS] = True
    world.use_nodes = True
    tree = world.node_tree
    tree.nodes.clear()
    new, link = tree.nodes.new, tree.links.new
    out, mix, path, light, seen = (new(f"ShaderNode{n}") for n in ("OutputWorld", "MixShader", "LightPath", "Background", "Background"))
    where, apart, ramp = (new(f"ShaderNode{n}") for n in ("TexCoord", "SeparateXYZ", "ValToRGB"))
    light.inputs[0].default_value, light.inputs[1].default_value = (1, 1, 1, 1), SKY
    ramp.color_ramp.elements[0].color, ramp.color_ramp.elements[1].color = (0.42, 0.63, 0.92, 1), (0.09, 0.26, 0.68, 1)
    ramp.color_ramp.elements[1].position = 0.7
    for a, b in ((where.outputs["Generated"], apart.inputs[0]), (apart.outputs[2], ramp.inputs[0]), (ramp.outputs[0], seen.inputs[0]),
                 (path.outputs["Is Camera Ray"], mix.inputs[0]), (light.outputs[0], mix.inputs[1]), (seen.outputs[0], mix.inputs[2]), (mix.outputs[0], out.inputs[0])):
        link(a, b)
    return world


def _take_away(scene) -> None:
    """The sun and the sky made here; the world of the scene is the one it had, unless the user has put another. A scene copied from this one
    meanwhile may have the same sun, and keeps it until it is looked at."""
    for o in [o for o in scene.objects if o.type == "LIGHT" and o.get(OURS)]:
        data = o.data
        if len(o.users_scene) > 1 and scene.collection.objects.get(o.name) is o:
            scene.collection.objects.unlink(o)
            continue
        bpy.data.objects.remove(o)
        if not data.users:
            bpy.data.lights.remove(data)
    ours = scene.world if scene.world is not None and scene.world.get(OURS) else None
    if ours is not None:
        was = scene.get(WORLD)
        scene.world = was if isinstance(was, bpy.types.World) else None
    if WORLD in scene:
        del scene[WORLD]
    for w in [w for w in bpy.data.worlds if w.get(OURS) and not w.users]:
        bpy.data.worlds.remove(w)


def _put(scene) -> None:
    if scene.world is not None:
        scene[WORLD] = scene.world
    scene.world = _sky()
    data = bpy.data.lights.new("PPG Sole", "SUN")
    data.energy, data.angle = SUN, SOFT
    sun = bpy.data.objects.new("PPG Sole", data)
    sun[OURS] = data[OURS] = True
    sun.rotation_euler = Vector(FROM).to_track_quat("Z", "Y").to_euler()
    sun.location = (0.0, 0.0, 20.0)
    scene.collection.objects.link(sun)
    scene[DAY] = "on"


def daylight(scene, on: bool) -> None:
    """The light of a day while ``on``, when the scene has no light and no world of the user's. A sun the user takes away is not put again."""
    lights = [o for o in scene.objects if o.type == "LIGHT" and not o.get(OURS)]
    lamps, there = [o for o in lights if HID in o or _of_blender(o)], scene.get(DAY)
    lit = len(lamps) < len(lights) or any(not _of_blender(o) for o in lamps)
    if there == "on" and not (scene.world is not None and scene.world.get(OURS)):  # the user has put another, or none
        _take_away(scene)
        there = scene[DAY] = "left"
    if on and there is None and not lit and _plain(scene.world):
        _put(scene)
    elif there == "on" and (lit or not on):
        _take_away(scene)
        del scene[DAY]
    elif there == "left" and not on:
        del scene[DAY]
    for o in lamps:
        if scene.get(DAY) == "on":
            _keep(scene, o, True)
        else:
            _leave(o)
    for v in scene.view_layers if not on else ():
        if HID in v:
            del v[HID]

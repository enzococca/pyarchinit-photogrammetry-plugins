"""The two looks of the reconstructions in Blender: *Ipotesi*, as they were made, and *Realistico*.

The live link (``blender_live.py``) calls :func:`put` with what the manifest says under ``looks``: which of the two is on, what
each hypothesis is made of - a tile of the preserved masonry, with its scale, or a material of :data:`PALETTE` - and its colour.

* The materials, ``PPG aspetto ...``, are made here, never by the assistant. They go on the *object* (the slot is linked to it):
  the mesh keeps its own, which are seen again as they were when the look is taken off. A slot with a material of the user's is
  left alone.
* Where the picture lies is worked out for each shape (:mod:`look_map`, beside this file) and written on its mesh in attributes of
  its own, ``ppg_look_*``: no UV map, no normal and no vertex changes, so that the mesh that goes back to the program is the same.
  What changes the shape has it worked out again at the next look of the live link. Where there are none (a curve, a text) the
  picture is projected from three sides.
* The materials of the palette are tinted towards the colour of their hypothesis; the masonry keeps the hue of the remains.
* Only a change of look is a step of undo: undone with Ctrl+Z, it stays undone until the program asks for another.

Only bpy, numpy and the Python of Blender.
"""
from __future__ import annotations

import hashlib
import json
import os

import blender_edge
import bpy
import look_map
import numpy as np

VERSION = 6  # of the materials and of the maps: another one makes them again
PREFIX = "PPG aspetto "
LOOK = "ppg_look"  # on a material: it is one of these, and which
MAP, SEAM, NORMAL, WIDE = "ppg_look_map", "ppg_look_seam", "ppg_look_normal", "ppg_look_wide"  # attributes of the corners
KEY, ADDED = "ppg_look_key", "ppg_look_slot"  # on a mesh: what the map was made of; the slot was added here
WAS = "ppg_look_was_"  # on an object: the material a slot of its own had
SLOTS = "ppg_look_slots"  # on an object: the materials its mesh had in the slots when that was written
TINT = "ppg_tint"  # on an object: the colour of the hypothesis, linear
ASPECT = "ppg_aspect"  # on the scene: what was put on last
REALISTIC = "realistic"
STRENGTH = 0.12  # of the tint
PALE = (0.85, 1.4)  # the masonry of a hypothesis: how much of its saturation, how much lighter
LINE = 0.025  # metres: the line of detachment (on by default, recon_aspect.APART)
LIT = 0.15  # how light, at least, what takes all of it
MASONRY = "masonry"


# -- colours and nodes -------------------------------------------------------------------------------------------------------------

def linear(colour) -> tuple[float, float, float]:
    """A colour written ``#rrggbb`` as the materials want it."""
    text = str(colour or "").lstrip("#")
    try:
        rgb = [int(text[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    except ValueError:
        rgb = [0.8, 0.5, 0.2]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)


class _Nodes:
    """Nodes of a material written as expressions: every call returns the socket with the result."""

    def __init__(self, material):
        material.use_nodes = True
        self.tree = material.node_tree
        self.tree.nodes.clear()
        self.count = 0

    def node(self, kind: str, inputs=(), **props):
        n = self.tree.nodes.new(kind)
        n.location = (180 * (self.count % 12) - 2200, -220 * (self.count // 12))
        self.count += 1
        for k, v in props.items():
            setattr(n, k, v)
        for k, v in dict(inputs).items():
            if v is not None:
                self.put(n.inputs[k], v)
        return n

    def put(self, socket, value) -> None:
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, socket)
        elif isinstance(value, tuple) and len(value) == 3 and socket.type == "RGBA":
            socket.default_value = (*value, 1.0)
        else:
            socket.default_value = value

    def math(self, how: str, a, b=None, c=None, clamp: bool = False):
        return self.node("ShaderNodeMath", {0: a, 1: b, 2: c}, operation=how, use_clamp=clamp).outputs[0]

    def vector(self, how: str, a, b=None):
        return self.node("ShaderNodeVectorMath", {0: a, 1: b}, operation=how).outputs["Value" if how in ("DOT_PRODUCT", "LENGTH") else "Vector"]

    def mix(self, share, a, b, how: str = "MIX"):
        """Colours."""
        return self.node("ShaderNodeMix", {0: share, 6: a, 7: b}, data_type="RGBA", blend_type=how).outputs[2]

    def between(self, share, a, b):
        """Numbers."""
        return self.node("ShaderNodeMix", {0: share, 2: a, 3: b}, data_type="FLOAT").outputs[0]

    def either(self, share, a, b):
        """Vectors."""
        return self.node("ShaderNodeMix", {0: share, 4: a, 5: b}, data_type="VECTOR").outputs[1]

    def ease(self, x, low: float, high: float, start: float = 0.0, end: float = 1.0):
        """From ``start`` to ``end`` while ``x`` goes from ``low`` to ``high``, gently."""
        return self.node("ShaderNodeMapRange", {0: x, 1: low, 2: high, 3: start, 4: end}, interpolation_type="SMOOTHSTEP").outputs[0]

    def noise(self, at, scale: float, detail: float = 3.0, rough: float = 0.5, bend: float = 0.0):
        n = self.node("ShaderNodeTexNoise", {"Vector": at, "Scale": scale, "Detail": detail, "Roughness": rough, "Distortion": bend})
        return n.outputs[0]

    def cells(self, at, scale: float, feature: str = "F1", what: str = "Distance"):
        return self.node("ShaderNodeTexVoronoi", {"Vector": at, "Scale": scale}, feature=feature).outputs[what]

    def ramp(self, x, *stops):
        n = self.node("ShaderNodeValToRGB", {0: x})
        band = n.color_ramp.elements
        while len(band) < len(stops):
            band.new(0.5)
        for e, (at, colour) in zip(band, stops):
            e.position, e.color = at, (*colour, 1.0)
        return n.outputs[0]

    def apart(self, v):
        return self.node("ShaderNodeSeparateXYZ", {0: v}).outputs

    def join(self, x, y, z=0.0):
        return self.node("ShaderNodeCombineXYZ", {0: x, 1: y, 2: z}).outputs[0]

    def said(self, name: str, what: str = "GEOMETRY", out: str = "Vector"):
        return self.node("ShaderNodeAttribute", attribute_type=what, attribute_name=name).outputs[out]


def _normal(n: _Nodes):
    """The rounded normal worked out for the mesh, as long as it agrees with the face that is seen (a mirrored copy does not)."""
    own, seen = n.said(NORMAL), n.node("ShaderNodeNewGeometry").outputs
    facing = n.math("SUBTRACT", 1.0, n.math("MULTIPLY", seen["Backfacing"], 2.0))
    own = n.vector("SCALE", own)
    own.node.inputs["Scale"].default_value = 1.0
    n.put(own.node.inputs["Scale"], facing)
    return n.either(n.math("GREATER_THAN", n.vector("DOT_PRODUCT", own, seen["True Normal"]), 0.8), seen["Normal"], own)


def _finish(n: _Nodes, colour, height, depth: float, strength: float, rough=0.9, muted: bool = False, tint: bool = True, shine: float = 0.25, **more):
    if muted:
        grey = n.node("ShaderNodeHueSaturation", {"Saturation": 0.35, "Value": 1.0, "Color": colour}).outputs[0]
        colour = n.mix(0.35, grey, (0.55, 0.55, 0.52))
    if tint:
        # as light as what it colours, up to its own: the joints stay dark, or the stones would look painted
        light = n.math("MULTIPLY", n.node("ShaderNodeRGBToBW", {"Color": colour}).outputs[0], 1 / LIT, clamp=True)
        hue = n.said(TINT, "OBJECT", "Color")
        colour = n.mix(STRENGTH, colour, n.mix(1.0, hue, n.join(light, light, light), "MULTIPLY"))
    bump = n.node("ShaderNodeBump", {"Strength": strength, "Distance": depth, "Height": height, "Normal": _normal(n)})
    shader = n.node("ShaderNodeBsdfPrincipled", {"Base Color": colour, "Roughness": rough, "Specular IOR Level": shine, "Normal": bump.outputs[0], **more})
    out = n.node("ShaderNodeOutputMaterial")
    n.tree.links.new(shader.outputs[0], out.inputs["Surface"])


def _place(n: _Nodes):
    """Where a point is, in metres, also on what has no map: ``(position, whether there is a map)``."""
    flag = n.apart(n.said(SEAM))[2]
    return n.either(flag, n.node("ShaderNodeTexCoord").outputs["Object"], n.said(MAP)), flag


# -- the masonry -------------------------------------------------------------------------------------------------------------------

BAND = 1.0  # metres: on how much of its height a band of a wall that leans is seen, or the nearest number of courses
EDGE = 0.7  # metres over which a wall that closes on itself changes over


def _edged(n: _Nodes, colour):
    """``colour`` with the line of detachment, from the picture of ``blender_edge.py``."""
    at, part = n.apart(n.said(blender_edge.AT)), n.apart(n.said(blender_edge.IN))
    inside = 1.0
    for x in (at[0], at[1]):
        inside = n.math("MULTIPLY", inside, n.math("MULTIPLY", n.math("GREATER_THAN", x, 0.0), n.math("LESS_THAN", x, 1.0)))
    spot = n.join(n.math("MULTIPLY_ADD", at[0], at[2], part[0]), n.math("MULTIPLY_ADD", at[1], part[2], part[1]))
    far = n.apart(n.node("ShaderNodeTexImage", {"Vector": spot}, image=blender_edge.picture(), interpolation="Linear", extension="EXTEND").outputs[0])[0]
    inside = n.math("MULTIPLY", inside, n.math("GREATER_THAN", at[2], 0.0))
    line = n.math("MULTIPLY", inside, n.ease(far, (LINE - 0.004) / blender_edge.REACH, (LINE + 0.004) / blender_edge.REACH, 1.0, 0.0))
    return n.mix(line, colour, n.mix(1.0, colour, (0.22, 0.21, 0.20), "MULTIPLY"))


def _masonry(n: _Nodes, look: dict, base: str, muted: bool) -> None:
    """The tile, laid twice: the second time moved by whole courses, in large patches, so that the same stone does not come
    back at every width of the tile, and where a wall closes on itself. One gives way to the other along the joints."""
    wide, tall = float(look["width_m"]), float(look["height_m"])
    course = look.get("course_m")
    up = round(0.47 * tall / course) * course if course else 0.47 * tall
    picture = _image(os.path.join(base, look["file"]))
    relief = _image(os.path.join(base, look["height"]), data=True)
    at, flags = n.said(MAP), n.apart(n.said(SEAM))
    along, way, there = flags[0], flags[1], flags[2]
    closes = n.math("GREATER_THAN", way, 0.0)
    near = n.math("MULTIPLY", closes, n.math("LESS_THAN", along, EDGE))
    # a wall that leans in is narrower at the top: it is laid in bands, each with its stones as wide as they are at its middle; the
    # bands of the second time are half a band higher, so that either is seen where the other is cut
    taper = n.apart(n.said(WIDE))
    leans = n.math("GREATER_THAN", n.math("ABSOLUTE", taper[1]), 1e-6)
    band = 2 * (max(1, round(BAND / course)) * course if course else BAND)
    rough = n.math("SUBTRACT", n.noise(n.vector("MULTIPLY", at, (1.0, 0.0, 0.0)), 2.2, 2.0), 0.5)
    height = n.math("DIVIDE", n.math("SUBTRACT", n.math("MULTIPLY_ADD", rough, 0.5, n.apart(at)[1]), float(look.get("joint_m") or 0.0)), band)

    def wider(half):
        """How much wider than in the map the stones are, bands moved up by ``half``."""
        middle = n.math("ADD", n.math("FLOOR", n.math("SUBTRACT", height, half)), n.math("ADD", half, 0.5))
        return n.math("MULTIPLY_ADD", taper[1], n.math("MULTIPLY_ADD", middle, band, float(look.get("joint_m") or 0.0)), taper[0])

    one = wider(0.0)
    two = wider(n.math("MULTIPLY", 0.5, n.math("SUBTRACT", 1.0, near)))  # where it closes the second goes on with the first
    flat, at = at, n.vector("ADD", at, n.join(n.math("MULTIPLY", along, one), 0.0))
    across = n.between(near, 0.43 * wide, n.math("MULTIPLY_ADD", way, one, way))
    other = n.vector("ADD", flat, n.join(n.math("MULTIPLY_ADD", along, two, across), n.between(near, up, 0.0)))

    def lay(image, where, box: bool = False):
        spot = n.vector("DIVIDE", where, (wide, wide if box else tall, tall if box else 1.0))
        extra = {"projection": "BOX", "projection_blend": 0.2} if box else {}
        return n.node("ShaderNodeTexImage", {"Vector": spot}, image=image, interpolation="Linear", extension="REPEAT", **extra).outputs[0]

    # the patches fade out before the seam of a closed wall
    ends = n.math("MULTIPLY", n.ease(along, EDGE, 2 * EDGE), n.ease(n.math("SUBTRACT", way, along), 0.0, EDGE))
    patch = n.ease(n.noise(n.vector("MULTIPLY", flat, (1.0, 1.3, 1.0)), 0.28, 1.0), 0.42, 0.58)
    wave = n.math("ABSOLUTE", n.math("MULTIPLY_ADD", n.math("FRACT", height), 2.0, -1.0))  # 0 in the middle of a band, 1 at its ends
    patch = n.between(leans, patch, n.ease(wave, 0.35, 0.65))
    patch = n.math("MULTIPLY", patch, n.between(closes, 1.0, ends))
    share = n.between(near, patch, n.ease(along, 0.0, EDGE, 1.0, 0.0))
    first, second = lay(relief, at), lay(relief, other)
    over = n.math("MULTIPLY_ADD", n.math("SUBTRACT", second, first), 1.4, n.math("MULTIPLY_ADD", share, 4.4, -1.7), clamp=True)
    colour, height = n.mix(over, lay(picture, at), lay(picture, other)), n.between(over, first, second)
    position = n.node("ShaderNodeTexCoord").outputs["Object"]
    moved = n.vector("ADD", position, n.vector("MULTIPLY", n.node("ShaderNodeObjectInfo").outputs["Random"], (wide, wide, 0.0)))
    colour = n.mix(there, lay(picture, moved, True), colour)
    height = n.between(there, lay(relief, moved, True), height)
    worn = n.noise(n.either(there, position, flat), 0.5, 4.0)
    colour = n.mix(1.0, colour, n.ramp(worn, (0.3, (0.82, 0.81, 0.80)), (0.7, (1.0, 1.0, 1.0))), "MULTIPLY")
    # a tone paler than the photographs of the remains, as a restorer does: what is added is told from what was found
    pale = look.get("pale") or PALE
    colour = n.node("ShaderNodeHueSaturation", {"Saturation": pale[0], "Value": pale[1], "Color": colour}).outputs[0]
    if look.get("edge"):
        colour = _edged(n, colour)
    _finish(n, colour, height, 0.025, 0.7, 0.92, muted, tint=False, shine=0.15)  # the hue stays that of the remains


# -- the palette -------------------------------------------------------------------------------------------------------------------

def _plaster(n: _Nodes, muted: bool) -> None:
    at, _ = _place(n)
    x, y, z = n.apart(at)
    broad, fine = n.noise(at, 0.7, 5.0, 0.6, 0.4), n.noise(at, 45.0, 3.0, 0.7)
    trowel = n.noise(n.vector("MULTIPLY", at, (1.0, 1.0, 1.6)), 4.0, 2.0, 0.5, 0.8)
    runs = n.noise(n.join(x, y, n.math("MULTIPLY", z, 0.08)), 5.0, 4.0, 0.6)
    colour = n.ramp(broad, (0.28, linear("#b9a888")), (0.5, linear("#d8cbb0")), (0.72, linear("#e6dcc6")))
    colour = n.mix(n.ease(runs, 0.52, 0.78, 0.0, 0.35), colour, linear("#a08c6b"))
    bend = n.join(n.noise(at, 6.0, 4.0), n.noise(n.vector("ADD", at, (7.0, 3.0, 5.0)), 6.0, 4.0), n.noise(n.vector("ADD", at, (2.0, 9.0, 4.0)), 6.0, 4.0))
    crack = n.cells(n.vector("ADD", at, n.vector("MULTIPLY", bend, (0.16, 0.16, 0.16))), 1.1, "DISTANCE_TO_EDGE")
    crack = n.math("MULTIPLY", n.ease(crack, 0.0, 0.006, 1.0, 0.0), n.ease(n.noise(at, 0.5, 2.0), 0.5, 0.6))
    colour = n.mix(n.math("MULTIPLY", crack, 0.55), colour, linear("#5e503c"))
    colour = n.mix(1.0, colour, n.ramp(fine, (0.2, (0.86, 0.86, 0.86)), (0.8, (1.0, 1.0, 1.0))), "MULTIPLY")
    height = n.math("ADD", n.math("MULTIPLY", trowel, 0.7), n.math("MULTIPLY", fine, 0.12))
    _finish(n, colour, n.math("SUBTRACT", height, n.math("MULTIPLY", crack, 0.4)), 0.02, 0.6, 0.9, muted)


def _earth(n: _Nodes, muted: bool) -> None:
    """Sun-dried bricks under a worn coat of mud with straw."""
    at, flag = _place(n)
    broad, fine = n.noise(at, 0.9, 6.0, 0.65, 0.5), n.noise(at, 60.0, 3.0, 0.75)
    lumps = n.noise(at, 9.0, 4.0, 0.6)
    straw = n.noise(n.vector("MULTIPLY", n.vector("ADD", at, n.join(lumps, broad, lumps)), (9.0, 9.0, 70.0)), 1.0, 1.0)
    straw = n.math("MULTIPLY", n.ease(straw, 0.70, 0.76), 0.6)
    colour = n.ramp(broad, (0.25, linear("#7d5f3f")), (0.5, linear("#a5835a")), (0.75, linear("#bd9d72")))
    colour = n.mix(1.0, colour, n.ramp(lumps, (0.3, (0.78, 0.77, 0.75)), (0.7, (1.0, 1.0, 1.0))), "MULTIPLY")
    worn = n.noise(at, 7.0, 3.0, 0.6)  # no brick is straight once the rain has been on it
    x, y, z = n.apart(n.vector("ADD", at, n.vector("MULTIPLY", n.join(worn, 0.0, n.noise(n.vector("ADD", at, (3.0, 8.0, 5.0)), 6.0, 3.0, 0.6)), (0.07, 0.0, 0.05))))
    bricks = n.node("ShaderNodeTexBrick", {"Vector": n.join(n.math("ADD", x, y), z), "Scale": 1.0, "Mortar Size": 0.02, "Mortar Smooth": 1.0,
                                           "Brick Width": 0.40, "Row Height": 0.12, "Color1": (0.74, 0.72, 0.70), "Color2": (1.0, 1.0, 1.0),
                                           "Mortar": (0.66, 0.64, 0.61)})
    bare = n.ease(n.noise(at, 1.3, 6.0, 0.65), 0.54, 0.575)
    colour = n.mix(bare, colour, n.mix(1.0, colour, bricks.outputs[0], "MULTIPLY"))
    colour = n.mix(straw, colour, linear("#d3b982"))
    height = n.math("ADD", n.math("MULTIPLY", lumps, 0.7), n.math("MULTIPLY", fine, 0.15))
    height = n.math("SUBTRACT", height, n.math("MULTIPLY", n.math("MULTIPLY_ADD", bricks.outputs[1], 0.6, 0.5), bare))  # the coat has fallen there
    _finish(n, colour, height, 0.03, 0.8, 0.95, muted, shine=0.1)


def _wood(n: _Nodes, muted: bool) -> None:
    """Its grain goes the way of the piece (:func:`look_map.grain`)."""
    at, _ = _place(n)
    wander = n.noise(n.vector("MULTIPLY", at, (0.6, 3.0, 3.0)), 1.0, 2.0)
    bent = n.vector("ADD", at, n.vector("MULTIPLY", n.join(0.0, wander, wander), (0.0, 0.12, 0.12)))
    rings = n.noise(n.vector("MULTIPLY", bent, (0.5, 22.0, 22.0)), 1.0, 3.0, 0.6)
    pores = n.noise(n.vector("MULTIPLY", bent, (5.0, 160.0, 160.0)), 1.0, 2.0, 0.6)
    broad = n.noise(at, 1.1, 3.0)
    split = n.ease(n.noise(n.vector("MULTIPLY", bent, (0.7, 55.0, 55.0)), 1.0, 2.0), 0.68, 0.74)
    colour = n.ramp(rings, (0.3, linear("#4f3822")), (0.5, linear("#7a5a38")), (0.7, linear("#9a7750")))
    colour = n.mix(n.ease(broad, 0.4, 0.7, 0.0, 0.5), colour, linear("#8d8069"))
    colour = n.mix(1.0, colour, n.ramp(pores, (0.3, (0.7, 0.7, 0.7)), (0.6, (1.0, 1.0, 1.0))), "MULTIPLY")
    colour = n.mix(n.math("MULTIPLY", split, 0.6), colour, linear("#2c1e12"))
    height = n.math("SUBTRACT", n.math("ADD", rings, n.math("MULTIPLY", pores, 0.3)), split)
    _finish(n, colour, height, 0.012, 0.8, 0.8, muted)


def _palm(n: _Nodes, muted: bool) -> None:
    """Dry palm leaves in layers, hanging the way the surface goes down."""
    at, _ = _place(n)
    x, y, z = n.apart(at)
    sway = n.noise(at, 1.8, 2.0)
    x = n.math("MULTIPLY_ADD", sway, 0.25, x)
    ragged = n.math("MULTIPLY_ADD", n.noise(n.join(n.math("MULTIPLY", x, 30.0), 0.0), 1.0, 2.0), 0.16, y)
    layer = n.math("MULTIPLY", ragged, 1 / 0.28)
    row = n.math("FLOOR", layer)
    down = n.math("SUBTRACT", layer, row)
    blades = n.noise(n.join(n.math("MULTIPLY", n.math("MULTIPLY_ADD", row, 7.3, x), 70.0), n.math("MULTIPLY", y, 1.4), row), 1.0, 2.0, 0.6)
    tone = n.noise(n.join(n.math("MULTIPLY", n.math("MULTIPLY_ADD", row, 3.1, x), 9.0), n.math("MULTIPLY", y, 0.9), row), 1.0, 2.0)
    colour = n.ramp(tone, (0.3, linear("#6d6238")), (0.48, linear("#9a8550")), (0.66, linear("#c2a871")))
    colour = n.mix(1.0, colour, n.ramp(blades, (0.32, (0.28, 0.27, 0.24)), (0.55, (1.0, 1.0, 1.0))), "MULTIPLY")
    colour = n.mix(1.0, colour, n.ramp(down, (0.0, (1.0, 1.0, 1.0)), (0.72, (0.92, 0.92, 0.92)), (1.0, (0.35, 0.34, 0.32))), "MULTIPLY")
    height = n.math("ADD", n.math("MULTIPLY", blades, 0.5), n.math("SUBTRACT", 1.0, down))
    _finish(n, colour, height, 0.035, 0.9, 0.8, muted)


def _ground(n: _Nodes, muted: bool) -> None:
    at, _ = _place(n)
    broad, mid, fine = n.noise(at, 0.35, 6.0, 0.6, 0.6), n.noise(at, 3.5, 5.0, 0.65), n.noise(at, 50.0, 4.0, 0.75)
    colour = n.ramp(broad, (0.3, linear("#8a7153")), (0.5, linear("#a98e69")), (0.7, linear("#c0a880")))
    colour = n.mix(1.0, colour, n.ramp(mid, (0.3, (0.78, 0.77, 0.75)), (0.7, (1.0, 1.0, 1.0))), "MULTIPLY")
    warp = n.vector("ADD", at, n.vector("MULTIPLY", n.join(fine, mid, fine), (0.02, 0.02, 0.02)))
    stone = n.cells(warp, 16.0)
    some = n.cells(warp, 16.0, what="Color")
    one = n.apart(some)
    here = n.math("MULTIPLY", n.ease(stone, 0.20, 0.34, 1.0, 0.0), n.math("GREATER_THAN", n.math("MULTIPLY_ADD", mid, 0.5, one[0]), 1.02))
    colour = n.mix(here, colour, n.mix(one[1], linear("#8f8068"), linear("#c9bda4")))
    colour = n.mix(1.0, colour, n.ramp(fine, (0.25, (0.72, 0.72, 0.72)), (0.7, (1.0, 1.0, 1.0))), "MULTIPLY")
    height = n.math("ADD", n.math("MULTIPLY", mid, 0.8), n.math("ADD", n.math("MULTIPLY", fine, 0.2), n.math("MULTIPLY", here, 0.5)))
    _finish(n, colour, height, 0.04, 0.8, 0.96, muted, shine=0.1)


def _water(n: _Nodes, muted: bool) -> None:
    at, _ = _place(n)
    swell, ripple = n.noise(at, 1.6, 2.0, 0.5, 0.6), n.noise(n.vector("MULTIPLY", at, (1.0, 1.7, 1.0)), 9.0, 3.0, 0.55, 0.8)
    deep = n.noise(at, 0.25, 3.0)
    colour = n.ramp(deep, (0.3, linear("#1f4340")), (0.7, linear("#3f6a5c")))
    height = n.math("ADD", swell, n.math("MULTIPLY", ripple, 0.35))
    _finish(n, colour, height, 0.03, 0.35, 0.06, muted, shine=0.5, IOR=1.33)


PALETTE = {"plaster": _plaster, "earth": _earth, "wood": _wood, "palm": _palm, "ground": _ground, "water": _water}
SHOWN = {"plaster": "#d8cbb0", "earth": "#a5835a", "wood": "#7a5a38", "palm": "#9a8550", "ground": "#a98e69", "water": "#2d544c", MASONRY: "#a08a6c"}


def _from_here(image) -> None:
    """The picture named from the folder of the .blend, once that is saved: where the project is stays out of it."""
    if bpy.data.filepath and not image.filepath.startswith("//") and image.library is None:
        try:
            image.filepath = bpy.path.relpath(image.filepath)
        except ValueError:  # another disk, on Windows
            pass


def _image(path: str, data: bool = False):
    image = bpy.data.images.load(path, check_existing=True)
    if not min(image.size):  # what opens is not always a picture
        if not image.users:
            bpy.data.images.remove(image)
        raise ValueError(f"{os.path.basename(path)} is no picture")
    _from_here(image)
    if data and image.colorspace_settings.name != "Non-Color":
        image.colorspace_settings.name = "Non-Color"
    image["ppg"] = True
    return image


def missing(look: dict, base: str) -> str:
    """Why a look cannot be made: "" when it can."""
    if look.get("kind") != MASONRY:
        return "" if look.get("kind") in PALETTE else f"unknown look {look.get('kind')!r}"
    for key in ("file", "height"):
        if not look.get(key) or not os.path.isfile(os.path.join(base, look[key])):
            return f"the file {os.path.basename(str(look.get(key) or '')) or key} is missing"
    try:
        if not (float(look["width_m"]) > 0 and float(look["height_m"]) > 0):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return "its scale is not known"
    return ""


def material(look: dict, base: str, muted: bool = False):
    """The material of a look; the one that is there already when it is of the same look."""
    said = {k: look.get(k) for k in ("kind", "file", "width_m", "height_m", "course_m", "pale", "edge") if k in look or k not in ("pale", "edge")}
    where = os.path.abspath(base) if look["kind"] == MASONRY else ""
    key = hashlib.sha1(json.dumps([VERSION, STRENGTH, muted, where, said], sort_keys=True).encode()).hexdigest()[:16]
    found = next((m for m in bpy.data.materials if m.get(LOOK) == key and m.library is None), None)
    if found is not None:
        return found
    made = bpy.data.materials.new(PREFIX + str(look.get("name") or look["kind"]) + (" (tenue)" if muted else ""))
    try:
        if look["kind"] == MASONRY:
            _masonry(_Nodes(made), look, base, muted)
        else:
            PALETTE[look["kind"]](_Nodes(made), muted)
    except Exception:
        bpy.data.materials.remove(made)
        raise
    made.diffuse_color = (*linear(SHOWN[look["kind"]]), 1.0)
    made[LOOK] = key
    if look.get("edge"):
        made[blender_edge.MARK] = True
    return made


def is_look(mat) -> bool:
    return mat is not None and mat.get(LOOK) is not None


def replaceable(mat) -> bool:
    """Whether a look may take the place of a material: none, one of the link, one the assistant made - not one of the user's."""
    return mat is None or bool(mat.get("ppg")) or mat.get("ppg_made") == mat.name or is_look(mat)


# -- where it lies -----------------------------------------------------------------------------------------------------------------

def _seed(text: str) -> int:
    return int.from_bytes(hashlib.sha1(text.encode("utf-8")).digest()[:4], "big")


def _write(mesh, name: str, values) -> None:
    layer = mesh.attributes.get(name)
    if layer is not None and (layer.domain != "CORNER" or layer.data_type != "FLOAT_VECTOR"):
        mesh.attributes.remove(layer)
        layer = None
    if layer is None:
        layer = mesh.attributes.new(name, "FLOAT_VECTOR", "CORNER")
    layer.data.foreach_set("vector", np.asarray(values, np.float32).ravel())


NONE = "-"  # after a key: what it stands for has no map
SEEN: dict = {}  # by the name of an object, its shape and place at the last look


def lay(obj, look: dict, signature: str, seed: str) -> bool:
    """The map of ``look`` written on the mesh of ``obj``, when it is not there yet. Whether it was written. One that is being moved
    or changed keeps the map it has until it is found twice the same."""
    mesh = obj.data
    place = [round(v, 5) for row in obj.matrix_world for v in row]
    said = [VERSION, look["kind"], look.get("width_m"), look.get("course_m"), look.get("joint_m"), look.get("level_m"), signature, place, seed]
    key = hashlib.sha1(json.dumps(said).encode()).hexdigest()[:16]
    there, now = mesh.attributes.get(MAP) is not None, (signature, place)
    before, SEEN[obj.name_full] = SEEN.get(obj.name_full, now), now
    if mesh.get(KEY) == key + NONE or (there and mesh.get(KEY) == key):
        return False
    if before != now and mesh.get(KEY):
        return False
    n, faces = len(mesh.vertices), len(mesh.polygons)
    if not faces or faces > look_map.MOST:
        clean(mesh)
        mesh[KEY] = key + NONE
        return False
    co, lv, total = np.empty(n * 3, np.float64), np.empty(len(mesh.loops), np.int32), np.empty(faces, np.int32)
    mesh.vertices.foreach_get("co", co)
    mesh.loops.foreach_get("vertex_index", lv)
    mesh.polygons.foreach_get("loop_total", total)
    m = np.array(obj.matrix_world)
    shape = look_map.Shape(co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3], lv, total, turned=np.linalg.det(m[:3, :3]) < 0)
    flags, wide = np.zeros((len(lv), 3)), np.zeros((len(lv), 2))
    flags[:, 2] = 1.0
    if look["kind"] in (MASONRY, "palm"):
        out = look_map.laid(shape, look, _seed(seed))
        if out is None:
            clean(mesh)
            mesh[KEY] = key + NONE
            return False
        at, flags, wide = out
    elif look["kind"] == "wood":
        at = look_map.grain(shape) + np.random.default_rng(_seed(seed)).uniform(0, 50, 3)
    else:
        at = shape.p
    _write(mesh, MAP, at)
    _write(mesh, SEAM, flags)
    _write(mesh, WIDE, np.column_stack([wide, np.zeros(len(lv))]))
    _write(mesh, NORMAL, look_map.smoothed(shape))
    mesh[KEY] = key
    mesh.update_tag()
    return True


def clean(mesh) -> None:
    for name in (MAP, SEAM, NORMAL, WIDE):
        layer = mesh.attributes.get(name)
        if layer is not None:
            mesh.attributes.remove(layer)
    if KEY in mesh:
        del mesh[KEY]


# -- on the objects and off them ---------------------------------------------------------------------------------------------------

def _editable(obj) -> bool:
    data = obj.data
    return data is not None and hasattr(data, "materials") and obj.library is None and obj.override_library is None and \
        data.library is None and obj.mode != "EDIT"


def _follow(obj) -> list:
    """The materials kept for the slots of ``obj`` (:data:`WAS`) with the slots they are of, when the user took one away, added one or
    moved them meanwhile: a slot has no name, it is known by the material its mesh has in it. What :data:`SLOTS` says of them now:
    of each that material, and whether it was lent by :func:`dress` to an empty one."""
    now = [m.name_full if m is not None else "" for m in obj.data.materials]
    try:
        had = json.loads(obj[SLOTS])
    except (KeyError, TypeError, ValueError):
        return [[name, False] for name in now]
    names = [name for name, _ in had]
    if names == now:
        return had
    where = {}  # of each slot, which it was
    for k, name in enumerate(now):
        before = [i for i, other in enumerate(names) if other == name]
        nth = now[:k].count(name)
        if nth < len(before):
            where[k] = before[nth]
    if len(names) == len(now) and len(where) < len(now):  # only another material in the mesh
        where = {k: k for k in range(len(now))}
    kept = {k: obj[WAS + str(k)] for k in range(len(had)) if WAS + str(k) in obj}
    for k in kept:
        del obj[WAS + str(k)]
    for k, i in where.items():
        if i in kept:
            obj[WAS + str(k)] = kept[i]
    obj[SLOTS] = json.dumps(out := [[name, k in where and had[where[k]][1]] for k, name in enumerate(now)])
    return out


def dress(obj, mat, tint) -> bool | None:
    """``mat`` on the slots of ``obj`` that are not of the user. Whether anything changed; None when all its materials are the user's."""
    changed, slots = False, _follow(obj)
    if not len(obj.material_slots):
        obj.data.materials.append(None)
        obj.data[ADDED] = True
        slots, changed = [["", False]], True
    worn, dressed = False, obj.get(TINT) is not None or any(is_look(s.material) for s in obj.material_slots)
    for k, slot in enumerate(obj.material_slots):
        now = slot.material
        if not replaceable(now):
            continue
        worn = True
        if now == mat and slot.link == "OBJECT":
            continue
        if slot.link == "OBJECT" and not is_look(now):
            if dressed:
                if now is not None:
                    obj.data.materials[k] = now  # the assistant gave it while the look was on
            else:
                obj[WAS + str(k)] = now if now is not None else ""
                if now is not None and obj.data.materials[k] is None and obj.data.users == 1:
                    obj.data.materials[k] = now  # the slot is known by it
                    slots[k] = [now.name_full, True]
        slot.link = "OBJECT"
        slot.material = mat
        changed = True
    if any(k.startswith(WAS) for k in obj.keys()) and obj.get(SLOTS) != (said := json.dumps(slots)):
        obj[SLOTS] = said
    if worn and [round(v, 4) for v in obj.get(TINT) or ()] != [round(v, 4) for v in tint]:
        obj[TINT] = list(tint)
        changed = True
    return changed if worn else None


def undress(obj) -> bool:
    """The slots of ``obj`` as they were before the look. What was put there since by the user stays."""
    changed, slots = False, _follow(obj)
    for k, slot in enumerate(obj.material_slots):
        if slots[k][1]:
            obj.data.materials[k] = None
        if slot.link != "OBJECT" or not is_look(slot.material):
            continue
        was = obj.get(WAS + str(k))
        slot.material = was if isinstance(was, bpy.types.Material) else None
        if was is None:
            slot.link = "DATA"
        changed = True
    if not changed and obj.get(TINT) is None:
        return False
    for key in [k for k in obj.keys() if k in (TINT, SLOTS) or k.startswith(WAS)]:
        del obj[key]
    data = obj.data
    if data.users == 1 or not any(is_look(s.material) for o in bpy.data.objects if o.data == data for s in o.material_slots):
        if data.get(ADDED):
            if len(data.materials) == 1 and data.materials[0] is None:
                data.materials.clear()
            del data[ADDED]
        if hasattr(data, "attributes"):
            clean(data)
    return True


def _drop_unused() -> None:
    for mat in [m for m in bpy.data.materials if is_look(m) and not m.users]:
        images = [n.image for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image is not None] if mat.node_tree else []
        bpy.data.materials.remove(mat)
        for image in {*images}:
            if image.get("ppg") and not image.users:
                bpy.data.images.remove(image)


def wanted(looks: dict, base: str, found, scene, say) -> dict:
    """What each object should wear: ``{object: (look, muted, tint, seed)}``. ``found(record)``: the originals of a hypothesis."""
    out: dict = {}
    realistic, known = looks.get("on") == REALISTIC, looks.get("materials") or {}

    def look_of(key, who):
        look = known.get(key)
        why = missing(look, base) if isinstance(look, dict) else "its look is not in the manifest"
        if why:
            say(f"{who} stays as it is: {why}")
        return None if why else look

    for record in (looks.get("proposals") or []) if realistic else ():
        look = look_of(record.get("look"), record.get("name") or record.get("proposal"))
        if look is None:
            continue
        key, node = record.get("proposal"), record.get("node_id")
        mine = list(found(record).items())
        mine += [(o.name, o) for o in scene.objects if (key and o.get("ppg_proposal") == key) or
                 (node and o.get("ppg_kind") == "proxy" and o.get("ppg_node_id") == node)]
        for name, o in mine:
            out.setdefault(o, (look, False, linear(record.get("color")), f"{key}:{o.get('ppg_original') or name}"))
    for name, key in (looks.get("context") or {}).items():
        o = scene.objects.get(name)
        if o is not None and o.get("illustrative") and o not in out:
            look = look_of(key, name)
            if look is not None:
                out[o] = (look, not realistic, linear("#808080"), name)
    return out


def put(scene, looks: dict, base: str, found, signature, say) -> bool:
    """Every object as ``looks`` says, the others without a look of ours. Whether anything was changed."""
    want, changed, masters = wanted(looks, base, found, scene, say), False, {}
    for o in sorted(scene.objects, key=lambda o: o.name):
        if not _editable(o):
            continue
        if o not in want:
            changed = undress(o) or changed
            continue
        look, muted, tint, seed = want[o]
        try:
            did = dress(o, material(look, base, muted), tint)
            if did is None:
                say(f"{o.name} keeps its own material")
                continue
            changed = did or changed
            if o.type == "MESH" and masters.setdefault(o.data.name_full, o.name) == o.name:  # of those that share a mesh, the first
                lay(o, look, signature(o), seed)
        except Exception as exc:  # noqa: BLE001 - a picture that does not open, a mesh of a kind never seen: the others go on
            say(f"{o.name} stays as it is: {exc}")
            changed = undress(o) or changed
    if changed:
        _drop_unused()
    for image in bpy.data.images:
        if image.get("ppg") and bpy.data.filepath:
            _from_here(image)
    return changed


def told(looks: dict) -> dict:
    """What a change of look is: which of the two is on, and the look of each hypothesis while it shows."""
    on = looks.get("on") == REALISTIC
    return {"on": on, "looks": {r["proposal"]: r.get("look") for r in looks.get("proposals") or [] if r.get("proposal")} if on else {}}


def same(a: dict, b: dict) -> bool:
    """Whether two :func:`told` differ in nothing the user would call a change: a new hypothesis takes its look by itself."""
    if a.get("on") != b.get("on"):
        return False
    mine, theirs = a.get("looks") or {}, b.get("looks") or {}
    return all(mine[k] == theirs[k] for k in mine.keys() & theirs.keys())


def read(scene) -> dict:
    """The :func:`told` the scene was left with."""
    try:
        doc = json.loads(scene.get(ASPECT) or "")
    except (TypeError, ValueError):
        doc = None
    return doc if isinstance(doc, dict) else {"on": False, "looks": {}}


VIEWS = "ppg_views"  # on a screen: its 3D views that were switched to materials here, by their place among its areas


def views(realistic: bool) -> None:
    """The 3D views show materials when the look is put on, those that showed solid shapes; and go back to that after. Which ones is
    written on their screen, and saved with the file: opened again with the look on, *Ipotesi* still puts them back."""
    for window in getattr(bpy.context.window_manager, "windows", []):
        screen = window.screen
        try:
            mine = {int(k) for k in screen.get(VIEWS) or ()}
        except (TypeError, ValueError):
            mine = set()
        before = set(mine)
        for k, area in enumerate(screen.areas):
            if area.type != "VIEW_3D":
                continue
            shading = area.spaces.active.shading
            if realistic and shading.type == "SOLID":
                shading.type = "MATERIAL"
                mine.add(k)
            elif not realistic and k in mine:
                if shading.type == "MATERIAL":
                    shading.type = "SOLID"
                mine.discard(k)
        if not realistic:
            mine.clear()  # of areas that are gone, too
        if mine != before or (not mine and VIEWS in screen):
            if mine:
                screen[VIEWS] = sorted(mine)
            else:
                del screen[VIEWS]

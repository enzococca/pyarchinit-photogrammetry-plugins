"""The thin line of detachment where a hypothesis meets the remains, as a restorer leaves one: part of the *Realistico* look by default
(``recon_aspect.APART`` without "b" leaves it off).

It is drawn by the material. Where the surface of a hypothesis goes through that of the photographic model is worked out here, and how far
from there each place beside it is goes into one picture, ``PPG stacco``; attributes of the mesh, ``ppg_look_edge`` and ``ppg_look_edge_in``, say
where in it each face is. No vertex changes. A hypothesis that stands before the remains without touching them has the line along its lower
rim.

It is looked at each second, so nothing is worked out twice: of a model its tree is kept, of a hypothesis where its line goes, until either
changes; one that is being moved keeps the line it has until it stands still, and many at once are done a few at a time. Only bpy, mathutils
and numpy; run by the live link.
"""
from __future__ import annotations

import hashlib
import json
import struct
import time
import zlib

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

NAME = "PPG stacco"
MARK = "ppg_look_edged"  # on a material: it draws the line
AT, IN = "ppg_look_edge", "ppg_look_edge_in"  # on the corners: where in its part of the picture, 0-1, and that part
KEY = "ppg_look_key"  # on the picture: what it was made of
LINED = "ppg_look_lined"  # on the picture: the hypotheses with a part of it
TEXEL, REACH = 0.008, 0.05  # metres: a pixel of the picture; how far from the line it tells
COARSE = 0.025  # metres: a pixel where the face is long, or the hypotheses are many; the line is still whole
GAP = 0.4  # metres: a lower rim so near to the remains has the line too
WIDE, SIDE = 8192, 8192  # the picture, in pixels, and how high at most
MOST = 20000  # faces of a hypothesis that are gone through: one that follows the head of the remains has many
BUDGET = 0.5  # seconds at each look: the window stands still meanwhile
_LAST: dict = {}  # of each hypothesis, what it was at the look before
_MODELS: dict = {}  # of each model, as long as it is the same: its tree, the corners of its triangles, its vertices
_DONE: dict = {}  # of each hypothesis: what it was, its line, how large a pixel is and its parts of the picture


def picture():
    """The picture, empty until :func:`put` fills it."""
    image = bpy.data.images.get(NAME)
    if image is None:
        image = bpy.data.images.new(NAME, 1, 1, alpha=False, is_data=True)
        _filled(image, np.full((1, 1), 255, np.uint8))
    return image


def _filled(image, pixels: np.ndarray) -> None:
    """``pixels`` in the picture and, in it, in the file of the scene."""
    data = _png(pixels)
    image.pack(data=data, data_len=len(data))
    image.source = "FILE"
    image.reload()


def clean(mesh) -> None:
    for name in (AT, IN):
        layer = mesh.attributes.get(name)
        if layer is not None:
            mesh.attributes.remove(layer)


def _triangles(obj) -> np.ndarray:
    mesh = obj.data
    mesh.calc_loop_triangles()
    v, t = np.empty(3 * len(mesh.vertices)), np.empty(3 * len(mesh.loop_triangles), np.int32)
    mesh.vertices.foreach_get("co", v)
    mesh.loop_triangles.foreach_get("vertices", t)
    return v.reshape(-1, 3)[t.reshape(-1, 3)]


def _moved(p: np.ndarray, m) -> np.ndarray:
    m = np.array(m)
    return p @ m[:3, :3].T + m[:3, 3]


def _cut(tri: np.ndarray, normal: np.ndarray, at: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Where triangles (N, 3, 3) go through planes: two points each, and whether they do."""
    s = np.einsum("nkc,nc->nk", tri - at[:, None], normal)
    out, count = np.zeros((len(tri), 2, 3)), np.zeros(len(tri), int)
    for a, b in ((0, 1), (1, 2), (2, 0)):
        on = np.nonzero(((s[:, a] > 0) != (s[:, b] > 0)) & (count < 2))[0]
        share = s[on, a] / (s[on, a] - s[on, b])
        out[on, count[on]] = tri[on, a] + (tri[on, b] - tri[on, a]) * share[:, None]
        count[on] += 1
    return out, count == 2


def _crossing(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Points, half a pixel apart, where the triangles ``a`` go through the ``b`` (pairs)."""
    na, nb = (np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]) for t in (a, b))
    way = np.cross(na, nb)
    size = np.linalg.norm(way, axis=1)
    (pa, oka), (pb, okb) = _cut(a, nb, b[:, 0]), _cut(b, na, a[:, 0])
    ok = oka & okb & (size > 1e-12)
    way, pa, pb = way[ok] / size[ok, None], pa[ok], pb[ok]
    ta, tb = (np.sort(np.einsum("nkc,nc->nk", p - pa[:, :1], way), axis=1) for p in (pa, pb))
    lo, hi = np.maximum(ta[:, 0], tb[:, 0]), np.minimum(ta[:, 1], tb[:, 1])
    ok = hi > lo
    return _along(pa[ok, 0] + way[ok] * lo[ok, None], pa[ok, 0] + way[ok] * hi[ok, None])


def _along(a: np.ndarray, b: np.ndarray, step: float = TEXEL / 2) -> np.ndarray:
    n = np.maximum(1, np.ceil(np.linalg.norm(b - a, axis=1) / step)).astype(int) + 1
    k = np.repeat(np.arange(len(a)), n)
    share = (np.arange(len(k)) - np.repeat(np.cumsum(n) - n, n)) / (n[k] - 1) if len(k) else np.empty(0)
    return a[k] + (b[k] - a[k]) * share[:, None]


def _rims(obj, v: np.ndarray) -> np.ndarray:
    """The edges (E, 2, 3) round the underside of a shape."""
    under: dict = {}
    for p in obj.data.polygons:
        down = (np.array(obj.matrix_world)[:3, :3] @ np.array(p.normal))[2] < -0.5
        for e in p.edge_keys:
            under.setdefault(e, set()).add(down)
    rim = [e for e, sides in under.items() if len(sides) == 2]
    return v[np.array(rim)] if rim else np.empty((0, 2, 3))


def _known(models) -> list[tuple]:
    """The trees of the ``models``, made once; of those that are gone nothing is kept."""
    graph, now = bpy.context.evaluated_depsgraph_get(), {tuple(_place(m, str(m.get("ppg_sha1")))): m for m in models}
    for key in [k for k in _MODELS if k not in now]:
        del _MODELS[key]
    for key, model in now.items():
        if key not in _MODELS:
            mesh = model.evaluated_get(graph).data
            mesh.calc_loop_triangles()
            corner, co = np.empty(3 * len(mesh.loop_triangles), np.int32), np.empty(3 * len(mesh.vertices), np.float32)
            mesh.loop_triangles.foreach_get("vertices", corner)
            mesh.vertices.foreach_get("co", co)
            corner, co = corner.reshape(-1, 3), co.reshape(-1, 3)
            whole = len(corner) == len(mesh.polygons)  # of other faces than triangles the tree made of an object tells the face
            _MODELS[key] = BVHTree.FromObject(model, graph) if whole else BVHTree.FromPolygons(co.tolist(), corner.tolist(), all_triangles=True), corner, co
    return [(m.matrix_world.copy(), *_MODELS[key]) for key, m in now.items()]


def _place(obj, shape: str) -> list:
    return [obj.name_full, shape, *(round(v, 5) for row in obj.matrix_world for v in row)]


def _longest_rim(obj) -> float:
    """Metres: a lower rim longer than the picture can hold at its coarsest has no line, and is not followed."""
    v = np.empty(3 * len(obj.data.vertices))
    obj.data.vertices.foreach_get("co", v)
    rims = _rims(obj, _moved(v.reshape(-1, 3), obj.matrix_world))
    return float(np.linalg.norm(rims[:, 1] - rims[:, 0], axis=1).max()) if len(rims) else 0.0


def _line(obj, models) -> np.ndarray:
    """The points, in the world, where the surface of ``obj`` meets that of the ``models`` (:func:`_known`)."""
    mine, out = _moved(_triangles(obj), obj.matrix_world), []
    v = np.empty(3 * len(obj.data.vertices))
    obj.data.vertices.foreach_get("co", v)
    rims = _rims(obj, _moved(v.reshape(-1, 3), obj.matrix_world))
    rims = rims.reshape(-1, 2, 3)
    pieces = _along(rims[:, 0], rims[:, 1], 0.05) if len(rims) else np.empty((0, 3))
    near = np.zeros(len(pieces), bool)
    for place, tree, corner, co in models:
        into = place.inverted()
        here = _moved(mine, into)
        own = BVHTree.FromPolygons(here.reshape(-1, 3).tolist(), np.arange(3 * len(here)).reshape(-1, 3).tolist(), all_triangles=True)
        pairs = np.array(own.overlap(tree), np.int64).reshape(-1, 2)
        if len(pairs):
            out.append(_moved(_crossing(here[pairs[:, 0]], co[corner[pairs[:, 1]]].astype(float)), place))
        for k in np.flatnonzero(~near):
            near[k] = tree.find_nearest(into @ Vector(pieces[k]), GAP)[0] is not None
    if near.any():
        out.append(_near_rims(rims, pieces[near]))
    return np.vstack(out) if out else np.empty((0, 3))


def _near_rims(rims: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """Of the ``rims``, at the step of the line, what is beside the pieces ``ends`` that are near the remains: as much memory as the rims take."""
    out = [np.empty((0, 3))]
    for a, w in zip(rims[:, 0], rims[:, 1] - rims[:, 0]):
        long = np.linalg.norm(w)
        t = (ends - a) @ w / max(long, 1e-9) ** 2
        on = np.sort(t[(np.linalg.norm(ends - (a + t[:, None] * w), axis=1) < 1e-3) & (t > -1e-3) & (t < 1.001)])
        if len(on):
            p = _along(a[None], (a + w)[None])
            mine = np.linspace(0, 1, len(p))
            k = np.searchsorted(on, mine)
            away = np.minimum(np.abs(mine - on[np.maximum(k - 1, 0)]), np.abs(on[np.minimum(k, len(on) - 1)] - mine))
            out.append(p[away * long <= 0.026])
    return np.vstack(out)


def _parts(obj, points: np.ndarray, fine: float = TEXEL) -> list[tuple]:
    """For each face near the line: its corners in metres on its plane, the corner of its part of the picture and the part. A pixel of it is
    ``fine`` metres, or as large as a long face needs; of a face too long for that too nothing is made, and ValueError raised."""
    mesh, out = obj.data, []
    v = np.empty(3 * len(mesh.vertices))
    mesh.vertices.foreach_get("co", v)
    v = _moved(v.reshape(-1, 3), obj.matrix_world)
    along = int(np.ptp(points, axis=0).argmax()) if len(points) else 0
    points = points[np.argsort(points[:, along])]
    for p in mesh.polygons:
        c = v[list(p.vertices)]
        some = points[slice(*np.searchsorted(points[:, along], (c[:, along].min() - REACH, c[:, along].max() + REACH)))]
        some = some[((some > c.min(0) - REACH) & (some < c.max(0) + REACH)).all(1)]
        if not len(some):
            continue
        normal = np.zeros(3)
        for a, b in zip(c, np.roll(c, -1, axis=0)):
            normal += np.cross(a - c[0], b - c[0])
        if not np.linalg.norm(normal):
            continue
        normal /= np.linalg.norm(normal)
        one = np.array([1.0, 0, 0]) if abs(normal[2]) > 0.99 else np.array([-normal[1], normal[0], 0])
        one /= np.linalg.norm(one)
        axes = np.column_stack([one, np.cross(normal, one)])
        near = some - c[0]
        near = near[np.abs(near @ normal) < TEXEL * 2] @ axes
        flat = (c - c[0]) @ axes
        near = near[((near > flat.min(0) - REACH) & (near < flat.max(0) + REACH)).all(1)]
        if not len(near):
            continue
        lo, hi = np.maximum(flat.min(0), near.min(0) - REACH), np.minimum(flat.max(0), near.max(0) + REACH)
        texel = max(fine, (hi - lo).max() / (WIDE - 5))
        if texel > COARSE:
            raise ValueError("too long")
        lo, hi = lo - 2 * texel, hi + 2 * texel
        w, h = np.maximum(3, np.ceil((hi - lo) / texel)).astype(int)
        q = (near - lo) / texel - 0.5
        r = int(np.ceil(REACH / texel))
        dy, dx = (g.ravel() for g in np.mgrid[-r:r + 1, -r:r + 1])
        x, y = np.round(q[:, 0]).astype(int), np.round(q[:, 1]).astype(int)
        part = np.full(w * h, REACH, np.float32)
        for s in range(0, len(q), 20000):
            i, j = x[s:s + 20000, None] + dx, y[s:s + 20000, None] + dy
            away = np.hypot(i - q[s:s + 20000, :1], j - q[s:s + 20000, 1:]) * texel
            on = (i >= 0) & (i < w) & (j >= 0) & (j < h)
            np.minimum.at(part, (j[on] * w + i[on]), away[on].astype(np.float32))
        part = part.reshape(h, w)
        part[[0, -1]] = part[:, [0, -1]] = REACH
        out.append((list(p.loop_indices), (flat - lo) / (np.array([w, h]) * texel), np.round(part / REACH * 255).astype(np.uint8)))
    return out


def _packed(sizes: list) -> tuple[list, int]:
    """Where each part goes, the highest first, and how high the picture is."""
    x = y = row = 0
    where: list = [None] * len(sizes)
    for k in sorted(range(len(sizes)), key=lambda k: -sizes[k][0]):
        h, w = sizes[k]
        if x + w > WIDE:
            x, y, row = 0, y + row, 0
        where[k], x, row = (x, y), x + w, max(row, h)
    return where, y + row


def _drawn(obj, signature, line, fine: float, say) -> dict:
    """What is kept of a hypothesis: ``parts`` empty when it has no line, or is too large for one."""
    try:
        return {"is": signature, "line": line, "fine": fine, "parts": _parts(obj, line, fine)}
    except ValueError:
        say(f"{obj.name} is too large for a line of detachment")
        return {"is": signature, "line": line[:0], "fine": fine, "parts": []}


def _fitted(objects, say) -> tuple[list, list, int]:
    """The parts of all, where each goes and how high the picture is: where there is no room for all, those that take most of it are made
    coarser, and at last left out."""
    while True:
        found = [(o, *part) for o in objects for part in _DONE[o.name_full]["parts"]]
        where, high = _packed([part[3].shape for part in found])
        if high <= SIDE:
            return found, where, high
        o = max(objects, key=lambda o: sum(part[2].size for part in _DONE[o.name_full]["parts"]))
        done = _DONE[o.name_full]
        if done["fine"] < COARSE:
            _DONE[o.name_full] = _drawn(o, done["is"], done["line"], min(COARSE, done["fine"] * 1.5), say)
        else:
            say(f"{o.name} is too large for a line of detachment")
            done["parts"] = []


def _png(rows: np.ndarray) -> bytes:
    """A grey picture, its first row below: nearly all of it is white, and is written much faster so than by Blender."""
    high, wide = rows.shape

    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    lines = np.zeros((high, wide + 1), np.uint8)
    lines[:, 1:] = rows[::-1]
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", wide, high, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(lines.tobytes(), 1)) + chunk(b"IEND", b"")


def _marked(mesh, name: str, values: np.ndarray) -> None:
    layer = mesh.attributes.get(name) or mesh.attributes.new(name, "FLOAT_VECTOR", "CORNER")
    layer.data.foreach_set("vector", values.ravel())


def put(scene, models, signature, say) -> None:
    """The picture as the hypotheses whose material draws the line, and the ``models``, are now."""
    objects = [o for o in scene.objects if o.type == "MESH" and any(s.material is not None and s.material.get(MARK) for s in o.material_slots)]
    image = bpy.data.images.get(NAME)
    if not objects:
        for o in scene.objects:
            if o.type == "MESH" and o.data.attributes.get(AT) is not None:
                clean(o.data)
        if image is not None:
            bpy.data.images.remove(image)
        for kept in (_LAST, _MODELS, _DONE):
            kept.clear()
        return
    place = [_place(m, str(m.get("ppg_sha1"))) for m in models]
    now = {o.name_full: hashlib.sha1(json.dumps([_place(o, signature(o)), place]).encode()).hexdigest()[:16] for o in objects}
    key = hashlib.sha1(json.dumps(sorted(now.items())).encode()).hexdigest()[:16]
    image, before = picture(), dict(_LAST)
    _LAST.clear()
    _LAST.update(now)
    for name in [n for n in _DONE if n not in now]:
        del _DONE[name]
    lined = set(json.loads(image.get(LINED) or "[]"))
    if image.get(KEY) == key and all(o.data.attributes.get(AT) is not None for o in objects if o.name_full in lined):  # a mesh may have come in anew
        return
    began, waits = None, False
    for o in objects:
        name = o.name_full
        if name in _DONE and _DONE[name]["is"] == now[name]:
            continue
        if (image.get(KEY) and before.get(name) != now[name]) or (began is not None and time.monotonic() - began > BUDGET):
            waits = True  # it moves, or it is for the next look
            continue
        there = _known(models)
        began = began or time.monotonic()
        if len(o.data.polygons) > MOST or o.data.users > 1 or _longest_rim(o) > WIDE * COARSE:
            say(f"{o.name} has no line of detachment" if len(o.data.polygons) > MOST or o.data.users > 1 else f"{o.name} is too large for a line of detachment")
            _DONE[name] = {"is": now[name], "line": np.empty((0, 3)), "fine": TEXEL, "parts": []}
        else:
            _DONE[name] = _drawn(o, now[name], _line(o, there), TEXEL, say)
    if waits:
        return
    found, where, high = _fitted(objects, say)
    pixels = np.full((max(1, high), WIDE), 255, np.uint8)
    corners = {o: np.zeros((2, len(o.data.loops), 3), np.float32) for o, *_ in found}
    for (o, loops, at, part), (x, y) in zip(found, where):
        h, w = part.shape
        pixels[y:y + h, x:x + w] = part
        corners[o][0][loops] = np.column_stack([at, np.full(len(at), w / WIDE)])
        corners[o][1][loops] = (x / WIDE, y / high, h / high)
    _filled(image, pixels)
    image[KEY], image[LINED] = key, json.dumps([o.name_full for o in corners])
    for o in objects:
        if o in corners:
            for name, values in zip((AT, IN), corners[o]):
                _marked(o.data, name, values)
        else:
            clean(o.data)
        o.data.update_tag()

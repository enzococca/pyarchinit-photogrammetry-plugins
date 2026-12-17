"""On trial (``recon_aspect.APART``): the thin line of detachment where a hypothesis meets the remains, as a restorer leaves one.

It is drawn by the material. Where the surface of a hypothesis goes through that of the photographic model is worked out here, and how far
from there each place beside it is goes into one picture, ``PPG stacco``; attributes of the mesh, ``ppg_look_edge`` and ``ppg_look_edge_in``, say
where in it each face is. No vertex changes. A hypothesis that stands before the remains without touching them has the line along its lower
rim. Only bpy, mathutils and numpy; run by the live link.
"""
from __future__ import annotations

import hashlib
import json

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

NAME = "PPG stacco"
MARK = "ppg_look_edged"  # on a material: it draws the line
AT, IN = "ppg_look_edge", "ppg_look_edge_in"  # on the corners: where in its part of the picture, 0-1, and that part
KEY = "ppg_look_key"  # on the picture: what it was made of
TEXEL, REACH = 0.008, 0.05  # metres: a pixel of the picture; how far from the line it tells
GAP = 0.4  # metres: a lower rim so near to the remains has the line too
WIDE, SIDE = 4096, 8192  # the picture, in pixels, and how high at most
MOST = 3000  # faces of a hypothesis that are gone through
_LAST: dict = {}


def picture():
    """The picture, empty until :func:`put` fills it."""
    image = bpy.data.images.get(NAME)
    if image is None:
        image = bpy.data.images.new(NAME, 1, 1, alpha=False, is_data=True)
        image.pixels.foreach_set(np.ones(4, np.float32))
    return image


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


def _line(obj, models) -> np.ndarray:
    """The points, in the world, where the surface of ``obj`` meets that of the ``models``."""
    mine, out, graph = _moved(_triangles(obj), obj.matrix_world), [], bpy.context.evaluated_depsgraph_get()
    v = np.empty(3 * len(obj.data.vertices))
    obj.data.vertices.foreach_get("co", v)
    rims = _rims(obj, _moved(v.reshape(-1, 3), obj.matrix_world))
    rims = rims.reshape(-1, 2, 3)
    pieces = _along(rims[:, 0], rims[:, 1], 0.05) if len(rims) else np.empty((0, 3))
    near = np.zeros(len(pieces), bool)
    for model in models:
        into = model.matrix_world.inverted()
        here = _moved(mine, into)
        tree = BVHTree.FromObject(model, graph)
        own = BVHTree.FromPolygons(here.reshape(-1, 3).tolist(), np.arange(3 * len(here)).reshape(-1, 3).tolist(), all_triangles=True)
        pairs = np.array(own.overlap(tree), np.int64).reshape(-1, 2)
        if len(pairs):
            theirs, which = np.unique(pairs[:, 1], return_inverse=True)
            mesh = model.data
            mesh.calc_loop_triangles()
            corner, co = np.empty(3 * len(mesh.loop_triangles), np.int32), np.empty(3 * len(mesh.vertices), np.float32)
            mesh.loop_triangles.foreach_get("vertices", corner)
            mesh.vertices.foreach_get("co", co)
            tri = co.reshape(-1, 3)[corner.reshape(-1, 3)[theirs]].astype(float)
            out.append(_moved(_crossing(here[pairs[:, 0]], tri[which.ravel()]), model.matrix_world))
        for k in np.flatnonzero(~near):
            near[k] = tree.find_nearest(into @ Vector(pieces[k]), GAP)[0] is not None
    if near.any():  # the pieces of a rim that are near, at the step of the line
        ends = pieces[near]
        away = rims[:, 1] - rims[:, 0]
        for a, w in zip(rims[:, 0], away):
            long = np.linalg.norm(w)
            p = _along(a[None], (a + w)[None])
            t = (ends - a) @ w / max(long, 1e-9) ** 2
            on = t[(np.linalg.norm(ends - (a + t[:, None] * w), axis=1) < 1e-3) & (t > -1e-3) & (t < 1.001)]
            if len(on):
                mine_t = np.linspace(0, 1, len(p))
                out.append(p[np.abs(mine_t[:, None] - on[None]).min(1) * long <= 0.026])
    return np.vstack(out) if out else np.empty((0, 3))


def _parts(obj, points: np.ndarray) -> list[tuple]:
    """For each face near the line: its corners in metres on its plane, the corner of its part of the picture and the part."""
    mesh, out = obj.data, []
    v = np.empty(3 * len(mesh.vertices))
    mesh.vertices.foreach_get("co", v)
    v = _moved(v.reshape(-1, 3), obj.matrix_world)
    r = int(np.ceil(REACH / TEXEL))
    dy, dx = (q.ravel() for q in np.mgrid[-r:r + 1, -r:r + 1])
    for p in mesh.polygons:
        c = v[list(p.vertices)]
        ok = ((points > c.min(0) - REACH) & (points < c.max(0) + REACH)).all(1)
        if not ok.any():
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
        near = points[ok] - c[0]
        near = near[np.abs(near @ normal) < TEXEL * 2] @ axes
        flat = (c - c[0]) @ axes
        near = near[((near > flat.min(0) - REACH) & (near < flat.max(0) + REACH)).all(1)]
        if not len(near):
            continue
        lo, hi = np.maximum(flat.min(0), near.min(0) - REACH) - 2 * TEXEL, np.minimum(flat.max(0), near.max(0) + REACH) + 2 * TEXEL
        w, h = np.maximum(3, np.ceil((hi - lo) / TEXEL)).astype(int)
        q = (near - lo) / TEXEL - 0.5
        x, y = np.round(q[:, 0]).astype(int), np.round(q[:, 1]).astype(int)
        part = np.full(w * h, REACH, np.float32)
        for s in range(0, len(q), 20000):
            i, j = x[s:s + 20000, None] + dx, y[s:s + 20000, None] + dy
            away = np.hypot(i - q[s:s + 20000, :1], j - q[s:s + 20000, 1:]) * TEXEL
            on = (i >= 0) & (i < w) & (j >= 0) & (j < h)
            np.minimum.at(part, (j[on] * w + i[on]), away[on].astype(np.float32))
        part = part.reshape(h, w)
        part[[0, -1]] = part[:, [0, -1]] = REACH
        out.append((list(p.loop_indices), (flat - lo) / (np.array([w, h]) * TEXEL), part / REACH))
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


def put(scene, models, signature, say) -> None:
    """The picture as the hypotheses whose material draws the line, and the ``models``, are now. One that is being moved keeps the line it has
    until it is found twice the same."""
    objects = [o for o in scene.objects if o.type == "MESH" and any(s.material is not None and s.material.get(MARK) for s in o.material_slots)]
    image = bpy.data.images.get(NAME)
    if not objects:
        for o in scene.objects:
            if o.type == "MESH" and o.data.attributes.get(AT) is not None:
                clean(o.data)
        if image is not None:
            bpy.data.images.remove(image)
        return
    place = [[(o.name_full, signature(o) if o in objects else str(o.get("ppg_sha1")), [round(v, 5) for row in o.matrix_world for v in row]) for o in many]
             for many in (objects, models)]
    key = hashlib.sha1(json.dumps(place).encode()).hexdigest()[:16]
    image = picture()
    before, _LAST["key"] = _LAST.get("key", key), key
    if image.get(KEY) == key or (before != key and image.get(KEY)):
        return
    found = []
    for o in objects:
        clean(o.data)
        if len(o.data.polygons) > MOST or o.data.users > 1:
            say(f"{o.name} has no line of detachment")
        elif len(points := _line(o, models)):
            found += [(o, *part) for part in _parts(o, points)]
    where, high = _packed([part[3].shape for part in found])
    if high > SIDE or any(part[3].shape[1] > WIDE for part in found):
        say("no line of detachment: the hypotheses are too large for it")
        found, where, high = [], [], 0
    high = max(1, high)
    pixels = np.ones((high, WIDE), np.float32)
    corners = {o: (np.zeros((len(o.data.loops), 3), np.float32), np.zeros((len(o.data.loops), 3), np.float32)) for o, *_ in found}
    for (o, loops, at, part), (x, y) in zip(found, where):
        h, w = part.shape
        pixels[y:y + h, x:x + w] = part
        corners[o][0][loops] = np.column_stack([at, np.full(len(at), w / WIDE)])
        corners[o][1][loops] = (x / WIDE, y / high, h / high)
    image.scale(WIDE, high)
    image.pixels.foreach_set(np.repeat(pixels.ravel(), 4))
    image.update()
    image.pack()
    image[KEY] = key
    for o, both in corners.items():
        for name, values in zip((AT, IN), both):
            o.data.attributes.new(name, "FLOAT_VECTOR", "CORNER").data.foreach_set("vector", values.ravel())
        o.data.update_tag()

"""Where a picture of masonry lies on a shape: how far along and how high each corner of it is, in metres.

A wall is unrolled as a strip that goes round it: along it one metre is one metre, also round a corner or an oval tower, and
upwards it is the height, so that the courses are level and go on from one face to the next. A vault and a slope are followed
along their surface; the front of an arch is unrolled round its centre, so that its stones point to it. A top lies flat, along
its longest side.

Runs inside Blender (:mod:`.blender_look`): numpy only, nothing of the program and nothing of Blender.
"""
from __future__ import annotations

import math
from collections import deque

import numpy as np

WELD = 1e-4  # metres: corners so near are one
STEEP, FLAT = 0.3, 0.95  # |z| of the normal: less, a wall; more, a top or an underside
SMOOTH = math.cos(math.radians(50))  # faces that meet so are one curve
CLOSE = 0.1  # metres: places so near round a corner are one
MOST = 60_000  # faces; above, nothing is laid out
PAIRS = 4_000_000
MANY = 2000  # strips; above, a wall is no wall but scraps


class Shape:
    """The faces of a mesh in metres: ``co`` (N, 3), ``lv`` the vertex of each corner, ``total`` how many corners each face has,
    one face after the other; ``turned``: the matrix mirrors the shape."""

    def __init__(self, co, lv, total, turned: bool = False):
        self.lv, self.total = np.asarray(lv, np.int64), np.asarray(total, np.int64)
        self.n = len(self.total)
        self.start = np.concatenate([[0], np.cumsum(self.total)[:-1]]).astype(np.int64)
        self.face = np.repeat(np.arange(self.n), self.total)
        self.p = np.asarray(co, float)[self.lv]
        self.after = np.arange(len(self.lv)) + 1
        self.after[self.start + self.total - 1] = self.start
        _, self.at = np.unique(np.round(self.p / WELD).astype(np.int64), axis=0, return_inverse=True)
        self.at = self.at.reshape(-1)
        self.middle = self.mean(self.p)
        a, b = self.p - self.middle[self.face], self.p[self.after] - self.middle[self.face]
        cross = self.sum(np.cross(a, b)) * (-1 if turned else 1)
        size = np.linalg.norm(cross, axis=1)
        self.area, self.normal = size / 2, cross / np.maximum(size, 1e-12)[:, None]

    def sum(self, x: np.ndarray) -> np.ndarray:
        return np.add.reduceat(x, self.start, axis=0)

    def mean(self, x: np.ndarray) -> np.ndarray:
        return self.sum(x) / self.total[:, None]

    def edges(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The edges two faces share: the faces, the middle of each and the cosine between the faces."""
        a, b = self.at, self.at[self.after]
        key = np.minimum(a, b) * (int(self.at.max(initial=0)) + 1) + np.maximum(a, b)
        order = np.argsort(key, kind="stable")
        key = key[order]
        first = np.flatnonzero(np.r_[True, key[1:] != key[:-1]])
        first = first[np.diff(np.r_[first, len(key)]) == 2]
        i, j = order[first], order[first + 1]
        f, g = self.face[i], self.face[j]
        apart = f != g
        i, f, g = i[apart], f[apart], g[apart]
        return np.column_stack([f, g]), (self.p[i] + self.p[self.after[i]]) / 2, (self.normal[f] * self.normal[g]).sum(1)


class _Union:
    """Sets of faces, each face with how far it is from the first of its set."""

    def __init__(self, n: int):
        self.up, self.off = list(range(n)), [0.0] * n

    def find(self, x: int) -> tuple[int, float]:
        path, total = [], 0.0
        while self.up[x] != x:
            path.append(x)
            x = self.up[x]
        for k in reversed(path):
            total += self.off[k]
            self.up[k], self.off[k] = x, total
        return x, total

    def join(self, f: int, g: int, gap: float) -> float | None:
        """``f`` and ``g`` in one set, ``g`` standing ``gap`` from ``f``; when they are already in one, how far that is from true."""
        (a, x), (b, y) = self.find(f), self.find(g)
        if a == b:
            return x + gap - y
        self.up[b], self.off[b] = a, x + gap - y
        return None


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def unroll(shape: Shape) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    """For each corner ``(along, up)`` and ``(from the seam, the way round)`` - 0 as the way round where it does not close on
    itself smoothly - and the faces of each strip, the largest first."""
    n, p = shape.normal, shape.p
    walls = np.abs(n[:, 2]) < STEEP
    along = _unit(np.column_stack([-n[:, 1], n[:, 0], np.zeros(len(n))]))  # to the right, as who stands before it sees it
    rise = np.cross(n, along)
    pairs, middle, bend = shape.edges()
    sets, closing = _Union(shape.n), []
    both = np.flatnonzero(walls[pairs].all(1))
    # the smoothest first: where a wall closes on itself the strip ends at its sharpest corner
    both = both[np.lexsort((np.round(middle[both, 1], 3), np.round(middle[both, 0], 3), -np.round(bend[both], 3)))]
    for k in both.tolist():
        (f, g), m = pairs[k].tolist(), middle[k]
        gap = sets.join(f, g, float(m @ along[f] - m @ along[g]))
        if gap is not None and abs(gap) > 0.2 and bend[k] > SMOOTH:
            closing.append((f, float(m @ along[f]) - max(gap, 0.0), abs(gap)))
    root, shift = (np.array(x) for x in zip(*map(sets.find, range(shape.n)))) if shape.n else (np.zeros(0, int), np.zeros(0))
    root, done = np.where(walls, root, -1), walls.copy()
    frame_u, frame_v = along.copy(), np.where(walls[:, None], [0.0, 0.0, 1.0], rise)
    at_u, at_v = shift.astype(float), np.zeros(shape.n)
    _spread(shape, pairs, middle, bend, root, done, frame_u, frame_v, at_u, at_v)

    u = (p * frame_u[shape.face]).sum(1) + at_u[shape.face]
    v = (p * frame_v[shape.face]).sum(1) + at_v[shape.face]
    seam = np.zeros((len(u), 2))
    set_of = root[shape.face]
    low = {int(root[f]): (a + float(shift[f]), way) for f, a, way in closing}
    roots, strip = np.unique(root, return_inverse=True)  # every strip at once: a rough wall has thousands
    strip = strip.reshape(-1)
    start, way = np.full(len(roots), np.inf), np.zeros(len(roots))
    np.minimum.at(start, strip[shape.face], u)
    for k in np.flatnonzero(np.isin(roots, [*low])).tolist():
        start[k], way[k] = low[int(roots[k])]
    u -= start[strip[shape.face]]
    seam[:, 1] = way[strip[shape.face]]
    # the faces of a curve that leans are cut a little askew: their corners meet halfway
    order = np.lexsort((u, set_of, shape.at))
    new = np.r_[True, (np.diff(shape.at[order]) != 0) | (np.diff(set_of[order]) != 0) | (np.diff(u[order]) > CLOSE)]
    group = np.cumsum(new) - 1
    mean = np.bincount(group, u[order]) / np.bincount(group)
    u[order] = mean[group]
    seam[:, 0] = u
    largest = np.argsort(-np.bincount(strip, shape.area, len(roots)), kind="stable")
    faces = np.split(np.argsort(strip, kind="stable"), np.cumsum(np.bincount(strip, minlength=len(roots)))[:-1])
    return np.column_stack([u, v]), seam, [faces[k] for k in largest.tolist()]


def laid(shape: Shape, look: dict, seed: int) -> tuple[np.ndarray, np.ndarray] | None:
    """For each corner the place in the tile and ``(from the seam, the way round, 1)``, each strip on a stretch of the tile of its
    own. None for masonry on more scraps than a wall has."""
    uv, seam, strips = unroll(shape)
    if look["kind"] == "masonry" and len(strips) > MANY:
        return None
    course, joint, level = (float(look.get(k) or 0.0) for k in ("course_m", "joint_m", "level_m"))
    ring = arches(shape, uv, seam, course or 0.25) if look["kind"] == "masonry" else np.zeros(shape.n, bool)
    move = np.random.default_rng(seed).uniform(0, 1, (len(strips), 2)) * [float(look.get("width_m") or 10.0), float(look.get("height_m") or 10.0)]
    if course:  # up, by whole courses
        move[:, 1] = np.round(move[:, 1] / course) * course
    of = np.empty(shape.n, np.int64)
    if strips:
        of[np.concatenate(strips)] = np.repeat(np.arange(len(strips)), [len(x) for x in strips])
    uv += move[of[shape.face]]
    uv[:, 1] += joint - np.where(ring[shape.face], 0.0, level)
    return np.column_stack([uv, np.zeros(len(uv))]), np.column_stack([seam, np.ones(len(uv))])


def _spread(shape: Shape, pairs, middle, bend, root, done, frame_u, frame_v, at_u, at_v) -> None:
    """The faces that are no wall: on from the one beside where the surface bends gently - a vault, a slope - else on their own."""
    n = shape.normal
    beside: dict[int, list] = {}
    for k in np.flatnonzero(bend > SMOOTH).tolist():
        f, g = pairs[k].tolist()
        beside.setdefault(f, []).append((g, k))
        beside.setdefault(g, []).append((f, k))

    def follow(todo: deque) -> None:
        while todo:
            f = todo.popleft()
            for g, k in beside.get(f, ()):
                if done[g]:
                    continue
                side = frame_u[f] - (frame_u[f] @ n[g]) * n[g]
                if np.linalg.norm(side) < 0.1:
                    continue
                frame_u[g] = _unit(side)
                frame_v[g] = np.cross(n[g], frame_u[g])
                m = middle[k]
                at_u[g] = m @ frame_u[f] + at_u[f] - m @ frame_u[g]
                at_v[g] = m @ frame_v[f] + at_v[f] - m @ frame_v[g]
                done[g], root[g] = True, root[f]
                todo.append(g)

    follow(deque(np.flatnonzero(done & (np.isin(np.arange(shape.n), [*beside]))).tolist()))
    level = np.abs(n[:, 2]) > FLAT
    for f in np.lexsort((-shape.area, level)).tolist():
        if done[f]:
            continue
        if level[f]:
            side = _longest(shape, f, beside, n)
            side = side - (side @ n[f]) * n[f]
            frame_u[f] = _unit(side)
            frame_v[f] = np.cross(n[f], frame_u[f])
        done[f], root[f] = True, f
        follow(deque([f]))


def _longest(shape: Shape, f: int, beside: dict, n) -> np.ndarray:
    """The longest side of the flat piece the face ``f`` is of: the way its wall goes."""
    piece, todo = {f}, [f]
    while todo and len(piece) < 2000:
        for g, _ in beside.get(todo.pop(), ()):
            if g not in piece and n[g] @ n[f] > 0.999:
                piece.add(g)
                todo.append(g)
    corners = np.concatenate([np.arange(shape.start[g], shape.start[g] + shape.total[g]) for g in piece])
    a, b = shape.at[corners], shape.at[shape.after[corners]]
    key = np.minimum(a, b) * (int(shape.at.max()) + 1) + np.maximum(a, b)
    _, back, count = np.unique(key, return_inverse=True, return_counts=True)
    ways = shape.p[shape.after[corners]] - shape.p[corners]
    size = np.linalg.norm(ways, axis=1) * (count[back.reshape(-1)] == 1)
    way = ways[int(size.argmax())]
    return way if way[0] > 0 or (way[0] == 0 and way[1] > 0) else -way


def _circle(points: np.ndarray) -> tuple[np.ndarray, float, float]:
    """The circle nearest to the points: centre, radius and how far off they are at most."""
    mid = points.mean(0)
    q = points - mid
    (a, b, c), *_ = np.linalg.lstsq(np.column_stack([2 * q, np.ones(len(q))]), (q ** 2).sum(1), rcond=None)
    r = math.sqrt(max(0.0, c + a * a + b * b))
    return mid + (a, b), r, float(np.abs(np.hypot(*(q - (a, b)).T) - r).max())


def arches(shape: Shape, uv: np.ndarray, seam: np.ndarray, course: float) -> np.ndarray:
    """The rings that stand upright - an arch, a round window - unrolled round their centre, in place, the middle of a stone at the
    crown; returns the faces it did. Their courses go from the inner to the outer edge, as the stones of an arch do."""
    pairs, _, bend = shape.edges()
    bodies, curves = _Union(shape.n), _Union(shape.n)
    for k, (f, g) in enumerate(pairs.tolist()):
        bodies.join(f, g, 0.0)
        if bend[k] > math.cos(math.radians(25)):
            curves.join(f, g, 0.0)
    body = np.array([bodies.find(f)[0] for f in range(shape.n)])
    curve = np.array([curves.find(f)[0] for f in range(shape.n)])
    done = np.zeros(shape.n, bool)
    for b in np.unique(body):
        mine = np.flatnonzero(body == b)
        n, area = shape.normal[mine], shape.area[mine]
        upright = np.abs(n[:, 2]) < 0.02
        if len(mine) < 8 or not upright.any():
            continue
        axis = n[upright][np.argmax(area[upright])].copy()
        axis[2] = 0
        axis = _unit(axis)
        turn = np.abs(n @ axis)
        fronts, rim = mine[turn > 0.995], mine[turn < 0.06]
        if len(fronts) + len(rim) != len(mine) or not len(fronts):
            continue
        side = np.array([-axis[1], axis[0], 0.0])
        rings = []
        for c in np.unique(curve[rim]):
            strip = rim[curve[rim] == c]
            if len(strip) < 4 or (shape.normal[strip] @ shape.normal[strip[0]]).min() > 0.8:
                continue
            q = shape.p[np.isin(shape.face, strip)]
            centre, r, off = _circle(np.column_stack([q @ side, q[:, 2]]))
            if r > 0 and off < 0.02 * r:
                rings.append((r, centre, strip))
        rings.sort(key=lambda x: x[0])
        if len(rings) != 2 or np.hypot(*(rings[0][1] - rings[1][1])) > 0.05 * rings[1][0] or \
                sum(shape.area[s].sum() for _, _, s in rings) < 0.6 * shape.area[rim].sum():
            continue
        inner, centre, middle = rings[0][0], rings[0][1], (rings[0][0] + rings[1][0]) / 2
        for faces, front in ((fronts, True), (np.concatenate([rings[0][2], rings[1][2]]), False)):
            corner = np.isin(shape.face, faces)
            q, f = shape.p[corner], shape.face[corner]
            x, z = q @ side - centre[0], q[:, 2] - centre[1]
            turn = np.arctan2(x, z)  # from the crown
            far = np.array([turn[f == k].max() - turn[f == k].min() for k in faces])
            wraps = np.isin(f, faces[far > math.pi])
            turn = np.where(wraps & (turn < 0), turn + 2 * math.pi, turn) if wraps.any() else turn
            uv[corner, 1] = turn * middle + course / 2
            depth = q @ axis
            uv[corner, 0] = np.hypot(x, z) - inner if front else depth - depth.min()
        seam[np.isin(shape.face, mine), 1] = 0.0
        done[fronts] = done[rings[0][2]] = done[rings[1][2]] = True
    return done


def smoothed(shape: Shape, degrees: float = 30.0) -> np.ndarray:
    """The normal of each corner, rounded over the faces that meet there at less than ``degrees``: never over a sharp edge."""
    own = shape.normal[shape.face]
    order = np.argsort(shape.at, kind="stable")
    first = np.flatnonzero(np.r_[True, np.diff(shape.at[order]) != 0])
    count = np.diff(np.r_[first, len(order)])
    if (count ** 2).sum() > PAIRS:
        return own
    a = np.repeat(order, np.repeat(count, count))
    start = np.repeat(np.repeat(first, count), np.repeat(count, count))
    inner = np.arange(len(a)) - np.repeat(np.cumsum(np.r_[0, np.repeat(count, count)[:-1]]), np.repeat(count, count))
    b = order[start + inner]
    before = np.empty(len(shape.lv), np.int64)
    before[shape.after] = np.arange(len(shape.lv))
    x, y = _unit(shape.p[shape.after] - shape.p), _unit(shape.p[before] - shape.p)
    angle = np.arccos(np.clip((x * y).sum(1), -1, 1))
    near = (own[a] * own[b]).sum(1) > math.cos(math.radians(degrees))
    out = np.zeros_like(own)
    for k in range(3):
        out[:, k] = np.bincount(a[near], (own[b] * angle[b][:, None])[near, k], len(own))
    size = np.linalg.norm(out, axis=1)
    return np.where(size[:, None] > 1e-9, out / np.maximum(size, 1e-12)[:, None], own)


def grain(shape: Shape) -> np.ndarray:
    """Each corner along, across and through a piece of wood: its grain goes the way of its longest sides."""
    ways = shape.p[shape.after] - shape.p
    size = np.linalg.norm(ways, axis=1)
    if not len(size):
        return shape.p
    long = _unit(ways[int(size.argmax())])
    alike = np.abs(_unit(ways) @ long) > 0.98
    long = _unit((ways[alike] * np.sign(ways[alike] @ long)[:, None]).sum(0))
    flat = np.abs(shape.normal @ long) < 0.2
    across = shape.normal[np.flatnonzero(flat)[shape.area[flat].argmax()]] if flat.any() else np.array([0.0, 0.0, 1.0])
    across = _unit(across - (across @ long) * long)
    q = shape.p - shape.p.mean(0)
    return np.column_stack([q @ long, q @ np.cross(long, across), q @ across])

"""A wall that stands on the head of its remains: what is missing from there up, and nothing before what is preserved.

The survey is read as a raster of its highest surface (:class:`Head`), cleaned of plants and of the spikes of a model. Along the
outline of the new wall the edge of the preserved face is looked for (:func:`traced`): the place, going across the wall, where the
surface falls. The new solid (:func:`standing`) has its underside on that surface, a little sunk. Its faces are upright, on the outline asked
for: where the remains are further out a ledge of them is left in sight, where they are further in the face comes in with them, all its height.
Or they *follow* the remains: they begin on that edge, stone by stone, and above go to the outline, never further out than the face below.
Where the wall is gone the surface is the ground, and the new wall comes down to it by the same rule.

:func:`faces` and :func:`hidden` say how much of the preserved faces a solid, any solid, hides.

Numbers only: nothing of Blender. A shape is ``(corners, faces)``, as in :mod:`.recon_shapes`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import numpy as np
import shapely
from shapely.geometry import Polygon

CELL = 0.025  # metres: the side of a cell of the raster
CELLS = 6_000_000
PLANT = 0.25  # metres: what is thinner than this and stands up is no wall
STANDS = 0.05  # metres: so much of it is left, for a stone that sticks out is one
LIP = 0.03  # metres: the edge of a stone is so much lower than the stone
SINK = 0.025  # metres the underside goes into the remains, for no light to pass
REACH = 0.9  # metres: how far from the outline, in and out, the edge of the preserved face is looked for
TALL, RUN = 0.30, 0.15  # metres: a face is where the surface falls so much in so little
STEP = 0.05  # metres between the places where the edge is looked for
CORNER = math.cos(math.radians(25))  # a plan that turns more than this at a place has a corner there
SLOPE = 4.0  # metres up for each metre the new face goes back from the remains
SOON = 0.30  # metres: the least height it takes
EVEN = 0.30  # metres: the stones of an edge are evened over so much, a little above it
CRACK = 0.25  # metres: a dip of the head narrower than this is a joint or a hole of the survey: the new wall goes over it
HANG = 0.05  # metres: an upright face may be so much further out than the preserved one below it
AWAY = 1.0  # metres along the wall, over which an upright face comes in to the remains
BLOCK = 0.5  # metres: a plan that goes with the remains does not go with what is shorter than about twice this
LIPS = 0.35  # metres the rim of a model may be out over the air
THICKER = 0.4  # metres, at most, a wall whose plan goes with the remains is thicker than asked
TRACED = 0.35  # metres about a plan that was moved onto the preserved faces: they are looked for no further
FARTHEST = 2.0  # metres from the last preserved face: from there it goes back to the plan given
THIN = 0.5  # of its thickness: an upright wall comes in by no more than this, its two faces together; what is left hangs, and is said
BEFORE = 0.8  # metres: what is further than this before a face does not cover it, as the wall on the other side of a narrow room
WIDE = 3.0  # metres: the two faces of a plan nearer than this are those of one wall
FACES = 14_000  # triangles of a solid: more are heavy to cut, to bake and to publish
Shape = tuple[list, list]


class Covered(ValueError):
    """The remains are as high as what would stand on them: nothing is missing."""


@dataclass
class Head:
    """The highest surface of the survey: ``z`` (rows up along y, columns along x), the first cell with its corner at ``x0, y0``. ``low``, where it is
    known: the lowest surface in each cell, the ground where a lip or a board is above nothing."""

    z: np.ndarray
    x0: float
    y0: float
    cell: float = CELL
    low: np.ndarray | None = None

    def at(self, xy) -> np.ndarray:
        """The heights at points (..., 2); beyond the edge, those of the edge."""
        xy = np.asarray(xy, float)
        u = np.clip((xy[..., 0] - self.x0) / self.cell - 0.5, 0, self.z.shape[1] - 1)
        v = np.clip((xy[..., 1] - self.y0) / self.cell - 0.5, 0, self.z.shape[0] - 1)
        i, j = np.minimum(u.astype(int), max(0, self.z.shape[1] - 2)), np.minimum(v.astype(int), max(0, self.z.shape[0] - 2))
        a, b = u - i, v - j
        i1, j1 = np.minimum(i + 1, self.z.shape[1] - 1), np.minimum(j + 1, self.z.shape[0] - 1)
        return (self.z[j, i] * (1 - a) + self.z[j, i1] * a) * (1 - b) + (self.z[j1, i] * (1 - a) + self.z[j1, i1] * a) * b

    def cleaned(self, plant: float = PLANT) -> Head:
        """Without holes and without what is thinner than ``plant`` and stands above what is around it."""
        z, gone, under = self.z.astype(np.float32), ~np.isfinite(self.z), self.low
        if gone.all():
            raise ValueError("no surface here")
        if gone.any():
            _, label = cv2.distanceTransformWithLabels(gone.astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
            value = np.zeros(label.max() + 1, np.float32)
            value[label[~gone]] = z[~gone]
            z = np.where(gone, value[label], z)
            if under is not None:
                value[label[~gone]] = under[~gone]
                under = np.where(gone, value[label], under)
        size = 2 * int(round(plant / self.cell / 2)) + 1
        low = float(z.min())  # float32: heights are kept small
        z = z - low
        flat = cv2.morphologyEx(z, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)), borderType=cv2.BORDER_REPLICATE)
        z = np.minimum(z, flat + STANDS).astype(float) + low
        return Head(z, self.x0, self.y0, self.cell, None if under is None else np.minimum(z, under))

    def solid(self) -> Head:
        """The same without what is above nothing: the rim of a model often goes some centimetres out of the face, over the air. A thing wider
        than twice LIPS with a surface under it is a solid one, its bottom in the model."""
        if self.low is None:
            return self
        over = (self.z - self.low > 0.1).astype(np.uint8)
        size = 2 * int(round(LIPS / self.cell)) + 1
        disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        wide = cv2.morphologyEx(over, cv2.MORPH_OPEN, disc) > 0
        return Head(np.where((over > 0) & ~wide, self.low, self.z), self.x0, self.y0, self.cell)


def raster(vertices, faces, box, cell: float = CELL) -> Head:
    """The highest surface of a mesh within ``box`` (x0, y0, x1, y1), NaN where it has none."""
    x0, y0, x1, y1 = (float(b) for b in box)
    cell = max(cell, math.sqrt((x1 - x0) * (y1 - y0) / CELLS))
    nx, ny = max(2, math.ceil((x1 - x0) / cell)), max(2, math.ceil((y1 - y0) / cell))
    v, f = np.asarray(vertices), np.asarray(faces, int).reshape(-1, 3)
    out, under = np.full(nx * ny, -np.inf), np.full(nx * ny, np.inf)
    for start in range(0, len(f), 400_000):
        tri = v[f[start:start + 400_000]].astype(float)
        p = (tri[:, :, :2] - (x0, y0)) / cell - 0.5
        lo = np.maximum(np.ceil(p.min(1) - 1e-9), 0).astype(int)
        size = np.maximum(np.minimum(np.floor(p.max(1) + 1e-9), (nx - 1, ny - 1)).astype(int) - lo + 1, 0)
        count = size.prod(1)
        kept = np.flatnonzero(count)
        for part in np.split(kept, np.flatnonzero(np.diff(np.cumsum(count[kept]) // 4_000_000)) + 1) if len(kept) else ():
            n = count[part]
            r = np.repeat(part, n)
            o = np.arange(len(r)) - np.repeat(np.cumsum(n) - n, n)
            gx, gy = lo[r, 0] + o % size[r, 0], lo[r, 1] + o // size[r, 0]
            a, b, c = p[r, 0], p[r, 1], p[r, 2]
            whole = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
            whole = np.where(np.abs(whole) < 1e-12, np.nan, whole)  # an upright face
            s = ((gx - a[:, 0]) * (c[:, 1] - a[:, 1]) - (gy - a[:, 1]) * (c[:, 0] - a[:, 0])) / whole
            t = ((b[:, 0] - a[:, 0]) * (gy - a[:, 1]) - (b[:, 1] - a[:, 1]) * (gx - a[:, 0])) / whole
            on = (s >= -1e-6) & (t >= -1e-6) & (s + t <= 1 + 1e-6)
            z = tri[r, 0, 2] * (1 - s - t) + tri[r, 1, 2] * s + tri[r, 2, 2] * t
            np.maximum.at(out, gy[on] * nx + gx[on], z[on])
            np.minimum.at(under, gy[on] * nx + gx[on], z[on])
    out, under = (np.where(np.isfinite(q), q, np.nan).reshape(ny, nx) for q in (out, under))
    return Head(out, x0, y0, cell, under)


# -- the edge of what is preserved -------------------------------------------------------------------


@dataclass
class Side:
    """One ring of a plan, in places ``p`` (N, 2) every STEP: ``n`` looks away from the wall; ``edge`` is how far out of the plan the
    preserved face is at its head, ``found`` where there is one; ``back`` is how far out the new face is above, never more than 0.
    ``face``, when the wall is upright: where the preserved face is, ``edge`` and ``back`` being then where the new one is, the same at every height.
    ``other`` and ``far``: the place on the other face of the wall, among those of all the sides, and how far it is.
    ``end``: the places of the short side that closes a wall, with no other face across it. ``first`` and ``last``: the places between two corners each is among; without corners the ring goes round."""

    p: np.ndarray
    n: np.ndarray
    first: np.ndarray
    last: np.ndarray
    corners: np.ndarray
    edge: np.ndarray = field(default=None)
    found: np.ndarray = field(default=None)
    back: np.ndarray = field(default=None)
    face: np.ndarray = field(default=None)
    end: np.ndarray = field(default=None)
    far: np.ndarray = field(default=None)
    other: np.ndarray = field(default=None)


def _places(ring) -> Side:
    """A ring every STEP, its corners kept. The wall is on its left."""
    p = shapely.get_coordinates(shapely.segmentize(ring, STEP))[:-1]
    ways = np.roll(p, -1, 0) - p
    ways /= np.maximum(np.hypot(*ways.T), 1e-12)[:, None]
    corner = (ways * np.roll(ways, 1, 0)).sum(1) < CORNER
    if corner.any():
        turn = -int(corner.argmax())
        p, ways, corner = np.roll(p, turn, 0), np.roll(ways, turn, 0), np.roll(corner, turn)
    way = np.where(corner[:, None], ways, ways + np.roll(ways, 1, 0))
    way /= np.maximum(np.hypot(*way.T), 1e-12)[:, None]
    corners = np.flatnonzero(corner)
    of = np.cumsum(corner) - 1
    first, last = (np.zeros(len(p), int), np.full(len(p), -1)) if not len(corners) else (corners[of], np.r_[corners[1:], len(p)][of] - 1)
    return Side(p, np.column_stack([way[:, 1], -way[:, 0]]), first, last, corners)


def _line(cost: np.ndarray, t: np.ndarray, stiff: float, corners: np.ndarray) -> np.ndarray:
    """For each row of ``cost`` the column of the cheapest line that goes round, a metre aside costing ``stiff``; at ``corners`` it begins anew."""
    rows, aside = len(cost), stiff * np.abs(t[:, None] - t[None])
    lap = min(rows, 200)  # more than a round, for the two ends to meet
    order = np.r_[np.arange(rows - lap, rows), np.arange(rows), np.arange(lap)]
    anew = {*corners.tolist()}
    came = np.zeros((len(order), len(t)), np.int32)
    total = cost[order[0]].copy()
    for k, row in enumerate(order[1:], 1):
        through = total[:, None] + aside * (row not in anew)
        came[k] = through.argmin(0)
        total = through[came[k], np.arange(len(t))] + cost[row]
        total -= total.min()
    out = np.zeros(len(order), int)
    out[-1] = total.argmin()
    for k in range(len(order) - 1, 0, -1):
        out[k - 1] = came[k, out[k]]
    return out[lap:lap + rows]


def _about(side: Side, r: int) -> np.ndarray:
    """The places up to ``r`` before and after each one, (2 r + 1, N), not beyond a corner."""
    rows = np.arange(-r, r + 1)[:, None] + np.arange(len(side.p))
    return np.clip(rows, side.first, side.last) if len(side.corners) else rows % len(side.p)


def _soft(side: Side, x: np.ndarray, reach: float, lowest: bool = False) -> np.ndarray:
    """``x``, along a side, evened over ``reach`` metres; ``lowest``: never above itself."""
    r = min(max(1, int(round(reach / STEP))), max(1, (len(x) - 1) // 2))
    rows = _about(side, r)
    if lowest:
        x = x[rows].min(0)
    w = 1.0 - np.abs(np.arange(-r, r + 1)) / (r + 1)
    return (x[rows] * (w / w.sum())[:, None]).sum(0)


def _moved(side: Side, off: np.ndarray) -> np.ndarray:
    """The places of a side moved out by ``off``; at a corner, where its two faces meet."""
    out = side.p + off[:, None] * side.n
    for k in side.corners:
        two = np.array([side.n[k], side.n[k - 1]])
        out[k] = side.p[k] + np.linalg.solve(two, [off[min(k + 2, side.last[k])], off[k - 1 - min(2, side.last[k - 1] - side.first[k - 1])]])
    return out


def _folded(side: Side, moved: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Which places, once ``moved``, are beyond the corner their side begins at, and the one it ends at."""
    if not len(side.corners):
        return (np.zeros(len(moved), bool),) * 2
    after = np.roll(side.p, -1, 0) - side.p
    after /= np.maximum(np.hypot(*after.T), 1e-12)[:, None]
    begin, end = moved[side.first], moved[(side.last + 1) % len(moved)]
    free = np.ones(len(moved), bool)
    free[side.corners] = False
    return free & (((moved - begin) * after[side.first]).sum(1) < 0.01), free & (((end - moved) * after[side.last]).sum(1) < 0.01)


def _laid(side: Side) -> tuple[list[np.ndarray], np.ndarray]:
    """Where the places of a side go: at the head, on its edge stone by stone; just above, on that edge evened; and further up. And which of them
    are there: those beyond a corner at the head are not, those beyond one above are brought together beside it."""
    edge = _moved(side, side.edge)
    start, stop = _folded(side, edge)
    keep, k, after = ~(start | stop), np.arange(len(side.p)), (side.last + 1) % len(side.p)
    out = [edge]
    for off in (np.maximum(_soft(side, side.edge, EVEN, lowest=True), side.back), side.back):
        there = _moved(side, off)
        start, stop = _folded(side, there)
        for which, corner, count in ((start, side.first, k - side.first), (stop & ~start, after, side.last + 1 - k)):
            way = side.p - side.p[corner]
            way /= np.maximum(np.hypot(*way.T), 1e-12)[:, None]
            there = np.where(which[:, None], there[corner] + way * (0.004 * count)[:, None], there)
        out.append(there)
    return out, keep


def _highest(side: Side, x: np.ndarray, reach: float) -> np.ndarray:
    """``x`` evened over ``reach`` metres, never below itself."""
    return -_soft(side, -x, reach, lowest=True)


def _edge(side: Side, head: Head, middle: np.ndarray, deep: np.ndarray, reach: np.ndarray) -> None:
    """The edge of the preserved face along a side, looked for about ``middle``, no deeper into the wall than ``deep`` nor
    further from the outline than ``reach``."""
    t = np.arange(-REACH, REACH + 1e-9, 0.025)
    z = head.at(side.p[:, None] + t[None, :, None] * side.n[:, None])
    k = int(round(RUN / 2 / 0.025))
    before, after = z[:, np.maximum(np.arange(len(t)) - k, 0)], z[:, np.minimum(np.arange(len(t)) + k, len(t) - 1)]
    fall = before - after
    inside = np.where(t[None] >= -deep[:, None], z, -np.inf)
    crest = np.maximum.accumulate(inside, axis=1)
    below = np.where(np.isfinite(crest), crest - before, 0.0)  # a step lower down is not the head
    cost = 1 - np.clip((fall - 0.1) / 0.5, 0, 1) + 0.6 * np.clip(below - 0.1, 0, 1.5) * (fall > 0.1) + 0.08 * np.abs(t[None] - middle[:, None]) + 4.0 * (t[None] < -deep[:, None]) + 4.0 * (np.abs(t[None]) > reach[:, None] + 1e-6)
    at = _line(cost, t, 4.0, side.corners)
    rows = np.arange(len(at))
    side.found = fall[rows, at] >= TALL
    # where the stone begins to fall: the first place, from inside, lower than what is before it
    window = np.clip(at[:, None] + np.arange(-k - 1, k + 2), 0, len(t) - 1)
    lower = z[rows[:, None], window] < before[rows, at][:, None] - 0.08
    first = np.where(lower.any(1), lower.argmax(1), k + 1)
    edge = np.where(side.found, t[window[rows, first]] - 0.0125, t[at])
    side.edge = np.median(edge[_about(side, 2)], axis=0)


def _across(plan: Polygon, sides: list[Side]) -> list[tuple[np.ndarray, np.ndarray]]:
    """For each place of each side, the place on the other face of the wall, counted over all of them, and how far it is."""
    owner = shapely.STRtree(shapely.points(np.concatenate([s.p for s in sides])))
    edge = plan.boundary
    out = []
    for s in sides:
        unit = s.n
        rays = shapely.linestrings(np.stack([s.p - 0.01 * unit, s.p - WIDE * unit], axis=1))
        hit = shapely.shortest_line(shapely.points(s.p - 0.01 * unit), shapely.intersection(rays, edge))
        some = ~shapely.is_missing(hit) & ~shapely.is_empty(hit)
        far, other = np.full(len(s.p), np.inf), np.full(len(s.p), -1)
        if some.any():
            end = shapely.get_coordinates(hit[some]).reshape(-1, 2, 2)[:, 1]
            far[some] = np.hypot(*(end - s.p[some]).T)
            other[some] = owner.nearest(shapely.points(end))
        out.append((other, far))
    return out


def traced(plan: Polygon, head: Head, reach: float = REACH) -> list[Side]:
    """The sides of ``plan`` with the edge of the preserved faces, looked for within ``reach``, and where the new wall goes above them."""
    plan, head = shapely.orient_polygons(plan), head.solid()
    sides = [_places(r) for r in (plan.exterior, *plan.interiors)]
    across = _across(plan, sides)
    deep = [np.minimum(reach, np.where(np.isfinite(far), 0.7 * far, reach)) for _, far in across]
    wide = [np.minimum(reach, 0.9 * far) for _, far in across]  # a thin wall is near its remains, or what is found is another thing
    for s, d, w in zip(sides, deep, wide):
        _edge(s, head, np.zeros(len(s.p)), d, w)

    def theirs(what: str) -> list[np.ndarray]:
        every = np.concatenate([getattr(s, what) for s in sides])
        return [np.where(other >= 0, every[other], 0) for other, _ in across]

    for s, d, w, opposite, seen in zip(sides, deep, wide, theirs("edge"), theirs("found")):
        share = _soft(s, s.found.astype(float), 0.5)
        if ((share < 0.5) & (seen > 0)).any():  # a face that is buried or fallen goes with the other one: the thickness holds
            _edge(s, head, np.where((share < 0.5) & (seen > 0), np.clip(-_soft(s, opposite, 0.3), -w, w), 0.0), d, w)
    for s, (s.other, s.far) in zip(sides, across):
        far = s.far
        s.end = np.isinf(far) & bool(len(s.corners)) & ((s.last - s.first + 1) * STEP < WIDE)
    for s in sides:
        s.back = np.minimum(_soft(s, np.minimum(s.edge, 0.0), 0.5, lowest=True), 0.0)
    for s, opposite, seen in zip(sides, theirs("back"), theirs("found")):
        alone = (_soft(s, s.found.astype(float), 0.5) < 0.5) & (seen > 0)
        s.back = np.where(alone, np.minimum(-opposite, np.maximum(s.edge, -opposite)), s.back)
        s.back = _soft(s, s.back, 0.3)
    return sides


def _evened(side: Side) -> np.ndarray:
    """Where the preserved face is along a side, without the single stones: the middle one of those within BLOCK, evened over as much; where none is
    found, from the one before to the one after, and back to the outline when they are far apart."""
    there = side.found & ~side.end & (_soft(side, side.found.astype(float), 0.2) > 0.5)
    if not there.any():
        return np.zeros(len(side.p))
    n, at = len(side.p), np.flatnonzero(there)
    where = np.arange(n)
    edge = np.interp(where, at, side.edge[at], **({} if len(side.corners) else {"period": n}))
    gap = np.abs(where[:, None] - at[None])
    gap = (gap if len(side.corners) else np.minimum(gap, n - gap)).min(1) * STEP
    edge = edge * np.clip(2 - gap / FARTHEST, 0, 1)
    edge = np.median(edge[_about(side, int(round(BLOCK / STEP)))], axis=0)
    return _soft(side, _soft(side, edge, BLOCK), BLOCK)


def followed(plan: Polygon, head: Head, reach: float = REACH) -> Polygon:
    """``plan`` moved onto the preserved faces, as a regular curve: for a wall that goes round a place its outer face leads, for another the middle
    between its two. The thickness holds; the wall that goes round is thicker, by THICKER at most, where its preserved inner face is further in.
    ``ValueError`` when that is no plan."""
    if reach > TRACED and traced(plan, head, TRACED)[0].found.mean() > 0.9:  # a plan drawn on the remains is not taken to a step lower down
        reach = TRACED
    for _ in range(3):  # each time from nearer
        sides = traced(plan, head, reach)
        off = [_evened(s) for s in sides]
        every = np.concatenate(off)
        seen = np.concatenate([_soft(s, (s.found & ~s.end).astype(float), 1.0) for s in sides])
        for k, s in enumerate(sides):
            other = np.where(s.other >= 0, -every[s.other], every[:1] * 0)
            if plan.interiors:
                s.edge = off[0] if k == 0 else other
            else:
                mine, theirs = np.maximum(seen[sum(map(len, off[:k])):][:len(s.p)], 1e-3), np.where(s.other >= 0, seen[s.other], 0)
                s.edge = np.where(s.end, 0.0, (off[k] * mine + other * theirs) / (mine + theirs))
            s.edge = _soft(s, s.edge, BLOCK)
        rings = [_moved(s, s.edge) for s in sides]
        out = shapely.simplify(Polygon(rings[0], rings[1:]), 0.004)
        if not out.is_valid:  # past a side that came in, the corner of the next one is a spur
            size, out = out.area, max(shapely.get_parts(out.buffer(0)), key=shapely.area, default=Polygon())
            if out.area < 0.9 * size or len(out.interiors) != len(plan.interiors):
                raise ValueError("no plan on these remains")
        plan = out
    if plan.interiors:
        sides = traced(plan, head, min(reach, THICKER + 0.1))
        rings = [np.array(plan.exterior.coords)[:-1]]
        for s in sides[1:]:
            s.edge = np.clip(s.edge, 0, THICKER)  # further out than that the thickness holds
            rings.append(_moved(s, np.maximum(_evened(s), 0)))
        out = shapely.simplify(Polygon(rings[0], rings[1:]), 0.004)
        plan = out if out.is_valid and not out.is_empty else plan
    return plan


def _upright(side: Side) -> None:
    """The new face on the outline, the same at every height; it comes in, over some metres along the wall, only where it would hang more than
    HANG out of the preserved one."""
    side.face, side.found = side.edge, side.found & ~side.end  # a wall broken before its end is completed up to it
    out = np.where(side.found, np.minimum(side.edge + HANG, 0.0), 0.0)
    out = np.where(_soft(side, side.found.astype(float), 0.2) > 0.5, out, 0.0)  # one place alone is a stone that fell
    side.edge = side.back = np.minimum(_soft(side, out, AWAY, lowest=True), 0.0)


# -- the solid ---------------------------------------------------------------------------------------


@dataclass
class Joint:
    """How a solid stands on its remains: ``found`` the share of its sides with a preserved face below, ``gap`` and ``overlap`` the most,
    in metres, that its lower edge is above and below the stones it is on (95 of 100 places, and the worst), ``aside`` how far its face is from the
    preserved one, ``step`` how much it goes back above, ``ledge`` and ``hang`` how far the preserved face is out of an upright one, and in (median,
    95 of 100, the most), ``into`` the most an upright face comes in from the outline, ``short`` the metres of it where the remains are as high as its top, ``floats``
    those where the ground is lower than it may go."""

    found: float
    gap: tuple[float, float]
    overlap: tuple[float, float]
    aside: tuple[float, float]
    step: float
    short: float
    floats: float
    ledge: tuple[float, float, float] = (0.0, 0.0, 0.0)
    hang: tuple[float, float, float] = (0.0, 0.0, 0.0)
    into: float = 0.0


def _kept(rows: np.ndarray, most: float) -> np.ndarray:
    """Which rows of a closed line in any space make it, within ``most``: Douglas and Peucker."""
    n = len(rows)
    far = int(np.linalg.norm(rows - rows[0], axis=1).argmax())
    line = np.vstack([rows, rows[:1]])
    keep = np.zeros(n + 1, bool)
    keep[[0, far, n]] = True
    left = [(0, far), (far, n)]
    while left:
        a, b = left.pop()
        if b - a < 2:
            continue
        way, q = line[b] - line[a], line[a + 1:b] - line[a]
        share = np.clip(q @ way / max(float(way @ way), 1e-18), 0, 1)
        off = np.linalg.norm(q - share[:, None] * way, axis=1)
        k = int(off.argmax())
        if off[k] > most:
            keep[a + 1 + k] = True
            left += [(a, a + 1 + k), (a + 1 + k, b)]
    return np.flatnonzero(keep[:n])


def _cap(rings: list[np.ndarray]) -> list[list[int]] | None:
    """The triangles of a plan, by the corners of its ``rings`` counted one after the other; None when the rings cross."""
    plan = Polygon(rings[0], rings[1:])
    if not plan.is_valid:
        return None
    at = {tuple(p): k for k, p in enumerate(np.concatenate(rings).tolist())}
    if len(at) < sum(map(len, rings)):
        return None
    return [[at[tuple(p)] for p in shapely.get_coordinates(tri)[:3].tolist()]
            for tri in shapely.get_parts(shapely.orient_polygons(shapely.constrained_delaunay_triangles(plan)))]


def _crossings(rings: list[np.ndarray]) -> np.ndarray:
    """Where the sides of a plan, its ``rings`` (N, 2), meet other than at their corners: points (M, 2)."""
    ends = np.concatenate([np.stack([ring, np.roll(ring, -1, 0)], 1) for ring in rings])
    after = np.concatenate([np.roll(np.arange(len(ring)), -1) + at for ring, at in zip(rings, np.cumsum([0, *map(len, rings[:-1])]))])
    sides = shapely.linestrings(ends)
    a, b = shapely.STRtree(sides).query(sides, predicate="intersects")
    apart = (a < b) & (after[a] != b) & (after[b] != a)
    beside = (after[a] == b) & (shapely.length(shapely.intersection(sides[a], sides[b])) > 1e-9)  # it goes back on itself
    return ends[a[apart | beside]].mean(1)


def standing(plan: Polygon, top: float, head: Head, lowest: float = -math.inf, sink: float = SINK, most: int = FACES, reach: float = REACH,
             upright: bool = True, hold: bool = False) -> tuple[Shape, Joint, list[Side]]:
    """The solid on ``plan`` from the head of the remains up to ``top``, its faces ``upright`` or following the remains;
    ``hold``: the thickness of an upright wall that goes round a place is kept, its inner face moves with the outer one only. ``lowest``: it goes down no further, whatever the ground does.
    The edge of the preserved faces is looked for within ``reach`` of the outline, and nearer to it where the two of a thin wall would meet.
    ``ValueError`` when no plan of it closes, :class:`Covered` when the remains are as high as its top all along."""
    rings = [plan.exterior, *plan.interiors]
    if any(shapely.distance(a, b) < 0.001 for k, a in enumerate(rings) for b in rings[:k]):  # a room that touches another, or the outside: no solid closes there
        plan = max(shapely.get_parts(plan.buffer(-0.002, join_style="mitre")), key=shapely.area)
    for near in (reach, 0.5 * reach, 0.2 * reach, 0.0):
        try:
            return _standing(plan, top, head, lowest, sink, most, near, upright, hold)
        except Covered:
            raise
        except ValueError:
            continue
    raise ValueError("no closed plan on these remains")


def _standing(plan: Polygon, top: float, head: Head, lowest: float, sink: float, most: int, reach: float, upright: bool, hold: bool) -> tuple[Shape, Joint, list[Side]]:
    sides = traced(plan, head, reach)
    under, real = [], []
    if upright:
        for s in sides:
            _upright(s)
        into = -np.concatenate([s.edge for s in sides])
        kept = hold and len(sides) > 1
        for s in sides[1:] if kept else ():
            s.edge = s.back = np.where(s.other >= 0, into[s.other], 0.0)
        for s in () if kept else sides:
            both = -s.edge + np.where(s.other >= 0, into[s.other], 0.0)
            much = np.where(both > THIN * s.far, THIN * s.far / np.maximum(both, 1e-9), 1.0)
            s.edge = s.back = s.edge * _soft(s, much, 0.3, lowest=True)
    for s in sides:
        at = s.edge if not upright else np.where(s.found, np.minimum(s.edge, s.face), s.edge)
        stones = lambda q, at=at, s=s: head.at(_moved(s, at)[:, None] - np.array(q)[None, :, None] * s.n[:, None])  # noqa: E731
        near = stones([0.03, 0.055, 0.08]).max(1)  # the stone, not its rounded lip
        if upright:  # with a ledge before it, the foot of the face is in sight: on the lowest stone there
            near = np.where(s.found & (s.face - s.edge > 0.05), np.minimum(near, stones([-0.02, 0.0, 0.03]).min(1) + LIP), near)
        about = _about(s, max(1, int(round(CRACK / STEP / 2))))
        near = near[about].max(0)[about].min(0)
        real.append(near)
        under.append(np.clip(near - LIP - sink, lowest, top - 0.02))
    if all((u >= top - 0.021).all() for u in under):
        raise Covered("the remains are as high as the top")
    ease = np.array([0.0, 0.35, 0.7, 1.0]) if not upright else np.zeros(0)  # of the height it goes back in, and how far back it is there
    share = ease * ease * (3 - 2 * ease)
    fine, whole = 0.012, False  # metres a side may be from its places: less than it is sunk, at first
    for tries in range(40):
        rings: list[list[np.ndarray]] = [[] for _ in range(len(ease) + 2)]
        for s, u in zip(sides, under):
            (edge, even, back), kept = _laid(s)
            base = np.minimum(_highest(s, u, EVEN) + 0.10, u + 0.5 * (top - u))
            rise = np.minimum(_highest(s, np.maximum(SOON, SLOPE * np.hypot(*(even - back).T)), 0.6), 0.9 * (top - base))
            levels = [np.column_stack([edge, u]), *(np.column_stack([even + (back - even) * k, base + rise * e]) for e, k in zip(ease, share)),
                      np.column_stack([back, np.full(len(u), top)])]
            levels = [level[kept] for level in levels]
            # the line it is simplified by has all that moves it
            keep = _kept(np.column_stack([levels[0], levels[-1][:, :2], 0.5 * levels[1], 0.2 * levels[-2][:, 2:]]) if len(ease) else levels[0], fine)
            for k, level in enumerate(levels):
                rings[k].append(level[keep])
        bottom, upper = (_cap([r[:, :2] for r in ring]) for ring in (rings[0], rings[-1]))
        if bottom is None or upper is None:  # two faces met: there they come nearer to the outline
            met = np.concatenate([_crossings([r[:, :2] for r in ring]) for ring, cap in ((rings[0], bottom), (rings[-1], upper)) if cap is None])
            if not len(met):
                fine *= 0.8
                continue
            for s in sides:
                near = np.hypot(*(s.p[:, None] - met[None]).transpose(2, 0, 1)).min(1) < 0.3 + 0.02 * tries
                less = 1 - 0.5 * _soft(s, near.astype(float), 0.3)
                s.edge, s.back = s.edge * less, s.back * less
            fine *= 0.9  # or the sides of a simpler line did
            continue
        n = sum(len(r) for r in rings[0])
        if 2 * n * (len(rings) - 1) + 3 * len(bottom) + len(upper) <= most:
            whole = True
            break
        fine *= 1.35
    if not whole:
        raise ValueError("no closed plan on these remains")
    v = np.concatenate([np.concatenate(level) for level in rings])
    faces, first = [], 0
    for ring in rings[0]:
        k = np.arange(first, first + len(ring))
        j = np.roll(k, -1)
        for level in range(len(rings) - 1):
            a, b, c, d = (x + n * q for x, q in ((k, level), (j, level), (j, level + 1), (k, level + 1)))
            faces += np.column_stack([a, b, c]).tolist() + np.column_stack([a, c, d]).tolist()
        first += len(ring)
    # within the wall the underside follows the remains too: for the volume, for nothing of it is seen
    tri = np.array(bottom)
    middle = v[tri, :2].mean(1)
    inner = np.clip(np.maximum(head.at(middle) - sink, v[tri, 2].min(1)), lowest, top - 0.02)  # no lower than about it: at an edge the surface falls
    m = np.arange(len(tri)) + len(v)
    v = np.vstack([v, np.column_stack([middle, inner])])
    a, b, c = tri.T
    faces += [t for pair in ((b, a), (c, b), (a, c)) for t in np.column_stack([*pair, m]).tolist()]
    faces += (np.array(upper) + n * (len(rings) - 1)).tolist()
    return (v.tolist(), faces), _joint(sides, under, real, rings[0], top, lowest), sides


def _joint(sides, under, real, lower, top, lowest) -> Joint:
    found, off, aside, short, floats, step = [], [], [], 0.0, 0.0, 0.0
    for s, r, ring in zip(sides, real, lower):
        line = shapely.linestrings(np.vstack([ring, ring[:1]]))
        flat = shapely.force_2d(line)
        (edge, *_), there = _laid(s)
        at, held = shapely.points(edge), s.found & there
        along = np.r_[0, np.cumsum(np.hypot(*np.diff(np.vstack([ring, ring[:1]])[:, :2], axis=0).T))]
        z = np.interp(shapely.line_locate_point(flat, at), along, np.r_[ring[:, 2], ring[0, 2]])
        free = r < top - 0.02
        found.append(s.found)
        near = r[_about(s, 1)]  # beside a broken end a hand's breadth along is metres in height
        off.append((np.maximum(z - near.max(0), 0) - np.maximum(near.min(0) - z, 0))[free & held])
        aside.append(shapely.distance(flat, at)[held])
        short += float((~free).sum()) * STEP
        floats += float((r < lowest - 0.05).sum()) * STEP if math.isfinite(lowest) else 0.0
        step = max(step, float(np.max((s.edge - s.back)[s.found], initial=0.0)))
    off, aside = np.concatenate(off), np.concatenate(aside)
    more = {}
    if sides[0].face is not None:
        out = np.concatenate([(s.face - s.edge)[s.found] for s in sides])
        three = lambda x: tuple(round(float(q), 4) for q in (np.median(x), np.percentile(x, 95), x.max())) if len(x) else (0.0, 0.0, 0.0)  # noqa: E731
        more = {"ledge": three(np.maximum(out, 0)), "hang": three(np.maximum(-out, 0)), "into": round(float(max(-s.edge.min() for s in sides)), 3)}
    two = lambda x: (round(float(np.percentile(x, 95)), 4), round(float(x.max()), 4)) if len(x) else (0.0, 0.0)  # noqa: E731
    return Joint(round(float(np.concatenate(found).mean()), 3), two(np.maximum(off, 0)), two(np.maximum(-off, 0)), two(aside),
                 round(step, 3), round(short, 2), round(floats, 2), **more)


# -- what hides the remains ---------------------------------------------------------------------------


def faces(head: Head, within, spacing: float = 0.1) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Places on the preserved faces within the plan ``within``: the points, the ways they look (level), the area each stands for and
    whether it looks out, away from the middle of the plan. The broken ends of a wall, which look along it, are no faces: what is missing
    goes against them."""
    z, cell = head.z, head.cell
    every = max(1, int(round(spacing / cell)))
    smooth = cv2.GaussianBlur((z - np.nanmin(z)).astype(np.float32), (0, 0), 0.06 / cell)
    gy, gx = np.gradient(smooth)
    reach = int(round(RUN / cell)) | 1
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1))
    base = float(np.nanmin(z))
    crest, foot = cv2.dilate((z - base).astype(np.float32), disc) + base, cv2.erode((z - base).astype(np.float32), disc) + base
    points, ways, areas = [], [], []
    for axis in (0, 1):
        a, b = (z[:, :-1], z[:, 1:]) if axis == 0 else (z[:-1], z[1:])
        drop = np.abs(a - b)
        row, col = np.nonzero(drop > 1.7 * cell)
        chosen = (row if axis == 0 else col) % every == 0
        row, col = row[chosen], col[chosen]
        top, low = np.maximum(a, b)[row, col], np.minimum(a, b)[row, col]
        r2, c2 = (row, col + 1) if axis == 0 else (row + 1, col)
        high, ground = np.maximum(crest[row, col], crest[r2, c2]), np.minimum(foot[row, col], foot[r2, c2])
        n = np.maximum(1, np.ceil((top - low) / spacing)).astype(int)
        k = np.repeat(np.arange(len(row)), n)
        part = (np.arange(len(k)) - np.repeat(np.cumsum(n) - n, n) + 0.5) / n[k]
        h = low[k] + (top - low)[k] * part
        keep = (high[k] - ground[k] >= TALL) & (h <= high[k] - 0.10)  # below the head: a stone of the crest is no face
        k, h = k[keep], h[keep]
        x = head.x0 + cell * (col[k] + (1.0 if axis == 0 else 0.5))
        y = head.y0 + cell * (row[k] + (0.5 if axis == 0 else 1.0))
        way = -np.column_stack([gx[row[k], col[k]], gy[row[k], col[k]]])
        size = np.hypot(*way.T)
        way = np.where(size[:, None] > 1e-9, way / np.maximum(size, 1e-9)[:, None], 0)
        points.append(np.column_stack([x, y, h]))
        ways.append(way)
        areas.append((top - low)[k] / n[k] * spacing * np.abs(way[:, axis]))
    points, ways, areas = np.concatenate(points), np.concatenate(ways), np.concatenate(areas)
    keep = (areas > 0) & shapely.intersects_xy(within, *points[:, :2].T)
    points, ways, areas = points[keep], ways[keep], areas[keep]
    steps = np.arange(0.1, 2.51, 0.1)

    def far(way):  # how far the wall goes on that way, at the height of the point and from a little within
        on = head.at(points[:, None, :2] - 0.15 * ways[:, None] + steps[None, :, None] * way[:, None]) > points[:, None, 2] - 0.02
        return np.where(on.all(1), steps[-1], steps[on.argmin(1)])

    aside = np.column_stack([-ways[:, 1], ways[:, 0]])
    into, along = far(-ways), far(aside) + far(-aside)
    keep = (into <= 0.5 * along) | (into >= steps[-1]) & (along >= 3.0)  # or it holds a fill
    points, ways, areas = points[keep], ways[keep], areas[keep]
    centre = shapely.get_coordinates(within.convex_hull.centroid)[0]
    return points, np.column_stack([ways, np.zeros(len(ways))]), areas, ((points[:, :2] - centre) * ways).sum(1) > 0


def struck(shape: Shape, origins, ways, reach: float) -> np.ndarray:
    """Whether a ray from each of ``origins`` meets the triangles of ``shape`` within ``reach``."""
    v = np.asarray(shape[0], float)
    tri = v[np.array([(f[0], f[k], f[k + 1]) for f in shape[1] for k in range(1, len(f) - 1)])]
    origins, ways = np.asarray(origins, float), np.asarray(ways, float)
    out = np.zeros(len(origins), bool)
    low, high = tri.min(1), tri.max(1)
    order = np.lexsort((np.floor(origins[:, 1]), np.floor(origins[:, 0])))
    for part in np.array_split(order, max(1, len(order) // 64)):
        o, w = origins[part], ways[part]
        ends = np.stack([o, o + w * reach])
        t = tri[((high >= ends.min((0, 1)) - 1e-6) & (low <= ends.max((0, 1)) + 1e-6)).all(1)]
        if not len(t):
            continue
        a, e1, e2 = t[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
        h = np.cross(w[:, None], e2[None])
        det = (h * e1).sum(2)
        ok = np.abs(det) > 1e-12
        f = 1 / np.where(ok, det, 1)
        s = o[:, None] - a[None]
        u = f * (s * h).sum(2)
        q = np.cross(s, e1[None])
        k = f * (w[:, None] * q).sum(2)
        d = f * (e2[None] * q).sum(2)
        out[part] = (ok & (u >= 0) & (k >= 0) & (u + k <= 1) & (d > 0) & (d <= reach)).any(1)
    return out


def hidden(found, meets, reach: float = BEFORE) -> dict:
    """How much of the preserved ``faces`` is behind a solid that is no more than ``reach`` before them: ``meets(origins, ways, reach)`` says which rays do. Shares from 0 to 1, of all and of
    those seen from ``outside`` and ``inside`` (None where there are none), and the ``area`` in square metres."""
    points, ways, areas, out = found
    if not len(points):
        return {"share": None, "outside": None, "inside": None, "area": 0.0}
    behind = np.asarray(meets(points + 0.01 * ways, ways, reach), bool)
    share = lambda of: round(float(areas[of & behind].sum() / areas[of].sum()), 4) if areas[of].sum() > 0 else None  # noqa: E731
    return {"share": share(np.ones(len(areas), bool)), "outside": share(out), "inside": share(~out), "area": round(float(areas.sum()), 2)}


__all__ = ["Covered", "Head", "Joint", "Side", "raster", "traced", "followed", "standing", "faces", "struck", "hidden", "SINK", "CELL", "REACH", "FACES"]

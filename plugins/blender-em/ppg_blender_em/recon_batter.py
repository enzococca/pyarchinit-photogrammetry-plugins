"""Walls that lean: the plan of a battered solid at another height, the height at which its faces meet, and the batter of the
remains read from their outlines at several heights.

Every side of a plan moves parallel to itself, and a corner along the mitre of its two sides: the faces stay plane, with the lean
asked, and the two ends of a solid have the same corners. Only numbers: nothing here knows of Blender."""
from __future__ import annotations

from typing import NamedTuple

import numpy as np
import shapely
from shapely.geometry import MultiPolygon, Polygon

AWAY = 0.10  # metres: how far a plan may be simplified for its faces not to meet, and no more than a tenth of the wall
APART = 0.001  # metres: what is left of a wall, or of a room, where a solid stops
LEVELS = 24  # of the remains, where their outline is read
FOOT = 1 / 3  # of the height of the remains, where the rubble lies: the batter is measured above it
LOW = 0.30  # metres: on less than this no batter is measured
ROUGH = 5.0  # degrees: faces that lean so differently have no batter
SECTORS = 12  # of the way round the faces: how differently they lean
DIFFER, BEYOND = 2.0, 20.0  # degrees between two faces: less is the same batter, more is a face that has come away


# -- a solid that leans ----------------------------------------------------------------------------

def _rings(plan) -> tuple[list[np.ndarray], list[bool]]:
    """The corners of the rings of ``plan``, the solid on the left of each, and which of them are holes."""
    out, holes = [], []
    for part in shapely.get_parts(shapely.orient_polygons(plan)):
        for k, ring in enumerate((part.exterior, *part.interiors)):
            out.append(shapely.get_coordinates(ring)[:-1])
            holes.append(k > 0)
    return out, holes


def _inwards(ring: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For each side of ``ring``, from its corner to the next: its direction and the one into the solid."""
    along = np.roll(ring, -1, 0) - ring
    along /= np.hypot(*along.T)[:, None]
    return along, np.column_stack([-along[:, 1], along[:, 0]])


def _ways(ring: np.ndarray) -> np.ndarray:
    """Where each corner goes when the sides move one metre into the solid."""
    _, b = _inwards(ring)
    a = np.roll(b, 1, 0)
    return (a + b) / np.maximum(1 + (a * b).sum(1), 1e-9)[:, None]


def moved(ring: np.ndarray, by: float) -> np.ndarray:
    """``ring`` with its sides ``by`` metres into the solid, which is on its left."""
    return ring + by * _ways(ring)


def meeting(plan, outer: float, inner: float) -> float:
    """How much a solid on ``plan`` may rise before two of its faces meet; ``outer`` and ``inner`` are how far its outer faces
    and those of its rooms go into the wall at every metre. Infinite when they never do."""
    rings, holes = _rings(plan)
    rates = np.concatenate([np.full(len(r), inner if hole else outer) for r, hole in zip(rings, holes)])
    p, v = np.concatenate(rings), np.concatenate([_ways(r) for r in rings]) * rates[:, None]
    along, into = (np.concatenate(k) for k in zip(*map(_inwards, rings)))
    first = np.cumsum([0, *map(len, rings)])
    after = np.concatenate([np.roll(np.arange(len(r)), -1) + k for r, k in zip(rings, first)])
    with np.errstate(divide="ignore", invalid="ignore"):
        # a side that gets to nothing
        length, grows = ((p[after] - p) * along).sum(1), ((v[after] - v) * along).sum(1)
        found = [np.where(grows < -1e-12, length / -grows, np.inf)]
        for k in range(len(p)):  # a side that meets a corner of another
            far, comes = (p - p[k]) @ into[k], v @ into[k] - rates[k]
            at = np.where(far * comes < 0, -far / comes, np.inf)
            at[[k, after[k]]] = np.inf
            where = ((p + v * at[:, None]) - (p[k] + v[k] * at[:, None])) @ along[k]
            found.append(np.where((where > -1e-9) & (where < length[k] + grows[k] * at + 1e-9), at, np.inf))
    return float(min(f.min() for f in found))


def margin(*rates: float) -> float:
    """How far below the height where its faces meet a solid stops."""
    return max(0.01, APART / max(map(abs, rates)))


def fitted(plan, outer: float, inner: float, rise: float) -> tuple[Polygon | MultiPolygon, float, float]:
    """``plan`` made so simple that its faces do not meet within ``rise``, how far from it that is, and how much the solid may
    rise: a plan read from a survey has sides of a few centimetres, which a lean brings to nothing. Within AWAY, also for the holes
    and the pieces that are smaller; else as far as it goes."""
    large = [Polygon(p.exterior, [r for r in p.interiors if Polygon(r).area >= AWAY**2]) for p in shapely.get_parts(plan) if p.area >= AWAY**2]
    plan = plan if not large else large[0] if len(large) == 1 else MultiPolygon(large)
    best, tolerance, count = None, 0.0, shapely.get_num_interior_rings(shapely.get_parts(plan)).sum()
    limit = min(AWAY, 0.2 * plan.area / plan.length)
    while True:
        found = plan.simplify(tolerance) if tolerance else plan
        if found.is_valid and len(shapely.get_parts(found)) == len(shapely.get_parts(plan)) and \
                shapely.get_num_interior_rings(shapely.get_parts(found)).sum() == count:
            high = meeting(found, outer, inner) - margin(outer, inner)
            if best is None or high > best[2] + 1e-9:
                best = found, tolerance, high
            if high >= rise:
                break
        if tolerance >= limit:
            break
        tolerance = min(limit, max(0.002, tolerance * 1.4))
    found, tolerance, high = best
    return found, float(shapely.hausdorff_distance(found.boundary, plan.boundary, 0.1)) if tolerance else 0.0, high


# -- the remains -----------------------------------------------------------------------------------

def _welded(vertices, faces) -> tuple[np.ndarray, np.ndarray]:
    """The same mesh with each corner once: a file may have one for every face it is of."""
    v, at = np.unique(np.round(np.asarray(vertices, float), 6), axis=0, return_inverse=True)
    return v, at.reshape(-1)[np.asarray(faces, np.int64)]


def section(vertices, faces, z: float):
    """The plan of a solid at the height ``z``, with its holes and all its stretches; empty where it has nothing."""
    return _cut(*_welded(vertices, faces), z)


def _cut(v: np.ndarray, f: np.ndarray, z: float):
    up = v[f][:, :, 2] >= z
    f, up = f[(some := up.any(1) & ~up.all(1))], up[some]
    if not len(f):
        return MultiPolygon()
    after = np.roll(up, -1, 1)
    ends = []
    for crossing in (~up & after, up & ~after):  # each triangle has one side that goes up through the level, and one that comes down
        k, row = crossing.argmax(1), np.arange(len(f))
        a, b = np.sort(np.column_stack([f[row, k], f[row, (k + 1) % 3]]), 1).T
        share = ((z - v[a, 2]) / (v[b, 2] - v[a, 2]))[:, None]
        ends.append(np.round(v[a, :2] + share * (v[b, :2] - v[a, :2]), 6))
    lines = np.stack(ends, 1)
    lines = lines[np.hypot(*(lines[:, 1] - lines[:, 0]).T) > 0]
    cells = shapely.get_parts(shapely.polygonize([shapely.union_all(shapely.linestrings(lines), grid_size=1e-6)])) if len(lines) else []
    cells = [c for c in cells if c.area > 1e-8]
    if not cells:
        return MultiPolygon()
    # inside is where the lines go round: solids that overlap are one
    x, y = shapely.get_coordinates(shapely.point_on_surface(cells)).T
    (x0, y0), (x1, y1) = lines[:, 0].T, lines[:, 1].T
    inside = []
    for px, py in zip(x, y):
        cross = (y0 > py) != (y1 > py)
        beyond = x0[cross] + (py - y0[cross]) / (y1[cross] - y0[cross]) * (x1[cross] - x0[cross]) > px
        inside.append(np.where(y1[cross] > y0[cross], 1, -1)[beyond].sum() != 0)
    return shapely.union_all(np.array(cells, object)[np.array(inside)])


def _rooms(plan) -> int:
    """The holes of ``plan`` that are more than a missing stone."""
    return sum(Polygon(r).area > 0.05 for p in shapely.get_parts(plan) for r in p.interiors)


def _wider(plan, by: float):
    """``plan`` and what is within ``by`` of it, near enough."""
    return plan.simplify(by / 20).buffer(by, quad_segs=4)


class Remains:
    """What stands of a wall, by its plans at several heights."""

    def __init__(self, vertices, faces):
        self.mesh = v, f = _welded(vertices, faces)
        heights = v[np.unique(f), 2]
        self.low, self.high = float(heights.min()), float(heights.max())
        self._found: dict = {}
        self.top = self._top()

    def at(self, z: float):
        """The plan at ``z``, kept a hair within the remains."""
        hair = min(0.001, (self.high - self.low) / 10)
        z = round(min(max(z, self.low + hair), self.high - hair), 6)
        if z not in self._found:
            self._found[z] = _cut(*self.mesh, z).simplify(1e-5)
        return self._found[z]

    def _stands(self, z: float, below: list[float]) -> bool:
        """Whether the remains at ``z`` are still whole: each plan below, but for a hundredth, lies no farther from it than it is deep,
        and no room of it has come open. A face that leans stays near; where a wall has fallen, what is below is left without
        anything above."""
        plan = self.at(z)
        return not plan.is_empty and all(_rooms(self.at(b)) <= _rooms(plan) and self.at(b).difference(_wider(plan, z - b)).area <= 0.01 * self.at(b).area
                                         for b in below if b < z)

    def _top(self) -> float | None:
        """The height up to which the remains are whole; None when they do not stand: a layer, a heap."""
        size = self.high - self.low
        if size < 0.02:
            return None
        below = [self.low + size * k for k in np.linspace(FOOT, 1, LEVELS)]
        top = next((k for k in range(LEVELS - 1, -1, -1) if self._stands(below[k], below)), 0)
        top, foot = below[top], self.at(self.low + size * 0.05)
        return top if foot.difference(_wider(self.at(top), top - self.low)).area <= 0.1 * foot.area else None

    def plan(self, z: float):
        """The plan to start a solid from at ``z``, and the height it is of: no higher than the remains are whole, nor so low
        that their uneven foot has gaps. The small hollows of an uneven top are not holes of the plan, nor a stone that stands out of it a stretch."""
        z = min(max(z, self.low), self.top)
        whole = self.at(self.top)
        for k in np.linspace(z, self.top, 8):
            if whole.difference(self.at(k)).area <= 0.02 * whole.area:
                return self._full(self.at(k)), float(k)
        return self._full(whole), self.top

    def _full(self, plan):
        below = self.at(self.low + FOOT * (self.high - self.low))
        wider = [p for p in shapely.get_parts(below) if p.area > 0.05]
        parts = [Polygon(p.exterior, [r for r in p.interiors if (hole := Polygon(r)).area > 0.05 or hole.intersection(below).area < hole.area / 2])
                 for p in shapely.get_parts(plan) if p.area > 0.05 or not any(w.intersects(p) for w in wider)] or [*shapely.get_parts(plan)]
        return parts[0] if len(parts) == 1 else MultiPolygon(parts)


class Apart(NamedTuple):
    """The faces lean differently, from ``low`` to ``high`` degrees: one leans and the one behind it does not, or the whole wall is tilted."""

    low: float
    high: float


def _faces(plan, circle) -> dict[str, np.ndarray]:
    """Points at even steps along the outer faces of ``plan`` and along the inner ones, each with the way the face looks to: those of
    its rooms and, of a stretch of a curved wall, the side of its centre. ``circle(stretch)`` gives its circle, or None."""
    step = max(0.02, plan.length / 900)
    out: dict[str, list] = {"outer": [], "inner": []}
    for part in shapely.get_parts(shapely.orient_polygons(plan)):
        for k, ring in enumerate((part.exterior, *part.interiors)):
            at = np.arange(step / 2, ring.length, step)
            edge, before, after = (shapely.get_coordinates(shapely.line_interpolate_point(ring, (at + by) % ring.length)) for by in (0, -0.15, 0.15))
            along = after - before
            edge = np.column_stack([edge, np.column_stack([along[:, 1], -along[:, 0]]) / np.maximum(np.hypot(*along.T), 1e-9)[:, None]])
            found = circle(part) if circle and not part.interiors else None
            if not found or "inner_radius" not in found:
                out["inner" if k else "outer"].append(edge)
                continue
            far, low, high = np.hypot(*(edge[:, :2] - found["centre"]).T), found["inner_radius"], found["outer_radius"]
            out["outer"].append(edge[far > (low + 3 * high) / 4])
            out["inner"].append(edge[far < (3 * low + high) / 4])
    return {side: np.concatenate(points) for side, points in out.items() if sum(map(len, points))}


def _apart(leans: np.ndarray, looks: np.ndarray) -> Apart | None:
    """Whether faces that ``leans`` so many degrees, stretch by stretch, and look to ``looks`` have no one batter: the lean goes with the
    way they look, or they are of two kinds."""
    far = np.percentile(leans, [8, 92])
    if not DIFFER <= far[1] - far[0] <= BEYOND:
        return None
    off = leans - leans.mean()
    rows = np.column_stack([np.ones(len(leans)), looks])
    tilted = (off**2).sum() > 0 and ((leans - rows @ np.linalg.lstsq(rows, leans, rcond=None)[0])**2).sum() < 0.35 * (off**2).sum()
    k = np.sort(leans)
    two = [(a, b) for n in range(2, len(k) - 1) if (a := k[:n]).mean() + DIFFER < (b := k[n:]).mean()]
    kinds = any(b.mean() - a.mean() > 4 * np.sqrt((((a - a.mean())**2).sum() + ((b - b.mean())**2).sum()) / len(k)) for a, b in two)
    return Apart(*map(float, far)) if tilted or kinds else None


def measured(remains: Remains, circle=None) -> dict[str, tuple[float, float] | Apart | str]:
    """The batter of the ``outer`` and of the ``inner`` faces of what stands, in degrees, and how much it changes from stretch
    to stretch; :class:`Apart` where one does not describe them, "low" or "rough" where there is none to tell. ``circle``: see
    :func:`_faces`."""
    levels = np.linspace(remains.low + FOOT * (remains.top - remains.low), remains.top, 10)
    levels, high = levels[:-1], levels[-1] - levels[0]  # not at the very top, where a survey cuts the edge
    plans = [remains.at(z) for z in levels]
    out: dict = {}
    for side, points in _faces(remains.plan(levels[-1])[0], circle).items():
        if high < LOW:
            out[side] = "low"
            continue
        places = shapely.points(points[:, :2])
        off = []
        for plan in plans:  # how far into the wall of below each point is
            shapely.prepare(plan)
            off.append(shapely.distance(plan.boundary, places) * np.where(shapely.contains(plan, places), 1, -1))
        a, b = np.triu_indices(len(levels), 1)
        slope = np.median((np.array(off)[b] - np.array(off)[a]) / (levels[b] - levels[a])[:, None], axis=0)  # of every two levels: one that is cut counts little
        leans = np.degrees(np.arctan(-slope))
        around = np.array([np.median(k) for k in np.array_split(leans, SECTORS) if len(k)])
        stretches = [k for k in np.array_split(np.arange(len(leans)), 2 * SECTORS) if len(k) and np.hypot(*points[k, 2:].mean(0)) > 0.8]  # no corner within
        if len(stretches) > 4 and (apart := _apart(np.array([np.median(leans[k]) for k in stretches]), np.array([points[k, 2:].mean(0) for k in stretches]))):
            out[side] = apart
            continue
        low, high = np.percentile(around, [16, 84])
        spread = float(high - low) / 2
        out[side] = "rough" if spread > ROUGH else (float(np.median(around)), spread)
    return out


__all__ = ["AWAY", "Apart", "LOW", "Remains", "fitted", "margin", "measured", "meeting", "moved", "section"]

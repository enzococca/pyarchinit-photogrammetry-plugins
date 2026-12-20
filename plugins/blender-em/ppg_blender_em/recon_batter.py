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
STONE = 0.05  # square metres: less is a missing stone, or a lone one
SURE, TRUE, NOISE = 1.0, 1.5, 0.3  # degrees: how far off the lean of a whole may be, how far from it the faces, and how far they always are
UPRIGHT = 0.02  # metres at every metre: what a survey from above gives of a face that overhangs is no more than this
CUT, STILL = 0.9, 0.001  # of the edge of a plan, and metres: where so much of it does not move from level to level, the sides are those of a cut
DIFFER, BEYOND = 2.0, 20.0  # degrees between two faces: less is the same batter, more is a face that has come away
OPEN = 0.25  # of a ring: where more is gone, what is left does not tell a lean from a batter
CURVED, SIDES = 0.7, 4  # a wall is curved when the four ways most of its faces look to, 35 degrees wide each, hold less than this of them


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
    return sum(Polygon(r).area > STONE for p in shapely.get_parts(plan) for r in p.interiors)


def _edge(plan, rooms: bool = False):
    """The outer edge of ``plan``, or that of its ``rooms``, specks left out."""
    parts = [p for p in shapely.get_parts(plan) if p.area > STONE]
    return shapely.union_all([r for p in parts for r in (p.interiors if rooms else [p.exterior])])


def _still(foot, edge, by: float) -> float:
    """How much of an ``edge`` is where that of the ``foot`` is, within ``by``."""
    return edge.intersection(foot.buffer(by)).length / edge.length if edge.length else 0.0


def _cut_on(foot, edge, cell: float) -> bool:
    """Whether an ``edge`` is the one of the ``foot`` still, so that the sides between them are those of a cut. One drawn just out of the
    top goes down by a ``cell`` or two of the survey."""
    upright, within, near = (_still(foot, edge, max(STILL, by * cell)) for by in (0, 1.05, 2.1))
    return within >= CUT or upright >= CUT / 2 and near >= CUT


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
        self.axis = None  # how it leans, once it was asked: () when it does not
        self.top = self._top()
        up = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        steep = up[:, 2] / np.maximum(np.hypot(*up.T[:2]), 1e-12)
        self.overhangs = bool(((-1 < steep) & (steep < -1e-3) & (np.hypot(*up.T[:2]) > 1e-4)).any())  # a face that looks down: no survey from above has one
        # a proxy of the program stands on the cells of its survey
        steps = np.diff(np.unique(np.round(v[:, 0], 3)))
        self.cell = float(np.median(steps)) if len(steps) > 8 and np.percentile(steps, 90) - steps.min() < 0.002 else 0.0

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

    def levels(self) -> tuple[np.ndarray, bool]:
        """The heights the faces are measured at: above the rubble, and not at the very top, where a survey cuts the edge. Also whether
        the sides are only those of the outline the remains were cut on. Where it is inside their foot the sides are upright, whatever the
        wall does, up to where the wall comes away from them: what is above counts, when at least half of the levels are there."""
        levels = np.linspace(self.low + FOOT * (self.top - self.low), self.top, 10)[:-1]
        foot, *edges = (_edge(self.at(z)) for z in levels)
        since = max((k for k, edge in enumerate(edges, 1) if _still(foot, edge, STILL) >= CUT), default=0)
        cut = len(levels) - since < 5 or since > 0 and self.top - levels[since] < LOW or _cut_on(foot, edges[-1], self.cell)
        return levels if cut else levels[since:], cut

    def lower(self, plan, z: float) -> int:
        """How many stretches stand beside the ``plan`` at ``z`` without reaching it: it has nothing of them."""
        foot = self.low + FOOT * (self.high - self.low)
        return sum(p.area >= max(AWAY**2, 4 * self.cell**2) - 1e-9 and p.distance(plan) > (z - foot) / 4 for p in shapely.get_parts(self.at(foot))) if z > foot else 0

    def _full(self, plan):
        below = self.at(self.low + FOOT * (self.high - self.low))
        wider = [p for p in shapely.get_parts(below) if p.area > STONE]
        parts = [Polygon(p.exterior, [r for r in p.interiors if (hole := Polygon(r)).area > STONE or hole.intersection(below).area < hole.area / 2])
                 for p in shapely.get_parts(plan) if p.area > STONE or not any(w.intersects(p) for w in wider)] or [*shapely.get_parts(plan)]
        return parts[0] if len(parts) == 1 else MultiPolygon(parts)


class Apart(NamedTuple):
    """The faces lean differently, from ``low`` to ``high`` degrees: one leans and the one behind it does not, or the whole wall is tilted."""

    low: float
    high: float


class Faces(NamedTuple):
    """Points at even steps along the edges of a plan."""

    places: np.ndarray  # x, y
    looks: np.ndarray  # the way the face looks to
    room: np.ndarray  # whether it is on the edge of a room
    inner: np.ndarray  # the same, and the side of its centre of a stretch of a curved wall
    ends: np.ndarray  # the short sides of such a stretch, which are of neither face, and the faces near them
    opening: np.ndarray  # how much of the ring of such a stretch is gone

    def of(self, which) -> Faces:
        return Faces(*(k[which] for k in self))


class _Bent(NamedTuple):
    """What is left of a ring that no circle fits, as an oval tower with a gap: it goes round ``centre`` from ``start`` over ``span``
    degrees, anticlockwise from x, and its wall is about ``thick``."""

    centre: np.ndarray
    start: float
    span: float
    thick: float


def _bent(part: Polygon, edge: np.ndarray, looks: np.ndarray) -> _Bent | None:
    """``part``, which has no room, when it is a curved wall that goes round a centre outside it: ``edge`` and ``looks`` are its faces. The
    centre is that of the circle nearest to them, which what is gone of an oval does not move much; the centre of the hull goes towards
    what is left, and from there a gap looks smaller. Not walls of straight sides, as an L or a U: their ends are faces as the others."""
    rows = np.column_stack([2 * edge, np.ones(len(edge))])
    centre = np.linalg.lstsq(rows, (edge**2).sum(1), rcond=None)[0][:2]
    if not np.isfinite(centre).all() or part.buffer(part.area / part.length).contains(shapely.Point(centre)):
        return None
    turns = np.sort(np.degrees(np.arctan2(*(edge - centre).T[::-1])) % 360)
    gaps = np.diff(np.append(turns, turns[0] + 360))
    widest = int(gaps.argmax())
    if gaps[widest] < 10:
        return None
    ways, left = np.histogram(np.degrees(np.arctan2(*looks.T[::-1])) % 360, 72, (0, 360))[0].astype(float), 0.0
    for _ in range(SIDES):
        k = int(ways.argmax())
        near = np.arange(k - 3, k + 4) % len(ways)
        left, ways[near] = left + ways[near].sum(), 0
    if left >= CURVED * len(looks):
        return None
    return _Bent(centre, float(turns[(widest + 1) % len(turns)]), 360 - float(gaps[widest]), 2 * part.area / part.length)


def _faces(plan, circle=None) -> Faces:
    """The faces of ``plan``. ``circle(stretch)`` gives the circle of a curved wall, or None: then what is left of a ring is found
    by how far it goes round (see :func:`_bent`)."""
    parts = [Polygon(p.exterior, [r for r in p.interiors if Polygon(r).area > STONE]) for p in shapely.get_parts(shapely.orient_polygons(plan))]
    parts = [p for p in parts if p.area > STONE] or parts  # the bits of a rough top are no walls, nor the gaps of its stones rooms
    step = max(0.02, sum(p.length for p in parts) / 900)
    out = []
    for part in parts:
        found = circle(part) if circle and not part.interiors else None
        for k, ring in enumerate((part.exterior, *part.interiors)):
            at = np.arange(step / 2, ring.length, step)
            edge, before, after = (shapely.get_coordinates(shapely.line_interpolate_point(ring, (at + by) % ring.length)) for by in (0, -0.15, 0.15))
            along = after - before
            looks = np.column_stack([along[:, 1], -along[:, 0]]) / np.maximum(np.hypot(*along.T), 1e-9)[:, None]
            inner, ends, opening = np.full(len(at), k > 0), np.zeros(len(at), bool), np.zeros(len(at))
            if found and "inner_radius" in found:
                away = edge - found["centre"]
                far = np.hypot(*away.T)
                inner, ends = far < (found["inner_radius"] + found["outer_radius"]) / 2, np.abs((looks * away).sum(1)) < 0.8 * far
                span = found["to_deg"] - found["from_deg"]
                if span < 360:  # where the wall is gone the ends slope down: the faces within a thickness of the wall of them are not whole
                    off = (np.degrees(np.arctan2(*away.T[::-1])) - found["from_deg"]) % 360
                    near = np.radians(np.clip(np.minimum(off, span - off), 0, None)) * found["outer_radius"]
                    ends, opening = ends | (near < found["outer_radius"] - found["inner_radius"]), np.full(len(at), 1 - span / 360)
            elif circle and not found and not part.interiors and len(at) > 8 and (bent := _bent(part, edge, looks)):
                away = edge - bent.centre  # the same without a circle: the inner face is the one that looks to the middle
                off = (np.degrees(np.arctan2(*away.T[::-1])) - bent.start) % 360
                near = np.radians(np.clip(np.minimum(off, bent.span - off), 0, None)) * np.hypot(*away.T)
                inner, ends, opening = (looks * away).sum(1) < 0, near < bent.thick, np.full(len(at), 1 - bent.span / 360)
            out.append(Faces(edge, looks, np.full(len(at), k > 0), inner, ends, opening))
    return Faces(*map(np.concatenate, zip(*out)))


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


class Around(NamedTuple):
    """The faces of what stands, point by point: where they are at the top, the way they look to, which are the inner ones, and how far
    each goes into the wall at every metre of height."""

    places: np.ndarray
    looks: np.ndarray
    inner: np.ndarray
    rates: np.ndarray
    opening: float = 0.0  # how much of a ring is gone, the most of its stretches


def _behind(face: Faces, edge: Faces, shift) -> np.ndarray:
    """How far each point of ``face`` is inside the same face of another level, ``edge``, put back by ``shift``: the one that looks
    the same way. The nearest of all is the one behind, once a thin wall has shifted."""
    way = edge.places + shift - face.places[:, None]
    same = (face.looks @ edge.looks.T > 0.5) & (face.room[:, None] == edge.room)
    near = np.where(same, (way**2).sum(2), np.inf).argmin(1)
    off = (way[np.arange(len(near)), near] * edge.looks[near]).sum(1)
    return np.where(same.any(1), off, np.nan)


def around(remains: Remains, circle=None) -> Around:
    """How each face of what stands leans. ``circle``: see :func:`_faces`."""
    levels, _ = remains.levels()
    face = _faces(remains.plan(levels[-1])[0], circle)
    opening = float(face.opening.max(initial=0.0))
    face, edges = face.of(~face.ends), [_faces(remains.at(z)) for z in levels]
    a, b = np.triu_indices(len(levels), 1)
    aside = np.zeros(2)  # metres the whole goes at every metre: with that put back, each point is in front of its own place below
    for _ in range(3):
        off = np.array([_behind(face, edge, aside * (levels[-1] - z)) for z, edge in zip(levels, edges)])
        rates = (off[a] - off[b]) / (levels[b] - levels[a])[:, None]
        some = np.isfinite(rates).any(0)  # a bit of wall may have nothing of its own below
        face, rates = face.of(some), np.nanmedian(rates[:, some], axis=0)  # of every two levels: one that is cut counts little
        if not len(rates):
            break
        rates -= face.looks @ aside
        aside = -np.linalg.lstsq(np.column_stack([~face.inner, face.inner, face.looks]).astype(float), rates, rcond=None)[0][2:]
    return Around(face.places, face.looks, face.inner, rates, opening)


class Lean(NamedTuple):
    """The whole leans, as a tower whose ground has given way: so many ``degrees`` from the vertical ``towards`` a direction, a bearing
    from north, clockwise. ``hidden``: some faces overhang, and a survey from above reads them upright. ``least``: what is seen may also
    be so much less of a lean, the rest being batter; None when it may not."""

    degrees: float
    towards: float
    hidden: bool
    least: float | None = None

    def way(self) -> np.ndarray:
        """How far the plan goes aside at every metre of height."""
        k = np.radians(self.towards)
        return np.tan(np.radians(self.degrees)) * np.array([np.sin(k), np.cos(k)])


def _lean(way: np.ndarray) -> float:
    """The degrees of a whole that goes aside by ``way`` at every metre."""
    return float(np.degrees(np.arctan(np.hypot(*way))))


def _leaning(found: Around, overhangs: bool = False) -> Lean | None:
    """The lean of the axis, when the faces are those of one batter - another for the rooms - on a whole that leans: the way each
    looks to says how much of its lean is of that. Every direction counts the same, so that the ends of a wall have their say: without
    them, a wall with one face battered and one upright is the same thing. ``overhangs``: the faces that do are there, and none is hidden."""
    turn = np.round(np.arctan2(*found.looks.T[::-1]) / (2 * np.pi) * SECTORS).astype(int) % SECTORS
    groups = [g for side in (False, True) for k in range(SECTORS)  # not the few points of a corner, which look between two faces
              if len(g := np.flatnonzero((found.inner == side) & (turn == k))) > max(3, 0.03 * (found.inner == side).sum())]
    if len(groups) < 4:
        return None
    side = np.array([found.inner[g[0]] for g in groups])
    rows = np.column_stack([~side, side, -np.array([found.looks[g].mean(0) for g in groups])]).astype(float)
    rows = rows[:, [0, 2, 3] if not side.any() else [1, 2, 3] if side.all() else [0, 1, 2, 3]]
    rates = np.array([np.median(found.rates[g]) for g in groups])
    off = sum(((rates[side == k] - rates[side == k].mean())**2).sum() for k in (False, True) if (side == k).any())

    best = None
    for hidden, upright in ((False, False), (True, False), (True, True)):
        if upright and (rows.shape[1] < 4 or best and best[2]):
            continue  # of square rooms only the faces on two sides may be seen, too few for all: their inner ones are taken as upright
        seen, some = rates > UPRIGHT if hidden else np.full(len(rates), True), rows[:, [0, 2, 3]] if upright else rows
        if np.linalg.matrix_rank(some[seen]) < some.shape[1]:
            continue
        ways = np.linalg.lstsq(some[seen], rates[seen], rcond=None)[0]
        told = some @ ways
        left = ((rates - (np.maximum(told, 0) if hidden else told))**2).sum()
        error = max(np.sqrt(left / max(1, seen.sum() - some.shape[1])), np.radians(NOISE)) * np.sqrt(np.diag(np.linalg.inv(some[seen].T @ some[seen]))[-2:].max())
        if error < np.radians(SURE) and (best is None or left < best[0] / 2):  # else too few directions tell it
            best = left, ways, hidden
    if best is None:
        return None
    left, ways, hidden = best
    way, degrees, least, rough = ways[-2:], _lean(ways[-2:]), None, np.degrees(np.sqrt(left / len(rates)))
    if degrees < DIFFER / 2 or left > 0.1 * off or rough > TRUE:
        return None
    if not hidden and not overhangs:  # faces that read upright may be so, or may overhang: then all that is seen, or all that the rooms have not, is lean
        seen = rates > max(UPRIGHT, rates.max() / 4)  # and not the few centimetres of a corner
        for some in (rows[:, -2:], rows[:, [0, -2, -1]]):
            if np.linalg.matrix_rank(some[seen]) == some.shape[1]:
                other = np.linalg.lstsq(some[seen], rates[seen], rcond=None)[0]
                off = np.degrees(np.sqrt(((rates - np.maximum(some @ other, 0))**2).mean()))
                if off <= rough + max(NOISE, 0.1 * _lean(other[-2:])) and _lean(other[-2:]) > max(_lean(way), degrees + 1):
                    way, least = other[-2:], degrees
    if least is not None and _lean(way) > 2 * least:
        return None  # a range so wide tells nothing
    return Lean(_lean(way), float(np.degrees(np.arctan2(*way))) % 360, hidden, least)


def measured(remains: Remains, circle=None) -> dict[str, tuple[float, float] | Apart | Lean | str]:
    """The batter of the ``outer`` and of the ``inner`` faces of what stands, in degrees, and how much it changes from stretch
    to stretch; :class:`Apart` where one does not describe them, and a word where there is none to tell: the remains are too "low", the faces
    too "rough", as "uneven" as they lean, or no farther aside than two "cells" of the survey; it is "either" batter or lean; the sides are
    those of the "cut". When the whole leans, ``axis`` is its :class:`Lean`, and the batter is that of the faces about it; not of a ring
    gone over more than a quarter of its round, whose faces lean "either" way where one side of them leans differently. ``circle``:
    see :func:`_faces`."""
    tall, (levels, cut) = (remains.top - remains.low) * (1 - FOOT) >= LOW, remains.levels()
    found = around(remains, circle)
    if not len(found.rates):
        return {"outer": "rough" if tall else "low"}
    if cut and tall:
        foot, top = (_edge(remains.at(levels[k]), rooms=True) for k in (0, -1))
        if not top.length or _cut_on(foot, top, remains.cell):  # its rooms are cut too, or it has none
            return {"outer": "cut"}
    opened = found.opening > OPEN
    axis = _leaning(found, remains.overhangs) if tall and not cut and not opened else None
    cells = np.degrees(np.arctan(2.2 * remains.cell / (remains.top - remains.low)))
    rates, seen = found.rates, np.full(len(found.rates), True)
    if axis:
        rates = rates + found.looks @ axis.way()
        seen = found.rates > UPRIGHT if axis.hidden else seen
    out: dict = {"axis": axis} if axis else {}
    for side, inner in (("outer", False), ("inner", True)):
        if not len(own := np.flatnonzero((found.inner == inner) & seen)):
            continue
        if not tall or axis and axis.least or cut and not inner:
            out[side] = "low" if not tall else "cut" if cut else "either"
            continue
        leans, looks = np.degrees(np.arctan(rates[own])), found.looks[own]
        sectors = np.array([np.median(k) for k in np.array_split(leans, SECTORS) if len(k)])
        stretches = [k for k in np.array_split(np.arange(len(leans)), 2 * SECTORS) if len(k) and np.hypot(*looks[k].mean(0)) > 0.8]  # no corner within
        if not axis and len(stretches) > 4 and (apart := _apart(np.array([np.median(leans[k]) for k in stretches]), np.array([looks[k].mean(0) for k in stretches]))):
            out[side] = apart
            continue
        least, most = np.percentile(sectors, [16, 84])
        spread, batter = float(most - least) / 2, float(np.median(sectors))
        out[side] = "rough" if spread > ROUGH else "cells" if 1 <= batter <= cells else "uneven" if spread >= max(1, abs(batter)) else (batter, spread)
    if opened and any(isinstance(k, Apart) for k in out.values()):  # the faces of one side lean as those of a whole that leans would: the others may hide it
        out = {side: "either" if isinstance(k, tuple) and not isinstance(k, Apart) else k for side, k in out.items()}
    return out


__all__ = ["AWAY", "Apart", "LOW", "Lean", "Remains", "around", "fitted", "margin", "measured", "meeting", "moved", "section"]

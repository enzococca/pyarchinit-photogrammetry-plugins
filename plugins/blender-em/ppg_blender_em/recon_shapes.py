"""The shapes the assistant asks for by their measures - prisms, rings, arches, a surface on the survey - and the plan of
the remains they start from: outline, heights and, for a curved wall, the circle it belongs to.

Only numbers: nothing here knows of Blender. The faces of a solid look outwards and share their corners, so that it is
closed and has a volume; a model that lists them one by one gets the sides of a curved wall wrong."""
from __future__ import annotations

import functools
import hashlib
import math

import numpy as np
import shapely
from shapely.geometry import MultiPolygon, Polygon

from . import recon_batter
from .texts import t

STEP = 5.0  # degrees of one side of a curve
CELLS = 10_000  # of a surface, at most
CORNERS = 60  # of an outline told to the model
PIECES = 8  # holes, and stretches, told to the model
MIN = 0.001  # metres: what is thinner is no wall, what is shorter no side
ROUND = 0.01  # degrees: a ring that stops so near its start goes all round
KEPT = 16  # meshes whose plan is remembered
SPECK = 1e-4  # square metres: what is smaller in a plan is of how it was made

Shape = tuple[list[list[float]], list[list[int]]]


def older() -> str:
    """The version of shapely when it is older than the 2.1 these shapes need, else ""."""
    return "" if hasattr(shapely, "constrained_delaunay_triangles") and hasattr(shapely, "orient_polygons") else shapely.__version__


def _loops(lower: np.ndarray, upper: np.ndarray) -> Shape:
    """The solid between two loops of corners, ``lower`` anticlockwise as seen from ``upper``."""
    n = len(lower)
    sides = [[k, (k + 1) % n, n + (k + 1) % n, n + k] for k in range(n)]
    return np.concatenate([lower, upper]).tolist(), [[*range(n)][::-1], [*range(n, 2 * n)], *sides]


def _corners(ring) -> np.ndarray:
    """The corners of a ring, without those repeated, or so near the one before that they make no side."""
    flat = shapely.get_coordinates(ring)[:-1]
    out = [flat[0]]
    for p in flat[1:]:
        if np.hypot(*(p - out[-1])) >= MIN:
            out.append(p)
    while len(out) > 3 and np.hypot(*(out[-1] - out[0])) < MIN:
        out.pop()
    return np.array(out)


def tidy(plan):
    """``plan`` without repeated corners; a stretch, or a hole, that has no three corners apart is not there."""
    parts = [Polygon(ends, [r for r in map(_corners, p.interiors) if len(r) > 2]) for p in shapely.get_parts(plan)
             if len(ends := _corners(p.exterior)) > 2]
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def _body(part: Polygon, low: float, high: float, batter=(0.0, 0.0), since: float | None = None) -> Shape:
    """One stretch of a plan between two heights, each ring of it moved as its ``batter`` asks from the height ``since``. A face
    of Blender has no holes: a plan with rooms is divided into triangles, with no corner that the sides do not have."""
    part = shapely.orient_polygons(part)
    rings = [shapely.get_coordinates(r)[:-1] for r in (part.exterior, *part.interiors)]
    rates = [math.tan(math.radians(batter[k > 0])) for k in range(len(rings))]
    ends = [[recon_batter.moved(r, rate * (z - (low if since is None else since))) if rate else r for r, rate in zip(rings, rates)] for z in (low, high)]
    lower, upper = (np.column_stack([flat := np.concatenate(end), np.full(len(flat), z)]) for end, z in zip(ends, (low, high)))
    if len(rings) == 1:
        return _loops(lower, upper)
    n = len(lower)

    def cap(end):
        at = {tuple(p): k for k, p in enumerate(np.concatenate(end).tolist())}
        return [[at[tuple(p)] for p in shapely.get_coordinates(t)[:3].tolist()]
                for t in shapely.get_parts(shapely.orient_polygons(shapely.constrained_delaunay_triangles(Polygon(end[0], end[1:]))))]

    bottom = cap(ends[0])
    top = cap(ends[1]) if any(rates) else bottom
    sides, first = [], 0
    for ring in rings:  # the plan on the left of each: the sides look away from it
        k = [*range(first, first + len(ring))]
        sides += [[a, b, n + b, n + a] for a, b in zip(k, k[1:] + k[:1])]
        first += len(ring)
    return np.concatenate([lower, upper]).tolist(), [*(t[::-1] for t in bottom), *([n + a for a in t] for t in top), *sides]


def _parted(parts: list) -> list:
    """``parts`` with a notch of 1 mm where two of them touch, at a corner or along a side: two bodies with corners at one place
    are welded there by a boolean of Blender, and an edge of four faces leaves the solid cut open."""
    tree = shapely.STRtree(parts)
    near: dict[int, list] = {}
    for a, b in zip(*tree.query(parts, predicate="dwithin", distance=MIN / 10)):
        if a < b:
            contact = parts[a].boundary.intersection(parts[b].boundary.buffer(MIN / 10))
            for k in (a, b):
                near.setdefault(k, []).append(contact)
    if not near:
        return parts
    out = []
    for k, part in enumerate(parts):
        if k in near:
            cut = [p for p in shapely.get_parts(part.difference(shapely.union_all(near[k]).buffer(MIN, quad_segs=2))) if p.area > SPECK]
            out += [*shapely.get_parts(tidy(MultiPolygon(cut)))] if cut else []
        else:
            out.append(part)
    return out


def _pinched(part: Polygon) -> bool:
    """Whether a corner of ``part`` is at a side that does not end there, but for a hair - at another corner, or along a side: a
    stretch that touches itself, which shapely may still take as valid, and Blender's boolean welds there as it welds two
    stretches that touch."""
    rings = [shapely.get_coordinates(r)[:-1] for r in (part.exterior, *part.interiors)]
    corners, ring = np.concatenate(rings), np.repeat(np.arange(len(rings)), [len(r) for r in rings])
    step, size = np.concatenate([np.arange(len(r)) for r in rings]), np.array([len(r) for r in rings])[ring]
    sides = shapely.linestrings(np.stack([corners, np.concatenate([np.roll(r, -1, 0) for r in rings])], 1))
    a, b = shapely.STRtree(sides).query(shapely.points(corners), predicate="dwithin", distance=MIN / 10)  # corner a, side b
    own = (ring[a] == ring[b]) & ((step[b] == step[a]) | ((step[b] + 1) % size[b] == step[a]))
    return bool((~own).any())


def apart(plan):
    """``plan`` opened by a hair where two of its rings touch: there the solid has no thickness, and would not be closed. Stretches
    that touch each other are kept apart too: see :func:`_parted`."""
    out, todo = [], _parted([*shapely.get_parts(plan)])
    while todo:
        part = todo.pop(0)
        if part.interiors and not shapely.MultiLineString([part.exterior, *part.interiors]).is_simple or _pinched(part):
            todo = [*shapely.get_parts(part.buffer(-1e-4, join_style="mitre")), *todo]
        else:
            out.append(part)
    return out[0] if len(out) == 1 else MultiPolygon(out)


def prism(plan, low: float, high: float, batter=(0.0, 0.0), since: float | None = None) -> Shape:
    """The solid on ``plan`` - a polygon with its holes, several of them, or the corners (x, y) of one - between two heights:
    a closed body for each stretch. ``batter``: how many degrees the outer faces and those of the holes lean into the wall
    going up, ``plan`` being that at the height ``since`` (the lower one); whether they meet is for :mod:`.recon_batter`."""
    verts, faces = [], []
    for part in shapely.get_parts(apart(plan if isinstance(plan, shapely.Geometry) else Polygon(plan))):
        v, f = _body(part, low, high, batter, since)
        faces += [[len(verts) + k for k in face] for face in f]
        verts += v
    return verts, faces


def sheared(shape: Shape, way, since: float) -> Shape:
    """``shape`` on an axis that goes aside by ``way`` (x, y) at every metre above the height ``since``, where it stays: level by level it
    is the same, and its volume too."""
    v = np.array(shape[0], float)
    v[:, :2] += (v[:, 2:] - since) * np.asarray(way, float)
    return v.tolist(), shape[1]


def _band(inner: float, outer: float, start: float, end: float) -> tuple[np.ndarray, np.ndarray, bool]:
    """The corners (u, v) of the two edges of a ring about the origin, and whether it goes all round."""
    whole = end - start >= 360 - ROUND
    end = start + 360 if whole else end
    n = max(2, math.ceil((end - start) / STEP))
    a = np.radians(np.linspace(start, end, n + 1)[: n if whole else None])
    unit = np.column_stack([np.cos(a), np.sin(a)])
    return unit * inner, unit * outer, whole


def _ring(inner, outer, whole: bool, at) -> Shape:
    """A band between two faces: ``at(uv, side)`` says where a corner is, on the side 0 or 1; with them the shape looks outwards
    when u, v and the way from side 0 to side 1 make a right-handed frame."""
    if not whole:
        return _loops(*(at(np.concatenate([outer, inner[::-1]]), k) for k in (0, 1)))
    n = len(inner)
    verts = np.concatenate([at(inner, 0), at(outer, 0), at(inner, 1), at(outer, 1)])
    faces = []
    for k in range(n):
        j = (k + 1) % n
        a, b, c, d = k, n + k, 2 * n + k, 3 * n + k  # inner and outer of side 0, inner and outer of side 1
        e, f, g, h = j, n + j, 2 * n + j, 3 * n + j
        faces += [[a, e, f, b], [c, d, h, g], [b, f, h, d], [a, c, g, e]]
    return verts.tolist(), faces


def ring(centre, inner: float, outer: float, start: float, end: float, low: float, high: float, batter=(0.0, 0.0)) -> Shape:
    """A stretch of a circular wall, from ``start`` to ``end`` degrees, anticlockwise from the x axis; the radii are those at its
    foot, ``batter`` is that of :func:`prism`. The two ends of a stretch are upright, as the wall goes on there."""
    a, b, whole = _band(inner, outer, start, end)
    on = math.cos(math.radians((end - start if not whole else 360) / (2 * (len(a) - (not whole)))))  # a side is nearer to the centre than its corners
    out, into = (math.tan(math.radians(k)) * (high - low) / on for k in batter)
    ends = (a, b), (a * (1 + into / inner), b * (1 - out / outer))
    flat = [np.concatenate(e) for e in ends]
    n = len(a)

    def at(which, k):
        return np.column_stack([flat[k][which] + np.asarray(centre, float)[:2], np.full(len(which), (low, high)[k])])

    return _ring(np.arange(n), np.arange(n, 2 * n), whole, at)


def oval(centre, axes, azimuth: float, thickness: float | None = None) -> Polygon:
    """The plan of an oval wall: its outer face an ellipse about ``centre`` (x, y) with the semi-axes ``axes``, the first of them to the
    bearing ``azimuth`` (degrees from north, clockwise), the wall ``thickness`` thick all round - the inner face is the outer one
    moved in, not a smaller ellipse -; without it, the whole oval. A side every 2.5 degrees."""
    k = np.radians(np.arange(0, 360, STEP / 2))
    way = np.array([math.sin(math.radians(azimuth)), math.cos(math.radians(azimuth))])
    across = np.array([-way[1], way[0]])  # to the left of the first axis: the corners go anticlockwise
    outer = Polygon(np.asarray(centre, float)[:2] + np.outer(np.cos(k) * axes[0], way) + np.outer(np.sin(k) * axes[1], across))
    if not thickness:
        return outer
    inner = outer.buffer(-thickness, join_style="mitre")
    return Polygon(outer.exterior, [r.exterior for r in shapely.get_parts(inner)])


def turned(centre, inner: float, outer: float, start: float, end: float):
    """The plan of :func:`ring`, a polygon."""
    a, b, whole = _band(inner, outer, start, end)
    at = np.asarray(centre, float)[:2]
    return Polygon(b + at, [a + at]) if whole else Polygon(np.concatenate([b, a[::-1]]) + at)


def along(points, thickness: float, closed: bool = False):
    """The plan of a wall whose middle goes through ``points``, ``closed`` when it comes back to the first; None when it crosses itself."""
    points = np.asarray([p[:2] for p in points], float)
    points = points[np.r_[True, np.hypot(*np.diff(points, axis=0).T) > 1e-6]]
    if len(points) > 2 and closed and np.hypot(*(points[0] - points[-1])) < 1e-6:
        points = points[:-1]
    if len(points) < (3 if closed else 2):
        return None
    line = shapely.LinearRing(points) if closed else shapely.LineString(points)
    if not line.is_simple:
        return None
    plan = line.buffer(thickness / 2, cap_style="flat", join_style="mitre", mitre_limit=3)
    return plan if plan.geom_type == "Polygon" and len(plan.interiors) == int(closed) else None


def topped(shape: Shape, high: float, heights) -> Shape:
    """``shape`` with its top, the corners at ``high``, at the heights ``heights(xy)`` gives them: a top that slopes or follows the ground.
    The faces of the top are made triangles, which stay flat whatever the heights; the sides, upright, stay flat by themselves."""
    v = np.array(shape[0], float)
    up = np.abs(v[:, 2] - high) < 1e-9
    faces = []
    for face in shape[1]:
        if len(face) > 3 and up[face].all():
            at = {tuple(p): k for k, p in zip(face, v[face, :2].tolist())}
            for tri in shapely.get_parts(shapely.orient_polygons(shapely.constrained_delaunay_triangles(Polygon(v[face, :2])))):
                faces.append([at[tuple(p)] for p in shapely.get_coordinates(tri)[:3].tolist()])
        else:
            faces.append(face)
    v[up, 2] = heights(v[up, :2])
    return v.tolist(), faces


def rises(inner: float, outer: float, start: float, end: float, batter) -> float:
    """How high a :func:`ring` may go before its faces meet, or before its room closes."""
    out, into = (math.tan(math.radians(k)) for k in batter)
    *_, whole = _band(inner, outer, start, end)
    on = math.cos(math.radians(STEP / 2))
    met = [(outer - inner) * on / (out + into) if out + into > 0 else math.inf, inner * on / -into if into < 0 else math.inf]
    return min(met) - recon_batter.margin(out, into)


def arch(centre, inner: float, outer: float, start: float, end: float, along, depth: float) -> Shape:
    """The ring of an arch: it stands on a vertical plane that goes ``along`` (x, y), its axis at ``centre`` in the middle of
    its ``depth``; 0 and 180 degrees are the springers, 90 the crown."""
    u = np.asarray(along, float) / np.hypot(*along)
    side = np.array([u[1], -u[0]])  # u, the vertical and this: right-handed
    a, b, whole = _band(inner, outer, start, end)

    def at(uv, k):
        flat = np.asarray(centre, float)[:2] + uv[:, :1] * u + side * depth * (k - 0.5)
        return np.column_stack([flat, uv[:, 1] + centre[2]])

    return _ring(a, b, whole, at)


def cell(polygon, spacing: float) -> float:
    """The side of the cells of :func:`sheet`: ``spacing``, or more when they would be more than CELLS. Nothing is made to count them."""
    x0, y0, x1, y1 = polygon.bounds
    spacing = max(spacing, math.sqrt((x1 - x0) * (y1 - y0) / CELLS))
    while math.ceil((x1 - x0) / spacing) * math.ceil((y1 - y0) / spacing) > CELLS:
        spacing *= 1.02
    return spacing


def sheet(polygon, spacing: float) -> Shape:
    """A flat surface within ``polygon`` (or several), at height 0 and looking up, in cells of ``spacing`` to be laid on the ground."""
    spacing = cell(polygon, spacing)
    x0, y0, x1, y1 = polygon.bounds
    xs, ys = (a + spacing * np.arange(math.ceil((b - a) / spacing) + 1) for a, b in ((x0, x1), (y0, y1)))
    cells = shapely.box(*(g.ravel() for g in np.meshgrid(xs[:-1], ys[:-1])), *(g.ravel() for g in np.meshgrid(xs[1:], ys[1:])))
    shapely.prepare(polygon)
    inside = shapely.contains_properly(polygon, cells)
    parts = [*cells[inside], *shapely.get_parts(shapely.intersection(cells[~inside], polygon))]
    at: dict[tuple, int] = {}
    faces = []
    for part in parts:
        if part.geom_type != "Polygon" or part.area < 1e-9 * spacing**2:
            continue
        for piece in shapely.get_parts(shapely.constrained_delaunay_triangles(part)) if part.interiors else [part]:
            ends = shapely.get_coordinates(shapely.orient_polygons(piece).exterior)[:-1]
            face = [at.setdefault((round(x, 6), round(y, 6)), len(at)) for x, y in ends]
            face = [*dict.fromkeys(face)]
            if len(face) > 2:
                faces.append(face)
    return [[x, y, 0.0] for x, y in at], faces


def thick(polygon) -> bool:
    """Whether a plan is at least MIN wide somewhere."""
    return not polygon.buffer(-MIN / 2 + 1e-9).is_empty


def _recalled(make):
    """``make(vertices, faces)`` worked out once for a mesh: the plan of a large proxy takes seconds, and each solid on it and each proposal asks
    for it. The last KEPT meshes are kept."""
    kept: dict[str, object] = {}

    @functools.wraps(make)
    def recalled(vertices, faces):
        v, f = np.ascontiguousarray(vertices, np.float64), np.ascontiguousarray(faces, np.int64)
        key = hashlib.blake2b(v.tobytes() + b"|" + f.tobytes(), digest_size=16).hexdigest()
        if key not in kept:
            made = make(vertices, faces)
            while len(kept) >= KEPT:
                kept.pop(next(iter(kept)), None)
            kept[key] = made
            return made
        return kept[key]

    return recalled


@_recalled
def remains_of(vertices, faces) -> recon_batter.Remains:
    """The :class:`.recon_batter.Remains` of a mesh."""
    return recon_batter.Remains(vertices, faces)


@_recalled
def footprint(vertices, faces) -> Polygon | MultiPolygon | None:
    """What a solid covers seen from above, with its holes and all its stretches, the largest first; None when it covers nothing."""
    triangles = np.asarray(vertices, float)[np.asarray(faces, np.int64)][:, :, :2]
    a, b = triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]
    triangles = triangles[np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) > 1e-9]
    if not len(triangles):
        return None
    whole = shapely.union_all(shapely.polygons(triangles), grid_size=1e-4)
    whole = whole.buffer(0.001, join_style="mitre").buffer(-0.001, join_style="mitre")  # the slits the grid leaves between two triangles
    parts = [Polygon(p.exterior, [r for r in p.interiors if Polygon(r).area > SPECK]) for p in shapely.get_parts(whole) if p.area > SPECK and thick(p)]
    parts.sort(key=lambda p: -p.area)
    return (parts[0] if len(parts) == 1 else MultiPolygon(parts)) if parts else None


def corners(polygon) -> int:
    """How many corners a plan has, holes and stretches included."""
    return int(shapely.get_num_coordinates(polygon)) - _rings(polygon)


def _rings(polygon) -> int:
    return sum(1 + len(p.interiors) for p in shapely.get_parts(polygon))


def simple(polygon, most: int = CORNERS):
    """``polygon`` with no more than ``most`` corners, as near to it as that allows; with more when it has too many holes and
    stretches for that, as none of them is lost."""
    out, tolerance, size = polygon.simplify(0.001), 0.002, math.hypot(polygon.bounds[2] - polygon.bounds[0], polygon.bounds[3] - polygon.bounds[1])
    while corners(out) > most and tolerance < size:
        found = polygon.simplify(tolerance)
        if found.is_valid and _rings(found) == _rings(polygon):
            out = found
        tolerance *= 1.5
    return out


def _fit(points: np.ndarray) -> tuple[np.ndarray, float, float]:
    """The circle nearest to the points: centre, radius, and how far they are from it (root mean square)."""
    middle = points.mean(0)
    p = points - middle
    (a, b, c), *_ = np.linalg.lstsq(np.column_stack([2 * p, np.ones(len(p))]), (p**2).sum(1), rcond=None)
    radius = math.sqrt(max(0.0, c + a * a + b * b))
    off = np.hypot(*(p - (a, b)).T) - radius
    return middle + (a, b), radius, float(np.sqrt((off**2).mean()))


def circle(polygon: Polygon) -> dict | None:
    """The circle a wall belongs to, when its plan is a disc, a ring or a stretch of one; else None.

    The boundary is taken at even steps. A ring has two edges at two distances from one centre: the centre is the one
    for which the distances keep nearest to two values, each side of the middle one."""
    line = polygon.boundary
    points = shapely.get_coordinates(shapely.line_interpolate_point(line, np.linspace(0, line.length, 400, endpoint=False))) \
        if line.geom_type == "LineString" else np.concatenate([shapely.get_coordinates(shapely.line_interpolate_point(
            r, np.linspace(0, r.length, 200, endpoint=False))) for r in (polygon.exterior, *polygon.interiors)])
    centre, radius, off = _fit(points)
    if not polygon.interiors and off < 0.02 * radius and polygon.area > 0.9 * math.pi * radius**2:
        return {"centre": _round(centre), "outer_radius": round(radius, 3), "from_deg": 0, "to_deg": 360}
    for _ in range(50):  # the two edges told apart by the circle between them, and both fitted about one centre
        far = np.hypot(*(points - centre).T)
        out = far > radius
        if out.sum() < 10 or (~out).sum() < 10:
            return None
        ends = np.abs(far - radius) < 0.6 * np.median(np.abs(far - radius))  # the short sides of a stretch
        keep = ~ends
        p = points[keep] - centre
        rows = np.column_stack([2 * p, out[keep], ~out[keep]]).astype(float)
        (a, b, c, d), *_ = np.linalg.lstsq(rows, (p**2).sum(1), rcond=None)
        centre = centre + (a, b)
        outer, inner = (math.sqrt(max(0.0, q + a * a + b * b)) for q in (c, d))
        radius = (outer + inner) / 2
        if math.hypot(a, b) < 1e-6:
            break
    thick = outer - inner
    if not (0 < inner < outer) or not np.isfinite(centre).all():
        return None
    angles = np.sort(np.degrees(np.arctan2(*(points - centre).T[::-1])) % 360)
    gaps = np.diff(np.append(angles, angles[0] + 360))
    widest = int(gaps.argmax())
    whole = gaps[widest] < 10
    start, end = (0.0, 360.0) if whole else (angles[(widest + 1) % len(angles)], angles[widest])
    if end <= start:
        end += 360
    made = Polygon(_outline(centre, inner, outer, start, end)) if not whole else \
        shapely.Point(centre).buffer(outer, 64).difference(shapely.Point(centre).buffer(inner, 64))
    bend = inner * (1 - math.cos(math.radians(min(end - start, 180) / 2)))  # how far it is from a straight wall
    if bend < 0.25 * thick or made.symmetric_difference(polygon).area > 0.15 * polygon.area:
        return None
    return {"centre": _round(centre), "inner_radius": round(inner, 3), "outer_radius": round(outer, 3),
            "from_deg": round(float(start), 1), "to_deg": round(float(end), 1)}


def _outline(centre, inner, outer, start, end) -> np.ndarray:
    a, b, _ = _band(inner, outer, start, min(end, start + 359.9))
    return np.concatenate([b, a[::-1]]) + centre


def _round(values) -> list[float]:
    return [round(float(v), 3) for v in values]


def _told(polygon: Polygon, most: int, at: float | None) -> dict:
    """A stretch of the plan at the height ``at``: its outline, its holes, the circle of a curved wall."""
    short = [[_round(p) for p in shapely.get_coordinates(simple(Polygon(r), most).exterior)[:-1]] for r in (polygon.exterior, *polygon.interiors)]
    found = circle(polygon)
    return {"outline": short[0], **({"holes": short[1:1 + PIECES]} if short[1:] else {}),
            **({"holes_left_out": len(short) - 1 - PIECES} if len(short) - 1 > PIECES else {}), **({"circle": {**({} if at is None else {"at_z": round(at, 3)}), **found}} if found else {})}


def lower(count: int) -> str:
    """What is said of the posts, or of the stretches of wall, that end below the plan."""
    return t("un tratto dei resti, più basso, non è nella pianta", "a stretch of the remains, lower, is not in the plan") if count == 1 else \
        t("{0} tratti dei resti, più bassi, non sono nella pianta", "{0} stretches of the remains, lower, are not in the plan").format(count)


def standing(vertices, faces, z: float | None = None):
    """The plan for a solid that starts at ``z`` on top of the remains, the height it is of, and the remains; of what does not stand
    - a layer, a heap - the plan seen from above, and no height. ``z`` None: that of the top."""
    remains = remains_of(vertices, faces)
    if remains.top is None:
        return footprint(vertices, faces), None, remains
    return (*remains.plan(remains.top if z is None else z), remains)


def untold(why: str) -> str:
    """What is said where :func:`.recon_batter.measured` gives a word in place of a batter."""
    return {"low": t("non misurabile: i resti sono troppo bassi", "not measurable: the remains are too low"),
            "rough": t("non misurabile: le facce sono troppo irregolari", "not measurable: the faces are too uneven"),
            "uneven": t("non misurabile: cambia da un tratto all'altro quanto la scarpa stessa", "not measurable: it changes from stretch to stretch as much as the batter itself"),
            "cells": t("non misurabile: dalla sommità al piede le facce rientrano meno di due maglie del rilievo, e possono essere verticali",
                       "not measurable: from top to foot the faces go aside by less than two cells of the survey, and may be upright"),
            "cut": t("non misurabile: i lati di questo proxy sono verticali perché è stato tagliato su un contorno: scarpa e pendenza non si leggono da qui, le dà l'utente; "
                     "se non le dice alza diritto, e diglielo",
                     "not measurable: the sides of this proxy are upright because it was cut on an outline: batter and lean cannot be read from here, they are for the user to give; "
                     "when they do not, raise it upright and tell them"),
            "either": t("non misurabile: dal rilievo non si distingue la pendenza dalla scarpa", "not measurable: the survey does not tell the lean from the batter")}[why]


def plan(vertices, faces, z: float | None = None) -> dict | None:
    """What the model is told of the remains of a unit: their heights, the outline and the holes - of each of their ``parts`` when
    they are in several - at the height ``z`` or, without it, at the top of what is whole (``outline_z``; a layer is seen from
    above, and has none), the circle of a curved wall, the batter of the faces, and how the whole leans (``axis``)."""
    polygon, at, remains = standing(vertices, faces)
    if z is not None:
        polygon, at = remains.at(z), float(z)
    if polygon is None or polygon.is_empty:
        return None
    polygon = MultiPolygon(sorted(parts, key=lambda p: -p.area)) if len(parts := shapely.get_parts(polygon)) > 1 else polygon
    parts = shapely.get_parts(polygon)
    out = {"z": _round([remains.low, remains.high]), **({} if at is None else {"outline_z": round(at, 3)}), "area_m2": round(polygon.area, 3)}
    if count := 0 if at is None else remains.lower(polygon, at):
        out["lower"] = lower(count)
    if remains.top is not None:
        out["batter"] = {}
        measured = recon_batter.measured(remains, circle)
        if axis := measured.pop("axis", None):
            out["axis"] = {"lean_deg": [round(axis.least, 1), round(axis.degrees, 1)] if axis.least else round(axis.degrees, 1), "towards_deg": round(axis.towards, 1) % 360}
        for side, found in measured.items():
            if isinstance(found, str):
                out["batter"][f"{side}_deg"] = untold(found)
            elif isinstance(found, recon_batter.Apart):
                out["batter"][f"{side}_deg"] = t("non una sola: le facce sono inclinate in modo diverso, da {0:g} a {1:g} gradi verso l'interno, e una sola batter non le "
                                                 "descrive: dillo all'utente", "not one: the faces lean differently, from {0:g} to {1:g} degrees inwards, and one batter does "
                                                 "not describe them: tell the user").format(*(round(k) + 0.0 for k in found))
            else:
                out["batter"] |= {f"{side}_deg": round(found[0], 1) + 0.0, f"{side}_spread_deg": round(found[1], 1)}
    if len(parts) == 1:
        return {**out, **_told(parts[0], CORNERS if not parts[0].interiors else CORNERS // 2, at)}
    return {**out, "parts": [{"area_m2": round(p.area, 3), **_told(p, CORNERS // 3, at)} for p in parts[:PIECES]],
            **({"parts_left_out": len(parts) - PIECES} if len(parts) > PIECES else {})}


__all__ = ["arch", "cell", "circle", "corners", "footprint", "lower", "older", "plan", "prism", "ring", "rises", "sheared", "sheet", "simple", "standing", "thick", "tidy", "untold"]

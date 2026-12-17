"""The shapes the assistant asks for by their measures - prisms, rings, arches, a surface on the survey - and the plan of
the remains they start from: outline, heights and, for a curved wall, the circle it belongs to.

Only numbers: nothing here knows of Blender. The faces of a solid look outwards and share their corners, so that it is
closed and has a volume; a model that lists them one by one gets the sides of a curved wall wrong."""
from __future__ import annotations

import math

import numpy as np
import shapely
from shapely.geometry import Polygon

STEP = 5.0  # degrees of one side of a curve
CELLS = 10_000  # of a surface, at most
CORNERS = 60  # of an outline told to the model

Shape = tuple[list[list[float]], list[list[int]]]


def _loops(lower: np.ndarray, upper: np.ndarray) -> Shape:
    """The solid between two loops of corners, ``lower`` anticlockwise as seen from ``upper``."""
    n = len(lower)
    sides = [[k, (k + 1) % n, n + (k + 1) % n, n + k] for k in range(n)]
    return np.concatenate([lower, upper]).tolist(), [[*range(n)][::-1], [*range(n, 2 * n)], *sides]


def prism(outline, low: float, high: float) -> Shape:
    """The solid on ``outline`` (x, y) between two heights."""
    flat = np.asarray(outline, float)
    if not shapely.LinearRing(flat).is_ccw:
        flat = flat[::-1]
    return _loops(*(np.column_stack([flat, np.full(len(flat), z)]) for z in (low, high)))


def _band(inner: float, outer: float, start: float, end: float) -> tuple[np.ndarray, np.ndarray, bool]:
    """The corners (u, v) of the two edges of a ring about the origin, and whether it goes all round."""
    whole = end - start >= 360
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


def ring(centre, inner: float, outer: float, start: float, end: float, low: float, high: float) -> Shape:
    """A stretch of a circular wall, from ``start`` to ``end`` degrees, anticlockwise from the x axis."""
    a, b, whole = _band(inner, outer, start, end)
    return _ring(a, b, whole, lambda uv, k: np.column_stack([uv + np.asarray(centre, float)[:2], np.full(len(uv), (low, high)[k])]))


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


def sheet(polygon: Polygon, spacing: float) -> Shape:
    """A flat surface within ``polygon``, at height 0 and looking up, in cells of ``spacing`` to be laid on the ground."""
    x0, y0, x1, y1 = polygon.bounds
    spacing = max(spacing, math.sqrt((x1 - x0) * (y1 - y0) / CELLS))
    xs, ys = (np.arange(a, b + spacing, spacing) for a, b in ((x0, x1), (y0, y1)))
    cells = shapely.box(*(g.ravel() for g in np.meshgrid(xs[:-1], ys[:-1])), *(g.ravel() for g in np.meshgrid(xs[1:], ys[1:])))
    shapely.prepare(polygon)
    inside = shapely.contains_properly(polygon, cells)
    parts = [*cells[inside], *shapely.intersection(cells[~inside], polygon)]
    at: dict[tuple, int] = {}
    faces = []
    for part in shapely.get_parts(parts):
        if part.geom_type != "Polygon" or part.area < 1e-9 * spacing**2:
            continue
        ends = shapely.get_coordinates(shapely.orient_polygons(part).exterior)[:-1]
        face = [at.setdefault((round(x, 6), round(y, 6)), len(at)) for x, y in ends]
        face = [*dict.fromkeys(face)]
        if len(face) > 2:
            faces.append(face)
    return [[x, y, 0.0] for x, y in at], faces


def footprint(vertices, faces) -> Polygon | None:
    """What a solid covers seen from above: its largest part, None when it covers nothing."""
    triangles = np.asarray(vertices, float)[np.asarray(faces, np.int64)][:, :, :2]
    a, b = triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]
    triangles = triangles[np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) > 1e-9]
    if not len(triangles):
        return None
    whole = shapely.union_all(shapely.polygons(triangles), grid_size=1e-4)
    whole = whole.buffer(0.001, join_style="mitre").buffer(-0.001, join_style="mitre")  # the slits the grid leaves between two triangles
    out = max(shapely.get_parts(whole), key=lambda p: p.area, default=None)
    return Polygon(out.exterior, [r for r in out.interiors if Polygon(r).area > 1e-4]) if out else None


def simple(polygon: Polygon, corners: int = CORNERS) -> Polygon:
    """``polygon`` with no more than ``corners`` corners, as near to it as that allows."""
    out, tolerance = polygon.simplify(0.001), 0.002
    while len(out.exterior.coords) - 1 > corners:
        out, tolerance = polygon.simplify(tolerance), tolerance * 1.5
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


def plan(vertices, faces) -> dict | None:
    """What the model is told of a solid seen from above: outline, heights, area, the circle of a curved wall."""
    polygon = footprint(vertices, faces)
    if polygon is None:
        return None
    z = np.asarray(vertices, float)[np.unique(faces), 2]
    short = simple(polygon)
    out = {"z": _round([z.min(), z.max()]), "area_m2": round(polygon.area, 3),
           "outline": [_round(p) for p in shapely.get_coordinates(short.exterior)[:-1]]}
    found = circle(polygon)
    return {**out, "circle": found} if found else out


__all__ = ["arch", "circle", "footprint", "plan", "prism", "ring", "sheet", "simple"]

"""The plan of a wall as it was built, from the outline a survey gives of its remains: straight sides with their corners,
circles and ellipses, or a smooth curve where none of them fits. The noise of an outline would go up the whole height of what
stands on it, in flutes that no builder made.

Each ring of the plan - the outer face, every room - is divided where that costs least: a piece costs the more the farther
the outline is from it and the more numbers it takes, so that the simplest shape near enough wins. What fell from a wall is
missing on one side only: it counts little, and the faces go on across it.

With the noise a recess or a projection may go too: asked to, a plan is moved as far as FAR; by itself no farther than NEAR, else it
stays as it is and the place is told. Nothing here knows of Blender."""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPolygon, Polygon

NEAR, FAR = 0.10, 0.50  # metres, at most: how near a face is to the outline where it is sound, and how far anywhere, when it is asked: else NEAR
SOUND = 0.75  # of the length of a ring: what must be near
SAME = 0.01  # metres: a plan so near its regular shape is left as it is
AREA = 0.10  # how much of its area a plan may gain or lose
SIDE = 0.5  # metres: an outline whose sides are this long, on average, was drawn
SMALL = 0.25  # square metres: a hole like this that has no regular shape keeps its own
STEP = 5.0  # degrees of one side of a curve
MANY = 8  # pieces of a ring
SQUARE = 0.05  # metres: how far the ends of a side may go for it to be parallel, or square, to another
CORNER = 45.0  # degrees: two curves that turn less than this where they meet make no corner
NUMBER, BREAK = 2.0, 1.0  # what each number of a shape costs, and each corner: as points NEAR away from it
UNEVEN = 15.0  # what a curve that is none of those costs more: it is for when they do not fit
SIZES = {"line": 2, "circle": 3, "ellipse": 5}
GAPS = (1.0, 4.0)  # what a point missing costs: little closes a fallen corner, more keeps one that goes in; the better is taken
SLANT = 4.0  # what a corner of two straight sides that is not right costs
STRAIGHT = 0.25  # of a ring in straight sides: with more it is no smooth curve
PLAINLY = 2.5  # how many times nearer the sides of a polygon are, squared, than a curve, for it to be a polygon
BENT = 6.0  # what a stretch of a curve costs more than its numbers: a small projection has straight sides


@dataclass
class Place:
    """Where a plan is farthest from a regular shape: the point; the ``side`` it is on, by the point of the compass it looks to as seen from
    within ("n", "ne", ...); how many metres ``along`` the side, from its ``end`` at that point of the compass, or "" on a curve, which goes
    anticlockwise from the east. ``ring``: which room it is in, by where it is, "" for the outer face and "." for the only room; ``part``: the
    same of the stretch, "" for the only one."""

    x: float
    y: float
    side: str
    along: float
    end: str
    ring: str = ""
    part: str = ""


class Irregular(ValueError):
    """No regular shape is near enough: ``greatest``, metres, how far the nearest is, and the ``place`` where, when one was found."""

    def __init__(self, greatest: float, place: Place | None = None):
        self.greatest, self.place = greatest, place
        super().__init__(f"no regular shape within the limit: the nearest is {greatest:.2f} m away")


@dataclass
class Found:
    """A regular plan, how far it is from the outline - the ``greatest`` and the ``mean`` distance, metres - and the shape of
    each ring, the outer one of a part before its rooms: "sides", "circle", "ellipse", "mixed" (sides and curves), "curve", "own".
    ``place``: where the greatest distance is."""

    plan: Polygon | MultiPolygon
    greatest: float
    mean: float
    shapes: tuple[str, ...]
    place: Place | None = None


# -- pieces ----------------------------------------------------------------------------------------
# A line is (x, y, along x, along y), a curve (x, y, a, b, turn): centre, half axes, radians. ``way`` is +1 on a curve gone round
# anticlockwise. The solid is on the left of a ring: an outline on the left of its piece is where something is missing.

def _off(kind: str, shape: np.ndarray, way, p: np.ndarray) -> np.ndarray:
    """How far on the left of the piece the points are."""
    if kind == "line":
        return shape[2] * (p[:, 1] - shape[1]) - shape[3] * (p[:, 0] - shape[0])
    x, y, a, b, turn = shape
    c, s = math.cos(turn), math.sin(turn)
    u, v = ((p[:, 0] - x) * c + (p[:, 1] - y) * s) / a, (-(p[:, 0] - x) * s + (p[:, 1] - y) * c) / b
    far = np.hypot(u, v)
    return way * (1 - far) * far / np.maximum(np.hypot(u / a, v / b), 1e-12)


def _costs(off: np.ndarray, near: float, far: float, gap: float = 1.0) -> np.ndarray:
    """What each point costs by how far on the left it is: what is missing, within ``far``, no more than ``gap``."""
    return np.where((off > 0) & (off <= far), np.minimum((off / near) ** 2, gap), np.minimum((off / near) ** 2, 9.0))


def _weights(off: np.ndarray, scale) -> np.ndarray:
    return np.clip(1 - (off / (4.7 * scale)) ** 2, 0, None) ** 2


def _refined(kind: str, shape: np.ndarray, way, p: np.ndarray) -> np.ndarray:
    """The piece nearest to the sound ones of its points."""
    for _ in range(12):
        off = _off(kind, shape, way, p)
        w = _weights(off, max(0.004, 1.4826 * float(np.median(np.abs(off)))))
        if w.sum() < 3:
            return shape
        if kind == "line":
            middle = np.average(p, 0, w)
            q = (p - middle) * np.sqrt(w)[:, None]
            along = np.linalg.svd(q, full_matrices=False)[2][0]
            shape = np.array([*middle, *(along if along @ shape[2:] > 0 else -along)])
            continue
        # a step of Gauss-Newton; the two half axes of a circle are one number
        ways = np.array([[1, 0, 0, 0, 0], [0, 1, 0, 0, 0], [0, 0, 1, 1, 0]] if kind == "circle" else np.eye(5), float)
        size = float(np.hypot(*np.ptp(p, 0))) * 1e-6
        slope = np.column_stack([(_off(kind, shape + size * k, way, p) - off) / size for k in ways])
        step = np.linalg.lstsq(slope * np.sqrt(w)[:, None], -off * np.sqrt(w), rcond=1e-8)[0] @ ways
        if not (np.isfinite(step).all() and (shape[2:4] + step[2:4] > 0.2 * shape[2:4]).all()):
            break
        shape = shape + step
    return shape


def _price(kind: str) -> float:
    return NUMBER * SIZES[kind] + BREAK + BENT * (kind != "line")


class _Runs:
    """Every run of points of a ring, from one that may be a corner to another, with the line, the circle and the ellipse nearest to it."""

    def __init__(self, p: np.ndarray, near: float, far: float):
        self.p, n = p, len(p)
        self.ends = np.arange(0, n, 2)
        m = len(self.ends)
        start, count = (k.ravel() for k in np.meshgrid(np.arange(m), np.arange(1, m), indexing="ij"))
        at = (np.arange(n)[None] - self.ends[start][:, None]) % n
        inside = (at <= 2 * count[:, None]).astype(float)
        keep = inside.sum(1) >= 3
        self.cost = np.full((len(GAPS), m, m + 1), np.inf)
        self.kind = np.full((len(GAPS), m, m + 1), "", object)
        self.shape: dict = {}
        self.straight = np.full((m, m + 1), np.inf), np.full((m, m + 1), "line", object), {}  # the same of the lines alone
        start, count, inside, at = start[keep], count[keep], inside[keep], at[keep]
        middle, size = p.mean(0), float(np.hypot(*p.std(0)))
        z = (p - middle) / size
        after = z[(self.ends[start] + 2 * count) % n] - z[self.ends[start]]
        for kind, number in SIZES.items():
            enough = inside.sum(1) >= {"line": 3, "circle": 6, "ellipse": n / 5}[kind]
            w, rows = inside[enough], np.flatnonzero(enough)
            if not len(rows):
                continue
            for k in range(4):
                shapes, off, good = getattr(self, "_" + kind)(w, z, after[rows], at[rows], inside[rows])
                w = inside[rows] / (1 + (off * size / (near / 2)) ** 2) + 1e-9
            for g, gap in enumerate(GAPS):
                cost = (_costs(off * size, near, far, gap) * inside[rows]).sum(1) + _price(kind)
                cost[~good] = np.inf
                if kind == "line" and not g:
                    self.straight[0][start[rows], count[rows]] = cost
                    for j, row in enumerate(rows):
                        self.straight[2][(start[row], count[row])] = self._back(kind, shapes[j], middle, size)
                for j in np.flatnonzero(cost < self.cost[g, start[rows], count[rows]]):
                    i = start[rows[j]], count[rows[j]]
                    self.cost[g][i], self.kind[g][i], self.shape[(g, *i)] = cost[j], kind, self._back(kind, shapes[j], middle, size)

    @staticmethod
    def _back(kind, shape, middle, size):
        if kind == "line":
            return np.array([*(shape[:2] * size + middle), *shape[2:4]]), 0
        return np.array([*(shape[:2] * size + middle), *(shape[2:4] * size), shape[4]]), int(shape[5])

    @staticmethod
    def _line(w, z, after, at, inside):
        total = w.sum(1)
        mx, my = w @ z[:, 0] / total, w @ z[:, 1] / total
        xx, yy, xy = w @ z[:, 0]**2 / total - mx**2, w @ z[:, 1]**2 / total - my**2, w @ (z[:, 0] * z[:, 1]) / total - mx * my
        turn = np.arctan2(2 * xy, xx - yy) / 2
        c, s = np.cos(turn), np.sin(turn)
        back = np.where(c * after[:, 0] + s * after[:, 1] < 0, -1, 1)
        c, s = c * back, s * back
        off = c[:, None] * (z[:, 1] - my[:, None]) - s[:, None] * (z[:, 0] - mx[:, None])
        return np.column_stack([mx, my, c, s]), off, np.ones(len(w), bool)

    @staticmethod
    def _way(centre, z, at, inside):
        """+1 where a run goes anticlockwise about the ``centre``."""
        v = z[None] - centre[:, None]
        after = np.roll(z, -1, 0)[None] - centre[:, None]
        return np.where(((v[..., 0] * after[..., 1] - v[..., 1] * after[..., 0]) * inside).sum(1) >= 0, 1, -1)

    @classmethod
    def _circle(cls, w, z, after, at, inside):
        f = np.column_stack([2 * z, np.ones(len(z))])
        a = np.einsum("sn,ni,nj->sij", w, f, f, optimize=True) + 1e-12 * np.eye(3)
        x = np.linalg.solve(a, (w @ (f * (z**2).sum(1)[:, None]))[..., None])[..., 0]
        radius = np.sqrt(np.maximum(x[:, 2] + x[:, 0]**2 + x[:, 1]**2, 1e-12))
        way = cls._way(x[:, :2], z, at, inside)
        off = way[:, None] * (radius[:, None] - np.hypot(z[:, 0] - x[:, :1], z[:, 1] - x[:, 1:2]))
        return np.column_stack([x[:, :2], radius, radius, np.zeros(len(x)), way]), off, radius < 20

    @classmethod
    def _ellipse(cls, w, z, after, at, inside):
        x, y = z.T
        one, two = np.column_stack([x * x, x * y, y * y]), np.column_stack([x, y, np.ones(len(x))])
        s1, s2, s3 = (np.einsum("sn,ni,nj->sij", w, a, b, optimize=True) for a, b in ((one, one), (one, two), (two, two)))
        t = -np.linalg.solve(s3 + 1e-12 * np.eye(3), np.swapaxes(s2, 1, 2))
        m = s1 + s2 @ t
        m = np.stack([m[:, 2] / 2, -m[:, 1], m[:, 0] / 2], 1)
        vectors = np.real(np.linalg.eig(m)[1])
        which = (4 * vectors[:, 0] * vectors[:, 2] - vectors[:, 1]**2).argmax(1)
        q = np.take_along_axis(vectors, which[:, None, None], 2)[..., 0]
        a, b, c, d, e, g = (*q.T, *(t @ q[..., None])[..., 0].T)
        with np.errstate(all="ignore"):
            under = 4 * a * c - b * b
            cx, cy = (b * e - 2 * c * d) / under, (b * d - 2 * a * e) / under
            level = -(g + (d * cx + e * cy) / 2)
            turn = np.arctan2(b, a - c) / 2
            mean, half = (a + c) / 2, np.hypot(a - c, b) / 2
            one, two = np.sqrt(level / (mean + half)), np.sqrt(level / (mean - half))
            # arctan2 gives the axis of the larger coefficient, which is the shorter one
            flip = a + c < 0
            one, two = np.where(flip, np.sqrt(level / (mean - half)), one), np.where(flip, np.sqrt(level / (mean + half)), two)
            turn = np.where(flip, turn + np.pi / 2, turn)
            good = np.isfinite(cx + cy + one + two) & (one > 1e-6) & (two > 1e-6) & (np.maximum(one, two) < 10) & (np.maximum(one, two) < 4 * np.minimum(one, two))
        cx, cy, one, two, turn = (np.where(good, k, v) for k, v in ((cx, 0), (cy, 0), (one, 1), (two, 1), (turn, 0)))
        centre = np.column_stack([cx, cy])
        way = cls._way(centre, z, at, inside)
        cos, sin = np.cos(turn)[:, None], np.sin(turn)[:, None]
        u, v = ((x - cx[:, None]) * cos + (y - cy[:, None]) * sin) / one[:, None], (-(x - cx[:, None]) * sin + (y - cy[:, None]) * cos) / two[:, None]
        far = np.hypot(u, v)
        off = way[:, None] * (1 - far) * far / np.maximum(np.hypot(u / one[:, None], v / two[:, None]), 1e-12)
        return np.column_stack([centre, one, two, turn, way]), off, good

    def best(self, g: int | None) -> list[tuple[int, str, np.ndarray, int]]:
        """The pieces the ring is best divided in where what is missing costs GAPS[g], or the lines alone when it is None: the point each
        starts from, its kind, its shape and way, fitted again to its points."""
        m, n = len(self.ends), len(self.p)
        cost, kind, shape = self.straight if g is None else (self.cost[g], self.kind[g], {k[1:]: v for k, v in self.shape.items() if k[0] == g})
        # total[s, k]: the least cost of the k ends after s, every start at once
        total, came = np.full((m, m + 1), np.inf), np.zeros((m, m + 1), int)
        total[:, 0] = 0
        row = np.arange(m)
        for k in range(1, m + 1):
            before = np.arange(k)
            costs = total[:, :k] + cost[(row[:, None] + before) % m, k - before]
            came[:, k] = costs.argmin(1)
            total[:, k] = costs[row, came[:, k]]
        s = int(total[:, m].argmin())
        if not np.isfinite(total[s, m]):
            return []
        out, k = [], m
        while k > 0:
            j = int(came[s, k])
            i = (s + j) % m, k - j
            out.append((int(self.ends[i[0]]), kind[i], *shape[i]))
            k = j
        out = out[::-1]
        return [(a, kind, _refined(kind, shape, way, self.p[np.arange(a, b + (b <= a) * n + 1) % n]), way)
                for (a, kind, shape, way), b in zip(out, [q[0] for q in (*out[1:], out[0])])]


def _pieces_off(pieces: list, p: np.ndarray, near: float) -> tuple[np.ndarray, np.ndarray]:
    """How far each of the points is from its piece, squared and no more than ``near``, and which are on a curve."""
    n, off, bent = len(p), np.zeros(len(p)), np.zeros(len(p), bool)
    for (a, kind, shape, way), b in zip(pieces, [q[0] for q in (*pieces[1:], pieces[0])]):
        at = np.arange(a, b + (b <= a) * n) % n
        off[at], bent[at] = np.minimum(np.abs(_off(kind, shape, way, p[at])), near)**2, kind != "line"
    return off, bent


# -- rings -----------------------------------------------------------------------------------------

def _curve(shape: np.ndarray, start: float, sweep: float, closed: bool = False) -> np.ndarray:
    x, y, a, b, turn = shape
    n = max(1, math.ceil(abs(math.degrees(sweep)) / STEP - 1e-6))
    k = start + sweep * np.arange(n if closed else n + 1) / n
    u, v = a * np.cos(k), b * np.sin(k)
    return np.column_stack([x + u * math.cos(turn) - v * math.sin(turn), y + u * math.sin(turn) + v * math.cos(turn)])


def _angle(shape: np.ndarray, p: np.ndarray) -> float:
    x, y, a, b, turn = shape
    dx, dy = p[0] - x, p[1] - y
    return math.atan2((-dx * math.sin(turn) + dy * math.cos(turn)) / b, (dx * math.cos(turn) + dy * math.sin(turn)) / a)


def _foot(kind, shape, p: np.ndarray) -> np.ndarray:
    """The point of a piece near ``p``."""
    if kind == "line":
        return shape[:2] + ((p - shape[:2]) @ shape[2:]) * shape[2:]
    return _curve(shape, _angle(shape, p), 0.0)[0]


def _drawn(kind, shape, reach: float, p: np.ndarray) -> LineString:
    if kind == "line":
        at = _foot(kind, shape, p)
        return LineString([at - reach * shape[2:], at + reach * shape[2:]])
    k = np.radians(np.arange(0, 360.25, 0.5))
    x, y, a, b, turn = shape
    u, v = a * np.cos(k), b * np.sin(k)
    return LineString(np.column_stack([x + u * math.cos(turn) - v * math.sin(turn), y + u * math.sin(turn) + v * math.cos(turn)]))


def _meet(a, b, p: np.ndarray, reach: float) -> np.ndarray:
    """Where the pieces ``a`` and ``b`` meet, near ``p``; between them where they do not."""
    at = shapely.get_coordinates(shapely.intersection(_drawn(*a[:2], reach, p), _drawn(*b[:2], reach, p)))
    if len(at):
        far = np.hypot(*(at - p).T)
        if far.min() <= reach:
            return at[far.argmin()]
    return (_foot(*a[:2], p) + _foot(*b[:2], p)) / 2


def _joined(pieces: list, p: np.ndarray, far: float) -> tuple[np.ndarray, float, list[float]] | None:
    """The corners of the ring the ``pieces`` make, what they cost, and how long each piece is; None for what no builder made:
    a side gone backwards, or many pieces with hardly a right angle, which follow the stones and not a wall."""
    step = float(np.hypot(*(p[1] - p[0])))
    ends = [_meet(pieces[k - 1][1:], piece[1:], p[piece[0]], 2 * far + 2 * step) for k, piece in enumerate(pieces)]
    out, cost, right, ways = [], 0.0, 0, []
    for k, (_, kind, shape, way) in enumerate(pieces):
        a, b = ends[k], ends[(k + 1) % len(ends)]
        if kind == "line":
            if (b - a) @ shape[2:] <= 0:
                return None
            made = np.array([a, b])
        else:
            start = _angle(shape, a)
            made = _curve(shape, start, way * ((way * (_angle(shape, b) - start)) % (2 * math.pi)))
            made[0], made[-1] = a, b
        out.append(made[:-1])
        ways.append((kind, made[1] - made[0], made[-1] - made[-2]))
    for (one, _, u), (two, v, _) in zip(ways, ways[1:] + ways[:1]):
        turn = abs(math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u @ v)))
        if "line" not in (one, two) and turn < CORNER:  # no corner: one curve, which is none of those
            cost += 2 * UNEVEN
        right += abs(turn - 90) < 10
        cost += SLANT * (one == two == "line" and abs(turn - 90) >= 10)
    if len(pieces) > MANY and right < len(pieces) / 2:
        return None
    return np.concatenate(out), cost, [float(np.hypot(*(b - a))) for a, b in zip(ends, ends[1:] + ends[:1])]


def _smooth(p: np.ndarray, waves: int) -> np.ndarray:
    """The closed curve of so many ``waves`` nearest to the sound ones of the points."""
    def rows(n, waves):
        k = 2 * np.pi * np.arange(n) / n
        return np.column_stack([np.ones(n), *(f(j * k) for j in range(1, waves + 1) for f in (np.cos, np.sin))])

    f, w = rows(len(p), waves), np.ones(len(p))
    for _ in range(8):
        x = np.linalg.lstsq(f * np.sqrt(w)[:, None], p * np.sqrt(w)[:, None], rcond=None)[0]
        off = np.hypot(*(f @ x - p).T)
        w = _weights(off, max(0.004, 1.2 * float(np.median(off)))) + 1e-6
    return rows(72, waves) @ x


@dataclass
class _Ring:
    corners: np.ndarray
    shape: str
    score: float
    near: float  # how much of the outline is near
    greatest: float
    mean: float
    sides: tuple[tuple[float, float], ...] = ()  # direction and length of each straight side
    turned: Callable[[list[float]], _Ring | None] | None = None  # the ring with those sides in other directions
    at: tuple[float, float] = (0.0, 0.0)  # where the outline is farthest
    off: np.ndarray | None = None  # how far each point of the outline is


def _judged(corners: np.ndarray, shape: str, numbers: float, p: np.ndarray, old, near: float, far: float) -> _Ring | None:
    if corners is None or len(corners) < 3 or not (polygon := Polygon(corners)).is_valid or polygon.area < 1e-6:
        return None
    shapely.prepare(polygon)
    places = shapely.points(p)
    far_off = shapely.distance(polygon.exterior, places)
    off = np.where(shapely.contains(polygon, places) == old.is_ccw, 1, -1) * far_off
    (here, there), (out, back) = zip(*(_dense(a, b) for a, b in ((old, polygon.exterior), (polygon.exterior, old))))
    at = shapely.get_coordinates(here[out.argmax()] if out.max() >= back.max() else there[back.argmax()])[0]
    return _Ring(corners, shape, float(_costs(off, near, far).sum()) + numbers, float((far_off <= near).mean()),
                 float(max(out.max(), back.max())), float((out.mean() + back.mean()) / 2), at=(float(at[0]), float(at[1])), off=far_off)


def _dense(a, b) -> tuple[np.ndarray, np.ndarray]:
    """Points close together on the ring ``a``, and how far they are from ``b``."""
    places = shapely.line_interpolate_point(a, np.arange(0, a.length, max(0.02, a.length / 600)))
    return places, shapely.distance(b, places)


def _made(pieces: list, p: np.ndarray, old, near: float, far: float, to: list[float] | None = None) -> _Ring | None:
    """The ring of the ``pieces``, its straight sides in the directions ``to`` when they are given."""
    if to is not None:
        ways = iter(to)
        pieces = [(a, k, np.array([*s[:2], math.cos(d := next(ways)), math.sin(d)]) if k == "line" else s, way) for a, k, s, way in pieces]
    if not (joined := _joined(pieces, p, far)):
        return None
    corners, cost, long = joined
    kinds = [k for _, k, *_ in pieces]
    out = _judged(corners, "mixed" if {*kinds} - {"line"} else "sides", sum(map(_price, kinds)) + cost, p, old, near, far)
    if out and "line" in kinds:
        out.sides = tuple((math.atan2(s[3], s[2]), size) for (_, k, s, _), size in zip(pieces, long) if k == "line")
        out.turned = partial(_made, pieces, p, old, near, far)
    return out


def _ring(ring, far: float, asked: bool) -> _Ring:
    """The regular shape of a ring of the plan, which has the solid on its left. When it is not ``asked`` a ring that has straight sides
    keeps them."""
    area = abs(Polygon(ring).area)
    near = min(NEAR, max(0.02, 0.03 * math.sqrt(area)))
    n = 2 * round(float(np.clip(ring.length / 0.16, 36, 80)))
    p = shapely.get_coordinates(shapely.line_interpolate_point(ring, np.arange(n) * ring.length / n))
    found = []
    middle, size = p.mean(0), float(np.hypot(*p.std(0)))
    z, every = (p - middle) / size, np.ones((1, n))
    for kind in ("circle", "ellipse"):
        w = every
        for _ in range(6):
            shapes, off, good = getattr(_Runs, "_" + kind)(w, z, None, None, every)
            w = every / (1 + (off * size / (near / 2)) ** 2) + 1e-9
        if good[0]:
            shape, way = _Runs._back(kind, shapes[0], middle, size)
            shape = _refined(kind, shape, way, p)
            found.append(_judged(_curve(shape, 0.0, way * 2 * math.pi, closed=True), kind, NUMBER * SIZES[kind], p, ring, near, far))
    runs, whole = _Runs(p, near, far), len(found)
    divided = [pieces for g in range(len(GAPS)) if len(pieces := runs.best(g)) > 1]
    found += [_made(pieces, p, ring, near, far) for pieces in divided]
    smooth = True
    if not asked:
        lines = runs.best(None)
        straight, _ = _pieces_off(lines, p, near)
        for k, pieces in enumerate(divided):
            off, bent = _pieces_off(pieces, p, near)
            if bent.any() and straight[bent].sum() * (PLAINLY if bent.mean() > STRAIGHT else 1) < off[bent].sum():  # a short arc among sides has to be nearer
                found[whole + k] = None
            smooth = smooth and bent.mean() > 1 - STRAIGHT
        found.append(_made(lines, p, ring, near, far))
    if smooth:
        found += [_judged(_smooth(p, k), "curve", NUMBER * (4 * k + 2) + UNEVEN, p, ring, near, far) for k in range(2, 7)]
    if not asked:
        whole_curve = ("circle", "ellipse", "curve")
        found = [f for f in found if f and (f.shape not in whole_curve or straight.sum() * PLAINLY >= (np.minimum(f.off, near)**2).sum())]
    found = [f for f in found if f]
    sound = [f for f in found if f.near >= SOUND and f.greatest <= far]
    if not sound:
        raise Irregular(min((f.greatest for f in found), default=math.inf))
    return min(sound, key=lambda f: f.score)


def _squared(rings: list[_Ring]) -> list[_Ring]:
    """The ``rings`` of a part with the sides that are nearly parallel, or square, made so: each is turned by no more than it takes
    to move its ends by SQUARE, the longest leading."""
    sides = sorted(((size, to, k, j) for k, r in enumerate(rings) for j, (to, size) in enumerate(r.sides)), reverse=True)
    turns = [[to for to, _ in r.sides] for r in rings]
    quarter = math.pi / 2
    while sides:
        lead = sides[0][1]
        off = [(to - lead + quarter / 2) % quarter - quarter / 2 for _, to, _, _ in sides]
        alike = [abs(math.sin(d)) * size / 2 < SQUARE and abs(d) < math.radians(12) for d, (size, *_) in zip(off, sides)]
        to = sum(d * size for d, yes, (size, *_) in zip(off, alike, sides) if yes) / sum(size for yes, (size, *_) in zip(alike, sides) if yes)
        for d, yes, (_, was, k, j) in zip(off, alike, sides):
            if yes:
                turns[k][j] = was - d + to
        sides = [s for s, yes in zip(sides, alike) if not yes]
    out = []
    for r, to in zip(rings, turns):
        new = r.turned(to) if r.turned else None
        out.append(new if new and new.near >= SOUND and new.greatest <= max(r.greatest + SQUARE, SAME) else r)
    return out


def _drawn_so(ring) -> bool:
    """Whether a ring has the few corners of a drawing, and not those of a survey."""
    corners = len(ring.simplify(SAME).coords) - 1
    return corners <= MANY or ring.length / corners >= SIDE


def regular(plan: Polygon | MultiPolygon, asked: bool = True) -> Found:
    """``plan`` with each ring in its regular shape, within FAR. Not ``asked``, only the rings as uneven as a survey makes them, nowhere
    farther than NEAR: else a recess or a projection that was built goes with the noise. Raises :class:`Irregular` when a ring has no
    shape near enough, or the walls would get thicker or thinner with it."""
    try:
        return _regular(plan, asked)
    except Irregular:
        if asked:
            raise
    try:  # how far it would go, and where
        found = _regular(plan, True)
    except Irregular as exc:
        raise Irregular(exc.greatest) from exc
    raise Irregular(found.greatest, found.place)


def _regular(plan: Polygon | MultiPolygon, asked: bool) -> Found:
    def own(ring) -> _Ring:
        return _Ring(shapely.get_coordinates(ring)[:-1], "own", 0.0, 1.0, 0.0, 0.0)

    parts, shapes, worst, means, place = [], [], 0.0, [], None
    for part in shapely.get_parts(shapely.orient_polygons(plan)):
        far = min(FAR, max(0.05, part.area / part.length))
        rings = []
        for ring in (part.exterior, *part.interiors):
            try:
                found = own(ring) if not asked and _drawn_so(ring) else _ring(ring, far, asked)
            except Irregular:
                if Polygon(ring).area > SMALL:
                    raise
                found = own(ring)
            rings.append(found)
        rings = _squared(rings)
        if not asked and max(r.greatest for r in rings) > NEAR:
            raise Irregular(max(r.greatest for r in rings))
        for k, r in enumerate(rings):
            if r.greatest > worst:
                worst, place = r.greatest, _place(r, k, part, plan)
        means += [(r.mean, ring.length) for r, ring in zip(rings, (part.exterior, *part.interiors))]
        parts.append(Polygon(rings[0].corners, [r.corners for r in rings[1:]]))
        shapes += [r.shape for r in rings]
        if not parts[-1].is_valid or abs(parts[-1].area / part.area - 1) > AREA:
            raise Irregular(worst)
    out = parts[0] if len(parts) == 1 else MultiPolygon(parts)
    if not out.is_valid:
        raise Irregular(worst)
    if worst <= SAME:
        return Found(plan, 0.0, 0.0, tuple(shapes))
    return Found(out, worst, sum(m * long for m, long in means) / sum(long for _, long in means), tuple(shapes), place)


def _compass(way) -> str:
    return ("e", "ne", "n", "nw", "w", "sw", "s", "se")[round(math.degrees(math.atan2(way[1], way[0])) / 45) % 8]


def _place(r: _Ring, k: int, part: Polygon, plan) -> Place:
    """Where the ring ``r``, the ``k``-th of ``part``, is farthest from the outline."""
    p, at = r.corners[::-1] if k else r.corners, np.array(r.at)  # anticlockwise
    middle = shapely.get_coordinates(Polygon(p).centroid)[0]
    a, b = p, np.roll(p, -1, 0)
    long = np.hypot(*(b - a).T)
    share = np.clip(((at - a) * (b - a)).sum(1) / np.maximum(long, 1e-12)**2, 0, 1)
    far = np.hypot(*(a + share[:, None] * (b - a) - at).T)
    i = int(far.argmin())
    sides = np.where(long >= SIDE, far, np.inf)  # the jamb of a recess is no side
    if r.sides and sides.min() <= far[i] + SIDE:
        i = int(sides.argmin())
        way = (b[i] - a[i]) / long[i]
        side, along = _compass((way[1], -way[0])), share[i] * long[i]
        along, way = (along, -way) if along <= long[i] / 2 else (long[i] - along, way)  # from the nearer end
        end = _compass(way)
    else:
        far = np.concatenate([[0], np.cumsum(long)])
        east = int((np.abs(np.arctan2(*(p - middle).T[::-1]))).argmin())
        side, end, along = _compass(at - middle), "", (far[i] + share[i] * long[i] - far[east]) % far[-1]
    rooms, parts = len(part.interiors), len(shapely.get_parts(plan))
    return Place(round(float(at[0]), 2), round(float(at[1]), 2), side, round(float(along), 1), end,
                 "" if not k else "." if rooms == 1 else _compass(middle - shapely.get_coordinates(part.centroid)[0]),
                 "" if parts == 1 else _compass(shapely.get_coordinates(part.centroid)[0] - shapely.get_coordinates(plan.centroid)[0]))


__all__ = ["FAR", "Found", "Irregular", "NEAR", "Place", "regular"]

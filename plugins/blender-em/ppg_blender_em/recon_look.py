"""The preserved masonry of a unit, as the photographs show it: its sample at true scale, for the *Realistico* look.

* :func:`sample` sees the main face of a completed unit straight on: the faces of the textured model within the proxy of
  the unit (or within its drawing, in plan or on an elevation), on the plane that holds most of them, or unrolled round
  their axis when a round, oval or battered tower holds more. It tells the masonry from holes, vegetation and deep shadow,
  and evens out the light; a reason in words when no 60 x 60 cm of good wall are left.
* :func:`usable` says, for a list, whether a unit has a sample.

:mod:`.recon_tile` makes of it a picture that repeats.

Everything is in metres and computed about the middle of the unit: the coordinates of a map lose nothing. The sample is never
finer than the photographs (the texture is measured, :func:`_texel` and :func:`_blown_up`).

No widgets and no Blender here; numpy and OpenCV do the work (the faces are drawn by :func:`_raster`, as Open3D, which has ray
casting, does not come with the plugin).
"""
from __future__ import annotations

import hashlib
import logging
import threading
import math
import warnings
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .emjson import _same
from .scene import _proxy_meshes as _every_proxy
from .scene import drawn_unit, elevation_unit
from .texts import number, t

log = logging.getLogger(__name__)

SMALLEST_M = 0.6  # the least good wall, both ways
FINEST_MPP, COARSEST_MPP = 0.002, 0.012  # metres per pixel: finer is of no use at the distance of a building, coarser shows no stones
WINDOW_M = (10.0, 6.0)  # the stretch of a longer wall that is sampled, where most of it is good
SAMPLE_PX = 12_000_000
MARGIN_M = 0.3  # how far from the outline the face may lie: a drawing follows the top of a wall, and walls lean
BEHIND_M, BEFORE_M = 0.35, 0.35  # the depth of the face: stones out of line, and nothing standing before it
SKY = 185  # how bright, at least, pale blue is sky: a blue stone in the sun is darker, or less blue
UNSEEN = 127  # the grey of the faces no photograph sees, in the textures of the program
GRID_M = 0.015  # the grid on which holes, light and vegetation are judged
SMALL_M = 3.0  # a sample less wide is seen to repeat along a wall, and said to be so
LOW_MPP = 0.005  # coarser is offered, and said to be
EDGE_M = 0.05  # how much nearer to another unit than to this one the surface is where it is of the other
SLOPE = math.tan(math.radians(38))  # a surface that turns away from the face by more is no wall: earth that lies against it
PAGES_BYTES = 600_000_000  # of the texture, in memory at once


class _No(Exception):
    """Why there is no sample: the text is for the user."""


@dataclass
class Sample:
    """The main face of a unit: ``image`` RGB (the light evened out), ``mask`` where it is good masonry, ``mpp`` metres per
    pixel both ways, ``shape`` "flat" or "round" (then unrolled at half the height of what is seen of it), ``unit`` by name;
    ``relief`` how far each pixel stands out of the face, in metres, None when not known; ``foot`` the height above the sea of its
    lower edge and ``rise`` the metres of face for a metre of height. Without a sample ``reason`` says why;
    of one that is usable ``note`` says what is to be known of it: little detail."""

    image: np.ndarray
    mask: np.ndarray
    mpp: float
    shape: str = "flat"
    unit: str = ""
    reason: str = ""
    note: str = ""
    relief: np.ndarray | None = field(default=None, repr=False)
    foot: float = 0.0
    rise: float = 1.0

    @property
    def usable(self) -> bool:
        return not self.reason


# -- the faces of the unit ---------------------------------------------------------------------------------------------------------

class _Outline:
    """Where a unit is, from the triangles ``tris`` (F, 3, 3, in the world) of its proxy or of the walls of its drawing."""

    def __init__(self, tris: np.ndarray, plan: list[list[np.ndarray]] | None = None):
        lo, hi = tris.min((0, 1)), tris.max((0, 1))
        self.centre = (lo + hi) / 2
        self.tris, self.zlo, self.zhi = tris - self.centre, lo[2] - self.centre[2], hi[2] - self.centre[2]
        lo, hi = lo[:2], hi[:2]
        self.lo, self.cell = lo - self.centre[:2] - 2 * MARGIN_M, max(0.02, float((hi - lo).max()) / 2000)
        inside = np.zeros(np.ceil((hi - lo + 4 * MARGIN_M) / self.cell).astype(int)[::-1] + 1, np.uint8)
        for rings in plan or [[tri] for tri in tris[:, :, :2]]:
            cv2.fillPoly(inside, [np.round((r - self.centre[:2] - self.lo) / self.cell * 16).astype(np.int32) for r in rings], 1, cv2.LINE_8, 4)
        r = int(np.ceil(MARGIN_M / self.cell))
        self.near = cv2.dilate(inside, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))

    def holds(self, p: np.ndarray) -> np.ndarray:
        """Whether the points ``p`` (about ``centre``) are within the outline and its margin: where to look for the faces."""
        ij = np.floor((p[:, :2] - self.lo) / self.cell)
        ok = (ij >= 0).all(1) & (ij < self.near.shape[::-1]).all(1) & (p[:, 2] >= self.zlo - 0.05) & (p[:, 2] <= self.zhi + 0.05)
        ij = np.where(ok[:, None], ij, 0).astype(np.int64)
        return ok & (self.near[ij[:, 1], ij[:, 0]] > 0)

    def span(self, frame) -> tuple[float, float, float, float]:
        """``(u0, v0, u1, v1)`` of the unit on a face."""
        uvd = frame.coords(self.tris).reshape(-1, 3)
        return uvd[:, 0].min(), uvd[:, 1].min(), uvd[:, 0].max(), uvd[:, 1].max()

    def mine(self, seen: "_Seen", others: list) -> np.ndarray:
        """Where on the grid of ``seen`` the surface is of this unit: before or behind its body, nor farther from it than from the
        front of another's. The layers dug away from a wall still fill the trench: their fronts are elsewhere."""
        near, far = seen.depth(self.tris, 0), seen.depth(self.tris, 0, back=True)
        gap = np.fmin(np.abs(seen.relief - near), np.abs(seen.relief - far))
        gap = np.where(np.isfinite(gap), gap, 9).astype(np.float32)
        own = gap < MARGIN_M + EDGE_M
        for tris in others:
            front = np.abs(seen.relief - seen.depth(tris - self.centre, 1))
            theirs = (np.where(np.isfinite(front), front, 9) < EDGE_M) & (front + 0.03 < gap)
            if theirs.any():
                theirs = cv2.morphologyEx(theirs.astype(np.uint8), cv2.MORPH_CLOSE, _disc(0.06, seen.cell))
                own &= cv2.dilate(theirs, _disc(0.03, seen.cell)) == 0
        return own


class _Drawn:
    """Where a unit is, from its drawing on an elevation, and ``upon`` it those of the smaller units drawn over it."""

    def __init__(self, entry: dict, geometry, upon: list):
        from pyarchinit_photogrammetry.engine import elevation_drawings as ed

        self.entry, self.frame = entry, ed.frame_of(entry)
        u0, v0, u1, v1 = geometry.bounds
        self.lo, self.cell = np.array([u0, v0]) - 0.1, max(0.01, max(u1 - u0, v1 - v0) / 2000)
        self.inside = np.zeros((int((v1 - v0 + 0.2) / self.cell) + 2, int((u1 - u0 + 0.2) / self.cell) + 2), np.uint8)
        for value, shape in ((1, geometry), *((0, g) for g in upon)):
            drawn = np.zeros_like(self.inside)
            for g in getattr(shape, "geoms", [shape]):
                rings = [np.round((np.asarray(r.coords)[:, :2] - self.lo) / self.cell).astype(np.int32) for r in (g.exterior, *g.interiors)]
                cv2.fillPoly(drawn, rings, 1)
            self.inside[drawn > 0] = value
        self.corners = np.array([[u0, v0], [u1, v0], [u1, v1], [u0, v1], [(u0 + u1) / 2, (v0 + v1) / 2]])
        self.centre = np.asarray(ed.world_of_uv(entry, self.corners[4:], np.zeros(1))[0], float)
        self.near = cv2.dilate(self.inside, _disc(MARGIN_M, self.cell))

    def _at(self, p: np.ndarray, where: np.ndarray) -> np.ndarray:
        uvd = self.frame.coords(p + self.centre)
        ij = np.floor((uvd[:, :2] - self.lo) / self.cell)
        ok = np.isfinite(uvd).all(1) & (ij >= 0).all(1) & (ij < where.shape[::-1]).all(1) & (np.abs(uvd[:, 2]) < 1.0)
        ij = np.where(ok[:, None], ij, 0).astype(np.int64)
        return ok & (where[ij[:, 1], ij[:, 0]] > 0)

    def holds(self, p: np.ndarray) -> np.ndarray:
        return self._at(p, self.near)

    def span(self, frame) -> tuple[float, float, float, float]:
        from pyarchinit_photogrammetry.engine import elevation_drawings as ed

        a, b = self.corners[:4], np.roll(self.corners[:4], -1, axis=0)
        edge = np.concatenate([a + (b - a) * k for k in np.linspace(0, 1, 50)])
        uvd = frame.coords(np.asarray(ed.world_of_uv(self.entry, edge, np.zeros(len(edge))), float) - self.centre)
        return uvd[:, 0].min(), uvd[:, 1].min(), uvd[:, 0].max(), uvd[:, 1].max()

    def mine(self, seen: "_Seen", others: list) -> np.ndarray:
        """Where on the grid of ``seen`` the surface was drawn as this unit: who drew it saw what is there."""
        return self._at(seen.points(), self.inside).reshape(seen.relief.shape)


def _is(e: dict, unit) -> bool:
    """Whether the proxy ``e`` is of ``unit``, by the fields of its form."""
    return bool(e.get("us")) and _same(e["us"], unit.us) and _same(e.get("tipo") or "US", unit.tipo) and (
        not e.get("area") or not unit.area or _same(e["area"], unit.area)) and (
        not e.get("sito") or not unit.data.get("sito") or _same(e["sito"], unit.data["sito"]))


def _proxy_meshes(chunk) -> list[tuple[dict, Path]]:
    """The proxies of what was dug. Those of the hypotheses are not: their solids stand where the remains they complete are, and
    accepting one would make every tile again."""
    return [(e, f) for e, f in _every_proxy(chunk) if not e.get("virtual")]


def _proxy_of(chunk, unit) -> tuple[dict, Path] | None:
    """The proxy of ``unit``: by the id the matrix knows it by, else by the fields of its form."""
    there = _proxy_meshes(chunk)
    for e, f in there:
        if e.get("node_id") and e["node_id"] in (unit.id, unit.node_uuid):
            return e, f
    return next(((e, f) for e, f in there if _is(e, unit)), None)


@lru_cache(maxsize=512)
def _triangles(path: str, _size: int, _time: int) -> np.ndarray | None:
    """The triangles of a proxy; None for a file that does not read or holds none."""
    import trimesh

    try:
        mesh = trimesh.load(path, process=False, force="mesh")
        tris = np.asarray(mesh.vertices, float)[np.asarray(mesh.faces, np.int64).reshape(-1, 3)]
    except Exception as exc:  # noqa: BLE001 - whatever the reader makes of what is in it
        log.info("%s: %s", Path(path).name, exc)
        return None
    return tris if len(tris) and np.isfinite(tris).all() else None


def _proxy_triangles(path: Path) -> np.ndarray | None:
    s = path.stat()
    return _triangles(str(path), s.st_size, s.st_mtime_ns)


def _walls_of(geometry) -> tuple[np.ndarray, list] | None:
    """The upright faces round a drawing in plan and its rings; None when it does not say how high the unit is."""
    polygons = [g for g in getattr(geometry, "geoms", [geometry]) if g.geom_type == "Polygon" and not g.is_empty]
    if not polygons or not geometry.has_z:
        return None
    rings = [[np.asarray(r.coords, float) for r in (g.exterior, *g.interiors)] for g in polygons]
    z = np.concatenate([r[:, 2] for g in rings for r in g])
    lo, hi = float(z.min()), float(z.max())
    if not np.isfinite(lo + hi) or hi - lo < 0.1:
        return None
    tris = []
    for hole, r in ((k > 0, r) for g in rings for k, r in enumerate(g)):
        a, b = r[:-1, :2], r[1:, :2]
        x, y = (a - r[0, :2]).T, (b - r[0, :2]).T
        if ((x[0] * y[1] - y[0] * x[1]).sum() < 0) != hole:
            a, b = b, a  # the fronts look outwards, and into a hole
        corners = [np.column_stack([q, np.full(len(q), h)]) for q, h in ((a, lo), (b, lo), (b, hi), (a, hi))]
        tris += [np.stack([corners[i] for i in t], axis=1) for t in ((0, 1, 2), (0, 2, 3))]
    return np.concatenate(tris), [[r[:, :2] for r in g] for g in rings]


def _elsewhere(chunk, unit) -> list[np.ndarray]:
    """The bodies of the other units of the chunk: what their proxies, or their drawings with heights, hold is not of ``unit``."""
    own = _proxy_of(chunk, unit)
    out = [_proxy_triangles(f) for e, f in _proxy_meshes(chunk) if (own is None or f != own[1]) and not _is(e, unit)]
    from pyarchinit_photogrammetry.archaeo.stratigraphy import UnitPolygon

    for d in ((chunk.meta or {}).get("drawings") or {}).get("units") or []:
        try:
            u = UnitPolygon.from_dict(d)
            if not _is({"us": u.us, "tipo": u.tipo, "area": u.area, "sito": u.sito}, unit):
                out.append((_walls_of(u.geometry) or (None,))[0])
        except Exception:  # noqa: BLE001 - a drawing that does not read is of no unit
            continue
    return [tris for tris in out if tris is not None]


def _where(chunk, unit):
    """The :class:`_Outline` (or :class:`_Drawn`) of ``unit``."""
    found, why = _proxy_of(chunk, unit), None
    if found is not None:
        tris = _proxy_triangles(found[1])
        if tris is not None:
            return _Outline(tris)
        why = t("il proxy {0} non si legge o è vuoto: calcolalo di nuovo", "the proxy {0} does not read or is empty: compute it again").format(found[1].name)
    drawn = drawn_unit(chunk, unit)
    if drawn is not None and not drawn.geometry.is_empty:
        body = _walls_of(drawn.geometry)
        if body is not None:
            return _Outline(*body)
        why = why or t("l'unità {0} è disegnata solo in pianta, senza quote: calcola prima il suo proxy",
                       "the unit {0} is drawn in plan only, without heights: compute the proxy first").format(unit.name)
    on = elevation_unit(chunk, unit)
    if on is not None and not on[1]["geometry"].is_empty:
        return _Drawn(on[0], on[1]["geometry"], _upon(chunk, *on))
    raise _No(why or t("l'unità {0} non ha né un proxy né un disegno in questo chunk: non si sa dov'è sul modello",
                       "the unit {0} has neither a proxy nor a drawing in this chunk: where it is on the model is not known").format(unit.name))


def _upon(chunk, entry: dict, row: dict) -> list:
    """The smaller units drawn on the same elevation: where they lie on this one - a repair, the filling of a door - they are seen."""
    from pyarchinit_photogrammetry.engine import elevation_drawings as ed

    mine, out = row["geometry"], []
    for r in ed.drawings(chunk, entry["id"])["units"]:
        g = r.get("geometry")
        if g is not None and not g.is_empty and (r.get("us"), r.get("area"), r.get("tipo")) != (row.get("us"), row.get("area"), row.get("tipo")) \
                and g.area < mine.area and g.intersects(mine):
            out.append(g)
    return out


@dataclass
class _Faces:
    """The textured faces of the model about a unit: their corners ``xyz`` (F, 3, 3) in metres about ``centre``, ``uv`` (F, 3, 2),
    the ``page`` of each and the files of the ``pages``."""

    centre: np.ndarray
    xyz: np.ndarray
    uv: np.ndarray
    page: np.ndarray
    pages: list[Path]


def _faces(chunk, where, check) -> _Faces:
    """The faces of the model that lie where the unit is. The file is read a block at a time: of a large survey only these
    faces come into memory."""
    from pyarchinit_photogrammetry.io.mesh_ply import PlyMesh, texture_files_of

    none = t("il modello del chunk non ha una texture: costruiscila con «Costruisci texture»",
             "the model of the chunk has no texture: build it with 'Build texture'")
    model, first = chunk.product_path("model"), chunk.product_path("model_textured")
    if model is None or not model.exists():
        raise _No(t("il chunk non ha un modello: costruiscilo con «Costruisci modello»", "the chunk has no model: build it with 'Build model'"))
    if first is None or first.suffix.lower() == ".obj":
        raise _No(none)
    broken = t("il modello {0} non si legge (il file è incompleto?): costruiscilo di nuovo",
               "the model {0} cannot be read (is the file cut short?): build it again").format(model.name)
    try:
        names = texture_files_of(model)
        mesh = PlyMesh(model)
    except Exception as exc:  # noqa: BLE001 - whatever is in the file
        log.info("%s: %s", model.name, exc)
        raise _No(broken) from exc
    pages = [first.parent / n for n in names] if len(names) > 1 else [first]
    coords = next((n for n in ("texcoord", "texcoords") if n in mesh.face_dtype.names and mesh.face_dtype[n].shape == (6,)), None)
    if coords is None:
        raise _No(none)
    try:
        records = mesh._faces  # the rows of the faces with their texture coordinates: the program has no other way to them
    except AttributeError as exc:
        raise _No(t("il modello non si legge con questa versione del programma: aggiorna il plugin, o il programma",
                    "the model cannot be read with this version of the program: update the plugin, or the program")) from exc
    near = np.zeros(mesh.n_vertices, bool)
    block = 1_000_000
    for a in range(0, mesh.n_vertices, block):
        check()
        near[a:a + block] = where.holds(chunk.to_world(mesh.xyz(slice(a, a + block))) - where.centre)
    index, uv, page = [], [], []
    for a in range(0, mesh.n_faces, block):
        check()
        part = records[a:a + block]
        f = np.array(part[mesh.index_field], np.int64)
        if len(f) and (f.min() < 0 or f.max() >= mesh.n_vertices):
            raise _No(broken)
        keep = np.nonzero(near[f].any(axis=1))[0]
        index.append(f[keep])
        uv.append(np.array(part[coords][keep], np.float64).reshape(-1, 3, 2))
        page.append(np.array(part["texnumber"][keep], np.int32) if "texnumber" in mesh.face_dtype.names else np.zeros(len(keep), np.int32))
    index, uv, page = np.concatenate(index), np.concatenate(uv), np.concatenate(page)
    if not len(index):
        raise _No(t("il modello del chunk non ha nulla dove sta l'unità", "the model of the chunk has nothing where the unit is"))
    used, inverse = np.unique(index, return_inverse=True)
    xyz = chunk.to_world(mesh.xyz(used)) - where.centre
    del mesh  # the file is mapped: Windows replaces no file that is
    ok = np.isfinite(uv).all((1, 2)) & (page >= 0) & (page < len(pages))
    out = ((uv < -1e-6) | (uv > 1 + 1e-6)).any((1, 2))  # the picture laid again beside itself
    uv[out] -= np.floor(uv[out].mean(1))[:, None]
    return _Faces(where.centre, xyz[inverse.reshape(-1, 3)][ok], uv[ok], page[ok], pages)


# -- the main face -----------------------------------------------------------------------------------------------------------------

UP = np.array([0.0, 0.0, 1.0])


class _Flat:
    """A plane seen from the side of its ``normal``: u to the right, v upwards along the face (a wall may lean), d towards us."""

    shape = "flat"

    def __init__(self, origin, normal):
        self.origin, self.normal = np.asarray(origin, float), np.asarray(normal, float) / np.linalg.norm(normal)
        u = np.cross(UP, self.normal)
        self.u = u / np.linalg.norm(u)
        self.v = np.cross(self.normal, self.u)

    def coords(self, p: np.ndarray) -> np.ndarray:
        q = p - self.origin
        return np.stack([q @ self.u, q @ self.v, q @ self.normal], axis=-1)

    def points(self, u: np.ndarray, v: np.ndarray, d: np.ndarray) -> np.ndarray:
        """The way back of :meth:`coords`."""
        return self.origin + u[:, None] * self.u + v[:, None] * self.v + d[:, None] * self.normal

    def height(self, v: float) -> tuple[float, float]:
        """How high ``v`` is, and how many metres of face a metre of height is."""
        return self.origin[2] + v * self.v[2], 1 / self.v[2]

    def fold(self, u: np.ndarray) -> np.ndarray:
        return np.ones(len(u), bool)


class _Round:
    """A round or oval wall, upright or leaning in, unrolled as seen from outside (``side`` 1) or from inside (-1): its radius
    is ``r0 + lean z + a cos 2th + b sin 2th`` about ``axis``; u is the length round it at the height ``mid``, v goes up the face."""

    shape = "round"

    def __init__(self, axis, r0: float, lean: float, a: float, b: float, side: int, mid: float, cut: float = np.pi):
        self.axis, self.r0, self.lean, self.a, self.b, self.side, self.mid, self.cut = axis, r0, lean, a, b, side, mid, cut
        self.rise = math.hypot(1.0, lean)
        th = cut + np.linspace(0, 2 * np.pi, 7201)
        r = self.radius(th, mid)
        step = np.hypot(np.diff(r), (r[1:] + r[:-1]) / 2 * np.diff(th))
        self.angles, self.run = th - cut, np.concatenate([[0.0], np.cumsum(step)])
        self.girth = float(self.run[-1])

    def radius(self, th, z):
        return self.r0 + self.lean * z + self.a * np.cos(2 * th) + self.b * np.sin(2 * th)

    def coords(self, p: np.ndarray) -> np.ndarray:
        x, y, z = p[..., 0] - self.axis[0], p[..., 1] - self.axis[1], p[..., 2]
        th = np.arctan2(y, x)
        s = np.interp(np.mod(th - self.cut, 2 * np.pi), self.angles, self.run)
        d = (np.hypot(x, y) - self.radius(th, z)) / self.rise
        return np.stack([s if self.side > 0 else self.girth - s, (z - self.mid) * self.rise, d * self.side], axis=-1)

    def points(self, u: np.ndarray, v: np.ndarray, d: np.ndarray) -> np.ndarray:
        th = self.cut + np.interp(u if self.side > 0 else self.girth - u, self.run, self.angles)
        z = self.mid + v / self.rise
        r = self.radius(th, z) + d * self.side * self.rise
        return np.column_stack([self.axis[0] + r * np.cos(th), self.axis[1] + r * np.sin(th), z])

    def height(self, v: float) -> tuple[float, float]:
        return self.mid + v / self.rise, self.rise

    def at(self, mid: float) -> "_Round":
        """The same wall unrolled at another height: there its widths are true."""
        return _Round(self.axis, self.r0, self.lean, self.a, self.b, self.side, mid, self.cut)

    def facing(self, p: np.ndarray) -> np.ndarray:
        """The unit vectors, in plan, out of the face towards the viewer at ``p``."""
        th = np.arctan2(p[:, 1] - self.axis[1], p[:, 0] - self.axis[0])
        turn = (-2 * self.a * np.sin(2 * th) + 2 * self.b * np.cos(2 * th)) / np.maximum(self.radius(th, p[:, 2]), 1e-3)
        n = np.column_stack([np.cos(th) + turn * np.sin(th), np.sin(th) - turn * np.cos(th)])
        return self.side * n / np.linalg.norm(n, axis=1)[:, None]

    def fold(self, u: np.ndarray) -> np.ndarray:
        """Which faces (their corners' ``u``, (F, 3)) do not go across the cut."""
        return np.ptp(u, axis=1) < self.girth / 2


def _upright(normals: np.ndarray, weight: np.ndarray, centres: np.ndarray, size: float = 0.3) -> np.ndarray:
    """The azimuth of every face smoothed over ``size`` metres, as the stones of a wall look every way. The two sides of a thin
    wall are smoothed together as one direction (the angles are doubled) and each face keeps its own side of it."""
    key = np.floor(centres / size).astype(np.int64)
    key -= key.min(0)
    n = key.max(0) + 1
    _, cell = np.unique((key[:, 0] * n[1] + key[:, 1]) * n[2] + key[:, 2], return_inverse=True)
    az = np.arctan2(normals[:, 1], normals[:, 0])
    w = weight * np.hypot(normals[:, 0], normals[:, 1])
    c, s = np.bincount(cell, w * np.cos(2 * az)), np.bincount(cell, w * np.sin(2 * az))
    smooth = 0.5 * np.arctan2(s, c)[cell]
    return np.where(np.cos(smooth - az) < 0, smooth + np.pi, smooth)


NEAR_M, ALIKE = 0.10, math.cos(math.radians(22))  # a face is of a plane (a round wall) this close to it, looking the same way


def _planes(c: np.ndarray, az: np.ndarray, w: np.ndarray, rng) -> list[tuple[float, _Flat]]:
    """The upright (or leaning) planes that hold most of the surface, the largest first, with the area each holds."""
    bins = np.bincount((np.floor(np.degrees(az) / 5).astype(int)) % 72, w, 72)
    wide = np.convolve(np.concatenate([bins[-4:], bins, bins[:4]]), np.ones(9), "valid")
    out = []
    for _ in range(5):
        k = int(wide.argmax())
        if wide[k] <= 0:
            break
        a0 = math.radians(5 * k + 2.5)
        wide[[(k + j) % 72 for j in range(-7, 8)]] = 0
        sel = np.nonzero(np.cos(az - a0) > math.cos(math.radians(30)))[0]
        if len(sel) < 3:
            continue
        few = sel if len(sel) <= 3000 else np.sort(rng.choice(sel, 3000, replace=False, p=w[sel] / w[sel].sum()))
        p, wp = c[few], w[few]
        best, frame = 0.0, None
        for _try in range(160):
            q = p[rng.integers(0, len(p), 3)]
            n = np.cross(q[1] - q[0], q[2] - q[0])
            size = np.linalg.norm(n)
            if size < 1e-4 or abs(n[2]) > 0.5 * size:
                continue
            n = n / size * np.sign(n[0] * math.cos(a0) + n[1] * math.sin(a0) or 1.0)
            if n[0] * math.cos(a0) + n[1] * math.sin(a0) < 0.8:
                continue
            got = float(wp[np.abs((p - q[0]) @ n) < NEAR_M].sum())
            if got > best:
                best, frame = got, _Flat(q[0], n)
        if frame is None:  # a low wall: upright, at the depth most of it has
            frame = _Flat(np.average(p, axis=0, weights=wp), [math.cos(a0), math.sin(a0), 0])
        for _fit in range(4):
            q = c[sel]
            on = np.abs((q - frame.origin) @ frame.normal) < NEAR_M
            if on.sum() < 3:
                break
            mid = np.average(q[on], axis=0, weights=w[sel][on])
            d = (q[on] - mid) * np.sqrt(w[sel][on])[:, None]
            n = np.linalg.eigh(d.T @ d)[1][:, 0]
            n = n if n @ frame.normal > 0 else -n
            if abs(n[2]) > 0.5 or n @ frame.normal < 0.9:
                break
            frame = _Flat(mid, n)
        look = math.atan2(frame.normal[1], frame.normal[0])
        mine = (np.cos(az - look) > ALIKE) & (np.abs((c - frame.origin) @ frame.normal) < NEAR_M)
        out.append((float(w[mine].sum()), frame))
    return sorted(out, key=lambda x: -x[0])


def _ring(c: np.ndarray, az: np.ndarray, w: np.ndarray, rng) -> tuple[float, _Round] | None:
    """The round, oval or battered wall that holds most of the surface and its area, or None."""
    few = np.arange(len(c)) if len(c) <= 6000 else np.sort(rng.choice(len(c), 6000, replace=False, p=w / w.sum()))
    p, wp, look = c[few], w[few], np.column_stack([np.cos(az[few]), np.sin(az[few])])
    best, seed = 0.0, None
    for _ in range(300):
        q = p[rng.integers(0, len(p), 3), :2]
        m = 2 * (q[1:] - q[0])
        det = m[0, 0] * m[1, 1] - m[0, 1] * m[1, 0]
        if abs(det) < 1e-3:
            continue
        k = (q[1:] ** 2).sum(1) - (q[0] ** 2).sum()
        o = np.array([k[0] * m[1, 1] - k[1] * m[0, 1], m[0, 0] * k[1] - m[1, 0] * k[0]]) / det
        r = float(np.hypot(*(q[0] - o)))
        if not 0.4 < r < 60:
            continue
        v = p[:, :2] - o
        far = np.hypot(v[:, 0], v[:, 1])
        turned = (v * look).sum(1) / np.maximum(far, 1e-6)
        on = np.abs(far - r) < 0.05 * r + NEAR_M
        got = max(float(wp[on & (turned > 0.85)].sum()), float(wp[on & (turned < -0.85)].sum()))
        if got > best:
            best, seed = got, (o, r, 1 if wp[on & (turned > 0.85)].sum() >= got else -1)
    if seed is None:
        return None
    o, r0, side = seed
    lean = a = b = 0.0
    for k in range(25):
        v = p[:, :2] - o
        far, th = np.hypot(v[:, 0], v[:, 1]), np.arctan2(v[:, 1], v[:, 0])
        e = far - (r0 + lean * p[:, 2] + a * np.cos(2 * th) + b * np.sin(2 * th))
        turned = side * (v * look).sum(1) / np.maximum(far, 1e-6)
        on = (np.abs(e) < max(NEAR_M, (0.05 * r0 + NEAR_M) * 0.85 ** k)) & (turned > 0.8)
        if on.sum() < 30:
            return None
        A = np.column_stack([np.cos(th), np.sin(th), np.ones(len(th)), p[:, 2], np.cos(2 * th), np.sin(2 * th)])[on]
        s = np.sqrt(wp[on] / np.maximum(1.0, np.abs(e[on]) / 0.02))
        if k < 6:  # the circle first: the oval of a piece of a ring is anything
            A = A[:, :4]
        x = np.linalg.lstsq(A * s[:, None], e[on] * s, rcond=1e-6)[0]
        o = o + x[:2]
        r0, lean = r0 + x[2], lean + x[3]
        if k >= 6:
            a, b = a + x[4], b + x[5]
    if not 0.4 < r0 < 60 or abs(lean) > 0.5 or math.hypot(a, b) > 0.2 * r0:
        return None
    ring = _Round(o, float(r0), float(lean), float(a), float(b), side, 0.0)
    d = ring.coords(c)[:, 2]
    turned = (ring.facing(c) * np.column_stack([np.cos(az), np.sin(az)])).sum(1)
    on = (np.abs(d) < NEAR_M) & (turned > ALIKE)
    th = np.degrees(np.arctan2(c[:, 1] - o[1], c[:, 0] - o[0]))
    if (w * on).sum() < 0.7 * w[(np.abs(d) < 3 * NEAR_M) & (turned > 0.5)].sum():  # a square pillar crosses its circle, and goes along it nowhere
        return None
    round_ = np.bincount(np.floor(th / 10).astype(int) % 36, w * on, 36)
    if (round_ > 0.05 * round_.max()).sum() < 5:
        return None
    gap = np.convolve(np.concatenate([round_, round_]), np.ones(3), "valid")[:36].argmin()  # unrolled from where there is least of it
    mid = float(np.percentile(c[on, 2], [2, 98]).mean())
    return float((w * on).sum()), _Round(o, float(r0), float(lean), float(a), float(b), side, mid, math.radians(10 * gap + 15))


def _frames(f: _Faces) -> list:
    """The faces of the unit to look at, the one that holds most of its surface first: a round wall when one circle (an oval) holds
    clearly more than any plane does."""
    n = np.cross(f.xyz[:, 1] - f.xyz[:, 0], f.xyz[:, 2] - f.xyz[:, 0])
    double = np.linalg.norm(n, axis=1)
    n = n / np.maximum(double, 1e-20)[:, None]
    side = (np.abs(n[:, 2]) < 0.7) & (double > 1e-12)
    if double[side].sum() / 2 < SMALLEST_M ** 2:
        raise _No(_small())
    c, w = f.xyz[side].mean(1), double[side] / 2
    az = _upright(n[side], w, c)
    rng = np.random.default_rng(0)
    planes, ring = _planes(c, az, w, rng), _ring(c, az, w, rng)
    frames = [x for area, x in planes if area >= SMALLEST_M ** 2 / 2][:3]
    if ring is not None and ring[0] > 1.25 * (planes[0][0] if planes else 0.0):
        frames.insert(0, ring[1])
    if not frames:
        raise _No(_small())
    return frames


def _small() -> str:
    return t("la parete conservata è troppo piccola: servono almeno {0} × {0} m di muratura senza buchi",
             "the preserved wall is too small: at least {0} x {0} m of masonry without holes are needed").format(number(SMALLEST_M))


# -- the picture of a face ---------------------------------------------------------------------------------------------------------

def _raster(px: np.ndarray, depth: np.ndarray, shape: tuple[int, int], check) -> np.ndarray:
    """Which triangle (``px`` (F, 3, 2) in pixels, centres at whole numbers; ``depth`` (F, 3), towards the viewer) is seen at each
    pixel, -1 where none: the nearest one. The triangles are drawn many at a time, with those of their size."""
    h, w = shape
    seen, front = np.full(h * w, -1, np.int64), np.full(h * w, -np.inf, np.float32)
    lo = np.maximum(np.ceil(px.min(1) - 1e-3).astype(np.int64), 0)
    hi = np.minimum(np.floor(px.max(1) + 1e-3).astype(np.int64), (w - 1, h - 1))
    a, b, c = px[:, 0], px[:, 1], px[:, 2]
    det = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    face = np.nonzero((hi >= lo).all(1) & (np.abs(det) > 1e-9))[0]
    lo, hi = lo[face], hi[face]
    piece = 256  # a large triangle is drawn in pieces
    while (big := (hi - lo >= piece).any(1)).any():
        axis = (hi - lo)[big].argmax(1)
        k = np.arange(len(axis))
        mid = (lo[big][k, axis] + hi[big][k, axis]) // 2
        hi1, lo2 = hi[big].copy(), lo[big].copy()
        hi1[k, axis], lo2[k, axis] = mid, mid + 1
        face = np.concatenate([face[~big], face[big], face[big]])
        lo, hi = np.concatenate([lo[~big], lo[big], lo2]), np.concatenate([hi[~big], hi1, hi[big]])
    size = np.ceil(np.log2(hi - lo + 1)).astype(np.int64)
    kind = size[:, 0] * 16 + size[:, 1]
    for k in np.unique(kind):
        of = np.nonzero(kind == k)[0]
        gw, gh = 1 << int(k // 16), 1 << int(k % 16)
        dy, dx = (x.ravel() for x in np.mgrid[0:gh, 0:gw])
        step = max(1, 2_000_000 // (gw * gh))
        for s in range(0, len(of), step):
            check()
            o = of[s:s + step]
            f = face[o]
            x, y = lo[o, 0, None] + dx, lo[o, 1, None] + dy
            inside = (x <= hi[o, 0, None]) & (y <= hi[o, 1, None])
            l1, l2 = _weights(px[f], x, y, det[f])
            i, j = np.nonzero(inside & (l1 >= -1e-6) & (l2 >= -1e-6) & (l1 + l2 <= 1 + 1e-6))
            l1, l2, f = l1[i, j], l2[i, j], f[i]
            z = (depth[f, 0] * (1 - l1 - l2) + depth[f, 1] * l1 + depth[f, 2] * l2).astype(np.float32)
            at = y[i, j] * w + x[i, j]
            np.maximum.at(front, at, z)
            won = front[at] == z
            seen[at[won]] = f[won]
    return seen


def _weights(tri: np.ndarray, x: np.ndarray, y: np.ndarray, det: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The shares of the second and third corner at ``x``, ``y`` (of shape (F, ...)) in the triangles ``tri`` (F, 3, 2)."""
    a, b, c = (tri[:, k][(...,) + (None,) * (x.ndim - 1)] if x.ndim > 1 else tri[:, k] for k in range(3))
    if x.ndim > 1:
        a, b, c = (np.moveaxis(q, 1, 0) for q in (a, b, c))
    else:
        a, b, c = a.T, b.T, c.T
    det = det.reshape((-1,) + (1,) * (x.ndim - 1))
    px, py = x - a[0], y - a[1]
    return (px * (c[1] - a[1]) - py * (c[0] - a[0])) / det, (py * (b[0] - a[0]) - px * (b[1] - a[1])) / det


class _Pages:
    """The pages of the texture, read when they are needed and kept while they are few (:data:`PAGES_BYTES`)."""

    def __init__(self, files: list[Path]):
        self.files, self.read, self.sizes = files, OrderedDict(), {}

    def _no(self, k: int, exc=None) -> _No:
        path = self.files[k]
        if exc is not None:
            log.info("%s: %s", path.name, exc)
        if not path.exists():
            return _No(t("manca il file {0} della texture del modello: costruiscila di nuovo", "the file {0} of the texture of the model is missing: build it again").format(path.name))
        return _No(t("la texture {0} del modello non si legge: costruiscila di nuovo", "the texture {0} of the model cannot be read: build it again").format(path.name))

    def size(self, k: int) -> tuple[int, int]:
        """Width and height of a page, from its header."""
        if k not in self.sizes:
            from PIL import Image

            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")  # a large page is no bomb
                    with Image.open(self.files[k]) as im:
                        self.sizes[k] = im.size
            except Exception as exc:  # noqa: BLE001 - whatever is in the file
                raise self._no(k, exc) from exc
        return self.sizes[k]

    def __getitem__(self, k: int) -> np.ndarray:
        if k not in self.read:
            w, h = self.size(k)
            while self.read and sum(p.nbytes for p in self.read.values()) + 3 * w * h > PAGES_BYTES:
                self.read.popitem(last=False)
            try:
                data = np.fromfile(str(self.files[k]), np.uint8)  # a path with accents on Windows
                image = cv2.imdecode(data, cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
            except (cv2.error, OSError, MemoryError) as exc:
                raise self._no(k, exc) from exc
            if image is None:
                raise self._no(k)
            self.read[k] = image
        self.read.move_to_end(k)
        return self.read[k]

    def colours(self, k: int, u: np.ndarray, v: np.ndarray) -> np.ndarray:
        """The colours (N, 3), BGR, at the texture coordinates ``u``, ``v`` of the page ``k``."""
        page = self[k]
        h, w = page.shape[:2]
        if u.min() < -1e-6 or u.max() > 1 + 1e-6 or v.min() < -1e-6 or v.max() > 1 + 1e-6:
            u, v = np.mod(u, 1), np.mod(v, 1)
        x, y = np.clip(u * w - 0.5, 0, w - 1), np.clip((1 - v) * h - 0.5, 0, h - 1)
        x0, y0 = int(x.min()), int(y.min())
        part = page[y0:int(y.max()) + 2, x0:int(x.max()) + 2]
        if max(part.shape[:2]) >= 32767:  # OpenCV's remap goes no further
            return part[np.round(y - y0).astype(int), np.round(x - x0).astype(int)]
        n, row = len(x), 4096
        full = int(np.ceil(n / row)) * row
        mx, my = (np.resize(q, full).reshape(-1, row).astype(np.float32) for q in (x - x0, y - y0))
        return cv2.remap(part, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).reshape(-1, 3)[:n]


def _blank(image: np.ndarray) -> np.ndarray:
    """Where the model has the one grey the program gives to faces that no photograph sees. In the JPEG it is off by some levels, by 13 at one
    place in twenty; no stone is so near to it all over seven pixels."""
    off = np.abs(image.astype(np.int16) - UNSEEN).max(2).astype(np.float32)
    return cv2.dilate((cv2.blur(off, (7, 7)) < 6).astype(np.uint8), np.ones((7, 7), np.uint8)) > 0


def _picture(f: _Faces, frame, window, mpp: float, pages: _Pages, check) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The face in ``window`` (u0, v0, u1, v1): its colours (BGR), where a photograph shows them, and how far it stands out."""
    uvd = frame.coords(f.xyz)
    u0, v0, u1, v1 = window
    shape = max(1, int(round((v1 - v0) / mpp))), max(1, int(round((u1 - u0) / mpp)))
    px = np.stack([(uvd[..., 0] - u0) / mpp - 0.5, (v1 - uvd[..., 1]) / mpp - 0.5], axis=-1)
    a, b, c = px[:, 0], px[:, 1], px[:, 2]
    turn = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    d = uvd[..., 2]
    # the faces that look at us (the rows go down: their corners go round the other way), in the depth of the wall
    keep = np.nonzero((turn < 0) & frame.fold(uvd[..., 0]) & (d.max(1) < BEFORE_M) & (d.min(1) > -BEHIND_M))[0]
    seen = _raster(px[keep], d[keep], shape, check)
    image, relief = np.zeros((shape[0] * shape[1], 3), np.uint8), np.full(shape[0] * shape[1], np.nan, np.float32)
    at = np.nonzero(seen >= 0)[0]
    face = keep[seen[at]]
    for p in np.unique(f.page[face]).tolist():  # a page at a time: they are large
        mine = np.nonzero(f.page[face] == p)[0]
        for s in range(0, len(mine), 2_000_000):
            check()
            i, k = at[mine[s:s + 2_000_000]], face[mine[s:s + 2_000_000]]
            y, x = np.divmod(i, shape[1])
            l1, l2 = _weights(px[k], x, y, turn[k])
            share = np.column_stack([1 - l1 - l2, l1, l2])
            relief[i] = (d[k] * share).sum(1)
            uv = (f.uv[k] * share[..., None]).sum(1)
            image[i] = pages.colours(p, uv[:, 0], uv[:, 1])
    image = image.reshape(*shape, 3)
    return image, (seen >= 0).reshape(shape) & ~_blank(image), relief.reshape(shape)


class _Seen:
    """The surface of a face on the grid it is judged on: how far it stands out (``relief``, NaN where there is none), ``corner``
    ``(u0, v1)`` and ``cell`` metres."""

    def __init__(self, frame, corner: tuple[float, float], relief: np.ndarray, cell: float, check):
        self.frame, self.corner, self.relief, self.cell, self.check = frame, corner, relief, cell, check

    def points(self) -> np.ndarray:
        """The middle of every cell, on the surface (about the middle of the unit)."""
        h, w = self.relief.shape
        v, u = np.mgrid[0:h, 0:w]
        return self.frame.points(self.corner[0] + (u.ravel() + 0.5) * self.cell, self.corner[1] - (v.ravel() + 0.5) * self.cell, np.nan_to_num(self.relief).ravel())

    def depth(self, tris: np.ndarray, front: bool, back: bool = False) -> np.ndarray:
        """How far the body ``tris`` stands out on the grid, its nearest face (``back``: its farthest), NaN where it is not;
        ``front``: of the faces that look at us only."""
        uvd = self.frame.coords(tris)
        px = np.stack([(uvd[..., 0] - self.corner[0]) / self.cell - 0.5, (self.corner[1] - uvd[..., 1]) / self.cell - 0.5], axis=-1)
        a, b, c = px[:, 0], px[:, 1], px[:, 2]
        turn = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        shape, out = self.relief.shape, np.full(self.relief.size, np.nan, np.float32)
        keep = np.nonzero(((turn < 0) if front else (turn != 0)) & self.frame.fold(uvd[..., 0]) & (px.max(1) >= 0).all(1) & (px.min(1) < shape[::-1]).all(1))[0]
        if len(keep):
            d = uvd[keep][..., 2]
            seen = _raster(px[keep], -d if back else d, shape, self.check)
            at = np.nonzero(seen >= 0)[0]
            k = seen[at]
            l1, l2 = _weights(px[keep][k], *np.divmod(at, shape[1])[::-1], turn[keep][k])
            out[at] = d[k, 0] * (1 - l1 - l2) + d[k, 1] * l1 + d[k, 2] * l2
        return out.reshape(shape)

    def steep(self) -> np.ndarray:
        """Where the surface, smoothed over a stone, turns away from the face: earth that slopes down before a wall."""
        there = np.isfinite(self.relief)
        if not there.any() or min(self.relief.shape) < 3:
            return np.zeros(self.relief.shape, bool)
        soft = _among(np.nan_to_num(self.relief), there, 0.06 / self.cell)
        dy, dx = np.gradient(soft, self.cell)
        return cv2.dilate((there & (np.hypot(dx, dy) > SLOPE)).astype(np.uint8), _disc(0.07, self.cell)) > 0


def _texel(f: _Faces, frame, pages: _Pages) -> float:
    """Metres per pixel of the texture on this face, as it is seen straight on: the median over its surface."""
    uvd = frame.coords(f.xyz)
    e1, e2 = uvd[:, 1, :2] - uvd[:, 0, :2], uvd[:, 2, :2] - uvd[:, 0, :2]
    surface = np.where(frame.fold(uvd[..., 0]), e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0], 0)  # the faces that look away: negative
    there = set(np.unique(f.page).tolist())
    sizes = np.array([pages.size(k) if k in there else (1, 1) for k in range(len(pages.files))], float)
    q = f.uv * sizes[f.page][:, None, :]
    g1, g2 = q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]
    drawn = np.abs(g1[:, 0] * g2[:, 1] - g1[:, 1] * g2[:, 0])
    on = (np.abs(uvd[..., 2]).max(1) < 2 * NEAR_M) & (drawn > 1e-9) & (surface > 0)
    if not on.any():
        raise _No(_small())
    size = np.sqrt(surface[on] / drawn[on])
    order = np.argsort(size)
    total = np.cumsum(surface[on][order])
    return float(size[order][np.searchsorted(total, total[-1] / 2)])


def _shrunk(x: np.ndarray, by: int) -> np.ndarray:
    h, w = (n // by for n in x.shape[:2])
    return cv2.resize(x[:h * by, :w * by], (w, h), interpolation=cv2.INTER_AREA)


def _blown_up(image: np.ndarray, mask: np.ndarray) -> float:
    """How many times larger than its detail a picture is, 1 when it is as fine as its pixels. What each halving of a picture
    loses is in a photograph about the same from one halving to the next; in one that was enlarged (a texture larger than the
    photographs give) the first halvings lose next to nothing. Cautious: of pictures enlarged 2, 3 and 4 times it says about
    1.8, 2.2 and 3."""
    g, inner = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32), mask.astype(np.float32)
    lost = []
    for _ in range(4):
        half, inner2 = _shrunk(g, 2), _shrunk(inner, 2)
        back = cv2.resize(half, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        on = cv2.erode(inner, np.ones((5, 5), np.uint8))[:back.shape[0], :back.shape[1]] > 0.99
        if on.sum() < 100:
            return 1.0
        lost.append(max(1e-3, float((g[:back.shape[0], :back.shape[1]] - back)[on].std())))
        g, inner = half, inner2
    share, enough = np.log(np.array(lost) / lost[3]), math.log(0.3)
    k = int((share >= enough).argmax())
    if k == 0:
        return 1.0
    by = 2 ** (k - (share[k] - enough) / (share[k] - share[k - 1]))
    return float(by) if by > 1.15 else 1.0


def _scaled(x: np.ndarray, by: float) -> np.ndarray:
    """``x`` with pixels ``by`` times larger, each the mean of those it takes the place of."""
    return cv2.resize(x, (max(1, round(x.shape[1] / by)), max(1, round(x.shape[0] / by))), interpolation=cv2.INTER_AREA)


# -- which of it is good masonry ---------------------------------------------------------------------------------------------------

@dataclass
class _Judged:
    """On a grid of ``cell`` metres: where a surface is seen (``there``) and it is of the unit (``mine``), vegetation, deep
    shadow, good masonry, the light on it, and the surface of the unit, seen in a photograph or not (``wall``)."""

    cell: float
    there: np.ndarray
    mine: np.ndarray
    plants: np.ndarray
    dark: np.ndarray
    good: np.ndarray
    gain: np.ndarray
    wall: np.ndarray


def _disc(metres: float, cell: float) -> np.ndarray:
    r = max(1, int(round(metres / cell)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _among(x: np.ndarray, mask: np.ndarray, sigma: float) -> np.ndarray:
    """``x`` smoothed counting only what is in ``mask`` (0 far from all of it)."""
    m = mask.astype(np.float32)
    w = cv2.GaussianBlur(m, (0, 0), sigma)
    return cv2.GaussianBlur(x.astype(np.float32) * m, (0, 0), sigma) / np.maximum(w, 1e-4)


def _judge(image: np.ndarray, there: np.ndarray, mpp: float, mine) -> _Judged:
    """``mine(cells)``: where on the grid, of so many pixels a cell, the surface is of the unit."""
    by = max(1, int(round(GRID_M / mpp)))
    m = there.astype(np.float32)
    share = _shrunk(m, by)
    small = _shrunk(image.astype(np.float32) * m[..., None], by) / np.maximum(share, 1e-3)[..., None]
    cell, there = by * mpp, share > 0.5
    b, g, r = (small[..., k] for k in range(3))
    there = cv2.morphologyEx(there.astype(np.uint8), cv2.MORPH_CLOSE, _disc(0.02, cell)) > 0  # a hole of 3-4 cm is filled
    top, low = small.max(2), small.min(2)
    strong = (top - low) / np.maximum(top, 1)
    green = (2 * g - r - b) / np.maximum(r + g + b, 1) > 0.09
    blue = (b > 1.12 * r) & (b > 1.02 * g) & (strong > 0.25)  # sky, a sheet, a sign: no stone is that blue
    blue |= (b > 1.15 * r) & (b > 0.96 * g) & (b > SKY)  # the pale sky, nearly cyan, that a photograph leaves along the edge of a wall
    odd = cv2.blur(((green | blue) & there).astype(np.float32), (max(3, int(0.06 / cell) | 1),) * 2)
    plants = cv2.dilate((odd > 0.4).astype(np.uint8), _disc(0.04, cell)) > 0
    light = np.log(np.maximum(0.114 * b + 0.587 * g + 0.299 * r, 2.0))
    wall = mine(by)
    own = there & wall
    stone = own & ~plants
    wide = _among(light, stone, 0.15 / cell)  # over more than a stone: a dark stone is no shadow
    dark = np.zeros_like(there)
    if stone.sum() > 50:
        lit = np.percentile(wide[stone], 85)
        dark = own & (wide < max(math.log(42.0), lit - math.log(1.0 / 0.5)))
        dark = cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_OPEN, _disc(0.06, cell))
        dark = cv2.dilate(dark, _disc(0.12, cell)) > 0 if dark.any() else dark > 0
    good = stone & ~dark
    good = cv2.copyMakeBorder(good.astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    good = cv2.erode(good, _disc(0.02, cell))[1:-1, 1:-1] > 0  # the rim of a hole, of a leaf
    return _Judged(cell, there, own, plants & own, dark, good, _gain(light, good, cell), wall)


def _gain(light: np.ndarray, good: np.ndarray, cell: float) -> np.ndarray:
    """What the colours are multiplied by for an even light: the logarithm of the light over the wall, a slope and a bow first
    and then what is left over more than a metre. The colour of a stone is smaller than that, and stays."""
    out = np.ones(light.shape, np.float32)
    if good.sum() < 100:
        return out
    y, x = np.nonzero(good)
    h, w = light.shape
    size = max(h, w)

    def terms(x, y):
        x, y = (x - w / 2) / size, (y - h / 2) / size
        one = [np.ones_like(x), x, y]
        return np.column_stack(one + ([x * x, x * y, y * y] if min(h, w) * cell > 1.5 else []))

    A, e = terms(x, y), light[y, x].astype(float)
    k = np.ones(len(e))
    for _ in range(6):
        c = np.linalg.lstsq(A * k[:, None], e * k, rcond=None)[0]
        left = np.abs(e - A @ c)
        k = np.sqrt(1 / np.maximum(1.0, left / max(1.4826 * np.median(left), 1e-3)))
    yy, xx = np.mgrid[0:h, 0:w]
    slope = (terms(xx.ravel(), yy.ravel()) @ c).reshape(h, w)
    rest = np.where(good, light - slope, 0).astype(np.float32)
    m = good.astype(np.float32)
    sigma = 0.6 / cell
    soft = cv2.GaussianBlur(rest * m, (0, 0), sigma) / (cv2.GaussianBlur(m, (0, 0), sigma) + 0.15)
    field = slope + soft
    return np.clip(np.exp(np.median(field[good]) - field), 0.35, 3.0).astype(np.float32)


def _room(good: np.ndarray, cell: float) -> bool:
    """Whether a square of :data:`SMALLEST_M` lies in the mask, as near as its grid tells."""
    n = max(1, int(math.floor(SMALLEST_M / cell)) - 2)
    if min(good.shape) < n:
        return False
    s = cv2.integral(good.astype(np.uint8))
    return bool((s[n:, n:] - s[:-n, n:] - s[n:, :-n] + s[:-n, :-n] == n * n).any())


def _why(j: _Judged) -> str:
    """Why there is no room for a sample on a face: what there would be room without."""
    if not _room(j.there, j.cell):
        return _small() if not _room(j.wall, j.cell) else \
            t("della parete non c'è una fotografia, o ha il grigio delle facce che nessuna foto vede: ne servono almeno {0} × {0} m con i colori delle fotografie",
              "there is no photograph of the wall, or it has the grey of the faces that no photograph sees: at least {0} x {0} m of it with the colours of photographs are needed").format(number(SMALLEST_M))
    if not _room(j.mine, j.cell):
        return t("dove sta l'unità il modello mostra altro (terra in pendenza, un'altra unità): della sua parete ne servono almeno {0} × {0} m",
                 "where the unit is the model shows something else (earth that slopes, another unit): at least {0} x {0} m of its wall are needed").format(number(SMALLEST_M))
    if j.dark.sum() > j.plants.sum():
        return t("la parete è in ombra profonda nelle fotografie: servono almeno {0} × {0} m in luce",
                 "the wall is in deep shadow in the photographs: at least {0} x {0} m in the light are needed").format(number(SMALLEST_M))
    if j.plants.any():
        return t("la parete è coperta da vegetazione o da altro che non è muratura: ne servono almeno {0} × {0} m liberi",
                 "the wall is covered by vegetation or by something that is not masonry: at least {0} x {0} m of it must be free").format(number(SMALLEST_M))
    return _small()


# -- the sample --------------------------------------------------------------------------------------------------------------------

@dataclass
class _Look:
    faces: _Faces
    frame: object
    pages: _Pages
    texel: float
    judged: _Judged
    corner: tuple[float, float]  # u0, v1 of the judged grid
    detail: float = 0.0  # metres: what the photographs really show, if the texture is larger than they are


def _bounds(f: _Faces, frame, where) -> tuple[float, float, float, float]:
    uvd = frame.coords(f.xyz).reshape(-1, 3)
    on = uvd[np.abs(uvd[:, 2]) < 2 * NEAR_M]
    if not len(on):
        raise _No(_small())
    u0, v0 = np.percentile(on[:, :2], 0.05, axis=0) - 0.01
    u1, v1 = np.percentile(on[:, :2], 99.95, axis=0) + 0.01
    unit = where.span(frame)
    u0, v0, u1, v1 = max(u0, unit[0] - EDGE_M), max(v0, unit[1] - EDGE_M), min(u1, unit[2] + EDGE_M), min(v1, unit[3] + EDGE_M)
    if u1 - u0 < SMALLEST_M * 0.9 or v1 - v0 < SMALLEST_M * 0.9:
        raise _No(_small())
    return float(u0), float(v0), float(u1), float(v1)


def _seen(f: _Faces, frame, window, mpp: float, where, others: list, pages: _Pages, check):
    """The face in ``window``, its colours, where there are any, how far it stands out, and what of it is good."""
    image, there, relief = _picture(f, frame, window, mpp, pages, check)
    return image, there, relief, _judge(image, there, mpp, _mine(frame, window, relief, mpp, where, others, check))


def _mine(frame, window, relief: np.ndarray, mpp: float, where, others: list, check):
    """For :func:`_judge`: where the surface is of the unit, and no earth lying against it."""
    def cells(by: int) -> np.ndarray:
        there = np.isfinite(relief)
        share = _shrunk(there.astype(np.float32), by)
        rel = np.where(share > 0.3, _shrunk(np.where(there, relief, 0).astype(np.float32), by) / np.maximum(share, 1e-3), np.nan)
        seen = _Seen(frame, (window[0], window[3]), rel, by * mpp, check)
        return where.mine(seen, others) & ~seen.steep()

    return cells


def _look(chunk, unit, check) -> _Look:
    """The best face of the unit, seen quickly: the one with most good masonry. Raises :class:`_No`."""
    where, others = _where(chunk, unit), _elsewhere(chunk, unit)
    f = _faces(chunk, where, check)
    pages = _Pages(f.pages)

    def quick(frame) -> _Look:
        u0, v0, u1, v1 = window = _bounds(f, frame, where)
        texel = _texel(f, frame, pages)
        _fine_enough(texel)
        mpp = max(GRID_M, (u1 - u0) / 4000, (v1 - v0) / 2000)
        fine = max(1, min(3, int(mpp / texel)))  # a pixel of the grid is the mean of a few of the texture
        *_, judged = _seen(f, frame, window, mpp / fine, where, others, pages, check)
        if not _room(judged.good, judged.cell):
            raise _No(_why(judged))
        return _Look(f, frame, pages, texel, judged, (u0, v1))

    first, best, most = None, None, 0.0
    for frame in _frames(f):
        check()
        try:
            look = quick(frame)
        except _No as exc:
            first = first or exc
            continue
        area = float(look.judged.good.sum()) * look.judged.cell ** 2
        if area > most:
            best, most = look, area
        if first is None and best is look and area > 0.6 * look.judged.there.sum() * look.judged.cell ** 2:
            break  # the face with most surface, mostly good: no other has more
        first = first or _No(_small())
    if best is None:
        raise first or _No(_small())
    if best.frame.shape == "round" and abs(best.frame.lean) > 0.005:  # true widths where it is sampled, not at half the height of the tower
        r0, r1, c0, c1 = _most(best.judged.good, best.judged.cell, WINDOW_M)
        rows = best.judged.good[r0:r1, c0:c1].sum(1)
        v = best.corner[1] - (r0 + (rows * (np.arange(len(rows)) + 0.5)).sum() / rows.sum()) * best.judged.cell
        best = quick(best.frame.at(best.frame.mid + float(v) / best.frame.rise))
    best.detail = _detail(best, check)
    _fine_enough(best.detail)
    return best


def _fine_enough(mpp: float) -> None:
    if mpp > COARSEST_MPP * 1.05:
        raise _No(t("le fotografie hanno troppo poco dettaglio: {0} mm per pixel, ne servono al più {1}",
                    "the photographs have too little detail: {0} mm per pixel, {1} at most are needed").format(
                        number(mpp * 1000, 0), number(COARSEST_MPP * 1000, 0)))


def _note(look: _Look) -> str:
    """What is to be known of a masonry that is good enough."""
    u0, _, u1, _ = _stretch(look)
    return "; ".join([t("dettaglio basso: {0} mm per pixel", "little detail: {0} mm per pixel").format(number(look.detail * 1000, 0))] * (look.detail > LOW_MPP * 1.1) +
                     [t("campione piccolo: la ripetizione può vedersi", "small sample: it may be seen to repeat")] * (u1 - u0 < SMALL_M))


def _detail(look: _Look, check) -> float:
    """The size in metres of the smallest thing the photographs show on the good masonry, on a piece of it at the scale of the
    texture."""
    r0, r1, c0, c1 = _most(look.judged.good, look.judged.cell, (2.5, 2.5))
    u0, v1, cell = *look.corner, look.judged.cell
    image, there, _ = _picture(look.faces, look.frame, (u0 + c0 * cell, v1 - r1 * cell, u0 + c1 * cell, v1 - r0 * cell), look.texel, look.pages, check)
    good = cv2.resize(look.judged.good[r0:r1, c0:c1].astype(np.uint8), there.shape[::-1], interpolation=cv2.INTER_NEAREST) > 0
    return look.texel * _blown_up(image, there & good)


def _most(good: np.ndarray, cell: float, size_m: tuple[float, float]) -> tuple[int, int, int, int]:
    """The window ``(row, row, column, column)`` of at most ``size_m`` (width, height) with most of what is good."""
    h, w = (min(n, int(m / cell)) for n, m in zip(good.shape, size_m[::-1]))
    s = cv2.integral(good.astype(np.uint8)).astype(np.int64)
    r, c = np.unravel_index((s[h:, w:] - s[:-h, w:] - s[h:, :-w] + s[:-h, :-w]).argmax(), (good.shape[0] - h + 1, good.shape[1] - w + 1))
    return int(r), int(r) + h, int(c), int(c) + w


def _stretch(look: _Look) -> tuple[float, float, float, float]:
    """The window ``(u0, v0, u1, v1)`` of the face to sample: all of it, or where most of a long wall is good."""
    r0, r1, c0, c1 = _most(look.judged.good, look.judged.cell, WINDOW_M)
    (u0, v1), cell = look.corner, look.judged.cell
    return u0 + c0 * cell, v1 - r1 * cell, u0 + c1 * cell, v1 - r0 * cell


def _filled(image: np.ndarray, there: np.ndarray, want: np.ndarray, mpp: float) -> np.ndarray:
    """The small holes (``want`` and not ``there``) in the colours of what is round them."""
    todo = want & ~there
    if not todo.any():
        return image
    out = image.copy()
    for metres in (0.006, 0.02):
        soft = np.stack([_among(image[..., k], there, max(1.0, metres / mpp)) for k in range(3)], axis=-1)
        near = cv2.GaussianBlur(there.astype(np.float32), (0, 0), max(1.0, metres / mpp)) > 0.02
        out[todo & near] = np.clip(soft[todo & near], 0, 255).astype(np.uint8)
        todo &= ~near
    return out


def sample(chunk, unit, progress=None) -> Sample:
    """The masonry of ``unit`` (of the matrix, :class:`.emjson.Unit`) as the photographs of ``chunk`` show it. Never raises for
    what is wrong with the wall: then the sample is not ``usable`` and says the ``reason``."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    progress = as_progress(progress)
    name = str(getattr(unit, "name", ""))
    try:
        progress(0.0, t("Muratura di {0}: la parete sul modello", "Masonry of {0}: the wall on the model").format(name))
        look, where, others = _look(chunk, unit, progress.check), _where(chunk, unit), _elsewhere(chunk, unit)
        progress(0.45, t("Muratura di {0}: la parete di fronte", "Masonry of {0}: the wall straight on").format(name))
        out = _sample(look, where, others, progress.check)
    except _No as exc:
        progress(1.0)
        return Sample(np.zeros((1, 1, 3), np.uint8), np.zeros((1, 1), bool), FINEST_MPP, unit=name, reason=str(exc))
    out.unit, out.note = name, _note(look)
    progress(1.0)
    return out


def _sample(look: _Look, where, others: list, check) -> Sample:
    window = _stretch(look)
    u0, v0, u1, v1 = window
    mpp = max(look.texel, FINEST_MPP, math.sqrt((u1 - u0) * (v1 - v0) / SAMPLE_PX))
    fine = min(3, max(1, round(mpp / look.texel)))  # a pixel is the mean of those of the texture it takes the place of
    while fine > 1 and (u1 - u0) * (v1 - v0) * (fine / mpp) ** 2 > 4 * SAMPLE_PX:
        fine -= 1
    image, there, relief = _picture(look.faces, look.frame, window, mpp / fine, look.pages, check)
    look.pages.read.clear()
    by = max(fine, look.detail / (mpp / fine))
    if by > 1:
        m = there.astype(np.float32)
        wide, share = image.shape[1], _scaled(m, by)
        image = np.clip(_scaled(image.astype(np.float32) * m[..., None], by) / np.maximum(share, 1e-3)[..., None], 0, 255).astype(np.uint8)
        relief = _scaled(np.where(there, relief, 0).astype(np.float32), by) / np.maximum(share, 1e-3)
        there = share > 0.5
        mpp *= wide / fine / image.shape[1]
    check()
    window = u0, v1 - image.shape[0] * mpp, u1, v1
    judged = _judge(image, there, mpp, _mine(look.frame, window, np.where(there, relief, np.nan).astype(np.float32), mpp, where, others, check))
    if not _room(judged.good, judged.cell):
        raise _No(_why(judged))
    size = image.shape[1], image.shape[0]
    grid = (max(1, size[0] // judged.good.shape[1]),) * 2
    big = judged.good.shape[1] * grid[0], judged.good.shape[0] * grid[0]

    def up(x, how):  # the grid has whole cells only: the odd rows and columns at the end have none
        return cv2.resize(x, big, interpolation=how)

    cut = slice(0, big[1]), slice(0, big[0])
    image, there, relief = image[cut], there[cut], relief[cut]
    good = up(judged.good.astype(np.uint8), cv2.INTER_NEAREST) > 0
    image = _filled(image, there, good, mpp)
    image = np.clip(image * up(judged.gain, cv2.INTER_LINEAR)[..., None] + 0.5, 0, 255).astype(np.uint8)
    foot, rise = look.frame.height(v1 - len(good) * mpp)
    return Sample(image[..., ::-1].copy(), good, float(mpp), look.frame.shape, relief=np.where(there, relief, np.nan).astype(np.float32),
                  foot=float(foot + look.faces.centre[2]), rise=float(rise))


def lightness(chunk, unit, check=lambda: None) -> float | None:
    """How light (L* of CIE Lab) the masonry of ``unit`` is as the photographs show it, in the sun and in the shade, on all its upright faces: the
    median over their surface; None when there is none. Without plants, deep shadow and what no photograph sees."""
    try:
        f = _faces(chunk, _where(chunk, unit), check)
        pages = _Pages(f.pages)
        normal = np.cross(f.xyz[:, 1] - f.xyz[:, 0], f.xyz[:, 2] - f.xyz[:, 0])
        area = np.linalg.norm(normal, axis=1)
        weight = np.where(np.abs(normal[:, 2]) < 0.6 * area, area, 0.0)
        if not weight.sum():
            return None
        rng = np.random.default_rng(0)
        k = rng.choice(len(weight), 40_000, p=weight / weight.sum())
        uv = np.einsum("nkc,ncd->nkd", rng.dirichlet((1, 1, 1), (len(k), 8)), f.uv[k])
        seen = np.zeros((len(k), 8, 3), np.float32)
        for p in np.unique(f.page[k]).tolist():
            check()
            i = f.page[k] == p
            at = uv[i].reshape(-1, 2)
            seen[i] = pages.colours(p, at[:, 0], at[:, 1]).reshape(-1, 8, 3)
    except _No:
        return None
    b, g, r = seen.mean(1).T
    plants = (2 * g - r - b) / np.maximum(r + g + b, 1) > 0.09
    blank = np.abs(seen - UNSEEN).max(2).mean(1) < 8
    good = ~plants & ~blank & (0.114 * b + 0.587 * g + 0.299 * r > 42)
    if good.mean() < 0.02:
        return None
    return float(np.median(light_of(luminance(seen[good][..., ::-1]).mean(1))))


def luminance(rgb: np.ndarray) -> np.ndarray:
    """Of colours 0-255, the light they send back, 0-1."""
    x = np.asarray(rgb, np.float32) / 255
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4) @ np.array([0.2126, 0.7152, 0.0722], np.float32)


def light_of(y):
    """L* of a luminance 0-1."""
    return np.where(np.asarray(y) > 0.008856, 116 * np.cbrt(y) - 16, 903.3 * np.asarray(y))


_KNOWN: OrderedDict = OrderedDict()  # what usable() found, by the files it was found in
_KNOWING = threading.Lock()  # one thread at a time reads or writes it


def _stamp(chunk, unit) -> tuple:
    """What :func:`usable` depends on, cheaply: the files and their times, where the chunk is, the drawings of the unit."""
    from pyarchinit_photogrammetry.io.mesh_ply import texture_files_of

    files = [p for p in (chunk.product_path("model"), chunk.product_path("model_textured")) if p is not None]
    if files and files[0].exists():
        try:
            files += [files[0].parent / n for n in texture_files_of(files[0])]
        except Exception:  # noqa: BLE001 - a file that is no model: :func:`_faces` says so
            pass
    files += [f for _, f in _proxy_meshes(chunk)]  # the others too: what is of them is not of the unit
    on = elevation_unit(chunk, unit)
    drawn = [repr(((chunk.meta or {}).get("drawings") or {}).get("units"))]
    if on is not None:
        from pyarchinit_photogrammetry.engine import elevation_drawings as ed

        drawn += [repr(on[0].get("frame")), *(g.wkt for r in ed.drawings(chunk, on[0]["id"])["units"] if (g := r.get("geometry")) is not None)]
    stats = tuple((str(p), p.stat().st_size, p.stat().st_mtime_ns) if p.exists() else (str(p), 0, 0) for p in files)
    return stats, np.asarray(chunk.transform).tobytes(), hashlib.sha1("\n".join(drawn).encode()).hexdigest(), unit.name, t("it", "en")


def stamp(chunk, unit) -> str:
    """By which a tile made before is known to be of the same model, texture and outline; no path in it."""
    files, *rest = _stamp(chunk, unit)
    return hashlib.sha1(repr(([(Path(p).name, size, time) for p, size, time in files], rest[:2], unit.name)).encode()).hexdigest()


def usable(chunk, unit, check=lambda: None) -> tuple[bool, str]:
    """Whether :func:`sample` finds good masonry on ``unit``, and why not, or what is to be known of it ("dettaglio basso"). The first time it takes a second or two for a large
    model (it reads the texture); asked again about the same files it answers at once. ``check()``, called while the model is read, raises to
    give up: nothing is kept then. The pane and the steps ask from their own threads."""
    key = _stamp(chunk, unit)
    with _KNOWING:
        found = _KNOWN.get(key)
    if found is None:
        try:
            found = True, _note(_look(chunk, unit, check))
        except _No as exc:
            found = False, str(exc)
        with _KNOWING:
            _KNOWN[key] = found
            while len(_KNOWN) > 256:
                _KNOWN.popitem(last=False)
    return found


__all__ = ["Sample", "sample", "stamp", "usable"]

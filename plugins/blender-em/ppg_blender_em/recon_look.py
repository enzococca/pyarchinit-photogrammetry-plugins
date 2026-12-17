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

import logging
import math
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .emjson import _same
from .scene import _proxy_meshes, drawn_unit, elevation_unit
from .texts import number, t

log = logging.getLogger(__name__)

SMALLEST_M = 0.6  # the least good wall, both ways
FINEST_MPP, COARSEST_MPP = 0.002, 0.012  # metres per pixel: finer is of no use at the distance of a building, coarser shows no stones
WINDOW_M = (10.0, 6.0)  # the stretch of a longer wall that is sampled, where most of it is good
SAMPLE_PX = 12_000_000
MARGIN_M = 0.3  # how far from the outline the face may lie: a drawing follows the top of a wall, and walls lean
BEHIND_M, BEFORE_M = 0.35, 0.35  # the depth of the face: stones out of line, and nothing standing before it
GRID_M = 0.015  # the grid on which holes, light and vegetation are judged


class _No(Exception):
    """Why there is no sample: the text is for the user."""


@dataclass
class Sample:
    """The main face of a unit: ``image`` RGB (the light evened out), ``mask`` where it is good masonry, ``mpp`` metres per
    pixel both ways, ``shape`` "flat" or "round" (then unrolled at half its height), ``unit`` and ``chunk`` by name;
    ``relief`` how far each pixel stands out of the face, in metres, None when not known. Without a sample ``reason`` says why."""

    image: np.ndarray
    mask: np.ndarray
    mpp: float
    shape: str = "flat"
    unit: str = ""
    chunk: str = ""
    reason: str = ""
    relief: np.ndarray | None = field(default=None, repr=False)

    @property
    def usable(self) -> bool:
        return not self.reason


# -- the faces of the unit ---------------------------------------------------------------------------------------------------------

class _Outline:
    """Where the unit is, from its proxy or its drawing in plan: a raster of the plan and a range of heights, about ``centre``.
    ``shapes``: polygons of the plan, each a list of rings (the first, then its holes)."""

    def __init__(self, shapes: list[list[np.ndarray]], zlo: float, zhi: float):
        every = np.concatenate([s[0] for s in shapes])
        lo, hi = every.min(0), every.max(0)
        z = (zlo + zhi) / 2 if np.isfinite(zlo + zhi) else 0.0
        self.centre, self.zlo, self.zhi = np.array([*(lo + hi) / 2, z]), zlo - z, zhi - z
        self.lo, self.cell = lo - self.centre[:2] - 2 * MARGIN_M, max(0.02, float((hi - lo).max()) / 2000)
        self.inside = np.zeros(np.ceil((hi - lo + 4 * MARGIN_M) / self.cell).astype(int)[::-1] + 1, np.uint8)
        for rings in shapes:
            cv2.fillPoly(self.inside, [np.round((r - self.centre[:2] - self.lo) / self.cell * 16).astype(np.int32) for r in rings], 1, cv2.LINE_8, 4)
        r = int(np.ceil(MARGIN_M / self.cell))
        self.near = cv2.dilate(self.inside, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))

    def holds(self, p: np.ndarray) -> np.ndarray:
        """Whether the points ``p`` (about ``centre``) are within the outline and its margin."""
        ij = np.floor((p[:, :2] - self.lo) / self.cell)
        ok = (ij >= 0).all(1) & (ij < self.near.shape[::-1]).all(1) & (p[:, 2] >= self.zlo - 0.05) & (p[:, 2] <= self.zhi + 0.05)
        ij = np.where(ok[:, None], ij, 0).astype(np.int64)
        return ok & (self.near[ij[:, 1], ij[:, 0]] > 0)

    def limits(self, frame: "_Flat") -> tuple[float, float, float, float]:
        """``(u0, v0, u1, v1)`` of the unit on a flat face: the wall may go on beside it, and that is another unit."""
        yx = np.argwhere(self.inside > 0)
        xy = self.lo + (yx[:, ::-1] + 0.5) * self.cell
        uvd = frame.coords(np.column_stack([xy, np.full(len(xy), frame.origin[2])]))
        near = uvd[np.abs(uvd[:, 2]) < 2 * MARGIN_M]
        near = near if len(near) else uvd
        rise = frame.v[2]
        return near[:, 0].min(), (self.zlo - frame.origin[2]) / rise, near[:, 0].max(), (self.zhi - frame.origin[2]) / rise


class _Drawn:
    """Where the unit is, from its drawing on an elevation."""

    zlo, zhi = -np.inf, np.inf

    def __init__(self, entry: dict, geometry):
        from pyarchinit_photogrammetry.engine import elevation_drawings as ed

        self.frame = ed.frame_of(entry)
        u0, v0, u1, v1 = geometry.bounds
        self.lo, self.cell = np.array([u0, v0]) - 0.1, max(0.01, max(u1 - u0, v1 - v0) / 2000)
        self.inside = np.zeros((int((v1 - v0 + 0.2) / self.cell) + 2, int((u1 - u0 + 0.2) / self.cell) + 2), np.uint8)
        for g in getattr(geometry, "geoms", [geometry]):
            rings = [np.round((np.asarray(r.coords)[:, :2] - self.lo) / self.cell).astype(np.int32) for r in (g.exterior, *g.interiors)]
            cv2.fillPoly(self.inside, rings, 1)
        mid = np.array([[(u0 + u1) / 2, (v0 + v1) / 2]])
        self.centre = np.asarray(ed.world_of_uv(entry, mid, np.zeros(1))[0], float)

    def holds(self, p: np.ndarray) -> np.ndarray:
        uvd = self.frame.coords(p + self.centre)
        ij = np.floor((uvd[:, :2] - self.lo) / self.cell)
        ok = np.isfinite(uvd).all(1) & (ij >= 0).all(1) & (ij < self.inside.shape[::-1]).all(1) & (np.abs(uvd[:, 2]) < 1.0)
        ij = np.where(ok[:, None], ij, 0).astype(np.int64)
        return ok & (self.inside[ij[:, 1], ij[:, 0]] > 0)

    def limits(self, frame):
        return None


def _proxy_of(chunk, unit) -> tuple[dict, Path] | None:
    """The proxy of ``unit``: by the id the matrix knows it by, else by the fields of its form."""
    there = _proxy_meshes(chunk)
    for e, f in there:
        if e.get("node_id") and e["node_id"] in (unit.id, unit.node_uuid):
            return e, f
    for e, f in there:
        if e.get("us") and _same(e["us"], unit.us) and _same(e.get("tipo") or "US", unit.tipo) and (
                not e.get("area") or not unit.area or _same(e["area"], unit.area)) and (
                not e.get("sito") or not unit.data.get("sito") or _same(e["sito"], unit.data["sito"])):
            return e, f
    return None


def _where(chunk, unit):
    """The :class:`_Outline` (or :class:`_Drawn`) of ``unit``."""
    found = _proxy_of(chunk, unit)
    if found is not None:
        import trimesh

        mesh = trimesh.load(str(found[1]), process=False, force="mesh")
        v, f = np.asarray(mesh.vertices, float), np.asarray(mesh.faces, np.int64)
        if len(f):
            return _Outline([[tri] for tri in v[f][:, :, :2]], float(v[:, 2].min()), float(v[:, 2].max()))
    drawn = drawn_unit(chunk, unit)
    if drawn is not None and not drawn.geometry.is_empty:
        g = drawn.geometry
        shapes = [[np.asarray(r.coords, float)[:, :2] for r in (x.exterior, *x.interiors)] for x in getattr(g, "geoms", [g]) if x.geom_type == "Polygon"]
        if shapes:
            return _Outline(shapes, -np.inf, np.inf)
    on = elevation_unit(chunk, unit)
    if on is not None and not on[1]["geometry"].is_empty:
        return _Drawn(on[0], on[1]["geometry"])
    raise _No(t("l'unità {0} non ha né un proxy né un disegno in questo chunk: non si sa dov'è sul modello",
                "the unit {0} has neither a proxy nor a drawing in this chunk: where it is on the model is not known").format(unit.name))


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
    if model is None or not model.exists() or first is None or first.suffix.lower() == ".obj":
        raise _No(none)
    names = texture_files_of(model)
    pages = [first.parent / n for n in names] if len(names) > 1 else [first]
    try:
        mesh = PlyMesh(model)
    except (ValueError, KeyError, OSError) as exc:
        log.info("%s: not a textured model (%s)", model.name, exc)
        raise _No(none) from exc
    coords = next((n for n in ("texcoord", "texcoords") if n in mesh.face_dtype.names and mesh.face_dtype[n].shape == (6,)), None)
    if coords is None:
        raise _No(none)
    near = np.zeros(mesh.n_vertices, bool)
    block = 1_000_000
    for a in range(0, mesh.n_vertices, block):
        check()
        near[a:a + block] = where.holds(chunk.to_world(mesh.xyz(slice(a, a + block))) - where.centre)
    index, uv, page = [], [], []
    for a in range(0, mesh.n_faces, block):
        check()
        part = mesh._faces[a:a + block]
        f = np.array(part[mesh.index_field], np.int64)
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
    """The pages of the texture, read when they are needed. A page is kept while the unit is looked at."""

    def __init__(self, files: list[Path]):
        self.files, self.read = files, {}

    def __getitem__(self, k: int) -> np.ndarray:
        if k not in self.read:
            raw = self.files[k]
            image = cv2.imdecode(np.fromfile(str(raw), np.uint8), cv2.IMREAD_COLOR) if raw.exists() else None  # a path with accents on Windows
            if image is None:
                raise _No(t("la texture del modello non si legge: costruiscila di nuovo", "the texture of the model cannot be read: build it again"))
            self.read[k] = image
        return self.read[k]

    def colours(self, k: int, u: np.ndarray, v: np.ndarray) -> np.ndarray:
        """The colours (N, 3), BGR, at the texture coordinates ``u``, ``v`` of the page ``k``."""
        page = self[k]
        h, w = page.shape[:2]
        x, y = np.clip(u * w - 0.5, 0, w - 1), np.clip((1 - v) * h - 0.5, 0, h - 1)
        x0, y0 = int(x.min()), int(y.min())
        part = page[y0:int(y.max()) + 2, x0:int(x.max()) + 2]
        if max(part.shape[:2]) >= 32767:  # OpenCV's remap goes no further
            return part[np.round(y - y0).astype(int), np.round(x - x0).astype(int)]
        n, row = len(x), 4096
        full = int(np.ceil(n / row)) * row
        mx, my = (np.resize(q, full).reshape(-1, row).astype(np.float32) for q in (x - x0, y - y0))
        return cv2.remap(part, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).reshape(-1, 3)[:n]


def _picture(f: _Faces, frame, window, mpp: float, pages: _Pages, check) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The face in ``window`` (u0, v0, u1, v1): its colours (BGR), where there are any, and how far it stands out."""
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
    for s in range(0, len(at), 2_000_000):
        check()
        i, k = at[s:s + 2_000_000], face[s:s + 2_000_000]
        y, x = np.divmod(i, shape[1])
        l1, l2 = _weights(px[k], x, y, turn[k])
        share = np.column_stack([1 - l1 - l2, l1, l2])
        relief[i] = (d[k] * share).sum(1)
        uv = (f.uv[k] * share[..., None]).sum(1)
        for p in np.unique(f.page[k]):
            of = f.page[k] == p
            image[i[of]] = pages.colours(int(p), uv[of, 0], uv[of, 1])
    return image.reshape(*shape, 3), (seen >= 0).reshape(shape), relief.reshape(shape)


def _texel(f: _Faces, frame, pages: _Pages) -> float:
    """Metres per pixel of the texture on this face, as it is seen straight on: the median over its surface."""
    uvd = frame.coords(f.xyz)
    e1, e2 = uvd[:, 1, :2] - uvd[:, 0, :2], uvd[:, 2, :2] - uvd[:, 0, :2]
    surface = np.where(frame.fold(uvd[..., 0]), e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0], 0)  # the faces that look away: negative
    sizes = np.array([pages[k].shape[1::-1] if (f.page == k).any() else (1, 1) for k in range(len(pages.files))], float)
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
    """On a grid of ``cell`` metres: where there is a surface, vegetation, deep shadow, good masonry, and the light on it."""

    cell: float
    there: np.ndarray
    plants: np.ndarray
    dark: np.ndarray
    good: np.ndarray
    gain: np.ndarray


def _disc(metres: float, cell: float) -> np.ndarray:
    r = max(1, int(round(metres / cell)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _among(x: np.ndarray, mask: np.ndarray, sigma: float) -> np.ndarray:
    """``x`` smoothed counting only what is in ``mask`` (0 far from all of it)."""
    m = mask.astype(np.float32)
    w = cv2.GaussianBlur(m, (0, 0), sigma)
    return cv2.GaussianBlur(x.astype(np.float32) * m, (0, 0), sigma) / np.maximum(w, 1e-4)


def _judge(image: np.ndarray, there: np.ndarray, mpp: float) -> _Judged:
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
    odd = cv2.blur(((green | blue) & there).astype(np.float32), (max(3, int(0.06 / cell) | 1),) * 2)
    plants = cv2.dilate((odd > 0.4).astype(np.uint8), _disc(0.04, cell)) > 0
    light = np.log(np.maximum(0.114 * b + 0.587 * g + 0.299 * r, 2.0))
    stone = there & ~plants
    wide = _among(light, stone, 0.15 / cell)  # over more than a stone: a dark stone is no shadow
    dark = np.zeros_like(there)
    if stone.sum() > 50:
        lit = np.percentile(wide[stone], 85)
        dark = there & (wide < max(math.log(42.0), lit - math.log(1.0 / 0.5)))
        dark = cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_OPEN, _disc(0.06, cell))
        dark = cv2.dilate(dark, _disc(0.12, cell)) > 0 if dark.any() else dark > 0
    good = stone & ~dark
    good = cv2.copyMakeBorder(good.astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    good = cv2.erode(good, _disc(0.02, cell))[1:-1, 1:-1] > 0  # the rim of a hole, of a leaf
    return _Judged(cell, there, plants & there, dark, good, _gain(light, good, cell))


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
        return _small()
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


def _bounds(f: _Faces, frame, where) -> tuple[float, float, float, float]:
    uvd = frame.coords(f.xyz).reshape(-1, 3)
    on = uvd[np.abs(uvd[:, 2]) < 2 * NEAR_M]
    if not len(on):
        raise _No(_small())
    u0, v0 = np.percentile(on[:, :2], 0.05, axis=0) - 0.01
    u1, v1 = np.percentile(on[:, :2], 99.95, axis=0) + 0.01
    unit = where.limits(frame) if frame.shape == "flat" else None
    if unit is not None:
        u0, v0, u1, v1 = max(u0, unit[0]), max(v0, unit[1]), min(u1, unit[2]), min(v1, unit[3])
    elif frame.shape == "round":
        v0, v1 = max(v0, (where.zlo - frame.mid) * frame.rise), min(v1, (where.zhi - frame.mid) * frame.rise)
    if u1 - u0 < SMALLEST_M * 0.9 or v1 - v0 < SMALLEST_M * 0.9:
        raise _No(_small())
    return float(u0), float(v0), float(u1), float(v1)


def _look(chunk, unit, check) -> _Look:
    """The best face of the unit, seen quickly: the first that has room for a sample. Raises :class:`_No`."""
    where = _where(chunk, unit)
    f = _faces(chunk, where, check)
    pages = _Pages(f.pages)
    first: _No | None = None
    for frame in _frames(f):
        check()
        try:
            u0, v0, u1, v1 = window = _bounds(f, frame, where)
            texel = _texel(f, frame, pages)
            if texel > COARSEST_MPP * 1.05:
                raise _No(t("le fotografie hanno troppo poco dettaglio: {0} mm per pixel, ne servono al più {1}",
                            "the photographs have too little detail: {0} mm per pixel, {1} at most are needed").format(
                                number(texel * 1000, 0), number(COARSEST_MPP * 1000, 0)))
            mpp = max(GRID_M, (u1 - u0) / 4000, (v1 - v0) / 2000)
            fine = max(1, min(3, int(mpp / texel)))  # a pixel of the grid is the mean of a few of the texture
            image, there, _ = _picture(f, frame, window, mpp / fine, pages, check)
            judged = _judge(image, there, mpp / fine)
            if _room(judged.good, judged.cell):
                return _Look(f, frame, pages, texel, judged, (u0, v1))
            raise _No(_why(judged))
        except _No as exc:
            first = first or exc
    raise first or _No(_small())


def _stretch(look: _Look) -> tuple[float, float, float, float]:
    """The window ``(u0, v0, u1, v1)`` of the face to sample: all of it, or where most of a long wall is good."""
    good, cell = look.judged.good, look.judged.cell
    size = [min(n, int(m / cell)) for n, m in zip(good.shape, WINDOW_M[::-1])]
    s = cv2.integral(good.astype(np.uint8)).astype(np.int64)
    h, w = size
    r, c = np.unravel_index((s[h:, w:] - s[:-h, w:] - s[h:, :-w] + s[:-h, :-w]).argmax(), (good.shape[0] - h + 1, good.shape[1] - w + 1))
    u0, v1 = look.corner
    return u0 + c * cell, v1 - (r + h) * cell, u0 + (c + w) * cell, v1 - r * cell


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
    name, label = str(getattr(unit, "name", "")), str(getattr(chunk, "label", "") or "")
    try:
        progress(0.0, t("Muratura di {0}: la parete sul modello", "Masonry of {0}: the wall on the model").format(name))
        look = _look(chunk, unit, progress.check)
        progress(0.45, t("Muratura di {0}: la parete di fronte", "Masonry of {0}: the wall straight on").format(name))
        out = _sample(look, progress.check)
    except _No as exc:
        progress(1.0)
        return Sample(np.zeros((1, 1, 3), np.uint8), np.zeros((1, 1), bool), FINEST_MPP, unit=name, chunk=label, reason=str(exc))
    out.unit, out.chunk = name, label
    progress(1.0)
    return out


def _sample(look: _Look, check) -> Sample:
    window = _stretch(look)
    u0, v0, u1, v1 = window
    mpp = max(look.texel, FINEST_MPP, math.sqrt((u1 - u0) * (v1 - v0) / SAMPLE_PX))
    fine = min(3, max(1, round(mpp / look.texel)))  # a pixel is the mean of those of the texture it takes the place of
    while fine > 1 and (u1 - u0) * (v1 - v0) * (fine / mpp) ** 2 > 4 * SAMPLE_PX:
        fine -= 1
    image, there, relief = _picture(look.faces, look.frame, window, mpp / fine, look.pages, check)
    look.pages.read.clear()
    by = max(fine, _blown_up(image, there))
    if by > 1:
        m = there.astype(np.float32)
        wide, share = image.shape[1], _scaled(m, by)
        image = np.clip(_scaled(image.astype(np.float32) * m[..., None], by) / np.maximum(share, 1e-3)[..., None], 0, 255).astype(np.uint8)
        relief = _scaled(np.where(there, relief, 0).astype(np.float32), by) / np.maximum(share, 1e-3)
        there = share > 0.5
        mpp *= wide / fine / image.shape[1]
    check()
    judged = _judge(image, there, mpp)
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
    return Sample(image[..., ::-1].copy(), good, float(mpp), look.frame.shape, relief=np.where(there, relief, np.nan).astype(np.float32))


_KNOWN: OrderedDict = OrderedDict()  # what usable() found, by the files it was found in


def _stamp(chunk, unit) -> tuple:
    """What :func:`usable` depends on, cheaply: the files and their times, where the chunk is, the drawings of the unit."""
    from pyarchinit_photogrammetry.io.mesh_ply import texture_files_of

    files = [p for p in (chunk.product_path("model"), chunk.product_path("model_textured")) if p is not None]
    if files and files[0].exists():
        files += [files[0].parent / n for n in texture_files_of(files[0])]
    proxy = _proxy_of(chunk, unit)
    files += [proxy[1]] if proxy else []
    drawn = None if proxy else drawn_unit(chunk, unit)
    on = None if proxy or drawn is not None else elevation_unit(chunk, unit)
    shape = drawn.geometry.wkb if drawn is not None else on[1]["geometry"].wkb if on is not None else b""
    stats = tuple((str(p), p.stat().st_size, p.stat().st_mtime_ns) if p.exists() else (str(p), 0, 0) for p in files)
    return stats, np.asarray(chunk.transform).tobytes(), shape, unit.name, t("it", "en")


def usable(chunk, unit) -> tuple[bool, str]:
    """Whether :func:`sample` finds good masonry on ``unit``, and why not. The first time it takes a second or two for a large
    model (it reads the texture); asked again about the same files it answers at once."""
    key = _stamp(chunk, unit)
    if key not in _KNOWN:
        try:
            _look(chunk, unit, lambda: None)
            _KNOWN[key] = True, ""
        except _No as exc:
            _KNOWN[key] = False, str(exc)
        while len(_KNOWN) > 256:
            _KNOWN.popitem(last=False)
    return _KNOWN[key]


__all__ = ["Sample", "sample", "usable"]

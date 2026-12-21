"""The measured surface of a face, to tell what is of this wall from what the depth band also lets in: the ground, a
wall behind or in front. Read from the elevation's relief, thinned."""
from __future__ import annotations

from pathlib import Path

import numpy as np

SIDE = 1000  # cells at most on a side of the relief read
NEAR = 0.30  # metres: farther than this from the surface of the face it is another thing
SHARE = 0.2  # of the cells: what a surface needs to be the face
OPENING_NEAR = 0.20  # metres between the plane of an opening and the wall at its rim: it is in that wall
OTHER_WALL = 0.50  # metres: an opening farther than this from all that is at its rim is of another wall
RIM_SHARE = 0.1  # of the cells at the rim: what the wall of the opening needs (the rest: a pilaster, a step)


class FaceSurface:
    """The surface ``d = f(u, v)`` of a face: of the surfaces with a fifth of the cells at least, the one nearest to the
    plane the user traced, fitted with a lean (not on a curve). ``u``, ``v``, ``d``: the cells read; ``cell``: the area
    of one; ``near``: how far from ``f`` the face goes."""

    def __init__(self, u, v, d, cell: float, frame):
        self.u, self.v, self.d, self.cell = u, v, d, cell
        self.near = NEAR if frame.kind != "cylinder" else max(NEAR, 0.1 * frame.radius)  # oval, battered towers
        self._mid = np.array([u.mean(), v.mean()])
        self._flat = frame.kind == "plane"
        bins = np.arange(d.min() - 0.25, d.max() + 0.3, 0.05)
        count, edges = np.histogram(d, bins=bins)
        count = np.convolve(count, np.ones(5), mode="same")
        at = 0.5 * (edges[:-1] + edges[1:])
        good = count >= SHARE * len(d)
        d0 = at[good][np.argmin(np.abs(at[good]))] if good.any() else float(np.median(d))
        a = self._terms(u, v)
        x = np.zeros(a.shape[1])
        x[0] = d0
        for _ in range(30):
            on = np.abs(d - a @ x) <= 0.15
            if on.sum() < 10:
                break
            new = np.linalg.lstsq(a[on], d[on], rcond=None)[0]
            if np.allclose(new, x, atol=1e-6):
                break
            x = new
        self._x = x

    def _terms(self, u, v):
        u, v = np.asarray(u, float), np.asarray(v, float)
        one = np.ones(u.shape)
        return np.stack([one, v - self._mid[1], u - self._mid[0]] if self._flat else [one, v - self._mid[1]], axis=-1)

    def depth(self, u, v) -> np.ndarray:
        return self._terms(u, v) @ self._x

    def other_area(self) -> float:
        """The area of the cells farther than ``near`` from the surface of the face."""
        return float((np.abs(self.d - self.depth(self.u, self.v)) > self.near).sum() * self.cell)

    def off_rim(self, u0: float, u1: float, v: float, d: float) -> float:
        """How far an opening from ``u0`` to ``u1`` whose plane is at the depth ``d``, about the height ``v``, is from
        the wall at its rim: of all the cells just beside its two sides, whatever their distance from the surface fitted
        to the face (a wall has pilasters, steps, a bow). The wall of the opening may be only a part of them. Where the
        face has nothing at the rim, from the surface fitted."""
        side = np.maximum(u0 - self.u, self.u - u1)
        level = np.abs(self.v - v) <= max(0.25, 2 * self.cell ** 0.5)
        for reach in (max(0.15, 3 * self.cell ** 0.5), 0.4, 1.0):
            rim = level & (side > 0.02) & (side <= reach)
            if rim.sum() >= 5:
                off = d - self.d[rim]
                own = np.abs(off) <= OPENING_NEAR
                return float(np.median(off[own] if own.mean() >= RIM_SHARE else off))
        return float(d - self.depth(0.5 * (u0 + u1), v))


def read(chunk, entry: dict, frame) -> FaceSurface | None:
    """The surface of the face ``entry``; None without a relief."""
    import rasterio

    path = Path(chunk.data_dir) / entry["relief"] if entry.get("relief") else None
    if path is None or not path.exists():
        return None
    with rasterio.open(path) as src:
        k = max(1.0, max(src.width, src.height) / SIDE)
        h, w = max(1, round(src.height / k)), max(1, round(src.width / k))
        d = src.read(1, out_shape=(h, w)).astype(float)
        a = src.transform
        du, dv = a.a * src.width / w, a.e * src.height / h
    rows, cols = np.nonzero(np.isfinite(d))
    u, v = a.c + (cols + 0.5) * du, a.f + (rows + 0.5) * dv
    b = entry.get("bounds")
    if b:
        inside = (u >= b[0]) & (u <= b[2]) & (v >= b[1]) & (v <= b[3])
        rows, cols, u, v = rows[inside], cols[inside], u[inside], v[inside]
    if len(u) < 20:
        return None
    return FaceSurface(u, v, d[rows, cols], abs(du * dv), frame)

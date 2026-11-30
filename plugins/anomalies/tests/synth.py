"""A synthetic prospection scene built in numpy (no photogrammetry): 120 x 100 m in UTM 33N, a buried wall and a
ditch seen by a Sentinel-2 crop-mark map, a magnetometry grid, a GPR slice and the relative relief of the DEM.

* the wall: 40 m x 3 m, axis y = Y0 + 65 m from x = X0 + 20 to X0 + 60 m; crop mark z -3 smeared to 10 m pixels,
  a magnetic dipole along it (positive to the south, negative to the north);
* the ditch: 2 m wide, an arc of radius 15 m around (X0 + 80, Y0 + 25), its upper half; relief ``dev`` -0.15 m,
  bright in the GPR slice 0.4-0.6 m;
* a ferrous spike in the magnetometry at SPIKE;
* Gaussian noise everywhere, line offsets in the magnetometry (traverses not destriped).
"""
from __future__ import annotations

import math

import numpy as np
from rasterio.transform import Affine, from_origin

CRS = "EPSG:32633"
X0, Y0 = 500000.0, 4500000.0  # the lower left corner of the scene
W, H = 120.0, 100.0
AREA = (X0, Y0, X0 + W, Y0 + H)
WALL_Y = Y0 + 65.0
WALL_X = (X0 + 20.0, X0 + 60.0)
WALL_HALF = 1.5
DITCH_C = (X0 + 80.0, Y0 + 25.0)
DITCH_R = 15.0
DITCH_HALF = 1.0
SPIKE = (X0 + 95.25, Y0 + 80.25)


def centres(transform: Affine, rows: int, cols: int):
    """x, y of the centres of the cells of a grid (rotated or not)."""
    c, r = np.meshgrid(np.arange(cols) + 0.5, np.arange(rows) + 0.5)
    x = transform.a * c + transform.b * r + transform.c
    y = transform.d * c + transform.e * r + transform.f
    return x, y


def wall_distance(x, y):
    """Signed distance across the wall's axis (positive to the north) and whether x lies along it."""
    along = (x >= WALL_X[0]) & (x <= WALL_X[1])
    return y - WALL_Y, along


def in_wall(x, y):
    d, along = wall_distance(x, y)
    return along & (np.abs(d) <= WALL_HALF)


def ditch_distance(x, y):
    """Distance from the ditch's arc (its upper half), inf below the centre."""
    r = np.hypot(x - DITCH_C[0], y - DITCH_C[1])
    d = np.abs(r - DITCH_R)
    return np.where(y >= DITCH_C[1], d, np.inf)


def in_ditch(x, y):
    return ditch_distance(x, y) <= DITCH_HALF


def fraction(transform: Affine, rows: int, cols: int, inside, sub: int = 20):
    """The share of each cell inside ``inside(x, y)`` (sub-sampled)."""
    out = np.zeros((rows, cols))
    for i in range(sub):
        for j in range(sub):
            c, r = np.meshgrid(np.arange(cols) + (j + 0.5) / sub, np.arange(rows) + (i + 0.5) / sub)
            x = transform.a * c + transform.b * r + transform.c
            y = transform.d * c + transform.e * r + transform.f
            out += inside(x, y)
    return out / sub ** 2


def sentinel(seed: int = 1, depth: float = -3.0, noise: float = 0.4, margin: float = 30.0, wall: bool = True):
    """A Sentinel-2 crop-mark z map at 10 m, larger than the scene (a scene of Sentinel-2 always is): the wall z
    ``depth`` where it fills 30 % of a pixel, smeared with the pixel's share."""
    rng = np.random.default_rng(seed)
    transform = from_origin(X0 - margin, Y0 + H + margin, 10.0, 10.0)
    rows, cols = int((H + 2 * margin) / 10), int((W + 2 * margin) / 10)
    z = rng.normal(0.0, noise, (rows, cols))
    if wall:
        f = fraction(transform, rows, cols, in_wall)
        z += depth * np.clip(f / 0.3, 0.0, 1.0)
    return z.astype("float32"), transform


def _dipole(x, y):
    d, along = wall_distance(x, y)
    v = 8.0 * np.exp(-((d + 1.0) / 1.3) ** 2) - 6.0 * np.exp(-((d - 1.5) / 1.3) ** 2)
    return np.where(along, v, 0.0)


def magnetometry(seed: int = 2, x0: float = X0 + 10.0, x1: float = X0 + 110.0, y0: float = Y0 + 40.0,
                 y1: float = Y0 + 90.0, cell: float = 0.5, noise: float = 1.0, stripes: float = 0.5,
                 spike: bool = True, rotation: float = 0.0, texture: float = 0.0):
    """A magnetometry grid (nT) over [x0, x1] x [y0, y1]; ``rotation`` degrees: the grid turned around its centre
    (placed by a similarity), the field sampled where its turned cells lie. ``texture`` nT: a pattern fixed on the
    ground (the same wherever a grid samples it), for comparing grids without random noise."""
    rng = np.random.default_rng(seed)
    cols, rows = int(round((x1 - x0) / cell)), int(round((y1 - y0) / cell))
    if rotation:
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        t = math.radians(rotation)
        transform = (Affine.translation(cx, cy) * Affine.rotation(rotation) *
                     Affine.translation(-(x1 - x0) / 2, (y1 - y0) / 2) * Affine.scale(cell, -cell))
        assert abs(transform.a - cell * math.cos(t)) < 1e-9
    else:
        transform = from_origin(x0, y1, cell, cell)
    x, y = centres(transform, rows, cols)
    v = _dipole(x, y) + rng.normal(0.0, noise, (rows, cols))
    if texture:
        v += texture * np.sin(1.3 * (x - X0)) * np.sin(1.1 * (y - Y0))
    v += stripes * rng.normal(0.0, 1.0, cols)[None, :]  # one offset per traverse
    if spike:
        near = np.hypot(x - SPIKE[0], y - SPIKE[1]) <= 0.8  # an iron object: a few cells
        v[near] += 200.0
    return v.astype("float32"), transform


def gpr(seed: int = 3, x0: float = X0 + 55.0, x1: float = X0 + 110.0, y0: float = Y0 + 5.0, y1: float = Y0 + 50.0,
        cell: float = 0.5):
    """A GPR time slice (0.4-0.6 m): amplitude 10 +- 2, the ditch's fill bright (+10)."""
    rng = np.random.default_rng(seed)
    transform = from_origin(x0, y1, cell, cell)
    cols, rows = int(round((x1 - x0) / cell)), int(round((y1 - y0) / cell))
    x, y = centres(transform, rows, cols)
    v = 10.0 + rng.normal(0.0, 2.0, (rows, cols)) + 10.0 * np.exp(-(ditch_distance(x, y) / 1.0) ** 2)
    return v.astype("float32"), transform


def relief(seed: int = 4, cell: float = 0.25, noise: float = 0.03):
    """The relative relief ``dev`` (m) of a DEM of 0.25 m: the ditch -0.15 m."""
    rng = np.random.default_rng(seed)
    transform = from_origin(X0, Y0 + H, cell, cell)
    cols, rows = int(round(W / cell)), int(round(H / cell))
    x, y = centres(transform, rows, cols)
    v = rng.normal(0.0, noise, (rows, cols)) - 0.15 * np.exp(-(ditch_distance(x, y) / 0.9) ** 4)
    return v.astype("float32"), transform


def ndvi_step(seed: int = 5, margin: float = 30.0):
    """A raw NDVI at 10 m with a field boundary: 0.35 west of x = X0 + 70 m, 0.65 east of it, noise 0.02."""
    rng = np.random.default_rng(seed)
    transform = from_origin(X0 - margin, Y0 + H + margin, 10.0, 10.0)
    rows, cols = int((H + 2 * margin) / 10), int((W + 2 * margin) / 10)
    x, _y = centres(transform, rows, cols)
    v = np.where(x < X0 + 70.0, 0.35, 0.65) + rng.normal(0.0, 0.02, (rows, cols))
    return v.astype("float32"), transform

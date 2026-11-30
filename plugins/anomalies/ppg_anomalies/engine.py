"""The method of the anomaly map (design 2026-11-30, section 2): numpy, SciPy, rasterio, shapely and pyproj only,
pure functions on arrays - no project, no window - so that every step is tested on synthetic scenes.

1. **Per-layer score** on the source's own grid: a crop-mark map already a robust z-score (``scale "z"``) is taken
   as it is; any other layer (``scale "raw"``) has its smooth background taken away (a Gaussian of scale B that
   ignores empty cells, or the median of a window of side 2B; B = 0: none) and becomes the robust z-score
   ``(r - median) / (1.4826 MAD)`` of its valid cells - the convention of the Sentinel-2 plugin. The valid cells are
   the finite ones eroded by two cells (edges of the background, borders of the grid).
2. **Common grid** in the system of the chunk: the finest cell of the sources, bounded so that the longer side has
   at most 4000 cells; each score warped with :func:`rasterio.warp.reproject` (turned grids included): ``average``
   when coarsening, ``bilinear`` when refining. A source in a local frame, or in a system that cannot be converted,
   is left out with a note.
3. **Evidence on** for a target (``wall``, ``ditch``): ``e = sign * z`` (``|z|`` for sign 0) at least the threshold
   (2.0), without the parts smaller than two cells of the source (isolated spikes of noise), dilated by a disc of radius ``max(uncertainty_m, cell / 2)`` of the source; a source covers a cell where it
   has a valid value (or where its evidence reaches by the dilation).
4. **Groups**: the layers of one group (the indices of one period, the slices of one GPR survey) are combined first,
   by their maximum: one vote per group, weighted by the largest ``weight * reliability`` among them.
5. **Concordance** ``C = sum(w r on) / sum(w r covered)``, ``n = sum(on)``; a cell is anomalous when ``n >= 2`` and
   ``C >= 0.5`` (both settable), outside the masks (e.g. deep deposits).
6. **Polygons**: the connected anomalous cells, smoothed, at least 4 m2, with their concordance, the groups that
   agree over at least half of them and the mean evidence of each group.
7. **Boreholes**: :func:`check_boreholes` - a confusion table of the polygons against the outcomes of the
   boreholes, and the same table for every source alone.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .texts import t

TARGETS = ("wall", "ditch")
Z_MIN = 2.0
C_MIN = 0.5
N_MIN = 2
MAX_SIDE = 4000
MIN_AREA_M2 = 4.0
ERODE_CELLS = 2
MIN_CELLS = 2  # [my call] a single cell of a source over the threshold is a spike, not a feature
MAX_GROUPS = 16  # the bits of sources.tif (uint16)
BOREHOLE_DEPTH_M = 2.0
BOREHOLE_DISTANCE_M = 2.0
FEW_BOREHOLES = 10
# the background taken away from a raw layer (metres): geophysics 5 m, relative relief (dev, tpi) none, the rest 10 m
BACKGROUND_M = {"magnetic": 5.0, "resistivity": 5.0, "gpr_amplitude": 5.0, "conductivity": 5.0,
                "susceptibility": 5.0, "relief": 0.0}
DEFAULT_BACKGROUND_M = 10.0
# the positional uncertainty when a record gives none (metres)
UNCERTAINTY_M = {"magnetic": 0.5, "resistivity": 0.5, "gpr_amplitude": 0.5, "conductivity": 0.5,
                 "susceptibility": 0.5, "relief": 0.25}
METHODS = ("gaussian", "median")


# ------------------------------------------------------------------ inputs
@dataclass
class Source:
    """One evidence layer: its values on its own grid (NaN: no value), the affine transform of that grid (turned
    grids too) and its system, with the ``evidence`` block of its record."""
    id: str
    values: np.ndarray
    transform: object  # affine.Affine
    crs: object
    name: str = ""
    scale: str = "raw"  # "z": already a robust z-score; "raw": to standardise
    quantity: str = ""
    signs: dict = field(default_factory=lambda: {"wall": 0, "ditch": 0})
    group: str = ""
    reliability: float | None = 1.0
    uncertainty_m: float | None = None
    background_m: float | None = None  # None: by quantity (BACKGROUND_M)
    background: str = "gaussian"
    threshold: float | None = None  # None: Params.z_min
    weight: float = 1.0

    @property
    def cell(self) -> float:
        tr = self.transform
        return float(math.sqrt(abs(tr.a * tr.e - tr.b * tr.d)))

    @property
    def key(self) -> str:
        return str(self.group or self.id)

    def background_scale(self) -> float:
        if self.background_m is not None:
            return max(float(self.background_m), 0.0)
        return BACKGROUND_M.get(self.quantity, DEFAULT_BACKGROUND_M)

    def tolerance(self, override: float | None = None) -> float:
        """The radius the evidence is dilated by: ``max(uncertainty_m, cell / 2)`` (or the user's value)."""
        if override is not None:
            return max(float(override), 0.0)
        unc = self.uncertainty_m
        if unc is None:
            unc = UNCERTAINTY_M.get(self.quantity, 0.0)
        return max(float(unc), self.cell / 2.0)


@dataclass
class Mask:
    """A mask layer (role ``mask``): the cells where its value exceeds ``above`` are left out (e.g. the deposition of
    the landscape plugin over 0.5 m: whatever lies there is buried too deep for a surface prospection)."""
    id: str
    values: np.ndarray
    transform: object
    crs: object
    above: float = 0.5


@dataclass
class Params:
    z_min: float = Z_MIN
    c_min: float = C_MIN
    n_min: int = N_MIN
    cell: float | None = None  # None: the finest cell of the sources
    max_side: int = MAX_SIDE
    min_area_m2: float = MIN_AREA_M2
    erode_cells: int = ERODE_CELLS
    min_cells: int = MIN_CELLS  # evidence in fewer connected cells of its source is noise (1: keep all)
    targets: tuple = TARGETS
    tolerance_m: dict = field(default_factory=dict)  # source id -> radius chosen by the user

    def as_dict(self) -> dict:
        return {"z_min": self.z_min, "c_min": self.c_min, "n_min": self.n_min, "cell": self.cell,
                "max_side": self.max_side, "min_area_m2": self.min_area_m2, "erode_cells": self.erode_cells,
                "min_cells": self.min_cells, "targets": list(self.targets), "tolerance_m": dict(self.tolerance_m)}

    @classmethod
    def from_dict(cls, d: dict | None) -> "Params":
        d = dict(d or {})
        known = {k: d[k] for k in cls().as_dict() if k in d}
        if "targets" in known:
            known["targets"] = tuple(known["targets"])
        return cls(**known)


@dataclass
class Grid:
    transform: object
    width: int
    height: int
    cell: float
    crs: str

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        x0, y1 = self.transform.c, self.transform.f
        return (x0, y1 - self.height * self.cell, x0 + self.width * self.cell, y1)

    def index(self, x: float, y: float) -> tuple[int, int]:
        """``(row, col)`` of the cell holding ``(x, y)`` (may lie outside the grid)."""
        col = int(math.floor((x - self.transform.c) / self.cell))
        row = int(math.floor((self.transform.f - y) / self.cell))
        return row, col

    def inside(self, row: int, col: int) -> bool:
        return 0 <= row < self.height and 0 <= col < self.width


@dataclass
class Result:
    grid: Grid
    concordance: dict  # target -> float32 (NaN: no source covers, or masked)
    count: dict  # target -> uint8, the groups that agree
    support: np.ndarray  # uint8, the groups that cover
    bits: dict  # target -> uint16, bit k: group k agrees
    groups: list  # [{key, name, members, bit, weight, tolerance_m}]
    polygons: list  # [{geometry, id, target, area_m2, c_max, c_mean, n_sources, sources, z_<group>, ...}]
    excluded: list  # [{id, name, reason}]
    notes: list
    inputs: list  # [{id, name, group, quantity, scale, threshold, tolerance_m, background_m, stats}]
    params: Params
    evidence: dict = field(default_factory=dict)  # (target, group key) -> float16 e of the group (NaN: none)

    def group_names(self) -> dict:
        return {g["key"]: g["name"] for g in self.groups}


# ------------------------------------------------------------------ systems
_CRS_CACHE: dict = {}


def is_local(crs) -> bool:
    return crs is None or str(crs).strip() in ("", "LOCAL")


def horizontal(crs):
    """A :class:`pyproj.CRS` of the horizontal part of ``crs`` (a compound system without its heights); None for a
    local frame or a system pyproj cannot read."""
    if is_local(crs):
        return None
    key = str(crs)
    if key in _CRS_CACHE:
        return _CRS_CACHE[key]
    try:
        from pyproj import CRS

        c = crs if isinstance(crs, CRS) else CRS.from_user_input(crs.to_wkt() if hasattr(crs, "to_wkt") else crs)
        if c.is_compound:
            c = c.sub_crs_list[0]
    except Exception:  # noqa: BLE001 - not a system: treated as local
        c = None
    _CRS_CACHE[key] = c
    return c


def _rio(crs):
    from rasterio.crs import CRS as RioCRS

    return RioCRS.from_wkt(horizontal(crs).to_wkt())


def same_crs(a, b) -> bool:
    ha, hb = horizontal(a), horizontal(b)
    return ha is not None and hb is not None and ha.equals(hb, ignore_axis_order=True)


def excluded_reason(source: Source, crs) -> str | None:
    """Why ``source`` cannot go on the grid of ``crs``; None when it can."""
    if is_local(source.crs):
        return t("in un sistema locale (metri del rilievo), non nel sistema del chunk",
                 "in a local frame (survey metres), not in the system of the chunk")
    src = horizontal(source.crs)
    if src is None:
        return t("sistema di riferimento non leggibile", "unreadable reference system")
    if not same_crs(source.crs, crs):
        try:
            from pyproj import Transformer

            tr = Transformer.from_crs(src, horizontal(crs), always_xy=True)
            x, y = tr.transform(source.transform.c, source.transform.f)
            if not (np.isfinite(x) and np.isfinite(y)):
                raise ValueError("not finite")
        except Exception:  # noqa: BLE001
            return t("sistema di riferimento non convertibile in quello del chunk",
                     "reference system that cannot be converted into the chunk's")
    if source.values.ndim != 2 or not np.isfinite(source.values).any():
        return t("nessun valore", "no value")
    if source.scale not in ("z", "raw"):
        return t(f"scala sconosciuta: {source.scale}", f"unknown scale: {source.scale}")
    if source.background not in METHODS:
        return t(f"fondo sconosciuto: {source.background}", f"unknown background: {source.background}")
    return None


# ------------------------------------------------------------------ 1. the score of a layer
def robust_z(values: np.ndarray, where: np.ndarray | None = None) -> tuple[np.ndarray, dict]:
    """``(values - median) / (1.4826 MAD)`` with median and MAD of the finite values (of those in ``where``)."""
    v = np.asarray(values, dtype=np.float64)
    ok = np.isfinite(v) if where is None else (np.asarray(where, bool) & np.isfinite(v))
    r = v[ok]
    if r.size == 0:
        return np.full(v.shape, np.nan, np.float32), {"median": 0.0, "spread": 0.0}
    med = float(np.median(r))
    spread = 1.4826 * float(np.median(np.abs(r - med)))
    if not spread > 1e-12:
        spread = float(np.std(r)) or 1e-12
    return ((v - med) / spread).astype(np.float32), {"median": med, "spread": spread}


def background(values: np.ndarray, cell: float, background_m: float, method: str = "gaussian") -> np.ndarray:
    """The smooth variation under ``values`` (NaN where nothing): a Gaussian of sigma ``background_m`` that ignores
    the empty cells (normalized convolution), or the median of a window of side twice ``background_m`` (which takes a
    step away, a field boundary, where the Gaussian leaves an edge)."""
    from scipy import ndimage

    if method not in METHODS:
        raise ValueError(f"method: {', '.join(METHODS)}")
    valid = np.isfinite(values)
    sigma = max(float(background_m) / float(cell), 0.5)
    weight = ndimage.gaussian_filter(valid.astype(np.float64), sigma, mode="constant", cval=0.0)
    total = ndimage.gaussian_filter(np.where(valid, values, 0.0).astype(np.float64), sigma, mode="constant", cval=0.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        bg = np.where(weight > 0.05, total / np.maximum(weight, 1e-12), np.nan)
    if method == "median":
        seed = np.where(valid, values, bg)
        fill = float(np.nanmedian(values)) if valid.any() else 0.0
        seed = np.where(np.isfinite(seed), seed, fill)
        size = 2 * int(round(sigma)) + 1
        bg = np.where(np.isfinite(bg), ndimage.median_filter(seed, size=size, mode="nearest"), np.nan)
    return bg


def score(source: Source, erode_cells: int = ERODE_CELLS, where: np.ndarray | None = None
          ) -> tuple[np.ndarray, np.ndarray]:
    """``(z, valid)`` of ``source`` on its own grid: z float32, NaN outside ``valid`` (the finite cells eroded by
    ``erode_cells``); ``where`` (the area) limits the cells the median and MAD are taken on."""
    from scipy import ndimage

    v = np.asarray(source.values, dtype=np.float64)
    finite = np.isfinite(v)
    valid = ndimage.binary_erosion(finite, iterations=int(erode_cells), border_value=0) if erode_cells > 0 else finite
    if source.scale == "z":
        z = v.astype(np.float32)
    else:
        b = source.background_scale()
        r = v - background(v, source.cell, b, source.background) if b > 0 else v
        stat = valid if where is None else (valid & where)
        if not stat.any():
            stat = valid
        z, _st = robust_z(r, stat)
    return np.where(valid, z, np.nan).astype(np.float32), valid


# ------------------------------------------------------------------ 2. the common grid
def _corners(source: Source):
    rows, cols = source.values.shape
    tr = source.transform
    return [tr * (c, r) for c, r in ((0, 0), (cols, 0), (0, rows), (cols, rows))]


def footprint(source: Source, crs) -> tuple[float, float, float, float]:
    """The bounds of the grid of ``source`` in ``crs``."""
    pts = _corners(source)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    b = (min(xs), min(ys), max(xs), max(ys))
    if same_crs(source.crs, crs):
        return b
    from rasterio.warp import transform_bounds

    return tuple(transform_bounds(_rio(source.crs), _rio(crs), *b, densify_pts=21))


def _cell_in(source: Source, crs) -> float:
    """The cell of ``source`` in ``crs``: the area of one cell at the centre of the grid, its two sides carried into
    ``crs`` (a turned grid too: a bounding box would count the empty corners)."""
    if same_crs(source.crs, crs):
        return source.cell
    from pyproj import Transformer

    rows, cols = source.values.shape
    c, r = cols / 2.0, rows / 2.0
    tr = source.transform
    pts = [tr * (c, r), tr * (c + 1, r), tr * (c, r + 1)]
    move = Transformer.from_crs(horizontal(source.crs), horizontal(crs), always_xy=True)
    (x0, y0), (x1, y1), (x2, y2) = [move.transform(x, y) for x, y in pts]
    area = abs((x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0))
    if not math.isfinite(area) or area <= 0:
        fx0, fy0, fx1, fy1 = footprint(source, crs)
        area = max((fx1 - fx0) * (fy1 - fy0), 1e-12) / (rows * cols)
    return float(math.sqrt(area))


def _area_bounds(area):
    if area is None:
        return None
    if hasattr(area, "bounds") and not isinstance(area, tuple):
        return tuple(area.bounds)
    return tuple(float(v) for v in area)


def common_grid(sources, crs, area=None, cell: float | None = None, max_side: int = MAX_SIDE) -> Grid:
    """The grid of the map: over ``area`` (bounds ``(x0, y0, x1, y1)`` or a shapely geometry; None: the union of
    the sources' grids), of cell ``cell`` (None: the finest cell of the sources) enlarged until the longer side has
    at most ``max_side`` cells."""
    if not sources:
        raise ValueError("no source")
    b = _area_bounds(area)
    if b is None:
        fps = [footprint(s, crs) for s in sources]
        b = (min(f[0] for f in fps), min(f[1] for f in fps), max(f[2] for f in fps), max(f[3] for f in fps))
    x0, y0, x1, y1 = b
    if not (x1 > x0 and y1 > y0):
        raise ValueError("empty area")
    size = float(cell) if cell else min(_cell_in(s, crs) for s in sources)
    side = max(x1 - x0, y1 - y0)
    if side / size > max_side:
        size = side / max_side
    width = max(1, int(math.ceil((x1 - x0) / size - 1e-9)))
    height = max(1, int(math.ceil((y1 - y0) / size - 1e-9)))
    from rasterio.transform import from_origin

    return Grid(from_origin(x0, y1, size, size), width, height, float(size), str(crs))


def warp(values: np.ndarray, transform, crs, grid: Grid, cell: float | None = None) -> np.ndarray:
    """``values`` (NaN: none) on ``grid``: ``average`` when the source is finer than the grid, ``bilinear`` when
    coarser (a 10 m pixel refined to 0.5 m gains no detail - its tolerance stays large)."""
    from rasterio.warp import Resampling, reproject

    out = np.full((grid.height, grid.width), np.nan, np.float32)
    src_cell = cell if cell is not None else math.sqrt(abs(transform.a * transform.e - transform.b * transform.d))
    resampling = Resampling.average if src_cell < grid.cell * 0.999 else Resampling.bilinear
    reproject(source=np.asarray(values, np.float32), destination=out, src_transform=transform, src_crs=_rio(crs),
              src_nodata=np.nan, dst_transform=grid.transform, dst_crs=_rio(grid.crs), dst_nodata=np.nan,
              resampling=resampling)
    return out


def _area_mask(area, grid: Grid):
    """The cells of ``grid`` inside a polygon ``area`` (None: all)."""
    if area is None or isinstance(area, tuple) or not hasattr(area, "geom_type"):
        return None
    from rasterio.features import geometry_mask

    return geometry_mask([area], out_shape=(grid.height, grid.width), transform=grid.transform, invert=True)


def _area_on_source(area, source: Source, crs):
    """The cells of the source's grid inside the area (for the median and MAD); None: all."""
    if area is None:
        return None
    from rasterio.features import geometry_mask
    from shapely.geometry import box

    geom = box(*area) if isinstance(area, tuple) else area
    if not same_crs(source.crs, crs):
        from pyproj import Transformer
        from shapely.ops import transform as shp_transform

        tr = Transformer.from_crs(horizontal(crs), horizontal(source.crs), always_xy=True)
        geom = shp_transform(tr.transform, geom)
    try:
        inside = geometry_mask([geom], out_shape=source.values.shape, transform=source.transform, invert=True)
    except Exception:  # noqa: BLE001 - a geometry rasterio cannot burn: all the cells
        return None
    return inside if inside.any() else None


def despeckle(on: np.ndarray, min_cells: float) -> np.ndarray:
    """``on`` without its 8-connected parts of fewer than ``min_cells`` cells."""
    from scipy import ndimage

    if min_cells <= 1.0 or not on.any():
        return on
    labels, k = ndimage.label(on, structure=np.ones((3, 3), bool))
    sizes = np.bincount(labels.ravel(), minlength=k + 1)
    keep = sizes >= min_cells - 1e-9
    keep[0] = False
    return keep[labels]


def dilate(on: np.ndarray, radius_m: float, cell: float) -> np.ndarray:
    """``on`` grown by a disc of ``radius_m``."""
    from scipy import ndimage

    r = float(radius_m) / float(cell)
    if r < 1.0 or not on.any():
        return on
    return ndimage.distance_transform_edt(~on) <= r


# ------------------------------------------------------------------ 3-6. concordance and polygons
def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_") or "x"


def z_columns(groups) -> dict:
    """The attribute of the mean evidence of each group, ``z_<slug>``, made unique (``geo:mag`` and ``geo_mag``:
    ``z_geo_mag`` and ``z_geo_mag_2``)."""
    out, used = {}, set()
    for g in groups:
        base = f"z_{slug(g['key'])}"
        name, k = base, 2
        while name in used:
            name, k = f"{base}_{k}", k + 1
        used.add(name)
        out[g["key"]] = name
    return out


def compute(sources, crs, area=None, params: Params | None = None, masks=(), progress=None) -> Result:
    """The anomaly map of ``sources`` (:class:`Source`) in the system ``crs`` of the chunk, over ``area`` (bounds or
    a shapely polygon; None: the union of the sources), with ``params`` and the ``masks`` (:class:`Mask`)."""
    params = params or Params()
    if is_local(crs) or horizontal(crs) is None:
        raise ValueError(t("La mappa delle anomalie ha bisogno del sistema di riferimento del chunk: il chunk è in un "
                           "sistema locale", "The anomaly map needs the reference system of the chunk: the chunk is "
                           "in a local frame"))
    tick = progress if callable(progress) else (lambda *_a: None)
    notes, excluded, usable = [], [], []
    for s in sources:
        reason = excluded_reason(s, crs)
        if reason:
            excluded.append({"id": s.id, "name": s.name or s.id, "reason": reason})
            notes.append(t(f"{s.name or s.id} ({s.id}) esclusa: {reason}", f"{s.name or s.id} ({s.id}) left out: "
                           f"{reason}"))
        else:
            usable.append(s)
    if not usable:
        raise ValueError(t("Nessuna fonte utilizzabile", "No usable source"))
    grid = common_grid(usable, crs, area, params.cell, params.max_side)
    shape = (grid.height, grid.width)
    inside = _area_mask(area, grid)
    masked = np.zeros(shape, bool)
    for m in masks:
        if is_local(m.crs) or horizontal(m.crs) is None:
            notes.append(t(f"Maschera {m.id} esclusa: sistema locale", f"Mask {m.id} left out: local frame"))
            continue
        mv = warp(np.asarray(m.values, np.float32), m.transform, m.crs, grid)
        masked |= np.nan_to_num(mv, nan=-np.inf) > float(m.above)
    if inside is not None:
        masked |= ~inside

    groups: list[dict] = []
    for s in usable:
        g = next((g for g in groups if g["key"] == s.key), None)
        if g is None:
            g = {"key": s.key, "name": s.name or s.key, "members": [], "bit": len(groups), "weight": 0.0,
                 "tolerance_m": 0.0}
            groups.append(g)
        g["members"].append(s)
    if len(groups) > MAX_GROUPS:
        notes.append(t(f"{len(groups)} gruppi: solo i primi {MAX_GROUPS} in sources.tif",
                       f"{len(groups)} groups: only the first {MAX_GROUPS} in sources.tif"))
    if len(groups) < params.n_min:
        notes.append(t(f"Solo {len(groups)} gruppi di fonti: nessuna cella può avere {params.n_min} fonti concordi",
                       f"Only {len(groups)} groups of sources: no cell can have {params.n_min} agreeing sources"))

    num = {T: np.zeros(shape, np.float32) for T in params.targets}
    den = {T: np.zeros(shape, np.float32) for T in params.targets}
    count = {T: np.zeros(shape, np.uint8) for T in params.targets}
    bits = {T: np.zeros(shape, np.uint16) for T in params.targets}
    support = np.zeros(shape, np.uint8)
    evidence: dict = {}
    inputs = []
    done, total = 0, len(usable)
    for g in groups:
        g_cov = np.zeros(shape, bool)
        g_on = {T: np.zeros(shape, bool) for T in params.targets}
        g_tcov = {T: np.zeros(shape, bool) for T in params.targets}
        g_e = {T: np.full(shape, -np.inf, np.float32) for T in params.targets}
        for s in g["members"]:
            tick(done / max(total, 1), s.name or s.id)
            where = _area_on_source(area, s, crs)
            z, _valid = score(s, params.erode_cells, where)
            src_cell = _cell_in(s, crs)
            zw = warp(z, s.transform, s.crs, grid, cell=src_cell)
            valid = np.isfinite(zw)
            tol = s.tolerance(params.tolerance_m.get(s.id))
            thr = float(s.threshold) if s.threshold is not None else float(params.z_min)
            wr = float(s.weight) * float(1.0 if s.reliability is None else s.reliability)
            g["weight"] = max(g["weight"], wr)
            g["tolerance_m"] = max(g["tolerance_m"], tol)
            g_cov |= valid
            for T in params.targets:
                sign = int(s.signs.get(T, 0) or 0)
                # the evidence on the source's own grid, its spikes (fewer than min_cells cells) brought to 0, then
                # warped: what is a spike is told by the cells of the source, not by those of the map
                e_src = np.abs(z) if sign == 0 else np.float32(sign) * z
                on_src = np.nan_to_num(e_src, nan=-np.inf) >= thr
                spikes = on_src & ~despeckle(on_src, float(params.min_cells))
                if spikes.any():
                    e_src = np.where(spikes, np.float32(0.0), e_src)
                e = warp(e_src, s.transform, s.crs, grid, cell=src_cell)
                e = np.where(valid, e, np.nan)
                on = dilate(np.nan_to_num(e, nan=-np.inf) >= thr, tol, grid.cell)
                g_on[T] |= on
                g_tcov[T] |= valid | on
                g_e[T] = np.fmax(g_e[T], np.where(valid, e, -np.inf).astype(np.float32))
            inputs.append({"id": s.id, "name": s.name or s.id, "group": g["key"], "quantity": s.quantity,
                           "scale": s.scale, "threshold": thr, "tolerance_m": round(tol, 4),
                           "background_m": (s.background_scale() if s.scale == "raw" else None),
                           "background": s.background, "weight": s.weight, "reliability": s.reliability,
                           "cell": round(_cell_in(s, crs), 6)})
            done += 1
        support += g_cov.astype(np.uint8)
        for T in params.targets:
            on = g_on[T] & ~masked
            num[T] += np.float32(g["weight"]) * on
            den[T] += np.float32(g["weight"]) * (g_tcov[T] & ~masked)
            count[T] += on.astype(np.uint8)
            if g["bit"] < MAX_GROUPS:
                bits[T] |= (on.astype(np.uint16) << np.uint16(g["bit"]))
            e = g_e[T]
            evidence[(T, g["key"])] = np.where(np.isfinite(e), e, np.nan).astype(np.float16)
    if inside is not None:
        support[~inside] = 0
    concordance = {}
    for T in params.targets:
        with np.errstate(invalid="ignore", divide="ignore"):
            c = np.where(den[T] > 0, num[T] / np.maximum(den[T], 1e-12), np.nan).astype(np.float32)
        c[masked] = np.nan
        concordance[T] = c
    groups_out = [{"key": g["key"], "name": g["name"], "members": [s.id for s in g["members"]], "bit": g["bit"],
                   "weight": round(g["weight"], 4), "tolerance_m": round(g["tolerance_m"], 4)} for g in groups]
    result = Result(grid, concordance, count, support, bits, groups_out, [], excluded, notes, inputs, params,
                    evidence)
    tick(0.95, t("Poligoni", "Polygons"))
    result.polygons = polygons(result)
    tick(1.0, "")
    return result


def anomalous(result: Result, target: str) -> np.ndarray:
    p = result.params
    c = np.nan_to_num(result.concordance[target], nan=-1.0)
    return (result.count[target] >= int(p.n_min)) & (c >= float(p.c_min) - 1e-6)


def polygons(result: Result) -> list[dict]:
    """The polygons of the anomalous cells of every target (8-connected components, smoothed by a closing of one
    cell and simplified by half a cell, at least ``min_area_m2``)."""
    from rasterio.features import shapes
    from scipy import ndimage
    from shapely.geometry import shape as to_shape
    from shapely.ops import unary_union

    grid, params = result.grid, result.params
    cell = grid.cell
    zcols = z_columns(result.groups)
    out = []
    for T in params.targets:
        cells = anomalous(result, T)
        if not cells.any():
            continue
        labels, k = ndimage.label(cells, structure=np.ones((3, 3), bool))
        parts: dict = {}
        for geom, value in shapes(labels.astype(np.int32), mask=cells, transform=grid.transform, connectivity=8):
            parts.setdefault(int(value), []).append(to_shape(geom))
        slices = ndimage.find_objects(labels)
        n = 0
        for label in range(1, k + 1):
            sl = slices[label - 1]
            if sl is None or label not in parts:
                continue
            geom = unary_union(parts[label])
            geom = geom.buffer(cell, join_style="round").buffer(-cell, join_style="round").simplify(cell / 2)
            if geom.is_empty or geom.area < float(params.min_area_m2):
                continue
            own = labels[sl] == label
            c = result.concordance[T][sl][own]
            b = result.bits[T][sl][own]
            # the groups over at least half of the polygon; when they are fewer than n_min (parts agreeing by
            # different groups), also those of the cell of the highest concordance (then of most groups): a polygon
            # never names fewer sources than n_min
            nn = result.count[T][sl][own].astype(np.float64)
            best = int(np.argmax(np.nan_to_num(c, nan=0.0) * 1000.0 + nn))
            shares = {g["key"]: (b >> np.uint16(g["bit"])) & 1 for g in result.groups if g["bit"] < MAX_GROUPS}
            half = [k for k, on in shares.items() if float(on.mean()) >= 0.5]
            if len(half) < int(params.n_min):
                half = [k for k, on in shares.items() if k in half or on[best]]
            agree, zs, tol = [], {}, 0.0
            for g in result.groups:
                if g["key"] in half:
                    agree.append(g["key"])
                    tol = max(tol, float(g["tolerance_m"]))
                e = result.evidence[(T, g["key"])][sl][own].astype(np.float32)
                e = e[np.isfinite(e)]
                zs[zcols[g["key"]]] = round(float(e.mean()), 3) if e.size else None
            n += 1
            out.append({"geometry": geom, "id": f"{T}-{n}", "target": T, "area_m2": round(float(geom.area), 2),
                        "c_max": round(float(np.nanmax(c)), 3), "c_mean": round(float(np.nanmean(c)), 3),
                        "n_sources": len(agree), "sources": agree, **zs, "tolerance_m": round(tol, 3),
                        "boreholes": [], "check": "untested"})
    return out


# ------------------------------------------------------------------ 7. boreholes
def read_points(points) -> list[dict]:
    """The validation points (a GeoJSON FeatureCollection, its path, or a list of features/dicts) as dicts ``id, x,
    y, depth, outcome, first_depth``."""
    if isinstance(points, (str, Path)):
        points = json.loads(Path(points).read_text(encoding="utf-8"))
    feats = points.get("features", []) if isinstance(points, dict) else list(points or [])
    out = []
    for k, f in enumerate(feats):
        props = dict(f.get("properties") or {}) if "properties" in f or "geometry" in f else dict(f)
        geom = f.get("geometry") if isinstance(f, dict) else None
        if geom and geom.get("type") == "Point":
            x, y = geom["coordinates"][:2]
        else:
            x, y = props.get("x"), props.get("y")
        try:
            x, y = float(x), float(y)
        except (TypeError, ValueError):
            continue
        out.append({"id": str(props.get("id", k + 1)), "x": x, "y": y, "depth": props.get("depth"),
                    "outcome": str(props.get("outcome") or "unknown").lower(), "first_depth": props.get("first_depth"),
                    "max_depth": props.get("max_depth")})
    return out


def points_in(points: list[dict], src_crs, crs) -> tuple[list[dict], list[str]]:
    """``points`` (:func:`read_points`) moved from ``src_crs`` into ``crs``, with the notes: none for a local or
    unknown system (the check cannot place them), those that do not convert left out."""
    if is_local(src_crs) or horizontal(src_crs) is None:
        return [], [t("Carotaggi in un sistema locale o sconosciuto: verifica non fatta",
                      "Boreholes in a local or unknown system: no check")]
    if same_crs(src_crs, crs):
        return [dict(p) for p in points], []
    from pyproj import Transformer

    move = Transformer.from_crs(horizontal(src_crs), horizontal(crs), always_xy=True)
    out, lost = [], []
    for p in points:
        x, y = move.transform(p["x"], p["y"])
        if math.isfinite(x) and math.isfinite(y):
            out.append(dict(p, x=float(x), y=float(y)))
        else:
            lost.append(p["id"])
    notes = [t(f"Carotaggi non convertibili nel sistema del chunk: {', '.join(lost)}",
               f"Boreholes that cannot be moved into the system of the chunk: {', '.join(lost)}")] if lost else []
    return out, notes


DEPTH_TOL = 0.005  # metres: two depths closer than this are the same


def _depth(value):
    try:
        v = float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
    return v if v is not None and math.isfinite(v) else None


def observed(point: dict, max_depth: float = BOREHOLE_DEPTH_M, record_depth=None) -> str:
    """What a borehole says within ``max_depth`` m (the run's depth): ``positive``, ``negative`` or ``unknown``.

    The validation record of geoarchaeology states ``outcome`` for its own depth (``max_depth`` of the point, else
    ``record_depth``): at the same depth (within 0.005 m) it is trusted as it is. At another depth: positive when the
    first archaeological unit begins within the run's depth; negative only when the run looks no deeper than the
    record and the record said negative (a unit met deeper does not prove the log has no gap above it); unknown
    otherwise. A point without a depth of its own or of the record: positive or negative by ``first_depth``,
    else its ``outcome``."""
    depth = float(max_depth)
    fd = _depth(point.get("first_depth"))
    rd = _depth(point.get("max_depth"))
    rd = rd if rd is not None else _depth(record_depth)
    o = str(point.get("outcome") or "unknown").lower()
    o = o if o in ("positive", "negative") else "unknown"
    if rd is not None and abs(depth - rd) <= DEPTH_TOL:
        return o
    if fd is not None and fd <= depth + DEPTH_TOL:
        return "positive"
    if rd is None:  # a point of no stated depth: its first unit, else its outcome
        return "negative" if fd is not None else o
    # a unit met deeper does not prove the log covers what lies above it (logs have gaps)
    return "negative" if depth <= rd + DEPTH_TOL and o == "negative" else "unknown"


def _table(pairs) -> dict:
    tp = sum(1 for p, o in pairs if p and o == "positive")
    fp = sum(1 for p, o in pairs if p and o == "negative")
    fn = sum(1 for p, o in pairs if not p and o == "positive")
    tn = sum(1 for p, o in pairs if not p and o == "negative")
    n = tp + fp + fn + tn
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "n": n,
            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None,
            "warning": (t(f"Solo {n} carotaggi con esito: la tabella dice poco (meno di {FEW_BOREHOLES})",
                          f"Only {n} boreholes with an outcome: the table says little (fewer than {FEW_BOREHOLES})")
                        if n < FEW_BOREHOLES else "")}


def _near_bits(result: Result, target: str, x: float, y: float, radius: float) -> int:
    """The bits of the groups that agree within ``radius`` m of ``(x, y)``."""
    grid = result.grid
    row, col = grid.index(x, y)
    r = int(math.ceil(radius / grid.cell))
    r0, r1 = max(row - r, 0), min(row + r + 1, grid.height)
    c0, c1 = max(col - r, 0), min(col + r + 1, grid.width)
    if r0 >= r1 or c0 >= c1:
        return 0
    rr, cc = np.mgrid[r0:r1, c0:c1]
    near = np.hypot((rr - row) * grid.cell, (cc - col) * grid.cell) <= radius
    b = result.bits[target][r0:r1, c0:c1][near]
    return int(np.bitwise_or.reduce(b)) if b.size else 0


def check_boreholes(result: Result, points, max_depth: float = BOREHOLE_DEPTH_M,
                    distance_m: float = BOREHOLE_DISTANCE_M, record_depth=None) -> dict:
    """The polygons of ``result`` checked against the boreholes ``points`` (:func:`read_points`): a borehole is
    predicted positive when it lies within ``distance_m`` plus the polygon's tolerance of a polygon; observed
    positive when an archaeological unit begins within ``max_depth`` m (:func:`observed`), unknown ones left out.
    Returns ``boreholes`` (per borehole: distance to the nearest anomaly, C and n at its place, the groups on), the
    confusion ``table`` (TP, FP, FN, TN, precision, recall, n, a warning under 10), ``per_source`` (the same table for
    every group alone) and ``notes``; the polygons get ``boreholes`` and ``check``."""
    from shapely.geometry import Point

    pts = read_points(points)
    names = result.group_names()
    rows, pairs, outside = [], [], []
    per_group = {g["key"]: [] for g in result.groups}
    near_of = {p["id"]: [] for p in result.polygons}
    for p in pts:
        obs = observed(p, max_depth, record_depth)
        here = Point(p["x"], p["y"])
        nearest, predicted = None, False
        for poly in result.polygons:
            d = float(poly["geometry"].distance(here))
            nearest = d if nearest is None else min(nearest, d)
            if d <= float(distance_m) + float(poly.get("tolerance_m") or 0.0):
                predicted = True
                near_of[poly["id"]].append((p["id"], obs))
        row, col = result.grid.index(p["x"], p["y"])
        c, n, on = {}, {}, set()
        for T in result.params.targets:
            if result.grid.inside(row, col):
                v = float(result.concordance[T][row, col])
                c[T] = None if not math.isfinite(v) else round(v, 3)
                n[T] = int(result.count[T][row, col])
                b = int(result.bits[T][row, col])
                on |= {g["key"] for g in result.groups if g["bit"] < MAX_GROUPS and b >> g["bit"] & 1}
            else:
                c[T], n[T] = None, 0
        rows.append({"id": p["id"], "x": p["x"], "y": p["y"], "observed": obs, "predicted": predicted,
                     "distance_m": None if nearest is None else round(nearest, 2), "c": c, "n": n,
                     "groups": sorted(on), "first_depth": p.get("first_depth")})
        if not result.grid.inside(row, col):  # off the map: nothing could predict it, it is no false negative
            outside.append(p["id"])
            continue
        if obs == "unknown":
            continue
        pairs.append((predicted, obs))
        bits_near = 0
        for T in result.params.targets:
            bits_near |= _near_bits(result, T, p["x"], p["y"], float(distance_m))
        for g in result.groups:
            if g["bit"] < MAX_GROUPS:
                per_group[g["key"]].append((bool(bits_near >> g["bit"] & 1), obs))
    for poly in result.polygons:
        met = near_of[poly["id"]]
        poly["boreholes"] = [i for i, _o in met]
        outcomes = {o for _i, o in met}
        poly["check"] = ("confirmed" if "positive" in outcomes else "contradicted" if "negative" in outcomes
                         else "untested")
    per_source = [{"group": k, "name": names.get(k, k), **_table(v)} for k, v in per_group.items()]
    notes = [t("I carotaggi di solito sono posti sulle anomalie: il campione è distorto e la precisione sovrastimata",
               "Boreholes are usually sited on anomalies: the sample is biased and the precision overstated")]
    if pts and len(outside) == len(pts):
        notes.insert(0, t("Verifica: nessun sondaggio nell'area della mappa (controlla il sistema dei carotaggi)",
                          "Check: no borehole in the area of the map (check the system of the boreholes)"))
    elif outside:
        notes.insert(0, t(f"Carotaggi fuori dall'area della mappa, esclusi dalla tabella: {', '.join(outside)}",
                          f"Boreholes outside the area of the map, left out of the table: {', '.join(outside)}"))
    return {"boreholes": rows, "table": _table(pairs), "per_source": per_source, "notes": notes,
            "max_depth": float(max_depth), "distance_m": float(distance_m)}


__all__ = ["Source", "Mask", "Params", "Grid", "Result", "compute", "score", "robust_z", "background",
           "common_grid", "warp", "dilate", "polygons", "check_boreholes", "read_points", "points_in", "observed",
           "z_columns", "TARGETS"]

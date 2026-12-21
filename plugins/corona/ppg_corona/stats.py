"""How good a CORONA DEM is: the difference from the reference DEM on one grid and robust figures on stable ground.

* **NMAD** (normalised median absolute deviation, ``1.4826 median(|d - median(d)|)``): the spread of the
  differences, robust to the real changes (buildings, quarries, fields levelled) and to blunders; for a normal
  distribution it equals the standard deviation.
* **Stable ground**: cells of the reference with a slope under 5 degrees (where a horizontal error of the DEM makes
  little height error), as in the trial; outliers are the cells beyond 30 m.
* **Fitted and checked**: the box is used to align the CORONA cameras, so its NMAD is fitted. The hold-out check
  aligns on one half of the box and measures on the other half (both ways, west/east and south/north): the figures
  that tell how the accuracy holds a few km away. Both are stated with the products; never a figure better than
  measured.

The reference has its own errors (Copernicus is a 2011-2015 radar surface model at 30 m, with buildings and trees)
and the ground changed since the 1960s: the differences are not all errors of CORONA.
"""
from __future__ import annotations

import math

import numpy as np

STABLE_SLOPE_DEG = 5.0
OUTLIER_M = 30.0


def nmad(values) -> float:
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if v.size == 0:
        return float("nan")
    return float(1.4826 * np.median(np.abs(v - np.median(v))))


def slope_deg(dem: np.ndarray, cell: float) -> np.ndarray:
    """The slope in degrees of a DEM with square cells of ``cell`` metres (NaN where there is no height)."""
    gy, gx = np.gradient(np.asarray(dem, dtype=float), cell)
    return np.degrees(np.arctan(np.hypot(gx, gy)))


def summary(diff: np.ndarray, ref: np.ndarray, cell: float, mask: np.ndarray | None = None) -> dict:
    """Figures of a difference (CORONA minus reference) over the cells of ``mask`` (all when None)."""
    d = np.asarray(diff, dtype=float)
    r = np.asarray(ref, dtype=float)
    inside = np.ones(d.shape, bool) if mask is None else np.asarray(mask, bool)
    have_ref = np.isfinite(r) & inside
    valid = np.isfinite(d) & have_ref
    out = {"cells": int(inside.sum()), "coverage": float(valid.sum() / max(have_ref.sum(), 1))}
    if not valid.any():
        return out | {"n": 0}
    stable = valid & (slope_deg(r, cell) < STABLE_SLOPE_DEG)
    v, s = d[valid], d[stable]
    inner = s[np.abs(s) <= OUTLIER_M]
    out.update(n=int(valid.sum()), median=float(np.median(v)), nmad=nmad(v), std=float(np.std(v)),
               p5=float(np.percentile(v, 5)), p95=float(np.percentile(v, 95)),
               stable_n=int(stable.sum()), stable_share=float(stable.sum() / valid.sum()),
               stable_median=float(np.median(s)) if s.size else float("nan"), stable_nmad=nmad(s),
               stable_std_within=float(np.std(inner)) if inner.size else float("nan"),
               outliers=float((np.abs(s) > OUTLIER_M).mean()) if s.size else float("nan"))
    return out


def rounded(d: dict, digits: int = 2) -> dict:
    return {k: (round(v, digits) if isinstance(v, float) and math.isfinite(v) else (None if isinstance(v, float) else v))
            for k, v in d.items()}


def read_on_grid(path, like) -> np.ndarray:
    """The first band of ``path`` on the grid of the raster ``like`` (bilinear), NaN where it has no data."""
    import rasterio
    from rasterio.warp import Resampling, reproject

    with rasterio.open(like) as g:
        shape, transform, crs = (g.height, g.width), g.transform, g.crs
    out = np.full(shape, np.nan, dtype="float32")
    with rasterio.open(path) as src:
        reproject(rasterio.band(src, 1), out, dst_transform=transform, dst_crs=crs, dst_nodata=np.nan,
                  src_nodata=src.nodata, resampling=Resampling.bilinear)
    return out


def read(path) -> tuple[np.ndarray, object, float]:
    """A band as float with NaN for no data, its transform and its cell."""
    import rasterio

    with rasterio.open(path) as src:
        a = src.read(1).astype("float32")
        if src.nodata is not None:
            a[a == src.nodata] = np.nan
        return a, src.transform, float(abs(src.transform.a))


def write_like(path, array: np.ndarray, like, nodata: float = -9999.0, tags: dict | None = None):
    import rasterio

    with rasterio.open(like) as g:
        profile = dict(driver="GTiff", width=g.width, height=g.height, count=1, dtype="float32", crs=g.crs,
                       transform=g.transform, nodata=nodata, tiled=True, compress="deflate")
    a = np.where(np.isfinite(array), array, nodata).astype("float32")
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(a, 1)
        if tags:
            dst.update_tags(**{k: str(v) for k, v in tags.items()})
    return path


def difference(corona, reference, out, tags: dict | None = None) -> tuple[np.ndarray, np.ndarray, float]:
    """``corona - reference`` on the grid of ``corona``, written to ``out``: ``(diff, reference on the grid, cell)``."""
    c, _tr, cell = read(corona)
    r = read_on_grid(reference, corona)
    d = c - r
    write_like(out, d, corona, tags=tags)
    return d, r, cell


def window_mask(path, box) -> np.ndarray:
    """The cells of the raster ``path`` whose centres are inside ``box`` (an :class:`..area.Box` in its system)."""
    import rasterio

    with rasterio.open(path) as g:
        h, w, tr = g.height, g.width, g.transform
    cols = tr.c + tr.a * (np.arange(w) + 0.5)
    rows = tr.f + tr.e * (np.arange(h) + 0.5)
    mx = (cols >= box.xmin) & (cols < box.xmax)
    my = (rows >= box.ymin) & (rows < box.ymax)
    return my[:, None] & mx[None, :]

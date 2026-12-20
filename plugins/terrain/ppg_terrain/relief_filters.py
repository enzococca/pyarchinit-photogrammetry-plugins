"""The low-pass maps of the micro-relief computed with Fourier transforms: the simple local relief, the local relief of
Hesse (2010) and the light smoothing before the maps that read single cells.

The formulas are MorphoDEM's (``morphodem/local_models.py``, the reference of the tests): a circular Gaussian of radius
``r`` and deviation ``r / 2``, its weights normalised over the cells that have data. The circle is not the product of
a filter along the rows and one along the columns, so a separable filter gives other numbers; a convolution by FFT
gives the same ones, in a time that hardly grows with the radius.
"""
from __future__ import annotations

import math

import numpy as np

CELL = (1.0, 1.0)
NODES = 0.5 - 0.5 * np.cos((2 * np.arange(4) + 1) * np.pi / 8)  # Chebyshev nodes of the place of a crossing on its edge
FILL = 2  # times the radius: how far the trend is taken from where no crossing is in reach
NEAR = 2  # crossings within these cells of the centre are weighed one by one


def _disc(radius: int, cell_size) -> tuple[np.ndarray, np.ndarray]:
    """``(distance, inside)`` of the cells of a square of side ``2 radius + 1``, in units of the shorter side of a cell."""
    least = min(cell_size)
    k = np.arange(-radius, radius + 1, dtype=float)
    d = np.hypot(k[:, None] * (cell_size[0] / least), k[None, :] * (cell_size[1] / least))
    return d, d <= radius


class _Correlation:
    """Sums over a neighbourhood, ``out[t] = sum_s signal[s] kernel[s - t]``, by FFT."""

    def __init__(self, shape, reach: int):
        from scipy import fft

        self.fft, self.shape, self.reach = fft, shape, reach
        self.size = tuple(fft.next_fast_len(n + 2 * reach, real=True) for n in shape)

    def signal(self, a):
        return self.fft.rfft2(a, self.size)

    def kernel(self, k):  # of side 2 reach + 1, turned: a correlation is the convolution with the kernel turned
        return self.fft.rfft2(k[::-1, ::-1], self.size)

    def back(self, spectrum):
        r = self.reach
        return self.fft.irfft2(spectrum, self.size)[r:r + self.shape[0], r:r + self.shape[1]]


def _residual(z: np.ndarray, radius: int, cell_size) -> np.ndarray:
    """``z`` minus its circular Gaussian mean over the cells with data (NaN where ``z`` has none)."""
    valid = np.isfinite(z)
    if not valid.any():
        return np.full(z.shape, np.nan)
    centre = float(z[valid].mean())
    flat = np.where(valid, z - centre, 0.0)
    d, inside = _disc(radius, cell_size)
    corr = _Correlation(z.shape, radius)
    k = corr.kernel(np.where(inside, np.exp(-0.5 * (d / (radius / 2.0)) ** 2), 0.0))
    top = corr.back(corr.signal(flat) * k)
    weight = np.maximum(corr.back(corr.signal(valid.astype(float)) * k), 0.5)  # the centre alone weighs 1
    return np.where(valid, flat - top / weight, np.nan)


def local_relief(z: np.ndarray, radius: int, cell_size=CELL) -> np.ndarray:
    """The simple local relief: the DEM minus its circular Gaussian mean (``local_models.slrm`` with a window of
    ``2 radius + 1`` cells)."""
    return _residual(np.asarray(z, dtype=np.float64), int(radius), cell_size).astype(np.float32)


def _shifted(a: np.ndarray, dr: int, dc: int) -> np.ndarray:
    out = np.full_like(a, np.nan)
    h, w = a.shape
    if abs(dr) < h and abs(dc) < w:
        out[max(0, -dr):min(h, h - dr), max(0, -dc):min(w, w - dc)] = a[max(0, dr):min(h, h + dr), max(0, dc):min(w, w + dc)]
    return out


def local_relief_hesse(z: np.ndarray, radius: int, cell_size=CELL, fill: bool = True) -> np.ndarray:
    """The local relief of Hesse (2010) as ``local_models.lrm_hesse``: where the simple local relief is zero the ground
    is taken as undisturbed; the trend is the mean of the heights there, weighed by the inverse of the square of the
    distance, within the radius; the map is the DEM minus that trend, so a mound keeps its height. The crossings near
    the centre are weighed one by one; for the farther ones the weight, smooth in the place of the crossing along its
    edge, is interpolated between four places, each a convolution. One rule differs from MorphoDEM: a crossing is
    within the radius when the middle of its edge is, not when the crossing itself is (at most half a cell of
    difference on the rim of the circle, where the weights are least).

    On a feature wider than the circle some cells have no crossing within the radius. MorphoDEM gives them the simple
    local relief, a step as high as the feature in the middle of a mound; here their trend comes from the cells around
    that have one, up to twice the radius away (the same inverse of the squared distance), and only past that is the
    simple relief left. With ``fill`` off those cells are NaN: they alone need the DEM farther than two radii away."""
    z = np.asarray(z, dtype=np.float64)
    radius = int(radius)
    valid = np.isfinite(z)
    if not valid.any():
        return np.full(z.shape, np.nan, np.float32)
    residual = _residual(z, radius, cell_size)
    residual[np.abs(residual) < 1e-9] = 0.0  # what the transforms leave on level ground
    centre = float(z[valid].mean())
    z = z - centre
    least = min(cell_size)
    dy, dx = cell_size[0] / least, cell_size[1] / least
    anchors = [(0, 0, np.where(residual == 0, 0.0, np.nan), np.where(residual == 0, z, np.nan))]
    for er, ec in ((0, 1), (1, 0)):
        other, z2 = _shifted(residual, er, ec), _shifted(z, er, ec)
        with np.errstate(invalid="ignore", divide="ignore"):
            crossing = ((residual < 0) & (other > 0)) | ((residual > 0) & (other < 0))
            f = np.where(crossing, residual / np.where(crossing, residual - other, 1.0), np.nan)
        anchors.append((er, ec, f, z + f * (z2 - z)))
    reach = radius + 1
    corr = _Correlation(z.shape, reach)
    k = np.arange(-reach, reach + 1, dtype=float)
    beyond = np.maximum(np.abs(k)[:, None], np.abs(k)[None, :]) > NEAR
    sums = [0.0, 0.0]  # of the weights and of weight times height, as spectra
    for er, ec, f, height in anchors:
        there = np.isfinite(height)
        if not there.any():
            continue
        g, h0 = np.where(there, f, 0.0), np.where(there, height, 0.0)
        nodes = NODES if er or ec else np.zeros(1)
        far = beyond & (np.hypot((k[:, None] + er / 2) * dy, (k[None, :] + ec / 2) * dx) <= radius)
        for i, node in enumerate(nodes):
            part = there.astype(float)
            for j, o in enumerate(nodes):
                if j != i:
                    part = part * (g - o) / (node - o)
            d2 = ((k[:, None] + er * node) * dy) ** 2 + ((k[None, :] + ec * node) * dx) ** 2
            kernel = corr.kernel(np.where(far, 1.0 / np.maximum(d2, 1e-12), 0.0))
            sums[0] = sums[0] + corr.signal(part) * kernel
            sums[1] = sums[1] + corr.signal(part * h0) * kernel
    if isinstance(sums[0], float):
        return np.where(valid & fill, residual, np.nan).astype(np.float32)
    weight, total = corr.back(sums[0]), corr.back(sums[1])
    least_weight = 0.5 / (radius + 1) ** 2  # of one crossing at the edge of the circle: less is rounding
    noise = weight < least_weight
    weight[noise], total[noise] = 0.0, 0.0
    for er, ec, f, height in anchors:
        for r in range(-NEAR, NEAR + 1):
            for c in range(-NEAR, NEAR + 1):
                if not math.hypot((r + er / 2) * dy, (c + ec / 2) * dx) <= radius:
                    continue
                fs, hs = _shifted(f, r, c), _shifted(height, r, c)
                with np.errstate(invalid="ignore", divide="ignore"):
                    d2 = ((r + er * fs) * dy) ** 2 + ((c + ec * fs) * dx) ** 2
                    w = np.where(d2 > 0, 1.0 / d2, 0.0)
                weight += w
                total += np.where(w > 0, w * np.where(np.isfinite(hs), hs, 0.0), 0.0)
    known = (weight > 0) & valid
    trend = np.where(known, total / np.where(known, weight, 1.0), 0.0)
    lone = valid & ~known
    if fill and lone.any() and known.any():
        reach = FILL * radius
        corr = _Correlation(z.shape, reach)
        k = np.arange(-reach, reach + 1, dtype=float)
        d2 = (k[:, None] * dy) ** 2 + (k[None, :] * dx) ** 2
        kernel = corr.kernel(np.where((d2 > 0) & (d2 <= reach ** 2), 1.0 / np.maximum(d2, 1e-12), 0.0))
        weight = corr.back(corr.signal(known.astype(float)) * kernel)
        near = lone & (weight >= 0.5 / reach ** 2)
        trend[near] = (corr.back(corr.signal(trend) * kernel) / np.where(near, weight, 1.0))[near]
        known |= near
    out = np.where(known, z - trend, residual if fill else np.nan)
    out[residual == 0] = 0.0
    out[~valid] = np.nan
    return out.astype(np.float32)


def smoothed(z: np.ndarray, sigma, reach: int) -> np.ndarray:
    """``z`` under a Gaussian of ``sigma`` (rows, columns, in cells) cut at ``reach`` cells, the weights normalised
    over the cells with data: a hole stays a hole and does not pull its edges."""
    from scipy.ndimage import correlate1d

    valid = np.isfinite(z)
    if not valid.any() or max(sigma) <= 0:
        return z
    centre = float(z[valid].mean())
    top, weight = np.where(valid, z - centre, 0.0).astype(np.float64), valid.astype(np.float64)
    k = np.arange(-reach, reach + 1, dtype=float)
    for axis, s in enumerate(sigma):
        kernel = np.exp(-0.5 * (k / s) ** 2)
        kernel /= kernel.sum()
        top = correlate1d(top, kernel, axis=axis, mode="constant")
        weight = correlate1d(weight, kernel, axis=axis, mode="constant")
    return np.where(valid, top / np.maximum(weight, 1e-12) + centre, np.nan)


def reach_of(sigma: float) -> int:
    """The cells a smoothing of ``sigma`` cells reads on each side (three times the deviation)."""
    return int(math.ceil(3.0 * sigma)) if sigma > 0 else 0

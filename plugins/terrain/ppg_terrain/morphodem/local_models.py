"""Local relief and topographic position models using only NumPy."""

import math

import numpy as np

from .execution import checkpoint
from .terrain import dev

DEFAULT_MSTP_SCALES = (5, 11, 21)


def _paired_slices(shape, row, col):
    height, width = shape
    return (slice(max(0, -row), min(height, height - row)),
            slice(max(0, -col), min(width, width - col)))


def _offsets(shape, radius):
    for row in range(-min(radius, shape[0] - 1), min(radius, shape[0] - 1) + 1):
        checkpoint()
        for col in range(-min(radius, shape[1] - 1), min(radius, shape[1] - 1) + 1):
            yield row, col, _paired_slices(shape, row, col), _paired_slices(shape, -row, -col)


def _relief_residual(dem, window, cell_size):
    if not isinstance(window, (int, np.integer)) or window < 3 or window % 2 == 0:
        raise ValueError("window must be an odd integer >= 3")
    dy, dx = cell_size
    if not all(math.isfinite(value) and value > 0 for value in (dy, dx)):
        raise ValueError("cell_size must contain positive finite (dy, dx)")
    z = np.asarray(dem, dtype=np.float64)
    if z.ndim != 2 or not z.size:
        raise ValueError("DEM must be a non-empty 2D array")
    radius = window // 2
    dy, dx = dy / min(cell_size), dx / min(cell_size)
    sigma = radius / 2
    weights = np.zeros_like(z)
    residual = np.zeros_like(z)
    valid = np.isfinite(z)
    for row, col, target, source in _offsets(z.shape, radius):
        distance = math.hypot(row * dy, col * dx)
        if distance > radius:
            continue
        weight = math.exp(-0.5 * (distance / sigma)**2)
        usable = valid[target] & valid[source]
        difference = np.subtract(z[target], z[source], where=usable, out=np.zeros_like(z[target]))
        residual[target] += weight * difference
        weights[target] += weight * usable
    # Weighted differences are algebraically DEM minus the normalized Gaussian.
    np.divide(residual, weights, out=residual, where=valid)
    residual[~valid] = np.nan
    return z, residual, radius, dy, dx


def slrm(dem, *, window=9, cell_size=(1.0, 1.0)):
    """DEM minus a circular Gaussian low-pass, in DEM elevation units.

    Radius is (window // 2) times the shorter cell dimension and sigma is half
    that radius. Weights are normalized over available finite samples for each
    valid centre. NoData centres remain NaN.
    """
    return _relief_residual(dem, window, cell_size)[1].astype(np.float32)


def _crossings(z, residual, row, col):
    start = _paired_slices(z.shape, row, col)
    end = _paired_slices(z.shape, -row, -col)
    first, second = residual[start], residual[end]
    valid = (first < 0) & (second > 0) | (first > 0) & (second < 0)
    fraction = np.zeros_like(z)
    np.divide(first, first - second, out=fraction[start], where=valid)
    elevation = np.full_like(z, np.nan)
    elevation[start][valid] = z[start][valid] + fraction[start][valid] * (z[end][valid] - z[start][valid])
    return fraction, elevation


def lrm_hesse(dem, *, window=9, cell_size=(1.0, 1.0)):
    """DEM minus a local trend through zero crossings, in DEM elevation units.

    After Gaussian smoothing, linearly locate subcell sign changes of the
    residual along horizontal and vertical edges. Use DEM elevations at those
    crossings and exact zero cells as anchors. This NumPy approximation of
    Hesse (2010) uses inverse squared physical distance within the Gaussian
    support radius to interpolate the trend. Exact zeros are honoured, and
    centres without nearby anchors use the Gaussian trend. NoData stays NaN.
    """
    z, residual, radius, dy, dx = _relief_residual(dem, window, cell_size)
    zero = residual == 0
    anchors = [(0, 0, np.broadcast_to(0., z.shape), np.where(zero, z, np.nan))]
    for row, col in ((0, 1), (1, 0)):
        if z.shape[0] > row and z.shape[1] > col:
            anchors.append((row, col, *_crossings(z, residual, row, col)))
    weights = np.zeros_like(z)
    differences = np.zeros_like(z)
    for row, col, target, source in _offsets(z.shape, radius + 1):
        for edge_row, edge_col, fraction, elevation in anchors:
            part = fraction[source]
            distance_squared = ((row + edge_row * part) * dy)**2 + ((col + edge_col * part) * dx)**2
            usable = (np.isfinite(z[target]) & ~zero[target] & np.isfinite(elevation[source])
                      & (distance_squared > 0) & (distance_squared <= radius**2))
            weight = np.divide(1., distance_squared, out=np.zeros_like(part), where=usable)
            difference = np.subtract(z[target], elevation[source], where=usable, out=np.zeros_like(part))
            differences[target] += weight * difference
            weights[target] += weight
    np.divide(differences, weights, out=residual, where=weights > 0)
    return residual.astype(np.float32)


def mstp(dem, *, scales=DEFAULT_MSTP_SCALES):
    """Signed DEV of greatest magnitude across three odd pixel windows.

    DEV is TPI divided by local population deviation. Ties use the first
    supplied scale. The result is dimensionless and NaN where every DEV is
    invalid. Pixel windows follow the same convention as DEV.
    """
    scales = tuple(scales)
    if len(scales) != 3 or any(
        not isinstance(size, (int, np.integer)) or size < 3 or size % 2 == 0 for size in scales
    ):
        raise ValueError("MSTP scales must contain exactly three odd integer windows >= 3")
    result = dev(dem, window=scales[0])
    for size in scales[1:]:
        candidate = dev(dem, window=size)
        replace = np.isfinite(candidate) & (~np.isfinite(result) | (np.abs(candidate) > np.abs(result)))
        result[replace] = candidate[replace]
    return result

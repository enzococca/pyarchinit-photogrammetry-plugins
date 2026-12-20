
"""NumPy visualizations of microrelief inspired by the Relief Visualization Toolbox."""

from __future__ import annotations

import math

import numpy as np

from .execution import checkpoint, guard_full_grid
from .focal import local_stat
from .terrain import _horizon_angles, _validate_dem, hillshade, slope_deg

DEFAULT_MSRM_SCALES = (5, 11, 21)


def _integer(value, name, minimum):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


def local_dominance(dem, *, min_radius=10, max_radius=20, directions=16, cell_size=(1.0, 1.0)):
    """Mean signed inclination (degrees) from the centre to sampled neighbours.

    Trace rounded compass rays in pixel steps to max_radius, counting distinct
    offsets per ray whose pixel distance lies in [min_radius, max_radius].
    Angles are atan2(neighbour - centre, hypot(dy * row_offset, dx * col_offset)).
    NoData and the raster edge stop a ray, including inside the inner radius.
    An invalid centre or a centre with no samples returns NaN.
    """
    values = np.asarray(dem, dtype=np.float64)
    _validate_dem(values)
    _integer(min_radius, "min_radius", 1)
    _integer(max_radius, "max_radius", min_radius)
    _integer(directions, "directions", 4)
    if len(cell_size) != 2 or not all(math.isfinite(v) and v > 0 for v in cell_size):
        raise ValueError("cell_size must contain positive finite (dy, dx)")

    valid = np.isfinite(values)
    totals = np.zeros_like(values)
    counts = np.zeros(values.shape, dtype=np.int64)
    dy, dx = cell_size
    rows, cols = values.shape
    for index in range(directions):
        angle = math.tau * index / directions
        alive = valid.copy()
        seen = {(0, 0)}
        for step in range(1, max_radius + 1):
            checkpoint()
            dr = round(-math.cos(angle) * step)
            dc = round(math.sin(angle) * step)
            if abs(dr) >= rows or abs(dc) >= cols:
                break
            if (dr, dc) in seen:
                continue
            seen.add((dr, dc))
            pixel_distance = math.hypot(dr, dc)
            if pixel_distance > max_radius:
                break
            centre = (slice(max(0, -dr), min(rows, rows - dr)),
                      slice(max(0, -dc), min(cols, cols - dc)))
            neighbour = (slice(max(0, dr), min(rows, rows + dr)),
                         slice(max(0, dc), min(cols, cols + dc)))
            # Rounded offsets progress monotonically on each axis, so each
            # new in-bounds centre was also in bounds at all earlier steps.
            active = alive[centre]
            active &= valid[neighbour]
            if pixel_distance < min_radius:
                continue
            rise = np.subtract(values[neighbour], values[centre],
                               out=np.zeros_like(totals[centre]), where=active)
            inclinations = np.arctan2(rise, math.hypot(dr * dy, dc * dx))
            totals[centre] += inclinations
            counts[centre] += active
    return np.degrees(np.divide(totals, counts, out=np.full_like(values, np.nan),
                                where=counts > 0)).astype(np.float32)


def anisotropic_svf(dem, *, radius=4, directions=16, azimuth_deg=315.0, cell_size=(1.0, 1.0)):
    """Weighted 1 - sin(max(horizon, 0)) in [0, 1], with compass azimuths.

    Weights are 0.5 * (1 + cos(2 * (theta - azimuth))) and sum to one after
    normalization over finite horizons at each cell. Rays stop at NoData.
    Cells with no finite, positively weighted horizon return NaN.
    """
    _integer(radius, "radius", 1)
    _integer(directions, "directions", 4)
    if not math.isfinite(azimuth_deg):
        raise ValueError("azimuth_deg must be finite")
    horizons = _horizon_angles(np.asarray(dem), radius=radius, directions=directions, cell_size=cell_size)
    theta = math.tau * np.arange(directions) / directions
    weights = (0.5 * (1.0 + np.cos(2.0 * (theta - math.radians(azimuth_deg % 360.0)))))[:, None, None]
    valid = np.isfinite(horizons)
    visible = 1.0 - np.sin(np.maximum(horizons, 0.0))
    total = np.sum(np.where(valid, visible, 0.0) * weights, axis=0)
    weight_sum = np.sum(valid * weights, axis=0)
    return np.clip(np.divide(total, weight_sum, out=np.full_like(total, np.nan),
                             where=weight_sum > 0.0), 0.0, 1.0).astype(np.float32)


def hillshade_pca(dem, *, directions=16, altitude_deg=45.0, z_factor=1.0, cell_size=(1.0, 1.0)):
    """Global min–max scaled PC1 of evenly spaced hillshades, in [0, 1].

    Centre each band over pixels valid in all bands, then use a thin SVD.
    Orient PC1 towards positive correlation with the mean hillshade. For a
    zero correlation, make its largest absolute loading positive. Invalid
    pixels and scenes with zero variance yield NaN.
    """
    values = np.asarray(dem)
    _validate_dem(values)
    _integer(directions, "directions", 2)
    if not math.isfinite(z_factor) or z_factor <= 0:
        raise ValueError("z_factor must be positive and finite")
    guard_full_grid(values.shape, bytes_per_cell=128 + 48 * directions)
    layers = np.empty((*values.shape, directions), dtype=np.float32)
    for index in range(directions):
        checkpoint()
        layers[..., index] = hillshade(values, azimuth_deg=360.0 * index / directions,
                                       altitude_deg=altitude_deg, z_factor=z_factor, cell_size=cell_size)
    valid = np.isfinite(values) & np.isfinite(layers).all(axis=-1)
    out = np.full(values.shape, np.nan, dtype=np.float32)
    bands = layers[valid].astype(np.float64)
    if bands.shape[0] < 2 or not np.any(np.ptp(bands, axis=0)):
        return out
    bands -= bands.mean(axis=0)
    checkpoint()
    _, _, loadings = np.linalg.svd(bands, full_matrices=False)
    checkpoint()
    pc1 = bands @ loadings[0]
    orientation = np.dot(pc1, bands.mean(axis=1))
    if orientation < 0 or (orientation == 0 and loadings[0, np.argmax(np.abs(loadings[0]))] < 0):
        pc1 = -pc1
    out[valid] = (pc1 - pc1.min()) / np.ptp(pc1)
    return out


def msrm(dem, *, scales=DEFAULT_MSRM_SCALES):
    """Average DEM minus focal mean over odd pixel windows, in elevation units.

    Inherits focal edge replication and NoData propagation: any invalid
    pixel in a contributing window invalidates that residual and the output.
    """
    values = np.asarray(dem, dtype=np.float64)
    _validate_dem(values)
    values = np.where(np.isfinite(values), values, np.nan)
    scales = tuple(scales)
    if not scales:
        raise ValueError("scales must contain at least one odd window")
    residual = np.zeros_like(values)
    for scale in scales:
        _integer(scale, "scale", 3)
        if scale % 2 == 0:
            raise ValueError("MSRM scales must be odd")
        residual += values - local_stat(values, scale, "mean", use_rust=False)
    return (residual / len(scales)).astype(np.float32)


def vat(dem, *, radius=4, directions=16, azimuth_deg=315.0, altitude_deg=45.0,
        z_factor=1.0, cell_size=(1.0, 1.0)):
    """Grayscale VAT-inspired composite with fixed scaling in [0, 1].

    Independent implementation based on Kokalj & Somrak (2019), without
    rvt-py code. Equal weights (0.25 each) combine hillshade / 255,
    1 - slope_degrees / 90, positive_openness_degrees / 180 and SVF.
    The two horizon products use the same rays and require every direction
    to have a finite horizon. Any invalid component yields NaN. Fixed
    physical ranges preserve comparability between tiles.
    """
    values = np.asarray(dem)
    _integer(radius, "radius", 1)
    _integer(directions, "directions", 4)
    if not math.isfinite(z_factor) or z_factor <= 0:
        raise ValueError("z_factor must be positive and finite")
    shade = hillshade(values, azimuth_deg=azimuth_deg % 360.0, altitude_deg=altitude_deg,
                      z_factor=z_factor, cell_size=cell_size) / 255.0
    gentle = 1.0 - slope_deg(values, cell_size=cell_size) / 90.0
    horizons = _horizon_angles(values, radius=radius, directions=directions, cell_size=cell_size)
    openness = 0.5 - horizons.mean(axis=0) / math.pi
    svf = (1.0 - np.sin(np.maximum(horizons, 0.0))).mean(axis=0)
    return np.clip(0.25 * (shade + gentle + openness + svf), 0.0, 1.0).astype(np.float32)

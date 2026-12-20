"""Shared local statistics of MorphoDEM 1.0.1 (GPL-3.0-or-later, Jordan Zavaleta).

Changed for the plugin Terrain of pyarchinit-photogrammetry (2026-12-20, see NOTICE.md): the optional Rust kernels
are gone, the windows are running sums of SciPy instead of a view per cell, and the mean and the deviation are those
of the cells with data in the window (the original loses every cell whose window touches a hole).
"""

from __future__ import annotations

import numpy as np
from .execution import checkpoint


def local_stat(values: np.ndarray, window: int, statistic: str, *, use_rust: bool = True) -> np.ndarray:
    """``mean`` or ``std`` (population) over a square window of ``window`` cells (an even one grows by one), the edge of
    the raster replicated. A hole stays a hole; next to it the window counts the cells that have data.
    ``use_rust`` only chooses the precision of the result, as in the original (float32 when true)."""
    if values.ndim != 2 or not values.size:
        raise ValueError("Input must be a non-empty 2D array")
    if not isinstance(window, (int, np.integer)) or window < 3:
        raise ValueError("window must be an integer >= 3")
    if statistic not in {"mean", "std"}:
        raise ValueError("Unknown local statistic")
    from scipy.ndimage import uniform_filter

    window = int(window) + int(window % 2 == 0)
    valid = np.isfinite(values)
    dtype = np.float32 if use_rust else np.float64
    if not valid.any():
        return np.full(values.shape, np.nan, dtype)
    z = np.asarray(values, dtype=np.float64)
    centre = float(z[valid].mean())  # heights far from zero would cost digits in the squares
    z = np.where(valid, z - centre, 0.0)
    whole = bool(valid.all())
    checkpoint()
    share = None if whole else np.maximum(uniform_filter(valid.astype(np.float64), window, mode="nearest"), 1e-12)
    mean = uniform_filter(z, window, mode="nearest")
    if share is not None:
        mean /= share
    if statistic == "mean":
        out = mean + centre
    else:
        checkpoint()
        square = uniform_filter(z * z, window, mode="nearest")
        if share is not None:
            square /= share
        variance = square - mean * mean
        variance[variance < 1e-12 * max(float(np.abs(z).max()) ** 2, 1.0)] = 0.0  # rounding of the running sums
        out = np.sqrt(variance)
    out[~valid] = np.nan
    return out.astype(dtype)

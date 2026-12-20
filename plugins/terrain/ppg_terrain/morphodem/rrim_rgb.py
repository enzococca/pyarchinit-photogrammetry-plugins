# Copyright (c) 2026 Jordan Zavaleta
# This file is part of QGIS-RRIM (now MorphoDEM), free software under the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or (at your option) any later version; it comes
# WITHOUT ANY WARRANTY. See LICENSE beside this file.
"""The colours of the classic red relief image map (Chiba et al. 2008): the function ``_compose_rgb`` of
``qgis_plugin/rrim_rgb_composer.py`` of MorphoDEM 1.0.1, unchanged; the rest of that file (QGIS and GDAL) is left out."""

import numpy as np


def _compose_rgb(slope, openness, slope_max, do_min, do_max):
    """Interpolate the RRIM ramps and multiply colors without resampling."""
    stops = np.array([0, .13, .26, .39, .52, .65, .78, .90, 1]) * slope_max
    colors = np.array([
        [255,245,240], [254,224,210], [252,187,161], [252,146,114],
        [251,106,74], [239,59,44], [203,24,29], [165,15,21], [103,0,13],
    ])
    gray = np.clip((openness - do_min) / (do_max - do_min), 0, 1)
    return np.stack([
        np.rint(np.interp(slope, stops, colors[:, channel]) * gray).astype(np.uint8)
        for channel in range(3)
    ])

"""Tiny synthetic CORONA scans: a NITF whose IGEOLO holds the corners (as the USGS scans), a GeoTIFF with corner
GCPs and a raw GeoTIFF without any; footprints of a made-up fore/aft pair. No real data, no real place."""
from __future__ import annotations

from pathlib import Path

import numpy as np

# a made-up strip: fore and aft frames over the same ground, a third frame elsewhere
FWD_CORNERS = [(10.00, 20.30), (12.40, 20.55), (12.42, 20.40), (10.02, 20.15)]  # UL, UR, LR, LL (lon, lat)
AFT_CORNERS = [(10.03, 20.31), (12.43, 20.56), (12.44, 20.41), (10.05, 20.16)]
FAR_CORNERS = [(14.00, 22.30), (16.40, 22.55), (16.42, 22.40), (14.02, 22.15)]


def image(width: int = 160, height: int = 12, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(1, 255, size=(height, width), dtype=np.uint8)


def igeolo(corners) -> str:
    """The IGEOLO text (``G``: degrees, minutes, seconds) of four corners ``(lon, lat)``."""
    def dms(v: float, width: int, pos: str, neg: str) -> str:
        h = pos if v >= 0 else neg
        v = abs(v)
        d = int(v)
        m = int((v - d) * 60)
        s = int(round(((v - d) * 60 - m) * 60))
        if s == 60:
            m, s = m + 1, 0
        if m == 60:
            d, m = d + 1, 0
        return f"{d:0{width}d}{m:02d}{s:02d}{h}"

    return "".join(dms(lat, 2, "N", "S") + dms(lon, 3, "E", "W") for lon, lat in corners)


def write_nitf(path: Path, corners, width: int = 160, height: int = 12, seed: int = 0) -> Path:
    """A NITF with the corners in its IGEOLO, as the USGS scans."""
    import rasterio

    data = image(width, height, seed)
    with rasterio.open(path, "w", driver="NITF", width=width, height=height, count=1, dtype="uint8",
                       ICORDS="G", IGEOLO=igeolo(corners)) as dst:
        dst.write(data, 1)
    return path


def write_tif(path: Path, corners=None, width: int = 160, height: int = 12, seed: int = 0) -> Path:
    """A GeoTIFF scan, with corner GCPs when ``corners`` are given, else a bare raster."""
    import rasterio
    from rasterio.control import GroundControlPoint
    from rasterio.crs import CRS

    data = image(width, height, seed)
    with rasterio.open(path, "w", driver="GTiff", width=width, height=height, count=1, dtype="uint8") as dst:
        dst.write(data, 1)
        if corners:
            gcps = [GroundControlPoint(row=r, col=c, x=lon, y=lat, z=0.0)
                    for (lon, lat), (r, c) in zip(corners, [(0, 0), (0, width), (height, width), (height, 0)])]
            dst.gcps = (gcps, CRS.from_epsg(4326))
    return path

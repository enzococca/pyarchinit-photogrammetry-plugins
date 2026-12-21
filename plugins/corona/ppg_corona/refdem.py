"""The modern DEM the CORONA cameras are aligned to.

**Copernicus GLO-30** (30 m, heights above the EGM2008 geoid), read from the public bucket of AWS Open Data
(``copernicus-dem-30m``): no account, one Cloud-Optimized GeoTIFF per degree tile; tiles over the sea do not exist
and are skipped. Downloaded tiles are kept in the plugin's folder and shared by every project. Notice, written into
every product made with it: *Produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and
Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.*

**A DEM of the user** (a GeoTIFF: the chunk's DEM, a LiDAR or drone DEM), with its vertical datum: EGM2008 or EGM96
heights, or ellipsoid heights. It must cover the box of the site; the orientation of the whole frame still uses
Copernicus, which covers the strip.

ASP works on ellipsoid heights: the reference goes on the ellipsoid with ``dem_geoid --reverse-adjustment``; the
products come back to EGM2008 heights, as Copernicus and most maps (chain, step *products*).
"""
from __future__ import annotations

import math
import urllib.error
import urllib.request
from pathlib import Path

BUCKET = "https://copernicus-dem-30m.s3.amazonaws.com"
NOTICE = ("Produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 "
          "provided under COPERNICUS by the European Union and ESA; all rights reserved.")
DATUMS = ("egm2008", "egm96", "ellipsoid")
USER_AGENT = "pyarchinit-photogrammetry plugin corona"


def tile_name(lat: int, lon: int) -> str:
    """``Copernicus_DSM_COG_10_N20_00_E010_00_DEM`` for the tile whose south-west corner is (lat, lon)."""
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"Copernicus_DSM_COG_10_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM"


def tiles_for(lon0: float, lat0: float, lon1: float, lat1: float) -> list[str]:
    """The tiles covering a box of longitudes and latitudes (any order of the corners)."""
    w, e = sorted((lon0, lon1))
    s, n = sorted((lat0, lat1))
    out = []
    for lat in range(math.floor(s), math.floor(n - 1e-9) + 1 if n > s else math.floor(s) + 1):
        for lon in range(math.floor(w), math.floor(e - 1e-9) + 1 if e > w else math.floor(w) + 1):
            out.append(tile_name(lat, lon))
    return out


def url_of(name: str) -> str:
    return f"{BUCKET}/{name}/{name}.tif"


def download(names, folder: Path, progress=None) -> tuple[list[Path], list[str]]:
    """The tiles into ``folder`` (those already there are not downloaded again): ``(files, missing)``, missing being
    the tiles the bucket does not have (the sea)."""
    from .texts import t

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    files, missing = [], []
    names = list(names)
    for k, name in enumerate(names):
        target = folder / f"{name}.tif"
        absent = folder / f"{name}.absent"
        if progress:
            progress(k / max(len(names), 1), t(f"DEM Copernicus: tessera {k + 1} di {len(names)}",
                                               f"Copernicus DEM: tile {k + 1} of {len(names)}"))
        if target.exists() and target.stat().st_size > 0:
            files.append(target)
            continue
        if absent.exists():
            missing.append(name)
            continue
        req = urllib.request.Request(url_of(name), headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:  # no tile there (the sea); a 403 is a proxy or a block, never remembered
                absent.write_text("")
                missing.append(name)
                continue
            raise RuntimeError(t(f"Il DEM Copernicus non si scarica: il server risponde {exc.code} ({name})",
                                 f"The Copernicus DEM cannot be downloaded: the server answers {exc.code} ({name})")
                               ) from exc
        except OSError as exc:  # no network, a timeout
            raise RuntimeError(t(f"Il DEM Copernicus non si scarica, controlla la rete: {exc}",
                                 f"The Copernicus DEM cannot be downloaded, check the network: {exc}")) from exc
        part = target.with_suffix(".part")
        part.write_bytes(data)
        part.replace(target)
        files.append(target)
    if progress:
        progress(1.0, t("DEM Copernicus pronto", "Copernicus DEM ready"))
    return files, missing


FEET = {"ft": 0.3048, "foot": 0.3048, "feet": 0.3048, "us-ft": 1200.0 / 3937.0, "us survey foot": 1200.0 / 3937.0,
        "ftus": 1200.0 / 3937.0}
MIN_CELL, MAX_CELL = 2.0, 30.0  # metres: the cell of the reference of a site


def _metres(src, crs) -> float:
    """What the heights of a DEM are multiplied by to be metres: from the unit of its band, else from the vertical
    part of its system."""
    unit = (src.units[0] or "").strip().lower()
    if unit in ("", "none", "unknown"):
        vertical = [c for c in (crs.sub_crs_list if crs.is_compound else []) if c.is_vertical]
        return float(vertical[0].axis_info[0].unit_conversion_factor) if vertical and vertical[0].axis_info else 1.0
    if unit in ("m", "metre", "meter", "metres", "meters"):
        return 1.0
    if unit in FEET:
        return FEET[unit]
    raise ValueError(f"heights in {unit!r}: only metres and feet are read")


def prepare(path, out, crs: str, bounds) -> float:
    """The DEM of the user on the grid of the site (``bounds`` in ``crs``), whatever its system: heights in metres,
    the cell its own measured in ``crs`` (degrees and feet become metres), between 2 and 30 m. The cell."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, calculate_default_transform, reproject

    from .area import _crs, _horizontal

    with rasterio.open(path) as src:
        if src.crs is None:
            raise ValueError("no reference system")
        full = _crs(src.crs.to_wkt())
        flat = _horizontal(full)
        if not (flat.is_projected or flat.is_geographic):
            raise ValueError("a local reference system")
        source, target = flat.to_wkt(), _crs(crs).to_wkt()
        scale = _metres(src, full) * float(src.scales[0] or 1.0)
        offset = _metres(src, full) * float(src.offsets[0] or 0.0)
        tr, _w, _h = calculate_default_transform(source, target, src.width, src.height, *src.bounds)
        own = float(abs(tr.a))
        cell = min(max(own, MIN_CELL), MAX_CELL)
        xmin, ymin, xmax, ymax = bounds
        w, h = int(np.ceil((xmax - xmin) / cell)), int(np.ceil((ymax - ymin) / cell))
        z = np.full((h, w), np.nan, dtype="float32")
        reproject(rasterio.band(src, 1), z, src_crs=source, src_nodata=src.nodata, dst_crs=target,
                  dst_transform=from_origin(xmin, ymax, cell, cell), dst_nodata=np.nan,
                  resampling=Resampling.average if cell > 1.5 * own else Resampling.cubic)
    z = z * scale + offset
    z[~np.isfinite(z) | (z < -1000.0) | (z > 9500.0)] = -32768.0  # also a no-data value the file does not declare
    with rasterio.open(out, "w", driver="GTiff", width=w, height=h, count=1, dtype="float32", crs=_crs(crs).to_wkt(),
                       transform=from_origin(xmin, ymax, cell, cell), nodata=-32768.0, tiled=True) as dst:
        dst.write(z.astype("float32"), 1)
    return cell


def covers(path, box) -> float:
    """The share of the box (an :class:`..area.Box`) a DEM covers with data."""
    import numpy as np
    import rasterio
    from rasterio.warp import Resampling, reproject

    from .area import _crs

    cell = max(box.width, box.height) / 200.0
    w, h = max(1, int(round(box.width / cell))), max(1, int(round(box.height / cell)))
    out = np.full((h, w), np.nan, dtype="float32")
    from rasterio.transform import from_origin

    with rasterio.open(path) as src:
        reproject(rasterio.band(src, 1), out, dst_transform=from_origin(box.xmin, box.ymax, box.width / w, box.height / h),
                  dst_crs=_crs(box.crs).to_wkt(), dst_nodata=np.nan, resampling=Resampling.nearest)
    return float(np.isfinite(out).mean())

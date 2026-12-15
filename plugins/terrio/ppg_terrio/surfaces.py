"""The DEM through terrio: elevation bands and contour lines as a GeoPackage, vector layers burned into a copy.

* :func:`contours` - the polygons between consecutive levels (*fasce altimetriche*, ``terrio.contour(...,
  polygons=True)``, terrio 0.12) and, when asked, the contour lines of the DEM or of a kept version, in one
  GeoPackage of the chunk (``terrio/contours/``) for QGIS and the pane. terrio reads a DEM on disk a strip of rows
  at a time, so the DEM need not fit in memory. The program draws contour lines of its own (*Curve di livello*):
  the bands are what it does not make, the lines come along for DEMs too large for it.
* :func:`burn` - breaklines, spot heights, excavated areas of a vector layer burned into a copy of the DEM
  (``terrio.rasterize(..., background=dem, add=...)``, terrio 0.10): the heights of an attribute (``quota``) or a
  constant put in place of the DEM's, or added to them (``add``: the depth of an excavation, negative). The result is a
  new version of the DEM (menu *Versioni*); the active DEM, and the version it was made from, are never written.
  A layer in another reference system is moved into the chunk's first, by the best transformation or not at all;
  cells of the DEM without data stay without (an offset never makes a height up there).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from pyarchinit_photogrammetry.core.progress import as_progress

from . import environment, products, runtime, transforms
from .texts import num, t

BANDS, LINES = "fasce_altimetriche", "curve_di_livello"
MAX_LEVELS = 5000  # levels of contours at most: beyond that the interval is surely wrong for the DEM
CONTOURS_SINCE = (0, 12)  # terrio.contour(..., polygons=True)
BURN_SINCE = (0, 10)  # terrio.rasterize(..., background=..., add=...)


def _dem(chunk, dem: str | None) -> tuple[Path, str]:
    """The file of the active DEM (``dem`` None or ``"active"``) or of a kept version, and its name."""
    from pyarchinit_photogrammetry.core import versions

    if not dem or dem == "active":
        if chunk.dem_path is None or not Path(chunk.dem_path).exists():
            raise RuntimeError(t("Il chunk non ha un DEM.", "The chunk has no DEM."))
        return Path(chunk.dem_path), t("DEM attivo", "active DEM")
    for e in versions.versions(chunk, "dem"):
        if e["id"] == dem:
            return versions.version_file(chunk, "dem", dem), e["name"]
    raise KeyError(f"no version {dem} of the DEM")


def dem_choices(chunk) -> list[tuple[str, str]]:
    """``[(key, name)]`` of the DEMs of the chunk: the active one, then the kept versions."""
    from pyarchinit_photogrammetry.core import versions

    out = [("active", t("il DEM attivo", "the active DEM"))] if chunk.dem_path is not None else []
    return out + [(e["id"], e["name"]) for e in versions.versions(chunk, "dem")]


@runtime.bounded
def contours(chunk, interval: float, base: float = 0.0, dem: str | None = None, bands: bool = True,
             lines: bool = True, name: str | None = None, progress=None) -> dict:
    """Elevation bands (``fasce_altimetriche``: ``quota_min``, ``quota_max``) and contour lines (``curve_di_livello``:
    ``quota``) every ``interval`` metres from ``base``, of the active DEM or of the kept version ``dem``, in a new
    GeoPackage of the chunk. Returns the product (:mod:`.products`)."""
    terrio = environment.load(CONTOURS_SINCE, t("Le fasce altimetriche", "The elevation bands"))
    progress = as_progress(progress)
    interval = float(interval)
    if not interval > 0:
        raise ValueError("the interval must be above 0")
    if not (bands or lines):
        raise ValueError("choose the bands, the lines or both")
    path, dem_name = _dem(chunk, dem)
    info = terrio.open_raster(str(path), lazy=True)
    progress(0.05, t("Quote di {0}", "Heights of {0}").format(dem_name))
    try:
        import rasterio

        with rasterio.open(path) as src:  # the range from the overview: no need to read the whole DEM
            factor = max(1, int(max(src.width, src.height) // 1024))
            z = src.read(1, out_shape=(max(1, src.height // factor), max(1, src.width // factor)), masked=True)
            lo, hi = (float(z.min()), float(z.max())) if z.count() else (0.0, 0.0)
        if (hi - lo) / interval > MAX_LEVELS:
            raise ValueError(t("Con {0:g} m il DEM (dislivello {1:.1f} m) darebbe {2} livelli: scegli un'equidistanza "
                               "piu' grande.",
                               "With {0:g} m the DEM ({1:.1f} m of relief) would give {2} levels: choose a larger "
                               "interval.").format(interval, hi - lo, int((hi - lo) / interval)))
    except ImportError:
        pass
    common = {"interval": interval, "offset": float(base)}
    written, meta = [], []
    if bands:
        progress(0.15, t("Fasce altimetriche ogni {0:g} m", "Elevation bands every {0:g} m").format(interval))
        written.append(terrio.contour(str(path), polygons=True, min_field_name="quota_min",
                                      max_field_name="quota_max", layer_name=BANDS, **common))
        meta.append({"table": BANDS, "geometry": "MULTIPOLYGON", "label": t("fasce", "bands"), "field": "quota_min"})
    if lines:
        progress(0.55, t("Curve di livello ogni {0:g} m", "Contour lines every {0:g} m").format(interval))
        written.append(terrio.contour(str(path), field_name="quota", layer_name=LINES, **common))
        meta.append({"table": LINES, "geometry": "LINESTRING", "label": t("curve", "lines"), "field": "quota"})
    progress(0.9, t("Scrittura del GeoPackage", "Writing the GeoPackage"))
    pid = products.new_id("contours")
    out = products.folder(chunk, "contours") / f"{pid}.gpkg"
    progress.check()  # terrio's contours run to their end: Annulla is heard between them
    try:
        terrio.write_vector(written if len(written) > 1 else written[0], str(out))
    except BaseException:  # a GeoPackage written in part is no product
        out.unlink(missing_ok=True)
        raise
    counts = {}
    for layer in written:
        counts[layer.name] = int(len(layer.to_wkb()))
    del info
    label = name or t("Curve {0:g} m - {1}", "Contours {0:g} m - {1}").format(interval, dem_name)
    entry = products.add(chunk, "contours", label, file=out, layers=meta, pid=pid,
                         params={"interval": interval, "base": float(base), "dem": dem or "active", "dem_name": dem_name,
                                 "bands": bool(bands), "lines": bool(lines), "features": counts,
                                 "terrio": str(terrio.__version__)})
    progress(1.0, t("{0}: {1}", "{0}: {1}").format(label, ", ".join(f"{k} {num(v)}" for k, v in counts.items())))
    return entry


def _layers(terrio, vector, layers=None) -> list:
    """The layers of a vector file or URL (``layers``: only these, by name)."""
    with runtime.vector_read(terrio, vector):
        data = terrio.open_vector(str(vector), layers=list(layers) if layers else None)
    return list(data.layers)


def to_chunk_crs(terrio, layer, chunk, what: str = ""):
    """``layer`` in the reference system of the chunk: as it is when it is already there, else reprojected after
    its extent went by the best transformation (:func:`transforms.check_best`); a layer without a system is taken to
    be in the chunk's."""
    from .clouds import _same_crs

    crs = layer.crs
    if not crs or _same_crs(str(crs), str(chunk.crs)):
        return layer
    bounds = layer.bounds
    if bounds is not None and all(np.isfinite(bounds)):
        transforms.check_best(terrio, bounds, str(crs), str(chunk.crs), what)
    return layer.to_crs(str(chunk.crs))


@runtime.bounded
def burn(chunk, vector, attribute: str | None = None, value: float | None = None, add: bool = False,
         where: str | None = None, layers=None, all_touched: bool = False, dem: str | None = None,
         name: str | None = None, activate: bool = False, progress=None) -> dict:
    """The features of ``vector`` (a file or URL; ``layers``: only these; ``where``: an OGR SQL filter) burned into
    a copy of the active DEM or of the kept version ``dem``: the values of ``attribute`` or the constant ``value``
    in place of the heights, or added to them (``add``). ``all_touched``: every cell a line or polygon touches, not
    only those whose centre it covers. The copy is a new version of the DEM, named ``name`` (made the active one with
    ``activate``). Returns ``{"version", "name", "path", "cells", "product"}`` - ``cells`` the cells changed."""
    from pyarchinit_photogrammetry.core import crs as crs_mod

    from . import rasters

    terrio = environment.load(BURN_SINCE, t("I vettori nel DEM", "Vectors into the DEM"))
    progress = as_progress(progress)
    if value is None and not attribute:
        raise ValueError(t("Indica un attributo o un valore da bruciare.", "Give an attribute or a value to burn."))
    if crs_mod.is_local(chunk.crs):
        raise RuntimeError("the chunk needs a reference system (align it with GPS or markers first)")
    path, dem_name = _dem(chunk, dem)
    progress(0.05, t("Lettura di {0}", "Reading {0}").format(Path(str(vector)).name))
    found = _layers(terrio, vector, layers)
    if not found:
        raise ValueError(f"{Path(str(vector)).name}: no layer")
    what = t("Il layer {0}", "The layer {0}")
    found = [to_chunk_crs(terrio, layer, chunk, what.format(layer.name)) for layer in found]
    background = terrio.open_raster(str(path))
    before = np.asarray(background.read(1))
    nodata = background.nodata
    kw = {"add": bool(add), "all_touched": bool(all_touched)}
    if attribute:
        kw["attribute"] = attribute
    else:
        kw["burn"] = float(value)
    if where:
        kw["where"] = where
    result = background
    for i, layer in enumerate(found):
        progress(0.15 + 0.6 * i / len(found), t("Layer {0}", "Layer {0}").format(layer.name))
        result = terrio.rasterize(layer, background=result, **kw)
    after = np.asarray(result.read(1)).astype(before.dtype, copy=True)
    empty = np.isnan(before) if nodata is None or np.isnan(nodata) else (before == nodata) | np.isnan(before)
    after[empty] = before[empty]  # no height is made up where the DEM has none
    changed = ~empty & ~np.isclose(after, before, rtol=0.0, atol=1e-9, equal_nan=True)
    progress(0.85, t("Scrittura della versione", "Writing the version"))
    out_raster = terrio.Raster.from_array(after, tuple(background.transform), crs=background.crs_wkt or chunk.crs,
                                          nodata=nodata)
    vid, out = rasters.version_path(chunk, "dem")
    rasters.write_version(out_raster, out)
    source = Path(str(vector)).name or str(vector)
    label = name or t("{0} in {1}", "{0} into {1}").format(source, dem_name)
    params = {"source": str(vector), "attribute": attribute or "", "value": value, "add": bool(add),
              "where": where or "", "layers": list(layers or []), "all_touched": bool(all_touched),
              "dem": dem or "active", "cells": int(changed.sum()), "terrio": str(terrio.__version__)}
    rasters.record_version(chunk, "dem", vid, out, label, params)
    entry = products.add(chunk, "dem_version", label, version=vid, params={**params, "source": source})
    if activate:
        from pyarchinit_photogrammetry.core import versions

        versions.activate(chunk, "dem", vid)
    progress(1.0, t("{0} celle cambiate", "{0} cells changed").format(num(int(changed.sum()))))
    return {"version": vid, "name": label[:100], "path": out, "cells": int(changed.sum()), "product": entry}

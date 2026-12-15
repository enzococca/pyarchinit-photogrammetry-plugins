"""Vector layers of the web - or of a file - read over the survey only, kept as a GeoPackage of the chunk.

terrio reads a layer within a rectangle without reading the rest (``open_vector(..., bbox=...)``, terrio 0.11 and
0.14): a GeoPackage through its R-tree, a FlatGeobuf through its spatial index, a GeoParquet file through its
bounding-box columns, a shapefile at a URL through its ``.qix``; on the web by HTTP range requests, so that only the
index and the features over the survey travel (a regional or national layer of millions of features included).
Other formats, and files without an index, are read whole and then filtered.

The rectangle is the survey (its DEM, orthomosaic, dense cloud or aligned photos) plus a margin, taken into the
system of the layer by the best transformation; the features found come into the system of the chunk the same way
and go into ``<chunk data>/terrio/vectors/<id>.gpkg``, a product of the pane and of the QGIS project. The PROJ
network is not switched on for this: a transformation whose grid is missing is refused, as everywhere in the plugin.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
from pyarchinit_photogrammetry.core.progress import as_progress

from . import environment, products, runtime, transforms
from .texts import num, t

VECTOR_FILTER = ("Layer vettoriali (*.gpkg *.fgb *.parquet *.geoparquet *.shp *.geojson *.json);;Tutti i file (*)")
SINCE = (0, 11)  # open_vector(..., bbox=...)


def _crs(layer_info: dict) -> str:
    crs = layer_info.get("crs") or {}
    if isinstance(crs, str):
        return crs
    if crs.get("epsg"):
        return f"EPSG:{int(crs['epsg'])}"
    return str(crs.get("wkt") or "")


NOWHERE = (1e30, 1e30, 1e30, 1e30)  # a rectangle no feature lies in: the layers' names and systems, no feature


def probe(terrio, source: str, layers=None) -> list[dict]:
    """``[{"name", "crs"}]`` of the layers of ``source``, read as cheaply as the format allows: opened over a
    rectangle where nothing lies, so that a FlatGeobuf or a GeoPackage on the web sends its header and the top of its
    index only (``terrio.info`` reads a remote FlatGeobuf whole to count its features). Formats that cannot be read
    so are asked through ``info``."""
    try:
        data = terrio.open_vector(source, layers=list(layers) if layers else None, bbox=NOWHERE)
        return [{"name": lay.name, "crs": str(lay.crs or "")} for lay in data.layers]
    except MemoryError:
        raise
    except Exception:  # a format without a reader by rectangle: its summary
        info = terrio.info(source)
        if info.get("type") not in (None, "vector"):
            raise ValueError(f"{Path(source).name}: not a vector dataset") from None
        return [{"name": lay.get("name"), "crs": _crs(lay)} for lay in info.get("layers", [])]


def bbox_in(terrio, chunk, crs: str, margin: float) -> tuple[float, float, float, float]:
    """The survey plus ``margin`` metres as a rectangle of ``crs`` (corners and middles of the sides taken there by
    the best transformation)."""
    from .clouds import _same_crs
    from .rasters import survey_bounds

    x0, y0, x1, y1 = survey_bounds(chunk)
    m = float(margin)
    x0, y0, x1, y1 = x0 - m, y0 - m, x1 + m, y1 + m
    if not crs or _same_crs(str(crs), str(chunk.crs)):
        return x0, y0, x1, y1
    xs = np.array([x0, x1, x0, x1, (x0 + x1) / 2, (x0 + x1) / 2, x0, x1])
    ys = np.array([y0, y0, y1, y1, y0, y1, (y0 + y1) / 2, (y0 + y1) / 2])
    tx, ty = transforms.transform_points(terrio, xs, ys, str(chunk.crs), str(crs),
                                         what=t("L'area del rilievo", "The area of the survey"))[:2]
    return float(np.min(tx)), float(np.min(ty)), float(np.max(tx)), float(np.max(ty))


def _table(name: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9_]+", "_", str(name).lower()).strip("_") or "layer"
    if base[0].isdigit():
        base = "l_" + base
    out, i = base[:50], 2
    while out in taken:
        out, i = f"{base[:46]}_{i}", i + 1
    taken.add(out)
    return out


def _geometry_type(layer) -> str:
    kind = str(layer.geometry_type or "").upper()
    if kind and kind != "UNKNOWN":
        return kind
    data = layer.to_geojson()
    data = json.loads(data) if isinstance(data, (str, bytes)) else data
    kinds = {str((f.get("geometry") or {}).get("type", "")).upper() for f in data.get("features", [])} - {""}
    return kinds.pop() if len(kinds) == 1 else "GEOMETRY"


@runtime.bounded
def web_layer(chunk, source: str, margin: float = 20.0, layers=None, name: str | None = None, progress=None) -> dict:
    """The features of ``source`` (a URL - https, s3, gs, az - or a file: GeoPackage, FlatGeobuf, GeoParquet,
    shapefile, GeoJSON) over the survey plus ``margin`` metres, in the system of the chunk, as a GeoPackage of the
    chunk (``layers``: only these, by name). Returns the product (:mod:`.products`)."""
    from pyarchinit_photogrammetry.core import crs as crs_mod

    from .surfaces import to_chunk_crs

    terrio = environment.load(SINCE, t("I layer vettoriali dal web", "Vector layers from the web"))
    progress = as_progress(progress)
    if crs_mod.is_local(chunk.crs):
        raise RuntimeError("the chunk needs a reference system (align it with GPS or markers first)")
    source = str(source).strip()
    if not source:
        raise ValueError("give a URL or a file")
    label = Path(source.split("?")[0]).name or source
    progress(0.05, t("Struttura di {0}", "Structure of {0}").format(label))
    wanted = [str(v) for v in layers] if layers else None
    found = [lay for lay in probe(terrio, source, wanted) if wanted is None or lay.get("name") in wanted]
    if not found:
        raise ValueError(f"{label}: no layer" + (f" named {', '.join(wanted)}" if wanted else ""))
    out_layers, meta, taken, counts = [], [], set(), {}
    for i, lay in enumerate(found):
        crs = _crs(lay)
        box = bbox_in(terrio, chunk, crs, margin)
        progress(0.1 + 0.7 * i / len(found), t("{0}: gli oggetti sul rilievo", "{0}: the features over the survey")
                 .format(lay.get("name", label)))
        data = terrio.open_vector(source, layers=[lay["name"]] if lay.get("name") else None, bbox=box)
        for layer in data.layers:
            count = len(layer.to_wkb())
            if not count:
                continue
            layer = to_chunk_crs(terrio, layer, chunk, t("Il layer {0}", "The layer {0}").format(layer.name))
            table = _table(layer.name or label, taken)
            out_layers.append((table, layer))
            counts[table] = count
            meta.append({"table": table, "geometry": _geometry_type(layer), "label": layer.name or table})
    if not out_layers:
        raise ValueError(t("{0}: nessun oggetto sul rilievo (con {1:g} m di margine)",
                           "{0}: no feature over the survey (with a margin of {1:g} m)").format(label, float(margin)))
    progress(0.85, t("Scrittura del GeoPackage", "Writing the GeoPackage"))
    pid = products.new_id("vector")
    out = products.folder(chunk, "vectors") / f"{pid}.gpkg"
    for k, (table, layer) in enumerate(out_layers):
        if layer.name != table:  # the name of the table: the layer again, by its GeoJSON
            data = layer.to_geojson()
            layer = terrio.Layer.from_geojson(data if isinstance(data, str) else json.dumps(data), name=table,
                                              crs=str(chunk.crs))
        terrio.write_vector(layer, str(out), append=k > 0)
    total = sum(counts.values())
    entry = products.add(chunk, "vector", name or label, file=out, layers=meta, pid=pid,
                         params={"source": source, "margin": float(margin),
                                 "layers": wanted or [], "features": total, "by_layer": counts,
                                 "terrio": str(terrio.__version__)})
    progress(1.0, t("{0} oggetti da {1}", "{0} features from {1}").format(num(total), label))
    return entry

"""Vector layers of the web - or of a file - read over the survey only, kept as a GeoPackage of the chunk.

terrio reads a layer within a rectangle without reading the rest (``open_vector(..., bbox=...)``, terrio 0.11 and
0.14): a GeoPackage through its R-tree, a FlatGeobuf through its spatial index, a GeoParquet file through its
bounding-box columns, a shapefile at a URL through its ``.qix``; on the web by HTTP range requests, so that only the
index and the features over the survey travel (a regional or national layer of millions of features included).
Other formats on a web server (GeoJSON, a FlatGeobuf without its index, a shapefile without a ``.qix``) are
downloaded whole, once - and only after their size was asked (:func:`whole_download`): above :data:`WHOLE_LIMIT`
the step asks before (:class:`TooLarge`) - into a temporary folder that goes after the step; on s3, gs and az they
are left to terrio.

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

WHOLE_LIMIT = 50 * 2 ** 20  # bytes of a layer without an index downloaded without asking
INDEXED = (".gpkg", ".parquet", ".geoparquet")  # read by ranges whatever they hold
TIMEOUT = 20.0


class TooLarge(ValueError):
    """A layer without a spatial index on the web, larger than the limit (or of unknown size): ``size`` bytes (-1
    unknown) would be downloaded whole."""

    def __init__(self, source: str, size: int):
        self.source, self.size = source, int(size)
        what = t("di dimensione sconosciuta", "of unknown size") if size < 0 else f"{size / 2 ** 20:.1f} MB"
        super().__init__(t("{0} non ha un indice spaziale: andrebbe scaricato intero ({1}).",
                           "{0} has no spatial index: it would be downloaded whole ({1}).").format(source, what))


def _http(source: str) -> bool:
    return str(source).lower().startswith(("http://", "https://"))


def _request(url: str, method: str = "GET", first: int | None = None):
    import urllib.request

    req = urllib.request.Request(url, method=method, headers={"User-Agent": "ppg-terrio"})
    if first is not None:
        req.add_header("Range", f"bytes=0-{int(first) - 1}")
    return urllib.request.urlopen(req, timeout=TIMEOUT)  # noqa: S310 - http(s) only, checked by the callers


def _size(url: str) -> int:
    """The bytes of ``url`` by a HEAD request: -1 when the server does not say, None when it is not there."""
    import urllib.error

    try:
        with _request(url, "HEAD") as r:
            n = r.headers.get("Content-Length")
            return int(n) if n is not None and str(n).isdigit() else -1
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        return -1


def _flatgeobuf_indexed(url: str) -> bool:
    """Whether the FlatGeobuf at ``url`` has its spatial index: the ``index_node_size`` of its header (field 9 of the
    flatbuffer table, 16 when absent, 0 without an index), read with one range request."""
    import struct

    try:
        with _request(url, first=4096) as r:
            head = r.read(4096)
        if head[:3] != b"fgb" or len(head) < 12:
            return False
        size = struct.unpack_from("<I", head, 8)[0]
        if 12 + size > len(head):
            with _request(url, first=12 + size) as r:
                head = r.read(12 + size)
        buf = head[12:12 + size]
        table = struct.unpack_from("<I", buf, 0)[0]
        vtable = table - struct.unpack_from("<i", buf, table)[0]
        vsize = struct.unpack_from("<H", buf, vtable)[0]
        slot = 4 + 2 * 9
        if slot + 2 > vsize:
            return True
        offset = struct.unpack_from("<H", buf, vtable + slot)[0]
        return offset == 0 or struct.unpack_from("<H", buf, table + offset)[0] > 0
    except Exception:  # noqa: BLE001 - unreadable header: as a file without an index, asked for
        return False


SIDECARS = (".shx", ".dbf", ".prj", ".cpg")


def whole_download(source: str) -> int | None:
    """The bytes that reading ``source`` would download whole - a layer on a web server without a spatial index
    (-1 when the server does not say) - or None: read by ranges, or not on a web server."""
    source = str(source)
    if not _http(source):
        return None
    path = source.split("?")[0].lower()
    if path.endswith(INDEXED):
        return None
    if path.endswith(".fgb") and _flatgeobuf_indexed(source):
        return None
    if path.endswith(".shp"):
        qix = _size(source[:-4] + ".qix")
        if qix is not None and qix >= 0:
            return None
        sizes = [_size(source[:-4] + ext) for ext in (".shp", ".shx", ".dbf")]
        return -1 if any(v is None or v < 0 for v in sizes) else int(sum(sizes))
    n = _size(source)
    return -1 if n is None else n


def _fetch(url: str, folder: Path, limit: int | None) -> Path:
    """``url`` (with the files of a shapefile beside it) downloaded once into ``folder``; more than ``limit`` bytes
    stop it (:class:`TooLarge`)."""
    import urllib.error

    name = Path(url.split("?")[0]).name or "layer"
    urls = [(url, name)]
    if name.lower().endswith(".shp"):
        urls += [(url[:-4] + ext, name[:-4] + ext) for ext in SIDECARS]
    total = 0
    for k, (u, n) in enumerate(urls):
        try:
            with _request(u) as r, open(folder / n, "wb") as f:
                while True:
                    block = r.read(1 << 20)
                    if not block:
                        break
                    total += len(block)
                    if limit is not None and total > limit:
                        raise TooLarge(url, -1)
                    f.write(block)
        except urllib.error.HTTPError:
            if k == 0 or u.lower().endswith((".shx", ".dbf")):
                raise
            (folder / n).unlink(missing_ok=True)
    return folder / name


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
        with runtime.vector_read(terrio, source):
            data = terrio.open_vector(source, layers=list(layers) if layers else None, bbox=NOWHERE)
        return [{"name": lay.name, "crs": str(lay.crs or "")} for lay in data.layers]
    except MemoryError:
        raise
    except Exception:  # a format without a reader by rectangle: its summary
        with runtime.vector_read(terrio, source):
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
def web_layer(chunk, source: str, margin: float = 20.0, layers=None, name: str | None = None, progress=None,
              allow_whole: bool = False, whole_limit: int = WHOLE_LIMIT) -> dict:
    """The features of ``source`` (a URL - https, s3, gs, az - or a file: GeoPackage, FlatGeobuf, GeoParquet,
    shapefile, GeoJSON) over the survey plus ``margin`` metres, in the system of the chunk, as a GeoPackage of the
    chunk (``layers``: only these, by name). A layer on a web server without a spatial index is downloaded once into
    a temporary folder: above ``whole_limit`` bytes, or of unknown size, only with ``allow_whole``
    (:class:`TooLarge` otherwise). Returns the product (:mod:`.products`)."""
    import shutil
    import tempfile

    from pyarchinit_photogrammetry.core import crs as crs_mod

    terrio = environment.load(SINCE, t("I layer vettoriali dal web", "Vector layers from the web"))
    progress = as_progress(progress)
    if crs_mod.is_local(chunk.crs):
        raise RuntimeError("the chunk needs a reference system (align it with GPS or markers first)")
    source = str(source).strip()
    if not source:
        raise ValueError("give a URL or a file")
    label = Path(source.split("?")[0]).name or source
    whole = whole_download(source)
    if whole is not None and not allow_whole and (whole < 0 or whole > whole_limit):
        raise TooLarge(label, whole)
    temp = None
    try:
        if whole is not None:
            progress(0.02, t("Scaricamento di {0} (senza indice spaziale)", "Downloading {0} (no spatial index)")
                     .format(label))
            temp = Path(tempfile.mkdtemp(prefix="download_", dir=str(products.folder(chunk, "vectors"))))
            reading = str(_fetch(source, temp, None if allow_whole else whole_limit))
        else:
            reading = source
        return _web_layer(terrio, chunk, source, reading, label, margin, layers, name, progress)
    finally:
        if temp is not None:
            shutil.rmtree(temp, ignore_errors=True)


def _web_layer(terrio, chunk, source, reading, label, margin, layers, name, progress) -> dict:
    from .surfaces import to_chunk_crs

    progress(0.05, t("Struttura di {0}", "Structure of {0}").format(label))
    wanted = [str(v) for v in layers] if layers else None
    found = [lay for lay in probe(terrio, reading, wanted) if wanted is None or lay.get("name") in wanted]
    if not found:
        raise ValueError(f"{label}: no layer" + (f" named {', '.join(wanted)}" if wanted else ""))
    out_layers, meta, taken, counts = [], [], set(), {}
    for i, lay in enumerate(found):
        crs = _crs(lay)
        box = bbox_in(terrio, chunk, crs, margin)
        progress(0.1 + 0.7 * i / len(found), t("{0}: gli oggetti sul rilievo", "{0}: the features over the survey")
                 .format(lay.get("name", label)))
        with runtime.vector_read(terrio, reading):
            data = terrio.open_vector(reading, layers=[lay["name"]] if lay.get("name") else None, bbox=box)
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
    try:
        for k, (table, layer) in enumerate(out_layers):
            if layer.name != table:  # the name of the table: the layer again, by its GeoJSON
                data = layer.to_geojson()
                layer = terrio.Layer.from_geojson(data if isinstance(data, str) else json.dumps(data), name=table,
                                                  crs=str(chunk.crs))
            terrio.write_vector(layer, str(out), append=k > 0)
    except BaseException:  # a GeoPackage written in part is no product
        out.unlink(missing_ok=True)
        raise
    total = sum(counts.values())
    entry = products.add(chunk, "vector", name or label, file=out, layers=meta, pid=pid,
                         params={"source": source, "margin": float(margin),
                                 "layers": wanted or [], "features": total, "by_layer": counts,
                                 "terrio": str(terrio.__version__)})
    progress(1.0, t("{0} oggetti da {1}", "{0} features from {1}").format(num(total), label))
    return entry

"""The products of the plugin in a chunk: what its steps of 0.4.0 make, listed in ``chunk.meta["terrio_products"]``
for the *terrio* pane, the workspace (*Area di lavoro*) and the QGIS project of the program.

An entry is ``{"id", "kind", "name", "created", "params"}`` and, by its kind:

* ``contours`` - elevation bands and contour lines of a DEM, a GeoPackage (``file``, relative to the chunk folder)
  with its ``layers`` (``[{"table", "geometry", "label"}]``);
* ``vector`` - a vector layer of the web read over the survey, a GeoPackage with its ``layers``;
* ``vpc`` - a virtual point cloud, the ``.vpc`` index (``file``) of the tiles it was built from;
* ``dem_version`` - a version of the DEM the plugin made (vector layers burned into it), by its ``version`` id: it
  lives among the program's versions (menu *Versioni*); when it is made active or deleted there it leaves the list.

The files of the plugin are under ``<chunk data>/terrio/``; removing a product removes its file (and the version of
a ``dem_version``).
"""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from .texts import t

KEY = "terrio_products"
FOLDER = "terrio"
COLOURS = {"MULTIPOLYGON": "#c2a35a", "POLYGON": "#c2a35a", "LINESTRING": "#8d5524", "MULTILINESTRING": "#8d5524",
           "POINT": "#1f78b4", "MULTIPOINT": "#1f78b4"}


def kind_label(kind: str) -> str:
    return t(*{"contours": ("Curve e fasce altimetriche", "Contours and elevation bands"),
               "vector": ("Layer vettoriale dal web", "Vector layer from the web"),
               "vpc": ("Nuvola virtuale", "Virtual point cloud"),
               "dem_version": ("DEM con vettori", "DEM with vectors")}.get(kind, (kind, kind)))


def folder(chunk, sub: str) -> Path:
    """``<chunk data>/terrio/<sub>``, made when missing."""
    out = Path(chunk.data_dir) / FOLDER / sub
    out.mkdir(parents=True, exist_ok=True)
    return out


def new_id(kind: str) -> str:
    return f"{kind}-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"


def _version_exists(chunk, vid: str) -> bool:
    from pyarchinit_photogrammetry.core import versions

    return any(e["id"] == vid for e in versions.versions(chunk, "dem"))


def products(chunk) -> list[dict]:
    """The products of the plugin in ``chunk``, oldest first; a ``dem_version`` made active or deleted in the menu
    *Versioni* is no longer one (and is forgotten)."""
    entries = list(chunk.meta.get(KEY) or [])
    kept = [e for e in entries if e.get("kind") != "dem_version" or _version_exists(chunk, e.get("version", ""))]
    if len(kept) != len(entries):
        chunk.meta[KEY] = kept
    return kept


def add(chunk, kind: str, name: str, file=None, params: dict | None = None, layers: list | None = None,
        version: str | None = None, pid: str | None = None) -> dict:
    entry = {"id": pid or new_id(kind), "kind": kind, "name": str(name)[:100],
             "created": datetime.now().isoformat(timespec="seconds"), "params": dict(params or {})}
    if file is not None:
        entry["file"] = Path(file).relative_to(chunk.data_dir).as_posix()
    if layers is not None:
        entry["layers"] = list(layers)
    if version is not None:
        entry["version"] = version
    chunk.meta.setdefault(KEY, []).append(entry)
    return entry


def get(chunk, pid: str) -> dict:
    for e in products(chunk):
        if e["id"] == pid:
            return e
    raise KeyError(f"no product {pid} of terrio in {chunk.label}")


def path(chunk, entry: dict) -> Path | None:
    """The file of a product: its GeoPackage or ``.vpc``, the GeoTIFF of a ``dem_version``; None when gone."""
    if entry.get("kind") == "dem_version":
        from pyarchinit_photogrammetry.core import versions

        try:
            return versions.version_file(chunk, "dem", entry["version"])
        except KeyError:
            return None
    file = entry.get("file")
    return None if not file else Path(chunk.data_dir) / file


def remove(chunk, pid: str) -> dict:
    """A product out of the list, its file deleted (the version of a ``dem_version`` too)."""
    entry = get(chunk, pid)
    if entry["kind"] == "dem_version":
        from pyarchinit_photogrammetry.core import versions

        if _version_exists(chunk, entry["version"]):
            versions.delete(chunk, "dem", entry["version"])
    else:
        p = path(chunk, entry)
        root = (Path(chunk.data_dir) / FOLDER).resolve()
        if p is not None and p.exists() and root in p.resolve().parents:  # only the plugin's own files
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
            for side in entry.get("files", []):
                (Path(chunk.data_dir) / side).unlink(missing_ok=True)
    chunk.meta[KEY] = [e for e in products(chunk) if e["id"] != pid]
    return entry


def describe(entry: dict) -> str:
    """One line on a product, in the language of the program."""
    p = entry.get("params") or {}
    kind = entry.get("kind")
    if kind == "contours":
        what = [t("fasce", "bands")] if p.get("bands", True) else []
        what += [t("curve", "lines")] if p.get("lines", True) else []
        return t("{0} ogni {1:g} m, {2}", "{0} every {1:g} m, {2}").format(" + ".join(what), p.get("interval", 0),
                                                                          p.get("dem_name") or "DEM")
    if kind == "vector":
        source = str(p.get("source", ""))
        name = source if "://" in source else Path(source).name
        return t("{0} oggetti da {1}", "{0} features from {1}").format(p.get("features", 0), name)
    if kind == "vpc":
        return t("{0} tasselli, {1} punti", "{0} tiles, {1} points").format(p.get("tiles", 0), p.get("points", 0))
    if kind == "dem_version":
        return t("{0} celle cambiate da {1}", "{0} cells changed by {1}").format(p.get("cells", 0),
                                                                               Path(str(p.get("source", ""))).name)
    return ""


def qgis_entries(chunk) -> tuple[list[dict], list[dict]]:
    """The products for the QGIS project of the program: the layers of the GeoPackages (bands, contours, web layers)
    and the versions of the DEM the plugin made (hidden at first)."""
    rasters, vectors = [], []
    for e in products(chunk):
        p = path(chunk, e)
        if p is None or not p.exists():
            continue
        if e["kind"] == "dem_version":
            rasters.append({"name": f"terrio: {e['name']}", "path": str(p), "hidden": True})
            continue
        for layer in e.get("layers") or []:
            geometry = str(layer.get("geometry", "")).upper()
            entry = {"name": f"terrio: {e['name']} - {layer.get('label') or layer['table']}", "path": str(p),
                     "table": layer["table"], "geometry": geometry, "color": COLOURS.get(geometry, "#ff7f00")}
            if layer.get("field"):
                entry["label"] = layer["field"]
            vectors.append(entry)
    return rasters, vectors

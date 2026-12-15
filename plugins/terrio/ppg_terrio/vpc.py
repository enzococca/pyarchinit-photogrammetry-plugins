"""Virtual point clouds: many LAS, LAZ or COPC tiles - a lidar delivered in tiles, the surveys of several years -
indexed in one ``.vpc`` file and opened as one cloud.

A ``.vpc`` (the virtual point cloud of QGIS and PDAL) is a STAC collection of the tiles: for each its file, its
number of points, its extent and its reference system. terrio 0.14 builds it (``terrio vpc build``; the command of
terrio's own wheel, run in this process, so that the packaged application needs no Python of its own); the tiles
must share a reference system. The plugin reads it (:func:`read_index`) and brings in only the tiles over the area
asked for, each read within that area (:func:`read`), as the dense cloud of a chunk (:func:`clouds.import_cloud`):
every point keeps the number of its tile as the dimension ``tile`` of the cloud, so that the tiles - or the years -
can be shown apart in the 3D view (*Valori dei punti nella vista 3D*), told apart in an export, or compared.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from pyarchinit_photogrammetry.core.progress import as_progress

from . import environment, runtime
from .texts import num, t

SINCE = (0, 14)  # terrio vpc build
SUFFIX = ".vpc"
CLOUD_TILES = (".las", ".laz")


def _feature() -> str:
    return t("La nuvola virtuale", "The virtual point cloud")


def _cli(terrio, args: list[str]) -> int:
    """terrio's command line, run in this process by its extension module (``python -m terrio`` does the same)."""
    try:
        from terrio._terrio import cli_main
    except ImportError as exc:  # a terrio without its command in the module
        raise environment.TerrioTooOld(f"terrio {terrio.__version__} has no command line in its module: "
                                       f"pip install -U '{environment.requirement(SINCE)}'") from exc
    return int(cli_main(["terrio", *args], [sys.executable, "-m", "terrio"]))


def _inputs(sources) -> list[str]:
    """The tiles of ``sources`` (files, folders of LAS and LAZ files, EPT datasets), as terrio takes them."""
    out = []
    for s in sources:
        text = str(s).strip()
        if not text:
            continue
        out.append(text)
    if not out:
        raise ValueError(t("Scegli dei tasselli (file o cartelle).", "Choose some tiles (files or folders)."))
    return out


def build(sources, out, progress=None) -> Path:
    """The ``.vpc`` index ``out`` of the tiles ``sources`` (LAS, LAZ or COPC files, EPT datasets, folders of LAS and
    LAZ files); tiles of different reference systems are refused."""
    terrio = environment.load(SINCE, _feature())
    progress = as_progress(progress)
    out = Path(out)
    if out.suffix.lower() != SUFFIX:
        out = out.with_suffix(SUFFIX)
    out.parent.mkdir(parents=True, exist_ok=True)
    inputs = _inputs(sources)
    progress(0.05, t("Indice di {0} sorgenti", "Index of {0} sources").format(len(inputs)))
    out.unlink(missing_ok=True)
    code = _cli(terrio, ["vpc", "build", "--threads", str(runtime.threads()), "-o", str(out), *inputs])
    if code != 0 or not out.exists():
        out.unlink(missing_ok=True)
        raise RuntimeError(t("terrio non ha costruito la nuvola virtuale (codice {0}): i tasselli devono essere LAS, "
                             "LAZ o COPC nello stesso sistema di riferimento.",
                             "terrio did not build the virtual point cloud (code {0}): the tiles must be LAS, LAZ or "
                             "COPC in one reference system.").format(code))
    progress.check()  # terrio's build runs to its end: Annulla is heard here
    info = read_index(out)
    try:
        one_system(info)
    except ValueError as exc:
        out.unlink(missing_ok=True)
        raise RuntimeError(str(exc)) from None
    progress(1.0, t("{0} tasselli, {1} punti", "{0} tiles, {1} points").format(len(info["tiles"]), num(info["points"])))
    return out


def _crs(props: dict) -> str:
    if props.get("proj:epsg"):
        return f"EPSG:{int(props['proj:epsg'])}"
    pj = props.get("proj:projjson") or {}
    ident = pj.get("id") or {}
    if ident.get("authority") == "EPSG" and ident.get("code"):
        return f"EPSG:{int(ident['code'])}"
    return str(props.get("proj:wkt2") or (json.dumps(pj) if pj else ""))


def read_index(path) -> dict:
    """The tiles of a ``.vpc``: ``{"tiles": [{"name", "path", "points", "bounds" (x0, y0, x1, y1 in the tile's
    system), "crs"}], "points", "crs"}`` (``crs`` the tiles' system, "" when they have none or several)."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    tiles = []
    for f in data.get("features", []):
        props = f.get("properties") or {}
        href = str(((f.get("assets") or {}).get("data") or {}).get("href", ""))
        if not href:
            continue
        local = "://" not in href
        where = (path.parent / href).resolve() if local and not Path(href).is_absolute() else href
        box = props.get("proj:bbox") or f.get("bbox") or []
        bounds = (box[0], box[1], box[3], box[4]) if len(box) == 6 else tuple(box[:4]) if len(box) >= 4 else None
        tiles.append({"name": f.get("id") or Path(href).stem, "path": str(where), "points": int(props.get("pc:count", 0)),
                      "bounds": None if bounds is None else tuple(float(v) for v in bounds), "crs": _crs(props),
                      "datetime": props.get("datetime", "")})
    systems = {tile["crs"] for tile in tiles}
    return {"tiles": tiles, "points": int(sum(tile["points"] for tile in tiles)),
            "crs": systems.pop() if len(systems) == 1 else ""}


def one_system(info: dict) -> str:
    """The one reference system of the tiles of ``info`` (:func:`read_index`; "" when none of them has one), else a
    ``ValueError``: tiles of several systems, or some with a system and some without, cannot be one cloud - a
    ``.vpc`` made elsewhere (QGIS, PDAL) may hold them."""
    systems = {tile["crs"] for tile in info["tiles"]}
    known = systems - {""}
    if len(known) > 1:
        raise ValueError(t("I tasselli sono in {0} sistemi di riferimento diversi: una nuvola virtuale ne vuole uno "
                           "(riproietta prima i tasselli).",
                           "The tiles are in {0} different reference systems: a virtual cloud needs one (reproject "
                           "the tiles first).").format(len(known)))
    if known and "" in systems:
        n = sum(1 for tile in info["tiles"] if not tile["crs"])
        raise ValueError(t("{0} tasselli hanno un sistema di riferimento sconosciuto e gli altri {1}: non si possono "
                           "mettere insieme.",
                           "{0} tiles have an unknown reference system and the others {1}: they cannot go together.")
                         .format(n, next(iter(known))))
    return next(iter(known)) if known else ""


def _meets(a, b) -> bool:
    return a is None or b is None or not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


@runtime.bounded
def read(path, bounds=None, max_points: int | None = None, classes=None, progress=None):
    """The points of the tiles of the ``.vpc`` ``path`` (``bounds``: only within ``(x0, y0, x1, y1)`` of their
    system, the tiles outside it never opened; ``max_points``: about that many, shared by the tiles as their points;
    ``classes``: only these). Returns ``(xyz, rgb, classification, crs, tile, names)``: ``tile`` the number of the
    tile of each point in ``names`` (the files of the tiles, in the order of the index)."""
    from .clouds import _raw, _scale

    terrio = environment.load()
    progress = as_progress(progress)
    info = read_index(path)
    if not one_system(info) and info["tiles"]:
        progress(0.01, t("I tasselli non dicono il loro sistema di riferimento: la nuvola sara' locale, o nel sistema "
                         "dato.", "The tiles do not say their reference system: the cloud will be local, or in the "
                                  "system given."))
    tiles = info["tiles"]
    names = [tile["path"] for tile in tiles]
    wanted = [i for i, tile in enumerate(tiles) if _meets(tile["bounds"], tuple(bounds) if bounds else None)]
    total = max(1, sum(tiles[i]["points"] for i in wanted))
    parts = []
    for k, i in enumerate(wanted):
        tile = tiles[i]
        progress(0.02 + 0.9 * k / max(1, len(wanted)), t("Tassello {0} di {1}: {2}", "Tile {0} of {1}: {2}")
                 .format(k + 1, len(wanted), Path(tile["path"]).name))
        kw = {}
        if bounds:
            kw["bounds"] = tuple(float(v) for v in bounds)
        if classes:
            kw["classes"] = [int(c) for c in classes]
        if max_points:
            kw["max_points"] = max(1, int(round(int(max_points) * tile["points"] / total)))
        xyz, colours, intensity, cls = _raw(terrio.open_points(tile["path"]).read(**kw))
        if len(xyz):
            parts.append((i, xyz, colours, intensity, cls))
    if not parts:
        empty = np.zeros((0, 3))
        return empty, None, None, info["crs"] or None, np.zeros(0, np.int32), names
    xyz = np.vstack([p[1] for p in parts])
    tile = np.concatenate([np.full(len(p[1]), p[0], np.int32) for p in parts])
    rgb = None
    coloured = [p[2] for p in parts if p[2] is not None and p[2].size]
    bright = [p[3] for p in parts if p[3] is not None and p[3].size]
    if coloured:  # one scale for all the tiles: 16-bit colours when any tile has them
        sixteen = any(float(c.max()) > 255 for c in coloured)
        rgb = np.vstack([_scale(p[2], None, sixteen) if p[2] is not None else np.full((len(p[1]), 3), 150, np.uint8)
                         for p in parts])
    elif bright:  # one range of intensity for all the tiles
        span = (min(float(v.min()) for v in bright), max(float(v.max()) for v in bright))
        rgb = np.vstack([_scale(None, p[3], span=span) if p[3] is not None else np.full((len(p[1]), 3), 150, np.uint8)
                         for p in parts])
    cls = None
    if any(p[4] is not None for p in parts):
        cls = np.concatenate([p[4] if p[4] is not None else np.zeros(len(p[1]), np.uint8) for p in parts])
    progress(1.0, t("{0} punti da {1} tasselli", "{0} points from {1} tiles").format(num(len(xyz)), len(parts)))
    return xyz, rgb, cls, info["crs"] or None, tile, names

"""The anomaly map of a chunk: the evidence read from the register of the layers of the program
(``pyarchinit_photogrammetry.core.layers``, 2.2.0), the map computed by :mod:`.engine`, its files written in
``<chunk data>/anomalies/<run>/`` and recorded in ``chunk.meta["anomalies"]["runs"]``.

* the inputs: the records with ``role`` "evidence" (their ``evidence`` block), the masks (``role`` "mask": the cells
  over ``mask.above``, default 0.5, left out) and the validation points (``role`` "validation", a GeoJSON of points
  ``id, depth, outcome, first_depth``);
* the files: ``concordance.tif`` (float32, band 1 walls, band 2 ditches), ``count.tif`` (uint8, the agreeing
  sources per target), ``support.tif`` (uint8, the covering sources), ``sources.tif`` (uint16, a bit per group that
  agrees, per target; the bits in the run's ``groups``) and ``anomalies.gpkg`` (the polygons, table ``anomalies``);
* the concordance goes back into the register with ``role`` "derived" (never "evidence": the map never reads
  itself) and ``site.publish`` False: the web site never offers it; :func:`set_site_publish` - the explicit choice
  of the user, after the warning about illicit digging - turns both the polygons and the concordance on.
"""
from __future__ import annotations

import json
import logging
import shutil
import time
from pathlib import Path

import numpy as np

from . import engine
from .texts import t

log = logging.getLogger(__name__)

OWNER = "anomalies"
META = "anomalies"
FOLDER = "anomalies"
TABLE = "anomalies"
MASK_ABOVE = 0.5
FILES = ("concordance.tif", "count.tif", "support.tif", "sources.tif", "anomalies.gpkg")


def layers_module():
    """The register of the program, None before 2.2.0."""
    try:
        from pyarchinit_photogrammetry.core import layers
    except ImportError:
        return None
    return layers if hasattr(layers, "publish") and hasattr(layers, "list_layers") else None


def _layers():
    layers = layers_module()
    if layers is None:
        raise RuntimeError(t("Il programma non ha il registro dei livelli (serve la versione 2.2.0)",
                             "The program has no register of the layers (version 2.2.0 is needed)"))
    return layers


def _meta(chunk) -> dict:
    m = chunk.meta.get(META)
    if not isinstance(m, dict):
        m = {}
        chunk.meta[META] = m
    m.setdefault("runs", [])
    return m


# ------------------------------------------------------------------ the inputs
def records(chunk, role: str) -> list[dict]:
    """The records of the register of ``chunk`` with ``role`` (published only: the program's virtual records carry
    no role)."""
    return [r for r in _layers().list_layers(chunk, virtual=False) if r.get("role") == role]


# the program's own rasters offered as evidence (virtual records of the register, no role): source -> group
PROGRAM_SOURCES = {"thermal": "program:thermal", "multispectral": "program:multispectral"}


def program_evidence(chunk) -> list[dict]:
    """The program's thermal anomalies and multispectral indices (virtual records, no ``evidence`` block) with a
    default block: raw values (the background of their quantity taken away), sign 0 for both targets (|z|: any
    deviation), one group per source. Not the plain thermal orthophoto, the reflectance or the zonings."""
    out = []
    for r in _layers().list_layers(chunk, owner="program"):
        src = r.get("source")
        if src not in PROGRAM_SOURCES or r.get("kind") != "continuous" or r.get("role"):
            continue
        name = str(r["id"]).split(":", 1)[-1]
        if name in ("thermal", "reflectance") or name.endswith("_zone"):
            continue
        rec = dict(r)
        if not rec.get("evidence"):
            rec["evidence"] = {"quantity": name.lower(), "scale": "raw", "signs": {"wall": 0, "ditch": 0},
                               "group": PROGRAM_SOURCES[src]}
            rec["default_evidence"] = True
        out.append(rec)
    return out


def evidence_records(chunk, program: bool = False) -> list[dict]:
    """The evidence records of the register; ``program``: also the program's own rasters with a default evidence
    block (:func:`program_evidence`), offered but never taken unless chosen."""
    out = [r for r in records(chunk, "evidence") if r.get("kind") == "continuous"]
    return out + program_evidence(chunk) if program else out


def validation_records(chunk) -> list[dict]:
    return [r for r in records(chunk, "validation") if r.get("kind") == "points"]


def mask_records(chunk) -> list[dict]:
    return [r for r in records(chunk, "mask") if r.get("kind") in ("continuous", "categorical")]


def title(record: dict) -> str:
    from .texts import lang

    layers = layers_module()
    if layers is not None:
        return layers.title(record, lang())
    name = record.get("name")
    return str(name.get("it") if isinstance(name, dict) else name or record.get("id"))


def _read(chunk, record: dict):
    """``(values float32 NaN where none, transform, crs or "LOCAL")`` of the band of ``record``."""
    import warnings

    import rasterio
    from rasterio.errors import NotGeoreferencedWarning

    path = _layers().file_of(chunk, record)
    band = int(record.get("band") or 1)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rasterio.open(path) as src:
            v = src.read(band, masked=True).astype("float32").filled(np.nan)
            crs = src.crs.to_wkt() if src.crs else "LOCAL"
            return v, src.transform, crs


def _chunk_crs(chunk) -> str:
    crs = getattr(chunk, "crs", None)
    return "LOCAL" if engine.is_local(crs) else str(crs)


def group_of(record: dict) -> str:
    """The group of an evidence record: its own, else the owner and the family of the quantity."""
    ev = record.get("evidence") or {}
    if ev.get("group"):
        return str(ev["group"])
    quantity = str(ev.get("quantity") or "")
    family = quantity.split("_")[0] if quantity else str(record.get("id"))
    return f"{record.get('owner') or 'program'}:{family}"


def source_of(chunk, record: dict, overrides: dict | None = None) -> engine.Source:
    """The :class:`engine.Source` of an evidence record (the user's ``overrides``: threshold, weight, tolerance_m,
    signs, reliability). A file without a system, or a chunk in a local frame, makes a ``LOCAL`` source - left out
    by the engine with a note."""
    ev = dict(record.get("evidence") or {})
    ov = dict(overrides or {})
    values, transform, crs = _read(chunk, record)
    rel = ov.get("reliability", ev.get("reliability"))
    signs = dict(ev.get("signs") or {})
    signs.update(ov.get("signs") or {})
    return engine.Source(
        id=str(record["id"]), values=values, transform=transform, crs=crs, name=title(record),
        scale=str(ev.get("scale") or "raw"), quantity=str(ev.get("quantity") or ""),
        signs={k: int(signs.get(k, 0) or 0) for k in engine.TARGETS}, group=group_of(record),
        reliability=1.0 if rel is None else float(rel),
        uncertainty_m=ov.get("tolerance_m", ev.get("uncertainty_m")),
        background_m=ev.get("background_m"), background=str(ev.get("background") or "gaussian"),
        threshold=ov.get("threshold", ev.get("threshold")), weight=float(ov.get("weight", 1.0)))


def mask_of(chunk, record: dict, above: float | None = None) -> engine.Mask:
    values, transform, crs = _read(chunk, record)
    m = record.get("mask") or {}
    return engine.Mask(str(record["id"]), values, transform, crs,
                       float(above if above is not None else m.get("above", MASK_ABOVE)))


def validation_points(chunk, record: dict) -> dict:
    path = _layers().file_of(chunk, record)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def points_crs(record: dict, collection: dict, chunk_crs=None, points=()) -> tuple:
    """``(system, notes)`` of the validation points: the record's ``crs``, else the ``crs`` member of the GeoJSON
    (``{"type": "name", "properties": {"name": ...}}`` or a text), else longitude and latitude (EPSG:4326, RFC 7946)
    - unless a coordinate lies beyond +-180 / +-90: then they are read in the system of the chunk, with a note."""
    if record.get("crs"):
        return record["crs"], []
    member = collection.get("crs") if isinstance(collection, dict) else None
    if isinstance(member, dict):
        name = (member.get("properties") or {}).get("name")
        if name:
            return name, []
    elif member:
        return member, []
    if chunk_crs is not None and any(abs(p["x"]) > 180.0 or abs(p["y"]) > 90.0 for p in points):
        return chunk_crs, [t("Carotaggi senza sistema e con coordinate in metri: letti nel sistema del chunk",
                             "Boreholes without a system and with coordinates in metres: read in the system of the "
                             "chunk")]
    return "EPSG:4326", []


# ------------------------------------------------------------------ the area
def _products_bounds(chunk):
    import rasterio

    for key in ("dem", "orthomosaic"):
        rel = (getattr(chunk, "products", None) or {}).get(key)
        if rel and (chunk.data_dir / rel).exists():
            with rasterio.open(chunk.data_dir / rel) as src:
                return tuple(src.bounds)
    return None


def area_choices(chunk, drawings=()) -> list[tuple[str, str]]:
    """``(key, label)`` of the areas a map can be made on: the union of the inputs, the extent of the DEM (or of the
    orthophoto) when there is one, each polygon of the plan drawings (``context.free_drawings``)."""
    out = [("union", t("Unione dei livelli scelti", "Union of the chosen layers"))]
    if _products_bounds(chunk) is not None:
        out.append(("products", t("Estensione del DEM o dell'ortofoto", "Extent of the DEM or orthophoto")))
    for d in drawings or ():
        if d.get("kind") == "polygon" and len(d.get("xyz") or []) >= 3:
            out.append((f"drawing:{d['id']}", t(f"Disegno: {d.get('name') or d['id']}",
                                                f"Drawing: {d.get('name') or d['id']}")))
    return out


def area_of(chunk, key: str | None, drawings=()):
    """The area of ``key`` (:func:`area_choices`): None (the union), bounds or a shapely polygon."""
    if not key or key == "union":
        return None
    if key == "products":
        return _products_bounds(chunk)
    if key.startswith("drawing:"):
        from shapely.geometry import Polygon

        d = next((d for d in drawings or () if f"drawing:{d.get('id')}" == key), None)
        if d is None:
            raise ValueError(t(f"Nessun disegno {key[8:]}", f"No drawing {key[8:]}"))
        # the free drawings are kept in the coordinates of the chunk - those of the plan and of the evidence
        # rasters (core.free_drawings: they follow the transform of the chunk) - and neither the Context nor
        # core.free_drawings has a public accessor in other coordinates: taken as they are
        poly = Polygon([(p[0], p[1]) for p in d["xyz"]]).buffer(0)
        if poly.is_empty:
            raise ValueError(t("Il poligono del disegno è vuoto", "The polygon of the drawing is empty"))
        return poly
    parts = [float(v) for v in str(key).split(",")]
    if len(parts) != 4:
        raise ValueError(t("Area: union, products o x0,y0,x1,y1", "Area: union, products or x0,y0,x1,y1"))
    return tuple(parts)


# ------------------------------------------------------------------ a run
def prepare(chunk, layer_ids=None, validation: str | None = "auto", masks=None) -> dict:
    """What a run reads from the project, taken in the window's thread: copies of the evidence, mask and validation
    records and the ids already used. :func:`compute_run` then reads files only."""
    crs = _chunk_crs(chunk)
    if engine.is_local(crs):
        raise ValueError(t("Il chunk è in un sistema locale: la mappa delle anomalie ha bisogno di un sistema di "
                           "riferimento", "The chunk is in a local frame: the anomaly map needs a reference system"))
    chosen = evidence_records(chunk, program=layer_ids is not None)
    if layer_ids is not None:
        wanted = [str(i) for i in layer_ids]
        chosen = [r for r in chosen if r["id"] in wanted]
        missing = [i for i in wanted if i not in {r["id"] for r in chosen}]
        if missing:
            raise ValueError(t(f"Non sono livelli di evidenza: {', '.join(missing)}",
                               f"Not evidence layers: {', '.join(missing)}"))
    if not chosen:
        raise ValueError(t("Nessun livello di evidenza nel registro dei livelli", "No evidence layer in the register"))
    mrecs = [r for r in mask_records(chunk) if masks is None or r["id"] in masks]
    vrec = None
    if validation:
        vals = validation_records(chunk)
        vrec = vals[0] if validation == "auto" and vals else next((r for r in vals if r["id"] == validation), None)
    return {"crs": crs, "evidence": [dict(r) for r in chosen], "masks": [dict(r) for r in mrecs],
            "validation": dict(vrec) if vrec else None, "taken": [r.get("id") for r in runs(chunk)]}


def _reserve(chunk, taken) -> tuple[str, Path]:
    """A new run id and its folder, made now (the folder holds the id: no record of the project is read)."""
    base = chunk.data_dir / FOLDER
    base.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        rid = f"run-{n}"
        if rid not in set(taken or ()):
            try:
                (base / rid).mkdir()
                return rid, base / rid
            except FileExistsError:
                pass
        n += 1


def compute_run(chunk, prepared: dict, params: engine.Params | None = None, area=None,
                overrides: dict | None = None, borehole_depth: float | None = None,
                borehole_distance: float = engine.BOREHOLE_DISTANCE_M, progress=None) -> dict:
    """The map of the records :func:`prepare` took, its files written in a new folder; the run's record, not yet in
    the project (:func:`commit_run`). Reads files only and never touches ``chunk.meta``: it runs in the worker thread
    while the window keeps its undo snapshots. A run that fails leaves no folder."""
    params = params or engine.Params()
    tick = progress if callable(progress) else (lambda *_a: None)
    crs = prepared["crs"]
    overrides = overrides or {}
    rid, folder = _reserve(chunk, prepared.get("taken"))
    try:
        sources, notes = [], []
        chosen = prepared["evidence"]
        for k, rec in enumerate(chosen):
            tick(0.02 + 0.08 * k / len(chosen), title(rec))
            try:
                sources.append(source_of(chunk, rec, overrides.get(rec["id"])))
            except Exception as exc:  # noqa: BLE001 - a file gone or unreadable: left out, said
                notes.append(t(f"{title(rec)} ({rec['id']}) esclusa: file non leggibile ({exc})",
                               f"{title(rec)} ({rec['id']}) left out: unreadable file ({exc})"))
        mask_list = []
        for rec in prepared.get("masks") or []:
            try:
                mask_list.append(mask_of(chunk, rec))
            except Exception as exc:  # noqa: BLE001
                notes.append(t(f"Maschera {rec['id']} esclusa: {exc}", f"Mask {rec['id']} left out: {exc}"))
        result = engine.compute(sources, crs, area=area, params=params, masks=mask_list,
                                progress=lambda f, m="": tick(0.1 + 0.75 * f, m))
        result.notes[:0] = notes
        check, vrec = None, prepared.get("validation")
        # the depth of the check: the user's, else that of the validation record (its outcomes are stated for it)
        record_depth = engine._depth((vrec or {}).get("max_depth"))
        if borehole_depth is None:
            borehole_depth = record_depth if record_depth is not None else engine.BOREHOLE_DEPTH_M
        if vrec is not None:
            try:
                collection = validation_points(chunk, vrec)
                read = engine.read_points(collection)
                pcrs, cnotes = points_crs(vrec, collection, crs, read)
                pts, pnotes = engine.points_in(read, pcrs, crs)
                result.notes += cnotes + pnotes
                if pts:
                    check = engine.check_boreholes(result, pts, borehole_depth, borehole_distance, record_depth)
            except Exception as exc:  # noqa: BLE001
                result.notes.append(t(f"Verifica con i carotaggi non riuscita: {exc}", f"Borehole check failed: {exc}"))
        tick(0.88, t("Scrittura dei file", "Writing the files"))
        write_rasters(result, folder)
        write_gpkg(result.polygons, folder / "anomalies.gpkg", crs, result.groups)
        if check is not None:
            (folder / "boreholes.json").write_text(json.dumps(check, indent=1, default=_json), encoding="utf-8")
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    stamps = {r["id"]: r.get("stamp") for r in chosen}
    tick(1.0, "")
    return {"id": rid, "made": time.strftime("%Y-%m-%dT%H:%M:%S"), "folder": f"{FOLDER}/{rid}",
            "params": dict(params.as_dict(), overrides=overrides), "area": _area_json(area), "overrides": overrides,
            "inputs": [dict(i, stamp=stamps.get(i["id"])) for i in result.inputs],
            "excluded": result.excluded, "notes": result.notes,
            "groups": result.groups, "cell": result.grid.cell, "extent": list(result.grid.bounds),
            "size": [result.grid.width, result.grid.height], "crs": crs,
            "polygons": [_summary(p) for p in result.polygons],
            "validation": vrec["id"] if vrec else None, "borehole_depth": float(borehole_depth),
            "check": _check_summary(check), "site_publish": False, "published": []}


def commit_run(chunk, record: dict, publish: bool = True) -> dict:
    """The run of :func:`compute_run` into the project (the window's thread): its record in
    ``chunk.meta["anomalies"]["runs"]`` and its concordance in the register."""
    if publish:
        record["published"] = publish_records(chunk, record)
    _meta(chunk)["runs"].append(record)
    return record


def run(chunk, layer_ids=None, params: engine.Params | None = None, area=None, overrides: dict | None = None,
        validation: str | None = "auto", masks=None, borehole_depth: float | None = None,
        borehole_distance: float = engine.BOREHOLE_DISTANCE_M, progress=None, publish: bool = True) -> dict:
    """:func:`prepare`, :func:`compute_run` and :func:`commit_run` in one thread (the command line, the tests): the
    anomaly map of ``chunk`` from the evidence records ``layer_ids`` (None: all). ``validation``: the id of a
    validation record, ``"auto"`` the first one, None none; ``masks``: ids of mask records (None: all);
    ``overrides``: id -> {threshold, weight, tolerance_m, signs}."""
    prepared = prepare(chunk, layer_ids, validation, masks)
    record = compute_run(chunk, prepared, params, area, overrides, borehole_depth, borehole_distance, progress)
    return commit_run(chunk, record, publish)


def _json(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    return str(o)


def _area_json(area):
    if area is None:
        return None
    if hasattr(area, "__geo_interface__"):
        return area.__geo_interface__
    return [float(v) for v in area]


def _summary(p: dict) -> dict:
    return {k: v for k, v in p.items() if k != "geometry"}


def _check_summary(check):
    if check is None:
        return None
    return {"table": check["table"], "per_source": check["per_source"], "notes": check["notes"],
            "max_depth": check["max_depth"], "distance_m": check["distance_m"],
            "boreholes": [{k: b[k] for k in ("id", "observed", "predicted", "distance_m", "c", "n", "groups")}
                          for b in check["boreholes"]]}


# ------------------------------------------------------------------ files
def write_rasters(result: engine.Result, folder: Path) -> None:
    import rasterio

    folder.mkdir(parents=True, exist_ok=True)
    g = result.grid
    crs = engine._rio(g.crs)
    shape = (g.height, g.width)

    def write(name, bands, dtype, nodata=None, descriptions=()):
        profile = {"driver": "GTiff", "width": g.width, "height": g.height, "count": len(bands), "dtype": dtype,
                   "crs": crs, "transform": g.transform, "compress": "deflate", "tiled": True,
                   "blockxsize": 256, "blockysize": 256}
        if g.width < 256 or g.height < 256:
            profile.update(tiled=False)
            profile.pop("blockxsize")
            profile.pop("blockysize")
        if nodata is not None:
            profile["nodata"] = nodata
        with rasterio.open(folder / name, "w", **profile) as dst:
            for k, b in enumerate(bands, start=1):
                dst.write(b.astype(dtype), k)
                if k - 1 < len(descriptions):
                    dst.set_band_description(k, descriptions[k - 1])

    targets = engine.TARGETS
    nan = np.full(shape, np.nan, np.float32)
    zero8, zero16 = np.zeros(shape, np.uint8), np.zeros(shape, np.uint16)
    write("concordance.tif", [result.concordance.get(T, nan) for T in targets], "float32", float("nan"), targets)
    write("count.tif", [result.count.get(T, zero8) for T in targets], "uint8", None, targets)
    write("support.tif", [result.support], "uint8", None, ("support",))
    write("sources.tif", [result.bits.get(T, zero16) for T in targets], "uint16", None, targets)


def columns_of(groups) -> dict:
    cols = {"id": "TEXT", "target": "TEXT", "area_m2": "REAL", "c_max": "REAL", "c_mean": "REAL",
            "n_sources": "INTEGER", "sources": "TEXT", "boreholes": "TEXT", "check": "TEXT", "tolerance_m": "REAL"}
    for name in engine.z_columns(groups).values():
        cols[name] = "REAL"
    return cols


def write_gpkg(polygons, path: Path, crs: str, groups) -> Path:
    """The polygons into a GeoPackage, table ``anomalies`` (the program's own writer: no GDAL needed)."""
    from pyarchinit_photogrammetry.io import gpkg

    cols = columns_of(groups)
    feats = []
    for p in polygons:
        values = {k: p.get(k) for k in cols}
        values["sources"] = ", ".join(p.get("sources") or [])
        values["boreholes"] = ", ".join(p.get("boreholes") or [])
        feats.append((p["geometry"], values))
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    return gpkg.write_table(path, TABLE, "MULTIPOLYGON" if any(p["geometry"].geom_type == "MultiPolygon"
                                                                for p in polygons) else "POLYGON",
                            cols, feats, crs, identifier=t("Anomalie concordanti", "Concordant anomalies"))


def polygons_of(chunk, run_or_id) -> list[dict]:
    """The polygons of a run read back from its GeoPackage: dicts with ``geometry`` and the attributes."""
    from pyarchinit_photogrammetry.io import gpkg

    run = get_run(chunk, run_or_id) if isinstance(run_or_id, str) else run_or_id
    if run is None:
        return []
    path = chunk.data_dir / run["folder"] / "anomalies.gpkg"
    if not path.exists():
        return []
    return [dict(values, geometry=geom) for geom, values in gpkg.read_table(path, TABLE) if geom is not None]


def export_gpkg(chunk, run_id: str, path) -> Path:
    """The polygons of ``run_id`` into the GeoPackage ``path`` (table ``anomalies``)."""
    run = get_run(chunk, run_id)
    if run is None:
        raise ValueError(t(f"Nessuna mappa {run_id}", f"No map {run_id}"))
    polys = polygons_of(chunk, run)
    for p in polys:
        p["sources"] = [s.strip() for s in str(p.get("sources") or "").split(",") if s.strip()]
        p["boreholes"] = [s.strip() for s in str(p.get("boreholes") or "").split(",") if s.strip()]
    return write_gpkg(polys, Path(path), run["crs"], run.get("groups") or [])


# ------------------------------------------------------------------ the registry
def runs(chunk) -> list[dict]:
    m = chunk.meta.get(META) if chunk is not None else None
    return list(m.get("runs") or []) if isinstance(m, dict) else []


def get_run(chunk, run_id: str) -> dict | None:
    return next((r for r in runs(chunk) if r.get("id") == run_id), None)


def stale_inputs(chunk, run: dict) -> list[str]:
    """The inputs of ``run`` whose record changed (republished on another file) or left the register since."""
    layers = layers_module()
    if layers is None:
        return []
    now = {r["id"]: r.get("stamp") for r in layers.stored(chunk)}
    return [i["id"] for i in run.get("inputs") or [] if i.get("stamp") is not None and now.get(i["id"]) != i["stamp"]]


def derived_records(chunk, run: dict, site: bool = False) -> list[dict]:
    """The records of the concordance of ``run`` for the register: role derived, the web site never offered unless
    ``site`` (the user's explicit choice)."""
    out = []
    targets = (run.get("params") or {}).get("targets") or engine.TARGETS
    for k, T in enumerate(engine.TARGETS, start=1):
        if T not in targets:
            continue
        it = {"wall": "muri", "ditch": "fossati"}[T]
        en = {"wall": "walls", "ditch": "ditches"}[T]
        out.append({"id": f"{OWNER}:{run['id']}_{T}", "owner": OWNER,
                    "name": {"it": f"Concordanza delle anomalie, {it} ({run['id']})",
                             "en": f"Anomaly concordance, {en} ({run['id']})"},
                    "path": f"{run['folder']}/concordance.tif", "band": k, "kind": "continuous",
                    "legend": {"ramp": "heat", "min": 0.0, "max": 1.0}, "units": "", "heights": False,
                    "role": "derived", "run": run["id"], "target": T,
                    "site": {"publish": True} if site else {"publish": False}})
    return out


def publish_records(chunk, run: dict, site: bool = False) -> list[str]:
    layers = layers_module()
    if layers is None:
        return []
    done = []
    for rec in derived_records(chunk, run, site):
        try:
            done.append(layers.publish(chunk, rec, owner=OWNER)["id"])
        except Exception as exc:  # noqa: BLE001 - the map is kept all the same
            log.warning("anomalies: %s not in the register of the layers: %s", rec["id"], exc)
    return done


def set_site_publish(chunk, run_id: str, publish: bool) -> dict:
    """Whether the web site publishes the anomalies of ``run_id`` (the polygons and the concordance): the explicit
    choice of the user, after the warning (:func:`..texts.site_warning`). The run's record."""
    run = get_run(chunk, run_id)
    if run is None:
        raise ValueError(t(f"Nessuna mappa {run_id}", f"No map {run_id}"))
    run["site_publish"] = bool(publish)
    run["published"] = publish_records(chunk, run, site=bool(publish))
    return run


def remove_run(chunk, run_id: str) -> bool:
    """A run out of the project: its records withdrawn, its folder deleted."""
    run = get_run(chunk, run_id)
    if run is None:
        return False
    layers = layers_module()
    if layers is not None:
        for rid in run.get("published") or []:
            layers.withdraw(chunk, rid)
    m = _meta(chunk)
    m["runs"] = [r for r in m["runs"] if r.get("id") != run_id]
    shutil.rmtree(chunk.data_dir / run["folder"], ignore_errors=True)
    return True


# ------------------------------------------------------------------ the web site
COLOURS = {"wall": "#d62728", "ditch": "#1f77b4"}


def site_contributions(chunk) -> list[dict]:
    """The layers of the web site: only the runs whose publication the user chose explicitly; none by default."""
    from shapely.geometry import mapping

    out = []
    for run in runs(chunk):
        if not run.get("site_publish"):
            continue
        feats = []
        for p in polygons_of(chunk, run):
            props = {"id": p.get("id"), "bersaglio": p.get("target"), "area_m2": p.get("area_m2"),
                     "c_max": p.get("c_max"), "fonti": p.get("sources")}
            feats.append({"type": "Feature", "geometry": mapping(p["geometry"]), "properties": props})
        if not feats:
            continue
        out.append({"kind": "layer", "id": f"anomalie-{run['id']}",
                    "title": t(f"Anomalie concordanti ({run['id']})", f"Concordant anomalies ({run['id']})"),
                    "features": {"type": "FeatureCollection", "features": feats},
                    "legend": {"field": "bersaglio", "items": [
                        {"value": "wall", "title": t("Muro", "Wall"), "colour": COLOURS["wall"]},
                        {"value": "ditch", "title": t("Fossato", "Ditch"), "colour": COLOURS["ditch"]}]},
                    "fields": {"bersaglio": t("Bersaglio", "Target"), "c_max": t("C massima", "Max C"),
                               "fonti": t("Fonti", "Sources")}})
    return out


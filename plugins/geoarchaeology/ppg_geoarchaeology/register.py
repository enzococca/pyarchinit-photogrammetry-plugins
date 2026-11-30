"""The boreholes and the surfaces in the register of the layers of the program (pyarchinit-photogrammetry 2.2.0 or
later, ``context.supports("layer-register")``).

* ``geoarchaeology:validation`` - the boreholes as validation points for the anomaly map: ``kind`` "points",
  ``role`` "validation", the file ``geoarchaeology/validation.geojson`` in the folder of the chunk, a
  FeatureCollection of points in the coordinate system of the chunk (``crs`` in the record and in the GeoJSON, as
  ``{"type": "name", "properties": {"name": ...}}``; "LOCAL" for a chunk in a local frame). Every borehole is a
  feature with ``id, x, y`` (its collar), ``depth`` (the depth reached), ``outcome`` (:func:`outcome`),
  ``first_depth`` (the top of the first unit flagged archaeological, m below the collar, None without one),
  ``units`` (the units met, from the top down) and ``max_depth``. The record is never offered to the public web
  site (``site.publish`` False): the boreholes that met archaeology are a map for illicit digging.
* ``geoarchaeology:<id>`` - every contact surface (heights of the chunk) and thickness of the kriging, and the
  surfaces of the implicit model, as ``context`` layers (band 1, metres).

:func:`sync` brings the register in line with the chunk: the GeoJSON written again and the records published again
when the boreholes, the flags, the maximum depth or the surfaces changed, withdrawn when they are gone; nothing
when nothing changed. With an older program (no register) it does nothing: the plugin works as before.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from . import boreholes as bh

log = logging.getLogger(__name__)

OWNER = "geoarchaeology"
VALIDATION = f"{OWNER}:validation"
VALIDATION_FILE = f"{bh.FOLDER}/validation.geojson"
OUTCOMES = ("positive", "negative", "unknown")
_VOLATILE = ("made", "stamp", "resolution", "owner")  # filled by the register


def supported(context) -> bool:
    """Whether ``context`` has the register of the layers (program 2.2.0)."""
    supports = getattr(context, "supports", None)
    if supports is None:
        return False
    try:
        return bool(supports("layer-register"))
    except Exception:  # noqa: BLE001 - an odd context: as an older program
        return False


# ------------------------------------------------------------------ the outcome of a borehole
def outcome(hole: bh.Borehole, flags: dict, max_depth: float) -> tuple[str, float | None]:
    """``(outcome, first_depth)`` of ``hole``: ``first_depth`` the top of its first unit flagged archaeological (m
    below the collar, None without one); ``outcome``

    * ``positive``: a unit flagged archaeological whose top lies within ``max_depth``;
    * ``negative``: none, and the log reaches ``max_depth`` or the bottom of the hole;
    * ``unknown``: no unit of the hole has a flag (not assessed), the hole has no log, or the log stops above
      ``max_depth`` and above the bottom of the hole without an archaeological unit.

    Units without a flag in a hole with some flags count as not archaeological."""
    ivs = sorted(hole.intervals, key=lambda i: (i.top, i.base))
    if not ivs or not any(flags.get(iv.unit) is not None for iv in ivs):
        return "unknown", None
    arch = [iv.top for iv in ivs if flags.get(iv.unit) is True]
    first = round(float(min(arch)), 4) if arch else None
    if first is not None and first <= float(max_depth) + bh.TOLERANCE:
        return "positive", first
    logged = max(iv.base for iv in ivs)
    if logged >= float(max_depth) - bh.TOLERANCE or logged >= hole.bottom - bh.TOLERANCE:
        return "negative", first
    return "unknown", first


def _crs(chunk) -> str:
    from pyarchinit_photogrammetry.core import crs as crs_mod

    crs = getattr(chunk, "crs", None)
    return "LOCAL" if crs_mod.is_local(crs) else str(crs)


def validation_collection(chunk, holes=None) -> dict:
    """The GeoJSON FeatureCollection of the boreholes of ``chunk`` with their outcomes."""
    holes = bh.load(chunk) if holes is None else holes
    flags, depth = bh.archaeological(chunk), bh.archaeological_depth(chunk)
    crs = _crs(chunk)
    feats = []
    for b in holes:
        out, first = outcome(b, flags, depth)
        x, y = float(b.x), float(b.y)
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [x, y]},
                      "properties": {"id": b.id, "x": x, "y": y, "depth": round(float(b.bottom), 4), "outcome": out,
                                     "first_depth": first, "units": b.units, "max_depth": depth}})
    return {"type": "FeatureCollection", "name": "validation",
            "crs": {"type": "name", "properties": {"name": crs}}, "features": feats}


def validation_record(chunk, collection: dict) -> dict:
    counts = {k: 0 for k in OUTCOMES}
    for f in collection["features"]:
        counts[f["properties"]["outcome"]] += 1
    return {"id": VALIDATION, "name": {"it": "Sondaggi: verifica archeologica", "en": "Boreholes: archaeological check"},
            "path": VALIDATION_FILE, "kind": "points", "role": "validation",
            "crs": collection["crs"]["properties"]["name"], "max_depth": bh.archaeological_depth(chunk),
            "counts": counts, "site": {"publish": False}}


# ------------------------------------------------------------------ the surfaces
def _bounds(stats: dict, low: str, high: str):
    lo, hi = stats.get(low, stats.get("min")), stats.get(high, stats.get("max"))
    return (float(lo), float(hi)) if lo is not None and hi is not None and hi > lo else (None, None)


def surface_record(entry: dict) -> dict | None:
    """The ``context`` record of a contact, thickness or implicit surface of :func:`surfaces.entries`."""
    if not entry.get("file") or not entry.get("id"):
        return None
    unit = str(entry.get("unit") or "")
    thickness = entry.get("kind") == "thickness"
    implicit = entry.get("method") == "implicit"
    if thickness:
        it, en = f"spessore di {unit}", f"thickness of {unit}"
    else:
        it, en = f"tetto di {unit}", f"top of {unit}"
    if implicit:
        it, en = it + " (implicito)", en + " (implicit)"
    stats = entry.get("stats") or {}
    legend = {"ramp": "viridis" if thickness else "terrain"}
    lo, hi = _bounds(stats, "p2", "p98")
    if hi is not None:
        legend.update(min=0.0 if thickness else lo, max=hi)
    return {"id": f"{OWNER}:{entry['id']}", "name": {"it": f"Geoarcheologia: {it}", "en": f"Geoarchaeology: {en}"},
            "path": str(entry["file"]).replace("\\", "/"), "band": 1, "kind": "continuous", "role": "context",
            "units": "m", "heights": not thickness, "legend": legend}


# ------------------------------------------------------------------ the register in line with the chunk
def _stamp(path: Path):
    try:
        st = path.stat()
        return [int(st.st_mtime_ns), int(st.st_size)]
    except OSError:
        return None


def _same(old: dict | None, new: dict, path: Path) -> bool:
    """Whether ``old`` (as stored) already says ``new`` about the file ``path`` as it is now."""
    if old is None or old.get("stamp") != _stamp(path):
        return False
    strip = lambda r: {k: v for k, v in r.items() if k not in _VOLATILE}  # noqa: E731
    return strip(old) == strip(new)


def _write_if_changed(path: Path, text: str) -> None:
    try:
        if path.read_text(encoding="utf-8") == text:
            return
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def sync(chunk, context) -> bool:
    """The validation points and the surfaces of ``chunk`` in the register through ``context`` (its
    ``publish_layer``, ``withdraw_layer``, ``layers``); whether the register changed. Nothing with an older
    program, nor without a chunk."""
    if chunk is None or not supported(context):
        return False
    from . import surfaces as sf

    data = Path(chunk.data_dir)
    stored = {r["id"]: r for r in context.layers(chunk=chunk, owner=OWNER, virtual=False)}
    wanted: dict[str, tuple[dict, Path]] = {}
    holes = bh.load(chunk)
    vpath = data / VALIDATION_FILE
    if holes:
        collection = validation_collection(chunk, holes)
        _write_if_changed(vpath, json.dumps(collection, indent=1, ensure_ascii=False) + "\n")
        wanted[VALIDATION] = (validation_record(chunk, collection), vpath)
    elif vpath.exists():
        vpath.unlink()
    for e in sf.entries(chunk):
        rec = surface_record(e)
        if rec is not None and (data / rec["path"]).is_file():
            wanted[rec["id"]] = (rec, data / rec["path"])
    changed = False
    for rid, (rec, path) in wanted.items():
        if _same(stored.get(rid), rec, path):
            continue
        try:
            context.publish_layer(rec, chunk=chunk)
            changed = True
        except Exception as exc:  # noqa: BLE001 - the plugin's work is kept all the same
            log.warning("geoarchaeology: %s not in the register of the layers: %s", rid, exc)
    for rid in stored:
        if rid not in wanted:
            context.withdraw_layer(rid, chunk=chunk)
            changed = True
    return changed

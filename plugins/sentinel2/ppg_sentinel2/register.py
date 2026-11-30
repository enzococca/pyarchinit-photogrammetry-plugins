"""The Sentinel-2 products in the register of the layers of the program (pyarchinit-photogrammetry 2.2.0 or later,
``pyarchinit_photogrammetry.core.layers``): one record per product, ``sentinel2:<id>_chunk``, for its copy on the
chunk's grid (``products/<id>_chunk.tif``, in the coordinate system of the chunk; the UTM file stays out), so that
the web site of the survey offers it with its colours and legend, the raster calculator names it
``sentinel2_<id>_chunk`` as before and the other analyses find it.

A crop-mark map is a robust z-score (``units`` "z", never heights) and carries ``role`` "evidence" with its
``evidence`` block (the anomaly map of the program reads it): quantity ``<index>_z``, scale "z", signs wall -1
(weaker vegetation over walls and roads) and ditch +1 (greener over ditches and pits), one group per period, the
share of the clear dates of the period as reliability, 5 m of positional uncertainty. A composite is a ``context``
layer with the index's colours between its 10th and 90th percentiles.

With an older program there is no register: nothing is done, the products work as before. A chunk in a local
system has no copies on its grid: nothing goes in the register.
"""
from __future__ import annotations

import logging
from datetime import date

log = logging.getLogger(__name__)

OWNER = "sentinel2"
RAMP = "vegetation"  # red - yellow - green, the colours of the pane and of QGIS
UNCERTAINTY_M = 5.0  # half a pixel of 10 m and the georeference of the scenes


def _layers():
    """The register of the program, None when the program has none (before 2.2.0)."""
    try:
        from pyarchinit_photogrammetry.core import layers
    except ImportError:
        return None
    return layers if hasattr(layers, "publish") else None


def _date_of(acq_id: str, known: dict) -> str | None:
    if acq_id in known:
        return known[acq_id]
    head = str(acq_id)[:8]
    try:
        return date(int(head[:4]), int(head[4:6]), int(head[6:8])).isoformat()
    except ValueError:
        return None


def _period(chunk, entry: dict) -> str | None:
    """The dates of the product: one date, or the first and the last as ``first/last``."""
    from . import project

    known = {d["id"]: d.get("date") for d in project.dates(chunk) if d.get("id")}
    days = sorted(d for d in (_date_of(i, known) for i in entry.get("dates") or []) if d)
    if not days:
        return None
    return days[0] if days[0] == days[-1] else f"{days[0]}/{days[-1]}"


def reliability(chunk, entry: dict) -> float | None:
    """The share of the acquisitions of the period (in the last search) that were clear and went in the product."""
    from . import analysis, project

    used = len(entry.get("dates") or [])
    period = entry.get("period") or "all"
    rows = []
    for r in project.scene_rows(chunk):
        try:
            if analysis.in_period(date.fromisoformat(str(r.get("date"))[:10]), r.get("id", ""), period):
                rows.append(r)
        except ValueError:
            continue
    if not used or not rows:
        return None
    return round(min(1.0, used / len(rows)), 3)


def record(chunk, entry: dict) -> dict:
    """The record of a product of ``chunk.meta["sentinel2"]["products"]`` for the register."""
    from .project import Z_LIMIT
    from .texts import product_name

    pid = str(entry["id"])
    rec = {"id": f"{OWNER}:{pid}_chunk", "owner": OWNER,
           "name": {"it": f"Sentinel-2: {product_name(entry, 'it')}", "en": f"Sentinel-2: {product_name(entry, 'en')}"},
           "path": entry["chunk_file"], "band": 1, "kind": "continuous", "heights": False}
    when = _period(chunk, entry)
    if when:
        rec["date"] = when
    if entry.get("kind") == "cropmarks":
        index = str(entry.get("index") or "NDVI")
        rec.update(legend={"ramp": RAMP, "min": -Z_LIMIT, "max": Z_LIMIT, "symmetric": True}, units="z",
                   role="evidence")
        evidence = {"quantity": f"{index.lower()}_z", "scale": "z", "signs": {"wall": -1, "ditch": 1},
                    "group": f"{OWNER}:{entry.get('period') or 'all'}", "uncertainty_m": UNCERTAINTY_M}
        share = reliability(chunk, entry)
        if share is not None:
            evidence["reliability"] = share
        rec["evidence"] = evidence
    else:
        st = entry.get("stats") or {}
        legend = {"ramp": RAMP}
        if "p10" in st and "p90" in st and st["p90"] > st["p10"]:
            legend.update(min=float(st["p10"]), max=float(st["p90"]))
        rec.update(legend=legend, units="", role="context")
    return rec


def publish(chunk, entry: dict) -> bool:
    """``entry`` in the register of ``chunk``; whether it went (False with an older program, without a copy on the
    chunk's grid or after a failure)."""
    layers = _layers()
    if layers is None or not entry.get("chunk_file"):
        return False
    try:
        layers.publish(chunk, record(chunk, entry), owner=OWNER)
        return True
    except Exception as exc:  # noqa: BLE001 - the product is kept all the same
        log.warning("sentinel2: %s not in the register of the layers: %s", entry.get("id"), exc)
        return False


def withdraw(chunk, pid: str) -> None:
    layers = _layers()
    if layers is not None:
        layers.withdraw(chunk, f"{OWNER}:{pid}_chunk")


_FAILED: set = set()  # (file, id, state of the file) of products that could not go: said once, tried again on a change


def _state(path):
    """``(mtime, size)`` of a file, None when there is none: a failure is tried again when it changes."""
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def publish_missing(chunk, entries) -> int:
    """The products made before the register (or with an older program) put in it; how many went (0: nothing
    changed). A product whose file is missing, or that the register refused, is said once in the log and tried
    again only when its file changes."""
    layers = _layers()
    if layers is None or chunk is None:
        return 0
    have = {r.get("id") for r in layers.stored(chunk)}
    done = 0
    for e in entries:
        if not e.get("chunk_file") or f"{OWNER}:{e.get('id')}_chunk" in have:
            continue
        path = chunk.data_dir / e["chunk_file"]
        key = (str(path), str(e.get("id")), _state(path))
        if key in _FAILED:
            continue
        if key[2] is None:
            _FAILED.add(key)
            log.warning("sentinel2: %s has no file %s: not in the register of the layers", e.get("id"),
                        e["chunk_file"])
            continue
        if publish(chunk, e):
            done += 1
        else:
            _FAILED.add(key)
    return done

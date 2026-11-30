"""The class rasters of the predictions in the register of the layers of the program (pyarchinit-photogrammetry 2.2.0
or later, ``pyarchinit_photogrammetry.core.layers``): one record per run, ``geoai:<run id>_classes``, for its
``<id>_classes.tif``, categorical with the classes of the model (background and the cells without data left
transparent), never heights, so that the web site of the survey offers it with its legend, the raster calculator
names it ``geoai_<run id>_classes`` as before and the other analyses find it.

With an older program there is no register: nothing is done, the runs work as before.
"""
from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)

OWNER = "geoai"
COLOURS = ("#e6194b", "#3cb44b", "#ffe119", "#4363d8", "#f58231", "#911eb4", "#46f0f0", "#f032e6", "#bcf60c",
           "#fabebe", "#008080", "#e6beff", "#9a6324", "#fffac8", "#800000", "#aaffc3", "#808000", "#ffd8b1",
           "#000075", "#808080")


def _layers():
    """The register of the program, None when the program has none (before 2.2.0)."""
    try:
        from pyarchinit_photogrammetry.core import layers
    except ImportError:
        return None
    return layers if hasattr(layers, "publish") else None


def layer_id(run: dict) -> str:
    return f"{OWNER}:{run['id']}_classes"


def record(run: dict) -> dict:
    """The record of a run of ``chunk.meta["geoai"]["runs"]`` for the register."""
    from .dataset import IGNORE

    legend = []
    for c in run.get("classes") or []:
        cid = int(c.get("id", 0))
        if cid in (0, IGNORE):  # the background and the cells without data: transparent
            continue
        name = str(c.get("name") or cid)
        legend.append({"value": cid, "title": {"it": name, "en": name}, "colour": COLOURS[(cid - 1) % len(COLOURS)]})
    return {"id": layer_id(run), "owner": OWNER, "name": {"it": f"GeoAI: classi {run['id']}",
                                                         "en": f"GeoAI: classes {run['id']}"},
            "path": run["files"]["mask"], "band": 1, "kind": "categorical", "legend": legend, "heights": False,
            "role": "context"}


def publish(chunk, run: dict) -> bool:
    """The class raster of ``run`` in the register of ``chunk``; whether it went (False with an older program, a
    run without it or after a failure: the run is kept all the same)."""
    layers = _layers()
    if layers is None or not (run.get("files") or {}).get("mask"):
        return False
    try:
        rec = record(run)
        if not rec["legend"]:  # nothing to paint: no record (the one of before taken out)
            layers.withdraw(chunk, rec["id"])
            return False
        layers.publish(chunk, rec, owner=OWNER)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("%s: %s not in the register of the layers: %s", OWNER, run.get("id"), exc)
        return False


_FAILED: set = set()  # (file, id, state of the file) of runs that could not go: said once, tried again when it changes


def _state(path):
    """``(mtime, size)`` of a file, None when there is none: a failure is tried again when it changes."""
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def publish_missing(chunk, runs) -> int:
    """The runs made before the register (or with an older program) put in it; how many went (0: nothing
    changed). A run whose class raster is missing, or that the register refused, is said once in the log and
    tried again only when its file changes."""
    layers = _layers()
    if layers is None or chunk is None:
        return 0
    have = {r.get("id") for r in layers.stored(chunk)}
    done = 0
    for run in runs:
        mask = (run.get("files") or {}).get("mask")
        if not mask or not run.get("id") or layer_id(run) in have:
            continue
        path = Path(chunk.data_dir) / mask
        key = (str(path), str(run["id"]), _state(path))
        if key in _FAILED:
            continue
        if key[2] is None:
            _FAILED.add(key)
            log.warning("geoai: %s has no file %s: not in the register of the layers", run["id"], mask)
            continue
        if publish(chunk, run):
            done += 1
        else:
            _FAILED.add(key)
    return done

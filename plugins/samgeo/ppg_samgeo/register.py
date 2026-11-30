"""The masks of the runs in the register of the layers of the program (pyarchinit-photogrammetry 2.2.0 or later,
``pyarchinit_photogrammetry.core.layers``): one record per run, ``samgeo:<run id>_mask``, for its ``<id>_mask.tif``,
categorical, never heights, so that the web site of the survey offers it with its legend, the raster calculator
names it ``samgeo_<run id>_mask`` as before and the other analyses find it.

The mask numbers the objects of the run (0 where there is none); every object is of the one class of the run (what
it looked for, the colour of its layer on the view): the legend has an item per object number, all with the name
and the colour of the run - the web site paints the objects found and leaves the rest transparent. Removing
objects publishes the record again without them; removing the run withdraws it.

With an older program there is no register: nothing is done, the runs work as before.
"""
from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)

OWNER = "samgeo"


def _layers():
    """The register of the program, None when the program has none (before 2.2.0)."""
    try:
        from pyarchinit_photogrammetry.core import layers
    except ImportError:
        return None
    return layers if hasattr(layers, "publish") else None


def record(chunk, run: dict) -> dict:
    """The record of a run of ``chunk.meta["samgeo"]["runs"]`` for the register."""
    from .runs import COLOURS, features

    name = str(run.get("name") or run["id"])
    colour = str(run.get("colour") or COLOURS[0])
    numbers = sorted({int(a.get("n") or 0) for _g, a in features(chunk, run)} - {0})
    title = {"it": name, "en": name}
    return {"id": f"{OWNER}:{run['id']}_mask", "owner": OWNER,
            "name": {"it": f"samgeo: {name}", "en": f"samgeo: {name}"},
            "path": run["files"]["mask"], "band": 1, "kind": "categorical",
            "legend": [{"value": n, "title": dict(title), "colour": colour} for n in numbers],
            "heights": False, "role": "context"}


def publish(chunk, run: dict) -> bool:
    """The mask of ``run`` in the register of ``chunk``; whether it went (False with an older program, a run
    without a mask or after a failure: the run is kept all the same)."""
    layers = _layers()
    if layers is None or not (run.get("files") or {}).get("mask"):
        return False
    try:
        rec = record(chunk, run)
        if not rec["legend"]:  # nothing to paint: no record (the one of before taken out)
            layers.withdraw(chunk, rec["id"])
            return False
        layers.publish(chunk, rec, owner=OWNER)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("%s: %s not in the register of the layers: %s", OWNER, run.get("id"), exc)
        return False


def withdraw(chunk, run_id: str) -> None:
    layers = _layers()
    if layers is not None:
        layers.withdraw(chunk, f"{OWNER}:{run_id}_mask")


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
    changed). A run whose mask is missing, or that the register refused, is said once in the log and tried again
    only when its mask changes."""
    layers = _layers()
    if layers is None or chunk is None:
        return 0
    have = {r.get("id") for r in layers.stored(chunk)}
    done = 0
    for run in runs:
        mask = (run.get("files") or {}).get("mask")
        if not mask or f"{OWNER}:{run.get('id')}_mask" in have:
            continue
        key = (str(Path(chunk.data_dir) / mask), str(run.get("id")),
               _state(Path(chunk.data_dir) / mask))
        if key in _FAILED:
            continue
        if key[2] is None:
            _FAILED.add(key)
            log.warning("samgeo: %s has no file %s: not in the register of the layers", run.get("id"), mask)
            continue
        if publish(chunk, run):
            done += 1
        else:
            _FAILED.add(key)
    return done

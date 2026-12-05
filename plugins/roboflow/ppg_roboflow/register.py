"""The masks of the runs in the register of the layers of the program (pyarchinit-photogrammetry 2.2.0 or later,
``pyarchinit_photogrammetry.core.layers``): one record per run, ``roboflow:<run id>_mask``, for its
``<id>_mask.tif``, categorical, never heights, so that the web site of the survey offers it with its legend and the
raster calculator and the other analyses find it.

The mask numbers the objects of the run (0 where there is none); the legend has an item per object number, titled
and coloured by the class the model gave it - the web site paints the objects found by class and leaves the rest
transparent. Removing objects publishes the record again without them; removing the run withdraws it.

With an older program there is no register: nothing is done, the runs work as before.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

OWNER = "roboflow"


def _layers():
    """The register of the program, None when the program has none (before 2.2.0)."""
    try:
        from pyarchinit_photogrammetry.core import layers
    except ImportError:
        return None
    return layers if hasattr(layers, "publish") else None


def record(chunk, run: dict) -> dict:
    """The record of a run of ``chunk.meta["roboflow"]["runs"]`` for the register."""
    from .runs import COLOURS, features

    name = str(run.get("name") or run["id"])
    colours = run.get("colours") or {}
    legend = []
    for _g, a in sorted(features(chunk, run), key=lambda r: int(r[1].get("n") or 0)):
        n, label = int(a.get("n") or 0), str(a.get("label") or "?")
        if n:
            legend.append({"value": n, "title": {"it": label, "en": label},
                           "colour": str(colours.get(label) or COLOURS[0])})
    return {"id": f"{OWNER}:{run['id']}_mask", "owner": OWNER,
            "name": {"it": f"roboflow: {name}", "en": f"roboflow: {name}"},
            "path": run["files"]["mask"], "band": 1, "kind": "categorical", "legend": legend,
            "heights": False, "role": "context"}


def publish(chunk, run: dict) -> bool:
    """The mask of ``run`` in the register of ``chunk``; whether it went (False with an older program, a run without a
    mask or after a failure: the run is kept all the same)."""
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


def publish_missing(chunk, runs) -> int:
    """The runs not yet in the register (made with an older program) put in it; how many went."""
    layers = _layers()
    if layers is None or chunk is None:
        return 0
    have = {r.get("id") for r in layers.stored(chunk)}
    done = 0
    for run in runs:
        if (run.get("files") or {}).get("mask") and f"{OWNER}:{run.get('id')}_mask" not in have and run.get("count"):
            done += bool(publish(chunk, run))
    return done


def withdraw(chunk, run_id: str) -> None:
    layers = _layers()
    if layers is not None:
        try:
            layers.withdraw(chunk, f"{OWNER}:{run_id}_mask")
        except Exception as exc:  # noqa: BLE001
            log.warning("%s: %s not withdrawn from the register of the layers: %s", OWNER, run_id, exc)

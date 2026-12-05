"""The tiles of a run sent to a project of the Roboflow platform, to be labelled there and to train the next version of
the model: the tiles where the model was unsure (an object under a score), those where it found something, or every
tile of the area. The tiles are read again from the raster exactly as the run sent them (same area, resolution,
size and overlap), named ``<run id>_<tile>.jpg``, in a batch named after the run.

This is how a model gets better on the excavation it is used on: the user corrects on Roboflow what it missed or got
wrong, trains a new version and runs it here again.
"""
from __future__ import annotations

from . import client, tiles
from .texts import t

WHICH = ("unsure", "found", "all")
UNSURE = 0.6  # an object under this score makes its tile one to check


def plan_of(run: dict, raster_path):
    """The plan of ``run`` on ``raster_path``: the same tiles it sent."""
    polygon = None
    if run.get("polygon"):
        from shapely import wkt

        polygon = wkt.loads(run["polygon"])
    return tiles.plan(raster_path, bounds=None if polygon is not None else run["bounds"],
                      resolution=run["resolution"], polygon=polygon, tile=int(run.get("tile") or tiles.TILE),
                      overlap=None if run.get("tile_overlap") is None else int(run["tile_overlap"]))


def chosen(chunk, run: dict, the_plan, which: str = "unsure", unsure: float = UNSURE) -> list[int]:
    """The tiles of ``the_plan`` to send: ``unsure`` - those of an object under ``unsure``; ``found`` - those of any
    object; ``all`` - every tile."""
    from shapely.geometry import box

    from .runs import features

    if which not in WHICH:
        raise ValueError(f"which: one of {', '.join(WHICH)}")
    if which == "all":
        return list(range(len(the_plan.tiles)))
    rows = features(chunk, run)
    if which == "unsure":
        rows = [(g, a) for g, a in rows if float(a.get("score") or 0.0) < unsure]
    out = set()
    boxes = [box(*tb) for tb in the_plan.tiles]
    for g, a in rows:
        k = int(a.get("tile") if a.get("tile") is not None else -1)
        if 0 <= k < len(boxes):
            out.add(k)
            continue
        p = g.representative_point()
        k = next((i for i, b in enumerate(boxes) if b.contains(p)), None)
        if k is not None:
            out.add(k)
    return sorted(out)


def send(chunk, run: dict, raster_path, project: str, key: str | None, which: str = "unsure",
         unsure: float = UNSURE, split: str = "train", progress=None, uploader=None) -> dict:
    """The tiles chosen (:func:`chosen`) into ``project`` (``workspace/project``). Returns ``{"project", "sent",
    "duplicates", "skipped", "which", "tiles"}``; ``uploader`` stands for :func:`.client.upload` in the tests."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    project = client.check_id("project", project)
    progress = as_progress(progress)
    uploader = uploader or client.upload
    the_plan = plan_of(run, raster_path)
    ks = chosen(chunk, run, the_plan, which, unsure)
    levels = tiles.stretch(the_plan.path, the_plan.bounds)
    sent = duplicates = skipped = 0
    for i, k in enumerate(ks):
        progress(0.02 + 0.96 * i / max(len(ks), 1), t("Roboflow: invio del tassello {0} di {1}",
                                                      "Roboflow: sending tile {0} of {1}").format(i + 1, len(ks)))
        img, valid, _tr = tiles.read_tile(the_plan.path, the_plan.tiles[k], the_plan.resolution, levels)
        if valid.mean() < 0.02:
            skipped += 1
            continue
        answer = uploader(client.jpeg(img), f"{run['id']}_{k:04d}.jpg", project, key=key, split=split,
                          batch=f"ppg {run.get('name', run['id'])}", tags=("pyarchinit-photogrammetry",))
        if isinstance(answer, dict) and answer.get("duplicate"):
            duplicates += 1
        else:
            sent += 1
    progress(1.0, t("Roboflow: {0} tasselli inviati", "Roboflow: {0} tiles sent").format(sent))
    return {"project": project, "sent": sent, "duplicates": duplicates, "skipped": skipped, "which": which,
            "tiles": len(ks)}

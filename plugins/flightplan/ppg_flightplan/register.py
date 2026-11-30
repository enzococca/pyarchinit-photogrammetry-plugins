"""The coverage of the plans in the register of the layers of the program (pyarchinit-photogrammetry 2.2.0 or later,
``pyarchinit_photogrammetry.core.layers``): for every plan whose coverage is up to date, ``flightplan:<plan>_count``
(the photos seeing each cell, units "foto") and ``flightplan:<plan>_gsd`` (the finest ground sampling distance over
the cell, units "cm"), continuous, never heights, so that the web site of the survey offers them with their legend,
the raster calculator names them ``flightplan_<plan>_count`` / ``_gsd`` as the provider of ``add_rasters`` did and
the other analyses find them. A plan changed (its coverage no longer its own) or removed leaves the register; the
coverage made again comes back in.

With an older program there is no register: nothing is done, the coverage works as before.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

OWNER = "flightplan"
KINDS = ("count", "gsd")


def _layers():
    """The register of the program, None when the program has none (before 2.2.0)."""
    try:
        from pyarchinit_photogrammetry.core import layers
    except ImportError:
        return None
    return layers if hasattr(layers, "publish") else None


def ids_of(plan_id: str) -> list[str]:
    return [f"{OWNER}:{plan_id}_{k}" for k in KINDS]


def records(entry: dict, coverage: dict) -> list[dict]:
    """The records of the coverage ``coverage`` (``chunk.meta["flightplan"]["coverage"][id]``) of the plan
    ``entry``."""
    pid, name = str(entry["id"]), str(entry.get("name") or entry["id"])
    files = coverage.get("files") or {}
    stats = coverage.get("stats") or {}
    low = int(coverage.get("low") or 0)
    out = []
    if files.get("count"):
        legend = {"ramp": "viridis", "min": 0.0}
        top = max(2 * low, float(stats.get("median") or 0.0) * 1.5)
        if top > 0:
            legend["max"] = float(round(top))
        out.append({"id": f"{OWNER}:{pid}_count", "owner": OWNER,
                    "name": {"it": f"{name}: foto per cella", "en": f"{name}: photos per cell"},
                    "path": files["count"], "band": 1, "kind": "continuous", "legend": legend, "units": "foto",
                    "heights": False, "role": "context"})
    if files.get("gsd"):
        legend = {"ramp": "heat"}
        if stats.get("gsd_median_cm") and stats.get("gsd_max_cm") and stats["gsd_max_cm"] > 0:
            legend.update(min=0.0, max=float(stats["gsd_max_cm"]))
        out.append({"id": f"{OWNER}:{pid}_gsd", "owner": OWNER,
                    "name": {"it": f"{name}: GSD", "en": f"{name}: GSD"}, "path": files["gsd"], "band": 1,
                    "kind": "continuous", "legend": legend, "units": "cm", "heights": False, "role": "context"})
    return out


def publish(chunk, entry: dict, coverage: dict) -> bool:
    """The coverage of plan ``entry`` in the register of ``chunk``; whether it went (False with an older program or
    after a failure: the coverage is kept all the same)."""
    layers = _layers()
    if layers is None:
        return False
    try:
        for rec in records(entry, coverage):
            layers.publish(chunk, rec, owner=OWNER)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("flightplan: the coverage of %s not in the register of the layers: %s", entry.get("id"), exc)
        return False


def withdraw(chunk, plan_id: str) -> bool:
    """The coverage of plan ``plan_id`` out of the register; whether something was there."""
    layers = _layers()
    if layers is None or chunk is None:
        return False
    gone = False
    for rid in ids_of(str(plan_id)):
        gone = layers.withdraw(chunk, rid) or gone
    return gone


_FAILED: set = set()  # (folder, plan id, stamp, state of the files) of coverages that could not go: said once, tried
#                      again when the files change


def _state(path):
    """``(mtime, size)`` of a file, None when there is none: a failure is tried again when it changes."""
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def sync(chunk) -> int:
    """The register as the plans say: the up-to-date coverage of every plan in it, the records of plans removed or
    whose coverage is out of date taken out; how many records were added or taken out (0: nothing changed). A
    coverage the register refused is said once in the log and not tried again at every refresh of the pane."""
    from . import project

    layers = _layers()
    if layers is None or chunk is None:
        return 0
    have = {r.get("id") for r in layers.stored(chunk) if r.get("owner") == OWNER}
    want, changed = set(), 0
    for e in project.plans(chunk):
        cov = project.coverage_record(chunk, e["id"])
        if cov is None:
            kept = (project.peek(chunk).get("coverage") or {}).get(e["id"]) or {}
            lost = [f for f in (kept.get("files") or {}).values() if not (chunk.data_dir / f).is_file()]
            key = (str(chunk.data_dir), e["id"], "missing", tuple(_state(chunk.data_dir / f) for f in lost))
            if kept.get("stamp") == e.get("stamp") and lost and key not in _FAILED:
                _FAILED.add(key)
                log.warning("flightplan: the coverage of %s has no file %s: not in the register of the layers",
                            e["id"], ", ".join(lost))
            continue
        ids = {r["id"] for r in records(e, cov)}
        want |= ids
        if ids <= have:
            continue
        key = (str(chunk.data_dir), e["id"], e.get("stamp"),
               tuple(_state(chunk.data_dir / f) for f in (cov.get("files") or {}).values()))
        if key in _FAILED:
            continue
        if publish(chunk, e, cov):
            changed += 1
        else:
            _FAILED.add(key)
    for rid in have - want:
        if layers.withdraw(chunk, rid):
            changed += 1
    return changed

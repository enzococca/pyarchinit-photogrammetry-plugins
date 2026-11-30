"""The layers of the runs in the register of the layers of the program (pyarchinit-photogrammetry 2.2.0 or later,
``pyarchinit_photogrammetry.core.layers``): one record per raster of a run, so that the web site of the survey offers it
with its colours and legend, the raster calculator names it as before and the other analyses find it:
``landscape:<run id>_<layer>`` for ``final``, ``dz`` and ``area`` (``landscape_<run id>_<layer>``, the names of the
provider of ``add_rasters``), ``landscape:snap_<years>`` for a snapshot (``landscape_snap_<years>``, the name the
calculator gave its file; ``snap_<years>_2``, ``_3``... for the same years in the runs after, in the order of the
runs, as the calculator numbered them). A record keeps its id once given.

* ``final`` and every ``snap_<years>``: surfaces, true heights of the chunk (``heights`` true: the web site of a
  survey in a local frame shifts them and publishes no number of them), the terrain ramp, context;
* ``dz``: erosion (-) and deposition (+) in metres, a diverging ramp symmetric around zero, not heights, role
  ``mask`` (the anomaly map can leave out what lies deep under the deposits);
* ``area``: the drainage area in square metres, the water ramp, not heights, context.

With an older program there is no register: nothing is done, the layers reach the raster calculator through
``add_rasters`` as before.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

OWNER = "landscape"
LAYERS = ("final", "dz", "area")


def _layers():
    """The register of the program, None when the program has none (before 2.2.0)."""
    try:
        from pyarchinit_photogrammetry.core import layers
    except ImportError:
        return None
    return layers if hasattr(layers, "publish") else None


def available() -> bool:
    return _layers() is not None


def _years(value: float, language: str) -> str:
    from .texts import italian

    decimals = 0 if value == int(value) else (1 if value * 10 == int(value * 10) else 2)
    return italian(value, decimals) if language == "it" else f"{value:,.{decimals}f}"


def _title(layer: str, language: str) -> str:
    from .texts import LAYER_TITLES

    k = 0 if language == "it" else 1
    if layer.startswith("snap:"):
        return LAYER_TITLES["snap"][k].format(_years(float(layer[5:]), language))
    return LAYER_TITLES[layer][k]


def local_id(rid: str, layer: str, stored=()) -> str:
    """The local id of ``layer`` of run ``rid``: the one its record has (``stored``: the records of the register),
    else ``<run>_<layer>``, or for a snapshot the first of ``snap_<years>``, ``snap_<years>_2``... no other run has."""
    if not layer.startswith("snap:"):
        return f"{rid}_{layer}"
    mine = next((r for r in stored if r.get("owner") == OWNER and r.get("run") == rid and r.get("layer") == layer),
                None)
    if mine is not None:
        return str(mine["id"]).split(":", 1)[1]
    taken = {str(r.get("id")) for r in stored if r.get("owner") == OWNER and r.get("run") != rid}
    base = f"snap_{float(layer[5:]):g}"
    name, k = base, 2
    while f"{OWNER}:{name}" in taken:
        name, k = f"{base}_{k}", k + 1
    return name


def records(chunk, entry: dict, stored=None) -> list[dict]:
    """The records of the rasters of a run of ``chunk.meta["landscape"]["runs"]`` that have a file."""
    from . import landscape

    if stored is None:
        layers = _layers()
        stored = layers.stored(chunk) if layers is not None else []

    rid = str(entry["id"])
    run_name = str(entry.get("name") or rid)
    data = chunk.data_dir
    out = []
    snaps = [f"snap:{y}" for y in sorted((entry.get("files") or {}).get("snapshots") or {}, key=float)]
    for layer in list(LAYERS) + snaps:
        path = landscape.path_of(chunk, entry, layer)
        if path is None:
            continue
        rec = {"id": f"{OWNER}:{local_id(rid, layer, stored)}", "owner": OWNER,
               "name": {"it": f"{run_name}: {_title(layer, 'it')}", "en": f"{run_name}: {_title(layer, 'en')}"},
               "path": path.relative_to(data).as_posix() if path.is_absolute() else str(path), "band": 1,
               "kind": "continuous", "run": rid, "layer": layer}
        if layer == "dz":
            rec.update(legend={"ramp": "diverging", "symmetric": True}, units="m", heights=False, role="mask")
        elif layer == "area":
            rec.update(legend={"ramp": "water"}, units="m²", heights=False, role="context")
        else:
            rec.update(legend={"ramp": "terrain"}, units="m", heights=True, role="context")
        out.append(rec)
    return out


def _stale(layers, chunk, rid: str, keep: set) -> None:
    for r in layers.stored(chunk):
        if r.get("owner") == OWNER and str(r.get("run") or "") == rid and r.get("id") not in keep:
            layers.withdraw(chunk, r["id"])


def publish(chunk, entry: dict) -> bool:
    """The rasters of run ``entry`` in the register of ``chunk``; whether they went (False with an older program or
    after a failure: the run is kept all the same)."""
    layers = _layers()
    if layers is None:
        return False
    try:
        recs = records(chunk, entry)
        for rec in recs:
            layers.publish(chunk, rec, owner=OWNER)
        _stale(layers, chunk, str(entry["id"]), {r["id"] for r in recs})
        return bool(recs)
    except Exception as exc:  # noqa: BLE001
        log.warning("landscape: %s not in the register of the layers: %s", entry.get("id"), exc)
        return False


def withdraw(chunk, rid: str) -> None:
    layers = _layers()
    if layers is not None:
        _stale(layers, chunk, str(rid), set())


_FAILED: set = set()  # (run, state of its files) of runs that could not go: said once, tried again when they change


def _state(path):
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def recorded_paths(chunk) -> set[str]:
    """The files of the runs already in the register (the provider of ``add_rasters`` leaves them to it)."""
    layers = _layers()
    if layers is None or chunk is None:
        return set()
    return {str(r.get("path")) for r in layers.stored(chunk) if r.get("owner") == OWNER}


def publish_missing(chunk, entries) -> int:
    """The runs made before the register (or with an older program) put in it, in the order of their ids (the
    order the raster calculator numbered their snapshots); how many went (0: nothing changed). A run whose files are
    missing, or that the register refused, is said once in the log and tried again only when its files change."""
    layers = _layers()
    if layers is None or chunk is None:
        return 0
    done = 0
    for e in sorted((e for e in entries if e.get("id")), key=lambda e: str(e["id"])):
        if not (e.get("files") or {}).get("final"):
            continue
        stored = layers.stored(chunk)
        have = {r.get("id") for r in stored}
        recs = records(chunk, e, stored)
        if {r["id"] for r in recs} <= have:
            continue
        paths = [chunk.data_dir / r["path"] for r in recs]
        key = (str(chunk.data_dir), str(e["id"]), tuple(_state(p) for p in paths))
        if key in _FAILED:
            continue
        missing = [r["path"] for r, p in zip(recs, paths) if not p.is_file()]
        if missing:
            _FAILED.add(key)
            log.warning("landscape: the run %s has no file %s: not in the register of the layers", e["id"],
                        ", ".join(missing))
            continue
        if publish(chunk, e):
            done += 1
        else:
            _FAILED.add(key)
    return done

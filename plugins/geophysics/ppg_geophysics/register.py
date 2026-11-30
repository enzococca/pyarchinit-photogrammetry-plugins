"""The geophysical grids in the register of the layers of the program (pyarchinit-photogrammetry 2.2.0 or later,
``pyarchinit_photogrammetry.core.layers``), so that the web site of the survey offers them with their legend, the
raster calculator names them and the anomaly map of the program reads them as evidence.

Only a grid placed in the coordinate system of the project goes in, north up as it is (a grid in the local
metres of its survey, or placed with a rotation, stays out: the web site shows north-up rasters only). One record
per band: ``geophysics:<id>`` for a grid of one band, ``geophysics:<id>_s<k>`` (k from 1) for every slice of a GPR
survey. The values are readings, never heights (``heights`` false); ``role`` "evidence" with the ``evidence``
block of the anomaly map: the quantity of the kind of survey, scale "raw" (the anomaly map takes the background
away), the signs over a wall and a ditch (magnetometry: 0 over a wall - stone is a dipole or a negative anomaly -
and +1 over a ditch, its fill enhanced; resistivity +1 / -1; GPR amplitude +1 / 0; EM conductivity -1 / +1;
susceptibility 0 / +1), one group per grid (the slices of a GPR survey cast one vote), the depth of a slice when
its label says it in metres, the positional uncertainty (the residual of the placement and half a cell).

With an older program there is no register: nothing is done, the grids work as before.
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

OWNER = "geophysics"
QUANTITIES = {"magnetometry": "magnetic", "resistivity": "resistivity", "gpr": "gpr_amplitude",
              "em": "conductivity", "susceptibility": "susceptibility"}
SIGNS = {"magnetometry": {"wall": 0, "ditch": 1}, "resistivity": {"wall": 1, "ditch": -1},
         "gpr": {"wall": 1, "ditch": 0}, "em": {"wall": -1, "ditch": 1}, "susceptibility": {"wall": 0, "ditch": 1}}
_DEPTH = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*(?:(?:-|–|to)\s*(-?\d+(?:[.,]\d+)?))?\s*(cm|m)\b", re.IGNORECASE)


def _layers():
    """The register of the program, None when the program has none (before 2.2.0)."""
    try:
        from pyarchinit_photogrammetry.core import layers
    except ImportError:
        return None
    return layers if hasattr(layers, "publish") else None


def ramp(kind: str):
    """The colours of the pane for ``kind`` (``overlay.DEFAULT_PALETTE``) as a ramp of the register."""
    from .overlay import DEFAULT_PALETTE, PALETTES

    palette = DEFAULT_PALETTE.get(kind, "grey")
    if palette == "grey":
        return "greys"
    return ["#{:02x}{:02x}{:02x}".format(*rgb) for _pos, rgb in PALETTES[palette]]


def placed(entry: dict) -> bool:
    """The grid lies north up in the coordinate system of the project (what the register takes)."""
    rot = (float(entry.get("rotation") or 0.0) + 180.0) % 360.0 - 180.0
    return bool(entry.get("file")) and entry.get("crs", "LOCAL") != "LOCAL" and abs(rot) < 1e-6


def depth_of(label: str) -> list[float] | None:
    """``[min, max]`` metres of a slice whose label says them (``0.5 m``, ``40-60 cm``, ``0.2-0.4m``); None for a
    time slice (``ns``) or a label without a depth."""
    m = _DEPTH.search(str(label or ""))
    if not m:
        return None
    k = 0.01 if m.group(3).lower() == "cm" else 1.0
    a = float(m.group(1).replace(",", ".")) * k
    b = float(m.group(2).replace(",", ".")) * k if m.group(2) else a
    return [round(min(a, b), 4), round(max(a, b), 4)]


def _uncertainty(entry: dict) -> float:
    rmse = 0.0
    for f in reversed(entry.get("filters") or []):
        if f.get("name") == "georef":
            rmse = float(f.get("rmse") or 0.0)
            break
    return round(rmse + float(entry.get("cell") or 0.0) / 2.0, 4)


def ids_of(entry: dict) -> list[str]:
    bands = int(entry.get("bands") or 1)
    gid = str(entry["id"])
    return [f"{OWNER}:{gid}"] if bands <= 1 else [f"{OWNER}:{gid}_s{k}" for k in range(1, bands + 1)]


def records(entry: dict) -> list[dict]:
    """The records of a grid of ``chunk.meta["geophysics"]["grids"]`` for the register (one per band)."""
    kind = entry.get("kind") or "other"
    bands = int(entry.get("bands") or 1)
    slices = list(entry.get("slices") or [])
    stats = entry.get("stats") or {}
    out = []
    for k, rid in enumerate(ids_of(entry), start=1):
        name = str(entry.get("name") or entry["id"])
        label = slices[k - 1] if k - 1 < len(slices) else str(k)
        if bands > 1:
            name = f"{name} - {label}"
        rec = {"id": rid, "owner": OWNER, "name": {"it": name, "en": name}, "path": entry["file"], "band": k,
               "kind": "continuous", "units": entry.get("units") or "", "heights": False}
        legend = {"ramp": ramp(kind)}
        if bands == 1 and "p2" in stats and "p98" in stats and stats["p98"] > stats["p2"]:
            legend.update(min=float(stats["p2"]), max=float(stats["p98"]))
        rec["legend"] = legend
        if kind in QUANTITIES:
            ev = {"quantity": QUANTITIES[kind], "scale": "raw", "signs": dict(SIGNS[kind]),
                  "group": f"{OWNER}:{entry['id']}", "uncertainty_m": _uncertainty(entry)}
            depth = depth_of(label) if bands > 1 else None
            if depth is not None:
                ev["depth"] = depth
            rec.update(role="evidence", evidence=ev)
        out.append(rec)
    return out


def _stale(layers, chunk, gid: str, keep: set) -> None:
    """The records of grid ``gid`` that are not in ``keep`` taken out (fewer slices, no longer placed)."""
    for r in layers.stored(chunk):
        rid = str(r.get("id") or "")
        if (rid == f"{OWNER}:{gid}" or rid.startswith(f"{OWNER}:{gid}_s")) and rid not in keep:
            layers.withdraw(chunk, rid)


def publish(chunk, entry: dict) -> bool:
    """``entry`` in the register of ``chunk`` (its records replaced; taken out when it is no longer placed);
    whether it went (False with an older program, a grid not placed or a failure)."""
    layers = _layers()
    if layers is None:
        return False
    gid = str(entry["id"])
    if not placed(entry):
        _stale(layers, chunk, gid, set())
        return False
    try:
        recs = records(entry)
        for rec in recs:
            layers.publish(chunk, rec, owner=OWNER)
        _stale(layers, chunk, gid, {r["id"] for r in recs})
        return True
    except Exception as exc:  # noqa: BLE001 - the grid is kept all the same
        log.warning("geophysics: %s not in the register of the layers: %s", gid, exc)
        return False


def withdraw(chunk, gid: str) -> None:
    layers = _layers()
    if layers is not None:
        _stale(layers, chunk, str(gid), set())


_FAILED: set = set()  # (file, id) of grids that could not go in the register: said once, not tried again


def publish_missing(chunk, entries) -> int:
    """The placed grids made before the register (or with an older program) put in it; how many went (0: nothing
    changed). A grid whose file is missing, or that the register refused, is said once in the log and not tried
    again at every refresh of the pane."""
    layers = _layers()
    if layers is None or chunk is None:
        return 0
    have = {r.get("id") for r in layers.stored(chunk)}
    done = 0
    for e in entries:
        if not placed(e) or set(ids_of(e)) <= have:
            continue
        key = (str(chunk.data_dir / e["file"]), str(e.get("id")))
        if key in _FAILED:
            continue
        if not (chunk.data_dir / e["file"]).is_file():
            _FAILED.add(key)
            log.warning("geophysics: %s has no file %s: not in the register of the layers", e.get("id"), e["file"])
            continue
        if publish(chunk, e):
            done += 1
        else:
            _FAILED.add(key)
    return done

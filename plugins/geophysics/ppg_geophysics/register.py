"""The geophysical grids in the register of the layers of the program (pyarchinit-photogrammetry 2.2.0 or later,
``pyarchinit_photogrammetry.core.layers``), so that the web site of the survey offers them with their legend, the
raster calculator names them and the anomaly map of the program reads them as evidence.

Only a grid placed in the coordinate system of the project goes in (a grid in the local metres of its survey stays
out). A grid placed north up is recorded on its GeoTIFF; a turned grid (the web site shows north-up rasters only)
on a north-up copy, ``<id>_north.tif`` beside it (bilinear, the cell of the grid), written again whenever the grid
is saved (a filter, a new placement) and deleted with it. The first record names the whole file and is its first
band: ``geophysics:<id>`` (``geophysics:<id>_north`` for a copy), so that ``geophysics_<id>`` and
``geophysics_<id>@<band>`` keep meaning in the raster calculator what they meant before; the other slices of a GPR
survey follow as ``..._s<k>`` (k from 2) for the web site and the anomaly map.

The values are readings, never heights (``heights`` false); ``role`` "evidence" with the ``evidence`` block of the
anomaly map: the quantity of the kind of survey, scale "raw" (the anomaly map takes the background
away), the signs over a wall and a ditch (magnetometry: 0 over a wall - stone is a dipole or a negative anomaly -
and +1 over a ditch, its fill enhanced; resistivity +1 / -1; GPR amplitude +1 / 0; EM conductivity -1 / +1;
susceptibility 0 / +1), one group per grid (the slices of a GPR survey cast one vote), the depth of a slice when
its label says it in metres, the positional uncertainty (the residual of the placement and half a cell, plus half
the cell of the north-up copy for a turned grid).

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
DEFAULT_PLACEMENT_M = 0.10  # a placement without a residual (by origin and azimuth, or a GeoTIFF already placed):
#                            the pegs measured with a tape or a GNSS receiver, a few centimetres to a decimetre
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


def _horizontal(text):
    from pyproj import CRS

    crs = CRS.from_user_input(text)
    return crs.sub_crs_list[0] if crs.is_compound else crs


def same_crs(a, b) -> bool:
    try:
        return _horizontal(a).equals(_HORIZONTAL_CACHE.setdefault(str(b), _horizontal(b)), ignore_axis_order=True)
    except Exception:  # noqa: BLE001 - a system pyproj cannot read: not the same
        return False


_HORIZONTAL_CACHE: dict = {}
_OTHER_CRS: set = set()  # grids placed in another system than the chunk's: said once


def placed(entry: dict, chunk=None) -> bool:
    """The grid lies in the coordinate system of the project (north up or turned): what the register takes. A grid
    placed in another system than the chunk's (the chunk changed system since) stays out, said once in the log."""
    from pyarchinit_photogrammetry.core.crs import is_local

    if not entry.get("file") or entry.get("crs", "LOCAL") == "LOCAL":
        return False
    if chunk is None:
        return True
    ccrs = getattr(chunk, "crs", None)
    if not is_local(ccrs) and same_crs(entry["crs"], ccrs):
        return True
    key = (str(entry.get("id")), str(entry.get("crs")), str(ccrs))
    if key not in _OTHER_CRS:
        _OTHER_CRS.add(key)
        log.warning("geophysics: %s is placed in %s, the chunk in %s: not in the register of the layers",
                    entry.get("id"), entry.get("crs"), ccrs or "a local frame")
    return False


def turned(entry: dict) -> bool:
    rot = (float(entry.get("rotation") or 0.0) + 180.0) % 360.0 - 180.0
    return abs(rot) >= 1e-6


def north_file(entry: dict) -> str:
    """The north-up copy of a turned grid, beside its GeoTIFF (relative to the folder of the chunk)."""
    from .grids import FOLDER

    return f"{FOLDER}/{entry['id']}_north.tif"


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


def placement_rmse(entry: dict) -> float:
    """The residual of the current placement (the last ``georef`` step of the grid): the RMSE of the fit on the
    markers or on the typed pairs; :data:`DEFAULT_PLACEMENT_M` for a placement by origin and azimuth (one point, no
    residual) or a grid that came in already placed."""
    for f in reversed(entry.get("filters") or []):
        if f.get("name") == "georef":
            if f.get("method") == "origin" or f.get("rmse") is None:
                return DEFAULT_PLACEMENT_M
            return float(f["rmse"])
    return DEFAULT_PLACEMENT_M


def _uncertainty(entry: dict, resampled: float | None = None) -> float:
    """The residual of the placement and half a cell; for a north-up copy also half its cell (the resampling)."""
    rmse = placement_rmse(entry)
    extra = float(resampled) / 2.0 if resampled else 0.0
    return round(rmse + float(entry.get("cell") or 0.0) / 2.0 + extra, 4)


def base_of(entry: dict) -> str:
    """The local id of the grid's first record: ``<id>`` for a north-up grid (its GeoTIFF, the name the raster
    calculator gave it before: ``geophysics_<id>``), ``<id>_north`` for the copy of a turned grid (the GeoTIFF of
    the grid keeps its own name in the calculator)."""
    gid = str(entry["id"])
    return f"{gid}_north" if turned(entry) else gid


def ids_of(entry: dict) -> list[str]:
    """The first record names the whole file (all its bands: ``geophysics_<id>@2`` in a formula as before) and is
    the first slice; the other slices of a GPR survey follow as ``<base>_s<k>``, k from 2."""
    bands = int(entry.get("bands") or 1)
    base = base_of(entry)
    return [f"{OWNER}:{base}"] + [f"{OWNER}:{base}_s{k}" for k in range(2, bands + 1)]


def records(entry: dict, path: str | None = None, stats: dict | None = None, cell: float | None = None) -> list[dict]:
    """The records of a grid of ``chunk.meta["geophysics"]["grids"]`` for the register (one per band), on its
    GeoTIFF or on ``path`` (the north-up copy of a turned grid, of cell ``cell``, with its ``stats``)."""
    kind = entry.get("kind") or "other"
    bands = int(entry.get("bands") or 1)
    slices = list(entry.get("slices") or [])
    stats = (entry.get("stats") or {}) if stats is None else stats
    out = []
    for k, rid in enumerate(ids_of(entry), start=1):
        name = str(entry.get("name") or entry["id"])
        label = slices[k - 1] if k - 1 < len(slices) else str(k)
        if bands > 1:
            name = f"{name} - {label}"
        rec = {"id": rid, "owner": OWNER, "name": {"it": name, "en": name}, "path": path or entry["file"], "band": k,
               "kind": "continuous", "units": entry.get("units") or "", "grid": str(entry["id"])}
        if kind in QUANTITIES:
            rec["heights"] = False  # readings of a survey; an "other" grid may be a topography: never said
        legend = {"ramp": ramp(kind)}
        if bands == 1 and "p2" in stats and "p98" in stats and stats["p98"] > stats["p2"]:
            legend.update(min=float(stats["p2"]), max=float(stats["p98"]))
        rec["legend"] = legend
        if kind in QUANTITIES:
            ev = {"quantity": QUANTITIES[kind], "scale": "raw", "signs": dict(SIGNS[kind]),
                  "group": f"{OWNER}:{entry['id']}", "uncertainty_m": _uncertainty(entry, cell if path else None)}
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
        mine = r.get("grid") == gid or rid in (f"{OWNER}:{gid}", f"{OWNER}:{gid}_north") \
            or rid.startswith((f"{OWNER}:{gid}_s", f"{OWNER}:{gid}_north_s"))
        if mine and rid not in keep:
            layers.withdraw(chunk, rid)


def _drop_copy(chunk, entry: dict) -> None:
    path = chunk.data_dir / north_file(entry)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _north_copy(chunk, entry: dict, grid=None):
    """The north-up copy of a turned grid written (bilinear, the cell of the grid); ``(path, stats, cell)``."""
    from .grids import load_grid, north_up, write_geotiff

    grid = grid if grid is not None else load_grid(chunk, entry["id"])
    north = north_up(grid)
    write_geotiff(north, chunk.data_dir / north_file(entry), north.crs)
    return north_file(entry), north.stats(), float(north.cell)


def publish(chunk, entry: dict, grid=None) -> bool:
    """``entry`` in the register of ``chunk`` (its records replaced; taken out when it is no longer placed); a
    turned grid through a north-up copy written again now (``grid``: the grid just saved, else read back). Whether
    it went (False with an older program, a grid not placed or a failure)."""
    layers = _layers()
    if layers is None:
        return False
    gid = str(entry["id"])
    if not placed(entry, chunk):
        _stale(layers, chunk, gid, set())
        _drop_copy(chunk, entry)
        return False
    try:
        if turned(entry):
            recs = records(entry, *_north_copy(chunk, entry, grid))
        else:
            _drop_copy(chunk, entry)
            recs = records(entry)
        for rec in recs:
            layers.publish(chunk, rec, owner=OWNER)
        _stale(layers, chunk, gid, {r["id"] for r in recs})
        return True
    except Exception as exc:  # noqa: BLE001 - the grid is kept all the same
        log.warning("geophysics: %s not in the register of the layers: %s", gid, exc)
        return False


def withdraw(chunk, entry_or_id) -> None:
    """The records of a grid out of the register, its north-up copy deleted."""
    gid = str(entry_or_id["id"] if isinstance(entry_or_id, dict) else entry_or_id)
    layers = _layers()
    if layers is not None:
        _stale(layers, chunk, gid, set())
    _drop_copy(chunk, {"id": gid})


_FAILED: set = set()  # (file, id, state of the file) of grids that could not go: said once, tried again when it changes


def _state(path):
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _wanted(chunk, entries, have) -> list[tuple[dict, tuple]]:
    out = []
    for e in entries:
        if not placed(e, chunk) or set(ids_of(e)) <= have:
            continue
        path = chunk.data_dir / e["file"]
        key = (str(path), str(e.get("id")), _state(path))
        if key not in _FAILED:
            out.append((e, key))
    return out


def pending_copies(chunk, entries) -> list[dict]:
    """The turned grids placed before the register whose north-up copy is still to be made (the slow part: for the
    background)."""
    layers = _layers()
    if layers is None or chunk is None:
        return []
    have = {r.get("id") for r in layers.stored(chunk)}
    return [e for e, key in _wanted(chunk, entries, have) if turned(e) and key[2] is not None]


def publish_missing(chunk, entries, turned_too: bool = True) -> int:
    """The placed grids made before the register (or with an older program) put in it; how many went (0: nothing
    changed). ``turned_too`` False leaves the turned grids (their north-up copy to make) to :func:`pending_copies`.
    A grid whose file is missing, or that the register refused, is said once in the log and tried again only when
    its file changes."""
    layers = _layers()
    if layers is None or chunk is None:
        return 0
    have = {r.get("id") for r in layers.stored(chunk)}
    done = 0
    for e, key in _wanted(chunk, entries, have):
        if turned(e) and not turned_too:
            continue
        if key[2] is None:
            _FAILED.add(key)
            log.warning("geophysics: %s has no file %s: not in the register of the layers", e.get("id"), e["file"])
            continue
        if publish(chunk, e):
            done += 1
        else:
            _FAILED.add(key)
    return done

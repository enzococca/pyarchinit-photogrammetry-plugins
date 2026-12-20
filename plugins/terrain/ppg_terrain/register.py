"""The terrain products in the register of the layers of the program (pyarchinit-photogrammetry 2.2.0 or later,
``pyarchinit_photogrammetry.core.layers``): one record per raster, ``terrain:<id>``, with its name in both
languages, its kind and the legend the overlay of the pane uses - so that the web site of the survey offers it with
its colours and legend, the raster calculator names it ``terrain_<id>`` as before, and the other analyses find it.

With an older program there is no register: nothing is done, the products work as before (the site does not
publish other rasters there; the calculator finds the GeoTIFFs by their folder and file).
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

OWNER = "terrain"
# the colours of the overlay (overlay.PALETTES) as ramps of the register
RAMPS = {"diverging": "diverging", "grey": "greys", "grey_inverted": ["#ffffff", "#000000"], "log": "water", "other": "greys"}
UNITS = {"depth": "m", "mound_height": "m", "slrm": "m", "lrm_hesse": "m", "msrm": "m",
         "local_dominance": "°", "openness_pos": "°", "openness_neg": "°", "openness_diff": "°"}
FORM_NAMES = {1: ("Piano", "Flat"), 2: ("Picco", "Peak"), 3: ("Cresta", "Ridge"), 4: ("Spalla", "Shoulder"),
              5: ("Sperone", "Spur"), 6: ("Versante", "Slope"), 7: ("Impluvio", "Hollow"),
              8: ("Piede del versante", "Footslope"), 9: ("Valle", "Valley"), 10: ("Fossa", "Pit")}


def _layers():
    """The register of the program, None when the program has none (before 2.2.0)."""
    try:
        from pyarchinit_photogrammetry.core import layers
    except ImportError:
        return None
    return layers if hasattr(layers, "publish") else None


def _hex(rgb) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(int(c) for c in rgb))


def record(entry: dict) -> dict:
    """The record of a product of ``chunk.meta["terrain"]["products"]`` for the register."""
    from .overlay import FORM_COLOURS
    from .terrain import name_of

    pid = str(entry["id"])
    name_it = entry.get("name") or pid
    name_en = name_of(pid, entry.get("params"), "en") or name_it
    kind = entry.get("kind", "other")
    rec = {"id": f"{OWNER}:{pid}", "owner": OWNER, "name": {"it": name_it, "en": name_en},
           "path": entry["file"], "band": 1, "heights": False}  # relative values, never true heights
    stats = entry.get("stats") or {}
    if kind == "rgb":  # a picture: its three bands as they are
        rec.update(kind="rgb", band=None)
    elif kind == "forms":
        rec["kind"] = "categorical"
        rec["legend"] = [{"value": k, "title": {"it": FORM_NAMES[k][0], "en": FORM_NAMES[k][1]},
                          "colour": _hex(FORM_COLOURS[k])} for k in sorted(FORM_NAMES)]
    elif kind == "binary":
        rec["kind"] = "categorical"
        rec["legend"] = [{"value": 1, "title": {"it": "Visibile", "en": "Visible"}, "colour": "#ffd23c"}]
    elif kind == "classes" or entry.get("integer"):
        rec["kind"] = "categorical"  # ids of links, basins, levels: a colour each (the site picks them)
    else:
        rec["kind"] = "continuous"
        legend = {"ramp": RAMPS.get(kind, "greys")}
        if kind == "diverging":
            legend["symmetric"] = True
        elif "p2" in stats and "p98" in stats and stats["p98"] > stats["p2"]:
            legend.update(min=float(stats["p2"]), max=float(stats["p98"]))
        rec["legend"] = legend
    relief = (entry.get("params") or {}).get("relief")
    if pid in UNITS or relief in UNITS:
        rec["units"] = UNITS.get(pid) or UNITS[relief]
    return rec


def publish(chunk, entry: dict) -> bool:
    """``entry`` in the register of ``chunk``; whether it went (False with an older program or a failure)."""
    layers = _layers()
    if layers is None:
        return False
    try:
        layers.publish(chunk, record(entry), owner=OWNER)
        return True
    except Exception as exc:  # noqa: BLE001 - the product is kept all the same
        log.warning("terrain: %s not in the register of the layers: %s", entry.get("id"), exc)
        return False


def withdraw(chunk, pid: str) -> None:
    layers = _layers()
    if layers is not None:
        layers.withdraw(chunk, f"{OWNER}:{pid}")


_FAILED: set = set()  # (file, id) of products that could not go in the register: said once, not tried again


def publish_missing(chunk, entries) -> int:
    """The products made before the register (or with an older program) put in it; how many went (0: nothing
    changed). A product whose file is missing, or that the register refused, is said once in the log and not
    tried again at every refresh of the pane."""
    layers = _layers()
    if layers is None or chunk is None:
        return 0
    have = {r.get("id") for r in layers.stored(chunk)}
    done = 0
    for e in entries:
        if not e.get("file") or f"{OWNER}:{e.get('id')}" in have:
            continue
        key = (str(chunk.data_dir / e["file"]), str(e.get("id")))
        if key in _FAILED:
            continue
        if not (chunk.data_dir / e["file"]).is_file():
            _FAILED.add(key)
            log.warning("terrain: %s has no file %s: not in the register of the layers", e.get("id"), e["file"])
            continue
        if publish(chunk, e):
            done += 1
        else:
            _FAILED.add(key)
    return done

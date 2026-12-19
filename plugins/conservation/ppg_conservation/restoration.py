"""Restoration elevations: on an elevation of a wall, what an earlier campaign found and what a later one shows
rebuilt, raised or lost.

This step puts the two faces on one grid. The comparison of :mod:`.compare` reads the later survey on the grid of
the earlier one, so the courses raised above the old top fall outside it; here both elevations are made (or found,
with :func:`.compare.ensure_elevation`) on the union of their bounds, on the frame, resolution and depth band of the
earlier one, and their reliefs are read cell by cell: :class:`Grids` holds which cells each face covers (a finite
relief) and the later face minus the earlier in cm, positive where the later stands out towards the viewer. The two
surveys must be in the same system: :func:`.compare.check_alignment` decides, on the two elevations of the grid, and
the work is refused as the comparison refuses it."""
from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from . import records
from .compare import check_alignment, ensure_elevation, same_frame
from .records import NotReady
from .texts import t

LOG = logging.getLogger("ppg_conservation")


@dataclass
class Grids:
    """The two faces on one grid: ``diff_cm`` the later relief minus the earlier (cm, float32, positive towards the
    viewer, NaN where either face is absent); ``present_a`` / ``present_b`` the cells each face covers; ``bounds``
    ``(u0, v0, u1, v1)``, the union of the two faces, and ``resolution`` (m): row 0 starts at ``v1``, column 0 at
    ``u0`` (the program's grid may run up to a cell past ``u1`` and below ``v0``); ``entry_a`` / ``entry_b`` the
    elevations of the two chunks on that grid."""

    diff_cm: np.ndarray
    present_a: np.ndarray
    present_b: np.ndarray
    bounds: tuple
    resolution: float
    entry_a: dict
    entry_b: dict


def union_bounds(entry_a: dict, entry_b: dict) -> tuple[float, float, float, float]:
    """``(u0, v0, u1, v1)`` covering the bounds of both elevations."""
    a, b = [float(x) for x in entry_a["bounds"]], [float(x) for x in entry_b["bounds"]]
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _relief(chunk, entry: dict):
    """The relief of an elevation (m, NaN where there is none) and its raster's transform."""
    import rasterio

    from pyarchinit_photogrammetry.engine.elevation import elevation_paths

    path = elevation_paths(chunk, entry)[1]
    if not path.exists():
        raise NotReady(t(f"Manca il rilievo del prospetto: {path}", f"The relief of the elevation is missing: {path}"))
    with rasterio.open(path) as src:
        data = src.read(1).astype(np.float32)
        nodata = src.nodata
        transform, shape = src.transform, (src.height, src.width)
    if nodata is not None and not np.isnan(nodata):
        data[data == nodata] = np.nan
    return data, transform, shape


def restoration_grids(chunk, cid_a: str, cid_b: str, other=None, progress=None) -> Grids:
    """Campaign ``cid_a`` of ``chunk`` (the earlier) and campaign ``cid_b`` of ``other`` (the later; default
    ``chunk``) on one grid covering both faces: see the module. The two elevations must share frame, resolution,
    depth band and kind (their bounds may differ); NotReady otherwise, and when the surveys are not aligned (the
    elevations on the union are made first when the bounds differ - derived products, as the comparison's)."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    progress = as_progress(progress)
    other = chunk if other is None else other
    if other is chunk and cid_a == cid_b:
        raise ValueError(t("Scegli due campagne diverse.", "Choose two different campaigns."))
    entry_a = records._elevation(chunk, records.campaign(chunk, cid_a)["elevation"])
    entry_b = records._elevation(other, records.campaign(other, cid_b)["elevation"])
    if not entry_a.get("bounds") or not entry_b.get("bounds"):
        raise NotReady(t("Il prospetto non ha i suoi limiti (fatto prima della 1.5.5): rifallo, poi confronta.",
                         "The elevation has no bounds (made before 1.5.5): make it again, then compare."))
    union = union_bounds(entry_a, entry_b)
    template = dict(entry_a, bounds=list(union))
    if not same_frame(template, dict(entry_b, bounds=list(union))):
        raise NotReady(t("Le due campagne non stanno su prospetti con lo stesso piano, la stessa risoluzione e la "
                         "stessa profondità: rifai il secondo dal primo.",
                         "The two campaigns are not on elevations with the same plane, resolution and depth: make "
                         "the second one again from the first."))
    progress(0.0, t("Prospetti sull'unione delle due facce", "Elevations on the union of the two faces"))
    grid_a = ensure_elevation(chunk, template, progress.sub(0.0, 0.4))
    grid_b = grid_a if other is chunk else ensure_elevation(other, template, progress.sub(0.4, 0.4))
    progress(0.8, t("Verifica dell'allineamento", "Checking the alignment"))
    alignment = check_alignment(chunk, grid_a, other, grid_b)
    if not alignment["ok"]:
        raise NotReady(alignment["message"])
    progress(0.9, t("Rilievi delle due facce", "Reliefs of the two faces"))
    ra, tra, sa = _relief(chunk, grid_a)
    if grid_b is grid_a:
        rb, trb, sb = ra, tra, sa
    else:
        rb, trb, sb = _relief(other, grid_b)
    res = float(grid_a["resolution"])
    if sa != sb or not np.allclose(tuple(tra)[:6], tuple(trb)[:6], rtol=0, atol=res / 100):
        raise NotReady(t("I due prospetti non stanno sulla stessa griglia: rifai il secondo con lo stesso piano, la "
                         "stessa risoluzione e gli stessi limiti.",
                         "The two elevations are not on the same grid: make the second one again with the same "
                         "plane, resolution and bounds."))
    present_a, present_b = np.isfinite(ra), np.isfinite(rb)
    both = present_a & present_b
    diff = np.full(sa, np.nan, np.float32)
    diff[both] = (rb[both] - ra[both]) * 100.0
    if abs(tra.c - union[0]) > res / 100 or abs(tra.f - union[3]) > res / 100:
        raise NotReady(t("La griglia del prospetto non corrisponde più al suo piano: rifai il prospetto.",
                         "The grid of the elevation no longer matches its plane: make the elevation again."))
    bounds = tuple(float(x) for x in union)
    progress(1.0, t("Facce sulla stessa griglia", "Faces on one grid"))
    LOG.info("conservation: faces of %s / %s on one grid %s", cid_a, cid_b, bounds)
    return Grids(diff_cm=diff, present_a=present_a, present_b=present_b, bounds=bounds, resolution=res,
                 entry_a=grid_a, entry_b=grid_b)

"""Restoration elevations: on an elevation of a wall, what an earlier campaign found and what a later one shows
rebuilt, raised or lost.

This step puts the two faces on one grid. The comparison of :mod:`.compare` reads the later survey on the grid of
the earlier one, so the courses raised above the old top fall outside it; here both elevations are made (or found,
with :func:`.compare.ensure_elevation`) on the union of their bounds, on the frame, resolution and depth band of the
earlier one, and their reliefs are read cell by cell: :class:`Grids` holds which cells each face covers (a finite
relief) and the later face minus the earlier in cm, positive where the later stands out towards the viewer. The two
surveys must be in the same system: :func:`.compare.check_alignment` decides, on the two elevations of the grid, and
the work is refused as the comparison refuses it.

:func:`propose_restoration` turns the grids into proposals of restored parts (treatments) and of losses, for the user
to accept, correct or discard."""
from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from . import records
from .compare import check_alignment, ensure_elevation, same_frame
from .records import NotReady
from .texts import num, t

LOG = logging.getLogger("ppg_conservation")
SOURCE = "proposed:restoration"
RESTORED = ("treatment", "INT.REINTEGRATION")  # the kind and the term of a restored part
LOST = ("loss", "LOSS.MATERIAL")
MIN_WIDTH = 0.02  # m (at least 3 cells): a narrower strip is the two surveys a few mm apart along an edge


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


def _window(resolution: float) -> int:
    """The side of the opening's window in cells: ``MIN_WIDTH``, 3 cells at least, odd."""
    return max(3, 2 * int(round(MIN_WIDTH / resolution / 2.0)) + 1)


def _opened(mask: np.ndarray, resolution: float) -> np.ndarray:
    """``mask`` without what is narrower than ``MIN_WIDTH`` (a morphological opening)."""
    import cv2

    n = _window(resolution)
    return cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, np.ones((n, n), np.uint8),
                            borderType=cv2.BORDER_CONSTANT, borderValue=0).astype(bool)


def _closed(mask: np.ndarray, limit: float, other: np.ndarray, least: float, accepted=None) -> np.ndarray:
    """``mask`` with its holes of fewer than ``limit`` cells closed, but those that hold ``least`` cells or more of the
    ``other`` state (fewer could not be a part of their own) or any cell of an ``accepted`` part."""
    from scipy import ndimage

    labels, n = ndimage.label(~mask)  # 4-connected: the cells of a part touch at the corners too
    if not n:
        return mask
    close = np.bincount(labels.ravel(), minlength=n + 1) < limit
    close &= np.bincount(labels[other], minlength=n + 1) < least
    if accepted is not None:
        close[labels[accepted]] = False
    for side in (labels[0], labels[-1], labels[:, 0], labels[:, -1]):  # open to the border: no hole
        close[side] = False
    close[0] = False  # the mask itself
    return mask | close[labels]


def _parts(geoms) -> list:
    """The single polygons of ``geoms``."""
    import shapely

    return [p for g in geoms for q in shapely.get_parts(g) for p in shapely.get_parts(q)
            if p.geom_type == "Polygon" and p.area > 0]


def _filled(polygons: list, limit: float, taken: list) -> list:
    """The polygons with their holes under ``limit`` m2 filled, but those where a polygon of ``taken`` lies (the other
    state, or an accepted part: no state hides another). A part smaller than those holes together keeps them all: it is
    a network of joints, and its holes are the stones."""
    import shapely
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    other = unary_union(taken)
    out = []
    for p in polygons:
        small = [h for h in map(Polygon, p.interiors) if h.area < limit and not h.intersection(other).area > 0]
        if small and sum(h.area for h in small) <= p.area:
            p = unary_union([p, *small])
        out.append(p)
    return _parts(shapely.get_parts(unary_union(out)))  # an island in a filled hole joins the part around it


def _accepted(chunk, cid: str, kind: str, pair: list) -> list:
    """The polygons accepted in the campaign ``cid`` as ``kind`` for the pair of campaigns."""
    from shapely import wkt

    return _parts(wkt.loads(f["geometry"]) for f in records.features(chunk, cid, status="accepted")
                  if f["kind"] == kind and f.get("pair") == pair)


def propose_restoration(chunk, cid_a: str, cid_b: str, other=None, threshold_cm: float = 3.0,
                        min_area_m2: float = 0.02, fill_holes_m2: float = 0.05, progress=None) -> dict:
    """The parts restored and lost between campaign ``cid_a`` of ``chunk`` (the earlier) and campaign ``cid_b`` of
    ``other`` (the later; default ``chunk``), as proposals of ``cid_b``: ``{"restored": [fid], "lost": [fid]}``.

    Restored (a done treatment, ``INT.REINTEGRATION``): the later face stands out by ``threshold_cm`` or more, or is
    there where the earlier is not. Lost (``loss``, ``LOSS.MATERIAL``): the earlier stands out by as much, or the
    later is not there. A face is also absent where its survey did not see the wall (hidden by a tree or a heap, the
    end of the photographed strip): those cells are proposed all the same, and the user discards them. Rebuilding
    flush with the old face is not found.

    Holes under ``fill_holes_m2`` are filled, unless a part of the other state or an accepted one is in them; strips
    and parts under ``min_area_m2`` are dropped. The narrowest part kept is 2 cm (``MIN_WIDTH``) or 3 cells, whichever
    is more: 6 cm at 2 cm/px. Repointed (or emptied) joints: the thin ones are left out, the wide ones are proposed as
    joints, without the stones between them.

    The proposals made before for the same pair are replaced: those discarded come back, and edits to a part still
    proposed are lost (accept it to keep them). The accepted ones stay, and what they cover is not proposed again; a
    restored part drawn by hand has no pair, so the same part can be proposed again. Nothing changes in the records when
    the grids are refused (NotReady, see :func:`restoration_grids`)."""
    from rasterio.features import geometry_mask
    from rasterio.transform import from_origin
    from shapely.geometry import box

    from pyarchinit_photogrammetry.core.progress import as_progress

    from .detect import mask_polygons

    threshold = float(threshold_cm)
    if not np.isfinite(threshold) or threshold <= 0:
        raise ValueError(t(f"la soglia è un numero positivo di centimetri, non {threshold_cm!r}",
                           f"the threshold is a positive number of centimetres, not {threshold_cm!r}"))
    progress = as_progress(progress)
    other = chunk if other is None else other
    g = restoration_grids(chunk, cid_a, cid_b, other=other, progress=progress.sub(0.0, 0.8))
    progress(0.8, t("Parti restaurate e perse", "Restored and lost parts"))
    pair = [cid_a, cid_b]
    transform = from_origin(g.bounds[0], g.bounds[3], g.resolution, g.resolution)
    face = box(*g.bounds)
    masks = {"restored": (g.diff_cm >= threshold) | (g.present_b & ~g.present_a),
             "lost": (g.diff_cm <= -threshold) | (g.present_a & ~g.present_b)}
    states = {"restored": RESTORED, "lost": LOST}
    accepted = {key: _accepted(other, cid_b, kind, pair) for key, (kind, _code) in states.items()}
    taken = accepted["restored"] + accepted["lost"]
    covered = geometry_mask(taken, g.diff_cm.shape, transform, invert=True) if taken else None
    for key in masks:
        if accepted[key]:
            masks[key] = masks[key] & geometry_mask(accepted[key], g.diff_cm.shape, transform)  # True outside them
    # the holes of noise first: every cell under the threshold would take its surroundings away in the opening. No
    # hole larger than the opening's window (n x n cells): the stones are the holes of a network of thin joints
    cell = g.resolution ** 2
    limits = min(fill_holes_m2 / cell, _window(g.resolution) ** 2 + 1), min_area_m2 / cell
    closed = {"restored": _closed(masks["restored"], limits[0], masks["lost"], limits[1], covered),
              "lost": _closed(masks["lost"], limits[0], masks["restored"], limits[1], covered)}
    closed["lost"] &= ~closed["restored"]  # a hole closed on both sides belongs to one
    raw = {}
    for key, mask in closed.items():
        found = _parts(p.intersection(face) for p in mask_polygons(_opened(mask, g.resolution), transform))
        raw[key] = [p for p in found if p.area >= min_area_m2]
    shapes = {"restored": _filled(raw["restored"], fill_holes_m2, raw["lost"] + taken),
              "lost": _filled(raw["lost"], fill_holes_m2, raw["restored"] + taken)}
    cm, area = num(threshold, 1), num(min_area_m2, 3)
    notes = {"restored": t(f"parte restaurata proposta: la faccia più recente sporge di almeno {cm} cm o prima non "
                           f"c'era (o non era rilevata); area minima {area} m²",
                           f"restored part proposed: the later face stands out by at least {cm} cm or was not there "
                           f"before (or not surveyed); least area {area} m²"),
             "lost": t(f"perdita proposta: la faccia più recente rientra di almeno {cm} cm o non c'è più (o non è "
                       f"rilevata); area minima {area} m²",
                       f"loss proposed: the later face is at least {cm} cm further back or is no longer there (or not "
                       f"surveyed); least area {area} m²")}
    progress(1.0, t(f"Proposte: {len(shapes['restored'])} parti restaurate, {len(shapes['lost'])} perse",
                    f"Proposals: {len(shapes['restored'])} restored parts, {len(shapes['lost'])} lost"))
    # the records last: a refusal or a cancelled work leaves them as they were
    records.discard(other, [f["id"] for f in records.features(other, cid_b, status="proposed")
                            if f.get("source") == SOURCE and f.get("pair") == pair])
    out = {}
    for key, (kind, code) in states.items():
        done = {"technique": code, "materials": "", "date": "", "done": True, "by": ""} if key == "restored" else None
        out[key] = [records.add_feature(other, cid_b, kind, code, p, status="proposed", source=SOURCE,
                                        notes=notes[key], treatment=done, pair=pair)["id"] for p in shapes[key]]
    LOG.info("conservation: %d restored and %d lost parts proposed from %s / %s", len(out["restored"]),
             len(out["lost"]), cid_a, cid_b)
    return out

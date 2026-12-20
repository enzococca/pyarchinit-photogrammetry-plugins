"""Restoration elevations: on an elevation of a wall, what an earlier campaign found and what a later one shows
rebuilt, raised or lost.

This step puts the two faces on one grid. The comparison of :mod:`.compare` reads the later survey on the grid of
the earlier one, so the courses raised above the old top fall outside it; here both elevations are made (or found,
with :func:`.compare.ensure_elevation`) on the union of their bounds, on the frame, resolution and depth band of the
earlier one, and their reliefs are read cell by cell: :class:`Grids` holds which cells each face covers (a finite
relief) and the later face minus the earlier in cm, positive where the later stands out towards the viewer. The two
surveys must be in the same system: :func:`.compare.check_alignment` decides, on the two elevations of the grid, and
the work is refused as the comparison refuses it - unless the operator accepts an alignment that could not be verified
(two surveys years apart of a wall since rebuilt, with no marker in common): how far the two reliefs agree
(:func:`agreement`) is measured for that decision, and the data are never moved.

:func:`propose_restoration` turns the grids into proposals of restored parts (treatments) and of losses, for the user
to accept, correct or discard.

:func:`hypothesis_outlines` draws the reconstructive hypotheses (the virtual proxies, from the blender-em plugin when it
is there) on an elevation, as outlines.

:func:`overlays` gives what a restoration elevation draws beside the accepted features of the later campaign: the stones
of the earlier one (from the masonry plugin when it is there) and the hypotheses. :func:`restoration_outputs` writes the
plate, the DXF and the table of the four states - original, restored, lost, hypothesis - and :func:`restoration_report`
the A4 pages for a report."""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import records
from .compare import check_alignment, ensure_elevation, refuse_stale, same_frame, same_system
from .records import NotReady
from .texts import num, plural, t

LOG = logging.getLogger("ppg_conservation")
SOURCE = "proposed:restoration"
RESTORED = ("treatment", "INT.REINTEGRATION")  # the kind and the term of a restored part
LOST = ("loss", "LOSS.MATERIAL")
SNAP = 5  # decimals of the projected vertices (m): the two sides of a solid fall on one line
MIN_OUTLINE = 1e-6  # m2: a smaller piece of an outline is the rounding
AXIS = 1e-3  # of the radius of a cylinder: nearer than this to its axis a point has no place along the wall
SAME = 1e-3  # m: two outlines this near everywhere are copies of one hypothesis
SAME_AREA = 1e-3  # or differing by less than this share of their area
# the four states of a restoration elevation, in the order of its legend and table: Italian, English
STATES = {"original": ("Originale", "Original"), "restored": ("Restaurato", "Restored"), "lost": ("Perso", "Lost"),
          "hypothesis": ("Ipotesi", "Hypothesis")}
STONE_COLOUR = "#1a1a1a"
HYPOTHESIS_COLOUR = "#1a1aff"  # of the hypotheses with no epoch, or whose epoch has no colour
SPARE_COLOURS = ("#e60000", "#7a00cc", "#d97700", "#006400", "#8c564b", "#b8006b", "#5b7f00", "#4d4d4d")
COLOUR_DISTANCE = 50.0  # in RGB: two nearer colours are taken one for the other on paper
LIGHTEST = 0.85  # luminance: a lighter line is lost on the paper
NEAR_CM = 25.0  # cm: farther apart than this, the two faces are a change of the wall and not the gap of the surveys
MIN_WIDTH = 0.02  # m (at least 3 cells): a narrower strip is the two surveys a few mm apart along an edge


class Unverified(NotReady):
    """The alignment of the two surveys was not verified on the markers or the orthophotos: ``alignment`` what
    :func:`.compare.check_alignment` found, ``agreement`` what the two reliefs say (:func:`agreement`). The work can go on
    with ``unverified=True``, when the operator accepts it."""

    def __init__(self, message: str, alignment: dict, agreement: dict):
        super().__init__(message)
        self.alignment, self.agreement = alignment, agreement


@dataclass
class Grids:
    """The two faces on one grid: ``diff_cm`` the later relief minus the earlier (cm, float32, positive towards the
    viewer, NaN where either face is absent); ``present_a`` / ``present_b`` the cells each face covers; ``bounds``
    ``(u0, v0, u1, v1)``, the union of the two faces, ``resolution`` (m) and ``origin`` the ``(u, v)`` of the top left
    corner of the first cell: the program lays its grids on multiples of the resolution, so that corner is up to a cell
    outside ``(u0, v1)``, and the last row and column may pass the bounds too; ``entry_a`` / ``entry_b`` the elevations
    of the two chunks on that grid; ``alignment`` what :func:`.compare.check_alignment` found, ``agreement`` how far
    the two reliefs agree (:func:`agreement`)."""

    diff_cm: np.ndarray
    present_a: np.ndarray
    present_b: np.ndarray
    bounds: tuple
    resolution: float
    origin: tuple
    entry_a: dict
    entry_b: dict
    alignment: dict | None = None
    agreement: dict | None = None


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


def _origin(entry: dict) -> tuple[float, float]:
    """The ``(u, v)`` of the top left corner of an elevation's rasters, as the program lays them for its bounds."""
    try:
        from pyarchinit_photogrammetry.engine.elevation import grid_of
    except ImportError:  # a program before 2.0.0: the same rounding outwards, to multiples of the resolution
        res, left, top = float(entry["resolution"]), float(entry["bounds"][0]), float(entry["bounds"][3])
        return float(np.floor(left / res) * res), float(np.ceil(top / res) * res)
    (u0, v1), _shape = grid_of(entry)
    return float(u0), float(v1)


def agreement(diff_cm: np.ndarray) -> dict:
    """How far two faces agree where the wall did not change: over the cells both cover that are less than ``NEAR_CM``
    apart, the median of the difference (``median_cm``) and its robust spread (``spread_cm``: 1.4826 times the median
    absolute deviation), None without any; ``share`` the part of the common cells they are."""
    common = diff_cm[np.isfinite(diff_cm)].astype(np.float64)
    near = common[np.abs(common) < NEAR_CM]
    if not near.size:
        return {"median_cm": None, "spread_cm": None, "share": 0.0}
    median = float(np.median(near))
    return {"median_cm": median, "spread_cm": float(1.4826 * np.median(np.abs(near - median))),
            "share": float(near.size / common.size)}


def advised_threshold(found: dict) -> float | None:
    """The least threshold (cm, to the mm above) that leaves out the gap of two surveys :func:`agreement` measured: the
    median, whatever its side, and twice the spread; None when nothing was measured."""
    if found.get("median_cm") is None:
        return None
    return math.ceil((abs(found["median_cm"]) + 2.0 * found["spread_cm"]) * 10.0 - 1e-6) / 10.0


def restoration_grids(chunk, cid_a: str, cid_b: str, other=None, progress=None, unverified: bool = False) -> Grids:
    """Campaign ``cid_a`` of ``chunk`` (the earlier) and campaign ``cid_b`` of ``other`` (the later; default
    ``chunk``) on one grid covering both faces: see the module. The two elevations must share frame, resolution,
    depth band and kind (their bounds may differ); NotReady otherwise, and when the surveys are not aligned (the
    elevations on the union are made first when the bounds differ - derived products, as the comparison's).

    An alignment not verified on the markers or the orthophotos is refused as :class:`Unverified`, with what the two
    reliefs say; ``unverified=True`` goes on all the same (``alignment["ok"]`` stays False), on the data as they are. Two
    different systems are always refused, and so is an elevation made before its chunk was moved
    (:func:`.compare.refuse_stale`), before anything is built."""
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
    refuse_stale((chunk, entry_a), (other, entry_b))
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
    if not alignment["ok"] and alignment["method"] not in ("markers", "phase"):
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
    u0, v1 = _origin(grid_a)
    if abs(tra.c - u0) > res / 100 or abs(tra.f - v1) > res / 100:
        raise NotReady(t("La griglia del prospetto non corrisponde più al suo piano: rifai il prospetto.",
                         "The grid of the elevation no longer matches its plane: make the elevation again."))
    agreed = agreement(diff)
    if not alignment["ok"]:
        if not unverified:
            raise Unverified(alignment["message"], alignment, agreed)
        LOG.warning("conservation: alignment of %s / %s not verified (%s), accepted by the operator: %s", cid_a, cid_b,
                    alignment["method"], agreed)
    bounds = tuple(float(x) for x in union)
    progress(1.0, t("Facce sulla stessa griglia", "Faces on one grid"))
    LOG.info("conservation: faces of %s / %s on one grid %s", cid_a, cid_b, bounds)
    return Grids(diff_cm=diff, present_a=present_a, present_b=present_b, bounds=bounds, resolution=res,
                 origin=(float(tra.c), float(tra.f)), entry_a=grid_a, entry_b=grid_b,
                 alignment=alignment, agreement=agreed)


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
                        min_area_m2: float = 0.02, fill_holes_m2: float = 0.05, progress=None,
                        unverified: bool = False) -> dict:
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
    the grids are refused (NotReady, see :func:`restoration_grids`).

    Two surveys whose alignment is not verified are refused (:class:`Unverified`) unless ``unverified``, which the
    operator accepts knowing how far the reliefs agree (:func:`advised_threshold` is the threshold to use then).

    The settings, the alignment found and the agreement of the reliefs are kept with the later campaign, in place of
    those of the last run on the same pair (:func:`.records.restoration_runs`): the report states them."""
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
    g = restoration_grids(chunk, cid_a, cid_b, other=other, progress=progress.sub(0.0, 0.8), unverified=unverified)
    progress(0.8, t("Parti restaurate e perse", "Restored and lost parts"))
    pair = [cid_a, cid_b]
    transform = from_origin(*g.origin, g.resolution, g.resolution)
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
    run = {"pair": pair, "threshold_cm": threshold, "min_area_m2": float(min_area_m2),
           "fill_holes_m2": float(fill_holes_m2), "min_width_m": _window(g.resolution) * g.resolution,
           "resolution": g.resolution,
           "alignment": {k: v for k, v in g.alignment.items() if k != "message"}, "agreement": g.agreement,
           "date": records._now(),
           "proposals": out["restored"] + out["lost"]}
    last = next((r for r in records.restoration_runs(other, cid_b) if r["pair"] == pair), None)
    there = {f["id"] for f in records.features(other, cid_b, status="accepted")}
    run["unverified"] = [x for x in _unverified(last) if x in there] if last else []
    if last and _verified(last) == _verified(run) and all(
            last.get(k) == run[k] for k in ("threshold_cm", "min_area_m2", "fill_holes_m2", "min_width_m", "resolution")):
        run["proposals"] += [x for x in last["proposals"] if x in there]  # accepted before, with the same settings
    records.set_restoration_run(other, run)
    LOG.info("conservation: %d restored and %d lost parts proposed from %s / %s", len(out["restored"]),
             len(out["lost"]), cid_a, cid_b)
    return out


def _verified(run: dict) -> bool:
    return run["alignment"].get("ok") is not False  # older records: only verified comparisons were made


def _unverified(run: dict) -> list:
    """The ids of the parts that come from comparisons not verified, up to ``run``: its own proposals when it was not, and
    those it inherited."""
    return list(dict.fromkeys([*(run.get("unverified") or []), *([] if _verified(run) else run["proposals"])]))


def unverified_parts(chunk, cid: str) -> set:
    """The ids of the restored and lost parts accepted in ``cid`` that were proposed by a comparison whose alignment was
    not verified."""
    from_them = {x for run in records.restoration_runs(chunk, cid) for x in _unverified(run)}
    return {f["id"] for f in records.features(chunk, cid, status="accepted") if f["id"] in from_them and state_of(f)}


def caveat() -> str:
    """The line the files of a restoration elevation carry when some of its parts are :func:`unverified_parts`."""
    return t("Allineamento non verificato: confronto accettato dall'operatore",
             "Alignment not verified: comparison accepted by the operator")


def _hypotheses(chunk) -> list[dict]:
    """The hypotheses of ``chunk`` (``name``, ``epoch``, ``colour``, ``mesh``) as the blender-em plugin gives them; without
    it, the virtual proxies, with no epoch."""
    try:
        from ppg_blender_em import hypotheses
    except ImportError:
        pass
    else:
        return hypotheses(chunk)
    try:
        from pyarchinit_photogrammetry.archaeo.proxies import is_virtual, proxy_name
        from pyarchinit_photogrammetry.io import site_volumes
    except ImportError:  # a program older than the virtual proxies
        return []
    out = []
    for e in site_volumes.entries(chunk):
        if not is_virtual(e):
            continue
        name, mesh = str(e.get("name") or proxy_name(e.get("tipo"), e.get("us"))), site_volumes.path(chunk, e)
        if mesh.is_file():
            out.append({"name": name, "epoch": None, "colour": None, "mesh": mesh})
        else:
            LOG.warning(t("ipotesi «%s» di «%s» saltata: manca %s", "hypothesis «%s» of «%s» left out: %s is missing"),
                        name, chunk.label, mesh)
    return out


def _coords(frame, points: np.ndarray) -> np.ndarray:
    """``frame.coords`` with NaN also for the points on the axis of a cylinder, which are at no place along the wall."""
    uvd = np.array(frame.coords(points), np.float64)
    if frame.kind == "cylinder":
        r = frame.radius + (-uvd[:, 2] if frame.inside else uvd[:, 2])
        uvd[r < AXIS * frame.radius] = np.nan
    return uvd


def _heights(frame, points: np.ndarray) -> np.ndarray:
    """``v`` of the points on a frame that wraps, also where they have no ``u``."""
    return points[:, 2] if frame.kind == "path" else (points - frame.centre) @ frame.axis


def _projected(frame, vertices: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The triangles of a mesh on ``frame``, ``(N, 3, 3)`` of ``(u, v, d)``, and the corners in the world, ``(M, 3, 3)``,
    of those left out because they have no projection.

    On a frame that wraps, a straight edge may join two places far apart along the wall: across the seam of a cylinder,
    or half way between two walls of a room, where the nearest one changes. The middle of such an edge does not fall
    half way between its ends: when it misses by more than half the length of the edge the triangle is left out, else it
    would draw a band over everything between the two places. The triangles at one height are not counted as left out:
    they are lines on the elevation."""
    tri = _coords(frame, vertices)[faces]
    ok = np.isfinite(tri).all(axis=(1, 2))
    if frame.kind != "plane":
        for i, j in ((0, 1), (1, 2), (2, 0)):
            a, b = vertices[faces[:, i]], vertices[faces[:, j]]
            middle = _coords(frame, (a + b) / 2.0)[:, 0]
            miss = np.abs(middle - (tri[:, i, 0] + tri[:, j, 0]) / 2.0)
            ok &= miss <= np.linalg.norm(b - a, axis=1) / 2.0 + 1e-9  # False for NaN
    lost = vertices[faces[~ok]]
    lost = lost[np.isfinite(lost).all(axis=(1, 2))]
    if frame.kind != "plane" and len(lost):
        lost = lost[np.ptp(_heights(frame, lost.reshape(-1, 3)).reshape(-1, 3), axis=1) > 10.0 ** -SNAP]
    return tri[ok], lost


def _lost_here(frame, lost: np.ndarray, bounds) -> np.ndarray:
    """The depths of the triangles ``lost`` (world corners) on the elevation, within ``u0``-``u1`` and above ``v0``, at
    points spread over each; empty when none has a place there."""
    if not len(lost):
        return np.zeros(0)
    u0, v0, u1, _v1 = bounds
    n = 8 if len(lost) <= 20_000 else 2  # a triangle of a heavy mesh is small
    w = np.array([(i, j, n - i - j) for i in range(n + 1) for j in range(n + 1 - i)], np.float64) / n
    u, v, d = _coords(frame, np.einsum("pk,tkx->tpx", w, lost).reshape(-1, 3)).T
    return d[(u > u0) & (u < u1) & (v > v0)]  # False for NaN


def _cut(tri: np.ndarray, axis: int, limit: float, sign: float) -> np.ndarray:
    """The triangles ``(N, 3, 3)`` cut at ``limit`` of the coordinate ``axis``: what is above it (``sign`` 1) or below
    (-1), as triangles, the other coordinates interpolated along the edges."""
    side = sign * (tri[..., axis] - limit)
    inside = side >= 0
    count = inside.sum(axis=1)
    out = [tri[count == 3]]
    for k in (1, 2):
        rows = count == k
        alone = (inside[rows] if k == 1 else ~inside[rows]).argmax(axis=1)  # the vertex on its own side
        order = (alone[:, None] + np.arange(3)) % 3
        p, q = np.take_along_axis(tri[rows], order[..., None], 1), np.take_along_axis(side[rows], order, 1)
        a, b, c = p[:, 0], p[:, 1], p[:, 2]
        ab = a + (q[:, 0] / (q[:, 0] - q[:, 1]))[:, None] * (b - a)
        ac = a + (q[:, 0] / (q[:, 0] - q[:, 2]))[:, None] * (c - a)
        out += [np.stack([a, ab, ac], 1)] if k == 1 else [np.stack([ab, b, c], 1), np.stack([ab, c, ac], 1)]
    return np.concatenate(out)


def _depths(tri: np.ndarray, bounds) -> np.ndarray:
    """The depths at the corners of what of the triangles ``tri`` is within ``u0``-``u1`` and above ``v0`` of ``bounds``:
    the least and the greatest are those of the surface there. What only touches a limit does not count."""
    u0, v0, u1, _v1 = bounds
    u, v, least = tri[..., 0], tri[..., 1], 10.0 ** -SNAP
    tri = tri[(u.max(axis=1) > u0 + least) & (u.min(axis=1) < u1 - least) & (v.max(axis=1) > v0 + least)]
    for axis, limit, sign in ((0, u0, 1.0), (0, u1, -1.0), (1, v0, 1.0)):
        tri = _cut(tri, axis, limit, sign)
    return tri[..., 2].ravel()


def _same_outline(a, b) -> bool:
    """Whether two outlines are of one hypothesis copied."""
    import shapely

    if shapely.equals_exact(a.normalize(), b.normalize(), SAME):
        return True
    return a.symmetric_difference(b).area < SAME_AREA * max(a.area, b.area)


def _outline(tri: np.ndarray, bounds):
    """The union of the triangles ``tri`` (N, 3, 2 or more) in ``(u, v)``, within ``u0``-``u1`` and above ``v0`` of
    ``bounds``, never cut above; None when nothing is left."""
    import shapely

    u0, v0, u1, _v1 = bounds
    q = np.round(tri[..., :2], SNAP)
    e1, e2 = q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]
    q = q[(np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) > 10.0 ** (-2 * SNAP))
          & (q[..., 0].max(axis=1) > u0) & (q[..., 0].min(axis=1) < u1) & (q[..., 1].max(axis=1) > v0)]
    if not len(q):
        return None
    union = shapely.union_all(shapely.polygons(q))
    inside = shapely.intersection(union, shapely.box(u0, v0, u1, max(float(q[..., 1].max()), v0) + 1.0))
    parts = [p for p in _parts([inside]) if p.area > MIN_OUTLINE]
    return shapely.union_all(parts) if parts else None


def hypothesis_outlines(doc, chunk, entry: dict) -> list[dict]:
    """The reconstructive hypotheses on the elevation ``entry`` of ``chunk``: ``{"name", "epoch", "colour", "outline",
    "chunk"}``, the outline a Polygon or a MultiPolygon in ``(u, v)`` metres, ``chunk`` the label of the chunk it is from.

    They come from ``chunk``, then from every other chunk of ``doc`` in the same system (the rest are left out; those of
    another local chunk are said in the log, since nothing tells whether two local frames agree). One copied into several
    chunks - the same name and outline, and the same epoch or one not known - is given once, with the epoch and the colour
    of the copy that has them. The epoch and its colour are None without the blender-em
    plugin or an em.json.

    A hypothesis is of this wall when its part within the two ends and above the foot of the elevation meets the depth
    band. The outline is cut there too, never above: what is rebuilt over the wall as it stands is the point of the
    drawing. A mesh that cannot be read is left out, and the triangles that have no projection (see :func:`_projected`)
    are missing from the outline, with a warning in the log."""
    import trimesh

    from pyarchinit_photogrammetry.core.crs import is_local
    from pyarchinit_photogrammetry.engine.elevation import bounds_of, frame_from_dict

    frame, bounds = frame_from_dict(entry["frame"]), bounds_of(chunk, entry)
    low, high = entry.get("depth") or (None, None)
    low, high = -np.inf if low is None else float(low), np.inf if high is None else float(high)

    def in_band(d) -> bool:
        return len(d) > 0 and d.min() <= high and d.max() >= low

    out = []
    for c in sorted(doc.chunks, key=lambda c: c is not chunk):  # the chunk's own first, the others in their order
        if not same_system(chunk, c):
            continue
        names = []
        for h in _hypotheses(c):
            try:
                mesh = trimesh.load(str(h["mesh"]), force="mesh", process=False)
                vertices, faces = np.asarray(mesh.vertices, np.float64), np.asarray(mesh.faces, np.int64)
                if not len(faces):
                    raise ValueError(t("nessuna faccia", "no faces"))
            except Exception as exc:  # noqa: BLE001 - a broken file leaves its hypothesis out, not the others
                LOG.warning(t("ipotesi «%s» di «%s» saltata: %s non leggibile (%s)",
                              "hypothesis «%s» of «%s» left out: %s not readable (%s)"), h["name"], c.label, h["mesh"], exc)
                continue
            tri, lost = _projected(frame, vertices, faces)
            missing = _lost_here(frame, lost, bounds)
            outline = _outline(tri, bounds) if in_band(_depths(tri, bounds)) else None
            if outline is None:
                if in_band(missing):
                    LOG.warning(t("ipotesi «%s» di «%s»: non si disegna, le sue facce su questo prospetto non hanno una "
                                  "proiezione (attraversano la giunzione dello sviluppo o toccano l'asse)",
                                  "hypothesis «%s» of «%s»: not drawn, its faces on this elevation have no projection "
                                  "(they cross the seam of the development or touch the axis)"), h["name"], c.label)
                continue
            copy = next((o for o in out if o["name"] == h["name"] and (None in (o["epoch"], h["epoch"])
                         or o["epoch"] == h["epoch"]) and _same_outline(o["outline"], outline)), None)
            if copy is not None:
                if copy["epoch"] is None:  # its chunk has no em.json, this one may have it
                    copy.update(epoch=h["epoch"], colour=h["colour"])
                continue
            if len(missing):
                LOG.warning(t("ipotesi «%s» di «%s»: contorno incompleto, alcune facce non hanno una proiezione su questo "
                              "prospetto (attraversano la giunzione dello sviluppo o toccano l'asse)",
                              "hypothesis «%s» of «%s»: incomplete outline, some faces have no projection on this "
                              "elevation (they cross the seam of the development or touch the axis)"), h["name"], c.label)
            names.append(h["name"])
            out.append({"name": h["name"], "epoch": h["epoch"], "colour": h["colour"], "outline": outline,
                        "chunk": c.label})
        if names and c is not chunk and is_local(c.crs):
            LOG.warning(t("ipotesi dal chunk locale «%s», non verificato che il suo sistema sia quello di «%s»: %s",
                          "hypotheses from the local chunk «%s», not checked that its frame is the one of «%s»: %s"),
                        c.label, chunk.label, ", ".join(names))
    return out


# ---------------------------------------------------------------- the four states drawn
@dataclass
class Overlay:
    """A layer drawn beside the campaign's features: ``geoms`` in ``(u, v)`` with their ``labels`` (one each, or None),
    outlined in ``colour`` and never filled. The stones go under the features, the hypotheses over everything."""

    key: str  # "stones" or "hypotheses"
    geoms: list
    labels: list[str] | None
    colour: str
    style: str  # "solid" or "dashed"
    layer: str  # of the DXF: "ORIGINALE_PIETRE" or "IPOTESI"
    legend_it: str
    legend_en: str
    units: list | None = None  # of the hypotheses: the name and the epoch (or None) of each


def state_of(feature: dict) -> str | None:
    """The state of a feature on a restoration elevation: ``"lost"`` for a loss; ``"restored"`` for a treatment with the
    pair of campaigns it comes from, whatever its term, and for a reintegration done (drawn by hand, it has no pair);
    else None."""
    if feature["kind"] == "loss":
        return "lost"
    if feature["kind"] == "treatment" and (feature.get("pair") or (feature["code"] == RESTORED[1] and _done(feature))):
        return "restored"
    return None


def _done(feature: dict) -> bool:
    return bool((feature.get("treatment") or {}).get("done"))


def is_planned(feature: dict) -> bool:
    """Whether the feature is a reintegration still to be done: work to come, no state of the wall."""
    return feature["kind"] == "treatment" and feature["code"] == RESTORED[1] and state_of(feature) is None


def on_elevation(ctx: dict) -> dict:
    """The context of a campaign (``outputs._context``) with the features a restoration elevation draws: all but the
    reintegrations still to be done, which would look like restored parts (:func:`overlays` says how many)."""
    return dict(ctx, features=[f for f in ctx["features"] if not is_planned(f)])


def _state_polygons(features: list, state: str) -> list:
    from shapely import wkt

    return _parts(wkt.loads(f["geometry"]) for f in features if state_of(f) == state)


def _state_lines(features: list, state: str) -> list:
    """The parts of ``state`` drawn as lines (a repointing, a band): measured by their length."""
    import shapely
    from shapely import wkt

    return [p for f in features if state_of(f) == state for p in shapely.get_parts(wkt.loads(f["geometry"]))
            if p.geom_type == "LineString" and p.length > 0]


def earlier_campaigns(doc, chunk, cid: str, features=None) -> list[tuple]:
    """The earlier campaigns the restored and lost parts accepted in ``cid`` come from (those of ``features`` when
    given), the most recent first: ``(chunk, campaign)``, looked for in all the chunks of ``doc``. A campaign copied with
    its chunk is given once for each chunk; one that is no longer there is said in the log."""
    features = records.features(chunk, cid, status="accepted") if features is None else features
    out = []
    for first in dict.fromkeys(f["pair"][0] for f in features if state_of(f) and f.get("pair")):
        found = [(c, x) for c in doc.chunks for x in records.campaigns(c) if x["id"] == first]
        if not found:
            LOG.warning(t("la campagna precedente %s non è più nel progetto",
                          "the earlier campaign %s is no longer in the project"), first)
        out += found
    return sorted(out, key=lambda x: str(x[1].get("date") or ""), reverse=True)


def same_wall(chunk, entry: dict, other, other_entry: dict) -> bool:
    """Whether ``(u, v)`` are the same place on the two elevations (their bounds may differ)."""
    anywhere = [0.0, 0.0, 0.0, 0.0]
    return same_system(chunk, other) and same_frame(dict(entry, bounds=anywhere), dict(other_entry, bounds=anywhere))


def _stones_campaign(doc, chunk, cid: str, stones_eid: str | None) -> dict | None:
    """The earlier campaign the original stones belong to: the most recent one of the pairs; with ``stones_eid`` the one
    on that elevation (of the pairs if there is one, else the last before ``cid``). None when there is none."""
    paired = [c for _chunk, c in earlier_campaigns(doc, chunk, cid)]
    if stones_eid is None:
        return paired[0] if paired else None
    until = str(records.campaign(chunk, cid).get("date") or "")
    others = [c for x in doc.chunks for c in records.campaigns(x)
              if c["id"] != cid and str(c.get("date") or "") <= until]
    others.sort(key=lambda c: str(c.get("date") or ""), reverse=True)
    return next((c for c in paired + others if c["elevation"] == stones_eid), None)


def _original_stones(doc, chunk, cid: str, entry: dict, stones_eid: str | None) -> list:
    """The stones of the earlier campaign's elevation (of ``stones_eid`` when given), [] with the reason in the log."""
    if stones_eid is not None:
        wanted, name = [(c, stones_eid) for c in doc.chunks], stones_eid
    else:
        earlier = earlier_campaigns(doc, chunk, cid)
        if not earlier:
            LOG.info(t("nessuna pietra originale: le parti accettate non dicono da quale campagna precedente vengono",
                       "no original stones: the accepted parts do not say which earlier campaign they come from"))
            return []
        latest = earlier[0][1]
        if len({c["id"] for _c, c in earlier}) > 1:
            LOG.info(t("più campagne precedenti: le pietre sono quelle della più recente, «%s» del %s",
                       "several earlier campaigns: the stones are those of the most recent, «%s» of %s"),
                     latest["name"], latest["date"])
        wanted, name = [(c, x["elevation"]) for c, x in earlier if x["id"] == latest["id"]], latest["name"]
    try:
        from ppg_masonry.stones import face_stones
    except ImportError:
        LOG.info(t("nessuna pietra originale: il plugin murature non è installato",
                   "no original stones: the masonry plugin is not installed"))
        return []
    places = [(c, e) for c, eid in wanted for e in c.meta.get("elevations") or [] if e.get("id") == eid]
    fit = [(c, e) for c, e in places if same_wall(chunk, entry, c, e)]
    if places and not fit:
        LOG.warning(t("pietre di «%s» non disegnate: il loro prospetto non ha lo stesso piano, la stessa risoluzione, la "
                      "stessa profondità e lo stesso sistema di «%s»",
                      "stones of «%s» not drawn: their elevation does not have the plane, resolution, depth and "
                      "system of «%s»"), name, entry.get("name") or entry["id"])
        return []
    for c, e in fit:  # a chunk copied without its drawings has none
        stones = face_stones(c, e["id"])
        if stones:
            return stones
    LOG.info(t("nessuna pietra disegnata sul prospetto di «%s»", "no stones drawn on the elevation of «%s»"), name)
    return []


def _hex(colour) -> str | None:
    """``#rrggbb`` of an epoch's colour that can be seen on paper, else None."""
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(colour or "")):
        return None
    r, g, b = _rgb(colour)
    return str(colour).lower() if (0.299 * r + 0.587 * g + 0.114 * b) / 255.0 <= LIGHTEST else None


def _rgb(colour: str) -> tuple:
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def _own_colour(wanted: str, taken: list) -> str:
    """``wanted``, or when a colour ``taken`` is too near it the first spare one that is not (the farthest of them when
    all are); the colour is added to ``taken``."""
    def apart(colour):
        return min((float(np.linalg.norm(np.subtract(_rgb(colour), _rgb(x)))) for x in taken), default=np.inf)

    wheel = [f"#{r:02x}{g:02x}{b:02x}" for r in (0, 90, 180) for g in (0, 90, 180) for b in (0, 90, 180)]
    choices = [wanted, *SPARE_COLOURS, *wheel]
    colour = next((c for c in choices if apart(c) >= COLOUR_DISTANCE), None) or max(choices, key=apart)
    taken.append(colour)
    return colour


def overlays(doc, chunk, cid: str, stones_eid: str | None = None, outlines: list[dict] | None = None) -> list[Overlay]:
    """What the restoration elevation of ``cid``, the later campaign, draws beside its accepted features: the original
    stones, then the hypotheses (see :func:`hypothesis_outlines`), one layer for each epoch with a colour and one for
    the rest. A layer with nothing in it is left out.

    The stones are those the masonry plugin keeps with the elevation of the earlier campaign - the first of the ``pair``
    of the restored and lost parts, the most recent when there are several - or with the elevation ``stones_eid`` of any
    chunk of ``doc``. They are drawn only when that elevation has the frame of the campaign's. No layer takes a colour
    the campaign's legend uses, or one that could be mistaken for it: an epoch's colour is then changed, said in the
    log. So is the number of the reintegrations still to be done, which the restoration elevation leaves out.

    ``outlines``: what :func:`hypothesis_outlines` gives for this elevation, for who has it already."""
    from .vocabulary import legend

    entry = records._elevation(chunk, records.campaign(chunk, cid)["elevation"])
    leg = legend(chunk)
    features = records.features(chunk, cid, status="accepted")
    planned = sum(map(is_planned, features))
    if planned:
        LOG.info(plural(planned, ("reintegrazione da eseguire lasciata fuori dal prospetto di restauro",
                                  "reintegrazioni da eseguire lasciate fuori dal prospetto di restauro"),
                        ("reintegration still to be done left out of the restoration elevation",
                         "reintegrations still to be done left out of the restoration elevation")))
    codes = {RESTORED[1], LOST[1], *(f["code"] for f in features)}
    taken = [leg[c]["colour"] for c in sorted(codes) if c in leg]
    out = []
    stones = _original_stones(doc, chunk, cid, entry, stones_eid)
    if stones:
        out.append(Overlay("stones", stones, None, _own_colour(STONE_COLOUR, taken), "solid", "ORIGINALE_PIETRE",
                           f"{STATES['original'][0]} (pietre)", f"{STATES['original'][1]} (stones)"))
    groups: dict = {}  # the epochs with a colour; None the rest
    for h in hypothesis_outlines(doc, chunk, entry) if outlines is None else outlines:
        colour = _hex(h["colour"]) if h["epoch"] else None
        groups.setdefault(h["epoch"] if colour else None, {"colour": colour, "found": []})["found"].append(h)
    it, en = STATES["hypothesis"]
    for epoch, group in sorted(groups.items(), key=lambda x: x[0] is None):  # stable: the epochs as they come
        wanted = group["colour"] or HYPOTHESIS_COLOUR
        colour = _own_colour(wanted, taken)
        if epoch and colour != wanted:
            LOG.info(t("epoca «%s»: il suo colore %s si confonde con un altro della tavola, disegnata in %s",
                       "epoch «%s»: its colour %s could be mistaken for another of the plate, drawn in %s"),
                     epoch, wanted, colour)
        labels = [f"{h['name']} ({h['epoch']})" if h["epoch"] else str(h["name"]) for h in group["found"]]
        more = f": {epoch}" if epoch else ""
        out.append(Overlay("hypotheses", [h["outline"] for h in group["found"]], labels, colour, "dashed", "IPOTESI",
                           it + more, en + more, units=[(str(h["name"]), h["epoch"]) for h in group["found"]]))
    return out


def states_table(doc, chunk, cid: str, layers: list[Overlay], stones_eid: str | None = None) -> dict:
    """The sheet of the areas, ``{"headers", "rows"}``: a row for each of the four states. The parts of a state that
    overlap count once in its area; there is no total, the area of a hypothesis being hypothetical. The parts drawn as
    lines are counted apart, with their length, and never in the area. A state with :func:`unverified_parts` says so in
    its note.
    ``stones_eid`` as given to :func:`overlays`."""
    from shapely.ops import unary_union

    features = records.features(chunk, cid, status="accepted")
    later = records.campaign(chunk, cid)
    polygons = {"original": _parts(g for o in layers if o.key == "stones" for g in o.geoms),
                "restored": _state_polygons(features, "restored"), "lost": _state_polygons(features, "lost"),
                "hypothesis": _parts(g for o in layers if o.key == "hypotheses" for g in o.geoms)}
    notes = {"original": t("pietre della campagna precedente, giunti esclusi; comprese quelle poi perse o coperte",
                           "stones of the earlier campaign, without the joints; those lost or covered since included"),
             "restored": "", "lost": "",
             "hypothesis": t("area ipotetica: non misurata sul muro e non sommata ad alcun totale",
                             "hypothetical area: not measured on the wall and not added to any total")}
    none = {"original": t("nessuna pietra disegnata", "no stones drawn"),
            "restored": t("nessuna parte accettata", "no accepted part"),
            "lost": t("nessuna parte accettata", "no accepted part"),
            "hypothesis": t("nessuna ipotesi su questo prospetto", "no hypothesis on this elevation")}
    rows, doubtful = [], unverified_parts(chunk, cid)
    for state, names in STATES.items():
        found = polygons[state]
        drawn = state in ("restored", "lost")
        lines = _state_lines(features, state) if drawn else []
        note = notes[state] if found or lines else none[state]
        own = [f for f in features if f["id"] in doubtful and state_of(f) == state]
        if own:
            n = len(_state_polygons(own, state)) + len(_state_lines(own, state))
            note = "; ".join(x for x in (note, caveat()[0].lower() + caveat()[1:] + " (" + plural(
                n, ("parte", "parti"), ("part", "parts")) + ")") if x)
        before, after = [], []
        if drawn and (found or lines):
            pairs = earlier_campaigns(doc, chunk, cid, [f for f in features if state_of(f) == state])
            before, after = list({c["id"]: c for _chunk, c in pairs}.values()), [later]
        elif state == "original" and found:
            first = _stones_campaign(doc, chunk, cid, stones_eid)
            before = [first] if first else []
        rows.append([t(*names), len(found), len(found) if state == "original" else None,
                     round(float(unary_union(found).area), 4) if found else None,
                     len(lines) if drawn else None, round(float(unary_union(lines).length), 3) if lines else None,
                     *("; ".join(str(c.get(key) or "") for c in group) for group in (before, after)
                       for key in ("name", "date")),
                     note])
    return {"headers": [t("Stato", "State"), t("Parti", "Parts"), t("Pietre", "Stones"), t("Area (m²)", "Area (m²)"),
                        t("Linee", "Lines"), t("Lunghezza (m)", "Length (m)"),
                        t("Campagna precedente", "Earlier campaign"), t("Data precedente", "Earlier date"),
                        t("Campagna successiva", "Later campaign"), t("Data successiva", "Later date"),
                        t("Note", "Notes")], "rows": rows}


def _place(chunk, cid: str, folder) -> tuple[Path, str]:
    """The folder of the outputs of a restoration elevation, made, and the stem of their names."""
    from . import outputs

    folder = Path(folder) if folder else \
        records.campaign_folder(chunk, records.campaign(chunk, cid)["elevation"], cid) / "restauro"
    folder.mkdir(parents=True, exist_ok=True)
    return folder, f"{outputs._stem(outputs._context(chunk, cid))}_{t('restauro', 'restoration')}"


def restoration_report(doc, chunk, cid: str, folder=None, stones_eid: str | None = None,
                       layers: list[Overlay] | None = None) -> Path:
    """The A4 pages for a restoration report, a PDF in ``folder`` (default as :func:`restoration_outputs`): the drawing at
    the largest standard scale that fits - the page turned to landscape for a long wall that gains by it, and followed
    by its strips in detail when it is at 1:200 or smaller (:func:`.plate.details`) -, then the campaigns compared, the
    method, the areas of the four states and the hypotheses (:mod:`.report`). ``layers``: the :func:`overlays`, when
    they are there already."""
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages

    from . import plate, report

    folder, stem = _place(chunk, cid, folder)
    layers = overlays(doc, chunk, cid, stones_eid) if layers is None else layers
    first, made = plate.figure(chunk, cid, overlays=layers, paper="A4", leaf=plate.Leaf())
    parts, windows, n = plate.details(chunk, cid, layers, made)
    if parts:
        plate.mark_strips(first, windows, n, page=2)
    pages = report.text_pages(doc, chunk, cid, layers, states_table(doc, chunk, cid, layers, stones_eid), stones_eid,
                              before=1 + len(parts))
    path = folder / f"{stem}_{t('relazione', 'report')}.pdf"
    with matplotlib.rc_context(plate.RC), PdfPages(path, metadata={"Title": stem.replace("_", " ")}) as pdf:
        for fig in (first, *parts, *pages):
            pdf.savefig(fig)
    return path


def restoration_outputs(doc, chunk, cid: str, folder=None, scale: int | None = None,
                        stones_eid: str | None = None) -> dict:
    """The restoration elevation of the later campaign ``cid`` in ``folder`` (default ``restauro`` in the campaign's
    folder): the A3 plate, the DXF, the table of the states and the A4 pages of :func:`restoration_report`. Returns the
    paths ``{"svg", "pdf", "dxf", "xlsx", "report"}`` (``"png"`` for the plate and no report when matplotlib cannot write
    vector files here). ``scale`` is that of the plate and of the DXF. ``stones_eid``: the elevation the original
    stones are taken from, see :func:`overlays`."""
    from pyarchinit_photogrammetry.io.tables import write_xlsx

    from . import outputs

    c = records.campaign(chunk, cid)
    folder, stem = _place(chunk, cid, folder)
    layers = overlays(doc, chunk, cid, stones_eid)
    made = outputs.plate(chunk, cid, folder, scale, stem=stem, overlays=layers)
    out = {k: made[k] for k in ("svg", "pdf", "png") if k in made}
    out["dxf"] = outputs.dxf(chunk, cid, folder / f"{stem}.dxf", overlays=layers, scale=made["scale"])
    table = states_table(doc, chunk, cid, layers, stones_eid)
    out["xlsx"] = write_xlsx(folder / f"{stem}.xlsx", {t("Stati", "States"): table}, title=c["name"])
    try:
        import matplotlib.backends.backend_pdf  # noqa: F401
    except ImportError:  # a matplotlib without its vector backends (an old packaged program)
        LOG.warning(t("relazione non scritta: questo programma non sa scrivere PDF",
                      "report not written: this program cannot write PDF"))
    else:
        out["report"] = restoration_report(doc, chunk, cid, folder, stones_eid, layers)
    return out

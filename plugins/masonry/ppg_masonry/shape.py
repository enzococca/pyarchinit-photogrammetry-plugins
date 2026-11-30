"""The shape of a face: how the wall stands.

* :func:`face_shape` - the model's surface within the face's window (the cells of the elevation's relief: the surface
  the program found on the face's grid, within its bounds and depth band), the plane (or, on a cylinder, the cylinder)
  fitted to it by least squares with Huber's weight; the **bulge** raster - the distance of the surface from the fit,
  signed towards the viewer, in centimetres, on the elevation's grid (``<chunk data>/masonry/<wall>/<face>/bulge.tif``,
  float32, NaN where there is no surface); the **lean** of a plane - its tilt from the vertical in degrees and cm/m and
  the azimuth towards which its top goes; the axis of a cylinder - its inclination, direction, radius. Along a wall
  traced on the plan, the same stretch by stretch (:func:`_path_fit`): a plane per straight stretch, its lean, the
  angle measured at each corner, the bulge from the plane of the stretch (in a corner's arc, the nearer of its two).
* :func:`sections` - horizontal sections of the model at chosen heights (the program's ``plan_slice``) around the face,
  stacked in one DXF (each at its height) and one SVG, with the offsets between them measured at chosen stations along
  the face (towards the viewer, from the lowest section).
* :func:`tower_axis` - the circles fitted to horizontal sections at several heights of a round tower: the axis through
  their centres (inclination, direction), the radius and the out-of-round at each height.
* :func:`compare_surveys` - two surveys of the same wall (two chunks of the project, in the same system): the surface of
  the other model on the face's grid, the difference as a raster (cm, positive where the other survey's surface stands
  towards the viewer), its median and 90th percentile.

The measures are said, not judged: a lean or a bulge is a number with its direction, never a verdict on the wall."""
from __future__ import annotations

import json
import time

import numpy as np

from . import walls
from .fit import robust_cylinder, robust_plane, tilt
from .texts import azimuth, cm, degrees, metres, num, t
from .walls import NotReady

MAX_FIT_POINTS = 200_000
BLOCK = 512
NOT_SURFACE_SHARE = 0.02  # a fit whose rms exceeds this share of the radius (cylinder) or height (plane)...
NOT_CYLINDER_MIN, NOT_PLANE_MIN = 0.10, 0.05  # ...and these: the surface is not the one fitted
OUT_OF_ROUND_SHARE, OUT_OF_ROUND_MIN = 0.05, 0.10  # rings out of round by more than both: not a cylinder either
RINGS_AGREE_SHARE, RINGS_AGREE_MIN = 0.02, 0.10  # the fitted cylinder's radius this far from the rings': not the tower
TRACE_OFF = 0.15  # the face more than this from its trace at the stations: the trace is not on the face


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _frame(entry: dict):
    from pyarchinit_photogrammetry.engine.elevation import frame_from_dict

    return frame_from_dict(entry["frame"])


def read_relief(chunk, entry: dict):
    """``(depth (h, w) float64 with NaN, rasterio profile)`` of the elevation's relief, NaN outside the face's
    bounds (without them, its raster's extent)."""
    import rasterio

    from pyarchinit_photogrammetry.engine.elevation import elevation_paths

    _ortho, relief = elevation_paths(chunk, entry)
    if not relief.exists():
        raise NotReady(t("Il prospetto della faccia non ha il suo rilievo: rifallo.",
                         "The face's elevation has lost its relief: make it again."))
    with rasterio.open(relief) as src:
        d = src.read(1).astype(np.float64)
        if src.nodata is not None and np.isfinite(src.nodata):
            d[d == src.nodata] = np.nan
        profile = src.profile.copy()
    bounds = entry.get("bounds") or walls.raster_extent(chunk, entry)
    if bounds:  # the window of the face: a cell of the border lies half outside, where the model goes on otherwise
        rows, cols = np.indices(d.shape)
        u, v = cell_uv(profile["transform"], rows, cols)
        eps = 1e-9
        outside = (u < bounds[0] - eps) | (u > bounds[2] + eps) | (v < bounds[1] - eps) | (v > bounds[3] + eps)
        d[outside] = np.nan
    return d, profile


def cell_uv(transform, rows, cols):
    """``(u, v)`` of the centres of the cells ``rows``, ``cols`` of a raster in frame metres."""
    return transform.c + (cols + 0.5) * transform.a, transform.f + (rows + 0.5) * transform.e


def _write_raster(path, values: np.ndarray, profile: dict, tags: dict) -> None:
    import rasterio

    prof = {k: profile[k] for k in ("driver", "height", "width", "transform") if k in profile}
    prof.update(count=1, dtype="float32", nodata=float("nan"), compress="deflate", BIGTIFF="IF_SAFER")
    if values.shape[0] >= 256 and values.shape[1] >= 256:
        prof.update(tiled=True, blockxsize=256, blockysize=256)
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", **prof) as dst:
        dst.write(values.astype(np.float32)[None])
        dst.update_tags(**tags)


def _fit_sample(d: np.ndarray, max_points: int, seed: int = 0):
    rows, cols = np.nonzero(np.isfinite(d))
    if len(rows) > max_points:
        pick = np.random.default_rng(seed).choice(len(rows), max_points, replace=False)
        rows, cols = rows[pick], cols[pick]
    return rows, cols


def lean_of(n: np.ndarray) -> dict:
    """The lean of a plane whose unit normal ``n`` looks towards the viewer: its tilt from the vertical (degrees and
    cm/m), ``lean_toward`` "out" (the top towards the viewer, an overhang) or "in" (away from it), the azimuth towards
    which the top goes and the azimuth the face looks at."""
    nz = float(n[2])
    lean = float(np.degrees(np.arcsin(min(1.0, abs(nz)))))
    horizontal = n[:2] / max(np.linalg.norm(n[:2]), 1e-12)
    toward = "out" if nz < 0 else "in"
    direction = horizontal if toward == "out" else -horizontal
    return {"lean_deg": lean, "lean_cm_per_m": float(100.0 * np.tan(np.radians(lean))), "lean_toward": toward,
            "lean_azimuth": float(np.degrees(np.arctan2(direction[0], direction[1])) % 360.0) if lean > 1e-6 else None,
            "facing_azimuth": float(np.degrees(np.arctan2(horizontal[0], horizontal[1])) % 360.0)}


MIN_STRETCH_CELLS = 100  # a stretch with fewer cells of the surface on its straight part is not fitted


def _path_fit(frame, entry: dict, u: np.ndarray, pts: np.ndarray, result: dict):
    """The face along a wall traced on the plan, stretch by stretch (:func:`.path.runs`): a plane fitted to the cells of
    the straight part of each stretch (the arcs of the corners left out), its lean against the vertical and the
    azimuths; the angle measured at each corner between the planes of its two stretches, beside the angle traced.
    Fills ``result`` (``segments``, ``corners``, ``lean_reliable``) and returns the distance of a world point from the
    plane of its stretch, towards the viewer: in a corner's arc the nearer of the planes of its two stretches; a
    stretch not fitted (too little surface) is measured against the nearest stretch that is."""
    from . import path

    rs = path.runs(frame)
    k = path.run_index(rs, u)
    u0b, v0b, u1b, v1b = entry["bounds"]
    limit = max(NOT_PLANE_MIN, NOT_SURFACE_SHARE * (v1b - v0b))
    segs, planes = [], []
    for i, r in enumerate(rs):
        on = (k == i) & (u >= r["su0"]) & (u <= r["su1"])
        seg = {"n": r["n"], "u0": float(max(r["u0"], u0b)), "u1": float(min(r["u1"], u1b)), "length": r["length"],
               "fitted": int(on.sum())}
        plane = None
        if on.sum() >= MIN_STRETCH_CELLS:
            q = pts[on]
            origin = q.mean(axis=0)
            f = robust_plane(q - origin)
            n = f["normal"] if f["normal"] @ r["normal"] > 0 else -f["normal"]
            centre = f["centre"] + origin
            plane = (centre, n)
            seg.update(lean_of(n), plane={"centre": centre.tolist(), "normal": n.tolist()}, rms_cm=100.0 * f["rms"],
                       lean_reliable=bool(f["rms"] <= limit), surface_limit_cm=100.0 * limit)
        segs.append(seg)
        planes.append(plane)
    fitted = [i for i, p in enumerate(planes) if p is not None]
    if not fitted:
        raise NotReady(t("Nessun tratto del muro ha abbastanza superficie del modello per misurarne la forma.",
                         "No stretch of the wall has enough of the model's surface to measure its shape."))
    own = [p if p is not None else planes[min(fitted, key=lambda j: (abs(j - i), j))] for i, p in enumerate(planes)]
    corners = []
    for i, r in enumerate(rs[:-1]):
        a, b = planes[i], planes[i + 1]
        measured = None
        if a is not None and b is not None:
            na, nb = a[1][:2] / np.linalg.norm(a[1][:2]), b[1][:2] / np.linalg.norm(b[1][:2])
            measured = float(np.degrees(np.arctan2(na[0] * nb[1] - na[1] * nb[0], na @ nb)))
        corners.append({"after": r["n"], "u": r["u1"], "traced_deg": r["turn_deg"], "measured_deg": measured})
    result.update(segments=segs, corners=corners,
                  lean_reliable=all(sg.get("lean_reliable", True) for sg in segs if "plane" in sg),
                  surface_limit_cm=100.0 * limit)
    su0 = np.array([r["su0"] for r in rs])
    su1 = np.array([r["su1"] for r in rs])
    centres = np.array([p[0] for p in own])
    normals = np.array([p[1] for p in own])

    def distance(p, uu):
        kk = path.run_index(rs, uu)
        d = np.einsum("ij,ij->i", p - centres[kk], normals[kk])
        before, after = uu < su0[kk], uu > su1[kk]  # in the arc of the corner before or after the stretch
        other = np.clip(kk - before + after, 0, len(rs) - 1)
        arc = (before | after) & (other != kk)
        if arc.any():
            d2 = np.einsum("ij,ij->i", p[arc] - centres[other[arc]], normals[other[arc]])
            d[arc] = np.where(np.abs(d2) < np.abs(d[arc]), d2, d[arc])
        return d

    return distance


def face_shape(chunk, wid: str, eid: str | None = None, max_points: int = MAX_FIT_POINTS, progress=None) -> dict:
    """The fit, the lean (or the axis) and the bulge raster of a face; kept with the wall and in ``wall.json``."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    progress = as_progress(progress)
    w, entry = walls.need_face(chunk, wid, eid)
    frame = _frame(entry)
    progress(0.0, t("Lettura del rilievo della faccia", "Reading the relief of the face"))
    d, profile = read_relief(chunk, entry)
    tr = profile["transform"]
    warning = band_contact(d, entry)  # on the whole relief, before what lies behind is set aside
    behind = second_surface(d)
    if behind is not None:  # two structures within the band: the face is the larger, the other is set aside
        aside = (d < behind["threshold"]) if behind["side"] == "back" else (d >= behind["threshold"])
        d = np.where(np.isfinite(d) & aside, np.nan, d)
    rows, cols = _fit_sample(d, max_points)
    if len(rows) < 100:
        raise NotReady(t("La faccia ha troppo poca superficie del modello per misurarne la forma.",
                         "The face has too little of the model's surface to measure its shape."))
    u, v = cell_uv(tr, rows, cols)
    pts = frame.point(u, v, d[rows, cols])
    origin = pts.mean(axis=0)
    progress(0.2, t("Adattamento della superficie", "Fitting the surface"))
    result = {"surface": frame.kind, "points": int(np.isfinite(d).sum()), "fitted": int(len(rows)),
              "resolution": float(entry.get("resolution") or abs(tr.a)), "made": _now()}
    if frame.kind == "plane":
        f = robust_plane(pts - origin)
        n = f["normal"] if f["normal"] @ frame.normal > 0 else -f["normal"]
        centre = f["centre"] + origin
        result.update(lean_of(n), plane={"centre": centre.tolist(), "normal": n.tolist()}, rms_cm=100.0 * f["rms"])
        _v0, _v1 = entry["bounds"][1], entry["bounds"][3]
        limit = max(NOT_PLANE_MIN, NOT_SURFACE_SHARE * (_v1 - _v0))
        result.update(lean_reliable=f["rms"] <= limit, surface_limit_cm=100.0 * limit)

        def distance(p, u=None):
            return (p - centre) @ n
    elif frame.kind == "path":
        distance = _path_fit(frame, entry, u, pts, result)
    else:
        f = robust_cylinder(pts, frame.axis, frame.centre, frame.radius)
        axis, centre, radius = f["axis"], f["centre"], f["radius"]
        deg, az = tilt(axis)
        result.update(axis_deg=deg, axis_azimuth=az, lean_cm_per_m=float(100.0 * np.tan(np.radians(deg))),
                      radius=radius, inside=bool(frame.inside),
                      cylinder={"centre": centre.tolist(), "axis": axis.tolist(), "radius": radius},
                      rms_cm=100.0 * f["rms"])
        limit = max(NOT_CYLINDER_MIN, NOT_SURFACE_SHARE * radius)
        oor_limit = max(OUT_OF_ROUND_MIN, OUT_OF_ROUND_SHARE * radius)
        rings = _rings_by_height(chunk, frame, entry, centre, axis, radius)  # the radius by height, from the slices
        oor = float(np.median([c["out_of_round"] for c in rings])) if rings else None
        why = (["rms"] if f["rms"] > limit else []) + (["out_of_round"] if oor is not None and oor > oor_limit else [])
        ring_r = float(np.median([c["radius"] for c in rings])) if rings else None
        if ring_r is not None and abs(radius - ring_r) > max(RINGS_AGREE_MIN, RINGS_AGREE_SHARE * ring_r):
            why.append("rings")  # the fit took another surface in the band (a structure around the tower)
        failed, notes = check_rings(rings)
        result.update(lean_reliable=not why, surface_limit_cm=100.0 * limit, rings=rings, not_cylinder_by=why,
                      out_of_round_cm=None if oor is None else 100.0 * oor, out_of_round_limit_cm=100.0 * oor_limit,
                      rings_radius=ring_r, rings_reliable=not failed, rings_note=notes, failed_heights=failed)
        sign = -1.0 if frame.inside else 1.0

        def distance(p, u=None):
            q = p - centre
            radial = q - (q @ axis)[:, None] * axis
            return sign * (np.linalg.norm(radial, axis=1) - radius)
    if warning is not None:
        result["band_warning"] = warning
    if behind is not None:
        result["behind"] = behind
    progress(0.5, t("Carta dello spanciamento", "Bulge map"))
    bulge = np.full(d.shape, np.nan, np.float32)
    for r0 in range(0, d.shape[0], BLOCK):
        block = d[r0:r0 + BLOCK]
        rr, cc = np.nonzero(np.isfinite(block))
        if not len(rr):
            continue
        uu, vv = cell_uv(tr, rr + r0, cc)
        bulge[rr + r0, cc] = 100.0 * distance(frame.point(uu, vv, block[rr, cc]), uu)
    path = walls.face_folder(chunk, w["id"], entry["id"]) / "bulge.tif"
    _write_raster(path, bulge, profile, {"units": "cm", "ppg_masonry": "bulge", "surface": frame.kind,
                                         "sign": "positive towards the viewer"})
    finite = bulge[np.isfinite(bulge)]
    lo, hi = np.percentile(finite, [0.5, 99.5])
    if frame.kind == "path":  # the rms of the whole face: of the distances from the plane of each stretch
        result["rms_cm"] = float(np.sqrt(np.mean(np.square(finite, dtype=np.float64))))
    result.update(bulge=str(path.relative_to(chunk.data_dir)), bulge_min_cm=float(lo), bulge_max_cm=float(hi),
                  bulge_p90_cm=float(np.percentile(np.abs(finite), 90)))
    walls.set_result(chunk, w["id"], entry["id"], "shape", result)
    progress(1.0, t("Forma della faccia misurata", "Shape of the face measured"))
    return result


BAND_CELLS = 2  # a surface within this many cells of the band's edge touches it


def band_contact(d: np.ndarray, entry: dict) -> dict | None:
    """Where the surface of the face touches the edge of its depth band (within ``BAND_CELLS`` cells of it): the part
    of the wall beyond the band is missing from the face, and the fit and the bulge do not see it. ``{"front": n,
    "back": n, "share": fraction of the surface}``, or None when it does not touch (or touches in fewer than 10 cells
    and 0.1 % of them)."""
    lo, hi = entry.get("depth") or (-np.inf, np.inf)
    res = float(entry.get("resolution") or 0.0)
    ok = np.isfinite(d)
    n = int(ok.sum())
    if not n or res <= 0:
        return None
    vals = d[ok]
    front = int((vals >= hi - BAND_CELLS * res).sum()) if np.isfinite(hi) else 0
    back = int((vals <= lo + BAND_CELLS * res).sum()) if np.isfinite(lo) else 0
    if front + back < max(10, 0.001 * n):
        return None
    return {"front": front, "back": back, "share": float((front + back) / n),
            "depth": [float(lo), float(hi)]}


SECOND_SURFACE_GAP = 0.10  # two surfaces of the face more than this apart in depth are two structures


def second_surface(d: np.ndarray, bin_m: float = 0.01) -> dict | None:
    """A second surface within the face's depth band: behind it (a set-back storey, the wall behind a parapet, a
    risega) or in front of it (a board, a bush, a scaffold): two modes of the depths more than ``SECOND_SURFACE_GAP``
    apart, each holding at least 10 % of the cells, with a valley between them below half the smaller one. The face
    is the mode with more cells (on a tie within 5 %, the one in front); the other is set aside. ``{"threshold": depth
    of the valley, "side": "back" or "front" (where the surface set aside lies), "cells", "share" (of the surface set
    aside), "gap": distance of the modes (m), "comparable": the two within 5 %}`` - or None."""
    vals = d[np.isfinite(d)]
    if vals.size < 100 or np.ptp(vals) < SECOND_SURFACE_GAP:
        return None
    edges = np.arange(vals.min(), vals.max() + bin_m, bin_m)
    if len(edges) < 4:
        return None
    hist, edges = np.histogram(vals, bins=edges)
    hist = np.convolve(hist, np.array([1, 2, 3, 2, 1]) / 9.0, mode="same")
    centres = (edges[:-1] + edges[1:]) / 2
    peaks = [i for i in range(len(hist)) if hist[i] > 0 and hist[i] >= hist[max(i - 1, 0)]
             and hist[i] >= hist[min(i + 1, len(hist) - 1)]]
    gap_bins = int(round(SECOND_SURFACE_GAP / bin_m))
    best = None
    for a in peaks:
        for b in peaks:
            if b - a <= gap_bins:
                continue
            valley = a + int(np.argmin(hist[a:b + 1]))
            if hist[valley] >= 0.5 * min(hist[a], hist[b]):
                continue
            back = float((vals < centres[valley]).sum())
            front = vals.size - back
            if min(back, front) < 0.1 * vals.size:
                continue
            score = min(hist[a], hist[b]) - hist[valley]
            if best is None or score > best[0]:
                best = (score, valley, back, centres[b] - centres[a])
    if best is None:
        return None
    _score, valley, back, gap = best
    front = vals.size - back
    comparable = abs(back - front) <= 0.05 * vals.size
    side = "back" if comparable or front > back else "front"
    cells = back if side == "back" else front
    return {"threshold": float(centres[valley]), "side": side, "cells": int(cells),
            "share": float(cells / vals.size), "gap": float(gap), "comparable": bool(comparable)}


def behind_text(b: dict) -> str:
    front = b.get("side") == "front"
    where_it = "davanti alla" if front else "dietro la"
    where_en = "in front of" if front else "behind"
    side_it = "più avanti" if front else "più indietro"
    side_en = "further forward" if front else "further back"
    tie = t(" Le due superfici hanno quasi le stesse celle: è stata tenuta quella davanti.",
            " The two surfaces have almost as many cells: the one in front was kept.") if b.get("comparable") else ""
    return t(f"Attenzione: {where_it} faccia, nella fascia di profondità, c'è una seconda superficie "
             f"{num(100 * b['gap'], 0)} cm {side_it} ({num(100 * b['share'], 0)} % delle celle): lasciata fuori "
             "dall'adattamento e dalla carta dello spanciamento. Se è parte della faccia, rifai la faccia con una "
             "fascia diversa." + tie,
             f"Warning: {where_en} the face, within the depth band, there is a second surface {num(100 * b['gap'], 0)}"
             f" cm {side_en} ({num(100 * b['share'], 0)} % of the cells): left out of the fit and of the bulge map. "
             "If it is part of the face, make the face again with another band." + tie)


def band_text(w: dict) -> str:
    sides = []
    if w.get("front"):
        sides.append(t("davanti", "in front"))
    if w.get("back"):
        sides.append(t("dietro", "behind"))
    where = t(" e ", " and ").join(sides)
    return t(f"Attenzione: la superficie tocca il limite della fascia di profondità ({where}) nel "
             f"{num(100 * w['share'], 1)} % delle celle: una parte del muro può restare fuori. Rifai la faccia con "
             "una fascia più larga.",
             f"Warning: the surface touches the edge of the depth band ({where}) in {num(100 * w['share'], 1)} % of "
             "the cells: part of the wall may be left out. Make the face again with a wider band.")


def _rings_by_height(chunk, frame, entry, centre, axis, radius, levels: int = 5) -> list[dict]:
    """The circles of the model's slices at ``levels`` heights over a cylindrical face: radius, out-of-round, arc. Each
    ring is looked for around the fitted axis at its own height (``centre`` + ``axis`` x (h - z) / axis_z); an axis
    nearly horizontal (axis_z under 0.5) gives way to the face's frame."""
    from .faces import slice_circle

    centre, axis = np.asarray(centre, np.float64), np.asarray(axis, np.float64)
    out = []
    for h in default_heights(frame, entry, levels):
        if axis[2] >= 0.5:
            at = centre + axis * (h - centre[2]) / axis[2]
        else:
            fa = np.asarray(frame.axis, np.float64)
            at = frame.centre + fa * (h - frame.centre[2]) / fa[2] if abs(fa[2]) > 1e-6 else frame.centre
        try:
            c = slice_circle(chunk, h, near=(np.asarray(at)[:2], radius))
        except (NotReady, ValueError):
            continue
        out.append({k: c[k] for k in ("height", "radius", "out_of_round", "coverage", "pieces", "points")})
    return out


AXIS_MAX_DEG = 10.0  # an axis inclined more than this is not taken as a tower's lean without a second look
RING_JUMP = 0.20  # the radius changing more than this between two heights: one of the rings is not the tower's
RING_BAD_SHARE, RING_BAD_FACTOR = 0.15, 3.0  # a ring this much out of round (of r, of the roundest ring): not the tower


def check_rings(rings: list[dict]) -> tuple[list[float], list[str]]:
    """The rings that are not the tower's: ``(heights, notes)``. Contamination (the ground, a collapse at the foot, a
    structure taken in) is told from the tower's own ovality: a ring is out when it is out of round by more than
    max(15 % of its radius, 3 x the smallest out-of-round of the rings, 10 cm) - an oval tower has all its rings oval
    alike - a ring whose radius is more than 20 % from the median radius of the rings, and, where the radius changes by
    more than 20 % between two heights, the ring of the two farther from the median radius."""
    bad, notes = [], []
    if not rings:
        return bad, notes
    med = float(np.median([c["radius"] for c in rings]))
    least = float(min(c["out_of_round"] for c in rings))
    for c in rings:
        if c["out_of_round"] > max(RING_BAD_SHARE * c["radius"], RING_BAD_FACTOR * least, OUT_OF_ROUND_MIN):
            bad.append(c["height"])
            notes.append(t(f"anello a {num(c['height'], 1)} m fuori tondo di {metres(c['out_of_round'])}",
                           f"ring at {num(c['height'], 1)} m out of round by {metres(c['out_of_round'])}"))
    for c in rings:  # a radius far from the others' (a circle of the ground's bits): not the tower's either
        if c["height"] not in bad and abs(c["radius"] - med) > RING_JUMP * med:
            bad.append(c["height"])
            notes.append(t(f"anello a {num(c['height'], 1)} m di raggio {metres(c['radius'])} contro "
                           f"{metres(med)} degli altri", f"ring at {num(c['height'], 1)} m of radius "
                           f"{metres(c['radius'])} against {metres(med)} of the others"))
    ordered = sorted(rings, key=lambda c: c["height"])
    for a, b in zip(ordered[:-1], ordered[1:]):
        if abs(b["radius"] - a["radius"]) > RING_JUMP * min(a["radius"], b["radius"]):
            notes.append(t(f"raggio da {metres(a['radius'])} a {metres(b['radius'])} fra {num(a['height'], 1)} e "
                           f"{num(b['height'], 1)} m", f"radius from {metres(a['radius'])} to {metres(b['radius'])} "
                           f"between {num(a['height'], 1)} and {num(b['height'], 1)} m"))
            worse = a if abs(a["radius"] - med) > abs(b["radius"] - med) else b
            if worse["height"] not in bad:
                bad.append(worse["height"])
    return sorted(bad), notes


def rings_text(r: dict) -> str:
    """The note on the rings of a face or of a tower's axis, when some are not the tower's."""
    notes = r.get("rings_note") or r.get("note") or []
    if not notes:
        return ""
    heights = ", ".join(num(h, 1) for h in r.get("failed_heights") or [])
    return t(f"Asse non affidabile: {'; '.join(notes)}." + (f" Quote da evitare (scegli quote sopra il terreno): "
                                                            f"{heights}." if heights else ""),
             f"Axis not reliable: {'; '.join(notes)}." + (f" Heights to avoid (choose heights above the ground): "
                                                          f"{heights}." if heights else ""))


def surface_text(r: dict) -> str:
    """What a fit that is not the surface says: oval or battered, the radius by height; or not a plane."""
    if r.get("lean_reliable", True):
        return ""
    if r.get("surface") == "plane":
        return t(f"La superficie non è piana (rms {num(r.get('rms_cm', 0), 1)} cm oltre "
                 f"{num(r.get('surface_limit_cm', 0), 1)} cm): lo strapiombo non è affidabile; la carta dello "
                 "spanciamento è la distanza dal piano migliore.",
                 f"The surface is not a plane (rms {num(r.get('rms_cm', 0), 1)} cm over "
                 f"{num(r.get('surface_limit_cm', 0), 1)} cm): the lean is not reliable; the bulge map is the distance "
                 "from the best plane.")
    rings = r.get("rings") or []
    by_h = "; ".join(f"{num(c['height'], 2)}: {metres(c['radius'])} ({t('fuori tondo', 'out-of-round')} "
                     f"{cm(c['out_of_round'])})" for c in rings)
    why = r.get("not_cylinder_by") or ["rms"]
    if why == ["rings"]:
        return t(f"Il cilindro adattato (r {metres(r.get('radius'))}) non concorda con gli anelli (r "
                 f"{metres(r.get('rings_radius'))}): un'altra superficie nella fascia? L'inclinazione dell'asse non è "
                 "affidabile; restringi la fascia della faccia.",
                 f"The fitted cylinder (r {metres(r.get('radius'))}) does not agree with the rings (r "
                 f"{metres(r.get('rings_radius'))}): another surface in the band? The axis' inclination is not "
                 "reliable; narrow the face's band.")
    because_it, because_en = [], []
    if "rms" in why:
        because_it.append(f"rms dell'adattamento {num(r.get('rms_cm', 0), 1)} cm oltre "
                          f"{num(r.get('surface_limit_cm', 0), 1)} cm")
        because_en.append(f"rms of the fit {num(r.get('rms_cm', 0), 1)} cm over {num(r.get('surface_limit_cm', 0), 1)}"
                          " cm")
    if "out_of_round" in why:
        because_it.append(f"fuori tondo mediano degli anelli {num(r.get('out_of_round_cm', 0), 1)} cm oltre "
                          f"{num(r.get('out_of_round_limit_cm', 0), 1)} cm")
        because_en.append(f"median out-of-round of the rings {num(r.get('out_of_round_cm', 0), 1)} cm over "
                          f"{num(r.get('out_of_round_limit_cm', 0), 1)} cm")
    if "rings" in why:
        because_it.append(f"il cilindro adattato (r {metres(r.get('radius'))}) non concorda con gli anelli (r "
                          f"{metres(r.get('rings_radius'))}): un'altra superficie nella fascia?")
        because_en.append(f"the fitted cylinder (r {metres(r.get('radius'))}) does not agree with the rings (r "
                          f"{metres(r.get('rings_radius'))}): another surface in the band?")
    return t(f"La superficie non è un cilindro (ovale o a scarpa: {'; '.join(because_it)}): l'inclinazione dell'asse "
             "non è affidabile; la carta dello spanciamento è la distanza dal cilindro migliore."
             + (f" Raggio per quota: {by_h}." if by_h else ""),
             f"The surface is not a cylinder (oval or battered: {'; '.join(because_en)}): the axis' inclination is "
             "not reliable; the bulge map is the distance from the best cylinder."
             + (f" Radius by height: {by_h}." if by_h else ""))


def lean_phrase(r: dict) -> str:
    """The lean of a plane (a face or a stretch of a wall traced on the plan) in a few words, without a capital."""
    deg = r.get("lean_deg") or 0.0
    if deg < 0.05:
        return t("a piombo (entro 0,05°)", "plumb (within 0.05°)")
    if r.get("lean_toward") == "out":
        return t(f"strapiombo {degrees(deg)} ({num(r['lean_cm_per_m'], 1)} cm/m) verso "
                 f"{azimuth(r.get('lean_azimuth'))} (verso chi guarda)",
                 f"overhang {degrees(deg)} ({num(r['lean_cm_per_m'], 1)} cm/m) towards "
                 f"{azimuth(r.get('lean_azimuth'))} (towards the viewer)")
    return t(f"fuori piombo all'indietro {degrees(deg)} ({num(r['lean_cm_per_m'], 1)} cm/m) verso "
             f"{azimuth(r.get('lean_azimuth'))} (lontano da chi guarda)",
             f"leaning back {degrees(deg)} ({num(r['lean_cm_per_m'], 1)} cm/m) towards "
             f"{azimuth(r.get('lean_azimuth'))} (away from the viewer)")


def segment_text(sg: dict) -> str:
    """One stretch of a wall traced on the plan: its lean, or why it has none."""
    head = t(f"Tratto {sg['n']}", f"Stretch {sg['n']}")
    if "plane" not in sg:
        return head + t(f": troppo poca superficie per misurarlo ({sg.get('fitted', 0)} celle); lo spanciamento vi è "
                        "misurato dal piano del tratto vicino.", f": too little surface to measure it "
                        f"({sg.get('fitted', 0)} cells); its bulge is measured from the plane of the stretch next to "
                        "it.")
    text = f"{head}: {lean_phrase(sg)}, " + t(f"guarda verso {azimuth(sg.get('facing_azimuth'))}",
                                              f"facing {azimuth(sg.get('facing_azimuth'))}")
    if not sg.get("lean_reliable", True):
        text += t(f" - non affidabile: il tratto non è piano (rms {num(sg.get('rms_cm', 0), 1)} cm oltre "
                  f"{num(sg.get('surface_limit_cm', 0), 1)} cm)", f" - not reliable: the stretch is not a plane "
                  f"(rms {num(sg.get('rms_cm', 0), 1)} cm over {num(sg.get('surface_limit_cm', 0), 1)} cm)")
    return text + "."


def path_lines(r: dict) -> list[str]:
    """The shape of a face along a wall traced on the plan: a line per stretch, a line per corner."""
    lines = [segment_text(sg) for sg in r.get("segments") or []]
    for c in r.get("corners") or []:
        measured = c.get("measured_deg")
        lines.append(t(f"Angolo dopo il tratto {c['after']}: tracciato {degrees(c['traced_deg'])}, angolo misurato "
                       + (degrees(measured) if measured is not None else "-") + " (positivo a sinistra).",
                       f"Corner after stretch {c['after']}: traced {degrees(c['traced_deg'])}, measured angle "
                       + (degrees(measured) if measured is not None else "-") + " (positive to the left)."))
    return lines


def signed_cm(value) -> str:
    """``+7,0 cm`` / ``-0,3 cm``."""
    if value is None:
        return "-"
    x = float(value) * 100.0
    return f"{'-' if x < 0 and round(x, 1) != 0 else '+'}{num(abs(x), 1)} cm"


def summary_text(r: dict) -> str:
    """The shape of a face in words, for the pane and the log."""
    if not r:
        return t("Forma non ancora misurata.", "Shape not measured yet.")
    lines = []
    if r.get("surface") == "path":
        lines += path_lines(r)
    elif r.get("surface") == "plane":
        deg = r.get("lean_deg") or 0.0
        if deg < 0.05:
            lines.append(t("A piombo (entro 0,05°).", "Plumb (within 0.05°)."))
        elif r.get("lean_toward") == "out":
            lines.append(t(f"Strapiombo {degrees(deg)} ({num(r['lean_cm_per_m'], 1)} cm/m) verso "
                           f"{azimuth(r.get('lean_azimuth'))} (verso chi guarda).",
                           f"Overhang {degrees(deg)} ({num(r['lean_cm_per_m'], 1)} cm/m) towards "
                           f"{azimuth(r.get('lean_azimuth'))} (towards the viewer)."))
        else:
            lines.append(t(f"Fuori piombo all'indietro {degrees(deg)} ({num(r['lean_cm_per_m'], 1)} cm/m) verso "
                           f"{azimuth(r.get('lean_azimuth'))} (lontano da chi guarda).",
                           f"Leaning back {degrees(deg)} ({num(r['lean_cm_per_m'], 1)} cm/m) towards "
                           f"{azimuth(r.get('lean_azimuth'))} (away from the viewer)."))
    else:
        lines.append(t(f"Asse del cilindro inclinato {degrees(r.get('axis_deg'))} ({num(r['lean_cm_per_m'], 1)} cm/m) "
                       f"verso {azimuth(r.get('axis_azimuth'))}; raggio {metres(r.get('radius'))}.",
                       f"Axis of the cylinder inclined {degrees(r.get('axis_deg'))} ({num(r['lean_cm_per_m'], 1)} "
                       f"cm/m) towards {azimuth(r.get('axis_azimuth'))}; radius {metres(r.get('radius'))}."))
    if not r.get("lean_reliable", True) and r.get("surface") != "path":
        lines[-1] = lines[-1].rstrip(".") + t(" (non affidabile).", " (not reliable).")
        lines.append(surface_text(r))
    if r.get("rings_note"):
        lines.append(rings_text(r))
    if r.get("band_warning"):
        lines.append(band_text(r["band_warning"]))
    if r.get("behind"):
        lines.append(behind_text(r["behind"]))
    lo, hi = r.get("bulge_min_cm"), r.get("bulge_max_cm")
    if lo is not None:
        lines.append(t(f"Spanciamento (scarto dalla superficie adattata, verso chi guarda): da {signed_cm(lo / 100)} "
                       f"a {signed_cm(hi / 100)}, rms {num(r.get('rms_cm', 0), 1)} cm su {r.get('points', 0)} celle.",
                       f"Bulge (distance from the fitted surface, towards the viewer): from {signed_cm(lo / 100)} "
                       f"to {signed_cm(hi / 100)}, rms {num(r.get('rms_cm', 0), 1)} cm over {r.get('points', 0)} "
                       f"cells."))
    return "\n".join(lines)


# ------------------------------------------------------------------ sections
def _v_at_height(frame, u: float, h: float) -> float:
    """The ``v`` of the face at ``u`` whose surface point (``d`` = 0) is at the world height ``h``."""
    p0 = frame.point(np.array([u]), np.array([0.0]), np.array([0.0]))[0]
    p1 = frame.point(np.array([u]), np.array([1.0]), np.array([0.0]))[0]
    dz = p1[2] - p0[2]
    if abs(dz) < 1e-6:
        raise NotReady(t("La faccia è orizzontale: le sezioni orizzontali non la tagliano.",
                         "The face is horizontal: horizontal sections do not cut it."))
    return float((h - p0[2]) / dz)


def _station_ray(frame, u: float, h: float):
    """The horizontal line of the station ``u`` at the height ``h``: a point on the face's surface (``d`` = 0) and the
    horizontal direction towards the viewer."""
    v = _v_at_height(frame, u, h)
    p = frame.point(np.array([u]), np.array([v]), np.array([0.0]))[0]
    view = frame.view(np.array([u]), np.array([v]))[0]
    hor = np.array([view[0], view[1]])
    norm = np.linalg.norm(hor)
    if norm < 1e-9:
        raise NotReady(t("La faccia guarda in alto o in basso: niente stazioni orizzontali.",
                         "The face looks up or down: no horizontal stations."))
    return p[:2], hor / norm


def _crossings(lines: list[np.ndarray], p: np.ndarray, n: np.ndarray, reach: float) -> list[float]:
    """The distances along ``n`` from ``p`` where the line through them meets ``lines`` (within ``reach``)."""
    out = []
    for line in lines:
        a, b = line[:-1], line[1:]
        e = b - a
        den = n[0] * (-e[:, 1]) - n[1] * (-e[:, 0])
        ok = np.abs(den) > 1e-12
        if not ok.any():
            continue
        w = a - p
        s = (w[:, 0] * (-e[:, 1]) - w[:, 1] * (-e[:, 0])) / np.where(ok, den, 1.0)
        tt = (n[0] * w[:, 1] - n[1] * w[:, 0]) / np.where(ok, den, 1.0)
        hit = ok & (tt >= -1e-9) & (tt <= 1 + 1e-9) & (np.abs(s) <= reach)
        out += [float(x) for x in s[hit]]
    return out


def _crossing(lines, p, n, reach, surface: float | None = None, front: float = np.inf) -> float | None:
    """The crossing of the face's own surface at a station: the one nearest to the depth ``surface`` the face's relief
    has there (within 10 cm), else the one nearest to the viewer within the band (not beyond ``front``) - never a
    surface behind the face, such as the back of a thick wall traced on its axis."""
    cands = [c for c in _crossings(lines, p, n, reach) if c <= front + 0.02]
    if not cands:
        return None
    if surface is not None and np.isfinite(surface):
        best = min(cands, key=lambda c: abs(c - surface))
        if abs(best - surface) <= 0.10:
            return best
    return max(cands)


def _relief_at(d: np.ndarray, transform, u: float, v: float) -> float | None:
    col = int(np.floor((u - transform.c) / transform.a))
    row = int(np.floor((v - transform.f) / transform.e))
    if 0 <= row < d.shape[0] and 0 <= col < d.shape[1]:
        win = d[max(row - 1, 0):row + 2, max(col - 1, 0):col + 2]
        if np.isfinite(win).any():
            return float(np.nanmedian(win))
    return None


def _band(frame, entry: dict, h: float, reach: float):
    """The plan region of the face at the height ``h``: its ``u`` range, from ``reach`` behind its depth band to
    ``reach`` in front of it - along a wall traced on the plan, no deeper than the frame goes there (its
    ``min_depth_at`` and ``max_depth_at``: round a corner the frame ends where another part of the trace is as
    near)."""
    from shapely.geometry import Polygon

    u0, _v0, u1, _v1 = entry["bounds"]
    lo, hi = entry.get("depth") or (-0.5, 0.5)
    lo, hi = lo - reach, hi + reach
    if frame.kind == "cylinder" and frame.inside:
        hi = min(hi, frame.radius - 1e-3)
    us = np.linspace(u0, u1, 2 if frame.kind == "plane" else 90)
    if frame.kind == "path":  # every corner of the trace among the samples, the band a strip of quads round them
        from .path import runs

        us = np.unique(np.concatenate([us, [r["u1"] for r in runs(frame)[:-1] if u0 < r["u1"] < u1]]))
    vs = np.array([_v_at_height(frame, u, h) for u in us])
    if frame.kind == "path":  # within the frame round a corner: past it a point has no (u, d) of this place
        his = np.minimum(hi, np.asarray(frame.max_depth_at(us), np.float64))
        los = np.maximum(lo, np.asarray(frame.min_depth_at(us), np.float64))
    else:
        his, los = np.full(len(us), hi), np.full(len(us), lo)
    front = frame.point(us, vs, his)[:, :2]
    back = frame.point(us, vs, los)[:, :2]
    if frame.kind == "path":  # in front of a re-entrant corner the outline would cross itself
        from shapely.ops import unary_union

        quads = [Polygon([front[i], front[i + 1], back[i + 1], back[i]]).buffer(0) for i in range(len(us) - 1)]
        return unary_union([q for q in quads if not q.is_empty])
    return Polygon(np.vstack([front, back[::-1]])).buffer(0)


def _clip(lines, region) -> list[np.ndarray]:
    from shapely.geometry import LineString

    out = []
    for line in lines:
        if len(line) < 2:
            continue
        g = LineString(line).intersection(region)
        for part in getattr(g, "geoms", [g]):
            if not part.is_empty and part.geom_type == "LineString" and len(part.coords) > 1:
                out.append(np.asarray(part.coords)[:, :2])
    return out


def default_heights(frame, entry: dict, n: int = 4) -> list[float]:
    u0, v0, u1, v1 = entry["bounds"]
    um = (u0 + u1) / 2
    z = frame.point(np.array([um, um]), np.array([v0, v1]), np.zeros(2))[:, 2]
    lo, hi = float(z.min()), float(z.max())
    return [lo + f * (hi - lo) for f in np.linspace(0.1, 0.9, n)]


def default_stations(entry: dict, n: int = 3) -> list[float]:
    u0, _v0, u1, _v1 = entry["bounds"]
    return [u0 + (u1 - u0) * (2 * k + 1) / (2 * n) for k in range(n)]


COLOURS = ("#d62728", "#1f77b4", "#2ca02c", "#9467bd", "#ff7f0e", "#8c564b", "#e377c2", "#17becf", "#7f7f7f")


def default_reach(entry: dict) -> float:
    """How far from the face a section's line is looked for: the face's depth band (in front and behind), 1 m at
    least - a battered tower's face lies far from its trace at the top."""
    lo, hi = entry.get("depth") or (-0.5, 0.5)
    return max(1.0, abs(float(hi)) + abs(float(lo)))


def sections(chunk, wid: str, eid: str | None = None, heights=None, stations=None, reach: float | None = None,
             progress=None) -> dict:
    """Horizontal sections of the model at ``heights`` (world) around the face, stacked in ``sezioni.dxf`` (each line
    at its height, layer ``SEZIONE_<i>`` from the lowest; the stations on ``STAZIONI``, the offsets on ``TESTI``) and
    ``sezioni.svg`` (the plan), with the offsets between them at ``stations`` (``u`` along the face): the distance of
    each section from the lowest one along the horizontal towards the viewer (metres, positive towards the viewer).
    ``reach`` None: :func:`default_reach`."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    from .faces import slice_rings

    progress = as_progress(progress)
    w, entry = walls.need_face(chunk, wid, eid)
    frame = _frame(entry)
    reach = float(reach) if reach else default_reach(entry)
    heights = sorted(float(h) for h in (heights if heights else default_heights(frame, entry)))
    stations = [float(s) for s in (stations if stations else default_stations(entry))]
    cuts = []
    for i, h in enumerate(heights):
        progress(0.8 * i / len(heights), t(f"Sezione a quota {num(h, 3)}", f"Section at height {num(h, 3)}"))
        cuts.append(_clip(slice_rings(chunk, h), _band(frame, entry, h, reach)))
    try:
        relief, profile = read_relief(chunk, entry)
        rtr = profile["transform"]
    except NotReady:
        relief = rtr = None
    front = float((entry.get("depth") or (-np.inf, np.inf))[1])
    out_stations, chosen = [], []
    for u in stations:
        found = []
        for h, lines in zip(heights, cuts):
            p, n = _station_ray(frame, u, h)
            surface = None if relief is None else _relief_at(relief, rtr, u, _v_at_height(frame, u, h))
            s_ = _crossing(lines, p, n, reach, surface, front)
            found.append((h, p, n, s_))
        ref = next(((f[0], f[3]) for f in found if f[3] is not None), (None, None))
        if ref[1] is not None:  # the face at the lowest section: where a trace on the face would be
            chosen.append(ref[1])
        offsets = []
        for h, p, n, s_ in found:
            pos = None if s_ is None else p + s_ * n
            offsets.append({"height": h, "d": s_, "offset": None if s_ is None or ref[1] is None else s_ - ref[1],
                            "point": None if pos is None else [float(pos[0]), float(pos[1]), h]})
        out_stations.append({"u": u, "offsets": offsets, "reference_height": ref[0]})
    warnings = []
    if chosen and float(np.median(np.abs(chosen))) > TRACE_OFF:
        warnings.append(t(f"La faccia sta in media {num(100 * float(np.median(chosen)), 0)} cm dalla traccia: la "
                          "traccia non è sulla faccia (forse sull'asse del muro). Gli scarti sono misurati sulla "
                          "superficie che la faccia vede.", f"The face lies {num(100 * float(np.median(chosen)), 0)} "
                          "cm from the trace on average: the trace is not on the face (perhaps on the wall's axis). "
                          "The "
                          "offsets are measured on the surface the face sees."))
    folder = walls.face_folder(chunk, w["id"], entry["id"])
    folder.mkdir(parents=True, exist_ok=True)
    progress(0.85, t("Scrittura di DXF e SVG", "Writing the DXF and the SVG"))
    dxf = _sections_dxf(folder / "sezioni.dxf", heights, cuts, out_stations, frame, reach)
    svg = _sections_svg(folder / "sezioni.svg", heights, cuts, out_stations, frame, reach, entry.get("name", ""))
    result = {"heights": heights, "stations": out_stations, "reach": reach, "made": _now(), "warnings": warnings,
              "dxf": str(dxf.relative_to(chunk.data_dir)), "svg": str(svg.relative_to(chunk.data_dir)),
              "lines": [len(c) for c in cuts]}
    (folder / "sezioni.json").write_text(json.dumps(result, indent=1))
    walls.set_result(chunk, w["id"], entry["id"], "sections", result)
    progress(1.0, t("Sezioni scritte", "Sections written"))
    return result


def _station_lines(frame, stations, h, reach):
    out = []
    for st in stations:
        p, n = _station_ray(frame, st["u"], h)
        out.append((st, p - reach * n, p + reach * n))
    return out


def _sections_dxf(path, heights, cuts, stations, frame, reach):
    import ezdxf

    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.M
    msp = doc.modelspace()
    for i, (h, lines) in enumerate(zip(heights, cuts)):
        name = f"SEZIONE_{i}"
        doc.layers.add(name, color=(i % 6) + 1).description = f"z = {h:.3f}"
        for line in lines:
            msp.add_polyline3d([(float(x), float(y), h) for x, y in line], dxfattribs={"layer": name})
    doc.layers.add("STAZIONI", color=7)
    doc.layers.add("TESTI", color=7)
    size = max(0.03, reach / 12)
    for st, a, b in _station_lines(frame, stations, heights[0], reach):
        msp.add_line((a[0], a[1], heights[0]), (b[0], b[1], heights[0]), dxfattribs={"layer": "STAZIONI"})
        label = ", ".join(f"{num(o['height'], 2)}: {signed_cm(o['offset'])}" for o in st["offsets"])
        msp.add_text(f"u {num(st['u'], 2)} - {label}", height=size,
                     dxfattribs={"layer": "TESTI"}).set_placement((b[0], b[1], heights[0]))
    doc.saveas(path)
    return path


def _nice(x: float) -> float:
    """The largest of 1, 2, 5 x 10^n not above ``x`` (1 at least)."""
    if x <= 1:
        return 1.0
    e = 10 ** np.floor(np.log10(x))
    return float(max(m * e for m in (1, 2, 5) if m * e <= x))


def _sections_svg(path, heights, cuts, stations, frame, reach, title):
    """The sections drawn along the face: ``u`` across the page, the distance towards the viewer upwards, exaggerated
    (the offsets of a wall are centimetres on metres); the stations as dashed lines with the offset of the highest
    section from the lowest."""
    from xml.sax.saxutils import escape

    drawn = []  # per section: polylines of (u, d)
    for h, lines in zip(heights, cuts):
        parts_h = []
        for line in lines:
            uvd = frame.coords(np.column_stack([line, np.full(len(line), h)]))
            ud = uvd[:, [0, 2]]
            bad = ~np.isfinite(ud).all(axis=1)
            if bad.any():  # a point the frame does not hold (past the end of a traced wall's frame): split there
                cuts_at = np.nonzero(bad)[0]
                pieces = [p[np.isfinite(p).all(axis=1)] for p in np.split(ud, cuts_at)]
                parts_h += [p for p in pieces if len(p) > 1]
                continue
            if frame.kind == "cylinder":  # a line across the seam of the development is cut there
                jumps = np.nonzero(np.abs(np.diff(ud[:, 0])) > np.pi * frame.radius)[0]
                parts_h += [p for p in np.split(ud, jumps + 1) if len(p) > 1]
            else:
                parts_h.append(ud)
        drawn.append(parts_h)
    allp = np.vstack([p for d in drawn for p in d] + [np.array([[st["u"], 0.0] for st in stations])])
    u0, u1 = float(allp[:, 0].min()), float(allp[:, 0].max())
    d0, d1 = (np.percentile(allp[:, 1], [0.5, 99.5]) if len(allp) > 10 else (allp[:, 1].min(), allp[:, 1].max()))
    d0, d1 = float(min(d0, 0.0)), float(max(d1, 0.0))
    width = 1000.0
    k = (width - 80) / max(u1 - u0, 1e-3)
    exaggeration = _nice(0.3 * (u1 - u0) / max(d1 - d0, 1e-4))
    pad = 0.15 * (d1 - d0 + 1e-3)
    d0, d1 = d0 - pad, d1 + pad
    plot = (d1 - d0) * k * exaggeration
    height = plot + 120 + 22 * (len(heights) + 1)
    axes = t("lungo la faccia (u) e verso chi guarda (d), d esagerata", "along the face (u) and towards the viewer "
             "(d), d exaggerated")

    def x(u):
        return (u - u0) * k + 40

    def y(d):
        return (d1 - d) * k * exaggeration + 50

    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
             f'viewBox="0 0 {width:.0f} {height:.0f}" font-family="sans-serif" font-size="12">',
             '<rect width="100%" height="100%" fill="white"/>',
             f'<text x="40" y="24" font-size="14">{escape(t("Sezioni orizzontali", "Horizontal sections"))}'
             f' - {escape(title)}</text>',
             f'<text x="40" y="40">{escape(axes)} x{num(exaggeration, 0)}</text>']
    parts.append(f'<line x1="{x(u0):.2f}" y1="{y(0):.2f}" x2="{x(u1):.2f}" y2="{y(0):.2f}" stroke="#aaa"/>')
    for i, lines in enumerate(drawn):
        colour = COLOURS[i % len(COLOURS)]
        for line in lines:
            pts = " ".join(f"{x(p[0]):.2f},{y(p[1]):.2f}" for p in line)
            parts.append(f'<polyline fill="none" stroke="{colour}" stroke-width="1.6" points="{pts}"/>')
    for st in stations:
        parts.append(f'<line x1="{x(st["u"]):.2f}" y1="50" x2="{x(st["u"]):.2f}" y2="{plot + 50:.2f}" stroke="#444" '
                     'stroke-dasharray="4 3"/>')
        last = next((o for o in reversed(st["offsets"]) if o["offset"] is not None), None)
        if last is not None:
            parts.append(f'<text x="{x(st["u"]) + 4:.2f}" y="{plot + 66:.2f}">u {escape(num(st["u"], 2))}: '
                         f'{escape(signed_cm(last["offset"]))}</text>')
    yy = plot + 100
    for i, h in enumerate(heights):
        colour = COLOURS[i % len(COLOURS)]
        parts.append(f'<line x1="40" y1="{yy - 4:.0f}" x2="70" y2="{yy - 4:.0f}" stroke="{colour}" stroke-width="3"/>')
        parts.append(f'<text x="78" y="{yy:.0f}">{escape(t("quota", "height"))} {escape(num(h, 3))} m</text>')
        yy += 22
    note = t("Scarti alle stazioni: dalla sezione più bassa a quella più alta, verso chi guarda",
             "Offsets at the stations: from the lowest section to the highest, towards the viewer")
    parts.append(f'<text x="40" y="{yy:.0f}">{escape(note)}</text>')
    parts.append("</svg>")
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


def sections_text(r: dict) -> str:
    lines = [t(f"Sezioni a {len(r['heights'])} quote: ", f"Sections at {len(r['heights'])} heights: ")
             + ", ".join(num(h, 2) for h in r["heights"])]
    for st in r["stations"]:
        ref = st.get("reference_height")
        offs = [o for o in st["offsets"] if o["height"] != ref]
        line = f"u {num(st['u'], 2)} m: " + ", ".join(f"{num(o['height'], 2)} {signed_cm(o['offset'])}" for o in offs)
        if ref is None:
            line = f"u {num(st['u'], 2)} m: " + t("nessuna sezione incontra la faccia",
                                                   "no section meets the face")
        elif ref != r["heights"][0]:
            line += t(f" (dalla sezione a quota {num(ref, 2)}: la più bassa non incontra la faccia)",
                      f" (from the section at {num(ref, 2)}: the lowest does not meet the face)")
        lines.append(line)
    lines += list(r.get("warnings") or [])
    return "\n".join(lines)


# ------------------------------------------------------------------ tower
def tower_axis(chunk, wid: str, heights=None, levels: int = 5, progress=None) -> dict:
    """The axis of a round tower from the circles fitted to horizontal sections at ``heights`` (world; default
    ``levels`` heights over the height of its cylindrical face): inclination from the vertical, direction of the
    top, cm/m; per height the centre, the radius, the out-of-round (spread of the radius, 0.5th to 99.5th
    percentile) and the rms of the fit. Kept with the wall."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    from .faces import slice_circle
    from .fit import line_through

    progress = as_progress(progress)
    w = walls.need(chunk, wid)
    near = None
    cyl = next((walls.with_bounds(chunk, e) for e in (walls.elevation(chunk, f) for f in w["faces"])
                if e is not None and (e.get("frame") or {}).get("kind") == "cylinder"), None)
    if cyl is not None:
        frame = _frame(cyl)
        near = (frame.centre[:2], frame.radius)
        if not heights:
            heights = default_heights(frame, cyl, levels)
    if cyl is None and not heights and any((e or {}).get("frame", {}).get("kind") == "path"
                                           for e in (walls.elevation(chunk, f) for f in w["faces"])):
        raise NotReady(t("L'asse della torre si misura su una faccia cilindrica: un muro tracciato in pianta non ha "
                         "un asse; la sua forma si misura tratto per tratto (Forma). Per l'asse di una torre dai le "
                         "quote delle sezioni.",
                         "The axis of a tower is measured on a cylindrical face: a wall traced on the plan has no "
                         "axis; its shape is measured stretch by stretch (Shape). For the axis of a tower give the "
                         "heights of the sections."))
    if not heights:
        raise NotReady(t("Dai le quote delle sezioni (il muro non ha una faccia cilindrica).",
                         "Give the heights of the sections (the wall has no cylindrical face)."))
    out, skipped = [], []
    for i, h in enumerate(sorted(float(x) for x in heights)):
        progress(i / len(heights), t(f"Cerchio a quota {num(h, 3)}", f"Circle at height {num(h, 3)}"))
        try:
            c = slice_circle(chunk, h, near=near)
        except NotReady:
            skipped.append(h)
            continue
        near = (np.asarray(c["centre"]), c["radius"])
        out.append(c)
    if len(out) < 2:
        raise NotReady(t("Servono almeno due quote con una sezione del modello per l'asse.",
                         "At least two heights with a section of the model are needed for the axis."))
    failed, notes = check_rings(out)
    good = [c for c in out if c["height"] not in failed]
    def no_axis(failed_heights):  # no axis: the rings stay, as a table by height
        result = {"levels": out, "skipped": skipped, "axis": None, "point": None, "axis_deg": None,
                  "axis_azimuth": None, "lean_cm_per_m": None, "offset": None, "span": None, "centre_residuals": [],
                  "made": _now(), "reliable": False, "note": notes, "failed_heights": sorted(failed_heights),
                  "used_heights": []}
        walls.set_result(chunk, w["id"], None, "axis", result)
        progress(1.0, t("Nessun asse: anelli non affidabili", "No axis: rings not reliable"))
        return result

    if len(good) < 2:  # no axis from rings that are not the tower's
        notes.append(t("nessun anello affidabile: scegli quote sopra il terreno e il crollo",
                       "no reliable ring: choose heights above the ground and the collapse"))
        return no_axis(failed)
    use = good  # the axis from the rings that are the tower's
    centres = np.array([[*c["centre"], c["height"]] for c in use])
    line = line_through(centres)
    deg, az = tilt(line["axis"])
    if deg > AXIS_MAX_DEG:  # centres drifting more than tan 10 degrees per metre: pulled by the ground or a collapse
        drift = float(np.tan(np.radians(deg)))
        notes.append(t(f"i centri degli anelli si spostano di {num(drift, 2)} m per metro di altezza (oltre tan "
                       f"{num(AXIS_MAX_DEG, 0)}°): anelli contaminati dal terreno o dal crollo: scegli quote più "
                       "alte o una fascia più stretta",
                       f"the rings' centres move {num(drift, 2)} m per metre of height (over tan "
                       f"{num(AXIS_MAX_DEG, 0)}°): rings contaminated by the ground or the collapse: choose higher "
                       "heights or a narrower band"))
        return no_axis(set(failed) | {c["height"] for c in use})
    span = float(centres[:, 2].max() - centres[:, 2].min())
    result = {"levels": out, "skipped": skipped, "axis": line["axis"].tolist(), "point": line["point"].tolist(),
              "axis_deg": deg, "axis_azimuth": az, "lean_cm_per_m": float(100.0 * np.tan(np.radians(deg))),
              "offset": float(np.tan(np.radians(deg)) * span), "span": span,
              "centre_residuals": [float(x) for x in line["residuals"]], "made": _now(),
              "reliable": not notes, "note": notes, "failed_heights": failed,
              "used_heights": [c["height"] for c in use]}
    walls.set_result(chunk, w["id"], None, "axis", result)
    progress(1.0, t("Asse della torre misurato", "Axis of the tower measured"))
    return result


def axis_text(a: dict) -> str:
    if a.get("axis_deg") is None:
        lines = [t(f"Nessun asse da {len(a['levels'])} sezioni.", f"No axis from {len(a['levels'])} sections.")]
    else:
        n = len(a.get("used_heights") or a["levels"])
        lines = [t(f"Asse da {n} sezioni: inclinato {degrees(a['axis_deg'])} "
                   f"({num(a['lean_cm_per_m'], 1)} cm/m) verso {azimuth(a['axis_azimuth'])}, "
                   f"{cm(a['offset'])} su {metres(a['span'])} di altezza.",
                   f"Axis from {n} sections: inclined {degrees(a['axis_deg'])} "
                   f"({num(a['lean_cm_per_m'], 1)} cm/m) towards {azimuth(a['axis_azimuth'])}, "
                   f"{cm(a['offset'])} over {metres(a['span'])} of height.")]
    for c in a["levels"]:
        arc = c.get("coverage")
        cov_it = f", arco {num(arc, 0)}° in {c.get('pieces', 1)} pezzi" if arc is not None else ""
        cov_en = f", arc {num(arc, 0)}° in {c.get('pieces', 1)} pieces" if arc is not None else ""
        lines.append(t(f"quota {num(c['height'], 2)}: raggio {metres(c['radius'])}, fuori tondo "
                       f"{cm(c['out_of_round'])}{cov_it}",
                       f"height {num(c['height'], 2)}: radius {metres(c['radius'])}, out-of-round "
                       f"{cm(c['out_of_round'])}{cov_en}"))
    if a.get("note"):
        lines.append(rings_text(a))
    return "\n".join(lines)


# ------------------------------------------------------------------ two surveys
def _stem(text: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in str(text)) or "rilievo"


def compare_surveys(chunk, wid: str, eid: str | None, other, progress=None) -> dict:
    """The surface of the model of ``other`` (another chunk of the project, in the same system as ``chunk``) on the
    face's grid and its difference from this survey's: ``confronto_<other>.tif`` (cm, positive where the other
    surface stands towards the viewer), the median and the 90th percentile of the size of the difference."""
    import threading

    from pyarchinit_photogrammetry.core.progress import as_progress
    from pyarchinit_photogrammetry.engine.elevation import FrameSurface
    from pyarchinit_photogrammetry.engine.visibility import raycaster_for_chunk

    progress = as_progress(progress)
    if other is chunk:
        raise NotReady(t("Scegli un altro rilievo (un altro chunk).", "Choose another survey (another chunk)."))
    if (other.crs or "LOCAL") != (chunk.crs or "LOCAL"):
        raise NotReady(t(f"I due rilievi sono in sistemi diversi ({chunk.crs}, {other.crs}): allineali prima.",
                         f"The two surveys are in different systems ({chunk.crs}, {other.crs}): align them first."))
    if other.product_path("model") is None:
        raise NotReady(t(f"Il chunk «{other.label}» non ha un modello.", f"The chunk «{other.label}» has no model."))
    w, entry = walls.need_face(chunk, wid, eid)
    frame = _frame(entry)
    d, profile = read_relief(chunk, entry)
    res = float(entry["resolution"])
    progress(0.05, t(f"Superficie di «{other.label}» sulla faccia", f"Surface of «{other.label}» on the face"))
    tr = profile["transform"]
    bounds = entry["bounds"]
    if entry.get("_bounds_from_raster"):  # bounds that give FrameSurface the raster's own grid
        h0, w0 = d.shape
        bounds = (tr.c + 0.5 * res, tr.f - (h0 - 1.5) * res, tr.c + (w0 - 1.5) * res, tr.f - 0.5 * res)
    surf = FrameSurface(other, raycaster_for_chunk(other), frame, res, threading.Lock(),
                        tuple(entry.get("depth") or (-np.inf, np.inf)), bounds)
    if surf.shape != d.shape or abs(surf.origin[0] - tr.c) > res / 100 or abs(surf.origin[1] - tr.f) > res / 100:
        raise NotReady(t("La griglia del prospetto non corrisponde più alla faccia: rifai il prospetto.",
                         "The grid of the elevation no longer matches the face: make the elevation again."))
    other_d = np.full(d.shape, np.nan)
    h, wdt = d.shape
    tiles = [(r, c) for r in range(0, h, BLOCK) for c in range(0, wdt, BLOCK)]
    for i, (r0, c0) in enumerate(tiles):
        th, tw = min(BLOCK, h - r0), min(BLOCK, wdt - c0)
        other_d[r0:r0 + th, c0:c0 + tw] = surf.tile(r0, c0, th, tw)
        progress(0.05 + 0.85 * (i + 1) / len(tiles), t("Confronto", "Comparison"))
    diff = (other_d - d) * 100.0
    ok = np.isfinite(diff)
    if ok.sum() < 10:
        raise NotReady(t(f"Il modello di «{other.label}» non copre la faccia.",
                         f"The model of «{other.label}» does not cover the face."))
    path = walls.face_folder(chunk, w["id"], entry["id"]) / f"confronto_{_stem(other.label)}.tif"
    _write_raster(path, diff, profile, {"units": "cm", "ppg_masonry": "survey difference", "other": other.label,
                                        "sign": "positive where the other survey stands towards the viewer"})
    vals = diff[ok]
    result = {"other": other.label, "other_key": getattr(other, "key", None), "raster": str(path.relative_to(
        chunk.data_dir)), "median_cm": float(np.median(vals)), "p90_cm": float(np.percentile(np.abs(vals), 90)),
        "mean_cm": float(vals.mean()), "cells": int(ok.sum()), "coverage": float(ok.sum() / max(np.isfinite(d).sum(),
                                                                                                  1)), "made": _now()}
    surveys = walls.results(chunk, w["id"], entry["id"]).get("surveys") or {}
    surveys[other.label] = result
    walls.set_result(chunk, w["id"], entry["id"], "surveys", surveys)
    progress(1.0, t("Confronto fatto", "Comparison done"))
    return result


def compare_text(r: dict) -> str:
    return t(f"Confronto con «{r['other']}»: mediana {signed_cm(r['median_cm'] / 100)}, p90 della differenza "
             f"{cm(r['p90_cm'] / 100)} su {r['cells']} celle ({num(100 * r['coverage'], 0)} % della faccia); "
             f"positivo = l'altro rilievo sta verso chi guarda.",
             f"Comparison with «{r['other']}»: median {signed_cm(r['median_cm'] / 100)}, p90 of the difference "
             f"{cm(r['p90_cm'] / 100)} over {r['cells']} cells ({num(100 * r['coverage'], 0)} % of the face); "
             f"positive = the other survey stands towards the viewer.")

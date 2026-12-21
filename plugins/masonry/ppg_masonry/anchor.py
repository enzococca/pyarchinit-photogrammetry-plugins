"""Where a drawing kept with a face is on the wall, whatever happens to the chunk afterwards.

A drawing on a face is a polygon in the face's ``(u, v)``. The elevation keeps its id when it is built again on the same
frame, and the orientation of the chunk moves its frame along: the same ``(u, v)`` can then be another place of the
wall. So every drawing is kept with its *anchor*: the frame it was drawn on, the transform and the system of the chunk,
and where a few photos were. :func:`place` puts the drawing back on its place of the wall in the face as it is now, or
says why it cannot (:class:`Lost`).

The transform is kept as ``built_in``: an optimisation that changes the chunk's internal frame, the wall staying where
it is in the world, rewrites every stamp of that name (the program's ``stamps.rebase``). The photos tell what the
transform does not: after a new alignment the internal frame is another one."""
from __future__ import annotations

import numpy as np

from .texts import num, t

PHOTOS = 8  # how many the anchor remembers
PHOTOS_MOVED = 0.05  # metres: photos farther than this from where the motion takes them: not that motion
SCALE_CHANGE = 0.001  # beyond it the chunk was scaled, not moved
AREA_CHANGE = 0.02  # a drawing whose area changes more than this on the face as it is now: the face was turned
DEPTH_MARGIN = 0.05  # metres, beyond the depth band of the face


class Lost(Exception):
    """The drawing cannot be put back on the wall: the message says why."""


def _photos(chunk) -> dict[str, list[float]]:
    """``{key: world centre}`` of the aligned photos."""
    cams = [c for c in chunk.aligned_cameras if c.transform is not None]
    if not cams:
        return {}
    centres = chunk.to_world(np.array([np.asarray(c.transform, float)[:3, 3] for c in cams]))
    return {str(c.key): [float(x) for x in p] for c, p in zip(cams, centres)}


def make(chunk, entry: dict) -> dict:
    """The anchor of a drawing made now on the face ``entry``."""
    photos = _photos(chunk)
    keys = list(photos)
    pick = sorted({int(i) for i in np.linspace(0, len(keys) - 1, min(PHOTOS, len(keys)))}) if keys else []
    return {"frame": entry["frame"], "built_in": np.asarray(chunk.transform, float).tolist(), "crs": chunk.crs,
            "cameras": {keys[i]: photos[keys[i]] for i in pick}}


def _apply(m, p):
    return np.asarray(p, float) @ m[:3, :3].T + m[:3, 3]


def _motion(chunk, anchor: dict) -> np.ndarray:
    """How the wall moved in the world since the drawing was made (4 x 4)."""
    if anchor.get("crs") != chunk.crs:
        raise Lost(t("il sistema di riferimento del chunk è cambiato", "the reference system of the chunk changed"))
    now, old = np.asarray(chunk.transform, float), np.asarray(anchor["built_in"], float)
    still = np.eye(4)
    m = still if np.array_equal(now, old) else now @ np.linalg.inv(old)
    photos = _photos(chunk)
    common = [k for k in anchor.get("cameras") or {} if k in photos]
    if common:
        before = np.array([anchor["cameras"][k] for k in common])
        after = np.array([photos[k] for k in common])

        def off(x):
            return float(np.linalg.norm(_apply(x, before) - after, axis=1).max())

        if off(m) > PHOTOS_MOVED:
            if off(still) > PHOTOS_MOVED:
                raise Lost(t("le foto sono state allineate di nuovo", "the photos were aligned again"))
            m = still  # another internal frame, the same place in the world
    scale = float(np.cbrt(np.linalg.det(m[:3, :3])))
    if abs(scale - 1.0) > SCALE_CHANGE:
        raise Lost(t("la scala del chunk è cambiata", "the scale of the chunk changed"))
    return m


def place(chunk, entry: dict, geom, anchor: dict):
    """``geom``, drawn in the ``(u, v)`` of the face when ``anchor`` was made, in its ``(u, v)`` now. :class:`Lost`
    when the wall was not moved rigidly, or the drawing is not on the face any more."""
    out, off = place_at(chunk, entry, geom, anchor)
    if off:
        raise Lost(t(f"il chunk si è spostato: è a {num(off, 1)} m dal prospetto",
                     f"the chunk moved: it is {num(off, 1)} m from the elevation"))
    return out


def place_at(chunk, entry: dict, geom, anchor: dict) -> tuple:
    """``(geom now, off)``: as :func:`place`, with how far the place is from the plane of the face when it is outside
    the face's depth band (metres; 0.0 within it) instead of a refusal."""
    import shapely

    from pyarchinit_photogrammetry.engine.elevation import frame_from_dict

    m = _motion(chunk, anchor)
    if np.array_equal(m, np.eye(4)) and anchor["frame"] == entry["frame"]:
        return geom, 0.0
    old, new = frame_from_dict(anchor["frame"]), frame_from_dict(entry["frame"])
    depths = []
    off_face = t("non è più sulla faccia: il chunk si è spostato rispetto al prospetto",
                 "it is not on the face any more: the chunk moved away from the elevation")

    def moved(points):
        # the same point always gives the same numbers (a product of matrices rounds by the place in the array): the
        # last point of a ring stays exactly the first
        uv, index = np.unique(points, axis=0, return_inverse=True)
        q = np.array(new.coords(_apply(m, old.point(uv[:, 0], uv[:, 1], np.zeros(len(uv))))), float)
        turn = period(new)
        if turn and np.isfinite(q[0, 0]):  # across the seam of a cylinder: in one piece, as it was drawn
            q[:, 0] += turn * np.round(((uv[:, 0] - uv[0, 0]) - (q[:, 0] - q[0, 0])) / turn)
        depths.append(q[:, 2])
        return q[index.ravel(), :2]

    if not (old.kind == new.kind == "plane"):  # its sides follow the curve
        geom = shapely.segmentize(geom, max(2.0 * float(entry.get("resolution") or 0.0), 0.02))
    out = shapely.transform(geom, moved)
    d = np.concatenate(depths)
    band = entry.get("depth") or (-np.inf, np.inf)
    if not np.isfinite(shapely.get_coordinates(out)).all() or not np.isfinite(d).all():
        raise Lost(off_face)
    if abs(out.area - geom.area) > AREA_CHANGE * geom.area:
        raise Lost(off_face)
    outside = d.min() < band[0] - DEPTH_MARGIN or d.max() > band[1] + DEPTH_MARGIN
    return out, float(np.abs(d).max()) if outside else 0.0


def period(frame) -> float | None:
    """The length of ``u`` after which a cylinder closes on itself."""
    if frame.kind != "cylinder":
        return None
    u_map = getattr(frame, "u_map", None)
    return 2 * np.pi * frame.radius if u_map is None else float(u_map[-1, 1] - u_map[0, 1])

"""A face along a wall traced on the plan: the program's elevation of kind ``"path"`` (``engine.wall_path.WallPath``,
made by ``wall_trace.path_from_trace`` and ``elevation.build_elevation``). The wall is unrolled along the trace: ``u``
is the length along it (on the face of the wall, through the frame's ``u_map``), ``v`` the height (world Z), ``d`` the
offset along the local normal towards the viewer; at each corner the frame's line turns on an arc.

The program maps ``(u, v, d)`` to the world (``WallPath.point``), gives the normal at ``u`` (``WallPath.view``) and the
corners (``WallPath.corners``). What the plugin adds here, from those public pieces only:

* the **stretches** (:func:`runs`): the straight parts of the trace between two corners, each with its direction, its
  normal towards the viewer, the ``u`` where it begins and ends - the middle of the arc of each corner, where the
  trace has its sharp corner - and the ``u`` range of its straight part (outside the arcs);
* the **length along the trace** (:func:`trace_length`, :func:`trace_u`): ``u`` read as metres along the trace as it
  was drawn, with its sharp corners - on a straight part the length along the line, across an arc a linear stretch
  from the end of the straight part to the corner and on to the next one; the vertical **plane of a stretch**
  (:func:`run_plane`) has that length, less the length at the stretch's first vertex, as its own ``u``;
* the **stretches as plane faces** (:func:`segment_entries`): an elevation entry per stretch, on the stretch's plane,
  its bounds and drawings moved into the plane's ``(u, v)`` (:func:`to_run`), for the measures that need a plane (the
  IFC wall)."""
from __future__ import annotations

import numpy as np

from .texts import t

BIG = 1.0e4  # m: the straight parts at the two ends go on along the end tangents this far for the maps


def is_path(entry: dict | None) -> bool:
    return bool(entry) and (entry.get("frame") or {}).get("kind") == "path"


def _breaks(frame) -> tuple[np.ndarray, list[dict]]:
    """The trace's vertices where it turns (its two ends and every vertex with an arc), and the corners in order."""
    corners = frame.corners()
    vertices = np.asarray(frame.vertices, np.float64)
    keep, found = [0], []
    for i in range(1, len(vertices) - 1):
        c = next((c for c in corners if np.allclose(c["xy"], vertices[i], rtol=0.0, atol=1e-9)), None)
        if c is not None:  # a vertex without an arc does not turn: one straight stretch goes through it
            keep.append(i)
            found.append(c)
    keep.append(len(vertices) - 1)
    return vertices[keep], found


def runs(frame) -> list[dict]:
    """The stretches of the face, in the order of ``u``: ``n`` (from 1), ``u0``/``u1`` where the stretch begins and
    ends (the middle of a corner's arc; -inf/+inf at the two ends of the trace), ``su0``/``su1`` the ``u`` range of
    its straight part (outside the arcs), ``along`` and ``normal`` (unit, horizontal, 3D: the direction of growing
    ``u`` and the normal towards the viewer), ``vertex`` (plan point: the trace's vertex where the stretch begins),
    ``t0`` (the length along the trace at that vertex), ``length`` (of the stretch on the trace, vertex to vertex),
    ``turn_deg`` of the corner at its end (None for the last one; positive to the left: the viewer outside it)."""
    v, corners = _breaks(frame)
    steps = np.diff(v, axis=0)
    lengths = np.hypot(steps[:, 0], steps[:, 1])
    along = steps / lengths[:, None]
    cum = np.concatenate([[0.0], np.cumsum(lengths)])
    out = []
    for k in range(len(lengths)):
        start = corners[k - 1] if k > 0 else None
        end = corners[k] if k < len(corners) else None
        sa = -BIG if start is None else start["s"] + np.radians(abs(start["angle_deg"])) / 2 * start["radius"]
        sb = BIG + float(frame.length) if end is None else end["s"] - np.radians(abs(end["angle_deg"])) / 2 * end[
            "radius"]
        a = np.array([along[k, 0], along[k, 1], 0.0])
        out.append({"n": k + 1, "u0": -np.inf if start is None else float(start["u"]),
                    "u1": np.inf if end is None else float(end["u"]),
                    "su0": -np.inf if start is None else float(frame.u_of(sa)),
                    "su1": np.inf if end is None else float(frame.u_of(sb)),
                    "along": a, "normal": np.array([a[1], -a[0], 0.0]), "vertex": v[k].copy(), "t0": float(cum[k]),
                    "length": float(lengths[k]), "turn_deg": None if end is None else float(end["angle_deg"]),
                    "_s": (sa, sb), "_cut": (0.0 if start is None else _cut(start), 0.0 if end is None else _cut(end))})
    return out


def _cut(corner: dict) -> float:
    """What the arc of a corner takes of each of its two segments (from the vertex to the tangent point)."""
    return float(corner["radius"] * np.tan(np.radians(abs(corner["angle_deg"])) / 2))


def _knots(frame) -> tuple[np.ndarray, np.ndarray]:
    """``(u, length along the trace)`` knots of the piecewise linear map between the two."""
    rs = runs(frame)
    us, ts = [], []
    u_map = getattr(frame, "u_map", None)
    for r in rs:
        sa, sb = r["_s"]
        cut0, cut1 = r["_cut"]
        sv = 0.0 if r["n"] == 1 else sa - cut0  # the s the stretch's straight line has at its first vertex
        s_knots = [sa, sb] + ([] if u_map is None else [s for s in u_map[:, 0] if sa < s < sb])
        for s in sorted(s_knots):
            us.append(float(frame.u_of(s)))
            ts.append(r["t0"] + (s - sv))
        if np.isfinite(r["u1"]):  # the corner: the trace's vertex at the middle of the arc
            us.append(r["u1"])
            ts.append(r["t0"] + r["length"])
    u, tt = np.asarray(us), np.asarray(ts)
    order = np.argsort(u, kind="stable")
    u, tt = u[order], tt[order]
    keep = np.concatenate([[True], np.diff(u) > 1e-12])
    return u[keep], tt[keep]


def _interp(x, xp, fp):
    x = np.asarray(x, np.float64)
    y = np.interp(x, xp, fp)
    lo, hi = x < xp[0], x > xp[-1]
    y = np.where(lo, fp[0] + (x - xp[0]) * (fp[1] - fp[0]) / (xp[1] - xp[0]), y)
    return np.where(hi, fp[-1] + (x - xp[-1]) * (fp[-1] - fp[-2]) / (xp[-1] - xp[-2]), y)


def trace_length(frame, u):
    """The length along the trace (its sharp corners, from its first vertex) of ``u`` (scalar or array)."""
    ku, kt = _knots(frame)
    out = _interp(u, ku, kt)
    return float(out) if np.ndim(out) == 0 else out


def trace_u(frame, length):
    """``u`` of a length along the trace: the inverse of :func:`trace_length`."""
    ku, kt = _knots(frame)
    out = _interp(length, kt, ku)
    return float(out) if np.ndim(out) == 0 else out


def run_index(rs: list[dict], u) -> np.ndarray:
    """The index (from 0) of the stretch that holds each ``u``."""
    ends = np.array([r["u1"] for r in rs[:-1]])
    return np.searchsorted(ends, np.asarray(u, np.float64), side="right")


def run_plane(run: dict):
    """The vertical plane of a stretch: ``u`` from the stretch's first vertex along it, ``v`` the height (world Z),
    the normal towards the viewer - the program's ``Plane``."""
    from pyarchinit_photogrammetry.engine.elevation import Plane

    return Plane([run["vertex"][0], run["vertex"][1], 0.0], run["along"], [0.0, 0.0, 1.0])


def to_run(frame, run: dict, geom, clip: bool = True):
    """A ``(u, v)`` geometry of the path face in the ``(u, v)`` of the stretch's plane: cut to the stretch (``clip``),
    ``u`` turned into the length along the trace from the stretch's first vertex. None when nothing is left."""
    import shapely
    from shapely.geometry import box

    if clip:
        lo = run["u0"] if np.isfinite(run["u0"]) else -BIG
        hi = run["u1"] if np.isfinite(run["u1"]) else BIG
        geom = geom.intersection(box(lo, -1e7, hi, 1e7))
    if geom.is_empty:
        return None
    ku, kt = _knots(frame)
    return shapely.transform(geom, lambda c: np.column_stack([_interp(c[:, 0], ku, kt) - run["t0"], c[:, 1]]))


def segment_name(entry: dict, run: dict) -> str:
    return f"{entry.get('name', entry['id'])} - {t('tratto', 'stretch')} {run['n']}"


def segment_entries(entry: dict) -> list[dict]:
    """An elevation entry per stretch of the path face ``entry`` (with its bounds), on the stretch's plane: the same
    id, ``name`` with the stretch's number, ``frame`` the plane, ``bounds`` the face's cut to the stretch in the
    plane's ``(u, v)``, ``_segment`` = ``{"n", "of" (the face's id), "u0", "u1"}`` and ``_path_frame`` the face's own
    frame. A stretch outside the bounds
    of the face has none."""
    from shapely.geometry import box

    from .shape import _frame

    frame = _frame(entry)
    u0, v0, u1, v1 = entry["bounds"]
    out = []
    for r in runs(frame):
        part = to_run(frame, r, box(u0, v0, u1, v1))
        if part is None or part.area <= 0:
            continue
        b = part.bounds
        out.append({**entry, "name": segment_name(entry, r), "frame": run_plane(r).to_dict(), "bounds": list(b),
                    "_segment": {"n": r["n"], "of": entry["id"], "u0": r["u0"], "u1": r["u1"]},
                    "_path_frame": entry["frame"]})
    return out


def segment_geometry(entry: dict, geom):
    """A ``(u, v)`` geometry of the path face in the ``(u, v)`` of the segment entry ``entry`` (cut to its stretch),
    or None when nothing of it is on that stretch."""
    from pyarchinit_photogrammetry.engine.elevation import frame_from_dict

    frame = frame_from_dict(entry["_path_frame"])
    return to_run(frame, runs(frame)[entry["_segment"]["n"] - 1], geom)

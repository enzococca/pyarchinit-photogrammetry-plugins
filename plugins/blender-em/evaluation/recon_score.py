"""The score of a reconstruction: its geometry against what was asked, and nothing else.

A request is done when there are as many hypotheses as it asks for and each has the right height (``top`` and ``base``), the right
``footprint`` (the area in excess and the area missing, over the area expected; for the part that is missing also what is built again
over the remains), is ``solid`` and ``empty`` where it must be (the
opening of an arch), and, for an ancient ground, the right ``surface``. The epoch and the type are said beside, not counted: in the
program the user chooses them. Metres, in the frame of the trench (see ``recon_requests.json``)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

CRITERIA = ("top", "base", "footprint", "solid", "empty", "surface")
SAMPLES = 24  # points a side, where a surface is compared
ASIDE = np.array([1.7e-5, 2.3e-5])  # of a vertical line, so that it does not run along an edge


@dataclass
class Built:
    """A hypothesis as built: its mesh, and what its proposal says."""
    vertices: np.ndarray
    faces: np.ndarray
    epoch: str | None = None
    kind: str = ""
    part: str = "missing"


def plan(shape: dict):
    """A plan of the requests (``box``, ``polygon`` or ``ring``, degrees from x to y) as a polygon."""
    from shapely.geometry import Polygon, box

    if "box" in shape:
        return box(*shape["box"])
    if "polygon" in shape:
        return Polygon(shape["polygon"])
    ring = shape["ring"]
    angles = np.radians(np.linspace(ring["from"], ring["to"], max(2, round(abs(ring["to"] - ring["from"]) / 2)) + 1))
    along = np.column_stack([np.cos(angles), np.sin(angles)])
    if abs(ring["to"] - ring["from"]) >= 360:
        return Polygon(ring["outer"] * along[:-1] + ring["centre"], [ring["inner"] * along[:-1] + ring["centre"]])
    return Polygon(np.concatenate([ring["outer"] * along, ring["inner"] * along[::-1]]) + ring["centre"])


def _silhouette(vertices: np.ndarray, faces: np.ndarray):
    """What the mesh covers, seen from above."""
    import shapely

    corners = vertices[faces][:, :, :2]
    a, b = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    corners = corners[np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) > 1e-9]
    # the same corner of two faces must be the same point, or a hair is left between them
    return shapely.union_all(shapely.polygons(np.round(corners, 6)), grid_size=1e-5) if len(corners) else shapely.Polygon()


def _pieces(vertices: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """For each face the number of its piece: the faces that share a corner."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    _, same = np.unique(np.round(vertices, 5), axis=0, return_inverse=True)
    f = same.reshape(-1)[faces]
    n = int(f.max()) + 1
    links = coo_matrix((np.ones(2 * len(f)), (np.r_[f[:, 0], f[:, 1]], np.r_[f[:, 1], f[:, 2]])), shape=(n, n))
    return connected_components(links, directed=False)[1][f[:, 0]]


def _crossings(vertices: np.ndarray, faces: np.ndarray, x: float, y: float) -> tuple[np.ndarray, np.ndarray]:
    """The heights where the vertical line through ``x, y`` meets the mesh, and the faces it meets."""
    a, b, c = (vertices[faces[:, k]] for k in range(3))
    px, py = x + ASIDE[0], y + ASIDE[1]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    with np.errstate(divide="ignore", invalid="ignore"):
        u = ((px - a[:, 0]) * (c[:, 1] - a[:, 1]) - (py - a[:, 1]) * (c[:, 0] - a[:, 0])) / area
        v = ((b[:, 0] - a[:, 0]) * (py - a[:, 1]) - (b[:, 1] - a[:, 1]) * (px - a[:, 0])) / area
        hit = np.flatnonzero((np.abs(area) > 1e-12) & (u >= 0) & (v >= 0) & (u + v <= 1))
    return a[hit, 2] + u[hit] * (b[hit, 2] - a[hit, 2]) + v[hit] * (c[hit, 2] - a[hit, 2]), hit


def _inside(vertices: np.ndarray, faces: np.ndarray, pieces: np.ndarray, point) -> bool:
    """Whether the point is in one of the solids, whichever way their faces look."""
    heights, hit = _crossings(vertices, faces, point[0], point[1])
    return bool(len(hit)) and bool((np.bincount(pieces[hit[heights > point[2]]]) % 2).any())


def _judge(expected: dict, built: Built, tolerance: dict, ground) -> dict:
    v, f = np.asarray(built.vertices, float), np.asarray(built.faces, np.int64)
    height, criteria = tolerance["height_m"], {}

    def ends(key: str, value: float, *wanted: float) -> None:
        near = min(wanted, key=lambda w: abs(w - value))
        criteria[key] = {"ok": bool(abs(value - near) <= height), "expected": near, "found": round(float(value), 3)}

    if "top" in expected:
        ends("top", v[f][:, :, 2].max(), expected["top"])
        ends("base", v[f][:, :, 2].min(), expected["base"], *([expected["base_whole"]] if built.part == "whole" and "base_whole" in expected else []))
    wanted, covered = plan(expected["footprint"]), _silhouette(v, f)
    remains = plan(expected["remains"]) if "remains" in expected else None
    over = covered.difference(wanted if remains is None else wanted.union(remains)).area
    if remains is not None and built.part != "whole":  # built again over what stands: it would be counted twice
        over += covered.intersection(remains.difference(wanted)).area
    short = wanted.difference(covered).area
    criteria["footprint"] = {"ok": bool((over + short) / wanted.area <= tolerance["footprint"]), "in_excess": round(over / wanted.area, 3),
                             "missing": round(short / wanted.area, 3)}
    pieces = _pieces(v, f)
    for key, full in (("solid", True), ("empty", False)):
        if key in expected:
            wrong = [p for p in expected[key] if _inside(v, f, pieces, p) is not full]
            criteria[key] = {"ok": not wrong, "wrong": wrong, "of": len(expected[key])}
    if "ground_offset" in expected:
        from shapely import contains_xy

        x0, y0, x1, y1 = wanted.bounds
        x, y = (k.ravel() for k in np.meshgrid(np.linspace(x0, x1, SAMPLES), np.linspace(y0, y1, SAMPLES)))
        inner = contains_xy(wanted.buffer(-0.1), x, y)  # at the edge the outline decides, judged above
        off = [abs(float(heights.max()) - float(ground(a, b)) - expected["ground_offset"]) for a, b in zip(x[inner], y[inner])
               if len(heights := _crossings(v, f, a, b)[0])]
        worst = float(np.percentile(off, 90)) if off else None
        criteria["surface"] = {"ok": worst is not None and worst <= tolerance["surface_m"], "off_m": None if worst is None else round(worst, 3)}
    return {"passed": all(c["ok"] for c in criteria.values()), "criteria": criteria, "epoch_ok": built.epoch == expected["epoch"],
            "type_ok": built.kind == expected["type"]}


def score(request: dict, built: list[Built], tolerance: dict, ground) -> dict:
    """``passed``, the ``parts`` (one for each hypothesis expected) and a ``note`` when they are not as many as they should be.
    The hypotheses are taken by their epoch, those whose epoch is not expected in the order they came."""
    expected, left, taken = request["expected"], list(built), {}
    for k, e in enumerate(expected):
        if len(expected) > 1 and (one := next((b for b in left if b.epoch == e["epoch"]), None)) is not None:
            taken[k] = one
            left = [b for b in left if b is not one]
    for k in range(len(expected)):
        if k not in taken and left:
            taken[k] = left.pop(0)
    parts = [_judge(e, taken[k], tolerance, ground) if k in taken else {"passed": False, "criteria": {}, "note": "not built"}
             for k, e in enumerate(expected)]
    right = len(built) == len(expected)
    return {"passed": right and all(p["passed"] for p in parts), "parts": parts,
            "note": "" if right else f"{len(built)} hypotheses proposed, {len(expected)} expected"}

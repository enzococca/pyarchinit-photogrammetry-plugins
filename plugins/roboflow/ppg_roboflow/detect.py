"""From a raster to objects with a Roboflow model or Workflow, in the program's Python.

1. :class:`Detector`: where the tiles go and what answers - a model (``project/version``) or a Workflow
   (``workspace/workflow``) on the hosted serverless API, a dedicated deployment or an Inference server on this
   computer or the local network.
2. :func:`find`: each tile of the plan (:mod:`.tiles`) to the detector as JPEG; the boxes and the outlines of the
   answer into polygons in the coordinates of the chunk; then :func:`merge`.
3. :func:`merge`, class by class: the same object seen by two neighbouring tiles (overlapping by more than half of the
   smaller in the strip the tiles share) joined into one - for boxes, the box around both - with the best score; then
   the duplicates (intersection over union above :data:`DUPLICATE`) dropped, the best score kept.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import client
from .texts import t

SAME_OBJECT = 0.5  # share of the smaller part, in the strip two tiles have in common
DUPLICATE = 0.6  # intersection over union of two objects of one class that are the same
EMPTY = 0.02  # a tile with less than this share of valid pixels is not sent


@dataclass
class Detector:
    """What answers for the tiles: ``mode`` ``model`` or ``workflow``, ``target`` its id, ``server`` its URL,
    ``key`` the API key (never kept), ``confidence`` and ``overlap`` 0-1 (the model's own NMS), ``image_input`` the
    input of a Workflow that takes the image."""

    mode: str
    target: str
    server: str
    key: str | None = None
    confidence: float = 0.4
    overlap: float = 0.3
    image_input: str = "image"

    def __post_init__(self):
        if self.mode not in ("model", "workflow"):
            raise ValueError("mode: model or workflow")
        self.target = client.check_id(self.mode, self.target)
        if not str(self.server).startswith(("http://", "https://")):
            raise ValueError(t("Il server è un indirizzo http:// o https://", "The server is an http:// or https:// URL"))

    def answer(self, image: bytes) -> dict:
        if self.mode == "model":
            return client.infer(image, self.target, server=self.server, key=self.key, confidence=self.confidence,
                                overlap=self.overlap)
        return client.run_workflow(image, self.target, server=self.server, key=self.key, image_input=self.image_input)

    def predict(self, image: bytes) -> list[dict]:
        """The objects found in the JPEG ``image`` (:func:`.client.predictions`); ``ValueError`` for a model of
        classification, which says what a whole tile is, not where."""
        answer = self.answer(image)
        found = client.predictions(answer)
        if not found and client.is_classification(answer):
            raise ValueError(t("Il modello è di classificazione: serve un modello di rilevamento oggetti o di "
                               "segmentazione, che dica dove sono gli oggetti.",
                               "The model is a classification model: a model of object detection or segmentation, "
                               "which tells where the objects are, is needed."))
        return found


def _to_world(geom, tr):
    from shapely.affinity import affine_transform

    return affine_transform(geom, [tr.a, tr.b, tr.d, tr.e, tr.c, tr.f])


def _valid(geom):
    if geom.is_valid:
        return geom
    from shapely.validation import make_valid

    fixed = make_valid(geom)
    if fixed.geom_type == "GeometryCollection":
        from shapely.geometry import MultiPolygon

        parts = [g for g in fixed.geoms if g.geom_type in ("Polygon", "MultiPolygon")]
        polys = [p for g in parts for p in getattr(g, "geoms", [g])]
        fixed = MultiPolygon(polys) if len(polys) > 1 else (polys[0] if polys else fixed)
    return fixed


def shape_of(p: dict, tr, tile_box, valid=None):
    """The polygon of the prediction ``p`` (pixels of the tile with transform ``tr``) in the coordinates of the chunk,
    cut to ``tile_box``; None when nothing is left or its centre is on pixels without data (``valid``)."""
    from shapely.geometry import Polygon, box

    x0, y0, x1, y1 = p["box"]
    if valid is not None:
        h, w = valid.shape
        col, row = int(np.clip((x0 + x1) / 2, 0, w - 1)), int(np.clip((y0 + y1) / 2, 0, h - 1))
        if not valid[row, col]:
            return None
    geom = Polygon(p["points"]) if p.get("points") else box(x0, y0, x1, y1)
    geom = _valid(geom)
    if geom.is_empty or geom.area <= 0:
        return None
    geom = _valid(_to_world(geom, tr).intersection(box(*tile_box)))
    if geom.is_empty or geom.area <= 0 or geom.geom_type not in ("Polygon", "MultiPolygon"):
        return None
    return geom


def find(detector, the_plan, threshold: float = 0.4, min_area: float = 0.0, max_area: float = 0.0, classes=None,
         progress=None) -> list[dict]:
    """The objects ``detector`` finds in the area of ``the_plan``: dicts ``geometry`` (shapely, in the coordinates of
    the raster), ``score``, ``label``, ``kind`` (``mask`` or ``box``), ``tile`` (the first tile that saw it), the
    best score first. ``classes``: only these labels; ``min_area``, ``max_area`` m2 (0: no limit)."""
    from pyarchinit_photogrammetry.core.progress import as_progress

    from .tiles import read_tile, stretch

    progress = as_progress(progress)
    wanted = {c.strip().lower() for c in classes or [] if c.strip()}
    levels = stretch(the_plan.path, the_plan.bounds)
    found = []  # (tile index, object)
    n = len(the_plan.tiles)
    for k, tb in enumerate(the_plan.tiles):
        progress(0.02 + 0.93 * k / max(n, 1), t("Roboflow: tassello {0} di {1}", "Roboflow: tile {0} of {1}").format(
            k + 1, n))
        img, valid, tr = read_tile(the_plan.path, tb, the_plan.resolution, levels)
        if valid.mean() < EMPTY:
            continue
        for p in detector.predict(client.jpeg(img)):
            if p["score"] < threshold or (wanted and p["label"].lower() not in wanted):
                continue
            geom = shape_of(p, tr, tb, valid)
            if geom is not None:
                found.append((k, {"geometry": geom, "score": float(p["score"]), "label": p["label"],
                                  "kind": "mask" if p.get("points") else "box", "tile": k}))
    progress(0.96, t("Roboflow: {0} oggetti dai tasselli", "Roboflow: {0} objects from the tiles").format(len(found)))
    kept = []
    for o in merge(found, the_plan.tiles):
        g = o["geometry"]
        if g.area < min_area or (max_area and g.area > max_area):
            continue
        if the_plan.polygon is not None and not the_plan.polygon.intersects(g.representative_point()):
            continue
        kept.append(o)
    progress(1.0, t("Roboflow: {0} oggetti", "Roboflow: {0} objects").format(len(kept)))
    return sorted(kept, key=lambda o: (-o["score"], -o["geometry"].area))


def merge(found, tiles) -> list[dict]:
    """The objects of the tiles (``(tile index, object)``) as objects of the area, class by class: an object cut by
    the border of a tile joined with its other part from the neighbouring tile; then the duplicates dropped."""
    by_class: dict[str, list] = {}
    for k, o in found:
        by_class.setdefault(o["label"], []).append((k, o))
    out = []
    for items in by_class.values():
        out.extend(_dedupe(_join(items, tiles)))
    return out


def _join(found, tiles) -> list[dict]:
    from shapely.geometry import box
    from shapely.ops import unary_union
    from shapely.strtree import STRtree

    if not found:
        return []
    owner = [k for k, _ in found]
    objs = [o for _, o in found]
    geoms = [o["geometry"] for o in objs]
    parent = list(range(len(objs)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    tree = STRtree(geoms)
    for i, g in enumerate(geoms):
        for j in tree.query(g, predicate="intersects"):
            j = int(j)
            if j <= i or owner[i] == owner[j]:
                continue
            ta, tb = tiles[owner[i]], tiles[owner[j]]
            common = box(max(ta[0], tb[0]), max(ta[1], tb[1]), min(ta[2], tb[2]), min(ta[3], tb[3]))
            if common.is_empty or common.area <= 0:
                continue
            a, c = g.intersection(common), geoms[j].intersection(common)
            if a.is_empty or c.is_empty:
                continue
            if a.intersection(c).area > SAME_OBJECT * min(a.area, c.area):
                parent[root(j)] = root(i)
    groups: dict[int, list[int]] = {}
    for i in range(len(objs)):
        groups.setdefault(root(i), []).append(i)
    joined = []
    for members in groups.values():
        best = max(members, key=lambda i: objs[i]["score"])
        if len(members) == 1:
            joined.append(objs[best])
            continue
        if all(objs[i]["kind"] == "box" for i in members):
            geom = box(*unary_union([geoms[i] for i in members]).bounds)
        else:
            geom = _valid(unary_union([geoms[i] for i in members]))
        if not geom.is_empty and geom.area > 0:
            joined.append({**objs[best], "geometry": geom, "tile": min(objs[i]["tile"] for i in members)})
    return joined


def _dedupe(objects: list[dict]) -> list[dict]:
    from shapely.strtree import STRtree

    objects = sorted(objects, key=lambda o: -o["score"])
    if len(objects) < 2:
        return objects
    geoms = [o["geometry"] for o in objects]
    tree = STRtree(geoms)
    dropped: set[int] = set()
    kept = []
    for i, o in enumerate(objects):
        if i in dropped:
            continue
        kept.append(o)
        g = geoms[i]
        for j in tree.query(g, predicate="intersects"):
            j = int(j)
            if j <= i or j in dropped:
                continue
            inter = g.intersection(geoms[j]).area
            union = g.area + geoms[j].area - inter
            if union > 0 and inter / union > DUPLICATE:
                dropped.add(j)
    return kept

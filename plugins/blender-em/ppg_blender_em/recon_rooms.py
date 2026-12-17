"""The rooms of a plan that a reconstruction closes without saying so: a model that copies the corners of the outline of a wall loses
the rooms inside it, and a tower comes out as a block. Floors, roofs and fills are there to cover them.

Only numbers: nothing here knows of Blender."""
from __future__ import annotations

import math
import re
from collections.abc import Callable

import numpy as np
import shapely
from shapely.geometry import Polygon

ROOM = 0.05  # square metres: a smaller hole is a missing stone
EDGE = 0.10  # metres from the walls that are not looked at: a regular plan, or a lean, moves them
SHARE = 0.05  # of a room: what is closed beyond this is said
POINTS = 25  # looked at in a room
THIN = 0.5  # metres: a solid no higher is a floor, a slab
HEIGHTS = (0.1, 0.5, 0.9)  # of a solid, where it is looked at

# the words for what covers or fills a room, at the start of one of the words of a name
_COVERS = re.compile(r"\b(tett|copert|copri|solai|solett|paviment|volta\b|volte\b|cupol|riemp|interr[oi]\b|colmat|terrapien|crollo|massicciat|battut|lastric|piattaform|"
                     r"roof|cover|floor|ceiling|vault|dome|slab|fill|infill|backfill|paving|pavement|collapse|platform|rubble)", re.IGNORECASE)


def covers(name: str, words: int = 100) -> bool:
    """Whether the ``name``, in its first ``words``, says that the thing is to cover or to fill."""
    return bool(_COVERS.search(" ".join(re.split(r"[\W_]+", name)[:words])))


def rooms(plan) -> list[Polygon]:
    """The rooms inside the walls of ``plan``."""
    return [p for part in shapely.get_parts(plan) for r in part.interiors if (p := Polygon(r)).area > ROOM]


def points(room: Polygon) -> np.ndarray:
    """Places spread over a room, away from its walls; never none."""
    inner = room.buffer(-min(EDGE, room.area / room.length))
    inner = room if inner.is_empty else inner
    x0, y0, x1, y1 = inner.bounds
    step = math.sqrt(inner.area / POINTS)
    # off the round numbers: a ray along the side of two faces may miss both
    xs, ys = (a + step * (np.arange(math.ceil((b - a) / step)) + 0.4871) for a, b in ((x0, x1), (y0, y1)))
    flat = np.column_stack([g.ravel() for g in np.meshgrid(xs, ys)])
    flat = flat[shapely.contains_xy(inner, *flat.T)]
    return flat if len(flat) else shapely.get_coordinates(inner.representative_point())


def closed(places: list[np.ndarray], boxes: dict[str, list], inside: Callable[[str, np.ndarray], np.ndarray]) -> int:
    """How many rooms, each by its ``places``, the solids with these ``boxes`` close: ``inside(name, points)`` says which points
    are in the matter of one. One that is thin, or is much narrower at its top, covers them."""
    if not places:
        return 0
    flat, room = np.concatenate(places), np.repeat(np.arange(len(places)), [len(p) for p in places])
    full = np.zeros(len(flat), bool)
    for name, (low, high) in boxes.items():
        within = ((flat >= low[:2]) & (flat <= high[:2])).all(1)
        if high[2] - low[2] <= THIN or not within.any():
            continue
        at = np.flatnonzero(within)
        levels = [inside(name, np.column_stack([flat[at], np.full(len(at), low[2] + k * (high[2] - low[2]))])) for k in HEIGHTS]
        through = np.logical_and.reduce(levels)
        if through.sum() >= 0.5 * levels[0].sum():
            full[at[through]] = True
    return sum(bool(full[room == k].mean() > SHARE) for k in range(len(places)))


__all__ = ["closed", "covers", "points", "rooms"]

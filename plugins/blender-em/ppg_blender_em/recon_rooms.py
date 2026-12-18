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
JOINT = 0.05  # metres between two courses of one stack

# the words for what covers or fills a room, whole; a floor is also a storey, and a word for a wall beside it says that it is one
_COVERS = re.compile(r"\b(tett[oi]|tettoi[ae]|copertur[ae]|solaio|solai|solette?|solett[oi]|paviment[oi]|pavimentazion[ei]|volt[ae]|cupol[ae]|riempiment[oi]|"
                     r"interr[oi]|colmat[ae]|colmatur[ae]|terrapien[oi]|massicciat[ae]|battut[oi]|lastricat[oi]|"
                     r"roofs?|roofing|covers?|covering|ceilings?|vaults?|vaulting|domes?|slabs?|infill|backfill|paving|pavements?|"
                     r"(?<!\bfirst )(?<!\bsecond )(?<!\bthird )(?<!\bground )(?<!\bupper )(?<!\blower )(?<!\btop )(?<!\b1st )(?<!\b2nd )(?<!\b3rd )(?<!\bwall )(?<!\btower )"
                     r"(?:floors?|flooring)(?! (?:walls?|towers?)\b))\b", re.IGNORECASE)


# before one of them: the thing is another, which is under it, goes up to it, or has none
_OF = re.compile(r"\b(?:sotto|sopra|fino|sino|senza|oltre|contro|accanto|vicino|presso|attorno|intorno|lungo|dietro|verso|per|"
                 r"under|below|beneath|above|over|to|until|without|beside|around|against|near|for)\s+"
                 r"(?:(?:il|lo|la|i|gli|le|l|a|al|allo|alla|ai|agli|alle|all|the|an)\s+)*(?:\w+\s+)?$", re.IGNORECASE)


def covers(name: str, words: int = 100) -> bool:
    """Whether the ``name``, in its first ``words``, says that the thing is to cover or to fill, and not only that there is one that does."""
    text = " ".join(re.split(r"[\W_]+", name)[:words])
    return any(not _OF.search(text[:found.start()]) for found in _COVERS.finditer(text))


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


def _stacks(boxes: dict[str, tuple], within: dict[str, np.ndarray]) -> list[list[str]]:
    """The thin solids that lie one on the other, over the same points: a block may be built in courses."""
    out: list[list[str]] = []
    for name in sorted(boxes, key=lambda n: boxes[n][0][2]):
        low = boxes[name][0][2]
        under = [s for s in out if any(boxes[n][1][2] >= low - JOINT and (within[n] & within[name]).any() for n in s)]
        out = [s for s in out if s not in under] + [[*(n for s in under for n in s), name]]
    return out


def closed(places: list[np.ndarray], boxes: dict[str, list], inside: Callable[[str, np.ndarray], np.ndarray]) -> int:
    """How many rooms, each by its ``places``, the solids with these ``boxes`` close: ``inside(name, points)`` says which points
    are in the matter of one. One that is thin, or is much narrower at its top, covers them; thin ones in a stack are one solid."""
    if not places:
        return 0
    flat, room = np.concatenate(places), np.repeat(np.arange(len(places)), [len(p) for p in places])
    full = np.zeros(len(flat), bool)
    within = {n: ((flat >= low[:2]) & (flat <= high[:2])).all(1) for n, (low, high) in boxes.items()}
    thin = {n: b for n, b in boxes.items() if b[1][2] - b[0][2] <= THIN and within[n].any()}
    for names in (*([n] for n in boxes if n not in thin and within[n].any()), *_stacks(thin, within)):
        low, high = min(boxes[n][0][2] for n in names), max(boxes[n][1][2] for n in names)
        if high - low <= THIN:
            continue
        at = np.flatnonzero(np.logical_or.reduce([within[n] for n in names]))
        levels = []
        for k in HEIGHTS:
            z = low + k * (high - low)
            away = {n: max(boxes[n][0][2] - z, z - boxes[n][1][2], 0) for n in names}
            levels.append(np.zeros(len(at), bool))
            for n in (n for n in names if away[n] <= min(away.values())):  # those at that height, or the nearest to the joint
                edge = min(0.001, (boxes[n][1][2] - boxes[n][0][2]) / 4)
                levels[-1] |= inside(n, np.column_stack([flat[at], np.full(len(at), min(max(z, boxes[n][0][2] + edge), boxes[n][1][2] - edge))]))
        through = np.logical_and.reduce(levels)
        if through.sum() >= 0.5 * levels[0].sum():
            full[at[through]] = True
    return sum(bool(full[room == k].mean() > SHARE) for k in range(len(places)))


__all__ = ["closed", "covers", "points", "rooms"]

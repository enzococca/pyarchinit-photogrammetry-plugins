"""The net area of a wall, face by face: the gross area, the area of each opening, what is left.

**Gross** is measured on the reference surface of the face - its vertical plane, the development of its cylinder, the
wall unrolled along its trace -, not on the rough surface of the stones (a leaning face counts as its projection on
that plane). It is the wall's area drawn on the face, its holes filled (a hole is an opening); with no area drawn, what
the model covers on the face's relief: at every step along the wall, from the lowest to the highest cell with the model.
So a ruined top is followed as it stands, the voids of the openings belong to the gross, and a stretch with no model at
all is not wall.

**Openings** are those drawn on the face (kept with the wall, ``results[face]["openings"]``) and those the Architecture
plugin measured, read from the project as data: that plugin need not be installed. Its opening is on a face when its
outer or its inner outline is on the wall measured at its rim, along it (45 degrees); the nearer of the two is taken.
One clearly of another wall that the depth band also lets in (over 50 cm away) is listed, not subtracted. An opening
drawn on the face is of the face, whatever its depth.
Every opening counts for its part inside the gross area only, and where two overlap the common part counts once: the
net area is the gross one less the union of the openings.

Nothing computed here is kept in the project: it is measured again each time."""
from __future__ import annotations

import csv
import uuid
from pathlib import Path

import numpy as np

from . import anchor, face_surface, walls
from .stones import drawn_region
from .texts import kind_title, metres, num, plural, t
from .walls import NotReady

ALONG = np.tan(np.radians(45.0))  # an opening turned more than this from the face is not in it
BAND_MARGIN = 0.05  # metres: beyond the depth band of the face
SHARED = 0.05  # square metres two faces must share to be said to overlap
SMALL = 1e-6  # square metres
SOURCES = {"drawn": ("disegnata", "drawn"), "architecture": ("Elementi architettonici", "Architectural elements"),
           "hole": ("buco dell'area disegnata", "hole of the area drawn")}


def source_title(source: str) -> str:
    return t(*SOURCES[source])


# ---------------------------------------------------------------------- what must be true
def check_metric(chunk) -> None:
    """An area needs metres: a chunk without scale nor references is refused."""
    try:
        from pyarchinit_photogrammetry.gui.model_measure import is_metric

        ok = is_metric(chunk)
    except ImportError:  # a program older than the measures on the 3D view
        from pyarchinit_photogrammetry.core import crs as crs_mod

        ok = bool(not crs_mod.is_local(chunk.crs) or chunk.meta.get("metric") or chunk.scalebars
                  or abs(chunk.scale - 1.0) > 1e-9)
    if not ok:
        raise NotReady(t("Il chunk non ha una scala (né riferimenti né barre di scala): le aree non sarebbero in metri "
                         "quadrati.", "The chunk has no scale (no references, no scale bars): the areas would not be "
                         "in square metres."))


def check_current(chunk, entry: dict) -> None:
    """An elevation built before the chunk was scaled or moved again has the old metres: refused."""
    try:
        from pyarchinit_photogrammetry.core.stamps import entry_stale
    except ImportError:
        return
    if entry_stale(chunk, entry):
        raise NotReady(t(f"La faccia «{entry.get('name', entry['id'])}» è stata costruita prima che cambiasse la "
                         "georeferenziazione del chunk: ricostruisci il prospetto.",
                         f"The face «{entry.get('name', entry['id'])}» was built before the georeference of the chunk "
                         "changed: build the elevation again."))


# ---------------------------------------------------------------------- geometry
def _polygons(geom):
    """The polygonal part of ``geom``, made valid (an outline that crosses itself keeps all its lobes)."""
    import shapely
    from shapely.ops import unary_union

    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    parts = [g for g in getattr(geom, "geoms", [geom]) if g.geom_type in ("Polygon", "MultiPolygon")]
    return unary_union(parts)


def _filled(geom):
    """``geom`` without its holes, and the holes."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    parts = list(getattr(geom, "geoms", [geom]))
    full = unary_union([Polygon(p.exterior) for p in parts])
    holes = [Polygon(r) for p in parts for r in p.interiors]
    return full, [h for h in holes if h.area > SMALL]


def _columns(chunk, entry: dict):
    """``(edges, bottom, top)`` of the relief of the face: the ``n + 1`` limits of its columns along ``u`` and, per
    column, the lowest and the highest ``v`` with the model (NaN: none). None when the face has no relief."""
    import rasterio

    path = Path(chunk.data_dir) / entry["relief"] if entry.get("relief") else None
    if path is None or not path.exists():
        return None
    with rasterio.open(path) as src:
        first = np.full(src.width, src.height, np.int64)
        last = np.full(src.width, -1, np.int64)
        for _ij, win in src.block_windows(1):
            ok = np.isfinite(src.read(1, window=win))  # the relief has NaN where there is no model
            some = ok.any(axis=0)
            cols = np.nonzero(some)[0] + win.col_off
            np.minimum.at(first, cols, win.row_off + ok.argmax(axis=0)[some])
            np.maximum.at(last, cols, win.row_off + win.height - 1 - ok[::-1].argmax(axis=0)[some])
        a = src.transform
        edges = a.c + a.a * np.arange(src.width + 1)
    empty = last < 0
    top = np.where(empty, np.nan, a.f + a.e * first)
    bottom = np.where(empty, np.nan, a.f + a.e * (last + 1))
    return edges, bottom, top


def _steps(edges, low, high):
    """The union of the columns ``edges[i]..edges[i + 1]`` from ``low[i]`` to ``high[i]`` (NaN: none)."""
    from shapely.geometry import box
    from shapely.ops import unary_union

    ok = np.isfinite(low) & np.isfinite(high) & (high > low)
    boxes, i = [], 0
    while i < len(low):
        j = i + 1
        if ok[i]:
            while j < len(low) and ok[j] and low[j] == low[i] and high[j] == high[i]:
                j += 1
            boxes.append(box(edges[i], low[i], edges[j], high[i]))
        i = j
    return unary_union(boxes)


def _gross(chunk, wid: str, entry: dict) -> dict:
    """What the face's gross area is made of: ``area`` (its outline), ``under`` (where an opening may add to it:
    under the top line, down to the foot of the face; None with an area drawn), ``holes``, ``kind``, ``warnings``."""
    from shapely.geometry import box

    drawn = drawn_region(chunk, wid, entry["id"])
    if drawn is not None:
        full, holes = _filled(_polygons(drawn))
        return {"area": full, "under": None, "holes": holes, "kind": "drawn", "warnings": []}
    bounds = [float(x) for x in entry["bounds"]]
    frame = box(*bounds)
    columns = _columns(chunk, entry)
    if columns is None:
        return {"area": frame, "under": None, "holes": [], "kind": "bounds", "warnings": [
            t("la faccia non ha il rilievo: l'area lorda è il rettangolo dei suoi limiti, anche dove il muro manca",
              "the face has no relief: the gross area is the rectangle of its bounds, also where the wall is missing")]}
    edges, bottom, top = columns
    warnings = []
    width = np.diff(np.clip(edges, bounds[0], bounds[2]))
    missing = float(width[~np.isfinite(top)].sum())
    if missing > max(0.05, 2.5 * abs(edges[1] - edges[0])):
        warnings.append(t(f"{metres(missing)} della faccia, in larghezza, non hanno modello a nessuna altezza: non "
                          "sono contati", f"{metres(missing)} of the face, in width, have no model at any height: they "
                          "are not counted"))
    under = np.where(np.isfinite(top), bounds[1], np.nan)
    return {"area": _steps(edges, bottom, top).intersection(frame), "holes": [], "kind": "model",
            "under": _steps(edges, under, top).intersection(frame), "warnings": warnings}


# ---------------------------------------------------------------------- the openings drawn on the face
def drawn_openings(chunk, wid: str, eid: str) -> list[dict]:
    """``{id, name, wkt}`` of the openings drawn on the face."""
    return list(walls.results(chunk, wid, eid).get("openings") or [])


def add_opening(chunk, wid: str, eid: str, outline, name: str | None = None) -> dict:
    """An opening drawn on the face: ``outline`` a polygon in ``(u, v)`` (shapely or vertices), kept with the wall."""
    from shapely.geometry import Polygon

    w, entry = walls.need_face(chunk, wid, eid)
    if not hasattr(outline, "geom_type"):
        points = np.asarray(outline, np.float64)
        outline = Polygon(points[:, :2]) if len(points) >= 3 else Polygon()
    geom = _polygons(outline)
    if geom.area <= SMALL:
        raise NotReady(t("Il contorno dell'apertura non racchiude un'area.", "The outline of the opening encloses no "
                         "area."))
    kept = drawn_openings(chunk, w["id"], entry["id"])
    if not name:
        base, i = t("Apertura", "Opening"), 1
        while f"{base} {i}" in {o["name"] for o in kept}:
            i += 1
        name = f"{base} {i}"
    rec = {"id": uuid.uuid4().hex[:8], "name": name, "wkt": geom.wkt, "anchor": anchor.make(chunk, entry)}
    walls.set_result(chunk, w["id"], entry["id"], "openings", [*kept, rec])
    return rec


def opening_now(chunk, entry: dict, rec: dict) -> tuple:
    """``(outline, None, note)``: the opening ``rec`` on its place of the wall in the face as it is now, with what is to
    be said of it ("" when nothing is); ``(outline as drawn, why, "")`` when that place is not known any more."""
    from shapely import wkt

    geom = wkt.loads(rec["wkt"])
    if not rec.get("anchor"):
        return geom, None, t("disegnata con una versione precedente: se da allora il chunk si è spostato, ridisegnala",
                             "drawn with an earlier version: if the chunk moved since, draw it again")
    try:
        now, off = anchor.place_at(chunk, entry, geom, rec["anchor"])
    except anchor.Lost as exc:
        return geom, t(f"non sottratta: {exc}; ridisegnala", f"not subtracted: {exc}; draw it again"), ""
    if not off:
        return now, None, ""
    return now, None, t(f"il chunk si è spostato: è a {num(off, 1)} m dal piano della faccia, controllala",
                        f"the chunk moved: it is {num(off, 1)} m from the plane of the face, check it")


def remove_opening(chunk, wid: str, eid: str, key: str) -> bool:
    """The opening drawn on the face whose id or name is ``key`` taken away."""
    w, entry = walls.need_face(chunk, wid, eid)
    kept = drawn_openings(chunk, w["id"], entry["id"])
    gone = next((o for k in ("id", "name") for o in kept if o[k] == key), None)
    if gone is None:
        return False
    walls.set_result(chunk, w["id"], entry["id"], "openings", [o for o in kept if o is not gone])
    return True


# ---------------------------------------------------------------------- the openings of the Architecture plugin
def architecture_openings(chunk) -> tuple[list[dict], list[str]]:
    """The records of the openings the Architecture plugin keeps in the project, and the names of those that cannot be
    placed: made before the chunk's transform or system changed."""
    data = chunk.meta.get("architecture") or {}
    found = [e for e in data.get("elements") or [] if isinstance(e, dict) and e.get("kind") == "opening"
             and (e.get("geometry") or {}).get("lines") and data.get("origin") is not None]
    made = data.get("frame")
    if found and made is not None:
        old, new = np.asarray(made["transform"], float), np.asarray(chunk.transform, float)
        size = max(1.0, float(np.abs(old[:3, 3]).max()))
        if made.get("crs") != chunk.crs or not (
                np.allclose(old[:3, :3], new[:3, :3], rtol=0.0, atol=1e-9)
                and np.allclose(old[:3, 3], new[:3, 3], rtol=0.0, atol=1e-9 * size)):
            return [], [str(e.get("name") or e.get("id")) for e in found]
    return found, []


def _meet(a, b) -> np.ndarray:
    """The plan point where two lines ``(point, direction)`` meet."""
    (p, d), (q, e) = (np.asarray(x, float) for x in (a, b))
    return p + np.linalg.solve(np.column_stack([d, -e]), q - p)[0] * d


def _reveal(lines: dict, side: str, face) -> tuple:
    """The line of the reveal ``side`` where it meets ``face``: of a stepped reveal (a rebate) the run nearest to it."""
    runs = (lines.get("runs") or {}).get(side) or []
    if not runs:
        return lines[side]
    p, d = (np.asarray(x, float) for x in face)
    across = np.array([-d[1], d[0]])
    return min(runs, key=lambda r: abs((0.5 * (np.asarray(r[2], float) + np.asarray(r[3], float)) - p) @ across))[:2]


def _arc(a, b, c, n: int = 200) -> np.ndarray:
    """``n`` points of the arc from ``a`` to ``c`` through ``b``."""
    a, b, c = (complex(*map(float, x)) for x in (a, b, c))
    w = (c - a) / (b - a)
    if abs(w.imag) < 1e-12:
        z = np.linspace(a, c, n)
    else:
        centre = (b - a) * (w - abs(w) ** 2) / (2j * w.imag) + a
        to_b, to_c = (np.angle((x - centre) / (a - centre)) % (2 * np.pi) for x in (b, c))
        turn = to_c if to_b <= to_c else to_c - 2 * np.pi
        z = centre + (a - centre) * np.exp(1j * np.linspace(0.0, turn, n))
    return np.column_stack([z.real, z.imag])


def _void(void: dict) -> np.ndarray:
    """The void under an arch, in the coordinates of the export frame, half way along its depth."""
    points = [p for p in void["outline"]["points"]]
    out = []
    for seg in void["outline"]["segments"]:
        out.extend([points[seg[1]]] if seg[0] == "L" else _arc(*(points[k] for k in seg[1:4]))[:-1])
    xy = np.asarray(out, float)
    local = np.column_stack([xy, np.full(len(xy), 0.5 * float(void.get("depth") or 0.0)), np.ones(len(xy))])
    return (local @ np.asarray(void["placement"], float).T)[:, :3]


def outline_on_face(chunk, entry: dict, e: dict, surface=None):
    """``(outline, off)``: the outline, in the face's ``(u, v)``, of an opening ``e`` of the Architecture plugin and how
    far its plane is from the wall at its rim (metres, positive towards the viewer; 0.0 without a ``surface``); None
    when it is not within the depth band, or not along the face."""
    from shapely import affinity
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    from pyarchinit_photogrammetry.engine.elevation import frame_from_dict

    frame = frame_from_dict(entry["frame"])
    o = np.asarray(chunk.meta["architecture"]["origin"], float)
    g = e["geometry"]
    low, high = float(g["bottom"]), float(g["top"])
    depth = entry.get("depth") or (-np.inf, np.inf)
    period = anchor.period(frame)

    def on_face(points):
        q = np.array(frame.coords(np.asarray(points, float) + o), float)
        if period:
            q[:, 0] += period * np.round((q[0, 0] - q[:, 0]) / period)
        return q

    best = None
    for name in ("outer", "inner"):
        a, b = (_meet(_reveal(g["lines"], side, g["lines"][name]), g["lines"][name]) for side in ("left", "right"))
        q = on_face([[*a, low], [*b, low], [*b, high], [*a, high]])
        d = float(q[:, 2].mean())
        if not np.isfinite(q).all() or not depth[0] - BAND_MARGIN <= d <= depth[1] + BAND_MARGIN:
            continue
        if abs(q[1, 2] - q[0, 2]) > ALONG * abs(q[1, 0] - q[0, 0]):
            continue
        off = d
        if surface is not None:  # at the height its plan was measured: the wall may lean
            z = float((e.get("source") or {}).get("cut_height") or o[2] + 0.5 * (low + high)) - o[2]
            c = on_face([[*a, z], [*b, z]])
            off = surface.off_rim(c[:, 0].min(), c[:, 0].max(), float(c[:, 1].mean()), float(c[:, 2].mean()))
        if best is None or abs(off) < abs(best[0]):
            best = (off, q)
    if best is None:
        return None
    parts = [Polygon(best[1][:, :2])]
    if g.get("void"):
        q = on_face(_void(g["void"]))
        if period:
            q[:, 0] += period * round((best[1][0, 0] - q[0, 0]) / period)
        parts.append(Polygon(q[:, :2]))
    shape = unary_union([_polygons(p) for p in parts])
    if period:  # across the seam of the development: its two pieces are at the two ends of the face
        shape = unary_union([affinity.translate(shape, k * period) for k in (-1, 0, 1)])
    return shape, (0.0 if surface is None else best[0])


# ---------------------------------------------------------------------- the areas
def _gross_note(kind: str, surface, gross: float) -> str:
    """What the gross area of a face is, for its row of the table; from the model, what else may be in it."""
    note = t(*GROSS_KINDS[kind])
    if kind != "model":
        return note
    note += t("; può comprendere terreno e muri dietro o davanti", "; it may hold ground and walls behind or in front")
    other = surface.other_area() if surface is not None else 0.0
    if other > max(0.05, 0.005 * gross):
        cm = num(100 * surface.near, 0)
        note += t(f": {num(other, 1)} m² stanno a più di {cm} cm dalla superficie della faccia",
                  f": {num(other, 1)} m² are more than {cm} cm from the surface of the face")
    return note + t(". Per il solo muro: Area del muro...", ". For the wall alone: Wall area...")


def face_area(chunk, wid: str, eid: str | None = None) -> dict:
    """The areas of a face (square metres): ``gross``, ``openings`` - each with its ``area``, the part ``inside`` the
    gross area, what it ``subtracted`` and a ``note`` -, ``subtracted`` (their union), ``net``; ``gross_kind`` ("drawn",
    "model" or "bounds"), ``gross_note`` and ``warnings``."""
    return _measure(chunk, wid, eid)[0]


def _measure(chunk, wid: str, eid: str | None) -> tuple:
    """``(face_area, gross polygon, frame, surface)`` of a face."""
    from shapely.geometry import Polygon, box

    from pyarchinit_photogrammetry.engine.elevation import frame_from_dict

    w, entry = walls.need_face(chunk, wid, eid)
    check_metric(chunk)
    check_current(chunk, entry)
    g = _gross(chunk, w["id"], entry)
    frame = frame_from_dict(entry["frame"])
    surface = face_surface.read(chunk, entry, frame)
    warnings = list(g["warnings"])
    if g["kind"] == "drawn" and not walls.results(chunk, w["id"], entry["id"])["stones"].get("region_anchor"):
        warnings.append(t("l'area del muro è stata disegnata con una versione precedente del plugin: se da allora il "
                          "chunk si è spostato, ridisegnala", "the wall's area was drawn with an earlier version of "
                          "the plugin: if the chunk moved since, draw it again"))
    found = [{"id": f"hole{i}", "name": t(f"Buco {i}", f"Hole {i}"), "source": "hole", "shape": h, "note": ""}
             for i, h in enumerate(g["holes"], 1)]
    left_out = []  # listed with the reason, not subtracted

    def leave(rec, area, note):
        left_out.append({**rec, "area": float(area), "inside": 0.0, "subtracted": 0.0, "note": note})

    for r in drawn_openings(chunk, w["id"], entry["id"]):
        rec = {"id": r["id"], "name": r["name"], "source": "drawn"}
        shape, why, note = opening_now(chunk, entry, r)
        if why is None:
            found.append({**rec, "shape": shape, "note": note})
        else:
            leave(rec, shape.area, why)
    placed, lost = architecture_openings(chunk)
    if lost:
        warnings.append(t(f"non sottratte, fatte prima che cambiasse la georeferenziazione: {', '.join(lost)}. "
                          "Ricostruiscile in Elementi architettonici", "not subtracted, made before the "
                          f"georeference changed: {', '.join(lost)}. Rebuild them in Architectural elements"))
    face_box = box(*entry["bounds"])
    for e in placed:
        shape, off = outline_on_face(chunk, entry, e, surface) or (None, 0.0)
        if shape is None or shape.intersection(face_box).area <= SMALL:  # of another stretch, beside it at most
            continue
        rec = {"id": e["id"], "name": e.get("name") or e["id"], "source": "architecture"}
        if abs(off) > face_surface.OTHER_WALL:
            far = num(abs(off), 1 if abs(off) >= 1 else 2)
            leave(rec, shape.area / (3 if frame.kind == "cylinder" else 1), t(
                f"di un altro muro, {far} m {'dietro' if off < 0 else 'davanti a'} questa faccia: non sottratta",
                f"of another wall, {far} m {'behind' if off < 0 else 'in front of'} this face: not subtracted"))
            continue
        note = t("da ricostruire: il suo arco è cambiato", "to be rebuilt: its arch changed") if e.get("stale") else ""
        found.append({**rec, "shape": shape, "note": note})

    gross, counted, rows = g["area"], Polygon(), []
    if g["under"] is not None:  # a door down to the ground, a void with no model below: part of the wall's outline
        for r in found:
            gross = gross.union(r["shape"].intersection(g["under"]))
    for r in found:
        shape = r.pop("shape")
        inside = shape.intersection(gross)
        new = inside.difference(counted)
        counted = counted.union(inside)
        # an opening of a cylinder is repeated a turn away: its area is that of one
        whole = shape.area / (3 if r["source"] == "architecture" and frame.kind == "cylinder" else 1)
        notes = [r["note"]] if r["note"] else []
        if inside.area <= SMALL:
            notes.append(t("fuori dal muro: non sottratta", "outside the wall: not subtracted"))
        elif inside.area < 0.995 * whole:
            notes.append(t("in parte fuori dal muro", "partly outside the wall"))
        if inside.area - new.area > max(SMALL, 0.005 * inside.area):
            notes.append(t("in parte già contata in un'altra", "partly counted in another one already"))
        rows.append({**r, "area": float(whole), "inside": float(inside.area), "subtracted": float(new.area),
                     "note": "; ".join(notes)})
    result = {"id": entry["id"], "name": entry.get("name") or entry["id"], "gross_kind": g["kind"],
              "gross_note": _gross_note(g["kind"], surface, gross.area),
              "gross": float(gross.area), "openings": rows + left_out, "subtracted": float(counted.area),
              "net": float(gross.area - counted.area), "warnings": warnings}
    return result, gross, frame, surface


def shared_area(a, b) -> float:
    """The area of the face ``b`` that is also in the face ``a`` (:func:`_measure`): the points of the surface of ``b``
    that are on the surface of ``a`` too, inside its gross area, seen from the same side."""
    import shapely

    (_ra, gross_a, frame_a, surface_a), (_rb, gross_b, frame_b, surface_b) = a, b
    if gross_a.is_empty or gross_b.is_empty:
        return 0.0
    u0, v0, u1, v1 = gross_b.bounds
    step = max(np.sqrt((u1 - u0) * (v1 - v0) / 10000.0), 0.01)
    u, v = (x.ravel() for x in np.meshgrid(np.arange(u0 + step / 2, u1, step), np.arange(v0 + step / 2, v1, step)))
    keep = shapely.contains_xy(gross_b, u, v)
    u, v = u[keep], v[keep]
    if not len(u):
        return 0.0
    d = np.zeros(len(u)) if surface_b is None else surface_b.depth(u, v)
    q = np.asarray(frame_a.coords(frame_b.point(u, v, d)), float)
    ok = np.isfinite(q).all(axis=1)
    q, look = q[ok], np.asarray(frame_b.view(u, v))[ok]
    deep = np.zeros(len(q)) if surface_a is None else surface_a.depth(q[:, 0], q[:, 1])
    both = shapely.contains_xy(gross_a, q[:, 0], q[:, 1]) & (np.abs(q[:, 2] - deep) <= face_surface.OPENING_NEAR) \
        & ((np.asarray(frame_a.view(q[:, 0], q[:, 1])) * look).sum(axis=1) > 0.7)
    return float(gross_b.area * both.sum() / len(u))


def wall_area(chunk, wid: str, eid: str | None = None) -> dict:
    """:func:`face_area` of every face of the wall (or of the face ``eid``) and their sums;
    ``warnings`` names the faces that overlap: what they share is in the sums twice."""
    w = walls.need(chunk, wid)
    keys = [walls.need_face(chunk, w["id"], eid)[1]["id"]] if eid else \
        [f for f in w["faces"] if walls.elevation(chunk, f) is not None]
    if not keys:
        raise NotReady(t(f"Il muro «{w['name']}» non ha facce: fai prima una faccia.",
                         f"The wall «{w['name']}» has no faces: make a face first."))
    measured = [_measure(chunk, w["id"], k) for k in keys]
    faces = [m[0] for m in measured]
    warnings = []
    for i, a in enumerate(measured):
        for b in measured[i + 1:]:
            shared = shared_area(a, b)
            if shared > max(SHARED, 0.01 * min(a[0]["gross"], b[0]["gross"])):
                warnings.append(t(f"le facce «{a[0]['name']}» e «{b[0]['name']}» si sovrappongono per circa "
                                  f"{num(shared, 1)} m², contati due volte nei totali",
                                  f"the faces «{a[0]['name']}» and «{b[0]['name']}» overlap by about {num(shared, 1)} "
                                  "m², counted twice in the totals"))
    return {"id": w["id"], "name": w["name"], "kind": w["kind"], "faces": faces, "warnings": warnings,
            **{k: sum(f[k] for f in faces) for k in ("gross", "subtracted", "net")}}


GROSS_KINDS = {"drawn": ("area disegnata", "area drawn"), "model": ("dal modello sulla faccia", "from the model on the "
               "face"), "bounds": ("limiti della faccia", "bounds of the face")}


def table_rows(result: dict) -> list[dict]:
    """The table of :func:`wall_area`: per face the gross area, an (negative) row per opening, the net area; the sums
    when the faces are more than one."""
    rows = []

    def add(face, kind, label, area, **more):
        rows.append({"wall": result["name"], "face": face, "row": kind, "label": label, "area": area, **more})

    for f in result["faces"]:
        add(f["name"], "gross", t("Superficie lorda", "Gross area"), f["gross"], note=f["gross_note"])
        for o in f["openings"]:
            add(f["name"], "opening", o["name"], 0.0 - o["subtracted"], source=source_title(o["source"]),
                whole=o["area"], note=o["note"], opening=o["id"] if o["source"] == "drawn" else None, face_id=f["id"])
        add(f["name"], "net", t("Superficie netta", "Net area"), f["net"], note="; ".join(f["warnings"]))
    if len(result["faces"]) > 1:
        for key, it, en in (("gross", "Totale lordo", "Gross total"), ("subtracted", "Totale aperture",
                                                                       "Openings total"), ("net", "Totale netto",
                                                                                           "Net total")):
            add("", "total_" + key, t(it, en), 0.0 - result[key] if key == "subtracted" else result[key],
                note="" if key == "subtracted" else "; ".join(result["warnings"]))
    return rows


def area_text(result: dict) -> str:
    """The table in words, for the command line."""
    lines = [f"{result['name']} ({kind_title(result['kind']).lower()})"]
    for f in result["faces"]:
        n = plural(len(f["openings"]), ("apertura", "aperture"), ("opening", "openings"))
        lines.append(t(f"{f['name']} ({f['id']}): lorda {num(f['gross'], 3)} m² ({f['gross_note']}), "
                       f"{n} {num(f['subtracted'], 3)} m², netta {num(f['net'], 3)} m²",
                       f"{f['name']} ({f['id']}): gross {num(f['gross'], 3)} m² ({f['gross_note']}), "
                       f"{n} {num(f['subtracted'], 3)} m², net {num(f['net'], 3)} m²"))
        for o in f["openings"]:
            note = f" ({o['note']})" if o["note"] else ""
            lines.append(f"  - {o['name']} [{source_title(o['source'])}, {o['id']}]: {num(o['subtracted'], 3)} m²"
                         + note)
        lines += [f"  ! {x}" for x in f["warnings"]]
    if len(result["faces"]) > 1:
        lines.append(t(f"Totale delle facce: lorda {num(result['gross'], 3)} m², aperture "
                       f"{num(result['subtracted'], 3)} m², netta {num(result['net'], 3)} m²",
                       f"Total of the faces: gross {num(result['gross'], 3)} m², openings "
                       f"{num(result['subtracted'], 3)} m², net {num(result['net'], 3)} m²"))
        lines += [f"  ! {x}" for x in result["warnings"]]
    return "\n".join(lines)


CSV_ROWS = {"gross": "lorda", "opening": "apertura", "net": "netta", "total_gross": "totale_lorda",
            "total_subtracted": "totale_aperture", "total_net": "totale_netta"}
CSV_COLUMNS = ("muro", "faccia", "riga", "nome", "origine", "area_apertura_m2", "area_m2", "nota")


def write_csv(path, result: dict) -> Path:
    """The table as a CSV (names of the columns as in the plugin's other tables): ``area_m2`` of the openings is
    negative, so that the gross area and the openings of a face add up to its net area."""
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as f:
            out = csv.writer(f)
            out.writerow(CSV_COLUMNS)
            for r in table_rows(result):
                whole = r.get("whole")
                out.writerow([r["wall"], r["face"], CSV_ROWS[r["row"]], r["label"], r.get("source", ""),
                              "" if whole is None else round(whole, 4), round(r["area"], 4), r.get("note", "")])
    except OSError as exc:
        raise NotReady(t(f"Il file non si può scrivere: {exc}", f"The file cannot be written: {exc}")) from exc
    return path

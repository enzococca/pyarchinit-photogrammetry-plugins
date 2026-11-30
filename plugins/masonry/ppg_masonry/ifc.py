"""The wall in IFC 4.3, written by the program's IFC writer (``bim.project``, 2.2.0 and later): its own file
(:func:`export_wall`) and, through ``context.add_ifc_contributions`` (stage ``"elements"``, :func:`contribute`), every
wall of a chunk in the IFC of the whole project, with the same elements and GlobalIds in both; the slabs are registered
with ``register_wall``, so the conservation plugin's features adhere to them and the architecture plugin's openings
void them, and the USM parts with ``register_unit``, so the program writes no proxy of them. With an older program
the wall's own file is IFC4, written here as before (metres, ``IfcMapConversion`` on a round origin when the chunk has
a CRS, the elements in an ``IfcSite``). An ``IfcWall`` whose solid is parametric - the outline of a face (the wall's
area drawn on it, else its bounds) extruded into the wall (``IfcExtrudedAreaSolid``):

* between two surveyed faces (two plane faces of the wall looking away from each other): from the first face's fitted
  plane to the second's, the thickness measured between them at the outline's centre;
* behind one face, by a thickness given.

A face along a wall traced on the plan (an elevation of kind ``"path"``) is a wall per straight stretch
(:func:`.path.segment_entries`): each stretch is a plane face of its own - its outline the face's cut at the corners
(the middle of each corner's arc, where the trace has its corner), on the plane fitted to that stretch -, paired with a
stretch of another face as two plane faces are; consecutive stretches are joined by ``IfcRelConnectsPathElements``
(once per pair of walls). The slabs are not mitred: at a convex corner two of them share a square of the thickness,
at a re-entrant one that square is left out. An accepted relation between two USM is written once per face, with a
stable GlobalId, whichever stretches hold the units.

``PyArchInit_Masonry`` carries the measures (lean, bulge p90, courses, mortar share, the type the measures
suggest, the counts, the thickness and how it was found); the USM drawn on the face are ``IfcBuildingElementPart`` of
the wall (``IfcRelAggregates``; USERDEFINED, object type "USM"; always the suite's GlobalId, the PyArchInit form's
``node_uuid`` as ``NodeUUID`` in ``PyArchInit_US`` when the program has the forms), the outline of each extruded across the same thickness, with
``PyArchInit_US``,
and the relationships accepted by the user as ``IfcRelConnectsElements``. Only plane faces and the stretches of a wall
traced on the plan: the developed face of a round tower is not a slab.

The GlobalIds are stable, by the rule of the plugin suite (:func:`stable_global_id`): the slab of a face is
``(chunk key, wall id, face id)``, a single slab made of all the wall's faces ``(chunk key, wall id)``, a USM of it
``(chunk key, wall id, face id, "usm", us)`` - the conservation plugin attaches its surface features to the same
wall, and a new export replaces the old one in a BIM model instead of adding a second wall."""
from __future__ import annotations

import contextlib
import locale
import uuid
from pathlib import Path

import numpy as np

from . import walls
from .texts import num, t
from .walls import NotReady


SUITE_NAMESPACE = uuid.UUID("6f1c2b0e-5a1d-4c8e-9b7a-3d2e1f0c9b8a")  # the plugin suite's: the same in every plugin


@contextlib.contextmanager
def c_numbers():
    """Numbers read and written with a decimal point while IfcOpenShell works: Qt sets the system's ``LC_NUMERIC``
    (a decimal comma in Italian) and IfcOpenShell then reads "1.5" as 1 (the program's launcher puts "C" back at
    start; a window opened later, or a script, may not have)."""
    try:
        old = locale.setlocale(locale.LC_NUMERIC)
    except locale.Error:  # pragma: no cover
        old = None
    try:
        locale.setlocale(locale.LC_NUMERIC, "C")
        yield
    finally:
        if old is not None:
            try:
                locale.setlocale(locale.LC_NUMERIC, old)
            except locale.Error:  # pragma: no cover
                pass


def stable_global_id(*parts) -> str:
    """The IFC GlobalId of the parts joined by ``/`` (a UUID 5 in the suite's namespace, compressed)."""
    import ifcopenshell.guid

    return ifcopenshell.guid.compress(uuid.uuid5(SUITE_NAMESPACE, "/".join(str(p) for p in parts)).hex)


def solid_global_id(chunk, wid: str, solid: dict, count: int) -> str:
    """The GlobalId of the slab ``solid`` of the wall ``wid``, one of ``count``: the wall's own when one slab between
    two faces is the whole wall, else its face's."""
    if count == 1 and solid.get("other") is not None:
        return stable_global_id(chunk.key, wid)
    seg = solid["entry"].get("_segment")
    if seg is not None:  # a stretch of a wall traced on the plan
        return stable_global_id(chunk.key, wid, solid["entry"]["id"], "tratto", seg["n"])
    return stable_global_id(chunk.key, wid, solid["entry"]["id"])


def slab_global_id(chunk, wid: str, eid: str, thickness: float | None = None) -> str | None:
    """The GlobalId of the slab holding the face ``eid`` (either of its two faces), as :func:`export_wall` writes it
    with this ``thickness``; None when no slab holds it."""
    solids = wall_solids(chunk, wid, thickness)
    for solid in solids:
        if eid in (solid["entry"]["id"], (solid.get("other") or {}).get("id")):
            return solid_global_id(chunk, wid, solid, len(solids))
    return None


def _fitted(chunk, wid: str, entry: dict) -> dict | None:
    """The plane fitted to the face (``{"centre", "normal"}``) when its shape was measured: of its stretch for a stretch
    of a wall traced on the plan."""
    res = walls.results(chunk, wid, entry["id"]).get("shape") or {}
    seg = entry.get("_segment")
    if seg is not None:
        segs = res.get("segments") or []
        return segs[seg["n"] - 1].get("plane") if len(segs) >= seg["n"] else None
    return res.get("plane")


def _plane_of(chunk, wid: str, entry: dict) -> tuple[np.ndarray, np.ndarray]:
    """``(point, normal towards the viewer)`` of the face: its fitted plane when measured, else its frame's plane."""
    from .shape import _frame

    plane = _fitted(chunk, wid, entry)
    if plane:
        return np.asarray(plane["centre"], float), np.asarray(plane["normal"], float)
    frame = _frame(entry)
    return frame.origin, frame.normal


def _outline(chunk, wid: str, entry: dict):
    from shapely.geometry import box

    from .stones import drawn_region

    region = drawn_region(chunk, wid, entry["id"])
    if region is not None and entry.get("_segment") is not None:  # the area drawn on the path, cut to the stretch
        from .path import segment_geometry

        region = segment_geometry(entry, region)
        if region is None or region.is_empty:
            return box(*entry["bounds"])
    return region if region is not None else box(*entry["bounds"])


PAIR_ANGLE_DEG = 15.0  # two faces are the two sides of one wall when they look within this of opposite ways
PAIR_MAX_DISTANCE = 3.0  # and are closer than this (m): a tower's opposite sides, a building's facades are not


def _solid_of(chunk, wid: str, a: dict) -> dict:
    """The slab of the face ``a`` without its thickness: the outline on its fitted plane."""
    from .shape import _frame

    frame = _frame(a)
    outline = _outline(chunk, wid, a)
    c = outline.centroid
    pa, na = _plane_of(chunk, wid, a)
    at = frame.point(np.array([c.x]), np.array([c.y]), np.array([0.0]))[0]
    denom = float(frame.normal @ na)  # the frame point moved along the frame's normal onto the fitted plane
    shift = float((pa - at) @ na / denom) if abs(denom) > 1e-6 else 0.0
    origin = frame.point(np.array([0.0]), np.array([0.0]), np.array([shift]))[0]
    return {"entry": a, "other": None, "outline": outline, "origin": origin, "u": frame.u_axis, "v": frame.v_axis,
            "into": -frame.normal, "start": at + shift * frame.normal, "frame_normal": frame.normal}


def _face_point_at(chunk, wid: str, entry: dict, h: float) -> np.ndarray:
    """The point of the face ``entry`` at its middle column and the world height ``h``, on the wall's surface: on its
    fitted plane when its shape was measured, else at the depth its elevation's relief has there, else on its frame."""
    from .shape import _frame, _relief_at, _v_at_height, read_relief

    frame = _frame(entry)
    u0, _v0, u1, _v1 = entry["bounds"]
    u = 0.5 * (u0 + u1)
    v = _v_at_height(frame, u, h)
    p0 = frame.point(np.array([u]), np.array([v]), np.array([0.0]))[0]
    plane = _fitted(chunk, wid, entry)
    d = None
    if plane:
        n, c = np.asarray(plane["normal"], float), np.asarray(plane["centre"], float)
        den = float(frame.normal @ n)
        d = float((c - p0) @ n / den) if abs(den) > 1e-6 else None
    if d is None:
        try:
            whole, at = entry, u
            if entry.get("_segment") is not None:  # the relief is the path face's: u along the path
                from .path import runs, trace_u

                pf = _frame({"frame": entry["_path_frame"]})
                whole = walls.with_bounds(chunk, walls.elevation(chunk, entry["id"]))
                at = trace_u(pf, u + runs(pf)[entry["_segment"]["n"] - 1]["t0"])
            relief, profile = read_relief(chunk, whole)
            d = _relief_at(relief, profile["transform"], at, v)
        except NotReady:
            d = None
    return frame.point(np.array([u]), np.array([v]), np.array([d or 0.0]))[0]


def _tolerance(chunk, wid: str, entries, length: float) -> float:
    """How far from each face a slice line still belongs to that face: the larger of a tenth of the distance between
    them, 5 cm and the faces' bulge (when measured). The segment's ends are on the faces' surfaces at the slice's
    height, so lean and bulge need no more; the faces' depth bands are not used (with a band of half a metre the outer
    faces of a corridor or of a cavity wall would pass for one wall)."""
    tol = max(0.1 * length, 0.05)
    for e in entries:
        sh = walls.results(chunk, wid, e["id"]).get("shape") or {}
        if sh.get("bulge_min_cm") is not None:
            tol = max(tol, abs(sh["bulge_min_cm"]) / 100.0, abs(sh["bulge_max_cm"]) / 100.0)
    return tol


def _solid_between(chunk, wid: str, a: dict, b: dict) -> bool | None:
    """Whether the space between two faces is the wall itself: the model's horizontal slice at the mid-height of the
    two faces crosses the segment between them - from the surface of one face to that of the other, at that height -
    only near its ends (within :func:`_tolerance` of each face). A slice line crossing the rest is another wall, a
    room, the inside of a building. None when the model cannot be sliced."""
    from shapely.geometry import LineString, MultiLineString

    from .faces import slice_rings
    from .shape import _frame

    heights = []
    for e in (a, b):
        frame = _frame(e)
        u0, v0, u1, v1 = e["bounds"]
        um = 0.5 * (u0 + u1)
        heights += list(frame.point(np.array([um, um]), np.array([v0, v1]), np.zeros(2))[:, 2])
    h = 0.5 * (max(min(heights[:2]), min(heights[2:])) + min(max(heights[:2]), max(heights[2:])))
    try:
        rings = slice_rings(chunk, h)
    except Exception:  # noqa: BLE001 - no model to slice
        return None
    if not rings:
        return None
    pa, pb = _face_point_at(chunk, wid, a, h), _face_point_at(chunk, wid, b, h)
    seg = LineString([pa[:2], pb[:2]])
    tol = _tolerance(chunk, wid, (a, b), seg.length)
    if 2 * tol >= seg.length:
        return True  # nothing between the two faces but their own surfaces
    inner = LineString([seg.interpolate(tol), seg.interpolate(seg.length - tol)])
    return not inner.intersects(MultiLineString([r for r in rings if len(r) >= 2]))


PAIR_OVERLAP_MIN, PAIR_OVERLAP_SHARE = 0.10, 0.2  # m, and share of the shorter face: two sides overlap this much


def _overlap(chunk, wid: str, solid: dict, b: dict) -> float:
    """How long the face ``b`` runs beside the face of ``solid`` along the wall: the outline of ``b`` put on the plane
    of ``solid``'s face, the length its ``u`` range shares with that of ``solid``'s outline (metres)."""
    from .shape import _frame

    fa, fb = _frame(solid["entry"]), _frame(b)
    ob = _outline(chunk, wid, b)
    corners = np.asarray(ob.envelope.exterior.coords)[:, :2] if not ob.is_empty else np.zeros((0, 2))
    if not len(corners):
        return 0.0
    ua = fa.coords(fb.point(corners[:, 0], corners[:, 1], np.zeros(len(corners))))[:, 0]
    a0, _v0, a1, _v1 = solid["outline"].bounds
    return float(max(0.0, min(a1, ua.max()) - max(a0, ua.min())))


def _pair_thickness(chunk, w: dict, solid: dict, b: dict) -> tuple[float | None, str]:
    """The thickness between the face of ``solid`` and the face ``b`` when they are the two sides of one wall: never in
    a tower nor between faces of one slice (the sides of a polygonal tower); they look within ``PAIR_ANGLE_DEG`` of
    opposite ways, run beside each other along the wall (:func:`_overlap`: at least ``PAIR_OVERLAP_MIN`` and
    ``PAIR_OVERLAP_SHARE`` of the shorter of the two), are closer than ``PAIR_MAX_DISTANCE`` and the space between them
    is solid (:func:`_solid_between`). ``(None, why)`` otherwise."""
    from .shape import _frame

    if b["id"] == solid["entry"]["id"]:
        return None, "same"  # two stretches of one wall traced on the plan
    slices = w.get("slices") or {}
    if w.get("kind") == "tower" or (slices.get(solid["entry"]["id"]) is not None
                                     and slices.get(solid["entry"]["id"]) == slices.get(b["id"])):
        return None, "tower"
    cos = float(_frame(b).normal @ solid["frame_normal"])
    if cos > -np.cos(np.radians(PAIR_ANGLE_DEG)):
        return None, "angle"
    pb, nb = _plane_of(chunk, w["id"], b)
    den = float(solid["into"] @ nb)
    if abs(den) < 1e-6:
        return None, "angle"
    thick = float((pb - solid["start"]) @ nb / den)
    if thick <= 0:
        return None, "side"
    if thick > PAIR_MAX_DISTANCE:
        return None, "far"
    shorter = min(solid["outline"].bounds[2] - solid["outline"].bounds[0],
                  b["bounds"][2] - b["bounds"][0])
    if _overlap(chunk, w["id"], solid, b) < max(PAIR_OVERLAP_MIN, PAIR_OVERLAP_SHARE * shorter):
        return None, "beside"  # a face further along the wall, not behind this one
    solid_between = _solid_between(chunk, w["id"], solid["entry"], b)
    if solid_between is False:
        return None, "hollow"
    return thick, ""


def wall_solids(chunk, wid: str, thickness: float | None = None) -> list[dict]:
    """The slabs of the wall: ``[{"entry", "other", "outline" (u, v), "origin", "u", "v", "into", "thickness",
    "source"}]``. A face along a wall traced on the plan counts as a plane face per straight stretch (an entry of
    :func:`.path.segment_entries`). Two plane faces of a wall or a building that are the two sides of one wall (they
    look within 15 degrees of opposite ways, run beside each other along the wall, lie less than 3 m apart and the
    model between them is solid; of several, the nearest) make one slab, its thickness measured between their fitted planes; every other plane face (a wall surveyed on one side,
    each side of a tower) makes a slab of the ``thickness`` given - without it the faces that need it are named."""
    from .path import segment_entries

    w = walls.need(chunk, wid)

    planes = []
    for e in (walls.elevation(chunk, f) for f in w["faces"]):
        kind = (e or {}).get("frame", {}).get("kind")
        if kind == "plane":
            planes.append(walls.with_bounds(chunk, e))
        elif kind == "path" and walls.with_bounds(chunk, e).get("bounds"):
            planes += segment_entries(walls.with_bounds(chunk, e))
    if not planes:
        raise NotReady(t("Il muro non ha facce piane né lungo un muro tracciato in pianta: l'IFC del muro si fa da "
                         "quelle.", "The wall has no plane face nor one along a wall traced on the plan: the wall's "
                         "IFC is made from those."))
    out, used, need, refused = [], set(), [], []
    for i, a in enumerate(planes):
        if i in used:
            continue
        solid = _solid_of(chunk, w["id"], a)
        found = []
        for j in range(i + 1, len(planes)):
            if j in used:
                continue
            thick, why = _pair_thickness(chunk, w, solid, planes[j])
            if thick is not None:
                found.append((thick, j))
            elif why in ("far", "hollow"):
                refused.append(planes[j]["name"])
        if found:  # the nearest face behind this one is its other side
            thick, j = min(found)
            used.add(j)
            solid.update(other=planes[j], thickness=thick,
                         source=t(f"misurato fra le facce «{a['name']}» e «{planes[j]['name']}»",
                                  f"measured between the faces «{a['name']}» and «{planes[j]['name']}»"))
        if solid["other"] is None:
            if not thickness or thickness <= 0:
                need.append(a["name"])
                continue
            solid.update(thickness=float(thickness),
                         source=t(f"dato ({a['name']} rilevata da una parte sola)",
                                  f"given ({a['name']} surveyed on one side only)"))
        out.append(solid)
    if need:
        extra = t(" Facce opposte troppo lontane (oltre "
                  f"{num(PAIR_MAX_DISTANCE, 0)} m) o con altro fra loro per essere le due parti di un muro: "
                  + ", ".join(sorted(set(refused))) + ".", " Opposite faces too far apart (over "
                  f"{num(PAIR_MAX_DISTANCE, 0)} m) or with something else between them to be the two sides of one "
                  "wall: " + ", ".join(sorted(set(refused))) + ".") if refused else ""
        raise NotReady(t(f"Dai lo spessore del muro: le facce {', '.join(need)} non hanno la faccia dell'altra parte "
                         "del muro." + extra, f"Give the wall's thickness: the faces {', '.join(need)} have no face on "
                         "the other side of the wall." + extra))
    return out


def wall_solid(chunk, wid: str, thickness: float | None = None) -> dict:
    """The first slab of :func:`wall_solids`."""
    return wall_solids(chunk, wid, thickness)[0]


def _pset(chunk, w: dict, solid: dict) -> dict:
    from .usm import face_units

    eid = solid["entry"]["id"]
    res = walls.results(chunk, w["id"], eid)
    sh, st = res.get("shape") or {}, res.get("stones") or {}
    props = {"Muro": w["name"], "Tipo": w["kind"], "Faccia": solid["entry"].get("name"),
             "Spessore": round(solid["thickness"], 4), "OrigineSpessore": solid["source"],
             "Facce": len(w["faces"]), "USM": len(face_units(chunk, eid))}
    seg = solid["entry"].get("_segment")
    if seg is not None:  # a stretch of a wall traced on the plan: its own lean, the bulge of the whole face
        props["Tratto"] = seg["n"]
        segs = sh.get("segments") or []
        own = segs[seg["n"] - 1] if len(segs) >= seg["n"] else {}
        sh = {**sh, **own, "surface": "plane"} if "plane" in own else {}
    if sh.get("surface") == "plane":
        props.update(StrapiomboAffidabile=bool(sh.get("lean_reliable", True)),
                     StrapiomboNota=None if sh.get("lean_reliable", True) else "non affidabile: la superficie non è "
                     "piana",
                     StrapiomboGradi=round(sh["lean_deg"], 3), StrapiomboCmPerM=round(sh["lean_cm_per_m"], 2),
                     StrapiomboVerso="verso chi guarda" if sh.get("lean_toward") == "out" else "all'indietro",
                     StrapiomboAzimut=None if sh.get("lean_azimuth") is None else round(sh["lean_azimuth"], 1),
                     SpanciamentoP90Cm=round(sh.get("bulge_p90_cm", 0.0), 2),
                     SpanciamentoMinCm=round(sh["bulge_min_cm"], 2), SpanciamentoMaxCm=round(sh["bulge_max_cm"], 2))
    if st.get("typology"):
        props.update(Pietre=st["stones"], Filari=st["courses"], QuotaMalta=round(st["mortar"], 4),
                     TipoSuggerito=st["typology"]["line"])
    return {k: v for k, v in props.items() if v is not None}


PSET_MASONRY = "PyArchInit_Masonry"  # "Pset_" is buildingSMART's: renamed in 0.3.0 with the program's sets
PSET_US = "PyArchInit_US"


def host():
    """The program's IFC writer (``bim.project``, 2.2.0 and later: one IFC 4.3 for the project, the plugins adding to
    it), or None with an older program (the wall's own IFC4 file is then written here as before)."""
    try:
        from pyarchinit_photogrammetry.bim import project
    except Exception:  # noqa: BLE001 - an older program
        return None
    if getattr(project, "HOOK", 0) < 1 or not hasattr(project, "write_contributions_ifc"):
        return None
    return project


def export_wall(chunk, wid: str, path, thickness: float | None = None, project: str | None = None,
                site: str | None = None) -> dict:
    """The wall's IFC in ``path``: an ``IfcWall`` per slab of :func:`wall_solids`, written with a decimal point
    whatever the numeric locale (:func:`c_numbers`). IFC 4.3 through the program's writer (:func:`host`) - the same
    elements and GlobalIds as in the IFC of the project -, IFC4 with an older program. A thickness given is kept with
    the wall for the IFC of the project. Returns ``{"path", "thickness", "source" (of the first slab), "parts",
    "relations", "walls", "sources", "schema", "errors" (of the validation)}``."""
    w = walls.need(chunk, wid)
    solids = wall_solids(chunk, w["id"], thickness)
    if thickness and any(s_.get("other") is None for s_ in solids):
        walls.set_result(chunk, w["id"], None, "ifc_thickness", float(thickness))
    hosting = host()
    if hosting is None:
        with c_numbers():
            return _export_wall(chunk, w, solids, path, project, site)
    return _export_hosted(hosting, chunk, w, solids, path, thickness, project, site)


def _corners(solids) -> np.ndarray:
    """World points of the slabs (their outlines' bounds on both faces): the origin of a file covers them."""
    pts = []
    for s_ in solids:
        u0, v0, u1, v1 = s_["outline"].bounds
        for x in (u0, u1):
            for y in (v0, v1):
                p = s_["origin"] + x * s_["u"] + y * s_["v"]
                pts += [p, p + s_["thickness"] * s_["into"]]
    return np.asarray(pts, np.float64)


def _export_hosted(hosting, chunk, w: dict, solids, path, thickness, project, site) -> dict:
    stats = _stats()
    failed: list = []

    def provider(ch, ifc):
        try:
            write_wall(ch, ifc, w, solids, stats)
        except Exception as exc:
            failed.append(exc)
            raise

    from . import __version__

    doc = getattr(chunk, "document", None)
    records = None
    if doc is not None and hasattr(hosting, "load_us_records") and any(
            _units_of(chunk, s_) for s_ in solids):  # the forms' node_uuid: the same ids as in the project's file
        records = hosting.load_us_records(doc)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    report = hosting.write_contributions_ifc(
        chunk, path, [hosting.Contribution("masonry", "elements", provider, __version__)], extent=_corners(solids),
        options={"plugins": {"masonry": {"walls": [w["id"]], "thickness": thickness}}}, name=project, site=site,
        us_records=records)
    if failed:
        raise failed[0]
    return {"path": path, "thickness": solids[0]["thickness"], "source": solids[0]["source"],
            "parts": stats["parts"], "relations": stats["relations"], "area": float(solids[0]["outline"].area),
            "walls": len(solids), "sources": [s_["source"] for s_ in solids], "schema": report.schema,
            "errors": list(report.errors)}


def _stats() -> dict:
    return {"walls": 0, "parts": 0, "relations": 0, "skipped": []}


def _units_of(chunk, solid) -> list:
    """The USM drawn on the slab's face (cut to its stretch for a wall traced on the plan): ``[(polygon, record)]``."""
    from .usm import face_units

    seg = solid["entry"].get("_segment")
    out = []
    for g, rec in face_units(chunk, solid["entry"]["id"]):
        if seg is not None:
            from .path import segment_geometry

            g = segment_geometry(solid["entry"], g)
            if g is None or g.is_empty or g.area <= 0:
                continue
        out.append((g if g.geom_type == "Polygon" else max(g.geoms, key=lambda x: x.area), rec))
    return out


def _node_uuid(ifc, rec: dict):
    """The ``node_uuid`` of the unit's PyArchInit form (the drawing's attributes, else the forms the program loaded),
    or None: a property of the part, never its GlobalId."""
    attrs = rec.get("attributes") or {}
    if attrs.get("node_uuid"):
        return str(attrs["node_uuid"])
    records = getattr(ifc, "_records", None)
    try:
        form = records.get(rec.get("us"), rec.get("area"), rec.get("tipo") or "USM") if records else {}
    except Exception:  # noqa: BLE001 - a program without the forms' lookup
        form = {}
    return str(form["node_uuid"]) if (form or {}).get("node_uuid") else None


def _filled(outline):
    """The outline without its holes: an opening in the wall's area is still in the wall (for ``wall_for``)."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    return unary_union([Polygon(p.exterior) for p in getattr(outline, "geoms", [outline])
                        if p.geom_type == "Polygon" and not p.is_empty])


def _extrusion(model, body, geom, depth):
    """The outline ``(u, v)`` extruded ``depth`` along the local z (into the wall): local x = u, local y = z x x =
    -v, so the outline is written as (u, -v); a wall's area in several parts is one solid per part."""
    items = []
    for poly in getattr(geom, "geoms", [geom]):
        if poly.geom_type != "Polygon" or poly.is_empty:
            continue
        ring = [(float(x), float(-y)) for x, y in np.asarray(poly.exterior.coords)[:-1]]
        pts = model.createIfcCartesianPointList2D(ring + [ring[0]])
        profile = model.createIfcArbitraryClosedProfileDef("AREA", None, model.createIfcIndexedPolyCurve(pts))
        items.append(model.createIfcExtrudedAreaSolid(profile, None, model.createIfcDirection((0.0, 0.0, 1.0)),
                                                      float(depth)))
    rep = model.createIfcShapeRepresentation(body, "Body", "SweptSolid", items)
    return model.createIfcProductDefinitionShape(None, None, [rep])


def _options(ifc) -> dict:
    return dict(((getattr(ifc, "options", None) or {}).get("plugins") or {}).get("masonry") or {})


def contribute(chunk, ifc) -> None:
    """``provider(chunk, ifc)`` of the program's IFC of the project (stage ``"elements"``, ``context.ifc_hook`` 1):
    every wall of the chunk with plane faces or faces along a wall traced on the plan, its slabs as ``IfcWall`` in an
    ``IfcBuilding`` (*Strutture*; one of its own for a building or a tower), with the GlobalIds of the wall's own IFC.
    A wall surveyed on one side takes the thickness given at its last export (or ``options["plugins"]["masonry"]
    ["thickness"]``: a number, or ``{wall id: number}``); without one it is left out and said in the report."""
    opts = _options(ifc)
    chosen = opts.get("walls")
    stats = opts.get("stats") if isinstance(opts.get("stats"), dict) else _stats()
    for w in walls.walls(chunk):
        if chosen is not None and w["id"] not in chosen:
            continue
        given = opts.get("thickness")
        if isinstance(given, dict):
            given = given.get(w["id"])
        given = given or w.get("ifc_thickness")
        try:
            solids = wall_solids(chunk, w["id"], given)
        except NotReady as exc:
            stats["skipped"].append(w["name"])
            ifc.note(t(f"Murature: muro «{w['name']}» non scritto: {exc}",
                       f"Masonry: wall «{w['name']}» not written: {exc}"))
            continue
        write_wall(chunk, ifc, w, solids, stats)


def write_wall(chunk, ifc, w: dict, solids: list, stats: dict | None = None) -> dict:
    """The slabs ``solids`` of the wall ``w`` in the program's file ``ifc`` (a ``bim.project.ProjectIfc``): an
    ``IfcWall`` per slab (registered with ``register_wall``: the conservation and architecture plugins host on it), its
    USM as ``IfcBuildingElementPart`` (``register_unit``: the program writes no proxy of them), the accepted relations
    between USM and the joints of the stretches of a traced wall. A slab whose GlobalId is already in the file is left
    as it is."""
    from .usm import unit_label

    stats = stats if stats is not None else _stats()
    container = ifc.structure(w["name"] if w.get("kind") in ("building", "tower") else None)
    model, body = ifc.file, ifc.contexts["Body"]
    seen_by_face: dict = {}
    by_stretch: dict = {}
    written: set = set()
    for solid in solids:
        gid = solid_global_id(chunk, w["id"], solid, len(solids))
        if ifc.element(gid) is not None:  # one GlobalId, one element
            continue
        name = w["name"] if len(solids) == 1 else f"{w['name']} - {solid['entry'].get('name', '')}"
        wall_e = ifc.create("IfcWall", gid, name, predefined_type="SOLIDWALL", container=container,
                            placement=ifc.placement(solid["origin"], x_axis=solid["u"], z_axis=solid["into"],
                                                    container=container))
        wall_e.Representation = _extrusion(model, body, solid["outline"], solid["thickness"])
        ifc.pset(wall_e, PSET_MASONRY, _pset(chunk, w, solid))
        ifc.register_wall(wall_e, {"origin": solid["origin"], "u": solid["u"], "v": solid["v"],
                                   "into": solid["into"], "thickness": solid["thickness"],
                                   "outline": _filled(solid["outline"])})
        stats["walls"] += 1
        eid = solid["entry"]["id"]
        seen = seen_by_face.setdefault(eid, {})  # a USM cut by the corners of a path: one part per stretch
        for own, e in ((True, solid["entry"]), (False, solid.get("other") or {})):  # both faces of the slab
            if e.get("_segment") is not None:
                by_stretch[(e["id"], e["_segment"]["n"])] = (wall_e, own)
        by_label = {}
        for poly, rec in _units_of(chunk, solid):
            us = rec.get("us")
            seen[us] = seen.get(us, 0) + 1  # a USM drawn in two pieces: the second one numbered
            # always the suite's id (chunk, wall, face, unit): the same in every file, whatever forms are loaded
            pid = stable_global_id(chunk.key, w["id"], eid, "usm", us, *((seen[us],) if seen[us] > 1 else ()))
            first = seen[us] == 1 and ifc.unit(rec.get("tipo") or "USM", us, rec.get("area")) is None
            if ifc.element(pid) is not None:
                continue
            part = ifc.create("IfcBuildingElementPart", pid, unit_label(rec), predefined_type="USERDEFINED",
                              object_type="USM", container=wall_e,
                              placement=ifc.placement(solid["origin"], x_axis=solid["u"], z_axis=solid["into"],
                                                      container=wall_e))
            part.Representation = _extrusion(model, body, poly, solid["thickness"])
            attrs = rec.get("attributes") or {}
            ifc.pset(part, PSET_US, {k: str(v) for k, v in {
                "us": us, "unita_tipo": rec.get("tipo"), "area": rec.get("area"), "sito": rec.get("sito"),
                "d_stratigrafica": attrs.get("d_stratigrafica"),
                "NodeUUID": _node_uuid(ifc, rec)}.items() if v not in (None, "")})
            if first:
                ifc.register_unit(part, rec.get("tipo") or "USM", us, rec.get("area"))
            by_label[unit_label(rec)] = part
            stats["parts"] += 1
        usm_res = walls.results(chunk, w["id"], eid).get("usm") or {}
        for r in usm_res.get("accepted_full") or []:
            a, b = by_label.get(r["unit"]), by_label.get(r["other"])
            key = (eid, r["unit"], r["relation"], r["other"])
            rid = stable_global_id(chunk.key, w["id"], *key)
            if a is not None and b is not None and key not in written and ifc.element(rid) is None:
                written.add(key)
                model.create_entity("IfcRelConnectsElements", GlobalId=rid, Name=r["relation"],
                                    Description="rapporto stratigrafico proposto dalla geometria e accettato",
                                    RelatingElement=a, RelatedElement=b)
                stats["relations"] += 1
    _joints(chunk, w, by_stretch, model, lambda gid: ifc.element(gid) is None)
    return stats


def _joints(chunk, w, by_stretch: dict, model, free=lambda gid: True) -> None:
    """``IfcRelConnectsPathElements`` between consecutive stretches of a wall traced on the plan, once per pair."""
    joined: set = set()
    # the stretches of the faces that own their slabs first: their order along the wall is that of the joints
    for (eid, n), (wall_a, _own) in sorted(by_stretch.items(), key=lambda kv: (not kv[1][1], kv[0][0], kv[0][1])):
        wall_b = (by_stretch.get((eid, n + 1)) or (None,))[0]
        pair = None if wall_b is None or wall_b is wall_a else frozenset((wall_a.GlobalId, wall_b.GlobalId))
        gid = stable_global_id(chunk.key, w["id"], eid, "angolo", n)
        if pair is not None and pair not in joined and free(gid):  # two stretches meet at the trace's corner: once
            joined.add(pair)
            model.create_entity("IfcRelConnectsPathElements", GlobalId=gid, Name=f"angolo {n}",
                                RelatingElement=wall_a, RelatedElement=wall_b, RelatingPriorities=[],
                                RelatedPriorities=[], RelatingConnectionType="ATEND", RelatedConnectionType="ATSTART")


def _export_wall(chunk, w: dict, solids: list, path, project: str | None = None, site: str | None = None) -> dict:
    """The wall's own IFC4 file, with a program older than 2.2.0 (no IFC writer to host the plugins)."""
    import ifcopenshell
    import ifcopenshell.api.aggregate
    import ifcopenshell.api.context
    import ifcopenshell.api.georeference
    import ifcopenshell.api.pset
    import ifcopenshell.api.root
    import ifcopenshell.api.spatial
    import ifcopenshell.api.unit

    from pyarchinit_photogrammetry.core import crs as crs_mod

    from .usm import unit_label

    solid = solids[0]
    doc = getattr(chunk, "document", None)
    model = ifcopenshell.file(schema="IFC4")
    proj = ifcopenshell.api.root.create_entity(model, ifc_class="IfcProject", name=project or "Rilievo")
    ifcopenshell.api.unit.assign_unit(model, length={"is_metric": True, "raw": "METERS"},
                                      area={"is_metric": True, "raw": "METERS"},
                                      volume={"is_metric": True, "raw": "METERS"})
    ctx = ifcopenshell.api.context.add_context(model, context_type="Model")
    body = ifcopenshell.api.context.add_context(model, context_type="Model", context_identifier="Body",
                                                target_view="MODEL_VIEW", parent=ctx)
    origin = np.floor(solid["origin"])
    if not crs_mod.is_local(chunk.crs):
        ifcopenshell.api.georeference.add_georeferencing(model)
        epsg, vertical = crs_mod.epsg_code(chunk.crs), crs_mod.vertical_part(chunk.crs)
        ifcopenshell.api.georeference.edit_georeferencing(
            model, projected_crs={"Name": f"EPSG:{epsg}" if epsg else str(crs_mod.horizontal(chunk.crs)),
                                  **({"VerticalDatum": vertical} if vertical else {})},
            coordinate_operation={"Eastings": float(origin[0]), "Northings": float(origin[1]),
                                  "OrthogonalHeight": float(origin[2]), "XAxisAbscissa": 1.0, "XAxisOrdinate": 0.0,
                                  "Scale": 1.0})
    site_name = site or ((doc.meta.get("sito") if doc is not None else None) or "Sito")
    site_e = ifcopenshell.api.root.create_entity(model, ifc_class="IfcSite", name=site_name)
    ifcopenshell.api.aggregate.assign_object(model, products=[site_e], relating_object=proj)

    def placement(solid):
        loc = solid["origin"] - origin
        return model.createIfcLocalPlacement(None, model.createIfcAxis2Placement3D(
            model.createIfcCartesianPoint(tuple(map(float, loc))),
            model.createIfcDirection(tuple(map(float, solid["into"]))),
            model.createIfcDirection(tuple(map(float, solid["u"])))))

    parts_n = relations = 0
    seen_by_face: dict = {}
    by_stretch: dict = {}
    written: set = set()  # the accepted relations of a face, once whichever stretches hold their units
    for solid in solids:
        name = w["name"] if len(solids) == 1 else f"{w['name']} - {solid['entry'].get('name', '')}"
        wall_e = ifcopenshell.api.root.create_entity(model, ifc_class="IfcWall", name=name,
                                                     predefined_type="SOLIDWALL")
        wall_e.GlobalId = solid_global_id(chunk, w["id"], solid, len(solids))
        eid = solid["entry"]["id"]
        seen = seen_by_face.setdefault(eid, {})
        for own, e in ((True, solid["entry"]), (False, solid.get("other") or {})):
            if e.get("_segment") is not None:
                by_stretch[(e["id"], e["_segment"]["n"])] = (wall_e, own)
        ifcopenshell.api.spatial.assign_container(model, products=[wall_e], relating_structure=site_e)
        wall_e.ObjectPlacement = placement(solid)
        wall_e.Representation = _extrusion(model, body, solid["outline"], solid["thickness"])
        pset = ifcopenshell.api.pset.add_pset(model, product=wall_e, name=PSET_MASONRY)
        ifcopenshell.api.pset.edit_pset(model, pset=pset, properties=_pset(chunk, w, solid))
        parts, by_label = [], {}
        for poly, rec in _units_of(chunk, solid):
            part = ifcopenshell.api.root.create_entity(model, ifc_class="IfcBuildingElementPart",
                                                       name=unit_label(rec))
            us = rec.get("us")
            seen[us] = seen.get(us, 0) + 1
            part.GlobalId = stable_global_id(chunk.key, w["id"], eid, "usm", us,
                                             *((seen[us],) if seen[us] > 1 else ()))
            part.ObjectPlacement = placement(solid)
            part.Representation = _extrusion(model, body, poly, solid["thickness"])
            ps = ifcopenshell.api.pset.add_pset(model, product=part, name=PSET_US)
            attrs = rec.get("attributes") or {}
            ifcopenshell.api.pset.edit_pset(model, pset=ps, properties={k: str(v) for k, v in {
                "us": rec.get("us"), "unita_tipo": rec.get("tipo"), "area": rec.get("area"), "sito": rec.get("sito"),
                "d_stratigrafica": attrs.get("d_stratigrafica")}.items() if v not in (None, "")})
            parts.append(part)
            by_label[unit_label(rec)] = part
        if parts:
            ifcopenshell.api.aggregate.assign_object(model, products=parts, relating_object=wall_e)
        parts_n += len(parts)
        usm_res = walls.results(chunk, w["id"], eid).get("usm") or {}
        for r in usm_res.get("accepted_full") or []:
            a, b = by_label.get(r["unit"]), by_label.get(r["other"])
            key = (eid, r["unit"], r["relation"], r["other"])
            if a is not None and b is not None and key not in written:
                written.add(key)
                model.create_entity("IfcRelConnectsElements", GlobalId=stable_global_id(chunk.key, w["id"], *key),
                                    Name=r["relation"],
                                    Description="rapporto stratigrafico proposto dalla geometria e accettato",
                                    RelatingElement=a, RelatedElement=b)
                relations += 1
    _joints(chunk, w, by_stretch, model)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    model.write(str(path))
    first = solids[0]
    return {"path": path, "thickness": first["thickness"], "source": first["source"], "parts": parts_n,
            "relations": relations, "area": float(first["outline"].area), "walls": len(solids),
            "sources": [s_["source"] for s_ in solids], "schema": "IFC4", "errors": []}

"""The elements as parametric IFC solids, written by the program's IFC writer (``bim.project``, 2.2.0 and later: IFC
4.3, the program's project, site, origin and georeference) - the plugin's own file (:func:`export`) and, through
``context.add_ifc_contributions`` (stage ``"openings"``, :func:`contribute`), the elements of a chunk in the IFC of the
whole project, with the same GlobalIds in both. With an older program the file is IFC4, written here as before
(project "Rilievo" and site "Sito", lengths in metres, ``IfcMapConversion`` and ``IfcProjectedCRS`` on the chunk's
export origin - the same as the STEP files -, each element contained in the site). The plugin's own file keeps the
chunk's export origin as the file's origin in both cases.

* a column: ``IfcColumn`` with an ``IfcRevolvedAreaSolid``, the half-section ``(r, z)`` as an
  ``IfcArbitraryClosedProfileDef`` revolved about the element's z axis;
* a moulding: ``IfcMember`` (MOULDING... IFC has no such type: ``USERDEFINED`` with object type "Moulding") with an
  ``IfcExtrudedAreaSolid`` when the path is straight, else an ``IfcFixedReferenceSweptAreaSolid`` on an
  ``IfcIndexedPolyCurve`` directrix with the fixed reference up (mitred corners, as the STEP; in IFC 4.3 a subtype of
  ``IfcDirectrixCurveSweptAreaSolid``, the same call, its volume read back within 1 %);
* an arch or a vault: ``IfcBuildingElementProxy`` (object type "Arch" / "Vault") with the ring's section (lines
  and arcs: ``IfcIndexedPolyCurve`` with ``IfcLineIndex`` and ``IfcArcIndex``) extruded along the plane's normal;
* an opening: ``IfcOpeningElement`` (OPENING) with the plan of the void (``IfcArbitraryClosedProfileDef``) as an
  ``IfcExtrudedAreaSolid`` from the sill up, and the void under its arch (lines and arcs) extruded across the wall
  when an arch closes it; a door or a window also as ``IfcDoor`` / ``IfcWindow`` (DOOR / WINDOW) with the same solid
  and ``OverallWidth`` / ``OverallHeight``. The opening voids (``IfcRelVoidsElement``) the wall the file already holds
  there (``wall_for``: the masonry plugin's, or the conservation plugin's slab); only when none holds it, a stand-in
  ``IfcWall`` "Muro (porzione misurata)" around the openings of one stretch (``PyArchInit_StandIn``).

``PyArchInit_Element`` (``Pset_PyArchInit_Element`` before 0.3.0: ``Pset_`` is buildingSMART's): kind, method,
name, the parameters (metres and degrees), the fit (median, p90, max in metres, points), the source and a note that
the solid is an interpretation of the measured model; ``PyArchInit_Element_Quantities`` the volume and the area of
the solid. The GlobalIds are stable, by the rule of the plugin suite: an element ``(chunk key, "architecture",
element id)``, its door or window ``(..., "door" | "window")``, a stand-in wall ``(chunk key, "architecture", "host",
the ids of its openings sorted)``. The chunk's mesh may be written beside the elements in the plugin's own file
(``IfcGeographicElement``), so the HBIM model holds both.
"""
from __future__ import annotations

import contextlib
import json
import locale
import uuid
from pathlib import Path

import numpy as np

from .texts import t

PSET = "PyArchInit_Element"
FRAMES = ("Lengths in metres. P_world_*, P_axis_point and P_axis_direction: the CRS of the map conversion (world). "
          "P_springing, P_centre_u, P_centre_v, P_span, P_rise and the other arch values: the section plane, u "
          "along it and v up, from the plane's origin (Source.plane, world); P_wall_u, P_v_range, P_window_used of a "
          "moulding: the plane normal to its path at the station, u = up x tangent, v up, from the path's point. "
          "P_sill, P_lintel, P_springing, P_ground of an opening: world heights; P_splay_left/right: degrees, positive "
          "when the reveal opens out towards the inner face; P_world_axis: across the wall towards the outer face. The "
          "geometry: the IFC's local coordinates, the map conversion's origin added.")
QTO = "PyArchInit_Element_Quantities"
METHOD = "pyarchinit-photogrammetry: solido CadQuery (OpenCascade)"
SUITE_NAMESPACE = uuid.UUID("6f1c2b0e-5a1d-4c8e-9b7a-3d2e1f0c9b8a")  # the plugin suite's: the same in every plugin


def stable_global_id(*parts) -> str:
    """The IFC GlobalId of the parts joined by ``/`` (a UUID 5 in the suite's namespace, compressed)."""
    import ifcopenshell.guid

    return ifcopenshell.guid.compress(uuid.uuid5(SUITE_NAMESPACE, "/".join(str(p) for p in parts)).hex)


def element_global_id(key, e: dict, filling: str | None = None) -> str:
    """The GlobalId of the element ``e`` of the chunk ``key`` (of its door or window with ``filling``)."""
    return stable_global_id(key, "architecture", e.get("id") or e.get("name"), *((filling,) if filling else ()))


def host_global_id(key, openings) -> str:
    """The GlobalId of the stand-in wall of the ``openings`` (their ids)."""
    return stable_global_id(key, "architecture", "host", *sorted(str(i) for i in openings))


def host():
    """The program's IFC writer (``bim.project``, 2.2.0 and later), or None with an older program (the file is then
    IFC4, written here as before)."""
    try:
        from pyarchinit_photogrammetry.bim import project
    except Exception:  # noqa: BLE001 - an older program
        return None
    if getattr(project, "HOOK", 0) < 1 or not hasattr(project, "write_contributions_ifc"):
        return None
    return project


def _require():
    try:
        import ifcopenshell.api  # noqa: F401
    except ImportError as exc:  # pragma: no cover
        raise ImportError(t("L'IFC richiede ifcopenshell: pip install 'pyarchinit-photogrammetry[bim]'.",
                            "IFC needs ifcopenshell: pip install 'pyarchinit-photogrammetry[bim]'.")) from exc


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


def _plain(value):
    if isinstance(value, (bool, int, float, str)) or value is None:
        return value
    return json.dumps(value, ensure_ascii=False)


def properties(e: dict, host: str | None = None) -> dict:
    """The property set of an element: every scalar parameter, the fit, the source; ``host``: the name of the
    surveyed wall an opening voids (None: the stand-in)."""
    params = e.get("params") or {}
    method = params.get("method") or params.get("type") or params.get("opening_type") or ""
    props = {"Kind": e["kind"], "Method": str(method),
             "Name": e.get("name") or "",
             "Interpretation": t("Solido idealizzato dal modello fotogrammetrico misurato: lo scarto dice quanto il "
                                 "modello se ne discosta.", "An idealised solid from the measured photogrammetric "
                                 "model: the fit says how far the model is from it.")}
    for k, v in (e.get("params") or {}).items():
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v is not None and np.isfinite(v):
            props["P_" + k] = float(v) if isinstance(v, float) else int(v)
        elif isinstance(v, str):
            props["P_" + k] = v
        elif v is not None and not isinstance(v, bool):
            props["P_" + k] = _plain(v)
    fit = e.get("fit") or {}
    for k in ("median", "p90", "max"):
        if fit.get(k) is not None:
            props[f"Fit_{k}_m"] = float(fit[k])
    props["Fit_points"] = int(fit.get("points") or 0)
    if e["kind"] in ("arch", "vault"):
        from .elements import candidates_text

        props["Fit_candidates"] = candidates_text(e.get("params") or {})
    if e.get("warnings"):
        props["Warnings"] = " ".join(e["warnings"])
    props["Frames"] = FRAMES
    # parametric for every kind: a raking or turning moulding's fixed-reference sweep is read back with the volume and
    # the bounding box of CadQuery's solid (tested), so nothing is written as a tessellation
    props["Representation"] = "parametric"
    if e["kind"] == "opening":
        props["Host"] = host or t("un muro sostitutivo «Muro (porzione misurata)», non un muro rilevato",
                                  "a stand-in wall 'Wall (measured stretch)', not a surveyed wall")
    props["Source"] = _plain(e.get("source") or {})
    if e.get("notes"):
        props["Notes"] = e["notes"]
    return props


class _Writer:
    def __init__(self, model, body):
        self.m, self.body = model, body

    def p2(self, x, y):
        return self.m.createIfcCartesianPoint((float(x), float(y)))

    def p3(self, x, y, z):
        return self.m.createIfcCartesianPoint((float(x), float(y), float(z)))

    def d3(self, x, y, z):
        return self.m.createIfcDirection((float(x), float(y), float(z)))

    def axes(self, origin, z_axis=None, x_axis=None):
        return self.m.createIfcAxis2Placement3D(self.p3(*origin), None if z_axis is None else self.d3(*z_axis),
                                                None if x_axis is None else self.d3(*x_axis))

    def closed_polygon(self, pts):
        """A closed profile of straight lines (the first point repeated at the end)."""
        pts = [tuple(map(float, p)) for p in pts]
        if pts[0] != pts[-1]:
            pts.append(pts[0])
        curve = self.m.createIfcIndexedPolyCurve(self.m.createIfcCartesianPointList2D(pts), None, False)
        return self.m.createIfcArbitraryClosedProfileDef("AREA", None, curve)

    def closed_curve(self, outline: dict):
        """A closed profile of lines and three-point arcs (the engine's outline: indices from 0)."""
        pts = [tuple(map(float, p)) for p in outline["points"]]
        segs = []
        for s in outline["segments"]:
            idx = tuple(int(i) + 1 for i in s[1:])
            segs.append(self.m.createIfcLineIndex(idx) if s[0] == "L" else self.m.createIfcArcIndex(idx))
        curve = self.m.createIfcIndexedPolyCurve(self.m.createIfcCartesianPointList2D(pts), segs, False)
        return self.m.createIfcArbitraryClosedProfileDef("AREA", None, curve)

    def representation(self, items, kind="SweptSolid"):
        return self.m.createIfcShapeRepresentation(self.body, "Body", kind, items)


def _placement_axes(w: _Writer, matrix):
    return w.axes(*_axes_of(matrix))


def _axes_of(matrix) -> tuple:
    m = np.asarray(matrix, float)
    return m[:3, 3], m[:3, 2], m[:3, 0]


def solid_for(w: _Writer, e: dict):
    """``(representation, (origin, z axis, x axis))`` of an element's solid: its placement in the export frame (the
    axes None: those of the frame)."""
    g = e["geometry"]
    if e["kind"] == "column":
        prof = np.asarray(g["profile"], float)
        pts = [(0.0, prof[0, 1])] + [tuple(p) for p in prof] + [(0.0, prof[-1, 1])]
        area = w.closed_polygon(pts)
        # the profile plane: x = r (local x), y = z (local z); the axis is the profile's y axis
        solid = w.m.createIfcRevolvedAreaSolid(area, w.axes((0, 0, 0), (0, -1, 0), (1, 0, 0)),
                                               w.m.createIfcAxis1Placement(w.p3(0, 0, 0), w.d3(0, 1, 0)), 2 * np.pi)
        return w.representation([solid]), _axes_of(g["placement"])
    if e["kind"] == "moulding":
        path = np.asarray(g["path"], float)
        sec = np.asarray(g["section"], float)
        t0 = path[1] - path[0]
        t0 /= np.linalg.norm(t0)
        up = np.array([0.0, 0.0, 1.0]) if abs(t0[2]) < 0.999 else np.array([0.0, 1.0, 0.0])
        u0 = np.cross(up, t0)
        u0 /= np.linalg.norm(u0)
        v0 = np.cross(t0, u0)
        if len(path) == 2:
            area = w.closed_polygon(sec)
            solid = w.m.createIfcExtrudedAreaSolid(area, w.axes((0, 0, 0)), w.d3(0, 0, 1),
                                                   float(np.linalg.norm(path[1] - path[0])))
            return w.representation([solid]), (path[0], t0, u0)
        # IfcFixedReferenceSweptAreaSolid: the profile's x follows the fixed reference (up), its y = tangent x up
        # = -u: a section point (u, v) is (v, -u) of the profile
        area = w.closed_polygon(np.column_stack([sec[:, 1], -sec[:, 0]]))
        rel = path - path[0]
        points = w.m.createIfcCartesianPointList3D([tuple(map(float, p)) for p in rel])
        directrix = w.m.createIfcIndexedPolyCurve(points, None, False)
        solid = w.m.createIfcFixedReferenceSweptAreaSolid(area, w.axes((0, 0, 0)), directrix, None, None,
                                                          w.d3(*(v0 if abs(t0[2]) > 0.999 else up)))
        return w.representation([solid], "AdvancedSweptSolid"), (path[0], None, None)
    if e["kind"] == "opening":
        bottom, top = float(g["bottom"]), float(g["top"])
        items = [w.m.createIfcExtrudedAreaSolid(w.closed_polygon(g["plan"]), w.axes((0, 0, bottom)), w.d3(0, 0, 1),
                                                top - bottom)]
        if g.get("void"):
            vd = g["void"]
            items.append(w.m.createIfcExtrudedAreaSolid(w.closed_curve(vd["outline"]),
                                                        _placement_axes(w, vd["placement"]), w.d3(0, 0, 1),
                                                        float(vd["depth"])))
        return w.representation(items), ((0.0, 0.0, 0.0), None, None)
    area = w.closed_curve(g["outline"])
    solid = w.m.createIfcExtrudedAreaSolid(area, w.axes((0, 0, 0)), w.d3(0, 0, 1), float(g["depth"]))
    return w.representation([solid]), _axes_of(g["placement"])


IFC_CLASS = {"column": ("IfcColumn", "COLUMN", None), "moulding": ("IfcMember", "USERDEFINED", "Moulding"),
             "arch": ("IfcBuildingElementProxy", "USERDEFINED", "Arch"),
             "vault": ("IfcBuildingElementProxy", "USERDEFINED", "Vault"),
             "opening": ("IfcOpeningElement", "OPENING", None)}
FILLING = {"door": ("IfcDoor", "DOOR"), "window": ("IfcWindow", "WINDOW")}


HOST_NAME = ("Muro (porzione misurata)", "Wall (measured stretch)")
HOST_NOTE = ("Muro sostitutivo: la porzione del muro misurata intorno alle aperture (spessore misurato o dato, mezzo "
             "metro oltre ogni stipite, dal suolo a mezzo metro sopra l'architrave), perché l'IFC vuole che "
             "un'apertura sia in un muro. Non è un elemento rilevato: il muro vero lo farà il plugin delle murature.",
             "A stand-in wall: the stretch of wall measured around the openings (its thickness measured or given, half "
             "a metre beyond each reveal, from the ground to half a metre over the lintel), because IFC wants an "
             "opening in a wall. Not a surveyed element: the real wall will come from the masonry plugin.")


def host_slab(e: dict, origin) -> dict:
    """The stand-in wall around an opening (export frame): its plan (the two faces, half a metre beyond the reveals
    at the wider face), heights (the ground of the DEM at the threshold, else half a metre under the sill, to half a
    metre over the lintel), its axis and thickness."""
    from shapely.geometry import Polygon

    from . import engine

    g, p = e["geometry"], e["params"]
    lines = g["lines"]
    a = np.asarray(lines["axis"], float)
    outer = (np.asarray(lines["outer"][0], float), np.asarray(lines["outer"][1], float))
    inner = (np.asarray(lines["inner"][0], float), np.asarray(lines["inner"][1], float))
    mid = 0.5 * (engine.intersect_lines(*map(np.asarray, lines["left"]), *outer)
                 + engine.intersect_lines(*map(np.asarray, lines["right"]), *outer))
    half = max(p["width_outer"], p["width_inner"]) / 2 + 0.5
    d = outer[1] / np.linalg.norm(outer[1])
    corners = []
    for s_ in (-half, half):
        q = mid + s_ * d
        corners.append((q, engine.intersect_lines(q, a, *inner)))
    poly = np.array([corners[0][0], corners[1][0], corners[1][1], corners[0][1]])
    o = np.asarray(origin, float)
    bottom = (p["ground"] if p.get("ground") is not None else p["sill"] - 0.5) - o[2]
    top = p["lintel"] + 0.5 - o[2]
    return {"polygon": Polygon(poly).buffer(0), "z": (float(min(bottom, p["sill"] - o[2])), float(top)), "axis": a,
            "thickness": float(p["reveal_depth"])}


def _host_groups(slabs: list[dict]) -> list[list[int]]:
    """The openings that share a stand-in wall: slabs that overlap, across the same wall (axes parallel, thickness
    within 2 cm)."""
    groups = [[k] for k in range(len(slabs))]
    merged = True
    while merged:
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                a, b = slabs[groups[i][0]], slabs[groups[j][0]]
                if abs(a["axis"] @ b["axis"]) > 0.99 and abs(a["thickness"] - b["thickness"]) < 0.02 and \
                        any(slabs[x]["polygon"].intersects(slabs[y]["polygon"]) for x in groups[i] for y in groups[j]):
                    groups[i] += groups.pop(j)
                    merged = True
                    break
            if merged:
                break
    return groups


def _hosts(model, w: "_Writer", site_e, openings, origin, style, key="architecture") -> None:
    """A stand-in ``IfcWall`` for the openings (shared by the openings of one stretch of wall), voided by each
    ``IfcOpeningElement`` and filled by its ``IfcDoor`` / ``IfcWindow``."""
    import ifcopenshell.api.feature
    import ifcopenshell.api.geometry
    import ifcopenshell.api.pset
    import ifcopenshell.api.root
    import ifcopenshell.api.spatial
    from shapely.ops import unary_union

    slabs = [host_slab(e, origin) for e, _o, _f in openings]
    for group in _host_groups(slabs):
        shape = unary_union([slabs[k]["polygon"] for k in group]).convex_hull
        z0 = min(slabs[k]["z"][0] for k in group)
        z1 = max(slabs[k]["z"][1] for k in group)
        wall = ifcopenshell.api.root.create_entity(model, ifc_class="IfcWall", name=t(*HOST_NAME),
                                                   predefined_type="NOTDEFINED")
        wall.GlobalId = host_global_id(key, [openings[k][0].get("id") or openings[k][0].get("name") for k in group])
        wall.Description = t(*HOST_NOTE)
        ifcopenshell.api.spatial.assign_container(model, products=[wall], relating_structure=site_e)
        solid = model.createIfcExtrudedAreaSolid(w.closed_polygon(np.asarray(shape.exterior.coords)[:-1]),
                                                 w.axes((0, 0, z0)), w.d3(0, 0, 1), z1 - z0)
        rep = w.representation([solid])
        ifcopenshell.api.geometry.assign_representation(model, product=wall, representation=rep)
        wall.ObjectPlacement = model.createIfcLocalPlacement(None, w.axes((0, 0, 0)))
        if style is not None:
            style(rep, wall.Name, (0.75, 0.75, 0.72))
        names = [openings[k][0]["name"] for k in group]
        pset = ifcopenshell.api.pset.add_pset(model, product=wall, name=PSET)
        ifcopenshell.api.pset.edit_pset(model, pset=pset, properties={
            "Kind": "host", "Name": wall.Name, "Interpretation": t(*HOST_NOTE), "Openings": ", ".join(names),
            "P_thickness": float(np.mean([slabs[k]["thickness"] for k in group])), "Frames": FRAMES})
        for k in group:
            _e, opening, filling = openings[k]
            opening.ObjectPlacement = model.createIfcLocalPlacement(wall.ObjectPlacement, w.axes((0, 0, 0)))
            ifcopenshell.api.feature.add_feature(model, feature=opening, element=wall)
            if filling is not None:
                ifcopenshell.api.feature.add_filling(model, opening=opening, element=filling)


class _Bare:
    """A chunk for :func:`write` called without one (elements given by hand, the tests of the worker)."""

    def __init__(self, crs):
        self.label, self.key, self.crs, self.meta, self.document = "architecture", "architecture", crs, {}, None


def write(path, entries: list[dict], origin, crs: str | None, mesh=None, project: str | None = "Rilievo",
          site: str | None = "Sito", colours=None, progress=None, chunk=None) -> Path:
    """Write the elements ``entries`` (in the export frame of ``origin``) in ``path``, the file's origin at
    ``origin``: IFC 4.3 through the program's writer (:func:`host`), IFC4 with an older program; ``mesh`` (a trimesh
    in the export frame) is written beside them as ``IfcGeographicElement``. ``chunk``: whose key the GlobalIds
    carry."""
    hosting = host()
    if hosting is None:
        with c_numbers():
            return _write(path, entries, origin, crs, mesh, project or "Rilievo", site or "Sito", colours, progress,
                          key=_key(chunk))
    from . import __version__

    failed: list = []

    def provider(ch, ifc):
        try:
            write_elements(ch, ifc, entries, origin, mesh=mesh, colours=colours)
        except Exception as exc:
            failed.append(exc)
            raise

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    report = hosting.write_contributions_ifc(
        chunk if chunk is not None else _Bare(crs), path,
        [hosting.Contribution("architecture", "openings", provider, __version__)],
        extent=np.asarray(origin, float).reshape(1, 3), name=project, site=site, progress=progress,
        options={"plugins": {"architecture": {"ids": [e.get("id") for e in entries]}}})
    if failed:
        raise failed[0]
    if report.errors:
        import logging

        logging.getLogger("pyarchinit_photogrammetry").warning("architecture IFC %s: %s", path, report.errors[:3])
    return path


def _key(chunk) -> str:
    if chunk is None:
        return "architecture"
    return str(chunk.key if getattr(chunk, "key", None) is not None else getattr(chunk, "label", ""))


def _options(ifc) -> dict:
    return dict(((getattr(ifc, "options", None) or {}).get("plugins") or {}).get("architecture") or {})


def contribute(chunk, ifc) -> None:
    """``provider(chunk, ifc)`` of the program's IFC of the project (stage ``"openings"``, ``context.ifc_hook`` 1):
    the elements of the chunk (``options["plugins"]["architecture"]["ids"]``, else all), the openings voiding the
    walls the file already holds. Elements made in another frame of the chunk, or to be rebuilt, are left out and said
    in the report."""
    from . import elements

    chosen = elements.elements(chunk)
    ids = _options(ifc).get("ids")
    if ids is not None:
        chosen = [e for e in chosen if e["id"] in ids]
    if not chosen:
        return
    try:
        elements.check_frame(chunk)
        elements.check_fresh(chosen)
    except elements.NotReady as exc:
        ifc.note(t(f"Elementi architettonici non scritti: {exc}", f"Architectural elements not written: {exc}"))
        return
    write_elements(chunk, ifc, chosen, elements.origin(chunk), colours=elements.COLOURS)


def _opening_at(e: dict, origin) -> tuple[np.ndarray, np.ndarray, float]:
    """Where to look for the wall an opening voids: the middle of its outer face at mid-height (world), its axis
    across the wall, and a tolerance of half its width (and 5 cm): a door reaching the ground is a notch in the
    outline of a wall's face, and a wall surveyed on one side may be thinner than the real one."""
    g, p = e["geometry"], e.get("params") or {}
    o = np.asarray(origin, float)
    if p.get("world_threshold") is not None and p.get("sill") is not None and p.get("lintel") is not None:
        thr = np.asarray(p["world_threshold"], float)
        point = np.array([thr[0], thr[1], 0.5 * (float(p["sill"]) + float(p["lintel"]))])
    else:  # an opening without its outer face measured: the middle of its plan
        plan = np.asarray(g["plan"], float)[:, :2]
        point = o + np.r_[plan.mean(axis=0), 0.5 * (float(g["bottom"]) + float(g["top"]))]
    a = np.asarray(p.get("world_axis") if p.get("world_axis") is not None else g["lines"]["axis"], float).ravel()
    axis = np.array([a[0], a[1], 0.0]) if len(a) >= 2 else np.array([1.0, 0.0, 0.0])
    width = max(float(p.get("width_outer") or 0.0), float(p.get("width") or 0.0), float(p.get("width_inner") or 0.0))
    return point, axis / (np.linalg.norm(axis) or 1.0), max(0.1, 0.5 * width + 0.05)


def _stand_in_slab(slabs: list[dict], group: list[int], shape, z0: float, z1: float, origin) -> dict:
    """The slab of a stand-in wall (for ``register_wall``): its outer face, along the wall, from ``z0`` to ``z1``."""
    n = np.asarray(slabs[group[0]]["axis"], float).ravel()[:2]
    n = n / (np.linalg.norm(n) or 1.0)
    u = np.array([-n[1], n[0]])
    pts = np.asarray(shape.exterior.coords)[:, :2]
    d, along = pts @ n, pts @ u
    corner = d.max() * n + along.min() * u
    return {"origin": np.asarray(origin, float) + np.r_[corner, z0], "u": np.r_[u, 0.0], "v": np.array([0, 0, 1.0]),
            "into": np.r_[-n, 0.0], "thickness": float(d.max() - d.min()),
            "outline": [(0.0, 0.0), (float(np.ptp(along)), 0.0), (float(np.ptp(along)), z1 - z0), (0.0, z1 - z0)]}


def write_elements(chunk, ifc, entries: list[dict], origin, mesh=None, colours=None) -> dict:
    """The elements ``entries`` (in the export frame of ``origin``, world) in the program's file ``ifc``
    (``bim.project.ProjectIfc``): the columns, mouldings, arches and vaults in the structures' ``IfcBuilding``; each
    opening voiding the wall the file holds there (``wall_for``), else a stand-in around the openings of one stretch;
    its door or window filling it. An element whose GlobalId is already in the file is left as it is. Returns
    ``{"elements", "stand_ins", "hosted"}``."""
    import ifcopenshell.api.feature
    import ifcopenshell.util.element
    from shapely.ops import unary_union

    o = np.asarray(origin, float)
    key = _key(chunk)
    f = ifc.file
    w = _Writer(f, ifc.contexts["Body"])
    box = ifc.structure()
    x_world, z_world = (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    out = {"elements": 0, "stand_ins": 0, "hosted": 0}

    def styled(rep, k):
        if colours:
            ifc.style(rep, colours[k % len(colours)])

    def quantities(prod, e):
        volume = (e.get("solid") or {}).get("volume")
        if not volume:
            return
        import ifcopenshell.guid

        qs = [f.create_entity("IfcQuantityVolume", Name="NetVolume", VolumeValue=float(volume))]
        area = (e.get("solid") or {}).get("area")
        if area:
            qs.append(f.create_entity("IfcQuantityArea", Name="NetSurfaceArea", AreaValue=float(area)))
        qto = f.create_entity("IfcElementQuantity", GlobalId=ifcopenshell.guid.new(), Name=QTO,
                              MethodOfMeasurement=METHOD, Quantities=qs)
        f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[prod],
                        RelatingPropertyDefinition=qto)

    openings = []  # (k, entry, wall or None)
    for k, e in enumerate(entries):
        if ifc.element(element_global_id(key, e)) is not None:  # one GlobalId, one element
            continue
        if e["kind"] == "opening":
            at, axis, tol = _opening_at(e, o)
            openings.append((k, e, ifc.wall_for(at, axis, tol=tol)))
            continue
        cls, ptype, otype = IFC_CLASS[e["kind"]]
        rep, (loc, z_axis, x_axis) = solid_for(w, e)
        prod = ifc.create(cls, element_global_id(key, e), e["name"], predefined_type=ptype, object_type=otype,
                          container=box, placement=ifc.placement(
                              o + np.asarray(loc, float), x_axis=x_world if x_axis is None else x_axis,
                              z_axis=z_world if z_axis is None else z_axis, container=box))
        prod.Description = e.get("notes") or None
        prod.Representation = f.createIfcProductDefinitionShape(None, None, [rep])
        styled(rep, k)
        ifc.pset(prod, PSET, properties(e))
        quantities(prod, e)
        out["elements"] += 1

    # the stand-ins: around the openings no wall of the file holds, one per stretch of wall
    lonely = [(k, e) for k, e, wall in openings if wall is None]
    walls = {}
    if lonely:
        slabs = [host_slab(e, o) for _k, e in lonely]
        for group in _host_groups(slabs):
            shape = unary_union([slabs[i]["polygon"] for i in group]).convex_hull
            z0 = min(slabs[i]["z"][0] for i in group)
            z1 = max(slabs[i]["z"][1] for i in group)
            ids = [lonely[i][1].get("id") or lonely[i][1].get("name") for i in group]
            gid = host_global_id(key, ids)
            wall = ifc.element(gid)
            if wall is None:
                wall = ifc.create("IfcWall", gid, t(*HOST_NAME), predefined_type="NOTDEFINED", container=box,
                                  stand_in=t("nessun muro rilevato intorno alle aperture",
                                             "no surveyed wall around the openings"),
                                  placement=ifc.placement(o, x_axis=x_world, z_axis=z_world, container=box))
                wall.Description = t(*HOST_NOTE)
                solid = f.createIfcExtrudedAreaSolid(w.closed_polygon(np.asarray(shape.exterior.coords)[:-1]),
                                                     w.axes((0, 0, z0)), w.d3(0, 0, 1), z1 - z0)
                rep = w.representation([solid])
                wall.Representation = f.createIfcProductDefinitionShape(None, None, [rep])
                if colours:
                    ifc.style(rep, (0.75, 0.75, 0.72))
                ifc.pset(wall, PSET, {
                    "Kind": "host", "Name": wall.Name, "Interpretation": t(*HOST_NOTE),
                    "Openings": ", ".join(lonely[i][1]["name"] for i in group),
                    "P_thickness": float(np.mean([slabs[i]["thickness"] for i in group])), "Frames": FRAMES})
                ifc.register_wall(wall, _stand_in_slab(slabs, group, shape, z0, z1, o), stand_in=True)
                out["stand_ins"] += 1
            for i in group:
                walls[id(lonely[i][1])] = wall

    for k, e, wall in openings:
        surveyed = wall is not None
        wall = wall if surveyed else walls[id(e)]
        rep, _axes = solid_for(w, e)
        opening = ifc.create("IfcOpeningElement", element_global_id(key, e), e["name"], predefined_type="OPENING",
                             container=False, placement=ifc.placement(o, x_axis=x_world, z_axis=z_world,
                                                                       container=wall))
        opening.Description = e.get("notes") or None
        opening.Representation = f.createIfcProductDefinitionShape(None, None, [rep])
        styled(rep, k)
        stand_in = ifc.slab(wall) is not None and ifc.slab(wall).stand_in
        host_name = wall.Name if surveyed and not stand_in else None
        ifc.pset(opening, PSET, properties(e, host_name))
        quantities(opening, e)
        ifcopenshell.api.feature.add_feature(f, feature=opening, element=wall)
        out["elements"] += 1
        out["hosted"] += int(surveyed)
        kind = (e.get("params") or {}).get("opening_type")
        if kind in FILLING:  # the door or the window itself, with the same solid, filling the opening
            cls, ptype = FILLING[kind]
            where = ifcopenshell.util.element.get_container(wall) or box
            filling = ifc.create(cls, element_global_id(key, e, kind), e["name"], predefined_type=ptype,
                                 container=where, placement=ifc.placement(o, x_axis=x_world, z_axis=z_world,
                                                                           container=where))
            filling.Description = e.get("notes") or None
            # the clear width: where a leaf passes (the narrowest, between the innermost runs of the reveals)
            filling.OverallWidth = float(e["params"].get("clear_width") or e["params"]["width"])
            filling.OverallHeight = float(e["params"]["height"])
            rep, _axes = solid_for(w, e)
            filling.Representation = f.createIfcProductDefinitionShape(None, None, [rep])
            styled(rep, k)
            ifc.pset(filling, PSET, properties(e, host_name))
            quantities(filling, e)
            ifcopenshell.api.feature.add_filling(f, opening=opening, element=filling)
    if mesh is not None:
        gid = stable_global_id(key, "architecture", "survey")
        if ifc.element(gid) is None:
            prod = ifc.create("IfcGeographicElement", gid, t("Modello del rilievo", "Survey model"),
                              predefined_type="TERRAIN")
            ifc.add_mesh(prod, np.asarray(mesh.vertices, float) + o, np.asarray(mesh.faces))
    return out


def _write(path, entries, origin, crs, mesh, project, site, colours, progress, key="architecture") -> Path:
    """The elements' own IFC4 file, with a program older than 2.2.0 (no IFC writer to host the plugins)."""
    from pyarchinit_photogrammetry.core import crs as crs_mod
    from pyarchinit_photogrammetry.core.progress import as_progress

    progress = as_progress(progress)
    _require()
    import ifcopenshell
    import ifcopenshell.api.aggregate
    import ifcopenshell.api.context
    import ifcopenshell.api.geometry
    import ifcopenshell.api.georeference
    import ifcopenshell.api.pset
    import ifcopenshell.api.root
    import ifcopenshell.api.spatial
    import ifcopenshell.api.style
    import ifcopenshell.api.unit
    import ifcopenshell.guid

    progress(0.05, t("IFC: progetto, unità e georeferenziazione", "IFC: project, units and georeference"))
    origin = np.asarray(origin, float)
    model = ifcopenshell.file(schema="IFC4")
    proj = ifcopenshell.api.root.create_entity(model, ifc_class="IfcProject", name=project)
    ifcopenshell.api.unit.assign_unit(model, length={"is_metric": True, "raw": "METERS"},
                                      area={"is_metric": True, "raw": "METERS"},
                                      volume={"is_metric": True, "raw": "METERS"})
    ctx = ifcopenshell.api.context.add_context(model, context_type="Model")
    body = ifcopenshell.api.context.add_context(model, context_type="Model", context_identifier="Body",
                                                target_view="MODEL_VIEW", parent=ctx)
    if not crs_mod.is_local(crs):
        ifcopenshell.api.georeference.add_georeferencing(model)
        # a compound system (heights above a geoid): its plan and its vertical datum, as the program writes them
        # (programs before 1.6 have neither function: the system as it is)
        epsg = crs_mod.epsg_code(crs)
        vertical = getattr(crs_mod, "vertical_part", lambda c: None)(crs)
        plan = getattr(crs_mod, "horizontal", lambda c: c)(crs)
        ifcopenshell.api.georeference.edit_georeferencing(
            model,
            projected_crs={"Name": f"EPSG:{epsg}" if epsg else str(plan),
                           **({"VerticalDatum": vertical} if vertical else {})},
            coordinate_operation={"Eastings": float(origin[0]), "Northings": float(origin[1]),
                                  "OrthogonalHeight": float(origin[2]), "XAxisAbscissa": 1.0, "XAxisOrdinate": 0.0,
                                  "Scale": 1.0})
    site_e = ifcopenshell.api.root.create_entity(model, ifc_class="IfcSite", name=site)
    ifcopenshell.api.aggregate.assign_object(model, products=[site_e], relating_object=proj)
    w = _Writer(model, body)

    def style(rep, name, colour):
        st = ifcopenshell.api.style.add_style(model, name=f"{name}_style")
        ifcopenshell.api.style.add_surface_style(model, style=st, ifc_class="IfcSurfaceStyleShading",
                                                 attributes={"SurfaceColour": {"Name": None, "Red": colour[0],
                                                                               "Green": colour[1], "Blue": colour[2]}})
        ifcopenshell.api.style.assign_representation_styles(model, shape_representation=rep, styles=[st])

    openings = []  # (entry, the opening element, its door or window or None)
    for k, e in enumerate(entries):
        progress(0.1 + 0.8 * k / max(len(entries), 1), t(f"IFC: elemento {k + 1}/{len(entries)} - {e['name']}",
                                                         f"IFC: element {k + 1}/{len(entries)} - {e['name']}"))
        cls, ptype, otype = IFC_CLASS[e["kind"]]
        classes = [(cls, ptype, otype, None)]
        kind = (e.get("params") or {}).get("opening_type") if e["kind"] == "opening" else None
        if kind in FILLING:  # the door or the window itself, with the same solid, beside the opening
            classes.append((*FILLING[kind], None, kind))
        made = []
        for cls, ptype, otype, filling in classes:
            prod = ifcopenshell.api.root.create_entity(model, ifc_class=cls, name=e["name"], predefined_type=ptype)
            prod.GlobalId = element_global_id(key, e, filling)
            made.append(prod)
            if otype:
                prod.ObjectType = otype
            prod.Description = e.get("notes") or None
            if cls in ("IfcDoor", "IfcWindow"):
                # the clear width: where a leaf passes (the narrowest, between the innermost runs of the reveals)
                prod.OverallWidth = float(e["params"].get("clear_width") or e["params"]["width"])
                prod.OverallHeight = float(e["params"]["height"])
            if cls != "IfcOpeningElement":  # an opening is in the wall it voids, not in the site
                ifcopenshell.api.spatial.assign_container(model, products=[prod], relating_structure=site_e)
            rep, axes = solid_for(w, e)
            ifcopenshell.api.geometry.assign_representation(model, product=prod, representation=rep)
            prod.ObjectPlacement = model.createIfcLocalPlacement(None, w.axes(*axes))
            if colours:
                style(rep, e["name"], colours[k % len(colours)])
            pset = ifcopenshell.api.pset.add_pset(model, product=prod, name=PSET)
            ifcopenshell.api.pset.edit_pset(model, pset=pset, properties=properties(e))
            volume = (e.get("solid") or {}).get("volume")
            if volume:
                qs = [model.create_entity("IfcQuantityVolume", Name="NetVolume", VolumeValue=float(volume))]
                area = (e.get("solid") or {}).get("area")
                if area:
                    qs.append(model.create_entity("IfcQuantityArea", Name="NetSurfaceArea", AreaValue=float(area)))
                qto = model.create_entity("IfcElementQuantity", GlobalId=ifcopenshell.guid.new(), Name=QTO,
                                          MethodOfMeasurement=METHOD, Quantities=qs)
                model.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(),
                                    RelatedObjects=[prod], RelatingPropertyDefinition=qto)
        if e["kind"] == "opening":
            openings.append((e, made[0], made[1] if len(made) > 1 else None))
    if openings:
        progress(0.9, t("IFC: i muri che ospitano le aperture", "IFC: the walls that host the openings"))
        _hosts(model, w, site_e, openings, origin, style if colours else None, key)
    if mesh is not None:
        progress(0.92, t("IFC: il modello del rilievo", "IFC: the survey model"))
        prod = ifcopenshell.api.root.create_entity(model, ifc_class="IfcGeographicElement",
                                                   name=t("Modello del rilievo", "Survey model"),
                                                   predefined_type="TERRAIN")
        prod.GlobalId = stable_global_id(key, "architecture", "survey")
        ifcopenshell.api.spatial.assign_container(model, products=[prod], relating_structure=site_e)
        pts = model.createIfcCartesianPointList3D([tuple(map(float, p)) for p in np.asarray(mesh.vertices, float)])
        faces = model.createIfcTriangulatedFaceSet(pts, None, None,
                                                   [tuple(int(i) + 1 for i in f) for f in np.asarray(mesh.faces)], None)
        rep = model.createIfcShapeRepresentation(body, "Body", "Tessellation", [faces])
        ifcopenshell.api.geometry.assign_representation(model, product=prod, representation=rep)
        prod.ObjectPlacement = model.createIfcLocalPlacement(None, w.axes((0, 0, 0)))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    model.write(str(path))
    progress(1.0, t("IFC scritto", "IFC written"))
    return path


def export(chunk, path, ids=None, with_mesh: bool = False, progress=None) -> Path:
    """The elements ``ids`` of the chunk (all when None) in ``path`` (IFC 4.3 through the program's writer, with the
    project's name and site and the GlobalIds of the IFC of the project; IFC4 with an older program), the chunk's
    model beside them with ``with_mesh``."""
    from . import elements

    elements.check_frame(chunk)
    chosen = [elements.need(chunk, i) for i in ids] if ids else elements.elements(chunk)
    if not chosen:
        raise elements.NotReady(t("Nessun elemento da esportare.", "No element to export."))
    elements.check_fresh(chosen)
    mesh = None
    if with_mesh:
        import trimesh

        v, f = elements.local_mesh(chunk)
        mesh = trimesh.Trimesh(v, f, process=False)
    if host() is not None:  # the project's name and site, as the IFC of the project has them
        return write(path, chosen, elements.origin(chunk), chunk.crs, mesh=mesh, project=None, site=None,
                     colours=elements.COLOURS, progress=progress, chunk=chunk)
    project = getattr(getattr(chunk, "document", None), "path", None)
    project = Path(project).stem if project else "Rilievo"
    return write(path, chosen, elements.origin(chunk), chunk.crs, mesh=mesh, project=project,
                 site=chunk.meta.get("sito") or (chunk.document.meta.get("sito") if chunk.document else None) or "Sito",
                 colours=elements.COLOURS, progress=progress, chunk=chunk)


def read_volumes(path) -> dict:
    """Volume and bounding box (world-of-file coordinates) of every element of an IFC as ``ifcopenshell.geom``
    tessellates it: ``{name: (volume, bbox)}`` (the round trip of the tests); also under ``"IfcClass:name"`` (an
    opening and its door share the name)."""
    with c_numbers():
        return _read_volumes(path)


def _read_volumes(path) -> dict:
    import ifcopenshell
    import ifcopenshell.geom
    import trimesh

    import ifcopenshell.util.placement

    f = ifcopenshell.open(str(path))
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    # the file's coordinates: a LOCAL file of the program's writer places its site at the origin
    sites = f.by_type("IfcSite")
    shift = np.zeros(3)
    if sites and sites[0].ObjectPlacement is not None:
        shift = np.asarray(ifcopenshell.util.placement.get_local_placement(sites[0].ObjectPlacement), float)[:3, 3]
    out = {}
    for prod in f.by_type("IfcProduct"):
        if not prod.Representation or prod.is_a("IfcGeographicElement"):
            continue
        sh = ifcopenshell.geom.create_shape(s, prod)
        v = np.asarray(sh.geometry.verts, float).reshape(-1, 3) - shift
        fa = np.asarray(sh.geometry.faces, int).reshape(-1, 3)
        m = trimesh.Trimesh(v, fa, process=False)
        value = (abs(float(m.volume)), np.r_[v.min(axis=0), v.max(axis=0)])
        out.setdefault(prod.Name, value)
        out[f"{prod.is_a()}:{prod.Name}"] = value
    return out

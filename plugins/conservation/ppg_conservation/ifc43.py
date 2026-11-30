"""The campaigns in IFC 4.3 (``IFC4X3_ADD2``, ISO 16739-1:2024): each mapped feature an ``IfcSurfaceFeature``
(``PredefinedType`` DEFECT for decay, cracks and notes, TREATMENT for interventions) adhering to its host wall
(``IfcRelAdheresToElement``, 4.3 only), with the program's conventions (metres, ``IfcMapConversion`` on the floor of
the minimum when the chunk has a CRS, the walls in an ``IfcSite``).

The host of an elevation is the masonry plugin's wall when the face belongs to one and that plugin is installed (its
slab rebuilt by the same rules, with the same GlobalId; along a wall traced on the plan, the masonry wall of the
stretch that holds most of the feature, a feature across a corner said in the warnings); else a stand-in ``IfcWall``:
behind a plane a slab of the thickness given (``IfcExtrudedAreaSolid``), on a cylinder a faceted band of the surface
over the face's bounds, as thick (``IfcFacetedBrep``), along a wall traced on the plan a band along the line of its
frame, faceted round its corners. A section is a cut, not a face: refused. A feature's shape is the documented shell
concept: ``Body`` / ``SurfaceModel``, an ``IfcShellBasedSurfaceModel`` of one ``IfcOpenShell`` of the triangles of
its polygon lifted on the surface through the relief (a crack the band of its opening, a note a disc), placed
relative to the host. No orthophoto, no texture.

The GlobalIds follow the rule of the plugin suite (:func:`stable_global_id`, the same constant in the masonry
plugin): the host ``(chunk key, wall id or "face", elevation id)``, a feature ``(chunk key, elevation id, feature
id)``.

With the program 2.2.0 and later (``bim.project``, :func:`host`) the file is written by the program's IFC writer, and
the campaigns go into the IFC of the whole project too (``context.add_ifc_contributions``, stage ``"surfaces"``,
:func:`contribute`): the features adhere to the wall another plugin wrote - looked up by its GlobalId (the masonry
plugin's), then by ``wall_for`` - and a host is written only when the file holds none; a stand-in carries
``PyArchInit_StandIn`` and a slab is registered with ``register_wall`` (the architecture plugin's openings void it).
Each campaign is an ``IfcGroup`` of its features. The sets are ``Pset_Condition``, ``Qto_SurfaceFeatureBaseQuantities``
(buildingSMART's) and ``PyArchInit_Conservation`` (``Pset_PyArchInit_Conservation`` before 0.4.0: ``Pset_`` is
reserved by buildingSMART)."""
from __future__ import annotations

import locale
import uuid
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from . import records
from .records import NotReady
from .texts import lang, num, t

SUITE_NAMESPACE = uuid.UUID("6f1c2b0e-5a1d-4c8e-9b7a-3d2e1f0c9b8a")  # the plugin suite's: the same in every plugin
STEP = 0.10  # metres: the grid of inner points of a lifted polygon
SAGITTA = 0.002  # metres: the most a facet of a cylinder's band leaves its surface
SECTION = ("una sezione è un taglio, non una faccia", "a section is a cut, not a face")
PSET = "PyArchInit_Conservation"


def host():
    """The program's IFC writer (``bim.project``, 2.2.0 and later), or None with an older program (the file is then
    written here, as before)."""
    try:
        from pyarchinit_photogrammetry.bim import project
    except Exception:  # noqa: BLE001 - an older program
        return None
    if getattr(project, "HOOK", 0) < 1 or not hasattr(project, "write_contributions_ifc"):
        return None
    return project


def stable_global_id(*parts) -> str:
    """The IFC GlobalId of the parts joined by ``/`` (a UUID 5 in the suite's namespace, compressed)."""
    import ifcopenshell.guid

    return ifcopenshell.guid.compress(uuid.uuid5(SUITE_NAMESPACE, "/".join(str(p) for p in parts)).hex)


@contextmanager
def c_numbers():
    """Numbers read and written with a decimal point while IfcOpenShell works: Qt sets the system's ``LC_NUMERIC``
    (a decimal comma in Italian) and IfcOpenShell then reads "1.5" as 1."""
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


def need_ifcopenshell() -> None:
    """NotReady when IfcOpenShell is missing (the program's extra ``bim``)."""
    import importlib.util

    if importlib.util.find_spec("ifcopenshell") is None:
        raise NotReady(t("IFC 4.3: serve l'extra bim del programma (IfcOpenShell): pip install "
                         "\"pyarchinit-photogrammetry[bim]\".", "IFC 4.3: the program's extra bim is needed "
                         "(IfcOpenShell): pip install \"pyarchinit-photogrammetry[bim]\"."))


# ---------------------------------------------------------------- the hosts
def _bounds(chunk, entry) -> tuple[float, float, float, float]:
    """``(u0, v0, u1, v1)`` of the face: its bounds, else its orthophoto's extent."""
    if entry.get("bounds"):
        return tuple(float(x) for x in entry["bounds"])
    import rasterio

    from pyarchinit_photogrammetry.engine.elevation import elevation_paths

    with rasterio.open(elevation_paths(chunk, entry)[0]) as src:
        b = src.bounds
    return float(b.left), float(b.bottom), float(b.right), float(b.top)


def _slab(gid, name, wall_id, outline, origin, u, into, thickness) -> dict:
    """A host slab: the ``outline`` (``(u, v)``) extruded ``thickness`` along ``into`` from ``origin``."""
    corners = [origin + x * u + y * np.cross(into, u) * -1.0 for x, y in np.asarray(outline.exterior.coords)]
    corners = np.asarray(corners)
    return {"gid": gid, "name": name, "wall": wall_id, "kind": "slab", "outline": outline,
            "origin": np.asarray(origin, np.float64), "u": np.asarray(u, np.float64),
            "into": np.asarray(into, np.float64), "thickness": float(thickness),
            "points": np.vstack([corners, corners + thickness * into])}


def _masonry_host(chunk, entry, thickness, warnings) -> dict | None:
    """The masonry plugin's slab holding the face, when the plugin is installed and the face is one of a wall's."""
    try:
        from ppg_masonry import ifc as mifc
        from ppg_masonry import walls as mwalls
    except ImportError:
        return None
    w = mwalls.wall_of_face(chunk, entry["id"])
    if w is None or (entry.get("frame") or {}).get("kind") != "plane":
        return None
    given = w.get("ifc_thickness")  # the thickness given to the masonry wall at its export
    try:
        solids = mifc.wall_solids(chunk, w["id"], given or thickness)
    except Exception as exc:  # noqa: BLE001 - the masonry plugin says why in its own words
        warnings.append(t(f"«{entry.get('name')}»: il muro «{w['name']}» del plugin murature non dà la sua lastra "
                          f"({exc}): parete di appoggio", f"«{entry.get('name')}»: the masonry plugin's wall "
                          f"«{w['name']}» gives no slab ({exc}): host wall stand-in"))
        return None
    for solid in solids:
        if entry["id"] in (solid["entry"]["id"], (solid.get("other") or {}).get("id")):
            name = w["name"] if len(solids) == 1 else f"{w['name']} - {solid['entry'].get('name', '')}"
            outline = solid["outline"]
            if outline.geom_type != "Polygon":
                outline = max(outline.geoms, key=lambda g: g.area)
            host = _slab(mifc.solid_global_id(chunk, w["id"], solid, len(solids)), name, w["id"], outline,
                         solid["origin"], solid["u"], solid["into"], solid["thickness"])
            host["outline"] = solid["outline"]
            _guessed(host, solid, given, w, entry, warnings)
            return host
    return None


def _guessed(host: dict, solid: dict, given, w: dict, entry: dict, warnings: list) -> None:
    """A masonry slab surveyed on one side, its thickness never given to the masonry wall: the plugin's own, said."""
    if solid.get("other") is not None or given:
        return
    host["guessed"] = t(f"spessore del muro «{w['name']}» non dato nelle murature: {num(solid['thickness'])} m di "
                        "conservazione", f"thickness of the wall «{w['name']}» not given in masonry: "
                        f"{num(solid['thickness'])} m of conservation")
    text = t(f"«{entry.get('name')}»: il muro «{w['name']}» delle murature non ha uno spessore dato: lastra di "
             f"{num(solid['thickness'])} m, quello della parete di appoggio", f"«{entry.get('name')}»: the masonry "
             f"wall «{w['name']}» has no thickness given: a slab of {num(solid['thickness'])} m, the host wall's")
    if text not in warnings:
        warnings.append(text)


def _masonry_stretch_hosts(chunk, entry, thickness, warnings) -> dict | None:
    """The masonry plugin's walls of the stretches of a face along a wall traced on the plan, when the face belongs to
    one of its walls (plugin 0.2.0 or later): ``{stretch number: host}``, the same slabs and GlobalIds as the masonry
    file - ``(chunk key, wall id, face id, "tratto", n)``. None otherwise."""
    try:
        from ppg_masonry import ifc as mifc
        from ppg_masonry import path as mpath  # noqa: F401 - a masonry plugin that knows traced walls
        from ppg_masonry import walls as mwalls
    except ImportError:
        return None
    w = mwalls.wall_of_face(chunk, entry["id"])
    if w is None or (entry.get("frame") or {}).get("kind") != "path":
        return None
    given = w.get("ifc_thickness")  # the thickness given to the masonry wall at its export
    try:
        solids = mifc.wall_solids(chunk, w["id"], given or thickness)
    except Exception as exc:  # noqa: BLE001 - the masonry plugin says why in its own words
        warnings.append(t(f"«{entry.get('name')}»: il muro «{w['name']}» del plugin murature non dà le sue lastre "
                          f"({exc}): parete di appoggio", f"«{entry.get('name')}»: the masonry plugin's wall "
                          f"«{w['name']}» gives no slabs ({exc}): host wall stand-in"))
        return None
    out = {}
    for solid in solids:
        for side in (solid["entry"], solid.get("other") or {}):
            seg = side.get("_segment")
            if seg is None or side.get("id") != entry["id"]:
                continue
            name = w["name"] if len(solids) == 1 else f"{w['name']} - {solid['entry'].get('name', '')}"
            outline = solid["outline"]
            if outline.geom_type != "Polygon":
                outline = max(outline.geoms, key=lambda g: g.area)
            host = _slab(mifc.solid_global_id(chunk, w["id"], solid, len(solids)), name, w["id"], outline,
                         solid["origin"], solid["u"], solid["into"], solid["thickness"])
            host["outline"] = solid["outline"]
            _guessed(host, solid, given, w, entry, warnings)
            out[seg["n"]] = host
    return out or None


def _stretch_of(frame, shape, n_hosts: dict) -> tuple[int, float]:
    """The stretch of a traced wall holding most of the polygon ``shape`` (``(u, v)``) among those with a host, and
    the share of the polygon it holds."""
    from shapely.geometry import box

    from ppg_masonry.path import runs

    best, share = None, 0.0
    area = max(shape.area, 1e-12)
    for r in runs(frame):
        if r["n"] not in n_hosts:
            continue
        lo = r["u0"] if np.isfinite(r["u0"]) else -1e7
        hi = r["u1"] if np.isfinite(r["u1"]) else 1e7
        part = shape.intersection(box(lo, -1e7, hi, 1e7)).area / area
        if best is None or part > share + 1e-9:
            best, share = r["n"], part
    return best, share


def _stand_in_name(entry) -> str:
    return t(f"{entry.get('name') or entry['id']} (parete di appoggio)", f"{entry.get('name') or entry['id']} "
             "(host wall)")


def _cylinder_band(chunk, entry, frame, gid, thickness, warnings) -> dict:
    """The stand-in of a cylinder: its surface over the face's bounds and as much behind it, faceted so that no
    facet leaves the surface by more than ``SAGITTA``; ``points`` (n+1, 2, 2, 3) indexed by u, v, depth."""
    u0, v0, u1, v1 = _bounds(chunk, entry)
    if not frame.inside and thickness >= 0.9 * frame.radius:
        thickness = 0.9 * frame.radius
        warnings.append(t(f"«{entry.get('name')}»: spessore ridotto a {num(thickness)} m, meno del raggio",
                          f"«{entry.get('name')}»: thickness reduced to {num(thickness)} m, less than the radius"))
    outer = frame.radius + (thickness if frame.inside else 0.0)
    step = 2.0 * np.arccos(1.0 - SAGITTA / outer)
    if hasattr(frame, "_turn") and hasattr(frame, "_u"):  # the program's map of u to the angle (a "wall" scale)
        t0, t1 = float(frame._turn(u0)), float(frame._turn(u1))
        n = max(2, int(np.ceil(abs(t1 - t0) / step)))
        us = frame._u(np.linspace(t0, t1, n + 1))
    else:  # a program without it: u is the arc on the radius
        t0, t1 = u0 / frame.radius, u1 / frame.radius
        n = max(2, int(np.ceil(abs(t1 - t0) / step)))
        us = np.linspace(u0, u1, n + 1)
    uu, vv, dd = np.meshgrid(us, [v0, v1], [0.0, -thickness], indexing="ij")
    pts = frame.point(uu.ravel(), vv.ravel(), dd.ravel()).reshape(n + 1, 2, 2, 3)
    return {"gid": gid, "name": _stand_in_name(entry), "wall": None, "kind": "band", "grid": pts,
            "thickness": float(thickness), "points": pts.reshape(-1, 3)}


PATH_STEP = 0.05  # m: the facets of a band along a wall traced on the plan, round the arc of a corner


def _path_band(chunk, entry, frame, gid, thickness, warnings) -> dict:
    """The stand-in of a wall traced on the plan: a band along the line of its frame over the face's bounds - flat
    along a straight stretch, faceted round the arc of a corner every :data:`PATH_STEP` -, as thick behind it as given,
    less where the frame ends behind a corner (``min_depth_at``: there it would fold on itself), which is said;
    ``points`` (n+1, 2, 2, 3) indexed by u, v, depth."""
    u0, v0, u1, v1 = _bounds(chunk, entry)
    corners = frame.corners()
    us = [u0, u1]
    for c in corners:  # every arc sampled from its start to its end, past the bounds left out
        half = np.radians(abs(c["angle_deg"])) / 2 * c["radius"]
        s = np.linspace(c["s"] - half, c["s"] + half, max(2, int(np.ceil(2 * half / PATH_STEP)) + 1))
        us += list(np.asarray(frame.u_of(s), np.float64).ravel())
    us = np.unique(np.clip(np.asarray(us, np.float64), u0, u1))
    depth = np.maximum(-float(thickness), np.asarray(frame.min_depth_at(us), np.float64))
    if (depth > -float(thickness) + 1e-9).any():
        least = num(-float(depth.max()))
        warnings.append(t(f"«{entry.get('name')}»: spessore ridotto a {least} m dietro un angolo del muro "
                          "tracciato, dove il prospetto finisce", f"«{entry.get('name')}»: thickness reduced to "
                          f"{least} m behind a corner of the traced wall, where the elevation ends"))
    n = len(us) - 1
    uu = np.repeat(us, 4)
    vv = np.tile(np.repeat([v0, v1], 2), n + 1)
    dd = np.column_stack([np.zeros(n + 1), depth, np.zeros(n + 1), depth]).ravel()
    pts = frame.point(uu, vv, dd).reshape(n + 1, 2, 2, 3)
    return {"gid": gid, "name": _stand_in_name(entry), "wall": None, "kind": "band", "grid": pts,
            "thickness": float(thickness), "points": pts.reshape(-1, 3)}


def _host_of(chunk, entry, thickness, warnings) -> dict:
    from .geometry import frame_of

    host = _masonry_host(chunk, entry, thickness, warnings)
    if host is not None:
        return host
    wall_id = "face"
    try:
        from ppg_masonry import walls as mwalls

        w = mwalls.wall_of_face(chunk, entry["id"])
        if w is not None:  # a face of a masonry wall the masonry plugin does not make a slab of (a cylinder)
            wall_id = w["id"]
    except ImportError:
        pass
    gid = stable_global_id(chunk.key, wall_id, entry["id"])
    frame = frame_of(chunk, entry)
    if frame.kind == "cylinder":
        return _cylinder_band(chunk, entry, frame, gid, thickness, warnings)
    if frame.kind == "path":
        return _path_band(chunk, entry, frame, gid, thickness, warnings)
    from shapely.geometry import box

    return _slab(gid, _stand_in_name(entry), None, box(*_bounds(chunk, entry)), frame.origin, frame.u_axis,
                 -frame.normal, thickness)


# ---------------------------------------------------------------- the features
def _shape_of(f: dict):
    """The polygon a feature's shell is made of: an area as it is, a line the band of its opening, a point a disc."""
    from .geometry import as_geometry, band, disc

    g = as_geometry(f["geometry"])
    if g.geom_type in ("LineString", "MultiLineString"):
        return band(g, (f.get("width_mm") or 0.0) / 1000.0)
    if g.geom_type in ("Point", "MultiPoint"):
        return disc(g)
    return g


def _standard(code: str, names: dict) -> str:
    if names.get("treatment"):
        return "intervention"
    if code.startswith("ISCS."):
        return "ICOMOS-ISCS"
    if code.startswith("UNI."):
        return "UNI 11182"
    return "local"


def _clean(props: dict) -> dict:
    return {k: v for k, v in props.items() if v is not None and v != ""}


def _feature_props(f: dict, c: dict, names: dict) -> dict:
    from .outputs import _links_text, _photos_text

    tr = f.get("treatment") or {}
    line = (f.get("geometry") or "").upper().startswith(("LINESTRING", "MULTILINESTRING"))
    return _clean({
        "Standard": _standard(f["code"], names), "Code": f["code"], "CodeUNI": f.get("code_uni") or names["uni"],
        "Family": names["family"], "TermEN": names["en"], "TermIT": names["it"], "Kind": f["kind"],
        "Intensity": f.get("intensity"),
        ("Length_m" if line else "Extent_m2"): None if f.get("extent") is None else round(float(f["extent"]), 6),
        "Width_mm": f.get("width_mm"), "Depth_mm": f.get("depth_mm"), "Cause": f.get("cause"),
        "UrgencyClass": f.get("urgency"), "Campaign": c.get("name"), "Date": c.get("date"),
        "Surveyor": c.get("surveyor"), "Source": f.get("source"), "Photos": _photos_text(f),
        "Technique": tr.get("technique"), "Materials": tr.get("materials"),
        "Done": bool(tr.get("done")) if f["kind"] == "treatment" else None, "US": _links_text(f)})


def _host_classes(chunk, c: dict) -> tuple[dict, dict]:
    """``(Pset_Condition, PyArchInit_Conservation)`` of a host from its campaign ``c``."""
    classes = c.get("classes") or {}
    cc, uc = classes.get("cc"), classes.get("uc")
    rc_rec = records.assessment(chunk, c["date"]) or {}
    rc = rc_rec.get("rc")
    condition = ", ".join(x for x in (f"CC {cc}" if cc is not None else "", f"UC {uc}" if uc is not None else "")
                          if x)
    description = "; ".join(x for x in (
        f"CC {cc}" + (f" ({classes['reason']})" if classes.get("reason") else "") if cc is not None else "",
        f"RC {rc}" + (f" ({rc_rec['reason']})" if rc_rec.get("reason") else "") if rc is not None else "") if x)
    cond = _clean({"AssessmentDate": c["date"], "AssessmentCondition": condition, "AssessmentType": "EN 16096",
                   "AssessmentDescription": description})
    mine = _clean({"ConditionClass": cc, "UrgencyClass": uc, "RecommendationClass": rc, "Campaign": c.get("name"),
                   "Date": c.get("date"), "Surveyor": c.get("surveyor"), "Method": c.get("method")})
    return cond, mine


# ---------------------------------------------------------------- the file
def export(chunk, cids: list[str], path, thickness: float = 0.5, project: str | None = None, site=None) -> dict:
    """The campaigns ``cids`` in one IFC 4.3 file at ``path``: a host wall per elevation, the accepted features
    adhering to it (those still to be named left out and counted). Written by the program's IFC writer (:func:`host`;
    the same GlobalIds as in the IFC of the project), here with an older program. Returns ``{"path", "hosts",
    "features", "warnings", "errors" (of the validation)}``; NotReady when no campaign is on a face (a section is
    refused) or when IfcOpenShell is missing."""
    need_ifcopenshell()
    hosts, warnings = collect(chunk, cids, thickness)
    every = np.vstack([h["points"] for h in hosts.values()] + [f["verts"] for h in hosts.values()
                                                                  for f in h["features"]])
    hosting = host()
    if hosting is not None:
        return _export_hosted(hosting, chunk, cids, hosts, warnings, every, Path(path), thickness, project, site)
    from pyarchinit_photogrammetry.core import crs as crs_mod

    local = crs_mod.is_local(chunk.crs)
    origin = np.zeros(3) if local else np.floor(every.min(axis=0))
    with c_numbers():
        n_feat = _write(chunk, Path(path), hosts, origin, local, project or "Rilievo", site)
    return {"path": Path(path), "hosts": len(hosts), "features": n_feat, "warnings": warnings, "schema": "IFC4X3_ADD2",
            "errors": []}


def collect(chunk, cids: list[str], thickness: float = 0.5) -> tuple[dict, list[str]]:
    """The hosts of the campaigns ``cids`` with their features: ``({GlobalId: host}, warnings)``; a host is
    ``{"gid", "name", "wall" (the masonry wall's id, or None for a stand-in), "kind" ("slab": "outline", "origin",
    "u", "into", "thickness"; "band": "grid"), "points", "campaigns", "features", "entry"}``."""
    from .geometry import lift
    from .outputs import _context, _order, glossary_names

    if thickness is None or float(thickness) <= 0:
        raise ValueError(t("Lo spessore della parete di appoggio è una lunghezza positiva.",
                           "The host wall's thickness is a positive length."))
    thickness = float(thickness)
    warnings: list[str] = []
    by_face: dict[str, list] = {}
    sections = []
    for cid in dict.fromkeys(cids):
        ctx = _context(chunk, cid)
        entry = ctx["entry"]
        if entry.get("kind") == "section":
            sections.append(entry.get("name") or entry["id"])
            continue
        by_face.setdefault(entry["id"], []).append(ctx)
        if ctx["unnamed"]:
            warnings.append(t(f"«{ctx['campaign']['name']}»: {ctx['unnamed']} elementi da nominare esclusi",
                              f"«{ctx['campaign']['name']}»: {ctx['unnamed']} features to be named left out"))
    for name in dict.fromkeys(sections):
        warnings.append(t(f"«{name}»: {SECTION[0]}: i suoi elementi vanno nei GeoPackage e nel DXF",
                          f"«{name}»: {SECTION[1]}: its features go to the GeoPackages and the DXF"))
    if not by_face:
        if sections:
            raise NotReady(t(f"IFC: {SECTION[0]} ({', '.join(dict.fromkeys(sections))}): i suoi elementi vanno nei "
                             "GeoPackage e nel DXF.", f"IFC: {SECTION[1]} ({', '.join(dict.fromkeys(sections))}): its "
                             "features go to the GeoPackages and the DXF."))
        raise NotReady(t("Nessuna campagna da esportare.", "No campaign to export."))

    hosts: dict[str, dict] = {}
    lg = lang()
    for eid, ctxs in by_face.items():
        entry = ctxs[0]["entry"]
        stretches = _masonry_stretch_hosts(chunk, entry, thickness, warnings)
        if stretches:  # a traced wall of the masonry plugin: a wall per stretch, each feature on its stretch's
            from .geometry import frame_of

            frame = frame_of(chunk, entry)
            stretches = {n: hosts.setdefault(h["gid"], dict(h, campaigns=[], features=[], entry=entry))
                         for n, h in stretches.items()}
        else:
            host = _host_of(chunk, entry, thickness, warnings)
            host = hosts.setdefault(host["gid"], dict(host, campaigns=[], features=[], entry=entry))
        on_plane = 0
        for ctx in ctxs:
            c, vocab = ctx["campaign"], ctx["vocab"]
            for h in (stretches.values() if stretches else [host]):
                h["campaigns"].append(c)
            for f in _order(ctx):
                if stretches:
                    n_, share = _stretch_of(frame, _shape_of(f), stretches)
                    if n_ is None:  # on no stretch with a wall: the first one
                        n_, share = min(stretches), 0.0
                    host = stretches[n_]
                    if share < 1.0 - 1e-6:
                        warnings.append(t(
                            f"Elemento {f['id']} a cavallo di un angolo del muro tracciato: attaccato al tratto "
                            f"{n_}, che ne tiene il {num(100 * share, 0)} %",
                            f"Feature {f['id']} across a corner of the traced wall: attached to stretch "
                            f"{n_}, which holds {num(100 * share, 0)} % of it"))
                verts, tris, flat = lift(chunk, entry, _shape_of(f), STEP)
                if not len(tris):
                    warnings.append(t(f"Elemento {f['id']} senza area: escluso", f"Feature {f['id']} with no area: "
                                      "left out"))
                    continue
                on_plane += flat
                names = glossary_names(vocab, f["code"], f.get("code_iscs"))
                cc = f.get("condition") if f.get("condition") is not None else (c.get("classes") or {}).get("cc")
                n = len(host["features"]) + 1
                host["features"].append({
                    "gid": stable_global_id(chunk.key, eid, f["id"]), "record": f, "campaign": c,
                    "name": f"{vocab.name(f['code'], lg) if f['code'] in vocab else f['code']} {n}",
                    "verts": verts, "tris": tris, "names": names, "condition": cc})
        if on_plane:
            where = entry.get("name") or entry["id"]
            warnings.append(t(f"«{where}»: {on_plane} vertici sul piano del prospetto, dove il rilievo non ha valore",
                              f"«{where}»: {on_plane} vertices on the elevation's plane, where the relief has no "
                              "value"))
    return hosts, warnings


# ---------------------------------------------------------------- through the program's IFC writer (2.2.0)
def _export_hosted(hosting, chunk, cids, hosts: dict, warnings: list, every, path: Path, thickness, project,
                   site) -> dict:
    from . import __version__

    stats: dict = {}
    failed: list = []

    def provider(ch, ifc):
        try:
            write_hosts(ch, ifc, hosts, stats)
        except Exception as exc:
            failed.append(exc)
            raise

    path.parent.mkdir(parents=True, exist_ok=True)
    report = hosting.write_contributions_ifc(
        chunk, path, [hosting.Contribution("conservation", "surfaces", provider, __version__)], extent=every,
        options={"plugins": {"conservation": {"campaigns": list(cids), "thickness": thickness}}}, name=project,
        site=site)
    if failed:
        raise failed[0]
    return {"path": path, "hosts": stats.get("hosts", 0), "features": stats.get("features", 0),
            "warnings": warnings, "schema": report.schema, "errors": list(report.errors)}


def _options(ifc) -> dict:
    return dict(((getattr(ifc, "options", None) or {}).get("plugins") or {}).get("conservation") or {})


def contribute(chunk, ifc) -> None:
    """``provider(chunk, ifc)`` of the program's IFC of the project (stage ``"surfaces"``, ``context.ifc_hook`` 1):
    every campaign of the chunk on a face (``options["plugins"]["conservation"]["campaigns"]``: the ids, else all;
    ``["thickness"]`` of the stand-ins, 0.5 m), its features adhering to the walls already in the file."""
    from . import records

    opts = _options(ifc)
    faces = {e["id"] for e in chunk.meta.get("elevations") or [] if e.get("kind") != "section"}
    cids = opts.get("campaigns")
    if cids is None:
        cids = [c["id"] for c in records.campaigns(chunk) if c.get("elevation") in faces]
    if not cids:
        return
    hosts, warnings = collect(chunk, cids, float(opts.get("thickness") or 0.5))
    for w in warnings:
        ifc.note(t(f"Conservazione: {w}", f"Conservation: {w}"))
    write_hosts(chunk, ifc, hosts)


def _wall_at(ifc, h: dict):
    """The wall of the file (registered by another plugin) that holds the host's features, or None."""
    pts = [f["verts"] for f in h["features"] if len(f["verts"])]
    if not pts:
        return None
    centre = np.vstack(pts).mean(axis=0)
    normal = h["into"] if h["kind"] == "slab" else None
    return ifc.wall_for(centre, normal, tol=0.1)


def _container_of(chunk, ifc, h: dict):
    """Where the plugin puts a host it writes: a masonry wall rebuilt where the masonry plugin puts it (its
    ``IfcBuilding``), a stand-in in the site."""
    if not h.get("wall"):
        return None
    try:
        from ppg_masonry import walls as mwalls

        w = mwalls.find(chunk, h["wall"]) or {}
    except ImportError:
        w = {}
    return ifc.structure(w.get("name") if w.get("kind") in ("building", "tower") else None)


def _write_host(chunk, ifc, h: dict):
    """The host ``h`` written in the file: the masonry wall's slab rebuilt with its GlobalId when the masonry plugin
    did not write it, else a stand-in (``PyArchInit_StandIn``); a slab registered with ``register_wall``."""
    model, body = ifc.file, ifc.contexts["Body"]
    container = _container_of(chunk, ifc, h)
    stand_in = (h.get("guessed") or False) if h.get("wall") else t(
        f"nessun muro rilevato per «{h['entry'].get('name') or h['entry']['id']}»",
        f"no surveyed wall for «{h['entry'].get('name') or h['entry']['id']}»")
    ptype = "SOLIDWALL" if h.get("wall") else "NOTDEFINED"
    if h["kind"] == "slab":
        wall = ifc.create("IfcWall", h["gid"], h["name"], predefined_type=ptype, container=container,
                          stand_in=stand_in, placement=ifc.placement(h["origin"], x_axis=h["u"], z_axis=h["into"],
                                                                     container=container))
        items = []
        for poly in getattr(h["outline"], "geoms", [h["outline"]]):
            if poly.geom_type != "Polygon" or poly.is_empty:
                continue
            # local x = u, local z = into the wall, local y = z x x = -v: the outline as (u, -v)
            ring = [(float(x), float(-y)) for x, y in np.asarray(poly.exterior.coords)[:-1]]
            curve = model.createIfcIndexedPolyCurve(model.createIfcCartesianPointList2D(ring + [ring[0]]))
            profile = model.createIfcArbitraryClosedProfileDef("AREA", None, curve)
            items.append(model.createIfcExtrudedAreaSolid(profile, None, model.createIfcDirection((0.0, 0.0, 1.0)),
                                                          float(h["thickness"])))
        rep = model.createIfcShapeRepresentation(body, "Body", "SweptSolid", items)
        wall.Representation = model.createIfcProductDefinitionShape(None, None, [rep])
        from shapely.geometry import Polygon
        from shapely.ops import unary_union

        filled = unary_union([Polygon(p.exterior) for p in getattr(h["outline"], "geoms", [h["outline"]])
                              if p.geom_type == "Polygon" and not p.is_empty])
        ifc.register_wall(wall, {"origin": h["origin"], "u": h["u"], "v": np.cross(h["u"], h["into"]),
                                 "into": h["into"], "thickness": h["thickness"], "outline": filled})
        return wall
    wall = ifc.create("IfcWall", h["gid"], h["name"], predefined_type=ptype, container=container,
                      stand_in=stand_in)
    g = ifc.to_local(wall, h["grid"].reshape(-1, 3)).reshape(h["grid"].shape)

    def point(p):
        return model.createIfcCartesianPoint(tuple(float(x) for x in p))

    pts = [[[point(g[i, j, k]) for k in range(2)] for j in range(2)] for i in range(len(g))]
    loops = []
    for i in range(len(g) - 1):
        a, b = pts[i], pts[i + 1]
        loops += [[a[0][0], b[0][0], b[1][0], a[1][0]], [a[0][1], a[1][1], b[1][1], b[0][1]],
                  [a[0][0], a[0][1], b[0][1], b[0][0]], [a[1][0], b[1][0], b[1][1], a[1][1]]]
    first, last = pts[0], pts[-1]
    loops += [[first[0][0], first[1][0], first[1][1], first[0][1]],
              [last[0][0], last[0][1], last[1][1], last[1][0]]]
    faces = [model.createIfcFace([model.createIfcFaceOuterBound(model.createIfcPolyLoop(loop), True)])
             for loop in loops]
    brep = model.createIfcFacetedBrep(model.createIfcClosedShell(faces))
    rep = model.createIfcShapeRepresentation(body, "Body", "Brep", [brep])
    wall.Representation = model.createIfcProductDefinitionShape(None, None, [rep])
    _register_band(ifc, wall, h["grid"], stand_in=not h.get("wall"))
    return wall


BAND_TURN_DEG = 5.0  # the facets of a band joined into one slab while they turn less than this


def _register_band(ifc, wall, grid, stand_in: bool = True) -> list[dict]:
    """A band (a cylinder's, a traced wall's) registered as a wall for the later stages: a slab per run of facets
    turning less than :data:`BAND_TURN_DEG` (``grid`` (n+1, 2, 2, 3): u, v, depth), the longest first. A program
    that keeps several slabs per wall (``ifc.slabs``) gets them all; an older one only the longest. Returns the slabs
    registered."""
    slabs = band_slabs(grid)
    if not slabs:
        return []
    chosen = slabs if hasattr(ifc, "slabs") else slabs[:1]
    for slab in chosen:
        ifc.register_wall(wall, slab, stand_in=stand_in)
    return chosen


def band_slabs(grid) -> list[dict]:
    """The slabs of a band, one per run of facets turning less than :data:`BAND_TURN_DEG`, the longest first."""
    g = np.asarray(grid, np.float64)
    runs, start = [], 0
    for i in range(1, len(g)):
        a = g[start + 1, 0, 0] - g[start, 0, 0]
        b = g[i, 0, 0] - g[i - 1, 0, 0]
        cos = float(a @ b) / max(np.linalg.norm(a) * np.linalg.norm(b), 1e-12)
        if cos < np.cos(np.radians(BAND_TURN_DEG)):
            runs.append((start, i - 1))
            start = i - 1
    runs.append((start, len(g) - 1))
    slabs = []
    for a, b in runs:
        if b <= a:
            continue
        o = g[a, 0, 0]
        along = g[b, 0, 0] - o
        up = g[a, 1, 0] - o
        into = g[a, 0, 1] - o
        length, height, depth = (float(np.linalg.norm(x)) for x in (along, up, into))
        if min(length, height, depth) <= 1e-9:
            continue
        slabs.append((length, {"origin": o, "u": along / length, "v": up / height, "into": into / depth,
                               "thickness": depth, "outline": [(0, 0), (length, 0), (length, height), (0, height)]}))
    slabs.sort(key=lambda x: -x[0])
    return [slab for _l, slab in slabs]


def _newer(ifc, wall, c: dict) -> bool:
    """Whether the campaign ``c`` is later than the one whose classes the wall carries; when it is, the wall's
    ``Pset_Condition`` and ``PyArchInit_Conservation`` are taken away, to be written again."""
    import ifcopenshell.api.pset
    import ifcopenshell.util.element

    psets = ifcopenshell.util.element.get_psets(wall)
    had = psets.get(PSET)
    if had is not None and str(had.get("Date") or "") >= str(c.get("date") or ""):
        return False
    for name in ("Pset_Condition", PSET):
        if name in psets:
            ifcopenshell.api.pset.remove_pset(ifc.file, product=wall, pset=ifc.file.by_id(psets[name]["id"]))
    return True


def campaign_group(c: dict) -> str:
    """The name of a campaign's ``IfcGroup`` (one per campaign, its features in it)."""
    return f"Campagna {c.get('name') or c.get('id')} ({c.get('date') or ''})"


def write_hosts(chunk, ifc, hosts: dict, stats: dict | None = None) -> dict:
    """The hosts of :func:`collect` and their features in the program's file ``ifc`` (``bim.project.ProjectIfc``):
    each feature adheres to the wall already in the file with the host's GlobalId (the masonry plugin's), else to the
    wall ``wall_for`` finds where it is, else to the host written here (:func:`_write_host`)."""
    import ifcopenshell.api.pset

    stats = stats if stats is not None else {}
    stats.setdefault("hosts", 0)
    stats.setdefault("features", 0)
    model, body = ifc.file, ifc.contexts["Body"]
    on: dict = {}  # step id of the wall -> (wall, [hosts])
    for h in hosts.values():
        wall = ifc.element(h["gid"])
        if wall is None:
            wall = _wall_at(ifc, h)
        if wall is None:
            wall = _write_host(chunk, ifc, h)
        on.setdefault(wall.id(), (wall, []))[1].append(h)
    lg = lang()
    for wall, hs in on.values():
        latest = max((c for h in hs for c in h["campaigns"]), key=lambda c: (c.get("date") or "", c.get("made") or ""))
        if _newer(ifc, wall, latest):  # a wall reached again (another chunk): the latest campaign's classes, once
            cond, mine = _host_classes(chunk, latest)
            ifc.pset(wall, "Pset_Condition", cond)
            ifc.pset(wall, PSET, mine)
        related = []
        for h in hs:
            for f in h["features"]:
                rec, c = f["record"], f["campaign"]
                if ifc.element(f["gid"]) is not None:  # one GlobalId, one element
                    continue
                kind = "TREATMENT" if rec["kind"] == "treatment" else "DEFECT"
                feat = ifc.create("IfcSurfaceFeature", f["gid"], f["name"], predefined_type=kind,
                                  object_type=rec["code"], container=False, placement=ifc.placement(container=wall))
                feat.Description = rec.get("notes") or None
                xyz = ifc.to_local(feat, f["verts"])
                vp = [model.createIfcCartesianPoint(tuple(float(x) for x in p)) for p in xyz]
                shell = model.createIfcOpenShell([
                    model.createIfcFace([model.createIfcFaceOuterBound(model.createIfcPolyLoop(
                        [vp[a], vp[b], vp[c_]]), True)]) for a, b, c_ in f["tris"]])
                rep = model.createIfcShapeRepresentation(body, "Body", "SurfaceModel",
                                                         [model.createIfcShellBasedSurfaceModel([shell])])
                feat.Representation = model.createIfcProductDefinitionShape(None, None, [rep])
                names = f["names"]
                text = " - ".join(x for x in (names["it"] if lg == "it" else names["en"], rec.get("notes")) if x)
                ifc.pset(feat, "Pset_Condition", _clean({
                    "AssessmentDate": c["date"], "AssessmentType": "EN 16096",
                    "AssessmentCondition": None if f["condition"] is None else f"CC {f['condition']}",
                    "AssessmentDescription": text}))
                ifc.pset(feat, PSET, _feature_props(rec, c, names))
                if rec.get("extent") is not None:
                    line = (rec.get("geometry") or "").upper().startswith(("LINESTRING", "MULTILINESTRING"))
                    qto = ifcopenshell.api.pset.add_qto(model, product=feat, name="Qto_SurfaceFeatureBaseQuantities")
                    ifcopenshell.api.pset.edit_qto(model, qto=qto, properties={
                        ("Length" if line else "Area"): float(rec["extent"])})
                ifc.group(feat, campaign_group(c))
                related.append(feat)
        if related:
            rid = stable_global_id(wall.GlobalId, "adheres")
            rel = ifc.element(rid)
            if rel is None:
                model.create_entity("IfcRelAdheresToElement", GlobalId=rid, RelatingElement=wall,
                                    RelatedSurfaceFeatures=related)
            else:  # the same wall reached from another face: one relation
                rel.RelatedSurfaceFeatures = list(rel.RelatedSurfaceFeatures) + related
        stats["hosts"] += 1
        stats["features"] += len(related)
    return stats


def _write(chunk, path: Path, hosts: dict, origin, local: bool, project, site) -> int:
    import ifcopenshell
    import ifcopenshell.api.aggregate
    import ifcopenshell.api.context
    import ifcopenshell.api.georeference
    import ifcopenshell.api.pset
    import ifcopenshell.api.root
    import ifcopenshell.api.spatial
    import ifcopenshell.api.unit

    from pyarchinit_photogrammetry.core import crs as crs_mod

    model = ifcopenshell.file(schema="IFC4X3_ADD2")
    proj = ifcopenshell.api.root.create_entity(model, ifc_class="IfcProject", name=project or "Rilievo")
    ifcopenshell.api.unit.assign_unit(model, length={"is_metric": True, "raw": "METERS"},
                                      area={"is_metric": True, "raw": "METERS"},
                                      volume={"is_metric": True, "raw": "METERS"})
    ctx = ifcopenshell.api.context.add_context(model, context_type="Model")
    body = ifcopenshell.api.context.add_context(model, context_type="Model", context_identifier="Body",
                                                target_view="MODEL_VIEW", parent=ctx)
    if not local:
        ifcopenshell.api.georeference.add_georeferencing(model)
        epsg, vertical = crs_mod.epsg_code(chunk.crs), crs_mod.vertical_part(chunk.crs)
        ifcopenshell.api.georeference.edit_georeferencing(
            model, projected_crs={"Name": f"EPSG:{epsg}" if epsg else str(crs_mod.horizontal(chunk.crs)),
                                  **({"VerticalDatum": vertical} if vertical else {})},
            coordinate_operation={"Eastings": float(origin[0]), "Northings": float(origin[1]),
                                  "OrthogonalHeight": float(origin[2]), "XAxisAbscissa": 1.0, "XAxisOrdinate": 0.0,
                                  "Scale": 1.0})
    doc = getattr(chunk, "document", None)
    site_name = site or ((doc.meta.get("sito") if doc is not None else None) or "Sito")
    site_e = ifcopenshell.api.root.create_entity(model, ifc_class="IfcSite", name=site_name)
    ifcopenshell.api.aggregate.assign_object(model, products=[site_e], relating_object=proj)

    def direction(v):
        return model.createIfcDirection(tuple(float(x) for x in v))

    def point(p):
        return model.createIfcCartesianPoint(tuple(float(x) for x in p))

    def faces(loops):
        return [model.createIfcFace([model.createIfcFaceOuterBound(model.createIfcPolyLoop(loop), True)])
                for loop in loops]

    def psets(element, sets: dict):
        for name, props in sets.items():
            if props:
                ps = ifcopenshell.api.pset.add_pset(model, product=element, name=name)
                ifcopenshell.api.pset.edit_pset(model, pset=ps, properties=props)

    count = 0
    for host in hosts.values():
        wall = ifcopenshell.api.root.create_entity(model, ifc_class="IfcWall", name=host["name"],
                                                   predefined_type="SOLIDWALL" if host["wall"] else "NOTDEFINED")
        wall.GlobalId = host["gid"]
        ifcopenshell.api.spatial.assign_container(model, products=[wall], relating_structure=site_e)
        if host["kind"] == "slab":
            loc, x_axis, z_axis = host["origin"] - origin, host["u"], host["into"]
            wall.ObjectPlacement = model.createIfcLocalPlacement(None, model.createIfcAxis2Placement3D(
                point(loc), direction(z_axis), direction(x_axis)))
            items = []
            for poly in getattr(host["outline"], "geoms", [host["outline"]]):
                if poly.geom_type != "Polygon" or poly.is_empty:
                    continue
                # local x = u, local z = into the wall, local y = z x x = -v: the outline as (u, -v)
                ring = [(float(x), float(-y)) for x, y in np.asarray(poly.exterior.coords)[:-1]]
                curve = model.createIfcIndexedPolyCurve(model.createIfcCartesianPointList2D(ring + [ring[0]]))
                profile = model.createIfcArbitraryClosedProfileDef("AREA", None, curve)
                items.append(model.createIfcExtrudedAreaSolid(profile, None, direction((0.0, 0.0, 1.0)),
                                                              float(host["thickness"])))
            rep = model.createIfcShapeRepresentation(body, "Body", "SweptSolid", items)
        else:
            loc, x_axis, z_axis = np.zeros(3), np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0])
            wall.ObjectPlacement = model.createIfcLocalPlacement(None, model.createIfcAxis2Placement3D(
                point(loc), None, None))
            g = host["grid"] - origin
            pts = [[[point(g[i, j, k]) for k in range(2)] for j in range(2)] for i in range(len(g))]
            loops = []
            for i in range(len(g) - 1):
                a, b = pts[i], pts[i + 1]
                loops += [[a[0][0], b[0][0], b[1][0], a[1][0]], [a[0][1], a[1][1], b[1][1], b[0][1]],
                          [a[0][0], a[0][1], b[0][1], b[0][0]], [a[1][0], b[1][0], b[1][1], a[1][1]]]
            first, last = pts[0], pts[-1]
            loops += [[first[0][0], first[1][0], first[1][1], first[0][1]],
                      [last[0][0], last[0][1], last[1][1], last[1][0]]]
            brep = model.createIfcFacetedBrep(model.createIfcClosedShell(faces(loops)))
            rep = model.createIfcShapeRepresentation(body, "Body", "Brep", [brep])
        wall.Representation = model.createIfcProductDefinitionShape(None, None, [rep])
        latest = max(host["campaigns"], key=lambda c: (c.get("date") or "", c.get("made") or ""))
        cond, mine = _host_classes(chunk, latest)
        psets(wall, {"Pset_Condition": cond, PSET: mine})

        # the features: their shells in the host's axes, placed relative to it
        y_axis = np.cross(z_axis, x_axis)
        rot = np.column_stack([x_axis, y_axis, z_axis])
        related = []
        for f in host["features"]:
            rec, c = f["record"], f["campaign"]
            kind = "TREATMENT" if rec["kind"] == "treatment" else "DEFECT"
            feat = ifcopenshell.api.root.create_entity(model, ifc_class="IfcSurfaceFeature", name=f["name"],
                                                       predefined_type=kind)
            feat.GlobalId = f["gid"]
            feat.ObjectType = rec["code"]
            feat.Description = rec.get("notes") or None
            feat.ObjectPlacement = model.createIfcLocalPlacement(wall.ObjectPlacement, model.createIfcAxis2Placement3D(
                point((0.0, 0.0, 0.0)), None, None))
            xyz = (f["verts"] - origin - loc) @ rot  # world -> the host's axes
            vp = [point(p) for p in xyz]
            shell = model.createIfcOpenShell(faces([[vp[a], vp[b], vp[c_]] for a, b, c_ in f["tris"]]))
            rep = model.createIfcShapeRepresentation(body, "Body", "SurfaceModel",
                                                     [model.createIfcShellBasedSurfaceModel([shell])])
            feat.Representation = model.createIfcProductDefinitionShape(None, None, [rep])
            names = f["names"]
            text = " - ".join(x for x in (names["it"] if lang() == "it" else names["en"], rec.get("notes")) if x)
            psets(feat, {
                "Pset_Condition": _clean({"AssessmentDate": c["date"], "AssessmentType": "EN 16096",
                                          "AssessmentCondition": None if f["condition"] is None
                                          else f"CC {f['condition']}", "AssessmentDescription": text}),
                PSET: _feature_props(rec, c, names)})
            if rec.get("extent") is not None:
                line = (rec.get("geometry") or "").upper().startswith(("LINESTRING", "MULTILINESTRING"))
                qto = ifcopenshell.api.pset.add_qto(model, product=feat, name="Qto_SurfaceFeatureBaseQuantities")
                ifcopenshell.api.pset.edit_qto(model, qto=qto, properties={
                    ("Length" if line else "Area"): float(rec["extent"])})
            related.append(feat)
        if related:
            model.create_entity("IfcRelAdheresToElement", GlobalId=stable_global_id(host["gid"], "adheres"),
                                RelatingElement=wall, RelatedSurfaceFeatures=related)
        count += len(related)
    path.parent.mkdir(parents=True, exist_ok=True)
    model.write(str(path))
    return count


# ---------------------------------------------------------------- reading back
def read_back(path) -> dict:
    """What a file holds (for the tests and the guide): ``{"schema", "origin", "hosts": [{"id", "name", "class",
    "psets", "vertices" (world), "triangles"}], "features": [{"id", "name", "object_type", "predefined_type",
    "description", "host", "psets", "vertices", "triangles"}], "relations": [{"host", "features"}]}``. The walls of
    any file of the suite are hosts (the masonry plugin's too)."""
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.element

    with c_numbers():
        model = ifcopenshell.open(str(path))
        conv = model.by_type("IfcMapConversion")
        origin = (np.array([conv[0].Eastings, conv[0].Northings, conv[0].OrthogonalHeight or 0.0], np.float64)
                  if conv else np.zeros(3))
        settings = ifcopenshell.geom.settings()
        settings.set("use-world-coords", True)

        def shape(el):
            if el.Representation is None:
                return np.zeros((0, 3)), 0
            s = ifcopenshell.geom.create_shape(settings, el)
            verts = np.asarray(s.geometry.verts, np.float64).reshape(-1, 3) + origin
            return verts, len(s.geometry.faces) // 3

        def props(el):
            return {name: {k: v for k, v in p.items() if k != "id"}
                    for name, p in ifcopenshell.util.element.get_psets(el).items()}

        def every(cls):  # an IFC4 file (the masonry plugin's) has no surface features
            try:
                return model.by_type(cls)
            except RuntimeError:
                return []

        relations, host_of = [], {}
        for rel in every("IfcRelAdheresToElement"):
            ids = sorted(f.GlobalId for f in rel.RelatedSurfaceFeatures)
            relations.append({"host": rel.RelatingElement.GlobalId, "features": ids})
            host_of.update({i: rel.RelatingElement.GlobalId for i in ids})
        hosts = []
        walls = {w.id(): w for w in model.by_type("IfcWall")}
        walls.update({r.RelatingElement.id(): r.RelatingElement for r in every("IfcRelAdheresToElement")})
        for w in walls.values():
            v, n = shape(w)
            hosts.append({"id": w.GlobalId, "name": w.Name, "class": w.is_a(), "psets": props(w), "vertices": v,
                          "triangles": n})
        feats = []
        for f in every("IfcSurfaceFeature"):
            v, n = shape(f)
            feats.append({"id": f.GlobalId, "name": f.Name, "object_type": f.ObjectType,
                          "predefined_type": f.PredefinedType, "description": f.Description,
                          "host": host_of.get(f.GlobalId), "psets": props(f), "vertices": v, "triangles": n})
        return {"schema": getattr(model, "schema_identifier", model.schema), "origin": origin, "hosts": hosts,
                "features": feats, "relations": relations}

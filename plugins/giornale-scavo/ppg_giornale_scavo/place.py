"""The points of a site of Giornale di Scavo put in a chunk: targets as markers with their coordinates, spot heights,
finds and other points as 3D points (the free drawings of the program), outlines as stratigraphic units.

What was put is remembered in ``chunk.meta["giornale_scavo"]`` by the identity of each point, so that the same site
imported again updates it. The surveyed coordinates are kept there too: the program carries its free drawings along when
the georeference of the model changes, while a surveyed point stays where it was measured (:func:`settle`)."""
from __future__ import annotations

import re
from datetime import timezone

import numpy as np

from .forms import CUT
from .site import FIND, HEIGHT, LIMIT, OTHER, TARGET, Row, Site, SiteError
from .texts import t

META = "giornale_scavo"
UNIT_ID = "giornale_limite"  # the attribute of a unit that says which outline it is
ELLIPSOID, SEA = "ellipsoid", "sea"
COLOURS = {HEIGHT: "#1f78ff", FIND: "#e31a1c", OTHER: "#7f7f7f"}
DEFAULT_ACCURACY = (0.02, 0.03)  # metres, for a point that does not say its own


def layer_name(kind: str) -> str:
    return {HEIGHT: t("Rilievo: quote", "Survey: heights"), FIND: t("Rilievo: reperti", "Survey: finds"),
            OTHER: t("Rilievo: altri punti", "Survey: other points")}[kind]


def _loose(label: str) -> str:
    return re.sub(r"[\s_\-]+", "", str(label)).casefold()


# ---------------------------------------------------------------- checks
def outlines(rows: list[Row]) -> dict[tuple[int, int], list[Row]]:
    """The included vertices of each ``(unit, outline)``, in the order they were surveyed."""
    out: dict[tuple[int, int], list[Row]] = {}
    for r in sorted((r for r in rows if r.include and r.kind == LIMIT and r.us is not None), key=lambda r: r.point.when):
        out.setdefault((r.us, r.outline), []).append(r)
    return out


def undeclared(rows: list[Row]) -> list[Row]:
    return [r for r in rows if r.include and not r.point.crs]


def problems(rows: list[Row], assumed: str = "", heights: str = ELLIPSOID) -> list[str]:
    """What must be corrected before the import; [] when it can start."""
    out = []
    used = [r for r in rows if r.include]
    if not used:
        out.append(t("Nessun punto scelto.", "No point is chosen."))
    lost = [r.point.name for r in used if not r.point.crs]
    if lost and not assumed:
        out.append(t("Il sistema di riferimento non è dichiarato per: {0}. Indicalo.",
                     "The reference system is not declared for: {0}. Say which it is.").format(", ".join(lost)))
    names: dict[str, list[str]] = {}
    for r in used:
        if r.kind == TARGET:
            names.setdefault(_loose(r.target_id or r.point.name), []).append(r.point.name)
    for points in names.values():
        if len(points) > 1:
            out.append(t("Lo stesso target è battuto più volte ({0}): tieni un solo punto.",
                         "The same target is surveyed more than once ({0}): keep one point.").format(", ".join(points)))
    no_unit = [r.point.name for r in used if r.kind == LIMIT and r.us is None]
    if no_unit:
        out.append(t("Limiti senza numero di US: {0}.", "Outline points without a unit number: {0}.")
                   .format(", ".join(no_unit)))
    for (us, part), vertices in outlines(rows).items():
        if len(vertices) < 3:
            out.append(t("US {0}, contorno {1}: {2} punti, ne servono almeno 3.",
                         "Unit {0}, outline {1}: {2} points, at least 3 are needed.").format(us, part, len(vertices)))
    if heights == SEA:
        without = [r.point.name for r in used if r.point.sea_level is None]
        if without:
            out.append(t("Senza quota sul livello del mare: {0}.", "Without a height above the sea: {0}.")
                       .format(", ".join(without)))
    return out


# ---------------------------------------------------------------- coordinates
def _spatial(crs: str) -> str:
    """The system ``crs`` of a point (geographic, 2D in the ZIP) with heights above its ellipsoid."""
    from pyarchinit_photogrammetry.core import crs as crs_mod
    from pyarchinit_photogrammetry.gnss import frames

    try:
        system = crs_mod.to_pyproj(crs)
    except Exception as exc:  # noqa: BLE001 - PROJ's own words
        raise SiteError(t("Sistema di riferimento sconosciuto: {0}", "Unknown reference system: {0}").format(crs)) from exc
    if not system.is_geographic:
        raise SiteError(t("{0} non è un sistema geografico (latitudine e longitudine)",
                          "{0} is not a geographic system (latitude and longitude)").format(crs))
    frame = frames.frame_of(crs)
    return frames.crs_of(frame) if frame else system.to_3d().to_wkt()


def world(chunk, rows: list[Row], dst: str, assumed: str = "", heights: str = ELLIPSOID) -> np.ndarray:
    """``(N, 3)``: the tips of the poles of ``rows`` in ``dst``. With ``heights`` "sea" the height is the one of the
    receiver above the sea level, as it is."""
    from pyarchinit_photogrammetry.core import crs as crs_mod
    from pyarchinit_photogrammetry.gnss import frames

    out = np.empty((len(rows), 3))
    groups: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        groups.setdefault(r.point.crs or assumed, []).append(i)
    for crs, index in groups.items():
        src = _spatial(crs)
        ground = [rows[i].point.ground() for i in index]
        pts = np.array([g[:3] for g in ground], float)
        if heights == SEA:
            src = crs_mod.horizontal(crs)
        plane = dst if heights == ELLIPSOID else crs_mod.horizontal(dst)
        if frames.frame_of(crs) in frames.EUROPEAN:  # these frames move apart: each point at its own date
            epoch = [frames.decimal_year(rows[i].point.when.astimezone(timezone.utc)) for i in index]
            got = crs_mod.transform_points(pts, src, plane, epoch=epoch)
        else:
            got = crs_mod.transform_points(pts, src, plane, legacy=frames.Legacy(META, chunk))
        if heights == SEA:
            got[:, 2] = [g[3] for g in ground]
        if not np.isfinite(got).all():
            raise SiteError(t("Punti fuori dall'area del sistema {0}", "Points outside the area of the system {0}")
                            .format(dst))
        out[index] = got
    return out


def destination(chunk, rows: list[Row], assumed: str = "") -> str:
    """The system the points are brought to: the chunk's, or, for a chunk still in a local frame or in degrees, the UTM
    zone of the place on the datum of the points (RDN2008 in Italy). :class:`SiteError` when the model would not follow."""
    from pyarchinit_photogrammetry.core import crs as crs_mod
    from pyarchinit_photogrammetry.gnss import frames, heights

    if not crs_mod.is_local(chunk.crs) and not crs_mod.is_geographic(chunk.crs):
        return chunk.crs
    used = [r for r in rows if r.include]
    if crs_mod.is_local(chunk.crs):
        mine = {v.get("marker") for v in _store(chunk)["points"].values()}
        if any(m.reference.location is not None and m.key not in mine for m in chunk.markers):
            raise SiteError(t("Il chunk è in un sistema locale e i suoi marker hanno già coordinate locali: toglile, o "
                              "importa in un altro chunk.",
                              "The chunk is in a local frame and its markers have local coordinates already: remove "
                              "them, or import into another chunk."))
        control = 0
        for r in used:
            if r.kind == TARGET and not r.check:
                marker = find_marker(chunk, r)
                control += marker is not None and bool(marker.projections)
        if chunk.aligned_cameras and control < 3 and any(r.kind != TARGET for r in used):
            raise SiteError(t("Il modello non è georiferito: servono almeno 3 target di controllo già visti nelle foto "
                              "per portarci anche quote, reperti e limiti.",
                              "The model is not georeferenced: at least 3 control targets seen in the photos are needed "
                              "to bring heights, finds and outlines too."))
    first = used[0]
    lon, lat, _h, _s = first.point.ground()
    frame = frames.frame_of(first.point.crs or assumed) or frames.WGS84
    return heights.survey_crs(lon, lat, frame=frame, geoid=False)


# ---------------------------------------------------------------- the chunk
def _store(chunk) -> dict:
    kept = chunk.meta.get(META)
    kept = kept if isinstance(kept, dict) else {}
    return {"points": dict(kept.get("points") or {}), "transform": kept.get("transform")}


def _transform(chunk) -> list | None:
    return None if chunk.transform is None else np.asarray(chunk.transform, float).tolist()


def find_marker(chunk, row: Row):
    """The marker of a target: that of the printed ID (its code, else its name), without an ID that of the name of the
    point; one seen in the photos before one that is not. None when there is none; :class:`SiteError` for two."""
    text = row.target_id or row.point.name
    names = {_loose(text), _loose(f"target {text}")} if row.target_id else {_loose(text)}
    code = int(text) if row.target_id and text.isdigit() else None
    ranks = ([m for m in chunk.markers if m.projections and code is not None and m.code == code],
             [m for m in chunk.markers if m.projections and _loose(m.label) in names],
             [m for m in chunk.markers if code is not None and m.code == code],
             [m for m in chunk.markers if _loose(m.label) in names])
    for found in ranks:
        if len(found) > 1:
            raise SiteError(t("Il target {0} corrisponde a più marker: {1}. Uniscili o rinominane uno.",
                              "The target {0} is several markers: {1}. Merge them or rename one.")
                            .format(text, ", ".join(m.label for m in found)))
        if found:
            return found[0]
    return None


def put_targets(chunk, rows: list[Row], xyz: np.ndarray, assumed: str = "") -> dict:
    """The coordinates of the targets given to their markers; a target without a marker gets a new one, to be placed on
    the photos - found in the photos later, the same import moves the coordinates to it."""
    from pyarchinit_photogrammetry.core.camera import Reference
    from pyarchinit_photogrammetry.gnss import frames

    store = _store(chunk)
    found = [find_marker(chunk, r) for r in rows]  # an ambiguity stops here, before anything changes
    by_key = {}
    for r, m in zip(rows, found):
        if m is not None and by_key.setdefault(m.key, r) is not r:
            raise SiteError(t("I punti {0} e {1} vanno allo stesso marker {2}.",
                              "The points {0} and {1} go to the same marker {2}.")
                            .format(by_key[m.key].point.name, r.point.name, m.label))
    created, names = [], []
    recorded = dict(chunk.meta.get("marker_frames") or {})
    for r, m, where in zip(rows, found, xyz):
        old = store["points"].get(r.point.uid) or {}
        before = next((x for x in chunk.markers if x.key == old.get("marker")), None)
        made = bool(old.get("made"))
        if m is None and before is not None and made and not before.projections:
            m, m.label = before, f"target {r.target_id}" if r.target_id else r.point.name
        elif m is None:
            m, made = chunk.add_marker(f"target {r.target_id}" if r.target_id else r.point.name), True
            created.append(m.label)
        elif before is None or before.key != m.key:
            made = False
        if before is not None and before.key != m.key:  # it was given to another marker: taken back
            recorded.pop(before.label, None)
            before.reference = Reference()
            if old.get("made") and not before.projections:
                chunk.remove_markers([before])
        plan, height = (a if a > 0 else d for a, d in zip(r.point.accuracy, DEFAULT_ACCURACY))
        m.reference = Reference(location=[float(v) for v in where], accuracy=[plan, plan, height], enabled=True)
        m.checkpoint = bool(r.check)
        frame = frames.frame_of(r.point.crs or assumed)
        if frame in frames.EUROPEAN:
            recorded[m.label] = frame
        else:
            recorded.pop(m.label, None)
        _drop_drawing(chunk, old)
        store["points"][r.point.uid] = {"kind": TARGET, "marker": m.key, "made": made}
        names.append(m.label)
    if recorded:
        chunk.meta["marker_frames"] = recorded
    else:
        chunk.meta.pop("marker_frames", None)
    if rows:
        chunk.meta[META] = store
    unseen = [m.label for m in chunk.markers if m.label in names and not m.projections]
    return {"targets": len(rows), "created": created, "unseen": unseen,
            "control": sum(not r.check for r in rows), "check": sum(r.check for r in rows)}


def _drop_drawing(chunk, old: dict) -> None:
    from pyarchinit_photogrammetry.core import free_drawings

    if old.get("drawing"):
        free_drawings.remove(chunk, old["drawing"])


def _attributes(r: Row, assumed: str) -> dict:
    p = r.point
    _lon, _lat, _h, sea = p.ground()
    out = {"tipo": r.kind, "us": "" if r.us is None else str(r.us), "note": p.note, "fix": p.fix,
           "prec_orizz_m": p.accuracy[0], "prec_vert_m": p.accuracy[1], "satelliti": p.satellites,
           "data": p.when.isoformat(), "sistema_rilievo": p.crs or assumed, "geoide_ricevitore": p.geoid}
    if sea is not None:
        out["quota_slm_ricevitore"] = round(sea, 3)
    return out


def put_points(chunk, rows: list[Row], xyz: np.ndarray, assumed: str = "") -> dict:
    """Spot heights, finds and other points as 3D points, each kind in its layer; one imported before is updated where the
    user put it (its layer and the attributes added by hand stay)."""
    from pyarchinit_photogrammetry.core import free_drawings

    settle(chunk)
    store = _store(chunk)
    added = updated = 0
    present = {f["id"]: f for f in free_drawings.features(chunk)}
    shown = {x["name"] for x in free_drawings.layers(chunk)}
    for r, where in zip(rows, np.asarray(xyz, float).tolist()):
        old = store["points"].get(r.point.uid) or {}
        rec = present.get(old.get("drawing"))
        attributes = _attributes(r, assumed)
        layer = layer_name(r.kind)
        if layer not in shown and (rec is None or old.get("kind") != r.kind):
            free_drawings.set_layer(chunk, layer, colour=COLOURS[r.kind])
            shown.add(layer)
        if rec is None:
            rec = free_drawings.add(chunk, "point", [where], layer=layer, name=r.point.name, attributes=attributes)
            added += 1
        else:
            fields = {"layer": layer} if old.get("kind") != r.kind else {}
            free_drawings.update(chunk, rec["id"], xyz=[where], name=r.point.name,
                                 attributes={**(rec.get("attributes") or {}), **attributes}, **fields)
            updated += 1
        _drop_marker(chunk, old)
        store["points"][r.point.uid] = {"kind": r.kind, "drawing": rec["id"], "xyz": where}
    if rows:
        store["transform"] = _transform(chunk)
        chunk.meta[META] = store
    return {"points": added, "points_updated": updated}


def _drop_marker(chunk, old: dict) -> None:
    """A point that was a target and is no longer: its marker loses the coordinates, or goes if the import made it."""
    from pyarchinit_photogrammetry.core.camera import Reference

    m = next((x for x in chunk.markers if old.get("marker") is not None and x.key == old["marker"]), None)
    if m is None:
        return
    m.reference = Reference()
    if old.get("made") and not m.projections:
        chunk.remove_markers([m])


def put_units(chunk, site: Site, rows: list[Row], xyz: np.ndarray) -> dict:
    """The outlines as units of the plan, their vertices in the order of the survey. An outline imported before gets the
    new geometry and keeps what was written in the unit."""
    from pyarchinit_photogrammetry.archaeo.stratigraphy import units_from_polygons
    from shapely.geometry import Polygon

    where = {id(r): p for r, p in zip(rows, np.asarray(xyz, float))}
    document = getattr(chunk, "document", None)
    project_site = str((getattr(document, "meta", None) or {}).get("sito") or "") or None
    added = updated = 0
    crossed, flat = [], []
    drawings = chunk.meta.get("drawings") or {}
    stored = list(drawings.get("units") or [])
    forms = {f.number: f for f in site.forms}
    for (us, part), vertices in outlines(rows).items():
        pts = np.array([where[id(r)] for r in vertices])
        name = f"US {us}" + (f" ({part})" if part > 1 else "")
        if not Polygon(pts[:, :2]).is_valid:
            crossed.append(name)
        ident = f"{site.key}|{us}|{part}"
        extra = {UNIT_ID: ident, "quota_min_rilievo": round(float(pts[:, 2].min()), 3),
                 "quota_max_rilievo": round(float(pts[:, 2].max()), 3)}
        form = forms.get(us)
        if form is not None:  # what the unit is, from its form
            extra.update({"definizione": form.definition or form.kind, "tipo_us_giornale": form.kind})
            if form.kind == CUT:
                extra["stratigraph_index_us"] = 2  # a negative unit, as the program marks its cuts
        kind = form.unit_type if form is not None else "US"
        area = form.area if form is not None else ""
        made = units_from_polygons([pts[:, :2]], kind, {"us": str(us), "area": area, **extra}, sito=project_site)
        if not made:
            flat.append(name)
            continue
        new = made[0].to_dict()
        i = next((i for i, u in enumerate(stored) if (u.get("attributes") or {}).get(UNIT_ID) == ident), None)
        if i is None:
            stored.append({**new, "layer": None})
            added += 1
        else:
            stored[i] = {**stored[i], "wkt": new["wkt"], "area": stored[i].get("area") or new["area"],
                         "attributes": {**(stored[i].get("attributes") or {}), **new["attributes"]}}
            updated += 1
    if added or updated:
        chunk.meta["drawings"] = {**drawings, "units": stored, "quote": drawings.get("quote") or []}
    return {"units": added, "units_updated": updated, "crossed": crossed, "flat": flat}


def settle(chunk) -> int:
    """The surveyed points back on their coordinates after a change of the georeference of the model (the program carries
    its free drawings with the model); how many moved. Nothing while the transform is the one they were placed under."""
    from pyarchinit_photogrammetry.core import free_drawings

    if META not in chunk.meta:
        return 0
    store = _store(chunk)
    now = _transform(chunk)
    if store["transform"] == now:
        return 0
    free_drawings.follow(chunk)
    present = {f["id"]: f for f in free_drawings.features(chunk)}
    moved = 0
    for p in store["points"].values():
        rec = present.get(p.get("drawing"))
        if rec is not None and p.get("xyz") and not np.allclose(rec["xyz"][0], p["xyz"], rtol=0, atol=1e-6):
            free_drawings.update(chunk, rec["id"], xyz=[p["xyz"]])
            moved += 1
    store["transform"] = now
    chunk.meta[META] = store
    return moved


# ---------------------------------------------------------------- everything
class Import:
    """The import in three steps, so that the window can fit the georeference in the background: :meth:`targets`,
    ``chunk.update_transform()`` when :attr:`fit` says so, :meth:`drawings`. Everything is converted at the start: what
    cannot be raises before the chunk changes."""

    def __init__(self, chunk, site: Site, rows: list[Row], assumed: str = "", heights: str = ELLIPSOID):
        wrong = problems(rows, assumed, heights)
        if wrong:
            raise SiteError("\n".join(wrong))
        self.chunk, self.site, self.assumed = chunk, site, assumed
        used = [r for r in rows if r.include]
        self.crs = destination(chunk, rows, assumed)
        xyz = world(chunk, used, self.crs, assumed, heights)
        self._parts = {}
        for name, kinds in (("targets", (TARGET,)), ("points", (HEIGHT, FIND, OTHER)), ("units", (LIMIT,))):
            index = [i for i, r in enumerate(used) if r.kind in kinds]
            self._parts[name] = ([used[i] for i in index], xyz[index])
        self.report: dict = {"forms": len(site.forms), "crs": self.crs,
                             "excluded": len(rows) - len(used), "skipped": list(site.skipped)}
        self.fit = False

    def targets(self) -> None:
        from pyarchinit_photogrammetry.core import crs as crs_mod
        from pyarchinit_photogrammetry.gnss import heights

        rows, xyz = self._parts["targets"]
        for r in rows:
            find_marker(self.chunk, r)  # an ambiguity, before the system of the chunk changes
        if self.crs != self.chunk.crs:
            if crs_mod.is_local(self.chunk.crs):
                self.chunk.crs = self.crs
            else:  # in degrees (the photos of a drone): what is there already is converted, or refused, by the program
                heights.set_survey_crs(self.chunk, self.crs)
        self.report.update(put_targets(self.chunk, rows, xyz, self.assumed))
        self.fit = bool(rows) and bool(self.chunk.aligned_cameras)

    def drawings(self) -> dict:
        self.report.update(put_points(self.chunk, *self._parts["points"], self.assumed))
        self.report.update(put_units(self.chunk, self.site, *self._parts["units"]))
        settle(self.chunk)
        return self.report


def describe(report: dict) -> str:
    """The report in words."""
    lines = [t("Sistema: {0}", "System: {0}").format(report["crs"])]
    if report["targets"]:
        lines.append(t("Target: {0} ({1} di controllo, {2} di verifica)", "Targets: {0} ({1} control, {2} check)")
                     .format(report["targets"], report["control"], report["check"]))
    if report["unseen"]:
        lines.append(t("Target non ancora visti nelle foto: {0}. Rileva i marker e importa di nuovo, o mettili a mano.",
                       "Targets not seen in the photos yet: {0}. Detect the markers and import again, or place them by "
                       "hand.").format(", ".join(report["unseen"])))
    lines.append(t("Punti 3D: {0} nuovi, {1} aggiornati", "3D points: {0} new, {1} updated")
                 .format(report["points"], report["points_updated"]))
    lines.append(t("Limiti di US: {0} nuovi, {1} aggiornati", "Unit outlines: {0} new, {1} updated")
                 .format(report["units"], report["units_updated"]))
    if report["crossed"]:
        lines.append(t("Contorni che si incrociano, da controllare: {0}", "Outlines that cross themselves, to be "
                       "checked: {0}").format(", ".join(report["crossed"])))
    if report["flat"]:
        lines.append(t("Contorni senza area, non importati: {0}", "Outlines without an area, not imported: {0}")
                     .format(", ".join(report["flat"])))
    if report["excluded"]:
        lines.append(t("Punti esclusi: {0}", "Points left out: {0}").format(report["excluded"]))
    if report["skipped"]:
        lines.append(t("Punti illeggibili nel file: {0}", "Points of the file that cannot be read: {0}")
                     .format(", ".join(report["skipped"])))
    if report.get("forms"):
        lines.append(t("Il sito ha {0} schede US: per scriverle in PyArchInit usa «Schede US in PyArchInit...».",
                       "The site has {0} unit forms: to write them into PyArchInit use “Unit forms into PyArchInit...”.")
                     .format(report["forms"]))
    if report.get("fit_error"):
        lines.append(t("Georeferenziazione non riuscita: {0}", "The georeference failed: {0}").format(report["fit_error"]))
    return "\n".join(lines)

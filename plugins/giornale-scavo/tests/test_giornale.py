"""The site of Giornale di Scavo read, sorted and put in a chunk."""
from __future__ import annotations

import json
import math
import zipfile

import numpy as np
import pytest
from ppg_giornale_scavo import place
from ppg_giornale_scavo.site import FIND, HEIGHT, LIMIT, OTHER, TARGET, SiteError, propose, read_site
from pyarchinit_photogrammetry.core import free_drawings
from pyarchinit_photogrammetry.core.camera import Camera, Sensor
from pyarchinit_photogrammetry.core.crs import transform_points
from pyarchinit_photogrammetry.core.document import Document
from pyarchinit_photogrammetry.core.marker import Projection

LAT, LON = 40.4219, 15.0058
UTM = "EPSG:7792"  # RDN2008 / UTM 33N


def point(name, minute, **kw):
    d = {"nome": name, "note": "", "data": f"2026-12-22T09:{minute:02d}:00.000Z", "latitudine": LAT, "longitudine": LON,
         "quotaEllissoidica": 62.0, "quotaOrtometrica": 17.0, "precisioneOrizzontale": 0.012, "precisioneVerticale": 0.021,
         "tipoFix": "RTK Fix", "numSatelliti": 24, "sorgente": "GNSS esterno", "altezzaAntenna": 1.8,
         "sistemaRiferimento": "EPSG:6706"}
    d.update(kw)
    return {k: v for k, v in d.items() if v is not ...}


def site_zip(path, points, version=1, **site):
    s = {"nome": "Saggio", "codice": "S1", "dataCreazione": "2026-12-22T09:00:00.000Z", "punti": points,
         "sistemaRiferimento": "EPSG:6706", **site}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", json.dumps({"versioneFormato": version, "sito": s}))
    return path


def chunk_in(crs=UTM):
    doc = Document()
    ch = doc.chunk or doc.add_chunk("c")
    ch.crs = crs
    return ch


def run(ch, path, change=None, **kw):
    site = read_site(path)
    rows = [propose(p) for p in site.points]
    if change:
        change({r.point.name: r for r in rows})
    job = place.Import(ch, site, rows, **kw)
    job.targets()
    return job.drawings()


def tip(lat=LAT, lon=LON, h=60.2):
    return transform_points(np.array([[lon, lat, h]]), "EPSG:6706", UTM)[0]


# ---------------------------------------------------------------- reading
def test_the_antenna_is_brought_to_the_ground(tmp_path):
    tilt = {"inclinazioneGradi": 20.0, "azimutInclinazioneGradi": 90.0, "altezzaAntenna": 2.0}
    site = read_site(site_zip(tmp_path / "s.zip", [
        point("A", 1), point("B", 2, **tilt, correzioneInclinazioneApplicata=True), point("C", 3, **tilt)]))
    a, b, c = (p.ground() for p in site.points)
    assert a[:2] == (LON, LAT) and a[2] == pytest.approx(60.2) and a[3] == pytest.approx(15.2)
    drop = 2.0 * math.cos(math.radians(20))
    assert b[2] == pytest.approx(62 - drop) and c[2] == pytest.approx(62 - drop)  # the height always
    east = transform_points(np.array([b[:3], c[:3]]), "EPSG:6706", UTM)
    assert np.hypot(*(east[0] - east[1])[:2]) == pytest.approx(2 * math.sin(math.radians(20)), abs=1e-3)
    assert b[0] > LON and c[:2] == (LON, LAT)  # towards the east, and only where the correction applies


def test_the_system_is_never_taken_for_granted(tmp_path):
    path = site_zip(tmp_path / "s.zip", [point("T1", 1, sistemaRiferimento=""), point("T2", 2, sistemaRiferimento=...)])
    site = read_site(path)
    assert [p.crs for p in site.points] == ["", "EPSG:6706"]  # absent: the site's; empty: not declared
    with pytest.raises(SiteError, match="non è dichiarato per: T1"):
        run(chunk_in(), path)
    assert run(chunk_in(), path, assumed="EPSG:6706")["targets"] == 2


def test_a_broken_point_does_not_stop_the_others(tmp_path):
    broken = [point("A", 1), point("B", 2, latitudine=None), point("C", 3, data="x"), 7]
    site = read_site(site_zip(tmp_path / "s.zip", broken))
    assert [p.name for p in site.points] == ["A"] and len(site.skipped) == 3 and site.skipped[0].startswith("B")


def test_other_files_are_refused(tmp_path):
    (tmp_path / "a.zip").write_text("no")
    with zipfile.ZipFile(tmp_path / "b.zip", "w") as z:
        z.writestr("x", "y")
    for name in ("a.zip", "b.zip"):
        with pytest.raises(SiteError, match="non è un sito"):
            read_site(tmp_path / name)
    with pytest.raises(SiteError, match="aggiorna il plugin"):
        read_site(site_zip(tmp_path / "c.zip", [], version=2))


def test_the_type_of_the_app_then_the_name_then_the_note(tmp_path):
    site = read_site(site_zip(tmp_path / "s.zip", [
        point("Q7", 1, tipoPunto="target", idTarget="12", puntoControllo=True), point("T1", 2), point("US12_3", 3),
        point("R1", 4, note="anfora, US 12"), point("x", 5, note="Quota piano US 4"), point("P1", 6, tipoFix="GPS"),
        point("L", 7, tipoPunto="limiteUS", numeroUS=9), point("T9", 8, tipoFix="RTK Float")]))
    rows = [propose(p) for p in site.points]
    assert [(r.kind, r.us, r.include, r.guessed) for r in rows] == [
        (TARGET, None, True, False), (TARGET, None, True, True), (LIMIT, 12, True, True), (FIND, 12, True, True),
        (HEIGHT, 4, True, True), (OTHER, None, False, True), (LIMIT, 9, True, False), (TARGET, None, False, True)]
    assert rows[0].target_id == "12" and rows[0].check


# ---------------------------------------------------------------- targets
def seen(ch, label, code=None):
    m = ch.add_marker(label)
    m.code = code
    m.projections[1] = Projection(10.0, 10.0, False)
    return m


def test_targets_by_printed_id_and_by_name(tmp_path):
    ch = chunk_in()
    a, b = seen(ch, "target 12", 12), seen(ch, "T_2")
    rep = run(ch, site_zip(tmp_path / "s.zip", [
        point("P1", 1, tipoPunto="target", idTarget="12"), point("t2", 2, tipoPunto="target", puntoControllo=True),
        point("T3", 3)]))
    assert a.reference.location == pytest.approx(tip().tolist(), abs=1e-4) and not a.checkpoint
    assert a.reference.accuracy == [0.012, 0.012, 0.021]
    assert b.checkpoint and b.reference.location is not None
    assert rep["created"] == ["T3"] == rep["unseen"] and (rep["control"], rep["check"]) == (2, 1)
    assert ch.meta["marker_frames"]["target 12"] == "ETRF2000"


def test_a_target_found_in_the_photos_later_takes_the_coordinates(tmp_path):
    ch, path = chunk_in(), site_zip(tmp_path / "s.zip", [point("P1", 1, tipoPunto="target", idTarget="5")])
    run(ch, path)
    assert [m.label for m in ch.markers] == ["target 5"]
    m = seen(ch, "target 5", 5)
    rep = run(ch, path)
    assert ch.markers == [m] and m.reference.location is not None and rep["unseen"] == []


def test_an_ambiguous_target_changes_nothing(tmp_path):
    ch = chunk_in("LOCAL")
    seen(ch, "a", 5), seen(ch, "b", 5)
    with pytest.raises(SiteError, match="più marker"):
        run(ch, site_zip(tmp_path / "s.zip", [point("P1", 1, tipoPunto="target", idTarget="5")]))
    assert ch.crs == "LOCAL" and place.META not in ch.meta
    with pytest.raises(SiteError, match="più volte"):
        run(chunk_in(), site_zip(tmp_path / "d.zip", [point("T1", 1), point("T1", 2)]))


# ---------------------------------------------------------------- points and units
def test_points_in_their_layers_and_again_without_doubles(tmp_path):
    ch = chunk_in()
    path = site_zip(tmp_path / "s.zip", [point("Q1", 1, note="US 12"), point("R1", 2), point("P1", 3, tipoFix="GPS")])
    rep = run(ch, path)
    got = {f["name"]: f for f in free_drawings.features(ch)}
    assert set(got) == {"Q1", "R1"} and rep["excluded"] == 1
    assert got["Q1"]["layer"] == "Rilievo: quote" and got["R1"]["layer"] == "Rilievo: reperti"
    assert got["Q1"]["xyz"][0] == pytest.approx(tip().tolist(), abs=1e-4)
    assert got["Q1"]["attributes"]["us"] == "12" and got["Q1"]["attributes"]["quota_slm_ricevitore"] == 15.2
    free_drawings.update(ch, got["Q1"]["id"], attributes={**got["Q1"]["attributes"], "mio": "x"}, layer="Mie")
    site_zip(path, [point("Q1 bis", 1, tipoPunto="quota", quotaEllissoidica=63.0), point("R1", 2, tipoPunto="quota")])
    rep = run(ch, path)
    new = {f["name"]: f for f in free_drawings.features(ch)}
    assert (rep["points"], rep["points_updated"]) == (0, 2) and set(new) == {"Q1 bis", "R1"}
    q = new["Q1 bis"]
    assert q["id"] == got["Q1"]["id"] and q["layer"] == "Mie" and q["attributes"]["mio"] == "x"
    assert q["xyz"][0][2] == pytest.approx(61.2) and new["R1"]["layer"] == "Rilievo: quote"


def square(us, first, d=0.0, **kw):
    corners = [(0, 0), (0, 1), (1, 1), (1, 0)]
    return [point(f"US{us}_{i + 1}", first + i, latitudine=LAT + d + a * 1e-5, longitudine=LON + b * 1e-5, **kw)
            for i, (a, b) in enumerate(corners)]


def test_units_in_the_order_of_the_survey_split_and_updated(tmp_path):
    from shapely import wkt

    ch = chunk_in()
    pts = square(12, 1) + square(12, 11, d=5e-5)
    path = site_zip(tmp_path / "s.zip", pts[::-1])  # the file in any order: the date counts

    def split(rows):
        for r in rows.values():
            r.outline = 2 if r.point.when.minute > 10 else 1

    site = read_site(path)
    rows = [propose(p) for p in site.points]
    split({i: r for i, r in enumerate(rows)})
    job = place.Import(ch, site, rows)
    job.targets()
    rep = job.drawings()
    units = ch.meta["drawings"]["units"]
    assert rep["units"] == 2 and [u["us"] for u in units] == ["12", "12"] and not rep["crossed"]
    area = [wkt.loads(u["wkt"]).area for u in units]
    assert area == pytest.approx([1.11 * 0.848] * 2, rel=0.01)
    units[0]["attributes"]["definizione"] = "strato"
    job = place.Import(ch, site, rows)
    job.targets()
    assert job.drawings()["units_updated"] == 2
    assert len(ch.meta["drawings"]["units"]) == 2
    assert ch.meta["drawings"]["units"][0]["attributes"]["definizione"] == "strato"


def test_outlines_that_cannot_be(tmp_path):
    with pytest.raises(SiteError, match="ne servono almeno 3"):
        run(chunk_in(), site_zip(tmp_path / "a.zip", square(3, 1)[:2]))
    with pytest.raises(SiteError, match="senza numero di US: L1"):
        run(chunk_in(), site_zip(tmp_path / "b.zip", [point("L1", 1, tipoPunto="limiteUS")]))
    p = square(3, 1)
    p[1]["data"], p[2]["data"] = p[2]["data"], p[1]["data"]
    assert run(chunk_in(), site_zip(tmp_path / "c.zip", p))["crossed"] == ["US 3"]


# ---------------------------------------------------------------- systems and heights
def test_a_local_chunk_takes_the_utm_zone_of_the_points(tmp_path):
    ch = chunk_in("LOCAL")
    assert run(ch, site_zip(tmp_path / "s.zip", [point("Q1", 1)]))["crs"] == ch.crs == UTM
    ch = chunk_in("LOCAL")
    ch.add_marker("mio", reference=[1, 2, 3])
    with pytest.raises(SiteError, match="coordinate locali"):
        run(ch, site_zip(tmp_path / "t.zip", [point("Q1", 1)]))


def test_heights_of_the_receiver_on_request(tmp_path):
    ch, path = chunk_in(), site_zip(tmp_path / "s.zip", [point("Q1", 1)])
    run(ch, path, heights=place.SEA)
    assert free_drawings.features(ch)[0]["xyz"][0] == pytest.approx([*tip()[:2], 15.2], abs=1e-4)
    with pytest.raises(SiteError, match="livello del mare: Q1"):
        run(ch, site_zip(path, [point("Q1", 1, quotaOrtometrica=None)]), heights=place.SEA)


def test_surveyed_points_stay_when_the_model_moves(tmp_path):
    ch = chunk_in()
    ch.transform = np.eye(4)
    run(ch, site_zip(tmp_path / "s.zip", [point("Q1", 1)]))
    where = free_drawings.features(ch)[0]["xyz"][0]
    moved = np.eye(4)
    moved[:3, 3] = [5.0, 0.0, 0.0]
    ch.transform = moved
    free_drawings.follow(ch)
    assert free_drawings.features(ch)[0]["xyz"][0][0] == pytest.approx(where[0] + 5)
    assert place.settle(ch) == 1 and free_drawings.features(ch)[0]["xyz"][0] == pytest.approx(where)
    assert place.settle(ch) == 0


def test_the_targets_georeference_a_local_model(tmp_path):
    """A model in its own units (scaled, turned) with four targets seen in the photos: placed on their RTK coordinates,
    with the heights of the same survey on it; the same site again changes nothing."""
    ch = chunk_in("LOCAL")
    corners = [(0.0, 0.0, 0.0), (0.0, 5e-5, 0.3), (4e-5, 5e-5, 0.1), (4e-5, 0.0, 0.6)]
    pts = [point(f"P{i}", i, tipoPunto="target", idTarget=str(i), latitudine=LAT + a, longitudine=LON + b,
                 quotaEllissoidica=62.0 + h) for i, (a, b, h) in enumerate(corners, 1)]
    true = np.array([tip(LAT + a, LON + b, 60.2 + h) for a, b, h in corners])
    c, s = math.cos(0.7), math.sin(0.7)
    turn = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    local = (true - true.mean(0)) @ turn / 3.7
    sensor = Sensor(1, "s", 4000, 3000, "SIMPLE_PINHOLE", [3000.0, 2000.0, 1500.0])
    ch.sensors[1] = sensor
    for k, (cx, cy) in enumerate([(-1.0, 0.0), (1.0, 0.0), (0.0, 1.0)], 1):  # photos looking down
        pose = np.array([[1.0, 0, 0, cx], [0, -1, 0, cy], [0, 0, -1, 4.0], [0, 0, 0, 1]])
        ch.cameras.append(Camera(k, f"f{k}", f"f{k}.jpg", 1, transform=pose))
    for i, x in enumerate(local, 1):
        m = ch.add_marker(f"target {i}")
        m.code = i
        for cam in ch.cameras:
            px = cam.project(sensor, x)[0][0]
            m.projections[cam.key] = Projection(float(px[0]), float(px[1]), True)
    path = site_zip(tmp_path / "s.zip", [*pts, point("Q1", 9)])
    for again in (False, True):
        site = read_site(path)
        job = place.Import(ch, site, [propose(p) for p in site.points])
        job.targets()
        assert job.fit
        ch.update_transform()
        rep = job.drawings()
        assert ch.crs == UTM and rep["points_updated"] == int(again)
        got = np.array([ch.to_world(m.position[None])[0] for m in ch.markers])
        assert got == pytest.approx(true, abs=1e-3)
        assert free_drawings.features(ch)[0]["xyz"][0] == pytest.approx(tip().tolist(), abs=1e-6)


def test_a_chunk_in_degrees_is_converted(tmp_path):
    """The photos of a drone leave the chunk in WGS 84: the marker already there goes to metres with it."""
    ch = chunk_in("EPSG:4326")
    ch.add_marker("base", reference=[LON, LAT, 60.0])
    run(ch, site_zip(tmp_path / "s.zip", [point("T1", 1)]))
    base, t1 = (m.reference.location for m in ch.markers)
    assert ch.crs == UTM and np.hypot(base[0] - t1[0], base[1] - t1[1]) < 2.0


def test_a_local_model_needs_targets_seen_in_the_photos(tmp_path):
    ch = chunk_in("LOCAL")
    ch.sensors[1] = Sensor(1, "s", 4000, 3000)
    ch.cameras.append(Camera(1, "f", "f.jpg", 1, transform=np.eye(4)))
    points = [point(f"T{i}", i, longitudine=LON + i * 1e-5) for i in (1, 2, 3)]
    with pytest.raises(SiteError, match="già visti nelle foto"):
        run(ch, site_zip(tmp_path / "s.zip", [*points, point("Q1", 9)]))
    assert ch.crs == "LOCAL" and not ch.markers

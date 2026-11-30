"""A face along a wall traced on the plan (the program's elevation of kind "path": the wall unrolled along a polyline,
its corners rounded): taken as a face, made from a trace, measured stretch by stretch against the truth of two
synthetic walls - an L whose second stretch has a batter of 3 degrees, and a bend of 135 degrees seen from inside whose
first stretch overhangs 2 degrees with a bulge of 3 cm -; the sections, the stones, the plate and the IFC wall (one
wall per stretch, the thickness given or measured between the two faces of the L)."""
from __future__ import annotations

import importlib.util

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the faces are elevations of the program")
pytest.importorskip("pyarchinit_photogrammetry.engine.wall_path", reason="a program with walls traced on the plan")

import masonry_samples as S  # noqa: E402
from ppg_masonry import faces, outputs, path, shape, stones, walls  # noqa: E402

Z0 = S.WORLD[2]
W = S.WORLD[:2]
HAS_IFC = importlib.util.find_spec("ifcopenshell") is not None
LA, LB, BATTER = 4.0, 3.0, -3.0  # the L: 4 m then 3 m to the left, the second stretch battered 3 degrees
BEND_A, BEND_B, OVERHANG = 5.0, 3.0, 2.0  # the bend: 5 m then 3 m, 45 degrees to the right, the first overhanging
BULGE = (0, 2.5, 1.5, 0.03, 0.45)  # on the first stretch of the bend: 3 cm at 2.5 m along it, 1.5 m up
THICK = 0.6


def _l_mesh(inner: bool = False):
    v, f, truth = S.bent_wall(W, (1.0, 0.0), (LA, LB), 90.0, leans=(0.0, BATTER))
    if not inner:
        return (v, f), truth
    # the inner face of the L, THICK behind the outer one, plumb: traced from the end of B back to the start of A
    vi, fi, ti = S.bent_wall(W + [LA - THICK, LB], (0.0, -1.0), (LB - THICK, LA - THICK), -90.0)
    return (np.vstack([v, vi]), np.vstack([f, fi + len(v)])), (truth, ti)


def _l_face(tmp_path, adopt=True):
    mesh, truth = _l_mesh()
    doc, ch = S.project(tmp_path, mesh)
    w = walls.new_wall(ch, "Muro a L")
    entry = S.path_elevation(ch, truth["trace"])
    if adopt:
        walls.adopt_face(ch, w["id"], entry["id"])
    return doc, ch, w, entry, truth


def _bend_face(tmp_path):
    v, f, truth = S.bent_wall(W, (1.0, 0.0), (BEND_A, BEND_B), -45.0, leans=(OVERHANG, 0.0), bulge=BULGE)
    doc, ch = S.project(tmp_path, (v, f))
    w = walls.new_wall(ch, "Muro piegato")
    entry = S.path_elevation(ch, truth["trace"])
    walls.adopt_face(ch, w["id"], entry["id"])
    return doc, ch, w, entry, truth


def test_a_path_elevation_is_a_face(tmp_path):
    doc, ch, w, entry, _truth = _l_face(tmp_path, adopt=False)
    assert entry["frame"]["kind"] == "path"
    assert [e["id"] for e in walls.free_elevations(ch)] == [entry["id"]]
    walls.adopt_face(ch, w["id"], entry["id"])
    info = walls.face_info(ch, entry["id"])
    assert info["surface"] == "path" and info["v_is_height"]
    from ppg_masonry.texts import surface_title

    assert surface_title("path") == "muro tracciato in pianta"


def test_a_face_made_from_a_trace(tmp_path):
    mesh, truth = _l_mesh()
    doc, ch = S.project(tmp_path, mesh)
    w = walls.new_wall(ch, "Muro a L")
    dry = faces.path_face(ch, w["id"], truth["trace"], side="right", resolution=0.02, snap=False, dry_run=True)
    assert dry["corners"] == 1 and abs(dry["length"] - 6.78) < 0.05 and dry["resolution"] == 0.02
    entry = faces.path_face(ch, w["id"], truth["trace"], side="right", resolution=0.02, snap=False)
    assert entry["frame"]["kind"] == "path" and entry["id"] in walls.need(ch, w["id"])["faces"]
    assert entry["name"] == "Muro a L - faccia 1"
    with pytest.raises(walls.NotReady, match="due punti"):
        faces.path_face(ch, w["id"], truth["trace"][:1], side="right")


def test_the_stretches_of_a_path(tmp_path):
    doc, ch, w, entry, truth = _l_face(tmp_path)
    frame = shape._frame(entry)
    runs = path.runs(frame)
    assert len(runs) == 2
    a, b = runs
    assert a["u0"] == -np.inf and b["u1"] == np.inf and abs(a["u1"] - b["u0"]) < 1e-12
    corner = frame.corners()[0]["u"]
    assert abs(a["u1"] - corner) < 1e-9  # the stretches part at the middle of the corner's arc
    assert np.allclose(a["normal"], [0.0, -1.0, 0.0]) and np.allclose(b["normal"], [1.0, 0.0, 0.0])
    assert np.allclose(a["along"], [1.0, 0.0, 0.0]) and np.allclose(b["along"], [0.0, 1.0, 0.0])
    # the plane of each stretch: the trace's straight line, the corner where the trace has it
    pa, pb = path.run_plane(a), path.run_plane(b)
    assert np.allclose(pa.point(0.0, Z0, 0.0)[:2], truth["trace"][0], atol=1e-6)
    assert np.allclose(pb.point(0.0, Z0, 0.0)[:2], truth["trace"][1], atol=1e-6)
    # (u, v) of the path in each stretch's plane: the length along the trace with its sharp corner
    us = np.array([1.0, a["u1"], b["su0"], b["su0"] + 1.0])
    t = path.trace_length(frame, us)
    cut = frame.corners()[0]["radius"]  # a corner of 90 degrees: the arc takes its radius of each stretch
    assert abs(t[0] - 1.0) < 1e-3 and abs(t[1] - LA) < 1e-9 and abs(t[2] - (LA + cut)) < 1e-9
    assert abs(t[3] - t[2] - 1.0) < 0.02  # on the straight part, u is the length on the face
    assert np.allclose(path.trace_u(frame, t), us, atol=1e-9)
    # on the straight part of a stretch the plane and the path give the same world point
    for run, u in ((a, 2.0), (b, b["u0"] + 1.5)):
        plane = path.run_plane(run)
        p_path = frame.point(np.array([u]), np.array([Z0 + 1.0]), np.array([0.07]))[0]
        p_plane = plane.point(np.array([path.trace_length(frame, u) - run["t0"]]), np.array([Z0 + 1.0]),
                              np.array([0.07]))
        assert np.allclose(p_path, p_plane.reshape(3), atol=1e-6)


def test_shape_of_an_l_wall_stretch_by_stretch(tmp_path):
    doc, ch, w, entry, truth = _l_face(tmp_path)
    r = shape.face_shape(ch, w["id"], entry["id"])
    assert r["surface"] == "path" and r["lean_reliable"] and len(r["segments"]) == 2
    a, b = r["segments"]
    assert a["lean_deg"] < 0.1 and abs(a["facing_azimuth"] - 180.0) < 0.1
    assert abs(b["lean_deg"] - 3.0) < 0.1 and b["lean_toward"] == "in" and abs(b["facing_azimuth"] - 90.0) < 0.1
    assert abs(b["lean_cm_per_m"] - 100 * np.tan(np.radians(3.0))) < 0.2
    assert abs(b["lean_azimuth"] - 270.0) < 1.0  # the top goes back, away from the viewer on +x
    assert abs(a["length"] - LA) < 1e-6 and abs(b["length"] - LB) < 0.01
    (c,) = r["corners"]
    assert abs(c["traced_deg"] - 90.0) < 1e-6 and abs(c["measured_deg"] - 90.0) < 0.1
    # the bulge: the distance from the plane of each stretch, nothing but the flat faces here
    values, u, v, tags = _raster(walls.face_folder(ch, w["id"], entry["id"]) / "bulge.tif")
    ok = np.isfinite(values)
    assert ok.mean() > 0.9 and tags["surface"] == "path"
    assert np.percentile(np.abs(values[ok]), 99) < 0.1, np.percentile(np.abs(values[ok]), 99)  # 1 mm
    text = shape.summary_text(r)
    assert "Tratto 1" in text and "Tratto 2" in text and "a piombo" in text
    assert "fuori piombo all'indietro 3,0°" in text and "angolo misurato 90,0°" in text
    summary = shape.json.loads((walls.wall_folder(ch, w["id"]) / "wall.json").read_text())
    assert summary["faces"][0]["surface"] == "path" and len(summary["faces"][0]["shape"]["segments"]) == 2


def test_shape_of_a_bend_seen_from_inside(tmp_path):
    doc, ch, w, entry, truth = _bend_face(tmp_path)
    r = shape.face_shape(ch, w["id"], entry["id"])
    a, b = r["segments"]
    assert abs(a["lean_deg"] - OVERHANG) < 0.1 and a["lean_toward"] == "out"
    assert b["lean_deg"] < 0.1
    (c,) = r["corners"]
    assert abs(c["traced_deg"] + 45.0) < 1e-6 and abs(c["measured_deg"] + 45.0) < 0.1
    values, u, v, _tags = _raster(walls.face_folder(ch, w["id"], entry["id"]) / "bulge.tif")
    frame = shape._frame(entry)
    t = path.trace_length(frame, u)  # metres along the trace from its start: on the first stretch, its own u
    corner = frame.corners()[0]["u"]
    away = np.isfinite(values) & (u < corner - 0.6)  # the first stretch, away from the corner
    size, sigma = BULGE[3], BULGE[4]
    truth_cm = 100 * size * np.exp(-((t - BULGE[1]) ** 2 + (v - Z0 - BULGE[2]) ** 2) / (2 * sigma ** 2)) \
        * np.cos(np.radians(OVERHANG))
    err = np.abs(values - truth_cm)[away]
    assert err.max() < 0.1, (err.max(), np.percentile(err, 99))  # within 1 mm
    assert abs(np.nanmax(values[away]) - 100 * size * np.cos(np.radians(OVERHANG))) < 0.1


def test_sections_of_a_path_face(tmp_path):
    doc, ch, w, entry, truth = _l_face(tmp_path)
    frame = shape._frame(entry)
    runs = path.runs(frame)
    station_b = runs[1]["u0"] + 1.5  # on the battered stretch
    station_a = 2.0
    r = shape.sections(ch, w["id"], entry["id"], heights=[Z0 + 0.5, Z0 + 2.5], stations=[station_a, station_b])
    assert all(n > 0 for n in r["lines"])
    by_u = {round(st["u"], 3): {round(o["height"] - Z0, 1): o["offset"] for o in st["offsets"]}
            for st in r["stations"]}
    assert abs(by_u[round(station_a, 3)][2.5]) < 0.003
    assert abs(by_u[round(station_b, 3)][2.5] + 2.0 * np.tan(np.radians(3.0))) < 0.003


def test_stones_on_a_path_face_are_measured_in_u_v(tmp_path):
    doc, ch, w, entry, _truth = _l_face(tmp_path)
    polys, truths = S.stone_pattern(Z0 + 0.2)
    S.put_drawings(ch, entry["id"], polys)
    r = stones.measure_face(ch, w["id"], entry["id"])
    assert r["stones"] == len(polys)
    for row, (width, height, _centre) in zip(r["rows"], truths):
        assert abs(row["width"] - width) < 0.001 and abs(row["height"] - height) < 0.001
    assert r["courses"] == S.COURSES


def test_the_plate_of_a_path_face(tmp_path):
    doc, ch, w, entry, _truth = _l_face(tmp_path)
    shape.face_shape(ch, w["id"], entry["id"])
    shape.sections(ch, w["id"], entry["id"], heights=[Z0 + 0.5, Z0 + 1.5])
    lines = outputs.measures_lines(outputs._context(ch, w["id"], entry["id"]))
    assert any("Tratto 2" in line and "3,0°" in line for line in lines), lines
    out = outputs.plate(ch, w["id"], entry["id"])
    assert out["svg"].exists() and "Tratto 1" in out["svg"].read_text(encoding="utf-8")


def test_the_axis_of_a_tower_is_refused_on_a_path_face(tmp_path):
    doc, ch, w, entry, _truth = _l_face(tmp_path)
    with pytest.raises(walls.NotReady, match="un muro tracciato in pianta non ha un asse"):
        shape.tower_axis(ch, w["id"])  # no heights given: the face cannot give them
    try:  # heights given: tried as before, on the slices of the model at those heights
        shape.tower_axis(ch, w["id"], heights=[Z0 + 0.5, Z0 + 1.5, Z0 + 2.5])
    except walls.NotReady as exc:
        assert "muro tracciato" not in str(exc)


@pytest.mark.skipif(not HAS_IFC, reason="the program's bim extra (ifcopenshell)")
def test_ifc_of_a_path_face_one_wall_per_stretch(tmp_path):
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.element
    import ifcopenshell.validate

    from ppg_masonry import ifc

    doc, ch, w, entry, truth = _l_face(tmp_path)
    shape.face_shape(ch, w["id"], entry["id"])
    with pytest.raises(walls.NotReady, match="tratto 1"):
        ifc.export_wall(ch, w["id"], tmp_path / "w.ifc")
    r = ifc.export_wall(ch, w["id"], tmp_path / "w.ifc", thickness=THICK)
    assert r["walls"] == 2
    model = ifcopenshell.open(r["path"])
    logger = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(model, logger)
    assert not logger.statements, logger.statements[:3]
    found = sorted(model.by_type("IfcWall"), key=lambda e: e.Name)
    assert [e.Name for e in found] == ["Muro a L - Muro tracciato - tratto 1", "Muro a L - Muro tracciato - tratto 2"]
    assert len({e.GlobalId for e in found}) == 2
    assert found[0].GlobalId == ifc.stable_global_id(ch.key, w["id"], entry["id"], "tratto", 1)
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    mc = model.by_type("IfcMapConversion")[0]
    origin = np.array([mc.Eastings, mc.Northings, mc.OrthogonalHeight])
    for wall, n, length in zip(found, truth["normals"], (LA, LB)):
        verts = np.asarray(ifcopenshell.geom.create_shape(settings, wall).geometry.verts).reshape(-1, 3) + origin
        along = np.array([-n[1], n[0]])  # the stretch's direction on the plan
        extent = (verts[:, :2] - truth["trace"][0]) @ along
        across = (verts[:, :2] - truth["trace"][0]) @ n
        assert abs(np.ptp(extent) - length) < 0.02, np.ptp(extent)  # the stretch from its end to the corner
        assert np.ptp(across) > THICK - 0.01
    pset = ifcopenshell.util.element.get_psets(found[1])["Pset_PyArchInit_Masonry"]
    assert abs(pset["StrapiomboGradi"] - 3.0) < 0.1 and pset["Tratto"] == 2
    joins = model.by_type("IfcRelConnectsPathElements")
    assert len(joins) == 1 and joins[0].RelatingElement == found[0] and joins[0].RelatedElement == found[1]


@pytest.mark.skipif(not HAS_IFC, reason="the program's bim extra (ifcopenshell)")
def test_ifc_thickness_between_the_two_faces_of_an_l(tmp_path):
    from ppg_masonry import ifc

    mesh, (outer, inner) = _l_mesh(inner=True)
    doc, ch = S.project(tmp_path, mesh)
    w = walls.new_wall(ch, "Muro a L")
    a = S.path_elevation(ch, outer["trace"], name="Esterno")
    b = S.path_elevation(ch, inner["trace"], name="Interno")
    for e in (a, b):
        walls.adopt_face(ch, w["id"], e["id"])
    r = ifc.export_wall(ch, w["id"], tmp_path / "w.ifc")
    assert r["walls"] == 2
    solids = ifc.wall_solids(ch, w["id"])
    assert [s["other"]["name"] for s in solids] == ["Interno - tratto 2", "Interno - tratto 1"]
    assert abs(solids[0]["thickness"] - THICK) < 0.001  # the plumb stretch: 60 cm
    # the battered stretch: 60 cm at the foot, less by the batter at the height of its outline's centre
    centre_h = solids[1]["outline"].centroid.y - Z0
    expected = THICK - centre_h * np.tan(np.radians(3.0))
    shape.face_shape(ch, w["id"], a["id"])
    shape.face_shape(ch, w["id"], b["id"])
    solids = ifc.wall_solids(ch, w["id"])
    assert abs(solids[1]["thickness"] - expected) < 0.001, (solids[1]["thickness"], expected)
    assert "misurato fra le facce" in solids[0]["source"]


def _raster(p):
    import rasterio

    with rasterio.open(p) as src:
        values = src.read(1)
        tr = src.transform
        tags = src.tags()
    rows, cols = np.indices(values.shape)
    return values, tr.c + (cols + 0.5) * tr.a, tr.f + (rows + 0.5) * tr.e, tags


def test_stones_of_a_path_face_in_3d_follow_the_trace(tmp_path):
    from shapely.geometry import box

    doc, ch, w, entry, truth = _l_face(tmp_path)
    frame = shape._frame(entry)
    corner = frame.corners()[0]["u"]
    S.put_drawings(ch, entry["id"], [box(corner - 0.3, Z0 + 0.5, corner + 0.3, Z0 + 0.8)])  # a stone round the corner
    stones.measure_face(ch, w["id"], entry["id"])
    paths = stones.export_face(ch, w["id"], entry["id"], tmp_path / "out")
    from pyarchinit_photogrammetry.io import gpkg

    ((poly, _values),) = gpkg.read_table(paths["gpkg_world"], "pietre_misure")
    xyz = np.asarray(poly.exterior.coords)
    uvd = frame.coords(xyz)
    assert len(xyz) > 20 and np.abs(uvd[:, 2]).max() < 1e-6  # every vertex on the line of the frame, round its arc


def test_a_face_along_a_trace_from_the_command_line(tmp_path, capsys):
    from ppg_masonry import MasonryPlugin

    mesh, truth = _l_mesh()
    doc, ch = S.project(tmp_path, mesh)
    trace = ",".join(f"{x},{y}" for x, y in truth["trace"])
    code = MasonryPlugin().command("face", str(doc.path), "Muro a L", "--trace", trace, "--side", "right",
                                   "--no-snap", "--resolution", "0.03")
    assert code == 0, capsys.readouterr().out
    import pyarchinit_photogrammetry as ppg

    ch = ppg.Document.open(doc.path).chunk
    (w,) = walls.walls(ch)
    assert walls.face_info(ch, w["faces"][0])["surface"] == "path"
    code = MasonryPlugin().command("shape", str(doc.path), "Muro a L")
    out = capsys.readouterr().out
    assert code == 0 and "Tratto 2: fuori piombo all'indietro 3,0°" in out, out


def test_a_face_along_a_trace_in_the_window(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from ppg_masonry import MasonryPlugin
    from pyarchinit_photogrammetry.app import app
    from pyarchinit_photogrammetry.plugins import Context

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    QApplication.instance() or QApplication([])
    from pyarchinit_photogrammetry.gui import main_window as mwmod

    mesh, truth = _l_mesh()
    doc, ch = S.project(tmp_path, mesh)
    app.document = doc
    w = mwmod.MainWindow(doc, autoconnect=False, check_updates=False)
    w.runner.show_dialog = False
    errors = []
    monkeypatch.setattr(w, "_error", lambda summary, details="", logged=True: errors.append(f"{summary}\n{details}"))
    plugin = MasonryPlugin()
    try:
        plugin.activate(Context("masonry", tmp_path / "plugin", window=w))
        monkeypatch.setattr(plugin, "_message", lambda kind, text: errors.append(f"{kind}: {text}"))
        monkeypatch.setattr(plugin.context, "request_line", lambda done, hint="": done(truth["trace"]))
        asked = []

        def answer(title, fields, intro=""):
            asked.append((title, intro))
            values = {f.name: f.default for f in fields if f.kind != "heading"}
            values.update(resolution=0.03, side="right", snap=False)
            assert values["front"] == values["back"] == faces.PATH_BAND
            return values

        monkeypatch.setattr(plugin, "_ask", answer)
        plugin._requested("path")
        w.runner.wait()
        assert not errors, errors
        assert asked[0][0] == "Faccia lungo un muro tracciato" and "1 angoli" in asked[0][1]
        (rec,) = walls.walls(ch)
        entry = walls.elevation(ch, rec["faces"][0])
        assert entry["frame"]["kind"] == "path" and entry["resolution"] == 0.03
        plugin._requested("shape")
        w.runner.wait()
        assert not errors, errors
        assert "Tratto 2: fuori piombo all'indietro 3,0°" in plugin.pane.summary.toPlainText()
        plugin.deactivate()
        plugin.context.release()
    finally:
        w.setWindowModified(False)
        w.close()


def test_two_surveys_of_a_path_face(tmp_path):
    doc, ch, w, entry, truth = _l_face(tmp_path)
    v, f, _t = S.bent_wall(W + truth["normals"][0] * 0.02, (1.0, 0.0), (LA, LB), 90.0,
                           leans=(0.0, BATTER))
    other = S.add_chunk(doc, "Muro a L 2027", (v, f))
    r = shape.compare_surveys(ch, w["id"], entry["id"], other)
    # the second survey 2 cm towards the viewer of the first stretch (-y); the second stretch is where it was
    values, u, _v, _tags = _raster(walls.face_folder(ch, w["id"], entry["id"]) / r["raster"].split("/")[-1])
    first = np.isfinite(values) & (u < path.runs(shape._frame(entry))[0]["su1"] - 0.3)
    assert abs(np.median(values[first]) - 2.0) < 0.1 and r["coverage"] > 0.9


def _two_faced_l(tmp_path):
    mesh, (outer, inner) = _l_mesh(inner=True)
    doc, ch = S.project(tmp_path, mesh)
    w = walls.new_wall(ch, "Muro a L")
    a = S.path_elevation(ch, outer["trace"], name="Esterno")
    b = S.path_elevation(ch, inner["trace"], name="Interno")
    for e in (a, b):
        walls.adopt_face(ch, w["id"], e["id"])
    return doc, ch, w, a, b, outer, inner


def test_sections_and_plate_of_a_path_face_with_the_other_face_behind(tmp_path):
    """The band of the sections stays within the frame round the corner: past it the frame has no (u, d) and the
    other face of the wall, 60 cm behind, would bring rows of NaN into the drawing."""
    doc, ch, w, a, _b, _outer, _inner = _two_faced_l(tmp_path)
    shape.face_shape(ch, w["id"], a["id"])
    r = shape.sections(ch, w["id"], a["id"], heights=[Z0 + 0.5, Z0 + 2.5])
    svg = (ch.data_dir / r["svg"]).read_text()
    assert "nan" not in svg.lower() and all(n > 0 for n in r["lines"])
    out = outputs.plate(ch, w["id"], a["id"])
    assert out["svg"].exists() and "nan" not in out["svg"].read_text(encoding="utf-8").lower()


@pytest.mark.skipif(not HAS_IFC, reason="the program's bim extra (ifcopenshell)")
def test_the_other_face_of_a_slab_overlaps_it_and_is_the_nearest(tmp_path, monkeypatch):
    """A stepped wall: the faces looking the other way are a stretch further on (no overlap along the wall), a face
    2 m behind and the true back face 60 cm behind. Where the model cannot say what lies between (``_solid_between``
    None) the first one that looks the other way was taken; now the nearest that overlaps along the wall."""
    from ppg_masonry import ifc

    parts = [S.wall(lean=False, bulge=False),
             S.wall(base=S.WORLD + [8.0, 1.0, 0.0], lean=False, bulge=False),  # further on: no overlap
             S.wall(base=S.WORLD + [0.0, 2.0, 0.0], lean=False, bulge=False),  # overlapping, 2 m behind
             S.wall(base=S.WORLD + [0.0, 0.6, 0.0], lean=False, bulge=False)]  # the back face, 60 cm behind
    offsets = np.cumsum([0] + [len(v) for v, _f in parts[:-1]])
    mesh = (np.vstack([v for v, _f in parts]), np.vstack([f + o for (_v, f), o in zip(parts, offsets)]))
    doc, ch = S.project(tmp_path, mesh)
    w = walls.new_wall(ch, "Muro a gradoni")
    kw = {"resolution": 0.05, "back": 0.2, "front": 0.2}
    front = faces.plane_face(ch, w["id"], W, W + [6.0, 0.0], side=W + [3, -5], name="Fronte", **kw)
    for name, x, y in (("Gradone", 8.0, 1.0), ("Lontana", 0.0, 2.0), ("Retro", 0.0, 0.6)):
        faces.plane_face(ch, w["id"], W + [x, y], W + [x + 6.0, y], side=W + [x + 3, y + 5], name=name, **kw)
    monkeypatch.setattr(ifc, "_solid_between", lambda *a, **k: None)  # the model says nothing
    solids = ifc.wall_solids(ch, w["id"], thickness=0.5)
    first = next(s for s in solids if s["entry"]["id"] == front["id"])
    assert first["other"]["name"] == "Retro" and abs(first["thickness"] - 0.6) < 0.001


@pytest.mark.skipif(not HAS_IFC, reason="the program's bim extra (ifcopenshell)")
def test_ifc_joints_of_both_faces_and_relations_written_once(tmp_path):
    import ifcopenshell

    from ppg_masonry import ifc
    from shapely.geometry import box

    doc, ch, w, a, b, _outer, _inner = _two_faced_l(tmp_path)
    frame = shape._frame(a)
    corner = frame.corners()[0]["u"]
    # two USM across the corner of the outer face, one on top of the other, the relation accepted
    S.put_drawings(ch, a["id"], units={"10": box(corner - 1.0, Z0, corner + 1.0, Z0 + 1.0),
                                       "11": box(corner - 1.0, Z0 + 1.0, corner + 1.0, Z0 + 2.0)})
    rel = {"unit": "USM 11", "other": "USM 10", "relation": "Si appoggia a"}
    walls.set_result(ch, w["id"], a["id"], "usm", {"accepted_full": [rel]})
    r = ifc.export_wall(ch, w["id"], tmp_path / "w.ifc")
    model = ifcopenshell.open(r["path"])
    rels = model.by_type("IfcRelConnectsElements", include_subtypes=False)
    assert r["relations"] == 1 and len(rels) == 1  # once, not once per stretch
    again = ifcopenshell.open(ifc.export_wall(ch, w["id"], tmp_path / "w2.ifc")["path"])
    assert again.by_type("IfcRelConnectsElements", include_subtypes=False)[0].GlobalId == rels[0].GlobalId  # stable
    joins = model.by_type("IfcRelConnectsPathElements")
    assert len(joins) == 1  # the two slabs meet once, whichever face holds the stretches
    names = sorted(p.Name for p in model.by_type("IfcBuildingElementPart"))
    assert names == ["USM 10", "USM 10", "USM 11", "USM 11"]  # each USM in both stretches

"""The net area of a wall on faces whose areas are known: a flat wall 6 x 3 m with and without its top, a round tower,
openings drawn on the face and openings of the Architecture plugin written by hand as that plugin keeps them."""
from __future__ import annotations

import csv
import json

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the plugin side needs the program")

import masonry_samples as S  # noqa: E402
from ppg_masonry import areas, faces, stones, walls  # noqa: E402
from shapely.geometry import box  # noqa: E402

X0, Y0, Z0 = S.WORLD
L, H = S.WALL_LENGTH, S.WALL_HEIGHT
RES = 0.02


def flat_wall(cut=None):
    """The flat upright wall; ``cut(u, h)`` true where it has no surface."""
    v, f = S.wall(lean=False, bulge=False)
    if cut is not None:
        c = v[f].mean(axis=1) - S.WORLD
        f = f[~cut(c[:, 0], c[:, 2])]
    return v, f


def scene(tmp_path, mesh=None):
    doc, ch = S.project(tmp_path, flat_wall() if mesh is None else mesh)
    w = walls.new_wall(ch, "Muro nord")
    e = faces.plane_face(ch, w["id"], (X0, Y0), (X0 + L, Y0), side=(X0 + 3, Y0 - 5), resolution=RES, name="Faccia sud")
    return doc, ch, w["id"], e["id"]


def rect(u0, h0, u1, h1):
    return box(u0, Z0 + h0, u1, Z0 + h1)


def architecture(ch, *items, origin=None):
    """Openings as the Architecture plugin keeps them: ``(name, u0, h0, u1, h1, more)`` on the wall 0.5 m thick, whose
    outer face is the one of the tests; the inner outline 10 cm wider on each side (splayed reveals)."""
    o = np.floor(S.WORLD) if origin is None else np.asarray(origin, float)
    out = []
    for name, u0, h0, u1, h1, more in items:
        more = dict(more)
        y = more.pop("y", 0.0)
        a, b = (np.array([X0 + u, Y0 + y]) - o[:2] for u in (u0, u1))
        ia, ib = a + [-0.1, 0.5], b + [0.1, 0.5]
        lines = {"left": [a.tolist(), (ia - a).tolist()], "right": [b.tolist(), (ib - b).tolist()],
                 "outer": [a.tolist(), [1.0, 0.0]], "inner": [ia.tolist(), [1.0, 0.0]]}
        g = {"lines": lines, "bottom": Z0 + h0 - o[2], "top": Z0 + h1 - o[2], "void": more.pop("void", None)}
        out.append({"id": name.lower(), "name": name, "kind": "opening", "geometry": g, **more})
    ch.meta["architecture"] = {"origin": o.tolist(), "elements": out,
                               "frame": {"transform": np.asarray(ch.transform).tolist(), "crs": ch.crs}}


def test_a_rectangle_with_two_openings(tmp_path):
    doc, ch, wid, eid = scene(tmp_path)
    before = doc.path.read_bytes()
    r = areas.face_area(ch, wid)
    assert r["gross"] == pytest.approx(18.0, abs=0.02) and r["net"] == r["gross"] and r["openings"] == []
    assert r["gross_kind"] == "model" and not r["warnings"]
    areas.add_opening(ch, wid, eid, rect(1.0, 1.0, 2.0, 2.2), "Finestra")
    door = areas.add_opening(ch, wid, eid, [(4, Z0), (5, Z0), (5, Z0 + 2.1), (4, Z0 + 2.1)])
    assert door["name"] == "Apertura 1"
    r = areas.face_area(ch, wid, eid)
    assert [o["subtracted"] for o in r["openings"]] == pytest.approx([1.2, 2.1], abs=1e-6)
    assert r["gross"] == pytest.approx(18.0, abs=0.02) and r["gross"] - r["net"] == pytest.approx(3.3, abs=1e-6)
    assert [o["note"] for o in r["openings"]] == ["", ""]
    assert areas.remove_opening(ch, wid, eid, "Finestra") and not areas.remove_opening(ch, wid, eid, "Finestra")
    assert [o["id"] for o in areas.drawn_openings(ch, wid, eid)] == [door["id"]]
    assert doc.path.read_bytes() == before


def test_outside_and_overlapping(tmp_path):
    _doc, ch, wid, eid = scene(tmp_path)
    areas.add_opening(ch, wid, eid, rect(5.5, 1.0, 6.5, 2.0), "Sul bordo")  # half of it beyond the end
    areas.add_opening(ch, wid, eid, rect(1.0, 1.0, 2.0, 2.0), "A")
    areas.add_opening(ch, wid, eid, rect(1.5, 1.0, 2.5, 2.0), "B")  # half of it over A
    areas.add_opening(ch, wid, eid, rect(8.0, 1.0, 9.0, 2.0), "Lontana")
    r = areas.face_area(ch, wid, eid)
    edge, a, b, far = r["openings"]
    assert edge["area"] == pytest.approx(1.0) and edge["subtracted"] == pytest.approx(0.5, abs=1e-6)
    assert "in parte fuori" in edge["note"]
    assert a["subtracted"] == pytest.approx(1.0) and b["inside"] == pytest.approx(1.0)
    assert b["subtracted"] == pytest.approx(0.5) and "già contata" in b["note"]
    assert far["subtracted"] == 0 and "non sottratta" in far["note"]
    assert r["gross"] == pytest.approx(18.0, abs=0.02) and r["subtracted"] == pytest.approx(2.0, abs=1e-6)
    with pytest.raises(walls.NotReady, match="non racchiude"):
        areas.add_opening(ch, wid, eid, [(0, 0), (1, 1)])


def test_a_ruined_top(tmp_path):
    """The top slopes from 3 m to 1.5 m: gross 13.5 m2, not the 18 of the rectangle; a window in the part that fell is
    not subtracted, a void inside the wall belongs to the gross, as does a door with no model down to the ground."""
    def cut(u, h):
        return (h > 3.0 - u * 0.25) | ((u > 1) & (u < 2) & (h > 1) & (h < 2)) | ((u > 3) & (u < 4) & (h < 1.5))

    _doc, ch, wid, eid = scene(tmp_path, flat_wall(cut))
    r = areas.face_area(ch, wid, eid)
    assert r["gross"] == pytest.approx(13.5 - 1.5, abs=0.06)  # nobody said that the void on the ground is a door
    areas.add_opening(ch, wid, eid, rect(3, 0, 4, 1.5), "Porta")
    areas.add_opening(ch, wid, eid, rect(1, 1, 2, 2), "Finestra")
    areas.add_opening(ch, wid, eid, rect(5, 2.2, 5.5, 2.9), "Caduta")
    r = areas.face_area(ch, wid, eid)
    assert r["gross"] == pytest.approx(13.5, abs=0.06)
    assert [o["subtracted"] for o in r["openings"]] == pytest.approx([1.5, 1.0, 0.0], abs=0.01)
    assert r["net"] == pytest.approx(11.0, abs=0.06)
    # the wall as it was, drawn by the user: the gross is what was drawn, and the fallen window counts
    stones.set_region(ch, wid, eid, rect(0, 0, 6, 3))
    r = areas.face_area(ch, wid, eid)
    assert r["gross_kind"] == "drawn" and r["gross"] == pytest.approx(18.0)
    assert r["net"] == pytest.approx(18.0 - 1.5 - 1.0 - 0.35)


def test_a_breach_and_an_area_with_a_hole(tmp_path):
    _doc, ch, wid, eid = scene(tmp_path, flat_wall(lambda u, h: (u > 2) & (u < 3)))
    r = areas.face_area(ch, wid, eid)
    assert r["gross"] == pytest.approx(15.0, abs=0.06) and "non hanno modello" in r["warnings"][0]
    stones.set_region(ch, wid, eid, rect(0, 0, 6, 3).difference(rect(4, 1, 5, 2)))
    areas.add_opening(ch, wid, eid, rect(4, 1, 5, 2.5), "La stessa, più alta")
    r = areas.face_area(ch, wid, eid)
    assert [o["source"] for o in r["openings"]] == ["hole", "drawn"]
    assert r["gross"] == pytest.approx(18.0) and r["net"] == pytest.approx(18.0 - 1.5)


def test_openings_of_the_architecture_plugin(tmp_path):
    """Read from the project without that plugin: on their wall only, with the width at the face, the arch above."""
    _doc, ch, wid, eid = scene(tmp_path)
    o = np.floor(S.WORLD)
    # a round arch of radius 0.5 m on a door 1 m wide: its void in its own frame (x along the wall, y up)
    placement = np.eye(4)
    placement[:3, 0], placement[:3, 1], placement[:3, 2] = [1, 0, 0], [0, 0, 1], [0, -1, 0]
    placement[:3, 3] = S.WORLD + [2.5, 0.5, 1.8] - o
    void = {"outline": {"points": [[0.5, 0], [0, 0.5], [-0.5, 0], [-0.5, -0.001], [0.5, -0.001]],
                        "segments": [["A", 0, 1, 2], ["L", 2, 3], ["L", 3, 4], ["L", 4, 0]]},
            "placement": placement.tolist(), "depth": 0.5}
    architecture(ch, ("Finestra", 0.5, 1.0, 1.3, 2.0, {}), ("Porta", 2.0, 0.0, 3.0, 1.8, {"void": void}),
                 ("Altro muro", 4.0, 1.0, 5.0, 2.0, {"y": 3.0}))
    r = areas.face_area(ch, wid, eid)
    assert [x["name"] for x in r["openings"]] == ["Finestra", "Porta"]
    arch = np.pi * 0.25 / 2
    assert [x["subtracted"] for x in r["openings"]] == pytest.approx([0.8, 1.8 + arch], abs=1e-4)
    assert r["net"] == pytest.approx(18.0 - 2.6 - arch, abs=0.02)
    areas.add_opening(ch, wid, eid, rect(0.5, 1.0, 1.3, 2.0), "La finestra, disegnata")  # both: counted once
    assert areas.face_area(ch, wid, eid)["net"] == pytest.approx(r["net"], abs=1e-6)
    # seen from inside, the same opening has the width of the inner face
    back = faces.plane_face(ch, wid, (X0, Y0 + 0.5), (X0 + L, Y0 + 0.5), side=(X0 + 3, Y0 + 5), resolution=0.05,
                            front=0.1, back=0.6)
    inner = areas.face_area(ch, wid, back["id"])["openings"][0]
    assert inner["name"] == "Finestra" and inner["subtracted"] == pytest.approx(1.0, abs=1e-4)
    # its solid waits for a rebuild: subtracted, and said
    ch.meta["architecture"]["elements"][0]["stale"] = True
    assert "da ricostruire" in next(x for x in areas.face_area(ch, wid, eid)["openings"]
                                    if x["name"] == "Finestra")["note"]
    # another stretch of the wall that ends where the door begins: the door is not one of its openings
    side = faces.plane_face(ch, wid, (X0, Y0), (X0 + 2.0, Y0), side=(X0 + 3, Y0 - 5), resolution=0.05)
    assert [x["name"] for x in areas.face_area(ch, wid, side["id"])["openings"]] == ["Finestra"]
    # made before the chunk moved: its place is not known any more, never a silent omission
    ch.meta["architecture"]["frame"]["transform"][0][3] += 1.0
    r = areas.face_area(ch, wid, eid)
    assert [x["source"] for x in r["openings"]] == ["drawn"]
    assert "non sottratte" in r["warnings"][0] and "Porta" in r["warnings"][0]


def test_a_round_tower_unrolled(tmp_path):
    """The gross area is the development of the cylinder; an opening on the seam is subtracted once."""
    def tube(s, q):
        return S.WORLD + np.column_stack([3 * np.cos(s * 2 * np.pi), 3 * np.sin(s * 2 * np.pi), 4 * q])

    v, f = S._grid(tube, 1441, 9)
    _doc, ch = S.project(tmp_path, (v, f))
    w = walls.new_wall(ch, "Torre", "tower")
    e = faces.cylinder_face(ch, w["id"], height=Z0 + 2.0, resolution=0.03)
    r = areas.face_area(ch, w["id"], e["id"])
    assert r["gross"] == pytest.approx(2 * np.pi * 3.0 * 4.0, rel=0.004)  # half a cell in height at most
    o = np.floor(S.WORLD)
    for sign in (-1, 1):  # at the two ends of the diameter along x: the seam is on one of them
        x = X0 + sign * 3.0 - o[0]
        lines = {"left": [[x, Y0 - 0.5 - o[1]], [1, 0]], "right": [[x, Y0 + 0.5 - o[1]], [1, 0]],
                 "outer": [[x, Y0 - o[1]], [0, 1]], "inner": [[x - sign * 0.6, Y0 - o[1]], [0, 1]]}
        ch.meta["architecture"] = {"origin": o.tolist(), "elements": [
            {"id": "f", "name": "Finestra", "kind": "opening",
             "geometry": {"lines": lines, "bottom": Z0 + 1 - o[2], "top": Z0 + 2 - o[2], "void": None}}]}
        got = areas.face_area(ch, w["id"], e["id"])["openings"]
        # at the seam the face ends at the last vertices of the mesh: up to one of its edges (1.3 cm) and a cell short
        assert len(got) == 1 and got[0]["subtracted"] == pytest.approx(2 * 3.0 * np.arcsin(0.5 / 3.0), abs=0.04)
        assert got[0]["area"] == pytest.approx(1.0, abs=0.01)  # its chord, the void as measured


def test_no_scale_and_an_old_elevation_are_refused(tmp_path):
    _doc, ch, wid, eid = scene(tmp_path)
    ch.crs, ch.meta["metric"], moved = "LOCAL", False, np.array(ch.transform)
    with pytest.raises(walls.NotReady, match="ricostruisci il prospetto"):  # scaled by its transform, then moved
        ch.transform = np.array(ch.transform) @ np.diag([2.0, 2.0, 2.0, 1.0])
        areas.face_area(ch, wid, eid)
    ch.transform = np.eye(4)
    with pytest.raises(walls.NotReady, match="non ha una scala"):
        areas.face_area(ch, wid, eid)
    ch.transform = moved
    assert areas.face_area(ch, wid, eid)["gross"] == pytest.approx(18.0, abs=0.02)


def test_the_table_and_the_command_line(tmp_path, monkeypatch):
    from test_plugin import _plugin_folder
    from typer.testing import CliRunner

    import pyarchinit_photogrammetry as ppg
    from pyarchinit_photogrammetry.cli import app

    doc, ch, wid, eid = scene(tmp_path)
    faces.plane_face(ch, wid, (X0, Y0), (X0 + 2.0, Y0), side=(X0 + 3, Y0 - 5), resolution=RES, name="Tratto")
    doc.save()
    monkeypatch.setenv("PPG_PLUGINS_DIR", str(_plugin_folder(tmp_path)))
    out = tmp_path / "t" / "superfici.csv"

    def run(*args):
        return CliRunner().invoke(app, ["plugin", "masonry", "area", str(doc.path), "Muro nord", *args])

    r = run("Faccia sud", "--opening", rect(4, 1, 5, 2).wkt, "--name", "Finestra")
    assert r.exit_code == 0 and "Finestra" in r.output and "1,000 m²" in r.output, r.output
    before = doc.path.read_bytes()
    r = run("--out", str(out))
    assert r.exit_code == 0 and "Totale delle facce" in r.output, r.output
    assert doc.path.read_bytes() == before  # only measured: the project is not written
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert [x["riga"] for x in rows] == ["lorda", "apertura", "netta", "lorda", "netta", "totale_lorda",
                                         "totale_aperture", "totale_netta"]
    value = [float(x["area_m2"]) for x in rows]
    assert value[0] + value[1] == pytest.approx(value[2], abs=2e-4) and value[1] == -1.0
    assert value[5] == pytest.approx(24.0, abs=0.05) and value[7] == pytest.approx(23.0, abs=0.05)
    r = run("Faccia sud", "--json")
    assert json.loads(r.output)["subtracted"] == pytest.approx(1.0)
    r = run("Faccia sud", "--remove-opening", "Finestra")
    assert r.exit_code == 0 and "0 aperture" in r.output
    kept = ppg.Document.open(doc.path).chunk
    assert areas.drawn_openings(kept, wid, eid) == []
    assert run("Faccia sud", "--remove-opening", "Finestra").exit_code != 0


def test_the_pane(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QFileDialog
    from ppg_masonry import MasonryPlugin
    from ppg_masonry.pane import AreasDialog

    from pyarchinit_photogrammetry.gui import main_window as mw
    from pyarchinit_photogrammetry.plugins import Context

    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    app = QApplication.instance() or QApplication([])
    doc, ch, wid, eid = scene(tmp_path)
    doc.save()
    before = doc.path.read_bytes()
    w = mw.MainWindow(doc, autoconnect=False, check_updates=False)
    w.runner.show_dialog = False
    plugin = MasonryPlugin()
    try:
        plugin.activate(Context("masonry", tmp_path / "plugin", window=w))
        said, shown = [], []
        monkeypatch.setattr(plugin, "_message", lambda kind, text: said.append(text))
        monkeypatch.setattr(plugin.context, "request_polygon",
                            lambda done, hint="": done(np.asarray(rect(1, 1, 2, 2).exterior.coords)[:-1]))
        monkeypatch.setattr(plugin, "_ask", lambda *a, **k: {"name": "Porta"})
        plugin._requested("draw_opening")
        assert [o["name"] for o in areas.drawn_openings(ch, wid, eid)] == ["Porta"] and w.isWindowModified()
        assert "Porta" in plugin.pane.summary.toPlainText()

        target = tmp_path / "superfici.csv"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))

        def use(dialog):
            shown.append([[dialog.table.item(i, j).text() for j in range(dialog.table.columnCount())]
                          for i in range(dialog.table.rowCount())])
            dialog.b_csv.click()
            assert not dialog.b_remove.isEnabled()
            dialog.table.selectRow(1)
            assert dialog.b_remove.isEnabled()
            dialog.b_remove.click()
            shown.append(dialog.table.rowCount())

        monkeypatch.setattr(AreasDialog, "exec", use)
        plugin._requested("net_area")
        w.runner.wait()
        app.processEvents()
        rows, after = shown
        assert [r[1] for r in rows] == ["Superficie lorda", "Porta", "Superficie netta"] and after == 2
        assert rows[1][3] == "-1,000" and target.exists() and str(target) in said[-1]
        assert areas.drawn_openings(ch, wid, eid) == []
        assert doc.path.read_bytes() == before
        plugin.deactivate()
        plugin.context.release()
    finally:
        w.setWindowModified(False)
        w.close()

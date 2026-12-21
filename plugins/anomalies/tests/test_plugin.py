"""The plugin in the program: what it adds (only with the register of the layers, ``supports("layer-register")``),
its command on a project, the web site off by default, the pane offscreen."""
from __future__ import annotations

import json
from importlib import metadata

import pytest
from test_runs import project  # noqa: F401 - the fixture

from ppg_anomalies import AnomaliesPlugin, runs


def _plugin(tmp_path, window=None, context=None):
    from pyarchinit_photogrammetry.plugins import Context

    plugin = AnomaliesPlugin()
    plugin.activate(context or Context("anomalies", tmp_path / "plugin", window=window))
    return plugin


def test_the_plugin_in_the_program(tmp_path):
    if not any(ep.name == "anomalies" for ep in metadata.entry_points(group="pyarchinit_photogrammetry.plugins")):
        pytest.skip("the plugin is not installed (pip install -e plugins/anomalies)")
    from pyarchinit_photogrammetry.plugins import Manager

    manager = Manager(tmp_path / "plugins")
    manager.load()
    info = manager.get("anomalies")
    assert info is not None and info.active, info and info.error
    assert [a.title for a in manager.actions if a.plugin == "anomalies"] == ["Mappa delle anomalie"]
    assert "anomalies" in manager.commands
    manager.unload()


def test_what_it_adds(tmp_path):
    from pyarchinit_photogrammetry.plugins import Context

    context = Context("anomalies", tmp_path / "plugin")
    _plugin(tmp_path, context=context)
    c = context.contributions
    assert [a.title for a in c.actions] == ["Mappa delle anomalie"]
    assert list(c.commands) == ["anomalies"]
    assert [e.suffix for e in c.exporters] == [".gpkg"]
    assert len(c.site) == 1


def test_an_older_program_without_the_register(tmp_path, caplog):
    from pyarchinit_photogrammetry.plugins import Context

    class Old(Context):
        FEATURES = frozenset()

    context = Old("anomalies", tmp_path / "plugin")
    plugin = _plugin(tmp_path, context=context)
    assert not plugin.enabled
    c = context.contributions
    assert not c.commands and not c.exporters and not c.site
    assert [a.title for a in c.actions] == ["Mappa delle anomalie (serve il programma 2.2.0)"]


def test_the_command(project, tmp_path, capsys):  # noqa: F811
    from pyarchinit_photogrammetry.app import app

    doc, _ch = project
    app.document = None
    plugin = _plugin(tmp_path)
    path = str(doc.path)
    assert plugin.command("layers", path) == 0
    out = capsys.readouterr().out
    assert "geophysics:mag" in out and "terrain:dev" in out
    assert plugin.command("run", path, "--z", "2.0", "--depth", "2") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["id"] == "run-1" and sorted(p["target"] for p in out["polygons"]) == ["ditch", "wall"]
    assert out["check"]["table"]["tp"] == 2
    assert plugin.command("list", path) == 0 and '"run-1"' in capsys.readouterr().out
    gpkg = tmp_path / "out.gpkg"
    assert plugin.command("export", path, "run-1", str(gpkg)) == 0 and gpkg.exists()
    assert plugin.command("site", path, "run-1", "on") == 1  # the warning, then nothing without --yes
    assert "scavi clandestini" in capsys.readouterr().out
    import pyarchinit_photogrammetry as ppg

    assert not runs.get_run(ppg.Document.open(path).chunks[0], "run-1")["site_publish"]
    assert plugin.command("site", path, "run-1", "on", "--yes") == 0
    import pyarchinit_photogrammetry as ppg

    back = ppg.Document.open(path).chunks[0]
    assert runs.get_run(back, "run-1")["site_publish"] is True  # saved
    assert len(plugin.site(back)) == 1
    assert plugin.command("remove", path, "run-1") == 0
    assert plugin.command("remove", path, "run-1") == 1
    assert plugin.command("run", path, "--layers", "nessuno") == 1
    capsys.readouterr()
    x0, y0 = 500062.0, 4500000.0
    assert plugin.command("run", path, "--area", f"{x0},{y0},500120,4500100", "--masks", "none") == 0
    out = json.loads(capsys.readouterr().out)
    assert [p["target"] for p in out["polygons"]] == ["ditch"] and out["area"] == [x0, y0, 500120.0, 4500100.0]


def test_the_pane(project, qtbot=None):  # noqa: F811
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from ppg_anomalies.pane import AnomaliesPane

    _app = QApplication.instance() or QApplication([])
    _doc, ch = project
    pane = AnomaliesPane()
    ev, val = runs.evidence_records(ch), runs.validation_records(ch)
    pane.set_records(ev, val, {r["id"]: runs.title(r) for r in ev + val})
    assert pane.layers.count() == 4 and len(pane.selected_ids()) == 4
    assert pane.validation_id() == "geoarchaeology:validation"
    assert not pane.export_button.isEnabled()  # no map yet
    pane.layers.item(2).setCheckState(pane.layers.item(2).checkState().Unchecked)
    pane.set_records(ev, val, {})  # refreshed: the user's choice kept
    assert len(pane.selected_ids()) == 3
    pane.set_areas([("union", "Unione"), ("drawing:d1", "Disegno: Campo")])
    assert pane.area_key() == "union"
    pane.area.setCurrentIndex(1)
    pane.set_areas([("union", "Unione"), ("drawing:d1", "Disegno: Campo")])  # kept on a refresh
    assert pane.area_key() == "drawing:d1"
    pane.set_masks([{"id": "landscape:dz"}], {"landscape:dz": "Deposito"})
    assert pane.selected_masks() == ["landscape:dz"]
    pane.masks.item(0).setCheckState(pane.masks.item(0).checkState().Unchecked)
    assert pane.selected_masks() == []
    assert pane.tuning.rowCount() == 4 and pane.overrides() == {}
    from PySide6.QtCore import Qt

    row = [pane.tuning.item(i, 0).data(Qt.ItemDataRole.UserRole) for i in range(4)].index("geophysics:mag")
    pane.tuning.cellWidget(row, 1).setValue(3.0)  # the threshold of the magnetometry
    pane.tuning.cellWidget(row, 2).setValue(2.0)  # its weight
    combo = pane.tuning.cellWidget(row, 4)  # its sign over a wall
    combo.setCurrentIndex(combo.findData(1))
    assert pane.overrides() == {"geophysics:mag": {"threshold": 3.0, "weight": 2.0,
                                                   "signs": {"wall": 1, "ditch": 1}}}
    pane.set_records(ev, val, {})  # refreshed: the user's values kept
    assert pane.overrides()["geophysics:mag"]["threshold"] == 3.0
    pane.tuning.cellWidget(row, 1).setValue(0.0)
    pane.tuning.cellWidget(row, 2).setValue(1.0)
    combo = pane.tuning.cellWidget(row, 4)  # a new widget after the refresh
    combo.setCurrentIndex(combo.findData(0))
    assert pane.overrides() == {}
    p = pane.params()
    assert (p.z_min, p.c_min, p.n_min, p.min_area_m2, p.cell) == (2.0, 0.5, 2, 4.0, None)
    rec = runs.run(ch)
    pane.set_runs(runs.runs(ch))
    pane.show_run(rec)
    assert pane.current_run() == rec["id"] and pane.table.rowCount() == 2
    names = {g["key"]: g["name"] for g in rec["groups"]}
    for i, p in enumerate(rec["polygons"]):  # the sources by their names, not the ids of the register
        shown = pane.table.item(i, 4).text()
        assert shown == ", ".join(names[k] for k in p["sources"])
        assert not any(k in shown for k in p["sources"] if names[k] != k)
    assert "VP 2" in pane.summary.text() and pane.export_button.isEnabled()
    assert pane.boreholes.rowCount() == 5
    s1 = next(i for i in range(5) if pane.boreholes.item(i, 0).text() == "S1")
    assert pane.boreholes.item(s1, 1).text() == "positivo" and pane.boreholes.item(s1, 2).text() == "0.00"
    assert not pane.site.isChecked()
    seen = []
    pane.site_toggled.connect(lambda rid, on: seen.append((rid, on)))
    pane.site.setChecked(True)
    assert seen == [(rec["id"], True)]
    pane.revert_site(False)
    assert not pane.site.isChecked() and len(seen) == 1


def _wait(window, app_, seconds: float = 60.0) -> None:
    import time

    t0 = time.time()
    while window.runner.busy and time.time() - t0 < seconds:
        app_.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        app_.processEvents()


def test_the_pane_in_the_window(project, tmp_path, monkeypatch):  # noqa: F811
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QMessageBox

    from pyarchinit_photogrammetry.app import app
    from pyarchinit_photogrammetry.gui import dialogs

    from ppg_anomalies.texts import LAYER

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    app_ = QApplication.instance() or QApplication([])
    from pyarchinit_photogrammetry.gui import main_window as mwmod

    monkeypatch.setenv("PPG_NO_PLUGINS", "1")  # only the instance of the test
    answers, said = [], []

    def message(*a, **k):
        said.append(a[3])
        return answers.pop(0) if answers else None

    monkeypatch.setattr(dialogs, "message", message)
    doc, ch = project
    app.document = doc
    w_ = mwmod.MainWindow(doc, autoconnect=False)
    w_.runner.show_dialog = False
    plugin = _plugin(tmp_path, w_)
    try:
        p = plugin.pane
        assert p is not None and w_.panes.dock(p) is not None
        plugin.show_pane()
        assert p.layers.count() == 4 and p.validation_id() == "geoarchaeology:validation"
        p.run_button.click()
        _wait(w_, app_)
        assert p.current_run() == "run-1" and p.table.rowCount() == 2, said
        assert "VP 2" in p.summary.text()
        items = plugin._tree_items(ch)
        assert len(items) == 1 and items[0]["label"] == "Mappa delle anomalie"
        assert [c["label"] for c in items[0]["children"]] == ["run-1: 2 anomalie"]
        assert [a[0] for a in items[0]["children"][0]["actions"]] == ["Mostra", "Esporta GeoPackage...", "Elimina"]
        assert plugin.context.show_raster("dem", path=ch.data_dir / "anomalies/run-1/concordance.tif")
        app_.processEvents()
        assert plugin.draw("run-1") == 2 and LAYER in w_.ortho_view.layers
        # the legend of a printed view: the target in two languages, only for a program that has it
        for new in (True, False):
            with monkeypatch.context() as m:
                m.setattr(plugin.context, "supports", lambda f, new=new: new and f == "plate-legend", raising=False)
                plugin.draw("run-1")
            said_by = {a.get("_legend") for _i, _l, a in w_.ortho_view.layers[LAYER]["features"]}
            assert said_by <= {("Anomalia concordante: muro", "Concordant anomaly: wall"),
                               ("Anomalia concordante: fossato", "Concordant anomaly: ditch")} if new else said_by == {None}
        # the web site: refused at the warning, the box goes back; confirmed, the run is published
        answers[:] = [QMessageBox.StandardButton.No]
        p.site.setChecked(True)
        assert not p.site.isChecked() and not runs.get_run(ch, "run-1")["site_publish"]
        assert "scavi clandestini" in said[-1]
        answers[:] = [QMessageBox.StandardButton.Yes]
        p.site.setChecked(True)
        assert runs.get_run(ch, "run-1")["site_publish"] and len(plugin.site(ch)) == 1
        # deleted after the question
        answers[:] = [QMessageBox.StandardButton.Yes]
        p.remove_button.click()
        assert runs.runs(ch) == [] and p.runs.count() == 0 and LAYER not in w_.ortho_view.layers
    finally:
        plugin.deactivate()
        plugin.context.release()
        w_.setWindowModified(False)
        w_.close()

"""The plugin in the program: declared with its version, what it adds, its command on a project (the whole chain with
the fake ASP), the products in the register of the layers with their note, the pane offscreen and in the window."""
from __future__ import annotations

import json
import re
from importlib import metadata
from pathlib import Path

import pytest
import synth
from fake_asp import FakeAsp

from ppg_corona import CoronaPlugin, __version__, area, asp, project, refdem

HERE = Path(__file__).resolve().parent.parent


def _plugin(tmp_path, window=None):
    from pyarchinit_photogrammetry.plugins import Context

    plugin = CoronaPlugin()
    plugin.activate(Context("corona", tmp_path / "plugin", window=window))
    return plugin


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A fake ASP: a ``bin`` folder that answers ``stereo --version`` and the subprocess boundary replaced."""
    b = tmp_path / "asp" / "bin"
    b.mkdir(parents=True)
    (b / "stereo").write_text("#!/bin/sh\necho 'ASP 3.8.0'\n")
    (b / "stereo").chmod(0o755)
    (b / "parallel_stereo").write_text("")
    monkeypatch.setenv(asp.ENV_VAR, str(b.parent))
    asp._VERSIONS.clear()

    def download(names, folder, progress=None):
        folder.mkdir(parents=True, exist_ok=True)
        return [_touch(folder / f"{n}.tif") for n in names], []

    monkeypatch.setattr(refdem, "download", download)
    box = area.box_from_centre(11.2, 20.35, 8000, 8000)
    f = FakeAsp(box)
    monkeypatch.setattr(asp.Runner, "spawn", staticmethod(f))
    return f


def _touch(p):
    p.write_bytes(b"tile")
    return p


@pytest.fixture
def scans_pair(tmp_path):
    folder = tmp_path / "scans"
    folder.mkdir()
    f = synth.write_nitf(folder / "DS1117-9999DF501.ntf", synth.FWD_CORNERS, width=320, height=32)
    a = synth.write_nitf(folder / "DS1117-9999DA502.ntf", synth.AFT_CORNERS, width=320, height=32, seed=1)
    return f, a


@pytest.fixture
def doc_path(tmp_path):
    import pyarchinit_photogrammetry as ppg

    doc = ppg.Document()
    ch = doc.add_chunk("Sito")
    ch.crs = "EPSG:32632"
    path = tmp_path / "my site.ppg"
    doc.save(path)
    return path


def test_declared_with_its_version():
    text = (HERE / "pyproject.toml").read_text()
    assert re.search(r'^version = "([^"]+)"', text, re.M).group(1) == __version__ == CoronaPlugin.version
    assert 'corona = "ppg_corona:CoronaPlugin"' in text
    entry = json.loads((HERE / "entry.json").read_text())
    assert entry["min_app"] == "2.2.0" and entry["title"] == "CORONA"


def test_the_plugin_in_the_program(tmp_path):
    if not any(ep.name == "corona" for ep in metadata.entry_points(group="pyarchinit_photogrammetry.plugins")):
        pytest.skip("the plugin is not installed (pip install -e plugins/corona)")
    from pyarchinit_photogrammetry.plugins import Manager

    manager = Manager(tmp_path / "plugins")
    manager.load()
    info = manager.get("corona")
    assert info is not None and info.active, info and info.error
    assert "corona" in manager.commands
    manager.unload()


def test_what_it_adds(tmp_path):
    from pyarchinit_photogrammetry.plugins import Context

    context = Context("corona", tmp_path / "plugin")
    plugin = CoronaPlugin()
    plugin.activate(context)
    c = context.contributions
    assert [a.title for a in c.actions] == ["CORONA: ortofoto e DEM storici", "Installa Ames Stereo Pipeline"]
    assert list(c.commands) == ["corona"]
    assert asp._DIR == tmp_path / "plugin"


def test_status_without_asp(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(asp.shutil, "which", lambda _n: None)
    plugin = _plugin(tmp_path)
    assert plugin.command("status") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["found"] is False and out["release"] == asp.VERSION and str(tmp_path) not in out["status"]


def test_the_command_from_the_scans_to_the_products(tmp_path, fake, scans_pair, doc_path, capsys):
    import pyarchinit_photogrammetry as ppg

    plugin = _plugin(tmp_path)
    assert plugin.command("status") == 0
    st = json.loads(capsys.readouterr().out)
    assert st["found"] and st["version"] == "3.8.0" and str(tmp_path) not in st["status"]
    assert plugin.command("scans", str(scans_pair[0].parent)) == 0
    out = json.loads(capsys.readouterr().out)
    assert [p["forward"] for p in out["pairs"]] == ["DS1117-9999DF501"] and len(out["scans"]) == 2
    # a box outside the overlap is refused before anything runs
    assert plugin.command("run", str(doc_path), "--forward", str(scans_pair[0]), "--aft", str(scans_pair[1]),
                          "--centre", "30.0", "40.0") == 2
    assert not fake.commands
    capsys.readouterr()
    assert plugin.command("run", str(doc_path), "--forward", str(scans_pair[0]), "--aft", str(scans_pair[1]),
                          "--centre", "11.2", "20.35", "--size", "8", "--date", "1967-05-20", "--distortion") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["id"] == "run-1" and out["label"] == "DS1117 KH-4B 1967-05-20"
    assert fake.calls("jitter_solve")  # the correction of the film distortion, asked for
    assert out["accuracy"]["fitted_nmad"] == pytest.approx(fake.corrected_noise, rel=0.1)
    assert "NMAD" in out["note"] and "1967-05-20" in out["note"] and "experimental for KH-4B" in out["note"]
    doc = ppg.Document.open(doc_path)
    ch = doc.chunk
    rec = project.get_run(ch, "run-1")
    assert rec["status"] == "done" and sorted(rec["products"]) == ["dem10", "dem5", "diff", "ortho"]
    for rel in rec["products"].values():
        assert (ch.data_dir / rel).is_file() and rel.startswith("corona/run-1/products/")
    readme = (ch.data_dir / "corona/run-1/products/README.txt").read_text()
    assert "doi:10.1029/2018EA000409" in readme and "Copernicus" in readme
    # the register of the layers: four records with legend, units and the note in two languages
    from pyarchinit_photogrammetry.core import layers

    recs = {r["id"]: r for r in layers.stored(ch)}
    assert set(recs) == {f"corona:run-1_{k}" for k in ("dem10", "dem5", "diff", "ortho")}
    diff = recs["corona:run-1_diff"]
    assert diff["legend"] == {"ramp": "diverging", "min": -10.0, "max": 10.0, "symmetric": True}
    assert diff["units"] == "m" and diff["date"] == "1967-05-20" and not diff["heights"]
    assert recs["corona:run-1_dem10"]["heights"] is True
    assert "NMAD" in diff["note"]["it"] and "terreno stabile" in diff["note"]["it"]
    import rasterio

    with rasterio.open(ch.data_dir / rec["products"]["dem10"]) as d:
        assert "NMAD" in d.tags()["CORONA_NOTE"]
    # list, clean, remove
    assert plugin.command("list", str(doc_path)) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed[0]["id"] == "run-1" and listed[0]["status"] == "done"
    assert plugin.command("clean", str(doc_path), "run-1") == 0
    assert json.loads(capsys.readouterr().out)["freed_gb"] >= 0
    work = project.work_of(ch, rec)
    assert not (work / "scans").exists() and (work / "products").exists()
    assert plugin.command("remove", str(doc_path), "run-1") == 0
    doc = ppg.Document.open(doc_path)
    assert project.runs(doc.chunk) == [] and not (doc.chunk.data_dir / "corona/run-1").exists()
    assert not layers.stored(doc.chunk)


def test_a_stopped_run_goes_on(tmp_path, fake, scans_pair, doc_path, capsys):
    plugin = _plugin(tmp_path)
    fake.fail = {"pc_align": "ERROR: too few points"}
    args = ["run", str(doc_path), "--forward", str(scans_pair[0]), "--aft", str(scans_pair[1]), "--centre", "11.2",
            "20.35", "--work", str(tmp_path / "elsewhere")]
    with pytest.raises(asp.ToolError):
        plugin.command(*args)
    fake.fail = {}
    assert plugin.command("run", str(doc_path), "--resume", "run-1") == 0
    out = json.loads(capsys.readouterr().out)
    assert out["id"] == "run-1" and out["products"]["dem10"] == "corona/run-1/products/corona_dem10.tif"
    assert (tmp_path / "elsewhere").is_dir()
    assert not fake.calls("jitter_solve")  # off by default, and still off in the resumed run


def _run_args(doc_path, scans_pair, *more):
    return ["run", str(doc_path), "--forward", str(scans_pair[0]), "--aft", str(scans_pair[1]), "--centre", "11.2",
            "20.35", "--no-distortion", *more]


def test_a_new_run_never_takes_the_results_of_an_old_one(tmp_path, fake, scans_pair, doc_path, capsys, monkeypatch):
    import pyarchinit_photogrammetry as ppg

    monkeypatch.chdir(tmp_path)
    plugin = _plugin(tmp_path)
    args = _run_args(doc_path, scans_pair, "--work", "outside")  # relative: kept absolute
    assert plugin.command(*args) == 0
    first = project.runs(ppg.Document.open(doc_path).chunk)[0]
    assert Path(first["work"]).is_absolute() and Path(first["work"]).parent == (tmp_path / "outside").resolve()
    (tmp_path / "outside" / "notes.txt").write_text("of the user")
    assert plugin.command("remove", str(doc_path), "run-1") == 0
    assert not Path(first["work"]).exists() and (tmp_path / "outside" / "notes.txt").exists()
    n = len(fake.commands)
    assert plugin.command(*args) == 0
    second = project.runs(ppg.Document.open(doc_path).chunk)[0]
    assert second["id"] == "run-2" and second["work"] != first["work"] and len(fake.commands) >= 2 * n
    # a folder of a session never saved is not taken either
    chunk = ppg.Document.open(doc_path).chunk
    project.run_dir(chunk, "run-3").mkdir(parents=True)
    assert project.new_id(chunk) == "run-4"


def test_only_a_folder_made_by_the_plugin_is_deleted(tmp_path, fake, scans_pair, doc_path):
    import pyarchinit_photogrammetry as ppg

    plugin = _plugin(tmp_path)
    assert plugin.command(*_run_args(doc_path, scans_pair, "--work", str(tmp_path / "outside"))) == 0
    doc = ppg.Document.open(doc_path)
    mine = tmp_path / "corona photographs"  # a folder of the user, by mistake in the record
    mine.mkdir()
    (mine / "scan.ntf").write_text("x")
    project.get_run(doc.chunk, "run-1")["work"] = str(mine)
    assert plugin._clean(doc.chunk, "run-1") is None
    assert project.remove_run(doc.chunk, "run-1") and (mine / "scan.ntf").exists()


def test_a_run_goes_on_after_the_project_moved(tmp_path, fake, scans_pair, doc_path):
    import shutil

    plugin = _plugin(tmp_path)
    fake.fail = {"parallel_stereo": "ERROR"}
    with pytest.raises(asp.ToolError):
        plugin.command(*_run_args(doc_path, scans_pair))
    fake.fail = {}
    there = tmp_path / "Moved & renamed"
    there.mkdir()
    for p in (doc_path, doc_path.with_name(doc_path.name + ".files")):
        shutil.move(str(p), str(there / p.name))
    n = len(fake.calls("cam_gen"))
    assert plugin.command("run", str(there / doc_path.name), "--resume", "run-1") == 0
    assert len(fake.calls("cam_gen")) == n  # the steps done kept


def test_the_heights_of_a_chunk_with_a_vertical_system():
    assert project._heights_fit("EPSG:32632", "EPSG:32632")
    assert project._heights_fit("EPSG:32632+3855", "EPSG:32632")
    assert not project._heights_fit("EPSG:32632+5773", "EPSG:32632")  # EGM96
    assert not project._heights_fit("LOCAL", "EPSG:32632") and not project._heights_fit(None, "EPSG:32632")


def test_the_note_never_better_than_measured():
    rec = {"label": "DS1117 KH-4B 1967-05-20", "box": {"crs": "EPSG:32632", "xmin": 0, "ymin": 0, "xmax": 8500,
                                                     "ymax": 9000},
           "reference": {"kind": "copernicus"},
           "results": {"products": {"fitted": {"stable_nmad": 2.74, "stable_median": 0.2},
                                    "holdout": {"worst_nmad": 3.57, "worst_bias": 5.31}}}}
    en, it = project.note(rec, "en"), project.note(rec, "it")
    assert "NMAD 2.7 m" in en and "3.6 m" in en and "5.3 m" in en and "8.5 x 9.0 km" in en
    assert "Copernicus GLO-30" in en and "only near the aligned box" in en
    assert "NMAD 2.7 m" in it and "solo vicino al riquadro" in it
    for lang in ("en", "it"):
        assert "1.0 m" not in project.note(rec, lang)


def test_the_pane(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from ppg_corona import scans
    from ppg_corona.pane import DONE, PROBLEM, TODO, CoronaPane

    _app = QApplication.instance() or QApplication([])
    p = CoronaPane()
    assert all(s == TODO for s in p.states.values())
    assert p.distortion() is False  # off by default, the box can turn it on
    p.set_asp("Ames Stereo Pipeline 3.8.0", "/opt/asp/bin", can_install=False, ready=True)
    assert p.states["asp"] == DONE and p.install_button.isHidden()
    f = synth.write_nitf(tmp_path / "DS1117-9999DF501.ntf", synth.FWD_CORNERS, width=320, height=32)
    a = synth.write_nitf(tmp_path / "DS1117-9999DA502.ntf", synth.AFT_CORNERS, width=320, height=32, seed=1)
    found = [scans.read_scan(f), scans.read_scan(a)]
    pairs = scans.find_pairs(found)
    seen = []
    p.pair_changed.connect(seen.append)
    p.set_scans([s.summary() for s in found], [q.summary() for q in pairs])
    assert p.scan_list.count() == 2 and p.pair_box.count() == 1 and seen == [0] and p.states["scans"] == DONE
    p.set_centre(11.2, 20.35)
    v = p.area_values()
    assert (v["lon"], v["lat"], v["width_km"]) == (11.2, 20.35, 8.0) and "bounds" not in v
    box = area.box_from_centre(11.2, 20.35, 8000, 8000)
    p.set_area_check(*area.check_box(box, pairs[0]), box)
    assert p.states["area"] == DONE and "8.0 x 8.0 km" in p.area_line.text() and p.process_button.isEnabled()
    p.set_area_check(["fuori"], [])
    assert p.states["area"] == PROBLEM and not p.process_button.isEnabled()
    p.set_bounds((0, 0, 5000, 6000), "EPSG:32632")
    assert p.area_values()["bounds"] == (0, 0, 5000, 6000) and p.height_km.value() == 6.0
    assert p.reference() == {"kind": "copernicus"}
    p.set_reference_file("/data/dem.tif")
    assert p.reference() == {"kind": "file", "path": "/data/dem.tif", "datum": "egm2008"}
    rec = {"id": "run-1", "status": "done", "label": "DS1117 KH-4B", "products": {"dem10": "x", "ortho": "y"},
           "box": box.to_dict(), "reference": {"kind": "copernicus"},
           "results": {"products": {"fitted": {"stable_nmad": 2.7}}}}
    shown = []
    p.show_requested.connect(lambda rid, k: shown.append((rid, k)))
    p.set_runs([rec], [project.summary_line(rec)])
    assert p.current_run() == "run-1" and p.states["products"] == DONE and "NMAD 2.7" in p.run_note.text()
    assert p.product_buttons["dem10"].isEnabled() and not p.product_buttons["diff"].isEnabled()
    p.product_buttons["ortho"].click()
    assert shown == [("run-1", "ortho")]


def _wait(window, app_, seconds: float = 120.0) -> None:
    import time

    t0 = time.time()
    while window.runner.busy and time.time() - t0 < seconds:
        app_.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        app_.processEvents()


def test_the_pane_in_the_window(tmp_path, fake, scans_pair, doc_path, monkeypatch):
    pytest.importorskip("PySide6")
    import pyarchinit_photogrammetry as ppg
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from pyarchinit_photogrammetry.app import app
    from pyarchinit_photogrammetry.gui import dialogs

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    app_ = QApplication.instance() or QApplication([])
    from pyarchinit_photogrammetry.gui import main_window as mwmod

    monkeypatch.setenv("PPG_NO_PLUGINS", "1")
    said = []
    monkeypatch.setattr(dialogs, "message", lambda *a, **k: said.append(a[3]))
    errors = []
    monkeypatch.setattr(dialogs.ErrorDialog, "exec", lambda self, *a: errors.append(self) or 0)
    doc = ppg.Document.open(doc_path)
    app.document = doc
    w_ = mwmod.MainWindow(doc, autoconnect=False)
    w_.runner.show_dialog = False
    plugin = _plugin(tmp_path, w_)
    try:
        p = plugin.pane
        assert p is not None and w_.panes.dock(p) is not None
        plugin.show_pane()
        assert p.states["asp"] == "\u2713"
        plugin.add_scans(list(scans_pair))
        assert p.pair_box.count() == 1
        p.set_centre(11.2, 20.35)
        assert p.process_button.isEnabled(), p.area_line.text()
        p.date_edit.setText("1967-05-20")
        fake.fail = {"pc_align": "ERROR: stopped here"}
        p.process_button.click()
        _wait(w_, app_)
        ch = doc.chunk
        assert errors and project.get_run(ch, "run-1")["status"] != "done"
        errors.clear()
        fake.fail = {}
        done = len(fake.calls("bundle_adjust"))
        assert p.current_run() == "run-1" and p.resume_button.isEnabled() and not p.clean_button.isEnabled()
        p.resume_button.click()  # from the step it had reached, in the same run
        _wait(w_, app_)
        assert len([c for c in fake.calls("bundle_adjust")[done:] if "ba16/run" in c[-1]]) == 0
        assert [r["id"] for r in project.runs(ch)] == ["run-1"] and not p.resume_button.isEnabled()
        rec = project.get_run(ch, "run-1")
        assert not errors and rec is not None and rec["status"] == "done", (said, errors)
        assert p.current_run() == "run-1" and "NMAD" in p.run_note.text()
        items = plugin._tree_items(ch)
        assert items[0]["label"] == "CORONA" and items[0]["children"][0]["label"] == "DS1117 KH-4B 1967-05-20"
        assert len(items[0]["children"][0]["children"]) == 4
        assert plugin.show_product("run-1", "dem10")
    finally:
        plugin.deactivate()
        plugin.context.release()
        w_.setWindowModified(False)
        w_.close()

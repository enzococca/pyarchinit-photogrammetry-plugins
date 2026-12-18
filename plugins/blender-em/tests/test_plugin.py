"""The plugin in the program: what it adds, the command line, and the pane in the window - the em.json
linked, the EM project written, the live update, a selection that comes from EMtools."""
from __future__ import annotations

import json

import pytest
from fake_host import FakeHost, free_port
from samples import emjson, project

from ppg_blender_em import BlenderEmPlugin, report_text, rows_for, scene, sync
from ppg_blender_em import emjson as em


def test_the_plugin_in_the_program(tmp_path):
    from pyarchinit_photogrammetry.plugins import Manager

    manager = Manager(tmp_path / "plugins")
    manager.load()
    try:
        info = manager.get("blender-em")
        assert info is not None and info.active, info and info.error
        titles = [a.title for a in manager.actions if a.plugin == "blender-em"]
        assert titles == ["Pannello Blender ed EMtools", "Collega l'em.json del sito...",
                          "Crea l'em.json da PyArchInit...", "Esporta nel progetto EM",
                          "Apri in Blender (aggiornato dal vivo)", "Importa i proxy da Blender",
                          "Scegli il programma Blender..."]
        assert "blender-em" in manager.commands
    finally:
        manager.unload()  # nothing of the plugins left registered for the next tests (the site providers)


def test_the_version_is_the_distribution_s():
    import tomllib
    from pathlib import Path

    import ppg_blender_em

    data = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert ppg_blender_em.__version__ == data["project"]["version"]


def test_rows_and_report(tmp_path):
    doc = project(tmp_path, model=False)
    em_path = tmp_path / "EM" / "Scavo.em.json"
    emjson(em_path, units=[("1", "US", "1"), ("1", "USM", "2"), ("1", "US", "4")])
    doc.chunk.meta["proxies"][0]["approximate"] = True
    about = {r["name"]: r for r in rows_for(doc.chunk, em.load(em_path))}
    assert about["1.US1"]["proxy"].startswith("circa ") and "circa" in about["1.US1"]["info"] and "circa" not in str(about["1.USM2"])
    assert "circa" in rows_for(doc.chunk, None)[0]["proxy"]
    del doc.chunk.meta["proxies"][0]["approximate"]
    rows = rows_for(doc.chunk, em.load(em_path))
    assert [(r["name"], r["epoch"], bool(r["proxy"]), r["node_id"] is not None) for r in rows] == [
        ("1.US1", "Tardoantico", True, True), ("1.USM2", "Età romana", True, True), ("1.US4", "Età romana", False, True),
        ("US3", "", True, False)]
    assert rows[3]["proxy"].endswith("non nella matrice") and "m³" in rows[0]["proxy"]
    text = report_text({"written": ["1.US1"], "not_in_matrix": ["US3"], "shift": [300000.0, 4500000.0, 99.0]})
    assert "Scritti 1: 1.US1" in text and "Non nella matrice 1" in text and "300000, 4500000, 99" in text


def test_hypotheses_are_said_in_the_rows(tmp_path):
    doc = project(tmp_path, model=False)
    em_path = tmp_path / "EM" / "Scavo.em.json"
    emjson(em_path, units=[("1", "US", "1"), ("1", "USVs", "1")])
    doc.chunk.meta["proxies"][1].update(name="USVs9", tipo="USVs", us="9", virtual=True)
    said = {r["name"]: r["tipo"] for r in rows_for(doc.chunk, em.load(em_path))}
    assert said == {"1.US1": "US", "1.USVs1": "USVs (ipotesi)", "USVs9": "USVs (ipotesi)", "US3": "US"}


def test_the_command_line(tmp_path, capsys):
    doc = project(tmp_path)
    em_path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    emjson(em_path)
    plugin = BlenderEmPlugin()
    assert plugin.command("status", str(doc.path), "--emjson", str(em_path)) == 0
    assert "1.USM2\tUSM\tEtà romana" in capsys.readouterr().out
    assert plugin.command("export", str(doc.path), "--emjson", str(em_path), "--no-survey") == 0
    out = capsys.readouterr().out
    assert "Scritti 3: 1.US1, 1.USM2, 1.US3" in out
    assert sorted(p.name for p in (tmp_path / "Scavo" / "EM" / "proxies").glob("*.glb")) == [
        "1.US1.glb", "1.US3.glb", "1.USM2.glb"]
    assert plugin.command("export", str(doc.path)) == 2  # nowhere to write: said
    assert "--out FOLDER" in capsys.readouterr().out
    assert plugin.command("export", str(doc.path), "--out", str(tmp_path / "Altro")) == 0
    manifest = scene.read_manifest(tmp_path / "Altro")
    assert [o["name"] for o in manifest["objects"]] == ["US1", "USM2", "US3", "Rilievo Chunk 1"]


def test_a_take_that_brings_only_a_look_is_saved(tmp_path, capsys, monkeypatch):
    """The command line saves the project when the take moved a look into the chunk, even with no geometry."""
    import pyarchinit_photogrammetry as ppg

    from ppg_blender_em import inbox

    doc = project(tmp_path)
    em_path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    emjson(em_path)

    def take(chunk, folders, matrix=None, progress=None, chunks=()):
        chunk.meta["proxies"] = [{"name": "USVs1", "virtual": True, "look": {"version": 1}}]
        return {"taken": [], "replaced": [], "open": [], "approximate": [], "unchecked": [], "errors": {}, "republish": [],
                "looks": ["USVs1"]}

    monkeypatch.setattr(inbox, "take", take)
    assert BlenderEmPlugin().command("take", str(doc.path), "--emjson", str(em_path)) == 0
    assert "USVs1" in capsys.readouterr().out
    assert ppg.Document.open(doc.path).chunk.meta["proxies"] == [{"name": "USVs1", "virtual": True, "look": {"version": 1}}]


@pytest.fixture
def window(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from pyarchinit_photogrammetry.app import app
    from pyarchinit_photogrammetry.gui import main_window as mwmod

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    monkeypatch.setenv("PPG_NO_PLUGINS", "1")  # the window alone: the plugin is activated by the test
    qapp = QApplication.instance() or QApplication([])
    doc = project(tmp_path)
    app.document = doc
    w = mwmod.MainWindow(doc, autoconnect=False)
    w.runner.show_dialog = False
    problems = []
    monkeypatch.setattr(w, "_warn", lambda text: problems.append(text))
    monkeypatch.setattr(w, "_error", lambda *a, **k: problems.append(a))
    yield w, qapp, doc, problems
    w.setWindowModified(False)
    w.close()


def _wait(qapp, predicate, timeout=10.0):
    import time

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def test_the_pane_in_the_window(tmp_path, window, monkeypatch):
    from pyarchinit_photogrammetry.plugins import Context

    w, qapp, doc, problems = window
    em_path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    ids = emjson(em_path)
    plugin = BlenderEmPlugin()
    context = Context("blender-em", tmp_path / "plugin", window=w)
    messages = []
    monkeypatch.setattr(plugin, "_message", lambda kind, text, details="": messages.append((kind, text, details)))
    try:
        plugin.activate(context)
        pane = plugin.pane
        assert pane.table.rowCount() == 3 and pane.table.item(0, 0).text() == "US1"  # no em.json: the program's names
        # the em.json linked (as the dialog does it), kept with the chunk relative to the project too
        plugin._store(doc.chunk, emjson=em_path, root=None)
        plugin.refresh_pane()
        stored = doc.chunk.meta["blender_em"]
        assert stored["emjson"] == str(em_path.resolve()) and stored["emjson_rel"] == "Scavo/EM/Scavo.em.json"
        assert [pane.table.item(r, 0).text() for r in range(pane.table.rowCount())] == ["1.US1", "1.USM2", "1.US3"]
        assert "3 unità, 2 epoche" in pane.l_matrix.text()
        # the EM project written, as the button does it
        pane.b_export.click()
        w.runner.wait()
        qapp.processEvents()
        assert not problems and messages and messages[-1][1] == "Progetto EM aggiornato."
        proxies = tmp_path / "Scavo" / "EM" / "proxies"
        assert sorted(p.name for p in proxies.glob("*.glb")) == ["1.US1.glb", "1.US3.glb", "1.USM2.glb"]
        assert (tmp_path / "Scavo" / "RB" / "Chunk 1" / "Chunk 1.glb").exists()
        # live: a proxy built again is written again by itself, without a progress window
        plugin.set_live(True)
        assert context.settings["live"] and plugin._timer.isActive()
        import trimesh

        entry = doc.chunk.meta["proxies"][0]
        f = doc.chunk.data_dir / entry["file"]
        mesh = trimesh.load(str(f), process=False, force="mesh")
        mesh.vertices[:, 2] -= 0.3
        mesh.export(str(f))
        plugin._live_tick()
        assert _wait(qapp, lambda: not plugin._live_busy)
        manifest = scene.read_manifest(tmp_path / "Scavo")
        assert manifest["revision"] == 2 and "Scritti 1: 1.US1" in pane.l_status.text()
        # the sync with a host of EMtools: a proxy picked in Blender selects its unit in the pane
        port = free_port()
        host = FakeHost(port)
        context.settings["port"] = port
        plugin.set_sync(True)
        try:
            assert _wait(qapp, lambda: host.kinds()[:2] == ["client_info", "request_snapshot"])
            assert host.received[0]["payload"]["graph_id"] == "Scavo"
            usm2 = next(k for k, v in ids.items() if v == ("1", "USM", "2"))
            host.send(sync.envelope("select", {"node_id": usm2}, source="emtools"))
            assert _wait(qapp, lambda: pane.node_ids() == [usm2])
            assert pane.l_unit.text().startswith("In Blender: 1.USM2 (USM, Età romana)")
            # and a unit picked in the pane selects its proxy in Blender
            pane.table.selectRow(2)
            us3 = next(k for k, v in ids.items() if v == ("1", "US", "3"))
            assert _wait(qapp, lambda: host.received[-1]["type"] == "select")
            assert host.received[-1]["payload"] == {"node_id": us3}
        finally:
            plugin.set_sync(False)
            host.close()
        assert not context.settings["sync"] and plugin.client is None
        assert json.loads((tmp_path / "plugin" / "settings.json").read_text())["live"] is True
    finally:
        plugin.deactivate()
        context.release()


def test_back_from_blender_and_proxies_made_by_emtools(tmp_path, window, monkeypatch):
    from shapely.geometry import box
    from test_inbox import _box, _send

    from pyarchinit_photogrammetry.archaeo.stratigraphy import UnitPolygon
    from pyarchinit_photogrammetry.plugins import Context
    from samples import ORIGIN

    w, qapp, doc, problems = window
    em_path = tmp_path / "Scavo" / "EM" / "Scavo.em.json"
    ids = emjson(em_path, units=[("1", "US", "1"), ("1", "USM", "2"), ("1", "US", "3"), ("1", "US", "4")])
    plugin = BlenderEmPlugin()
    context = Context("blender-em", tmp_path / "plugin", window=w)
    messages = []
    monkeypatch.setattr(plugin, "_message", lambda kind, text, details="": messages.append((kind, text, details)))
    x0, y0, z0 = ORIGIN
    try:
        plugin.activate(context)
        pane = plugin.pane
        plugin._store(doc.chunk, emjson=em_path, root=None)
        plugin.set_cameras(False)
        report = scene.export_project(doc.chunk, plugin.folders(doc.chunk), plugin.matrix(doc.chunk), survey=False)
        shift = report["shift"]
        # USM 2 modelled in Blender and sent: Importa da Blender brings it into the chunk and the window
        folders = plugin.folders(doc.chunk)
        _send(folders, "1.USM2", _box(x0 + 1.8, y0 + 0.5, z0 - 0.4, x0 + 2.9, y0 + 2.5, z0 + 0.2), shift)
        pane.b_take.click()
        entry = next(e for e in doc.chunk.meta["proxies"] if e["name"] == "USM2")
        assert entry["base"] == "blender" and entry["volume_m3"] == pytest.approx(1.32)
        assert messages[-1][1] == "Proxy da Blender" and "Da Blender 1: USM2" in messages[-1][2]
        assert w.proxies_pane.table.item(1, 3).text() == "1.320" and w.isWindowModified()
        assert "1,320 m³" in [pane.table.item(r, 3).text() for r in range(pane.table.rowCount())]
        # US 4 is drawn but has no proxy: EMtools is asked to start one, as wide as the unit, on the DEM
        w.units.append(UnitPolygon(box(x0 + 3.2, y0 + 0.4, x0 + 4.2, y0 + 1.0), us="4", area="1", tipo="US",
                                   attributes={"_layer": "Unita' stratigrafiche"}, sito="Scavo"))
        port = free_port()
        host = FakeHost(port)
        context.settings["port"] = port
        plugin.set_sync(True)
        try:
            assert _wait(qapp, lambda: host.kinds()[:2] == ["client_info", "request_snapshot"])
            host.send(sync.envelope("host_info", {"tool": "Blender · EMtools", "accepts_commands": True},
                                    source="emtools"))
            assert _wait(qapp, lambda: pane.b_proxy.isEnabled())
            us4 = next(k for k, v in ids.items() if v == ("1", "US", "4"))
            row = next(r for r in range(pane.table.rowCount()) if pane.table.item(r, 0).text() == "1.US4")
            pane.table.selectRow(row)
            pane.b_proxy.click()
            assert _wait(qapp, lambda: host.kinds()[-1:] == ["command"])
            command = host.received[-1]["payload"]
            assert command["verb"] == "create_proxy_for_unit" and command["target"] == us4
            params = command["params"]
            assert params["size"] == pytest.approx(1.0)
            assert params["location"][:2] == pytest.approx([x0 + 3.7 - shift[0], y0 + 0.7 - shift[1]], abs=1e-3)
            assert params["location"][2] == pytest.approx(z0 + 0.2 - 0.5 - shift[2], abs=0.06)  # top on the DEM
            assert command["cmd_id"] == sync.make_cmd_id("create_proxy_for_unit", us4, params)
            host.send(sync.envelope("command_result", {"ok": True, "cmd_id": command["cmd_id"],
                                                       "info": {"proxy_object": "1.US4"}}, source="emtools"))
            assert _wait(qapp, lambda: "Proxy di 1.US4 creato in Blender" in pane.l_status.text())
            # EMtools that does not accept commands: said before anything is sent
            host.send(sync.envelope("host_info", {"accepts_commands": False}, source="emtools"))
            assert _wait(qapp, lambda: not pane.b_proxy.isEnabled())
            plugin.proxies_in_blender()
            assert "Accept commands from EMStudio" in messages[-1][1]
        finally:
            plugin.set_sync(False)
            host.close()
        assert not problems
    finally:
        plugin.deactivate()
        context.release()


def _demo_db(tmp_path, site="Scavo"):
    """The demo PyArchInit database of the program, its site named as the proxies' (US 1, USM 2, US 3)."""
    from pyarchinit_photogrammetry.pyarchinit.demo_db import create_demo_database

    create_demo_database(tmp_path / "pa", site=site, demo_content=False)
    return tmp_path / "pa" / "pyarchinit_DB_folder" / "demo.sqlite"


def test_the_em_json_built_from_pyarchinit_on_the_command_line(tmp_path, capsys):
    doc = project(tmp_path)
    db = _demo_db(tmp_path)
    plugin = BlenderEmPlugin()
    assert plugin.command("emjson", str(doc.path), "--db", str(db)) == 0  # the site of the proxies
    out = capsys.readouterr().out
    assert "Sito «Scavo»: 3 unità, 2 rapporti, 1 epoche" in out
    path = tmp_path / "Scavo.ppg.em.json"  # never the name of PyArchInit's export
    # a file already there is not overwritten without --force
    before = path.read_text(encoding="utf-8")
    path.write_text("{}", encoding="utf-8")
    assert plugin.command("emjson", str(doc.path), "--db", str(db)) == 2
    assert "--force" in capsys.readouterr().out and path.read_text(encoding="utf-8") == "{}"
    assert plugin.command("emjson", str(doc.path), "--db", str(db), "--force") == 0
    assert path.read_text(encoding="utf-8") == before
    capsys.readouterr()
    # a file where the folder should be: said, not a traceback
    assert plugin.command("emjson", str(doc.path), "--db", str(db), "--out", str(doc.path / "x.em.json")) == 2
    assert "not written" in capsys.readouterr().out
    matrix = em.load(path)
    assert [u.name for u in matrix.units] == ["1.US1", "1.USM2", "1.US3"]
    # linked to the chunk and saved: the export uses it without --emjson
    import pyarchinit_photogrammetry as ppg

    again = ppg.Document.open(doc.path)
    assert plugin.linked(again.chunk)["emjson"] == str(path.resolve())
    assert plugin.command("status", str(doc.path)) == 0
    assert "1.USM2\tUSM\tPeriodo I fase 1" in capsys.readouterr().out
    assert plugin.command("emjson", str(doc.path), "--db", str(db), "--site", "Altro") == 1
    assert "non ha schede US" in capsys.readouterr().out


def test_the_em_json_built_from_pyarchinit_in_the_window(tmp_path, window, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from pyarchinit_photogrammetry.plugins import Context
    from pyarchinit_photogrammetry.pyarchinit.bridge import PyArchInit

    w, qapp, doc, problems = window
    plugin = BlenderEmPlugin()
    context = Context("blender-em", tmp_path / "plugin", window=w)
    messages = []
    monkeypatch.setattr(plugin, "_message", lambda kind, text, details="": messages.append((kind, text)))
    target = tmp_path / "EM" / "Scavo.em.json"
    asked, confirm = [], []
    monkeypatch.setattr(plugin, "_confirm_overwrite", lambda path: confirm.append(path) or False)

    def save(parent, title, start, filters):
        asked.append(start)
        return str(target), filters

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(save))
    try:
        plugin.activate(context)
        w.pa = None
        plugin.build_emjson()  # no database: said
        assert messages[-1][0] == "warning" and "PyArchInit" in messages[-1][1] and not asked
        w.pa = PyArchInit.connect(str(_demo_db(tmp_path)))
        plugin.build_emjson()
        assert asked == [str(tmp_path / "Scavo.ppg.em.json")]  # beside the project by default
        assert confirm == []  # the name chosen in the dialog, which asked itself
        assert messages[-1][0] == "info" and str(target) in messages[-1][1]
        assert plugin._resolve(doc.chunk, plugin.linked(doc.chunk), "emjson") == target.resolve()
        pane = plugin.pane
        assert [pane.table.item(r, 0).text() for r in range(pane.table.rowCount())] == ["1.US1", "1.USM2", "1.US3"]
        assert all(m.how == "form" for m in em.match(doc.chunk.meta["proxies"], plugin.matrix(doc.chunk)))
        # a name without the suffix: the file with it already there is not overwritten without asking
        target.write_text("{}", encoding="utf-8")
        target = tmp_path / "EM" / "Scavo"
        plugin.build_emjson()
        assert confirm == [tmp_path / "EM" / "Scavo.em.json"]
        assert (tmp_path / "EM" / "Scavo.em.json").read_text(encoding="utf-8") == "{}"
        assert not problems
    finally:
        plugin.deactivate()
        context.release()


def test_the_plugin_needs_the_program_with_the_looks():
    from pathlib import Path

    entry = Path(__file__).parents[1] / "entry.json"
    assert json.loads(entry.read_text(encoding="utf-8"))["min_app"] == "2.4.0"

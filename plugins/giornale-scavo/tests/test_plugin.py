"""The plugin in the window (a stand-in for it) and on the command line."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from ppg_giornale_scavo import GiornaleScavoPlugin, dialog, place
from ppg_giornale_scavo.site import OTHER, TARGET, propose, read_site
from pyarchinit_photogrammetry.core import free_drawings
from pyarchinit_photogrammetry.core.document import Document
from test_giornale import UTM, chunk_in, point, seen, site_zip, square


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def opened(ch, path):
    site = read_site(path)
    return dialog.SiteDialog(None, ch, site, [propose(p) for p in site.points], str(path))


def ok(d):
    return d.buttons.button(d.buttons.StandardButton.Ok).isEnabled()


def test_the_table_says_where_each_point_goes(qapp, tmp_path):
    from PySide6.QtCore import Qt

    ch = chunk_in()
    seen(ch, "target 3", 3)
    points = [point("T1", 1), point("Q1", 2), *square(5, 3), point("P", 9, tipoFix="GPS")]
    d = opened(ch, site_zip(tmp_path / "s.zip", points))
    where = [d.table.item(i, dialog.WHERE).text() for i in range(7)]
    assert where == ["marker nuovo", "Rilievo: quote", "US 5, vertice 1", "US 5, vertice 2", "US 5, vertice 3",
                     "US 5, vertice 4", "-"]
    assert ok(d) and UTM in d.status.text() and d.crs.isHidden()
    d.table.item(0, dialog.ID).setText("3")
    assert d.rows[0].target_id == "3" and d.table.item(0, dialog.WHERE).text() == "marker target 3 (1 foto)"
    d.table.item(6, dialog.NAME).setCheckState(Qt.CheckState.Checked)
    assert d.rows[6].include and d.rows[6].kind == OTHER
    d.table.item(2, dialog.US).setText("")
    assert not ok(d) and "senza numero di US" in d.status.text()
    d.combos[2].setCurrentIndex(d.combos[2].findData(TARGET))
    assert ok(d) and d.rows[2].kind == TARGET


def test_an_undeclared_system_is_asked(qapp, tmp_path):
    d = opened(chunk_in(), site_zip(tmp_path / "s.zip", [point("Q1", 1, sistemaRiferimento="")]))
    assert not d.crs.isHidden() and not ok(d)
    d.crs.setCurrentIndex(1)
    assert ok(d) and d.assumed() == "EPSG:6706"
    d.crs.setEditText("epsg:4258")
    assert d.assumed() == "EPSG:4258" and ok(d)


def test_the_window_imports_and_redraws(qapp, tmp_path, monkeypatch):
    import pyarchinit_photogrammetry.gui.dialogs as gui

    said, calls = [], []
    monkeypatch.setattr(gui, "message", lambda _w, kind, _title, text: said.append((kind, text)))
    ch = chunk_in()
    window = SimpleNamespace(_reload_drawings=lambda: calls.append("units"), _draw_free=lambda: calls.append("free"),
                             refresh_all=lambda: calls.append("all"))
    plugin = GiornaleScavoPlugin()
    plugin.context = SimpleNamespace(window=window, app=SimpleNamespace(document=ch.document), settings={},
                                     save_settings=lambda: None, store_drawings=lambda: calls.append("store"),
                                     mark_modified=lambda: calls.append("modified"),
                                     run=lambda _title, f, done: done(f(lambda *a: None)))
    path = site_zip(tmp_path / "s.zip", [point("T1", 1), point("Q1", 2), *square(5, 3)])
    site = read_site(path)
    plugin.apply(ch, site, [propose(p) for p in site.points])
    assert calls == ["store", "units", "free", "all", "modified"] and said[0][0] == "info"
    assert "Limiti di US: 1 nuovi" in said[0][1] and len(free_drawings.features(ch)) == 1
    plugin.import_file(tmp_path / "missing.zip")
    assert said[-1][0] == "warning"


def test_the_command_line(tmp_path, capsys):
    doc = Document()
    ch = doc.chunk or doc.add_chunk("c")
    ch.crs = UTM
    project = tmp_path / "p.ppg"
    doc.save(project)
    path = site_zip(tmp_path / "s.zip", [point("T1", 1), point("Q1", 2), *square(5, 3), point("P", 9, tipoFix="GPS")])
    plugin = GiornaleScavoPlugin()
    assert plugin.command(str(project), str(path), "--dry-run") == 0
    assert "T1\ttarget?" in capsys.readouterr().out
    assert place.META not in Document.open(project).chunk.meta
    for _ in range(2):
        assert plugin.command(str(project), str(path)) == 0
        ch = Document.open(project).chunk
        assert len(ch.markers) == 1 and len(free_drawings.features(ch)) == 1 and len(ch.meta["drawings"]["units"]) == 1
    assert "1 aggiornati" in capsys.readouterr().out
    assert plugin.command(str(project), str(tmp_path / "none.zip")) == 2

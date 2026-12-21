"""Plates, exports, IFC, QGIS and PyArchInit write files or a database, not the project: they never save the .ppg
(the program's steps that change the project save it, as its own processing steps do)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest


def _plugin(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog

    from ppg_masonry import MasonryPlugin

    tasks = []
    window = SimpleNamespace(run_task=lambda title, job, done, **k: tasks.append((title, k)), pa=object())
    plugin = MasonryPlugin()
    plugin.context = SimpleNamespace(window=window, settings={}, save_settings=lambda: None,
                                     mark_modified=lambda: None, run=lambda *a: None)
    entry = {"id": "e1", "name": "face", "bounds": [0.0, 0.0, 4.0, 2.0]}
    monkeypatch.setattr(plugin, "_need_chunk", lambda: SimpleNamespace(data_dir=tmp_path, meta={}))
    monkeypatch.setattr(plugin, "_face", lambda: ({"id": "w1", "name": "wall"}, entry))
    monkeypatch.setattr(plugin, "_wall", lambda: {"id": "w1", "name": "wall"})
    monkeypatch.setattr(plugin, "_store", lambda: None)
    monkeypatch.setattr(plugin, "_ask", lambda *a, **k: {"scale": 0, "contours": True})
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "wall.ifc"), ""))
    return plugin, tasks


@pytest.mark.parametrize("action", ["_do_plate", "_do_export_all", "_do_ifc", "_do_qgis", "_do_save_pyarchinit"])
def test_outputs_do_not_save_the_project(action, monkeypatch, tmp_path):
    from pyarchinit_photogrammetry.io import qgis_link

    from ppg_masonry import ifc, walls

    plugin, tasks = _plugin(monkeypatch, tmp_path)
    monkeypatch.setattr(ifc, "wall_solids", lambda *a, **k: None)
    monkeypatch.setattr(qgis_link, "find_qgis", lambda: "qgis")
    monkeypatch.setattr(walls, "face_folder", lambda *a: tmp_path)
    monkeypatch.setattr(walls, "results", lambda *a: {})
    getattr(plugin, action)()
    assert len(tasks) == 1 and tasks[0][1].get("save") is False, tasks


def test_a_step_that_changes_the_project_saves_it(monkeypatch, tmp_path):
    plugin, tasks = _plugin(monkeypatch, tmp_path)
    plugin._do_shape()
    assert len(tasks) == 1 and tasks[0][1].get("save") is True

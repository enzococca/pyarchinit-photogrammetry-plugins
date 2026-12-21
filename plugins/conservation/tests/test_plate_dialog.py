"""*Tavola...* builds its form with the program's ParamDialog: every choice a (value, label) pair (plain strings
failed with "too many values to unpack (expected 2)"), and the scale chosen reaches the plate."""
from __future__ import annotations

from types import SimpleNamespace

import pytest


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _plugin(tmp_path, pick):
    """A plugin whose form is the real ParamDialog, filled by ``pick`` instead of the user."""
    from pyarchinit_photogrammetry.gui.dialogs import ParamDialog
    from PySide6.QtWidgets import QComboBox

    ran = []

    def ask(title, fields, intro="", **_k):
        dialog = ParamDialog(title, fields, None, intro)  # what raised before the dialog was even shown
        combo = dialog.widgets["scale"][1]
        assert isinstance(combo, QComboBox) and combo.count() > 1
        pick(combo)
        out = dialog.values()
        dialog.deleteLater()
        return out

    chunk = SimpleNamespace(data_dir=tmp_path, meta={})
    plugin = SimpleNamespace(_need_campaign=lambda: (chunk, {"id": "e1"}, {"id": "c1"}), _ask=ask,
                             context=SimpleNamespace(run=lambda title, job, done: ran.append(job)))
    return plugin, ran


def test_the_plate_form_builds_and_gives_the_scale(qapp, tmp_path, monkeypatch):
    from ppg_conservation import outputs, outputs_ui

    monkeypatch.setattr(outputs, "_stem", lambda ctx: "plate")
    monkeypatch.setattr(outputs, "_context", lambda chunk, cid: None)
    seen = []
    monkeypatch.setattr(outputs, "plate", lambda chunk, cid, folder, scale, **k: seen.append(scale) or {})

    plugin, ran = _plugin(tmp_path, lambda combo: combo.setCurrentIndex(0))  # automatic
    outputs_ui.do_plate(plugin)
    ran[-1](None)
    assert seen[-1] is None

    n = outputs.SCALES[1]
    plugin, ran = _plugin(tmp_path, lambda combo: combo.setCurrentIndex(combo.findText(f"1:{n}")))
    outputs_ui.do_plate(plugin)
    ran[-1](None)
    assert seen[-1] == n

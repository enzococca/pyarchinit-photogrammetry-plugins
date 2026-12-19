"""The restoration elevation in the pane: *Restauro: proponi* (its dialog, the proposals in the later campaign, the
refusals, the cancel) and *Prospetto di restauro* (the files, the stones chosen, what is left out or missing); losses and
restored parts drawn by hand."""
from __future__ import annotations

import copy
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the pane needs the program")
pytest.importorskip("PySide6")

import conservation_samples as S  # noqa: E402
from ppg_conservation import compare, records, restoration  # noqa: E402
from test_restoration_outputs import put_stones, stones  # noqa: E402
from test_restoration_propose import _inside, _relief  # noqa: E402
from test_restoration_unverified import repaint  # noqa: E402

Z0 = S.Z0
RAISED = (1.0, Z0 + 1.0, 2.0, Z0 + 1.6)
GONE = (3.0, Z0 + 0.5, 3.8, Z0 + 1.0)
ACCEPTED, REJECTED = 1, 0


def _changed(d, u, v):
    d[_inside(u, v, RAISED)] += 0.10
    d[_inside(u, v, GONE)] -= 0.10


@pytest.fixture
def bench(request, tmp_path, monkeypatch):
    """The program's window on the wall surveyed in 2017 and in 2024 (a part standing out, one further back), the
    plugin active, the later survey shown. The dialogs are the real ones, filled by ``b.fill(dialog)``."""
    import locale

    from PySide6.QtGui import QDesktopServices

    from ppg_conservation import ConservationPlugin
    from pyarchinit_photogrammetry.gui import dialogs
    from pyarchinit_photogrammetry.plugins import Context
    from test_plugin import _window

    path = getattr(request, "param", "plane") == "path"  # the wall traced on the plan
    if path:
        monkeypatch.setattr(S, "face", S.traced)
    numbers = locale.setlocale(locale.LC_NUMERIC)
    w, doc, ch, entry, errors, _infos = _window(tmp_path, monkeypatch)
    ch.label = "Muro 2017"
    other = S.add_l_chunk(doc, "Muro 2024") if path else S.second_chunk(doc, label="Muro 2024")
    built = compare.ensure_elevation(other, entry)
    plain = _relief(other, built)
    _relief(ch, entry, data=plain)
    _relief(other, built, _changed, data=plain)
    for c in (ch, other):
        S.put_marker(c, "T1", 1.0, Z0 + 0.5)
        S.put_marker(c, "T2", 3.0, Z0 + 2.5)
    plugin = ConservationPlugin()
    b = SimpleNamespace(w=w, doc=doc, ch=ch, entry=entry, other=other, built=built, errors=errors, plugin=plugin,
                        patch=monkeypatch, said=[], asked=[], chosen=[], opened=[], fill=lambda dialog: None,
                        answer=ACCEPTED, pick=lambda options: 0)

    def run_dialog(dialog):
        b.asked.append(dialog)
        b.fill(dialog)
        return b.answer(dialog) if callable(b.answer) else b.answer

    def choose(text, options):
        b.chosen.append((text, options))
        return b.pick(options)

    monkeypatch.setattr(dialogs.ParamDialog, "exec", run_dialog)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: b.opened.append(url.toLocalFile()))
    monkeypatch.setattr(plugin, "_message", lambda kind, text: b.said.append(text))
    monkeypatch.setattr(plugin, "_choose", choose)
    plugin.activate(Context("conservation", tmp_path / "plugin", window=w))
    b.pane = plugin.pane
    assert w._activate_chunk(other)

    def press(name):
        plugin._requested(name)
        w.runner.wait()

    b.request = press
    b.draw = lambda box: monkeypatch.setattr(
        plugin.context, "request_polygon",
        lambda done, cancelled=None, hint="": done(np.asarray(S.box(box).exterior.coords[:-1], float)))
    try:
        yield b
        assert not errors, errors
        plugin.deactivate()
        plugin.context.release()
    finally:
        w.setWindowModified(False)
        w.close()
        locale.setlocale(locale.LC_NUMERIC, numbers)


def _campaigns(b):
    """The campaigns of the two surveys, the later one open in the pane."""
    first = records.new_campaign(b.ch, b.entry["id"], date="2017-05-14", name="Rilievo 2017")
    second = records.new_campaign(b.other, b.built["id"], date="2024-05-14", name="Rilievo 2024")
    b.plugin.refresh_pane()
    assert b.pane.campaign_id() == second["id"]
    return first, second


def _set(dialog, name, value):
    _f, widget = dialog.widgets[name]
    if hasattr(widget, "findData"):
        assert widget.findData(value) >= 0, value
        widget.setCurrentIndex(widget.findData(value))
    elif hasattr(widget, "setChecked"):
        widget.setChecked(value)
    else:
        widget.setValue(value)


def test_the_actions_are_enabled_when_they_can_run(bench):
    b = bench
    propose, outputs = b.pane.buttons["restoration"], b.pane.buttons["restoration_outputs"]
    assert propose.text() == "Restauro: proponi" and outputs.text() == "Prospetto di restauro"
    assert propose.toolTip() and outputs.toolTip()
    assert not propose.isEnabled() and not outputs.isEnabled()  # no campaign
    records.new_campaign(b.other, b.built["id"], date="2024-05-14")
    b.plugin.refresh_pane()
    assert not propose.isEnabled() and outputs.isEnabled()  # nothing to compare with
    records.new_campaign(b.ch, b.entry["id"], date="2017-05-14")
    b.plugin.refresh_pane()
    assert propose.isEnabled() and outputs.isEnabled()


def test_the_dialog_fills_the_proposals(bench):
    b = bench
    first, second = _campaigns(b)
    records.new_campaign(b.ch, b.entry["id"], date="2012-01-01", name="Vecchio")
    b.request("restoration")
    dialog = b.asked[-1]
    assert dialog.windowTitle() == "Restauro: proponi" and list(dialog.widgets) == ["earlier", "later", "threshold"]
    earlier, later = dialog.widgets["earlier"][1], dialog.widgets["later"][1]
    assert earlier.currentText() == "«Muro 2017»: Rilievo 2017, 2017-05-14"  # the most recent before the open one
    assert later.currentText() == "«Muro 2024»: Rilievo 2024, 2024-05-14" and earlier.count() == later.count() == 3
    threshold = dialog.widgets["threshold"][1]
    assert (threshold.value(), threshold.minimum(), threshold.maximum()) == (3.0, 0.5, 50.0)
    found = records.features(b.other, second["id"], status="proposed")
    assert sorted(f["kind"] for f in found) == ["loss", "treatment"]
    assert all(f["pair"] == [first["id"], second["id"]] for f in found) and records.features(b.ch) == []
    assert b.pane.campaign_id() == second["id"] and b.pane.table.rowCount() == 2
    assert b.plugin._shown_eid() == b.built["id"] and "Proposte" in b.w.ortho_view.layers
    assert len(b.said) == 1 and "1 parte restaurata e 1 parte persa" in b.said[0] and "Accetta" in b.said[0]
    b.w.history.undo()
    assert records.features(b.other) == []


def test_the_earlier_campaign_offered_is_of_the_same_wall(bench):
    b = bench
    first, second = _campaigns(b)
    frame = dict(b.entry["frame"], origin=[x + 5.0 for x in b.entry["frame"]["origin"]])
    b.ch.meta["elevations"].append(dict(b.entry, id="nord", name="Prospetto nord", frame=frame))
    north = records.new_campaign(b.ch, "nord", date="2020-01-01", name="Nord")
    b.answer = REJECTED
    b.request("restoration")
    earlier = b.asked[-1].widgets["earlier"][1]
    assert earlier.currentData() == f"{b.ch.key}:{first['id']}"  # not the more recent one of another wall
    assert earlier.itemText(earlier.findData(f"{b.ch.key}:{north['id']}")).endswith("2020-01-01 (Prospetto nord)")


def test_the_later_campaign_of_another_chunk_is_shown(bench):
    b = bench
    first, second = _campaigns(b)
    assert b.w._activate_chunk(b.ch)
    assert b.pane.campaign_id() == first["id"]
    b.fill = lambda d: (_set(d, "earlier", f"{b.ch.key}:{first['id']}"),
                        _set(d, "later", f"{b.other.key}:{second['id']}"))
    b.request("restoration")
    assert b.w.chunk is b.other and b.pane.campaign_id() == second["id"] and b.pane.table.rowCount() == 2
    b.w.history.undo()
    assert records.features(b.other) == []


def _folders(chunk):
    return sorted(p.name for p in (chunk.data_dir / "elevations").iterdir())


def _model(chunk, offset):
    """The model of the wall made again, ``offset`` metres towards the viewer."""
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    verts, faces = S.wall_mesh(base=S.WORLD + np.array([0.0, -offset, 0.0]))
    path = write_mesh_ply(chunk.data_dir / "model_2.ply", chunk.to_internal(verts), np.asarray(faces), double=True)
    chunk._set_product("model", path)


def test_a_run_leaves_no_elevation_and_reads_the_model_as_it_is(bench):
    b = bench
    _first, second = _taller(b)
    before = [(copy.deepcopy(c.meta["elevations"]), _folders(c)) for c in (b.ch, b.other)]
    b.request("restoration")
    assert b.said[-1].startswith("Nessuna parte")
    assert [(c.meta["elevations"], _folders(c)) for c in (b.ch, b.other)] == before
    _model(b.ch, -0.10)  # the earlier wall 10 cm further back
    b.request("restoration")
    assert [(c.meta["elevations"], _folders(c)) for c in (b.ch, b.other)] == before
    (f,) = records.features(b.other, second["id"])
    assert restoration.state_of(f) == "restored" and f["extent"] > 15


def test_a_survey_is_not_compared_with_itself(bench):
    b = bench
    first, second = _campaigns(b)
    same = records.new_campaign(b.other, b.built["id"], date="2023-01-01", name="Altra")
    b.request("restoration")
    assert b.asked[-1].widgets["earlier"][1].currentData() == f"{b.ch.key}:{first['id']}"
    b.w.history.undo()
    assert records.features(b.other) == []
    before = copy.deepcopy((b.ch.meta, b.other.meta))
    b.fill = lambda d: _set(d, "earlier", f"{b.other.key}:{same['id']}")
    b.request("restoration")
    assert "stesso rilievo" in b.said[-1] and "a mano" in b.said[-1]
    assert (b.ch.meta, b.other.meta) == before
    records.remove_campaign(b.ch, first["id"])
    b.plugin.refresh_pane()
    assert not b.pane.buttons["restoration"].isEnabled()  # one survey only


def test_the_later_before_the_earlier_is_refused(bench):
    b = bench
    first, second = _campaigns(b)
    before = copy.deepcopy((b.ch.meta, b.other.meta))
    b.fill = lambda d: (_set(d, "earlier", f"{b.other.key}:{second['id']}"),
                        _set(d, "later", f"{b.ch.key}:{first['id']}"))
    b.request("restoration")
    assert len(b.said) == 1 and "2017-05-14" in b.said[0] and "2024-05-14" in b.said[0]
    b.fill = lambda d: _set(d, "earlier", f"{b.other.key}:{second['id']}")  # the same twice
    b.request("restoration")
    assert "due campagne diverse" in b.said[-1]
    assert (b.ch.meta, b.other.meta) == before


def test_nothing_found_is_said_plainly(bench):
    b = bench
    _first, second = _campaigns(b)
    b.fill = lambda d: _set(d, "threshold", 20.0)
    b.request("restoration")
    assert len(b.said) == 1 and b.said[0].startswith("Nessuna parte") and "20,0 cm" in b.said[0]
    assert records.features(b.other, second["id"]) == []


def _taller(b):
    """The later elevation 20 cm higher: the two are made again on the union of the faces."""
    e = compare.ensure_elevation(b.other, dict(b.entry, bounds=[0.0, Z0, S.WALL_LENGTH, Z0 + S.WALL_HEIGHT + 0.2]))
    first = records.new_campaign(b.ch, b.entry["id"], date="2017-05-14")
    second = records.new_campaign(b.other, e["id"], date="2024-05-14")
    b.plugin.refresh_pane()
    b.pane.select_elevation(e["id"])
    assert b.pane.campaign_id() == second["id"]
    return first, second


def test_a_cancel_leaves_no_change(bench, monkeypatch):
    b = bench
    _campaigns(b)
    b.answer = REJECTED  # the dialog closed
    before = copy.deepcopy((b.ch.meta, b.other.meta))
    b.request("restoration")
    assert (b.ch.meta, b.other.meta) == before and b.said == []
    b.answer = ACCEPTED  # the work stopped after the elevations on the union
    _taller(b)
    before = copy.deepcopy((b.ch.meta, b.other.meta))
    real = restoration.check_alignment

    def stopped(*args):
        assert (b.ch.meta["elevations"], b.other.meta["elevations"]) != \
            (before[0]["elevations"], before[1]["elevations"])
        b.w.runner.task.cancel()
        return real(*args)

    monkeypatch.setattr(restoration, "check_alignment", stopped)
    entries = len(b.w.history.entries)
    b.request("restoration")
    assert (b.ch.meta, b.other.meta) == before and b.said == []
    assert len(b.w.history.entries) == entries
    folders = [_folders(c) for c in (b.ch, b.other)]

    def half(chunk, entry, progress=None):
        (chunk.data_dir / "elevations" / "mezzo").mkdir()  # the files of a build that does not end
        b.w.runner.task.cancel()
        progress(0.5, "")

    monkeypatch.setattr(restoration, "ensure_elevation", half)
    b.request("restoration")
    assert (b.ch.meta, b.other.meta) == before and [_folders(c) for c in (b.ch, b.other)] == folders


def test_errors_are_readable(bench, monkeypatch):
    b = bench
    _taller(b)
    before = copy.deepcopy((b.ch.meta, b.other.meta))
    b.ch.markers[0].position = b.ch.to_internal((S.WORLD + [1.2, 0.0, 0.5])[None])[0]  # 20 cm away
    b.answer = lambda dialog: REJECTED if _is_question(dialog) else ACCEPTED
    b.request("restoration")
    assert "Allinea chunk" in _text(b.asked[-1]) and b.said == []
    assert (b.ch.meta, b.other.meta) == before  # the elevations made for a refused work go too
    b.ch._drop_product("model")
    b.request("restoration")
    assert "non ha un modello" in b.said[-1]
    records.add_feature(b.other, b.pane.campaign_id(), "loss", "LOSS.MATERIAL", S.box(GONE))

    def refused(*_a, **_k):
        raise PermissionError(13, "Permission denied", "/sola/lettura")

    monkeypatch.setattr(restoration, "restoration_outputs", refused)
    b.request("restoration_outputs")
    assert "/sola/lettura" in b.said[-1] and "scrivere" in b.said[-1] and "Errno" not in b.said[-1]

    def broken(*_a, **_k):
        raise RuntimeError("singular matrix")

    monkeypatch.setattr(restoration, "restoration_outputs", broken)
    b.request("restoration_outputs")
    assert b.said[-1] == "Il lavoro non è riuscito: singular matrix"


def _is_question(dialog):
    return "verificato" in dialog.windowTitle()


def _text(dialog):
    from PySide6.QtWidgets import QLabel

    return "\n".join(x.text() for x in dialog.findChildren(QLabel))


def _buttons(dialog):
    from PySide6.QtWidgets import QPushButton

    return {x.text(): x for x in dialog.findChildren(QPushButton)}


def _years_apart(b):
    """Two surveys nothing ties: the bounds of the elevations different, no marker, another face on the orthophoto, the
    later one 3 cm back with a noise of 5 cm and a part 30 cm forward. The elevations built are counted in ``b.built_now``."""
    from pyarchinit_photogrammetry.engine import elevation

    first, second = _taller(b)
    rng = np.random.default_rng(5)
    plain = elevation.build_elevation
    b.built_now = []

    def build(chunk, *args, **kwargs):
        entry = plain(chunk, *args, **kwargs)
        b.built_now.append(entry["id"])
        repaint(chunk, entry, seed=5)
        if chunk is b.other:
            _rebuilt(b.other, entry)
        return entry

    def _rebuilt(chunk, entry):
        def change(d, u, v):
            d += -0.03 + rng.normal(0.0, 0.05, d.shape)
            d[_inside(u, v, RAISED)] += 0.30
        _relief(chunk, entry, change)
        repaint(chunk, entry)

    b.ch.markers.clear()
    b.other.markers.clear()
    _rebuilt(b.other, next(e for e in b.other.meta["elevations"] if e["id"] == second["elevation"]))
    b.patch.setattr(elevation, "build_elevation", build)
    return first, second


def _state(b):
    return copy.deepcopy([(c.meta, _folders(c)) for c in (b.ch, b.other)])


def test_unverified_is_asked_and_cancelled(bench):
    b = bench
    _years_apart(b)
    before, entries, seen = _state(b), len(b.w.history.entries), []

    def look(dialog):
        if not _is_question(dialog):
            return
        dialog.show()
        buttons = _buttons(dialog)
        assert set(buttons) == {"Continua senza verifica", "Annulla"}
        assert buttons["Annulla"].isDefault() and not buttons["Continua senza verifica"].isDefault()
        assert not buttons["Continua senza verifica"].autoDefault()
        dialog.hide()
        seen.append([c.meta["elevations"] for c in (b.ch, b.other)] == [m["elevations"] for m, _f in before])

    b.fill = look
    b.answer = lambda dialog: REJECTED if _is_question(dialog) else ACCEPTED
    b.request("restoration")
    text = _text(b.asked[-1])
    assert "troppo debole" in text and "-2,9 cm" in text and "5,1 cm" in text and "13," in text and "3,0 cm" in text
    assert seen == [True]  # the project is as it was while the question waits too
    assert b.said == [] and _state(b) == before and len(b.w.history.entries) == entries and len(b.built_now) == 1


def test_unverified_accepted_with_the_advised_threshold(bench):
    b = bench
    _first, second = _years_apart(b)
    before = _state(b)

    def take(dialog):
        if _is_question(dialog):
            widget = dialog.widgets["threshold"][1]
            assert widget.count() == 2 and widget.itemData(0) == 3.0  # the chosen one can still be taken
            assert widget.currentIndex() == 1 and widget.currentData() == widget.itemData(1) > 12.0

    b.fill = take
    b.request("restoration")
    assert len(b.built_now) == 1 and len(b.asked) == 2  # the elevation on the union built once, asked once
    run, = records.restoration_runs(b.other, second["id"])
    assert run["threshold_cm"] == pytest.approx(13.0, abs=0.5) and run["alignment"]["ok"] is False
    f, = records.features(b.other, second["id"], status="proposed")
    assert restoration.state_of(f) == "restored" and "1 parte restaurata" in b.said[-1]
    assert [_folders(c) for c in (b.ch, b.other)] == [x for _m, x in before]
    assert [c.meta["elevations"] for c in (b.ch, b.other)] == [m["elevations"] for m, _x in before]
    b.w.history.undo()
    assert records.features(b.other) == [] and _state(b)[0] == before[0]


def test_a_threshold_high_enough_is_not_discussed(bench):
    b = bench
    _first, second = _years_apart(b)

    def fill(dialog):
        if _is_question(dialog):
            assert not dialog.widgets and "20,0 cm" in _text(dialog)
        else:
            _set(dialog, "threshold", 20.0)

    b.fill = fill
    b.request("restoration")
    run, = records.restoration_runs(b.other, second["id"])
    assert run["threshold_cm"] == 20.0


def test_the_accepted_work_cancelled_leaves_no_change(bench):
    b = bench
    _years_apart(b)
    before = _state(b)
    real = restoration.propose_restoration

    def stopped(*args, unverified=False, **kwargs):
        if unverified:
            b.w.runner.task.cancel()
        return real(*args, unverified=unverified, **kwargs)

    b.patch.setattr(restoration, "propose_restoration", stopped)
    b.request("restoration")
    assert len(b.asked) == 2 and b.said == [] and _state(b) == before
    run = b.plugin.context.run  # another work in the way of the second one
    b.patch.setattr(b.plugin.context, "run", lambda *args: False if len(b.asked) == 4 else run(*args))
    b.request("restoration")
    assert len(b.asked) == 4 and _state(b) == before


def test_the_question_in_english(bench, monkeypatch):
    from ppg_conservation import restoration_ui, texts

    monkeypatch.setattr(texts, "lang", lambda: "en")
    b = bench
    exc = restoration.Unverified("The check.", {"ok": False, "method": "phase"},
                                 {"median_cm": -3.0, "spread_cm": 5.0, "share": 0.84})
    assert restoration_ui.ask_unverified(b.plugin, exc, 3.0) == 13.0
    dialog = b.asked[-1]
    assert dialog.windowTitle() == "Alignment not verified" and "Continue without verification" in _buttons(dialog)
    text = _text(dialog)
    assert "The check." in text and "median" in text and "threshold of at least" in text
    exc.agreement = {"median_cm": None, "spread_cm": None, "share": 0.0}
    assert restoration_ui.ask_unverified(b.plugin, exc, 3.0) == 3.0
    assert "None" not in _text(b.asked[-1]) and not b.asked[-1].widgets


def test_outputs_cancelled_end_as_cancelled(bench, monkeypatch):
    from PySide6.QtWidgets import QApplication

    b = bench
    _first, second = _campaigns(b)
    records.add_feature(b.other, second["id"], "loss", "LOSS.MATERIAL", S.box(GONE))
    real = restoration.restoration_outputs

    def stopped(*args, **kwargs):
        b.w.runner.task.cancel()
        return real(*args, **kwargs)

    monkeypatch.setattr(restoration, "restoration_outputs", stopped)
    b.request("restoration_outputs")
    QApplication.processEvents()
    assert b.opened == [] and len(b.said) == 1 and "già scritti restano" in b.said[0]
    assert "restauro" in b.said[0]


@pytest.mark.parametrize("bench", ["plane", "path"], indirect=True)
def test_accepted_parts_go_into_the_five_files(bench):
    from pathlib import Path

    b = bench
    _first, second = _campaigns(b)
    b.request("restoration")
    b.pick = lambda options: None  # the proposals are said; the user stops
    b.request("restoration_outputs")
    assert "2 proposte" in b.chosen[-1][0] and b.chosen[-1][1] == ["Continua"]
    assert b.opened == [] and len(b.said) == 1
    b.request("accept_all")
    b.request("restoration_outputs")
    assert len(b.chosen) == 1 and len(b.asked) == 1  # nothing to ask any more
    folder = records.campaign_folder(b.other, b.built["id"], second["id"]) / "restauro"
    assert [Path(x) for x in b.opened] == [folder]
    assert sorted(p.suffix for p in folder.iterdir()) == [".dxf", ".pdf", ".pdf", ".svg", ".xlsx"]
    assert all(str(p) in b.said[-1] for p in folder.iterdir())


def test_the_stones_are_asked_only_when_there_is_a_choice(bench, monkeypatch):
    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    b = bench
    _campaigns(b)
    asked = []
    monkeypatch.setattr(restoration, "restoration_outputs", lambda doc, chunk, cid, stones_eid=None, **_k: asked.append(
        stones_eid) or {"svg": b.other.data_dir / "x.svg"})
    put_stones(b.other, b.built["id"], stones())
    b.request("restoration_outputs")  # the later survey's own stones are not the original ones
    assert asked == [] and b.asked == []
    left = "Pietre lasciate fuori: «Muro 2024»: Prospetto sud"
    assert left in b.said[-1] and "data precedente" in b.said[-1]
    lost = records.add_feature(b.other, b.pane.campaign_id(), "loss", "LOSS.MATERIAL", S.box(GONE))
    b.request("restoration_outputs")  # also when there is something to draw
    assert asked == [None] and left in b.said[-1]
    records.remove_feature(b.other, lost["id"])
    asked.clear()
    put_stones(b.ch, b.entry["id"], stones())
    b.request("restoration_outputs")
    box = b.asked[-1].widgets["stones"][1]
    assert box.count() == 2 and "Muro 2017" in box.currentText()  # the earlier survey's first
    assert asked == [b.entry["id"]]
    put_stones(b.other, b.built["id"], [])
    b.request("restoration_outputs")
    assert len(b.asked) == 1 and asked == [b.entry["id"]] * 2 and "Pietre lasciate" not in b.said[-1]


def test_stones_of_a_chunk_without_campaigns_go_by_its_date(bench):
    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    from ppg_conservation.restoration_ui import stones_choices

    b = bench
    c = records.new_campaign(b.other, b.built["id"], date="2024-05-14")
    put_stones(b.ch, b.entry["id"], stones())
    for date, original in (("2017-05-14", True), ("2027-05-14", False), (None, True)):
        b.ch.meta["date"] = date
        assert [x[2] for x in stones_choices(b.plugin, b.other, b.built, c)] == [original], date
    # another elevation of the campaign's own survey, the chunk dated some days before the campaign
    put_stones(b.ch, b.entry["id"], [])
    b.other.meta["date"] = "2024-05-10"
    wider = dict(b.built, id="wider", name="Prospetto largo", bounds=[0.0, Z0, S.WALL_LENGTH, Z0 + 4.0])
    b.other.meta["elevations"].append(wider)
    put_stones(b.other, "wider", stones())
    assert [(x[0], x[2]) for x in stones_choices(b.plugin, b.other, b.built, c)] == [("wider", False)]
    b.plugin.refresh_pane()
    b.request("restoration_outputs")
    assert b.opened == [] and "Pietre lasciate fuori: «Muro 2024»: Prospetto largo" in b.said[-1]
    assert "è del rilievo successivo, o è stato rilevato alla data della campagna o dopo" in b.said[-1]  # true here too


def test_nothing_to_draw_is_said(bench):
    b = bench
    _first, second = _campaigns(b)
    records.add_feature(b.other, second["id"], "treatment", "INT.REINTEGRATION", S.box(RAISED),
                        treatment={"technique": "INT.REINTEGRATION", "done": False})
    b.request("restoration_outputs")
    assert b.opened == [] and len(b.said) == 1
    for word in ("restaurat", "pietr", "ipotesi", "Eseguito"):
        assert word in b.said[0]


def test_a_loss_and_a_restored_part_drawn_by_hand(bench):
    b = bench
    _first, second = _campaigns(b)
    b.draw(GONE)
    b.pane.search.setText("perso")
    b.plugin._first_found()
    assert b.pane.term_code() == "LOSS.MATERIAL"
    b.request("area")
    lost = records.features(b.other, second["id"])[0]
    assert (lost["kind"], lost["code"], lost["status"]) == ("loss", "LOSS.MATERIAL", "accepted")
    assert restoration.state_of(lost) == "lost" and "Perso" in b.w.ortho_view.layers
    b.request("point")  # no note with it
    assert "Area" in b.said[-1] and len(records.features(b.other)) == 1
    b.draw(RAISED)
    b.fill = lambda d: (_set(d, "technique", "INT.REINTEGRATION"), _set(d, "done", True))
    b.request("treat_area")
    form = b.asked[-1]
    assert list(form.widgets)[:2] == ["technique", "done"]
    assert "restaurat" in form.widgets["done"][1].toolTip()
    assert restoration.state_of(records.features(b.other, second["id"])[1]) == "restored"


def test_the_loss_term_is_not_for_notes(bench):
    b = bench
    _first, second = _campaigns(b)
    with pytest.raises(ValueError):
        records.add_feature(b.other, second["id"], "note", "LOSS.MATERIAL", f"POINT (1 {Z0 + 1})")
    note = records.add_feature(b.other, second["id"], "note", "ISCS.CRUST", f"POINT (1 {Z0 + 1})")
    with pytest.raises(ValueError):
        records.update_feature(b.other, note["id"], code="LOSS.MATERIAL")
    b.plugin.refresh_pane()
    b.pane.select(note["id"])
    b.request("edit")
    box = b.asked[-1].widgets["code"][1]
    assert box.findData("ISCS.CRUST") >= 0 and box.findData("LOSS.MATERIAL") < 0


def test_english_labels(bench, monkeypatch):
    from ppg_conservation import pane, texts

    monkeypatch.setattr(texts, "lang", lambda: "en")
    p = pane.ConservationPane()
    assert p.buttons["restoration"].text() == "Restoration: propose"
    assert p.buttons["restoration_outputs"].text() == "Restoration elevation"

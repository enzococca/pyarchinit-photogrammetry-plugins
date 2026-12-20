"""What the features drawn on the 2D view say of themselves for the legend of a printed view (program with
``supports("plate-legend")``): the readable term, the state of the restoration; the original stones and the hypotheses
shown by a tick. With an older program the layers are those of before."""
from __future__ import annotations

import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the view is the program's")
pytest.importorskip("PySide6")

import conservation_samples as S  # noqa: E402
from ppg_conservation import layers, records, restoration  # noqa: E402
from test_restoration_outputs import put_hypothesis, put_stones, restored, stones  # noqa: E402
from test_restoration_ui import _campaigns, bench  # noqa: E402, F401

from pyarchinit_photogrammetry.plugins import Context  # noqa: E402

Z0 = S.Z0
RAISED = (1.0, Z0 + 1.0, 2.0, Z0 + 1.6)
GONE = (3.0, Z0 + 0.5, 3.8, Z0 + 1.0)
NEW = "plate-legend"
EXTRA = ("Originale (pietre)", "Ipotesi ricostruttive")


@pytest.fixture
def b(bench, monkeypatch):  # noqa: F811 - the fixture of the other module
    """The bench with a program that has, or not (``b.program(False)``), the legend of the drawings."""
    plain = Context.supports

    def program(new):
        monkeypatch.setattr(Context, "supports", lambda self, f: new if f == NEW else plain(self, f))
        bench.plugin.refresh_pane()

    bench.program = program
    program(True)
    return bench


def _features(b, pair):
    cid = pair[1]["id"]
    b.plugin._show(b.built)
    planned = {"technique": "INT.REINTEGRATION", "done": False}
    add = lambda *a, **k: records.add_feature(b.other, cid, *a, **k)  # noqa: E731
    return {"crust": add("decay", "ISCS.CRUST", S.box((0.1, Z0 + 0.1, 0.5, Z0 + 0.4))),
            "guess": add("decay", "ISCS.ALGA", S.box((0.6, Z0 + 0.1, 0.9, Z0 + 0.4)), status="proposed"),
            "done": restored(b.other, cid, S.box(RAISED), [p["id"] for p in pair]),
            "planned": add("treatment", "INT.REINTEGRATION", S.box((2.2, Z0 + 1.0, 2.6, Z0 + 1.4)), treatment=planned),
            "lost": add("loss", "LOSS.MATERIAL", S.box(GONE))}


def _attrs(b, fid):
    return next(a for lay in b.w.ortho_view.layers.values() for _i, _l, a in lay["features"] if a.get("fid") == fid)


def test_the_readable_term_in_two_languages_and_the_states(b):
    made = _features(b, _campaigns(b))
    b.plugin.refresh_pane()
    crust = _attrs(b, made["crust"]["id"])
    assert crust["code"] == "ISCS.CRUST" and "_state" not in crust
    it, en = crust["_legend"]
    assert "crosta" in it.lower() and en.lower() == "crust" and "ISCS" not in it + en
    assert [x.endswith(y) for x, y in zip(_attrs(b, made["guess"]["id"])["_legend"], (" (proposta)", " (proposed)"))] == [True] * 2
    for key, state in (("done", "restored"), ("lost", "lost")):  # the program has the words of the states
        attrs = _attrs(b, made[key]["id"])
        assert attrs["_state"] == state and "_legend" not in attrs
    planned = _attrs(b, made["planned"]["id"])
    assert "_state" not in planned and planned["_legend"][0].endswith("(da eseguire)")
    assert planned["_legend"][1].endswith("(to be done)")


def test_every_term_has_a_name(b):
    from ppg_conservation.vocabulary import load

    vocab = load(b.other)
    for term in vocab.terms():
        feature = {"kind": term.kind, "code": term.code, "status": "accepted", "treatment": {"done": True}, "pair": None}
        said = layers.words(vocab, feature)
        assert said.get("_state") or (len(said["_legend"]) == 2 and all(x.strip() and term.code not in x for x in said["_legend"]))


def test_with_an_older_program_the_layers_are_those_of_before(b):
    pair = _campaigns(b)
    made = _features(b, pair)
    b.pane.states.setChecked(True)
    put_hypothesis(b.other, "USVs101", (1.0, Z0 + 2.0, 4.0, Z0 + 3.5))
    b.program(False)
    for rec in made.values():
        assert not {"_legend", "_state"} & set(_attrs(b, rec["id"]))  # a "_" would make the layer one of the program's
    assert b.pane.states.isHidden()
    b.pane.states.setChecked(False)
    b.pane.states.setChecked(True)
    assert not set(EXTRA) & set(b.w.ortho_view.layers)


def test_original_and_hypotheses_shown_by_a_tick(b):
    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    pytest.importorskip("trimesh")
    pair = _campaigns(b)
    _features(b, pair)
    put_stones(b.ch, b.entry["id"], stones())
    put_hypothesis(b.other, "USVs101", (1.0, Z0 + 2.0, 4.0, Z0 + 3.5))
    b.plugin.refresh_pane()
    view = b.w.ortho_view
    assert not b.pane.states.isHidden() and not b.pane.states.isChecked()
    assert not set(EXTRA) & set(view.layers)  # off: the view is not crowded
    b.pane.states.setChecked(True)
    assert len(view.layers[EXTRA[0]]["features"]) == len(stones())
    item, label, attrs = view.layers[EXTRA[1]]["features"][0]
    assert label.text() == "USVs101" and item.pen().style().name == "DashLine" and item.brush().color().alpha() == 0
    assert attrs["_state"] == "hypothesis" and attrs["_legend"] == ("Ipotesi", "Hypothesis")
    stone = view.layers[EXTRA[0]]["features"][0][2]
    assert stone["_state"] == "original" and stone["_legend"] == ("Originale (pietre)", "Original (stones)")
    order = list(view.layer_order)
    assert order.index(EXTRA[0]) < order.index("Degrado") < order.index(EXTRA[1])  # the stones under, the hypotheses over
    b.pane.states.setChecked(False)
    assert not set(EXTRA) & set(view.layers) and "Degrado" in view.layers
    b.pane.states.setChecked(True)
    b.plugin.deactivate()
    assert not set(EXTRA) & set(view.layers)


def test_the_meshes_are_read_again_only_when_something_changed(b, monkeypatch):
    pytest.importorskip("trimesh")
    _campaigns(b)
    put_hypothesis(b.other, "USVs101", (1.0, Z0 + 2.0, 4.0, Z0 + 3.5))
    count, plain = [], restoration.overlays
    monkeypatch.setattr(restoration, "overlays", lambda *a, **k: count.append(1) or plain(*a, **k))
    b.pane.states.setChecked(True)
    b.plugin.refresh_pane()
    b.plugin.refresh_pane()
    assert len(count) == 1
    put_hypothesis(b.other, "USVs102", (0.2, Z0 + 2.0, 0.8, Z0 + 3.0))
    b.plugin.refresh_pane()
    assert len(count) == 2 and len(b.w.ortho_view.layers[EXTRA[1]]["features"]) == 2


def test_nothing_to_show_is_said_and_a_failure_does_not_stop_the_view(b, monkeypatch):
    made = _features(b, _campaigns(b))
    b.said.clear()
    b.pane.states.setChecked(True)
    assert "pietre" in b.said[-1] and "ipotesi" in b.said[-1]
    said = len(b.said)
    b.plugin.refresh_pane()
    assert len(b.said) == said  # once, at the tick

    def broken(*_a, **_k):
        raise OSError("disk gone")

    monkeypatch.setattr(restoration, "overlays", broken)
    put_hypothesis(b.other, "USVs101", (1.0, Z0 + 2.0, 4.0, Z0 + 3.5))
    b.plugin.refresh_pane()
    assert _attrs(b, made["crust"]["id"]) and not set(EXTRA) & set(b.w.ortho_view.layers)


def test_a_printed_view_has_the_four_states(b):
    """With the program's own legend, when it has one."""
    dt = pytest.importorskip("pyarchinit_photogrammetry.gui.drawn_things")
    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    from pyarchinit_photogrammetry.gui import view_prints as vp
    from pyarchinit_photogrammetry.io import print_sheet as ps

    _features(b, _campaigns(b))
    put_stones(b.ch, b.entry["id"], stones())
    put_hypothesis(b.other, "USVs101", (1.0, Z0 + 2.0, 4.0, Z0 + 3.5))
    b.pane.states.setChecked(True)
    view = b.w.ortho_view
    shown = vp.shown(view, None, b.built)
    sheet = dt.with_legend(ps.Sheet(paper="A3", scale=50, **shown.sheet_fields()), dt.DrawnThings(view), shown)
    said = {g.key: [e.text for e in g.entries] for g in sheet.drawings.groups}
    assert [x[1] for x in said["states"]] == ["Original (stones)", "Restored", "Lost", "Hypothesis"]
    assert not any("ISCS" in x[0] or "INT." in x[0] for x in said["areas"])

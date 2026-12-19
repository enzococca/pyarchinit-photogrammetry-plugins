"""What a restoration elevation must not say: that two surveys agree when one elevation is older than the alignment, that
parts accepted without a verified alignment come from a verified comparison, that a part drawn as a line is not there."""
from __future__ import annotations

import copy
import re

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the two faces are the program's elevations")

import conservation_samples as S  # noqa: E402
from ppg_conservation import compare, outputs, records, report, restoration  # noqa: E402
from ppg_conservation.records import NotReady  # noqa: E402
from test_restoration_outputs import _states, svg_of, wall  # noqa: E402
from test_restoration_propose import BLOCK, SECOND, _geom, _moved, _pair, _relief  # noqa: E402
from test_restoration_report import pages, words  # noqa: E402

Z0 = S.Z0
CAVEAT = "Allineamento non verificato"


# ---------------------------------------------------------------- an elevation older than the alignment
def _align(chunk, metres=0.10):
    """The chunk moved ``metres`` along y, as the program's *Align chunks* moves it: its elevations stay as they were."""
    move = np.eye(4)
    move[1, 3] = metres
    chunk.transform = move @ chunk.transform


@pytest.mark.parametrize("which", [0, 1])
@pytest.mark.parametrize("bounds", ["the same", "other"])
def test_an_elevation_made_before_the_alignment_is_refused(tmp_path, which, bounds):
    ch, a, other, b = _pair(tmp_path)
    if bounds == "other":
        e = compare.ensure_elevation(other, dict(ch.meta["elevations"][0], bounds=[0.0, Z0, 6.0, Z0 + 3.2]))
        b = records.new_campaign(other, e["id"], date="2024-06-14")["id"]
    moved = (ch, other)[which]
    _align(moved)
    before = copy.deepcopy((ch.meta, other.meta))
    for work in (restoration.restoration_grids, restoration.propose_restoration):
        for unverified in (False, True):
            with pytest.raises(NotReady, match="da rifare") as refused:
                work(ch, a, b, other=other, unverified=unverified)
            assert not isinstance(refused.value, restoration.Unverified)
            assert f"«{moved.label}»" in str(refused.value) and "Prospetto sud" in str(refused.value)
            assert f"«{(other, ch)[which].label}»" not in str(refused.value)
    assert (ch.meta, other.meta) == before  # nothing built for it


def test_the_comparison_refuses_it_too(tmp_path):
    ch, a, other, b = _pair(tmp_path)
    _align(other)
    with pytest.raises(NotReady, match="da rifare"):
        compare.compare(ch, a, b, other=other)
    assert not (ch.data_dir / "conservation").exists()
    # two campaigns on one elevation: one raster, nothing to align
    second = records.new_campaign(other, other.meta["elevations"][0]["id"], date="2025-05-14")["id"]
    assert compare.compare(other, b, second)["alignment"]["method"] == "same"


def test_an_elevation_without_a_stamp_is_not_refused(tmp_path):
    ch, a, other, b = _pair(tmp_path, change_b=_moved(BLOCK, 0.05))
    for c in (ch, other):
        c.meta["elevations"][0].pop("built_in", None)
    assert len(restoration.propose_restoration(ch, a, b, other=other)["restored"]) == 1


def test_a_stale_elevation_on_the_union_is_not_used(tmp_path):
    ch, a, other, b = _pair(tmp_path)
    first = ch.meta["elevations"][0]
    union = dict(first, bounds=[0.0, Z0, 6.0, Z0 + 3.2])
    old = compare.ensure_elevation(ch, union)
    old["built_in"] = np.diag([1.0, 1.0, 1.0, 1.0]).tolist()  # of before an alignment
    _relief(ch, old, lambda d, u, v: d.__iadd__(0.5))
    e = compare.ensure_elevation(other, union)
    b = records.new_campaign(other, e["id"], date="2024-06-14")["id"]
    g = restoration.restoration_grids(ch, a, b, other=other)
    assert g.entry_a["id"] not in (old["id"], first["id"])
    assert abs(np.nanmedian(g.diff_cm)) < 1.0
    assert compare.find_elevation(ch, union)["id"] == g.entry_a["id"]  # the one to use first


# ---------------------------------------------------------------- where the accepted parts come from
def _not_aligned(*chunks, apart=0.04):
    """A third marker, ``apart`` m from its twin: the check refuses; 0: it agrees again."""
    for c in chunks:
        for m in [m for m in c.markers if m.label == "T3"]:
            c.markers.remove(m)
    S.put_marker(chunks[0], "T3", 2.0, Z0 + 1.0)
    S.put_marker(chunks[1], "T3", 2.0, Z0 + 1.0, du=apart)


def _two_blocks(tmp_path):
    return _pair(tmp_path, change_b=lambda d, u, v: (_moved(BLOCK, 0.10)(d, u, v), _moved(SECOND, 0.10)(d, u, v)))


def _text(tmp_path, other, b) -> str:
    return words(pages(restoration.restoration_report(other.document, other, b, tmp_path / "out"))[1])


FROM_UNVERIFIED = "da un confronto precedente il cui allineamento NON era verificato"


@pytest.mark.parametrize("threshold", [3.0, 4.0])
def test_unverified_then_verified(tmp_path, threshold):
    ch, a, other, b = _two_blocks(tmp_path)
    _not_aligned(ch, other)
    first = restoration.propose_restoration(ch, a, b, other=other, unverified=True)["restored"]
    records.accept(other, first[:1])
    _not_aligned(ch, other, apart=0.0)
    second = restoration.propose_restoration(ch, a, b, other=other, threshold_cm=threshold)["restored"]
    records.accept(other, second)
    run, = records.restoration_runs(other, b)
    assert run["alignment"]["ok"] is True and run["proposals"] == second and run["unverified"] == first[:1]
    assert restoration.unverified_parts(other, b) == set(first[:1])
    text = _text(tmp_path, other, b)
    assert "verificato con 3 marker" in text and "1 parte proposta da questo confronto e accettata" in text
    assert f"1 parte accettata viene {FROM_UNVERIFIED}" in text and "non sono registrati" not in text
    for again in (2.0, 2.0, 5.0):  # across any number of reruns
        restoration.propose_restoration(ch, a, b, other=other, threshold_cm=again)
        assert restoration.unverified_parts(other, b) == set(first[:1])
    records.remove_feature(other, first[0])
    restoration.propose_restoration(ch, a, b, other=other)
    assert records.restoration_runs(other, b)[0]["unverified"] == []
    assert FROM_UNVERIFIED not in _text(tmp_path, other, b)


def test_verified_then_unverified(tmp_path):
    ch, a, other, b = _two_blocks(tmp_path)
    first = restoration.propose_restoration(ch, a, b, other=other)["restored"]
    records.accept(other, first[:1])
    _not_aligned(ch, other)
    second = restoration.propose_restoration(ch, a, b, other=other, unverified=True)["restored"]
    run, = records.restoration_runs(other, b)
    assert run["proposals"] == second and run["unverified"] == []
    assert restoration.unverified_parts(other, b) == set()  # none accepted yet
    records.accept(other, second)
    assert restoration.unverified_parts(other, b) == set(second)
    text = _text(tmp_path, other, b)
    assert "1 parte proposta da questo confronto e accettata" in text and "accettato dall'operatore" in text
    assert "1 parte accettata da un confronto precedente" in text and FROM_UNVERIFIED not in text
    # unverified again, with the same settings: those accepted stay of the unverified comparison
    restoration.propose_restoration(ch, a, b, other=other, unverified=True)
    run, = records.restoration_runs(other, b)
    assert run["proposals"] == second and restoration.unverified_parts(other, b) == set(second)


def test_a_record_of_before_the_list(tmp_path):
    ch, a, other, b = _two_blocks(tmp_path)
    records.accept(other, restoration.propose_restoration(ch, a, b, other=other)["restored"])
    run, = records.restoration_runs(other, b)
    del run["unverified"], run["alignment"]["ok"]
    assert restoration.unverified_parts(other, b) == set()
    restoration.propose_restoration(ch, a, b, other=other)
    assert len(records.restoration_runs(other, b)[0]["proposals"]) == 2  # still of the same comparison


# ---------------------------------------------------------------- the parts drawn as lines
def _line(chunk, cid, coords, code="INT.REINTEGRATION", done=True, pair=None):
    from shapely.geometry import LineString

    return records.add_feature(chunk, cid, "treatment", code, LineString(coords), pair=pair,
                               treatment={"technique": code, "done": done})


def test_restored_lines_are_counted(tmp_path):
    doc, _ch, a, other, b = wall(tmp_path)
    area = _states(restoration.restoration_outputs(doc, other, b["id"], tmp_path / "o1"))["Restaurato"]
    assert area["Linee"] == 0 and area["Lunghezza (m)"] is None
    assert "unghezza" not in words(pages(tmp_path / "o1" / next(p.name for p in (tmp_path / "o1").glob("*relazione.pdf")))[1])
    _line(other, b["id"], [(1.0, Z0 + 1.0), (3.0, Z0 + 1.0)])
    _line(other, b["id"], [(1.0, Z0 + 2.0), (1.0, Z0 + 2.5)], code="INT.REPOINTING", done=False, pair=[a["id"], b["id"]])
    _line(other, b["id"], [(4.0, Z0 + 2.0), (4.0, Z0 + 2.9)], done=False)  # still to do: no state
    made = restoration.restoration_outputs(doc, other, b["id"], tmp_path / "o2")
    row = _states(made)["Restaurato"]
    assert row["Linee"] == 2 and row["Lunghezza (m)"] == pytest.approx(2.5)
    assert (row["Parti"], row["Area (m²)"]) == (area["Parti"], area["Area (m²)"])
    assert _states(made)["Perso"]["Linee"] == 0 and _states(made)["Originale"]["Linee"] is None
    text = words(pages(made["report"])[1])
    assert "Linee" in text and "Lunghezza (m)" in text and "2,50" in text
    assert "2 parti restaurate disegnate a linea" in text and "non nell'area" in text


def test_only_a_line_is_not_none(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    b = records.new_campaign(ch, entry["id"], date="2024-05-14")
    _line(ch, b["id"], [(1.0, Z0 + 1.0), (3.0, Z0 + 1.0)])
    made = restoration.restoration_outputs(doc, ch, b["id"], tmp_path / "out")
    row = _states(made)["Restaurato"]
    assert row["Parti"] == 0 and row["Linee"] == 1 and row["Area (m²)"] is None and not row["Note"]
    assert row["Campagna successiva"] == b["name"]
    text = words(pages(made["report"])[1])
    assert "1 parte restaurata disegnata a linea" in text and "Nessuna parte restaurata o persa accettata" not in text
    table = restoration.states_table(doc, ch, b["id"], [])
    flow = report.text_pages(doc, ch, b["id"], [], table)
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    for fig in flow:  # the two columns more leave the table within its sheet
        renderer = FigureCanvasAgg(fig).get_renderer()
        assert all(x.get_window_extent(renderer).x1 <= fig.bbox.width - 17.5 * fig.dpi / 25.4 for x in fig.texts)


# ---------------------------------------------------------------- the caveat outside the report
def _accepted(tmp_path, unverified):
    ch, a, other, b = _two_blocks(tmp_path)
    if unverified:
        _not_aligned(ch, other)
    got = restoration.propose_restoration(ch, a, b, other=other, unverified=unverified)
    records.accept(other, got["restored"])
    return ch, a, other, b


def _dxf_texts(path) -> list:
    import ezdxf

    return [e.dxf.text for e in ezdxf.readfile(path).modelspace().query("TEXT")]


@pytest.mark.parametrize("unverified", [True, False])
def test_the_caveat_is_on_every_file(tmp_path, unverified):
    ch, a, other, b = _accepted(tmp_path, unverified)
    _not_aligned(ch, other, apart=0.0)  # a verified comparison since does not change where the parts come from
    restoration.propose_restoration(ch, a, b, other=other)
    made = restoration.restoration_outputs(other.document, other, b, tmp_path / "out")
    assert svg_of(made).count(CAVEAT) == int(unverified)
    assert words(pages(made["pdf"])[0]).count(CAVEAT) == int(unverified)
    assert words(pages(made["report"])[0]).count(CAVEAT) == int(unverified)
    assert sum(CAVEAT in x for x in _dxf_texts(made["dxf"])) == int(unverified)
    states = _states(made)
    assert (CAVEAT.lower() in (states["Restaurato"]["Note"] or "").lower()) == unverified
    assert "2 parti" in (states["Restaurato"]["Note"] or "") or not unverified
    assert CAVEAT.lower() not in (states["Perso"]["Note"] or "").lower()
    assert CAVEAT not in svg_of(outputs.plate(other, b, tmp_path / "o", formats=("svg",)))  # the ordinary plate
    assert not any(CAVEAT in x for x in _dxf_texts(outputs.dxf(other, b, tmp_path / "o.dxf")))


def test_no_caveat_for_parts_by_hand(tmp_path):
    ch, a, other, b = _two_blocks(tmp_path)
    _not_aligned(ch, other)
    restoration.propose_restoration(ch, a, b, other=other, unverified=True)  # none accepted
    records.add_feature(other, b, "loss", "LOSS.MATERIAL", S.box(BLOCK), pair=[a, b])
    made = restoration.restoration_outputs(other.document, other, b, tmp_path / "out")
    assert CAVEAT not in svg_of(made) and not any(CAVEAT in x for x in _dxf_texts(made["dxf"]))


def test_the_caveat_in_english(tmp_path, monkeypatch):
    from pyarchinit_photogrammetry.gui import i18n

    _ch, _a, other, b = _accepted(tmp_path, True)
    monkeypatch.setattr(i18n, "current", lambda: "en")
    made = restoration.restoration_outputs(other.document, other, b, tmp_path / "out")
    assert "Alignment not verified" in svg_of(made) and any("Alignment not verified" in x for x in _dxf_texts(made["dxf"]))


# ---------------------------------------------------------------- not verified, or found not aligned
@pytest.mark.parametrize("found, apart", [
    ({"method": "markers", "shift_px": 4.0, "shift_m": 0.04, "markers": 3}, "4,0 cm"),
    ({"method": "phase", "shift_px": 5.0, "shift_m": 0.05, "markers": 0, "response": 0.4}, "5,0 pixel"),
    ({"method": "phase", "shift_px": None, "shift_m": None, "markers": 0}, None),
    ({"method": "phase", "shift_px": 812.0, "shift_m": 8.12, "markers": 0, "response": 0.009}, None)])
def test_a_measured_gap_is_not_called_unverified(found, apart, monkeypatch):
    from pyarchinit_photogrammetry.gui import i18n

    run = {"alignment": {"ok": False, **found}, "threshold_cm": 3.0}
    text = report._accepted(run)
    assert ("ha trovato i due rilievi NON allineati" in text) == bool(apart)
    assert ("NON è stato verificato" in text) == (not apart) and "accettato dall'operatore" in text
    assert apart is None or re.search(re.escape(apart), text)
    monkeypatch.setattr(i18n, "current", lambda: "en")
    text = report._accepted(run)
    assert ("found the two surveys NOT aligned" in text) == bool(apart)
    assert ("was NOT verified" in text) == (not apart) and "accepted by the operator" in text

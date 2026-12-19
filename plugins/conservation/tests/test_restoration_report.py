"""The report of a restoration elevation: the plate on an A4 page, then the campaigns compared, the method with the
threshold and the alignment it was really made with, the areas of the states and the hypotheses with their epochs."""
from __future__ import annotations

import copy
import json
import re
import sys
import time

import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the outputs live on the program's elevations")
pytest.importorskip("trimesh", reason="the meshes of the hypotheses")
pypdf = pytest.importorskip("pypdf", reason="the pages are read back")

import conservation_samples as S  # noqa: E402
from ppg_conservation import outputs, records, restoration  # noqa: E402
from ppg_conservation import plate as plate_mod  # noqa: E402
from test_restoration_outputs import HYPOTHESIS, LOST, STATES, TOP, Z0, lost, put_hypothesis, restored, wall  # noqa: E402
from test_restoration_propose import BLOCK, SECOND, _moved, _pair  # noqa: E402

A4 = (210.0, 297.0)


OLDER = "1 parte accettata da un confronto precedente fra le stesse campagne, i cui parametri non sono registrati."


def pages(path) -> list:
    return pypdf.PdfReader(str(path)).pages


def words(page) -> str:
    """The text of a page on one line."""
    return " ".join(page.extract_text().split())


def size(page) -> tuple:
    return tuple(float(x) * 25.4 / 72.0 for x in (page.mediabox.width, page.mediabox.height))


def proposed(tmp_path, **more):
    """Two aligned surveys compared, a part restored and one lost: ``(doc, earlier, campaign, later, campaign, ids)``."""
    ch, a, other, b = _pair(tmp_path, change_b=lambda d, u, v: (_moved(BLOCK, 0.10)(d, u, v),
                                                                _moved(SECOND, -0.10)(d, u, v)))
    got = restoration.propose_restoration(ch, a, b, other=other, **more)
    return ch.document, ch, a, other, b, got


# ---------------------------------------------------------------- the pages
def test_report_two_pages_a4(tmp_path):
    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, _ch, _a, other, b = wall(tmp_path)
    path = restoration.restoration_report(doc, other, b["id"], tmp_path / "out")
    found = pages(path)
    assert path.suffix == ".pdf" and len(found) == 2
    assert all(size(p) == pytest.approx(A4, abs=0.1) for p in found)
    # the first is the plate on an A4, vector: the same texts, the four states in the legend
    over = restoration.overlays(doc, other, b["id"])
    made = outputs.plate(other, b["id"], tmp_path / "o", formats=("pdf",), overlays=over, paper="A4")
    assert words(found[0]) == words(pages(made["pdf"])[0]).replace("2017-05-14", "14/05/2017").replace(
        "2024-05-14", "14/05/2024")  # the dates as that of the print
    assert all(x in words(found[0]) for x in STATES)
    # at the largest standard scale that fits
    n = made["scale"]
    u0, v0, u1, v1 = made["bounds"]
    assert n in plate_mod.SCALES and f"Scala 1:{n}" in words(found[0])
    larger = plate_mod.SCALES[plate_mod.SCALES.index(n) - 1]
    grown = plate_mod.figure(other, b["id"], larger, overlays=over, paper="A4")[0].get_size_inches() * 25.4
    assert grown[0] > A4[0] + 0.1 or grown[1] > A4[1] + 0.1  # the next one does not
    # the second: campaigns and hypotheses
    text = words(found[1])
    for x in ("Prospetto", "Rilievo 2017", "14/05/2017", "Rilievo 2024", "14/05/2024", "USVs101"):
        assert x in text, x
    assert "stampata il " + time.strftime("%d/%m/%Y") in words(found[0])
    assert not re.search(r"\d{4}-\d\d-\d\d", words(found[0]) + text)
    # the default folder is that of the other outputs
    default = restoration.restoration_report(doc, other, b["id"])
    assert default.parent == records.campaign_folder(other, b["elevation"], b["id"]) / "restauro"


def test_report_states_table_matches_xlsx(tmp_path):
    import openpyxl

    from ppg_conservation.texts import num

    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, _ch, _a, other, b = wall(tmp_path)
    made = restoration.restoration_outputs(doc, other, b["id"], tmp_path / "out")
    assert set(made) == {"svg", "pdf", "dxf", "xlsx", "report"} and made["report"].parent == made["xlsx"].parent
    sheet = openpyxl.load_workbook(made["xlsx"])["Stati"]
    head, *rows = [list(r) for r in sheet.iter_rows()]
    col = [c.value for c in head].index("Area (m²)")
    text = words(pages(made["report"])[1])
    at = -1
    for row, names in zip(rows, restoration.STATES.values()):
        assert row[0].value in names
        decimals = len(row[col].number_format.partition(".")[2])
        line = f"{names[0]} / {names[1]} {row[1].value} "
        line += f"{row[2].value} " if row[2].value is not None else "– "
        line += num(row[col].value, decimals)
        assert text.index(line) > at, line
        at = text.index(line)
    assert f"{num(2.25, decimals)} (ipotetica)" in text
    assert "totale" not in text.replace("non sommata ad alcun totale", "")


def test_a_long_wall_turns_the_drawing_only(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    b = records.new_campaign(ch, entry["id"], date="2024-05-14")
    lost(ch, b["id"], S.box((40.0, Z0, 41.0, Z0 + 1.0)), None)
    lost(ch, b["id"], S.box((1.0, Z0, 2.0, Z0 + 1.0)), None)
    first, *_strips, second = pages(restoration.restoration_report(doc, ch, b["id"], tmp_path / "out"))
    assert size(first) == pytest.approx(A4[::-1], abs=0.1) and size(second) == pytest.approx(A4, abs=0.1)
    assert "Scala 1:200" in words(first)  # 1:250 upright
    made = outputs.plate(ch, b["id"], tmp_path / "o", formats=("pdf",), overlays=[], paper="A4")
    assert made["scale"] == 250 and size(pages(made["pdf"])[0]) == pytest.approx(A4, abs=0.1)  # the plate as before


def test_many_hypotheses_flow_on_more_pages(tmp_path, monkeypatch):
    doc, ch, entry = S.face(tmp_path)
    b = records.new_campaign(ch, entry["id"], date="2024-05-14", name="Campagna " + "lunghissima " * 8 + "fine")
    lost(ch, b["id"], S.box(LOST), None)
    names = [f"USVs{i:03d}" for i in range(90)]
    names[40] = "USVs040_" + "x" * 200 + "_coda"
    names[41] = "USVs041 " + "muro di recinto " * 20 + "coda"
    monkeypatch.setattr(restoration, "hypothesis_outlines", lambda *_a: [
        {"name": n, "epoch": "Fase I" if i % 2 else None, "colour": "#CC6633", "outline": S.box(HYPOTHESIS),
         "chunk": "x"} for i, n in enumerate(names)])
    found = pages(restoration.restoration_report(doc, ch, b["id"], tmp_path / "out"))
    assert len(found) > 2 and all(size(p) == pytest.approx(A4, abs=0.1) for p in found)
    text = "".join("".join(p.extract_text().split()) for p in found[1:])
    for n in names:
        assert text.count(n.replace(" ", "")) == 1, n
    assert all("Epoca" in words(p) for p in found[2:])  # the head of the table again
    assert f"pagina 2 di {len(found)}" in words(found[1])
    _inside_the_margins(doc, ch, b["id"])


def _inside_the_margins(doc, ch, cid):
    """Nothing written on the pages after the plate is out of the margins, no text over another."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    from ppg_conservation import report

    layers = restoration.overlays(doc, ch, cid)
    for fig in report.text_pages(doc, ch, cid, layers, restoration.states_table(doc, ch, cid, layers)):
        renderer = FigureCanvasAgg(fig).get_renderer()
        w, h = fig.bbox.width, fig.bbox.height
        boxes = [x.get_window_extent(renderer) for x in fig.texts]
        mm = fig.dpi / 25.4
        for b in boxes:
            assert b.x0 >= 17.5 * mm and b.x1 <= w - 17.5 * mm and b.y0 >= 8 * mm and b.y1 <= h - 17.0 * mm
        for i, p in enumerate(boxes):
            for q in boxes[i + 1:]:
                assert min(p.x1, q.x1) - max(p.x0, q.x0) < 0.5 or min(p.y1, q.y1) - max(p.y0, q.y0) < 0.5


def test_pages_have_no_overlaps(tmp_path):
    doc, _ch, _a, other, b = wall(tmp_path)
    _inside_the_margins(doc, other, b["id"])


# ---------------------------------------------------------------- the method
def test_the_method_is_the_one_used(tmp_path):
    doc, _ch, a, other, b, got = proposed(tmp_path, threshold_cm=4.5, min_area_m2=0.03)
    (run,) = records.store(other)["restoration_runs"]
    assert run["pair"] == [a, b] and run["threshold_cm"] == 4.5 and run["min_area_m2"] == 0.03
    assert run["resolution"] == pytest.approx(S.RESOLUTION) and re.match(r"\d{4}-\d\d-\d\d", run["date"])
    assert run["alignment"]["method"] == "markers" and run["alignment"]["markers"] == 2
    assert run["alignment"]["shift_m"] == pytest.approx(0.0, abs=1e-6)
    records.accept(other, got["restored"] + got["lost"])
    text = words(pages(restoration.restoration_report(doc, other, b, tmp_path / "out"))[1])
    assert "4,5 cm" in text and "0,03 m²" in text and "2 marker" in text and "limite 1 cm" in text
    assert "2 parti proposte da questo confronto e accettate" in text and "disegnate a mano" not in text


def test_the_run_is_kept_with_the_project(tmp_path):
    import pyarchinit_photogrammetry as ppg

    doc, _ch, _a, other, b, got = proposed(tmp_path, threshold_cm=4.5)
    records.accept(other, got["lost"])
    run = records.store(other)["restoration_runs"]
    json.dumps(run)
    doc.save()
    again = ppg.Document.open(doc.path)
    later = next(c for c in again.chunks if c.label == other.label)
    assert later.meta["conservation"]["restoration_runs"] == run
    assert "4,5 cm" in words(pages(restoration.restoration_report(again, later, b, tmp_path / "out"))[1])


def test_a_rerun_replaces_the_record(tmp_path):
    doc, ch, a, other, b, got = proposed(tmp_path, threshold_cm=4.5)
    records.accept(other, got["restored"])
    second = restoration.propose_restoration(ch, a, b, other=other, threshold_cm=2.0)
    records.accept(other, second["lost"])
    (run,) = records.store(other)["restoration_runs"]
    assert run["threshold_cm"] == 2.0
    # the part accepted at the first threshold is not said to come from the second
    text = words(pages(restoration.restoration_report(doc, other, b, tmp_path / "out"))[1])
    assert "2,0 cm" in text and "1 parte proposta da questo confronto e accettata" in text
    assert OLDER in text and "altri parametri" not in text
    # with the same settings it is
    restoration.propose_restoration(ch, a, b, other=other, threshold_cm=2.0)
    text = words(pages(restoration.restoration_report(doc, other, b, tmp_path / "out"))[1])
    assert "1 parte proposta da questo confronto e accettata" in text


@pytest.mark.parametrize("sequence", ["back to the first threshold", "accepted before the record"])
def test_settings_of_an_earlier_run_are_not_guessed(tmp_path, sequence):
    """Those settings may well be the same as the last run's: the report only says that they are not recorded."""
    doc, ch, a, other, b, got = proposed(tmp_path)
    records.accept(other, got["restored"])
    if sequence == "accepted before the record":
        del other.meta["conservation"]["restoration_runs"]
    else:
        restoration.propose_restoration(ch, a, b, other=other, threshold_cm=2.0)
    restoration.propose_restoration(ch, a, b, other=other)
    text = words(pages(restoration.restoration_report(doc, other, b, tmp_path / "out"))[1])
    assert OLDER in text and "altri parametri" not in text


def test_the_holes_filled_are_a_setting_too(tmp_path):
    doc, ch, a, other, b, got = proposed(tmp_path)
    records.accept(other, got["restored"])
    restoration.propose_restoration(ch, a, b, other=other, fill_holes_m2=0.5)
    assert records.restoration_runs(other, b)[0]["fill_holes_m2"] == 0.5
    assert OLDER in words(pages(restoration.restoration_report(doc, other, b, tmp_path / "out"))[1])


def test_absent_may_be_not_surveyed(tmp_path, monkeypatch):
    from pyarchinit_photogrammetry.gui import i18n

    doc, _ch, _a, other, b, _got = proposed(tmp_path)
    text = words(pages(restoration.restoration_report(doc, other, b, tmp_path / "out"))[1])
    assert "c'è dove prima non c'era (o non era rilevato)" in text and "non c'è più (o non è rilevato)" in text
    assert "larghezza minima 3 cm" in text  # 3 cells of 1 cm, more than 2 cm
    assert "Nessuna parte restaurata o persa accettata" in text and "non indicano una campagna" not in text
    monkeypatch.setattr(i18n, "current", lambda: "en")
    text = words(pages(restoration.restoration_report(doc, other, b, tmp_path / "en"))[1])
    assert "nothing was before (or was not surveyed)" in text and "no longer there (or not surveyed)" in text


def test_the_campaign_of_the_stones_is_listed(tmp_path):
    from test_restoration_outputs import put_stones, stones

    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, _ch, _a, other, b = wall(tmp_path)
    entry = other.meta["elevations"][0]
    records.new_campaign(other, entry["id"], date="2020-03-09", name="Rilievo 2020")
    put_stones(other, entry["id"], stones()[:3])
    text = words(pages(restoration.restoration_report(doc, other, b["id"], tmp_path / "o", entry["id"]))[1])
    listed = text[text.index("Campagne confrontate"):text.index("Metodo")]
    assert "Rilievo 2017 14/05/2017" in listed and "Rilievo 2020 09/03/2020" in listed


def test_without_a_pdf_backend_only_the_report_is_missing(tmp_path, monkeypatch, caplog):
    from ppg_conservation import report

    doc, _ch, _a, other, b = wall(tmp_path)
    with monkeypatch.context() as m:
        m.setitem(sys.modules, "matplotlib.backends.backend_pdf", None)  # importing it fails
        made = restoration.restoration_outputs(doc, other, b["id"], tmp_path / "out")
    assert "report" not in made and made["xlsx"].exists() and "relazione non scritta" in caplog.text

    def broken(*_a, **_k):
        raise ImportError("something else")

    monkeypatch.setattr(report, "text_pages", broken)  # any other fault is not hidden
    with pytest.raises(ImportError, match="something else"):
        restoration.restoration_outputs(doc, other, b["id"], tmp_path / "out2")


# ---------------------------------------------------------------- long walls
def long_wall(tmp_path, monkeypatch):
    """A wall of 75 m traced on the plan, round a corner, with its stones: ``(doc, chunk, later campaign id)``."""
    from test_restoration_outputs import put_stones, stones

    monkeypatch.setattr(S, "L_A", 50.0)
    monkeypatch.setattr(S, "L_B", 25.0)
    doc, ch, entry = S.traced(tmp_path, 0.05)
    a = records.new_campaign(ch, entry["id"], date="2017-05-14", name="Rilievo 2017")
    b = records.new_campaign(ch, entry["id"], date="2024-05-14", name="Rilievo 2024")
    put_stones(ch, entry["id"], stones(length=75.0))
    pair = [a["id"], b["id"]]
    restored(ch, b["id"], S.box((20.0, TOP - 0.5, 30.0, TOP)), pair)  # cut by the first strip
    lost(ch, b["id"], S.box((70.0, Z0 + 1.0, 71.0, Z0 + 1.6)), pair)  # on the last only
    put_hypothesis(ch, "USVs7", (5.0, TOP, 8.0, TOP + 1.0))  # on the first only
    return doc, ch, b["id"]


def test_a_long_wall_has_an_overview_and_strips(tmp_path, monkeypatch):
    pytest.importorskip("ppg_masonry", reason="the stones are the masonry plugin's")
    doc, ch, cid = long_wall(tmp_path, monkeypatch)
    found = list(pages(restoration.restoration_report(doc, ch, cid, tmp_path / "out")))
    strips = [p for p in found if re.search(r"Tratto \d di \d", words(p))]
    assert found[1:4] == strips and len(found) == 5  # 75 m, 26.1 m a page at most
    assert all(size(p) == pytest.approx(A4[::-1], abs=0.1) for p in strips)
    assert all("Scala 1:100 " in words(p) for p in strips)
    ranges = []
    for i, p in enumerate(strips, 1):
        assert f"Tratto {i} di 3" in words(p)
        ranges.append([float(x.replace(",", ".")) for x in re.search(r"u da ([-−\d,]+) a ([\d,]+) m",
                                                                     words(p)).groups()])
    assert ranges[0][0] <= 0.0 and ranges[-1][1] >= 75.0
    assert all(p[1] - q[0] == pytest.approx(0.5, abs=0.011) for p, q in zip(ranges, ranges[1:]))
    # the states of each strip in its legend
    states = [[x in words(p) for x in STATES] for p in strips]
    assert states == [[True, True, False, True], [True, True, False, False], [True, False, True, False]]
    # the overview: the whole wall, the strips marked over it
    first = words(found[0])
    assert "Tratti 1-3 alle pagine 2-4, scala 1:100" in first and all(x in first for x in STATES)
    assert "pagina 5 di 5" in words(found[4]) and size(found[4]) == pytest.approx(A4, abs=0.1)


def test_a_higher_long_wall_takes_the_next_scale(tmp_path, monkeypatch):
    doc, ch, entry = S.face(tmp_path)
    b = records.new_campaign(ch, entry["id"], date="2024-05-14")
    lost(ch, b["id"], S.box((0.0, Z0, 100.0, Z0 + 15.0)), None)  # 15 m: too high for 1:100 in landscape
    found = pages(restoration.restoration_report(doc, ch, b["id"], tmp_path / "out"))
    strips = [p for p in found if "Tratto " in words(p)]
    assert len(strips) == 2 and all("Scala 1:200 " in words(p) for p in strips)


def test_a_short_wall_has_no_strips(tmp_path):
    doc, _ch, _a, other, b = wall(tmp_path)
    found = pages(restoration.restoration_report(doc, other, b["id"], tmp_path / "out"))
    assert len(found) == 2 and "Tratt" not in words(found[0])


def test_a_refused_comparison_leaves_the_record(tmp_path):
    _doc, ch, a, other, b, _got = proposed(tmp_path, threshold_cm=4.5)
    before = copy.deepcopy(other.meta["conservation"])
    S.put_marker(other, "T3", 2.0, Z0 + 1.0, du=0.5)
    S.put_marker(ch, "T3", 2.0, Z0 + 1.0)
    with pytest.raises(records.NotReady):
        restoration.propose_restoration(ch, a, b, other=other, threshold_cm=2.0)
    assert other.meta["conservation"] == before


def test_parts_by_hand_have_no_threshold(tmp_path):
    doc, _ch, _a, other, b = wall(tmp_path)
    before = copy.deepcopy(other.meta["conservation"])
    text = words(pages(restoration.restoration_report(doc, other, b["id"], tmp_path / "out"))[1])
    assert "2 parti restaurate o perse disegnate a mano" in text
    assert "oglia" not in text and "llineamento" not in text
    assert other.meta["conservation"] == before and "restoration_runs" not in before  # an old project as it was


def test_a_run_and_parts_by_hand(tmp_path):
    doc, _ch, a, other, b, got = proposed(tmp_path)
    records.accept(other, got["lost"])
    restored(other, b, S.box((4.0, Z0 + 1.0, 4.5, Z0 + 1.5)), None)
    restored(other, b, S.box((5.0, Z0 + 1.0, 5.5, Z0 + 1.5)), [a, b])
    text = words(pages(restoration.restoration_report(doc, other, b, tmp_path / "out"))[1])
    assert "3,0 cm" in text and "1 parte proposta da questo confronto e accettata" in text
    assert "2 parti restaurate o perse disegnate a mano" in text


def test_proposals_with_no_record_say_so(tmp_path):
    doc, _ch, _a, other, b, got = proposed(tmp_path)
    records.accept(other, got["lost"])
    del other.meta["conservation"]["restoration_runs"]
    text = words(pages(restoration.restoration_report(doc, other, b, tmp_path / "out"))[1])
    assert "1 parte accettata da un confronto" in text and "non sono registrati" in text and "3,0 cm" not in text


def test_a_removed_campaign_takes_its_runs(tmp_path):
    _doc, _ch, _a, other, b, _got = proposed(tmp_path)
    records.remove_campaign(other, b)
    assert records.store(other)["restoration_runs"] == []


def test_the_report_in_english(tmp_path, monkeypatch):
    from pyarchinit_photogrammetry.gui import i18n

    doc, _ch, _a, other, b, got = proposed(tmp_path)
    records.accept(other, got["lost"])
    put_hypothesis(other, "USVs101", HYPOTHESIS)
    monkeypatch.setattr(i18n, "current", lambda: "en")
    path = restoration.restoration_report(doc, other, b, tmp_path / "out")
    text = words(pages(path)[1])
    assert "3.0 cm" in text and "(hypothetical)" in text and "Perso / Lost" in text and "2 markers" in text
    assert "successiva" not in text and "Soglia" not in text


@pytest.mark.parametrize("found, said", [
    ({"method": "same", "shift_px": 0.0, "shift_m": 0.0, "markers": 0}, "stesso rilievo"),
    ({"method": "phase", "shift_px": 0.44, "shift_m": 0.0044, "markers": 0}, "0,4 pixel, 0,4 cm (limite 2 pixel)"),
    ({"method": "markers", "shift_px": 0.3, "shift_m": 0.003, "markers": 1}, "1 marker visto sulle due facce")])
def test_the_alignment_in_words(found, said):
    from ppg_conservation import report

    assert said in report._alignment(found)


def test_a_word_wider_than_its_column_is_broken():
    lines = plate_mod._fit("muro " + "x" * 100, 30.0, 8)
    assert "".join(lines) == "muro" + "x" * 100
    assert all(plate_mod._text_mm(x, 8) <= 30.0 for x in lines)

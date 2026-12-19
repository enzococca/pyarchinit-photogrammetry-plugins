"""Two surveys whose alignment cannot be verified (years apart, no marker in common, the wall rebuilt): refused as before
unless the operator accepts it; how far the two reliefs agree is measured in every run, kept with it and written in the
report. The data are never moved."""
from __future__ import annotations

import copy
import json

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the two faces are the program's elevations")

import conservation_samples as S  # noqa: E402
from ppg_conservation import compare, records, report, restoration  # noqa: E402
from ppg_conservation.records import NotReady  # noqa: E402
from test_restoration_propose import BLOCK, _geom, _iou, _moved, _pair, _relief  # noqa: E402
from test_restoration_report import pages, words  # noqa: E402

Z0 = S.Z0


def repaint(chunk, entry, seed=8):
    """Another face altogether on the orthophoto: nothing a phase correlation can find."""
    import rasterio

    from pyarchinit_photogrammetry.engine.elevation import elevation_paths

    with rasterio.open(elevation_paths(chunk, entry)[0], "r+") as dst:
        rgb = np.random.default_rng(seed).integers(60, 200, (3, dst.height, dst.width))
        dst.write(np.concatenate([rgb, np.full((1,) + rgb.shape[1:], 255)]).astype(np.uint8))


def years_apart(tmp_path, metres=0.30, offset=-0.03, spread=0.05):
    """Two surveys with no marker in common and nothing alike in the orthophotos, the later face ``offset`` m from the
    earlier with noise of ``spread`` m, and ``BLOCK`` rebuilt ``metres`` forward."""
    rng = np.random.default_rng(5)

    def change(d, u, v):
        d += offset + rng.normal(0.0, spread, d.shape)
        _moved(BLOCK, metres)(d, u, v)

    ch, a, other, b = _pair(tmp_path, change_b=change)
    for c in (ch, other):
        c.markers.clear()
    repaint(other, other.meta["elevations"][0])
    return ch, a, other, b


def test_refused_unless_accepted(tmp_path):
    ch, a, other, b = years_apart(tmp_path)
    before = copy.deepcopy((ch.meta, other.meta))
    for work in (restoration.restoration_grids, restoration.propose_restoration):
        with pytest.raises(restoration.Unverified, match="troppo debole") as refused:
            work(ch, a, b, other=other)
        assert isinstance(refused.value, NotReady)
        assert refused.value.alignment["method"] == "phase" and refused.value.alignment["ok"] is False
        found = refused.value.agreement
        assert found["median_cm"] == pytest.approx(-3.0, abs=0.2) and found["spread_cm"] == pytest.approx(5.0, abs=0.2)
        assert 0.94 < found["share"] < 0.98  # BLOCK, 3 % of the wall, is farther
    assert (ch.meta, other.meta) == before
    raw = _relief(other, other.meta["elevations"][0]).copy()
    g = restoration.restoration_grids(ch, a, b, other=other, unverified=True)
    assert g.alignment["ok"] is False and g.agreement == found
    assert np.nanmedian(g.diff_cm) == pytest.approx(-3.0, abs=0.3)  # not moved onto the other
    assert np.array_equal(raw, _relief(other, other.meta["elevations"][0]), equal_nan=True)


def test_accepted_proposes_and_records(tmp_path):
    ch, a, other, b = years_apart(tmp_path)
    advised = restoration.advised_threshold(restoration.restoration_grids(ch, a, b, other=other, unverified=True).agreement)
    assert advised == pytest.approx(13.0, abs=0.5)
    out = restoration.propose_restoration(ch, a, b, other=other, threshold_cm=advised, unverified=True)
    assert len(out["restored"]) == 1 and out["lost"] == []
    assert _iou(_geom(other, out["restored"][0]), BLOCK) > 0.95
    run, = records.restoration_runs(other, b)
    json.dumps(run)
    assert run["alignment"]["ok"] is False and run["alignment"]["method"] == "phase"
    assert run["alignment"]["response"] < compare.PHASE_MIN_RESPONSE and "message" not in run["alignment"]
    assert run["agreement"]["median_cm"] == pytest.approx(-3.0, abs=0.2) and run["threshold_cm"] == advised


def test_accepted_with_markers_apart(tmp_path):
    ch, a, other, b = _pair(tmp_path, change_b=_moved(BLOCK, 0.10))
    S.put_marker(ch, "T3", 2.0, Z0 + 1.0)
    S.put_marker(other, "T3", 2.0, Z0 + 1.0, du=0.04)
    with pytest.raises(restoration.Unverified, match="T3"):
        restoration.propose_restoration(ch, a, b, other=other)
    out = restoration.propose_restoration(ch, a, b, other=other, unverified=True)
    assert len(out["restored"]) == 1
    run, = records.restoration_runs(other, b)
    assert run["alignment"]["ok"] is False and run["alignment"]["shift_m"] == pytest.approx(0.04, abs=1e-3)


def test_different_systems_always_refused(tmp_path):
    ch, a, other, b = _pair(tmp_path)
    other.crs = "EPSG:32632"
    with pytest.raises(NotReady, match="sistemi diversi") as refused:
        restoration.propose_restoration(ch, a, b, other=other, unverified=True)
    assert not isinstance(refused.value, restoration.Unverified) and records.restoration_runs(other, b) == []


def test_the_comparison_still_refuses(tmp_path):
    ch, a, other, b = years_apart(tmp_path)
    with pytest.raises(NotReady, match="troppo debole"):
        compare.compare(ch, a, b, other=other)


def test_a_verified_run_measures_too(tmp_path):
    ch, a, other, b = _pair(tmp_path, change_b=_moved(BLOCK, 0.05))
    restoration.propose_restoration(ch, a, b, other=other, unverified=True)  # nothing to accept: verified all the same
    run, = records.restoration_runs(other, b)
    assert run["alignment"]["ok"] is True
    assert run["agreement"] == {"median_cm": pytest.approx(0.0, abs=0.01), "spread_cm": pytest.approx(0.0, abs=0.01),
                                "share": pytest.approx(1.0)}
    text = words(pages(restoration.restoration_report(ch.document, other, b, tmp_path / "out"))[1])
    assert "verificato con 2 marker" in text and "NON verificato" not in text


def test_the_agreement_of_two_reliefs():
    diff = np.array([[1.0, 2.0, 3.0, 24.0], [25.0, -80.0, np.nan, np.nan]], np.float32)
    found = restoration.agreement(diff)
    assert found == {"median_cm": pytest.approx(2.5), "spread_cm": pytest.approx(1.4826), "share": pytest.approx(4 / 6)}
    assert all(type(x) is float for x in found.values())
    assert restoration.advised_threshold(found) == pytest.approx(5.5)  # 5.47, to the mm above
    for none in (np.full((2, 2), np.nan), np.full((2, 2), 40.0)):
        found = restoration.agreement(none)
        assert found == {"median_cm": None, "spread_cm": None, "share": 0.0}
        assert restoration.advised_threshold(found) is None


# ---------------------------------------------------------------- the report
@pytest.mark.parametrize("language, said, never", [
    ("it", ("NON è stato verificato", "accettato dall'operatore", "troppo debole", "mediana", "-2,9 cm", "dispersione",
            "Soglia usata: 15,5 cm"), "verificato sulle ortofoto"),
    ("en", ("was NOT verified", "accepted by the operator", "too weak", "median", "-2.9 cm", "spread",
            "Threshold used: 15.5 cm"), "checked on the orthophotos")])
def test_the_report_says_it_was_not_verified(tmp_path, monkeypatch, language, said, never):
    from pyarchinit_photogrammetry.gui import i18n

    ch, a, other, b = years_apart(tmp_path)
    restoration.propose_restoration(ch, a, b, other=other, threshold_cm=15.5, unverified=True)
    monkeypatch.setattr(i18n, "current", lambda: language)
    text = words(pages(restoration.restoration_report(ch.document, other, b, tmp_path / "out"))[1])
    for x in said:
        assert x in text, (x, text)
    assert never not in text


@pytest.mark.parametrize("found, said", [
    ({"method": "markers", "shift_px": 4.0, "shift_m": 0.04, "markers": 3}, "3 marker visti sulle due facce: scarto "
     "massimo 4,0 cm, oltre il limite di 1 cm"),
    ({"method": "phase", "shift_px": None, "shift_m": None, "markers": 0}, "troppo poco in comune"),
    ({"method": "phase", "shift_px": 812.0, "shift_m": 8.12, "markers": 0, "response": 0.009}, "troppo debole (0,009"),
    ({"method": "phase", "shift_px": 5.0, "shift_m": 0.05, "markers": 0, "response": 0.4}, "5,0 pixel, 5,0 cm, oltre "
     "il limite di 2 pixel")])
def test_what_the_check_found_in_words(found, said):
    run = {"alignment": {"ok": False, **found}, "threshold_cm": 3.0}
    for measured in (None, {"median_cm": None, "spread_cm": None, "share": 0.0},
                     {"median_cm": -3.0, "spread_cm": 5.0, "share": 0.84}):
        text = report._accepted(dict(run, agreement=measured) if measured else run)
        assert said in text and "Soglia usata: 3,0 cm" in text and "None" not in text
        assert ("84 %" in text) == bool(measured and measured["share"])
    if found.get("response") == 0.009:
        assert "812" not in text  # a shift nothing stands for


def test_a_record_from_before_the_measure(tmp_path):
    ch, a, other, b = _pair(tmp_path, change_b=_moved(BLOCK, 0.05))
    restoration.propose_restoration(ch, a, b, other=other)
    run, = records.store(other)["restoration_runs"]
    del run["agreement"], run["alignment"]["ok"]
    text = words(pages(restoration.restoration_report(ch.document, other, b, tmp_path / "out"))[1])
    assert "verificato con 2 marker" in text and "NON" not in text
    restoration.propose_restoration(ch, a, b, other=other)  # and a run on top of it

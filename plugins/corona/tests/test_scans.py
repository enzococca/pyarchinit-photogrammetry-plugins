"""The scans: names, camera systems, corners from NITF IGEOLO, GCPs or the USGS metadata, footprints and pairs."""
from __future__ import annotations

import pytest
import synth

from ppg_corona import scans


def test_names_of_the_usgs_scans():
    n = scans.parse_name("ds1117-9999da502.ntf")
    assert (n.mission, n.pass_id, n.camera, n.frame) == (1117, "9999", "aft", 502)
    assert n.entity == "DS1117-9999DA502" and n.system == "KH-4B"
    f = scans.parse_name("/a/b/DS1001-9998DF503_503_reg_cut.img")
    assert (f.mission, f.camera, f.frame, f.system) == (1001, "forward", 503, "KH-4A")
    assert scans.parse_name("DS009031-999DF501_a.tif").system == "KH-4"
    assert scans.parse_name("DS1001-9998DA504a_part.img").part == "a"
    assert scans.parse_name("DS1001-9998DA504_b.tif").part == "b" and f.part == ""
    assert scans.parse_name("holiday.jpg") is None
    assert scans.parse_name("DS1200-9999DA502.ntf").system == ""  # not a CORONA KH-4 mission


def test_systems_and_their_sources():
    for name in ("KH-4", "KH-4A", "KH-4B"):
        s = scans.SYSTEMS[name]
        assert s["focal_m"] == pytest.approx(0.6096)
        assert s["convergence_deg"] == pytest.approx(30.0)
        assert s["sources"]
    assert scans.SYSTEMS["KH-4B"]["resolution_m"] < scans.SYSTEMS["KH-4A"]["resolution_m"] < scans.SYSTEMS["KH-4"]["resolution_m"]


def test_pitch_from_the_width_of_the_scan():
    assert scans.pitch_of(108000) == pytest.approx(7e-6)  # 7 µm: the frame is ~757 mm long
    assert scans.pitch_of(54400) == pytest.approx(14e-6)
    assert scans.pitch_of(108000, override=12e-6) == pytest.approx(12e-6)


def test_igeolo_in_degrees_minutes_seconds_and_decimal():
    c = scans.parse_igeolo(synth.igeolo(synth.FWD_CORNERS), "G")
    for got, want in zip(c, synth.FWD_CORNERS):
        assert got == pytest.approx(want, abs=2e-4)
    text = "201530N0100000E" * 4
    assert scans.parse_igeolo(text, "G")[0] == pytest.approx((10.0, 20.258333), abs=1e-6)
    geocentric = scans.parse_igeolo(text, "C")[0]  # NITF 2.0: 0.125 degrees more in geodetic latitude here
    assert geocentric[0] == pytest.approx(10.0) and geocentric[1] - 20.258333 == pytest.approx(0.1252, abs=2e-3)
    d = scans.parse_igeolo("+20.300+010.000+20.550+012.400-20.400+012.420+20.150-010.020", "D")
    assert d[0] == pytest.approx((10.0, 20.3)) and d[2] == pytest.approx((12.42, -20.4)) and d[3][0] == pytest.approx(-10.02)
    s = scans.parse_igeolo("200000S0100000W" * 4, "G")
    assert s[0] == pytest.approx((-10.0, -20.0))
    with pytest.raises(ValueError):
        scans.parse_igeolo("short", "G")


def test_a_nitf_scan_and_its_corners(tmp_path):
    p = synth.write_nitf(tmp_path / "DS1117-9999DF501.ntf", synth.FWD_CORNERS)
    s = scans.read_scan(p)
    assert s.name.camera == "forward" and (s.width, s.height) == (160, 12)
    assert s.corners_source == "igeolo"
    for got, want in zip(s.corners, synth.FWD_CORNERS):
        assert got == pytest.approx(want, abs=2e-3)  # IGEOLO keeps seconds of arc
    assert s.footprint.area > 0 and s.system == "KH-4B"


def test_geotiff_scans_with_gcps_or_the_usgs_metadata(tmp_path):
    p = synth.write_tif(tmp_path / "DS1117-9999DA502.tif", synth.AFT_CORNERS)
    s = scans.read_scan(p)
    assert s.corners_source == "gcp" and s.corners[1] == pytest.approx(synth.AFT_CORNERS[1])
    bare = synth.write_tif(tmp_path / "DS1117-9999DA504.tif")
    with pytest.raises(scans.NoCorners):
        scans.read_scan(bare)
    # the metadata table of Earth Explorer pasted beside the scan
    (tmp_path / "DS1117-9999DA504.txt").write_text(
        "Entity ID\tDS1117-9999DA504\nAcquisition Date\t1967/05/20\nCamera Type\tAft\n"
        "NW Corner Lat dec\t20.31\nNW Corner Long dec\t10.03\nNE Corner Lat dec\t20.56\nNE Corner Long dec\t12.43\n"
        "SE Corner Lat dec\t20.41\nSE Corner Long dec\t12.44\nSW Corner Lat dec\t20.16\nSW Corner Long dec\t10.05\n")
    s = scans.read_scan(bare)
    assert s.corners_source == "metadata" and s.date == "1967-05-20"
    assert s.corners[0] == pytest.approx((10.03, 20.31))
    given = scans.read_scan(bare, corners=synth.FAR_CORNERS)
    assert given.corners_source == "given" and given.corners[2] == pytest.approx(synth.FAR_CORNERS[2])


def test_the_nitf_date_is_the_scanning_not_the_photograph(tmp_path):
    p = synth.write_nitf(tmp_path / "DS1117-9999DF501.ntf", synth.FWD_CORNERS)
    assert scans.read_scan(p).date is None  # IDATIM is when the film was scanned (2002), never shown as the date


def test_pairs_of_fore_and_aft_frames(tmp_path):
    f = scans.read_scan(synth.write_nitf(tmp_path / "DS1117-9999DF501.ntf", synth.FWD_CORNERS))
    a = scans.read_scan(synth.write_nitf(tmp_path / "DS1117-9999DA502.ntf", synth.AFT_CORNERS, seed=1))
    far = scans.read_scan(synth.write_nitf(tmp_path / "DS1117-9999DA505.ntf", synth.FAR_CORNERS, seed=2))
    other_fwd = scans.read_scan(synth.write_nitf(tmp_path / "DS1117-9999DF503.ntf", synth.FAR_CORNERS, seed=3))
    pairs = scans.find_pairs([a, f, far, other_fwd])
    assert [(p.forward.name.frame, p.aft.name.frame) for p in pairs] == [(501, 502), (503, 505)]
    assert pairs[0].overlap > 0.9
    assert scans.find_pairs([f, a], min_overlap=0.999) == []
    assert scans.find_pairs([f]) == []


def test_frames_of_two_passes_are_no_pair(tmp_path):
    f = scans.read_scan(synth.write_nitf(tmp_path / "DS1117-9999DF501.ntf", synth.FWD_CORNERS))
    a = scans.read_scan(synth.write_nitf(tmp_path / "DS1117-9998DA502.ntf", synth.AFT_CORNERS))
    assert scans.overlap_of(f, a) > 0.9 and scans.find_pairs([f, a]) == []  # another pass: another day


def test_a_piece_of_a_scan_is_refused(tmp_path):
    p = synth.write_tif(tmp_path / "DS1117-9999DA502_b.tif", synth.AFT_CORNERS)
    with pytest.raises(scans.PartOfScan, match="whole frame"):
        scans.read_scan(p)

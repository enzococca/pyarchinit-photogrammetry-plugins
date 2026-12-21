"""The area of a site: a box of a few km, in UTM or the projected system of the chunk, snapped to the grid, inside
the ground both frames cover."""
from __future__ import annotations

import pytest
import synth

from ppg_corona import area, scans


def test_utm_zone_of_a_point():
    assert area.utm_epsg(9.19, 45.46) == 32632
    assert area.utm_epsg(-70.6, -33.4) == 32719
    assert area.utm_epsg(179.9, 0.1) == 32660
    assert area.utm_epsg(-180.0, 10.0) == 32601


def test_a_box_from_its_centre_snapped_to_the_grid():
    b = area.box_from_centre(11.2, 20.35, 8500, 9000)
    assert b.crs == "EPSG:32632"
    assert b.width >= 8500 and b.height >= 9000 and b.width < 8520 and b.height < 9020
    for v in (b.xmin, b.ymin, b.xmax, b.ymax):
        assert v % 10 == pytest.approx(0)
    lon, lat = b.centre_lonlat()
    assert (lon, lat) == pytest.approx((11.2, 20.35), abs=2e-4)
    assert b.projwin() == [f"{b.xmin:.1f}", f"{b.ymin:.1f}", f"{b.xmax:.1f}", f"{b.ymax:.1f}"]


def test_a_box_from_bounds_and_a_wider_box():
    b = area.box_from_bounds(500003, 3000499, 508504, 3009500, "EPSG:32632")
    assert (b.xmin, b.ymin, b.xmax, b.ymax) == (500000, 3000490, 508510, 3009500)
    w = b.expanded(2000)
    assert (w.xmin, w.ymax) == (498000, 3011500) and w.crs == b.crs
    with pytest.raises(ValueError):
        area.box_from_bounds(10, 10, 5, 20, "EPSG:32632")
    with pytest.raises(ValueError):
        area.box_from_bounds(0, 0, 1000, 1000, "EPSG:4326")  # not in metres


def test_halves_for_the_check():
    b = area.box_from_bounds(0, 0, 8000, 6000, "EPSG:32632")
    west, east = b.halves("x")
    assert (west.xmax, east.xmin) == (4000, 4000) and west.ymin == 0 and east.xmax == 8000
    south, north = b.halves("y")
    assert (south.ymax, north.ymin) == (3000, 3000)


def test_the_processing_system():
    assert area.processing_crs("EPSG:32633", 9.19, 45.46) == "EPSG:32633"  # the chunk's own, in metres
    assert area.processing_crs("LOCAL", 9.19, 45.46) == "EPSG:32632"
    assert area.processing_crs("EPSG:4326", 9.19, 45.46) == "EPSG:32632"  # degrees: UTM instead
    assert area.processing_crs(None, 9.19, 45.46) == "EPSG:32632"
    assert area.processing_crs("EPSG:32633+3855", 9.19, 45.46) == "EPSG:32633"  # its horizontal part
    custom = "+proj=tmerc +lat_0=0 +lon_0=9.4 +k=1 +x_0=0 +y_0=0 +datum=WGS84 +units=m"
    assert area.processing_crs(custom, 9.19, 45.46) == "EPSG:32632"  # no code: ASP cannot take it
    assert area.processing_crs("EPSG:23033", 9.19, 45.46) == "EPSG:32632"  # ED50, another ellipsoid


def test_the_box_inside_both_frames(tmp_path):
    f = scans.read_scan(synth.write_nitf(tmp_path / "DS1117-9999DF501.ntf", synth.FWD_CORNERS))
    a = scans.read_scan(synth.write_nitf(tmp_path / "DS1117-9999DA502.ntf", synth.AFT_CORNERS))
    pair = scans.Pair(f, a, scans.overlap_of(f, a))
    good = area.box_from_centre(11.2, 20.35, 8000, 8000)
    assert area.check_box(good, pair) == ([], [])
    problems, _ = area.check_box(area.box_from_centre(15.0, 20.35, 8000, 8000), pair)
    assert problems and "fuori" in problems[0]
    _, warnings = area.check_box(area.box_from_centre(10.10, 20.24, 8000, 8000), pair)  # near the end of the frames
    assert warnings and "bordo" in warnings[0]
    problems, _ = area.check_box(area.box_from_centre(11.2, 20.35, 500, 500), pair)
    assert problems and "piccol" in problems[0]
    _, warnings = area.check_box(area.box_from_centre(11.2, 20.35, 14000, 14000), pair)
    assert warnings and "km" in warnings[0]
    problems, _ = area.check_box(area.box_from_centre(11.2, 20.35, 40000, 12000), pair)
    assert problems


def test_a_box_given_in_a_system_asp_cannot_take():
    from types import SimpleNamespace

    from ppg_corona import box_of

    pair = SimpleNamespace(forward=SimpleNamespace(footprint=_polygon(synth.FWD_CORNERS)),
                           aft=SimpleNamespace(footprint=_polygon(synth.AFT_CORNERS)))
    custom = "+proj=tmerc +lat_0=20.35 +lon_0=11.2 +k=1 +x_0=0 +y_0=0 +datum=WGS84 +units=m"
    b = box_of(SimpleNamespace(crs=custom), pair, bounds=(-4000, -4000, 4000, 4000), crs=custom)
    assert b.crs == "EPSG:32632" and b.centre_lonlat() == pytest.approx((11.2, 20.35), abs=1e-3)
    assert 8000 <= b.width < 8300
    b = box_of(SimpleNamespace(crs=None), pair, bounds=(500000, 2250000, 508000, 2258000), crs="EPSG:32632+3855")
    assert b.crs == "EPSG:32632"


def _polygon(corners):
    from shapely.geometry import Polygon

    return Polygon(corners)

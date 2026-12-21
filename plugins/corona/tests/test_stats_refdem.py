"""The figures of accuracy (NMAD on stable ground, the difference written on the grid) and the Copernicus tiles
(names, bucket URLs, the sea skipped; no network: the downloads are faked)."""
from __future__ import annotations

import io
import urllib.error

import numpy as np
import pytest

from ppg_corona import area, refdem, stats


def test_nmad_is_the_standard_deviation_of_a_normal_sample_and_ignores_blunders():
    rng = np.random.default_rng(1)
    v = rng.normal(3.0, 2.5, 200_000)
    assert stats.nmad(v) == pytest.approx(2.5, rel=0.02)
    v[:5000] = 400.0  # 2.5 % blunders
    assert stats.nmad(v) == pytest.approx(2.5, rel=0.06)
    assert np.isnan(stats.nmad([np.nan]))


def test_figures_on_stable_ground():
    rng = np.random.default_rng(2)
    yy, xx = np.mgrid[0:200, 0:200]
    ref = np.where(xx < 100, 300.0 + 0.01 * xx, 300.0 + 2.0 * (xx - 100))  # flat west, steep (63 deg) east
    noise = rng.normal(0.0, 2.0, ref.shape)
    noise[:, 100:] *= 5  # steep ground is worse
    diff = noise + 0.5
    diff[:10, :10] = np.nan
    s = stats.summary(diff, ref, cell=10.0)
    assert s["coverage"] == pytest.approx(1 - 100 / 40000)
    assert s["stable_nmad"] == pytest.approx(2.0, rel=0.05) and s["stable_median"] == pytest.approx(0.5, abs=0.05)
    assert s["nmad"] > 3.0 and 0.45 < s["stable_share"] < 0.55
    half = np.zeros(ref.shape, bool)
    half[:, :50] = True
    assert stats.summary(diff, ref, 10.0, half)["cells"] == 10000
    r = stats.rounded({"a": 1.23456, "b": float("nan"), "c": 3})
    assert r == {"a": 1.23, "b": None, "c": 3}


def test_the_difference_on_the_grid_of_corona(tmp_path):
    import rasterio
    from rasterio.transform import from_origin

    def put(path, a, cell, x0=500000.0, y0=4000000.0):
        with rasterio.open(path, "w", driver="GTiff", width=a.shape[1], height=a.shape[0], count=1, dtype="float32",
                           crs="EPSG:32632", transform=from_origin(x0, y0, cell, cell), nodata=-9999.0) as d:
            d.write(a.astype("float32"), 1)

    yy, xx = np.mgrid[0:60, 0:60]
    put(tmp_path / "corona.tif", 100.0 + 0.1 * xx + 1.0, 10.0)
    yy, xx = np.mgrid[0:24, 0:24]
    put(tmp_path / "ref.tif", 100.0 + 0.01 * (30.0 * xx - 20.0), 30.0, x0=499970.0, y0=4000030.0)
    d, r, cell = stats.difference(tmp_path / "corona.tif", tmp_path / "ref.tif", tmp_path / "diff.tif", {"note": "x"})
    assert cell == 10.0 and np.nanmedian(d) == pytest.approx(1.0, abs=0.05)
    with rasterio.open(tmp_path / "diff.tif") as g:
        assert g.tags()["note"] == "x" and g.nodata == -9999.0
    m = stats.window_mask(tmp_path / "corona.tif", area.box_from_bounds(500000, 3999700, 500300, 4000000, "EPSG:32632"))
    assert m.sum() == 30 * 30 and m[0, 0] and not m[59, 59]


def test_copernicus_tiles_and_their_urls():
    assert refdem.tile_name(20, 11) == "Copernicus_DSM_COG_10_N20_00_E011_00_DEM"
    assert refdem.tile_name(-34, -71) == "Copernicus_DSM_COG_10_S34_00_W071_00_DEM"
    names = refdem.tiles_for(10.66, 20.05, 13.3, 20.48)
    assert names == [refdem.tile_name(20, lon) for lon in (10, 11, 12, 13)]
    assert refdem.tiles_for(10.2, 20.0, 10.8, 20.9) == [refdem.tile_name(20, 10)]
    assert len(refdem.tiles_for(-0.5, -0.5, 0.5, 0.5)) == 4
    assert refdem.url_of(names[0]) == ("https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N20_00_E010_00_DEM/"
                                       "Copernicus_DSM_COG_10_N20_00_E010_00_DEM.tif")
    assert "Copernicus" in refdem.NOTICE and "Airbus" in refdem.NOTICE


def test_downloads_skip_the_sea_and_are_kept(tmp_path, monkeypatch):
    asked = []

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.close()

    def urlopen(req, timeout=0):
        asked.append(req.full_url)
        if "W071" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "no", {}, None)
        return R(b"tiff")

    monkeypatch.setattr(refdem.urllib.request, "urlopen", urlopen)
    names = [refdem.tile_name(36, 37), refdem.tile_name(-34, -71)]
    files, missing = refdem.download(names, tmp_path / "cop")
    assert [f.name for f in files] == [names[0] + ".tif"] and missing == [names[1]]
    assert len(asked) == 2
    files, missing = refdem.download(names, tmp_path / "cop")
    assert len(asked) == 2 and len(files) == 1 and missing == [names[1]]  # kept: no second download


def _user_dem(path, crs, bounds, shape, value=300.0, **profile):
    import rasterio
    from rasterio.transform import from_bounds

    units = profile.pop("units", None)
    with rasterio.open(path, "w", driver="GTiff", width=shape[1], height=shape[0], count=1, dtype="float32", crs=crs,
                       transform=from_bounds(*bounds, shape[1], shape[0]), **profile) as d:
        d.write(np.full(shape, value, dtype="float32"), 1)
        if units:
            d.units = (units,)
    return path


def test_a_dem_of_the_user_in_any_system_and_unit(tmp_path):
    box = area.box_from_centre(11.2, 20.35, 4000, 4000)
    bounds = (box.xmin, box.ymin, box.xmax, box.ymax)
    # one arc second: a cell of about 30 m, not of 1 m
    deg = _user_dem(tmp_path / "deg.tif", "EPSG:4326", (11.1, 20.25, 11.3, 20.45), (720, 720), nodata=-9999.0)
    cell = refdem.prepare(deg, tmp_path / "a.tif", box.crs, bounds)
    assert 25 < cell <= 30
    z, _tr, _c = stats.read(tmp_path / "a.tif")
    assert np.isfinite(z).all() and np.allclose(z, 300.0, atol=0.01) and z.shape[0] < 200
    # feet, from the unit of the band; a fine DEM kept at 2 m
    fine = _user_dem(tmp_path / "ft.tif", box.crs, (box.xmin, box.ymin, box.xmin + 500, box.ymin + 500), (1000, 1000),
                     value=1000.0, units="ft")
    assert refdem.prepare(fine, tmp_path / "b.tif", box.crs, bounds) == 2.0
    z, _tr, _c = stats.read(tmp_path / "b.tif")
    assert np.nanmedian(z) == pytest.approx(304.8, abs=0.01) and np.isnan(z).mean() > 0.9
    # a no-data value the file does not declare is no height; no system is said
    bare = _user_dem(tmp_path / "nd.tif", box.crs, bounds, (100, 100), value=-9999.0)
    refdem.prepare(bare, tmp_path / "c.tif", box.crs, bounds)
    assert np.isnan(stats.read(tmp_path / "c.tif")[0]).all()
    none = _user_dem(tmp_path / "none.tif", None, bounds, (100, 100))
    with pytest.raises(ValueError, match="no reference system"):
        refdem.prepare(none, tmp_path / "d.tif", box.crs, bounds)


@pytest.mark.parametrize("code", [403, 500])
def test_a_refusal_of_the_server_is_not_the_sea(tmp_path, monkeypatch, code):
    def urlopen(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, code, "no", {}, io.BytesIO())

    monkeypatch.setattr(refdem.urllib.request, "urlopen", urlopen)
    with pytest.raises(RuntimeError, match=str(code)):
        refdem.download(["Copernicus_DSM_COG_10_N20_00_E010_00_DEM"], tmp_path / "c")
    assert not list((tmp_path / "c").glob("*.absent"))

"""The steps of 0.4.0 (terrio 0.10 to 0.14) on the synthetic survey of test_terrio: progress and cancel of the
warps, the thread limit, elevation bands and contours as a GeoPackage, burning vector layers into a copy of the DEM,
virtual point clouds of several tiles or years, the results of the raster calculator as values of the points, the
colour tables and category names of classified reference rasters, more raster formats, web vector layers read only
over the survey."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

import numpy as np
import pytest

terrio = pytest.importorskip("terrio")
if tuple(int(v) for v in terrio.__version__.split(".")[:2]) < (0, 14):
    pytest.skip("the steps of 0.4.0 are tested with terrio 0.14", allow_module_level=True)

from ppg_terrio import environment, rasters, runtime, transforms  # noqa: E402

from test_terrio import CRS, ORIGIN, SIZE, _project  # noqa: E402


def _regional(tmp_path, name="regionale.tif", value=None):
    """A DEM of 2 m cells around the survey: a slope of 0.5 m per cell along x."""
    n = 60
    z = (50.0 + 0.5 * np.arange(n)[None, :]).repeat(n, 0).astype(np.float32) if value is None else \
        np.full((n, n), value, np.float32)
    path = tmp_path / name
    terrio.Raster.from_array(z, (ORIGIN[0] - 20, 2.0, 0.0, ORIGIN[1] + SIZE + 20, 0.0, -2.0), crs=CRS,
                             nodata=-9999.0).write(str(path))
    return path


# ------------------------------------------------------------------ 1. progress and cancel of the warps
def test_the_warp_of_a_reference_raster_moves_the_progress_bar(tmp_path):
    doc = _project(tmp_path)
    seen = []
    rasters.reference_raster(doc.chunk, _regional(tmp_path), product="dem", margin=0.0, resolution=0.25,
                             progress=lambda f, m="": seen.append(f))
    warping = [f for f in seen if 0.1 < f < 0.8]
    assert len(warping) >= 2, seen
    assert warping == sorted(warping) and seen[-1] == 1.0


def test_a_cancelled_warp_stops_and_keeps_no_version(tmp_path):
    from pyarchinit_photogrammetry.core import versions
    from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

    doc = _project(tmp_path)

    def tell(fraction, message=""):
        if fraction > 0.1:
            progress.cancel()

    progress = Progress(tell)
    with pytest.raises(Cancelled):
        rasters.reference_raster(doc.chunk, _regional(tmp_path), product="dem", margin=0.0, resolution=0.25,
                                 progress=progress)
    assert versions.versions(doc.chunk, "dem") == []
    assert not (doc.chunk.data_dir / "versions" / "dem").exists() or \
        not any((doc.chunk.data_dir / "versions" / "dem").iterdir())


def test_annulla_reaches_terrio_inside_a_step(tmp_path):
    """The program's *Annulla* (``Progress.cancel``) cancels what terrio reads in the step, also where the plugin
    gives terrio no progress callback: terrio's ``CancelledError`` comes out as the program's ``Cancelled``."""
    from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

    progress = Progress()
    source = _regional(tmp_path)
    with pytest.raises(Cancelled):
        with runtime.session(progress):
            progress.cancel()
            time.sleep(4 * runtime.POLL)
            terrio.warp(str(source), t_srs=CRS, tr=(0.1, 0.1))
    with runtime.session(Progress()):  # not cancelled: it runs
        assert terrio.warp(str(source), t_srs=CRS).width == 60


# ------------------------------------------------------------------ 2. thread limit
def test_the_default_thread_limit_leaves_a_core_to_the_window(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    runtime.set_threads(0)
    assert runtime.threads() == 7
    runtime.set_threads(3)
    assert runtime.threads() == 3
    runtime.set_threads(99)
    assert runtime.threads() == 8, "never more than the cores"
    monkeypatch.setattr(os, "cpu_count", lambda: 1)
    runtime.set_threads(0)
    assert runtime.threads() == 1


def test_classification_and_cleaning_run_within_the_thread_limit(tmp_path, monkeypatch):
    from ppg_terrio import cleaning, clouds

    limits = []
    original = terrio.thread_limit

    @contextmanager
    def recording(n):
        limits.append((n, threading.current_thread().name))
        with original(n):
            yield

    monkeypatch.setattr(terrio, "thread_limit", recording)
    runtime.set_threads(2)
    try:
        doc = _project(tmp_path)
        clouds.ground(doc.chunk, "smrf", cell=1.0)
        cleaning.analyse(doc.chunk)
        rasters.reference_raster(doc.chunk, _regional(tmp_path), product="dem", margin=0.0)
    finally:
        runtime.set_threads(0)
    assert [n for n, _ in limits] == [2, 2, 2]


def test_the_thread_limit_is_a_setting_of_the_plugin(tmp_path, monkeypatch):
    from ppg_terrio import TerrioPlugin
    from pyarchinit_photogrammetry.gui import dialogs
    from pyarchinit_photogrammetry.plugins import Context

    folder = tmp_path / "_data"
    folder.mkdir()
    (folder / "settings.json").write_text(json.dumps({"threads": 3}))
    plugin = TerrioPlugin()

    class Window:
        def run_task(self, title, job, done=None, refresh=True, save=True):
            result = job(lambda *a: None)
            if done is not None:
                done(result)

    plugin.activate(Context("terrio", folder, window=Window()))
    try:
        assert runtime.threads() == 3
        monkeypatch.setattr(dialogs.ParamDialog, "ask", staticmethod(
            lambda parent, title, fields, intro="": {f.name: f.default for f in fields} | {"threads": 2}))
        monkeypatch.setattr(dialogs, "message", lambda *a, **k: None)
        plugin.settings_dialog()
        assert runtime.threads() == 2 and json.loads((folder / "settings.json").read_text())["threads"] == 2
    finally:
        runtime.set_threads(0)


# ------------------------------------------------------------------ helpers of the vector steps
def _features(path, table):
    """``[(properties, shapely geometry)]`` of ``table`` of a GeoPackage, read back with terrio."""
    import shapely.geometry

    layer = next(lay for lay in terrio.open_vector(str(path)).layers if lay.name == table)
    data = layer.to_geojson()
    data = json.loads(data) if isinstance(data, (str, bytes)) else data
    return [(f["properties"], shapely.geometry.shape(f["geometry"])) for f in data["features"]]


def _tables(path):
    with sqlite3.connect(path) as c:
        return dict(c.execute("select table_name, srs_id from gpkg_contents").fetchall())


# ------------------------------------------------------------------ 3. elevation bands and contours
def test_elevation_bands_and_contours_as_a_geopackage(tmp_path):
    """The synthetic DEM rises 0.01 m a cell (0.5 m) along x from 100 m: bands of 0.1 m are strips 5 m wide across the
    40 m of the survey (terrio closes them on the edges of the DEM), the line of 100.3 m runs 15.25 m from the west
    edge (through the centres of the cells)."""
    from ppg_terrio import products, surfaces

    doc = _project(tmp_path)
    chunk = doc.chunk
    seen = []
    entry = surfaces.contours(chunk, interval=0.1, progress=lambda f, m="": seen.append(f))
    path = products.path(chunk, entry)
    assert path.suffix == ".gpkg" and path.exists() and seen[-1] == 1.0
    assert _tables(path) == {"fasce_altimetriche": 32637, "curve_di_livello": 32637}
    bands = _features(path, "fasce_altimetriche")
    inner = [(p, g) for p, g in bands if 100.05 < p["quota_min"] < 100.65]
    assert len(inner) == 6 and all(abs(p["quota_max"] - p["quota_min"] - 0.1) < 1e-6 for p, _ in inner)
    for p, g in inner:
        assert g.area == pytest.approx(5.0 * SIZE, rel=0.01), p
    assert sum(g.area for _, g in bands) == pytest.approx(SIZE * SIZE, rel=0.01), "the bands tile the DEM"
    lines = {round(p["quota"], 3): g for p, g in _features(path, "curve_di_livello")}
    xs = np.asarray(lines[100.3].coords)[:, 0] - ORIGIN[0]
    assert np.allclose(xs, 15.25, atol=0.01)
    assert chunk.meta["terrio_products"][0]["kind"] == "contours"
    assert entry["params"]["interval"] == 0.1 and entry["params"]["dem"] == "active"
    rasters_, vectors = products.qgis_entries(chunk)
    assert {(v["table"], v["geometry"]) for v in vectors} == {("fasce_altimetriche", "MULTIPOLYGON"),
                                                               ("curve_di_livello", "LINESTRING")}
    only_bands = surfaces.contours(chunk, interval=0.25, lines=False)
    assert _tables(products.path(chunk, only_bands)) == {"fasce_altimetriche": 32637}
    products.remove(chunk, entry["id"])
    assert not path.exists() and [e["id"] for e in products.products(chunk)] == [only_bands["id"]]


def test_contours_of_a_kept_version_of_the_dem(tmp_path):
    from ppg_terrio import products, surfaces

    doc = _project(tmp_path)
    version = rasters.reference_raster(doc.chunk, _regional(tmp_path, value=80.0), product="dem", margin=0.0)
    entry = surfaces.contours(doc.chunk, interval=5.0, dem=version["version"])
    bands = _features(products.path(doc.chunk, entry), "fasce_altimetriche")
    assert [(p["quota_min"], p["quota_max"]) for p, _ in bands] == [(80.0, 85.0)] or \
        all(p["quota_min"] <= 80.0 <= p["quota_max"] for p, _ in bands)
    assert entry["params"]["dem"] == version["version"]


# ------------------------------------------------------------------ 7. burning vector layers into a copy of the DEM
def _excavation(path, crs=CRS):
    """An excavated area 1.5 m deep (``prof`` -1.5), a breakline at 120 m and a spot height at 99 m (``quota``)."""
    x0, y0 = ORIGIN[0], ORIGIN[1]
    pit = [[x0 + 10, y0 + 10], [x0 + 20, y0 + 10], [x0 + 20, y0 + 20], [x0 + 10, y0 + 20], [x0 + 10, y0 + 10]]
    gj = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"prof": -1.5, "quota": None, "tipo": "scavo"},
         "geometry": {"type": "Polygon", "coordinates": [pit]}},
        {"type": "Feature", "properties": {"prof": 0.0, "quota": 120.0, "tipo": "linea"},
         "geometry": {"type": "LineString", "coordinates": [[x0 + 2.1, y0 + 30.1], [x0 + 30.1, y0 + 30.1]]}},
        {"type": "Feature", "properties": {"prof": 0.0, "quota": 99.0, "tipo": "punto"},
         "geometry": {"type": "Point", "coordinates": [x0 + 35.1, y0 + 5.1]}}]}
    layer = terrio.Layer.from_geojson(json.dumps(gj), crs=CRS) if hasattr(terrio.Layer, "from_geojson") else None
    if crs != CRS:
        layer = layer.to_crs(crs)
        terrio.write_vector(layer, str(path))
    else:
        terrio.write_vector(gj, str(path), crs=CRS, layer_name="scavo")
    return path


def _cell(chunk, path, x, y):
    import rasterio

    with rasterio.open(path) as s:
        return float(next(s.sample([(ORIGIN[0] + x, ORIGIN[1] + y)]))[0])


def test_an_excavation_is_burned_into_a_new_version_of_the_dem(tmp_path):
    from pyarchinit_photogrammetry.core import versions

    from ppg_terrio import products, surfaces

    doc = _project(tmp_path)
    chunk = doc.chunk
    before = chunk.dem_path.read_bytes()
    vector = _excavation(tmp_path / "scavo.gpkg")
    out = surfaces.burn(chunk, vector, attribute="prof", add=True, where="tipo = 'scavo'")
    assert chunk.dem_path.read_bytes() == before, "the active DEM is never written"
    new = versions.version_file(chunk, "dem", out["version"])
    for x, y in ((15.1, 15.1), (11.1, 19.1)):
        assert _cell(chunk, new, x, y) == pytest.approx(_cell(chunk, chunk.dem_path, x, y) - 1.5, abs=1e-4)
    for x, y in ((5.1, 5.1), (25.1, 15.1)):
        assert _cell(chunk, new, x, y) == pytest.approx(_cell(chunk, chunk.dem_path, x, y), abs=1e-6)
    assert out["cells"] == 400, "10 x 10 m of 0.5 m cells"
    lines = surfaces.burn(chunk, vector, attribute="quota", where="tipo <> 'scavo'", name="linee e punti")
    new = versions.version_file(chunk, "dem", lines["version"])
    assert _cell(chunk, new, 15.1, 30.1) == pytest.approx(120.0) and _cell(chunk, new, 35.1, 5.1) == pytest.approx(99.0)
    assert _cell(chunk, new, 15.1, 15.1) == pytest.approx(_cell(chunk, chunk.dem_path, 15.1, 15.1))
    names = [e["name"] for e in versions.versions(chunk, "dem")]
    assert names[-1] == "linee e punti" and len(names) == 2
    assert [e["kind"] for e in products.products(chunk)] == ["dem_version", "dem_version"]


def test_a_layer_in_another_system_is_burned_where_it_lies(tmp_path):
    from pyarchinit_photogrammetry.core import versions

    from ppg_terrio import surfaces

    doc = _project(tmp_path)
    chunk = doc.chunk
    out = surfaces.burn(chunk, _excavation(tmp_path / "scavo_wgs84.gpkg", crs="EPSG:4326"), attribute="prof",
                        add=True, where="tipo = 'scavo'")
    new = versions.version_file(chunk, "dem", out["version"])
    assert _cell(chunk, new, 15.1, 15.1) == pytest.approx(_cell(chunk, chunk.dem_path, 15.1, 15.1) - 1.5, abs=1e-4)
    assert abs(out["cells"] - 400) <= 40, "the same 10 x 10 m within a row of cells"


def test_burning_a_constant_and_cells_without_data_stay_without(tmp_path):
    import rasterio

    from pyarchinit_photogrammetry.core import versions

    from ppg_terrio import surfaces

    doc = _project(tmp_path)
    chunk = doc.chunk
    with rasterio.open(chunk.dem_path, "r+") as d:  # a hole in the DEM under the excavation
        z = d.read(1)
        z[44:48, 24:28] = -9999.0
        d.write(z, 1)
    out = surfaces.burn(chunk, _excavation(tmp_path / "scavo.gpkg"), value=-2.0, add=True, where="tipo = 'scavo'")
    with rasterio.open(versions.version_file(chunk, "dem", out["version"])) as s:
        z2 = s.read(1)
        assert s.nodata == -9999.0
    assert (z2[44:48, 24:28] == -9999.0).all(), "no height is made up where the DEM has none"
    assert z2[50, 30] == pytest.approx(z[50, 30] - 2.0)
    with pytest.raises(ValueError):
        surfaces.burn(chunk, tmp_path / "scavo.gpkg")  # neither a value nor an attribute

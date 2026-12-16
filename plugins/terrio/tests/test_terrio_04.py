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

from ppg_terrio import rasters, runtime  # noqa: E402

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


# ------------------------------------------------------------------ 10. vector layers of the web, over the survey only
def _sites(path, far: int = 0, crs=CRS):
    """Points of sites: three on the survey, ``far`` + 2 far away (10-30 km); in ``crs``."""
    rng = np.random.default_rng(5)
    near = [(ORIGIN[0] + x, ORIGIN[1] + y) for x, y in ((5, 5), (20, 30), (35, 12))]
    away = [(ORIGIN[0] + 12000, ORIGIN[1]), (ORIGIN[0], ORIGIN[1] - 30000)]
    away += [(ORIGIN[0] + rng.uniform(10000, 30000), ORIGIN[1] + rng.uniform(10000, 30000)) for _ in range(far)]
    features = [{"type": "Feature", "properties": {"nome": f"sito {i}", "vicino": int(i < 3)},
                 "geometry": {"type": "Point", "coordinates": list(xy)}} for i, xy in enumerate(near + away)]
    layer = terrio.Layer.from_geojson(json.dumps({"type": "FeatureCollection", "features": features}), name="siti",
                                      crs=CRS)
    if crs != CRS:
        layer = layer.to_crs(crs)
    terrio.write_vector(layer, str(path))
    return path


@pytest.mark.parametrize("suffix", [".gpkg", ".fgb", ".parquet", ".shp"])
def test_a_vector_layer_is_read_over_the_survey_only(tmp_path, suffix):
    from ppg_terrio import products, vectors

    doc = _project(tmp_path)
    entry = vectors.web_layer(doc.chunk, str(_sites(tmp_path / f"siti{suffix}")), margin=10.0)
    path = products.path(doc.chunk, entry)
    found = _features(path, entry["layers"][0]["table"])
    assert sorted(p["nome"] for p, _ in found) == ["sito 0", "sito 1", "sito 2"]
    assert entry["params"]["features"] == 3 and entry["kind"] == "vector"
    assert list(_tables(path).values()) == [32637]


def test_a_vector_layer_in_degrees_comes_into_the_system_of_the_chunk(tmp_path):
    from ppg_terrio import products, vectors

    doc = _project(tmp_path)
    entry = vectors.web_layer(doc.chunk, str(_sites(tmp_path / "siti.gpkg", crs="EPSG:4326")), margin=10.0)
    found = _features(products.path(doc.chunk, entry), entry["layers"][0]["table"])
    xy = sorted((round(g.x - ORIGIN[0], 3), round(g.y - ORIGIN[1], 3)) for _, g in found)
    assert np.allclose(xy, [(5, 5), (20, 30), (35, 12)], atol=0.01)


class _Ranges:
    """A web server of one folder that answers range requests and counts the bytes it sends."""

    def __init__(self, folder):
        import http.server

        sent = self.sent = []

        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k):
                super().__init__(*a, directory=str(folder), **k)

            def log_message(self, *a):
                pass

            def do_GET(self):  # noqa: N802
                path = self.translate_path(self.path)
                if not os.path.isfile(path):
                    return self.send_error(404)
                data = open(path, "rb").read()
                spec = self.headers.get("Range")
                if spec and spec.startswith("bytes="):
                    a, _, b = spec[6:].partition("-")
                    a, b = int(a or 0), min(int(b) if b else len(data) - 1, len(data) - 1)
                    body = data[a:b + 1]
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {a}-{b}/{len(data)}")
                else:
                    body = data
                    self.send_response(200)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                sent.append(len(body))

            def do_HEAD(self):  # noqa: N802
                path = self.translate_path(self.path)
                if not os.path.isfile(path):
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(os.path.getsize(path)))
                self.end_headers()

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_a_flatgeobuf_on_the_web_is_read_by_ranges(tmp_path):
    """A FlatGeobuf with a spatial index on a web server: only its index and the features over the survey travel."""
    from ppg_terrio import products, vectors

    doc = _project(tmp_path)
    web = tmp_path / "web"
    web.mkdir()
    big = _sites(web / "siti.fgb", far=20000)
    server = _Ranges(web)
    try:
        entry = vectors.web_layer(doc.chunk, f"{server.url}/siti.fgb", margin=10.0)
    finally:
        server.close()
    found = _features(products.path(doc.chunk, entry), entry["layers"][0]["table"])
    assert sorted(p["nome"] for p, _ in found) == ["sito 0", "sito 1", "sito 2"]
    assert 0 < sum(server.sent) < big.stat().st_size / 4, (sum(server.sent), big.stat().st_size)


# ------------------------------------------------------------------ 5. virtual point clouds
def _tiles(doc, folder, years=(2023, 2024)):
    """The dense cloud of the survey as four LAZ tiles a year (west/east, south/north), each year 0.25 m higher."""
    folder.mkdir(parents=True, exist_ok=True)
    chunk = doc.chunk
    world = chunk.to_world(chunk.point_cloud.xyz)
    out = []
    for k, year in enumerate(years):
        sub = folder / str(year)
        sub.mkdir(exist_ok=True)
        for i, (west, south) in enumerate(((True, True), (False, True), (True, False), (False, False))):
            local = world - ORIGIN
            m = ((local[:, 0] < SIZE / 2) == west) & ((local[:, 1] < SIZE / 2) == south)
            p = world[m]
            path = sub / f"tile_{i}.laz"
            terrio.PointCloud.from_dict({"x": p[:, 0], "y": p[:, 1], "z": p[:, 2] + 0.25 * k,
                                         "classification": np.full(len(p), 2, np.uint8)}, crs=CRS).write(str(path))
            out.append(path)
    return out


def test_tiles_of_two_years_come_in_as_one_cloud(tmp_path):
    from ppg_terrio import clouds, colour, products, vpc

    doc = _project(tmp_path)
    n = len(doc.chunk.point_cloud)
    tiles = _tiles(doc, tmp_path / "tiles")
    index = vpc.build(tiles, tmp_path / "tiles" / "rilievi.vpc")
    info = vpc.read_index(index)
    assert len(info["tiles"]) == 8 and info["points"] == 2 * n and info["crs"]
    new = clouds.import_cloud(doc, index, label="due anni")
    pc = new.point_cloud
    assert len(pc) == 2 * n and new.crs == CRS
    values = colour.values(new)
    assert "tile" in values, values
    from ppg_terrio import cloudfile

    tile = cloudfile.read_extras(new.product_path("point_cloud"))["tile"]
    z = new.to_world(pc.xyz)[:, 2]
    first, second = tile < 4, tile >= 4
    assert first.sum() == n and second.sum() == n
    assert np.median(z[second]) - np.median(z[first]) == pytest.approx(0.25, abs=0.01), "the years apart"
    assert new.meta["terrio_import"]["tiles"][4].endswith("2024/tile_0.laz")
    assert any(e["kind"] == "vpc" for e in products.products(new))


def test_a_folder_of_tiles_read_only_over_an_area(tmp_path):
    from ppg_terrio import clouds, vpc

    doc = _project(tmp_path)
    n = len(doc.chunk.point_cloud)
    _tiles(doc, tmp_path / "tiles", years=(2024,))
    index = vpc.build([tmp_path / "tiles" / "2024"], tmp_path / "solo.vpc")
    area = (ORIGIN[0], ORIGIN[1], ORIGIN[0] + SIZE / 2 - 0.01, ORIGIN[1] + SIZE)  # the west half: two tiles of four
    xyz, rgb, cls, crs, tile, names = vpc.read(index, bounds=area)
    assert set(np.unique(tile).tolist()) <= {0, 2} or len(set(tile.tolist())) == 2
    assert (xyz[:, 0] <= area[2]).all() and 0.4 * n < len(xyz) < 0.6 * n
    new = clouds.import_cloud(doc, index, bounds=area)
    assert len(new.point_cloud) == len(xyz)


def test_a_virtual_cloud_needs_tiles_of_one_system(tmp_path):
    from ppg_terrio import vpc

    a = tmp_path / "a.laz"
    b = tmp_path / "b.laz"
    terrio.PointCloud.from_dict({"x": [ORIGIN[0]], "y": [ORIGIN[1]], "z": [1.0]}, crs=CRS).write(str(a))
    terrio.PointCloud.from_dict({"x": [12.5], "y": [41.9], "z": [1.0]}, crs="EPSG:4326").write(str(b))
    with pytest.raises(RuntimeError):
        vpc.build([a, b], tmp_path / "x.vpc")


# ------------------------------------------------------------------ 6. the raster calculator's results on the cloud
def test_a_result_of_the_raster_calculator_goes_on_the_points(tmp_path):
    """The program's raster calculator (a DEM difference here) is a source of values of the points: the plugin does
    not repeat the calculator, it takes what the calculator made."""
    from pyarchinit_photogrammetry.engine import rastercalc

    from ppg_terrio import cloudfile, colour

    doc = _project(tmp_path)
    chunk = doc.chunk
    version = rasters.reference_raster(chunk, _regional(tmp_path, value=99.5), product="dem", margin=0.0,
                                       resolution=0.5, name="prima")
    name = [r.name for r in rastercalc.rasters(chunk) if r.source == "version"][0]
    rastercalc.calculate(chunk, f"dem@1 - {name}@1", "scavato")
    keys = {r["key"]: r for r in colour.chunk_rasters(chunk)}
    assert "calculator:scavato" in keys and keys["calculator:scavato"]["mode"] == "value"
    out = colour.colorize(chunk, "calculator:scavato")
    assert out["name"] == "scavato"
    values = cloudfile.read_extras(chunk.product_path("point_cloud"))["scavato"]
    world = chunk.to_world(chunk.point_cloud.xyz)
    expected = 100.0 + 0.02 * np.floor((world[:, 0] - ORIGIN[0]) / 0.5) * 0.5 - 99.5
    inside = np.isfinite(values) & ((world[:, 0] - ORIGIN[0]) > 0.5) & ((world[:, 0] - ORIGIN[0]) < SIZE - 0.5)
    assert inside.sum() > 0.8 * len(values)
    assert np.allclose(values[inside], expected[inside], atol=0.02)
    assert version["version"]


# ------------------------------------------------------------------ 8. classified reference rasters
CLASSES = ["", "Bosco", "Prato", "Acqua", "Edificato"]
PALETTE = [(0, 0, 0, 0), (0, 100, 0, 255), (120, 200, 80, 255), (0, 90, 200, 255), (200, 0, 0, 255)]


def _land_cover(path):
    """A land cover of 2 m cells over the survey (classes 1-4 in strips along x) with its colour table, category
    names and attribute table (in the ``.aux.xml`` beside it, as GDAL keeps them)."""
    n = 60
    a = (1 + np.arange(n)[None, :] // 15).repeat(n, 0).astype(np.uint8)
    terrio.Raster.from_array(a, (ORIGIN[0] - 20, 2.0, 0.0, ORIGIN[1] + SIZE + 20, 0.0, -2.0), crs=CRS,
                             nodata=0).write(str(path), colormap=PALETTE)
    rows = "".join(f"<Row index=\"{i - 1}\"><F>{i}</F><F>{CLASSES[i]}</F></Row>" for i in range(1, 5))
    path.with_name(path.name + ".aux.xml").write_text(
        "<PAMDataset><PAMRasterBand band=\"1\"><CategoryNames>" + "".join(f"<Category>{c}</Category>" for c in CLASSES)
        + "</CategoryNames><GDALRasterAttributeTable><FieldDefn index=\"0\"><Name>Value</Name><Type>0</Type>"
        "<Usage>5</Usage></FieldDefn><FieldDefn index=\"1\"><Name>Classe</Name><Type>2</Type><Usage>2</Usage>"
        "</FieldDefn>" + rows + "</GDALRasterAttributeTable></PAMRasterBand></PAMDataset>")
    return path


def test_a_classified_reference_raster_keeps_its_classes_colours_and_names(tmp_path):
    import rasterio

    doc = _project(tmp_path)
    report = rasters.reference_raster(doc.chunk, _land_cover(tmp_path / "copertura.tif"), product="orthomosaic",
                                      margin=0.0, resolution=0.5)
    out = report["path"]
    kept = terrio.open_raster(str(out), lazy=True)
    assert kept.dtype == "uint8" and kept.band_categories(1)[:5] == CLASSES
    assert kept.band_color_table(1)[1:5] == PALETTE[1:5]
    rat = kept.band_rat(1)
    assert [row["f"] for row in rat["row"]] == [[i, CLASSES[i]] for i in range(1, 5)]
    values = set(np.unique(kept.read(1)).tolist())
    assert values <= {0, 1, 2, 3, 4} and len(values - {0}) >= 2, "classes, never a mean of two"
    with rasterio.open(out) as s:
        assert s.colormap(1)[2][:3] == PALETTE[2][:3]
    assert report["classes"] == {str(i): CLASSES[i] for i in range(1, 5)}
    entry = doc.chunk.meta["versions"]["orthomosaic"][-1]
    assert entry["params"]["classes"] == report["classes"] and entry["params"]["resampling"] == "near"


def test_a_classified_collection_of_the_planetary_computer_keeps_its_classes(tmp_path, monkeypatch):
    """A catalogue mosaic terrio cannot open before the warp (esa-worldcover): its classes and colours come from
    the collection's STAC metadata, the warp takes the nearest class, never a mean of two."""
    import rasterio

    n = 60
    a = (10 * (1 + (np.arange(n)[None, :] // 3) % 4)).repeat(n, 0).astype(np.uint8)  # 10-40 in 6 m strips
    plain = tmp_path / "mosaico.tif"
    terrio.Raster.from_array(a, (ORIGIN[0] - 20, 2.0, 0.0, ORIGIN[1] + SIZE + 20, 0.0, -2.0), crs=CRS,
                             nodata=0).write(str(plain))
    asked = []

    def collection(name):
        asked.append(name)
        return {"item_assets": {"map": {"classification:classes": [
            {"value": 10, "color-hint": "006400", "description": "Tree cover"},
            {"value": 20, "color-hint": "FFBB22", "description": "Shrubland"},
            {"value": 30, "color_hint": "FFFF4C", "description": "Grassland"},
            {"value": 40, "color-hint": "F096FF", "description": "Cropland"}]}}}

    monkeypatch.setattr(rasters, "planetary_source", lambda *a, **k: str(plain))
    monkeypatch.setattr(rasters, "planetary_collection", collection)
    doc = _project(tmp_path)
    report = rasters.reference_raster(doc.chunk, collection="esa-worldcover", asset="map", product="orthomosaic",
                                      margin=0.0, resolution=0.7)
    assert asked == ["esa-worldcover"]
    with rasterio.open(report["path"]) as s:
        values = set(np.unique(s.read(1)).tolist())
        assert values <= {0, 10, 20, 30, 40} and len(values - {0}) >= 3, values
        assert s.colormap(1)[20][:3] == (0xFF, 0xBB, 0x22) and s.colormap(1)[30][:3] == (0xFF, 0xFF, 0x4C)
    kept = terrio.open_raster(str(report["path"]), lazy=True)
    assert kept.band_categories(1)[10] == "Tree cover" and kept.band_categories(1)[40] == "Cropland"
    assert report["classes"] == {"10": "Tree cover", "20": "Shrubland", "30": "Grassland", "40": "Cropland"}
    entry = doc.chunk.meta["versions"]["orthomosaic"][-1]
    assert entry["params"]["resampling"] == "near" and entry["params"]["classes"] == report["classes"]


def test_a_collection_without_classes_is_warped_as_before(tmp_path, monkeypatch):
    """No classes in the STAC metadata (or no answer): an ordinary raster, cubic for an orthomosaic."""
    n = 60
    plain = tmp_path / "immagine.tif"
    terrio.Raster.from_array(np.full((n, n), 80, np.uint8), (ORIGIN[0] - 20, 2.0, 0.0, ORIGIN[1] + SIZE + 20, 0.0,
                             -2.0), crs=CRS).write(str(plain))

    def offline(name):
        raise OSError("offline")

    monkeypatch.setattr(rasters, "planetary_source", lambda *a, **k: str(plain))
    monkeypatch.setattr(rasters, "planetary_collection", offline)
    doc = _project(tmp_path)
    report = rasters.reference_raster(doc.chunk, collection="sentinel-2-l2a", product="orthomosaic", margin=0.0)
    assert report["classes"] is None
    assert doc.chunk.meta["versions"]["orthomosaic"][-1]["params"]["resampling"] == "cubic"


# ------------------------------------------------------------------ 9. more raster formats
@pytest.mark.parametrize("suffix,driver", [(".img", "HFA"), (".png", "PNG"), (".jpg", "JPEG")])
def test_reference_rasters_of_more_formats(tmp_path, suffix, driver):
    import rasterio
    from rasterio.transform import from_origin

    from ppg_terrio import RASTER_FILTER

    assert f"*{suffix}" in RASTER_FILTER
    doc = _project(tmp_path)
    n = 60
    bands = 3 if driver == "JPEG" else 1
    a = np.full((bands, n, n), 80, np.uint8)
    path = tmp_path / f"riferimento{suffix}"
    profile = {"driver": driver, "width": n, "height": n, "count": bands, "dtype": "uint8", "crs": CRS,
               "transform": from_origin(ORIGIN[0] - 20, ORIGIN[1] + SIZE + 20, 2.0, 2.0)}
    if driver != "HFA":
        profile["WORLDFILE"] = "YES"
    with rasterio.open(path, "w", **profile) as d:
        d.write(a)
    if driver == "JPEG":
        with rasterio.open(path, "r+") as d:  # a JPEG with its overviews (.ovr)
            d.build_overviews([2, 4])
    report = rasters.reference_raster(doc.chunk, path, product="dem" if bands == 1 else "orthomosaic", margin=0.0)
    kept = terrio.open_raster(str(report["path"]), lazy=True)
    assert kept.width == 20 and kept.height == 20, "the survey at the 2 m of the source"
    assert np.allclose(kept.read(1), 80, atol=2)


# ------------------------------------------------------------------ the window: pane, dialogs, workspace, QGIS
class _Window:
    """What the plugin uses of the program's window: panes, tasks run at once, the QGIS providers."""

    def __init__(self):
        self.panes, self.qgis_providers = [], []

    def add_pane(self, widget, title, icon=None, area="right", name=""):
        self.panes.append((title, widget))
        return widget

    def show_pane(self, widget):
        pass

    def run_task(self, title, job, done=None, refresh=True, save=True):
        result = job(lambda *a: None)
        if done is not None:
            done(result)


def _plugin(tmp_path, monkeypatch, answers):
    from ppg_terrio import TerrioPlugin
    from pyarchinit_photogrammetry.gui import dialogs
    from pyarchinit_photogrammetry.plugins import Context

    shown = []
    monkeypatch.setattr(dialogs.ParamDialog, "ask", staticmethod(
        lambda parent, title, fields, intro="": {f.name: f.default for f in fields} | answers))
    monkeypatch.setattr(dialogs, "message", lambda parent, kind, title, text, **k: shown.append((kind, text)))
    monkeypatch.setattr(dialogs, "choice", lambda *a, **k: 0)
    window = _Window()
    plugin = TerrioPlugin()
    plugin.activate(Context("terrio", tmp_path / "_data", window=window))
    return plugin, window, shown


def test_the_pane_runs_the_steps_and_lists_their_products(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from pyarchinit_photogrammetry.app import app

    QApplication.instance() or QApplication([])
    doc = _project(tmp_path)
    answers = {"interval": 0.2}
    plugin, window, shown = _plugin(tmp_path, monkeypatch, answers)
    assert [title for title, _ in window.panes] == ["terrio"] and plugin._qgis_entries in window.qgis_providers
    pane = plugin.pane
    previous, app.document = app.document, doc
    try:
        plugin.refresh_pane()
        assert pane.table.rowCount() == 0 and "non ancora" in pane.l_steps.text()
        pane.buttons["contours"].click()
        answers.update({"file": str(_excavation(tmp_path / "scavo.gpkg")), "attribute": "prof", "add": True,
                        "where": "tipo = 'scavo'"})
        pane.buttons["burn"].click()
        answers.update({"file": str(_sites(tmp_path / "siti.fgb")), "url": ""})
        pane.buttons["vector"].click()
        assert pane.table.rowCount() == 3
        text = pane.l_steps.text()
        assert "Curve e fasce: 1 prodotto" in text and "Vettori nel DEM: 1 prodotto" in text
        assert "Layer dal web: 1 prodotto" in text and "Nuvola virtuale: non ancora" in text
        rasters_, vectors = plugin._qgis_entries()
        assert len(rasters_) == 1 and {v["table"] for v in vectors} >= {"fasce_altimetriche", "curve_di_livello"}
        tree = plugin._tree_items(doc.chunk)
        assert tree[0]["label"] == "terrio" and len(tree[0]["children"]) == 3
        assert any("celle cambiate" in text for _, text in shown)
        pane.table.selectRow(0)
        pid = pane.current_id()
        pane.b_remove.click()
        assert pane.table.rowCount() == 2 and pid not in [e["id"] for e in pane.entries]
        plugin.deactivate()
        assert plugin._qgis_entries not in window.qgis_providers
    finally:
        app.document = previous


def test_the_virtual_cloud_dialog_makes_a_chunk_of_the_tiles(tmp_path, monkeypatch):
    from pyarchinit_photogrammetry.app import app

    doc = _project(tmp_path)
    n = len(doc.chunk.point_cloud)
    _tiles(doc, tmp_path / "tiles")
    answers = {"files": f"{tmp_path / 'tiles' / '2023'};{tmp_path / 'tiles' / '2024'}", "label": "anni"}
    plugin, window, shown = _plugin(tmp_path, monkeypatch, answers)
    window.doc = doc  # the open project of the window
    previous, app.document = app.document, doc
    try:
        plugin.vpc_dialog()
    finally:
        app.document = previous
    new = next(c for c in doc.chunks if c.label == "anni")
    assert doc.chunk is new, "the new chunk is the active one"
    assert len(new.point_cloud) == 2 * n and shown[-1][1].endswith("da 8 tasselli in anni.")
    assert not list((tmp_path / "_data" / "vpc").glob("*.vpc")), "the index of the plugin folder is not kept"


def test_the_command_line_of_the_steps(tmp_path, capsys):
    import pyarchinit_photogrammetry as ppg

    from ppg_terrio import TerrioPlugin
    from pyarchinit_photogrammetry.plugins import Context

    doc = _project(tmp_path)
    tiles = _tiles(doc, tmp_path / "tiles", years=(2024,))
    plugin = TerrioPlugin()
    plugin.activate(Context("terrio", tmp_path / "_data"))
    project = str(doc.path)
    assert plugin.command("--threads", "2", "contours", project, "--interval", "0.25") == 0
    assert runtime.threads() == 2
    runtime.set_threads(0)
    assert plugin.command("burn", project, str(_excavation(tmp_path / "scavo.gpkg")), "--attribute", "prof", "--add",
                          "--where", "tipo = 'scavo'") == 0
    assert "400 cells changed" in capsys.readouterr().out
    assert plugin.command("vector", project, str(_sites(tmp_path / "siti.parquet"))) == 0
    assert "3 features" in capsys.readouterr().out
    assert plugin.command("vpc", *map(str, tiles), "--output", str(tmp_path / "indice.vpc")) == 0
    assert "4 tiles" in capsys.readouterr().out
    assert plugin.command("vpc", project, str(tmp_path / "indice.vpc"), "--label", "lidar", "--survey",
                          "rilievo") == 0
    assert "(4 tiles)" in capsys.readouterr().out
    saved = ppg.Document.open(doc.path)
    kinds = sorted(e["kind"] for e in saved.chunk.meta["terrio_products"])
    assert kinds == ["contours", "dem_version", "vector"] and saved.chunk.label == "rilievo"
    assert any(c.label == "lidar" for c in saved.chunks)
    assert plugin.command("burn", project, str(tmp_path / "scavo.gpkg")) == 1, "neither attribute nor value"


# ------------------------------------------------------------------ fixes after the review of 0.4.0
class _View:
    """The 2D view as the plugin uses it: layers by name, drawn in batches."""

    def __init__(self):
        self.tr, self.layers = object(), {}

    def batch(self):
        from contextlib import nullcontext

        return nullcontext()

    def add_polygon(self, coords, label="", color="", fill_alpha=0, layer="", attrs=None):
        self.layers.setdefault(layer, []).append(coords)

    def add_dots(self, xy, color, layer="", attrs=None):
        self.layers.setdefault(layer, []).append(xy)

    def remove_layer(self, name):
        self.layers.pop(name, None)


def test_a_raster_reload_keeps_the_tab_and_forgets_the_drawings_of_another_chunk(tmp_path, monkeypatch):
    from ppg_terrio import surfaces
    from pyarchinit_photogrammetry.app import app

    doc = _project(tmp_path)
    plugin, window, shown = _plugin(tmp_path, monkeypatch, {})
    window.ortho_view, window.line_layers, window.views = _View(), {}, []
    window._add_line_feature = lambda name, xy, colour, label, attrs, width=1.0: \
        window.line_layers.setdefault(name, []).append(xy)
    window.show_view = lambda view: window.views.append(view)
    previous, app.document = app.document, doc
    try:
        entry = surfaces.contours(doc.chunk, interval=0.5)
        plugin.show_product(entry["id"])
        assert len(window.views) == 1 and window.line_layers and window.ortho_view.layers
        plugin._redraw()  # a raster loaded again: drawn again, the tab left as it is
        assert len(window.views) == 1 and window.line_layers and window.ortho_view.layers
        other = doc.add_chunk("altro")
        doc.chunk = other
        plugin._redraw()  # another chunk: the drawings of the first one go
        assert not window.line_layers and not window.ortho_view.layers and not plugin._shown
    finally:
        app.document = previous


def _restamp(index, crs_of):
    """The ``.vpc`` ``index`` with the reference system of its tiles changed: ``crs_of(i)`` an EPSG code, or None to
    leave the tile without one."""
    data = json.loads(index.read_text())
    for i, f in enumerate(data["features"]):
        props = f["properties"]
        for key in [k for k in props if k.startswith("proj:") and k != "proj:bbox"]:
            props.pop(key)
        code = crs_of(i)
        if code is not None:
            props["proj:epsg"] = code
    index.write_text(json.dumps(data))
    return index


def test_an_index_given_by_the_user_with_tiles_of_two_systems_is_refused(tmp_path):
    from ppg_terrio import clouds, vpc

    doc = _project(tmp_path)
    tiles = _tiles(doc, tmp_path / "tiles", years=(2024,))
    code = int(CRS.split(":")[1])
    mixed = _restamp(vpc.build(tiles, tmp_path / "misto.vpc"), lambda i: code if i else 4326)
    with pytest.raises(ValueError, match="2"):
        vpc.read(mixed)
    with pytest.raises(ValueError):
        clouds.import_cloud(doc, mixed, label="misto")
    partly = _restamp(vpc.build(tiles, tmp_path / "in_parte.vpc"), lambda i: code if i else None)
    with pytest.raises(ValueError, match="(?i)unknown|sconosciut"):
        vpc.read(partly)
    assert [c.label for c in doc.chunks] == ["rilievo"]


def test_colours_and_intensity_are_scaled_once_over_all_the_tiles(tmp_path):
    """A tile of 16-bit colours and one whose colours stay below 256 are one cloud: scaled the same way, no seam; the
    intensity of all the tiles in one range."""
    from ppg_terrio import vpc

    folder = tmp_path / "tiles"
    folder.mkdir()
    for i, (colour, intensity) in enumerate(((65535, 1000), (200, 100))):
        n = 50
        terrio.PointCloud.from_dict({
            "x": ORIGIN[0] + 10 * i + np.arange(n) * 0.1, "y": np.full(n, ORIGIN[1] + 5.0), "z": np.full(n, 100.0),
            "red": np.full(n, colour, np.uint16), "green": np.full(n, colour, np.uint16),
            "blue": np.full(n, colour, np.uint16)}, crs=CRS).write(str(folder / f"c{i}.laz"))
        terrio.PointCloud.from_dict({
            "x": ORIGIN[0] + 10 * i + np.arange(n) * 0.1, "y": np.full(n, ORIGIN[1] + 5.0), "z": np.full(n, 100.0),
            "intensity": np.linspace(0, intensity, n).astype(np.uint16)}, crs=CRS).write(str(folder / f"i{i}.laz"))
    xyz, rgb, cls, crs, tile, names = vpc.read(vpc.build([folder / "c0.laz", folder / "c1.laz"], tmp_path / "c.vpc"))
    second = np.asarray([names[k].endswith("c1.laz") for k in tile])
    assert rgb[~second].max() == 255 and rgb[second].max() == round(200 / 257), "one scale for all the tiles"
    xyz, rgb, cls, crs, tile, names = vpc.read(vpc.build([folder / "i0.laz", folder / "i1.laz"], tmp_path / "i.vpc"))
    second = np.asarray([names[k].endswith("i1.laz") for k in tile])
    assert rgb[~second].max() == 255 and rgb[second].max() == pytest.approx(25, abs=1), "one range of intensity"


def _geojson(path, n_far=2000):
    """A GeoJSON layer (no spatial index): three sites on the survey, many far away."""
    rng = np.random.default_rng(1)
    near = [(ORIGIN[0] + x, ORIGIN[1] + y) for x, y in ((5, 5), (20, 30), (35, 12))]
    away = [(ORIGIN[0] + rng.uniform(10000, 30000), ORIGIN[1] + rng.uniform(10000, 30000)) for _ in range(n_far)]
    features = [{"type": "Feature", "properties": {"nome": f"sito {i}"},
                 "geometry": {"type": "Point", "coordinates": list(xy)}} for i, xy in enumerate(near + away)]
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features,
                                "crs": {"type": "name", "properties": {"name": f"urn:ogc:def:crs:{CRS.replace(':', '::')}"}}}))
    return path


def test_a_web_layer_without_an_index_is_downloaded_once_and_only_when_allowed(tmp_path):
    from ppg_terrio import products, vectors

    doc = _project(tmp_path)
    web = tmp_path / "web"
    web.mkdir()
    size = _geojson(web / "siti.geojson").stat().st_size
    server = _Ranges(web)
    try:
        url = f"{server.url}/siti.geojson"
        assert vectors.whole_download(url) == size, "the size, asked before any download"
        with pytest.raises(vectors.TooLarge):
            vectors.web_layer(doc.chunk, url, whole_limit=size // 2)
        assert sum(server.sent) == 0, "nothing downloaded before the answer"
        entry = vectors.web_layer(doc.chunk, url, whole_limit=size // 2, allow_whole=True)
    finally:
        server.close()
    found = _features(products.path(doc.chunk, entry), entry["layers"][0]["table"])
    assert sorted(p["nome"] for p, _ in found) == ["sito 0", "sito 1", "sito 2"]
    assert sum(server.sent) == size, "downloaded once"
    assert vectors.whole_download(str(web / "siti.geojson")) is None, "a file on disk is no download"


def test_a_cancel_after_a_warning_on_a_grid_stays_a_cancel():
    import warnings

    from ppg_terrio import transforms
    from pyarchinit_photogrammetry.core.progress import Cancelled

    def call():
        warnings.warn("missing grid egm08_25.tif", UserWarning)
        raise Cancelled("Annullato")

    with pytest.warns(UserWarning, match="grid"), pytest.raises(Cancelled):  # the warning passed on, not swallowed
        transforms._strict(call, "EPSG:4979", "EPSG:3855", "test", warping=True)


def test_the_command_line_of_virtual_clouds_says_what_is_missing_and_writes_only_its_own_files(tmp_path, capsys):
    from ppg_terrio import TerrioPlugin
    from pyarchinit_photogrammetry.plugins import Context

    doc = _project(tmp_path)
    tiles = _tiles(doc, tmp_path / "tiles", years=(2024,))
    plugin = TerrioPlugin()
    plugin.activate(Context("terrio", tmp_path / "_data"))
    assert plugin.command("vpc", "--output", str(tmp_path / "x.vpc")) == 2
    assert "tiles" in capsys.readouterr().out
    assert plugin.command("vpc", str(tmp_path / "manca.ppg"), str(tiles[0])) == 2
    assert "manca.ppg" in capsys.readouterr().out
    keep = tmp_path / "_data" / "vpc"
    keep.mkdir(parents=True)
    (keep / "anni.vpc").write_text("not ours")
    (tmp_path / "evil.vpc").write_text("not ours")
    assert plugin.command("vpc", str(doc.path), *map(str, tiles), "--label", "anni") == 0
    assert plugin.command("vpc", str(doc.path), *map(str, tiles), "--label", "../evil") == 0
    assert (keep / "anni.vpc").read_text() == "not ours" and (tmp_path / "evil.vpc").read_text() == "not ours"
    assert sorted(p.name for p in keep.iterdir()) == ["anni.vpc"], "the index made on the way is gone"


def test_a_step_that_fails_while_writing_leaves_no_file_behind(tmp_path, monkeypatch):
    from ppg_terrio import environment, products, rasters, surfaces, vectors

    doc = _project(tmp_path)
    chunk = doc.chunk
    lib = environment.load()

    def boom(*a, **k):
        raise OSError("disk full")

    with monkeypatch.context() as m:
        m.setattr(lib, "write_vector", boom)
        with pytest.raises(OSError):
            surfaces.contours(chunk, interval=0.5)
        with pytest.raises(OSError):
            vectors.web_layer(chunk, str(_sites(tmp_path / "siti.gpkg")))
    for sub in ("contours", "vectors"):
        assert not list(products.folder(chunk, sub).iterdir()), sub
    before = set((chunk.data_dir / "versions").rglob("*")) if (chunk.data_dir / "versions").exists() else set()
    monkeypatch.setattr(rasters, "write_legend", boom)
    with pytest.raises(OSError):
        rasters.reference_raster(chunk, str(_land_cover(tmp_path / "uso.tif")), product="orthomosaic")
    after = set((chunk.data_dir / "versions").rglob("*")) if (chunk.data_dir / "versions").exists() else set()
    left = [p for p in after - before if p.is_file() or p.parent.name == "orthomosaic"]
    assert not left and not products.products(chunk), left


def test_a_geojson_layer_is_read_within_the_thread_limit(tmp_path, monkeypatch):
    """A GeoJSON layer burned under a limit of 4 threads: by one thread with terrio 0.14.0-0.14.1 (which panic
    otherwise), by the step's limit from 0.14.2."""
    from ppg_terrio import surfaces

    doc = _project(tmp_path)
    monkeypatch.setattr(runtime, "threads", lambda: 4)
    out = surfaces.burn(doc.chunk, _excavation(tmp_path / "scavo.geojson"), attribute="prof", add=True,
                        where="tipo = 'scavo'")
    assert out["cells"] == 400


def test_only_the_terrio_releases_with_the_geojson_panic_read_it_by_one_thread():
    """opengeos/terrio#1939: 0.14.0 and 0.14.1 read GeoJSON by one thread, 0.14.2 and later within the step's limit,
    other formats always within it."""
    limits = []

    class Fake:
        def __init__(self, version):
            self.__version__ = version

        @contextmanager
        def thread_limit(self, n):
            limits.append(n)
            yield

    for version, source, expected in [("0.14.0", "a.geojson", [1]), ("0.14.1", "b.json?x=1", [1]),
                                      ("0.14.2", "a.geojson", []), ("0.14.10", "a.ndjson", []),
                                      ("0.14.1", "a.gpkg", [])]:
        limits.clear()
        with runtime.vector_read(Fake(version), source):
            pass
        assert limits == expected, (version, source, limits)

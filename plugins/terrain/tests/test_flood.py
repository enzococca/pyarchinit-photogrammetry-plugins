"""Rain and flooding on a synthetic DEM with two cones of known volume, one spilling into the other: the water adds up,
nothing floods after the rain, the infiltration, the units, the cells, the products kept and removed, the command, the window."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np
import pytest

import pyarchinit_photogrammetry as ppg
from ppg_terrain import export, flood, terrain

pytest.importorskip("lidar_rs")

CELL = 0.5
N = 200
UPPER, LOWER = (50.0, 30.0, 6.0, 1.5), (50.0, 60.0, 6.0, 1.0)  # x, y (m from the top left), radius, depth


def _dem(tmp_path: Path, crs="EPSG:32633", unit: float = 1.0, pits=(UPPER, LOWER), z=None):
    """A plain sloping south with the cones, 100 x 100 m (or the heights ``z``); ``unit``: metres in the unit of the CRS."""
    import rasterio
    from rasterio.transform import from_origin

    y, x = (np.mgrid[0:N, 0:N] + 0.5) * CELL
    if z is None:
        z = 100.0 + 0.02 * (N * CELL - y)
        for px, py, r, d in pits:
            z -= d * np.clip(1 - np.hypot(x - px, y - py) / r, 0, 1)
        z[:3] = np.nan
    doc = ppg.Document()
    ch = doc.add_chunk("Campo")
    doc.save(tmp_path / "campo.ppg")
    ch.crs = crs
    path = ch.data_dir / "dem.tif"
    with rasterio.open(path, "w", driver="GTiff", height=N, width=N, count=1, dtype="float32", crs=crs,
                       transform=from_origin(500000.0, 4500000.0, CELL / unit, CELL / unit), nodata=float("nan")) as dst:
        dst.write((z / unit).astype(np.float32), 1)
    ch._set_product("dem", path)
    doc.save()
    return doc, ch


def _table(chunk, table):
    from pyarchinit_photogrammetry.io import gpkg

    return gpkg.read_table(terrain.folder(chunk) / "allagamento.gpkg", table)


def test_the_water_adds_up_and_stops_with_the_rain(tmp_path):
    _doc, ch = _dem(tmp_path)
    r = flood.simulate(ch, rain_mm=50, hours=2)
    assert r["basins"] == 2 and r["spills"] == 0  # half full: nothing spills
    valid = N * (N - 3) * CELL**2
    assert r["water"]["rain_m3"] == pytest.approx(valid * 0.05)
    assert r["water"]["rain_m3"] == pytest.approx(r["water"]["ponded_m3"] + r["water"]["left_m3"] + r["water"]["infiltrated_m3"])
    hours, _tr, _crs = terrain.load(ch, "flood_hours")
    wet = hours[np.isfinite(hours)]
    assert wet.size and wet.min() >= 0 and wet.max() <= 2.0
    basins = _table(ch, "conche_allagate")
    assert sum(a["water_m3"] for _g, a in basins) == pytest.approx(r["water"]["ponded_m3"])
    assert all(0 < a["filled_pct"] < 100 and a["fill_h"] is None for _g, a in basins)
    for geom, a in basins:  # the polygon lies on its cone and has the area written
        assert geom.area == pytest.approx(a["area_m2"], rel=0.02)
        assert abs(geom.centroid.x - 500050.0) < 1.0


def test_the_spill_paths_lie_where_the_water_runs(tmp_path):
    """The cones away from the diagonal of the DEM: columns taken for rows would put the paths elsewhere."""
    _doc, ch = _dem(tmp_path, pits=((20.0, 30.0, 6.0, 1.5), (20.0, 60.0, 6.0, 1.0)))
    assert flood.simulate(ch, rain_mm=1000, hours=2)["spills"] == 2
    basins = {a["id"]: g for g, a in _table(ch, "conche_allagate")}
    for line, a in _table(ch, "sfiori"):
        assert basins[a["from_id"]].distance(line) < 2 * CELL
        assert a["to_id"] == 0 or basins[a["to_id"]].distance(line) < 2 * CELL
        assert all(500010 < x < 500030 and 4499900 <= y <= 4500000 for x, y in line.coords)


def test_a_full_basin_spills_into_the_one_below(tmp_path):
    _doc, ch = _dem(tmp_path)
    r = flood.simulate(ch, rain_mm=1000, hours=2)
    assert r["spills"] == 2
    basins = {a["id"]: (g, a) for g, a in _table(ch, "conche_allagate")}
    upper = next(i for i, (g, _a) in basins.items() if g.centroid.y > 4499960)
    lower = next(i for i in basins if i != upper)
    spills = {a["from_id"]: (g, a) for g, a in _table(ch, "sfiori")}
    assert spills[upper][1]["to_id"] == lower and spills[lower][1]["to_id"] == 0  # 0: out of the DEM
    line = spills[upper][0]
    assert line.coords[0][1] > line.coords[-1][1]  # it runs down, to the south
    for _g, a in basins.values():
        assert a["filled_pct"] == pytest.approx(100) and 0 < a["fill_h"] <= 2 and a["spilled_m3"] > 0
    # the capacity against the cone itself, cut by the plane at the spill level
    y, x = (np.mgrid[0:N, 0:N] + 0.5) * CELL
    z = 100.0 + 0.02 * (N * CELL - y) - UPPER[3] * np.clip(1 - np.hypot(x - UPPER[0], y - UPPER[1]) / UPPER[2], 0, 1)
    near = np.hypot(x - UPPER[0], y - UPPER[1]) <= UPPER[2]
    volume = np.clip(basins[upper][1]["spill_level"] - z, 0, None)[near].sum() * CELL**2
    assert basins[upper][1]["capacity_m3"] == pytest.approx(volume, rel=0.02)


# a trench: what an excavation is, and what lidar-rs alone gets wrong (it measures a basin up to its highest ground cell)
@pytest.mark.parametrize("ground", ["slope", "flat"])
@pytest.mark.parametrize("floor", ["smooth", "grain", "pits"])
def test_a_trench_with_vertical_walls(tmp_path, ground, floor):
    y, x = np.mgrid[0:N, 0:N]
    z = 100.0 + (0.001 * (x + 0.5 * y) if ground == "slope" else 0.0 * x)
    z[80:120, 60:140] = 99.0  # 20 x 40 m, about 1 m deep
    if floor == "grain":
        z[80:120, 60:140] += np.random.default_rng(0).normal(0, 0.003, (40, 80))
    if floor == "pits":
        z[85:95, 65:75] -= 0.5
        z[100:110, 100:120] -= 0.3
    _doc, ch = _dem(tmp_path, z=z)
    r = flood.simulate(ch, rain_mm=3000)
    roots = [(g, a) for g, a in _table(ch, "conche_allagate") if a["parent"] == 0]
    (geom, a), = roots
    inside = np.zeros(z.shape, bool)
    inside[80:120, 60:140] = True
    around = z[79:121, 59:141].copy()
    around[1:-1, 1:-1] = np.inf
    spill = around.min()  # the lowest cell of the rim
    true = (spill - z[inside]).sum() * CELL**2
    assert a["spill_level"] == pytest.approx(spill, abs=0.01)
    assert a["bottom"] == pytest.approx(z.min(), abs=1e-4) and a["depth_max"] == pytest.approx(spill - z.min(), abs=0.01)
    assert a["area_m2"] == pytest.approx(800, rel=0.01) and geom.area == pytest.approx(800, rel=0.01)
    assert a["capacity_m3"] == pytest.approx(true, rel=0.01) and a["filled_pct"] == pytest.approx(100, abs=0.1)
    assert r["water"]["ponded_m3"] == pytest.approx(true, rel=0.01)
    with open(terrain.folder(ch) / "allagamento_curve.csv", newline="") as fh:
        curve = [{k: float(v) for k, v in row.items()} for row in csv.DictReader(fh)]
    curve = [c for c in curve if c["basin"] == a["id"]]
    assert curve[0]["volume_m3"] == 0 and curve[-1]["volume_m3"] == pytest.approx(true, rel=0.01)
    half = min(curve, key=lambda c: abs(c["level"] - 99.5))
    assert half["volume_m3"] == pytest.approx(np.clip(half["level"] - z[inside], 0, None).sum() * CELL**2, rel=0.01)


def test_infiltration_is_taken_from_the_rain_everywhere(tmp_path):
    _doc, ch = _dem(tmp_path)
    dry = flood.simulate(ch, rain_mm=30, hours=2)["water"]
    wet = flood.simulate(ch, rain_mm=50, hours=2, infiltration_mm_h=10)["water"]
    assert wet["ponded_m3"] == pytest.approx(dry["ponded_m3"])
    assert wet["infiltrated_m3"] == pytest.approx(wet["rain_m3"] * 0.4)
    before = terrain.entry(ch, "flood_hours")
    with pytest.raises(ValueError, match="assorbe"):
        flood.simulate(ch, rain_mm=50, hours=2, infiltration_mm_h=25)
    assert terrain.entry(ch, "flood_hours") == before


def test_the_curve_of_a_basin_grows_with_the_level(tmp_path):
    _doc, ch = _dem(tmp_path)
    flood.simulate(ch)
    with open(terrain.folder(ch) / "allagamento_curve.csv", newline="") as fh:
        rows = [{k: float(v) for k, v in row.items()} for row in csv.DictReader(fh)]
    assert {r["basin"] for r in rows} == {1.0, 2.0}
    for basin in (1.0, 2.0):
        mine = [r for r in rows if r["basin"] == basin]
        assert len(mine) > 5
        for key in ("level", "depth_m", "area_m2", "volume_m3"):
            values = [r[key] for r in mine]
            assert values == sorted(values)


def test_a_dem_in_feet_gives_the_same_water(tmp_path):
    for name in ("m", "ft"):
        (tmp_path / name).mkdir()
    _d, metres = _dem(tmp_path / "m")
    _d, feet = _dem(tmp_path / "ft", "EPSG:2263", 1200 / 3937)
    a, b = flood.simulate(metres, rain_mm=1000), flood.simulate(feet, rain_mm=1000)
    assert b["water"]["ponded_m3"] == pytest.approx(a["water"]["ponded_m3"], rel=1e-3)
    level = lambda ch: max(x["spill_level"] for _g, x in _table(ch, "conche_allagate"))  # noqa: E731
    assert level(feet) == pytest.approx(level(metres) * 3937 / 1200, rel=1e-4)  # the heights in the unit of the DEM


def test_a_geographic_dem_and_a_plain_without_basins_say_why(tmp_path):
    for name in ("geo", "plain"):
        (tmp_path / name).mkdir()
    _d, ch = _dem(tmp_path / "geo", "EPSG:4326")
    with pytest.raises(RuntimeError, match="geografic"):
        flood.simulate(ch)
    _d, ch = _dem(tmp_path / "plain", pits=())
    with pytest.raises(RuntimeError, match="Nessuna conca"):
        flood.simulate(ch)
    assert terrain.entries(ch) == []
    for bad in ({"rain_mm": 0}, {"hours": 0}, {"infiltration_mm_h": -1}, {"min_area_m2": 0}, {"min_depth": 0},
                {"cell_m": -1}, {"rain_mm": math.nan}):
        with pytest.raises(ValueError):
            flood.simulate(ch, **bad)


def test_a_coarser_cell_and_a_dem_too_fine(tmp_path, monkeypatch):
    _doc, ch = _dem(tmp_path)
    fine = flood.simulate(ch, rain_mm=1000)
    coarse = flood.simulate(ch, rain_mm=1000, cell_m=1.0)
    assert coarse["cell_m"] == 1.0 and not coarse["note"]
    assert coarse["water"]["ponded_m3"] == pytest.approx(fine["water"]["ponded_m3"], rel=0.1)
    hours, _tr, _crs = terrain.load(ch, "flood_hours")
    assert hours.shape == (N, N) and np.isnan(hours[:3]).all()  # back on the DEM, its empty strip empty
    monkeypatch.setattr(flood, "MAX_CELLS", 10_000)
    r = flood.simulate(ch, rain_mm=1000)
    assert r["cell_m"] >= 1.0 and f"{r['cell_m']:g} m" in r["note"]
    assert terrain.entry(ch, "flood_hours")["note"] == r["note"]


def test_cancelled_halfway_leaves_what_was_there(tmp_path):
    from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

    _doc, ch = _dem(tmp_path)
    flood.simulate(ch, gif=True)
    folder = terrain.folder(ch)
    before = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    assert set(before) == {"flood_hours.tif", "allagamento.gpkg", "allagamento_curve.csv", "allagamento.gif"}
    for stop in (0.2, 0.75):
        progress = Progress(lambda f, m: progress.cancel() if f >= stop else None)
        with pytest.raises(Cancelled):
            flood.simulate(ch, rain_mm=1000, gif=True, progress=progress)
        assert {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()} == before


def test_the_animation_and_the_files_of_the_product(tmp_path):
    from PIL import Image

    _doc, ch = _dem(tmp_path)
    flood.simulate(ch, rain_mm=1000, gif=True)
    with Image.open(terrain.folder(ch) / "allagamento.gif") as im:
        assert im.n_frames == flood.FRAMES + 1
        first = np.asarray(im.convert("RGB")).astype(int)
        im.seek(im.n_frames - 1)
        last = np.asarray(im.convert("RGB")).astype(int)
    blue = lambda a: int((a[..., 2] - a[..., 0] > 60).sum())  # noqa: E731
    assert blue(first) == 0 and blue(last) > 100
    export.export_raster(ch, "flood_hours", tmp_path / "out" / "pioggia.tif")
    assert {p.name for p in (tmp_path / "out").iterdir()} == {"pioggia.tif", "pioggia.csv", "pioggia.gif"}
    flood.simulate(ch, rain_mm=1000)  # without the animation: the one of before is of another run
    assert not (terrain.folder(ch) / "allagamento.gif").exists()
    out = export.export_gpkg(ch, tmp_path / "all.gpkg")
    from pyarchinit_photogrammetry.io import gpkg

    assert len(gpkg.read_table(out, "conche_allagate")) == 2 and len(gpkg.read_table(out, "sfiori")) == 2
    rasters, vectors = export.qgis_entries(ch)
    assert "Terreno: Ore di allagamento" in {r["name"] for r in rasters}
    assert {v["table"]: v["geometry"] for v in vectors} == {"conche_allagate": "POLYGON", "sfiori": "LINESTRING"}
    terrain.remove(ch, "flood_hours")
    assert terrain.entries(ch) == [] and not [p for p in terrain.folder(ch).iterdir() if p.is_file()]


def _plugin(tmp_path, doc, window=None):
    from ppg_terrain import TerrainPlugin
    from pyarchinit_photogrammetry.app import app
    from pyarchinit_photogrammetry.plugins import Context

    app.document = doc
    plugin = TerrainPlugin()
    plugin.activate(Context("terrain", tmp_path / "plugin", window=window))
    return plugin


def test_command(tmp_path, capsys):
    doc, ch = _dem(tmp_path)
    plugin = _plugin(tmp_path, doc)
    assert plugin.command("flood", str(doc.path), "--rain", "1000", "--hours", "3", "--gif") == 0
    out = capsys.readouterr().out
    assert json.loads(out[out.index("{\n"):])["spills"] == 2
    saved = terrain.entry(ppg.Document.open(doc.path).chunk, "flood_hours")
    assert saved["params"]["hours"] == 3.0
    assert plugin.command("flood", str(doc.path), "--rain", "5", "--infiltration", "50") == 1
    assert "error:" in capsys.readouterr().err


def test_in_the_window(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("PPG_RENDERER", "software")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    QApplication.instance() or QApplication([])
    from pyarchinit_photogrammetry.gui import dialogs, main_window

    doc, ch = _dem(tmp_path)
    w = main_window.MainWindow(doc, autoconnect=False)
    w.runner.show_dialog = False
    try:
        plugin = _plugin(tmp_path, doc, w)
        asked = {}

        def ask(_parent, _title, fields, intro="", **_k):
            asked.update({f.name: f for f in fields})
            return {"rain": 1000.0, "hours": 2.0, "infiltration": 0.0, "min_area": 1.0, "min_depth": 0.05, "cell": 0.0, "gif": False}

        monkeypatch.setattr(dialogs.ParamDialog, "ask", ask)
        monkeypatch.setattr(plugin.context, "run", lambda _title, job, done=None: done(job(None)))
        plugin.pane.b_flood.click()
        assert set(asked) == {"rain", "hours", "infiltration", "min_area", "min_depth", "cell", "gif"}
        assert plugin.overlay is not None and plugin.overlay.product_id == "flood_hours"
        assert "Terreno: conche allagate" in w.ortho_view.layers and len(w.line_layers["Terreno: sfiori"]) == 2
        monkeypatch.setattr(dialogs, "choice", lambda *a, **k: 0)
        assert plugin.remove("flood_hours")
        assert "Terreno: conche allagate" not in w.ortho_view.layers and "Terreno: sfiori" not in w.line_layers
        plugin.deactivate()
        plugin.context.release()
    finally:
        w.setWindowModified(False)
        w.close()

"""The method of the anomaly map on synthetic scenes (design 2026-11-30, sections 2 and 4): per-layer robust
z-scores, the common grid, the concordance per target, the polygons, the coverage, the groups, the turned and the
local grids, and the check with the boreholes."""
from __future__ import annotations

import numpy as np
import pytest
import synth
from shapely.geometry import LineString, Point

from ppg_anomalies import engine


def crop(seed=1, signs=None, group="sentinel2:2023-summer", sid="sentinel2:ndvi", **kw):
    z, tr = synth.sentinel(seed=seed, **kw)
    return engine.Source(sid, z, tr, synth.CRS, name="NDVI z", scale="z", quantity="ndvi_z",
                         signs=signs or {"wall": -1, "ditch": 1}, group=group, uncertainty_m=5.0)


def mag(sid="geophysics:mag", seed=200, **kw):
    v, tr = synth.magnetometry(seed=seed, **kw)
    return engine.Source(sid, v, tr, synth.CRS, name="Magnetometria", scale="raw", quantity="magnetic",
                         signs={"wall": 0, "ditch": 1}, group="geophysics:mag", uncertainty_m=0.5)


def gpr():
    v, tr = synth.gpr()
    return engine.Source("geophysics:gpr", v, tr, synth.CRS, name="GPR 0.4-0.6 m", scale="raw",
                         quantity="gpr_amplitude", signs={"wall": 1, "ditch": 0}, group="geophysics:gpr",
                         uncertainty_m=0.5)


def dev():
    v, tr = synth.relief()
    return engine.Source("terrain:dev", v, tr, synth.CRS, name="Rilievo relativo", scale="raw", quantity="relief",
                         signs={"wall": 1, "ditch": -1}, group="terrain", uncertainty_m=0.25)


def scene(**over):
    parts = {"crop": crop(), "mag": mag(), "gpr": gpr(), "dev": dev()}
    parts.update(over)
    return [s for s in parts.values() if s is not None]


def wall_axis():
    return LineString([(synth.WALL_X[0], synth.WALL_Y), (synth.WALL_X[1], synth.WALL_Y)])


def by_target(result, target):
    return [p for p in result.polygons if p["target"] == target]


@pytest.fixture(scope="module")
def full():
    return engine.compute(scene(), synth.CRS, area=synth.AREA)


# ------------------------------------------------------------------ the parts
def test_robust_z_is_the_sentinel2_convention():
    rng = np.random.default_rng(0)
    v = rng.normal(5.0, 2.0, 20000)
    v[:10] = 100.0
    z, st = engine.robust_z(v)
    med = np.median(v)
    mad = 1.4826 * np.median(np.abs(v - med))
    assert st["median"] == pytest.approx(med) and st["spread"] == pytest.approx(mad)
    assert z[0] == pytest.approx((100.0 - med) / mad, rel=1e-5)
    assert abs(np.median(z)) < 1e-6


def test_the_valid_cells_are_eroded_by_two_cells():
    v = np.ones((20, 20), "float32")
    v[8, 8] = np.nan
    z, valid = engine.score(engine.Source("a", v, synth.from_origin(0, 20, 1, 1), synth.CRS, scale="z"))
    assert not valid[:2].any() and not valid[:, -2:].any() and valid[2, 2]  # the borders of the grid
    assert not valid[6:11, 8].any() and not valid[8, 6:11].any() and valid[5, 8] and valid[8, 11]
    assert np.isnan(z[~valid]).all()


def test_the_common_grid_is_the_finest_cell_bounded_to_4000_cells():
    g = engine.common_grid(scene(), synth.CRS, area=synth.AREA)
    assert g.cell == pytest.approx(0.25) and (g.width, g.height) == (480, 400)
    big = engine.common_grid(scene(), synth.CRS, area=synth.AREA, max_side=200)
    assert max(big.width, big.height) <= 200 and big.cell == pytest.approx(0.6)
    assert engine.common_grid(scene(), synth.CRS, area=synth.AREA, cell=1.0).width == 120


# ------------------------------------------------------------------ the scene
def test_the_buried_wall(full):
    walls = by_target(full, "wall")
    assert len(walls) == 1, [(p["target"], p["area_m2"], p["sources"]) for p in full.polygons]
    w = walls[0]
    assert set(w["sources"]) == {"sentinel2:2023-summer", "geophysics:mag"}
    assert w["geometry"].centroid.distance(wall_axis()) < 2.0
    assert w["n_sources"] == 2 and w["c_max"] >= 0.5 and w["area_m2"] >= 4.0
    assert 30.0 < w["geometry"].length / 2 < 60.0  # about the wall's length


def test_the_ditch(full):
    ditches = by_target(full, "ditch")
    assert len(ditches) == 1, [(p["target"], p["area_m2"], p["sources"]) for p in full.polygons]
    d = ditches[0]
    assert set(d["sources"]) == {"terrain", "geophysics:gpr"}
    x, y = d["geometry"].representative_point().coords[0]
    assert synth.ditch_distance(np.array(x), np.array(y)) < 2.0
    assert "z_terrain" in d and d["z_terrain"] > 2.0


def test_many_noise_draws_find_the_wall_and_the_ditch_every_time():
    """Twelve draws of the noise of every source: the wall and the ditch every time; what else comes is a small
    blob of magnetic noise beside the wall, inside the crop mark's 5 m tolerance - never elsewhere."""
    for k in range(12):
        srcs = [crop(seed=100 + k), mag(seed=200 + k),
                engine.Source("geophysics:gpr", *synth.gpr(seed=300 + k), synth.CRS, scale="raw",
                              quantity="gpr_amplitude", signs={"wall": 1, "ditch": 0}, group="geophysics:gpr",
                              uncertainty_m=0.5),
                engine.Source("terrain:dev", *synth.relief(seed=400 + k), synth.CRS, scale="raw", quantity="relief",
                              signs={"wall": 1, "ditch": -1}, group="terrain", uncertainty_m=0.25)]
        r = engine.compute(srcs, synth.CRS, area=synth.AREA)
        walls = sorted(by_target(r, "wall"), key=lambda p: -p["area_m2"])
        assert walls and walls[0]["geometry"].centroid.distance(wall_axis()) < 2.0, k
        assert len(by_target(r, "ditch")) == 1, k
        for extra in walls[1:]:
            assert extra["area_m2"] < 10.0 and extra["geometry"].distance(wall_axis()) < 10.0, k


def test_the_outputs_of_the_grid(full):
    assert set(full.concordance) == {"wall", "ditch"}
    c = full.concordance["wall"]
    assert c.dtype == np.float32 and np.nanmax(c) <= 1.0 and np.nanmin(c) >= 0.0
    assert full.count["wall"].dtype == np.uint8 and full.support.dtype == np.uint8
    assert full.bits["wall"].dtype == np.uint16
    keys = [g["key"] for g in full.groups]
    assert keys == ["sentinel2:2023-summer", "geophysics:mag", "geophysics:gpr", "terrain"]
    row, col = full.grid.index(synth.X0 + 40.0, synth.WALL_Y - 0.5)
    on = {g["key"] for g in full.groups if full.bits["wall"][row, col] & (1 << g["bit"])}
    assert on == {"sentinel2:2023-summer", "geophysics:mag"} and full.count["wall"][row, col] == 2
    assert full.support[row, col] == 3  # crop marks, magnetometry and relief cover the wall; the GPR does not


def test_a_ferrous_spike_seen_by_one_source_makes_no_polygon(full):
    spike = Point(synth.SPIKE)
    assert not any(p["geometry"].distance(spike) < 3.0 for p in full.polygons)
    row, col = full.grid.index(*synth.SPIKE)
    assert full.count["ditch"][row, col] == 1  # the magnetometry alone


def test_a_field_boundary_makes_no_polygon():
    """A step of NDVI at a field boundary: the median background takes it away (no cell of the boundary above the
    threshold); with the Gaussian background it stays an edge, which one source alone never makes a polygon of."""
    v, tr = synth.ndvi_step()
    step = engine.Source("s2:ndvi_raw", v, tr, synth.CRS, scale="raw", quantity="ndvi", background_m=30.0,
                         background="median", signs={"wall": -1, "ditch": 1}, group="s2", uncertainty_m=5.0)
    x, _y = synth.centres(tr, *v.shape)
    _z, valid = engine.score(step)
    edge = valid & (np.abs(x - (synth.X0 + 70.0)) < 10.0)  # the two columns beside the boundary
    share = {}
    for method in ("median", "gaussian"):
        step.background = method
        z, _valid = engine.score(step)
        share[method] = float((np.abs(z[edge]) >= 2.0).mean())
    assert share["median"] < 0.3 and share["gaussian"] > 0.5, share
    for method in ("median",):
        step.background = method
        result = engine.compute([step, mag(), dev()], synth.CRS, area=synth.AREA)
        boundary = LineString([(synth.X0 + 70.0, synth.Y0), (synth.X0 + 70.0, synth.Y0 + synth.H)])
        assert not any(p["geometry"].distance(boundary) < 5.0 and "s2" in p["sources"]
                       for p in result.polygons if not p["geometry"].intersects(wall_axis().buffer(4.0))), method


def test_flipping_the_crop_mark_sign_loses_the_wall():
    result = engine.compute(scene(crop=crop(signs={"wall": 1, "ditch": -1})), synth.CRS, area=synth.AREA)
    assert not by_target(result, "wall")


def test_coverage_part_of_the_wall_outside_the_magnetometry():
    result = engine.compute(scene(mag=mag(x0=synth.X0 + 35.0)), synth.CRS, area=synth.AREA)
    walls = by_target(result, "wall")
    assert len(walls) == 1 and walls[0]["geometry"].bounds[0] > synth.X0 + 33.0
    row, col = result.grid.index(synth.X0 + 25.0, synth.WALL_Y)  # the wall outside the magnetometry
    assert result.support[row, col] == 2  # crop marks and relief
    assert result.count["wall"][row, col] == 1
    assert result.concordance["wall"][row, col] == pytest.approx(0.5)  # 1 of the 2 covering


def test_a_turned_grid_is_warped_in_place():
    """The same magnetometry (a pattern fixed on the ground in place of random noise) on a north-up grid and on a grid turned by 30 degrees (placed by a
    similarity): the polygons of the magnetometry alone (n >= 1) agree within 0.5 m."""
    one = engine.Params(n_min=1)
    flat = dict(noise=0.0, stripes=0.0, spike=False, texture=1.0, cell=0.25)
    north = engine.compute([mag(**flat)], synth.CRS, area=synth.AREA, params=one)
    turned = engine.compute([mag(**flat, rotation=30.0, y0=synth.Y0 + 30.0, y1=synth.Y0 + 100.0)], synth.CRS,
                            area=synth.AREA, params=one)
    a = [p for p in by_target(north, "wall") if p["geometry"].intersects(wall_axis())]
    b = [p for p in by_target(turned, "wall") if p["geometry"].intersects(wall_axis())]
    assert len(a) == 1 and len(b) == 1
    assert a[0]["geometry"].hausdorff_distance(b[0]["geometry"]) <= 0.5


def test_a_local_grid_is_left_out_with_a_note():
    local = mag()
    local.crs = "LOCAL"
    result = engine.compute([crop(), local, dev()], synth.CRS, area=synth.AREA)
    assert [e["id"] for e in result.excluded] == ["geophysics:mag"]
    assert "locale" in result.excluded[0]["reason"]
    assert any("geophysics:mag" in n for n in result.notes)
    assert not by_target(result, "wall")  # the crop mark alone
    with pytest.raises(ValueError):
        engine.compute([crop()], "LOCAL", area=synth.AREA)


def test_layers_of_one_group_cast_one_vote():
    ndvi = crop(seed=1, sid="sentinel2:ndvi")
    ndre = crop(seed=7, sid="sentinel2:ndre")
    one = engine.compute([ndvi, ndre, dev()], synth.CRS, area=synth.AREA)
    assert not by_target(one, "wall") and [g["key"] for g in one.groups] == ["sentinel2:2023-summer", "terrain"]
    ndre.group = "sentinel2:other"
    two = engine.compute([ndvi, ndre, dev()], synth.CRS, area=synth.AREA)
    assert len(by_target(two, "wall")) == 1


def test_thresholds_are_settable():
    strict = engine.compute(scene(), synth.CRS, area=synth.AREA, params=engine.Params(n_min=3))
    assert not strict.polygons
    huge = engine.compute(scene(), synth.CRS, area=synth.AREA, params=engine.Params(min_area_m2=1e6))
    assert not huge.polygons


def test_a_mask_leaves_out_what_lies_deep():
    v = np.zeros((100, 120), "float32")
    v[:, :70] = 1.0  # 1 m of deposits over the west part (the wall)
    mask = engine.Mask("landscape:dz", v, synth.from_origin(synth.X0, synth.Y0 + synth.H, 1.0, 1.0), synth.CRS,
                       above=0.5)
    result = engine.compute(scene(), synth.CRS, area=synth.AREA, masks=[mask])
    assert not by_target(result, "wall") and len(by_target(result, "ditch")) == 1


# ------------------------------------------------------------------ the boreholes
def boreholes():
    def pt(i, x, y, outcome, first=None, depth=3.0):
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [x, y]},
                "properties": {"id": i, "depth": depth, "outcome": outcome, "first_depth": first}}

    ditch_top = (synth.DITCH_C[0], synth.DITCH_C[1] + synth.DITCH_R)
    return {"type": "FeatureCollection", "features": [
        pt("S1", synth.X0 + 40.0, synth.WALL_Y, "positive", 0.6),
        pt("S2", *ditch_top, "positive", 0.8),
        pt("S3", synth.X0 + 30.0, synth.Y0 + 15.0, "negative"),
        pt("S4", *synth.SPIKE, "negative"),
        pt("S5", synth.X0 + 100.0, synth.Y0 + 60.0, "unknown"),
    ]}


def test_the_check_with_the_boreholes(full):
    check = engine.check_boreholes(full, boreholes())
    t = check["table"]
    assert (t["tp"], t["tn"], t["fp"], t["fn"], t["n"]) == (2, 2, 0, 0, 4)
    assert t["precision"] == 1.0 and t["recall"] == 1.0 and t["warning"]  # fewer than 10 boreholes
    rows = {b["id"]: b for b in check["boreholes"]}
    assert rows["S5"]["observed"] == "unknown" and rows["S1"]["predicted"] and not rows["S4"]["predicted"]
    assert rows["S1"]["distance_m"] == 0.0 and rows["S1"]["n"]["wall"] == 2
    mag_row = next(r for r in check["per_source"] if r["group"] == "geophysics:mag")
    assert mag_row["fp"] == 1  # the magnetometry alone sees the spike
    wall = by_target(full, "wall")[0]
    assert wall["check"] == "confirmed" and "S1" in wall["boreholes"]


def test_a_positive_deeper_than_the_depth_counts_as_negative(full):
    deep = boreholes()
    deep["features"][0]["properties"]["first_depth"] = 2.6  # the wall's borehole: archaeology at 2.6 m
    t = engine.check_boreholes(full, deep)["table"]
    assert (t["tp"], t["fp"]) == (1, 1)
    t = engine.check_boreholes(full, deep, max_depth=3.0)["table"]
    assert (t["tp"], t["fp"]) == (2, 0)


# ------------------------------------------------------------------ review fixes
def test_a_polygon_names_at_least_n_min_sources():
    """Three parts agreeing by different pairs (AB, CD, EF): no group covers half of the polygon, yet every cell has
    two agreeing groups - those of the cell of the highest concordance are named."""
    from rasterio.transform import from_origin

    grid = engine.Grid(from_origin(0.0, 10.0, 1.0, 1.0), 30, 10, 1.0, synth.CRS)
    shape = (10, 30)
    bits = np.zeros(shape, np.uint16)
    bits[3:7, 0:10], bits[3:7, 10:20], bits[3:7, 20:30] = 0b11, 0b1100, 0b110000
    count = np.where(bits > 0, 2, 0).astype(np.uint8)
    conc = np.where(bits > 0, 1.0, 0.0).astype(np.float32)
    conc[5, 15] = 1.0
    keys = ["A", "B", "C", "D", "E", "F"]
    groups = [{"key": k, "name": k, "members": [k], "bit": i, "weight": 1.0, "tolerance_m": 0.5}
              for i, k in enumerate(keys)]
    ev = {("wall", k): np.full(shape, np.nan, np.float16) for k in keys}
    result = engine.Result(grid, {"wall": conc}, {"wall": count}, count, {"wall": bits}, groups, [], [], [], [],
                           engine.Params(targets=("wall",)), ev)
    polys = engine.polygons(result)
    assert len(polys) == 1 and polys[0]["n_sources"] >= 2 and len(polys[0]["sources"]) == polys[0]["n_sources"]


def test_the_columns_of_the_groups_are_unique():
    cols = engine.z_columns([{"key": "geo:mag"}, {"key": "geo_mag"}, {"key": "Geo-Mag"}])
    assert cols == {"geo:mag": "z_geo_mag", "geo_mag": "z_geo_mag_2", "Geo-Mag": "z_geo_mag_3"}


def test_the_cell_of_a_turned_grid_in_another_system():
    from rasterio.transform import Affine

    tr = Affine.translation(500000.0, 4500000.0) * Affine.rotation(45.0) * Affine.scale(1.0, -1.0)
    s = engine.Source("g", np.ones((200, 200), "float32"), tr, "EPSG:32632")
    assert engine._cell_in(s, "EPSG:32633") == pytest.approx(1.0, rel=0.02)
    assert engine._cell_in(s, "EPSG:32632") == pytest.approx(1.0)


def test_points_in_another_system_are_moved_into_the_chunks():
    from pyproj import Transformer

    tr = Transformer.from_crs(synth.CRS, "EPSG:4326", always_xy=True)
    lon, lat = tr.transform(synth.X0 + 40.0, synth.WALL_Y)
    pts, notes = engine.points_in(engine.read_points([{"id": "S1", "x": lon, "y": lat}]), "EPSG:4326", synth.CRS)
    assert not notes and pts[0]["x"] == pytest.approx(synth.X0 + 40.0, abs=1e-3)
    assert pts[0]["y"] == pytest.approx(synth.WALL_Y, abs=1e-3)
    none, notes = engine.points_in(engine.read_points([{"id": "S1", "x": 1.0, "y": 2.0}]), "LOCAL", synth.CRS)
    assert none == [] and notes


def test_boreholes_off_the_map_are_left_out_and_said(full):
    far = boreholes()
    for f in far["features"]:
        f["geometry"]["coordinates"][0] += 10000.0
    check = engine.check_boreholes(full, far)
    assert check["table"]["n"] == 0 and check["table"]["fn"] == 0
    assert any("nessun sondaggio nell'area" in n for n in check["notes"])
    some = boreholes()
    some["features"][0]["geometry"]["coordinates"][0] += 10000.0  # S1 off the map
    check = engine.check_boreholes(full, some)
    assert check["table"]["n"] == 3 and any("S1" in n for n in check["notes"])


def test_the_outcome_against_the_depth_of_the_record():
    """Records of geoarchaeology: ``outcome`` stated for the record's ``max_depth`` (2 m)."""
    unit_at_2_5 = {"outcome": "negative", "first_depth": 2.5, "max_depth": 2.0}
    assert engine.observed(unit_at_2_5, 3.0) == "positive"  # the user looks deeper: the unit counts
    assert engine.observed(unit_at_2_5, 2.0) == "negative"  # the same depth: the outcome trusted
    nothing = {"outcome": "negative", "first_depth": None, "max_depth": 2.0}
    assert engine.observed(nothing, 5.0) == "unknown"  # the log said nothing below 2 m
    assert engine.observed(nothing, 1.5) == "negative"
    assert engine.observed(nothing, 2.004) == "negative"  # within 0.005 m: the same depth
    trusted = {"outcome": "unknown", "first_depth": 1.0, "max_depth": 2.0}
    assert engine.observed(trusted, 2.0) == "unknown"  # equal depths: the record's word, as it is
    assert engine.observed(trusted, 3.0) == "positive"
    deeper = {"outcome": "positive", "first_depth": 2.5, "max_depth": 3.0}
    assert engine.observed(deeper, 2.0) == "unknown"  # a gap above 2.5 m cannot be ruled out
    assert engine.observed({"outcome": "negative", "first_depth": 2.0}, 1.996, record_depth=3.0) == "positive"

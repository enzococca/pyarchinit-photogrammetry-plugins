"""The micro-relief maps on synthetic ground - a plane, a low wall, a mound, a ditch, holes - against closed forms
and against references written here with plain loops; tiles without seams; the copy of MorphoDEM's modules against
what the plugin computes faster; the first choices with the maps of the program; the products in the project, the pane, the register, QGIS and the command line.
WhiteboxTools is never needed."""
from __future__ import annotations

import math

import numpy as np
import pytest

import pyarchinit_photogrammetry as ppg
from ppg_terrain import export, overlay, relief, relief_filters, terrain, wbt
from ppg_terrain.morphodem import focal, rvt

CRS = "EPSG:32633"


@pytest.fixture(autouse=True)
def _no_whitebox(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("WhiteboxTools asked for by a micro-relief map")

    monkeypatch.setattr(wbt, "run", refuse)
    monkeypatch.setattr(wbt, "ensure", refuse)


def _xy(h, w, cell):
    y, x = np.mgrid[:h, :w]
    return (x + 0.5) * cell, (y + 0.5) * cell


def _chunk(tmp_path, z, cell=0.5, crs=CRS, nodata=float("nan"), name="campo"):
    import rasterio
    from rasterio.transform import from_origin

    doc = ppg.Document()
    ch = doc.add_chunk("Campo")
    doc.save(tmp_path / f"{name}.ppg")
    if crs:
        ch.crs = crs
    path = ch.data_dir / "dem.tif"
    with rasterio.open(path, "w", driver="GTiff", height=z.shape[0], width=z.shape[1], count=1, dtype="float32", crs=crs,
                       transform=from_origin(500000.0, 4500000.0, cell, cell), nodata=nodata) as dst:
        dst.write((z if nodata is None else np.where(np.isfinite(z), z, nodata)).astype(np.float32), 1)
    ch._set_product("dem", path)
    doc.save()
    return doc, ch


def _rough(h=150, w=170, cell=0.5, seed=2):
    """Sloping ground with a wall, a mound, a ditch, grain, two holes and a ragged border without data."""
    x, y = _xy(h, w, cell)
    z = 412.0 + 0.04 * x - 0.02 * y + 0.4 * (abs(x - 50) < 1.0) - 0.5 * np.exp(-((y - 20) / 1.5) ** 2)
    z += 1.5 * np.clip(1 - ((x - 25) ** 2 + (y - 50) ** 2) / 64, 0, 1)
    z += np.random.default_rng(seed).normal(0, 0.02, z.shape)
    z[60:72, 100:118] = np.nan
    z[30, 30] = np.nan
    z[:, :4] = np.nan
    return z


# ------------------------------------------------------------------ the numbers, against references of our own
def _loops(z, at, radius, cell):
    """Mean of a circular Gaussian (deviation half the radius) around ``at``, one cell after the other."""
    r0, c0 = at
    top = weight = 0.0
    for r in range(max(0, r0 - radius), min(z.shape[0], r0 + radius + 1)):
        for c in range(max(0, c0 - radius), min(z.shape[1], c0 + radius + 1)):
            d = math.hypot((r - r0) * cell[0], (c - c0) * cell[1]) / min(cell)
            if d <= radius and np.isfinite(z[r, c]):
                g = math.exp(-0.5 * (d / (radius / 2)) ** 2)
                top, weight = top + g * z[r, c], weight + g
    return top / weight


@pytest.mark.parametrize("radius, cell", [(4, (1.0, 1.0)), (13, (1.0, 1.0)), (9, (2.0, 1.5))])
def test_the_simple_relief_under_hesse_is_the_dem_minus_its_gaussian_mean(radius, cell):
    z = _rough(90, 120)
    got = relief_filters._residual(z, radius, cell)
    for at in ((0, 5), (45, 60), (61, 99), (89, 119), (31, 30)):  # corners, beside the holes
        assert got[at] == pytest.approx(z[at] - _loops(z, at, radius, cell), abs=1e-6)
    assert (np.isnan(got) == np.isnan(z)).all()  # a hole stays a hole and does not grow


def _hesse(z, residual, radius):
    """Hesse's relief with loops: crossings of zero along the edges, the trend by the inverse of the squared distance."""
    found = []
    h, w = z.shape
    for r in range(h):
        for c in range(w):
            a = residual[r, c]
            if a == 0:
                found.append((r, c, r, c, z[r, c]))
            for er, ec in ((0, 1), (1, 0)):
                if r + er < h and c + ec < w and a * residual[r + er, c + ec] < 0:
                    f = a / (a - residual[r + er, c + ec])
                    found.append((r + er / 2, c + ec / 2, r + er * f, c + ec * f,
                                  z[r, c] + f * (z[r + er, c + ec] - z[r, c])))
    found = np.array(found)
    out, lone = np.full(z.shape, np.nan), np.zeros(z.shape, bool)  # lone: no crossing within the radius
    for r, c in zip(*np.nonzero(np.isfinite(z))):
        near = found[np.hypot(found[:, 0] - r, found[:, 1] - c) <= radius]
        if residual[r, c] == 0 or not len(near):
            out[r, c] = residual[r, c]
            lone[r, c] = residual[r, c] != 0
        else:
            weight = 1 / ((near[:, 2] - r) ** 2 + (near[:, 3] - c) ** 2)
            out[r, c] = z[r, c] - (weight * near[:, 4]).sum() / weight.sum()
    return out, lone


def test_hesse_local_relief():
    z = _rough(70, 80)
    for radius in (4, 11):
        got = relief_filters.local_relief_hesse(z, radius)
        want, lone = _hesse(z, relief_filters._residual(z, radius, (1, 1)), radius)
        np.testing.assert_allclose(got, want, atol=2e-4)
        assert not lone[35, 40]
        assert (np.isnan(got) == np.isnan(z)).all()
    # a mound wider than the size keeps more of its height than in the simple relief
    x, y = _xy(200, 200, 0.5)
    mound = 100 + 0.03 * x + np.clip(1 - ((x - 50) ** 2 + (y - 50) ** 2) / 8 ** 2, 0, 1)
    simple = relief_filters._residual(mound, 20, (1, 1))[100, 100]
    hesse = relief_filters.local_relief_hesse(mound, 20)[100, 100]
    assert simple < hesse - 0.05 and hesse < 1.0
    assert np.abs(relief_filters.local_relief_hesse(np.full((40, 40), 7.0), 5)).max() == 0.0


def test_hesse_invents_no_more_than_its_own_rule_on_smooth_sloping_ground():
    """Where no crossing is in reach the map is the simple relief: the height of the ground far away, on ground that
    slopes and bends, would be relief that is not there (over a metre here)."""
    x, y = _xy(300, 300, 0.5)
    z = 100 + 0.15 * x + 3 * np.sin(x / 25) + 2 * np.cos(y / 30)
    inside = (slice(50, -50), slice(50, -50))
    simple = relief_filters._residual(z, 10, (0.5, 0.5))
    got = relief_filters.local_relief_hesse(z, 10, (0.5, 0.5))
    same = np.abs(got - simple)[inside] < 1e-5
    assert same.mean() > 0.6 and np.abs(simple[inside]).max() < 0.05
    assert (np.abs(got[inside]) > 0.05).mean() < 0.2


def test_every_local_relief_gives_less_than_the_height():
    """What the texts say: about 70 % of a wall as wide as the size with Hesse's, 80 % with the program's."""
    from pyarchinit_photogrammetry.archaeo import relief as own

    x, _y = _xy(400, 400, 0.1)
    z = 100 + 0.03 * x + 0.5 * (abs(x - 20) < 1.0) + np.random.default_rng(2).normal(0, 0.01, x.shape)
    on = (slice(190, 210), slice(196, 204))
    assert _compute("lrm_hesse", z, 2, 0.1)[on].mean() / 0.5 == pytest.approx(0.71, abs=0.04)
    assert own.compute(z, 0.1, "slrm", 5.0)[on].mean() / 0.5 == pytest.approx(0.81, abs=0.04)


@pytest.mark.parametrize("whole", [True, False])
def test_windows_count_the_cells_with_data(whole):
    z = _rough(60, 70)
    if whole:
        z = np.where(np.isfinite(z), z, 412.0)
    mean, std = (focal.local_stat(z, 9, s, use_rust=False) for s in ("mean", "std"))
    big = np.pad(z, 4, mode="edge")
    for r, c in ((0, 10), (25, 40), (31, 31), (59, 69)):
        v = big[r:r + 9, c:c + 9]
        assert mean[r, c] == pytest.approx(np.nanmean(v), abs=1e-9)
        assert std[r, c] == pytest.approx(np.nanstd(v), abs=1e-7)
    assert (np.isnan(mean) == np.isnan(z)).all()  # the original loses every cell whose window touches a hole
    assert (focal.local_stat(np.full((20, 20), 512.3), 5, "std") == 0).all()


def _compute(key, z, size, cell=1.0, smooth=0.0, **kw):
    out = relief.Plan(key, size, (cell, cell), smooth, **kw).compute(np.asarray(z, float))
    return out


def test_every_map_of_a_plane_is_the_closed_form():
    """A plane falling to the east by ``s``: no local relief, openness 90, horizons of a known angle."""
    s = 0.3
    x, _y = _xy(120, 120, 1.0)
    z = 50 - s * x
    inside = (slice(40, -40), slice(40, -40))  # the widest window reads 36 cells
    for key in ("lrm_hesse", "openness_diff", "local_dominance"):
        assert np.abs(_compute(key, z, 4)[inside]).max() < 2e-4, key
    assert np.abs(_compute("mstp", z, 3)[(slice(None), *inside)]).max() < 1e-6
    # the horizon of each ray, in the direction of the cell it reads, is the fall of the plane along it
    angles = []
    for k in range(16):
        # rounded steps: the highest of the angles met on the way
        a = 2 * math.pi * k / 16
        steps = {(round(-math.cos(a) * d), round(math.sin(a) * d)) for d in range(1, 11)}
        angles.append(max(math.atan(-s * dc / math.hypot(dr, dc)) for dr, dc in steps if (dr, dc) != (0, 0)))
    angles = np.array(angles)
    sky = 1 - np.sin(np.maximum(angles, 0))
    weight = 0.5 * (1 + np.cos(2 * (2 * np.pi * np.arange(16) / 16 - math.radians(90))))
    assert _compute("svf_anisotropic", z, 4, azimuth=90)[60, 60] == pytest.approx((sky * weight).sum() / weight.sum(), abs=1e-5)
    slope, diff = _compute("rrim", z, 4)
    assert slope[60, 60] == pytest.approx(math.degrees(math.atan(s)), abs=1e-3) and abs(diff[60, 60]) < 1e-3
    # lit from the north-west: cos of the angle between the light and the normal of the plane
    shade = math.sin(math.radians(45)) / math.hypot(1, s) + math.cos(math.radians(45)) * s / math.hypot(1, s) * math.cos(
        math.radians(315 - 90))
    blend = (shade + 1 - math.degrees(math.atan(s)) / 90 + (90 - np.degrees(angles).mean()) / 180 + sky.mean()) / 4
    assert _compute("vat", z, 4)[60, 60] == pytest.approx(blend, abs=1e-4)


def test_signs_on_a_mound_a_ditch_and_a_wall():
    x, y = _xy(160, 240, 0.25)
    mound = np.clip(1 - ((x - 15) ** 2 + (y - 20) ** 2) / 1.5 ** 2, 0, 1) * 0.6
    ditch = -0.5 * (abs(x - 30) < 1.0)
    wall = 0.4 * (abs(x - 45) < 0.75)
    z = 200 + 0.03 * y + mound + ditch + wall
    top, bottom, on, level = (80, 59), (80, 119), (80, 179), (80, 89)
    for key in ("lrm_hesse", "local_dominance", "openness_diff", "vat"):
        v = _compute(key, z, 2, 0.25)
        assert v[top] > v[level] > v[bottom], key
        assert v[on] > v[level] or key == "vat", key  # the flat top of a wall sees the sky as level ground does
    sky = _compute("svf_anisotropic", z, 2, 0.25, azimuth=90)
    assert sky[bottom] < 0.97 < sky[on]
    # MorphoDEM's own local dominance has the opposite sign (the angle up to the surroundings): here turned
    raw = rvt.local_dominance(z.astype(np.float32), min_radius=10, max_radius=20, cell_size=(0.25, 0.25))
    assert raw[top] < 0 < raw[bottom]
    np.testing.assert_allclose(_compute("local_dominance", z, 2, 0.25), -raw, atol=1e-3)


def test_local_dominance_against_loops():
    z = _rough(60, 60)
    plan = relief.Plan("local_dominance", 2, (0.5, 0.5))
    got = plan.compute(z)
    for r0, c0 in ((20, 30), (31, 31), (58, 20)):
        angles = []
        for k in range(16):
            a, seen = 2 * math.pi * k / 16, {(0, 0)}
            for d in range(1, plan.radius + 1):
                dr, dc = round(-math.cos(a) * d), round(math.sin(a) * d)
                if (dr, dc) in seen:
                    continue
                seen.add((dr, dc))
                r, c = r0 + dr, c0 + dc
                far = math.hypot(dr, dc)
                if not (0 <= r < 60 and 0 <= c < 60) or not np.isfinite(z[r, c]) or far > plan.radius:
                    break
                if far >= plan.inner:
                    angles.append(math.degrees(math.atan2(z[r0, c0] - z[r, c], far * 0.5)))
        assert got[r0, c0] == pytest.approx(np.mean(angles), abs=1e-3)


def test_the_light_smoothing_is_worth_its_place():
    """A wall of 20-50 cm under the grain of a photogrammetric DEM (3 cm): how much of the map without grain is left,
    with no smoothing, with the one given and with one far too strong."""
    from scipy.ndimage import gaussian_filter

    cell = 0.25
    x, y = _xy(280, 320, cell)
    scores = {}
    for size in (1.0, 2.0, 3.0):
        for grain in (0, 1):  # cell by cell, or over neighbouring cells
            for height in (0.2, 0.5):
                ground = 100 + 0.05 * x + height / (1 + np.exp((abs(x - 40) - size / 2) / 0.1)) * (abs(y - 35) < 18)
                e = np.random.default_rng(5).normal(0, 1, x.shape)
                e = gaussian_filter(e, grain) if grain else e
                z = ground + 0.03 * e / e.std()
                for key in ("openness_diff", "svf_anisotropic", "vat"):
                    inside = (slice(50, -50), slice(90, -90))
                    clean = _compute(key, ground, size, cell)[inside].ravel()
                    for share in (0.0, relief.SMOOTH, 0.5):
                        v = _compute(key, z, size, cell, share * size)[inside].ravel()
                        scores.setdefault((key, share), []).append(np.corrcoef(v, clean)[0, 1])
    for key in ("openness_diff", "svf_anisotropic", "vat"):
        none, given, strong = (np.mean(scores[key, s]) for s in (0.0, relief.SMOOTH, 0.5))
        assert given > none + 0.2 and given > strong + 0.03, (key, none, given, strong)


def test_smoothing_keeps_level_holes_and_edges():
    z = np.full((40, 50), 321.5)
    z[10:14, 20:25] = np.nan
    out = relief_filters.smoothed(z, (2.0, 2.0), 6)
    assert (np.isnan(out) == np.isnan(z)).all() and np.nanmax(np.abs(out - 321.5)) < 1e-9


def test_position_colours_follow_the_three_scales():
    x, y = _xy(300, 300, 1.0)
    z = 1.0 * ((x - 60) ** 2 + (y - 60) ** 2 < 9) + 6 * np.exp(-((x - 190) ** 2 + (y - 190) ** 2) / 800)
    dev = _compute("mstp", z, 3)
    for k, w in enumerate(relief.Plan("mstp", 3, (1, 1)).windows):
        big = np.pad(z, w // 2, mode="edge")[60:60 + w, 60:60 + w]
        assert dev[k][60, 60] == pytest.approx((z[60, 60] - big.mean()) / big.std(), abs=1e-4)
    rgb = relief.position_colours(dev)
    assert rgb.dtype == np.uint8 and rgb[0][190, 190] > rgb[2][190, 190]  # the wide mound: red over blue
    v = abs(float(dev[0][60, 60]))
    assert rgb[2][60, 60] == min(255, round(512 * (1 / (1 + math.exp(-1.2 * v)) - 0.5)))
    assert (relief.position_colours(np.full((3, 2, 2), np.nan)) == 0).all()


def test_red_relief_colours():
    ends = {"slope_max_deg": 40.0, "openness_max_deg": 5.0}
    layers = np.array([[[0.0, 40.0, 0.0, 40.0, np.nan]], [[5.0, 5.0, -5.0, 0.0, 1.0]]])
    rgb = relief.red_relief(layers, ends)[:, 0].T.tolist()
    assert rgb[0] == [255, 245, 240] and rgb[1] == [103, 1, 13]  # a level ridge, a steep one (0 is kept for no data)
    assert rgb[2] == [1, 1, 1] and rgb[3] == [52, 1, 6] and rgb[4] == [0, 0, 0]  # a ditch, half way, no data


# ------------------------------------------------------------------ tiles, holes, cells
def _raw(ch, pid):
    import rasterio

    with rasterio.open(ch.data_dir / terrain.entry(ch, pid)["file"]) as src:
        return src.read().astype(float), src.profile


@pytest.mark.parametrize("key", list(relief.MAPS))
def test_tiles_leave_no_seam_and_holes_stay(tmp_path, monkeypatch, key):
    z = _rough()
    _doc, ch = _chunk(tmp_path, z)
    monkeypatch.setattr(relief, "TILE", 4096)
    e = relief.microrelief(ch, key, 2.0)
    whole, profile = _raw(ch, e["id"])
    monkeypatch.setattr(relief, "TILE", 48)
    assert relief.microrelief(ch, key, 2.0)["id"] == e["id"]
    tiled, _p = _raw(ch, e["id"])
    if profile["dtype"] == "uint8":
        assert np.abs(whole - tiled).max() <= 1  # a rounding
        assert (tiled == 0).all(axis=0)[np.isnan(z)].all() and profile["count"] == 3 and profile["nodata"] == 0
        empty = (tiled == 0).all(axis=0)
    else:
        assert (np.isnan(whole) == np.isnan(tiled)).all()
        # the PCA sums the covariance in another order; the others differ by the rounding of the sums
        np.testing.assert_allclose(tiled, whole, atol=1e-4 if key == "hillshade_pca" else 2e-5 * max(1, np.nanmax(np.abs(whole))))
        empty = np.isnan(tiled[0])
    assert empty[~np.isfinite(z)].all()  # a hole is never filled
    from scipy.ndimage import binary_dilation

    grown = binary_dilation(~np.isfinite(z), np.ones((3, 3)))
    if key in ("lrm_hesse", "mstp", "local_dominance", "svf_anisotropic"):
        assert empty.sum() == (~np.isfinite(z)).sum()
    assert not (empty & ~grown).any()  # the maps made of slopes and horizons lose the ring of cells around a hole
    assert len(terrain.entries(ch)) == 1 and not list((ch.data_dir / "terrain" / "_work").glob("relief*"))


def test_the_hillshade_pca_is_the_one_of_the_whole_dem(tmp_path):
    z = _rough(80, 90).astype(np.float32)
    _doc, ch = _chunk(tmp_path, z)
    e = relief.microrelief(ch, "hillshade_pca", 2.0, smooth_m=0.0)
    got = _raw(ch, e["id"])[0][0]
    want = rvt.hillshade_pca(z, cell_size=(0.5, 0.5))
    if np.nansum((got - np.nanmean(got)) * (want - np.nanmean(want))) < 0:  # the sign is a choice: here lit from the NW
        want = 1 - want
    np.testing.assert_allclose(got, want, atol=2e-4)
    assert np.nanmin(got) == 0 and np.nanmax(got) == pytest.approx(1)
    x, _y = _xy(60, 60, 0.5)
    _doc, flat = _chunk(tmp_path, 10 + 0.1 * x, name="piano")
    with pytest.raises(RuntimeError, match="stessa pendenza"):
        relief.microrelief(flat, "hillshade_pca", 2.0, smooth_m=0.0)
    assert terrain.entries(flat) == [] and not list((flat.data_dir / "terrain").glob("*.tif"))


def test_a_coarser_cell_and_a_numeric_nodata(tmp_path):
    z = _rough(201, 333, 0.25)
    _doc, ch = _chunk(tmp_path, z, 0.25, nodata=-32767.0)
    e = relief.microrelief(ch, "lrm_hesse", 2.0, cell_m=1.0)
    assert e["id"] == "relief_lrm_hesse_2_c1" and e["name"] == "Rilievo locale di Hesse (LRM) 2 m, cella 1 m" and e["params"]["coarse"]
    got = _raw(ch, e["id"])[0][0]
    assert got.shape == z.shape and np.isnan(got[~np.isfinite(z)]).all()
    assert np.isfinite(got[np.isfinite(z)]).mean() > 0.999
    # the DEM averaged by hand, the map there, its value at the centre of a coarse cell between four of the DEM's
    with np.errstate(all="ignore"), pytest.warns(RuntimeWarning):  # blocks without data
        big = np.nanmean(z[:200, :332].reshape(50, 4, 83, 4), axis=(1, 3))
    want = relief_filters.local_relief_hesse(big, 5)
    # the four cells of the DEM around the centre of a coarse one, an eighth of it away on each side
    near = np.array([0.0625, 0.875, 0.0625])
    assert got[121:123, 201:203].mean() == pytest.approx(near @ want[29:32, 49:52] @ near, abs=1e-4)
    fine = relief.microrelief(ch, "lrm_hesse", 2.0, cell_m=0.1)
    assert fine["id"] == "relief_lrm_hesse_2" and "0.1 m" in fine["note"] and not fine["params"]["coarse"]


def test_sizes_are_in_metres(tmp_path):
    plan = relief.Plan("lrm_hesse", 2.0, (0.25, 0.25))
    assert plan.radius == 20 and relief.Plan("lrm_hesse", 2.0, (0.5, 0.5)).radius == 10
    assert relief.Plan("mstp", 2.0, (0.25, 0.25)).windows == [17, 49, 145]
    assert relief.suggested_cell(2.0) == 0.1 and relief.suggested_cell(15.0) == 0.5 and relief.suggested_cell(1.0) == 0.05
    with pytest.raises(ValueError, match="cella di calcolo più grande"):
        relief.Plan("vat", 20.0, (0.02, 0.02))
    _doc, ch = _chunk(tmp_path, _rough(40, 40), 1e-5, crs="EPSG:4326")
    with pytest.raises(RuntimeError, match="gradi"):
        relief.microrelief(ch, "lrm_hesse", 2.0)
    with pytest.raises(ValueError):
        relief.microrelief(ch, "lrm_hesse", 0.0)
    with pytest.raises(ValueError, match="unknown map"):
        relief.microrelief(ch, "slrm", 2.0)  # the program's


def test_cancelled_it_leaves_what_was_there(tmp_path, monkeypatch):
    from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

    _doc, ch = _chunk(tmp_path, _rough())
    first = relief.microrelief(ch, "vat", 2.0)
    before = _raw(ch, first["id"])[0]
    monkeypatch.setattr(relief, "TILE", 32)
    seen = []

    def stop(f, _m):
        seen.append(f)
        if f > 0.3:
            p.cancel()

    p = Progress(stop)
    with pytest.raises(Cancelled):
        relief.microrelief(ch, "vat", 2.0, progress=p)
    assert 0.3 < max(seen) < 0.6 and seen == sorted(seen)
    np.testing.assert_array_equal(_raw(ch, first["id"])[0], before)
    assert len(terrain.entries(ch)) == 1 and not list((ch.data_dir / "terrain" / "_work").glob("relief*"))


# ------------------------------------------------------------------ the products in the project
def _file(ch, method):
    import rasterio

    with rasterio.open(ch.product_path(method)) as src:
        return src.read(1, masked=True).filled(np.nan)


def test_a_first_choice_makes_the_maps_of_the_program_too(tmp_path):
    """slrm and msrm are the program's products, with its own sizes; a second time they are taken as they are."""
    from pyarchinit_photogrammetry.archaeo import relief as own

    z = _rough()
    _doc, ch = _chunk(tmp_path, z)
    made = relief.make(ch, "walls")
    assert [e.get("program") or e["id"] for e in made] == ["slrm", "msrm", "relief_local_dominance_2"]
    assert [e["id"] for e in terrain.entries(ch)] == ["relief_local_dominance_2"]  # one set of each name in the project
    rec = ch.meta["relief"]
    assert rec["slrm"]["radius_m"] == 5.0 and (rec["msrm"]["min_size_m"], rec["msrm"]["max_size_m"]) == (2.0, 20.0)
    np.testing.assert_allclose(_file(ch, "slrm"), own.compute(z.astype(np.float32).astype(float), 0.5, "slrm", 5.0), atol=1e-4)
    stamp = ch.product_path("slrm").stat().st_mtime_ns
    again = relief.make(ch, "walls")
    assert [e["reused"] for e in again[:2]] == [True, True] and ch.product_path("slrm").stat().st_mtime_ns == stamp


def test_a_map_of_another_radius_is_never_overwritten(tmp_path):
    _doc, ch = _chunk(tmp_path, _rough())
    ch.build_relief("slrm", radius=3.0)
    ch.build_relief("msrm", min_size=1.0, max_size=8.0)
    before = {m: (_file(ch, m), dict(ch.meta["relief"][m])) for m in ("slrm", "msrm")}
    made = relief.make(ch, "walls")
    # Hesse's local relief, the plugin's own, in place of slrm; nothing in place of msrm: both said
    assert [e["id"] for e in made] == ["relief_lrm_hesse_2", "relief_local_dominance_2"]
    note = made[0]["note"]
    assert "3 m" in note and "Rilievo locale di Hesse" in note and "MSRM" in note
    for m, (values, record) in before.items():
        np.testing.assert_array_equal(_file(ch, m), values)
        assert ch.meta["relief"][m] == record
    assert relief.make(ch, "mounds", size_m=6.0)[0]["id"] == "relief_lrm_hesse_6"


def test_a_dem_too_fine_for_the_radius_of_the_program(tmp_path):
    """The program searches 400 cells at most and would say another radius than the one it used."""
    _doc, ch = _chunk(tmp_path, _rough(60, 70, 0.02), 0.02)
    made = relief.make(ch, "mounds", size_m=4.0)  # 10 m are 500 cells
    assert made[0]["id"] == "relief_lrm_hesse_4_c0_2" and "400" in made[0]["note"] and "slrm" not in ch.products


def _edit(ch, change):
    """The DEM changed in place, its date as before: nothing but its contents tells."""
    import os
    import rasterio

    stamp = ch.dem_path.stat()
    with rasterio.open(ch.dem_path, "r+") as dst:
        a = dst.read(1)
        change(a)
        dst.write(a, 1)
    os.utime(ch.dem_path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))


def test_a_map_of_the_program_is_reused_only_for_the_very_dem(tmp_path):
    import shutil

    doc, ch = _chunk(tmp_path, _rough())
    relief.make(ch, "walls")
    doc.save()
    ch = ppg.Document.open(doc.path).chunk
    assert relief.make(ch, "walls")[0]["reused"]
    shutil.copy2(ch.dem_path, tmp_path / "version_a.tif")

    def corner(a):  # far from the middle
        a[5:15, 140:160] += 5.0

    _edit(ch, corner)
    made = relief.make(ch, "walls")
    assert not made[0]["reused"] and not made[1]["reused"] and np.nanmax(_file(ch, "slrm")[:20, 135:]) > 1.0
    # the version of before brought back, with its old date
    shutil.copy2(tmp_path / "version_a.tif", ch.dem_path)
    assert not relief.make(ch, "walls")[0]["reused"] and np.nanmax(_file(ch, "slrm")[:20, 135:]) < 1.0
    assert relief.make(ch, "walls")[0]["reused"]
    # one the program made by itself with the same radius: of what DEM nobody knows
    ch.build_relief("slrm", radius=5.0)
    ch.product_path("slrm").write_bytes(b"not the map we made")
    assert not relief.make(ch, "walls")[0]["reused"]


def _big():
    z = _rough(1100, 1300)  # four tiles of the program
    return z


@pytest.mark.parametrize("where", ["Relief (slrm)", "Relief (msrm)", "Dominanza"])
def test_a_first_choice_cancelled_leaves_the_project_as_it_was(tmp_path, where):
    import copy
    from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

    doc, ch = _chunk(tmp_path, _big())

    def stopping():
        seen = []

        def look(_f, message):
            seen.append(message)
            if sum(where in m for m in seen) == 2:
                p.cancel()

        p = Progress(look)
        return p

    def state():
        files = {f.name: f.read_bytes() for f in (ch.data_dir / "terrain").glob("*") if f.is_file()}
        return files, copy.deepcopy(ch.products), copy.deepcopy({k: v for k, v in ch.meta.items() if v})

    nothing = state()
    with pytest.raises(Cancelled):
        relief.make(ch, "walls", progress=stopping())
    assert state() == nothing and not list((ch.data_dir / "terrain" / "_work").glob("*"))
    relief.make(ch, "walls")
    _edit(ch, lambda a: np.add(a, 1.0 * (np.arange(a.shape[1]) > 600), out=a, casting="unsafe"))
    before = state()
    with pytest.raises(Cancelled):
        relief.make(ch, "walls", progress=stopping())
    assert state() == before and not list((ch.data_dir / "terrain" / "_work").glob("*"))
    made = relief.make(ch, "walls")
    assert not made[0]["reused"] and (np.isfinite(_file(ch, "slrm")) == np.isfinite(_file(ch, "dem"))).all()


def test_a_first_choice_on_an_empty_dem_leaves_nothing(tmp_path):
    _doc, ch = _chunk(tmp_path, np.full((60, 70), np.nan))
    with pytest.raises(RuntimeError):
        relief.make(ch, "walls")
    assert list(ch.products) == ["dem"] and not ch.meta.get("relief") and terrain.entries(ch) == []
    assert not list((ch.data_dir / "terrain").glob("*.tif"))


def test_feet_are_not_metres(tmp_path):
    layers = pytest.importorskip("pyarchinit_photogrammetry.core.layers")
    foot = 0.3048
    _doc, ch = _chunk(tmp_path, _rough(), crs="EPSG:2263", cell=0.5 / foot, name="piedi")  # US survey feet
    _doc, metres = _chunk(tmp_path, _rough(), name="metri")
    # the cells are half a metre in both: the same cells are searched
    for key in ("lrm_hesse", "vat"):
        a, b = relief.microrelief(ch, key, 2.0)["params"], relief.microrelief(metres, key, 2.0)["params"]
        assert a["radius_cells"] == b["radius_cells"] == 10
        assert a["cell_m"] == pytest.approx(0.5, abs=1e-5) and a["smooth_m"] == b["smooth_m"]
    units = [{r["id"]: r.get("units") for r in layers.stored(c)}["terrain:relief_lrm_hesse_2"] for c in (ch, metres)]
    assert units == ["ft (US)", "m"]
    coarse = relief.microrelief(ch, "lrm_hesse", 2.0, cell_m=1.0)
    assert coarse["params"]["coarse"] and coarse["params"]["radius_cells"] == 5
    relief.make(ch, "walls")
    assert ch.meta["relief"]["slrm"]["radius_m"] == pytest.approx(5.0 / foot, rel=1e-5)  # in the units of the DEM
    note = relief.make(ch, "walls", size_m=3.0)[0]["note"]
    assert "raggio 5 m" in note


def test_a_search_too_wide_takes_a_coarser_cell_and_says_so(tmp_path):
    _doc, ch = _chunk(tmp_path, _rough(200, 220, 0.05), 0.05)
    e = relief.microrelief(ch, "mstp", 5.0)  # 45 m to each side are 900 cells
    assert e["id"] == "relief_mstp_5_c0_25" and "0.25 m" in e["note"]
    with pytest.raises(ValueError, match="più grande"):
        relief.microrelief(ch, "mstp", 5.0, cell_m=0.051)


def test_the_average_knows_a_hole_nobody_declared(tmp_path):
    z = _rough(80, 100)
    _doc, ch = _chunk(tmp_path, z, nodata=None)
    e = relief.microrelief(ch, "lrm_hesse", 4.0, cell_m=1.0)
    got = _raw(ch, e["id"])[0][0]
    assert (np.isfinite(got) == np.isfinite(z)).mean() > 0.999


@pytest.mark.parametrize("how", [{"cell_m": float("nan")}, {"cell_m": -1.0}, {"smooth_m": float("inf")}, {"smooth_m": -0.1},
                                 {"size_m": float("nan")}, {"azimuth": float("nan")}])
def test_numbers_that_mean_nothing_are_refused(tmp_path, how):
    _doc, ch = _chunk(tmp_path, _rough(40, 40))
    for what in ("vat", "walls"):
        with pytest.raises(ValueError, match="deve essere"):
            relief.make(ch, what, **how)
    assert list(ch.products) == ["dem"]


def test_a_map_held_open_by_another_program_is_replaced(tmp_path, monkeypatch):
    """Windows refuses the plain replace of a file RustGIS or QGIS holds open: the program's own way is taken."""
    import os
    import shutil
    from pyarchinit_photogrammetry.io import files

    _doc, ch = _chunk(tmp_path, _rough())
    relief.make(ch, "walls")
    _edit(ch, lambda a: np.add(a, 1.0 * (np.arange(a.shape[1]) > 60), out=a, casting="unsafe"))
    plain, used = os.replace, []

    def refused(*_):
        raise PermissionError(13, "held open")

    def through(src, dst):
        used.append(dst.name)
        plain(src, dst)

    monkeypatch.setattr(relief.os, "replace", refused)
    monkeypatch.setattr(files, "replace_file", through)
    monkeypatch.setattr(shutil, "copyfile", refused)
    assert not relief.make(ch, "walls")[0]["reused"] and "relief_local_dominance_2.tif" in used
    # an older program has no replace_file: the plain one
    monkeypatch.delattr(files, "replace_file")
    monkeypatch.setattr(relief.os, "replace", through)
    used.clear()
    relief.microrelief(ch, "local_dominance", 2.0)
    assert used == ["relief_local_dominance_2.tif"]


def test_what_gdal_kept_beside_the_old_map_goes_with_it(tmp_path):
    """The statistics of the old map would set the colours of the new one, its overviews show it from afar."""
    from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

    _doc, ch = _chunk(tmp_path, _rough())
    made = relief.make(ch, "walls")
    folder = ch.data_dir / "terrain"
    maps = [f"{made[0]['program']}.tif", f"{made[2]['id']}.tif"]
    beside = [folder / (m + x) for m in maps for x in (".aux.xml", ".ovr")]
    for f in beside:
        f.write_text("old")
    _edit(ch, lambda a: np.add(a, 1.0 * (np.arange(a.shape[1]) > 60), out=a, casting="unsafe"))
    p = Progress(lambda _f, m: p.cancel() if "Dominanza" in m else None)
    with pytest.raises(Cancelled):
        relief.make(ch, "walls", progress=p)
    assert all(f.exists() for f in beside)  # the old maps are back, with theirs
    relief.make(ch, "walls")
    assert not any(f.exists() for f in beside) and not list((folder / "_work").glob("*"))


def test_hesse_in_place_of_the_programs_map_says_what_it_is_worth(tmp_path):
    _doc, ch = _chunk(tmp_path, _rough())
    ch.build_relief("slrm", radius=9.0)
    made = relief.make(ch, "walls")
    assert made[0]["id"].startswith("relief_lrm_hesse") and "pendii molto lisci" in made[0]["note"]
    text = relief.says("lrm_hesse")
    assert "fosso accanto a un muro" in text and "pendii molto lisci" in text


def test_names_and_the_places_of_the_products(tmp_path):
    import rasterio
    from pyarchinit_photogrammetry.gui import i18n

    doc, ch = _chunk(tmp_path, _rough(), crs=None)  # a local project
    wide = relief.make(ch, "mounds", size_m=20.0)  # twenty cells across the feature are enough: 1 m
    assert [e.get("program") or e["id"] for e in wide] == ["slrm", "relief_openness_diff_20_c1", "relief_rrim_20_c1"]
    asvf = relief.microrelief(ch, "svf_anisotropic", 2.0, smooth_m=0.5, azimuth=45.0)
    assert asvf["id"] == "relief_svf_anisotropic_2_s0_5_az45"
    assert asvf["name"] == "Cielo visibile lungo un asse (ASVF) 2 m, azimut 45°, levigatura 0.5 m"
    before = i18n.current()
    try:
        i18n.set_current("en")
        assert terrain.display_name(wide[2]) == "Red relief image map (RRIM) 20 m, cell 1 m"
        assert "It makes: Local relief (SLRM, the program's), " in relief.says("walls")
        assert "Tools > DEM and terrain > Relief visualisations" in relief.elsewhere()
    finally:
        i18n.set_current(before)
    assert "Strumenti > DEM e terreno > Visualizzazioni del rilievo" in relief.elsewhere()
    for key in list(relief.MAPS) + list(relief.PRESETS):
        assert len(relief.says(key)) > 40
    out = export.export_raster(ch, "relief_rrim_20_c1", tmp_path / "rossa.tif")
    with rasterio.open(out) as src:
        assert src.count == 3 and src.dtypes == ("uint8",) * 3 and src.crs is None
    doc.save()
    again = ppg.Document.open(doc.path).chunk
    e = terrain.entry(ch, "relief_openness_diff_20_c1")
    assert len(terrain.entries(again)) == 3 and terrain.entry(again, e["id"])["stats"]["p98"] == e["stats"]["p98"]
    gone = terrain.remove(ch, e["id"])
    assert [g.replace("\\", "/") for g in gone] == ["terrain/relief_openness_diff_20_c1.tif"]
    assert ch.product_path("slrm").exists()


def test_the_maps_of_the_plugin_are_not_those_of_the_program():
    from pyarchinit_photogrammetry.archaeo.relief import METHODS

    assert not set(relief.MAPS) & set(METHODS) and len(relief.MAPS) == 8


def test_the_register_the_web_site_qgis_and_the_calculator(tmp_path):
    import json

    layers = pytest.importorskip("pyarchinit_photogrammetry.core.layers")
    doc, ch = _chunk(tmp_path, _rough())
    for key in ("lrm_hesse", "openness_diff", "rrim", "mstp"):
        relief.microrelief(ch, key, 2.0)
    recs = {r["id"]: r for r in layers.stored(ch)}
    assert recs["terrain:relief_lrm_hesse_2"]["legend"] == {"ramp": "diverging", "symmetric": True}
    assert recs["terrain:relief_lrm_hesse_2"]["units"] == "m"
    assert recs["terrain:relief_openness_diff_2"]["units"] == "°"
    red = recs["terrain:relief_rrim_2"]
    assert red["kind"] == "rgb" and red["band"] is None and "legend" not in red
    assert red["name"] == {"it": "Mappa rossa del rilievo (RRIM) 2 m", "en": "Red relief image map (RRIM) 2 m"}
    from pyarchinit_photogrammetry.engine import rastercalc

    assert "terrain_relief_rrim_2" in {r.name for r in rastercalc.rasters(ch)}
    doc.save()
    path = doc.export_site(tmp_path / "sito", products=["dem"], rasters=["terrain:relief_rrim_2", "terrain:relief_lrm_hesse_2",
                                                                       "terrain:relief_openness_diff_2"])
    got = {lay["id"]: lay for lay in json.loads(path.read_text(encoding="utf-8"))["chunks"][0]["layers"]}
    assert got["raster-terrain_relief_rrim_2"]["legend"] == {"kind": "rgb"}
    assert "raster-terrain_relief_openness_diff_2" in got
    assert got["raster-terrain_relief_lrm_hesse_2"]["legend"]["min"] < 0
    rasters, _v = export.qgis_entries(ch)
    by = {r["name"]: r for r in rasters}
    red = by["Terreno: Mappa rossa del rilievo (RRIM) 2 m"]
    assert not {"ramp", "limits", "band", "bands"} & set(red)  # QGIS shows its three bands as they are
    assert by["Terreno: Differenza delle aperture 2 m"]["ramp"] == "grey"
    assert by["Terreno: Rilievo locale di Hesse (LRM) 2 m"]["ramp"] == "diverging"


def test_colours_of_the_overlay():
    from rasterio.transform import from_origin

    rgb = np.zeros((3, 4, 4), np.uint8)
    rgb[:, :, 1:] = np.array([200, 40, 1])[:, None, None]
    tr = from_origin(0, 4, 1, 1)
    out = overlay.render_rgb(rgb, tr, tr, (4, 4))
    assert out.shape == (4, 4, 4) and out[2, 2].tolist() == [200, 40, 1, 255] and out[2, 0, 3] == 0
    half = overlay.render_rgb(rgb, tr, from_origin(0, 4, 2, 2), (2, 2))
    assert half[1, 1].tolist() == [200, 40, 1, 255]


def test_command(tmp_path, capsys):
    from ppg_terrain import TerrainPlugin
    from pyarchinit_photogrammetry.app import app
    from pyarchinit_photogrammetry.plugins import Context

    doc, ch = _chunk(tmp_path, _rough())
    app.document = None
    plugin = TerrainPlugin()
    plugin.activate(Context("terrain", tmp_path / "plugin"))
    assert plugin.command("relief", str(doc.path), "walls") == 0
    assert plugin.command("relief", str(doc.path), "svf_anisotropic", "--size", "1.5", "--azimuth", "90", "--smooth", "0") == 0
    assert plugin.command("relief", str(doc.path), "rrim", "--size", "3", "--cell", "1") == 0
    out = capsys.readouterr().out
    assert '"program": "msrm"' in out
    ids = [e["id"] for e in terrain.entries(ppg.Document.open(doc.path).chunk)]
    assert ids == ["relief_local_dominance_2", "relief_svf_anisotropic_1_5_s0_az90", "relief_rrim_3_c1"]
    assert "slrm" in ppg.Document.open(doc.path).chunk.products
    for bad in (("--cell", "nan"), ("--cell=-1",), ("--smooth", "inf"), ("--size", "0")):
        with pytest.raises(SystemExit):
            plugin.command("relief", str(doc.path), "vat", *bad)
    capsys.readouterr()
    assert plugin.command("relief", str(doc.path), "vat", "--size", "400", "--cell", "0.6") == 1  # said, no traceback
    assert "più grande" in capsys.readouterr().err
    assert plugin.command("relief", "maps") == 0  # without a project: the maps and what they show
    listed = capsys.readouterr().out
    assert all(k in listed for k in list(relief.MAPS) + list(relief.PRESETS)) and "ppg relief" in listed


def test_the_pane_and_the_overlay(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from ppg_terrain import TerrainPlugin
    from ppg_terrain import pane as pane_module
    from pyarchinit_photogrammetry.app import app
    from pyarchinit_photogrammetry.plugins import Context

    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    QApplication.instance() or QApplication([])
    from pyarchinit_photogrammetry.gui import main_window as mwmod

    monkeypatch.setenv("PPG_PLUGINS_DIR", str(tmp_path / "plugins"))  # not the plugins of whoever runs the tests
    doc, ch = _chunk(tmp_path, _rough())
    app.document = doc
    w = mwmod.MainWindow(doc, autoconnect=False)
    w.runner.show_dialog = False
    plugin = TerrainPlugin()
    try:
        plugin.activate(Context("terrain", tmp_path / "plugin", window=w))
        assert plugin.pane.b_relief.text() == "Microrilievo..."
        # the dialog: the sentence of the map chosen, the size of a first choice, the azimuth only where it counts
        d = pane_module.ReliefDialog(0.5, w)
        assert d.l_elsewhere.text() == relief.elsewhere() and "Visualizzazioni del rilievo" in plugin.pane.b_relief.toolTip()
        assert d.values()["what"] == "walls" and d.s_size.value() == 2.0 and "Crea:" in d.l_says.text()
        d.c_what.setCurrentIndex(d.c_what.findData("mounds"))
        assert d.s_size.value() == 15.0 and d.l_says.text() == relief.says("mounds")
        d.c_what.setCurrentIndex(d.c_what.findData("svf_anisotropic"))
        assert d.s_azimuth.isEnabled() and d.l_says.text() == relief.says("svf_anisotropic")
        d.c_what.setCurrentIndex(d.c_what.findData("rrim"))
        assert not d.s_azimuth.isEnabled()
        assert d.values() == {"what": "rrim", "size": 15.0, "cell": 0.0, "smooth": None, "azimuth": 315.0}
        d.c_smooth.setChecked(False)
        assert d.values()["smooth"] == 0.0
        d.deleteLater()
        monkeypatch.setattr(pane_module.ReliefDialog, "ask",
                            classmethod(lambda cls, parent, cell: {"what": "rrim", "size": 2.0, "cell": 0.0,
                                                                   "smooth": None, "azimuth": 315.0}))
        monkeypatch.setattr(plugin.context, "run", lambda title, fn, done=None: done(fn(None)) if done else fn(None))
        plugin.pane.b_relief.click()
        assert plugin.pane.current_id() == "relief_rrim_2" and plugin.overlay.item is not None
        assert plugin.pane.table.item(0, 1).text() == "colori" and not plugin.pane.c_palette.isEnabled()
        assert plugin.pane.l_limits.text() == "Mappa rossa del rilievo (RRIM) 2 m"
        assert w.isWindowModified()
        # a first choice: the map of the program in its workspace, the plugin's over the view
        monkeypatch.setattr(pane_module.ReliefDialog, "ask",
                            classmethod(lambda cls, parent, cell: {"what": "walls", "size": 2.0, "cell": 0.0,
                                                                   "smooth": None, "azimuth": 315.0}))
        shown, say = [], plugin._done
        monkeypatch.setattr(plugin, "_done", lambda text, *a: (shown.append(text), say(text, *a)))
        plugin.pane.b_relief.click()
        assert plugin.overlay.product_id == plugin.pane.current_id() == "relief_local_dominance_2"
        assert "Visualizzazioni del rilievo" in shown[0] and "SLRM" in shown[0] and "slrm" in ch.products
        relief.microrelief(ch, "openness_diff", 2.0)
        plugin.refresh_pane()
        plugin.pane.table.selectRow(1)
        assert plugin.pane.c_palette.isEnabled()
        plugin.show_overlay("relief_openness_diff_2")
        assert plugin.overlay.product_id == "relief_openness_diff_2"
        assert plugin.remove("relief_openness_diff_2", confirm=False) and plugin.overlay.item is None
        plugin.deactivate()
        plugin.context.release()
    finally:
        w.setWindowModified(False)
        w.close()


def test_the_copy_of_morphodem_is_complete():
    """The licence and the notice travel with the modules, nothing of them reaches for the network or another program."""
    from pathlib import Path

    folder = Path(focal.__file__).parent
    assert "Version 3, 29 June 2007" in (folder / "LICENSE").read_text(encoding="utf-8")
    notice = (folder / "NOTICE.md").read_text(encoding="utf-8")
    assert "1d2cc0ff75746e8871b3ded52f6166ec2a72c72e" in notice and "GPL-3.0-or-later" in notice
    for p in folder.glob("*.py"):
        text = p.read_text(encoding="utf-8")
        assert p.name in notice or p.name == "__init__.py"
        for word in ("subprocess", "urllib", "socket", "requests", "qgis.core", "osgeo"):
            assert f"import {word}" not in text and f"from {word}" not in text

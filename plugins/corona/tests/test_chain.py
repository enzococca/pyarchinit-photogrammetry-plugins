"""The chain on a synthetic pair with the fake ASP (``fake_asp.py``, at the subprocess boundary): the commands it
builds, the files it reads back, the figures of accuracy, resuming, failures, the correction of the distortion."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import synth
from fake_asp import NOISE_M, FakeAsp

from ppg_corona import area, asp, chain, refdem, stats


@pytest.fixture
def pair(tmp_path):
    folder = tmp_path / "scans with spaces"
    folder.mkdir()
    f = synth.write_nitf(folder / "DS1117-9999DF501.ntf", synth.FWD_CORNERS, width=320, height=32)
    a = synth.write_nitf(folder / "DS1117-9999DA502.ntf", synth.AFT_CORNERS, width=320, height=32, seed=1)
    return f, a


@pytest.fixture
def setup(tmp_path, monkeypatch, pair):
    monkeypatch.setattr(asp, "_DIR", tmp_path / "plugin")  # the links without spaces go there

    def download(names, folder, progress=None):
        folder.mkdir(parents=True, exist_ok=True)
        files = []
        for n in names:
            p = folder / f"{n}.tif"
            p.write_bytes(b"tile")
            files.append(p)
        return files, []

    monkeypatch.setattr(refdem, "download", download)
    box = area.box_from_centre(11.2, 20.35, 8000, 8000)
    fake = FakeAsp(box)
    monkeypatch.setattr(asp.Runner, "spawn", staticmethod(fake))
    bin_dir = tmp_path / "asp" / "bin"
    bin_dir.mkdir(parents=True)

    def make(distortion=False, name="my project.ppg.files/corona/run-1"):
        cfg = {"forward": str(pair[0]), "aft": str(pair[1]), "box": box.to_dict(), "distortion": distortion}
        return chain.Run(tmp_path / name, cfg, bin_dir=bin_dir, cache=tmp_path / "cache")

    return make, fake, box


def test_the_whole_chain(setup):
    make, fake, box = setup
    run = make()
    seen = []
    results = run.execute(lambda f, m: seen.append(f))
    assert all(run.done(s) for s in chain.STEPS if s != "distortion") and not run.done("distortion")
    assert seen[-1] == 1.0 and all(b >= a - 1e-9 for a, b in zip(seen, seen[1:]))  # the bar only grows
    tools = fake.tools()
    for t in ("gdalbuildvrt", "dem_geoid", "gdalwarp", "dem_mosaic", "cam_gen", "mapproject", "bundle_adjust",
              "parallel_stereo", "point2dem", "pc_align"):
        assert t in tools
    assert "jitter_solve" not in tools and "dem2gcp" not in tools
    for cmd in fake.commands:  # ASP sees no path with spaces, though the work folder has them (a list of paths
        for a in cmd:          # in one argument is split on spaces: each piece must be a whole path)
            if "/" in a:
                assert all(piece.startswith("/") for piece in a.split()), a
    # the corners in the IGEOLO order, the sample camera with the KH-4B focal length and 7 µm x 16
    first = fake.calls("cam_gen")[0]
    lonlat = [float(v) for v in first[first.index("--lon-lat-values") + 1].split()]
    assert np.allclose(np.array(lonlat).reshape(4, 2), synth.FWD_CORNERS, atol=2e-3)
    sample = Path(first[first.index("--sample-file") + 1]).read_text()
    assert "f = 0.609600" in sample and "OPTICAL_BAR" in sample
    # the reference on the ellipsoid, the products back to EGM2008
    geoids = fake.calls("dem_geoid")
    assert "--reverse-adjustment" in geoids[0] and all("egm2008" in g for g in geoids)
    assert sum("--reverse-adjustment" not in g for g in geoids) == 2
    # the box at 2 m, with the aligned cameras, its window exactly the box
    final = [c for c in fake.calls("mapproject") if "site2" in c[-1]]
    assert len(final) == 3 and all(c[c.index("--tr") + 1] == "2" for c in final)
    assert all(c[c.index("--t_projwin") + 1:c.index("--t_projwin") + 5] == box.projwin() for c in final)
    assert all("cams_al" in c[-2] or "cams_final" in c[-2] for c in final)
    first_pass = [c for c in fake.calls("mapproject") if "site1" in c[-1]]
    assert first_pass and first_pass[0][first_pass[0].index("--t_projwin") + 1] == f"{box.xmin - chain.MARGIN:.1f}"
    # the figures: fitted on the box and checked on halves, from the known noise of the fake DEMs
    fitted = results["products"]["fitted"]
    assert fitted["stable_nmad"] == pytest.approx(NOISE_M, rel=0.08) and fitted["coverage"] > 0.95
    hold = results["products"]["holdout"]
    assert set(hold) >= {"west_to_east", "east_to_west", "south_to_north", "north_to_south", "worst_nmad"}
    assert hold["worst_nmad"] == pytest.approx(NOISE_M, rel=0.1)
    files = results["products"]["files"]
    assert sorted(files) == ["dem10", "dem5", "diff", "ortho"]
    assert all((run.real / "products" / f).exists() for f in files.values())
    assert results["adjust"]["convergence_deg"] == 28.9 and results["adjust"]["median_reprojection_px"] == 0.17
    assert results["site_first"]["shift_m"] == 372.3 and results["site_first"]["rotation_deg"] == 0.97
    state = json.loads((run.real / "run.json").read_text())
    assert state["steps"]["products"]["done"] and state["config"]["box"] == box.to_dict()
    assert (run.real / "logs" / "01-gdalbuildvrt.log").exists()


def test_the_aft_frame_is_turned_and_the_small_copies_exact(setup, pair):
    import rasterio

    make, fake, box = setup
    run = make()
    run.execute(steps=["scans"])
    with rasterio.open(pair[1]) as s:
        raw = s.read(1)
    with rasterio.open(run.real / "scans" / "aft.tif") as s:
        assert np.array_equal(s.read(1), raw[::-1, ::-1])
    with rasterio.open(run.real / "scans" / "fwd16.tif") as s:
        assert (s.width, s.height) == (20, 2)


def test_a_run_goes_on_where_it_stopped(setup):
    make, fake, box = setup
    fake.fail = {"pc_align": "ERROR: too few points"}
    run = make()
    with pytest.raises(asp.ToolError, match="too few points"):
        run.execute()
    assert run.done("adjust") and not run.done("strip")
    fake.fail = {}
    n = len(fake.commands)
    again = make()  # a new session: the state from run.json
    again.execute()
    assert again.done("products")
    assert "cam_gen" not in fake.tools()[n:]  # the steps done were not done again
    n = len(fake.commands)
    again.execute()
    assert len(fake.commands) == n


def test_the_correction_of_the_film_distortion(setup):
    make, fake, box = setup
    run = make(distortion=True, name="plain/run-2")
    asked = []
    tool = run.tool

    def spy(name, args, label="", start=0.0, end=1.0, expect=()):
        asked.append((name, start, end))
        return tool(name, args, label=label, start=start, end=end, expect=expect)

    run.tool = spy
    results = run.execute()
    assert not [a for a in asked if a[1:] == (0.0, 1.0)]  # every tool has its own share of the bar
    js = fake.calls("jitter_solve")
    assert len(js) == 5  # the product, and the four trials of the check
    cmd = js[0]
    assert cmd[cmd.index("--num-lines-per-position") + 1] == str(chain.JITTER_LINES)
    # heights and anchors from the reference of the whole strip (the box's alone leaves the roll free)
    for opt in ("--heights-from-dem", "--anchor-dem"):
        assert Path(cmd[cmd.index(opt) + 1]) == run.p("ref", "ref.tif")
    assert cmd[cmd.index("--max-pairwise-matches") + 1] == str(chain.JITTER_MATCHES)
    assert cmd[cmd.index("--max-initial-reprojection-error") + 1] == str(chain.JITTER_MAX_INITIAL_PX)
    assert any(a.endswith(".gcp") for a in cmd) and sum(a.endswith(".json") for a in cmd) == 2
    assert fake.calls("dem2gcp") and any("--correlator-mode" in c for c in fake.calls("parallel_stereo"))
    linescan = [c for c in fake.calls("cam_gen") if "linescan" in c]
    assert len(linescan) == 20 and sum("--linescan-crop" in c for c in linescan) == 10
    assert results["distortion"]["dems"]["dem10"].startswith("csm2/")
    c0, c1 = results["distortion"]["fwd_columns"]
    assert 0 <= c0 < c1 <= 320
    # delivered: better on the halves it had not seen; the figures and the orthophoto are its own
    products = results["products"]
    decision = products["distortion_check"]
    assert decision["used"] and products["distortion"] and products["model"] == "corrected"
    assert decision["error_with"] < decision["error_without"]
    assert products["holdout"]["worst_nmad"] == pytest.approx(fake.corrected_noise, rel=0.1)
    assert decision["nmad_without"] == pytest.approx(NOISE_M, rel=0.1)
    ortho = next(c for c in fake.calls("mapproject") if c[-1].endswith("csm2/ortho.tif"))
    assert ortho[-2].endswith("run-fwd.adjusted_state.json") and ortho[-3].endswith("csm/fwd_rot.tif")
    assert "csm2" in ortho[-4]


def test_the_measured_half_gives_no_control(setup):
    """No tool that aligns or corrects the cameras of a trial is given the reference of the half it is measured on."""
    make, fake, box = setup
    run = make(distortion=True, name="plain/run-3")
    run.execute()
    west, east = box.halves("x")
    ref = run.p("holdout", "west_to_east", "strip_ref.tif")
    z, _tr, _c = stats.read(ref)
    assert np.isnan(z[stats.window_mask(ref, east)]).all() and np.isfinite(z[stats.window_mask(ref, west)]).all()
    calls = [c for c in fake.commands if any("holdout/west_to_east" in a for a in c)]
    for c in calls:
        assert not any(a.endswith(("ref/ref.tif", "ref/site_ref.tif")) for a in c) or "gdalwarp" in c[0], c
    jitter = next(c for c in calls if c[0].endswith("jitter_solve"))
    assert jitter[jitter.index("--heights-from-dem") + 1] == jitter[jitter.index("--anchor-dem") + 1] == str(ref)
    assert any(a.endswith("west_to_east/gcp/dem.gcp") for a in jitter)
    cut = next(c for c in calls if c[-1].endswith("west_to_east/ref.tif"))
    assert cut[cut.index("-te") + 1:cut.index("-te") + 5] == west.projwin()


def test_a_correction_that_does_not_help_unseen_ground_is_not_delivered(setup):
    make, fake, box = setup
    fake.corrected_noise = 4.0
    products = make(distortion=True, name="plain/run-4").execute()["products"]
    assert not products["distortion"] and products["model"] == "panoramic" and products["distortion_check"]["tried"]
    assert products["holdout"]["worst_nmad"] == pytest.approx(NOISE_M, rel=0.1)
    assert products["fitted"]["stable_nmad"] == pytest.approx(NOISE_M, rel=0.1)


def test_a_correction_that_fails_does_not_lose_the_run(setup):
    make, fake, box = setup
    fake.fail = {"jitter_solve": "ERROR: no convergence"}
    products = make(distortion=True, name="plain/run-5").execute()["products"]
    assert products["model"] == "panoramic" and "no convergence" in products["distortion_check"]["failed"]
    assert products["holdout"]["worst_nmad"]


def test_a_work_folder_of_another_run_is_refused(setup):
    make, fake, box = setup
    make().execute()
    n = len(fake.commands)
    with pytest.raises(chain.ChainError):
        make(distortion=True)  # the same folder, another configuration: its results are not this run's
    assert len(fake.commands) == n


def test_a_dem_of_the_user_in_degrees(setup, tmp_path):
    import rasterio
    from rasterio.transform import from_origin

    make, fake, box = setup
    with rasterio.open(tmp_path / "dem of mine.tif", "w", driver="GTiff", width=1000, height=1000, count=1,
                       dtype="float32", crs="EPSG:4326", transform=from_origin(11.05, 20.5, 0.0003, 0.0003)) as d:
        d.write(np.full((1000, 1000), 300.0, dtype="float32"), 1)
    run = make(name="plain/run-6")
    run.config["reference"] = {"kind": "file", "path": str(tmp_path / "dem of mine.tif"), "datum": "ellipsoid"}
    run.execute(steps=["scans", "reference"])
    with rasterio.open(run.real / "ref" / "site_ref.tif") as r:
        assert r.crs.to_epsg() == 32632 and 25 < r.transform.a <= 30


def test_cleaning_a_stopped_run_starts_it_again(setup):
    make, fake, box = setup
    fake.fail = {"pc_align": "ERROR"}
    run = make(name="plain/run-7")
    with pytest.raises(asp.ToolError):
        run.execute()
    run.remove_work()
    fake.fail = {}
    again = make(name="plain/run-7")
    assert not again.done("scans")
    assert again.execute()["products"]["files"]


def test_removing_the_work_files_keeps_products_and_cameras(setup):
    make, fake, box = setup
    run = make(name="plain/run-3")
    run.execute()
    freed = run.remove_work()
    names = {p.name for p in run.real.iterdir()}
    assert {"products", "logs", "run.json", "cams_final"} <= names and "scans" not in names and "site2" not in names
    assert freed > 0 and (run.real / "products" / "corona_dem10.tif").exists()

"""The anomaly map of a project: the evidence read from the register of the layers (records as the sentinel2,
geophysics and terrain plugins publish them), the files of a run, its record in the project, the concordance back in
the register as a derived layer, a local grid left out, the boreholes of a validation record, the web site."""
from __future__ import annotations

import json

import numpy as np
import pytest
import synth

layers = pytest.importorskip("pyarchinit_photogrammetry.core.layers")
if not hasattr(layers, "publish"):
    pytest.skip("the program has no register of the layers (2.2.0)", allow_module_level=True)

from ppg_anomalies import runs  # noqa: E402


def _tif(path, values, transform, crs=synth.CRS):
    import rasterio

    path.parent.mkdir(parents=True, exist_ok=True)
    profile = {"driver": "GTiff", "width": values.shape[1], "height": values.shape[0], "count": 1,
               "dtype": "float32", "transform": transform, "nodata": float("nan")}
    if crs:
        profile["crs"] = crs
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(values.astype("float32"), 1)
    return path


def _publish(ch, owner, local_id, path, evidence, role="evidence", kind="continuous", **extra):
    rec = {"id": local_id, "name": {"it": local_id, "en": local_id}, "path": path, "kind": kind, "band": 1,
           "role": role, "heights": False, **extra}
    if evidence is not None:
        rec["evidence"] = evidence
    return layers.publish(ch, rec, owner=owner)


def boreholes():
    def pt(i, x, y, outcome, first=None):
        return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [x, y]},
                "properties": {"id": i, "depth": 3.0, "outcome": outcome, "first_depth": first}}

    return {"type": "FeatureCollection", "features": [
        pt("S1", synth.X0 + 40.0, synth.WALL_Y, "positive", 0.6),
        pt("S2", synth.DITCH_C[0], synth.DITCH_C[1] + synth.DITCH_R, "positive", 0.8),
        pt("S3", synth.X0 + 30.0, synth.Y0 + 15.0, "negative"),
        pt("S4", *synth.SPIKE, "negative"),
        pt("S5", synth.X0 + 100.0, synth.Y0 + 60.0, "unknown")]}


@pytest.fixture()
def project(tmp_path):
    import pyarchinit_photogrammetry as ppg

    doc = ppg.Document()
    ch = doc.add_chunk("Prospezione")
    ch.crs = synth.CRS
    doc.save(tmp_path / "prospezione.ppg")
    d = ch.data_dir
    _tif(d / "sentinel2/products/cm_chunk.tif", *synth.sentinel())
    _publish(ch, "sentinel2", "cm_chunk", "sentinel2/products/cm_chunk.tif",
             {"quantity": "ndvi_z", "scale": "z", "signs": {"wall": -1, "ditch": 1}, "group": "sentinel2:2023-summer",
              "uncertainty_m": 5.0, "reliability": 1.0})
    _tif(d / "geophysics/mag.tif", *synth.magnetometry(seed=200))
    _publish(ch, "geophysics", "mag", "geophysics/mag.tif",
             {"quantity": "magnetic", "scale": "raw", "signs": {"wall": 0, "ditch": 1}, "group": "geophysics:mag",
              "uncertainty_m": 0.35})
    _tif(d / "geophysics/gpr.tif", *synth.gpr())
    _publish(ch, "geophysics", "gpr", "geophysics/gpr.tif",
             {"quantity": "gpr_amplitude", "scale": "raw", "signs": {"wall": 1, "ditch": 0},
              "group": "geophysics:gpr", "uncertainty_m": 0.35, "depth": [0.4, 0.6]})
    _tif(d / "terrain/dev.tif", *synth.relief())
    _publish(ch, "terrain", "dev", "terrain/dev.tif",
             {"quantity": "relief", "scale": "raw", "background_m": 0.0, "signs": {"wall": 1, "ditch": -1},
              "uncertainty_m": 0.25})
    (d / "geoarchaeology").mkdir()
    (d / "geoarchaeology/validation.geojson").write_text(json.dumps(boreholes()), encoding="utf-8")
    _publish(ch, "geoarchaeology", "validation", "geoarchaeology/validation.geojson", None, role="validation",
             kind="points", crs=synth.CRS)
    doc.save()
    return doc, ch


def test_the_evidence_of_the_register(project):
    _doc, ch = project
    ids = [r["id"] for r in runs.evidence_records(ch)]
    assert ids == ["sentinel2:cm_chunk", "geophysics:mag", "geophysics:gpr", "terrain:dev"]
    assert runs.group_of(layers.get(ch, "terrain:dev")) == "terrain:relief"  # owner + family of the quantity
    assert [r["id"] for r in runs.validation_records(ch)] == ["geoarchaeology:validation"]


def test_a_run_of_the_project(project, tmp_path):
    import rasterio

    import pyarchinit_photogrammetry as ppg

    doc, ch = project
    rec = runs.run(ch)
    folder = ch.data_dir / rec["folder"]
    for name in runs.FILES:
        assert (folder / name).exists(), name
    with rasterio.open(folder / "concordance.tif") as src:
        assert src.count == 2 and src.dtypes[0] == "float32" and src.descriptions == ("wall", "ditch")
        assert src.res == pytest.approx((0.25, 0.25))
    with rasterio.open(folder / "sources.tif") as src:
        assert src.count == 2 and src.dtypes[0] == "uint16"
    with rasterio.open(folder / "count.tif") as src:
        assert src.dtypes[0] == "uint8"
    targets = sorted(p["target"] for p in rec["polygons"])
    assert targets == ["ditch", "wall"], rec["polygons"]
    wall = next(p for p in rec["polygons"] if p["target"] == "wall")
    assert set(wall["sources"]) == {"sentinel2:2023-summer", "geophysics:mag"}
    assert wall["check"] == "confirmed" and wall["boreholes"] == ["S1"]
    t = rec["check"]["table"]
    assert (t["tp"], t["tn"], t["fp"], t["fn"], t["n"]) == (2, 2, 0, 0, 4) and t["warning"]
    assert rec["validation"] == "geoarchaeology:validation"
    # the polygons in the GeoPackage, with their attributes
    polys = runs.polygons_of(ch, rec["id"])
    assert sorted(p["target"] for p in polys) == ["ditch", "wall"]
    w = next(p for p in polys if p["target"] == "wall")
    assert w["sources"] == "sentinel2:2023-summer, geophysics:mag" and w["check"] == "confirmed"
    assert w["z_geophysics_mag"] > 2.0 and w["geometry"].area == pytest.approx(w["area_m2"], rel=1e-3)
    # the concordance in the register: derived, never evidence, never on the web site unless asked
    derived = [r for r in layers.list_layers(ch, owner="anomalies", virtual=False)]
    assert [r["id"] for r in derived] == [f"anomalies:{rec['id']}_wall", f"anomalies:{rec['id']}_ditch"]
    assert all(r["role"] == "derived" and r["site"] == {"publish": False} for r in derived)
    assert [r["band"] for r in derived] == [1, 2]
    assert "anomalies:" not in " ".join(r["id"] for r in runs.evidence_records(ch))
    # kept with the project
    doc.save()
    back = ppg.Document.open(doc.path).chunks[0]
    assert [r["id"] for r in runs.runs(back)] == [rec["id"]]
    assert runs.get_run(back, rec["id"])["params"]["z_min"] == 2.0
    out = runs.export_gpkg(back, rec["id"], tmp_path / "export.gpkg")
    from pyarchinit_photogrammetry.io import gpkg

    assert len(gpkg.read_table(out, "anomalies")) == 2


def test_a_second_run_with_other_thresholds_and_layers(project):
    from ppg_anomalies import engine

    _doc, ch = project
    first = runs.run(ch)
    second = runs.run(ch, layer_ids=["sentinel2:cm_chunk", "geophysics:mag"], params=engine.Params(n_min=3),
                      validation=None)
    assert second["id"] != first["id"] and not second["polygons"] and second["check"] is None
    assert any("2 gruppi" in n for n in second["notes"])
    with pytest.raises(ValueError):
        runs.run(ch, layer_ids=["anomalies:run-1_wall"])  # a derived layer is never evidence
    assert runs.remove_run(ch, first["id"]) and not (ch.data_dir / first["folder"]).exists()
    assert layers.get(ch, f"anomalies:{first['id']}_wall") is None


def test_a_local_grid_is_left_out_with_a_note(project):
    _doc, ch = project
    v, _tr = synth.magnetometry(seed=9)
    _tif(ch.data_dir / "geophysics/local.tif", v, synth.from_origin(0.0, 50.0, 0.5, 0.5), crs=None)
    _publish(ch, "geophysics", "local", "geophysics/local.tif",
             {"quantity": "magnetic", "scale": "raw", "signs": {"wall": 0, "ditch": 1}, "group": "geophysics:local"})
    rec = runs.run(ch)
    assert [e["id"] for e in rec["excluded"]] == ["geophysics:local"]
    assert any("geophysics:local" in n and "locale" in n for n in rec["notes"])
    assert "geophysics:local" not in [i["id"] for i in rec["inputs"]]


def test_a_chunk_in_a_local_frame_is_refused(project):
    _doc, ch = project
    ch.crs = "LOCAL"
    with pytest.raises(ValueError, match="locale"):
        runs.run(ch)


def test_the_web_site_only_when_chosen(project):
    _doc, ch = project
    rec = runs.run(ch)
    assert runs.site_contributions(ch) == []
    runs.set_site_publish(ch, rec["id"], True)
    contrib = runs.site_contributions(ch)
    assert len(contrib) == 1 and contrib[0]["kind"] == "layer"
    assert len(contrib[0]["features"]["features"]) == 2
    assert layers.get(ch, f"anomalies:{rec['id']}_wall")["site"] == {"publish": True}
    runs.set_site_publish(ch, rec["id"], False)
    assert runs.site_contributions(ch) == []
    assert layers.get(ch, f"anomalies:{rec['id']}_wall")["site"] == {"publish": False}


def test_stale_inputs(project):
    _doc, ch = project
    rec = runs.run(ch, validation=None)
    assert runs.stale_inputs(ch, rec) == []
    v, tr = synth.relief(seed=11)
    _tif(ch.data_dir / "terrain/dev.tif", v + np.float32(0.01), tr)
    _publish(ch, "terrain", "dev", "terrain/dev.tif", {"quantity": "relief", "scale": "raw", "background_m": 0.0,
                                                        "signs": {"wall": 1, "ditch": -1}})
    assert runs.stale_inputs(ch, rec) == ["terrain:dev"]


# ------------------------------------------------------------------ review fixes
def test_the_worker_part_leaves_the_project_alone(project):
    """compute_run (the worker thread) writes files only; commit_run (the window's thread) records and publishes."""
    import copy

    _doc, ch = project
    prepared = runs.prepare(ch)
    before = copy.deepcopy(ch.meta)
    rec = runs.compute_run(ch, prepared)
    assert ch.meta == before and (ch.data_dir / rec["folder"] / "concordance.tif").exists()
    assert runs.compute_run(ch, prepared)["id"] != rec["id"]  # the folder reserves the id
    runs.commit_run(ch, rec)
    assert [r["id"] for r in runs.runs(ch)] == [rec["id"]] and layers.get(ch, f"anomalies:{rec['id']}_wall")


def _move_validation(ch, collection, **record):
    (ch.data_dir / "geoarchaeology/validation.geojson").write_text(json.dumps(collection), encoding="utf-8")
    _publish(ch, "geoarchaeology", "validation", "geoarchaeology/validation.geojson", None, role="validation",
             kind="points", **record)


def test_boreholes_in_longitude_and_latitude(project):
    from pyproj import Transformer

    _doc, ch = project
    tr = Transformer.from_crs(synth.CRS, "EPSG:4326", always_xy=True)
    fc = boreholes()
    for f in fc["features"]:
        f["geometry"]["coordinates"] = list(tr.transform(*f["geometry"]["coordinates"]))
    _move_validation(ch, fc)  # GeoJSON without a system: longitude and latitude (RFC 7946)
    t = runs.run(ch)["check"]["table"]
    assert (t["tp"], t["tn"], t["fp"], t["fn"]) == (2, 2, 0, 0)


def test_boreholes_in_a_local_frame_are_not_checked(project):
    _doc, ch = project
    _move_validation(ch, boreholes(), crs="LOCAL")
    rec = runs.run(ch)
    assert rec["check"] is None and any("locale" in n for n in rec["notes"])
    named = boreholes()
    named["crs"] = {"type": "name", "properties": {"name": synth.CRS}}  # the old GeoJSON member
    _move_validation(ch, named)
    assert runs.run(ch)["check"]["table"]["tp"] == 2


def test_a_failed_run_leaves_no_folder(project, monkeypatch):
    _doc, ch = project

    def broken(*_a, **_k):
        raise OSError("disco pieno")

    monkeypatch.setattr(runs, "write_gpkg", broken)
    with pytest.raises(OSError):
        runs.run(ch)
    assert not list((ch.data_dir / runs.FOLDER).glob("run-*")) and runs.runs(ch) == []


def test_only_the_targets_of_the_run_are_published(project):
    from ppg_anomalies import engine

    _doc, ch = project
    rec = runs.run(ch, params=engine.Params(targets=("ditch",)))
    assert [r["id"] for r in layers.list_layers(ch, owner="anomalies", virtual=False)] == [
        f"anomalies:{rec['id']}_ditch"]


def test_the_web_site_does_not_offer_the_concordance(project):
    site_rasters = pytest.importorskip("pyarchinit_photogrammetry.io.site_rasters")
    _doc, ch = project
    rec = runs.run(ch)
    mine = [c for c in site_rasters.candidates(ch) if str(c.get("id", c.get("name", ""))).find(rec["id"]) >= 0]
    assert mine == []  # site.publish False: never offered
    runs.set_site_publish(ch, rec["id"], True)
    mine = [c for c in site_rasters.candidates(ch) if str(c.get("id", c.get("name", ""))).find(rec["id"]) >= 0]
    assert mine and all(c.get("ticked") for c in mine)


def test_the_area_and_the_masks(project):
    _doc, ch = project
    drawings = [{"id": "d1", "kind": "polygon", "name": "Campo est", "layer": "Aree",
                 "xyz": [[synth.X0 + 62.0, synth.Y0, 0.0], [synth.X0 + 120.0, synth.Y0, 0.0],
                         [synth.X0 + 120.0, synth.Y0 + 100.0, 0.0], [synth.X0 + 62.0, synth.Y0 + 100.0, 0.0]]},
                {"id": "d2", "kind": "line", "name": "Fosso", "xyz": [[0, 0, 0], [1, 1, 0]]}]
    choices = dict(runs.area_choices(ch, drawings))
    assert list(choices) == ["union", "drawing:d1"] and "Campo est" in choices["drawing:d1"]
    area = runs.area_of(ch, "drawing:d1", drawings)
    rec = runs.run(ch, area=area)
    assert [p["target"] for p in rec["polygons"]] == ["ditch"]  # the wall lies west of the area
    assert runs.area_of(ch, "union") is None
    dz = np.zeros((100, 120), "float32")
    dz[:, :70] = 1.0
    _tif(ch.data_dir / "landscape/dz.tif", dz, synth.from_origin(synth.X0, synth.Y0 + synth.H, 1.0, 1.0))
    _publish(ch, "landscape", "dz", "landscape/dz.tif", None, role="mask")
    assert [r["id"] for r in runs.mask_records(ch)] == ["landscape:dz"]
    assert "wall" not in [p["target"] for p in runs.run(ch)["polygons"]]
    assert "wall" in [p["target"] for p in runs.run(ch, masks=[])["polygons"]]


def test_boreholes_without_a_system_in_metres_are_read_in_the_chunks(project):
    _doc, ch = project
    _move_validation(ch, boreholes())  # no crs anywhere, coordinates far beyond longitude and latitude
    rec = runs.run(ch)
    t = rec["check"]["table"]
    assert (t["tp"], t["tn"], t["fp"], t["fn"]) == (2, 2, 0, 0)
    assert any("sistema del chunk" in n for n in rec["notes"])


def test_the_depth_of_the_validation_record_is_the_default(project):
    _doc, ch = project
    fc = boreholes()
    for f in fc["features"]:
        f["properties"]["max_depth"] = 3.0
    fc["features"][0]["properties"].update(first_depth=2.6, outcome="positive")  # the wall's: archaeology at 2.6 m
    _move_validation(ch, fc, crs=synth.CRS, max_depth=3.0)
    rec = runs.run(ch)  # no depth given: the record's 3 m, the outcome trusted
    assert rec["borehole_depth"] == 3.0 and rec["check"]["table"]["tp"] == 2
    rec = runs.run(ch, borehole_depth=2.0)  # the user's 2 m: the unit at 2.6 m says nothing of the first 2 m
    t = rec["check"]["table"]
    assert (t["tp"], t["fp"], t["n"]) == (1, 0, 3)
    assert next(b for b in rec["check"]["boreholes"] if b["id"] == "S1")["observed"] == "unknown"


def test_the_programs_own_rasters_with_a_default_evidence(project):
    """The thermal anomalies and the multispectral indices of the program are virtual records without a role: they
    are offered as evidence with a default block (raw, |z|), never taken unless chosen."""
    _doc, ch = project
    v, tr = synth.relief(seed=21)
    _tif(ch.data_dir / "thermal/anomaly.tif", v, tr)
    _tif(ch.data_dir / "multispectral/ndvi.tif", v, tr)
    _tif(ch.data_dir / "multispectral/ndre.tif", v, tr)
    ch.meta["thermal"] = {"anomaly": {"file": "thermal/anomaly.tif"}}
    ch.meta["multispectral"] = {"indices": {"ndvi": {"file": "multispectral/ndvi.tif"},
                                            "ndre": {"file": "multispectral/ndre.tif"}}}
    assert "program:thermal_anomaly" not in [r["id"] for r in runs.evidence_records(ch)]
    offered = {r["id"]: r for r in runs.evidence_records(ch, program=True)}
    th = offered["program:thermal_anomaly"]
    assert th["evidence"]["scale"] == "raw" and th["evidence"]["signs"] == {"wall": 0, "ditch": 0}
    assert th["evidence"]["group"] == "program:thermal" and th["default_evidence"]
    assert offered["program:ndvi"]["evidence"]["group"] == offered["program:ndre"]["evidence"]["group"]
    rec = runs.run(ch, validation=None)
    assert "program:thermal_anomaly" not in [i["id"] for i in rec["inputs"]]  # not unless chosen
    rec = runs.run(ch, layer_ids=["sentinel2:cm_chunk", "program:thermal_anomaly"], validation=None)
    assert [i["id"] for i in rec["inputs"]] == ["sentinel2:cm_chunk", "program:thermal_anomaly"]


def test_the_overrides_are_kept_in_the_params(project):
    _doc, ch = project
    rec = runs.run(ch, overrides={"geophysics:mag": {"threshold": 3.0, "weight": 2.0}}, validation=None)
    assert rec["params"]["overrides"] == {"geophysics:mag": {"threshold": 3.0, "weight": 2.0}}
    mag = next(i for i in rec["inputs"] if i["id"] == "geophysics:mag")
    assert mag["threshold"] == 3.0 and mag["weight"] == 2.0

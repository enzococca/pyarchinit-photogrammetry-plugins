"""The campaigns of a face along a wall traced on the plan (the program's elevation of kind "path", an L whose corner
the frame rounds): features drawn across the corner lifted on the wall, the 3D GeoPackage following the trace round
the corner, the IFC host a band along the trace, a second survey built on the same grid."""
from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the features live on the program's elevations")
pytest.importorskip("pyarchinit_photogrammetry.engine.wall_path", reason="a program with walls traced on the plan")

import conservation_samples as S  # noqa: E402
from ppg_conservation import compare, outputs, records  # noqa: E402
from ppg_conservation.geometry import frame_of, lift  # noqa: E402

Z0 = S.Z0


def _campaign(tmp_path):
    doc, ch, entry = S.traced(tmp_path)
    frame = frame_of(ch, entry)
    corner = frame.corners()[0]["u"]
    c = records.new_campaign(ch, entry["id"], surveyor="E. Cocca")
    f = records.add_feature(ch, c["id"], "decay", "ISCS.CRUST.BLACK_CRUST",
                            S.box((corner - 0.8, Z0 + 0.5, corner + 0.8, Z0 + 1.5)))
    return doc, ch, entry, c, f, frame


def test_a_feature_round_the_corner_is_lifted_on_the_wall(tmp_path):
    doc, ch, entry, c, f, frame = _campaign(tmp_path)
    assert f["extent"] == pytest.approx(1.6, abs=1e-6)  # measured in (u, v): the area on the face
    verts, tris, flat = lift(ch, entry, f["geometry"])
    assert flat == 0 and len(tris) > 50
    assert np.abs(S.off_the_l(verts)).max() < 0.01  # on the two faces, also round the corner


def test_the_3d_geopackage_follows_the_trace(tmp_path):
    from pyarchinit_photogrammetry.io import gpkg

    doc, ch, entry, c, f, frame = _campaign(tmp_path)
    out = outputs.geopackages(ch, c["id"], tmp_path / "g", "campagna")
    ((geom, _attrs),) = gpkg.read_table(out["gpkg_world"], "degrado")
    xyz = np.asarray(geom.exterior.coords)
    assert len(xyz) > 20  # densified: round the corner, not across it
    uvd = frame.coords(xyz)
    assert np.abs(uvd[:, 2]).max() < 1e-6 and uvd[:, 0].min() > frame.corners()[0]["u"] - 0.8 - 1e-6


def test_the_ifc_host_is_a_band_along_the_trace(tmp_path):
    pytest.importorskip("ifcopenshell", reason="the program's bim extra (ifcopenshell)")
    from ppg_conservation import ifc43

    doc, ch, entry, c, f, frame = _campaign(tmp_path)
    r = ifc43.export(ch, [c["id"]], tmp_path / "l.ifc", thickness=0.4)
    assert r["hosts"] == 1 and r["features"] == 1 and not r["warnings"]
    rb = ifc43.read_back(r["path"])
    (host,) = rb["hosts"]
    assert host["id"] == ifc43.stable_global_id(ch.key, "face", entry["id"])
    uvd = frame.coords(host["vertices"])
    outer, inner = np.abs(uvd[:, 2]) < 0.01, np.abs(uvd[:, 2] + 0.4) < 0.01
    assert (outer | inner).all() and outer.any() and inner.any()
    u0, v0, u1, v1 = entry["bounds"]
    assert abs(uvd[:, 0].min() - u0) < 0.01 and abs(uvd[:, 0].max() - u1) < 0.01
    assert abs(uvd[:, 1].min() - v0) < 0.01 and abs(uvd[:, 1].max() - v1) < 0.01
    corner = frame.corners()[0]
    arc = corner["radius"] * np.pi / 4  # half the arc of a corner of 90 degrees, on the trace
    straight = outer & (np.abs(uvd[:, 0] - corner["u"]) > 1.0)
    assert straight.any() and S.off_the_l(host["vertices"][straight]).max() < 0.01
    assert arc > 0 and (np.abs(uvd[:, 0] - corner["u"]) < 0.2).sum() >= 4  # facets round the corner
    (feat,) = rb["features"]
    assert feat["host"] == host["id"] and np.abs(S.off_the_l(feat["vertices"])).max() < 0.01


def test_the_ifc_host_of_a_thick_band_stops_where_the_corner_does(tmp_path):
    pytest.importorskip("ifcopenshell", reason="the program's bim extra (ifcopenshell)")
    from ppg_conservation import ifc43

    doc, ch, entry, c, f, frame = _campaign(tmp_path)
    r = ifc43.export(ch, [c["id"]], tmp_path / "l.ifc", thickness=0.8)  # deeper than the corner's arc allows
    assert any("angol" in w for w in r["warnings"]), r["warnings"]
    rb = ifc43.read_back(r["path"])
    uvd = frame.coords(rb["hosts"][0]["vertices"])
    assert np.isfinite(uvd).all()  # no vertex beyond the place where the frame folds


def test_a_second_survey_of_a_traced_wall_on_the_same_grid(tmp_path):
    import rasterio

    doc, ch, entry, c, f, frame = _campaign(tmp_path)
    other = S.add_l_chunk(doc, "Muro a L 2027", offset=0.02)
    built = compare.ensure_elevation(other, entry)
    assert built["frame"] == entry["frame"] and built["bounds"] == entry["bounds"]
    with rasterio.open(ch.data_dir / entry["orthophoto"]) as a, \
            rasterio.open(other.data_dir / built["orthophoto"]) as b:
        assert a.transform == b.transform and a.shape == b.shape
    assert compare.ensure_elevation(other, entry)["id"] == built["id"]  # found, not built again
    with rasterio.open(ch.data_dir / entry["relief"]) as a, rasterio.open(other.data_dir / built["relief"]) as b:
        da, db = a.read(1), b.read(1)
    straight = np.isfinite(da) & np.isfinite(db)
    assert np.nanmedian((db - da)[straight]) == pytest.approx(0.02, abs=0.002)  # the second wall 2 cm forward


def test_the_hosts_are_the_masonry_walls_of_the_stretches(tmp_path):
    """A traced wall that is a face of a Masonry wall: each feature adheres to the Masonry wall of the stretch that
    holds it (the same GlobalId as Masonry's own file), one across the corner to the stretch holding most of it."""
    pytest.importorskip("ifcopenshell", reason="the program's bim extra (ifcopenshell)")
    pytest.importorskip("ppg_masonry", reason="the masonry plugin")
    from ppg_masonry import ifc as masonry_ifc
    from ppg_masonry import walls

    from ppg_conservation import ifc43

    doc, ch, entry, c, f, frame = _campaign(tmp_path)  # f: 0.8 m each side of the corner
    corner = frame.corners()[0]["u"]
    a = records.add_feature(ch, c["id"], "decay", "ISCS.CRUST.BLACK_CRUST", S.box((1.0, Z0 + 2.0, 1.5, Z0 + 2.5)))
    b = records.add_feature(ch, c["id"], "decay", "ISCS.CRUST.BLACK_CRUST",
                            S.box((corner - 0.2, Z0 + 2.0, corner + 0.6, Z0 + 2.5)))  # mostly on stretch 2
    w = walls.new_wall(ch, "Muro a L")
    walls.add_face(ch, w["id"], entry["id"])
    r = ifc43.export(ch, [c["id"]], tmp_path / "c.ifc", thickness=0.4)
    rb = ifc43.read_back(r["path"])
    gid = [masonry_ifc.stable_global_id(ch.key, w["id"], entry["id"], "tratto", n) for n in (1, 2)]
    assert sorted(h["id"] for h in rb["hosts"]) == sorted(gid)
    host_of = {feat["id"]: feat["host"] for feat in rb["features"]}
    assert host_of[ifc43.stable_global_id(ch.key, entry["id"], a["id"])] == gid[0]
    assert host_of[ifc43.stable_global_id(ch.key, entry["id"], b["id"])] == gid[1]
    assert sum("angolo" in x for x in r["warnings"]) == 2, r["warnings"]  # f (half and half) and b straddle it
    m = masonry_ifc.export_wall(ch, w["id"], tmp_path / "m.ifc", thickness=0.4)
    assert sorted(h["id"] for h in ifc43.read_back(m["path"])["hosts"]) == sorted(gid)

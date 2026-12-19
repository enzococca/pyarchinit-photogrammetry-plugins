"""Restored and lost parts proposed from two campaigns: the later face standing out (or new) is proposed as restored,
the earlier one standing out (or gone) as lost; noise, slivers and small areas propose nothing; proposals made again
replace the old ones and leave what the user accepted."""
from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the two faces are the program's elevations")

import conservation_samples as S  # noqa: E402
from ppg_conservation import compare, records, restoration  # noqa: E402

Z0 = S.Z0
TOP = Z0 + S.WALL_HEIGHT
BLOCK = (1.0, Z0 + 1.0, 2.0, Z0 + 1.6)  # (u0, v0, u1, v1)
SECOND = (3.0, Z0 + 0.5, 3.8, Z0 + 1.0)


def _relief(chunk, entry, change=None, data=None):
    """The relief of an elevation read (and written back, when ``change(d, u, v)`` or ``data`` is given)."""
    import rasterio

    from pyarchinit_photogrammetry.engine.elevation import elevation_paths

    with rasterio.open(elevation_paths(chunk, entry)[1], "r+") as dst:
        d = dst.read(1) if data is None else data.copy()
        if change is not None:
            u, v = S._cells(dst)
            change(d, u, v)
        if change is not None or data is not None:
            dst.write(d.astype(np.float32), 1)
    return d


def _inside(u, v, b):
    return (u > b[0]) & (u < b[2]) & (v > b[1]) & (v < b[3])


def _moved(b, metres):
    """A change of the relief: the box ``b`` moved ``metres`` towards the viewer."""
    def change(d, u, v):
        d[_inside(u, v, b)] += metres
    return change


def _pair(tmp_path, change_a=None, change_b=None):
    """The same plain wall in two chunks, aligned, each relief changed: ``(chunk a, campaign a, chunk b, campaign b)``."""
    doc, ch, entry = S.face(tmp_path)
    other = S.second_chunk(doc, label="Muro 2024")
    built = compare.ensure_elevation(other, entry)
    plain = _relief(other, built)
    _relief(ch, entry, change_a, data=plain)
    _relief(other, built, change_b, data=plain)
    for c in (ch, other):
        S.put_marker(c, "T1", 1.0, Z0 + 0.5)
        S.put_marker(c, "T2", 3.0, Z0 + 2.5)
    a = records.new_campaign(ch, entry["id"], date="2017-05-14")
    b = records.new_campaign(other, built["id"], date="2024-05-14")
    return ch, a["id"], other, b["id"]


def _geom(chunk, fid):
    from shapely import wkt

    g = wkt.loads(records.feature(chunk, fid)["geometry"])
    assert g.is_valid and g.area > 0
    return g


def _iou(g, b):
    truth = S.box(b)
    return g.intersection(truth).area / g.union(truth).area


def test_raised_band_proposed_restored(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    other = S.second_chunk(doc, label="Muro 2024", height=S.WALL_HEIGHT + 0.5)
    taller = compare.ensure_elevation(other, dict(entry, bounds=[0.0, Z0, S.WALL_LENGTH, TOP + 0.5]))
    for c in (ch, other):
        S.put_marker(c, "T1", 1.0, Z0 + 0.5)
        S.put_marker(c, "T2", 3.0, Z0 + 2.5)
    a = records.new_campaign(ch, entry["id"], date="2017-05-14")["id"]
    b = records.new_campaign(other, taller["id"], date="2024-05-14")["id"]
    out = restoration.propose_restoration(ch, a, b, other=other)
    assert set(out) == {"restored", "lost"} and out["lost"] == [] and len(out["restored"]) == 1
    g = _geom(other, out["restored"][0])
    assert _iou(g, (0.0, TOP, S.WALL_LENGTH, TOP + 0.5)) > 0.95
    u0, v0, u1, v1 = g.bounds  # never beyond the union of the two faces
    assert u0 >= -1e-6 and v0 >= Z0 - 1e-6 and u1 <= S.WALL_LENGTH + 1e-6 and v1 <= TOP + 0.5 + 1e-6
    f = records.feature(other, out["restored"][0])
    assert (f["kind"], f["code"], f["status"], f["source"], f["campaign"]) == (
        "treatment", "INT.REINTEGRATION", "proposed", "proposed:restoration", b)
    assert records.features(ch) == []  # in the later campaign's chunk only


def test_part_standing_out_is_restored(tmp_path):
    ch, a, other, b = _pair(tmp_path, change_b=_moved(BLOCK, 0.05))
    out = restoration.propose_restoration(ch, a, b, other=other)
    assert out["lost"] == [] and len(out["restored"]) == 1
    assert _iou(_geom(other, out["restored"][0]), BLOCK) > 0.95
    assert restoration.propose_restoration(ch, a, b, other=other, threshold_cm=6.0) == {"restored": [], "lost": []}


def test_removed_block_proposed_lost(tmp_path):
    def change(d, u, v):
        d[_inside(u, v, BLOCK)] -= 0.10  # lower than before
        d[_inside(u, v, SECOND)] = np.nan  # gone

    ch, a, other, b = _pair(tmp_path, change_b=change)
    out = restoration.propose_restoration(ch, a, b, other=other)
    assert out["restored"] == [] and len(out["lost"]) == 2
    shapes = sorted((_geom(other, fid) for fid in out["lost"]), key=lambda g: g.bounds[0])
    assert _iou(shapes[0], BLOCK) > 0.95 and _iou(shapes[1], SECOND) > 0.95
    for fid in out["lost"]:
        f = records.feature(other, fid)
        assert (f["kind"], f["code"], f["status"], f["source"], f["treatment"]) == (
            "loss", "LOSS.MATERIAL", "proposed", "proposed:restoration", None)


def test_noise_under_threshold_proposes_nothing(tmp_path):
    rng = np.random.default_rng(3)

    def change_a(d, u, v):
        d[:, 0] = np.nan  # the edges of the two faces a cell apart: long slivers, over the least area
        d[0] = np.nan

    def change_b(d, u, v):
        d += rng.uniform(-0.01, 0.01, d.shape)
        d[-2:] = np.nan

    ch, a, other, b = _pair(tmp_path, change_a, change_b)
    assert restoration.propose_restoration(ch, a, b, other=other) == {"restored": [], "lost": []}
    assert records.features(other) == []


def test_small_areas_dropped_and_small_holes_filled(tmp_path):
    def change(d, u, v):
        d[_inside(u, v, BLOCK)] += 0.05
        d[_inside(u, v, (1.2, Z0 + 1.2, 1.3, Z0 + 1.3))] -= 0.05  # 0.01 m2 unchanged: filled
        d[_inside(u, v, (1.5, Z0 + 1.1, 1.8, Z0 + 1.4))] -= 0.05  # 0.09 m2 unchanged: a hole
        d[_inside(u, v, (4.0, Z0 + 1.0, 4.1, Z0 + 1.1))] += 0.05  # 0.01 m2: dropped

    ch, a, other, b = _pair(tmp_path, change_b=change)
    out = restoration.propose_restoration(ch, a, b, other=other)
    assert len(out["restored"]) == 1 and out["lost"] == []
    g = _geom(other, out["restored"][0])
    assert len(g.interiors) == 1
    assert g.area == pytest.approx(0.6 - 0.09, abs=0.02)


def test_noisy_part_just_over_the_threshold_stays_whole(tmp_path):
    rng = np.random.default_rng(5)

    def change(d, u, v):
        d[_inside(u, v, BLOCK)] += 0.035  # 0.5 cm over the threshold, 5 mm of noise on every cell
        d += rng.normal(0.0, 0.005, d.shape)
        d[_inside(u, v, (1.495, Z0 + 1.295, 1.515, Z0 + 1.315))] = np.nan  # a few cells of no relief in it

    ch, a, other, b = _pair(tmp_path, change_b=change)
    out = restoration.propose_restoration(ch, a, b, other=other)
    assert len(out["restored"]) == 1 and out["lost"] == []
    g = _geom(other, out["restored"][0])
    assert g.area == pytest.approx(0.6, abs=0.03) and _iou(g, BLOCK) > 0.95


def _joints(u, v, width):
    """The joints ``width`` metres wide of 3 m2 of wall built with stones of 20 x 15 cm."""
    du, dv = u - 0.5, v - (Z0 + 0.5)
    wall = (du > 0) & (du < 2.0) & (dv > 0) & (dv < 1.5)
    return wall & ((du % (0.20 + width) < width) | (dv % (0.15 + width) < width))


@pytest.mark.parametrize("sign", [1, -1])
def test_thin_joints_propose_nothing(tmp_path, sign):
    def change(d, u, v):
        d[_joints(u, v, 0.015)] += sign * 0.04

    ch, a, other, b = _pair(tmp_path, change_b=change)
    assert restoration.propose_restoration(ch, a, b, other=other) == {"restored": [], "lost": []}


@pytest.mark.parametrize("sign, state", [(1, "restored"), (-1, "lost")])
def test_wide_joints_proposed_without_the_stones(tmp_path, sign, state):
    cells = []

    def change(d, u, v):
        joints = _joints(u, v, 0.04)
        cells.append(int(joints.sum()))
        d[joints] += sign * 0.04

    ch, a, other, b = _pair(tmp_path, change_b=change)
    out = restoration.propose_restoration(ch, a, b, other=other)
    area = cells[0] * S.RESOLUTION ** 2
    assert area < 1.3  # of 3 m2
    assert sum(_geom(other, fid).area for fid in out[state]) == pytest.approx(area, rel=0.05)
    assert out["lost" if state == "restored" else "restored"] == []


def test_holes_closed_on_the_grid():
    mask = np.zeros((60, 60), bool)
    mask[10:50, 10:50] = True
    mask[12:15, 12:15] = mask[20:30, 20:30] = mask[35:38, 35:38] = mask[40:43, 12:15] = False
    other, accepted = np.zeros_like(mask), np.zeros_like(mask)
    other[35:38, 35:38] = True
    accepted[41, 13] = True
    closed = restoration._closed(mask, 50, other, 5, accepted)
    assert closed[12:15, 12:15].all()  # small: closed
    assert not closed[20:30, 20:30].any()  # over the limit
    assert not closed[35:38, 35:38].any() and not closed[40:43, 12:15].any()  # the other state, an accepted part
    assert restoration._closed(mask, 50, other, 10, accepted)[35:38, 35:38].all()  # too little of it to be a part
    assert not closed[:10].any() and not closed[50:].any()


def test_a_loss_inside_a_restored_part_is_not_covered(tmp_path):
    def change(d, u, v):
        d[_inside(u, v, BLOCK)] += 0.05
        d[_inside(u, v, (1.4, Z0 + 1.2, 1.6, Z0 + 1.4))] -= 0.15  # 0.04 m2, under the holes to fill, but lost

    ch, a, other, b = _pair(tmp_path, change_b=change)
    out = restoration.propose_restoration(ch, a, b, other=other)
    assert len(out["restored"]) == 1 and len(out["lost"]) == 1
    assert _geom(other, out["restored"][0]).intersection(_geom(other, out["lost"][0])).area < 1e-6


def test_rerun_replaces_proposals_keeps_accepted(tmp_path):
    def change(d, u, v):
        d[_inside(u, v, BLOCK)] += 0.05
        d[_inside(u, v, SECOND)] += 0.05

    ch, a, other, b = _pair(tmp_path, change_b=change)
    first = restoration.propose_restoration(ch, a, b, other=other)["restored"]
    assert len(first) == 2
    kept = next(fid for fid in first if _iou(_geom(other, fid), BLOCK) > 0.9)
    records.accept(other, [kept])
    wide = S.box(SECOND)  # what is not a proposal of this pair stays
    others = [records.add_feature(other, b, "treatment", "INT.REINTEGRATION", wide, status="proposed",
                                  source="proposed:restoration", pair=["another", b])["id"],
              records.add_feature(other, b, "loss", "LOSS.MATERIAL", wide, status="proposed", source="drawn",
                                  pair=[a, b])["id"]]
    second = restoration.propose_restoration(ch, a, b, other=other)
    # the accepted part is not proposed twice; the other one is proposed anew
    assert second["lost"] == [] and len(second["restored"]) == 1 and second["restored"][0] not in first
    assert _iou(_geom(other, second["restored"][0]), SECOND) > 0.9
    assert {f["id"] for f in records.features(other)} == {kept, *others, *second["restored"]}
    assert records.feature(other, kept)["status"] == "accepted"


def test_a_failed_rerun_keeps_the_proposals(tmp_path):
    ch, a, other, b = _pair(tmp_path, change_b=_moved(BLOCK, 0.05))
    first = restoration.propose_restoration(ch, a, b, other=other)["restored"]
    with pytest.raises(ValueError):
        restoration.propose_restoration(ch, a, b, other=other, threshold_cm=0.0)
    S.put_marker(ch, "T3", 2.0, Z0 + 1.0)
    S.put_marker(other, "T3", 2.0, Z0 + 1.0, du=0.2)  # no longer aligned
    with pytest.raises(records.NotReady):
        restoration.propose_restoration(ch, a, b, other=other)
    assert [f["id"] for f in records.features(other)] == first


def test_pair_recorded(tmp_path):
    def change(d, u, v):
        d[_inside(u, v, BLOCK)] += 0.05
        d[_inside(u, v, SECOND)] -= 0.05

    ch, a, other, b = _pair(tmp_path, change_b=change)
    out = restoration.propose_restoration(ch, a, b, other=other)
    assert len(out["restored"]) == 1 and len(out["lost"]) == 1
    for fid in out["restored"] + out["lost"]:
        assert records.feature(other, fid)["pair"] == [a, b]


def test_accepted_restored_is_a_done_treatment(tmp_path):
    ch, a, other, b = _pair(tmp_path, change_b=_moved(BLOCK, 0.05))
    fid, = restoration.propose_restoration(ch, a, b, other=other)["restored"]
    assert records.totals(other, b)["treatment_area_by_code"] == {}  # only a proposal yet
    assert records.accept(other, [fid]) == 1
    f = records.feature(other, fid)
    assert f["status"] == "accepted" and f["kind"] == "treatment" and f["source"] == "proposed:restoration"
    assert f["treatment"]["technique"] == "INT.REINTEGRATION" and f["treatment"]["done"] is True
    assert records.totals(other, b)["treatment_area_by_code"]["INT.REINTEGRATION"] == pytest.approx(0.6, abs=0.03)


def test_works_on_a_wall_path(tmp_path):
    pytest.importorskip("pyarchinit_photogrammetry.engine.wall_path", reason="a program with walls traced on the plan")
    doc, ch, entry = S.traced(tmp_path)
    other = S.add_l_chunk(doc, "Muro a L 2024")
    built = compare.ensure_elevation(other, entry)
    u0 = float(entry["bounds"][0])
    block = (u0 + 1.0, Z0 + 1.0, u0 + 2.0, Z0 + 1.6)
    _relief(other, built, _moved(block, 0.05), data=_relief(ch, entry))
    for c in (ch, other):
        S.put_marker(c, "T1", 1.0, Z0 + 0.5)
        S.put_marker(c, "T2", 3.0, Z0 + 2.5)
    a = records.new_campaign(ch, entry["id"], date="2017-05-14")["id"]
    b = records.new_campaign(other, built["id"], date="2024-05-14")["id"]
    out = restoration.propose_restoration(ch, a, b, other=other)
    assert out["lost"] == [] and len(out["restored"]) == 1
    assert _iou(_geom(other, out["restored"][0]), block) > 0.9


def _off_the_grid(entry, left=0.0103, top=0.0021):
    """Bounds that fall between two cells of 5 mm: the program starts the raster up to a cell outside them."""
    u0, v0, u1, v1 = entry["bounds"]
    return [u0 + left, v0 + 0.0012, u1 - 0.0107, v1 - top]


@pytest.mark.parametrize("wall", ["plane", "path"])
@pytest.mark.parametrize("same", [True, False], ids=["same bounds", "other bounds"])
def test_bounds_between_two_cells(tmp_path, wall, same):
    """A part of the later face is proposed where it is, to half a cell, wherever the bounds of the faces fall."""
    if wall == "path":
        pytest.importorskip("pyarchinit_photogrammetry.engine.wall_path", reason="walls traced on the plan")
        doc, ch, entry = S.traced(tmp_path)
        other = S.add_l_chunk(doc, "Muro a L 2024")
    else:
        doc, ch, entry = S.face(tmp_path)
        other = S.second_chunk(doc, label="Muro 2024")
    res = 0.005
    first = dict(entry, resolution=res, bounds=_off_the_grid(entry))
    second = first if same else dict(first, bounds=_off_the_grid(entry, left=0.0577, top=0.0333))
    a, b = compare.ensure_elevation(ch, first), compare.ensure_elevation(other, second)
    union = restoration.union_bounds(a, b)
    made = [compare.ensure_elevation(c, dict(a, bounds=list(union))) for c in (ch, other)]
    u0, v1 = union[0] + 1.0, union[3] - 0.5
    block = (u0, v1 - 0.6, u0 + 1.0, v1)
    _relief(other, made[1], _moved(block, 0.05), data=_relief(ch, made[0]))
    for c in (ch, other):
        S.put_marker(c, "T1", 1.0, Z0 + 0.5)
        S.put_marker(c, "T2", 3.0, Z0 + 1.5)
    cid_a = records.new_campaign(ch, a["id"], date="2017-05-14")["id"]
    cid_b = records.new_campaign(other, b["id"], date="2024-05-14")["id"]
    g = restoration.restoration_grids(ch, cid_a, cid_b, other=other)
    assert g.bounds == pytest.approx(union, abs=1e-9)
    assert union[0] - res < g.origin[0] < union[0] - res / 50 and union[3] + res / 50 < g.origin[1] < union[3] + res
    out = restoration.propose_restoration(ch, cid_a, cid_b, other=other)
    assert out["lost"] == [] and len(out["restored"]) == 1
    assert _geom(other, out["restored"][0]).bounds == pytest.approx(block, abs=res / 2 + 1e-6)
    # what is accepted is left out where it lies: a second run has nothing more to propose
    records.accept(other, out["restored"])
    assert restoration.propose_restoration(ch, cid_a, cid_b, other=other) == {"restored": [], "lost": []}


def test_a_grid_moved_from_its_plane_is_refused(tmp_path):
    from pyarchinit_photogrammetry.engine.elevation import elevation_paths
    import rasterio
    from rasterio.transform import Affine

    ch, a, other, b = _pair(tmp_path)
    for c in (ch, other):
        for path in elevation_paths(c, c.meta["elevations"][0]):
            with rasterio.open(path, "r+") as dst:
                dst.transform = Affine.translation(S.RESOLUTION, 0.0) @ dst.transform
    with pytest.raises(records.NotReady, match="non corrisponde più"):
        restoration.restoration_grids(ch, a, b, other=other)


def test_the_origin_of_a_program_without_grid_of(monkeypatch):
    from pyarchinit_photogrammetry.engine import elevation

    entry = {"bounds": [-5.4603, 1.0012, 3.2, 4.0021], "resolution": 0.005}
    found = restoration._origin(entry)
    assert found == pytest.approx((-5.465, 4.005), abs=1e-9)
    monkeypatch.delattr(elevation, "grid_of", raising=False)
    assert restoration._origin(entry) == pytest.approx(found, abs=1e-12)

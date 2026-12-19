"""The faces of an earlier and a later campaign on one grid covering both (the first step of the restoration
elevations): the union of their bounds, the cells each face covers, the later face minus the earlier in cm, and the
same refusal as the comparison when the two surveys are not aligned."""
from __future__ import annotations

import numpy as np
import pytest

import conservation_samples as S
from ppg_conservation import compare, records, restoration
from ppg_conservation.records import NotReady

Z0 = S.Z0
RES = S.RESOLUTION


def _markers(*chunks, points=((1.0, Z0 + 0.5), (3.0, Z0 + 2.5))):
    """Two markers at the same world points in every chunk: the surveys in one system."""
    for ch in chunks:
        for i, (u, v) in enumerate(points):
            S.put_marker(ch, f"T{i + 1}", u, v)


def _campaigns(ch, entry, other, other_entry):
    a = records.new_campaign(ch, entry["id"], date="2017-05-14", name="2017")
    b = records.new_campaign(other, other_entry["id"], date="2024-05-14", name="2024")
    return a, b


def _rows_where(g, v0, v1):
    """The rows of the grid whose centres lie between the heights ``v0`` and ``v1``."""
    v = g.bounds[3] - (np.arange(g.diff_cm.shape[0]) + 0.5) * g.resolution
    return (v > v0) & (v < v1)


def _cols_where(g, u0, u1):
    u = g.bounds[0] + (np.arange(g.diff_cm.shape[1]) + 0.5) * g.resolution
    return (u > u0) & (u < u1)


def test_union_covers_both_faces():
    a = {"bounds": [0.0, Z0, 6.0, Z0 + 3.0]}
    b = {"bounds": [1.0, Z0 - 0.2, 6.5, Z0 + 3.5]}
    assert restoration.union_bounds(a, b) == pytest.approx((0.0, Z0 - 0.2, 6.5, Z0 + 3.5))
    assert restoration.union_bounds(b, a) == pytest.approx((0.0, Z0 - 0.2, 6.5, Z0 + 3.5))
    assert restoration.union_bounds(a, a) == pytest.approx(tuple(a["bounds"]))
    assert all(isinstance(x, float) for x in restoration.union_bounds(a, b))


def test_raised_courses_above_old_top_are_present_only_in_b(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    other = S.second_chunk(doc, label="Muro 2024", height=S.WALL_HEIGHT + 0.5)
    taller = compare.ensure_elevation(other, dict(entry, bounds=[0.0, Z0, S.WALL_LENGTH, Z0 + S.WALL_HEIGHT + 0.5]))
    _markers(ch, other)
    a, b = _campaigns(ch, entry, other, taller)
    g = restoration.restoration_grids(ch, a["id"], b["id"], other=other)
    assert g.bounds == pytest.approx((0.0, Z0, S.WALL_LENGTH, Z0 + S.WALL_HEIGHT + 0.5))
    assert g.resolution == pytest.approx(RES)
    import rasterio

    with rasterio.open(ch.data_dir / g.entry_a["relief"]) as src:
        shape = src.shape
        assert src.transform.c == pytest.approx(0.0) and src.transform.f == pytest.approx(Z0 + S.WALL_HEIGHT + 0.5)
    rows, cols = int(round((S.WALL_HEIGHT + 0.5) / RES)), int(round(S.WALL_LENGTH / RES))
    assert rows <= shape[0] <= rows + 1 and cols <= shape[1] <= cols + 1
    for arr in (g.diff_cm, g.present_a, g.present_b):
        assert arr.shape == shape
    assert g.diff_cm.dtype == np.float32 and g.present_a.dtype == bool and g.present_b.dtype == bool
    inner = _cols_where(g, 0.1, S.WALL_LENGTH - 0.1)
    top = g.present_b & ~g.present_a
    band = _rows_where(g, Z0 + S.WALL_HEIGHT + 0.05, Z0 + S.WALL_HEIGHT + 0.45)
    assert top[np.ix_(band, inner)].mean() > 0.99  # the raised courses: on the later face only, not missing data
    assert np.isnan(g.diff_cm[np.ix_(band, inner)]).all()
    old = _rows_where(g, Z0 + 0.05, Z0 + S.WALL_HEIGHT - 0.05)
    block = np.ix_(old, inner)
    assert (g.present_a[block] & g.present_b[block]).mean() > 0.99
    assert np.nanmedian(np.abs(g.diff_cm[block])) < 0.2  # the same wall below the old top
    assert np.isnan(g.diff_cm[~(g.present_a & g.present_b)]).all()
    # the grid's elevations: B's found, A's made on the union (the earlier one kept as it was)
    assert g.entry_b["id"] == taller["id"]
    assert compare.same_frame(g.entry_a, g.entry_b)
    assert g.entry_a["id"] != entry["id"] and list(g.entry_a["bounds"]) == pytest.approx(list(g.bounds))
    assert list(entry["bounds"]) == pytest.approx([0.0, Z0, S.WALL_LENGTH, Z0 + S.WALL_HEIGHT])
    again = restoration.restoration_grids(ch, a["id"], b["id"], other=other)  # found, not made again
    assert again.entry_a["id"] == g.entry_a["id"] and len(ch.meta["elevations"]) == 2
    assert len(other.meta["elevations"]) == 1


def test_diff_positive_where_b_stands_out(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    patch = (3.2, 0.8, 3.9, 1.6)  # metres along the wall and above its foot
    other = S.second_chunk(doc, label="Muro 2024", patch=(patch, 0.05))
    built = compare.ensure_elevation(other, entry)
    _markers(ch, other)
    a, b = _campaigns(ch, entry, other, built)
    g = restoration.restoration_grids(ch, a["id"], b["id"], other=other)
    assert g.entry_a["id"] == entry["id"] and g.entry_b["id"] == built["id"]  # the same bounds: nothing made
    assert len(ch.meta["elevations"]) == 1 and len(other.meta["elevations"]) == 1
    s0, h0, s1, h1 = patch
    inside = np.ix_(_rows_where(g, Z0 + h0 + 0.05, Z0 + h1 - 0.05), _cols_where(g, s0 + 0.05, s1 - 0.05))
    assert np.nanmedian(g.diff_cm[inside]) == pytest.approx(5.0, abs=0.5)
    assert np.nanmin(g.diff_cm[inside]) > 4.5  # B towards the viewer: positive
    outside = np.ix_(_rows_where(g, Z0 + 0.1, Z0 + 0.6), _cols_where(g, 4.2, 5.8))
    assert np.nanmax(np.abs(g.diff_cm[outside])) < 0.5
    hole = np.ix_(_rows_where(g, S.HOLE[1] + 0.02, S.HOLE[3] - 0.02), _cols_where(g, S.HOLE[0] + 0.02,
                                                                                   S.HOLE[2] - 0.02))
    assert np.nanmedian(g.diff_cm[hole]) == pytest.approx(S.HOLE_DEPTH * 100, abs=0.5)  # A's hole, B's wall flat
    gap = np.ix_(_rows_where(g, S.NO_RELIEF[1] + 0.02, S.NO_RELIEF[3] - 0.02),
                 _cols_where(g, S.NO_RELIEF[0] + 0.02, S.NO_RELIEF[2] - 0.02))
    assert not g.present_a[gap].any() and g.present_b[gap].all() and np.isnan(g.diff_cm[gap]).all()


def test_misaligned_refused(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    other = S.second_chunk(doc, shift_u=0.05)
    built = compare.ensure_elevation(other, entry)
    S.copy_orthophoto(ch, entry, other, built, shift_u=0.05)
    a, b = _campaigns(ch, entry, other, built)
    with pytest.raises(NotReady, match="Allinea chunk"):
        restoration.restoration_grids(ch, a["id"], b["id"], other=other)
    far = S.second_chunk(doc, label="Muro 2028")
    built = compare.ensure_elevation(far, entry)
    _markers(ch)
    for i, (u, v) in enumerate(((1.0, Z0 + 0.5), (3.0, Z0 + 2.5))):
        S.put_marker(far, f"T{i + 1}", u, v, du=0.05)
    c = records.new_campaign(far, built["id"], date="2028-05-14")
    with pytest.raises(NotReady, match="Allinea chunk"):
        restoration.restoration_grids(ch, a["id"], c["id"], other=far)
    assert not (ch.data_dir / "conservation").exists()


def test_frames_that_differ_are_refused(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    other = S.second_chunk(doc)
    built = compare.ensure_elevation(other, dict(entry, resolution=0.02))
    _markers(ch, other)
    a, b = _campaigns(ch, entry, other, built)
    with pytest.raises(NotReady):
        restoration.restoration_grids(ch, a["id"], b["id"], other=other)


def test_works_on_a_wall_path(tmp_path):
    pytest.importorskip("pyarchinit_photogrammetry.engine.wall_path", reason="a program with walls traced on the plan")
    doc, ch, entry = S.traced(tmp_path)
    assert entry["frame"]["kind"] == "path"
    other = S.add_l_chunk(doc, "Muro a L 2024", offset=0.05)
    built = compare.ensure_elevation(other, entry)
    _markers(ch, other)
    a, b = _campaigns(ch, entry, other, built)
    g = restoration.restoration_grids(ch, a["id"], b["id"], other=other)
    assert g.entry_a["id"] == entry["id"] and g.entry_b["id"] == built["id"]
    assert g.bounds == pytest.approx(tuple(entry["bounds"]))
    both = g.present_a & g.present_b
    assert both.mean() > 0.5
    # the first stretch, away from the corner: B 5 cm forward
    u0 = g.bounds[0]
    straight = np.ix_(_rows_where(g, Z0 + 0.2, Z0 + S.L_HEIGHT - 0.2), _cols_where(g, u0 + 0.3, u0 + S.L_A - 0.5))
    assert np.nanmedian(g.diff_cm[straight]) == pytest.approx(5.0, abs=0.5)

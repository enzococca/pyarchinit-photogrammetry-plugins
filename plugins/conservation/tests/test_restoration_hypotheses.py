"""The outlines of the reconstructive hypotheses on an elevation: boxes of known size projected on a plane, on a
cylinder across its seam and on a wall traced on the plan."""
from __future__ import annotations

import logging
import sys
import time

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the hypotheses are drawn on the program's elevations")
trimesh = pytest.importorskip("trimesh", reason="the meshes of the hypotheses")

import conservation_samples as S  # noqa: E402
from ppg_conservation import restoration  # noqa: E402
from ppg_conservation.restoration import hypothesis_outlines  # noqa: E402

Z0 = S.Z0
TOP = Z0 + S.WALL_HEIGHT


def _put(chunk, name, mesh, **more):
    """A virtual proxy of ``chunk``: ``mesh`` in world coordinates, as the program writes a proxy."""
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    folder = chunk.data_dir / "proxies"
    folder.mkdir(parents=True, exist_ok=True)
    write_mesh_ply(folder / f"{name}.ply", np.asarray(mesh.vertices, float), np.asarray(mesh.faces), double=True)
    chunk.meta.setdefault("proxies", []).append({"name": name, "tipo": "USVs", "us": name[4:], "area": None,
                                                 "file": f"proxies/{name}.ply", "virtual": True, **more})


def _box(u0, v0, u1, v1, d0=-0.3, d1=0.1):
    """A solid on the wall of the samples: ``u`` along it, ``v`` the height, ``d`` towards the viewer (-y)."""
    x, y = S.WORLD[:2]
    return trimesh.creation.box(bounds=[[x + u0, y - d1, v0], [x + u1, y - d0, v1]])


def _path_box(x0, y0, x1, y1, v0, v1):
    x, y = S.WORLD[:2]
    return trimesh.creation.box(bounds=[[x + x0, y + y0, v0], [x + x1, y + y1, v1]])


def _is(geom, b):
    assert geom.is_valid and geom.geom_type in ("Polygon", "MultiPolygon")
    assert geom.symmetric_difference(S.box(b)).area < 1e-3, geom.wkt


def _warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]


def test_box_projects_to_rectangle(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    _put(ch, "USVs101", _box(1.0, Z0 + 1.0, 2.5, Z0 + 2.0))
    ch.meta["proxies"].append({**ch.meta["proxies"][0], "name": "US7", "tipo": "US", "virtual": False})  # measured
    found = hypothesis_outlines(doc, ch, entry)
    assert len(found) == 1 and set(found[0]) == {"name", "epoch", "colour", "outline", "chunk"}
    assert found[0]["name"] == "USVs101" and found[0]["chunk"] == ch.label
    _is(found[0]["outline"], (1.0, Z0 + 1.0, 2.5, Z0 + 2.0))


def test_hypothesis_of_another_wall_is_left_out(tmp_path):
    doc, ch, entry = S.face(tmp_path)  # the depth band is (-0.5, 0.5)
    _put(ch, "USVs101", _box(1.0, Z0, 2.0, Z0 + 2.0, d0=-3.0, d1=-2.0))  # behind
    _put(ch, "USVs102", _box(1.0, Z0, 2.0, Z0 + 2.0, d0=2.0, d1=3.0))  # in front
    _put(ch, "USVs103", _box(1.0, Z0, 2.0, Z0 + 2.0, d0=-1.0, d1=-0.4))  # into the band from behind
    assert [h["name"] for h in hypothesis_outlines(doc, ch, entry)] == ["USVs103"]


def _oblique(u0, d0, u1, d1, v0, v1):
    """A wall seen from above as the line from ``(u0, d0)`` to ``(u1, d1)``: two triangles, coarse on purpose."""
    x, y = S.WORLD[:2]
    p = [[x + u0, y - d0, v0], [x + u1, y - d1, v0], [x + u1, y - d1, v1], [x + u0, y - d0, v1]]
    return trimesh.Trimesh(p, [[0, 1, 2], [0, 2, 3]], process=False)


def test_the_depth_is_that_of_the_part_on_the_elevation(tmp_path):
    doc, ch, entry = S.face(tmp_path)  # u from 0 to 6, the depth band (-0.5, 0.5)
    _put(ch, "USVs101", _oblique(-1.0, -4.7, 13.0, -0.2, Z0, Z0 + 2.0))  # in the band only past the end
    _put(ch, "USVs102", _oblique(-8.0, 0.0, 14.0, -22.0, Z0, Z0 + 2.0))  # and only before the start
    batter = _oblique(1.0, 0.0, 3.0, 0.0, Z0 - 4.0, Z0 + 2.0)  # leaning back: in the band only under the foot
    batter.vertices[2:, 1] += 9.0
    _put(ch, "USVs103", batter)
    _put(ch, "USVs104", _oblique(-1.0, -1.0, 7.0, 1.0, Z0, Z0 + 2.0))  # through the face, no vertex in the band
    (found,) = hypothesis_outlines(doc, ch, entry)
    assert found["name"] == "USVs104"
    _is(found["outline"], (0.0, Z0, S.WALL_LENGTH, Z0 + 2.0))


def test_a_separate_part_at_the_very_end_does_not_count(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    _put(ch, "USVs101", trimesh.util.concatenate([_box(1.0, Z0, 2.0, Z0 + 2.0, d0=-3.0, d1=-2.0),
                                                  _box(6.0, Z0, 7.0, Z0 + 2.0)]))
    assert hypothesis_outlines(doc, ch, entry) == []


def test_not_clipped_above_top(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    _put(ch, "USVs101", _box(-1.0, Z0 - 1.0, S.WALL_LENGTH + 1.0, TOP + 4.0))
    _put(ch, "USVs102", _box(1.0, TOP + 1.0, 2.0, TOP + 2.0))  # wholly above the wall as it stands
    _put(ch, "USVs103", _box(7.0, Z0, 8.0, TOP))  # past the end of the elevation
    _put(ch, "USVs104", _box(6.0, Z0, 8.0, TOP))  # touches its end: no area
    found = {h["name"]: h["outline"] for h in hypothesis_outlines(doc, ch, entry)}
    assert set(found) == {"USVs101", "USVs102"}
    _is(found["USVs101"], (0.0, Z0, S.WALL_LENGTH, TOP + 4.0))
    _is(found["USVs102"], (1.0, TOP + 1.0, 2.0, TOP + 2.0))


def test_without_blender_em_no_epoch(tmp_path, monkeypatch):
    doc, ch, entry = S.face(tmp_path)
    _put(ch, "USVs101", _box(1.0, Z0 + 1.0, 2.0, Z0 + 2.0))
    ch.meta["proxies"].append({**ch.meta["proxies"][0], "name": "US7", "tipo": "US", "virtual": False})
    monkeypatch.setitem(sys.modules, "ppg_blender_em", None)  # importing it fails
    (found,) = hypothesis_outlines(doc, ch, entry)
    assert (found["name"], found["epoch"], found["colour"]) == ("USVs101", None, None)
    _is(found["outline"], (1.0, Z0 + 1.0, 2.0, Z0 + 2.0))


def test_epoch_and_colour_come_from_blender_em(tmp_path):
    import json

    pytest.importorskip("ppg_blender_em", reason="the blender-em plugin")
    doc, ch, entry = S.face(tmp_path)
    _put(ch, "USVs101", _box(1.0, Z0 + 1.0, 2.0, Z0 + 2.0))
    nodes = [{"id": "ep", "name": "Fase II", "node_type": "EpochNode", "data": {"color": "#CC6633"}},
             {"id": "n1", "name": "USVs101", "node_type": "USVs", "data": {"us": "101", "unita_tipo": "USVs"}}]
    edges = [{"id": "e", "edge_type": "has_first_epoch", "source": "n1", "target": "ep"}]
    path = tmp_path / "Saggio.em.json"
    path.write_text(json.dumps({"header": {"format": "em.json"}, "graph": {"graph_id": "g", "nodes": nodes, "edges": edges}}))
    ch.meta["blender_em"] = {"emjson": str(path)}
    (found,) = hypothesis_outlines(doc, ch, entry)
    assert (found["name"], found["epoch"], found["colour"]) == ("USVs101", "Fase II", "#CC6633")


def test_chunks_of_the_same_system_only(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    for label, crs in (("stesso", S.CRS), ("altro", "EPSG:32634"), ("locale", None)):
        other = doc.add_chunk(label)
        other.crs = crs
        _put(other, f"USVs_{label}", _box(1.0, Z0 + 1.0, 2.0, Z0 + 2.0))
    assert [h["name"] for h in hypothesis_outlines(doc, ch, entry)] == ["USVs_stesso"]


def test_a_copy_in_another_chunk_is_drawn_once(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    other = doc.add_chunk("copia")
    other.crs = S.CRS
    doc.chunks.reverse()  # the copy comes first in the project: the chunk of the elevation wins all the same
    _put(ch, "USVs101", _box(1.0, Z0 + 1.0, 2.0, Z0 + 2.0))
    _put(other, "USVs101", _box(1.0, Z0 + 1.0, 2.0004, Z0 + 2.0))  # the same within a millimetre
    _put(ch, "USVs102", _box(3.0, Z0 + 1.0, 4.0, Z0 + 2.0))
    _put(other, "USVs102", _box(3.0, Z0 + 1.0, 4.5, Z0 + 2.0))  # another shape: another hypothesis
    _put(other, "USVs103", _box(1.0, Z0 + 1.0, 2.0, Z0 + 2.0))  # another name
    found = [(h["name"], h["chunk"]) for h in hypothesis_outlines(doc, ch, entry)]
    assert found == [("USVs101", ch.label), ("USVs102", ch.label), ("USVs102", "copia"), ("USVs103", "copia")]


def test_copies_of_two_epochs_stay(tmp_path, monkeypatch):
    doc, ch, entry = S.face(tmp_path)
    other = doc.add_chunk("copia")
    other.crs = S.CRS
    _put(ch, "USVs101", _box(1.0, Z0 + 1.0, 2.0, Z0 + 2.0))
    mesh = ch.data_dir / "proxies" / "USVs101.ply"
    monkeypatch.setattr(restoration, "_hypotheses", lambda c: [
        {"name": "USVs101", "epoch": "I" if c is ch else "II", "colour": None, "mesh": mesh}])
    assert [h["epoch"] for h in hypothesis_outlines(doc, ch, entry)] == ["I", "II"]


@pytest.mark.parametrize("epochs, kept", [
    ((None, "I"), ["I"]), (("I", None), ["I"]), ((None, None), [None]),
    ((None, "I", "II"), ["I", "II"]), (("I", "II", None), ["I", "II"])])
def test_a_copy_without_its_epoch_is_still_a_copy(tmp_path, monkeypatch, epochs, kept):
    """The chunk of the elevation first, then its copies: one without the em.json is a copy all the same, and the entry
    kept has the epoch and the colour of the one that knows them."""
    doc, ch, entry = S.face(tmp_path)
    _put(ch, "USVs101", _box(1.0, Z0 + 1.0, 2.0, Z0 + 2.0))
    mesh = ch.data_dir / "proxies" / "USVs101.ply"
    of = {ch.label: epochs[0]}
    for k, epoch in enumerate(epochs[1:]):
        other = doc.add_chunk(f"copia {k}")
        other.crs = S.CRS
        of[other.label] = epoch
    colours = {"I": "#CC6633", "II": "#3366CC", None: None}
    monkeypatch.setattr(restoration, "_hypotheses", lambda c: [
        {"name": "USVs101", "epoch": of[c.label], "colour": colours[of[c.label]], "mesh": mesh}])
    found = hypothesis_outlines(doc, ch, entry)
    assert [(h["epoch"], h["colour"]) for h in found] == [(e, colours[e]) for e in kept]
    assert found[0]["chunk"] == ch.label


def test_a_hypothesis_of_another_local_chunk_is_said(tmp_path, caplog):
    doc, ch, entry = S.face(tmp_path)
    other = doc.add_chunk("altro locale")
    _put(other, "USVs101", _box(1.0, Z0 + 1.0, 2.0, Z0 + 2.0))
    _put(ch, "USVs102", _box(3.0, Z0 + 1.0, 4.0, Z0 + 2.0))
    ch.crs = other.crs = None
    assert [h["chunk"] for h in hypothesis_outlines(doc, ch, entry)] == [ch.label, "altro locale"]
    (said,) = _warnings(caplog)
    assert "altro locale" in said and "USVs101" in said
    caplog.clear()
    ch.crs = other.crs = S.CRS
    assert len(hypothesis_outlines(doc, ch, entry)) == 2 and not _warnings(caplog)


@pytest.mark.parametrize("without", [False, True])
def test_missing_or_unreadable_mesh_is_skipped(tmp_path, caplog, monkeypatch, without):
    doc, ch, entry = S.face(tmp_path)
    for n in (101, 102, 103):
        _put(ch, f"USVs{n}", _box(1.0, Z0 + 1.0, 2.0, Z0 + 2.0))
    (ch.data_dir / "proxies" / "USVs101.ply").unlink()
    (ch.data_dir / "proxies" / "USVs102.ply").write_bytes(b"ply\nnot a mesh")
    if without:
        monkeypatch.setitem(sys.modules, "ppg_blender_em", None)
    assert [h["name"] for h in hypothesis_outlines(doc, ch, entry)] == ["USVs103"]
    assert len(_warnings(caplog)) == 2


# ------------------------------------------------------------------ frames that wrap
def _ring(radius, a0, a1, v0, v1, step=5.0, thick=0.2):
    """A curved wall from ``a0`` to ``a1`` degrees about the origin of the samples."""
    a = np.radians(np.arange(a0, a1 + step / 2, step))
    n = len(a)
    rows = [np.column_stack([S.WORLD[0] + r * np.cos(a), S.WORLD[1] + r * np.sin(a), np.full(n, z)])
            for r, z in ((radius, v0), (radius, v1), (radius - thick, v0), (radius - thick, v1))]
    faces = []
    i = np.arange(n - 1)
    for p, q in ((0, 1), (2, 3), (1, 3), (0, 2)):
        faces += [np.column_stack([p * n + i, p * n + i + 1, q * n + i + 1]),
                  np.column_stack([p * n + i, q * n + i + 1, q * n + i])]
    return trimesh.Trimesh(np.concatenate(rows), np.concatenate(faces), process=False)


def _cylinder(radius=3.0):
    from pyarchinit_photogrammetry.engine.elevation import Cylinder

    half = np.pi * radius
    frame = Cylinder([S.WORLD[0], S.WORLD[1], 0.0], [0.0, 0.0, 1.0], radius, False, [1.0, 0.0, 0.0])
    return {"id": "x", "frame": frame.to_dict(), "depth": [-0.5, 0.5], "bounds": [-half, Z0, half, Z0 + 3.0]}, half


def test_cylinder_seam_draws_no_band(tmp_path, caplog):
    doc, ch, _entry = S.face(tmp_path)
    entry, half = _cylinder()
    _put(ch, "USVs101", _ring(3.0, 152.0, 207.0, Z0 + 1.0, Z0 + 2.0))  # across the seam, at 180 degrees
    (found,) = hypothesis_outlines(doc, ch, entry)
    g = found["outline"]
    assert g.is_valid and g.geom_type == "MultiPolygon" and len(g.geoms) == 2
    assert not g.intersects(S.box((-half + 1.6, Z0, half - 1.6, Z0 + 3.0)))  # nothing between the two ends
    assert g.area == pytest.approx(np.radians(50.0) * 3.0, abs=0.01)  # the cell of 5 degrees on the seam left out
    (said,) = _warnings(caplog)
    assert "USVs101" in said and "incompleto" in said


def test_a_coarse_ring_says_what_it_lost(tmp_path, caplog):
    doc, ch, _entry = S.face(tmp_path)
    entry, half = _cylinder()
    _put(ch, "USVs101", _ring(3.0, 22.5, 382.5, Z0 + 1.0, Z0 + 2.0, step=45.0))
    (found,) = hypothesis_outlines(doc, ch, entry)
    assert found["outline"].area == pytest.approx(2 * half - np.radians(45.0) * 3.0, abs=0.01)
    assert len(_warnings(caplog)) == 1
    caplog.clear()  # an elevation far from the seam lost nothing
    (found,) = hypothesis_outlines(doc, ch, dict(entry, bounds=[-3.0, Z0, 3.0, Z0 + 3.0]))
    _is(found["outline"], (-3.0, Z0 + 1.0, 3.0, Z0 + 2.0))
    assert not _warnings(caplog)
    # one inside the gap: no vertex of the lost triangles is on it, and nothing is left
    assert hypothesis_outlines(doc, ch, dict(entry, bounds=[half - 0.9, Z0 + 1.1, half - 0.1, Z0 + 3.0])) == []
    (said,) = _warnings(caplog)
    assert "non si disegna" in said


def test_flat_faces_lost_are_not_said(tmp_path, caplog):
    """The floor of a round room, a disc with its centre on the axis, has no height on the elevation."""
    doc, ch, _entry = S.face(tmp_path)
    entry, _half = _cylinder()
    drum = trimesh.creation.cylinder(radius=3.0, height=1.0, sections=72)  # its caps are fans round the axis
    drum.apply_translation([S.WORLD[0], S.WORLD[1], Z0 + 1.5])
    _put(ch, "USVs101", drum)
    hypothesis_outlines(doc, ch, dict(entry, bounds=[-3.0, Z0, 3.0, Z0 + 3.0]))
    assert not _warnings(caplog)


def test_lost_out_of_the_band_is_not_said(tmp_path, caplog):
    doc, ch, _entry = S.face(tmp_path)
    entry, _half = _cylinder()
    _put(ch, "USVs101", _ring(6.0, 152.0, 207.0, Z0 + 1.0, Z0 + 2.0))  # another wall, 3 m in front
    assert hypothesis_outlines(doc, ch, entry) == [] and not _warnings(caplog)


def test_cone_on_the_axis_draws_no_band(tmp_path, caplog):
    """A roof whose apex is on the axis, where ``u`` is not defined."""
    doc, ch, _entry = S.face(tmp_path)
    entry, half = _cylinder()
    a = np.radians(np.arange(0.0, 360.0, 10.0) + 3.0)
    rim = np.column_stack([S.WORLD[0] + 3.0 * np.cos(a), S.WORLD[1] + 3.0 * np.sin(a), np.full(len(a), Z0 + 3.0)])
    i = np.arange(len(a))
    cone = trimesh.Trimesh(np.vstack([rim, [*S.WORLD[:2], Z0 + 5.0]]),
                           np.column_stack([i, (i + 1) % len(a), np.full(len(a), len(a))]), process=False)
    _put(ch, "USVs101", cone)
    assert hypothesis_outlines(doc, ch, entry) == []
    (said,) = _warnings(caplog)
    assert "USVs101" in said and "non si disegna" in said


def _path_entry(points):
    from pyarchinit_photogrammetry.engine.wall_path import WallPath

    frame = WallPath(np.asarray(points, float) + S.WORLD[:2])
    return frame, {"id": "x", "frame": frame.to_dict(), "depth": [-0.5, 0.5],
                   "bounds": [0.0, Z0, frame.length, Z0 + 3.0]}


def test_wall_path(tmp_path):
    doc, ch, entry = S.traced(tmp_path)  # 4 m along +x seen from -y, then 3 m along +y seen from +x
    u0, _v0, u1, _v1 = entry["bounds"]
    _put(ch, "USVs101", _path_box(1.0, 0.0, 2.0, 0.3, Z0 + 1.0, Z0 + 4.0))
    _put(ch, "USVs102", _path_box(3.7, 1.5, 4.0, 2.5, Z0 + 1.0, Z0 + 2.0))  # on the second stretch
    _put(ch, "USVs103", _path_box(-2.0, 0.0, -1.0, 0.3, Z0, Z0 + 2.0))  # before the start
    _put(ch, "USVs104", _path_box(3.7, 3.5, 4.0, 4.5, Z0, Z0 + 2.0))  # past the end
    found = {h["name"]: h["outline"] for h in hypothesis_outlines(doc, ch, entry)}
    assert set(found) == {"USVs101", "USVs102"}
    for name, (a, v0, b, v1) in {"USVs101": (u0 + 1.0, Z0 + 1.0, u0 + 2.0, Z0 + 4.0),
                                 "USVs102": (u1 - 1.5, Z0 + 1.0, u1 - 0.5, Z0 + 2.0)}.items():
        assert found[name].is_valid
        assert found[name].bounds == pytest.approx((a, v0, b, v1), abs=0.03)
        assert found[name].area == pytest.approx((b - a) * (v1 - v0), rel=0.05)


def test_across_a_room_draws_no_band(tmp_path):
    """A vault over a room traced all round its inside: half way across, the nearest wall changes."""
    doc, ch, _entry = S.face(tmp_path)
    frame, entry = _path_entry([[0, 6], [0, 0], [4, 0], [4, 6]][::-1])
    x = np.linspace(0.0, 4.0, 42)  # no vertex half way: the cells there have a vertex on each side
    y = np.linspace(2.5, 5.0, 26)
    X, Y = np.meshgrid(x, y, indexing="ij")
    Z = Z0 + 3.0 + np.sqrt(np.maximum(4.0 - (X - 2.0) ** 2, 0.0)) + 0.4 * (Y - 2.5)  # rising: a band has an area
    idx = np.arange(X.size).reshape(X.shape)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
    vault = trimesh.Trimesh(np.column_stack([S.WORLD[0] + X.ravel(), S.WORLD[1] + Y.ravel(), Z.ravel()]),
                            np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])]), process=False)
    _put(ch, "USVs101", vault)
    (found,) = hypothesis_outlines(doc, ch, entry)
    middle = frame.length / 2.0
    assert not found["outline"].intersects(S.box((middle - 1.5, Z0, middle + 1.5, Z0 + 9.0)))
    assert len(found["outline"].geoms) == 2


def test_a_heavy_mesh_is_quick(tmp_path):
    doc, ch, entry = S.face(tmp_path)
    box = _box(1.0, Z0 + 1.0, 4.0, Z0 + 2.5)
    while len(box.faces) < 150_000:
        box = box.subdivide()
    _put(ch, "USVs101", box)
    start = time.perf_counter()
    (found,) = hypothesis_outlines(doc, ch, entry)
    assert time.perf_counter() - start < 8.0  # about 1 s here: no union one triangle at a time
    _is(found["outline"], (1.0, Z0 + 1.0, 4.0, Z0 + 2.5))


def test_the_records_and_the_proxies_are_not_touched(tmp_path):
    import copy

    doc, ch, entry = S.face(tmp_path)
    _put(ch, "USVs101", _box(1.0, Z0 + 1.0, 2.0, Z0 + 2.0))
    before = copy.deepcopy(ch.meta)
    hypothesis_outlines(doc, ch, entry)
    assert ch.meta == before
    assert restoration.hypothesis_outlines(doc, ch, dict(entry, depth=None))  # no band kept: every depth

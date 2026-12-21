"""The net area of a wall on faces whose areas are known: a flat wall 6 x 3 m with and without its top, a round tower,
openings drawn on the face and openings of the Architecture plugin written by hand as that plugin keeps them."""
from __future__ import annotations

import csv
import json

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the plugin side needs the program")

import masonry_samples as S  # noqa: E402
from ppg_masonry import areas, faces, stones, walls  # noqa: E402
from shapely.geometry import box  # noqa: E402

X0, Y0, Z0 = S.WORLD
L, H = S.WALL_LENGTH, S.WALL_HEIGHT
RES = 0.02


def flat_wall(cut=None):
    """The flat upright wall; ``cut(u, h)`` true where it has no surface."""
    v, f = S.wall(lean=False, bulge=False)
    if cut is not None:
        c = v[f].mean(axis=1) - S.WORLD
        f = f[~cut(c[:, 0], c[:, 2])]
    return v, f


def scene(tmp_path, mesh=None):
    doc, ch = S.project(tmp_path, flat_wall() if mesh is None else mesh)
    w = walls.new_wall(ch, "Muro nord")
    e = faces.plane_face(ch, w["id"], (X0, Y0), (X0 + L, Y0), side=(X0 + 3, Y0 - 5), resolution=RES, name="Faccia sud")
    return doc, ch, w["id"], e["id"]


def rect(u0, h0, u1, h1):
    return box(u0, Z0 + h0, u1, Z0 + h1)


def architecture(ch, *items, origin=None):
    """Openings as the Architecture plugin keeps them: ``(name, u0, h0, u1, h1, more)`` on the wall 0.5 m thick, whose
    outer face is the one of the tests; the inner outline 10 cm wider on each side (splayed reveals)."""
    o = np.floor(S.WORLD) if origin is None else np.asarray(origin, float)
    out = []
    for name, u0, h0, u1, h1, more in items:
        more = dict(more)
        y = more.pop("y", 0.0)
        a, b = (np.array([X0 + u, Y0 + y]) - o[:2] for u in (u0, u1))
        ia, ib = a + [-0.1, 0.5], b + [0.1, 0.5]
        lines = {"left": [a.tolist(), (ia - a).tolist()], "right": [b.tolist(), (ib - b).tolist()],
                 "outer": [a.tolist(), [1.0, 0.0]], "inner": [ia.tolist(), [1.0, 0.0]]}
        g = {"lines": lines, "bottom": Z0 + h0 - o[2], "top": Z0 + h1 - o[2], "void": more.pop("void", None)}
        out.append({"id": name.lower(), "name": name, "kind": "opening", "geometry": g, **more})
    ch.meta["architecture"] = {"origin": o.tolist(), "elements": out,
                               "frame": {"transform": np.asarray(ch.transform).tolist(), "crs": ch.crs}}


def test_a_rectangle_with_two_openings(tmp_path):
    doc, ch, wid, eid = scene(tmp_path)
    before = doc.path.read_bytes()
    r = areas.face_area(ch, wid)
    assert r["gross"] == pytest.approx(18.0, abs=0.02) and r["net"] == r["gross"] and r["openings"] == []
    assert r["gross_kind"] == "model" and not r["warnings"]
    areas.add_opening(ch, wid, eid, rect(1.0, 1.0, 2.0, 2.2), "Finestra")
    door = areas.add_opening(ch, wid, eid, [(4, Z0), (5, Z0), (5, Z0 + 2.1), (4, Z0 + 2.1)])
    assert door["name"] == "Apertura 1"
    r = areas.face_area(ch, wid, eid)
    assert [o["subtracted"] for o in r["openings"]] == pytest.approx([1.2, 2.1], abs=1e-6)
    assert r["gross"] == pytest.approx(18.0, abs=0.02) and r["gross"] - r["net"] == pytest.approx(3.3, abs=1e-6)
    assert [o["note"] for o in r["openings"]] == ["", ""]
    assert areas.remove_opening(ch, wid, eid, "Finestra") and not areas.remove_opening(ch, wid, eid, "Finestra")
    assert [o["id"] for o in areas.drawn_openings(ch, wid, eid)] == [door["id"]]
    assert doc.path.read_bytes() == before


def test_outside_and_overlapping(tmp_path):
    _doc, ch, wid, eid = scene(tmp_path)
    areas.add_opening(ch, wid, eid, rect(5.5, 1.0, 6.5, 2.0), "Sul bordo")  # half of it beyond the end
    areas.add_opening(ch, wid, eid, rect(1.0, 1.0, 2.0, 2.0), "A")
    areas.add_opening(ch, wid, eid, rect(1.5, 1.0, 2.5, 2.0), "B")  # half of it over A
    areas.add_opening(ch, wid, eid, rect(8.0, 1.0, 9.0, 2.0), "Lontana")
    r = areas.face_area(ch, wid, eid)
    edge, a, b, far = r["openings"]
    assert edge["area"] == pytest.approx(1.0) and edge["subtracted"] == pytest.approx(0.5, abs=1e-6)
    assert "in parte fuori" in edge["note"]
    assert a["subtracted"] == pytest.approx(1.0) and b["inside"] == pytest.approx(1.0)
    assert b["subtracted"] == pytest.approx(0.5) and "già contata" in b["note"]
    assert far["subtracted"] == 0 and "non sottratta" in far["note"]
    assert r["gross"] == pytest.approx(18.0, abs=0.02) and r["subtracted"] == pytest.approx(2.0, abs=1e-6)
    with pytest.raises(walls.NotReady, match="non racchiude"):
        areas.add_opening(ch, wid, eid, [(0, 0), (1, 1)])


def test_a_ruined_top(tmp_path):
    """The top slopes from 3 m to 1.5 m: gross 13.5 m2, not the 18 of the rectangle; a window in the part that fell is
    not subtracted, a void inside the wall belongs to the gross, as does a door with no model down to the ground."""
    def cut(u, h):
        return (h > 3.0 - u * 0.25) | ((u > 1) & (u < 2) & (h > 1) & (h < 2)) | ((u > 3) & (u < 4) & (h < 1.5))

    _doc, ch, wid, eid = scene(tmp_path, flat_wall(cut))
    r = areas.face_area(ch, wid, eid)
    assert r["gross"] == pytest.approx(13.5 - 1.5, abs=0.06)  # nobody said that the void on the ground is a door
    areas.add_opening(ch, wid, eid, rect(3, 0, 4, 1.5), "Porta")
    areas.add_opening(ch, wid, eid, rect(1, 1, 2, 2), "Finestra")
    areas.add_opening(ch, wid, eid, rect(5, 2.2, 5.5, 2.9), "Caduta")
    r = areas.face_area(ch, wid, eid)
    assert r["gross"] == pytest.approx(13.5, abs=0.06)
    assert [o["subtracted"] for o in r["openings"]] == pytest.approx([1.5, 1.0, 0.0], abs=0.01)
    assert r["net"] == pytest.approx(11.0, abs=0.06)
    # the wall as it was, drawn by the user: the gross is what was drawn, and the fallen window counts
    stones.set_region(ch, wid, eid, rect(0, 0, 6, 3))
    r = areas.face_area(ch, wid, eid)
    assert r["gross_kind"] == "drawn" and r["gross"] == pytest.approx(18.0)
    assert r["net"] == pytest.approx(18.0 - 1.5 - 1.0 - 0.35)


def test_a_breach_and_an_area_with_a_hole(tmp_path):
    _doc, ch, wid, eid = scene(tmp_path, flat_wall(lambda u, h: (u > 2) & (u < 3)))
    r = areas.face_area(ch, wid, eid)
    assert r["gross"] == pytest.approx(15.0, abs=0.06) and "non hanno modello" in r["warnings"][0]
    stones.set_region(ch, wid, eid, rect(0, 0, 6, 3).difference(rect(4, 1, 5, 2)))
    areas.add_opening(ch, wid, eid, rect(4, 1, 5, 2.5), "La stessa, più alta")
    r = areas.face_area(ch, wid, eid)
    assert [o["source"] for o in r["openings"]] == ["hole", "drawn"]
    assert r["gross"] == pytest.approx(18.0) and r["net"] == pytest.approx(18.0 - 1.5)


def test_openings_of_the_architecture_plugin(tmp_path):
    """Read from the project without that plugin: on their wall only, with the width at the face, the arch above."""
    _doc, ch, wid, eid = scene(tmp_path, joined(flat_wall(), behind(*flat_wall(), 0.5)))  # both faces of it
    o = np.floor(S.WORLD)
    # a round arch of radius 0.5 m on a door 1 m wide: its void in its own frame (x along the wall, y up)
    placement = np.eye(4)
    placement[:3, 0], placement[:3, 1], placement[:3, 2] = [1, 0, 0], [0, 0, 1], [0, -1, 0]
    placement[:3, 3] = S.WORLD + [2.5, 0.5, 1.8] - o
    void = {"outline": {"points": [[0.5, 0], [0, 0.5], [-0.5, 0], [-0.5, -0.001], [0.5, -0.001]],
                        "segments": [["A", 0, 1, 2], ["L", 2, 3], ["L", 3, 4], ["L", 4, 0]]},
            "placement": placement.tolist(), "depth": 0.5}
    architecture(ch, ("Finestra", 0.5, 1.0, 1.3, 2.0, {}), ("Porta", 2.0, 0.0, 3.0, 1.8, {"void": void}),
                 ("Altro muro", 4.0, 1.0, 5.0, 2.0, {"y": 3.0}))
    r = areas.face_area(ch, wid, eid)
    assert [x["name"] for x in r["openings"]] == ["Finestra", "Porta"]
    arch = np.pi * 0.25 / 2
    assert [x["subtracted"] for x in r["openings"]] == pytest.approx([0.8, 1.8 + arch], abs=1e-4)
    assert r["net"] == pytest.approx(18.0 - 2.6 - arch, abs=0.02)
    areas.add_opening(ch, wid, eid, rect(0.5, 1.0, 1.3, 2.0), "La finestra, disegnata")  # both: counted once
    assert areas.face_area(ch, wid, eid)["net"] == pytest.approx(r["net"], abs=1e-6)
    # seen from inside, the same opening has the width of the inner face
    back = faces.plane_face(ch, wid, (X0, Y0 + 0.5), (X0 + L, Y0 + 0.5), side=(X0 + 3, Y0 + 5), resolution=0.05,
                            front=0.1, back=0.6)
    inner = areas.face_area(ch, wid, back["id"])["openings"][0]
    assert inner["name"] == "Finestra" and inner["subtracted"] == pytest.approx(1.0, abs=1e-4)
    # its solid waits for a rebuild: subtracted, and said
    ch.meta["architecture"]["elements"][0]["stale"] = True
    assert "da ricostruire" in next(x for x in areas.face_area(ch, wid, eid)["openings"]
                                    if x["name"] == "Finestra")["note"]
    # another stretch of the wall that ends where the door begins: the door is not one of its openings
    side = faces.plane_face(ch, wid, (X0, Y0), (X0 + 2.0, Y0), side=(X0 + 3, Y0 - 5), resolution=0.05)
    assert [x["name"] for x in areas.face_area(ch, wid, side["id"])["openings"]] == ["Finestra"]
    # made before the chunk moved: its place is not known any more, never a silent omission
    ch.meta["architecture"]["frame"]["transform"][0][3] += 1.0
    r = areas.face_area(ch, wid, eid)
    assert [x["source"] for x in r["openings"]] == ["drawn"]
    assert "non sottratte" in r["warnings"][0] and "Porta" in r["warnings"][0]


def test_a_round_tower_unrolled(tmp_path):
    """The gross area is the development of the cylinder; an opening on the seam is subtracted once."""
    def tube(s, q):
        return S.WORLD + np.column_stack([3 * np.cos(s * 2 * np.pi), 3 * np.sin(s * 2 * np.pi), 4 * q])

    v, f = S._grid(tube, 1441, 9)
    _doc, ch = S.project(tmp_path, (v, f))
    w = walls.new_wall(ch, "Torre", "tower")
    e = faces.cylinder_face(ch, w["id"], height=Z0 + 2.0, resolution=0.03)
    r = areas.face_area(ch, w["id"], e["id"])
    assert r["gross"] == pytest.approx(2 * np.pi * 3.0 * 4.0, rel=0.004)  # half a cell in height at most
    o = np.floor(S.WORLD)
    for sign in (-1, 1):  # at the two ends of the diameter along x: the seam is on one of them
        x = X0 + sign * 3.0 - o[0]
        lines = {"left": [[x, Y0 - 0.5 - o[1]], [1, 0]], "right": [[x, Y0 + 0.5 - o[1]], [1, 0]],
                 "outer": [[x, Y0 - o[1]], [0, 1]], "inner": [[x - sign * 0.6, Y0 - o[1]], [0, 1]]}
        ch.meta["architecture"] = {"origin": o.tolist(), "elements": [
            {"id": "f", "name": "Finestra", "kind": "opening",
             "geometry": {"lines": lines, "bottom": Z0 + 1 - o[2], "top": Z0 + 2 - o[2], "void": None}}]}
        got = areas.face_area(ch, w["id"], e["id"])["openings"]
        # at the seam the face ends at the last vertices of the mesh: up to one of its edges (1.3 cm) and a cell short
        assert len(got) == 1 and got[0]["subtracted"] == pytest.approx(2 * 3.0 * np.arcsin(0.5 / 3.0), abs=0.04)
        assert got[0]["area"] == pytest.approx(1.0, abs=0.01)  # its chord, the void as measured


def test_no_scale_and_an_old_elevation_are_refused(tmp_path):
    _doc, ch, wid, eid = scene(tmp_path)
    ch.crs, ch.meta["metric"], moved = "LOCAL", False, np.array(ch.transform)
    with pytest.raises(walls.NotReady, match="ricostruisci il prospetto"):  # scaled by its transform, then moved
        ch.transform = np.array(ch.transform) @ np.diag([2.0, 2.0, 2.0, 1.0])
        areas.face_area(ch, wid, eid)
    ch.transform = np.eye(4)
    with pytest.raises(walls.NotReady, match="non ha una scala"):
        areas.face_area(ch, wid, eid)
    ch.transform = moved
    assert areas.face_area(ch, wid, eid)["gross"] == pytest.approx(18.0, abs=0.02)


def rebuilt(ch, eid):
    """The elevation built again where it is, as the program's *Ricostruisci* does: same id, frame and part."""
    from pyarchinit_photogrammetry.engine import elevation as E

    items = ch.meta["elevations"]
    i = next(i for i, e in enumerate(items) if e["id"] == eid)
    old = items[i]
    new = E.build_elevation(ch, E.frame_from_dict(old["frame"]), old["resolution"], old["name"], tuple(old["depth"]),
                            bounds=tuple(old["bounds"]))
    items.remove(new)
    new["id"] = eid
    items[i] = new


def shifted(ch, by):
    m = np.eye(4)
    m[:3, 3] = by
    ch.transform = m @ np.asarray(ch.transform)


def window_cut(u, h):
    return (u > 1) & (u < 2) & (h > 1) & (h < 2)


def test_drawings_follow_a_chunk_that_moved(tmp_path):
    """A window drawn, then the chunk moved half a metre along the wall and 20 cm up and the elevation built again on
    the same frame with the same id: the window is subtracted where the void is now, the area drawn moves with it."""
    _doc, ch, wid, eid = scene(tmp_path, flat_wall(window_cut))
    areas.add_opening(ch, wid, eid, rect(1, 1, 2, 2), "Finestra")
    stones.set_region(ch, wid, eid, rect(0.5, 0.5, 4, 2.5))
    shifted(ch, [0.5, 0.0, 0.2])
    with pytest.raises(walls.NotReady, match="ricostruisci"):
        areas.face_area(ch, wid, eid)
    rebuilt(ch, eid)
    entry = walls.elevation(ch, eid)
    now, why, _note = areas.opening_now(ch, entry, areas.drawn_openings(ch, wid, eid)[0])
    assert why is None and now.symmetric_difference(rect(1.5, 1.2, 2.5, 2.2)).area < 1e-6
    assert stones.drawn_region(ch, wid, eid).symmetric_difference(rect(1.0, 0.7, 4.5, 2.7)).area < 1e-6
    r = areas.face_area(ch, wid, eid)
    assert r["subtracted"] == pytest.approx(1.0, abs=1e-6) and r["gross"] == pytest.approx(7.0, abs=1e-6)
    # the optimisation that moves the internal frame and leaves the world where it is tells it to every stamp
    from pyarchinit_photogrammetry.core import stamps

    old = np.array(ch.transform)
    ch.transform = old @ np.diag([2.0, 2.0, 2.0, 1.0])
    stamps.rebase(ch, old, ch.transform)
    areas.add_opening(ch, wid, eid, rect(3, 1, 3.5, 1.5), "Nuova")
    assert areas.opening_now(ch, entry, areas.drawn_openings(ch, wid, eid)[1])[0].equals(rect(3, 1, 3.5, 1.5))


def test_drawings_follow_an_orientation(tmp_path):
    """``orient.apply`` moves the elevation with the chunk and stamps it again: the same place of the wall."""
    from pyarchinit_photogrammetry.engine import orient

    _doc, ch, wid, eid = scene(tmp_path, flat_wall(window_cut))
    ch.crs = "LOCAL"
    for e in ch.meta["elevations"]:
        e["crs"] = "LOCAL"
    areas.add_opening(ch, wid, eid, rect(1, 1, 2, 2), "Finestra")
    turn = np.radians(25.0)
    m = np.eye(4)
    m[:2, :2] = [[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]]
    m[:3, 3] = [10.0, -4.0, 1.7]
    orient.apply(ch, m)
    entry = walls.elevation(ch, eid)
    now, why, _note = areas.opening_now(ch, entry, areas.drawn_openings(ch, wid, eid)[0])
    world = np.array([[X0 + 1, Y0, Z0 + 1], [X0 + 2, Y0, Z0 + 2]]) @ m[:3, :3].T + m[:3, 3]
    from pyarchinit_photogrammetry.engine.elevation import frame_from_dict

    a, b = frame_from_dict(entry["frame"]).coords(world)[:, :2]
    assert why is None and now.symmetric_difference(box(*a, *b)).area < 1e-6
    assert areas.face_area(ch, wid, eid)["subtracted"] == pytest.approx(1.0, abs=1e-6)


def test_drawings_follow_any_turn(tmp_path):
    """Rings with many corners and a hole, at a hundred angles: closed exactly after the motion, the same area."""
    from ppg_masonry import anchor

    from pyarchinit_photogrammetry.engine import orient
    from pyarchinit_photogrammetry.engine.elevation import frame_from_dict

    _doc, ch, _wid, eid = scene(tmp_path)
    entry = walls.elevation(ch, eid)
    kept, made = np.array(ch.transform), anchor.make(ch, entry)
    shapes = [rect(1, 1, 2, 2), rect(0.3, 0.2, 5, 2.7).difference(rect(1, 1, 2, 2)),
              rect(3, 1, 3.4, 1.4).centroid.buffer(0.7)]
    for angle in np.linspace(0.0, 360.0, 101):
        turn = np.radians(angle)
        m = np.eye(4)
        m[:2, :2] = [[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]]
        m[:3, 3] = S.WORLD - m[:3, :3] @ S.WORLD + [1.234, -0.567, 0.891]
        frame, _c, _h = orient._moved_frame(frame_from_dict(entry["frame"]), m, 1.0, m[:3, :3], True)
        ch.transform = m @ kept
        now = {**entry, "frame": frame.to_dict()}
        for g in shapes:
            out = anchor.place(ch, now, g, made)
            assert out.is_valid and out.area == pytest.approx(g.area, abs=1e-6), angle


def test_openings_without_a_place_are_used_as_drawn(tmp_path):
    """Those kept by the first version of the net area have no anchor: subtracted, and said."""
    _doc, ch, wid, eid = scene(tmp_path)
    areas.add_opening(ch, wid, eid, rect(1, 1, 2, 2), "Finestra")
    areas.drawn_openings(ch, wid, eid)[0].pop("anchor")
    r = areas.face_area(ch, wid, eid)
    assert r["subtracted"] == pytest.approx(1.0) and "versione precedente" in r["openings"][0]["note"]


def relief_wall(y_of_u):
    """An upright wall whose surface is ``y_of_u(u)`` behind the plane of the tests."""
    def f(s, q):
        u = s * L
        return S.WORLD + np.column_stack([u, y_of_u(u), q * H])

    return S._grid(f, 1201, 31)


def pilasters(u):
    return np.where((u % 2.0 < 0.9), 0.0, 0.35)  # 90 cm wide every 2 m, 35 cm in front of the wall


def step(u):
    return np.where(u < 4.0, 0.0, 0.38)


def bow(u):
    return 0.9 * (2 * u / L - 1) ** 2  # sagitta 0.9 m: the ends far behind the middle


@pytest.mark.parametrize("shape, windows", [(pilasters, (1.1, 3.2, 5.1)), (step, (1.0, 4.1, 5.0)),
                                            (bow, (0.1, 0.9, 2.7, 4.4, 5.2))])
def test_openings_of_an_uneven_wall_are_its_own(tmp_path, shape, windows):
    """Windows between pilasters, beyond a step, at the ends of a bow: on the surface around them, far from the plane
    fitted to the face; all subtracted, drawn or measured."""
    _doc, ch = S.project(tmp_path, relief_wall(shape))
    w = walls.new_wall(ch, "Muro nord")
    e = faces.plane_face(ch, w["id"], (X0, Y0), (X0 + L, Y0), side=(X0 + 3, Y0 - 5), resolution=RES, back=1.5)
    size = 0.6
    architecture(ch, *((f"F{i}", u, 1.0, u + size, 2.0, {"y": float(shape(np.array([u + size / 2]))[0])})
                       for i, u in enumerate(windows)))
    r = areas.face_area(ch, w["id"], e["id"])
    assert [o["subtracted"] for o in r["openings"]] == pytest.approx([size] * len(windows), abs=1e-3), r["openings"]
    ch.meta.pop("architecture")
    for u in windows:
        areas.add_opening(ch, w["id"], e["id"], rect(u, 1.0, u + size, 2.0))
    assert areas.face_area(ch, w["id"], e["id"])["subtracted"] == pytest.approx(size * len(windows), abs=1e-3)


@pytest.mark.parametrize("far", [0.9, 1.0, 3.0])
def test_a_door_of_a_wall_behind_is_left_out(tmp_path, far):
    _doc, ch = S.project(tmp_path, joined(flat_wall(), behind(*flat_wall(), far)))
    w = walls.new_wall(ch, "Muro nord")
    e = faces.plane_face(ch, w["id"], (X0, Y0), (X0 + L, Y0), side=(X0 + 3, Y0 - 5), resolution=RES, back=4.0)
    architecture(ch, ("Porta", 4.0, 0.0, 5.0, 2.0, {"y": far}))
    r = areas.face_area(ch, w["id"], e["id"])
    assert r["subtracted"] == 0 and "di un altro muro" in r["openings"][0]["note"]


def test_drawings_that_cannot_be_placed_are_said(tmp_path):
    """A chunk scaled or aligned again: nothing is subtracted from a wrong place in silence."""
    _doc, ch, wid, eid = scene(tmp_path, flat_wall(window_cut))
    areas.add_opening(ch, wid, eid, rect(1, 1, 2, 2), "Finestra")
    kept = np.array(ch.transform)
    for change in ("scale", "aligned again"):
        ch.transform = np.array(kept)
        ch.cameras[:] = []
        rec = areas.drawn_openings(ch, wid, eid)[0]
        if change == "scale":
            centre = np.eye(4)
            centre[:3, 3] = S.WORLD
            ch.transform = centre @ np.diag([1.02, 1.02, 1.02, 1]) @ np.linalg.inv(centre) @ kept
        else:  # the photos have other places in the same internal frame: a new alignment
            rec["anchor"]["cameras"] = {"1": [0.0, 0.0, 0.0]}
            _camera(ch, "1", [3.0, 0.0, 0.0])
        for e in ch.meta["elevations"]:
            e["built_in"] = np.asarray(ch.transform).tolist()
        r = areas.face_area(ch, wid, eid)
        assert r["subtracted"] == 0 and r["openings"][0]["name"] == "Finestra", change
        assert "ridisegnala" in r["openings"][0]["note"], change
    # moved away from the plane of the face: drawn on it, it stays its opening, with a note
    ch.transform = np.array(kept)
    ch.cameras[:] = []
    areas.drawn_openings(ch, wid, eid)[0]["anchor"]["cameras"] = {}
    shifted(ch, [0.0, -5.0, 0.0])
    walls.elevation(ch, eid)["built_in"] = np.asarray(ch.transform).tolist()
    r = areas.face_area(ch, wid, eid)
    assert r["subtracted"] == pytest.approx(1.0) and "5,0 m" in r["openings"][0]["note"]
    # the wall's area drawn is what everything is measured on: refused until it is drawn again
    ch.transform = np.array(kept)
    ch.cameras[:] = []
    stones.set_region(ch, wid, eid, rect(0, 0, 3, 3))
    shifted(ch, [0.0, -5.0, 0.0])
    walls.elevation(ch, eid)["built_in"] = np.asarray(ch.transform).tolist()
    with pytest.raises(walls.NotReady, match="Area del muro"):
        areas.face_area(ch, wid, eid)
    stones.set_region(ch, wid, eid, rect(0, 0, 3, 3))
    assert areas.face_area(ch, wid, eid)["gross"] == pytest.approx(9.0)


def _camera(ch, label, centre):
    """An aligned photo of ``ch`` with its centre there (internal coordinates), as far as the anchor reads it."""
    from types import SimpleNamespace

    pose = np.eye(4)
    pose[:3, 3] = centre
    ch.cameras.append(SimpleNamespace(key=label, label=label, enabled=True, aligned=True, transform=pose))


def test_an_area_drawn_before_the_place_was_kept_is_said(tmp_path):
    """The areas drawn with the plugin up to 0.3.1 have no place of their own: used, and said."""
    _doc, ch, wid, eid = scene(tmp_path)
    stones.set_region(ch, wid, eid, rect(0, 0, 3, 3))
    assert not areas.face_area(ch, wid, eid)["warnings"]
    ch.meta["masonry"]["walls"][0]["results"][eid]["stones"].pop("region_anchor")
    r = areas.face_area(ch, wid, eid)
    assert r["gross"] == pytest.approx(9.0) and "versione precedente" in r["warnings"][0]


def behind(v, f, metres, dz=0.0):
    return v + [0.0, metres, dz], f


def joined(*meshes):
    verts, tris, n = [], [], 0
    for v, f in meshes:
        verts.append(v)
        tris.append(f + n)
        n += len(v)
    return np.vstack(verts), np.vstack(tris)


@pytest.mark.parametrize("lean", [False, True])
def test_an_opening_of_another_wall_is_not_subtracted(tmp_path, lean):
    """A deep band (4 m) sees a parallel wall 3 m behind: its door is not of this face, and that is said; the window
    of this face is, also on a wall that leans 2 degrees."""
    front = S.wall(lean=lean, bulge=lean)
    _doc, ch = S.project(tmp_path, joined(front, behind(*flat_wall(), 3.0)))
    w = walls.new_wall(ch, "Muro nord")
    e = faces.plane_face(ch, w["id"], (X0, Y0), (X0 + L, Y0), side=(X0 + 3, Y0 - 5), resolution=RES, back=4.0)
    y = -2.0 * np.tan(np.radians(S.LEAN_DEG)) if lean else 0.0
    architecture(ch, ("Finestra", 0.5, 1.0, 1.5, 2.0, {"y": y}), ("Porta", 4.0, 0.0, 5.0, 2.0, {"y": 3.0}))
    r = areas.face_area(ch, w["id"], e["id"])
    window, door = r["openings"]
    assert window["subtracted"] == pytest.approx(1.0, abs=0.01)
    assert door["name"] == "Porta" and door["subtracted"] == 0 and door["area"] == pytest.approx(2.0, abs=0.01)
    assert "3,0" in door["note"] and "dietro" in door["note"] and "non sottratta" in door["note"]


def test_the_ground_and_the_wall_behind_are_said(tmp_path):
    """The front wall ruined at 2 m, a wall behind it 3 m high seen above: with no area drawn 6 m2 of the 18 are not
    of this wall, and the row of the face says so in the table and in the CSV; an area drawn needs no such note."""
    low = flat_wall(lambda u, h: h > 2.0)
    _doc, ch = S.project(tmp_path, joined(low, behind(*flat_wall(), 1.5)))
    w = walls.new_wall(ch, "Muro nord")
    e = faces.plane_face(ch, w["id"], (X0, Y0), (X0 + L, Y0), side=(X0 + 3, Y0 - 5), resolution=RES, back=2.0)
    result = areas.wall_area(ch, w["id"])
    assert result["gross"] == pytest.approx(18.0, abs=0.05)
    note = areas.table_rows(result)[0]["note"]
    assert "terreno" in note and "Area del muro" in note and "6,0 m²" in note
    out = areas.write_csv(tmp_path / "a.csv", result)
    assert next(csv.DictReader(out.open(encoding="utf-8")))["nota"] == note
    stones.set_region(ch, w["id"], e["id"], rect(0, 0, 6, 2))
    result = areas.wall_area(ch, w["id"])
    assert result["gross"] == pytest.approx(12.0) and "terreno" not in areas.table_rows(result)[0]["note"]


def test_faces_that_overlap_are_said(tmp_path):
    """The same side built twice, the second half a metre further along: the sum is not changed, the faces are named
    with how much they share; the two sides of a wall and two stretches end to end share nothing."""
    _doc, ch, wid, eid = scene(tmp_path, joined(flat_wall(), behind(*flat_wall(), 0.4)))

    def face(name, u0, u1, y=0.0, side=-5.0):
        return faces.plane_face(ch, wid, (X0 + u0, Y0 + y), (X0 + u1, Y0 + y), side=(X0 + 3, Y0 + side),
                                resolution=RES, name=name, front=0.1, back=0.1)

    face("Retro", 0.0, L, y=0.4, side=5.0)
    assert not areas.wall_area(ch, wid)["warnings"]
    face("Doppia", 4.0, L)
    r = areas.wall_area(ch, wid)
    assert r["gross"] == pytest.approx(18 + 18 + 6, abs=0.1)
    assert len(r["warnings"]) == 1 and all(x in r["warnings"][0] for x in ("Faccia sud", "Doppia", "6,0 m²"))
    assert r["warnings"][0] in areas.table_rows(r)[-1]["note"] and r["warnings"][0] in areas.area_text(r)
    walls.remove_face(ch, wid, eid)
    face("Accanto", 0.0, 4.0)
    assert not areas.wall_area(ch, wid)["warnings"]


def test_the_table_and_the_command_line(tmp_path, monkeypatch):
    from test_plugin import _plugin_folder
    from typer.testing import CliRunner

    import pyarchinit_photogrammetry as ppg
    from pyarchinit_photogrammetry.cli import app

    doc, ch, wid, eid = scene(tmp_path)
    faces.plane_face(ch, wid, (X0, Y0), (X0 + 2.0, Y0), side=(X0 + 3, Y0 - 5), resolution=RES, name="Tratto")
    doc.save()
    monkeypatch.setenv("PPG_PLUGINS_DIR", str(_plugin_folder(tmp_path)))
    out = tmp_path / "t" / "superfici.csv"

    def run(*args):
        return CliRunner().invoke(app, ["plugin", "masonry", "area", str(doc.path), "Muro nord", *args])

    r = run("Faccia sud", "--opening", rect(4, 1, 5, 2).wkt, "--name", "Finestra")
    assert r.exit_code == 0 and "Finestra" in r.output and "1,000 m²" in r.output, r.output
    before = doc.path.read_bytes()
    r = run("--out", str(out))
    assert r.exit_code == 0 and "Totale delle facce" in r.output, r.output
    assert doc.path.read_bytes() == before  # only measured: the project is not written
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert [x["riga"] for x in rows] == ["lorda", "apertura", "netta", "lorda", "netta", "totale_lorda",
                                         "totale_aperture", "totale_netta"]
    value = [float(x["area_m2"]) for x in rows]
    assert value[0] + value[1] == pytest.approx(value[2], abs=2e-4) and value[1] == -1.0
    assert value[5] == pytest.approx(24.0, abs=0.05) and value[7] == pytest.approx(23.0, abs=0.05)
    r = run("Faccia sud", "--json")
    assert json.loads(r.output)["subtracted"] == pytest.approx(1.0)
    r = run("Faccia sud", "--remove-opening", "Finestra")
    assert r.exit_code == 0 and "0 aperture" in r.output
    kept = ppg.Document.open(doc.path).chunk
    assert areas.drawn_openings(kept, wid, eid) == []
    assert run("Faccia sud", "--remove-opening", "Finestra").exit_code != 0


def test_the_pane(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QFileDialog
    from ppg_masonry import MasonryPlugin
    from ppg_masonry.pane import AreasDialog

    from pyarchinit_photogrammetry.gui import main_window as mw
    from pyarchinit_photogrammetry.plugins import Context

    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "settings"))
    app = QApplication.instance() or QApplication([])
    doc, ch, wid, eid = scene(tmp_path)
    doc.save()
    before = doc.path.read_bytes()
    w = mw.MainWindow(doc, autoconnect=False, check_updates=False)
    w.runner.show_dialog = False
    plugin = MasonryPlugin()
    try:
        plugin.activate(Context("masonry", tmp_path / "plugin", window=w))
        said, shown = [], []
        errors = []  # a failed task is said here, never in a modal box
        monkeypatch.setattr(w, "_error", lambda summary, details="", logged=True: errors.append(summary + details))
        monkeypatch.setattr(plugin, "_message", lambda kind, text: said.append(text))
        monkeypatch.setattr(plugin.context, "request_polygon",
                            lambda done, hint="": done(np.asarray(rect(1, 1, 2, 2).exterior.coords)[:-1]))
        monkeypatch.setattr(plugin, "_ask", lambda *a, **k: {"name": "Porta"})
        plugin._requested("draw_opening")
        assert [o["name"] for o in areas.drawn_openings(ch, wid, eid)] == ["Porta"] and w.isWindowModified()
        assert "Porta" in plugin.pane.summary.toPlainText()

        target = tmp_path / "superfici.csv"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))

        def use(dialog):
            shown.append([[dialog.table.item(i, j).text() for j in range(dialog.table.columnCount())]
                          for i in range(dialog.table.rowCount())])
            dialog.b_csv.click()
            assert not dialog.b_remove.isEnabled()
            dialog.table.selectRow(1)
            assert dialog.b_remove.isEnabled()
            dialog.b_remove.click()
            shown.append(dialog.table.rowCount())

        monkeypatch.setattr(AreasDialog, "exec", use)
        plugin._requested("net_area")
        w.runner.wait()
        app.processEvents()
        assert not errors, errors[0]
        rows, after = shown
        assert [r[1] for r in rows] == ["Superficie lorda", "Porta", "Superficie netta"] and after == 2
        assert rows[1][3] == "-1,000" and target.exists() and str(target) in said[-1]
        assert areas.drawn_openings(ch, wid, eid) == []
        assert doc.path.read_bytes() == before
        plugin.deactivate()
        plugin.context.release()
    finally:
        w.setWindowModified(False)
        w.close()

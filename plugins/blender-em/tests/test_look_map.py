"""Where the masonry lies on a shape (:mod:`look_map`, which runs in Blender): metres, level courses, round the corners."""
from __future__ import annotations

import math

import numpy as np
import pytest

from ppg_blender_em import look_map
from ppg_blender_em.look_map import Shape


def shape(co, faces, turn=0.0, at=(0, 0, 0)) -> Shape:
    a = math.radians(turn)
    rot = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    return Shape(np.asarray(co, float) @ rot.T + at, np.concatenate([np.asarray(f) for f in faces]), [len(f) for f in faces])


def prism(ring, height, top=1.0):
    """A ring (N, 2), counterclockwise, ``height`` high; ``top``: how large the ring is up there (a batter)."""
    ring = np.asarray(ring, float)
    n, middle = len(ring), ring.mean(0)
    co = np.vstack([np.column_stack([ring, np.zeros(n)]), np.column_stack([middle + (ring - middle) * top, np.full(n, height)])])
    return co, [[k, (k + 1) % n, n + (k + 1) % n, n + k] for k in range(n)] + [list(range(n))[::-1], list(range(n, 2 * n))]


def stretch(s: Shape, uv, faces) -> np.ndarray:
    """How long each side of the ``faces`` is in the picture, for a metre on the shape."""
    corner = np.isin(s.face, faces)
    true = np.linalg.norm(s.p[s.after] - s.p, axis=1)[corner]
    return (np.linalg.norm(uv[s.after] - uv, axis=1)[corner] / true)[true > 1e-6]


BOX = [(0, 0), (5, 0), (5, .6), (0, .6)]


@pytest.mark.parametrize("turn", [0, 37, 90, 211])
def test_a_wall_is_in_metres_and_its_courses_level(turn):
    s = shape(*prism(BOX, 3), turn, (300, 4000, 12))
    uv, _, strips = look_map.unroll(s)
    assert np.allclose(stretch(s, uv, range(6)), 1, atol=1e-6)  # the sides, the top and the underside: none is stretched
    sides = np.isin(s.face, range(4))
    assert np.allclose(uv[sides, 1], s.p[sides, 2])
    assert len(strips[0]) == 4


def test_the_courses_go_round_the_corners_without_a_break():
    """Only one corner of the four is a cut: at the others the two faces say the same."""
    s = shape(*prism(BOX, 3), 37)
    uv, _, _ = look_map.unroll(s)
    sides = np.flatnonzero(np.isin(s.face, range(4)) & (s.p[:, 2] < 1e-6))
    broken = [p for p in {*s.at[sides]} if np.ptp(uv[sides[s.at[sides] == p], 0]) > 1e-6]
    assert len(broken) == 1
    assert np.ptp(uv[sides, 0]) == pytest.approx(2 * (5 + .6))


def test_seen_from_before_it_the_picture_is_not_mirrored():
    s = shape(*prism(BOX, 3))
    uv, _, _ = look_map.unroll(s)
    front = np.flatnonzero(s.face == 0)  # towards the south: its right is the east
    assert np.polyfit(s.p[front, 0], uv[front, 0], 1)[0] == pytest.approx(1)


@pytest.mark.parametrize("top", [1.0, 0.85])
def test_an_oval_tower_has_its_true_perimeter(top):
    t = np.linspace(0, 2 * math.pi, 96, endpoint=False)
    ring = np.column_stack([5 * np.cos(t), 3 * np.sin(t)])
    s = shape(*prism(ring, 4, top), 20)
    uv, seam, strips = look_map.unroll(s)
    around = np.linalg.norm(np.roll(ring, -1, 0) - ring, axis=1).sum()
    assert len(strips[0]) == 96 and np.allclose(seam[np.isin(s.face, range(96)), 1], around, rtol=0.1 if top < 1 else 1e-3)
    low = np.isin(s.face, range(96)) & (s.p[:, 2] < 1e-6)
    level = np.isin(s.face, range(96)) & (s.after != 0) & (np.abs(s.p[s.after, 2] - s.p[:, 2]) < 1e-9)
    true, drawn = np.linalg.norm(s.p[s.after] - s.p, axis=1)[level & low], np.abs(uv[s.after, 0] - uv[:, 0])[level & low]
    assert drawn.sum() == pytest.approx(true.sum(), rel=0.1 if top < 1 else 0.02)
    assert np.allclose(uv[low, 1], 0)


def leaning(a, b, height=10.0, batter=0.1, rings=10, first=0.0, last=360.0, n=96, inside=False):
    """A tower ``a`` x ``b`` (the half axes at the foot) or a part of it, every course set back by ``batter`` as much as it rises."""
    closed = last - first >= 360
    t = np.radians(np.linspace(first, last, n, endpoint=not closed))
    ring = np.column_stack([a * np.cos(t), b * np.sin(t)])
    out = np.column_stack([b * np.cos(t), a * np.sin(t)])
    out /= np.linalg.norm(out, axis=1)[:, None]
    m = len(t)
    co = np.vstack([np.column_stack([ring - out * batter * z, np.full(m, z)]) for z in np.linspace(0, height, rings + 1)])
    faces = np.array([[r * m + k, r * m + (k + 1) % m, (r + 1) * m + (k + 1) % m, (r + 1) * m + k] for r in range(rings) for k in range(m if closed else m - 1)])
    return co, faces[:, ::-1] if inside else faces


def widths(s, uv) -> dict:
    """By height: how wide on the shape is what is a metre wide in the tile, the least and the most round that level, with the taper
    (:attr:`Shape.wide`) taken out."""
    way = s.p[s.after] - s.p
    level = np.abs(way[:, 2]) < 1e-9
    true, drawn = np.linalg.norm(way, axis=1), np.abs(uv[s.after, 0] - uv[:, 0])
    out = {}
    for z in np.unique(np.round(s.p[level, 2], 6)):
        here = level & (np.abs(s.p[:, 2] - z) < 1e-6)
        wide = s.wide[s.face[here]]
        ratio = true[here] / drawn[here] / (wide[:, 0] + wide[:, 1] * z)
        out[float(z)] = float(ratio.min()), float(ratio.max())
    return out


@pytest.mark.parametrize("tower", [dict(a=4, b=4), dict(a=5, b=3.7), dict(a=5, b=3.7, rings=1), dict(a=4, b=4, batter=-.05), dict(a=4, b=4, inside=True),
                                   dict(a=4, b=4, first=250, last=390), dict(a=5, b=3.7, first=20, last=200, rings=4), dict(a=4, b=4, batter=0.0)],
                         ids=["round", "oval", "oval in one piece", "wider at the top", "a well", "what is missing", "half an oval", "upright"])
@pytest.mark.parametrize("turn", [0, 33])
def test_a_tower_that_leans_in_has_its_stones_even_at_every_level(tower, turn):
    s = shape(*leaning(**tower), turn, (30, 40, 0))
    uv, seam, strips = look_map.unroll(s)
    assert len(strips) == 1 and np.allclose(uv[:, 1], s.p[:, 2])  # the courses level
    by = widths(s, uv)
    assert all(low > 0.97 and high < 1.03 for low, high in by.values()), by
    lean = tower.get("batter", .1)
    assert np.allclose(s.wide[:, 1], 0) == (lean == 0) and (s.wide[:, 1] <= 1e-9).all() == (lean >= 0)
    closed = "first" not in tower
    assert (seam[:, 1] > 15).all() if closed else (seam[:, 1] == 0).all()
    across = np.abs(uv[s.after, 0] - uv[:, 0])
    assert across.max() < 1.6  # no face runs across the whole tile where the ring closes


def test_the_taper_goes_with_the_place_in_the_tile():
    """What the material needs to lay a high wall in bands: at every corner how much wider the stones are than in the map."""
    look = {"kind": "masonry", "width_m": 6.0, "height_m": 4.0, "course_m": .25, "joint_m": .1, "level_m": .07}
    s = shape(*leaning(5, 3.7))
    at, _, wide = look_map.laid(s, look, 3)
    true = s.wide[s.face, 0] + s.wide[s.face, 1] * s.p[:, 2]
    assert np.allclose(1 + wide[:, 0] + wide[:, 1] * at[:, 1], true) and np.ptp(true[s.normal[s.face, 2] < .2]) > .2
    _, _, wide = look_map.laid(shape(*prism(BOX, 3)), look, 3)
    assert np.allclose(wide, 0)


def test_a_tower_with_a_door_and_a_broken_top():
    co, faces = leaning(5, 3.7, rings=20)
    c = co[faces].mean(1)
    side = np.degrees(np.arctan2(c[:, 1], c[:, 0]))
    keep = ~((np.abs(side - 40) < 12) & (c[:, 2] < 2.2)) & (c[:, 2] < 7 + 2 * np.sin(np.radians(3 * side)))
    s = shape(co, faces[keep])
    uv, _, strips = look_map.unroll(s)
    by = widths(s, uv)
    assert len(strips) == 1 and all(low > 0.95 and high < 1.05 for low, high in by.values()), by


def test_a_square_tower_keeps_its_faces_as_they_are():
    """Its sides are flat: there a metre is a metre, and the corners cut the stones."""
    s = shape(*prism([(0, 0), (6, 0), (6, 6), (0, 6)], 10, .7), 20)
    uv, _, _ = look_map.unroll(s)
    sides = np.isin(s.face, range(4))
    flat = np.abs((s.p[s.after] - s.p)[:, 2]) < 1e-9
    drawn, true = np.abs(uv[s.after, 0] - uv[:, 0]), np.linalg.norm(s.p[s.after] - s.p, axis=1)
    assert np.allclose(drawn[sides & flat], true[sides & flat], atol=.11) and np.allclose(s.wide, (1, 0))


def test_the_top_lies_along_the_wall():
    s = shape(*prism(BOX, 3), 37)
    uv, _, _ = look_map.unroll(s)
    top = np.flatnonzero(s.face == 5)
    assert np.ptp(uv[top, 0]) == pytest.approx(5) and np.ptp(uv[top, 1]) == pytest.approx(.6)


def arch(inner=1.0, outer=1.4, deep=.6, n=24):
    t = np.linspace(0, math.pi, n + 1)
    c = np.column_stack([np.cos(t), np.sin(t)])
    co = np.vstack([np.column_stack([r * c[:, 0], np.full(n + 1, y), r * c[:, 1]]) for y in (0, deep) for r in (inner, outer)])
    a, b, d, e = (np.arange(n) + k * (n + 1) for k in range(4))
    faces = [f for i in range(n) for f in ([b[i], a[i], a[i] + 1, b[i] + 1], [d[i], e[i], e[i] + 1, d[i] + 1], [a[i], d[i], d[i] + 1, a[i] + 1],
                                          [e[i], b[i], b[i] + 1, e[i] + 1])]
    return co, faces + [[a[0], b[0], e[0], d[0]], [n, 2 * n + 2 + n, 3 * n + 3 + n, n + 1 + n]]


def test_the_stones_of_an_arch_point_to_its_centre():
    s = shape(*arch(), 30)
    uv, seam, _ = look_map.unroll(s)
    course = .25
    done = look_map.arches(s, uv, seam, course)
    fronts = done & (np.abs(s.normal[:, 2]) < 1e-6)
    corner = np.isin(s.face, np.flatnonzero(fronts)) & (s.p[:, 2] > 1e-3)
    assert done.sum() >= 4 * 24
    # each corner of a front: its course is its angle, and along the course it is as far as from the inner edge
    far = np.round(uv[corner, 0], 3)
    assert {*far.tolist()} == {0.0, 0.4}
    up = uv[corner, 1]
    assert np.ptp(up) <= math.pi * 1.2 + 1e-6
    crown = corner.nonzero()[0][np.abs(s.p[corner, 2] - s.p[:, 2].max()) < 1e-6]
    assert np.allclose(uv[crown, 1], course / 2)  # the middle of a stone


def test_a_straight_wall_is_no_arch():
    s = shape(*prism(BOX, 3))
    uv, seam, _ = look_map.unroll(s)
    before = uv.copy()
    assert not look_map.arches(s, uv, seam, .25).any() and (uv == before).all()


def test_normals_are_rounded_over_a_curve_and_never_over_an_edge():
    t = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    s = shape(*prism(np.column_stack([3 * np.cos(t), 3 * np.sin(t)]), 2))
    n = look_map.smoothed(s)
    sides = np.isin(s.face, range(48))
    out = s.p[sides] * (1, 1, 0)
    assert np.allclose(n[sides], out / np.linalg.norm(out, axis=1)[:, None], atol=1e-3)
    assert np.allclose(n[~sides][:, :2], 0)
    box = shape(*prism(BOX, 3))
    assert np.allclose(look_map.smoothed(box), box.normal[box.face])


def test_a_vault_is_followed_along_its_surface():
    """An underside that bends from one wall to the other: one strip, as long as the curve."""
    t = np.linspace(0, math.pi, 25)
    co = np.vstack([np.column_stack([np.full(25, y), -2 * np.cos(t), 2 * np.sin(t)]) for y in (0, 6)])
    s = shape(co, [[k, k + 1, 26 + k, 25 + k] for k in range(24)])
    uv, _, strips = look_map.unroll(s)
    assert np.allclose(stretch(s, uv, range(24)), 1, atol=0.02)


def test_wood_follows_its_length():
    s = shape(*prism([(0, 0), (4, 0), (4, .2), (0, .2)], .15), 25)
    g = look_map.grain(s)
    assert [round(float(x), 3) for x in np.ptp(g, axis=0)][0] == 4.0


def rough(nu=290, nv=204, step=.05, noise=.03):
    """The face of a wall as a survey gives it: 59 160 faces, three centimetres of noise."""
    x, z = np.meshgrid(np.arange(nu + 1) * step, np.arange(nv + 1) * step)
    i = np.arange(x.size).reshape(x.shape)
    faces = np.stack([i[:-1, :-1], i[:-1, 1:], i[1:, 1:], i[1:, :-1]], -1).reshape(-1, 4)
    return np.column_stack([x.ravel(), np.random.default_rng(1).normal(0, noise, x.size), z.ravel()]), faces


def loose(n):
    """Leaves here and there, none touching another."""
    rng = np.random.default_rng(2)
    unit = lambda v: v / np.linalg.norm(v, axis=1)[:, None]  # noqa: E731
    at, a = rng.uniform(0, 6, (n, 3)), unit(rng.normal(size=(n, 3)))
    b = unit(np.cross(a, rng.normal(size=(n, 3))))
    return np.stack([at, at + a * .3, at + a * .3 + b * .05, at + b * .05], 1).reshape(-1, 3), np.arange(4 * n).reshape(-1, 4)


LOOK = {"width_m": 6.0, "height_m": 4.0, "course_m": .25, "joint_m": 0.0, "level_m": 0.0}


@pytest.mark.parametrize("kind", ["masonry", "palm"])
@pytest.mark.parametrize("mesh", [rough(), loose(16_000), loose(look_map.MOST)], ids=["rough", "leaves", "many leaves"])
def test_a_rough_mesh_does_not_stop_blender(mesh, kind):
    import time

    start = time.perf_counter()
    s = shape(*mesh)
    out = look_map.laid(s, {**LOOK, "kind": kind}, 7)
    look_map.smoothed(s)
    assert time.perf_counter() - start < 3
    assert (out is None) == (kind == "masonry")  # stones on thousands of scraps are no wall: seen from three sides instead
    if out is not None:
        assert all(np.isfinite(x).all() for x in out)


def test_the_strips_are_as_before():
    """The same numbers as one strip at a time: each its own stretch of the tile, moved up by whole courses."""
    s = shape(*prism(BOX, 3), 37)
    uv, seam, strips = look_map.unroll(s)
    at, flags, _ = look_map.laid(s, {**LOOK, "kind": "masonry"}, 7)
    rng = np.random.default_rng(7)
    for strip in strips:
        corner = np.isin(s.face, strip)
        right, up = rng.uniform(0, 6), round(rng.uniform(0, 4) / .25) * .25
        assert np.allclose(at[corner, :2], uv[corner] + [right, up]) and np.allclose(flags[corner, :2], seam[corner])


def test_strange_meshes_do_not_raise():
    for co, faces in (([(0, 0, 0)] * 3, [[0, 1, 2]]), ([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [[0, 1, 2]]),
                      ([(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)], [[0, 1, 2, 3], [0, 1, 2, 3], [3, 2, 1, 0]])):
        s = shape(co, faces)
        uv, seam, _ = look_map.unroll(s)
        look_map.arches(s, uv, seam, .25)
        assert np.isfinite(uv).all() and np.isfinite(look_map.smoothed(s)).all() and np.isfinite(look_map.grain(s)).all()

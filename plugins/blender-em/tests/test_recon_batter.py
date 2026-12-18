"""Walls that lean: the solids against their formulas, the height where their faces meet, the batter read from the remains."""
from __future__ import annotations

import math

import numpy as np
import pytest
import shapely
from shapely.affinity import rotate
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry import box as rectangle
from test_recon_shapes import L, disc, solid, triangles

from ppg_blender_em import recon_batter, recon_shapes

TAN = lambda degrees: math.tan(math.radians(degrees))  # noqa: E731


def leans(shape, plane=1e-6) -> list[float]:
    """How much each face that is not level leans: more than zero when it looks up, as that of a wall thinner at the top."""
    v, out = np.asarray(shape[0]), []
    for face in shape[1]:
        a, b, c = (v[k] for k in face[:3])
        normal = np.cross(b - a, c - a)
        normal /= np.linalg.norm(normal)
        assert np.abs((v[face] - a) @ normal).max() < plane
        if abs(normal[2]) < 0.99:
            out.append(math.degrees(math.asin(normal[2])))
    return out


def oval(a, b, n=200, centre=(0, 0), turn=20):
    k = np.radians(np.arange(n) * 360 / n)
    return rotate(Polygon(np.column_stack([np.cos(k) * a, np.sin(k) * b]) + centre), turn, origin=centre)


TOWER = oval(5, 4).difference(oval(3.6, 2.6).difference(shapely.union_all([rectangle(-0.3, -4, 0.3, 4)])))  # an oval ring with a wall across: two rooms


# -- solids ----------------------------------------------------------------------------------------

def test_a_battered_tower_is_a_frustum():
    for low, high, lean in ((0.0, 4.0, 8.0), (1.5, 2.0, 20.0)):
        mesh = solid(recon_shapes.ring((4, 7), 2.0, 3.0, 0, 360, low, high, (lean, 0)))
        top, h = 3 - (high - low) * TAN(lean), high - low
        assert mesh.is_watertight and mesh.volume == pytest.approx(math.pi * h * ((9 + 3 * top + top**2) / 3 - 4), rel=5e-3)
        # the same as the plan of that ring
        plan = disc(3, 72, (4, 7)).difference(disc(2, 72, (4, 7)))
        assert mesh.volume == pytest.approx(solid(recon_shapes.prism(plan, low, high, (lean, 0))).volume, rel=1e-6)


@pytest.mark.parametrize("batter", [(8, 0), (8, 3), (0, 5), (6, -6), (-4, 0)])
@pytest.mark.parametrize("start, end", [(0, 360), (140, 380)])
def test_every_face_of_a_ring_has_the_lean_asked(batter, start, end):
    shape = recon_shapes.ring((4, 7), 2.0, 3.0, start, end, 0.0, 3.0, batter)
    found, n = leans(shape), (end - start) // 5
    assert solid(shape).is_watertight and solid(shape).volume > 0
    ends = 0 if end - start == 360 else 2  # upright: the wall goes on there
    assert sorted(found) == pytest.approx(sorted([batter[0]] * n + [batter[1]] * n + [0] * ends), abs=1e-6)


def test_a_battered_room():
    room, (out, into), h = rectangle(0, 0, 6, 5).difference(rectangle(0.9, 0.9, 5.1, 4.1)), (7, 2), 3.0
    shape = recon_shapes.prism(room, 1.0, 1.0 + h, (out, into))
    area = lambda z: (6 - 2 * z * TAN(out)) * (5 - 2 * z * TAN(out)) - (4.2 + 2 * z * TAN(into)) * (3.2 + 2 * z * TAN(into))  # noqa: E731
    mesh = solid(shape)
    assert mesh.is_watertight and mesh.volume == pytest.approx(h / 6 * (area(0) + 4 * area(h / 2) + area(h)))
    assert sorted(leans(shape)) == pytest.approx([into] * 4 + [out] * 4)


def test_a_battered_oval_with_walls_inside_that_stay_upright():
    h = 4.0
    shape = recon_shapes.prism(TOWER, 0.0, h, (8, 0))
    mesh, outline = solid(shape), Polygon(TOWER.exterior)
    rooms = outline.area - TOWER.area
    steps = [outline.buffer(-z * TAN(8), join_style="mitre", mitre_limit=20).area for z in (0, h / 2, h)]
    assert mesh.is_watertight and mesh.volume == pytest.approx(h * ((steps[0] + 4 * steps[1] + steps[2]) / 6 - rooms), rel=1e-6)
    found = leans(shape)
    assert sum(abs(k) < 1e-6 for k in found) == sum(len(r.coords) - 1 for r in TOWER.interiors) and sum(abs(k - 8) < 1e-6 for k in found) == 200


def test_a_battered_wall_in_two_stretches():
    shape = recon_shapes.prism(MultiPolygon([rectangle(0, 0, 3, 1), rectangle(4, 0, 9, 1)]), 0.0, 2.0, (6, 0))
    mesh = solid(shape)
    area = lambda a, z: (a - 2 * z * TAN(6)) * (1 - 2 * z * TAN(6))  # noqa: E731
    assert mesh.is_watertight and len(mesh.split()) == 2
    assert mesh.volume == pytest.approx(sum(2 / 6 * (area(a, 0) + 4 * area(a, 1) + area(a, 2)) for a in (3, 5)))
    assert leans(shape) == pytest.approx([6] * 8)


def test_a_concave_plan_leans_too():
    shape = recon_shapes.prism(L, 0.0, 2.0, (10, 0))
    d = 2 * TAN(10)
    assert leans(shape) == pytest.approx([10] * 6) and solid(shape).is_watertight
    top = Polygon(np.asarray(shape[0])[6:, :2])
    assert top.area == pytest.approx(4 - Polygon(L).length * d + 4 * d * d)  # five corners out and one in


def test_a_solid_that_starts_higher_goes_on_with_the_lean():
    """The outline is that of the remains at 1 m; the solid stands from 3 to 5 m."""
    v = np.asarray(recon_shapes.prism(rectangle(0, 0, 4, 4), 3.0, 5.0, (10, 0), since=1.0)[0])
    for z, off in ((3, 2 * TAN(10)), (5, 4 * TAN(10))):
        assert v[v[:, 2] == z][:, 0].min() == pytest.approx(off)


# -- where the faces meet --------------------------------------------------------------------------

@pytest.mark.parametrize("plan, rates, height", [
    (rectangle(0, 0, 4, 1), (0.1, 0), 5.0),  # the two long faces
    (rectangle(0, 0, 4, 4).difference(rectangle(1, 1, 3, 3)), (0.1, 0.1), 5.0),  # a wall between two faces
    (rectangle(0, 0, 4, 4).difference(rectangle(1, 1, 3, 3)), (0.0, -0.1), 10.0),  # a room that closes
    (Polygon([(0, 0), (4, 0), (4, 4), (3.2, 4), (3.2, 1), (0.8, 1), (0.8, 4), (0, 4)]), (0.1, 0), 4.0),  # arms thinner than the rest
    (Polygon([(0, 0), (6, 0), (6, 2), (3.1, 2), (3, 1), (2.9, 2), (0, 2)]), (0.1, 0), 1 / (0.1 + 0.1 / math.sin(math.atan(0.1)))),  # the bottom of a narrow notch, faster than its sides
    (MultiPolygon([rectangle(0, 0, 2, 2), rectangle(3, 0, 5, 2)]), (-0.1, 0), 5.0),  # two stretches that spread
    (rectangle(0, 0, 4, 4), (-0.1, 0), math.inf),
])
def test_the_height_where_two_faces_meet(plan, rates, height):
    assert recon_batter.meeting(plan, *rates) == pytest.approx(height)


def test_below_the_meeting_every_plan_is_sound():
    """Plans of any shape: at the height found two faces touch, a little below none does, a little above they cross."""
    rng = np.random.default_rng(5)
    for _ in range(40):
        around = np.sort(rng.uniform(0, 2 * np.pi, 14))
        plan = Polygon(np.column_stack([np.cos(around), np.sin(around)]) * rng.uniform(3, 6, (14, 1)))
        if not plan.contains(hole := rectangle(-0.5, -0.5, 0.6, 0.4)):
            continue
        plan = plan.difference(hole)
        rates = tuple(rng.uniform(-0.2, 0.3, 2))
        rise = recon_batter.meeting(plan, *rates)
        if not math.isfinite(rise):
            continue

        def at(z):
            rings, holes = recon_batter._rings(plan)
            rings = [recon_batter.moved(r, z * rates[h]) for r, h in zip(rings, holes)]
            whole = Polygon(rings[0], rings[1:])
            same = [(recon_batter._inwards(a)[0] * recon_batter._inwards(b)[0]).sum(1).min() > 0 for a, b in zip(rings, recon_batter._rings(plan)[0])]
            return whole.is_valid and all(same)  # no side has turned round

        assert at(rise * 0.999) and not at(rise * 1.01)


def test_the_short_sides_of_a_survey_are_made_simple():
    """An outline in steps of five centimetres, as a survey gives it: some of its sides would come to nothing at once."""
    cells = np.arange(-6, 6, 0.05)
    x, y = (k.ravel() for k in np.meshgrid(cells, cells))
    real = oval(5, 4).difference(oval(3.6, 2.6))
    inside = shapely.contains_xy(real, x + 0.025, y + 0.025)
    stairs = shapely.union_all(shapely.box(x[inside], y[inside], x[inside] + 0.05, y[inside] + 0.05), grid_size=1e-6)
    assert len(stairs.exterior.coords) > 300 and recon_batter.meeting(stairs, TAN(8), 0) < 1
    plan, off, rise = recon_batter.fitted(stairs, TAN(8), 0.0, 5.0)
    assert rise >= 5 and 0 < off <= recon_batter.AWAY + 0.001 and len(plan.interiors) == 1
    assert plan.symmetric_difference(real).area < 0.03 * real.area
    shape = recon_shapes.prism(plan, 0.0, 5.0, (8, 0))
    assert solid(shape).is_watertight and set(np.round(leans(shape), 6)) == {0.0, 8.0}


def test_what_cannot_rise_so_far_says_how_far():
    plan, off, rise = recon_batter.fitted(rectangle(0, 0, 4, 0.6), TAN(8), 0.0, 5.0)
    assert plan.equals(rectangle(0, 0, 4, 0.6)) and off == 0 and rise == pytest.approx(0.3 / TAN(8) - 0.01, abs=0.001)


# -- the remains -----------------------------------------------------------------------------------

def mesh(shape):
    v, f = np.asarray(shape[0], float), shape[1]
    return v, np.array([t for face in f for t in triangles(v, face)])


def relief(height, half=6.0, step=0.05, base=0.0, within=None):
    """What the program makes of a survey: ``height(x, y)`` over the cells of a grid."""
    from pyarchinit_photogrammetry.archaeo.proxies import prism_mesh

    k = np.arange(-half, half, step) + step / 2
    x, y = np.meshgrid(k, -k)
    z = height(x, y)
    mask = z > base + 0.01 if within is None else shapely.contains_xy(within, x, y)
    found = prism_mesh(np.maximum(z, base + 0.002), np.full_like(z, base), mask, -half, half, step, -step)
    return np.asarray(found.vertices), np.asarray(found.faces)


def wall(x, y, top, lean, outer=4.0, inner=2.8):
    """A round wall whose outer face leans ``lean`` degrees and whose inner one is upright."""
    r = np.hypot(x, y)
    return np.where(r < inner, 0, np.minimum(top, np.maximum(0, (outer - r) / max(TAN(lean), 1e-3))))


def test_the_plan_at_a_height():
    v, f = mesh(recon_shapes.prism(TOWER, 0.0, 4.0, (8, 0)))
    for z in (0.5, 2.0, 3.9):
        found = recon_batter.section(v, f, z)
        want = Polygon(Polygon(TOWER.exterior).buffer(-z * TAN(8), join_style="mitre", mitre_limit=20).exterior, TOWER.interiors)
        assert found.symmetric_difference(want).area < 1e-3 and len(found.interiors) == 2
    assert recon_batter.section(v, f, 5.0).is_empty
    # two solids that overlap are one
    a, b = (mesh(recon_shapes.prism(rectangle(x, 0, x + 2, 1), 0.0, 1.0)) for x in (0, 1))
    both = np.concatenate([a[0], b[0]]), np.concatenate([a[1], b[1] + len(a[0])])
    assert recon_batter.section(*both, 0.5).equals(rectangle(0, 0, 3, 1))


def test_the_batter_of_what_stands():
    v, f = mesh(recon_shapes.prism(TOWER, 1.0, 3.0, (8, 2)))
    remains = recon_batter.Remains(v, f)
    assert remains.top == pytest.approx(3.0)
    found = recon_batter.measured(remains)
    assert found["outer"] == pytest.approx((8, 0), abs=0.15) and found["inner"] == pytest.approx((2, 0), abs=0.3)


def test_the_batter_read_from_a_survey():
    """The top broken by up to 60 cm, the faces rough by some centimetres, rubble at the foot."""
    rng = np.random.default_rng(2)

    def height(x, y):
        a = np.arctan2(y, x)
        top = 3.0 - 0.6 * np.clip(np.sin(2 * a), 0, 1)
        r = np.hypot(x, y) + rng.normal(0, 0.01, x.shape)
        rubble = np.maximum(0, 0.6 - 0.8 * (r - 3.6))
        return np.where(r < 2.8, 0, np.maximum(wall(x, y, top, 8), np.where(r > 3.6, rubble, 0)))

    remains = recon_batter.Remains(*relief(height))
    assert 2.3 < remains.top < 2.5  # below the gaps, which would open the ring
    outer, spread = recon_batter.measured(remains)["outer"]
    assert outer == pytest.approx(8, abs=1) and spread < 2
    plan, at = remains.plan(3.0)
    assert at == remains.top and np.hypot(*shapely.get_coordinates(plan.exterior).T).mean() == pytest.approx(4 - at * TAN(8), abs=0.04)


@pytest.mark.parametrize("high", [1.5, 3.0])
def test_the_edge_of_the_top_does_not_lean_more(high):
    """In a survey the last cell of a top is cut: read there, the batter of low remains came out 2 degrees more than it is."""
    remains = recon_batter.Remains(*relief(lambda x, y: wall(x, y, high, 8)))
    assert recon_batter.measured(remains)["outer"][0] == pytest.approx(8, abs=0.3)


def test_the_batter_of_a_stretch_of_a_curved_wall():
    parts = [mesh(recon_shapes.ring((4, 7), 2.0, 2.8, *k, 0.0, 1.5, (9, 0))) for k in ((20, 160), (190, 300))]
    v, f = np.concatenate([p[0] for p in parts]), np.concatenate([parts[0][1], parts[1][1] + len(parts[0][0])])
    remains = recon_batter.Remains(v, f)
    found = recon_batter.measured(remains, recon_shapes.circle)
    assert found["outer"] == pytest.approx((9, 0), abs=0.3) and found["inner"] == pytest.approx((0, 0), abs=0.3)


@pytest.mark.parametrize("batter", [(0, 5), (0, 0), (5, 0), (3, 2)])
def test_both_faces_are_measured_whatever_the_first_leans(batter):
    """An upright outer face is not how high the remains are: the inner one after it has its batter too."""
    for plan in (TOWER, oval(4, 4).difference(oval(2.8, 2.8)), rectangle(0, 0, 6, 5).difference(rectangle(1, 1, 5, 4))):
        found = recon_batter.measured(recon_batter.Remains(*mesh(recon_shapes.prism(plan, 0.0, 2.0, batter))))
        assert found["outer"] == (pytest.approx((batter[0], 0), abs=0.3) if batter[0] else "cut")  # upright as it is, it may be only cut so
        assert found["inner"] == pytest.approx((batter[1], 0), abs=0.4) if any(batter) else "inner" not in found


ROUND, OVAL = oval(4, 4).difference(oval(2.8, 2.8)), oval(5, 4).difference(oval(3.8, 2.8))  # walls of 1.2 m


def leaned(shape, degrees, towards=30.0):
    """The mesh of a solid whose axis leans ``degrees`` towards a direction, anticlockwise from the east."""
    v, f = mesh(shape)
    v[:, :2] += v[:, 2:] * TAN(degrees) * np.array([math.cos(math.radians(towards)), math.sin(math.radians(towards))])
    return v, f


def seen_from_above(shape, degrees, noise=0.01, step=0.05, towards=30.0):
    """The same as a survey gives it: a height for each cell, so that nothing is under what overhangs, the faces rough by ``noise``."""
    remains, rng = recon_batter.Remains(*leaned(shape, degrees, towards)), np.random.default_rng(4)

    def height(x, y):
        x, y = (k + rng.normal(0, noise, k.shape) for k in (x, y))
        out = np.zeros(x.shape)
        for z in np.linspace(remains.low, remains.high, 120):
            out[shapely.contains_xy(remains.at(z), x, y)] = z
        return out

    return relief(height, half=8.0, step=step)


@pytest.mark.parametrize("plan", [ROUND, OVAL], ids=["round", "oval"])
@pytest.mark.parametrize("high", [3.0, 6.0, 10.0])
@pytest.mark.parametrize("batter", [0.0, 5.0])
@pytest.mark.parametrize("axis", [2.0, 5.0, 7.5, 10.0])
def test_each_face_of_a_tower_that_leans_is_measured_against_itself(plan, high, batter, axis):
    """Not against the one behind it, which the wall has come to once it has shifted by half of its thickness."""
    for clean in (True, False):
        shape = recon_shapes.prism(plan, 0.0, high, (batter, 0))
        found = recon_batter.around(recon_batter.Remains(*(leaned(shape, axis) if clean else seen_from_above(shape, axis))))
        into = -(found.looks @ [math.cos(math.radians(30)), math.sin(math.radians(30))]) * TAN(axis) + np.where(found.inner, 0, TAN(batter))
        want = np.degrees(np.arctan(into if clean else np.maximum(into, 0)))
        off = np.abs(np.degrees(np.arctan(found.rates)) - want)
        assert np.median(off) < (0.2 if clean else 1.0) and np.percentile(off, 90) < (0.6 if clean else 2.5), clean


def test_a_tall_tower_that_does_not_lean_has_the_batter_it_has():
    """Walls of 1.5 m, 8 m high with 8 degrees: more than half of the wall is gone at the top."""
    tower = oval(5, 5).difference(oval(3.5, 3.5))
    found = recon_batter.measured(recon_batter.Remains(*mesh(recon_shapes.prism(tower, 0.0, 8.0, (8, 0)))))
    assert found["outer"] == pytest.approx((8, 0), abs=0.2) and found["inner"] == pytest.approx((0, 0), abs=0.2)


def test_the_ends_of_a_curved_wall_are_of_neither_face():
    """They are upright, and look along the wall. A stretch of less than three quarters of the round does not tell a lean from a batter:
    where it leans, its faces lean differently, and that is all that is said."""
    shape = recon_shapes.ring((0, 0), 2.8, 4.0, 20, 160, 0.0, 2.5, (6, 0))
    for towards in (0, 70, 140):
        found = recon_batter.measured(recon_batter.Remains(*leaned(shape, 7.5, towards)), recon_shapes.circle)
        assert "axis" not in found and isinstance(found["outer"], recon_batter.Apart) and found["inner"] in ("either", found["inner"] if isinstance(found["inner"], recon_batter.Apart) else None), towards
    found = recon_batter.measured(recon_batter.Remains(*mesh(shape)), recon_shapes.circle)
    assert found["outer"] == pytest.approx((6, 0), abs=0.3) and found["inner"] == pytest.approx((0, 0), abs=0.3)
    found = recon_batter.measured(recon_batter.Remains(*seen_from_above(shape, 0.0, noise=0.02)), recon_shapes.circle)
    assert found["outer"][0] == pytest.approx(6, abs=1) and not isinstance(found["outer"], recon_batter.Apart) and "axis" not in found


def sides(height, *lean) -> tuple:
    """A wall of 8 by 1 m, its south, east, north and west faces leaning so many degrees inwards."""
    s, e, n, w = (height * TAN(k) for k in lean)
    low, high = [(0, 0), (8, 0), (8, 1), (0, 1)], [(w, s), (8 - e, s), (8 - e, 1 - n), (w, 1 - n)]
    v = np.array([(*p, 0) for p in low] + [(*p, height) for p in high], float)
    return mesh((v, [[3, 2, 1, 0], [4, 5, 6, 7], *([k, (k + 1) % 4, (k + 1) % 4 + 4, k + 4] for k in range(4))]))


def test_faces_that_lean_differently_have_no_one_batter():
    """Between two faces, one of 8 degrees and one upright, there is no batter of 0 with a spread of 4."""
    for lean, low, high in (((0, 0, 8, 0), 0, 8), ((8, 0, 0, 0), 0, 8), ((6, 0, 1, 0), 0, 6)):
        found = recon_batter.measured(recon_batter.Remains(*sides(1.5, *lean)))
        assert isinstance(found["outer"], recon_batter.Apart) and found["outer"] == pytest.approx((low, high), abs=1.1) and "axis" not in found, lean
    for lean, want in (((8, 8, 8, 8), 8), ((1, 1, 1, 1), 1), ((5.5, 5, 4.5, 5), 5)):
        found = recon_batter.measured(recon_batter.Remains(*sides(1.5, *lean)))
        assert found["outer"][0] == pytest.approx(want, abs=0.6) and "axis" not in found


def test_a_wall_that_leans_as_a_whole():
    """Its ends say so: they stay as they are, while one face leans out as much as the other goes in."""
    for lean, batter, axis in (((-3, 0, 3, 0), 0, 3), ((-8, 0, 8, 0), 0, 8), ((-3, 4, 11, 4), 4, 7)):
        found = recon_batter.measured(recon_batter.Remains(*sides(1.5, *lean)))
        assert found["outer"] == pytest.approx((batter, 0), abs=0.6) and found["axis"][:2] == pytest.approx((axis, 180), abs=0.6), lean


@pytest.mark.parametrize("plan", [ROUND, OVAL, TOWER, rectangle(0, 0, 6, 5).difference(rectangle(1, 1, 5, 4))], ids=["round", "oval", "two rooms", "room"])
@pytest.mark.parametrize("high", [3.0, 10.0])
@pytest.mark.parametrize("batter", [0.0, 5.0])
@pytest.mark.parametrize("axis", [2.0, 7.5, 12.0])
def test_a_tower_that_leans_has_its_batter_and_the_lean_of_its_axis(plan, high, batter, axis):
    shape = recon_shapes.prism(plan, 0.0, high if plan is not TOWER else 3.0, (batter, 0))
    for clean in (True, False):
        found = recon_batter.measured(recon_batter.Remains(*(leaned(shape, axis) if clean else seen_from_above(shape, axis))))
        near = 0.3 if clean else 1.8
        if not clean and axis == 2 and (high == 3 or plan is TOWER) and not batter:
            continue  # ten centimetres, two cells, and only half of the faces to see them on: it may not be told
        for side, want in (("outer", batter), ("inner", 0)):
            assert not want and not clean and found[side] in ("cells", "uneven") or found[side][0] == pytest.approx(want, abs=near), clean
        assert found["axis"].degrees == pytest.approx(axis, abs=near) and found["axis"].towards == pytest.approx(60, abs=1 if clean else 35 / axis), clean
        if clean or axis > batter + 2:
            assert found["axis"].hidden is not clean


def test_a_rough_survey_leaves_specks_that_face_nothing():
    """Four centimetres of noise: bits of the top stand apart from it, and at the levels below there is no face of theirs."""
    found = recon_batter.measured(recon_batter.Remains(*seen_from_above(recon_shapes.prism(OVAL, 0.0, 7.0, (2.5, 0)), 7.8, noise=0.04)))
    assert found["axis"][:2] == pytest.approx((7.8, 60), abs=2) and found["outer"][0] == pytest.approx(2.5, abs=1.5)


def test_a_tower_that_stands_upright_has_no_lean():
    for seed in range(6):
        rng = np.random.default_rng(seed)
        rough = lambda x, y: wall(np.hypot(x, y) + rng.normal(0, 0.02, x.shape), 0, 2.0, 6)  # noqa: B023, E731
        found = recon_batter.measured(recon_batter.Remains(*relief(rough)))
        assert "axis" not in found and found["outer"][0] == pytest.approx(6, abs=1)


def test_faces_that_lean_differently_in_a_survey():
    rng = np.random.default_rng(3)
    inside = rectangle(-3, -0.6, 3, 0.6)

    def height(lean):
        return lambda x, y: np.minimum(1.5, np.maximum(0, (0.6 - y + rng.normal(0, 0.01, x.shape)) / TAN(lean)))

    found = recon_batter.measured(recon_batter.Remains(*relief(height(8), half=4, within=inside)))["outer"]
    assert isinstance(found, recon_batter.Apart) and found == pytest.approx((0, 8), abs=1)
    for seed in range(4):  # the noise of a round wall is not taken for it
        rng = np.random.default_rng(seed)
        one = recon_batter.measured(recon_batter.Remains(*relief(lambda x, y: wall(np.hypot(x, y) + rng.normal(0, 0.015, x.shape), 0, 2.0, 8))))["outer"]
        assert not isinstance(one, recon_batter.Apart) and one[0] == pytest.approx(8, abs=1)


def test_no_batter_where_there_is_none_to_tell():
    low = recon_batter.Remains(*mesh(recon_shapes.prism(rectangle(0, 0, 4, 1), 0.0, 0.4, (8, 0))))
    assert recon_batter.measured(low) == {"outer": "low"}
    rng = np.random.default_rng(1)
    broken = np.cumsum(rng.normal(0, 0.12, 90)) % 0.9  # a face that has come away in places

    def height(x, y):
        a = ((np.arctan2(y, x) + np.pi) / (2 * np.pi) * 89).astype(int)
        return np.minimum(1.5, np.maximum(0, (4 - np.hypot(x, y)) / np.maximum(0.02, broken[a])))

    assert recon_batter.measured(recon_batter.Remains(*relief(height)))["outer"] == "rough"


def test_faces_that_have_nothing_below_them(monkeypatch):
    remains = recon_batter.Remains(*mesh(recon_shapes.prism(ROUND, 0.0, 2.0)))
    monkeypatch.setattr(recon_batter, "_behind", lambda face, *more: np.full(len(face.places), np.nan))
    assert recon_batter.measured(remains) == {"outer": "rough"}


def test_an_uneven_top_has_no_holes():
    """The stones of the top are at heights that differ by some centimetres."""
    rng = np.random.default_rng(6)
    v, f = relief(lambda x, y: 0.8 + rng.normal(0, 0.03, x.shape), half=3, within=rectangle(-2, -1, 2, 1))
    remains = recon_batter.Remains(v, f)
    plan, at = remains.plan(remains.high)
    assert 0.6 < at < 0.8 and not plan.interiors and plan.symmetric_difference(rectangle(-2, -1, 2, 1)).area < 0.02 * 8
    # a hole that goes down through the wall is kept, small as it is
    pierced = rectangle(-2, -1, 2, 1).difference(rectangle(0, 0, 0.15, 0.15))
    assert len(recon_batter.Remains(*relief(lambda x, y: 0.8 + rng.normal(0, 0.03, x.shape), half=3, within=pierced)).plan(1.0)[0].interiors) == 1


def test_a_stone_that_stands_out_is_no_stretch():
    """Beside a notch of the top a stone is left alone at the height of the plan: below it is of the wall, and no lean is possible with it.
    A post, as small, stands by itself from its foot."""
    long, post = rectangle(-10, -1, 10, 1), rectangle(10.4, -0.1, 10.6, 0.1)

    def height(x, y):
        notch = (np.abs(x) < 0.2) & (y < 0)
        stone = (np.abs(x) < 0.1) & (np.abs(y + 0.5) < 0.1)
        return np.where(notch & ~stone, 0.6, 0.8)

    plan, at = recon_batter.Remains(*relief(height, half=11, within=long)).plan(0.8)
    assert at > 0.6 and plan.geom_type == "Polygon" and plan.area == pytest.approx(39.6, rel=0.01)
    assert recon_batter.fitted(plan, TAN(4), 0, 5)[2] > 5
    plan, _ = recon_batter.Remains(*relief(height, half=11, within=shapely.union(long, post))).plan(0.8)
    assert sorted(round(p.area, 2) for p in shapely.get_parts(plan)) == [0.04, pytest.approx(39.6, rel=0.01)]


def test_a_layer_does_not_stand():
    """A level layer has the plan of its edge; one that thins out, or a heap, is seen from above."""
    bump = lambda x, y: 0.4 * np.exp(-(x**2 + y**2) / 8)  # noqa: E731
    assert recon_batter.Remains(*relief(bump)).top is None
    v, f = relief(lambda x, y: np.full_like(x, 0.3), within=oval(4, 3))
    assert recon_batter.Remains(v, f).top == pytest.approx(0.3)


def test_remains_on_a_wide_foundation():
    """The wall above, not the foundation it stands on."""
    parts = [mesh(recon_shapes.prism(rectangle(-g, -g, 4 + g, 1 + g), *z)) for g, z in ((0.3, (0.0, 0.5)), (0, (0.5, 2.0)))]
    v, f = np.concatenate([p[0] for p in parts]), np.concatenate([parts[0][1], parts[1][1] + len(parts[0][0])])
    remains = recon_batter.Remains(v, f)
    assert remains.top == pytest.approx(2.0) and remains.plan(2.0)[0].symmetric_difference(rectangle(0, 0, 4, 1)).area < 0.01


def test_the_outline_for_a_solid_that_starts_at_the_foot():
    """The foot of a proxy follows the ground: at its lowest point there is only a corner of the wall."""
    v, f = mesh(recon_shapes.prism(rectangle(0, 0, 4, 1), 0.0, 2.0, (5, 0)))
    v[(v[:, 2] == 0) & (v[:, 0] > 2), 2] = 0.15
    plan, at = recon_batter.Remains(v, f).plan(0.0)
    assert 0.1 < at < 0.5 and plan.area == pytest.approx((4 - 2 * at * TAN(5)) * (1 - 2 * at * TAN(5)), rel=0.02)


# -- what cannot be told of a survey ---------------------------------------------------------------

BLOCK = rectangle
WALLS = {"U": shapely.union_all([BLOCK(0, 0, 1, 6), BLOCK(0, 0, 6, 1), BLOCK(5, 0, 6, 6)]), "L": shapely.union_all([BLOCK(0, 0, 1, 6), BLOCK(0, 0, 6, 1)]),
         "narrow rooms": BLOCK(0, 0, 6, 5).difference(shapely.union_all([BLOCK(x, 1, x + 0.8, 4) for x in (1, 2.6, 4.2)])),
         "four rooms": BLOCK(0, 0, 8, 7).difference(shapely.union_all([BLOCK(x, y, x + 2.5, y + 2) for x in (1, 4.5) for y in (1, 4)]))}
WALLS = {k: shapely.affinity.translate(p, -p.centroid.x, -p.centroid.y) for k, p in WALLS.items()}


@pytest.mark.parametrize("name", WALLS)
@pytest.mark.parametrize("towards", [30, 45])
@pytest.mark.parametrize("batter", [0.0, 5.0])
def test_straight_walls_from_above_do_not_tell_a_lean_from_a_batter(name, towards, batter):
    """Two faces are seen and two are hidden: half of the lean may be batter. No number is made up."""
    shape = recon_shapes.prism(WALLS[name], 0.0, 3.0, (batter, 0))
    axis = 7.5 if not batter else 12.0
    found = recon_batter.measured(recon_batter.Remains(*seen_from_above(shape, axis, towards=towards)))
    lean = found.get("axis")
    if lean is None:
        assert isinstance(found["outer"], recon_batter.Apart)
    elif lean.least is None:
        assert lean.degrees == pytest.approx(axis, abs=1.5) and found["outer"][0] == pytest.approx(batter, abs=1.8)
    else:
        assert lean.least - 0.5 <= axis <= lean.degrees + 0.5 and lean.degrees > lean.least + 1 and found["outer"] == "either"
        assert lean.towards == pytest.approx(90 - towards, abs=12)
    if not batter and name in "UL":
        assert (lean.least, lean.degrees) == pytest.approx((4, 7.6), abs=0.3)


def test_a_solid_with_its_overhanging_faces_says_how_it_leans():
    """Nothing is hidden in it, though two faces are nearly upright."""
    for plan in WALLS.values():
        found = recon_batter.measured(recon_batter.Remains(*leaned(recon_shapes.prism(plan, 0.0, 3.0, (5, 0)), 7.5, 45)))
        assert found["axis"][:2] == pytest.approx((7.5, 45), abs=0.3) and found["axis"].least is None and found["outer"][0] == pytest.approx(5, abs=0.3)


def proxy(path, shape, degrees, outline, towards=30.0, step=0.05):
    """The solid the program makes of the survey of ``shape``, cut on ``outline``."""
    import rasterio
    from pyarchinit_photogrammetry.archaeo.proxies import unit_proxy

    remains, rng, half = recon_batter.Remains(*leaned(shape, degrees, towards)), np.random.default_rng(4), 8.0
    k = np.arange(-half, half, step) + step / 2
    x, y = np.meshgrid(k, -k)
    x, y = (v + rng.normal(0, 0.01, v.shape) for v in (x, y))
    heights = np.zeros(x.shape)
    for z in np.linspace(remains.low, remains.high, 120):
        heights[shapely.contains_xy(remains.at(z), x, y)] = z
    with rasterio.open(path, "w", driver="GTiff", height=len(k), width=len(k), count=1, dtype="float32", crs="EPSG:32633",
                       transform=rasterio.transform.from_origin(-half, half, step, step)) as out:
        out.write(heights.astype("float32"), 1)
    made = unit_proxy(path, outline(remains)).mesh
    return recon_batter.Remains(np.asarray(made.vertices), np.asarray(made.faces))


SQUARE = rectangle(-4, -3, 4, 3).difference(rectangle(-2.8, -1.8, 2.8, 1.8))


@pytest.mark.parametrize("plan", [ROUND, SQUARE], ids=["round", "square"])
@pytest.mark.parametrize("batter, axis", [(0.0, 0.0), (5.0, 0.0), (0.0, 7.8), (5.0, 7.8)])
def test_a_proxy_cut_on_the_outline_of_the_top_tells_neither_batter_nor_lean(tmp_path, plan, batter, axis):
    """Its sides are those of the cut: upright, whatever the wall does. Drawn at the foot, the outline leaves the faces as the survey has them."""
    shape = recon_shapes.prism(plan, 0.0, 4.0, (batter, 0))
    for rooms in (True, False):
        of = lambda z: lambda r: r.at(z) if rooms else Polygon(r.at(z).exterior)  # noqa: B023, E731
        found = recon_batter.measured(proxy(tmp_path / "top.tif", shape, axis, of(4.0)), recon_shapes.circle)
        assert found["outer"] == "cut" and "axis" not in found
        assert "inner" not in found if rooms else isinstance(found["inner"], recon_batter.Apart) if axis else found["inner"] == "cells"  # a room that is in the survey
        found = recon_batter.measured(proxy(tmp_path / "foot.tif", shape, axis, of(0.01)), recon_shapes.circle)
        if not axis:
            assert found["outer"] == "cut" if not batter else found["outer"][0] == pytest.approx(5, abs=0.5)
        elif "axis" in found and found["axis"].least is None:
            assert found["axis"].degrees == pytest.approx(7.8, abs=1.5)
        elif "axis" in found:
            assert found["axis"].least <= 7.8 <= found["axis"].degrees + 0.5 and found["outer"] == "either"
        else:
            assert isinstance(found["outer"], recon_batter.Apart)


def test_an_outline_halfway_up_hides_only_the_foot(tmp_path):
    """Below it the sides are those of the cut, and are not counted; the less that is left above, the less is told."""
    shape = recon_shapes.prism(ROUND, 0.0, 6.0, (5, 0))
    for part, want in ((0.25, 5), (0.5, 5), (0.8, None)):
        found = recon_batter.measured(proxy(tmp_path / "a.tif", shape, 0.0, lambda r: Polygon(r.at(6.0 * part).exterior)), recon_shapes.circle)["outer"]  # noqa: B023
        assert found == "cut" if want is None else found[0] == pytest.approx(want, abs=0.5), part


def test_upright_walls_in_a_coarse_survey_have_no_batter():
    """From the top to the ground there are always two cells: of a wall of a metre they made six degrees."""
    for high in (1.0, 2.0):
        found = recon_batter.measured(recon_batter.Remains(*relief(lambda x, y: np.where(shapely.contains_xy(ROUND, x, y), high, 0.0), within=oval(4.3, 4.3))))  # noqa: B023
        assert found == {"outer": "cells", "inner": "cells"}
    found = recon_batter.measured(recon_batter.Remains(*relief(lambda x, y: wall(x, y, 2.0, 8), within=oval(4.3, 4.3))))
    assert found["outer"][0] == pytest.approx(8, abs=0.5) and found["inner"] == "cells"


def test_a_batter_that_changes_as_much_as_it_is_has_no_number():
    rng = np.random.default_rng(5)
    lean = np.repeat(rng.uniform(-1.5, 4.5, 12), 30)
    k = np.radians(np.arange(360))
    ring = lambda z, r, rates: np.column_stack([np.cos(k) * (r - z * np.tan(np.radians(rates))), np.sin(k) * (r - z * np.tan(np.radians(rates)))])  # noqa: E731
    v, f = mesh(recon_shapes.prism(Polygon(ring(0, 4, lean)), 0.0, 2.0))
    top = v[:, 2] > 1
    at = np.round(np.degrees(np.arctan2(v[top, 1], v[top, 0]))).astype(int) % 360
    v[top, :2] = ring(2.0, 4, lean)[at]
    assert recon_batter.measured(recon_batter.Remains(v, f))["outer"] == "uneven"


def gone(batter, axis, seed, ramp, gap=120.0, high=3.0, at=270.0, towards=30.0, plan=ROUND, half=8.0, uneven=0.0):
    """A tower that leans ``axis`` degrees, seen from above, its wall gone to the ground over ``gap`` degrees about ``at``: the
    ends of the gap go down over ``ramp`` metres of wall. Its top is lower by up to ``uneven`` metres, here and there."""
    remains, rng = recon_batter.Remains(*leaned(recon_shapes.prism(plan, 0.0, high, (batter, 0)), axis, towards)), np.random.default_rng(seed)
    reach = shapely.union_all([remains.at(z) for z in (remains.low, remains.high)]).convex_hull.buffer(0.1)

    def height(x, y):
        x2, y2 = (k + rng.normal(0, 0.01, k.shape) for k in (x, y))
        out, near = np.zeros(x.shape), shapely.contains_xy(reach, x, y)
        for z in np.linspace(remains.low, remains.high, 120):
            out[near] = np.where(shapely.contains_xy(remains.at(z), x2[near], y2[near]), z, out[near])
        turn = np.degrees(np.arctan2(y, x))
        off = np.radians(np.abs((turn - at + 180) % 360 - 180) - gap / 2) * np.hypot(x, y)
        top = high - uneven * (0.5 + 0.5 * np.sin(np.radians(2 * turn + 40)))
        return np.clip(np.minimum(np.minimum(out, top), high * np.clip(off / ramp, 0, 1) + rng.normal(0, 0.03, x.shape)), 0, None)

    return recon_batter.Remains(*relief(height, half=half))


@pytest.mark.parametrize("batter", [0.0, 5.0])
@pytest.mark.parametrize("seed", [1, 2])
def test_a_ring_open_by_a_third_tells_no_one_lean(batter, seed):
    """Where a tower is gone to the ground over a third of its round, the ends of the gap slope: they are no faces. And on what is left,
    the lean and the batter go together: never one number for the lean, nor a batter where it leans."""
    for axis in (0.0, 7.5):
        for ramp, at in ((0.5, 270.0), (3.0, 270.0), (3.0, 30.0), (3.0, 120.0)):
            found = recon_batter.measured(gone(batter, axis, seed, ramp, at=at), recon_shapes.circle)
            where = (axis, ramp, at, found)
            assert "axis" not in found or found["axis"].least is not None and found["axis"].least - 1 <= axis <= found["axis"].degrees + 1, where
            for side, want in (("outer", batter), ("inner", 0.0)):
                if isinstance(found.get(side), tuple) and not isinstance(found[side], recon_batter.Apart):
                    assert not axis and found[side][0] == pytest.approx(want, abs=1.0), where


BROAD = oval(11, 9.75, 400).difference(oval(10, 8.75, 400))  # 22 x 19.5 m with a wall of 1 m: no circle fits it


@pytest.mark.parametrize("batter", [0.0, 5.0])
@pytest.mark.parametrize("seed", [1, 2])
def test_an_oval_ring_open_by_a_third_tells_no_one_lean(batter, seed):
    """The same of a tower that is no circle: the gap is found by what is left of the round, not by a circle."""
    for axis in (0.0, 7.8):
        for at, towards in ((0.0, 0.0), (90.0, -45.0), (200.0, 150.0), (315.0, -45.0)):  # it leans to the east, the south-east, the north-west
            remains = gone(batter, axis, seed, 3.0, at=at, towards=towards, plan=BROAD, half=13.0, high=3.7, uneven=0.7)
            assert all(recon_shapes.circle(p) is None for p in shapely.get_parts(remains.plan(remains.top)[0]) if not p.interiors)
            found = recon_batter.measured(remains, recon_shapes.circle)
            where = (axis, at, towards, found)
            assert "axis" not in found or found["axis"].least is not None and found["axis"].least - 1 <= axis <= found["axis"].degrees + 1, where
            for side, want in (("outer", batter), ("inner", 0.0)):
                if isinstance(found.get(side), tuple) and not isinstance(found[side], recon_batter.Apart):
                    assert not axis and found[side][0] == pytest.approx(want, abs=1.0), where


@pytest.mark.parametrize("batter, at", [(5.0, 0.0), (5.0, 200.0), (0.0, 200.0)])
def test_a_small_gap_of_an_oval_ring_does_not_spoil_what_is_told(batter, at):
    """With a sixth of the round gone the lean is still told, and right: the inner face is the one that looks to the middle, and the sloping
    ends of the gap are no faces. Without a circle all the faces were outer ones: 10.0 or 4.3 degrees for 7.8, a batter of 3.5 for 5."""
    remains = gone(batter, 7.8, 1, 3.0, gap=60.0, at=at, towards=0.0, plan=BROAD, half=13.0, high=3.7, uneven=0.7)
    found = recon_batter.measured(remains, recon_shapes.circle)
    axis = found.get("axis")
    assert axis is None or (axis.least or axis.degrees) - 1 <= 7.8 <= axis.degrees + 1 and abs(axis.towards - 90) < 10, found
    for side, want in (("outer", batter), ("inner", 0.0)):
        if isinstance(found.get(side), tuple) and not isinstance(found[side], recon_batter.Apart):
            assert axis and found[side][0] == pytest.approx(want, abs=1.0), found
    assert axis and not axis.least and isinstance(found["outer"], tuple)  # here it is told, and with the batter: 7.2 to 7.8, 5.2 to 5.4


def test_a_range_of_a_lean_twice_its_least_is_not_told():
    """From 3.8 to 8.3 degrees says nothing a model could use: no lean then. One within twice its least is told."""
    found = recon_batter.measured(recon_batter.Remains(*seen_from_above(recon_shapes.prism(WALLS["U"], 0.0, 2.5, (3, 0)), 4.0, towards=30.0)))
    assert "axis" not in found
    found = recon_batter.measured(recon_batter.Remains(*seen_from_above(recon_shapes.prism(WALLS["L"], 0.0, 2.5), 7.5, towards=45.001)))
    assert [found["axis"].least, found["axis"].degrees] == pytest.approx([4.0, 7.7], abs=0.3)

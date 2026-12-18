"""Regular plans: the walls as they were built, from the outline a survey gives of what is left of them."""
from __future__ import annotations

import math

import numpy as np
import pytest
import shapely
from shapely.affinity import rotate, scale
from shapely.geometry import MultiPolygon, Point, Polygon, box
from test_recon_batter import oval
from test_recon_shapes import L, disc

from ppg_blender_em import recon_regular


def rough(plan, by=0.02, every=0.06, seed=1, within=0.25):
    """``plan`` as a survey gives it: its edges off by ``by`` (a standard deviation), in lumps ``within`` metres long."""
    rng = np.random.default_rng(seed)

    def ring(line):
        n = max(12, round(line.length / every))
        at = np.linspace(0, line.length, n, endpoint=False)
        p = shapely.get_coordinates(shapely.line_interpolate_point(line, at))
        along = np.roll(p, -1, 0) - np.roll(p, 1, 0)
        k = np.exp(-0.5 * ((np.arange(n) - n // 2) * every / within * 2) ** 2)
        off = np.real(np.fft.ifft(np.fft.fft(rng.normal(size=n)) * np.fft.fft(np.fft.ifftshift(k))))
        off *= by / off.std()
        return p + off[:, None] * np.column_stack([along[:, 1], -along[:, 0]]) / np.hypot(*along.T)[:, None]

    parts = [Polygon(ring(p.exterior), [ring(r) for r in p.interiors]) for p in shapely.get_parts(plan)]
    assert all(p.is_valid for p in parts)
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def turns(ring) -> np.ndarray:
    """How many degrees the ring turns at each of its corners."""
    p = shapely.get_coordinates(ring)[:-1]
    a, b = p - np.roll(p, 1, 0), np.roll(p, -1, 0) - p
    return np.degrees(np.abs(np.arctan2(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0], (a * b).sum(1))))


def sharp(ring) -> int:
    return int((turns(ring) > 20).sum())


def off(a, b) -> float:
    return shapely.hausdorff_distance(a.boundary, b.boundary, 0.02)


ROOMS = oval(3.6, 2.8).difference(rotate(box(-0.3, -4, 0.3, 4), 20, origin=(0, 0)))
TOWER = oval(5, 4.2).difference(ROOMS)  # oval, a wall across: two rooms


@pytest.mark.parametrize("seed", range(4))
def test_an_oval_tower_with_a_wall_across(seed):
    plan = rough(TOWER, 0.025, seed=seed)
    found = recon_regular.regular(plan)
    assert off(found.plan, TOWER) < 0.05 and found.plan.area == pytest.approx(TOWER.area, rel=0.01)
    assert sharp(found.plan.exterior) == 0 and found.shapes[0] == "ellipse"
    assert [sharp(r) for r in found.plan.interiors] == [2, 2]
    # the faces of the wall across are straight, and it is as thick as it was
    for room in found.plan.interiors:
        sides = np.hypot(*np.diff(shapely.get_coordinates(room), axis=0).T)
        assert sides.max() == pytest.approx(5.6, abs=0.12)
    middle = found.plan.intersection(Point(0, 0).buffer(1.5)).area / Point(0, 0).buffer(1.5).area
    assert middle == pytest.approx(TOWER.intersection(Point(0, 0).buffer(1.5)).area / Point(0, 0).buffer(1.5).area, rel=0.04)
    across = [c[k := np.hypot(*np.diff(c, axis=0).T).argmax()] - c[k + 1] for c in map(shapely.get_coordinates, found.plan.interiors)]
    assert abs(across[0][0] * across[1][1] - across[0][1] * across[1][0]) < 1e-6 * 30  # the two faces are parallel
    # what is told of it
    assert 0.02 < found.greatest < 0.10 and 0.01 < found.mean < 0.03 and found.greatest >= off(found.plan, plan) - 0.02


@pytest.mark.parametrize("turn", [0, 33])
def test_straight_sides_get_sharp_corners(turn):
    house = rotate(box(0, 0, 7, 5).difference(shapely.union_all([box(0.6, 0.6, 3.5, 4.4), box(4.1, 0.6, 6.4, 4.4)])), turn)
    found = recon_regular.regular(rough(house, 0.025))
    assert off(found.plan, house) < 0.04 and [sharp(r) for r in shapely.get_rings(found.plan)] == [4, 4, 4]
    angles = np.concatenate([turns(r) for r in shapely.get_rings(found.plan)])
    assert angles == pytest.approx(90, abs=0.01)  # the sides are parallel, also those of one room to those of the other
    assert len(shapely.get_coordinates(found.plan)) == 15 and [*found.shapes] == ["sides", "sides", "sides"]


def test_a_round_tower_is_a_circle():
    tower = disc(3, 72, (40, 70)).difference(disc(1.9, 72, (40, 70)))
    found = recon_regular.regular(rough(tower, 0.03))
    assert [*found.shapes] == ["circle", "circle"] and off(found.plan, tower) < 0.03
    far = np.hypot(*(shapely.get_coordinates(found.plan.exterior) - (40, 70)).T)
    assert np.ptp(far) < 0.03


def test_a_stretch_of_a_curved_wall():
    whole = disc(6, 180, (0, 0)).difference(disc(5, 180, (0, 0)))
    wall = whole.intersection(Polygon([(0, 0), (20, -4), (20, 20), (-4, 20)]))
    found = recon_regular.regular(rough(wall, 0.025))
    assert off(found.plan, wall) < 0.06 and sharp(found.plan.exterior) == 4 and found.plan.area == pytest.approx(wall.area, rel=0.02)


def test_corners_and_buttresses_that_are_there_stay():
    plans = [Polygon(L), box(0, 0, 8, 1).union(box(3, 1, 3.8, 1.4)), box(0, 0, 4, 4).union(disc(1.2, 72, (4, 2)))]
    for plan, corners in zip(plans, (6, 8, 6)):
        found = recon_regular.regular(rough(plan, 0.015)).plan
        assert off(found, plan) < 0.05 and sharp(found.exterior) == corners, corners


def test_a_fallen_corner_and_a_hollow_are_closed_and_told():
    house = box(0, 0, 7, 5).difference(box(1, 1, 6, 4))
    broken = house.difference(Polygon([(0, 0), (0.55, 0), (0, 0.5)])).difference(Point(4, 5.05).buffer(0.3))
    found = recon_regular.regular(rough(broken, 0.015))
    assert off(found.plan, house) < 0.04 and len(found.plan.exterior.coords) == 5
    assert 0.2 < found.greatest < 0.45 and found.mean < 0.04
    tower = TOWER.difference(Point(5 * math.cos(math.radians(20)), 5 * math.sin(math.radians(20))).buffer(0.4))
    found = recon_regular.regular(rough(tower, 0.015))
    assert off(found.plan, TOWER) < 0.04 and found.shapes[0] == "ellipse" and 0.25 < found.greatest < 0.45


def test_a_smooth_curve_where_no_other_fits():
    k = np.radians(np.arange(360))
    far = 4 + 0.5 * np.cos(2 * k) + 0.35 * np.cos(3 * k + 1)
    egg = Polygon(np.column_stack([far * np.cos(k), far * np.sin(k)]))
    plan = egg.difference(scale(egg, 0.7, 0.7, origin=(0, 0)))
    found = recon_regular.regular(rough(plan, 0.025))
    assert off(found.plan, plan) < 0.06 and "curve" in found.shapes and max(sharp(r) for r in shapely.get_rings(found.plan)) == 0
    assert found.plan.area == pytest.approx(plan.area, rel=0.02)


def test_small_rooms_keep_their_shape():
    """A hole has the shape of its own edge, however small beside the rest."""
    k = np.radians([90, 210, 330])
    holes = [box(-2, -0.3, -1.4, 0.3), disc(0.35, 48, (0, 0)), Polygon(np.column_stack([2 + 0.5 * np.cos(k), 0.5 * np.sin(k)]))]
    plan = oval(4, 2, turn=0).difference(shapely.union_all(holes))
    found = recon_regular.regular(rough(plan, 0.006, every=0.03, within=0.1))
    rings = sorted((Polygon(r) for r in found.plan.interiors), key=lambda r: r.centroid.x)
    assert [sharp(r.exterior) for r in rings] == [4, 0, 3]
    assert all(off(a, b) < 0.02 and a.area == pytest.approx(b.area, rel=0.04) for a, b in zip(rings, holes))


def test_every_stretch_of_a_wall_in_two():
    wall = MultiPolygon([box(0, 0, 3, 0.8), box(4.2, 0, 8, 0.8)])
    found = recon_regular.regular(rough(wall, 0.015))
    assert off(found.plan, wall) < 0.04 and len(shapely.get_parts(found.plan)) == 2


def test_what_is_regular_stays_as_it_is():
    for plan in (box(0, 0, 4, 1), TOWER, Polygon(L), disc(3, 72).difference(disc(2, 72))):
        found = recon_regular.regular(plan)
        assert found.plan is plan and found.greatest == found.mean == 0


def test_by_default_only_what_is_rough():
    """A plan drawn with few corners has the small ones because somebody put them there; the rest of it is still made regular."""
    drawn = box(0, 0, 8, 1).union(box(3, 1, 3.5, 1.08)).union(box(7.9, 1, 8, 1.1))
    assert recon_regular.regular(drawn, asked=False).plan is drawn and recon_regular.regular(drawn).plan is not drawn
    house = box(0, 0, 7, 5).difference(box(1, 1, 6, 4).difference(box(1, 2, 1.1, 2.4)))
    plan = Polygon(rough(box(0, 0, 7, 5), 0.02).exterior, house.interiors)
    found = recon_regular.regular(plan, asked=False)
    assert found.shapes == ("sides", "own") and len(found.plan.exterior.coords) == 5 and Polygon(found.plan.interiors[0]).equals(Polygon(house.interiors[0]))
    assert 0.02 < found.greatest < 0.1


def octagon(radius):
    k = np.radians(45 * np.arange(8))
    return Polygon(radius * np.column_stack([np.cos(k), np.sin(k)]))


STRIPS = [rotate(box(3.5, -0.3, 4.15, 0.3), 45 * k, origin=(0, 0)) for k in range(8)]
BUILT = {  # name: (the plan, where it has something a regular shape may take away)
    "a recess": (box(0, 0, 8, 1).difference(hole := box(3, 0.7, 4, 1)), hole),
    "a niche": (box(0, 0, 8, 1).difference(hole := box(3, 0.55, 3.9, 1)), hole),
    "a buttress": (box(0, 0, 10, 1).union(box(4, 1, 5.5, 1.3)), box(4, 1, 5.5, 1.3)),
    "pilaster strips": (disc(4, 144, (0, 0)).union(shapely.union_all(STRIPS)).difference(disc(2.8, 144, (0, 0))), shapely.union_all(STRIPS).difference(disc(4, 144, (0, 0)))),
    "a wide recess": (box(0, 0, 9, 1).difference(hole := box(3, 0.75, 6, 1)), hole),
    "an octagon": (octagon(3.2).difference(octagon(2.2)), None)}


@pytest.mark.parametrize("by", [0.015, 0.025])
@pytest.mark.parametrize("name", BUILT)
def test_by_default_what_was_built_stays(name, by):
    """Nothing is moved by more than 10 cm unless it is asked: a plan that would lose a recess or a projection is regular with it, or is
    left as it is, and where it would change is told."""
    built, there = BUILT[name]
    for seed in range(4):
        plan = rough(built, by, within=0.15 if by > 0.02 else 0.25, seed=seed)
        try:
            found = recon_regular.regular(plan, asked=False)
        except recon_regular.Irregular as said:
            assert said.greatest > 0.08, seed
            if name in ("a recess", "a niche", "a buttress", "a wide recess") and said.place:
                assert said.place.side == "n", seed
            continue
        assert found.greatest <= 0.1 and off(found.plan, plan) < 0.11, seed
        if there is None:
            assert [sharp(r) for r in shapely.get_rings(found.plan)] == [8, 8] and off(found.plan, built) < 0.08, seed
        else:
            assert found.plan.symmetric_difference(built).intersection(there.buffer(-0.02)).area < 0.35 * there.area, seed


@pytest.mark.parametrize("plan, shapes", [(TOWER, ["ellipse", "mixed", "mixed"]), (box(0, 0, 7, 5).difference(box(1, 1, 6, 4)), ["sides", "sides"]),
                                          (disc(3, 72).difference(disc(1.9, 72)), ["circle", "circle"]), (Polygon(L), ["sides"])])
def test_by_default_a_plain_plan_is_made_regular(plan, shapes):
    for seed in range(3):
        found = recon_regular.regular(rough(plan, 0.02, seed=seed), asked=False)
        assert [*found.shapes] == shapes and off(found.plan, plan) < 0.08 and found.greatest <= 0.1


def test_a_smooth_curve_is_not_for_what_has_straight_sides():
    """Not asked, a ring with straight sides never becomes a curve, however near it goes."""
    hall = box(0, 0, 4, 2.6).union(Polygon([(0, 0), (4, 0), (2, -0.35)]))
    for plan in (hall, octagon(1.6), box(0, 0, 3, 2).buffer(0.4)):
        for seed in range(4):
            try:
                assert "curve" not in recon_regular.regular(rough(plan, 0.025, seed=seed), asked=False).shapes
            except recon_regular.Irregular:
                pass
    k = np.radians(np.arange(360))
    far = 4 + 0.5 * np.cos(2 * k) + 0.35 * np.cos(3 * k + 1)
    egg = Polygon(np.column_stack([far * np.cos(k), far * np.sin(k)]))
    assert recon_regular.regular(rough(egg, 0.015), asked=False).shapes == ("curve",)


def test_where_a_plan_is_far_from_a_regular_shape():
    """On which side of the plan, and how many metres along it."""
    wall = box(0, 0, 8, 1)

    def place(plan, **more):
        with pytest.raises(recon_regular.Irregular) as said:
            recon_regular.regular(rough(plan, 0.01, **more), asked=False)
        return said.value

    fallen = wall.difference(Point(6, 1.1).buffer(0.35))  # a rounded hollow in the north side
    said = place(fallen)
    assert 0.15 < said.greatest < 0.35 and (said.place.side, said.place.end, said.place.ring, said.place.part) == ("n", "e", "", "")
    assert said.place.along == pytest.approx(2, abs=0.3) and (said.place.x, said.place.y) == pytest.approx((6, 0.8), abs=0.3)
    assert place(rotate(fallen, 90, origin=(0, 0))).place.side == "w"
    rooms = box(0, 0, 9, 5).difference(shapely.union_all([box(1, 1, 4, 4), box(5, 1, 8, 4).union(Point(6, 1).buffer(0.35))]))  # in the wall of a room
    said = place(rooms).place
    assert (said.ring, said.side, said.end) == ("e", "s", "w") and said.along == pytest.approx(1, abs=0.3)
    tower = disc(4, 144, (0, 0)).difference(disc(2.8, 144, (0, 0))).difference(Point(0, 4.1).buffer(0.35))
    said = place(tower).place  # of a curve: anticlockwise from the east
    assert (said.ring, said.side, said.end) == ("", "n", "") and said.along == pytest.approx(2 * math.pi, abs=0.4)
    two = shapely.union_all([wall, box(12, 0, 20, 1).difference(Point(14, 1.1).buffer(0.35))])
    assert place(two).place.part == "e"


def test_it_refuses_rather_than_invent():
    for seed in range(3):
        with pytest.raises(recon_regular.Irregular) as said:
            recon_regular.regular(rough(disc(1.5, 72), 0.2, within=0.3, seed=seed))  # a heap of stones
        assert said.value.greatest > 0.1
    # half the plan is gone: what is left has its own shape, and nothing is put where the rest was
    half = oval(5, 4.2).difference(oval(3.6, 2.8)).intersection(box(-9, -9, 1, 9))
    assert shapely.hausdorff_distance(recon_regular.regular(rough(half, 0.015)).plan, half) < 0.1


def test_it_does_not_take_long():
    import time

    start = time.perf_counter()
    recon_regular.regular(rough(TOWER, 0.025))
    assert time.perf_counter() - start < 6

"""A wall on the head of its remains, on walls made here: leaning, broken, with plants, curved."""
from __future__ import annotations

import numpy as np
import pytest

shapely = pytest.importorskip("shapely", minversion="2.1")
trimesh = pytest.importorskip("trimesh")
from shapely import affinity  # noqa: E402
from shapely.geometry import LineString, box  # noqa: E402

from ppg_blender_em import recon_head as rh  # noqa: E402
from ppg_blender_em import recon_shapes  # noqa: E402

TOP = 5.0


def ground(height, bounds, cell=rh.CELL) -> rh.Head:
    x0, y0, x1, y1 = bounds
    xs, ys = np.arange(x0 + cell / 2, x1, cell), np.arange(y0 + cell / 2, y1, cell)
    return rh.Head(height(*np.meshgrid(xs, ys)), x0, y0, cell)


def wall(x, y, lean=0.1, breach=True, crest=lambda x: 2 + 0.25 * np.sign(np.sin(3 * x)) + 0.1 * np.sin(11 * x)):
    """A wall 1 m thick along x from 0 to 10, its outer face (y = 0 at the ground) leaning in by ``lean`` a metre, with a breach from 4 to 6."""
    h = crest(x)
    out = np.clip(y / lean, 0, None) if lean else np.where(y >= 0, 99.0, 0)
    z = np.where(y <= 1.0, np.minimum(h, out), 0.0)
    z = np.where((x < 0) | (x > 10) | (breach & (x > 4) & (x < 6)), 0.0, z)
    return np.where(y < 0, 0.0, z)


BOUNDS = (-2, -2, 12, 3)
PLAN = box(0, 0, 10, 1)


def solid(shape) -> "trimesh.Trimesh":
    mesh = trimesh.Trimesh(*shape, process=False)
    assert mesh.is_watertight and mesh.is_winding_consistent and mesh.volume > 0 and len(mesh.split()) == 1
    return mesh


def across(shape, x: float, z: float) -> tuple[float, float]:
    """The front and the back of a shape along the line at ``x`` and ``z``."""
    a, b = np.moveaxis(trimesh.intersections.mesh_plane(trimesh.Trimesh(*shape, process=False), [1, 0, 0], [x, 0, 0]), 1, 0)
    on = (a[:, 2] - z) * (b[:, 2] - z) < 0
    y = a[on, 1] + (b - a)[on, 1] * (z - a[on, 2]) / (b - a)[on, 2]
    return y.min(), y.max()


def hides(head, within, shape):
    return rh.hidden(rh.faces(head, within), lambda o, w, reach: rh.struck(shape, o, w, reach))


def test_raster_of_a_mesh_and_its_heights():
    v = [[0, 0, 1], [2, 0, 1], [2, 2, 3], [0, 2, 3], [0, 0, 0], [2, 0, 0], [2, 2, 0]]
    head = rh.raster(v, [[0, 1, 2], [0, 2, 3], [4, 5, 6]], (-0.5, 0, 2, 2), 0.05)
    assert np.isnan(head.z[:, :9]).all()
    assert head.cleaned().at([[1.0, 1.0], [0.5, 1.5]]) == pytest.approx([2.0, 2.5], abs=1e-4)


def test_a_plant_and_a_hole_are_not_the_head():
    def height(x, y):
        z = wall(x, y, breach=False, crest=lambda x: np.full_like(x, 2.0))
        z = np.where(np.hypot(x - 3, y - 0.6) < 0.07, 3.4, z)
        return np.where(np.hypot(x - 7, y - 0.6) < 0.1, np.nan, z)
    head = ground(height, BOUNDS).cleaned()
    assert head.at([[3.0, 0.6], [7.0, 0.6]]) == pytest.approx([2.0, 2.0], abs=0.06)


def test_wall_stands_on_an_irregular_head_and_hides_nothing():
    head = ground(wall, BOUNDS).cleaned()
    shape, joint, _ = rh.standing(PLAN, TOP, head)
    mesh = solid(shape)
    whole = recon_shapes.prism(PLAN.buffer(0.1), 0, TOP)
    before, after = hides(head, PLAN.buffer(0.3), whole), hides(head, PLAN.buffer(0.3), shape)
    assert before["share"] > 0.85 and after["share"] < 0.02
    assert joint.gap[0] < 0.05 and joint.gap[1] < 0.15 and joint.overlap[0] < 0.12 and joint.aside[0] < 0.03
    # in the breach it comes down to the ground, which the old wall and the new one share
    assert mesh.bounds[0][2] == pytest.approx(-rh.SINK - rh.LIP, abs=0.01) and mesh.bounds[1][2] == TOP
    xs, ys = np.meshgrid(np.arange(0.0125, 10, 0.025), np.arange(0.0125, 1, 0.025))
    missing = float((TOP - wall(xs, ys))[(ys > 0.2)].sum() * 0.025**2)
    assert mesh.volume == pytest.approx(missing, rel=0.15)  # the new face is upright from the leaning one


def test_new_face_begins_on_the_old_one_and_is_never_further_out():
    head = ground(lambda x, y: wall(x, y, lean=0.15, breach=False), BOUNDS).cleaned()
    shape, _, sides = rh.standing(PLAN, TOP, head, upright=False)
    v = np.array(shape[0])
    front = v[(v[:, 1] < 0.6) & (v[:, 0] > 0.5) & (v[:, 0] < 9.5)]
    crest = 2 + 0.25 * np.sign(np.sin(3 * front[:, 0])) + 0.1 * np.sin(11 * front[:, 0])
    assert (front[:, 1] > 0.15 * crest - 0.06).mean() > 0.97  # the face leans in by 0.15 a metre
    assert (front[:, 1] > 0.15 * 1.55 - 0.05).all()


def test_a_wall_out_of_the_outline_goes_back_to_it_without_a_shelf():
    """The preserved face is 30 cm further out than the regular outline: flush at the head, on the outline above."""
    head = ground(lambda x, y: wall(x, y + 0.3, lean=0, breach=False, crest=lambda x: np.full_like(x, 2.0)), (-2, -2, 12, 3)).cleaned()
    shape, joint, sides = rh.standing(PLAN, TOP, head, upright=False)
    for x in (2.013, 5.013, 8.013):
        assert across(shape, x, 1.99)[0] == pytest.approx(-0.3, abs=0.03)
        assert across(shape, x, TOP - 0.1)[0] == pytest.approx(0.0, abs=0.01)
    tri = trimesh.Trimesh(*shape, process=False)
    out = tri.face_normals[(tri.triangles_center[:, 1] < 0.3) & (tri.triangles_center[:, 2] > 2.05) & (np.abs(tri.triangles_center[:, 0] - 5) < 4) & (tri.triangles_center[:, 2] < TOP - 0.01)]
    assert out[:, 2].max() < 0.5  # 30 degrees from upright at most: no shelf


def test_the_buried_face_follows_the_other_one():
    """Inside, the fill is as high as the head: there is no face there, and the thickness is held."""
    def height(x, y):
        z = np.where(y >= 0.3, 2.0, 0.0)
        return np.where((x < -1) | (x > 11), 0.0, z)
    shape, _, _ = rh.standing(PLAN, TOP, ground(height, (-2, -2, 12, 4)).cleaned(), upright=False)
    front, back = across(shape, 5.013, TOP - 0.1)
    assert front == pytest.approx(0.3, abs=0.03) and back == pytest.approx(1.3, abs=0.05)


def test_ring_with_noise():
    rng = np.random.default_rng(4)
    noise = rng.normal(0, 0.01, (520, 520))
    ring = recon_shapes.oval((0, 0), (5, 4.4), 30, 0.9)

    def height(x, y):
        r, a = np.hypot(x, y), np.arctan2(y, x)
        edge = shapely.contains_xy(ring.buffer(0.0), x, y) | shapely.contains_xy(ring.buffer(0.15), x, y) & (np.sin(3 * a) > 0)
        return np.where(edge & ~((a > 1) & (a < 1.4)), 1.5 + 0.3 * np.sin(5 * a), 0.0) + noise[:x.shape[0], :x.shape[1]] + 0 * r
    head = ground(height, (-6.5, -6.5, 6.5, 6.5)).cleaned()
    shape, joint, _ = rh.standing(ring, 4.0, head)
    solid(shape)
    assert len(shape[1]) <= rh.FACES
    after = hides(head, ring.buffer(0.4), shape)
    assert after["outside"] < 0.02 and after["inside"] < 0.02 and after["area"] > 50
    assert joint.gap[0] < 0.01


def test_one_outline_crossing_gaps_and_a_curve():
    path = LineString([(0, 0), (4, 0), (8, 2), (9, 6)]).buffer(0.4, cap_style="flat", join_style="mitre")

    def height(x, y):
        on = shapely.contains_xy(path, x, y) & ~((x > 5) & (x < 6.5))
        return np.where(on, 1.2, 0.02 * x)
    head = ground(height, (-2, -2, 11, 8)).cleaned()
    shape, _, _ = rh.standing(path, 3.0, head)
    solid(shape)
    assert hides(head, path.buffer(0.2), shape)["share"] < 0.02


def test_nothing_goes_below_the_lowest_and_remains_higher_than_the_top_are_said():
    head = ground(lambda x, y: wall(x, y, lean=0, crest=lambda x: np.where(x > 8, 6.0, 2.0)), BOUNDS).cleaned()
    shape, joint, _ = rh.standing(PLAN, TOP, head, lowest=0.5)
    assert np.array(shape[0])[:, 2].min() == 0.5 and joint.floats > 2 and joint.short > 2
    with pytest.raises(ValueError):
        rh.standing(PLAN, 1.0, ground(lambda x, y: 0 * x + 2, BOUNDS))


def test_rays():
    cube = recon_shapes.prism(box(0, 0, 1, 1), 0, 1)
    assert rh.struck(cube, [[-1, 0.5, 0.5], [-1, 0.5, 2], [0.5, 0.5, 0.5], [-3, 0.5, 0.5]], [[1, 0, 0]] * 4, 1.5).tolist() == [True, False, True, False]


def test_a_thin_wall_among_others_still_closes():
    """Where the edges looked for far from the outline would meet, they are looked for nearer."""
    plan = shapely.Polygon([(0, 0), (4, 0), (4, 0.3), (2.15, 0.3), (2.15, 3), (1.85, 3), (1.85, 0.3), (0, 0.3)])
    rng = np.random.default_rng(3)
    z = np.zeros((260, 320))
    yy, xx = np.mgrid[0:260, 0:320] * 0.025 + 0.0125
    inside = shapely.contains_xy(plan.buffer(0.04), xx - 1.5, yy - 1.5)
    z[inside] = 1.0
    z += 0.5 * (shapely.contains_xy(shapely.box(0.2, 0.45, 1.6, 0.9), xx - 1.5, yy - 1.5)) + rng.normal(0, 0.01, z.shape)
    head = rh.Head(z, -1.5, -1.5).cleaned()
    shape, joint, _ = rh.standing(plan, 2.5, head)
    import trimesh

    mesh = trimesh.Trimesh(*shape, process=False)
    assert mesh.is_watertight and 1.2 * plan.area < mesh.volume < 1.9 * plan.area


def flat(shape):
    """How much each triangle of a shape that is not level looks up or down."""
    tri = trimesh.Trimesh(*shape, process=False)
    return tri, np.abs(tri.face_normals[:, 2])


@pytest.mark.parametrize("out", [0.0, 0.3, 0.6])
def test_an_upright_wall_leaves_a_ledge_of_the_remains(out):
    """The preserved face is further out than the outline: the new one is upright on the outline, and the head before it stays in sight."""
    head = ground(lambda x, y: wall(x, np.where(y < 0.3, y + out, y), lean=0, breach=False), BOUNDS).cleaned()
    shape, joint, _ = rh.standing(PLAN, TOP, head)
    mesh = solid(shape)
    for x in (2.013, 5.013, 8.013):
        for z in (2.6, 3.5, TOP - 0.1):
            assert across(shape, x, z)[0] == pytest.approx(0.0, abs=0.02)
    assert joint.ledge[1] == pytest.approx(out, abs=0.05) and joint.hang[2] < 0.08 and joint.into < 0.02
    assert joint.gap[0] < 0.02
    tri, up = flat(shape)
    sides = (tri.triangles_center[:, 1] < 0.05) & (tri.triangles[:, :, 2].max(1) == TOP) & (tri.triangles[:, :, 2].min(1) < TOP)
    assert up[sides].max() < 1e-6 and mesh.bounds[0][1] > -0.02
    assert hides(head, PLAN.buffer(0.8), shape)["share"] < 0.02


def test_an_upright_wall_comes_in_where_the_remains_do_and_does_not_hang():
    """From 4 to 6.5 the preserved face is 30 cm further in: the new one goes there with it, upright all its height."""
    def height(x, y):
        z = np.where((y >= np.where((x > 4) & (x < 6.5), 0.3, 0.0)) & (y <= 1) & (x >= 0) & (x <= 10), 2.0, 0.0)
        return z
    head = ground(height, BOUNDS).cleaned()
    shape, joint, _ = rh.standing(PLAN, TOP, head)
    solid(shape)
    assert joint.hang[1] <= rh.HANG + 0.02 and joint.into == pytest.approx(0.25, abs=0.03)
    for x, y in ((1.013, 0.0), (5.213, 0.25), (9.013, 0.0)):
        for z in (2.3, TOP - 0.1):
            assert across(shape, x, z)[0] == pytest.approx(y, abs=0.03)
    tri, up = flat(shape)
    assert ((up < 1e-6) | (up > 0.2) | (tri.face_normals[:, 2] < 0)).mean() > 0.95
    assert hides(head, PLAN.buffer(0.3), shape)["share"] < 0.02


def test_an_upright_wall_on_a_leaning_face_hides_nothing():
    head = ground(lambda x, y: wall(x, y, lean=0.15), BOUNDS).cleaned()
    shape, joint, _ = rh.standing(PLAN, TOP, head)
    solid(shape)
    assert hides(head, PLAN.buffer(0.3), shape)["share"] < 0.02 and joint.hang[1] < 0.08


def test_an_upright_wall_keeps_half_of_its_thickness():
    """The remains are 30 cm thick under a wall of a metre: it does not go as thin as they are, and says how much it hangs."""
    head = ground(lambda x, y: np.where((y >= 0.35) & (y <= 0.65) & (x >= 0) & (x <= 10), 2.0, 0.0), BOUNDS).cleaned()
    shape, joint, _ = rh.standing(PLAN, TOP, head)
    solid(shape)
    front, back = across(shape, 5.013, 3.5)
    assert back - front == pytest.approx(0.5, abs=0.05) and 0.07 < joint.hang[1] < 0.17 and joint.into == pytest.approx(0.25, abs=0.04)


@pytest.mark.parametrize("upright", [True, False])
def test_a_room_that_touches_the_outside_at_a_corner(upright):
    plan = shapely.Polygon([(0, 0), (6, 0), (6, 4), (0, 4)], [[(0, 2), (1.5, 1), (3, 2), (1.5, 3)]])
    assert plan.is_valid
    head = ground(lambda x, y: np.where(shapely.contains_xy(plan, x, y), 1.5, 0.0), (-2, -2, 8, 6)).cleaned()
    solid(rh.standing(plan, 3.0, head, upright=upright)[0])


def bent(a):
    """The radius of the outer face of an old tower that is no circle: up to 45 cm out of one of 5 m, over some metres."""
    return 5 + 0.3 * np.sin(2 * a) + 0.15 * np.cos(3 * a)


def test_the_plan_goes_with_the_preserved_face_all_round():
    """The round plan given is moved onto the real edge, gaps included, without the zigzag of the stones, and a metre thick."""
    def height(x, y):
        r, a = np.hypot(x, y), np.arctan2(y, x)
        stones = 0.04 * np.sign(np.sin(40 * a))
        there = (r < bent(a) + stones) & (r > bent(a) - 1) & ~((a > 1.0) & (a < 1.3))
        return np.where(there, 2 + 0.2 * np.sin(7 * a), 0.0)
    head, given = ground(height, (-7, -7, 7, 7)).cleaned(), recon_shapes.oval((0, 0), (5, 5), 0, 1.0)
    plan = rh.followed(given, head)
    shape, joint, _ = rh.standing(plan, TOP, head, reach=rh.TRACED, hold=True)
    solid(shape)
    ring = np.array(plan.exterior.segmentize(0.1).coords)
    off = np.hypot(*ring.T) - bent(np.arctan2(*ring.T[::-1]))
    gone = np.abs(np.arctan2(*ring.T[::-1]) - 1.15) < 0.3  # there it goes from one end to the other
    assert np.median(np.abs(off)) < 0.04 and np.abs(off[~gone]).max() < 0.12 and np.abs(off).max() < 0.2
    assert joint.ledge[0] < 0.08 and joint.hang[1] < 0.1
    inner = np.array(plan.interiors[0].segmentize(0.1).coords)
    thick = shapely.distance(shapely.points(inner), plan.exterior)
    aside = np.abs(np.arctan2(*inner.T[::-1]) - 1.15) < 0.4
    assert thick[~aside].min() > 0.9 and thick.min() > 0.85 and thick.max() < 1.15
    bend = np.diff(np.unwrap(np.arctan2(*np.diff(np.array(plan.exterior.coords), axis=0).T[::-1])))
    assert np.abs(bend).max() < np.radians(25)  # no corner


def test_the_wall_is_thicker_where_its_preserved_inner_face_is_further_in():
    def height(x, y):
        r, a = np.hypot(x, y), np.arctan2(y, x)
        return np.where((r < 5) & (r > np.where(np.abs(a) < 0.6, 3.75, 4.0)), 2.0, 0.0)
    plan = rh.followed(recon_shapes.oval((0, 0), (5, 5), 0, 1.0), ground(height, (-7, -7, 7, 7)).cleaned())
    cut = lambda a: LineString([(2 * np.cos(a), 2 * np.sin(a)), (7 * np.cos(a), 7 * np.sin(a))]).intersection(plan).length  # noqa: E731
    assert cut(0.0) == pytest.approx(1.25, abs=0.06) and cut(2.5) == pytest.approx(1.0, abs=0.05)


def test_a_plan_on_the_edge_does_not_go_to_the_step_below():
    """A lower step 50 cm before the wall is no face of its head."""
    def height(x, y):
        r = np.hypot(x, y)
        return np.where((r < 5) & (r > 4), 2.0, np.where((r >= 5) & (r < 5.5), 1.3, 0.0))
    plan = rh.followed(recon_shapes.oval((0, 0), (5.1, 5.1), 0, 1.0), ground(height, (-7, -7, 7, 7)).cleaned())
    assert np.hypot(*np.array(plan.exterior.coords).T).max() < 5.06


def test_a_lip_over_the_air_is_no_wall():
    """The rim of a model goes out of the face, over the ground: the face is under it."""
    v = np.array([[0, 0, 0], [4, 0, 0], [4, 0, 2], [0, 0, 2], [0, 1, 0], [4, 1, 0], [4, 1, 2], [0, 1, 2], [0, -0.2, 2], [4, -0.2, 2],
                  [-1, -1, 0], [5, -1, 0], [5, 0, 0], [-1, 0, 0]], float)
    f = np.array([[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6], [3, 2, 6], [3, 6, 7], [0, 3, 7], [0, 7, 4], [1, 5, 6], [1, 6, 2], [8, 9, 2], [8, 2, 3], [10, 11, 12], [10, 12, 13]])
    head = rh.raster(v, f, (-1, -1, 5, 2)).cleaned()
    side = rh.traced(box(0, 0, 4, 1), head)[0]
    front = side.found & (side.n[:, 1] < -0.9) & (np.abs(side.p[:, 0] - 2) < 1)
    assert front.sum() > 10 and np.abs(side.edge[front]).max() < 0.05


def test_the_thickness_is_the_preserved_one():
    """Both faces of a wall that goes round are traced: thin where the survey has both faces near, as on either side where one is fallen or buried."""
    def height(x, y):
        r, a = np.hypot(x, y), np.arctan2(y, x)
        thick = np.where(a > 0, 0.8, 1.2)
        whole = np.where((r < 5) & (r > 5 - thick), 1.5, 0.0)
        fill = np.where(r <= 5 - thick, 1.1, whole)
        broken = np.abs(a - 1.5) < 0.4  # its inner half is as low as the fill
        return np.where(broken & (r < 4.6), 1.1, fill)
    head, told = ground(height, (-7, -7, 7, 7)).cleaned(), {}
    plan = rh.followed(recon_shapes.oval((0, 0), (5, 5), 0, 1.0), head, told=told)
    cut = lambda a: LineString([(2 * np.cos(a), 2 * np.sin(a)), (7 * np.cos(a), 7 * np.sin(a))]).intersection(plan).length  # noqa: E731
    assert [cut(a) for a in (0.7, 2.4, 1.5)] == pytest.approx([0.8] * 3, abs=0.06) and cut(-1.5) == pytest.approx(1.2, abs=0.06)
    assert 2.4 < told["joined"] < 4.5 and told["of"] > 24 and told["thick"][0] > 0.7 and told["thick"][2] < 1.3
    solid(rh.standing(plan, TOP, head, reach=rh.TRACED, hold=True)[0])


def test_each_face_of_a_straight_wall_is_traced():
    def height(x, y):
        return np.where((x > 0) & (x < 10) & (y > 0.15) & (y < 0.95), 2.0, 0.0)
    plan = rh.followed(PLAN, ground(height, BOUNDS).cleaned())
    assert plan.bounds == pytest.approx((0, 0.15, 10, 0.95), abs=0.07)


def missing(plan, height, top, cell=0.02):
    """What a solid up to ``top`` on ``plan`` is to have, in cubic metres: the middle of each cell, read of the ground."""
    x0, y0, x1, y1 = plan.bounds
    xs, ys = np.meshgrid(np.arange(x0 + cell / 2, x1, cell), np.arange(y0 + cell / 2, y1, cell))
    return float(np.clip(top - height(xs, ys), 0, None)[shapely.contains_xy(plan, xs, ys)].sum() * cell**2)


def test_a_thin_wall_is_no_plant():
    """25 cm thick: what is as thin as half the wall is taken off, not the wall."""
    plan, height = box(0, 0, 8, 0.25), lambda x, y: np.where((x > 0) & (x < 8) & (y > 0) & (y < 0.25), 2.0, 0.0)
    head = ground(height, (-1, -1, 9, 1.25))
    assert rh.plant(plan) == pytest.approx(0.12, abs=0.01) and rh.plant(PLAN) == rh.PLANT
    shape, joint, _ = rh.standing(plan, 4.0, head.cleaned(rh.plant(plan)))
    assert solid(shape).volume == pytest.approx(missing(plan, height, 4.0), rel=0.08) and joint.found > 0.8


def dome(x, y):
    return np.clip(3 - 0.12 * np.hypot(x, y)**2, 0, None)


@pytest.mark.parametrize("plan, height, bounds", [
    (shapely.Point(0, 0).buffer(5), dome, (-7, -7, 7, 7)),
    (shapely.Point(0, 0).buffer(5), lambda x, y: np.where((np.hypot(x, y) < 5) & (np.hypot(x, y) > 4), 2.0, 0.0), (-7, -7, 7, 7)),
    (box(0, 0, 8, 4), lambda x, y: np.where((x > 0) & (x < 8) & (y > 0) & (y < 4) & ~((x > 0.8) & (x < 7.2) & (y > 0.8) & (y < 3.2)), 2.0, 0.0), (-2, -2, 10, 6)),
    (box(0, 0, 10, 3), lambda x, y: np.where((x > 0) & (x < 10) & (y > 0) & (y < 3), 1.5 + 0.3 * np.sin(2 * x) * np.cos(3 * y), 0.0), (-2, -2, 12, 5)),
])
@pytest.mark.parametrize("upright", [True, False])
def test_the_underside_of_a_wide_plan_follows_what_is_under_it(plan, height, bounds, upright):
    shape, joint, _ = rh.standing(plan, 5.0, ground(height, bounds).cleaned(), upright=upright)
    assert solid(shape).volume == pytest.approx(missing(plan, height, 5.0), rel=0.05)


@pytest.mark.parametrize("remains", [[box(0, 0, 1, 1)], [box(0, 0, 2.4, 2.4)], [box(0, 0, 1.5, 1)], [box(0, 0, 1.5, 1), box(3, 0, 4.5, 1)]])
def test_compact_remains_are_seen_to_be_covered(remains):
    plan = box(0, 0, remains[-1].bounds[2], remains[-1].bounds[3])
    head = ground(lambda x, y: np.where(np.logical_or.reduce([shapely.contains_xy(p, x, y) for p in remains]), 1.2, 0.0), (-2, -2, 8, 5)).cleaned()
    within = shapely.union_all(remains).buffer(0.3)
    whole = recon_shapes.prism(plan.buffer(0.05), 0, 3)
    assert hides(head, within, whole)["share"] > 0.8
    shape, _, _ = rh.standing(plan, 3.0, head)
    assert hides(head, within, shape)["share"] < 0.02


def test_broken_ends_and_blocks_of_the_crest_are_not_covered_by_what_stands_on_them():
    """Short stumps in a long wall, and a crest of blocks up and down by 40 cm."""
    for height in (lambda x, y: np.where((y > 0) & (y < 1) & (x > 0) & (x < 10) & (x % 2 < 0.6), 1.5, 0.0),
                   lambda x, y: np.where((y > 0) & (y < 1) & (x > 0) & (x < 10), 1.5 + 0.4 * np.sign(np.sin(7 * x)), 0.0)):
        head = ground(height, BOUNDS).cleaned()
        shape, _, _ = rh.standing(PLAN, TOP, head)
        assert hides(head, PLAN.buffer(0.3), shape)["share"] < 0.02


def test_the_gap_at_the_foot_is_the_true_one():
    """Against the head as it is: the narrow joints the wall bridges are gaps."""
    def height(x, y):
        z = np.where((x > 0) & (x < 10) & (y > 0) & (y < 1), 2.0, 0.0)
        return np.where((x % 1.0 < 0.15) & (z > 0), 1.7, z)
    shape, joint, _ = rh.standing(PLAN, TOP, ground(height, BOUNDS).cleaned())
    assert 0.2 < joint.gap[1] < 0.32 and joint.gap[0] > 0.15


def test_no_level_of_a_wall_that_follows_crosses_itself():
    rng = np.random.default_rng(0)
    for k in range(25):
        w, d, t = rng.uniform(3, 7), rng.uniform(3, 6), rng.uniform(0.6, 1.2)
        plan = affinity.rotate(box(0, 0, w, d).difference(box(t, t, w - t, d - t)), rng.uniform(0, 90))
        push = rng.uniform(-0.3, 0.3, 2)
        turn = rng.uniform(0, 6.28, 2)
        real = affinity.translate(plan, *push)

        def height(x, y, real=real, turn=turn):
            return np.where(shapely.contains_xy(real, x, y), 1.5 + 0.3 * np.sin(3 * x + turn[0]) * np.cos(2 * y + turn[1]), 0.0)
        x0, y0, x1, y1 = plan.bounds
        shape, _, _ = rh.standing(plan, 4.0, ground(height, (x0 - 1.5, y0 - 1.5, x1 + 1.5, y1 + 1.5), 0.05).cleaned(), upright=False)
        mesh = solid(shape)
        for z in np.arange(1.95, 4, 0.05):
            rings = [shapely.Polygon(line[:, :2]) for line in mesh.section([0, 0, 1], [0, 0, z]).discrete]
            assert len(rings) == 2 and all(r.is_valid for r in rings), (k, z)


@pytest.mark.parametrize("thick, shoulder", [(2.0, 0.5), (1.0, 0.2), (1.0, 0.3), (3.0, 0.5)])
@pytest.mark.parametrize("higher", [0.4, 0.6, 1.0])
def test_the_core_may_stand_higher_than_the_facing(thick, shoulder, higher):
    """A facing robbed lower than its core: the new wall is as thick as its remains at their foot, not as the core."""
    def height(x, y):
        there = lambda by: (x > by) & (x < 8 - by) & (y > by) & (y < thick - by)  # noqa: E731
        return np.where(there(shoulder), 1.5 + higher, np.where(there(0), 1.5, 0.0))
    plan = box(0, 0, 8, thick)
    shape, joint, _ = rh.standing(plan, 4.0, ground(height, (-2, -2, 10, thick + 2)).cleaned())
    assert solid(shape).volume == pytest.approx(missing(plan, height, 4.0), rel=0.06) and joint.ledge[2] < 0.1 and joint.into < 0.05


def test_the_ledge_is_to_the_outermost_face():
    """The plan is that of the core: the facing is in sight before it, and is said."""
    def height(x, y):
        there = lambda by: (x > -by) & (x < 10 + by) & (y > -by) & (y < 1 + by)  # noqa: E731
        return np.where(there(0), 2.0, np.where(there(0.5), 1.3, 0.0))
    shape, joint, _ = rh.standing(PLAN, TOP, ground(height, (-3, -3, 13, 4)).cleaned())
    solid(shape)
    assert joint.ledge[0] == pytest.approx(0.5, abs=0.06) and joint.into < 0.05
    # another wall before it is not its ledge
    _, joint, _ = rh.standing(PLAN, TOP, ground(lambda x, y: np.where((y > 0) & (y < 1), 2.0, np.where((y < -0.4) & (y > -0.8), 1.5, 0.0)), BOUNDS).cleaned())
    assert joint.ledge[2] < 0.1


def ring_of(radius=5.0, inner=4.0):
    return lambda x, y: np.where((np.hypot(x, y) < radius) & (np.hypot(x, y) > inner), 2.0, 0.0)


def test_a_guide_too_far_from_the_remains_is_refused():
    with pytest.raises(ValueError, match="no plan on these remains"):
        rh.followed(recon_shapes.oval((1.5, 0), (5, 5), 0, 1.0), ground(ring_of(), (-8, -8, 8, 8)).cleaned())


def test_a_traced_plan_is_near_its_guide_or_refused():
    rng, refused = np.random.default_rng(0), 0
    real = box(0, 0, 7, 5).difference(box(0.9, 0.9, 6.1, 4.1))
    head = ground(lambda x, y: np.where(shapely.contains_xy(real, x, y), 2.0, 0.0), (-3, -3, 10, 8), 0.05).cleaned()
    for _ in range(40):
        guide = affinity.rotate(affinity.translate(real, *rng.uniform(-0.85, 0.85, 2)), rng.uniform(-6, 6))
        try:
            plan = rh.followed(guide, head)
        except ValueError as exc:
            assert "no plan on these remains" in str(exc)
            refused += 1
            continue
        assert plan.is_valid and shapely.hausdorff_distance(plan, guide) < rh.REACH + 0.4 and len(plan.interiors) == 1
        assert 0.59 < shapely.Polygon(plan.interiors[0]).area / shapely.Polygon(guide.interiors[0]).area < 1.46
    assert refused < 25


@pytest.mark.parametrize("half", [0.4, 0.6, 1.0])
def test_a_fallen_outer_half_is_joined_and_the_inner_face_stays_in_sight(half):
    """The outer half of the wall is gone to the ground along a sector: the plan goes on from its two sides, and the room keeps its wall."""
    def height(x, y):
        r, a = np.hypot(x, y), np.arctan2(y, x)
        return np.where((r < np.where(np.abs(a) < half, 4.45, 5.0)) & (r > 3.9), 2.0, 0.0)
    head, told = ground(height, (-7, -7, 7, 7)).cleaned(), {}
    plan = rh.followed(recon_shapes.oval((0, 0), (5, 5), 0, 1.1), head, told=told)
    shape, _, _ = rh.standing(plan, TOP, head, reach=rh.TRACED, hold=True)
    solid(shape)
    assert hides(head, shapely.Point(0, 0).buffer(5.3), shape)["inside"] < 0.02  # the break of the other half has the missing one against it
    cut = lambda a: LineString([(2 * np.cos(a), 2 * np.sin(a)), (7 * np.cos(a), 7 * np.sin(a))]).intersection(plan)  # noqa: E731
    assert all(cut(a).length == pytest.approx(1.1, abs=0.1) and cut(a).bounds[2] / np.cos(a) == pytest.approx(5, abs=0.1) for a in (0.0, half / 2))
    assert told["fallen"] == pytest.approx(2 * half * 5, abs=1.7)


def test_an_outer_row_left_alone_is_still_the_outer_face():
    """The inner half is gone: the same thin head, but where the face of the wall goes on."""
    def height(x, y):
        r, a = np.hypot(x, y), np.arctan2(y, x)
        return np.where((r < 5 + 0.25 * np.cos(2 * a)) & (r > np.where(np.abs(a) < 0.8, 4.6, 4.0) + 0.25 * np.cos(2 * a)), 2.0, 0.0)
    told = {}
    plan = rh.followed(recon_shapes.oval((0, 0), (5, 5), 0, 1.0), ground(height, (-7, -7, 7, 7)).cleaned(), told=told)
    assert told["fallen"] == 0 and plan.exterior.distance(shapely.Point(5.25, 0)) < 0.08


@pytest.mark.parametrize("plan", [
    shapely.Polygon([(0, 0), (6, 0), (6, 1), (1, 1), (1, 5), (0, 5)]), box(0, 0, 8, 1).union(box(3.5, -3, 4.5, 0)),
    box(0, 0, 6, 5).difference(box(1, 1, 5, 4)), LineString([(x, 0.6 * np.sin(x)) for x in np.arange(0, 9, 0.3)]).buffer(0.5, cap_style="flat")])
def test_the_thickness_told_is_that_of_the_wall(plan):
    x0, y0, x1, y1 = plan.bounds
    head, told = ground(lambda x, y: np.where(shapely.contains_xy(plan, x, y), 2.0, 0.0), (x0 - 2, y0 - 2, x1 + 2, y1 + 2)).cleaned(), {}
    rh.followed(plan, head, told=told)
    assert 0.85 < told["thick"][0] and told["thick"][1] == pytest.approx(1, abs=0.06) and told["thick"][2] < 1.2


def foot(shape, plan, height, found=lambda x, y: np.ones(len(x), bool)):
    """How far the lower edge of a solid is under the stone 3.5 cm within its face, every centimetre along a straight front from x = 0.3 to 9.7."""
    x = np.arange(0.3, 9.7, 0.01)
    mesh = trimesh.Trimesh(*shape, process=False)
    v = mesh.vertices[(np.abs(mesh.vertices[:, 1]) < 0.02) & (mesh.vertices[:, 2] < TOP - 0.1)]
    v = v[np.argsort(v[:, 0])]
    return height(x, np.full(len(x), 0.035)) - np.interp(x, v[:, 0], v[:, 2])


@pytest.mark.parametrize("by", [0.1, 0.2])
def test_the_joint_is_measured_all_along(by):
    """A crest up and down by so much in half a metre, with stones of a hand: not only where the underside was set."""
    def height(x, y):
        return np.where((x > 0) & (x < 10) & (y > 0) & (y < 1), 2.0 + by * np.sin(9 * x) + 0.4 * by * np.sign(np.sin(11 * x)), 0.0)
    shape, joint, _ = rh.standing(PLAN, TOP, ground(height, BOUNDS).cleaned())
    into = foot(shape, PLAN, height)
    assert joint.overlap[0] == pytest.approx(np.percentile(np.maximum(into, 0), 95), abs=0.02) and joint.overlap[1] == pytest.approx(into.max(), abs=0.05)


def test_a_wall_over_nothing_is_no_gap():
    """The plan is 5 cm out of the remains, as a traced one may be."""
    _, joint, _ = rh.standing(box(0, -0.05, 10, 1.05), TOP, ground(lambda x, y: np.where((x > 0) & (x < 10) & (y > 0) & (y < 1), 2.0, 0.0), BOUNDS).cleaned())
    assert joint.gap[1] < 0.1


def test_the_thinnest_stretch_says_what_a_plant_is():
    plan = box(0, 0, 5, 1.2).union(box(5, 0, 8, 0.2))
    height = lambda x, y: np.where(shapely.contains_xy(plan, x, y), 2.0, 0.0)  # noqa: E731
    assert rh.plant(plan) == pytest.approx(0.1, abs=0.02)
    shape, _, _ = rh.standing(plan, 4.0, ground(height, (-1, -1, 9, 2.2)).cleaned(rh.plant(plan)))
    assert solid(shape).volume == pytest.approx(missing(plan, height, 4.0), rel=0.06)


@pytest.mark.parametrize("gone", [0.3, 0.36, 0.5])
def test_the_inner_face_of_a_wall_that_lost_its_outer_part_is_not_covered(gone):
    """Less than a third is gone, or about as much as the edge is looked for from a plan on the remains, or a half."""
    def height(x, y):
        r, a = np.hypot(x, y), np.arctan2(y, x)
        return np.where((r < np.where(np.abs(a) < 0.6, 5 - gone, 5.0)) & (r > 4.0), 2.0, 0.0)
    head = ground(height, (-7, -7, 7, 7)).cleaned()
    plan = rh.followed(recon_shapes.oval((0, 0), (5, 5), 0, 1.0), head)
    shape, _, _ = rh.standing(plan, TOP, head, reach=rh.TRACED, hold=True)
    solid(shape)
    assert hides(head, shapely.Point(0, 0).buffer(5.3), shape)["inside"] < 0.04


def test_a_straight_wall_that_lost_half_of_its_thickness_stays_straight():
    def height(x, y):
        return np.where((x > 0) & (x < 10) & (y < 1) & (y > np.where((x > 4) & (x < 7), 0.55, 0.0)), 2.0, 0.0)
    plan = rh.followed(PLAN, ground(height, BOUNDS).cleaned())
    assert shapely.hausdorff_distance(plan, PLAN, densify=0.05) < 0.12


def test_a_wall_set_back_on_its_foundation_is_not_covered():
    """The plan is that of the foundation, half a metre high: the wall on it, taller, is its face."""
    def height(x, y):
        there = lambda by: (x > by) & (x < 10 - by) & (y > by) & (y < 1.6 - by)  # noqa: E731
        return np.where(there(0.25), 2.0, np.where(there(0), 0.5, 0.0))
    plan = box(0, 0, 10, 1.6)
    head = ground(height, (-2, -2, 12, 3.6)).cleaned()
    shape, joint, _ = rh.standing(plan, TOP, head)
    assert hides(head, plan.buffer(0.3), shape)["share"] < 0.03 and joint.ledge[0] < 0.1


def arc(x, y, start=10.0, end=350.0, inner=4.0, outer=5.0):
    a = np.degrees(np.arctan2(y, x)) % 360
    return np.where((np.hypot(x, y) < outer) & (np.hypot(x, y) > inner) & (a > start) & (a < end), 2.0, 0.0)


def bow(start, end, inner=4.0, outer=5.0):
    a = np.radians(np.linspace(start, end, 145))
    ray = np.column_stack([np.cos(a), np.sin(a)])
    return shapely.orient_polygons(shapely.Polygon(np.vstack([outer * ray, inner * ray[::-1]])))


AROUND = (-7, -7, 7, 7)


@pytest.mark.parametrize("upright", [True, False])
@pytest.mark.parametrize("start, end", [(45, 315), (10, 350), (2.5, 357.5), (80, 290)])
def test_a_curved_wall_of_more_than_half_a_round_is_whole(start, end, upright):
    """A place is beyond the corner a side begins at only when it is near it along the wall, not across the round."""
    plan, height = bow(start, end), lambda x, y: arc(x, y, start, end)
    head = ground(height, AROUND).cleaned()
    shape, _, _ = rh.standing(plan, 4.0, head, upright=upright)
    assert solid(shape).volume == pytest.approx(missing(plan, height, 4.0), rel=0.03 if upright else 0.05)
    assert hides(head, plan.buffer(0.3), shape)["share"] < 0.03


@pytest.mark.parametrize("plan", [shapely.Point(0, 0).buffer(4).union(box(3, -1.5, 6, 1.5)),  # a round plan with a wide arm
                                  shapely.Point(0, 0).buffer(5).difference(shapely.Point(0, 0).buffer(4)).difference(box(0, -1.5, 6, 1.5))])  # a round room with a wide door
def test_a_round_plan_with_an_arm_or_a_door_is_whole(plan):
    height = lambda x, y: np.where(shapely.contains_xy(plan, x, y), 2.0, 0.0)  # noqa: E731
    shape, _, _ = rh.standing(plan, 4.0, ground(height, (-7, -7, 8, 7)).cleaned())
    assert solid(shape).volume == pytest.approx(missing(plan, height, 4.0), rel=0.03)


@pytest.mark.parametrize("guide", [0.0, 0.3, 0.8])
def test_an_open_round_wall_is_traced_whole(guide):
    head = ground(arc, AROUND).cleaned()
    plan = rh.followed(bow(10, 350, 4 + guide, 5 + guide), head)
    shape, _, _ = rh.standing(plan, 4.0, head, reach=rh.TRACED, hold=True)
    real = bow(10, 350)
    assert plan.is_valid and solid(shape).volume == pytest.approx(missing(real, arc, 4.0), rel=0.06)


def test_an_open_round_wall_whose_outer_part_fell():
    def height(x, y):
        return np.where((np.abs(np.abs(np.arctan2(y, x)) - np.pi) < 0.4) & (np.hypot(x, y) > 4.7), 0.0, arc(x, y))
    head = ground(height, AROUND).cleaned()
    plan = rh.followed(bow(10, 350), head)
    shape, _, _ = rh.standing(plan, 4.0, head, reach=rh.TRACED, hold=True)
    real = bow(10, 350).difference(bow(180 - np.degrees(0.4), 180 + np.degrees(0.4), 4.7, 5.5))  # two thirds are left: it comes in there
    assert solid(shape).volume == pytest.approx(missing(real, height, 4.0), rel=0.06)


def test_the_partition_between_two_rooms_keeps_its_faces():
    """Its two faces are both inner ones: where the outer wall comes in, it does not go into the rooms."""
    plan = box(0, 0, 9, 5).difference(box(1, 1, 4, 4)).difference(box(5, 1, 8, 4))
    far = plan.difference(box(-1, -1, 10, 0.2))  # the south face is 20 cm in: the wall comes in there, with its inner face
    height = lambda x, y: np.where(shapely.contains_xy(far, x, y), 2.0, 0.0)  # noqa: E731
    head = ground(height, (-2, -2, 11, 7)).cleaned()
    for other in (False, True):
        ground_ = head if not other else ground(lambda x, y: np.where((x > 4.15) & (x < 4.85) & (y > 1) & (y < 4), 2.0, np.where((x > 4) & (x < 5) & (y > 1) & (y < 4), 0.0, height(x, y))), (-2, -2, 11, 7)).cleaned()
        _, _, sides = rh.standing(plan, 4.0, ground_, reach=rh.TRACED, hold=True)
        for s in sides[1:]:
            middle = (np.abs(s.p[:, 0] - 4.5) < 0.6) & (np.abs(s.p[:, 1] - 2.5) < 1)
            assert middle.any() and np.abs(s.edge[middle]).max() < 0.02


def test_a_pier_has_no_thickness():
    told = {}
    pier = box(0, 0, 1, 1)
    rh.followed(pier, ground(lambda x, y: np.where((x > 0) & (x < 1) & (y > 0) & (y < 1), 2.0, 0.0), (-2, -2, 3, 3)).cleaned(), told=told)
    assert told["thick"] is None


def test_the_remains_behind_a_facing_are_told():
    def height(x, y):
        there = lambda by: (x > by) & (x < 8 - by) & (y > by) & (y < 2 - by)  # noqa: E731
        return np.where(there(0.3), 2.3, np.where(there(0), 1.5, 0.0))
    _, joint, _ = rh.standing(box(0, 0, 8, 2), 4.0, ground(height, (-2, -2, 10, 4)).cleaned())
    assert joint.behind == pytest.approx((0.8, 0.3), abs=0.06)
    _, joint, _ = rh.standing(PLAN, TOP, ground(wall, BOUNDS).cleaned())
    assert joint.behind is None

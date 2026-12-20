"""A wall on the head of its remains, on walls made here: leaning, broken, with plants, curved."""
from __future__ import annotations

import numpy as np
import pytest

shapely = pytest.importorskip("shapely", minversion="2.1")
trimesh = pytest.importorskip("trimesh")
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
    assert before["share"] > 0.9 and after["share"] < 0.02
    assert joint.gap[1] < 0.02 and joint.overlap[0] < 0.06 and joint.aside[0] < 0.03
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
    _, up = flat(shape)
    assert ((up < 1e-6) | (up > 0.2)).mean() > 0.95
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
    assert thick.min() > 0.93 and thick.max() < 1.15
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

"""The sample of the preserved masonry and its tile: at true scale, courses level, without a seam, from the good part of the
wall only, and a reason in words when there is none. The walls are those of :mod:`walls`, whose pattern is known."""
from __future__ import annotations

import json
import re
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import walls
from walls import COURSE, STONE, alike, masonry, period, unit, wrap_visible

from ppg_blender_em import recon_look as look
from ppg_blender_em import recon_tile as quilt
from ppg_blender_em.recon import ReconError
from ppg_blender_em.scene import project_folders

TEXEL = 0.004


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    """A wall of 6 x 2.5 m with light falling off along it, its sample and its tile."""
    picture = masonry(6, 2.5, TEXEL) * np.linspace(1.1, 0.62, 1500)[None, :, None]
    chunk = walls.flat(tmp_path_factory.mktemp("plain"), picture, 6, 2.5, degrees=37)
    sample = look.sample(chunk, unit())
    return SimpleNamespace(chunk=chunk, sample=sample, tile=quilt.tile(sample, 7), picture=picture)


def test_the_sample_is_the_face_seen_straight_on_at_its_scale(plain):
    s = plain.sample
    assert s.usable and s.reason == "" and s.shape == "flat"
    assert s.image.dtype == np.uint8 and s.image.shape[:2] == s.mask.shape
    h, w = np.array(s.mask.shape) * s.mpp
    assert w == pytest.approx(6, abs=0.25) and h == pytest.approx(2.5, abs=0.25)
    assert s.mask.mean() > 0.85


def test_the_sample_is_as_fine_as_the_texture_and_not_finer(plain):
    assert plain.sample.mpp == pytest.approx(TEXEL, rel=0.05)


def test_the_sample_is_not_mirrored(plain):
    """It is the painted wall again, the light apart: as it is, not turned over."""
    s = plain.sample
    assert alike(s.image, plain.picture, s.mpp, TEXEL) > 0.8 > 0.5 > alike(s.image[:, ::-1], plain.picture, s.mpp, TEXEL)


@pytest.mark.parametrize("what", ["sample", "tile"])
def test_the_courses_keep_their_height(plain, what):
    picture = getattr(plain, what)
    mask = plain.sample.mask if what == "sample" else None
    assert period(picture.image, picture.mpp, COURSE, 0, mask=mask) == pytest.approx(COURSE, rel=0.03)
    assert period(picture.image, picture.mpp, COURSE, 0, times=4, within=0.06, mask=mask) == pytest.approx(COURSE, rel=0.01)


def test_the_tile_says_the_height_of_its_courses_and_holds_a_whole_number_of_them(plain):
    t = plain.tile
    assert t.course == pytest.approx(COURSE, rel=0.01)
    assert t.height_m / t.course == pytest.approx(round(t.height_m / t.course), abs=0.02)


def test_the_tile_is_as_wide_as_it_says_and_wide_enough(plain):
    t = plain.tile
    h, w = t.image.shape[:2]
    assert max(h, w) <= 2048
    assert (t.width_m, t.height_m) == (pytest.approx(w * t.mpp), pytest.approx(h * t.mpp))
    assert t.width_m >= 4 and t.height_m >= 1.5
    assert t.mpp >= plain.sample.mpp * 0.999


def test_the_light_is_evened_and_the_stones_keep_their_colour(plain):
    """The wall was painted with 1.8 times the light at one end: of that the sample keeps less than a tenth. The stones
    still differ among themselves as they were painted."""
    s = plain.sample
    g = walls.grey(s.image)
    ends = [np.median(g[:, a][s.mask[:, a]]) for a in (slice(50, 350), slice(-350, -50))]
    assert ends[0] / ends[1] == pytest.approx(1, abs=0.08)
    spread = cv2.resize(g, None, fx=0.04, fy=0.04, interpolation=cv2.INTER_AREA)[2:-2, 2:-2].std()
    paint = cv2.resize(walls.grey(masonry(6, 2.5, TEXEL)), None, fx=0.04, fy=0.04, interpolation=cv2.INTER_AREA)[2:-2, 2:-2].std()
    assert spread > 0.6 * paint


SEAM = 1.0
"""How much the edge of a tile may show: less than the line inside it that shows most (a bed joint, or a column where several
upright joints meet), which nobody takes for a seam. A picture that was only cut out of the wall shows 1.7 to 4 times as much as
that line, as there every stone is cut off, and its edge is seen at once; a tile is mostly at 0.4 to 0.8."""


def off_by(a: float, b: float, course: float) -> float:
    """How far apart two levels of courses are, whole courses apart."""
    return abs((a - b + course / 2) % course - course / 2)


def bed(image, mpp: float, course: float) -> float:
    """How far above the foot of a picture its bed joints are, measured apart from the module: the darkest rows."""
    rows = walls.grey(image).mean(1)[::-1]
    at = [rows[((np.arange(len(rows)) + 0.5) * mpp % course // 0.01).astype(int) == k].mean() for k in range(int(course / 0.01))]
    return (int(np.argmin(at)) + 0.5) * 0.01


def test_the_tile_says_where_the_courses_are_in_it_and_on_the_wall(plain):
    """So that those of a reconstruction go on from them. The wall stands from 100 to 102.5 m, a joint at
    its top."""
    t = plain.tile
    assert off_by(t.joint, bed(t.image, t.mpp, t.course), t.course) < 0.02
    assert 0 <= t.level < t.course and off_by(t.level, 102.5 % t.course, t.course) < 0.02


def test_the_level_of_the_courses_of_a_battered_tower(tmp_path):
    s = look.sample(walls.tower(tmp_path, masonry(2 * np.pi * 2.5, 3.0, TEXEL), 2.5, 3.0, 0.08), unit())
    t = quilt.tile(s, 3)
    assert off_by(t.level, 103.0 % t.course, t.course) < 0.025


def test_the_seam_is_not_more_visible_than_the_inside(plain):
    assert max(wrap_visible(plain.tile.image)) < SEAM
    assert min(wrap_visible(plain.sample.image[40:500, 40:1000])) > 1.5


def test_the_cuts_inside_are_not_more_visible_than_the_stones(plain):
    """Along the lines where the pieces meet the picture steps no more than 1.3 times as much as it does elsewhere: the
    joints and edges of the stones step 3 times as much as the mean."""
    t = plain.tile
    g = cv2.GaussianBlur(walls.grey(t.image), (0, 0), 1)
    step = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0)) + np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1))
    cuts = t.cuts
    assert 0.001 < cuts.mean() < 0.1
    assert step[cuts].mean() < 1.3 * step[~cuts].mean()


def test_the_cuts_go_along_the_joints(tmp_path):
    """Rubble, where a straight cut meets a stone everywhere: the cuts that leave a stone of two colours, away from any joint, are
    less than 20 cm for a square metre of wall (25 to 35 when only the colours are compared)."""
    s = look.sample(walls.flat(tmp_path, walls.rubble(4, 2.5, 0.005), 4, 2.5), unit())
    assert np.mean([walls.two_tone(quilt.tile(s, seed)) for seed in range(4)]) < 0.2


def test_the_scale_is_true_within_a_hundredth(tmp_path):
    """A regular bond: five stones and eight courses measure what they were built."""
    chunk = walls.flat(tmp_path, masonry(6, 3, TEXEL, jitter=0), 6, 3)
    s = look.sample(chunk, unit())
    assert period(s.image, s.mpp, STONE, 1, times=5, within=0.05, mask=s.mask) == pytest.approx(STONE, rel=0.01)
    assert period(s.image, s.mpp, COURSE, 0, times=8, within=0.05, mask=s.mask) == pytest.approx(COURSE, rel=0.01)
    t = quilt.tile(s, 1)
    assert period(t.image, t.mpp, STONE, 1, within=0.15) == pytest.approx(STONE, rel=0.01)


def test_the_same_twice_and_another_with_another_seed(plain):
    again = quilt.tile(look.sample(plain.chunk, unit()), 7)
    assert np.array_equal(again.image, plain.tile.image) and np.array_equal(again.height, plain.tile.height)
    assert not np.array_equal(quilt.tile(plain.sample, 8).image, plain.tile.image)


def test_the_height_map_is_light_and_has_the_joints_low(plain):
    t = plain.tile
    assert t.height.shape == t.image.shape[:2] and t.height.dtype == np.float32
    assert 0 <= t.height.min() and t.height.max() <= 1
    g = walls.grey(t.image)
    dark, light = g < np.percentile(g, 5), g > np.percentile(g, 60)
    assert t.height[dark].mean() < t.height[light].mean() - 0.2
    assert max(wrap_visible(t.height[..., None])) < SEAM


def test_pale_mortar_lies_low_when_the_model_says_so(plain):
    s = plain.sample
    pale = look.Sample(255 - s.image, s.mask, s.mpp, relief=None)
    joints = walls.grey(s.image) / 255
    deep = look.Sample(255 - s.image, s.mask, s.mpp, relief=(0.01 * joints).astype(np.float32))
    for made, low in ((pale, False), (deep, True)):
        t = quilt.tile(made, 1)
        g = walls.grey(t.image)
        assert (t.height[g > np.percentile(g, 97)].mean() < 0.3) == low


@pytest.mark.parametrize("wall", ["tall", "faint"])
def test_the_courses_go_on_from_one_end_of_the_tile_to_the_other(tmp_path, wall):
    """In strips a metre wide the bed joints lie on the same levels, also where the courses are high or hardly seen: the pieces
    move by whole courses. Free, they agree here to 0.5 and to 0.1 for one seed or another (1: all on one level)."""
    if wall == "tall":
        picture = masonry(5, 2.4, TEXEL, seed=5, course=0.4, stone=0.6)
    else:
        picture = masonry(5, 2.4, TEXEL, seed=8, jitter=0.3)
        picture = picture * 0.3 + cv2.GaussianBlur(picture, (0, 0), 30) * 0.7 + np.random.default_rng(1).normal(0, 9, picture.shape)
    s = look.sample(walls.flat(tmp_path, picture, 5, 2.4), unit())
    for seed in range(6):
        t = quilt.tile(s, seed)
        g = walls.grey(t.image)
        level = np.maximum(cv2.morphologyEx(g, cv2.MORPH_BLACKHAT, np.ones((int(0.05 / t.mpp) | 1, 1), np.uint8)), 0)
        turn, n = np.exp(2j * np.pi * np.arange(len(g)) * t.mpp / t.course), int(1 / t.mpp)
        strips = [(level[:, c:c + n].mean(1) - level[:, c:c + n].mean()) @ turn for c in range(0, g.shape[1] - n // 2, n)]
        assert abs(sum(strips)) / sum(map(abs, strips)) > 0.93, seed


def test_the_model_says_that_pale_mortar_lies_deep(tmp_path):
    """Pale joints 2 cm deep in a model fine enough to hold them: low in the height map; in a smooth one they are taken to stand out."""
    picture = (255 - walls.grey(masonry(2.4, 1.6, TEXEL, joint=0.03)))[..., None] * np.array([1.0, 0.95, 0.85])
    low = []
    for depth in (0.02, 0.0):
        folder = tmp_path / str(depth)
        folder.mkdir()
        joints = np.clip(walls.grey(cv2.GaussianBlur(picture, (0, 0), 2)) / 255 * 2 - 1, 0, 1)

        def where(u, v):
            at = np.clip(((1.6 - v) / TEXEL).astype(int), 0, joints.shape[0] - 1), np.clip((u / TEXEL).astype(int), 0, joints.shape[1] - 1)
            return np.column_stack([u, depth * joints[at], v])

        t = quilt.tile(look.sample(walls.site(folder, [(where, 2.4, 1.6, picture)], walls.box(0, 0, 0, 2.4, 0.6, 1.6), step=0.01, rough=0.001), unit()), 1)
        g = walls.grey(t.image)
        low.append(t.height[g > np.percentile(g, 95)].mean() < 0.3)
    assert low == [True, False]


def test_a_stone_that_stands_out_does_not_come_back_more_than_it_is(tmp_path):
    """One grey stone of 60 x 25 cm on 8 m²: of the tile it takes no larger a part than of the wall, over five seeds. By such a
    stone, at every metre, a repeated wall is known for one."""
    picture = walls.rubble(4, 2, 0.005)
    yy, xx = np.mgrid[0:400, 0:800]
    stone = np.maximum(np.abs(xx - 430) / 60, np.abs(yy - 210) / 25) < 1
    picture[stone] = picture[stone].mean(1, keepdims=True) * [1.0, 1.0, 0.97]
    s = look.sample(walls.flat(tmp_path, picture, 4, 2), unit())

    def share(image, mask) -> float:
        r, _, b = cv2.GaussianBlur(image, (0, 0), 2)[mask].astype(float).T
        return float((b > 0.88 * r).mean())

    tiles = [quilt.tile(s, seed).image for seed in range(5)]
    part = share(s.image, s.mask)
    assert part > 0.01
    assert np.mean([share(t, np.ones(t.shape[:2], bool)) for t in tiles]) < part


def test_the_tile_is_six_by_four_from_six_square_metres(tmp_path):
    t = quilt.tile(look.sample(walls.flat(tmp_path, masonry(3.4, 2.1, TEXEL), 3.4, 2.1), unit()), 1)
    assert t.width_m == pytest.approx(6, abs=0.15) and t.height_m == pytest.approx(4, abs=0.15)


@pytest.mark.parametrize("size", [0.8, 1.5, (3.0, 1.5)])
def test_a_tile_of_the_size_asked(plain, size):
    t = quilt.tile(plain.sample, 7, size_m=size)
    width, height = size if isinstance(size, tuple) else (size, size)
    assert t.width_m == pytest.approx(width, rel=0.02)
    assert abs(t.height_m - height) <= COURSE / 2 + 0.01
    assert max(wrap_visible(t.image)) < SEAM


def test_coordinates_of_a_map_lose_nothing(tmp_path, plain):
    """The same wall near the origin and at UTM coordinates with a northing of 4 500 km: the same picture."""
    chunk = walls.flat(tmp_path, plain.picture, 6, 2.5, degrees=37, origin=(0.0, 0.0, 0.0))
    here = look.sample(chunk, unit())
    assert here.image.shape == plain.sample.image.shape
    both = here.mask & plain.sample.mask
    assert np.abs(here.image.astype(int) - plain.sample.image)[both].mean() < 1.0


@pytest.mark.parametrize("ratio", [1.0, 0.85], ids=["round", "oval"])
def test_a_round_battered_tower_is_unrolled(tmp_path, ratio):
    radius, height, batter = 2.5, 3.0, 0.08
    th = np.linspace(0, 2 * np.pi, 2000)
    girth = np.linalg.norm(np.diff(np.column_stack([radius * np.cos(th), radius * ratio * np.sin(th)]), axis=0), axis=1).sum()
    stones = round(girth / STONE)
    picture = masonry(girth, height, TEXEL, stone=girth / stones, jitter=0)
    chunk = walls.tower(tmp_path, picture, radius, height, batter, ratio)
    s = look.sample(chunk, unit())
    assert s.usable and s.shape == "round"
    assert s.mask.shape[1] * s.mpp > 0.6 * min(girth, look.WINDOW_M[0])  # not one side of it only
    half = slice(int(s.mask.shape[0] * 0.35), int(s.mask.shape[0] * 0.65))  # the line round it is that of half its height
    assert period(s.image[half], s.mpp, girth / stones, 1, times=3, within=0.06, mask=s.mask[half]) == pytest.approx(girth / stones, rel=0.01 if ratio == 1 else 0.02)
    assert period(s.image, s.mpp, COURSE, 0, times=4, within=0.06, mask=s.mask) == pytest.approx(COURSE * np.hypot(1, batter), rel=0.01)
    assert alike(s.image, picture, s.mpp, TEXEL, turn=True) > max(0.7, 0.2 + alike(s.image[:, ::-1], picture, s.mpp, TEXEL, turn=True))
    t = quilt.tile(s, 3)
    assert t.course == pytest.approx(COURSE, rel=0.03) and max(wrap_visible(t.image)) < SEAM


def test_a_well_is_unrolled_as_seen_from_inside(tmp_path):
    picture = masonry(2 * np.pi * 1.5, 2.0, TEXEL)
    s = look.sample(walls.tower(tmp_path, picture, 1.5, 2.0, 0.0, inside=True), unit())
    assert s.usable and s.shape == "round"
    assert alike(s.image, picture, s.mpp, TEXEL, turn=True) > max(0.7, 0.2 + alike(s.image[:, ::-1], picture, s.mpp, TEXEL, turn=True))


def test_courses_that_climb_are_levelled(tmp_path):
    """A wall that follows the ground, 6 cm up for each metre: level in the tile, and as high as they are."""
    flat = masonry(6, 3.2, TEXEL)
    turn = np.array([[1, 0, 0], [-0.06, 1, 0]], np.float32)
    s = look.sample(walls.flat(tmp_path, cv2.warpAffine(flat.astype(np.float32), turn, (1500, 800))[:700], 6, 2.8), unit())
    t = quilt.tile(s, 4)
    assert t.course == pytest.approx(COURSE, rel=0.03)
    ends = [period(t.image, t.mpp, COURSE, 0, times=2), wrap_visible(t.image)[0]]
    assert ends[0] == pytest.approx(COURSE, rel=0.03) and ends[1] < SEAM
    rows = walls.grey(t.image).mean(axis=1)
    assert rows.std() > 0.6 * walls.grey(flat).mean(axis=1).std()  # the bed joints show in the mean of a whole row


def test_a_texture_in_pages(tmp_path):
    """The faces of the right half on a second page."""
    from pyarchinit_photogrammetry.io.mesh_ply import read_mesh, write_mesh

    picture = masonry(4, 2, TEXEL)
    chunk = walls.flat(tmp_path, picture, 4, 2)
    path = chunk.product_path("model")
    mesh = read_mesh(path)
    right = mesh.texcoords[:, 0::2].mean(1) > 0.5
    cv2.imwrite(str(chunk.data_dir / "model_texture_1.jpg"), picture[:, ::-1, ::-1].astype(np.uint8))
    mesh.texcoords[right, 0::2] = 1 - mesh.texcoords[right, 0::2]
    mesh.set_texture_files(["model_texture.jpg", "model_texture_1.jpg"])
    mesh.texnumber = right.astype(np.int32)
    write_mesh(path, mesh)
    s = look.sample(chunk, unit())
    assert s.usable and alike(s.image, picture, s.mpp, TEXEL) > 0.8


def test_a_square_pillar_is_not_a_round_tower(tmp_path):
    """Its four sides fit in a circle badly: one of them is taken, flat."""
    side, height = 1.6, 2.4
    pieces, faces, uvs, n = [], [], [], 0
    us, vs = np.linspace(0, side, 33), np.linspace(0, height, 49)
    f, uv = walls.grid(us, vs, lambda u, v: np.column_stack([u / side, v / height]))
    U, V = np.meshgrid(us, vs)
    for k in range(4):
        a = k * np.pi / 2
        p = np.column_stack([U.ravel() - side / 2, np.full(U.size, -side / 2) + np.random.default_rng(k).normal(0, .005, U.size)])
        p = p @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
        pieces.append(np.column_stack([p, V.ravel()]))
        faces.append(f + n)
        uvs.append(uv)
        n += U.size
    chunk = walls.chunk_of(tmp_path, np.vstack(pieces), np.vstack(faces), np.vstack(uvs), masonry(side, height, TEXEL),
                           walls.box(-side / 2, -side / 2, 0, side / 2, side / 2, height))
    s = look.sample(chunk, unit())
    assert s.usable and s.shape == "flat" and s.mask.shape[1] * s.mpp == pytest.approx(side, abs=0.15)


def test_a_hole_is_left_out(tmp_path):
    chunk = walls.flat(tmp_path, masonry(5, 2.5, TEXEL), 5, 2.5, hole=(2.0, 0.8, 2.8, 1.7))
    s = look.sample(chunk, unit())
    assert s.usable
    u, v = (np.arange(n) * s.mpp for n in s.mask.shape[::-1])
    middle = s.mask[int(len(v) * 0.40):int(len(v) * 0.60), int(len(u) * 0.43):int(len(u) * 0.53)]
    assert not middle.any() and s.mask.mean() > 0.7
    t = quilt.tile(s, 1)
    assert (t.image.max(axis=2) > 20).mean() > 0.995  # nothing of the hole in it
    assert period(t.image, t.mpp, COURSE, 0) == pytest.approx(COURSE, rel=0.03)


def test_what_no_photograph_sees_is_left_out(tmp_path):
    """The program gives one grey to the faces that no photograph sees, which its JPEG makes a little uneven; a wall of that grey alone says
    why it has no sample."""
    picture, box = masonry(5, 2.5, TEXEL), np.s_[int(0.8 / TEXEL):int(1.5 / TEXEL), int(2.0 / TEXEL):int(3.0 / TEXEL)]
    picture[box] = np.clip(np.random.default_rng(2).normal(127, 3, picture[box].shape), 0, 255).astype(np.uint8)
    s = look.sample(walls.flat(tmp_path, picture, 5, 2.5), unit())
    assert s.usable and 0.6 < s.mask.mean() < 0.93
    even = lambda x: (cv2.blur(np.ptp(x.astype(np.float32), axis=2), (15, 15)) < 6).mean()  # noqa: E731 - no colour, over some centimetres
    assert even(picture) > 0.03
    t = quilt.tile(s, 1)
    assert even(t.image) < 0.0005
    assert period(t.image, t.mpp, COURSE, 0) == pytest.approx(COURSE, rel=0.03)
    picture[:] = 127
    said = look.sample(walls.flat(tmp_path / "all", picture, 5, 2.5), unit())
    assert not said.usable and "non c'è una fotografia, o ha il grigio delle facce che nessuna foto vede" in said.reason


@pytest.mark.parametrize("sky", [(185, 251, 254), (200, 225, 250), (120, 170, 230)])
def test_the_sky_at_the_edge_is_left_out(tmp_path, sky):
    """The sky that a photograph leaves along the head of a wall, pale and nearly cyan, is no stone; a grey-blue stone is."""
    picture = masonry(5, 2.5, TEXEL)
    picture[:int(0.25 / TEXEL)] = sky
    stone = np.s_[int(1.2 / TEXEL):int(1.6 / TEXEL), int(2.0 / TEXEL):int(2.5 / TEXEL)]
    picture[stone] = picture[stone] * 0.15 + np.array([128, 142, 152]) * 0.85
    s = look.sample(walls.flat(tmp_path, picture, 5, 2.5), unit())
    assert s.usable
    t = quilt.tile(s, 1).image.astype(int)
    assert ((t[..., 2] > 1.12 * t[..., 0]) & (t[..., 2] > 170)).mean() < 0.0005


def test_the_vegetation_is_left_out(tmp_path):
    picture = masonry(6, 2.5, TEXEL)
    band = slice(int(2.2 / TEXEL), int(3.2 / TEXEL))
    picture[:, band] = walls.foliage(picture[:, band].shape[:2], TEXEL)
    s = look.sample(walls.flat(tmp_path, picture, 6, 2.5), unit())
    assert s.usable and 0.6 < s.mask.mean() < 0.88
    t = quilt.tile(s, 1)
    r, g, b = t.image.astype(int).transpose(2, 0, 1)
    assert ((g > r + 8) & (g > b + 8)).mean() < 0.001


def test_only_the_lit_half_of_a_wall_is_taken(tmp_path):
    picture = masonry(6, 2.5, TEXEL)
    picture[:, 750:] *= 0.36
    s = look.sample(walls.flat(tmp_path, picture, 6, 2.5), unit())
    assert s.usable
    half = s.mask.shape[1] // 2
    pad = int(0.15 / s.mpp)
    assert s.mask[:, pad:half - pad].mean() > 0.9 and s.mask[:, half + pad:].mean() < 0.02


def reason_of(chunk) -> str:
    s = look.sample(chunk, unit())
    assert not s.usable and s.reason
    with pytest.raises(ReconError) as caught:
        quilt.tile(s, 1)
    assert s.reason in str(caught.value)
    good, why = look.usable(chunk, unit())
    assert not good and why
    return s.reason


def test_a_wall_in_deep_shadow_says_so(tmp_path):
    assert "ombra" in reason_of(walls.flat(tmp_path, masonry(4, 2, TEXEL) * 0.16, 4, 2))


def test_a_wall_under_the_vegetation_says_so(tmp_path):
    assert "vegetazione" in reason_of(walls.flat(tmp_path, walls.foliage((500, 1000), TEXEL), 4, 2))


def test_a_wall_too_small_says_so(tmp_path):
    reason = reason_of(walls.flat(tmp_path, masonry(1.2, 0.45, TEXEL), 1.2, 0.45))
    assert "piccol" in reason and "0,6" in reason


def test_a_chunk_without_texture_says_so(tmp_path):
    assert "texture" in reason_of(walls.flat(tmp_path, masonry(2, 2, TEXEL), 2, 2, texture=False))


def test_without_a_model_it_says_so(tmp_path):
    chunk = walls.flat(tmp_path, masonry(2, 2, TEXEL), 2, 2)
    (chunk.data_dir / "model.ply").unlink()
    assert "non ha un modello" in reason_of(chunk) and "Costruisci modello" in reason_of(chunk)
    chunk.products.pop("model")
    assert "non ha un modello" in reason_of(chunk)


def test_a_texture_whose_file_is_gone_says_so(tmp_path):
    chunk = walls.flat(tmp_path, masonry(2, 2, TEXEL), 2, 2)
    (chunk.data_dir / "model_texture.jpg").unlink()
    assert "texture" in reason_of(chunk)


def test_photographs_too_coarse_say_so(tmp_path):
    assert "dettaglio" in reason_of(walls.flat(tmp_path, masonry(4, 2, 0.02), 4, 2))


def test_a_unit_without_an_outline_says_so(tmp_path):
    chunk = walls.flat(tmp_path, masonry(2, 2, TEXEL), 2, 2)
    s = look.sample(chunk, unit(us="77", node_uuid="u-77"))
    assert not s.usable and "1.USM77" in s.reason


def test_the_wall_beside_is_another_unit(tmp_path):
    """The wall goes on at both ends and above: only what the proxy holds is of this unit."""
    chunk = walls.flat(tmp_path, masonry(6, 3, TEXEL), 6, 3, degrees=37)
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    a = np.radians(37)
    v, f = walls.box(1.0, -0.02, 0, 4.0, 0.6, 2.0)
    write_mesh_ply(chunk.data_dir / "proxies" / "USM2.ply", v @ np.array([[np.cos(a), np.sin(a), 0], [-np.sin(a), np.cos(a), 0], [0, 0, 1]]) + walls.ORIGIN, f, double=True)
    s = look.sample(chunk, unit())
    assert s.mask.shape[1] * s.mpp == pytest.approx(3, abs=0.15) and s.mask.shape[0] * s.mpp == pytest.approx(2, abs=0.15)


def test_a_texture_larger_than_the_photographs_is_not_believed(tmp_path):
    """A picture of 8 mm a pixel written into an atlas of 2.7 mm: the sample goes back towards the 8 mm."""
    small = cv2.resize(masonry(4, 2, TEXEL).astype(np.float32), (500, 250), interpolation=cv2.INTER_AREA)
    blown = cv2.resize(small, (1500, 750), interpolation=cv2.INTER_CUBIC)
    s = look.sample(walls.flat(tmp_path, blown, 4, 2), unit())
    assert 0.005 <= s.mpp <= 0.009


def test_rubble_has_no_course_and_still_a_tile(tmp_path):
    s = look.sample(walls.flat(tmp_path, walls.rubble(4, 2.5, 0.005), 4, 2.5), unit())
    t = quilt.tile(s, 2)
    assert t.course is None and t.width_m > 2
    assert max(wrap_visible(t.image)) < SEAM


def test_a_small_sample_still_gives_a_wide_tile(tmp_path):
    s = look.sample(walls.flat(tmp_path, masonry(1.1, 1.0, TEXEL), 1.1, 1.0), unit())
    t = quilt.tile(s, 2)
    assert t.width_m >= 1.4 and t.course == pytest.approx(COURSE, rel=0.03)
    assert period(t.image, t.mpp, COURSE, 0) == pytest.approx(COURSE, rel=0.03)


def test_usable_is_quick_and_agrees(plain):
    look.usable(plain.chunk, unit())
    start = time.perf_counter()
    assert look.usable(plain.chunk, unit()) == (True, "")
    assert time.perf_counter() - start < 0.1  # a list asks again and again: nothing is read twice


def test_the_tile_is_saved_beside_the_survey(tmp_path, plain):
    folders = project_folders(tmp_path / "EMprogetto")
    path = quilt.save(plain.tile, folders, unit())
    assert path.parent == folders.survey / "looks" and re.fullmatch(r"1\.USM2-[0-9a-f]{8}\.jpg", path.name)
    back = cv2.imread(str(path))[..., ::-1]
    assert back.shape == plain.tile.image.shape and np.abs(back.astype(int) - plain.tile.image).mean() < 5
    said = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    assert said["unit"] == "1.USM2" and said["date"]
    assert (said["course_m"], said["joint_m"], said["level_m"]) == (plain.tile.course, plain.tile.joint, plain.tile.level)
    assert said["width_m"] == pytest.approx(plain.tile.width_m, abs=1e-4) and said["metres_per_pixel"] == pytest.approx(plain.tile.mpp)
    relief = cv2.imread(str(path.parent / said["height_map"]), cv2.IMREAD_UNCHANGED)
    assert relief.shape == back.shape[:2] and relief.dtype == np.uint16
    text = path.with_suffix(".json").read_text(encoding="utf-8")
    assert str(tmp_path) not in text and "4500" not in text and "300000" not in text and "Saggio" not in text  # no path, no place, no name of the project
    before = sorted(p.name for p in path.parent.iterdir())
    assert quilt.save(plain.tile, folders, unit()) == path and sorted(p.name for p in path.parent.iterdir()) == before


def test_the_name_of_a_unit_never_leaves_the_folder(tmp_path, plain):
    folders = project_folders(tmp_path / "EMprogetto")
    u = unit()
    u.name = "../../1.USM:2"
    assert quilt.save(plain.tile, folders, u).parent == folders.survey / "looks"


def test_a_long_name_of_a_unit_is_cut(tmp_path, plain):
    folders, u = project_folders(tmp_path / "EMprogetto"), unit()
    u.name = "Muro perimetrale à est " * 20
    path = quilt.save(plain.tile, folders, u)
    assert path.exists() and len(path.name.encode("utf-8")) < 100
    assert json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))["unit"] == u.name
    u.name += "2"
    assert quilt.save(plain.tile, folders, u) != path  # another unit, another file


def test_the_progress_is_told_and_may_stop_it(plain):
    from pyarchinit_photogrammetry.core.progress import Cancelled, Progress

    told = []
    look.sample(plain.chunk, unit(), progress=lambda f, m: told.append(f))
    assert told and told == sorted(told) and told[-1] == 1.0
    stop = Progress()
    stop.cancel()
    with pytest.raises(Cancelled):
        look.sample(plain.chunk, unit(), progress=stop)

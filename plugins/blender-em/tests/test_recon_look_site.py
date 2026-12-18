"""What enters the sample of a masonry on a real excavation: only the unit - not the earth at its foot or under it, nor another unit
before it or beside it -, its best face, at its scale on a high tower too; and files that do not read."""
from __future__ import annotations

import numpy as np
import pytest
import walls
from walls import STONE, masonry, period, unit

from ppg_blender_em import recon_look as look

TEXEL = 0.004


def size(s) -> tuple[float, float]:
    """The width and height in metres of what is good in a sample."""
    yx = np.argwhere(s.mask)
    h, w = (np.ptp(yx, axis=0) + 1) * s.mpp
    return w, h


# -- only the unit -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("steep", [30, 45])
def test_the_earth_that_slopes_at_the_foot_is_left_out(tmp_path, steep):
    """Debris against the wall up to 1.2 m: the last 35 cm of it before the face are as near as a stone out of line."""
    a = np.radians(steep)
    long = 1.2 / np.sin(a)
    bank = (lambda u, v: np.column_stack([u, (v - long) * np.cos(a), v * np.sin(a)]), 4, long, walls.earth(4, long, TEXEL))
    chunk = walls.site(tmp_path, [(walls.upright(0, 0, 1.2), 4, 1.8, masonry(4, 1.8, TEXEL)), bank], walls.box(0, -0.02, 0, 4, 0.6, 3))
    s = look.sample(chunk, unit())
    assert s.usable and walls.red(s) < 0.002
    assert size(s)[1] == pytest.approx(1.8, abs=0.15)


def section(tmp_path):
    """Masonry from 1.5 to 3 m, and under it the earth of the section in the same plane."""
    return walls.site(tmp_path, [(walls.upright(0, 0, 1.5), 4, 1.5, masonry(4, 1.5, TEXEL)), (walls.upright(0, 0, 0), 4, 1.5, walls.earth(4, 1.5, TEXEL))],
                      walls.box(0, -0.02, 1.5, 4, 0.6, 3))


def test_the_earth_under_the_wall_is_left_out(tmp_path):
    s = look.sample(section(tmp_path), unit())
    assert s.usable and walls.red(s) < 0.002 and size(s)[1] == pytest.approx(1.5, abs=0.12)


def test_a_drawing_in_plan_has_no_heights_and_asks_for_the_proxy(tmp_path):
    chunk = section(tmp_path)
    chunk.meta["proxies"] = []
    walls.in_plan(chunk, [(0, -0.02), (4, -0.02), (4, 0.6), (0, 0.6)])
    s = look.sample(chunk, unit())
    assert not s.usable and "proxy" in s.reason and "pianta" in s.reason
    assert look.usable(chunk, unit()) == (False, s.reason)


def test_a_drawing_in_plan_with_heights_will_do(tmp_path):
    chunk = section(tmp_path)
    chunk.meta["proxies"] = []
    walls.in_plan(chunk, [(0, -0.02, 1.5), (4, -0.02, 1.5), (4, 0.6, 3.0), (0, 0.6, 3.0)])
    s = look.sample(chunk, unit())
    assert s.usable and walls.red(s) < 0.002 and size(s) == (pytest.approx(4, abs=0.15), pytest.approx(1.5, abs=0.12))


@pytest.mark.parametrize("before", [0.08, 0.15, 0.30])
def test_a_lining_of_another_unit_is_left_out(tmp_path, before):
    """It stands before the left half of the wall, 8 to 30 cm."""
    chunk = walls.site(tmp_path, [(walls.upright(0, 0, 0), 5, 2.5, masonry(5, 2.5, TEXEL)), (walls.upright(0, -before, 0), 2.5, 2.5, walls.earth(2.5, 2.5, TEXEL))],
                       walls.box(0, 0, 0, 5, 0.6, 2.5), [("3", "USM", walls.box(0, -before, 0, 2.5, 0, 2.5))])
    s = look.sample(chunk, unit())
    assert s.usable and walls.red(s) < 0.002
    assert size(s)[0] == pytest.approx(2.5, abs=0.2)


def test_the_layers_dug_away_from_the_wall_take_nothing_of_it(tmp_path):
    """Their proxies still fill the trench, up to the face of the wall; that of the layer under it starts where it ends."""
    fill = [("5", "US", walls.box(0, -2, 0, 4, 0, 1.2)), ("6", "US", walls.box(0, -2, 1.2, 4, 0, 2.5)), ("7", "US", walls.box(-1, -2, -1, 5, 1, 0))]
    chunk = walls.site(tmp_path, [(walls.upright(0, 0, 0), 4, 2.5, masonry(4, 2.5, TEXEL))], walls.box(0, 0, 0, 4, 0.6, 2.5), fill)
    s = look.sample(chunk, unit())
    assert s.usable and s.mask.mean() > 0.85 and size(s)[0] == pytest.approx(4, abs=0.15)


def test_the_outline_is_followed_and_not_its_box(tmp_path):
    """A proxy of 4 x 1.2 m with a tower of 1.2 x 1.3 m at its left end, on a wall that goes on all round."""
    (av, af), (bv, bf) = walls.box(1, -0.02, 0.5, 5, 0.6, 1.7), walls.box(1, -0.02, 1.7, 2.2, 0.6, 3.0)
    chunk = walls.site(tmp_path, [(walls.upright(0, 0, 0), 6, 3.5, masonry(6, 3.5, TEXEL))], (np.vstack([av, bv]), np.vstack([af, bf + len(av)])))
    s = look.sample(chunk, unit())
    assert s.mask.sum() * s.mpp ** 2 == pytest.approx(4 * 1.2 + 1.2 * 1.3, rel=0.1)
    assert not s.mask[:s.mask.shape[0] // 3, s.mask.shape[1] // 2:].any()


def test_a_round_wall_ends_where_the_unit_ends(tmp_path):
    """A third of a tower is of the unit."""
    chunk = walls.tower(tmp_path, masonry(2 * np.pi * 2.5, 3, TEXEL), 2.5, 3.0, 0.0)
    from pyarchinit_photogrammetry.io.mesh_ply import write_mesh_ply

    a = np.radians(np.arange(20, 141, 5))
    ring = [np.column_stack([r * np.cos(a), r * np.sin(a)]) for r in (2.52, 1.9)]
    k, n = np.arange(len(a) - 1), len(a)
    v = np.vstack([np.column_stack([p, np.full(n, z)]) for z in (0.0, 3.0) for p in ring])
    quads = [(0, 1, 2 * n + 1, 2 * n), (n + 1, n, 3 * n, 3 * n + 1), (2 * n, 2 * n + 1, 3 * n + 1, 3 * n), (1, 0, n, n + 1)]
    f = np.vstack([np.column_stack([k + q[i] for i in t]) for q in quads for t in ((0, 1, 2), (0, 2, 3))])
    ends = np.array([(0, 2 * n, 3 * n), (0, 3 * n, n), (n - 1, 2 * n - 1, 4 * n - 1), (n - 1, 4 * n - 1, 3 * n - 1)])
    write_mesh_ply(chunk.data_dir / "proxies" / "USM2.ply", v + walls.ORIGIN, np.vstack([f, ends]), double=True)
    s = look.sample(chunk, unit())
    assert s.usable and s.mask.sum() * s.mpp ** 2 == pytest.approx(np.radians(120) * 2.5 * 3, rel=0.08)


def test_a_unit_drawn_on_an_elevation_is_as_large_as_its_drawing(tmp_path):
    """Also where the faces of the model are half a metre wide."""
    chunk = walls.site(tmp_path, [(walls.upright(0, 0, 0), 6, 3, masonry(6, 3, TEXEL))], walls.box(0, 0, 0, 1, 1, 1), step=0.5)
    chunk.meta["proxies"] = []
    walls.on_elevation(chunk, {"2": [(2.0, 0.5), (4.0, 0.5), (4.0, 2.0), (2.0, 2.0)]})
    s = look.sample(chunk, unit())
    assert s.usable and size(s) == (pytest.approx(2, abs=0.1), pytest.approx(1.5, abs=0.1))


def test_a_unit_drawn_upon_it_on_the_elevation_is_left_out(tmp_path):
    """The filling of a door, drawn over the wall it closes: 1.5 m of earth colour."""
    picture = masonry(6, 3, TEXEL)
    picture[-500:, 250:625] = walls.earth(1.5, 2, TEXEL)
    chunk = walls.site(tmp_path, [(walls.upright(0, 0, 0), 6, 3, picture)], walls.box(0, 0, 0, 1, 1, 1))
    chunk.meta["proxies"] = []
    walls.on_elevation(chunk, {"2": [(0, 0), (6, 0), (6, 3), (0, 3)], "3": [(1.0, 0), (2.5, 0), (2.5, 2), (1.0, 2)]})
    s = look.sample(chunk, unit())
    assert s.usable and walls.red(s) < 0.002
    assert s.mask.sum() * s.mpp ** 2 == pytest.approx(18 - 3, rel=0.1)


# -- its best face -----------------------------------------------------------------------------------------------------------------

def test_the_best_face_is_taken_and_not_the_first(tmp_path):
    """The long face is in the shadow but for 80 cm; the short one, round the corner, is all good."""
    dark = masonry(6, 2.5, TEXEL) * 0.2
    dark[200:425, 100:325] = masonry(6, 2.5, TEXEL)[200:425, 100:325]
    chunk = walls.site(tmp_path, [(walls.upright(0, 0, 0), 6, 2.5, dark), (walls.upright(6, 0, 0, 90), 3.5, 2.5, masonry(3.5, 2.5, TEXEL, seed=4))],
                       walls.box(0, 0, 0, 6, 3.5, 2.5))
    s = look.sample(chunk, unit())
    assert s.usable and s.mask.sum() * s.mpp ** 2 > 6


# -- its scale on a high tower -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ratio, batter", [(1.0, 0.10), (1.0, 0.12), (0.85, 0.10), (0.85, 0.12)])
def test_the_stones_of_a_high_battered_tower_are_as_wide_as_they_are(tmp_path, ratio, batter):
    """10 m high, good above 5 m only (the rest is under creepers). The picture is painted at half the height, so that up there
    each stone is narrower than it was painted."""
    radius, height, texel = 3.0, 10.0, 0.006
    th = np.linspace(0, 2 * np.pi, 2000)
    girth = np.linalg.norm(np.diff(np.column_stack([radius * np.cos(th), radius * ratio * np.sin(th)]), axis=0), axis=1).sum()
    stone = girth / round(girth / STONE)
    picture = masonry(girth, height, texel, stone=stone, jitter=0)
    low = slice(int(5.0 / texel), None)
    picture[low] = walls.foliage(picture[low].shape[:2], texel)
    s = look.sample(walls.tower(tmp_path, picture, radius, height, batter, ratio), unit())
    assert s.usable and s.shape == "round"
    rows = np.flatnonzero(s.mask.mean(1) > 0.5)
    mid = (rows[0] + rows[-1]) / 2
    assert np.ptp(rows) * s.mpp == pytest.approx(5, abs=0.4)
    strip = slice(int(mid - 0.6 / s.mpp), int(mid + 0.6 / s.mpp))
    true = stone * (radius - batter * 2.5) / radius  # at 7.5 m, the middle of what is good
    assert period(s.image[strip], s.mpp, true, 1, times=3, within=0.15, mask=s.mask[strip]) == pytest.approx(true, rel=0.03)


# -- files that do not read --------------------------------------------------------------------------------------------------------

def simple(tmp_path, **kw):
    return walls.site(tmp_path, [(walls.upright(0, 0, 0), 4, 2, masonry(4, 2, TEXEL))], walls.box(0, -0.02, 0, 4, 0.6, 2), **kw)


def refused(chunk) -> str:
    s = look.sample(chunk, unit())
    assert not s.usable and look.usable(chunk, unit()) == (False, s.reason)
    return s.reason


@pytest.mark.parametrize("what", ["empty", "truncated", "junk", "no faces"])
def test_a_proxy_that_does_not_read_names_its_file(tmp_path, what):
    chunk = simple(tmp_path)
    path = chunk.data_dir / "proxies" / "USM2.ply"
    data = path.read_bytes()
    path.write_bytes({"empty": b"", "truncated": data[:len(data) * 2 // 3], "junk": bytes(range(256)) * 9,
                      "no faces": b"ply\nformat ascii 1.0\nelement vertex 1\nproperty float x\nproperty float y\nproperty float z\nend_header\n0 0 0\n"}[what])
    assert "USM2.ply" in refused(chunk)
    walls.on_elevation(chunk, {"2": [(0, 0), (4, 0), (4, 2), (0, 2)]})
    assert look.sample(chunk, unit()).usable  # the drawing says it too


def huge_png() -> bytes:
    import struct
    import zlib

    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", 120000, 120000, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(b"\0" * 99)) + part(b"IEND", b"")


@pytest.mark.parametrize("what", ["empty", "truncated", "half", "enormous", "gone"])
def test_a_texture_that_does_not_read_names_its_file(tmp_path, what):
    chunk = simple(tmp_path)
    path = chunk.data_dir / "model_texture.jpg"
    if what == "gone":
        path.unlink()
    else:
        path.write_bytes({"empty": b"", "truncated": path.read_bytes()[:300], "half": path.read_bytes()[:path.stat().st_size // 2], "enormous": huge_png()}[what])
    reason = refused(chunk)
    assert "model_texture.jpg" in reason and ("manca" in reason) == (what == "gone")


@pytest.mark.parametrize("what", ["truncated", "empty"])
def test_a_model_cut_short_is_not_said_to_be_without_texture(tmp_path, what):
    chunk = simple(tmp_path)
    path = chunk.product_path("model")
    data = path.read_bytes()
    path.write_bytes(data[:len(data) // 2] if what == "truncated" else b"")
    reason = refused(chunk)
    assert path.name in reason and "non ha una texture" not in reason


def test_a_texture_that_repeats_is_wrapped(tmp_path):
    """Coordinates beyond 0-1, as some programs write them, are those of the picture laid again."""
    from pyarchinit_photogrammetry.io.mesh_ply import read_mesh, write_mesh

    chunk = simple(tmp_path)
    before = look.sample(chunk, unit())
    mesh = read_mesh(chunk.product_path("model"))
    mesh.texcoords = mesh.texcoords + np.tile([3.0, -2.0], 3).astype(np.float32)
    write_mesh(chunk.product_path("model"), mesh)
    after = look.sample(chunk, unit())
    assert after.usable and after.image.shape == before.image.shape
    assert np.abs(after.image.astype(int) - before.image)[before.mask & after.mask].mean() < 3


# -- which model a tile is of -------------------------------------------------------------------------------------------------------

def test_the_stamp_changes_with_the_files_and_holds_no_path(tmp_path):
    import os

    chunk = simple(tmp_path)
    first = look.stamp(chunk, unit())
    assert first == look.stamp(chunk, unit()) and "/" not in first
    texture = chunk.data_dir / "model_texture.jpg"
    os.utime(texture, ns=(1, 1))
    assert look.stamp(chunk, unit()) != first


# -- how fine it is ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("texel, low", [(0.004, False), (0.009, True)])
def test_a_coarse_sample_is_offered_and_says_so(tmp_path, texel, low):
    chunk = walls.flat(tmp_path, masonry(6, 3, texel), 6, 3)
    s = look.sample(chunk, unit())
    good, note = look.usable(chunk, unit())
    assert s.usable and s.reason == "" and good and note == s.note
    assert ("dettaglio basso" in note and "9 mm" in note) if low else note == ""


@pytest.mark.parametrize("width, small", [(6, False), (2.4, True)])
def test_a_small_sample_says_that_it_may_be_seen_to_repeat(tmp_path, width, small):
    chunk = walls.flat(tmp_path, masonry(width, 2, 0.004), width, 2)
    good, note = look.usable(chunk, unit())
    assert good and ("campione piccolo: la ripetizione può vedersi" in note) == small and look.sample(chunk, unit()).note == note


def test_the_pages_are_not_all_kept_in_memory(tmp_path, monkeypatch):
    """Six pages of 1.5 MB each with room for two: never more than that, and the same sample."""
    parts = [(walls.upright(k, 0, 0), 1, 2, masonry(1, 2, TEXEL, seed=k)) for k in range(6)]
    chunk = walls.site(tmp_path, parts, walls.box(0, -0.02, 0, 6, 0.6, 2))
    whole, most = look.sample(chunk, unit()), []
    monkeypatch.setattr(look, "PAGES_BYTES", 800_000)
    read = look._Pages.__getitem__

    def count(self, k):
        page = read(self, k)
        most.append(sum(p.nbytes for p in self.read.values()))
        return page

    monkeypatch.setattr(look._Pages, "__getitem__", count)
    s = look.sample(chunk, unit())
    assert most and max(most) <= 800_000 and np.array_equal(s.image, whole.image)


# -- asked by the pane ---------------------------------------------------------------------------------------------------------------

def test_a_program_that_keeps_the_faces_elsewhere_is_said_in_words(tmp_path, monkeypatch):
    """The faces of the model are read through a field of the program's reader that is not promised: without it, a reason, not a crash."""
    from pyarchinit_photogrammetry.io import mesh_ply

    class Other(mesh_ply.PlyMesh):
        def __getattribute__(self, name):
            if name == "_faces" and object.__getattribute__(self, "__dict__").get("ready"):
                raise AttributeError(name)
            return super().__getattribute__(name)

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.ready = True

    first, second = section(tmp_path / "a"), section(tmp_path / "b")
    monkeypatch.setattr(mesh_ply, "PlyMesh", Other)
    good, why = look.usable(first, unit())
    assert not good and "versione del programma" in why
    s = look.sample(second, unit())
    assert not s.usable and "versione del programma" in s.reason


def test_asking_whether_it_can_be_used_can_be_given_up(tmp_path):
    """The model is read in a thread the user may be waiting for: ``check`` is called while it is, and what it raises comes out; nothing
    is kept of a look that was given up."""
    chunk = section(tmp_path)

    class GivenUp(Exception):
        pass

    def check():
        raise GivenUp

    with pytest.raises(GivenUp):
        look.usable(chunk, unit(), check)
    assert look.usable(chunk, unit())[0] is True


def test_many_ask_at_once(tmp_path, monkeypatch):
    """The pane and a step ask together, and what is known is kept to 256 answers: no answer is lost to another thread's tidying."""
    import threading

    chunk = section(tmp_path)
    monkeypatch.setattr(look, "_look", lambda chunk, unit, check: object())
    monkeypatch.setattr(look, "_note", lambda found: "")
    stamps = iter(range(10**6))
    lock = threading.Lock()

    def stamp(chunk, unit):
        with lock:
            return next(stamps)

    monkeypatch.setattr(look, "_stamp", stamp)
    wrong = []

    def ask():
        try:
            for _ in range(3000):
                assert look.usable(chunk, unit()) == (True, "")
        except BaseException as exc:  # noqa: BLE001 - whatever it is, it is the failure
            wrong.append(exc)

    threads = [threading.Thread(target=ask) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert not wrong and len(look._KNOWN) <= 256


def test_an_answer_tidied_away_meanwhile_is_found_again(tmp_path, monkeypatch):
    """Between seeing that an answer is known and reading it, another thread may drop it as the oldest: it is read once, or found again."""
    from collections import OrderedDict

    class Tidied(OrderedDict):
        def __contains__(self, key):
            there = super().__contains__(key)
            if there:
                del self[key]  # as the other thread would, right now
            return there

    chunk = section(tmp_path)
    key = look._stamp(chunk, unit())
    monkeypatch.setattr(look, "_KNOWN", Tidied({key: (True, "già visto")}))
    assert look.usable(chunk, unit())[0] is True

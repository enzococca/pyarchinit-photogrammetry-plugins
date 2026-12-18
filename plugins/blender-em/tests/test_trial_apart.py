"""Two ways of telling a hypothesis from the remains in *Realistico* (``recon_aspect.APART``), both on by default: as pale as the remains
are seen to be and a step more ("a"), and a thin dark line where it meets them ("b"). With "" nothing of it is done.

    PPG_TEST_BLENDER=/path/to/blender pytest -q tests/test_trial_apart.py
"""
from __future__ import annotations

import math

import cv2
import numpy as np
import pytest
import walls
from studio import NO_BLENDER, blender_program
from test_blender_day import RENDER, dig  # noqa: F401 - the scene
from test_recon_look import unit

from ppg_blender_em import recon_aspect, recon_look, scene

blend = [pytest.mark.blender, pytest.mark.skipif(blender_program() is None, reason=NO_BLENDER)]


def lightness(rgb) -> float:
    return float(cv2.cvtColor(np.float32([[np.asarray(rgb, float) / 255]]), cv2.COLOR_RGB2LAB)[0, 0, 0])


def materials(dig) -> dict:  # noqa: F811
    return next(iter(scene.read_manifest(dig.folders.base)["looks"]["materials"].values()))


def test_both_are_on_by_default():
    assert recon_aspect.APART == "ab"


# -- how light the remains are ------------------------------------------------------------------------------------------------------

def test_the_lightness_of_all_the_masonry_of_the_unit(tmp_path):
    """Sun and shade: the median of both, not of the stretch the sample is of; without plants and what no photograph sees."""
    grey = np.empty((400, 1000, 3), np.float32)
    grey[:, :300], grey[:, 300:800], grey[:, 800:900], grey[:, 900:] = 80, 180, (40, 120, 40), 127
    grey += np.random.default_rng(1).normal(0, 4, grey.shape)
    grey[:, 900:] = 127
    chunk = walls.flat(tmp_path, grey, 5, 2, ground=False)
    assert recon_look.lightness(chunk, unit()) == pytest.approx(lightness((180, 180, 180)), abs=2)


def test_without_a_wall_there_is_none(tmp_path):
    chunk = walls.flat(tmp_path, np.full((400, 1000, 3), 127, np.float32), 5, 2, ground=False)
    assert recon_look.lightness(chunk, unit()) is None


# -- in Blender ---------------------------------------------------------------------------------------------------------------------

def shot(dig, name) -> np.ndarray:  # noqa: F811
    path = dig.tmp / f"{name}.png"
    dig.run(RENDER, engine="CYCLES", path=str(path), at=dig.at.tolist())
    return cv2.imread(str(path))[..., ::-1].astype(float)


up = lambda z: int(260 - (z - 1.25) * 200)  # noqa: E731 - the row of a height


@pytest.mark.parametrize("apart", ["", "a", "b", "ab"])
def test_what_the_manifest_says(dig, monkeypatch, apart):  # noqa: F811
    monkeypatch.setattr(recon_aspect, "APART", "")
    dig.show(True)  # the tile is there already when the way is chosen
    monkeypatch.setattr(recon_aspect, "APART", apart)
    times, was = [], recon_look.lightness
    monkeypatch.setattr(recon_look, "lightness", lambda *a: times.append(1) or was(*a))
    dig.show(True)
    dig.show(True)
    assert len(times) == ("a" in apart)  # measured once, and kept
    said = materials(dig)
    assert ("pale" in said) == ("a" in apart) and ("edge" in said) == ("b" in apart)
    assert dig.run("out = [[i.name for i in bpy.data.images if 'stacco' in i.name], bpy.data.objects['Muro'].data.attributes.get('ppg_look_edge') is not None]") == \
        ([["PPG stacco"], True] if "b" in apart else [[], False])
    dig.show(False)
    assert dig.run("out = [[i.name for i in bpy.data.images if 'stacco' in i.name], [a.name for a in bpy.data.objects['Muro'].data.attributes if 'ppg' in a.name]]") == [[], []]


test_what_the_manifest_says.pytestmark = [*test_what_the_manifest_says.pytestmark, *blend]


def lab(x):
    return cv2.cvtColor(np.float32([[x.reshape(-1, 3).mean(0) / 255]]), cv2.COLOR_RGB2LAB)[0, 0]


def test_it_is_a_step_paler_than_the_remains_as_they_are_seen(dig, monkeypatch):  # noqa: F811
    """The hue is that of the remains."""
    monkeypatch.setattr(recon_aspect, "APART", "a")
    dig.show(True)
    image = shot(dig, "a")
    (l0, a0, b0), (l1, a1, b1) = lab(image[up(1.4):up(0.2), 80:440]), lab(image[up(2.4):up(1.6), 80:440])
    assert l1 > l0 + 5 and np.hypot(a1, b1) < np.hypot(a0, b0)
    assert abs(math.degrees(math.atan2(b1, a1) - math.atan2(b0, a0))) < 8


def test_a_line_where_it_meets_the_remains(dig, monkeypatch):  # noqa: F811
    """Two or three centimetres, darker, all along the joint and nowhere else; no geometry, and gone when the model goes."""
    monkeypatch.setattr(recon_aspect, "APART", "")  # without it first
    dig.show(True)
    plain = shot(dig, "plain").mean(2)
    shape = dig.run("out = live['mesh_signature'](bpy.data.objects['Muro'])")
    dig.show(False)
    monkeypatch.setattr(recon_aspect, "APART", "b")
    dig.show(True)
    lined = shot(dig, "b").mean(2)
    assert dig.run("out = live['mesh_signature'](bpy.data.objects['Muro'])") == shape
    ratio = (lined / plain)[:, 70:450]
    rows = np.median(ratio, axis=1)
    dark = np.nonzero(rows < 0.8)[0]
    assert len(dark) and 0.015 <= len(dark) / 200 <= 0.04 and abs(dark.mean() - up(1.5)) < 8, dark  # 200 pixels a metre
    assert (ratio[int(dark.mean())] < 0.9).mean() > 0.9 and abs(np.median(ratio[up(2.4):up(1.6)]) - 1) < 0.05
    dig.run("for o in model(): o.hide_set(True)")
    dig.again()
    dig.again()
    assert dig.run("i = bpy.data.images.get('PPG stacco'); out = i is None or min(i.pixels[:]) > 0.9")


for f in (test_it_is_a_step_paler_than_the_remains_as_they_are_seen, test_a_line_where_it_meets_the_remains):
    f.pytestmark = [*getattr(f, "pytestmark", []), *blend]


def test_the_lightness_can_be_given_up(tmp_path, monkeypatch):
    """With the tile there already nothing else looks at *Annulla*."""
    from test_recon import site

    from ppg_blender_em import emjson

    em = site(tmp_path, units=(("1", "USM", "2"),))
    chunk = walls.flat(tmp_path, walls.masonry(4, 2, 0.005), 4, 2)
    chunk.meta["proxies"][0]["sito"] = "Prova"
    folders, unit_, known = scene.project_folders(emjson=em), emjson.load(em).units[0], {}
    from pyarchinit_photogrammetry.core.progress import Cancelled, as_progress

    monkeypatch.setattr(recon_aspect, "APART", "")  # the tile only
    recon_aspect._tile(chunk, folders, unit_, known, as_progress(None))
    monkeypatch.setattr(recon_aspect, "APART", "a")
    stopped = as_progress(None)
    stopped.cancel()
    with pytest.raises(Cancelled):
        recon_aspect._tile(chunk, folders, unit_, known, stopped)


@pytest.mark.parametrize("written", [b"not a picture", b""])
def test_a_tile_that_is_no_picture_is_left_to_blender(tmp_path, monkeypatch, written):
    """How light it is cannot be read from it: the material is told as without "a", and Blender says the tile is no picture."""
    from test_recon import site

    from pyarchinit_photogrammetry.core.progress import as_progress

    from ppg_blender_em import emjson

    em = site(tmp_path, units=(("1", "USM", "2"),))
    chunk = walls.flat(tmp_path, walls.masonry(4, 2, 0.005), 4, 2)
    chunk.meta["proxies"][0]["sito"] = "Prova"
    folders, unit_, known = scene.project_folders(emjson=em), emjson.load(em).units[0], {}
    monkeypatch.setattr(recon_aspect, "APART", "a")
    good = recon_aspect._tile(chunk, folders, unit_, known, as_progress(None))
    assert "pale" in good
    (folders.base / good["file"]).write_bytes(written)
    said = recon_aspect._tile(chunk, folders, unit_, known, as_progress(None))
    assert "pale" not in said and said["file"] == good["file"]


# a long strip of ground and walls on it, all in the material of "Muro"; what is worked out is counted
LINES = """
E = live["LOOKS"].blender_edge
def wall(name, x, y, long, low=-.5):
    v = [(x + a * long, y + b * .6, low + c * 2) for c in (0, 1) for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))]
    m = bpy.data.meshes.new(name); m.from_pydata(v, [], [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]); m.update()
    m.materials.append(bpy.data.objects["Muro"].material_slots[0].material)
    o = bpy.data.objects.new(name, m); o.location = at; bpy.context.scene.collection.objects.link(o); return o
def ground(long, threes=True):
    n = int(long); v = [(x, y, 0.001 * ((x * 7 + y) % 5)) for x in range(n + 1) for y in (20, 24, 28, 32)]
    f = [[4 * k + j, 4 * k + 4 + j, 4 * k + 5 + j, 4 * k + 1 + j] for k in range(n) for j in range(3)]
    f = [t for a, b, c, d in f for t in ((a, b, c), (a, c, d))] if threes else f
    m = bpy.data.meshes.new("Campo"); m.from_pydata(v, [], f); m.materials.append(photo()); m.update()
    o = bpy.data.objects.new("Campo", m); o["ppg_kind"], o["ppg_sha1"] = "survey", "x"; o.location = at; bpy.context.scene.collection.objects.link(o)
def photo():
    m = bpy.data.materials.new("foto"); m.use_nodes = True; m.node_tree.nodes.new("ShaderNodeVertexColor"); return m
def lined(*names):
    return [bpy.data.objects[n].data.attributes.get(E.AT) is not None for n in names]
def count():
    tree, line, put = E.BVHTree, E._line, E.put
    E.put = lambda *a: DONE.append("look") or put(*a)
    class Tree:
        FromPolygons = tree.FromPolygons
        @staticmethod
        def FromObject(o, *a): DONE.append("tree " + o.name); return tree.FromObject(o, *a)
    E.BVHTree = Tree; E._line = lambda o, m: DONE.append(o.name) or line(o, m)
DONE = bpy.app.driver_namespace.setdefault("done", [])
def done(looks=False):
    out = [d for d in DONE if looks or d != "look"]; DONE.clear(); return out
"""


@pytest.fixture
def lines(dig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(recon_aspect, "APART", "b")
    dig.show(True)
    return lambda code, **more: dig.run(LINES + code, at=dig.at.tolist(), **more)


def test_a_long_wall_takes_the_line_from_nobody(dig, lines):  # noqa: F811
    """One of 60 m has a coarser one, as wide as the others; one of 300 m none, and that is said."""
    lines("ground(320, threes=False); wall('A', 1, 21, 60); wall('B', 1, 25, 4); wall('C', 1, 29, 300); count()")
    for _ in range(3):
        dig.again()
    assert "C" not in lines("out = done()")  # not even followed
    assert lines("out = lined('Muro', 'A', 'B', 'C')") == [True, True, True, False]
    assert [s for s in lines("out = live['STATE']['said']") if "line of detachment" in s] == ["C is too large for a line of detachment"]
    wide = lines("""i = bpy.data.images[E.NAME]; p = __import__('numpy').array(i.pixels[:]).reshape(i.size[1], i.size[0], 4)[..., 0]; out = []
for n in ('A', 'B'):
    d = E._DONE[bpy.data.objects[n].name_full]; part = max((q[2] for q in d['parts']), key=lambda q: q.shape[1]); far = part[:, part.shape[1] // 2] / 255 * E.REACH
    out.append([part.shape[1], float(far.min()), float((far < .025).sum() * (60 if n == 'A' else 4) / part.shape[1])])""")
    assert wide[0][0] > 7000 and all(low < 0.01 and 0.03 < w < 0.07 for _, low, w in wide), wide


def test_a_long_rim_is_followed_in_little_memory(dig, lines):  # noqa: F811
    """A wall of 250 m beside the remains, its lower rim followed: what that takes grows with the rim, not with its square."""
    out = lines("""import tracemalloc
ground(262); c = wall('C', 1, 21.2, 250, low=0.2); bpy.context.view_layer.update()
models = E._known(live['AROUND'].models(bpy.context.scene)); tracemalloc.start()
line = E._line(c, models); out = [len(line), tracemalloc.get_traced_memory()[1]]; tracemalloc.stop()""")
    assert out[0] > 50000 and out[1] < 200e6, out


def test_the_rim_is_where_it_was(dig, lines):  # noqa: F811
    """Of a wall of 4 m, worked out as it was before it was made lighter."""
    out = lines("""import numpy as np
ground(20); c = wall('C', 1, 21.2, 4, low=0.2); bpy.context.view_layer.update()
v = np.array([c.matrix_world @ x.co for x in c.data.vertices]); rims = E._rims(c, v)
ends = E._along(rims[:, 0], rims[:, 1], 0.05)[::3]
old = []
for a, w in zip(rims[:, 0], rims[:, 1] - rims[:, 0]):
    long = np.linalg.norm(w); p = E._along(a[None], (a + w)[None]); t = (ends - a) @ w / max(long, 1e-9) ** 2
    on = t[(np.linalg.norm(ends - (a + t[:, None] * w), axis=1) < 1e-3) & (t > -1e-3) & (t < 1.001)]
    if len(on):
        old.append(p[np.abs(np.linspace(0, 1, len(p))[:, None] - on[None]).min(1) * long <= 0.026])
new = E._near_rims(rims, ends)
out = [len(np.vstack(old)), len(new), float(np.abs(np.vstack(old) - new).max())]""")
    assert out[0] > 500 and out[0] == out[1] and out[2] < 1e-9, out


def test_only_what_changed_is_worked_out_again(dig, lines):  # noqa: F811
    """The tree of the model once; of the hypotheses the one that moved, after it has stood still for a look."""
    lines("ground(20); wall('A', 1, 21, 4); wall('B', 1, 25, 4); count()")
    dig.again()
    dig.again()
    assert sorted(lines("out = done()")) == ["A", "B", "Muro", "tree Campo"]
    assert lines("""bpy.data.objects['A'].location.x += .5; bpy.context.view_layer.update(); done(); say = live['STATE']['said'].append; out = []
for k in range(4):
    E.put(bpy.context.scene, live['AROUND'].models(bpy.context.scene), live['mesh_signature'], say); out.append([done(), lined('A')])""") == \
        [[[], [True]], [["A"], [True]], [[], [True]], [[], [True]]]  # at the first it may be moving: the line it has stays
    dig.again()
    assert lines("out = done()") == []
    lines("bpy.data.objects['Campo'].location.z += .1")
    dig.again()
    dig.again()
    assert sorted(lines("out = done()")) == ["A", "B", "Muro", "tree Campo"]
    dig.show(False)
    assert lines("out = len(E._MODELS)") == 0  # a model of millions of faces takes a gigabyte


def test_many_are_worked_out_a_few_at_a_time(dig, lines):  # noqa: F811
    lines("ground(20); [wall(n, 1 + 3 * k, 21, 2) for k, n in enumerate('ABCD')]; count(); E.BUDGET = -1")
    for _ in range(9):
        dig.again()
    looks = " ".join(n for n in lines("out = done(looks=True)") if not n.startswith("tree")).split("look")
    each = [len(x.split()) for x in looks]
    assert max(each) == 1 and sum(each) == 5 and each[-1] == 0, each  # the window is never still for longer than one takes
    assert lines("out = lined(*'ABCD', 'Muro')") == [True] * 5


def test_the_line_comes_back_with_a_mesh_that_came_in_again(dig, lines):  # noqa: F811
    """The same shape from its file: nothing to work out, its corners only are told again."""
    lines("""count(); o = bpy.data.objects['Muro']; c = o.copy(); c.data = o.data.copy()
for n in (E.AT, E.IN): c.data.attributes.remove(c.data.attributes[n])
live['_swap_mesh'](o, c); assert lined('Muro') == [False]""")
    dig.again()
    assert lines("out = lined('Muro'), done()") == [[True], []]


def test_the_picture_is_in_the_file_of_the_scene(dig, lines):  # noqa: F811
    look = "i = bpy.data.images[E.NAME]; out = [list(i.size), min(i.pixels[:]), i.colorspace_settings.name, sum(i.pixels[:]), lined('Muro')]"
    before = lines(look)
    assert before[1] < 0.1 and before[2] == "Non-Color"
    path = str(dig.tmp / "scena.blend")
    dig.run("bpy.ops.wm.save_as_mainfile(filepath=path, check_existing=False)", path=path)
    dig.run("bpy.ops.wm.open_mainfile(filepath=path)", path=path)
    lines("count()")
    assert lines(look) == before
    dig.again()
    dig.again()
    assert lines("out = done()") == [] and lines(look) == before


for f in (test_a_long_rim_is_followed_in_little_memory, test_the_rim_is_where_it_was, test_a_long_wall_takes_the_line_from_nobody, test_only_what_changed_is_worked_out_again, test_many_are_worked_out_a_few_at_a_time,
          test_the_line_comes_back_with_a_mesh_that_came_in_again, test_the_picture_is_in_the_file_of_the_scene):
    f.pytestmark = [*getattr(f, "pytestmark", []), *blend]

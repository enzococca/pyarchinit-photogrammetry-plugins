"""Two ways of telling a hypothesis from the remains, on trial (``recon_aspect.APART``): as pale as the remains are seen to be and a step more
("a"), and a thin dark line where it meets them ("b"). With "", the one that is on, nothing of it is done.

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


def test_it_is_off():
    assert recon_aspect.APART == ""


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
    dig.show(True)  # the tile is there already when the trial is put on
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

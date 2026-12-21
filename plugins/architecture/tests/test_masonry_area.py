"""The openings this plugin measures, subtracted by the Masonry plugin from the area of the wall's face: the door of a
synthetic wall 5 x 3 m (0.9 x 2.1 m), read from the project as this plugin really writes it. Needs the Masonry plugin
beside this one (the CI installs it)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the plugin side needs the program")
_PLUGINS = Path(__file__).resolve().parents[2]
for folder in (_PLUGINS / "masonry", _PLUGINS / "masonry" / "tests"):
    if folder.exists() and str(folder) not in sys.path:
        sys.path.append(str(folder))
if importlib.util.find_spec("ppg_masonry") is None or importlib.util.find_spec("ppg_masonry.areas") is None:
    pytest.skip("the Masonry plugin with the net area", allow_module_level=True)

import masonry_samples as S  # noqa: E402
from arch_samples import opening_wall  # noqa: E402
from test_plugin_openings import fake  # noqa: E402,F401


def test_a_measured_door_is_subtracted_from_the_face(tmp_path, fake):
    from ppg_architecture import elements
    from ppg_masonry import areas, faces, walls

    mesh, truth = opening_wall("door", both_faces=True)
    mesh.apply_translation(S.WORLD)
    _doc, ch = S.project(tmp_path, (np.asarray(mesh.vertices, float), np.asarray(mesh.faces)))
    at = S.WORLD[:2]
    door = elements.opening(ch, at + [0.0, 0.1], kind="door", outer="near", name="Porta")
    w = walls.new_wall(ch, "Muro")
    front = faces.plane_face(ch, w["id"], at + [-2.5, 0.0], at + [2.5, 0.0], side=at + [0.0, -5.0], resolution=0.02)
    r = areas.face_area(ch, w["id"], front["id"])
    assert [o["name"] for o in r["openings"]] == ["Porta"] and not r["warnings"]
    p = door["params"]
    assert p["area"] == pytest.approx(0.9 * 2.1, abs=0.03)
    assert r["openings"][0]["area"] == pytest.approx(p["area"], abs=1e-6)  # the outline is the plugin's own
    assert r["subtracted"] == pytest.approx(p["area"], abs=0.02)
    assert r["gross"] == pytest.approx(15.0, abs=0.06) and r["net"] == pytest.approx(15.0 - 1.89, abs=0.08)


def test_a_door_with_a_rebate_has_the_width_of_the_face(tmp_path, fake):
    """The outer half of each reveal 10 cm farther out: 1.2 m wide on the outer face, 1.0 on the inner one."""
    from ppg_architecture import elements
    from ppg_masonry import areas, faces, walls

    mesh, _truth = opening_wall("door", both_faces=True, width=1.0, rebate=0.1, edge=0.015)
    mesh.apply_translation(S.WORLD)
    _doc, ch = S.project(tmp_path, (np.asarray(mesh.vertices, float), np.asarray(mesh.faces)))
    at = S.WORLD[:2]
    p = elements.opening(ch, at + [0.0, 0.1], kind="door", outer="near", name="Porta")["params"]
    assert p["width_outer"] - p["width_inner"] == pytest.approx(0.2, abs=0.02)
    w = walls.new_wall(ch, "Muro")
    for y, side, width in ((0.0, -5.0, p["width_outer"]), (0.5, 5.0, p["width_inner"])):
        e = faces.plane_face(ch, w["id"], at + [-2.5, y], at + [2.5, y], side=at + [0.0, side], resolution=0.03,
                             front=0.2, back=0.2)
        assert areas.face_area(ch, w["id"], e["id"])["openings"][0]["area"] == pytest.approx(
            width * p["height"], abs=1e-6)

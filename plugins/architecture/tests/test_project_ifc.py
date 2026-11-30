"""The elements in the program's IFC 4.3 (``bim.project``, 2.2.0): the plugin's file through the program's writer
(stable GlobalIds, the export origin kept, the volumes read back within 1 %), the opening voiding the wall the file
already holds (``wall_for``) and a stand-in only when none, the provider registered only when the program has the
hook; with an older program the IFC4 file written here as before, with the same GlobalIds."""
from __future__ import annotations

import importlib.util

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the plugin side needs the program")
pytest.importorskip("ifcopenshell", reason="the program's bim extra (ifcopenshell)")
HAS_HOST = importlib.util.find_spec("pyarchinit_photogrammetry.bim.project") is not None
needs_host = pytest.mark.skipif(not HAS_HOST, reason="a program with the IFC of the project (2.2.0)")

from ppg_architecture import elements, ifc  # noqa: E402
from test_plugin_openings import WALL_T, _inside, _project, fake  # noqa: E402,F401


@pytest.fixture(autouse=True)
def _no_pyarchinit(tmp_path, monkeypatch):
    monkeypatch.setenv("PYARCHINIT_HOME", str(tmp_path / "pyarchinit_home"))


def _open(path):
    import ifcopenshell

    return ifcopenshell.open(str(path))


def _door(tmp_path):
    doc, ch, truth = _project(tmp_path)
    door = elements.opening(ch, _inside(truth["door"]), kind="door", name="Porta")
    return doc, ch, truth, door


@needs_host
def test_the_file_through_the_program_stable_and_valid(tmp_path, fake):
    from pyarchinit_photogrammetry.bim import project

    import ifcopenshell.util.element

    doc, ch, truth, door = _door(tmp_path)
    models = [_open(ifc.export(ch, tmp_path / f"a{n}.ifc")) for n in (1, 2)]
    m = models[0]
    assert m.schema_identifier == "IFC4X3_ADD2" and not project.validate(m)
    assert {e.GlobalId for e in m.by_type("IfcRoot")} == {e.GlobalId for e in models[1].by_type("IfcRoot")}
    opening = m.by_type("IfcOpeningElement")[0]
    assert opening.GlobalId == ifc.element_global_id(ch.key, door)
    assert m.by_type("IfcDoor")[0].GlobalId == ifc.element_global_id(ch.key, door, "door")
    (wall,) = m.by_type("IfcWall")
    assert wall.GlobalId == ifc.host_global_id(ch.key, [door["id"]])
    psets = ifcopenshell.util.element.get_psets(wall)
    assert "PyArchInit_StandIn" in psets and psets["PyArchInit_Element"]["Kind"] == "host"
    assert "PyArchInit_Element_Quantities" in ifcopenshell.util.element.get_psets(opening)
    # the export origin of the STEP files is the file's
    conv = m.by_type("IfcMapConversion")[0]
    assert np.allclose([conv.Eastings, conv.Northings, conv.OrthogonalHeight], elements.origin(ch))


def test_the_file_with_an_older_program(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(ifc, "host", lambda: None)
    doc, ch, truth, door = _door(tmp_path)
    m = _open(ifc.export(ch, tmp_path / "a.ifc"))
    assert m.schema == "IFC4"
    assert m.by_type("IfcOpeningElement")[0].GlobalId == ifc.element_global_id(ch.key, door)
    assert m.by_type("IfcWall")[0].GlobalId == ifc.host_global_id(ch.key, [door["id"]])
    volumes = ifc.read_volumes(tmp_path / "a.ifc")
    assert abs(volumes["IfcOpeningElement:Porta"][0] / door["solid"]["volume"] - 1) < 0.01


@needs_host
def test_the_opening_voids_the_wall_already_in_the_file(tmp_path, fake):
    """A wall registered by an earlier stage across the door: the opening voids it, no stand-in is written."""
    from pyarchinit_photogrammetry.bim import project

    doc, ch, truth, door = _door(tmp_path)
    at = truth["door"]["at"]
    gid = project.stable_global_id("a surveyed wall")

    def wall(chunk, f):
        e = f.create("IfcWall", gid, "Muro rilevato", predefined_type="SOLIDWALL")
        f.register_wall(e, {"origin": at + [-2.5, 0.0, 0.0], "u": [1.0, 0, 0], "v": [0, 0, 1.0], "into": [0, 1.0, 0],
                            "thickness": WALL_T, "outline": [(0, 0), (5, 0), (5, 3), (0, 3)]})

    r = project.write_contributions_ifc(ch, tmp_path / "p.ifc", [("masonry", "elements", wall),
                                                                 ("architecture", "openings", ifc.contribute)])
    assert not r.errors and not r.stand_ins, (r.errors[:2], r.stand_ins)
    m = _open(r.path)
    (w,) = m.by_type("IfcWall")
    opening = m.by_type("IfcOpeningElement")[0]
    assert w.GlobalId == gid and opening.VoidsElements[0].RelatingBuildingElement == w
    assert m.by_type("IfcDoor")[0].FillsVoids[0].RelatingOpeningElement == opening
    import ifcopenshell.util.element

    assert ifcopenshell.util.element.get_psets(opening)["PyArchInit_Element"]["Host"] == "Muro rilevato"
    # the solid where it is: the world box of the opening as the plugin measured it
    vol, bbox = ifc.read_volumes(r.path)["IfcOpeningElement:Porta"]
    assert abs(vol / door["solid"]["volume"] - 1) < 0.01
    conv = m.by_type("IfcMapConversion")[0]
    shift = elements.origin(ch) - np.array([conv.Eastings, conv.Northings, conv.OrthogonalHeight])
    np.testing.assert_allclose(bbox, np.asarray(door["solid"]["bbox"]) + np.r_[shift, shift], atol=0.01)


@needs_host
@pytest.mark.parametrize("case", ["notch", "thinner"])
def test_the_door_voids_a_masonry_like_wall(tmp_path, fake, case):
    """A wall whose outline has the door as a notch reaching the ground, or whose thickness was given thinner than the
    real one: the door voids it, no stand-in."""
    from pyarchinit_photogrammetry.bim import project

    doc, ch, truth, door = _door(tmp_path)
    at = truth["door"]["at"]
    gid = project.stable_global_id("a masonry wall", case)
    half = truth["door"]["width"] / 2
    if case == "notch":  # u from the wall's left end (x - 2.5), v up from the ground; the door 0.9 m wide to 2.1 m
        outline = [(0, 0), (2.5 - half, 0), (2.5 - half, 2.1), (2.5 + half, 2.1), (2.5 + half, 0), (5, 0), (5, 3),
                   (0, 3)]
        thickness = WALL_T
    else:
        outline, thickness = [(0, 0), (5, 0), (5, 3), (0, 3)], 0.1

    def wall(chunk, f):
        e = f.create("IfcWall", gid, "Muro delle murature", predefined_type="SOLIDWALL")
        f.register_wall(e, {"origin": at + [-2.5, 0.0, 0.0], "u": [1.0, 0, 0], "v": [0, 0, 1.0], "into": [0, 1.0, 0],
                            "thickness": thickness, "outline": outline})

    r = project.write_contributions_ifc(ch, tmp_path / "p.ifc", [("masonry", "elements", wall),
                                                                 ("architecture", "openings", ifc.contribute)])
    assert not r.errors and not r.stand_ins, (r.errors[:2], r.stand_ins)
    m = _open(r.path)
    assert [w.GlobalId for w in m.by_type("IfcWall")] == [gid]
    assert m.by_type("IfcOpeningElement")[0].VoidsElements[0].RelatingBuildingElement.GlobalId == gid


class _Context:
    def __init__(self, hook, folder):
        self.window, self.ifc, self.data_dir = None, [], folder
        if hook:
            self.ifc_hook = hook
            self.add_ifc_contributions = lambda provider, stage="elements": self.ifc.append((provider, stage))

    def add_action(self, *a, **k):
        pass

    add_command = add_exporter = add_action


@pytest.mark.parametrize("hook", [0, 1])
def test_the_provider_only_with_the_hook(hook, tmp_path):
    from ppg_architecture import ArchitecturePlugin

    ctx = _Context(hook, tmp_path)
    ArchitecturePlugin().activate(ctx)
    assert [s for _p, s in ctx.ifc] == (["openings"] if hook else [])

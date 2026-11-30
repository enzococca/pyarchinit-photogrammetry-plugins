"""The wall in the program's IFC 4.3 (``bim.project``, 2.2.0): the wall's own file through the program's writer, the
same GlobalIds as in the IFC of the project, the provider registered only when the program has the hook, the slabs
registered for the plugins that host on them, the USM parts registered as units; with an older program (no writer)
the wall's own IFC4 file as before."""
from __future__ import annotations

import importlib.util

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the faces are elevations of the program")
pytest.importorskip("ifcopenshell", reason="the program's bim extra (ifcopenshell)")
HAS_HOST = importlib.util.find_spec("pyarchinit_photogrammetry.bim.project") is not None
needs_host = pytest.mark.skipif(not HAS_HOST, reason="a program with the IFC of the project (2.2.0)")

import masonry_samples as S  # noqa: E402
from ppg_masonry import faces, ifc, usm, walls  # noqa: E402
from test_outputs import _face  # noqa: E402


@pytest.fixture(autouse=True)
def _no_pyarchinit(tmp_path, monkeypatch):
    monkeypatch.setenv("PYARCHINIT_HOME", str(tmp_path / "pyarchinit_home"))


def _accepted(ch, w, entry):
    found = usm.propose(ch, w["id"], entry["id"])
    walls.set_result(ch, w["id"], entry["id"], "usm",
                     {"accepted_full": [p for p in found if p["relation"] in ("Taglia", "Copre")]})


def _ids(path):
    import ifcopenshell

    model = ifcopenshell.open(str(path))
    return model, {e.GlobalId: (e.is_a(), e.Name) for e in model.by_type("IfcProduct")}


@needs_host
def test_the_wall_file_is_ifc43_through_the_program(tmp_path):
    from pyarchinit_photogrammetry.bim import project

    import ifcopenshell.util.element

    doc, ch, w, entry, _polys = _face(tmp_path)
    _accepted(ch, w, entry)
    r = ifc.export_wall(ch, w["id"], tmp_path / "w.ifc", thickness=0.6)
    assert r["schema"] == "IFC4X3_ADD2" and not r["errors"] and r["parts"] == 4 and r["relations"] == 2
    model, ids = _ids(r["path"])
    assert model.schema_identifier == "IFC4X3_ADD2" and not project.validate(model)
    wall = model.by_type("IfcWall")[0]
    assert wall.GlobalId == ifc.stable_global_id(ch.key, w["id"], entry["id"])
    psets = ifcopenshell.util.element.get_psets(wall)
    assert "PyArchInit_Masonry" in psets and not any(n.startswith(("Pset_PyArchInit", "Qto_PyArchInit"))
                                                     for n in psets)
    parts = model.by_type("IfcBuildingElementPart")
    assert {p.PredefinedType for p in parts} == {"USERDEFINED"} and {p.ObjectType for p in parts} == {"USM"}
    assert all("PyArchInit_US" in ifcopenshell.util.element.get_psets(p) for p in parts)
    assert ifcopenshell.util.element.get_aggregate(parts[0]) == wall
    assert ifcopenshell.util.element.get_container(wall).is_a("IfcBuilding")
    # the thickness given is kept with the wall, for the IFC of the project
    assert walls.find(ch, w["id"])["ifc_thickness"] == pytest.approx(0.6)


def test_the_wall_file_is_ifc4_with_an_older_program(tmp_path, monkeypatch):
    import ifcopenshell
    import ifcopenshell.validate

    monkeypatch.setattr(ifc, "host", lambda: None)
    doc, ch, w, entry, _polys = _face(tmp_path)
    _accepted(ch, w, entry)
    r = ifc.export_wall(ch, w["id"], tmp_path / "w.ifc", thickness=0.6)
    assert r["schema"] == "IFC4" and r["parts"] == 4 and r["relations"] == 2
    model = ifcopenshell.open(str(r["path"]))
    assert model.schema == "IFC4"
    logger = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(model, logger)
    assert not logger.statements, logger.statements[:3]
    assert [x.GlobalId for x in model.by_type("IfcWall")] == [ifc.stable_global_id(ch.key, w["id"], entry["id"])]


@needs_host
def test_the_same_ids_in_the_wall_file_and_in_the_project_file(tmp_path):
    from pyarchinit_photogrammetry.bim import project

    doc, ch, w, entry, _polys = _face(tmp_path)
    _accepted(ch, w, entry)
    own = ifc.export_wall(ch, w["id"], tmp_path / "w.ifc", thickness=0.6)
    _model, own_ids = _ids(own["path"])
    contrib = [project.Contribution("masonry", "elements", ifc.contribute, "0.3.0")]
    reports, all_ids = [], []
    for n in (1, 2):
        r = project.write_project_ifc(doc, tmp_path / f"p{n}.ifc", contributors=contrib)
        reports.append(r)
        model, ids = _ids(r.path)
        all_ids.append({e.GlobalId for e in model.by_type("IfcRoot")})
        assert not r.errors, r.errors[:3]
        assert len(model.by_type("IfcWall")) == 1
    assert all_ids[0] == all_ids[1]  # an export made again replaces, never adds
    mine = {g: v for g, v in own_ids.items() if v[0] in ("IfcWall", "IfcBuildingElementPart")}
    assert len(mine) == 5 and set(mine) <= set(ids)
    assert "masonry" in reports[0].contributors
    # the USM parts stand for their units: no proxy of the program for them, the relations written once
    assert len(model.by_type("IfcRelConnectsElements", include_subtypes=False)) == 2


@needs_host
def test_the_provider_registers_the_walls_and_the_units(tmp_path):
    from pyarchinit_photogrammetry.bim import project

    doc, ch, w, entry, _polys = _face(tmp_path)
    seen = {}

    def after(chunk, f):  # a later stage: what the masonry plugin registered
        seen["wall"] = f.wall_for(entry_point, normal=into)
        seen["unit"] = f.unit("USM", "10")

    solid = ifc.wall_solids(ch, w["id"], 0.6)[0]
    into = solid["into"]
    entry_point = solid["origin"] + 1.0 * solid["u"] + (S.WORLD[2] + 1.0 - solid["origin"][2]) * np.array([0, 0, 1.0])
    walls.set_result(ch, w["id"], None, "ifc_thickness", 0.6)
    r = project.write_contributions_ifc(ch, tmp_path / "x.ifc", [("masonry", "elements", ifc.contribute),
                                                                  ("zz", "openings", after)])
    assert not r.errors
    assert seen["wall"] is not None and seen["wall"].GlobalId == ifc.stable_global_id(ch.key, w["id"], entry["id"])
    assert seen["unit"] is not None and seen["unit"].Name == "USM 10"


@needs_host
def test_a_wall_without_a_thickness_is_said_in_the_report(tmp_path):
    from pyarchinit_photogrammetry.bim import project

    doc, ch, w, entry, _polys = _face(tmp_path)
    r = project.write_contributions_ifc(ch, tmp_path / "x.ifc", [("masonry", "elements", ifc.contribute)])
    assert not r.errors and not r.writers.get("masonry") and any(w["name"] in n for n in r.notes)
    r = project.write_contributions_ifc(ch, tmp_path / "y.ifc", [("masonry", "elements", ifc.contribute)],
                                        options={"plugins": {"masonry": {"thickness": {w["id"]: 0.5}}}})
    assert r.writers.get("masonry") == 5


class _Context:
    def __init__(self, hook):
        self.window, self.ifc = None, []
        if hook:
            self.ifc_hook = hook
            self.add_ifc_contributions = lambda provider, stage="elements": self.ifc.append((provider, stage))

    def add_action(self, *a, **k):
        pass

    add_command = add_exporter = add_action


@pytest.mark.parametrize("hook", [0, 1])
def test_the_provider_only_with_the_hook(hook):
    from ppg_masonry import MasonryPlugin

    ctx = _Context(hook)
    MasonryPlugin().activate(ctx)
    assert [s for _p, s in ctx.ifc] == (["elements"] if hook else [])


@needs_host
@pytest.mark.parametrize("with_forms", [False, True])
def test_usm_ids_are_the_suites_with_or_without_the_forms(tmp_path, with_forms):
    """A USM part always takes the suite's id (chunk, wall, face, unit): the same in the wall's own file and in the
    project's, with the PyArchInit forms loaded or not; the form's node_uuid goes into PyArchInit_US."""
    import uuid

    import ifcopenshell.util.element

    from pyarchinit_photogrammetry.bim import project

    doc, ch, w, entry, _polys = _face(tmp_path)
    node = str(uuid.uuid4())
    records = [{"us": "10", "area": None, "unita_tipo": "USM", "node_uuid": node}] if with_forms else None
    own = ifc.export_wall(ch, w["id"], tmp_path / "w.ifc", thickness=0.6)
    r = project.write_project_ifc(doc, tmp_path / "p.ifc", options={"survey": False},
                                  contributors=[("masonry", "elements", ifc.contribute)], us_records=records)
    assert not r.errors
    want = ifc.stable_global_id(ch.key, w["id"], entry["id"], "usm", "10")
    for path in (own["path"], r.path):
        model, ids = _ids(path)
        parts = {p.Name: p for p in model.by_type("IfcBuildingElementPart")}
        assert parts["USM 10"].GlobalId == want
    props = ifcopenshell.util.element.get_psets(parts["USM 10"])["PyArchInit_US"]
    assert props.get("NodeUUID") == (node if with_forms else None)


@needs_host
def test_the_same_usm_on_two_walls(tmp_path):
    from pyarchinit_photogrammetry.bim import project

    doc, ch, w, entry, _polys = _face(tmp_path)
    other = walls.new_wall(ch, "Muro sud")
    second = faces.plane_face(ch, other["id"], S.WORLD[:2], S.WORLD[:2] + [S.STONE_WALL, 0.0],
                              side=S.WORLD[:2] + [3.0, -5.0], resolution=0.02, name="Ancora la faccia")
    units, _notch = S.usm_layout(S.WORLD[2])
    S.put_drawings(ch, second["id"], [], units)
    r = project.write_project_ifc(doc, tmp_path / "p.ifc", options={"survey": False, "plugins": {"masonry": {
        "thickness": 0.6}}}, contributors=[("masonry", "elements", ifc.contribute)])
    assert not r.errors and not r.failed, r.notes
    model, ids = _ids(r.path)
    tens = [p.GlobalId for p in model.by_type("IfcBuildingElementPart") if p.Name == "USM 10"]
    assert len(tens) == 2 and len(set(tens)) == 2


def test_the_thickness_given_on_the_command_line_is_saved(tmp_path):
    import pyarchinit_photogrammetry as ppg
    from ppg_masonry import MasonryPlugin

    doc, ch, w, entry, _polys = _face(tmp_path)
    doc.save()
    assert MasonryPlugin().command("ifc", str(doc.path), w["name"], "--out", str(tmp_path / "w.ifc"),
                                   "--thickness", "0.55") == 0
    again = ppg.Document.open(doc.path)
    assert walls.find(again.chunk, w["id"])["ifc_thickness"] == pytest.approx(0.55)

"""The plugin suite in the program's IFC 4.3 of the project (``bim.project``, 2.2.0): one synthetic project with a
Masonry wall on a plane face (its area drawn with the door as a notch reaching the ground, a thickness given thinner
than the real one) and a wall traced on the plan as an L, a Conservation feature on the plane face and an
Architecture door in the same wall. The project file holds exactly one ``IfcWall`` per GlobalId (no stand-in), the
feature adheres to the Masonry wall, the door's opening voids it; the file is valid (``ifcopenshell.validate`` with
the express rules), two exports give the same GlobalIds, and the plugins' own files name their elements with the ids
of the project file. Needs the Masonry and Conservation plugins beside this one (the CI installs them)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the plugin side needs the program")
pytest.importorskip("ifcopenshell", reason="the program's bim extra (ifcopenshell)")
pytest.importorskip("pyarchinit_photogrammetry.bim.project", reason="a program with the IFC of the project (2.2.0)")
pytest.importorskip("pyarchinit_photogrammetry.engine.wall_path", reason="a program with walls traced on the plan")
_PLUGINS = Path(__file__).resolve().parents[2]
for folder in (_PLUGINS / "masonry", _PLUGINS / "conservation", _PLUGINS / "masonry" / "tests"):
    if folder.exists() and str(folder) not in sys.path:
        sys.path.append(str(folder))
if importlib.util.find_spec("ppg_masonry") is None or importlib.util.find_spec("ppg_conservation") is None:
    pytest.skip("the Masonry and Conservation plugins", allow_module_level=True)

import masonry_samples as S  # noqa: E402
from arch_samples import opening_wall  # noqa: E402
from test_plugin_openings import fake  # noqa: E402,F401

D = S.WORLD + np.array([0.0, 8.0, 0.0])  # the wall of the door: its outer face at y = D[1], 5 m long, seen from -y
L_START = S.WORLD[:2] + np.array([20.0, 0.0])


@pytest.fixture(autouse=True)
def _no_pyarchinit(tmp_path, monkeypatch):
    monkeypatch.setenv("PYARCHINIT_HOME", str(tmp_path / "pyarchinit_home"))


def _scene(tmp_path):
    import pyarchinit_photogrammetry as ppg

    door_mesh, _truth = opening_wall("door", both_faces=True)
    door_mesh.apply_translation(D)
    lv, lf, ltruth = S.bent_wall(L_START, (1.0, 0.0), (4.0, 3.0), 90.0)
    verts = np.vstack([np.asarray(door_mesh.vertices, float), lv])
    faces = np.vstack([np.asarray(door_mesh.faces), lf + len(door_mesh.vertices)])
    doc = ppg.Document()
    doc.save(Path(tmp_path) / "suite.ppg")
    ch = S.add_chunk(doc, "Suite", (verts, faces))
    doc.chunk = ch
    doc.meta["sito"] = "Saggio"
    doc.save()
    return doc, ch, ltruth


def _ids(path, cls="IfcProduct", stand_ins=True):
    import ifcopenshell
    import ifcopenshell.util.element

    model = ifcopenshell.open(str(path))
    return {e.GlobalId for e in model.by_type(cls)
            if stand_ins or "PyArchInit_StandIn" not in ifcopenshell.util.element.get_psets(e)}


def test_masonry_conservation_and_architecture_in_one_project_file(tmp_path, fake):
    import ifcopenshell
    from shapely.geometry import box

    from ppg_architecture import ArchitecturePlugin, elements
    from ppg_architecture import ifc as aifc
    from ppg_conservation import ConservationPlugin, ifc43, records
    from ppg_masonry import MasonryPlugin, faces, walls
    from ppg_masonry import ifc as mifc
    from pyarchinit_photogrammetry.bim import project
    from pyarchinit_photogrammetry.plugins import Context

    doc, ch, ltruth = _scene(tmp_path)
    # Masonry: the plane face of the door's wall (surveyed on one side, 0.5 m given) and the L traced on the plan
    plane = walls.new_wall(ch, "Muro della porta")
    face = faces.plane_face(ch, plane["id"], D[:2] + [-2.5, 0.0], D[:2] + [2.5, 0.0], side=D[:2] + [0.0, -5.0],
                            resolution=0.02, name="Faccia della porta")
    traced = walls.new_wall(ch, "Muro a L")
    entry = S.path_elevation(ch, ltruth["trace"])
    walls.adopt_face(ch, traced["id"], entry["id"])
    # the wall's area drawn with the door as a notch reaching the ground; a thickness given thinner than the real 0.5 m
    from ppg_masonry import stones

    u0, v0, u1, v1 = walls.with_bounds(ch, walls.elevation(ch, face["id"]))["bounds"]
    door_u = 0.5 * (u0 + u1)
    stones.set_region(ch, plane["id"], face["id"], box(u0, D[2], u1, D[2] + 3.0).difference(
        box(door_u - 0.45, D[2] - 1.0, door_u + 0.45, D[2] + 2.1)))
    own = {"masonry plane": mifc.export_wall(ch, plane["id"], tmp_path / "m1.ifc", thickness=0.3)["path"],
           "masonry L": mifc.export_wall(ch, traced["id"], tmp_path / "m2.ifc", thickness=0.6)["path"]}
    slab = mifc.slab_global_id(ch, plane["id"], face["id"], 0.3)
    stretches = {mifc.stable_global_id(ch.key, traced["id"], entry["id"], "tratto", n) for n in (1, 2)}
    # Conservation: a black crust on the wall left of the door
    c = records.new_campaign(ch, face["id"], surveyor="E. Cocca")
    feature = records.add_feature(ch, c["id"], "decay", "ISCS.CRUST.BLACK_CRUST",
                                  box(0.3, D[2] + 0.5, 1.0, D[2] + 1.2).wkt)
    own["conservation"] = ifc43.export(ch, [c["id"]], tmp_path / "c.ifc")["path"]
    # Architecture: the door, measured on the model
    door = elements.opening(ch, D[:2] + [0.0, 0.1], kind="door", outer="near", name="Porta")
    own["architecture"] = aifc.export(ch, tmp_path / "a.ifc")
    doc.save()

    contexts = []
    try:
        for name, cls in (("masonry", MasonryPlugin), ("conservation", ConservationPlugin),
                          ("architecture", ArchitecturePlugin)):
            ctx = Context(name, tmp_path / "plugins" / name, version=cls.version)
            cls().activate(ctx)
            contexts.append(ctx)
        reports = [project.write_project_ifc(doc, tmp_path / f"progetto{n}.ifc", options={"survey": False})
                   for n in (1, 2)]
    finally:
        for ctx in contexts:
            ctx.release()
    r = reports[0]
    assert not r.errors and not reports[1].errors, r.errors[:3]
    assert not r.stand_ins, r.stand_ins  # every host is the Masonry wall
    assert set(r.contributors) == {"masonry", "conservation", "architecture"}, r.notes
    model = ifcopenshell.open(str(r.path))
    assert model.schema_identifier == "IFC4X3_ADD2" and not project.validate(model)

    # exactly one IfcWall per GlobalId: the plane face's slab and the two stretches of the L
    gids = [w.GlobalId for w in model.by_type("IfcWall")]
    assert len(gids) == len(set(gids)) == 3 and set(gids) == {slab} | stretches
    wall = model.by_guid(slab)
    # the feature adheres to it, the door's opening voids it and the door fills the opening
    (adheres,) = model.by_type("IfcRelAdheresToElement")
    assert adheres.RelatingElement == wall
    assert [f.GlobalId for f in adheres.RelatedSurfaceFeatures] == [
        ifc43.stable_global_id(ch.key, face["id"], feature["id"])]
    (opening,) = model.by_type("IfcOpeningElement")
    assert opening.GlobalId == aifc.element_global_id(ch.key, door)
    assert opening.VoidsElements[0].RelatingBuildingElement == wall
    assert model.by_type("IfcDoor")[0].FillsVoids[0].RelatingOpeningElement == opening

    # the same GlobalIds over two exports: replaced, never added
    assert _ids(reports[0].path, "IfcRoot") == _ids(reports[1].path, "IfcRoot")
    # each plugin's own file names its elements with the ids of the project file (Architecture's own file, alone,
    # has its stand-in wall: the project file has the Masonry wall instead)
    in_project = _ids(r.path)
    for name, path in own.items():
        mine = _ids(path, stand_ins=False)
        assert mine and mine <= in_project, (name, mine - in_project)

"""The campaigns in the program's IFC 4.3 (``bim.project``, 2.2.0): the file of the campaigns through the program's
writer, the features in the IFC of the project adhering to the wall already there (the masonry plugin's, by its
GlobalId, or the one ``wall_for`` finds), a stand-in only when no wall holds the face, one group per campaign, the
provider registered only when the program has the hook; with an older program the file written here as before."""
from __future__ import annotations

import importlib.util

import numpy as np
import pytest

pytest.importorskip("pyarchinit_photogrammetry", reason="the features live on the program's elevations")
pytest.importorskip("ifcopenshell", reason="the program's bim extra (ifcopenshell)")
HAS_HOST = importlib.util.find_spec("pyarchinit_photogrammetry.bim.project") is not None
HAS_MASONRY = importlib.util.find_spec("ppg_masonry") is not None
needs_host = pytest.mark.skipif(not HAS_HOST, reason="a program with the IFC of the project (2.2.0)")

from ppg_conservation import ifc43  # noqa: E402
from ppg_conservation.geometry import frame_of  # noqa: E402
from test_outputs import campaign  # noqa: E402


@pytest.fixture(autouse=True)
def _no_pyarchinit(tmp_path, monkeypatch):
    monkeypatch.setenv("PYARCHINIT_HOME", str(tmp_path / "pyarchinit_home"))


def _model(path):
    import ifcopenshell

    return ifcopenshell.open(str(path))


@needs_host
def test_the_campaign_file_through_the_program(tmp_path):
    from pyarchinit_photogrammetry.bim import project

    import ifcopenshell.util.element

    doc, ch, entry, c, feats = campaign(tmp_path)
    r = ifc43.export(ch, [c["id"]], tmp_path / "c.ifc", thickness=0.4)
    assert r["schema"] == "IFC4X3_ADD2" and not r["errors"] and r["features"] == 7
    model = _model(r["path"])
    assert not project.validate(model)
    (wall,) = model.by_type("IfcWall")
    psets = ifcopenshell.util.element.get_psets(wall)
    assert psets["PyArchInit_StandIn"]["Writer"].startswith("conservation") and "PyArchInit_Conservation" in psets
    assert not any(n.startswith(("Pset_PyArchInit", "Qto_PyArchInit")) for n in psets)
    groups = model.by_type("IfcGroup")
    assert [g.Name for g in groups] == [ifc43.campaign_group(c)]
    assert len(groups[0].IsGroupedBy[0].RelatedObjects) == 7
    again = ifc43.export(ch, [c["id"]], tmp_path / "d.ifc", thickness=0.4)
    assert {e.GlobalId for e in model.by_type("IfcRoot")} == {e.GlobalId for e in _model(again["path"])
                                                              .by_type("IfcRoot")}


def test_the_campaign_file_with_an_older_program(tmp_path, monkeypatch):
    import ifcopenshell.validate

    monkeypatch.setattr(ifc43, "host", lambda: None)
    doc, ch, entry, c, feats = campaign(tmp_path)
    r = ifc43.export(ch, [c["id"]], tmp_path / "c.ifc", thickness=0.4)
    model = _model(r["path"])
    logger = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(model, logger)
    assert not logger.statements and r["features"] == 7 and not model.by_type("IfcGroup")
    (wall,) = model.by_type("IfcWall")
    assert wall.GlobalId == ifc43.stable_global_id(ch.key, "face", entry["id"])


@needs_host
def test_the_features_adhere_to_the_wall_found_where_they_are(tmp_path):
    """A wall another plugin wrote at the face (its own GlobalId): the features adhere to it, no stand-in."""
    from pyarchinit_photogrammetry.bim import project

    doc, ch, entry, c, feats = campaign(tmp_path)
    frame = frame_of(ch, entry)
    u0, v0, u1, v1 = entry["bounds"]
    origin = frame.point(np.array([u0]), np.array([v0]), np.array([0.0]))[0]
    gid = project.stable_global_id("a wall of another plugin")

    def wall(chunk, ifc):
        e = ifc.create("IfcWall", gid, "Muro rilevato", predefined_type="SOLIDWALL")
        ifc.register_wall(e, {"origin": origin, "u": frame.u_axis, "v": frame.v_axis, "into": -frame.normal,
                              "thickness": 0.6, "outline": [(0, 0), (u1 - u0, 0), (u1 - u0, v1 - v0), (0, v1 - v0)]})

    r = project.write_contributions_ifc(ch, tmp_path / "p.ifc", [("other", "elements", wall),
                                                                 ("conservation", "surfaces", ifc43.contribute)])
    assert not r.errors and not r.stand_ins and r.writers.get("conservation") == 7
    rb = ifc43.read_back(r.path)
    assert [h["id"] for h in rb["hosts"]] == [gid] and all(f["host"] == gid for f in rb["features"])


@needs_host
@pytest.mark.skipif(not HAS_MASONRY, reason="the masonry plugin")
def test_in_the_project_the_features_adhere_to_the_masonry_wall(tmp_path):
    from pyarchinit_photogrammetry.bim import project
    from ppg_masonry import ifc as mifc
    from ppg_masonry import walls

    doc, ch, entry, c, feats = campaign(tmp_path)
    w = walls.new_wall(ch, "Muro sud")
    walls.add_face(ch, w["id"], entry["id"])
    own = ifc43.export(ch, [c["id"]], tmp_path / "c.ifc", thickness=0.4)  # the masonry slab rebuilt, as before
    contrib = [project.Contribution("masonry", "elements", mifc.contribute, "0.3.0"),
               project.Contribution("conservation", "surfaces", ifc43.contribute, "0.4.0")]
    r = project.write_project_ifc(doc, tmp_path / "p.ifc", contributors=contrib,
                                  options={"plugins": {"masonry": {"thickness": 0.4}}})
    assert not r.errors and not r.stand_ins, (r.errors[:2], r.stand_ins)
    model = _model(r.path)
    (wall,) = model.by_type("IfcWall")
    assert wall.GlobalId == mifc.stable_global_id(ch.key, w["id"], entry["id"])
    rels = model.by_type("IfcRelAdheresToElement")
    assert len(rels) == 1 and rels[0].RelatingElement == wall and len(rels[0].RelatedSurfaceFeatures) == 7
    # the file of the campaigns names the same wall and the same features
    mine = {e.GlobalId for e in _model(own["path"]).by_type("IfcProduct")}
    assert mine <= {e.GlobalId for e in model.by_type("IfcProduct")}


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
    from ppg_conservation import ConservationPlugin

    ctx = _Context(hook)
    ConservationPlugin().activate(ctx)
    assert [s for _p, s in ctx.ifc] == (["surfaces"] if hook else [])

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


@needs_host
@pytest.mark.skipif(not HAS_MASONRY, reason="the masonry plugin")
def test_the_masonry_slab_rebuilt_with_the_walls_thickness_or_said(tmp_path):
    """The masonry slab rebuilt by the plugin takes the thickness given to the masonry wall; without one it takes the
    plugin's and says so (a warning, PyArchInit_StandIn on the wall)."""
    import ifcopenshell.util.element

    from ppg_masonry import walls

    doc, ch, entry, c, feats = campaign(tmp_path)
    w = walls.new_wall(ch, "Muro sud")
    walls.add_face(ch, w["id"], entry["id"])
    r = ifc43.export(ch, [c["id"]], tmp_path / "guess.ifc", thickness=0.4)
    model = _model(r["path"])
    (wall,) = model.by_type("IfcWall")
    assert "PyArchInit_StandIn" in ifcopenshell.util.element.get_psets(wall)
    assert any("Muro sud" in x and "0,4" in x for x in r["warnings"]), r["warnings"]
    walls.set_result(ch, w["id"], None, "ifc_thickness", 0.7)
    r = ifc43.export(ch, [c["id"]], tmp_path / "given.ifc", thickness=0.4)
    (host,) = ifc43.read_back(r["path"])["hosts"]
    d = np.asarray(frame_of(ch, entry).coords(host["vertices"]))[:, 2]
    assert abs(d.min() + 0.7) < 1e-3 and "PyArchInit_StandIn" not in host["psets"]


@needs_host
def test_the_condition_of_a_shared_wall_is_the_latest_campaigns(tmp_path):
    """Two campaigns reaching one wall in two calls (two chunks): one Pset_Condition, the latest campaign's."""
    import ifcopenshell.util.element

    from pyarchinit_photogrammetry.bim import project
    from ppg_conservation import records

    doc, ch, entry, c, feats = campaign(tmp_path)
    old = records.new_campaign(ch, entry["id"], date="2020-01-01", surveyor="X")
    records.add_feature(ch, old["id"], "decay", "ISCS.ALGA", "POLYGON ((5.4 312.6, 5.8 312.6, 5.8 312.8, 5.4 312.8, "
                        "5.4 312.6))")
    first, _w = ifc43.collect(ch, [c["id"]], 0.5)
    second, _w = ifc43.collect(ch, [old["id"]], 0.5)

    def twice(chunk, f):
        ifc43.write_hosts(chunk, f, first)
        ifc43.write_hosts(chunk, f, second)

    r = project.write_contributions_ifc(ch, tmp_path / "p.ifc", [("conservation", "surfaces", twice)])
    assert not r.errors and not r.failed
    model = _model(r.path)
    (wall,) = model.by_type("IfcWall")
    psets = ifcopenshell.util.element.get_psets(wall)
    assert psets["PyArchInit_Conservation"]["Date"] == c["date"]
    names = [d.RelatingPropertyDefinition.Name for d in wall.IsDefinedBy if d.is_a("IfcRelDefinesByProperties")]
    assert names.count("Pset_Condition") == 1 and names.count("PyArchInit_Conservation") == 1


def _tower_band(tmp_path):
    import conservation_samples as S
    from ppg_conservation import records

    doc, ch, entry = S.tower(tmp_path)
    c = records.new_campaign(ch, entry["id"])
    records.add_feature(ch, c["id"], "decay", "ISCS.CRUST.BLACK_CRUST", S.box((0.8, S.Z0 + 1.5, 1.6, S.Z0 + 2.3)))
    return doc, ch, entry, c, S


def test_a_band_is_registered_as_every_run_or_the_longest():
    """A host that keeps several slabs per wall gets one per run of facets, the longest first; an older one only the
    longest."""
    r, n = 3.0, 61
    a = np.linspace(0.0, np.pi, n)  # half a cylinder of radius 3 m, 2 m high, 0.5 m thick
    grid = np.zeros((n, 2, 2, 3))
    for j, h in enumerate((0.0, 2.0)):
        for k, rad in enumerate((r, r - 0.5)):
            grid[:, j, k] = np.column_stack([rad * np.cos(a), rad * np.sin(a), np.full(n, h)])
    slabs = ifc43.band_slabs(grid)
    assert len(slabs) > 10 and abs(slabs[0]["thickness"] - 0.5) < 1e-9
    assert [s_["outline"][1][0] for s_ in slabs] == sorted((s_["outline"][1][0] for s_ in slabs), reverse=True)

    class Old:
        def __init__(self):
            self.calls = []

        def register_wall(self, entity, slab, stand_in=False):
            self.calls.append(slab)

    class New(Old):
        def slabs(self, entity):
            return list(self.calls)

    old, new = Old(), New()
    ifc43._register_band(old, object(), grid)
    ifc43._register_band(new, object(), grid)
    assert len(old.calls) == 1 and len(new.calls) == len(slabs)
    assert np.allclose(old.calls[0]["origin"], slabs[0]["origin"])


@needs_host
@pytest.mark.parametrize("u", [0.3, 2.7])
def test_a_band_stand_in_is_a_wall_for_later_stages(tmp_path, u):
    """The stand-in band of a cylinder is registered as a wall: a later stage finds it on the tower's surface, also
    at either end of the band, every run being a slab (a program that keeps one slab per wall: skipped)."""
    from pyarchinit_photogrammetry.bim import project

    doc, ch, entry, c, S = _tower_band(tmp_path)
    multi = hasattr(project.ProjectIfc, "slabs")
    u0, _v0, u1, _v1 = entry["bounds"]
    if not multi:
        pytest.skip("a program that keeps one slab per wall")
    frame = frame_of(ch, entry)
    found = {}

    def later(chunk, f):
        p = frame.point(np.array([u]), np.array([S.Z0 + 1.9]), np.array([-0.05]))[0]
        q = frame.point(np.array([u]), np.array([S.Z0 + 1.9]), np.array([-0.5]))[0]
        found["wall"] = f.wall_for(p, q - p, tol=0.1)

    r = project.write_contributions_ifc(ch, tmp_path / "t.ifc", [("conservation", "surfaces", ifc43.contribute),
                                                                 ("zz", "openings", later)],
                                        options={"plugins": {"conservation": {"campaigns": [c["id"]],
                                                                              "thickness": 0.6}}})
    assert not r.errors and len(r.stand_ins) == 1
    assert u0 <= u <= u1
    assert found["wall"] is not None and found["wall"].GlobalId == r.stand_ins[0]["global_id"]

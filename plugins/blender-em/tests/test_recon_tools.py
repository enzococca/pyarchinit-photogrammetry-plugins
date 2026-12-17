"""The tools the assistant builds reconstructions with: what they refuse before Blender hears of it, where
the new objects go, what the model is told. Blender is :mod:`fake_blender`: nothing is started here."""
from __future__ import annotations

import ast
import json
import time
from pathlib import Path

import pytest
from fake_blender import FakeBlender, thing

from ppg_blender_em import emjson, recon_guard
from ppg_blender_em import recon_tools as rt

RECON, CONTEXT = "PPG Ricostruzioni", "PPG Contesto ambientale"


def matrix(**more):
    nodes = [{"id": "ge", "node_type": "geo_position", "name": "geo",
              "data": {"shift_x": 486298, "shift_y": 2577982, "shift_z": 197, "epsg": 32640}},
             {"id": "e1", "node_type": "EpochNode", "name": "Fase I", "data": {"start_time": -100, "end_time": 100}},
             {"id": "e2", "node_type": "EpochNode", "name": "Fase II", "data": {"start_time": 100, "end_time": 300}}]
    for us, kind in (("12", "US"), ("13", "US"), ("14", "USM")):
        nodes.append({"id": f"n{us}", "node_type": "US", "name": f"1.{kind}{us}",
                      "data": {"us": us, "area": "1", "unita_tipo": kind, "sito": "Khutm"}})
    edges = [{"id": f"f{n}", "edge_type": "has_first_epoch", "source": f"n{n}", "target": e}
             for n, e in ((12, "e1"), (13, "e2"), (14, "e1"))]
    edges.append({"id": "r1", "edge_type": "overlies", "source": "n13", "target": "n12"})
    return emjson.read({"header": {"format": "em.json"}, "graph": {"graph_id": "g", "nodes": nodes, "edges": edges}})


@pytest.fixture
def blender():
    return FakeBlender()


@pytest.fixture
def session(blender):
    return rt.LiveSession(blender, pid=4242, matrix=matrix())


@pytest.fixture
def built(blender, session):
    """A session that has already made ``Muro`` (Fase II) and ``Palma`` (context)."""
    assert "error" not in build(session, "object", epoch="Fase II", action="create", kind="cube", name="Muro")
    assert "error" not in build(session, "object", context=True, action="create", kind="cone", name="Palma")
    blender.calls.clear()
    blender.sent.clear()
    return session


def build(session, tool, epoch=None, context=None, **arguments):
    call = {"tool": tool, "arguments": arguments}
    if epoch is not None:
        call["epoch"] = epoch
    if context is not None:
        call["context"] = context
    return session.run("build", call)


def batch(session, *steps, **more):
    return session.run("build", {"tool": "batch", "arguments": {"steps": [{"op": op, "args": a} for op, a in steps]}, **more})


def refused(blender, answer, *words):
    assert set(answer) == {"error"}, answer
    for word in words:
        assert word in answer["error"]
    assert blender.changes() == [], "nothing that changes the scene may reach Blender"
    return True


# -- what is not written ---------------------------------------------------------------------------

@pytest.mark.parametrize("tool, arguments", [
    ("object", {"action": "transform", "objects": ["US12"], "location": [0, 0, 1]}),
    ("object", {"action": "delete", "objects": ["US12"]}),
    ("object", {"action": "rename", "objects": ["US12"], "name": "Muro"}),
    ("object", {"action": "custom_props", "objects": ["Rilievo"], "props": {"a": 1}}),
    ("object", {"action": "collection", "objects": ["US12"], "collection": RECON}),
    ("object", {"action": "parent", "objects": ["US12"], "parent": ""}),
    ("object", {"action": "drop", "objects": ["IMG_1"]}),
    ("object", {"action": "visibility", "objects": ["Cubo utente"], "visible": False}),
    ("mesh_edit", {"op": "decimate", "objects": ["Rilievo"], "ratio": 0.1}),
    ("mesh_edit", {"op": "set_geometry", "objects": ["US12"], "verts": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "faces": [[0, 1, 2]]}),
    ("modifier", {"action": "add", "objects": ["US12"], "type": "SOLIDIFY"}),
    ("set", {"target": "object:US12", "values": {"location": [0, 0, 0]}}),
    ("material", {"action": "assign", "name": "Mat rilievo", "objects": ["US12"]}),
])
def test_build_on_a_proxy_is_refused_before_blender(blender, session, tool, arguments):
    assert refused(blender, build(session, tool, **arguments), "sola lettura")


@pytest.mark.parametrize("pattern", ["*", "US*", "us1?", "M*"])
def test_a_glob_reaching_outside_is_refused(blender, built, pattern):
    blender.add("Muretto utente", "Collection")
    assert refused(blender, build(built, "object", action="delete", objects=[pattern]), "sola lettura")


def test_a_glob_inside_reaches_blender_as_names(blender, built):
    assert "error" not in build(built, "object", action="transform", objects=["mur*"], location=[1, 0, 0])
    assert blender.sent[0]["args"]["objects"] == ["Muro"]


def test_a_glob_without_a_match_is_refused(blender, built):
    assert refused(blender, build(built, "object", action="delete", objects=["Torre*"]), "Torre*")


@pytest.mark.parametrize("target", [
    'bpy.data.objects["US12"].location', 'objects["US12"]', 'bpy.data.objects["US12"].modifiers["Bevel"]',
    "object:US12", " object:US12", "objects['US12']", "objects[0]", "US12", "scene", "mesh:US12 mesh",
    "collection:PPG Proxy", "collection:PPG Ricostruzioni", "image:foto", "world:World",
    'objects["Muro"].parent', 'objects["Muro"].children[0]', 'objects["Muro"].data.materials[0]',
    'scenes["Scene"].objects["US12"]', 'collections["PPG Proxy"].objects["US12"]', 'objects["Mu\\"ro"]', 7, None,
])
def test_a_set_path_on_another_collection_is_refused(blender, built, target):
    assert refused(blender, build(built, "set", target=target, values={"hide_render": True}))


@pytest.mark.parametrize("key", ["parent.location", "data.materials", "parent", "data", "name", "instance_collection",
                                 "modifiers[0].object", 'id_data["x"]', "location.x", '["ppg_file"]', '["illustrative"]',
                                 "matrix_world", "animation_data"])
def test_a_property_that_leads_elsewhere_is_refused(blender, built, key):
    assert refused(blender, build(built, "set", target="object:Muro", values={key: "US12"}))


def test_set_on_an_object_of_the_reconstruction(blender, built):
    for target in ("object:Muro", 'bpy.data.objects["Muro"]'):
        assert "error" not in build(built, "set", target=target, values={"location": [1, 2, 3], "scale[2]": 2, '["fonte"]': "x"})
    assert "error" not in build(built, "set", target='objects["Muro"].modifiers["Solidify"]', values={"thickness": 0.4})


def test_a_material_shared_with_a_proxy_is_refused(blender, built):
    blender.objects["Muro"]["materials"] = ["Mat proxy"]
    blender.push()
    assert refused(blender, build(built, "material", action="set", name="Mat proxy", base_color=[1, 0, 0]), "Mat proxy")
    assert refused(blender, build(built, "set", target="material:Mat proxy", values={"roughness": 1}), "Mat proxy")
    assert refused(blender, build(built, "material", action="replace", name="Mat proxy", replace_with="Mat rilievo"))
    # to read it - to give it to a wall too - is fine
    assert "error" not in build(built, "material", action="assign", name="Mat proxy", objects=["Muro"])


def test_a_material_of_the_reconstruction_only_is_changed(blender, built):
    assert "error" not in build(built, "material", action="set", name="Pietra", base_color=[0.5, 0.5, 0.4], objects=["Muro"])
    assert "error" not in build(built, "material", action="set", name="Pietra", roughness=0.9)
    blender.user(lambda s: s["objects"]["US13"]["materials"].append("Pietra"))
    blender.calls.clear()
    assert refused(blender, build(built, "material", action="set", name="Pietra", roughness=0.1), "Pietra")


def test_a_material_used_outside_the_scene_is_not_changed(blender, built):
    build(built, "material", action="set", name="Pietra", objects=["Muro"])
    blender.elsewhere["Nascosto"] = ["Pietra"]
    blender.calls.clear()
    assert refused(blender, build(built, "material", action="set", name="Pietra", roughness=0.1), "Pietra")


def test_a_material_nobody_uses_is_the_user_s(blender, built):
    blender.user(lambda s: s["materials"].append("Vecchia prova"))
    assert refused(blender, build(built, "material", action="set", name="Vecchia prova", roughness=0.1))


def test_a_mesh_shared_with_a_proxy_is_refused(blender, built):
    blender.objects["Muro"]["data"] = "US12 mesh"
    blender.push()
    assert refused(blender, build(built, "mesh_edit", op="flip", objects=["Muro"]), "mesh")
    assert refused(blender, build(built, "object", action="apply", objects=["Muro"]), "mesh")
    assert refused(blender, build(built, "material", action="assign", name="Mat rilievo", objects=["Muro"]), "mesh")
    assert "error" not in build(built, "object", action="transform", objects=["Muro"], location=[0, 0, 1])


def test_a_proxy_is_read_as_a_parent_or_a_target_and_never_changed(blender, built):
    ok = [("object", {"action": "parent", "objects": ["Muro"], "parent": "US12"}),
          ("modifier", {"action": "add", "objects": ["Muro"], "type": "BOOLEAN", "props": {"object": "US12", "operation": "DIFFERENCE"}}),
          ("modifier", {"action": "add", "objects": ["Muro"], "type": "SHRINKWRAP", "props": {"target": "Rilievo"}}),
          ("mesh_edit", {"op": "boolean", "objects": ["Muro"], "other": "US12", "mode": "difference", "keep_other": True}),
          ("object", {"action": "drape", "objects": ["Muro"], "surface": ["Rilievo"]})]
    for tool, arguments in ok:
        assert "error" not in build(built, tool, **arguments), arguments
    blender.calls.clear()
    # these would delete the proxy, show it as wire, or name something that is not there
    assert refused(blender, build(built, "mesh_edit", op="boolean", objects=["Muro"], other="US12"), "US12")
    assert refused(blender, build(built, "mesh_edit", op="boolean", objects=["Muro"], other="US12", keep_other=True,
                                  keep_modifier=True), "US12")
    assert refused(blender, build(built, "object", action="join", objects=["Muro", "US12"]), "US12")
    assert refused(blender, build(built, "modifier", action="add", objects=["Muro"], type="BOOLEAN",
                                  props={"object": "US99"}), "US99")


def test_an_object_that_carries_a_proxy_does_not_move(blender, built):
    blender.user(lambda s: s["objects"]["US12"].update(parent="Muro"))
    assert refused(blender, build(built, "object", action="transform", objects=["Muro"], location=[0, 0, 9]), "US12")
    assert refused(blender, build(built, "object", action="delete", objects=["Muro"], include_children=True), "US12")


def test_a_proxy_moved_among_the_reconstructions_stays_read_only(blender, built):
    blender.user(lambda s: s["objects"]["US12"].update(collections=[RECON]))
    assert refused(blender, build(built, "object", action="delete", objects=["US12"]), "sola lettura")


def test_an_object_also_in_another_collection_is_read_only(blender, built):
    blender.user(lambda s: s["objects"]["Muro"].update(collections=["Fase II", "PPG Proxy"]))
    assert refused(blender, build(built, "object", action="delete", objects=["Muro"]), "Muro")


def test_the_proxies_dragged_under_the_reconstructions_stay_read_only(blender, built):
    def drag(s):
        s["tree"]["Scene Collection"].remove("PPG Proxy")
        s["tree"][RECON].append("PPG Proxy")
        s["objects"]["Senza file"] = thing("PPG Proxy")
    blender.user(drag)
    assert refused(blender, build(built, "object", action="delete", objects=["Senza file"]), "sola lettura")


def test_the_listing_is_read_again_before_each_build(blender, built):
    blender.user(lambda s: s["objects"]["Muro"].update(collections=["Collection"]))  # the user took it
    assert refused(blender, build(built, "object", action="delete", objects=["Muro"]), "sola lettura")


def test_a_large_scene_is_listed_to_the_end(blender, built, monkeypatch):
    monkeypatch.setattr("ppg_blender_em.recon_guard.PAGE", 3)
    assert refused(blender, build(built, "object", action="delete", objects=["US13"]), "sola lettura")
    assert "error" not in build(built, "object", action="delete", objects=["Muro"])


@pytest.mark.parametrize("name", ["Muro  antico", "a, b"])
def test_a_relation_that_cannot_be_read_stops_the_changes(blender, built, name):
    blender.user(lambda s: s["objects"].update({name: thing("Collection"), "Figlio": thing("Collection", parent=name)}))
    answer = build(built, "object", action="transform", objects=["Muro"], location=[0, 0, 1])
    if "  " in name:
        assert refused(blender, answer, "Figlio")
    else:
        assert "error" not in answer


@pytest.mark.parametrize("answer", [{"text": "objects"}, {"text": "", "data": {"total": 1, "objects": "?"}}, {"data": [1]}])
def test_a_listing_that_is_not_understood_stops_everything(blender, session, answer):
    blender.answers["scene"] = answer
    assert refused(blender, build(session, "object", action="create", kind="cube", name="Muro"))


# -- forms that are not recognised -----------------------------------------------------------------

@pytest.mark.parametrize("tool, arguments", [
    ("object", {"action": "transform", "objects": ["Muro"], "location": [0, 0, 1], "collections": ["PPG Proxy"]}),
    ("object", {"action": "transform", "objects": ["Muro"], "location": [0, 0, 1], "instance": 99}),
    ("object", {"action": "explode", "objects": ["Muro"]}),
    ("object", {"objects": ["Muro"]}),
    ("object", {"action": "transform", "objects": "Muro", "location": [0, 0, 1]}),
    ("object", {"action": "transform", "objects": ["Muro"], "location": "US12"}),
    ("object", {"action": "select", "objects": ["US12"]}),
    ("object", {"action": "proxy", "objects": ["Muro"]}),
    ("object", {"action": "delete", "objects": ["Muro"], "mode": "unlink"}),
    ("object", {"action": "collection", "collection": "PPG Proxy", "mode": "flags", "options": {"hide_render": True}}),
    ("object", {"action": "collection", "collection": RECON, "mode": "rename", "name": "X"}),
    ("object", {"action": "collection", "objects": ["Muro"], "collection": "PPG Proxy"}),
    ("object", {"action": "collection", "objects": ["Muro"], "collection": RECON, "mode": "move", "options": {"mode": "flags"}}),
    ("object", {"action": "create", "kind": "cube", "name": "A", "collection": "PPG Proxy"}),
    ("object", {"action": "create", "kind": "cube", "name": "A", "collection": "Altrove"}),
    ("object", {"action": "create", "kind": "camera", "name": "A"}),
    ("object", {"action": "create", "kind": "cube"}),
    ("object", {"action": "create", "kind": "cube", "name": "US12"}),
    ("object", {"action": "create", "kind": "cube", "name": "US12 mesh"}),
    ("object", {"action": "create", "kind": "cube", "name": "x" * 64}),
    ("object", {"action": "create", "kind": "cube", "name": "a*"}),
    ("object", {"action": "create", "kind": "cube", "name": "A", "options": {"enter_editmode": True}}),
    ("object", {"action": "create", "kind": "text", "name": "A", "options": {"font": "/tmp/x.ttf"}}),
    ("object", {"action": "create", "kind": "curve", "name": "US12", "options": {"points": [[0, 0, 0], [1, 0, 0]], "replace": True}}),
    ("object", {"action": "create", "kind": "instance", "name": "A", "options": {"collection": "PPG Proxy"}}),
    ("object", {"action": "create", "kind": "empty", "name": "A", "options": {"collection": "PPG Proxy"}}),
    ("object", {"action": "duplicate", "objects": ["US12"], "name": "A", "linked": True}),
    ("object", {"action": "duplicate", "objects": ["US12"], "name": "A", "collection": "PPG Proxy"}),
    ("object", {"action": "scatter", "objects": ["US12"], "surface": ["Rilievo"]}),
    ("object", {"action": "scatter", "objects": ["Palma"], "surface": ["Rilievo"], "count": 5000}),
    ("object", {"action": "custom_props", "objects": ["Muro"], "props": {"ppg_file": "proxy/US12.glb"}}),
    ("object", {"action": "custom_props", "objects": ["Palma"], "unset": ["illustrative"]}),
    ("modifier", {"action": "add", "objects": ["Muro"], "type": "NODES", "props": {"node_group": "G"}}),
    ("modifier", {"action": "add", "objects": ["Muro"], "type": "MESH_CACHE", "props": {"filepath": "/tmp/x"}}),
    ("modifier", {"action": "add", "objects": ["Muro"], "type": "DISPLACE", "props": {"texture": "T"}}),
    ("modifier", {"action": "add", "objects": ["Muro"], "type": "ARRAY", "props": {"count": 100000}}),
    ("modifier", {"action": "add", "objects": ["Muro"], "type": "BOOLEAN", "props": {"object.location": [0, 0, 0]}}),
    ("material", {"action": "set", "name": "M", "textures": {"base_color": "/Users/someone/foto.jpg"}}),
    ("material", {"action": "textures", "mode": "pack"}),
    ("material", {"action": "manifest", "path": "/tmp/m.json"}),
    ("material", {"action": "repair"}),
    ("material", {"name": "M"}),
    ("material", {"action": "assign", "name": "Che non c'è", "objects": ["Muro"]}),
    ("mesh_edit", {"op": "smash", "objects": ["Muro"]}),
    ("mesh_edit", {"objects": ["Muro"]}),
    ("mesh_edit", {"op": "set_geometry", "objects": ["A*"], "verts": [[0, 0, 0]]}),
    ("mesh_edit", {"op": "bevel", "objects": ["Muro"], "distance": 0.1, "select": {"domain": "edge", "file": "x"}}),
    ("mesh_edit", {"op": "set_face_material", "objects": ["Muro"], "material": "Che non c'è"}),
    ("exec", {"code": "1"}), ("file", {"action": "save"}), ("undo", {}), ("nodes", {"action": "apply"}),
    ("uv", {}), ("assets", {}), ("session", {}), ("render", {}), ("animate", {}), ("stage", {}), ("bake", {}), ("scene", {}),
])
def test_what_is_not_recognised_is_refused(blender, built, tool, arguments):
    assert refused(blender, build(built, tool, **arguments))


def test_the_call_itself_is_judged(blender, built):
    step = {"action": "delete", "objects": ["Muro"]}
    for call in ({}, {"tool": "object"}, {"tool": "object", "arguments": [step]}, {"tool": ["object"], "arguments": step},
                 {"tool": "object", "arguments": step, "pid": 7}, {"tool": "object", "arguments": step, "context": "sì"},
                 {"tool": "object", "arguments": step, "epoch": "Fase I", "context": True},
                 {"tool": "object", "arguments": step, "epoch": "Fase IX"}):
        assert refused(blender, built.run("build", call)), call


def test_a_batch_with_one_bad_step_is_refused_whole(blender, built):
    good = ("object", {"action": "create", "kind": "cube", "name": "Torre"})
    for bad in (("object", {"action": "delete", "objects": ["US12"]}), ("exec", {"code": "1"}), ("batch", {"steps": []}),
                ("mesh_set", {"object": "US12", "verts": [[0, 0, 0]]}), ("scene", {"view_layer_action": "create"}),
                ("file", {"action": "save"}), ("render", {"action": "configure"})):
        assert refused(blender, batch(built, good, bad), "2")
    assert refused(blender, built.run("build", {"tool": "batch", "arguments": {"steps": [{"op": "object", "args": {}, "x": 1}]}}))
    for arguments in ({}, {"steps": []}, {"steps": "x"}, {"steps": [7]}, {"steps": [], "atomic": False},
                      {"steps": [{"op": "object", "args": good[1]}] * 101},
                      {"steps": [{"op": "object", "args": good[1]}], "atomic": False}):
        assert refused(blender, built.run("build", {"tool": "batch", "arguments": arguments}))


def test_a_batch_follows_its_own_steps(blender, built):
    answer = batch(built, ("object", {"action": "create", "kind": "cube", "name": "Torre"}),
                   ("material", {"action": "set", "name": "Calce", "objects": ["Torre"]}),
                   ("object", {"action": "rename", "objects": ["Torre"], "name": "Torretta"}),
                   ("material", {"action": "set", "name": "Calce", "roughness": 1}),
                   ("modifier", {"action": "add", "objects": ["Torretta"], "type": "BEVEL", "props": {"width": 0.02}}),
                   ("measure", {"action": "bounds", "objects": ["US*"]}), epoch="Fase I")
    assert "error" not in answer and answer["created"] == ["Torretta"]
    assert [s["step"] for s in answer["steps"]] == [1, 2, 3, 4, 5, 6]
    blender.calls.clear()
    assert refused(blender, batch(built, ("object", {"action": "rename", "objects": ["Torretta"], "name": "B"}),
                                  ("object", {"action": "delete", "objects": ["Torretta"]})), "Torretta")


def test_a_name_taken_out_of_the_scene_is_not_used(blender, built):
    """Blender would call the new one Muro.001, and the next step would change the other."""
    blender.elsewhere["Nascosto"] = []
    assert refused(blender, batch(built, ("object", {"action": "create", "kind": "cube", "name": "Nascosto"}),
                                  ("object", {"action": "delete", "objects": ["Nascosto"]})), "Nascosto")


def test_the_read_only_collections_are_those_of_the_live_link():
    tree = ast.parse((Path(recon_guard.__file__).parent / "blender_live.py").read_text(encoding="utf-8"))
    found = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "COLLECTIONS")
    assert tuple(found.values()) == recon_guard.LIVE


def test_the_guard_alone():
    scene = {"objects": {"US12": {"type": "MESH", "writable": False}, "Muro": {"type": "MESH", "writable": True, "own_data": True}},
             "collections": {RECON: True, "PPG Proxy": False}, "materials": {}}
    assert rt.guard("object", {"action": "transform", "objects": ["Muro"], "location": [0, 0, 1]}, scene) is None
    assert "US12" in rt.guard("object", {"action": "transform", "objects": ["US12"], "location": [0, 0, 1]}, scene)
    assert rt.guard("object", {"action": "create", "kind": "cube", "name": "A"}, scene)  # no collection said
    assert rt.guard("object", {"action": "create", "kind": "cube", "name": "A", "collection": RECON}, scene) is None
    assert rt.guard("exec", {"code": "1"}, scene) and rt.guard("undo", {"steps": 3}, scene)
    for odd in (None, [], "x", {"action": {}}, {"action": "delete", "objects": [None]}, {"action": "delete", "objects": [{}]}):
        assert rt.guard("object", odd, scene)
    assert rt.guard("object", {"action": "delete", "objects": ["Muro"]}, {})  # nothing known: nothing allowed
    assert set(scene["objects"]) == {"US12", "Muro"}  # the scene given is not changed


# -- where things go -------------------------------------------------------------------------------

def test_new_objects_go_into_the_epoch_collection(blender, session):
    answer = build(session, "object", epoch="fase ii", action="create", kind="cube", name="Muro")
    assert blender.objects["Muro"]["collections"] == ["Fase II"]
    assert blender.state["tree"][RECON] == ["Fase II"] and RECON in blender.state["tree"]["Scene Collection"]
    assert answer["created"] == ["Muro"] and answer["collection"] == "Fase II"
    assert len([c for c in blender.calls if c[0] == "batch" and c[1].get("atomic") is not False]) == 1  # one undo step
    build(session, "mesh_edit", op="set_geometry", objects=["Volta"], verts=[[0, 0, 0], [1, 0, 0], [0, 1, 0]], faces=[[0, 1, 2]])
    assert blender.objects["Volta"]["collections"] == [RECON]  # no epoch said
    build(session, "object", epoch="Fase II", action="create", kind="cube", name="Muro 2")
    assert blender.state["tree"][RECON] == ["Fase II"]


def test_an_epoch_whose_name_the_user_gave_to_a_collection(blender, session):
    blender.collection("Fase II")
    assert "error" not in build(session, "object", epoch="Fase II", action="create", kind="cube", name="Muro")
    assert blender.objects["Muro"]["collections"] == ["Fase II (ricostruzioni)"]
    assert "error" not in build(session, "object", epoch="Fase II", action="create", kind="cube", name="Muro 2")
    assert blender.objects["Muro 2"]["collections"] == ["Fase II (ricostruzioni)"]


def test_a_copy_of_the_survey_is_no_longer_followed_by_the_link(blender, session):
    """ppg_file on a copy would make the live link remove or replace it with the survey."""
    answer = build(session, "object", epoch="Fase I", action="duplicate", objects=["US12"], name="Suolo antico")
    assert "error" not in answer
    copy = blender.objects["Suolo antico"]
    assert copy["collections"] == ["Fase I"] and not [k for k in copy["props"] if k.startswith("ppg_")]
    assert blender.objects["US12"]["props"]["ppg_file"] == "proxy/US12.glb"
    assert "error" not in build(session, "object", action="transform", objects=["Suolo antico"], location=[0, 0, 0.3], relative=True)


def test_the_context_is_writable_and_marked(blender, session):
    assert "error" not in build(session, "object", context=True, action="create", kind="cone", name="Palma")
    assert blender.objects["Palma"]["collections"] == [CONTEXT]
    assert blender.objects["Palma"]["props"]["illustrative"] is True
    assert "error" not in build(session, "object", context=True, action="scatter", objects=["Palma"], surface=["Rilievo"], count=3)
    assert blender.objects["Palma.003"]["props"]["illustrative"] is True
    assert "error" not in build(session, "object", action="delete", objects=["Palma.003"])
    blender.calls.clear()
    # what is illustrative does not become a reconstruction, nor the other way round by a copy without its mark
    assert refused(blender, build(session, "object", action="collection", objects=["Palma"], collection=RECON), "Contesto")
    assert refused(blender, build(session, "object", action="duplicate", objects=["Palma"], name="P", collection=RECON), "Contesto")
    assert refused(blender, build(session, "object", action="scatter", objects=["Palma"], surface=["Rilievo"], collection=RECON))


def test_a_prototype_is_instanced_in_the_context(blender, built):
    answer = batch(built, ("object", {"action": "collection", "collection": "Palme", "parent": CONTEXT, "options": {"mode": "create"}}),
                   ("object", {"action": "create", "kind": "cylinder", "name": "Tronco", "collection": "Palme"}),
                   ("object", {"action": "create", "kind": "instance", "name": "Palma A", "options": {"collection": "Palme"}}),
                   context=True)
    assert "error" not in answer
    assert blender.objects["Tronco"]["props"]["illustrative"] and blender.objects["Palma A"]["collections"] == [CONTEXT]


# -- undo ------------------------------------------------------------------------------------------

def test_undo_goes_back_one_build(blender, session):
    build(session, "object", action="create", kind="cube", name="Muro")
    build(session, "object", action="create", kind="cube", name="Torre")
    answer = session.run("undo", {})
    assert answer["undone"] == 1 and "Torre" not in blender.objects and "Muro" in blender.objects
    assert session.turn_objects == ["Muro"]
    assert session.run("undo", {"steps": 5})["undone"] == 1
    assert "Muro" not in blender.objects and "US12" in blender.objects


def test_undo_stays_within_the_session(blender, session):
    blender.user(lambda s: s["objects"].update(Mio=thing("Collection")))
    assert "error" in session.run("undo", {})
    assert "Mio" in blender.objects and blender.changes() == []
    build(session, "object", action="create", kind="cube", name="Muro")
    assert session.run("undo", {"steps": 9})["undone"] == 1
    assert "error" in session.run("undo", {})
    assert "Mio" in blender.objects


def test_undo_does_not_take_back_what_the_user_did_after(blender, session):
    build(session, "object", action="create", kind="cube", name="Muro")
    blender.user(lambda s: s["objects"].update(Mio=thing("Collection")))
    answer = session.run("undo", {})
    assert "error" in answer and "Mio" in blender.objects and "Muro" in blender.objects
    assert blender.at == len(blender.history) - 1  # done again


def test_undo_after_the_user_s_own_undo(blender, session):
    build(session, "object", action="create", kind="cube", name="Muro")
    build(session, "object", action="create", kind="cube", name="Torre")
    blender._undo({})  # Ctrl+Z
    assert session.run("undo", {})["undone"] == 1
    assert "Muro" not in blender.objects and blender.at == 0


def test_another_session_s_builds_are_not_undone(blender, session):
    build(session, "object", action="create", kind="cube", name="Muro")
    later = rt.LiveSession(blender, pid=4242, matrix=matrix())
    assert "error" in later.run("undo", {}) and "Muro" in blender.objects


@pytest.mark.parametrize("arguments", [{"redo": True}, {"steps": 0}, {"steps": "2"}, {"steps": True}, {"steps": 1000}])
def test_undo_takes_a_number_of_steps_only(blender, built, arguments):
    assert refused(blender, built.run("undo", arguments))


# -- what the model is told ------------------------------------------------------------------------

def test_scene_lists_units_with_epoch_and_relations_and_no_shift(blender, built):
    blender.selected = ["US12", "Cubo utente"]
    answer = built.run("scene", {})
    units = {u["name"]: u for u in answer["units"]}
    assert units["1.US13"]["epoch"] == "Fase II" and units["1.US13"]["relations"]["overlies"] == ["1.US12"]
    assert units["1.US12"]["relations"] == {"overlies (inverse)": ["1.US13"]}
    assert (units["1.USM14"]["type"], units["1.USM14"]["area"]) == ("USM", "1")
    assert units["1.US12"]["object"] == "US12" and "object" not in units["1.USM14"]
    objects = {o["name"]: o for o in answer["objects"]}
    assert objects["US12"]["collection"] == "PPG Proxy" and objects["US12"]["properties"]["ppg_volume_m3"] == 1.5
    assert objects["Muro"]["writable"] is True and objects["US12"]["writable"] is False
    assert objects["Palma"]["properties"] == {"illustrative": True} and "Cubo utente" not in objects
    assert answer["selected_units"] == ["1.US12"]
    assert [e["name"] for e in answer["epochs"]] == ["Fase I", "Fase II"]
    said = json.dumps(answer)
    for secret in ("shift", "486298", "2577982", "32640", "ppg_file", "ppg_sha1", "Khutm", "/Users"):
        assert secret not in said


def test_scene_is_asked_by_part(blender, built):
    assert [u["name"] for u in built.run("scene", {"epoch": "Fase II"})["units"]] == ["1.US13"]
    answer = built.run("scene", {"names": ["*14", "Muro"]})
    assert [u["name"] for u in answer["units"]] == ["1.USM14"] and [o["name"] for o in answer["objects"]] == ["Muro"]
    assert "error" in built.run("scene", {"epoch": "Fase IX"}) and "error" in built.run("scene", {"file": "x"})


def test_a_long_scene_fits_and_says_what_is_left(blender, session):
    for k in range(300):
        blender.state["objects"][f"US{k + 100}"] = thing("PPG Proxy", ppg_file=f"{k}.glb", ppg_us=str(k + 100))
    seen, offset = set(), 0
    while offset is not None:
        answer = session.run("scene", {"offset": offset})
        assert len(json.dumps(answer, ensure_ascii=False)) <= rt.ANSWER
        assert answer["objects_total"] == 304
        seen |= {o["name"] for o in answer["objects"]}
        assert answer.get("next_offset", 10**9) > offset
        offset = answer.get("next_offset")
    assert len(seen) == 304


def test_scene_without_a_matrix(blender):
    answer = rt.LiveSession(blender, pid=1).run("scene", {})
    assert answer["units"] == [] and answer["objects"]


def test_the_measures_reach_the_model_cut_short(blender, session):
    blender.answers["measure"] = {"text": "x" * 9000, "data": {"samples": 2000, "points": [[k, k, 0.5] for k in range(2000)],
                                                             "items": [{"name": "US12", "faces": 250000}]}}
    answer = session.run("measure", {"action": "surface_sample", "objects": ["US12"]})
    assert answer["data"]["samples"] == 2000 and answer["data"]["items"] == [{"name": "US12", "faces": 250000}]
    shown = len(answer["data"]["points"])
    assert 0 < shown < 100 and answer["data"]["points_left_out"] == 2000 - shown
    assert len(json.dumps(answer, ensure_ascii=False)) <= rt.ANSWER


def test_where_the_scene_lies_does_not_reach_the_model(blender, session):
    blender.answers["measure"] = {"text": "ok", "data": {"size": [1, 2, 3], "ppg_shift": [486298, 2577982, 197], "in": {"crs": "EPSG:32640"}}}
    assert session.run("measure", {}) == {"text": "ok", "data": {"size": [1, 2, 3], "in": {}}}


def test_measure_and_look_take_only_what_is_read(blender, session):
    assert "error" not in session.run("measure", {"action": "distance", "objects": ["US12", "US13"]})
    assert "error" not in session.run("look", {"targets": ["US12"], "labels": True})
    calls = len(blender.calls)
    for name, arguments in (("measure", {"action": "explode"}), ("measure", {"path": "/tmp/x"}), ("measure", {"instance": 1}),
                            ("look", {"overlay": "/Users/someone/foto.jpg"}), ("look", {"view": "image", "targets": ["/etc/x"]}),
                            ("look", {"shading": "wireframe"}), ("look", {"pose": {"eye": [0, 0, 0], "target": [1, 1, 1], "x": 1}})):
        assert "error" in session.run(name, arguments), arguments
    assert len(blender.calls) == calls


@pytest.mark.parametrize("path, left", [("/Users/someone/Scavi 2026/x.blend", "x.blend"), ("~/scavi/x.blend", "x.blend"),
                                        (r"C:\Users\someone\x.blend", "x.blend"), (r"\\server\someone\x.blend", "x.blend")])
def test_a_path_is_reduced_to_its_file_name(blender, session, path, left):
    blender.answers["measure"] = {"error": f"cannot read '{path}'"}
    said = session.run("measure", {})["error"]
    assert left in said and "someone" not in said and "scavi" not in said
    blender.answers["measure"] = {"text": f"file {path}", "data": {"rows": [{"file": path, path: 1}]}}
    said = json.dumps(session.run("measure", {}))
    assert left in said and "someone" not in said and "scavi" not in said
    blender.answers["batch"] = {"error": f"Batch step failed: {path}"}
    said = build(session, "object", action="create", kind="cube", name="Muro")["error"]
    assert "someone" not in said


def test_dead_blender_answers_an_italian_error(blender, session):
    blender.running = False
    for name, arguments in (("scene", {}), ("measure", {}), ("look", {}), ("undo", {}),
                            ("build", {"tool": "object", "arguments": {"action": "create", "kind": "cube", "name": "A"}})):
        assert "Blender non risponde" in session.run(name, arguments)["error"]


@pytest.mark.parametrize("said", ["no Blender instance found for pid 4242.\nOpen Blender with the rust-blender-mcp extension enabled",
                                  "Lost the connection to Blender: closed. Call again to reconnect"])
def test_a_blender_closed_under_the_server(blender, session, said):
    for tool in ("scene", "measure"):
        blender.answers[tool] = {"error": said}
        assert "Blender non risponde" in session.run(tool, {})["error"]


def test_a_failure_of_blender_is_told_and_nothing_is_kept(blender, session):
    blender.answers["batch"] = {"error": "Batch step [1] object failed"}
    assert "Batch step" in build(session, "object", action="create", kind="cube", name="Muro")["error"]
    assert session.turn_objects == []


def test_a_build_that_ends_after_the_time_is_counted(blender, session, monkeypatch):
    real = blender._batch

    def late(a):
        answer = real(a)
        return {"error": "Il server MCP non ha risposto entro 60 s"} if a.get("atomic") is not False else answer
    monkeypatch.setattr(blender, "_batch", late)
    assert build(session, "object", action="create", kind="cube", name="Muro")["created"] == ["Muro"]
    assert session.run("undo", {})["undone"] == 1 and "Muro" not in blender.objects


def test_an_unforeseen_failure_is_an_error_too(blender, session, monkeypatch):
    monkeypatch.setattr(blender, "call", lambda *a: 1 / 0)
    assert "ZeroDivisionError" in session.run("scene", {})["error"]
    assert "error" in session.run("format", {}) and "error" in session.run("scene", None)


def test_a_listing_without_end_is_given_up(blender, session, monkeypatch):
    blender.answers["scene"] = None
    page = {"text": "objects 1-1 of 9:\nUS12  MESH  in [PPG Proxy]\n",
            "data": {"active": "V", "view_layers": [{"name": "V", "collections": [{"name": "Scene Collection", "depth": 0}]}],
                     "total": 9, "offset": 0, "next_offset": 0, "objects": [{"name": "US12", "type": "MESH", "props": {}}]}}
    blender.answers["scene"] = page
    start = time.monotonic()
    assert "error" in session.run("scene", {}) and time.monotonic() - start < 5


# -- proposals -------------------------------------------------------------------------------------

def propose(session, **more):
    return session.run("recon_propose", {"name": "Muro nord", "completes": ["1.US12"], "epoch": "Fase II",
                                         "method": "per simmetria con il muro sud", **more})


def test_a_proposal_takes_what_was_built_in_the_turn(blender, built):
    answer = propose(built)
    assert answer["proposal"] and answer["objects"] == ["Muro"] and answer["type"] == "USVs" and answer["part"] == "missing"
    assert answer["measures"] == {"size_m": [2, 1, 3], "height_m": 3, "box_footprint_m2": 2, "volume_m3": 6}
    assert answer["left_out"] == ["Palma"]  # illustrative: said, not proposed
    kept = built.proposals[answer["proposal"]]
    assert kept["completes"] == [{"id": "n12", "name": "1.US12"}] and kept["epoch"] == {"id": "e2", "name": "Fase II"}


def test_the_ledger_takes_the_place_of_the_memory(blender, built):
    taken = []
    built.propose = lambda p: taken.append(p) or {"id": "r7", "note": "nel pannello"}
    answer = propose(built, type="USVn", part="whole", rests_on=["us14"], objects=["Muro"])
    assert answer["proposal"] == "r7" and answer["note"] == "nel pannello" and built.proposals == {}
    assert taken[0]["rests_on"] == [{"id": "n14", "name": "1.USM14"}] and taken[0]["objects"] == ["Muro"]


def test_illustrative_objects_are_not_proposed(blender, built):
    for more in ({"objects": ["Palma"]}, {"objects": ["*"]}, {"name": "Palma"}):
        assert "Contesto" in propose(built, **more)["error"]
    built.new_turn()
    build(built, "object", context=True, action="create", kind="cone", name="Cespuglio")
    assert "Contesto" in propose(built)["error"]
    assert built.proposals == {}


def test_a_proposal_that_lacks_something_asks(blender, built):
    for more, word in (({"epoch": None}, "Fase I"), ({"epoch": "Fase IX"}, "Fase II"), ({"completes": []}, "unità"),
                       ({"completes": ["US99"]}, "US99"), ({"type": "US"}, "USVs"), ({"part": "half"}, "part"),
                       ({"method": " "}, "method"), ({"name": ""}, "name"), ({"objects": ["US12"]}, "US12"),
                       ({"objects": ["Torre"]}, "Torre"), ({"epoch": "Fase I"}, "Fase II"), ({"altro": 1}, "altro")):
        assert word in propose(built, **more)["error"], more
    built.new_turn()
    assert "error" in propose(built)  # nothing built in this turn
    built.matrix = None
    assert "em.json" in propose(built, objects=["Muro"])["error"]


# -- the program -----------------------------------------------------------------------------------

def test_the_tools_offered(blender, built):
    plugin_tools = pytest.importorskip("pyarchinit_photogrammetry.assistant.plugin_tools")
    assert built.turn_objects == ["Muro", "Palma"]
    tools = rt.assistant_tools(built)
    assert built.turn_objects == []  # the program asks for them at every request: a new turn
    assert [t.spec.name for t in tools] == ["scene", "measure", "look", "build", "undo", "recon_propose"]
    for tool in tools:
        assert isinstance(tool, plugin_tools.PluginTool) and tool.local_frame is True and tool.rounds == 40
        assert len("blender_em_" + tool.spec.name) <= 64 and tool.spec.parameters["type"] == "object"
        assert tool.spec.parameters["additionalProperties"] is False and tool.spec.description.isascii()
        json.dumps(tool.spec.parameters)
    by_name = {t.spec.name: t for t in tools}
    assert by_name["scene"].run({})["objects"]
    assert refused(blender, by_name["build"].run({"tool": "object", "arguments": {"action": "delete", "objects": ["US12"]}}))
    assert "polygon" in by_name["build"].spec.description


def test_the_privacy_filter_leaves_the_tools_their_measures(blender, built):
    privacy = pytest.importorskip("pyarchinit_photogrammetry.assistant.privacy")
    pytest.importorskip("pyarchinit_photogrammetry.assistant.plugin_tools")
    filter_ = privacy.Filter(None)
    answer = built.run("scene", {})
    safe = filter_.facts(answer, local_frame=True)
    assert len(safe["units"]) == 3 and len(safe["objects"]) == len(answer["objects"])


def test_the_plugin_is_imported_by_a_program_without_the_hook(monkeypatch):
    import importlib
    import sys

    monkeypatch.setitem(sys.modules, "pyarchinit_photogrammetry.assistant.plugin_tools", None)
    importlib.reload(sys.modules["ppg_blender_em.recon_tools"])
    with pytest.raises(ImportError):
        sys.modules["ppg_blender_em.recon_tools"].assistant_tools(None)

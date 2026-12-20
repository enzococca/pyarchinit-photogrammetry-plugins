"""The tools the assistant builds reconstructions with: what they refuse before Blender hears of it, where
the new objects go, what the model is told. Blender is :mod:`fake_blender`: nothing is started here."""
from __future__ import annotations

import ast
import json
import re
import time
from pathlib import Path

import pytest
from fake_blender import FakeBlender, box, thing

from ppg_blender_em import emjson, recon_guard, scene
from ppg_blender_em import recon_tools as rt
from ppg_blender_em.recon import Ledger

RECON, CONTEXT = "PPG Ricostruzioni", "PPG Contesto ambientale"


def matrix(**more):
    nodes = [{"id": "ge", "node_type": "geo_position", "name": "geo",
              "data": {"shift_x": 512340, "shift_y": 4183760, "shift_z": 197, "epsg": 32633}},
             {"id": "e1", "node_type": "EpochNode", "name": "Fase I", "data": {"start_time": -100, "end_time": 100}},
             {"id": "e2", "node_type": "EpochNode", "name": "Fase II", "data": {"start_time": 100, "end_time": 300}}]
    for us, kind in (("12", "US"), ("13", "US"), ("14", "USM")):
        nodes.append({"id": f"n{us}", "node_type": "US", "name": f"1.{kind}{us}",
                      "data": {"us": us, "area": "1", "unita_tipo": kind, "sito": "Colle Finto"}})
    edges = [{"id": f"f{n}", "edge_type": "has_first_epoch", "source": f"n{n}", "target": e}
             for n, e in ((12, "e1"), (13, "e2"), (14, "e1"))]
    edges.append({"id": "r1", "edge_type": "overlies", "source": "n13", "target": "n12"})
    return emjson.read({"header": {"format": "em.json"}, "graph": {"graph_id": "g", "nodes": nodes, "edges": edges}})


@pytest.fixture
def blender():
    return FakeBlender()


@pytest.fixture
def session(blender, tmp_path):
    return rt.LiveSession(blender, pid=4242, folders=scene.project_folders(root=tmp_path), matrix=matrix())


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
    later = rt.LiveSession(blender, pid=4242, matrix=matrix())  # another day: its mark is in the file
    assert "error" not in build(later, "material", action="set", name="Pietra", roughness=0.8)
    blender.user(lambda s: s["objects"]["US13"]["materials"].append("Pietra"))
    blender.calls.clear()
    assert refused(blender, build(built, "material", action="set", name="Pietra", roughness=0.1), "Pietra")


@pytest.mark.parametrize("take", [
    ("object", {"action": "create", "kind": "cube", "name": "Cubo", "material": "Pietra utente"}),
    ("mesh_edit", {"op": "set_geometry", "objects": ["Cubo"], "verts": [[0, 0, 0]], "material": "Pietra utente"}),
    ("mesh_edit", {"op": "set_face_material", "objects": ["Muro"], "material": "Pietra utente"}),
    ("material", {"action": "assign", "name": "Pietra utente", "objects": ["Muro"]}),
    ("material", {"action": "replace", "name": "Mat proxy", "replace_with": "Pietra utente", "objects": ["Muro"]}),
])
def test_a_material_of_the_user_does_not_become_ours_by_using_it(blender, built, take):
    blender.user(lambda s: s["materials"].append("Pietra utente"))
    edits = (("material", {"action": "set", "name": "Pietra utente", "roughness": 0.1}),
             ("set", {"target": "material:Pietra utente", "values": {"roughness": 0.1}}))
    for tool, arguments in edits:
        assert refused(blender, build(built, tool, **arguments), "Pietra utente")
    assert "error" not in build(built, take[0], **take[1])
    blender.calls.clear()
    for tool, arguments in edits:
        assert refused(blender, build(built, tool, **arguments), "Pietra utente")
    assert refused(blender, batch(built, take if take[1].get("objects") == ["Muro"] else ("measure", {}), edits[0]), "Pietra utente")


@pytest.mark.parametrize("tool, arguments", [
    ("material", {"action": "set", "name": "PPG aspetto Come 1.USM2", "roughness": 0.1}),
    ("material", {"action": "assign", "name": "PPG aspetto Come 1.USM2", "objects": ["Muro"]}),
    ("material", {"action": "replace", "name": "PPG aspetto Come 1.USM2", "replace_with": "Mat proxy", "objects": ["Muro"]}),
    ("material", {"action": "set", "name": "ppg Aspetto mio"}),
    ("set", {"target": "material:PPG aspetto Come 1.USM2", "values": {"roughness": 0.1}}),
    ("mesh_edit", {"op": "set_face_material", "objects": ["Muro"], "material": "PPG aspetto Come 1.USM2"}),
    ("object", {"action": "create", "kind": "cube", "name": "Cubo", "material": "PPG aspetto Come 1.USM2"}),
])
def test_the_materials_of_the_looks_are_of_the_plugin(built, blender, tool, arguments):
    """Read by their name, never written nor used: not even when they bear the mark of the assistant's."""
    blender.user(lambda s: (s["materials"].append("PPG aspetto Come 1.USM2"),
                            s["material_props"].update({"PPG aspetto Come 1.USM2": {"ppg_made": "PPG aspetto Come 1.USM2"}})))
    assert refused(blender, build(built, tool, **arguments), "spetto")


def test_the_mark_of_our_materials_cannot_be_forged(blender, built):
    blender.user(lambda s: s["materials"].append("Pietra utente"))
    for key in ("ppg_made", '["ppg_made"]', '["PPG_made"]', '[" ppg_made"]'):
        for target in ("material:Pietra utente", "object:Muro", 'objects["Muro"].modifiers["M"]'):
            assert refused(blender, build(built, "set", target=target, values={key: "assistant"}))
    for key in ("ppg_made", "PPG_step", "Ppg_file"):
        assert refused(blender, build(built, "object", action="custom_props", objects=["Muro"], props={key: "assistant"}))
        assert refused(blender, build(built, "object", action="custom_props", objects=["Muro"], unset=[key]))
    assert "error" not in build(built, "material", action="set", name="Calce")
    assert "error" not in build(built, "material", action="set", name="Calce", roughness=0.3)  # ours, though nothing uses it


def test_the_user_s_copy_of_our_material_is_the_user_s(blender, built):
    """Blender copies the custom properties with it, the mark too."""
    assert "error" not in build(built, "material", action="set", name="Calce")
    blender.user(lambda s: (s["materials"].append("Calce.001"), s["material_props"].update({"Calce.001": dict(s["material_props"]["Calce"])})))
    blender.calls.clear()
    assert refused(blender, build(built, "material", action="set", name="Calce.001", roughness=0.1), "Calce.001")
    assert "error" not in build(built, "material", action="set", name="Calce", roughness=0.1)


def test_no_mesh_of_the_user_becomes_ours(blender, built):
    """The same for the other blocks: the tools edit meshes and curves only, and give no object the mesh of another."""
    assert refused(blender, build(built, "object", action="duplicate", objects=["Cubo utente"], name="C", linked=True), "linked")
    for tool, arguments in (("set", {"target": "object:Muro", "values": {"data": "Cubo utente mesh"}}),
                            ("object", {"action": "create", "kind": "cube", "name": "C", "options": {"data": "Cubo utente mesh"}}),
                            ("set", {"target": "node_group:G", "values": {"x": 1}}), ("set", {"target": "texture:T", "values": {"x": 1}}),
                            ("set", {"target": "mesh:Cubo utente mesh", "values": {"x": 1}})):
        assert refused(blender, build(built, tool, **arguments))
    assert "error" not in build(built, "object", action="duplicate", objects=["Cubo utente"], name="C")
    assert blender.objects["C"]["data"] is None  # its own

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


@pytest.mark.parametrize("name", ["Muro  antico", "a, b", "x  parent Muro", "x  in [PPG Ricostruzioni]", "x\u2028y", "x\x85y"])
def test_an_odd_name_of_the_user_does_not_stop_the_rest(blender, built, name):
    blender.user(lambda s: s["objects"].update({name: thing("Collection"), "Figlio": thing("Collection", parent=name)}))
    assert "error" not in build(built, "object", action="transform", objects=["Muro"], location=[0, 0, 1])
    blender.calls.clear()
    assert refused(blender, build(built, "object", action="delete", objects=[name]))


def test_a_row_that_is_not_one_stops_everything(blender, built):
    blender.user(lambda s: s["objects"].update({"x\nMuro  MESH  in [PPG Ricostruzioni]": thing("Collection")}))
    assert refused(blender, build(built, "object", action="transform", objects=["Muro"], location=[0, 0, 1]), "non si legge")


class Changed:
    """The server with the answers of one tool altered."""

    def __init__(self, blender, change):
        self.blender, self.change = blender, change

    def __getattr__(self, name):
        return getattr(self.blender, name)

    def call(self, tool, arguments=None, **kw):
        return self.change(tool, arguments or {}, self.blender.call(tool, arguments, **kw))


def _with(blender, change):
    return rt.LiveSession(Changed(blender, change), pid=4242, matrix=matrix())


def test_a_row_left_out_by_the_server_stops_everything(blender, built):
    def cut(tool, arguments, answer):
        if "coll" in arguments.get("fields", []):
            answer["text"] = re.sub(r"(?m)^Cubo utente  MESH.*$", "Cubo utente  MESH  (row left out: too long)", answer["text"])
        return answer
    assert refused(blender, build(_with(blender, cut), "object", action="transform", objects=["Muro"], location=[0, 0, 1]), "Cubo utente")


def test_a_scene_that_changes_while_it_is_read_stops_everything(blender, built):
    def less(tool, arguments, answer):
        if "props" in arguments.get("fields", []):
            answer["data"]["objects"].pop()
            answer["data"]["total"] -= 1
        return answer
    assert refused(blender, build(_with(blender, less), "object", action="transform", objects=["Muro"], location=[0, 0, 1]))


def test_two_objects_of_one_name_are_both_read_only(blender, built):
    """The one of a linked library may have the name of one of the file."""
    def twice(tool, arguments, answer):
        if tool == "scene" and "fields" in arguments:
            rows, lines = answer["data"]["objects"], answer["text"].split("\n")
            head = next(i for i, line in enumerate(lines) if line.startswith("objects "))
            at = next(i for i, row in enumerate(rows) if row["name"] == "Muro")
            lines.insert(head + 1 + len(rows), lines[head + 1 + at])
            rows.append(dict(rows[at]))
            answer["data"]["total"] += 1
            answer["text"] = "\n".join(lines)
        return answer
    assert refused(blender, build(_with(blender, twice), "object", action="transform", objects=["Muro"], location=[0, 0, 1]), "Muro")


def test_a_collection_whose_name_reads_as_two(blender, built):
    name = f"{RECON}, {RECON}"
    blender.user(lambda s: (s["tree"]["Scene Collection"].append(name), s["objects"].update(Mio=thing(name))))
    assert refused(blender, build(built, "object", action="transform", objects=["Mio"], location=[0, 0, 1]), "sola lettura")


def test_a_material_with_more_users_than_are_named(blender, built):
    assert "error" not in build(built, "material", action="set", name="Calce")
    blender.user(lambda s: s["objects"].update({f"M{i}": thing(RECON, materials=["Calce"]) for i in range(60)}))
    blender.user(lambda s: s["objects"].update(Mio=thing("Collection", materials=["Calce"])))
    blender.calls.clear()
    assert refused(blender, build(built, "material", action="set", name="Calce", roughness=0.1), "Calce")


def test_two_materials_of_one_name_are_both_read_only(blender, built):
    """The one of a linked library may have the name of one of the file."""
    for name in ("Calce", "Mattoni"):
        assert "error" not in build(built, "material", action="set", name=name)
    blender.user(lambda s: s["materials"].append("Calce"))
    blender.calls.clear()
    assert refused(blender, build(built, "material", action="set", name="Calce", roughness=0.1), "Calce")
    assert refused(blender, build(built, "set", target="material:Calce", values={"roughness": 1}), "Calce")
    assert "error" not in build(built, "material", action="set", name="Mattoni", roughness=0.1)
    assert "error" not in build(built, "object", action="transform", objects=["Muro"], location=[0, 0, 1])


def test_the_mark_is_read_only_when_it_is_there_once():
    line = '  ["ppg_made"]: "assistant"'
    assert recon_guard.marked("<M>\n" + line, "ppg_made") == "assistant"
    assert recon_guard.marked(line + "\n" + line, "ppg_made") is None and recon_guard.marked("x\u2028" + line, "ppg_made") is None


def test_the_build_holds_for_the_scene_that_was_read(blender, built):
    revision = blender.revision
    build(built, "object", action="transform", objects=["Muro"], location=[0, 0, 1])
    call = next(a for t, a in reversed(blender.calls) if t == "batch" and a.get("atomic"))
    assert call["expected_revision"] == revision


# -- text that looks like a listing ----------------------------------------------------------------

BREAKS = ["\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\r", "\n"]
FORGED = "Cubo utente  MESH  in [PPG Ricostruzioni]  scale (1, 1, 1)  dims (1, 1, 1)  12t eval"


@pytest.mark.parametrize("brk", BREAKS)
def test_a_property_never_passes_for_a_row_of_the_listing(blender, built, brk):
    """``Cubo utente`` is the user's; the row after ``Cubo utent`` was once read from the property of that one."""
    assert "error" not in build(built, "object", action="create", kind="cube", name="Cubo utent")
    blender.calls.clear()
    forged = f"x{brk}{FORGED}  data Cubo utente mesh (1 users)  props {{"
    assert refused(blender, build(built, "object", action="custom_props", objects=["Cubo utent"], props={"nota": forged}), "nota")
    assert refused(blender, build(built, "set", target="object:Cubo utent", values={'["nota"]': forged}), "nota")
    blender.user(lambda s: s["objects"]["Cubo utent"]["props"].update(nota=forged))  # even if it got there
    blender.calls.clear()
    assert refused(blender, build(built, "mesh_edit", op="decimate", objects=["Cubo utente"], ratio=0.1), "sola lettura")


@pytest.mark.parametrize("brk", BREAKS)
def test_no_name_breaks_a_line(blender, built, brk):
    name = f"x{brk}{FORGED}"[:60]
    for tool, arguments in (("object", {"action": "create", "kind": "cube", "name": name}),
                            ("object", {"action": "rename", "objects": ["Muro"], "name": name}),
                            ("object", {"action": "duplicate", "objects": ["Muro"], "name": name}),
                            ("object", {"action": "collection", "mode": "create", "collection": name, "parent": RECON}),
                            ("mesh_edit", {"op": "set_geometry", "objects": [name], "verts": [[0, 0, 0]]}),
                            ("material", {"action": "set", "name": name}),
                            ("modifier", {"action": "add", "objects": ["Muro"], "type": "BEVEL", "name": name}),
                            ("object", {"action": "custom_props", "objects": ["Muro"], "props": {name: 1}}),
                            ("object", {"action": "delete", "objects": [name]})):
        assert refused(blender, build(built, tool, **arguments)), (tool, arguments)


@pytest.mark.parametrize("brk", BREAKS[:-1])
def test_names_of_the_user_that_break_a_line(blender, built, brk):
    """In the name of an object, of a collection and of a material: what is the user's stays read-only."""
    def change(s):
        s["tree"]["Scene Collection"].append(f"c{brk}{FORGED}")
        s["objects"][f"o{brk}{FORGED}"] = thing(f"c{brk}{FORGED}", materials=[f"m{brk}{FORGED}"])
        s["materials"].append(f"m{brk}{FORGED}")
    blender.user(change)
    assert refused(blender, build(built, "mesh_edit", op="decimate", objects=["Cubo utente"], ratio=0.1), "sola lettura")
    assert refused(blender, build(built, "object", action="delete", objects=["o*"]), "sola lettura")
    assert "error" not in build(built, "object", action="transform", objects=["Muro"], location=[0, 0, 1])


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
    ("object", {"action": "transform", "objects": "US12", "location": [0, 0, 1]}),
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


def test_copies_made_in_the_same_batch_are_marked_too(blender, session):
    answer = batch(session, ("object", {"action": "create", "kind": "cone", "name": "Palma"}),
                   ("object", {"action": "scatter", "objects": ["Palma"], "surface": ["Rilievo"], "count": 3}), context=True)
    assert [s["step"] for s in answer["steps"]] == [1, 2] and [s["tool"] for s in answer["steps"]] == ["object", "object"]
    copies = [n for n in blender.objects if n.startswith("Palma")]
    assert len(copies) == 4 and all(blender.objects[n]["props"].get("illustrative") is True for n in copies)


@pytest.mark.parametrize("then", [("object", {"action": "scatter", "objects": ["Muro"], "surface": ["Rilievo"], "count": 2}),
                                  ("mesh_edit", {"op": "separate_loose", "objects": ["Muro"]}),
                                  ("object", {"action": "duplicate", "objects": ["Muro"], "name": "Muro 2"})])
def test_the_pieces_of_a_copy_are_not_followed_by_the_link(blender, session, then):
    assert "error" not in batch(session, ("object", {"action": "duplicate", "objects": ["US12"], "name": "Muro"}), then)
    pieces = [n for n in blender.objects if n.startswith("Muro")]
    assert len(pieces) >= 2 and not [k for n in pieces for k in blender.objects[n]["props"] if k.startswith("ppg_")]


@pytest.mark.parametrize("name", ["PPG Camere", "ppg camere", "PPG Proxy", "PPG rilievo", RECON, CONTEXT.upper(), "\uff30PG Camere"])
def test_the_reserved_names_are_not_given(blender, built, name):
    blender.user(lambda s: [s["tree"]["Scene Collection"].remove(c) for c in ("PPG Camere", "PPG Rilievo")])
    del blender.objects["IMG_1"], blender.objects["Rilievo"]
    for arguments in ({"action": "collection", "mode": "create", "collection": name, "parent": RECON},
                      {"action": "collection", "collection": name, "parent": RECON, "options": {"mode": "create"}},
                      {"action": "rename", "objects": ["Muro"], "name": name}, {"action": "create", "kind": "cube", "name": name}):
        assert refused(blender, build(built, "object", **arguments), "riservato")


def test_an_epoch_called_as_a_reserved_collection(blender, session):
    session.matrix.epochs[0].name = "ppg proxy"
    build(session, "object", epoch="PPG Proxy", action="create", kind="cube", name="Muro")
    assert blender.objects["Muro"]["collections"] == ["ppg proxy (ricostruzioni)"]


def test_what_the_user_s_objects_refer_to_is_not_consumed(blender, built):
    build(built, "object", action="create", kind="cube", name="Torre")
    blender.user(lambda s: s["objects"]["Cubo utente"].update(points_at=["Muro"]))
    blender.calls.clear()
    for tool, arguments in (("object", {"action": "delete", "objects": ["Muro"]}), ("object", {"action": "join", "objects": ["Torre", "Muro"]}),
                            ("mesh_edit", {"op": "boolean", "objects": ["Torre"], "other": "Muro"})):
        assert refused(blender, build(built, tool, **arguments), "Cubo utente", "Muro")
    assert "error" not in build(built, "object", action="join", objects=["Muro", "Torre"])  # the first one stays
    assert blender.objects["Cubo utente"]["points_at"] == ["Muro"]


def test_a_build_out_of_reason_is_refused_with_its_size(blender, built):
    blender.user(lambda s: s["objects"].update(Grande=thing(RECON, tris=900_000), Enorme=thing("PPG Rilievo", tris=40_000_000)))
    for tool, arguments in (("mesh_edit", {"op": "remesh", "objects": ["Muro"], "voxel_size": 0.005}),
                            ("modifier", {"action": "add", "objects": ["Grande"], "type": "ARRAY", "props": {"count": 1000}}),
                            ("modifier", {"action": "add", "objects": ["Grande"], "type": "SUBSURF", "props": {"levels": 3}}),
                            ("modifier", {"action": "add", "objects": ["Muro"], "type": "REMESH", "props": {"voxel_size": 0.005}}),
                            ("modifier", {"action": "set", "objects": ["Grande"], "name": "Array", "props": {"count": 500}}),
                            ("set", {"target": 'objects["Grande"].modifiers["S"]', "values": {"levels": 5}}),
                            ("mesh_edit", {"op": "subdivide", "objects": ["Grande"], "levels": 4}),
                            ("object", {"action": "scatter", "objects": ["Grande"], "surface": ["Rilievo"], "count": 1000}),
                            ("object", {"action": "create", "kind": "ico_sphere", "name": "S", "options": {"subdivisions": 12}})):
        answer = build(built, tool, **arguments)
        assert refused(blender, answer), (tool, arguments)
        assert "facce" in answer["error"] or tool == "object" and arguments["action"] == "create"
    # many steps, each within reason
    steps = [("modifier", {"action": "add", "objects": ["Muro"], "type": "ARRAY", "props": {"count": 100}})] * 4
    assert refused(blender, batch(built, *steps), "facce")
    # a size that the batch itself changed is not known: the remesh waits for the next build
    assert refused(blender, batch(built, ("modifier", {"action": "add", "objects": ["Muro"], "type": "ARRAY"}),
                                  ("mesh_edit", {"op": "remesh", "objects": ["Muro"], "voxel_size": 0.1})), "Muro")
    for tool, arguments in (("mesh_edit", {"op": "remesh", "objects": ["Muro"], "voxel_size": 0.05}),
                            ("object", {"action": "duplicate", "objects": ["Enorme"], "name": "Suolo antico"}),
                            ("modifier", {"action": "add", "objects": ["Muro"], "type": "ARRAY", "props": {"count": 20}})):
        assert "error" not in build(built, tool, **arguments), (tool, arguments)


def test_a_build_too_large_says_how_to_make_it_lighter(blender, built):
    blender.user(lambda s: s["objects"].update(Grande=thing(RECON, tris=900_000)))
    blender.calls.clear()
    answer = build(built, "mesh_edit", op="subdivide", objects=["Grande"], levels=4)
    assert refused(blender, answer, "decima una copia in una costruzione a parte", "usa quella copia")
    said = next(d for n, d, _ in rt._offered() if n == "build")
    assert "decimate a copy in a build of its own, then use that copy" in said


def test_a_name_is_not_used_twice_in_a_batch(blender, built):
    new = ("object", {"action": "create", "kind": "cube", "name": "Torre"})
    old = ("object", {"action": "delete", "objects": ["Muro"]})
    assert refused(blender, batch(built, old, ("object", {"action": "create", "kind": "cube", "name": "Muro"})), "Muro")
    assert refused(blender, batch(built, new, ("object", {"action": "delete", "objects": ["Torre"]}), new), "Torre")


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


def test_undo_does_not_take_back_the_live_link(blender, session):
    build(session, "object", action="create", kind="cube", name="Muro")
    blender.user(lambda s: s["objects"]["US12"]["props"].update(ppg_sha1="cd"))  # a sync, with its undo step
    assert "collegamento dal vivo" in session.run("undo", {})["error"]
    assert blender.objects["US12"]["props"]["ppg_sha1"] == "cd" and "Muro" in blender.objects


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
    blender.user(lambda s: s["objects"]["Palma"]["props"].update({f"ppg_look_{k}": "x" for k in ("was_0", "was_12", "slots", "of_tomorrow")}))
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
    for secret in ("shift", "512340", "4183760", "32633", "ppg_file", "ppg_sha1", "Colle Finto", "/Users"):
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
    blender.answers["measure"] = {"text": "ok", "data": {"size": [1, 2, 3], "ppg_shift": [512340, 4183760, 197],
                                                             "geo_position": [512340, 4183760], "in": {"crs": "EPSG:32633"}}}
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


def test_without_the_pid_no_blender_is_driven(blender):
    session = rt.LiveSession(blender, matrix=matrix())
    for name, arguments in (("scene", {}), ("measure", {}), ("look", {}), ("undo", {}),
                            ("build", {"tool": "object", "arguments": {"action": "create", "kind": "cube", "name": "A"}})):
        assert "Blender" in session.run(name, arguments)["error"]
    assert blender.calls == []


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
    kept = Ledger(built.folders).get(answer["proposal"])
    assert kept.completes == [{"id": "n12", "name": "1.US12"}] and kept.epoch == {"id": "e2", "name": "Fase II"}


def test_a_proposal_reaches_the_ledger(blender, built):
    built.request, built.provider, built.model = "Alza il muro", "anthropic", "un-modello"
    answer = propose(built, later=True)
    assert answer["unit"] == "1.USVs1" and answer["to_choose"] == [] and "error" not in answer
    [kept] = Ledger(built.folders).all()
    assert (kept.id, kept.unit, kept.objects, kept.later, kept.state) == (answer["proposal"], "1.USVs1", ["Muro"], True, "proposed")
    assert (kept.request, kept.provider, kept.model) == ("Alza il muro", "anthropic", "un-modello")
    assert (kept.volume, kept.height, kept.footprint) == (6, 3, 2) and RECON not in answer and CONTEXT not in kept.collections
    again = propose(built, name="Muro alto", type="USVn")
    assert again["unit"] == "1.USVn1" and again["replaces"] == ["Muro nord"] and len(Ledger(built.folders).all()) == 2


def test_what_the_user_chose_stays_when_the_model_proposes_again(blender, built):
    from ppg_blender_em import recon

    first = Ledger(built.folders).get(propose(built)["proposal"])
    recon.choose(first, built.matrix, built.folders, epoch="Fase I", node_type="VSF", later=False)
    answer = propose(built, epoch=None)  # nothing said, but the object is in the collection of Fase II
    assert (answer["type"], answer["epoch"], answer["later"], answer["unit"]) == ("VSF", "Fase I", False, "1.VSF1")
    answer = propose(built, epoch="Fase II", type="USVs")
    assert (answer["type"], answer["epoch"]) == ("USVs", "Fase II")


def test_the_material_is_proposed_by_name_and_decided_by_the_user(blender, built):
    from ppg_blender_em import recon_aspect

    answer = propose(built, look="Terra cruda")
    kept = Ledger(built.folders).get(answer["proposal"])
    assert kept.look == "earth" and answer["look"] == "Terra cruda"
    assert "look" not in propose(built, objects=["Muro"], name="x").get("kept", {})
    assert Ledger(built.folders).get(propose(built, look="1.US12")["proposal"]).look == "unit:n12"
    recon_aspect.set_look(built.folders, [p for p in Ledger(built.folders).all() if p.state == "proposed"][0].id, "wood")
    assert propose(built, look="plaster")["look"] == "Legno"  # what it is told is what holds
    for wrong in ("gold", "1.US13", "/Users/x/stone.jpg", 7):
        error = propose(built, look=wrong)["error"]
        assert ("look" in error and "1.US12" in error and "plaster" in error) or wrong == 7


def test_the_surroundings_take_a_material_by_name(blender, session):
    from ppg_blender_em import recon_aspect

    told = []
    session.dressed = lambda: told.append(1)
    call = {"tool": "object", "arguments": {"action": "create", "kind": "cone", "name": "Palma 1"}, "context": True, "look": "palm"}
    assert session.run("build", call)["created"] == ["Palma 1"] and told == [1]
    assert recon_aspect._said(session.folders)["context"] == {"Palma 1": "palm"}
    inside = {"tool": "object", "arguments": {"action": "create", "kind": "cone", "name": "Palma 2", "look": "Foglie di palma"}, "context": True}
    assert "error" not in session.run("build", inside)
    assert recon_aspect._said(session.folders)["context"] == {"Palma 1": "palm", "Palma 2": "palm"}
    count = len(blender.sent)
    for more in ({"context": True, "look": "1.US12"}, {"context": True, "look": "gold"}, {"epoch": "Fase I", "look": "palm"}):
        call = {"tool": "object", "arguments": {"action": "create", "kind": "cone", "name": "Altro"}, **more}
        assert "look" in session.run("build", call)["error"] and len(blender.sent) == count


def test_the_material_the_user_chose_for_the_surroundings_stays(blender, session):
    """Nessuno is a choice too. Only of the objects chosen: another palm is as the assistant says."""
    from ppg_blender_em import recon_aspect

    said = lambda: recon_aspect.context(session.folders)  # noqa: E731
    make = lambda name: session.run("build", {"tool": "object", "arguments": {"action": "create", "kind": "cone", "name": name}, "context": True, "look": "palm"})  # noqa: E731
    for name in ("Palma 1", "Palma 2", "Palma 3"):
        make(name)
    recon_aspect.set_context(session.folders, {"Palma 1": "wood", "Palma 2": None})
    assert said() == {"Palma 1": "wood", "Palma 3": "palm"}
    assert "error" not in build(session, "object", action="delete", objects=["Palma 1", "Palma 2", "Palma 3"])
    blender.add("Pozzo", CONTEXT)
    assert session.state()["context"] == ["Pozzo"]  # the pane looks in between: they are still to be made again
    answer = make("Palma 1")
    assert "Palma 1" in answer["look"] and "wood" not in answer["look"]
    make("Palma 2")
    assert "look" not in make("Palma 3") and said() == {"Palma 1": "wood", "Palma 3": "palm"}


def test_the_materials_of_surroundings_that_are_gone_are_dropped(blender, session):
    """The name may be given to another object. A scene without surroundings may be one that is still to be opened."""
    from ppg_blender_em import recon_aspect

    blender.collection(CONTEXT)
    recon_aspect.set_context(session.folders, {"Palma": "palm", "Falaj": "water", "Pozzo": None})
    session.state()
    assert recon_aspect.context(session.folders) == {"Falaj": "water", "Palma": "palm"}
    blender.add("Falaj", CONTEXT)
    session.state()
    assert recon_aspect.context(session.folders) == {"Falaj": "water"}
    for name in ("Palma", "Pozzo"):  # others, with the same names
        session.run("build", {"tool": "object", "arguments": {"action": "create", "kind": "cone", "name": name}, "context": True, "look": "earth"})
    assert recon_aspect.context(session.folders) == {"Falaj": "water", "Palma": "earth", "Pozzo": "earth"}
    session.empty_context()
    assert recon_aspect.context(session.folders) == {}


def test_the_measures_are_those_of_the_surface(blender, built):
    """As Blender 5.1 gives them: the bound_box of a subdivided mesh is its cage, with the loose vertices."""
    blender.cages["Muro"] = ((-4, -4, -4), (4, 4, 4))
    assert propose(built)["measures"] == {"size_m": [2, 1, 3], "height_m": 3, "box_footprint_m2": 2, "volume_m3": 6}
    build(built, "object", epoch="Fase II", action="create", kind="cube", name="Arco")
    blender.objects["Arco"]["type"] = "CURVE"
    blender.cages["Arco"] = ((-1, -1, 0), (1, 1, 3.5))  # its control points and its radius
    blender.shapes["Arco"] = box((2, .4, 1.8), (0, 0, .9))
    for names, height in ((["Arco"], 3.5), (["Muro", "Arco"], 5.9)):
        answer = propose(built, objects=names)
        assert answer["measures"]["height_m"] == height and "Arco" in answer["measures"]["approximate"]
        assert Ledger(built.folders).get(answer["proposal"]).approximate is True
    blender.islands["Muro"] = 30  # the server says 25
    assert "Muro" in propose(built, objects=["Muro"])["measures"]["approximate"]


def test_a_proposal_without_an_epoch_takes_the_one_it_is_built_in(blender, built):
    for more in ({"epoch": None}, {"epoch": ""}):
        answer = propose(built, **more)
        assert answer["to_choose"] == [] and answer["epoch"] == "Fase II"
        assert Ledger(built.folders).get(answer["proposal"]).epoch == {"id": "e2", "name": "Fase II"}


def test_what_the_user_must_know_reaches_the_model_without_the_site(blender, built):
    answer = propose(built, completes=["1.US13"], epoch="Fase II", rests_on=["1.US12"])
    assert answer["warnings"] == []
    build(built, "object", epoch="Fase I", action="create", kind="cube", name="Torre")
    answer = propose(built, completes=["1.US13"], epoch="Fase I", objects=["Torre"])
    assert "1.US13" in answer["warnings"][0]
    for u, area, graph in zip(built.matrix.units, "112", ("Scavo|A", "Scavo|B", "Scavo|B")):
        u.data["area"], u.graph_id = area, graph
    built.matrix.graphs = ["Scavo|A", "Scavo|B"]
    answer = propose(built, completes=["n12", "n13", "n14"], objects=["Muro"])
    assert answer["to_choose"] == ["area"] and answer["areas"] == ["1 (A)", "1 (B)", "2 (B)"] and "Scavo" not in json.dumps(answer)


def test_a_proposal_without_an_epoch_is_kept_to_be_completed(blender, built):
    build(built, "object", action="create", kind="cube", name="Torre")  # in no epoch
    build(built, "object", epoch="Fase I", action="create", kind="cube", name="Pilastro")
    for more in ({"epoch": None, "objects": ["Torre"]}, {"epoch": "", "objects": ["Muro", "Pilastro"]}):
        answer = propose(built, **more)
        assert answer["to_choose"] == ["epoch"] and answer["epoch"] is None
        assert Ledger(built.folders).get(answer["proposal"]).epoch is None


def test_without_a_project_there_is_no_ledger(blender, built):
    built.folders = None
    assert "progetto EM" in propose(built)["error"]


def test_a_proposal_can_go_elsewhere(blender, built):
    taken = []
    built.propose = lambda p: taken.append(p) or {"id": "r7", "note": "nel pannello"}
    answer = propose(built, type="USVn", part="whole", rests_on=["us14"], objects=["Muro"])
    assert answer["proposal"] == "r7" and answer["note"] == "nel pannello" and Ledger(built.folders).all() == []
    assert taken[0]["rests_on"] == [{"id": "n14", "name": "1.USM14"}] and taken[0]["objects"] == ["Muro"]


def test_illustrative_objects_are_not_proposed(blender, built):
    for more in ({"objects": ["Palma"]}, {"objects": ["*"]}, {"name": "Palma"}):
        assert "Contesto" in propose(built, **more)["error"]
    built.new_turn()
    build(built, "object", context=True, action="create", kind="cone", name="Cespuglio")
    assert "Contesto" in propose(built)["error"]
    assert Ledger(built.folders).all() == []


def test_a_proposal_that_lacks_something_asks(blender, built):
    for more, word in (({"epoch": "Fase IX"}, "Fase II"), ({"completes": []}, "unità"),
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
    assert "do not invent the relief" in by_name["build"].spec.description
    assert "notes" not in by_name["build"].spec.description  # a key of the answer named beside the arguments: the model gave it as one
    assert "delete and create the same name in one batch" in by_name["build"].spec.description


def test_each_tool_says_what_it_changed(blender, built):
    plugin_tools = pytest.importorskip("pyarchinit_photogrammetry.assistant.plugin_tools")
    if "changes" not in plugin_tools.PluginTool.__dataclass_fields__:
        pytest.skip("a program before 2.5.4")
    by_name = {x.spec.name: x for x in rt.assistant_tools(built)}
    assert all(x.where == "Blender" for x in by_name.values())
    assert [n for n, x in by_name.items() if x.changes is False] == ["scene", "measure", "look"]
    said = by_name["build"].changes
    steps = [{"op": "object", "args": {"action": "delete", "objects": ["A"]}}, {"op": "measure", "args": {"action": "bounds", "objects": ["Z"]}},
             {"op": "solid", "args": {"name": "B"}}, {"op": "material", "args": {"action": "assign", "name": "Pietra", "objects": ["C"]}}]
    text = said({"tool": "batch", "arguments": {"steps": steps}}, {"done": True, "created": ["B"]})
    assert "costruito in Blender «B»" in text and "tolto «A»" in text and "«C»" in text and "Z" not in text
    assert said({"tool": "solid", "arguments": {"name": "B", "epoch": "x"}}, {"done": True, "created": ["B"]}) == "costruito in Blender «B»"
    assert said({"tool": "batch", "arguments": '{"steps": []}'}, {"done": True, "created": []})  # whatever the form, something is said
    assert by_name["undo"].changes({}, {"undone": 2, "left": 0}) == "annullate 2 costruzioni in Blender"
    assert by_name["recon_propose"].changes({"name": "Muro"}, {"name": "Muro"}) == "proposta la ricostruzione «Muro»"


def test_an_older_program_gets_the_tools_without_it(blender, built, monkeypatch):
    from dataclasses import dataclass

    plugin_tools = pytest.importorskip("pyarchinit_photogrammetry.assistant.plugin_tools")

    @dataclass
    class Old:
        spec: object
        run: object
        local_frame: bool = False
        rounds: int = 0

    monkeypatch.setattr(plugin_tools, "PluginTool", Old)
    assert len(rt.assistant_tools(built)) == 6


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


def test_the_masonry_of_what_a_new_element_rests_on(blender, built):
    answer = propose(built, completes=[], rests_on=["1.US12"], type="USVn", look="1.US12")
    assert "error" not in answer, answer
    assert Ledger(built.folders).get(answer["proposal"]).look == "unit:n12"
    error = propose(built, completes=[], rests_on=["1.US12"], type="USVn", look="1.US13")["error"]
    assert "1.US12" in error


def test_the_limits_of_a_batch_are_in_the_description():
    build = next(d for n, d, _ in rt._offered() if n == "build")
    assert "100" in build and "twice" in build and "45 solids" in build
    propose_ = next(d for n, d, _ in rt._offered() if n == "recon_propose")
    assert "rests on" in propose_ and "masonry" in propose_
